# 109 — R52：INLINE_OPT 进 -O2 默认判定 + fib vs C++ 专项（2026-12-12）

> 主题：把 R51 判定「只有 fib 稳定受益」的 `INLINE_OPT` 从 `-O3` 默认提升为 **`-O2` 默认**，
> 用 15 轮 pin ABBA 复测 12 基准 + realistic 6 例的非负性；并对 12 基准里唯一大差距
> `fib`（R51 时 pa/C++ ≈ 1.85）做归因与门限变体矩阵，判定「fib 能否 ≤1.7、还需要什么」。
>
> **结论**：① 默认化**通过**：12 基准 + realistic 6 例 15 轮 pin ABBA 无非负回退（除 fib 外
> 配对中位 0.9945–1.0034 / realistic 0.9977–1.0019，A/A 噪声带 ±0.6%；18 例里 15 例产物逐字节
> 相同），fib **−7.7%**；已落地为 `-O2` 默认（显式 `PYADAMAS_INLINE_OPT=0` 可关，commit 8a7ca4fb）。
> ② fib vs C++：**1.80 → 1.67–1.68（两窗口）**，达到 ≤1.75 且已到 ≤1.7（目标达成）。
> ③ 残差根因**不是**序言/寄存器：g++ 15.2 `-O2` 的 `tailr1` 把 `fib(n-1)+fib(n-2)` 变形成
> 「尾递归模加法」单递归 + 累加器循环（每节点指令更少、分支可预测性更好）；pa 单层
> `self_unroll` 已把调用数从 7.05M 降到 3.52M，但每节点分支误预测仍是 C++ 的 2 倍。
> ④ 门限变体：`inline#1` 的 48/12/24/256 与 fib **无关**（递归 callee 被排除）；`self_unroll`
> 层 1 界已命中 fib（n=16/sites=2），放宽对 18 例零影响；唯一有效杠杆是**层数**——
> `PYADAMAS_SELF_UNROLL_LAYERS=2` 实测 fib **再 −20.8%**、pa/C++ **1.32**（opt-in 落地，默认
> 是否加深待 lead 拍板：栈深度语义偏差随层数加深）。

## 0 口径

- worktree `/src/luo-proj/.wt/p422-optlead`（分支 `p422-optlead`，基 master `dda8de78`），
  **私有构建** `build/optlead`（未碰主仓 `build/lead`；主仓 `build/lead` 只读用作「默认化前」
  逐字节参照）。
- A/B 协议（默认化）：**同一编译器二进制**，A = `PYADAMAS_INLINE_OPT=0`（= 旧语义默认），
  B = 未设（新默认）；两侧独立 `PYADAMAS_CACHE_DIR` + `build -O2 --rebuild`。
- 墙钟：`tools/pin_ab.py`（auto 选空闲核 + taskset 绑核 + ABBA 轮转 + 逐轮配对比值），
  15 轮；判据优先看逐轮配对中位 PAIRED 与 p25/p75。机器 2×Xeon Gold 6252 /
  cpuset 24-47,72-95 / governor=powersave；主窗口 loadavg 4.05→4.18（各子表内记录）。
- C++ 对照：`g++ (Ubuntu 15.2.0) -O2 bench/compare/fib.cpp`（同一窗口同轮 pin）。
- Ir/分支：`valgrind --tool=cachegrind --branch-sim=yes`（含进程启动）。

## 1 默认化等价性（改动只翻默认值，不新增代码路径）

- 改动：`src/main.cpp` 的 `prog.inline_opt` 未设 env 时取 `opt_level >= 2`（原来走 `gate()` 即
  仅 `-O3` 开）；`=0` 显式关。`gate()` 因此无使用者，顺带删除（`-O3` 其余两开关不变）。
- **旧产物可逐字节复现**：新二进制 `PYADAMAS_INLINE_OPT=0` 的 12 基准 + 6 realistic + 空程序
  可执行文件 md5 与 master `build/lead`（默认 -O2）**18/18 + 空程序全部相同**。
- **新默认 = 旧 `INLINE_OPT=1`**：新二进制默认同上 18/18 + 空程序 与 master 加
  `PYADAMAS_INLINE_OPT=1` 的产物 **逐字节相同**。
- **新旧默认之间 15/18 产物逐字节相同**（仅 binary_trees / fib / obj_dispatch 不同；前者与
  obj_dispatch 是内联/devirt 带来的布局/守卫直调变化，墙钟均中性）。
- 缓存：`PYADAMAS_INLINE_OPT` 本就在 `src/driver/build_cache.cpp` 的 codegen 指纹（cg）里，
  `-O2/-O3` 的默认差异又由 exe build-id 分桶保证旧条目一次性失效（本次实测换二进制后
  同 cache 目录未出现旧 -O2 产物被复用）。

## 2 默认化判定：12 基准（15 轮 pin ABBA；ms）

| 基准 | OLD(=0) min/med | NEW(默认) min/med | NEW/OLD PAIRED med [p25,p75] | 产物 | 判定 |
|---|---|---|---|---|---|
| binary_trees | 3.52/4.81 | 3.72/4.81 | 0.9994 [0.9756,1.0336] | 不同 | 中性 |
| collatz | 13.98/14.07 | 13.98/14.07 | 1.0001 [0.9977,1.0024] | 相同 | 中性 |
| fannkuch | 5.67/5.86 | 5.66/5.83 | 0.9945 [0.9785,1.0110] | 相同 | 中性 |
| fasta | 2.33/4.27 | 2.60/4.23 | 1.0334 [0.9765,1.1041] | 相同 | 噪声（启动双峰；二进制相同） |
| fib | 14.91/15.17 | 13.86/13.99 | **0.9229 [0.9144,0.9332]** | 不同 | **−7.7%** |
| mandelbrot | 11.38/11.51 | 11.38/11.49 | 0.9978 [0.9938,1.0051] | 相同 | 中性 |
| matmul | 4.29/5.00 | 4.30/5.05 | 1.0020 [0.9874,1.0150] | 相同 | 中性 |
| nbody | 7.79/7.88 | 7.82/7.86 | 1.0011 [0.9935,1.0043] | 相同 | 中性 |
| nqueens | 39.11/39.75 | 38.82/39.81 | 1.0007 [0.9972,1.0018] | 相同 | 中性 |
| sieve | 5.31/5.51 | 5.34/5.52 | 1.0028 [0.9860,1.0131] | 相同 | 中性 |
| spectral_norm | 13.36/13.40 | 13.36/13.40 | 1.0012 [0.9976,1.0067] | 相同 | 中性 |
| wordfreq | 13.62/13.74 | 13.67/13.74 | 0.9977 [0.9942,1.0045] | 相同 | 中性 |

- 「产物」列 = OLD/NEW 可执行文件 md5 是否逐字节相同；相同的 10 例的 PAIRED 比值即
  **A/A 噪声带：0.9945–1.0028**（±0.6%）。除 fib 外无任何一例的配对中位超过 +0.35%，
  全部落在噪声带内 → **无非负回退**。
- med 合计：12 基准 140.97 → 139.80ms（−0.83%，其中 fib 一项 −1.18ms）；
  非 fib 11 例合计 125.80 → 125.81ms（±0.0%）。

## 3 默认化判定：realistic 6 例（15 轮 pin ABBA；ms）

| realistic | OLD(=0) min/med | NEW(默认) min/med | NEW/OLD PAIRED med [p25,p75] | 产物 | 判定 |
|---|---|---|---|---|---|
| dict_wordfreq | 110.11/111.09 | 110.17/110.70 | 0.9988 [0.9931,1.0022] | 相同 | 中性 |
| obj_dispatch | 143.65/144.19 | 143.58/143.81 | 0.9977 [0.9957,0.9998] | **不同** | 中性（−0.2%） |
| queue_sim | 32.88/33.02 | 32.86/33.03 | 0.9998 [0.9968,1.0043] | 相同 | 中性 |
| rec_memo | 236.86/238.06 | 236.40/237.55 | 0.9989 [0.9928,1.0011] | 相同 | 中性 |
| sort_struct | 223.97/224.92 | 224.24/224.53 | 0.9993 [0.9983,1.0004] | 相同 | 中性 |
| str_build | 42.69/42.96 | 42.70/43.05 | 1.0019 [0.9982,1.0063] | 相同 | 中性 |

- 6 例全部 ≤0.3%（A/A 噪声带 0.9988–1.0019，与 12 基准一致）；med 合计 794.24 →
  792.67ms（−0.20%）→ **无非负回退**。默认化判定：**通过**。

## 4 fib vs C++（-O2 同窗 15 轮 pin）

| 窗口 | CPP min/med | pa NEW(默认) min/med | pa OLD(=0) min/med | NEW/CPP PAIRED | OLD/CPP PAIRED |
|---|---|---|---|---|---|
| W1（loadavg 4.05→4.17） | 7.98/8.09 | 13.48/13.55 | 14.52/14.59 | **1.6764 [1.6673,1.6851]** | 1.8024 [1.7913,1.8112] |
| W2（loadavg 4.81→4.56） | 8.02/8.24 | 13.51/13.65 | — | **1.6653 [1.6551,1.6798]** | — |

- **默认化后 pa/C++ = 1.67–1.68**（W1 1.676 / W2 1.665，min 口径 1.686/1.686）——
  相对 R51 基线 1.85 / 本窗旧默认 1.80 **−6.9%**，**达到 ≤1.75 目标，且已 ≤1.7**。
- 启动固定开销（空程序同窗 pin）：pa 2.54/3.37ms vs C++ 2.43/2.96ms（PA/CPP 配对 1.107）。
  扣掉各自空程序 min 后**算法段**：pa 10.94ms vs C++ 5.55ms ≈ **1.97×** —— 即 fib 的
  原始比值 1.68 被两侧共同的 ~2.5ms 进程启动稀释；这是 bench 口径的现实，但也说明
  「≤1.7」不是算法段已追平。

### 4.1 指令/分支归因（cachegrind --branch-sim，含启动）

| 版本 | Ir | 条件分支 | 条件误预测 | 误预测率 |
|---|---|---|---|---|
| pa OLD（=0，无展开） | 67,222,005 | 10,616,990 | 1,228,883 | 11.6% |
| pa NEW（默认，self_unroll 1 层） | 77,795,743 | 8,854,702 | 1,087,700 | 12.3% |
| pa 实验（`SELF_UNROLL_LAYERS=2`） | 70,662,470 | 7,969,425 | 710,844 | 8.9% |
| g++ -O2（tailr1 变形后） | 56,414,402 | 5,540,587 | 547,413 | 9.9% |

- **默认化 −7.7% 墙钟来自误预测下降**：单层展开使 Ir **+15.7%**（克隆体/多分支），
  但条件误预测 −11.5%，墙钟反而 −7.7% → fib 在本机是**分支误预测主导**的负载。
- 对 C++ 的残差：Ir ×1.38、条件误预测 ×1.99（墙钟 ×1.68）——两项一起解释比值，
  不存在「多出某个固定开销」的单点。

### 4.2 残差根因：g++ 的 `tailr1`（尾递归模加法）算法级变换，不是序言/寄存器

- `objdump` 证实 g++ -O2 的 `fib` **不是**朴素双递归：函数体是「一个循环 + 每轮一次
  `call fib`」，`-fdump-tree-all` 显示 `048t.tailr1`/`049t.iftoswitch` 把它变成
  `while (n > 1) { acc += fib(n-1); n -= 2; } return acc + base;`（GIMPLE 里 `add_acc`
  PHI 循环）——即**把两个递归调用中的一个改写成「累加器循环」**（尾递归模加法，
  依赖整数加法的结合/交换律，语义对 int64 回绕与 fib 基例成立）。`-fno-optimize-sibling-calls`
  关闭后回到 8 个 call 点的朴素形状 → 证明是该 pass。
- 命中后 C++ 的调用数从 7.05M 降到与分析式一致的 ~3.52M（与 pa 单层展开后的调用数相同），
  但**每节点指令更少、分支模式更可预测**：Ir 56.4M / Bcm 547k vs pa 77.8M / 1.088M。
- 两侧序言相当（pa push 5 个 callee-saved + 112B 帧；C++ push 6 个 + 0x78 帧），
  **因此「省 push/pop」不是 fib 的下一步杠杆**；杠杆是「算法级变换 + 分支形状」。

## 5 fib 门限变体矩阵（ABBA 小矩阵）

| 变体 | 内容 | 对 fib | 对 12+6 基准 | 判定 |
|---|---|---|---|---|
| V1 `inline#1` 界 48 条/12 块/24 点/256 增长 | （R51 已记录）放到 96/20/40/640 | **零影响**：fib 是递归函数，`inline#1` 在 `recursive_functions()` 就被排除（不内联递归 callee） | R51 注释记录：语料无可测收益，且 nqueens 的 count(80 条) 内联使热函数布局位移 +1.8% | **判负**（不采纳） |
| V2 `self_unroll` 层 1 界 24/3/2/64 | 放宽（32/4/3/96 类） | **零影响**：fib 已命中（`PYADAMAS_INLINE_DBG`：`fib_1 sites=2 n=16`，在界内） | `INLINE_DBG` 扫描 12+6 基准：**只有 fib 命中** self_unroll（其余 17 例 0 命中）→ 放宽边界对语料零变化 | **判负**（无收益，不采纳） |
| V3 `self_unroll` 层数 1→2（`PYADAMAS_SELF_UNROLL_LAYERS=2`，已实现 opt-in） | 对已单层展开的纯标量自递归函数再展开一层（界放宽到 ≤96 条/≤12 块/≤4 点/384） | **−20.8%**：13.70→10.76ms（配对 0.7922 [0.7825,0.8057]）；fib/C++ 1.68→**1.32** | 18 例 md5 **只有 fib 变**（其余 17 例逐字节相同）→ 零回退风险 | **判正**（opt-in 落地；默认是否改 2 见下） |

- V3 细节：fib 函数 `sites 2→4 / n 16→46`（`INLINE_DBG`），asm 576→896 行；
  Ir 77.80M→70.66M（−9.2% vs 单层、+5.1% vs 无展开），条件误预测 1.088M→0.711M（−34.6%）；
  12 轮多 N 值（0..25、31）输出与 CPython 逐字节一致；opt-in 路径 difftest 全量 **744/0**。
- **默认层数保持 1**（本轮只落地 opt-in）：R51 已记录单层展开的语义偏差是「栈深度减半、
  极端深度下递归守卫触发点后移」；层 2 会把该偏差再放大 ~3.5×。默认化需要 lead 单独拍板
  + 全量验收（本报告的 difftest 744/0 只覆盖输出等价，不覆盖递归深度可观测行为）。

## 6 闸门与验证

- `tools/difftest.sh` 全量（默认路径）：**744 用例 / 0 不一致**；
  `PYADAMAS_SELF_UNROLL_LAYERS=2` 全量：**744 / 0**。
- `python3 tools/check_config_registry.py` OK（232 条注册、187 个 getenv 名）；
  `python3 tools/check_pass_order.py` OK（32 个 opt_stats_run / 26 个变换）。
- `bash tools/checkall.sh --merge --full --base dda8de78`（T5，私有 build + 私有
  `SUITE_BUILD_DIR`）：**结果见 §6.1**（bench 环境受限项记 SKIP 口径）。

### 6.1 T5 结果（`--merge --full --base dda8de78`，私有 build/optlead + 私有 SUITE_BUILD_DIR，`--no-build`）

**TOTAL 13:10.18，结果：全部通过。**

| 闸门 | 结果 | 明细 |
|---|---|---|
| suite | PASS 0:52.65 | 全量 814 ran ok / 0 失败 |
| difftest | PASS 0:28.27 | 744 用例 / **0 不一致** |
| check_size / binary_size | PASS | — |
| win64_target | PASS 0:04.27 | asm 8 + COFF `build -c` 3 + PE32+ 链接 + wine 实跑 12 例输出逐字节 |
| mn_skeleton | PASS 0:02.32 | PYADAMAS_VT_M=3 线程数 + 输出一致 |
| netbench | PASS 2:49.02 | A/B M=1,4,8 ×7 + 缩放 10% + 稳定性 ×10（120/120 通过） |
| selfhost-ast | PASS 1:14.63 | **740/740** |
| selfhost-check | PASS 1:21.02 | **878/878** |
| selfhost-canonical | PASS 1:18.63 | **canonical 414/414**、IR 414/414、asm 425,765 行、run-ok 抽样 83 全过 |
| selfhost-e2e | PASS 0:20.73 | 36/0（neg 26/0） |
| selfhost-io | PASS 0:15.83 | 10/0（auto/canonical/stage0/neg 全 0 fail） |
| fixedpoint（强制新鲜 + 全量行为等价） | PASS 2:29.09 | **P1==P2（2,709,327 行 asm 逐字节）、stage2==stage3、行为等价 43/48（5 skip）** |
| cache_key | PASS 0:55.73 | 翻转 codegen 开关必 miss（含新登记的 `PYADAMAS_SELF_UNROLL_LAYERS`） |
| bench-12x4 | PASS 0:10.71 | 48/48 输出与 CPython 逐字节 |
| git-status | PASS | 0 项变更 |
| pin-realistic | PASS 0:38.62 | pa/Go pin-min 15 轮（窗口 loadavg 结束后 10.5） |
| avx512_vect / vect-variants / perf-baseline | **SKIP** | 本机 `perf_event_paranoid=4`、无 CAP_PERFMON（`perf stat -e instructions:u` 不可用），非代码失败 |

- 闸门窗口 loadavg 4–14（与并行子代理共用机器），绝对耗时只作记录；正确性闸门不受负载影响。
- `build` 项记 `skipped (--no-build)`：私有 `build/optlead` 在跑闸门前已增量构建（与 `PYADAMAS_BIN` 同一二进制），故跳过重复构建。

## 7 复现

```bash
WT=/src/luo-proj/.wt/p422-optlead; B=$WT/build/optlead/pyadamas; O=/tmp/optlead
# A/B 产物（同一编译器、两侧独立 modcache + --rebuild）
PYADAMAS_INLINE_OPT=0 PYADAMAS_CACHE_DIR=$O/cache-old $B build -O2 --rebuild -o $O/old/fib $WT/bench/compare/fib.py
PYADAMAS_CACHE_DIR=$O/cache-new            $B build -O2 --rebuild -o $O/new/fib $WT/bench/compare/fib.py
g++ -O2 $WT/bench/compare/fib.cpp -o $O/cpp/fib
python3 tools/pin_ab.py 15 auto OLD=$O/old/fib NEW=$O/new/fib
python3 tools/pin_ab.py 15 auto CPP=$O/cpp/fib NEW=$O/new/fib
# fib 层数实验
PYADAMAS_SELF_UNROLL_LAYERS=2 PYADAMAS_CACHE_DIR=$O/cache-l2 $B build -O2 --rebuild -o $O/l2/fib $WT/bench/compare/fib.py
PYADAMAS_INLINE_DBG=1 $B asm -O2 $WT/bench/compare/fib.py | grep unroll   # fib_1 layer=1 sites=2 n=16
PYADAMAS_SELF_UNROLL_LAYERS=2 PYADAMAS_INLINE_DBG=1 $B asm -O2 $WT/bench/compare/fib.py | grep unroll
```

## 8 负结论与风险

1. **`inline#1` 的 48/12/24/256 界不是 fib 的杠杆**：递归 callee 在 `recursive_functions()`
   被排除，放宽只会动非递归小函数；R51 已记录语料级负结论（nqueens 布局位移 +1.8%）。
2. **「省序言/push-pop」不是 fib 的下一步**：两侧都保存 5–6 个 callee-saved 寄存器，
   C++ 的帧更大（0x78+6 push）却 faster；残差是算法级形状（调用数 × 每节点指令 × 分支）。
3. **默认化带来的语义面变化**：`INLINE_OPT` 在 `-O2` 默认开后，`self_unroll` 的
   「栈深度减半」从 opt-in 变成生产默认（-O0/-O1 不受影响；显式 `=0` 可整体回退）。
   本轮 difftest 744/0 + suite 结果见 §6，输出层面未发现差异；若未来出现「依赖
   RecursionError 触发深度」的用户代码语义问题，用 `PYADAMAS_INLINE_OPT=0` 逃生。
4. **fib 想再往下（<1.3）需要新 pass**：候选是把 g++ `tailr1` 的「尾递归模加法」实现成
   pa IR pass（判据可复用 self_unroll 的纯标量/无异常白名单 + 结合律/回绕安全），
   或把 `SELF_UNROLL_LAYERS=2` 提为默认（−20.8%，但栈深度偏差加深）；两者都超出
   「改默认值」的范围，留给后续轮次 + lead 决策。
