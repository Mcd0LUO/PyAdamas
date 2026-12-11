# 89 — R38/qsim14：queue_sim 布局敏感度的定量归因与布局/前端方向的负结论（2026-12-11）

> 主题：queue_sim pa/Go 1.07–1.09 → <1.05（布局/前端系统方向）。
> **结论：布局方向对 queue_sim 没有可用余量**——基线热循环已经落在 JCC-erratum 干净的槽里，
> 64 偏移族上可复现的最好值也只有 −1%（合法偏移内 ≈ 1.00），<1.05 不可达。
> 本轮把「同一份代码平移 0..63 字节，墙钟 1.00→1.30」这个布局彩票**定量归因**成
> Intel JCC erratum（条件分支跨/落在 32B 边界）：64 个偏移样本上线性拟合 **R²=0.97**。
> 同时发现**其它基准**普遍没有 queue_sim 这种「干净基线」：18 例里 10 例的基线有热 taken 越界
> 分支（最多 21.7M 次），是下一轮可收割的真机会（§4.4）。
> 产出可复核工具 `tools/jcc_audit.py` 与配对测量脚本 `tools/pin_ab.py`。
> 剩余 ~6% 差距不在布局：Ir 已与 Go 持平，而 D refs 2.2×（R36 口径），下一步应按
> R36 探针 E1/E2（pending/t 提寄存器、tuple 内联 data 定偏移读）做通用化。

## 0. 口径

- 机器：Intel Xeon Gold 6252（Cascade Lake，model 85 stepping 7），48C/96T；
  测量窗 loadavg 3.9–10.3（§4.4 窗口到 28，并行子代理在跑，故全部结论用**同窗配对**判）。
- 编译器：`build/lead/pyadamas 0.952`（R37 基线 `6f96aac7`），`build -O2`；
  Go 侧 `go1.27.4`。用例 `bench/realistic/queue_sim.py`（N=26000）。
- 测量：`tools/pin_ab.py`——绑核（`taskset`，按 /proc/stat 挑空闲核）、每轮每个二进制各跑一次、
  轮内顺序轮转 + 奇数轮反转（ABBA）；报 min/median 与**逐轮配对比值中位**。
  每轮约 33 ms，61 轮 ≈ 4 s。A/A 自检（同二进制复制两份）配对中位 1.002、p25–p75 0.999–1.007。
- 指令/分支侧：`valgrind --tool=callgrind --branch-sim=yes --dump-instr=yes --collect-jumps=yes`
  （Ir/Bc/Bcm 与逐分支 jcnd taken/exec）；反汇编用 `objdump -d`。

## 1. 现状与 ALIGN_LOOPBODY 的贡献

同窗（31 轮，绑核 94）配对：

| 候选 | min | median | 相对基线（配对中位） |
|---|---|---|---|
| PyAdamas（默认，ALIGN_LOOPBODY 开） | 32.73 ms | 33.68 ms | — |
| PyAdamas（`PYADAMAS_ALIGN_LOOPBODY=0`） | 34.26 ms | 34.66 ms | **+3.1%**（min +4.7%） |
| Go | 30.81 ms | 31.03 ms | pa/Go **1.062（min）/1.085（med）** |

即 R36 的对齐机制在当前树仍贡献 −3~−4.7%；基线 queue_sim 的 pa/Go 在 1.07–1.09（与 lead 口径一致）。
生成码热点：外层 `for t` 循环头 `0x5080`（64B 边界，`.p2align 4` 前是 5 字节 nop）；
`simulate` self 230.3M Ir、`pa_list_self_suffix` 58.1M、`pa_rc_dec_heap_slice_fast` 68M（R25/R36）。

## 2. 关键发现：布局彩票 = JCC erratum，R²=0.97

**探针**：取 `pyadamas asm` 产出的 `mod.s`，在 ALIGN_LOOPBODY 的 `.p2align 4`（外层循环头之前）
后插入 K 字节 `0x90`（K=0..63），`as --64 -c` + 与 lead 相同的 `ld` 命令行重链（`rt.o` 相同），
输出逐字节一致（1742000）。64 个二进制按轮轮转配对测 11–13 轮（两个独立窗口，绑核 93/80，
两次的中位比值逐点接近：最大差 0.8%）。按 K 分组（med/base；base = K=0）：

```
K :  0    1    2    3    4    5    6    7    8    9   10   11   12   13   14   15
    1.00 1.02 1.07 1.07 1.25 1.24 1.15 1.10 1.17 1.18 1.21 1.22 1.19 1.26 1.27 1.17
K : 16   17   18   19   20   21   22   23   24   25   26   27   28   29   30   31
    1.16 1.29 1.29 1.21 1.02 1.09 1.09 1.04 1.06 1.08 1.05 1.00 1.00 1.00 0.99 0.99
K : 32   33   34   35   36   37   38   39   40   41   42   43   44   45   46   47
    0.99 1.02 1.07 1.01 1.24 1.26 1.04 1.10 1.20 1.19 1.23 1.23 1.19 1.19 1.21 1.21
K : 48   49   50   51   52   53   54   55   56   57   58   59   60   61   62   63
    1.21 1.30 1.30 1.18 1.11 1.13 1.13 1.09 1.07 1.09 1.07 1.03 1.02 1.02 1.01 1.01
```

**模型**：对 `simulate`/`pa_list_self_suffix` 里全部 35 个条件分支，判别「平移 K 后该分支是否
跨越 32B 边界、或恰好结束在 32B 边界」（JCC erratum 的软件判据；指令长度取自 objdump），得到
64×35 的 0/1 特征矩阵；对 64 个墙钟比值做**非负最小二乘**，R²=**0.9707**。
把「macro-fused cmp/test+jcc 对」也作为特征（融合对同样受 32B 边界约束，§4.1 的 as 缓解正是
按这个口径补填充）后 72 个特征、R²=**0.9821** —— 融合对是真实存在的第二解释项，量级小于 jcc 本身。
下表是 jcc-only 模型的系数（加 fused 特征后主项被分摊，排序不变）：

| 分支地址 | 指令 | 权重（≈该分支每次越界执行的墙钟代价） | 执行数 / taken |
|---|---|---|---|
| `0x525a` | `jle`（simulate 内层循环后 head<=0 判定） | 0.188 | 5.20M / 4.21M |
| `0x50cd` | `jne`（append 快路径 gc_need_check 守卫） | 0.187 | 1.74M / 1.8k |
| `0x5273` | `jl`（外层 `for t` 回边） | 0.115 | 5.20M / 5.17M |
| `0x1ffe7` | `jb`（`pa_list_self_suffix` 入口区间守卫） | 0.074 | 0.99M / ~1k |
| `0x50ec` | `je`（append 快路径 diag 守卫） | 0.072 | 1.74M / 3 |
| `0x5092` | `ja`（`t % 3 == 0` 判定的融合分支） | 0.055 | 5.17M / 3.46M |

即：**同一段代码、只改 1 字节地址，最多差 30%，其中 97% 由「哪些热条件分支落在 32B 坏位置」解释**。
这同时解释了 R25/R26 反复遇到的「Ir 降了墙钟不降、同一份代码家族 ±5–15%」现象。
注意 penalty 与 **taken** 次数绑定（上表权重大的都是高频 taken 的分支；`0x50da` 这类
「恰好结束在 32B 边界但从不 taken（exec 1.74M / taken 3）」的坏位置实测无罚，见 §4.1）。

## 3. 基线已经是干净的槽：布局没有余量

用 callgrind 采基线全部执行次数后跑 `tools/jcc_audit.py --profile`（判据 = 条件分支跨/落在 32B
**且 taken 达阈值**）：全程序 58.07M 条件分支、6,639 个静态条件分支、909 个静态越界，但
**「热（exec≥1e5 且 taken≥1e4）越界分支」= 0**。唯一 hot 越界是
`pa_list_self_suffix` 的 `0x2001c  jg`（exec 988k、taken 仅 1,313，且模型权重≈0 → 不构成罚）。

所以对 queue_sim：**61 个合法偏移里最好成绩 = K=32 的 0.989**（还有 K=30/31、59–63 在 0.99–1.03），
即最多再拿 ~1%，且落在模型残差带里。布局方向（对齐/填充/重排）**不可能**把 1.07–1.09 推到 <1.05。

## 4. 机制候选实测

### 4.1 JCC erratum 汇编器全局缓解（`as -mbranches-within-32B-boundaries`）—— 判负（queue_sim）

同一份 mod.s 分别 `as --64 -c` 与 `as --64 -c -mbranches-within-32B-boundaries` 重链：
31 轮配对 **+3.3%**（min +1.7%、median +3.4%）；`-malign-branch-boundary=64` 中性（0.997）。
原因已定位：该选项除了 jcc 还会给 **macro-fused cmp+jcc 对**补填充；queue_sim 的 append 快路径
里 `cmpl $0, pa_diag_rc_on(%rip); jne` 的 jcc 恰好结束在 `0x…e0`（32B 边界），但此分支 taken 只有 3 次
——不构成罚，却被补了 4 字节 `nopw`，把热循环后缀整体位移，落进坏槽（K 扫描里 +4 档为 +25%，
这里只移了循环内后半段，实测 +3.5%）。**全局 as 级缓解是无法区分 taken 的钝器，不能默认开。**

### 4.2 内层 while 循环头对齐（16B/32B/64B）—— 中性

`simulate` 的内层循环（`0x5227`–`0x5254`，47B）整体对齐到 32B/64B（填充点在只被回边命中的
`.Lf1_b12` 前，**不在执行路径上**）：61 轮配对中位 **1.0015**（min 0.9965），p25–p75 0.996–1.006。
内层循环从跨 2 条 64B 行变成占 1 条，墙钟不变 —— 前端行数不是这里的瓶颈。

### 4.3 热路径 no-taken 重排（`t % 3 == 0` 的 then 块移出热路径）—— 有 ~1–2% 潜力，但需要地址反馈

手工改同一份 asm：`ja .Lf1_b6`（热路径 2/3 取，跳过 368B then 块）→ `jbe`（冷路径取），把
then 块整体移到函数尾部，热路径改为 fall-through 落到 join 块（R25 §3.1 的形态）。

| 变体 | 同窗配对（61 轮，绑核 82） | 说明 |
|---|---|---|
| 自然布局（不加 padding） | **+12.6%** | 内层循环及回边整体前移 0x170，命中 32B 坏槽 |
| +19B padding（实测挑出的好偏移） | **−2.1% min / −1.4% med**（配对 0.984） | 该窗口 pa/Go min 1.048、med 1.065 |
| +16B padding（按「移动块尺寸 368≡16 mod 32，抵消回原位相」推的确定性值） | **−1.2% min / −1.3% med**（配对 0.988） | 同窗口 pa/Go min 1.060 |

即 R25 的「热路径无 taken 分支」确有 ~1–2% 潜力（与 R25 当年 asm 探针 −2.2% 一致），
但**收益完全取决于 padded 后的绝对地址**：自然布局会掉进坏槽 +12.6%，而两个「干净」偏移之间
还能差 ~0.7–1%（64B 行二次效应）。要把它变成通用机制，必须实现
**「先汇编→读热循环内分支地址→搜索 δ 使热分支全部避开 32B 坏位置→带 padding 重汇编」**
的两遍管线（asm 文本已有 `.p2align 4` 插入点，δ 选择是纯算术；成本 = 每模块多一次 `as`，
只对含热循环的模块）。本轮未实现：预算是先定量 + 判负，避免交付一个「默认开但靠彩票」的开关。

### 4.4 旁证：其它 10/18 基准的基线并不干净（下一轮的真机会）

对 12 经典基准 + 6 realistic 全部编译后跑 `tools/jcc_audit.py --profile`（阈值 exec≥1e5、taken≥1e4）：
**10 例有热 taken 越界分支**，queue_sim/fib/collatz/… 8 例干净。Top 样本：

| 用例 | 热越界数 | 最重分支（taken 次数） | 所在函数 |
|---|---|---|---|
| obj_dispatch | 1 | 21.76M | `pyadamas_fn_0__pa_main`（`je`） |
| dict_wordfreq | 16 | 4.80M | `pyadamas_fn_0__pa_main`（`je`） |
| rec_memo | 10 | 4.68M | `pa_dict_set`（`js`） |
| sort_struct | 5 | 4.80M | `bin_ins_keys`（`jne`） |
| nqueens | 1 | 856k | `pyadamas_fn_3place_1_ng`（`je`） |
| fannkuch | 1 | 222k | `pyadamas_fn_1fannkuch_1`（`jge`） |

快速验证「这些越界是否真花钱」：对 4 例做「同一份 mod.s + 全局 as 缓解 + 相同 ld」配对（21 轮，
**该窗口 loadavg 23–28，只得当量级**）：sort_struct **配对 0.983**（p25–p75 0.979–0.987，最可信）、
dict_wordfreq 0.987（0.965–1.020）、rec_memo 0.996（0.964–0.998）、obj_dispatch 0.861（0.817–0.993，
抖动大，min 0.993）。方向与审计一致：**越界修复对其它基准是真收益**；对 queue_sim 则是 §4.1 的负收益。
这说明正确的做法是**按热循环做 targeted δ**（§4.3 的两遍管线），而不是全局 as 开关。

## 5. 结论与下一步配方

1. **queue_sim <1.05 在布局方向不可达**：基线热 taken 分支 JCC 干净，61 偏移内最好 −1%；<1.05 需要
   ~3.5%（当前 1.07–1.09），只能来自指令/数据面。
2. **R36「布局是主因」的表述需修正**：布局敏感度确实是 JCC erratum（可定量、可规避），
   但 queue_sim 的**基线恰好已经在干净槽**，所以这条路径对 queue_sim 已无余量；对其它基准
   它是**回归哨兵**：任何布局/对齐改动后跑 `tools/jcc_audit.py --profile` 确认「热 taken 越界=0」。
3. **下一步（按预期收益排序）**：①R36 的 asm 探针 E1+E2 通用化（pending/data 指针与 t 提寄存器、
   tuple 内联 data 定偏移读；探针族均值 −3%，正好够 1.06→1.03 量级）；②R25 §4 的
   `t % 3` / `t % 7` 魔数常量与 loop-invariant 提升；③布局方向若继续：做 §4.3 的两遍 δ 管线，
   先收割 §4.4 的 obj_dispatch/dict_wordfreq/rec_memo/sort_struct（它是布局改动的**安全前提**，
   也是这 10 例的独立收益来源）。
4. 未做默认开改动：本轮没有可默认化的新开关（全局 as 缓解 −3.3%、内层对齐 ±0、重排需要地址反馈），
   故不动 registry/缓存键。

## 6. 工具

- `python3 tools/jcc_audit.py <exe> [--profile] [--min-exec N] [--min-taken N] [--align 32|64] [--json]`
  —— 热条件分支 32B/64B 越界审计；`--profile` 内部跑 callgrind 采执行次数；退出码 1 = 有热越界。
  `--suggest LO HI` 可在给定地址区间上做「入口 padding δ」搜索（需要剖面）。
- `python3 tools/pin_ab.py <轮数> <cpu|auto> BASE=/path A=/path ...` —— 已编译二进制的配对 pin-min
  A/B（只认配对比值中位；p25–p75 覆盖 1.0 即噪声）。

复现核心结论：

```bash
# 1) 基线 + Go
build/lead/pyadamas build -O2 bench/realistic/queue_sim.py -o /tmp/qs_base
go build -o /tmp/qs_go bench/realistic/queue_sim.go
python3 tools/pin_ab.py 61 auto BASE=/tmp/qs_base GO=/tmp/qs_go
# 2) 热分支审计（期望：条件分支 6639、热越界 0）
python3 tools/jcc_audit.py /tmp/qs_base --profile
# 3) 偏移族（方法）：从 modcache 取 <hash>/mod.s，在「外层循环头前 .p2align 4」后插
#    `.space K,0x90`（K=0..63），逐份 as --64 -c + 与基线相同的 ld 命令行重链，再 pin_ab 轮转
#    测量（本轮两个独立窗口，13/11 轮，K=0 中位比值表见 §2）。
```

## 7. 未验证 / 风险

- 全部墙钟来自共享机（loadavg 3.9–28），单窗口点数 11–61 轮；§4.3 的 −1.2%/−2.1% 在两个窗口
  间有过 0.7% 漂移，方向一致但幅度只能当量级；§4.4 的 obj_dispatch 窗口高负载，只能当方向证据。
- JCC 模型只在 queue_sim 上拟合（35 个分支特征、64 样本）；未在 12+realistic 上做泛化拟合，
  「32B 越界 ⇒ 处罚」的因果结论依赖 Intel 文档与本机 Cascade Lake，换机器（非受影响 CPU）应失效。
- 未跑 12 基准/realistic 全量 A/B：本轮无候选机制可默认开（三个候选已分别判负/中性/需反馈），
  按 AGENTS.md 不制造无据的默认开关。
- 本轮**零编译器/运行期源码改动**（仅 tools/ + docs/），故不触发生成代码/运行期，未跑 build/difftest/ASan；
  `build/qsim14` 私有构建（worktree 内，未碰 `build/lead`）仅用于确认基线可构建。
