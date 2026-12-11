# 112 — R53 `PYADAMAS_SELF_UNROLL_LAYERS=2` 默认化：栈深度安全性专测与落地（2026-12-12）

> **判定：默认化落地。** 未设 `PYADAMAS_SELF_UNROLL_LAYERS` 时层数 = **2**（layer=1 命中后再展开一层）；
> 显式 `PYADAMAS_SELF_UNROLL_LAYERS=1` 逐字节回到 R52 的单层行为（逃生门）。fib **pa/C++ = 1.32**
> （15 轮 pin PAIRED 1.3180 [1.3146,1.3311]，达到 ≤1.4 目标），fib 相对旧默认 **−21.1%**。
>
> 安全性依据（全部本报告实测）：① layer=2 只对 **layer=1 已命中的纯标量自递归函数**再展开一层（代码路径
> 决定，语料扫描确认 13 个函数，无新类别）；② 递归路径**无新增崩溃**——绝对栈守卫仍在，1e6 深递归在两层
> 都抛**可捕获**的 `RecursionError`，捕获后连跑 50 次不崩；③ 语义面唯一可观测差异 = 栈式
> `RecursionError` 触发深度（本来就是对 CPython 的既有偏差：CPython 998 vs pa 6.0万–22.6万），实测
> layer2 相对 layer1 在 **×0.765–×1.556** 之间，**没有**任何输出差异（814 用例两层双跑全绿、difftest
> 744/0、未捕获异常 rc/stdout/stderr 逐字节相同）；④ 18 例基准产物 **17 例逐字节相同**，只有 fib 变。
>
> 代价：②站点+大帧形状的触发深度可下降（最坏实测 −23.5%），只对「深度 ≥ 6万」的 pyadamas 特有深递归
> 可见（CPython 语义下不可能出现）；③层 2 使被展开函数的机器码最多再 +32 条 IR 增长/帧变大（fib asm
> 576→896 行），语料里只 fib 命中。风险与既有问题见 §6。

## 0. 检查项 / 结果总览

| # | 检查项 | 结果 | 口径 |
|---|---|---|---|
| 1 | layer=2 作用面 | **只扩已命中集合**：layer=1 未命中则直接 return，新层不引入新函数类别 | `src/opt/opt.cpp` 调用序 + 789 文件扫描 |
| 2 | RecursionError 触发深度 | layer1→layer2：×0.765–×1.556（按形状）；仍抛 RecursionError | 二分 `max_ok`，-O2，8MB 栈 |
| 3 | 深递归 1e4–1e6 | 无 SIGSEGV；1e6 深在两层都抛可捕获 RecursionError；捕获/恢复一致 | 列表递归、嵌套容器、纯标量递归、互递归 |
| 4 | 未捕获 RecursionError | rc=1、stdout 相同、**stderr 逐字节相同**（traceback 128 帧上限） | layer1 vs layer2 cmp |
| 5 | 全量套件 | **814 ran ok / 0 失败 × 两层各一次**；新默认 814/0 | `tests/run_tests.sh` 全量 |
| 6 | difftest | **744 / 0 不一致**（-O0 vs 新默认 -O2） | `tools/difftest.sh` 全量 |
| 7 | 代码产物（12+6 基准） | **17/18 逐字节相同**，只有 fib 变；`=1` 复现旧默认 asm 20/20 | md5，`--rebuild` + 独立 cache |
| 8 | 15 轮 pin（12+6） | 只有 fib 显著（PAIRED 0.7978），其余落噪声带；无负回退 | `tools/pin_ab.py 15 auto`，ABBA |
| 9 | fib vs C++ | **1.3180 [1.3146,1.3311]**（旧 1.71） | 同窗 15 轮 pin |
| 10 | 闸门 | **T5 (`--merge --full`) 见 §5** | 私有 build + 私有 SUITE_BUILD_DIR |

## 1. 背景与判据

R52 把 `INLINE_OPT` 提到 -O2 默认后，`self_unroll`（纯标量自递归单层展开，P3）随之在生产默认生效；
`SELF_UNROLL_LAYERS=2` 实测 fib 再 −20.8%、pa/C++ 1.32，但因「栈深度语义偏差随层数加深」未默认
（`docs/arch/109-r52-inlineopt.md` §5、`111-r52-results.md` §5）。本轮要回答：**层 2 能不能安全默认**。

关键结构事实（决定了安全面的大小）：`optimize_ir()` 里层 2 的入口是

```cpp
if (!self_unroll_function(m, *m.funcs[i], i, 1)) return;         // 层 1 未命中 -> 整体跳过
for (int layer = 2; layer <= layers; ++layer)
    if (!self_unroll_function(m, *m.funcs[i], i, layer)) break;
```

即 **layer=2 只会对 layer=1 已经展开过的函数再展开一次**，不会因为放宽界而新命中函数类型。翻译到语义面：
默认从 1→2 只改变「已经被单层展开的那些函数」的生成码与栈用量，其余函数/产物逐字节不变。

语义透明性论证（与 `inline_at` 共用）：展开是纯内联，唯一的可观测差异来自**函数序言里的栈式递归守卫**
（`cmpq pa_stack_floor`，floor = RLIMIT_STACK − 256KB）：编译帧数变少 → 同样栈空间能容纳更多 Python
逻辑层数 → `RecursionError` 的触发深度变化。守卫本身是绝对地址比较，**不会**因为层数变深而失效。

## 2. 探针（opt-in 阶段：同一编译器，env `=1` vs `=2` 双跑）

所有探针在 -O2（生产默认档）下编译；每个探针都用两份独立 modcache `--rebuild` 编译。核心测法是
「二分最大可完成深度 `max_ok`」（try/except RecursionError + 指数探测 + 二分），误差 ±2（ASLR 页对齐）。

### 2.1 探针 A：RecursionError 触发深度

| 形状（纯标量自递归） | 站点 | 帧 subq（l0/l1/l2） | 层 0（无展开） | 层 1（旧默认） | 层 2（新默认） | layer2/layer1 |
|---|---|---|---|---|---|---|
| `lin` = `1 + lin(n-1)` | 1 | 88 / 104 / 128 B | 84,641 | 126,961 | **184,671** | **×1.455** |
| `lin0` = `lin0(n-1)` | 1 | 72 / 88 / 96 B | 101,569 | 145,099 | **225,711** | **×1.556** |
| `acc` = `acc(n-1,acc+n)` | 1 | 88 / 96 / 136 B | 84,641 | 126,961 | **169,283** | ×1.333 |
| `g2` = 2 临时+单站点 | 1 | 96 / 136 / 216 B | 63,482 | 84,642 | **119,496** | ×1.412 |
| `tree2` = fib 形态线性化 | 2 | 72 / 112 / 232 B | 101,571 | 112,857 | **112,857** | ×1.000 |
| `f2` = 2 临时+2 站点 | 2 | 96 / 152 / 488 B | 63,482 | 78,132 | **59,748** | **×0.765** |
| CPython 3（`sys.getrecursionlimit()=1000`） | — | — | 998 | 998 | 998 | ×1 |

读法：
- **触发深度本来就与 CPython 差两个数量级**（pa 用真实栈，CPython 用逻辑计数；`sys.setrecursionlimit`
  对真实递归不生效，见 `tests/run/native_sigs_members2.py`）。层 1→2 只在这个既有偏差内部移动。
- **绝大多数形状容量上升**（1 站点 +33%–+56%，fib 形态不变）；唯一下降的是「2 站点 + 大帧」形状：
  层 2 的克隆体把帧从 152B 涨到 488B（3.2×），而每帧覆盖的逻辑层数只翻倍 → 净容量 −23.5%（`f2`）。
  这是本层唯一的**语义回退方向**，量级有界，且只对深度 ≥6 万的 pyadamas 特有深递归可见。
- 层 2 的界（≤96 条/≤12 块/≤4 点/384 增长）只作用于**层 1 已命中**的函数，见 §1；因此「放宽界命中新函数」
  这一类风险不存在（789 文件扫描也证实：新旧命中函数集合完全相同，13 个）。

### 2.2 探针 B：深递归 1e4–1e6 与异常语义

| 用例 | 层 1 | 层 2 | 与 CPython |
|---|---|---|---|
| 纯标量 `lin(1e6)`，catch RecursionError | 捕获；消息 `maximum recursion depth exceeded`；`isinstance(...,RuntimeError)=True` | 同 | 同类型/消息（深度不同，CPython 在 ~998 触发） |
| 捕获后继续（同栈）连跑 50 次 `lin(1e6)` | 50/50 捕获，之后 `lin(20)` 正确 | 同 | — |
| 未捕获 `lin(1e6)` | rc=1、stdout="before"、stderr 130 行 | **stderr 逐字节相同** | rc=1、stdout 相同；stderr 格式/行数不同（既有偏差：CPython 有 "[Previous line repeated 996 more times]"，pa 打印 128 帧） |
| 列表递归 `sum_rec([1]*n, 0)`：1e4 / 1e5 / 1e6 | 1e4 成功（pa 特有，CPython 在 ~998 抛错）；1e5/1e6 可捕获 RecursionError | 输出逐字节相同；**asm 逐字节相同**（md5 同） | 1e4 起 CPython 均 RecursionError（既有偏差，层无关） |
| 嵌套容器递归 `depth_nest`：1e3/1e4/1e5 | 1e3/1e4 成功；1e5 抛 RecursionError 且可捕获 | 输出/asm 逐字节相同 | CPython 全部 RecursionError（既有偏差） |
| 1e5 层嵌套容器活到进程退出 | 捕获正常；**退出清理 rc=139**（RC 链式析构，§6.4，层无关） | 同左 | — |
| 互递归 `even/odd(1e6)`（非自递归，不展开） | 可捕获 RecursionError；asm 与层 2 逐字节相同 | 同左 | 同类型 |
| 触发深度探针本身（§2.1） | `lin max_ok=126,961` | `lin max_ok=184,671` | 998 |

结论：**两层都没有出现 SIGSEGV / 栈越界写**；层 2 相对层 1 的变化严格局限在「触发深度」这一个可观测面上，
异常类型/消息/捕获后恢复/未捕获输出的 stdout+rc+stderr 全部一致。

### 2.3 探针 C：全量套件与 difftest 双跑

- `PYADAMAS_SELF_UNROLL_LAYERS=1` 与 `=2` 各跑一次全量 `tests/run_tests.sh`：两次都是
  **814 ran ok / 0 失败 / exit 0**（套件与 CPython 逐字节对拍）。递归相关用例（`303_self_rec_unroll`、
  `297_ra_opt`、`03_functions`、`08_regalloc`、`11_closure`、`236_fp_spill_call`、
  `301_inline_exc_frames`、`49_inline`）单独 l1/l2 双跑：stdout+rc 全部相同（其中 l1/l2 的 **asm**
  有差异，正是被展开的那 13 个函数所在文件）。
- 新默认（未设 env）再跑全量：**814 ran ok / 0 失败**；`difftest` 全量 **744/0**。

## 3. 机制、边界与「可证安全」陈述

- **触发深度由「帧大小 × 每帧逻辑层数」决定**，两层都受同一个绝对栈守卫约束（RLIMIT_STACK−256KB）；
  守卫在函数序言，不依赖层数，所以层数只改变「什么时候到 floor」，不改变「到了 floor 是否安全抛异常」。
- **可证边界**（本报告实测支撑）：
  1. 层 2 的函数集合 ⊆ 层 1 命中集合（§1 代码路径 + §2.3 扫描）；
  2. 对任一已命中函数，层 2 的触发深度相对层 1 落在实测包络 **[×0.765, ×1.556]**（7 种代表形状）；
     理论上限 ≤2（每帧逻辑层数最多翻倍），实测上限 +56%、下限 −23.5%；
  3. 在 CPython 语义可运行深度（≤~1000）内，两层的输出/异常/退出码**逐字节一致**（§2.2、§2.3）；
     能观察到差异的程序必须深度 ≥6 万，且依赖 pyadamas 的真实栈实现（CPython 下必先 RecursionError）。
- **残余语义偏差**：若用户把「RecursionError 触发深度」当契约（例如 catch 后按深度分支），层 2 会改变它；
  这属于既有偏差（层 0/1/2 都远离 CPython 的 998），用 `PYADAMAS_SELF_UNROLL_LAYERS=1` 可回到旧默认。
- 唯一净回退形状（2 站点 + 大帧，`f2`）的机制已定位为**克隆体帧增长快于层数合并**；后续若要消除，可做
  unroll 克隆体的槽复用/存活区间压紧（把层 2 帧从 3.2×降到 ≤2×），不需要改守卫参数。

## 4. 默认化落地与 A/B

- 改动：`src/opt/opt.cpp` `self_unroll_layers()` 未设 env 时返回 **2**（原 1）；显式 `=1` 仍返回 1，
  `=2` 同上限。`src/opt/inline.cpp` 注释同步。**无新代码路径**：层 2 展开函数与 R52 opt-in 完全相同。
- 注册/缓存：`tools/config_registry.def` 默认值 → 2；`PYADAMAS_SELF_UNROLL_LAYERS` 早已在
  `src/driver/build_cache.cpp` 缓存键列表里，且 toolchain_id 含 exe build-id → 换默认值后旧 modcache
  自动 miss（不会拿到层 1 的旧产物）。
- 等价性：`PYADAMAS_SELF_UNROLL_LAYERS=1` 的 asm 与基线（master 默认）**20/20 逐字节相同**
  （12+6 基准 + 2 个 runner，含 fib），并与基线探针记录 md5 一致 → 逃生门是真回退。
- 产物：12 基准 + 6 realistic 共 18 个可执行文件，**只有 fib 变**（17 个 md5 相同）。
- 15 轮 pin ABBA（同窗 1min loadavg 11.6–13.3、5min 9.8–10.2，共享机多代理并行；ABBA 配对中位，p25/p75）：

| 基准 | NEW/OLD | p25 | p75 | 产物 |
|---|---|---|---|---|
| fib | **0.7978** | 0.7373 | 0.9233 | **变**（layer2） |
| sieve | 0.9581 | 0.8435 | 1.0570 | 同（噪声） |
| spectral_norm | 0.9882 | 0.9308 | 1.0053 | 同 |
| wordfreq | 0.9865 | 0.9680 | 1.0095 | 同 |
| queue_sim | 0.9838 | 0.9432 | 1.0154 | 同 |
| dict_wordfreq | 0.9947 | 0.9774 | 1.0207 | 同 |
| binary_trees | 0.9969 | 0.9794 | 1.0130 | 同 |
| str_build | 0.9975 | 0.9869 | 1.0031 | 同 |
| nqueens | 0.9999 | 0.9721 | 1.0244 | 同 |
| mandelbrot | 0.9999 | 0.9835 | 1.0910 | 同 |
| collatz | 1.0026 | 0.9940 | 1.0154 | 同 |
| fannkuch | 1.0018 | 0.9872 | 1.0324 | 同 |
| fasta | 1.0131 | 0.9656 | 1.0540 | 同 |
| matmul | 1.0029 | 0.9020 | 1.1849 | 同 |
| nbody | 0.9989 | 0.8955 | 1.1641 | 同 |
| rec_memo | 1.0021 | 0.9954 | 1.0078 | 同 |
| obj_dispatch | 0.9990 | 0.9951 | 1.0037 | 同 |
| sort_struct | 0.9992 | 0.9983 | 1.0011 | 同 |

> 判据注：17/18 产物逐字节相同 ⇒ 这些基准的真实比值 = 1.0，表内偏离是机器噪声（本轮并行代理负载
> loadavg 10–13，A/A 噪声带明显大于 R52 的 ±0.6%）；fib 是唯一产物变化项，PAIRED 0.798 显著。
- **fib vs C++（同一窗口 15 轮，pin-min）**：**PAIRED 1.3180 [1.3146,1.3311]**，即 **pa/C++ = 1.32**
 （R52 基线 1.71；目标 ≤1.4 达成）。机械数据：fib asm 576→896 行（+55.6%）、frame 112→232B、
  被展开函数 IR 16→46 条。

## 5. 闸门（T5 `--merge --full` 实跑）

`bash tools/checkall.sh --merge --full --no-build --base 9e778380 --jobs 16`，私有 build
（`build/unroll2`）+ 私有 `SUITE_BUILD_DIR`，PYADAMAS_BIN=本次编译器。**TOTAL 11:46.09，结果：全部通过。**

| 闸门 | 状态 | 耗时 | 明细 |
|---|---|---|---|
| suite | PASS | 0:51.22 | **814 ran ok / 0 失败** |
| difftest | PASS | 0:25.06 | **744 用例 / 0 不一致** |
| check_size | PASS | 0:07.24 | 全仓库文件行数硬限 |
| binary_size | PASS | 0:00.14 | hello 产物体积 |
| win64_target | PASS | 0:04.28 | asm 8 例 + COFF 3 例 + PE32+ 链接 + wine 实跑 12 例输出一致 |
| mn_skeleton | PASS | 0:02.32 | M:N 线程骨架输出一致 |
| netbench | PASS | 0:48.69 | A/B ×7 + M=1/4/8 缩放 + 稳定性 120/120 |
| selfhost-ast | PASS | 1:12.94 | **740 / 740** |
| selfhost-check | PASS | 1:27.79 | **878 / 878**（阈值 85%） |
| selfhost-canonical | PASS | 1:27.53 | **canonical 417/417、IR 417/417**、asm 429,343 行、run-ok 84（1/5 抽样） |
| selfhost-e2e | PASS | 0:24.43 | 36/0（neg 26/0） |
| selfhost-io | PASS | 0:19.71 | 10/0（auto/canonical/stage0/neg 全 0 fail） |
| fixedpoint | PASS | 2:46.40 | **P1==P2、stage2==stage3、行为等价 43/48** |
| cache_key | PASS | 0:59.51 | 翻转 codegen 开关必 miss（含本开关） |
| bench-12x4 | PASS | 0:10.40 | **48/48 输出与 CPython 逐字节**（12 基准 × -O0..-O3） |
| git-status | PASS | 0:00.03 | 0 项变更 |
| pin-realistic | PASS | 0:37.29 | 15 轮 pa/Go pin-min：dict 0.66 / obj 0.83 / queue 1.06 / rec 0.64 / sort 0.66 / str 1.00 |
| avx512_vect / vect-variants / perf-baseline | **SKIP** | — | 本机 perf 不可用（perf_event_paranoid>1），非代码失败 |

口径说明：
- selfhost 全系（ast/check/canonical/e2e/io）与 fixedpoint 走 -O0/-O1/编译器自举口径，`self_unroll` 只在
  **-O2/-O3** 生效 → canonical 417 旧例零回归是预期结构（canonical 对比两者的 ref 侧都是 -O0）；
  bench-12x4 覆盖 -O2 新默认，48/48 输出与 CPython 逐字节一致。
- 闸门窗口 loadavg 11.9→8.9（共享机多代理并行），绝对耗时只作记录；correctness 闸门不受负载影响。
- `python3 tools/check_config_registry.py` OK（232 条注册 / 187 个 getenv 名）；
  `python3 tools/check_pass_order.py` OK（32 个 opt_stats_run / 26 个变换）。

## 6. 负结论 / 风险 / 顺带发现的既有问题

1. **负结论（唯一净回退）**：2 站点 + 大帧纯标量自递归的 RecursionError 触发深度可降 23.5%
   （`f2`: 78,132→59,748；机制 = 克隆体帧 152→488B 快于层数合并）。不阻塞默认化（见 §3 可证边界），
   但作为已知偏差登记；修复方向 = unroll 克隆体槽复用。
2. **风险：语义面**。层 2 改变「深递归何时 RecursionError」；不改变类型/消息/捕获/输出。依赖精确触发
   深度的用户代码用 `=1` 逃生（与依赖 CPython 998 深度的代码一样属于未支持用法）。
3. **风险：代码体积/编译时间**。被命中函数 asm +55%（fib 单例）；语料 789 文件里仅 13 个函数命中，
   12+6 基准仅 fib 产物变化 → 实测编译时间/体积无可测回退（T5 check_size/binary_size 见 §5）。
4. **顺带发现（既有、与层无关，需另立轨）**：嵌套容器**释放**是 C 递归——纯迭代构建 N 层嵌套 list 后
   `node = 0`，N=5万 OK、N=7万 SIGSEGV（gdb 回溯 ~17.4 万帧 `list_destroy → pa_rc_dec_slow → list_destroy`）；
   N=10万时显式 drop 与「活到进程退出」都会崩（`depth_nest(1e5)` 的 RecursionError 捕获本身正常，崩在退出清理）。
   该文件在层 1/2 下 **asm 逐字节相同**，与本轮改动无关。建议后续给 `list_destroy` 改迭代或加析构深度闸。
5. **既有偏差（记录）**：pa 的 RecursionError 触发深度是栈式（实测 6万–22.6万），与 CPython 998 差两个
   数量级；`sys.setrecursionlimit` 不影响真实递归。层 0/1/2 都如此，本轮只是在该偏差内部移动 ≤±56%/层。

## 7. 复现

```bash
WT=/src/luo-proj/.wt/p423-unroll2; B=$WT/build/unroll2/pyadamas
# (1) 触发深度探针（程序见下）：同编译器 l1 vs l2
PYADAMAS_SELF_UNROLL_LAYERS=1 $B build -O2 -o /tmp/depth_l1 /tmp/probe_depth.py
PYADAMAS_SELF_UNROLL_LAYERS=2 $B build -O2 -o /tmp/depth_l2 /tmp/probe_depth.py
/tmp/depth_l1; /tmp/depth_l2
# (2) 新默认 = 层 2；显式 =1 逐字节回退
PYADAMAS_INLINE_DBG=1 $B asm -O2 $WT/bench/compare/fib.py 2>&1 >/dev/null | grep unroll
PYADAMAS_SELF_UNROLL_LAYERS=1 PYADAMAS_INLINE_DBG=1 $B asm -O2 $WT/bench/compare/fib.py 2>&1 >/dev/null | grep unroll
# (3) 18 产物 + 15 轮 pin（独立 cache + --rebuild）
for f in $WT/bench/compare/*.py $WT/bench/realistic/*.py; do
  n=$(basename $f .py)
  PYADAMAS_SELF_UNROLL_LAYERS=1 PYADAMAS_CACHE_DIR=/tmp/c-old $B build -O2 --rebuild -o /tmp/old/$n $f
  PYADAMAS_CACHE_DIR=/tmp/c-new $B build -O2 --rebuild -o /tmp/new/$n $f
done
python3 $WT/tools/pin_ab.py 15 auto OLD=/tmp/old/fib NEW=/tmp/new/fib
g++ -O2 -o /tmp/cpp/fib $WT/bench/compare/fib.cpp
python3 $WT/tools/pin_ab.py 15 auto CPP=/tmp/cpp/fib NEW=/tmp/new/fib   # RATIO NEW/CPP = pa/C++
```

探针 A 主体（`probe_depth.py`，输出 `lin_max_ok`/`tree2_max_ok`）：

```python
def lin(n: int) -> int:
    if n == 0: return 0
    return 1 + lin(n - 1)

def probe_lin(n: int) -> int:
    try: return lin(n)
    except RecursionError: return -1

lo = 0; hi = 1
while probe_lin(hi) >= 0: lo, hi = hi, hi * 2
while hi - lo > 1:
    mid = (lo + hi) // 2
    if probe_lin(mid) >= 0: lo = mid
    else: hi = mid
print("lin_max_ok", lo)
```

探针 B 主体（深递归语义；`sum_rec` 列表形参不可展开，两层产物逐字节相同）：

```python
def sum_rec(xs, i: int) -> int:
    if i >= len(xs): return 0
    return xs[i] + sum_rec(xs, i + 1)
for n in (10000, 100000, 1000000):
    try: print("n", n, "sum", sum_rec([1] * n, 0))
    except RecursionError: print("n", n, "RecursionError")
```

（`/tmp` 下的完整探针集：`probe_depth.py`、`probe_catch.py`、`probe_deep_list.py`、
`probe_uncaught.py`、`probe_mutual.py`、`probe_shapes.py`、`probe_cap2.py`、`nest_*.py`。）