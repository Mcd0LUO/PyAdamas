# 168 — R73 G3 性能门实测审计：自举 -O2 vs C++ stage0 -O2（2026-12-13）

> 任务：为**默认切换门 G3（性能）**出一份可决策的实测审计——不改编译器行为，只测 + 归因。
> 基线：master `58853a2f`（R73 末）；工作树 `/src/luo-proj/.wt/r73-perf-audit`（分支 `r73-perf-audit`）。
> 被测产物：`build/selfhost-switch/artifacts/`（R73 夜构建；manifest head `e38afdfa`，与 `58853a2f` 的差异仅 tools/docs 4 文件，编译链等价）。
> 口径：除非标注「引用」，本文数字均为本树实跑（命令见 §7）；墙钟用 `bench/pinbench.py` pin-min（绑核 + ABBA 交替 + 7 轮取 min/median），共享机 loadavg 逐窗口记录。相关：[162 R71 切换计划](162-r71-selfhost-switch-plan.md)、[164 R72 切换工程](164-r72-selfhost-switch.md)、[165 回退矩阵](165-r72-fallback-matrix.md)、[167 R72 结果](167-r72-results.md)、[135 R60 pa-o2-e2e](135-r60-pa-o2-e2e.md)。

## 0. 结论（先看这个）

1. **G3 仍未达，两条分支都不满足。** ① asm 逐字节分支：12 基准里 seed -O2 asm 与 stage0 **生产 -O2** 逐字节 **0/12**；与 stage0 **契约 env**（M4 参考口径）**3/12**（collatz/fib/mandelbrot）。② 比值分支：**wrapper 当前交付面**（12 例、含自动回退）中位 **1.01×**、最差 **1.71×**（mandelbrot）——中位只因 **9/12 回退**才达标，最差超 ≤1.10；**自举 -O2 产物不经回退/门控**（结构性口径）可测 8 例中位 **1.49×**、最差 **4.15×**（nbody）。
2. **差距的两大来源（本轮新增实测，修正了「向量化重」的模糊归因）**：
   - **VECT 未移植**：pa 后端对 matmul/nbody/spectral_norm 的 -O2 **没有发出与契约 env 等价的向量化代码**（墙钟与「stage0 关 VECT」重合：慢 **3.47× / 4.17× / 2.53×**）。这三例同时是 asm 失配主因（asm 行 1831 vs 1959、9671 vs 11026、2449 vs 3103）。
   - **RA 未移植**：fib/mandelbrot 的 asm 在契约 env 下**逐字节相同（门通过、当前已在交付）**，但墙钟比生产 -O2 慢 **1.26× / 1.71×**；stage0 只关 RA 即复现（慢 1.23× / 1.69×）。这是「**M4 99.1%（契约口径）≠ 生产性能**」的直接证据：契约 env 关 RA，而 pa 没有移植生产 RA。
   - 其余后端开关（IDX_FAST/LEN_CMP/INT_TESTFUSE/FWD 等）只有 1.0–1.2× 量级（nqueens 1.06–1.10、binary_trees 1.20–1.32，且后者当前回退）。
3. **回退/门控的成本发生在编译期，不在运行期**：12 基准 wrapper 编译 1.81–3.28×（中位 **2.31×**）stage0；tests/run 最大 10 例 1.39–3.62×（中位 **1.90×**）；tests/run 全量 765 例（16 路并行）中位 **2.0×**、p95 **4×**（+617ms）。运行期回退例与 stage0 **同二进制**（比值 0.99–1.01，噪声内）。**「默认切换」当前是用编译时间换零运行期收益**。
4. **回退率（-O2 默认档）**：bench 12/12 中 **9 例回退（75%）**；tests/run 765 例中 **600 例回退（78.4%）**、自举接管 **167（21.8%）**。回退触发构成：seed 拒绝/不支持 **357**（-O2 口径，含 16 例 asm.py 错误）、**门不一致 192**、链接失败 **51**。被浪费的 seed 尝试对**大程序**可达 ~0.43s/例（`380_statistics`：seed 接受但门不一致，wrapper 739ms vs stage0 245ms）。
5. **「G3 ≤1.10 还需哪些后端优化」排序（R74）**：**① 移植 RA（线性扫描 + caller-saved）**——唯一能修掉当前交付里超阈值的 fib/mandelbrot（1.26/1.71→~1.0）；**② 移植 VECT（benchmark 形状的通用循环向量化）**——matmul/nbody/spectral 3.37/4.15/2.97→~1.0，并把 3/12 asm 失配变通过；**③ 修 nqueens 的 pa -O2 SIGSEGV + asm parity**（正确性硬门，不是性能项）；④ 其余 peephole（IDX/LEN/FWD，≤1.2×，且都落在回退例上）最低优先；⑤ 编译期门控成本另立工程项（缓存/降频），否则默认切换会带来 2–3× 编译回归。
6. **建议修订 G3 口径（R74 拍板）**：把「asm 同 stage0 -O2（契约 env）」与「生产性能」拆开：**G3-asm**（vs 生产 -O2 逐字节）、**G3-runtime**（wrapper 交付面中位/最差 ≤1.10）、**G3-structural**（自举 -O2 不经门/回退，中位/最差 ≤1.10）、**G3-compile**（编译墙钟 ≤1.5×）。当前 G3-runtime 最差 1.71、G3-structural 1.49/4.15、G3-compile 2.31 全部未达；nqueens 自举 -O2 崩溃应作为一票否决的硬门。

## 1. 口径与环境

| 项 | 值 |
|---|---|
| 机器 | 48 逻辑核 Linux x86-64（共享机，多轨并行）；pin 核每窗口由 `pinbench.pick_cpu('auto')` 选 |
| 树 | `/src/luo-proj/.wt/r73-perf-audit`，base `58853a2f`；只新增本文件 + `docs/index.md` 入口（不改编译器/runtime/selfhost/bench） |
| stage0（C++） | `build/selfhost-switch/artifacts/bin/pyadamas-stage0`：`pyadamas 0.952`，10,720,080B，sha256 前缀 `5902db5b…`（= `build/lead/pyadamas` 副本） |
| seed（自举） | `…/artifacts/bin/pyadamas-selfhost`：21,691,416B，sha256 前缀 `a481273c…`（stage0 -O2 编 L5 83,273 行） |
| wrapper | `…/artifacts/bin/pyadamas`：15,530B，sha256 前缀 `2ca3c14e…`（自举优先 + 等价性闸 + 自动回退） |
| rt.o | `…/artifacts/bin/rt.o` 1,830,632B sha 前缀 `dad3aa53…`；as GNU 2.46 / cc 15.2.0 / g++ 15.2.0 |
| asm 参考 | `stage0 asm -O2`：生产默认 env；契约 env = `PYADAMAS_NO_RA=1` + FWD/SLOT_FWD/FWD_GLOBAL/CALL_LEA/INT_TESTFUSE/STG_FWD/LEN_CMP/IDX_FAST/RA_SLOTALIAS/EXIT_DEC_ELIDE/I2S_RANGE=0 + STR_INT_INLINE=1（与 wrapper 门、`tools/pa_o2_e2e.py` CONTRACT_ENV 同集，**VECT 不关**） |
| 测量窗口 loadavg（1m/5m/15m） | pa_o2_e2e bench：5.85/5.76/5.76（pin cpu 94）· wrapper/ablation：5.55/5.58/5.69（cpu 87）· seed 比值复测：6.68/5.96/5.82（cpu 95）· 最终三向同窗：8.58/8.06/6.68（cpu 95）· tests/run 大例：6.27/5.81/5.77（cpu 94）· 全量编译扫描：6.81/6.03/5.84 → 13.09/8.63/6.79（16 路并行） |
| 软件口径 | 本文「比值」默认 = 候选 / **stage0 生产 -O2** 墙钟（<1 更快）；另给「/g++ -O2」对照以承接 162 号口径 |

两个口径必须分开（本文全部按此报告）：

- **wrapper 交付面**：用户实际拿到的 `pyadamas build -O2`（自举路径或自动回退）。这是产品门 G3 的直接输入。
- **结构性（ungated seed）**：seed `canonical --opt-level=2` 产物直接链接运行、不经门/回退。这是「自举编译器 -O2 成熟度」口径；G3 的长期目标应是它 ≤1.10，否则一旦覆盖提升、回退减少，用户面就会退化。

## 2. 12 基准主表（同窗口 pin-min 7 轮 min；nqueens 的 seed 变体崩溃掉出 measure_case，取 5 轮窗口值）

| 基准 | wrapper 路径 | seed -O2 接受 | asm==st0 生产 | asm==st0 契约(门) | stage0 -O2 ms | seed -O2 ms | seed/st0 | wrapper/st0 | 输出==CPython |
|---|---|---|---|---|---|---|---|---|---|
| binary_trees | 回退 | 拒绝 | - | - | 3.32 | - | - | 1.06* | 是 |
| collatz | 自举 | 是 | 否 | 是 | 13.10 | 13.24 | 1.01 | 1.01 | 是 |
| fannkuch | 回退 | 拒绝 | - | - | 4.97 | - | - | 1.00 | 是 |
| fasta | 回退 | 是 | 否 | 否 | 3.44 | 3.84 | 1.12 | 0.99 | 是 |
| fib | 自举 | 是 | 否 | 是 | 10.69 | 13.51 | **1.26** | **1.26** | 是 |
| mandelbrot | 自举 | 是 | 否 | 是 | 11.21 | 19.19 | **1.71** | **1.71** | 是 |
| matmul | 回退 | 是 | 否 | 否 | 3.90 | 13.13 | **3.37** | 1.01 | 是 |
| nbody | 回退 | 是 | 否 | 否 | 7.91 | 32.87 | **4.15** | 0.99 | 是 |
| nqueens | 回退 | 是 | 否 | 否 | 39.39 | 崩溃 | 崩溃 | 1.00 | 是 |
| sieve | 回退 | 是 | 否 | 否 | 5.68 | 6.72 | 1.18 | 0.99 | 是 |
| spectral_norm | 回退 | 是 | 否 | 否 | 13.34 | 39.58 | **2.97** | 1.00 | 是 |
| wordfreq | 回退 | 拒绝 | - | - | 13.72 | - | - | 1.01 | 是 |

注：`*` binary_trees 是回退例（wrapper 与 stage0 同二进制），1.06 是 3.3ms 量级的测量噪声；回退例的理论比值=1.00。

读法：

- **wrapper 当前交付**：9/12 回退（= stage0 产物，运行期 1.00×）；3/12 走自举（collatz 1.01、fib 1.26、mandelbrot 1.71）。按 12 例算 **中位 1.01× / 最差 1.71×**；只看 3 个自举接管例 **中位 1.26× / 最差 1.71×**。
- **结构性（ungated seed）**：可测 8 例 = 1.01/1.12/1.18/1.26/1.71/2.97/3.37/4.15，**中位 1.49× / 最差 4.15×**。另有 2 个硬失败：**nqueens 自举 -O2 二进制运行 rc=139（SIGSEGV）**；**wordfreq -O2 asm fail-closed**（`asm.py: error: unsupported call.rt: pa_dict_bump`）。seed -O2 **接受 9/12**（binary_trees/fannkuch/wordfreq 失败），**可运行 8/12**。
- **asm 分支**：与 stage0 **生产 -O2** 逐字节 **0/9**（可测接受集，且 0/12 含拒绝例）；与**契约 env** 逐字节 **3/9**（collatz/fib/mandelbrot），与 R71 的「3/12」一致。契约失配例的 asm 行数：matmul 1831 vs 1959、nbody 9671 vs 11026、spectral 2449 vs 3103、nqueens 1838 vs 2749、sieve 1032 vs 1215、fasta 1352 vs 1355。
- **代理校验**：`tools/pa_o2_e2e.py` 现场构建的 pa（stage0 -O1 编 manifest 编译器）与 seed 的 -O2 asm **9/9 逐字节相同**，故 §2/§3 可以用该工具做主表、用 seed 直接复测做交叉校验。
- **与 162 号（g++ 分母）对齐**：8 个可测例 pa -O2 / g++ -O2 = 1.02/1.12/1.19/1.22/1.66/2.74/2.78/3.66，中位 **1.44×**、最差 **3.66×**（162 号记 1.45/3.69）→ 基准面相对 R71 未退化；与 stage0 分母的差来自「stage0 -O2 本身快于 g++ -O2」（8 例中位 0.95×）。
- **输出正确性**：12/12 基准 **wrapper 输出 == stage0 输出 == CPython**（本审计口径；wrapper 回退例即 stage0 二进制，自举例 stdout 也一致）。

## 3. 逐基准归因：后端开关消融（stage0 -O2 单开关/单组关闭 vs 生产 -O2）

方法：对每个基准用 stage0 编译 6 个变体，同一 pin-min 窗口内与生产 -O2 交替测量 5 轮。表内 = **关闭该开关后的墙钟 / 生产 -O2 墙钟**（>1 表示该组对生产性能越重要；<1 为噪声）。`契约env全关` = 12 个开关全关（= M4/门参考 env）。

| 基准 | 生产 -O2 ms | 契约env全关 | NO_RA=1 | VECT=0 | FWD组=0 | IDX组=0 | MISC=0 |
|---|---|---|---|---|---|---|---|
| binary_trees | 3.13 | 1.32 | 1.11 | 0.98 | 1.20 | 1.04 | 1.03 |
| collatz | 13.35 | 0.98 | 1.13 | 0.99 | 0.99 | 0.99 | 1.00 |
| fannkuch | 5.06 | 1.08 | 1.03 | 1.05 | 1.01 | 1.05 | 1.01 |
| fasta | 4.30 | 1.05 | 1.08 | 1.07 | 0.91 | 0.97 | 0.91 |
| fib | 10.75 | **1.23** | **1.23** | 1.00 | 1.00 | 1.00 | 0.96 |
| mandelbrot | 11.29 | **1.68** | **1.69** | **1.68** | 0.99 | 1.00 | 1.00 |
| matmul | 3.88 | 1.03 | 1.02 | **3.47** | 1.02 | 1.01 | 1.01 |
| nbody | 7.80 | 1.00 | 1.01 | **4.17** | 1.00 | 1.01 | 1.00 |
| nqueens | 39.55 | 1.10 | 1.06 | 1.00 | 1.03 | 1.06 | 1.00 |
| sieve | 5.54 | 0.97 | 0.99 | 1.06 | 0.98 | 0.99 | 0.99 |
| spectral_norm | 13.51 | 0.99 | 1.00 | **2.53** | 1.00 | 1.00 | 0.99 |
| wordfreq | 13.92 | 1.00 | 1.00 | 1.00 | 1.00 | 0.99 | 0.99 |

分组：`NO_RA`=线性扫描寄存器分配关；`VECT`=通用循环向量化关；`FWD组`=FWD_TEMP/SLOT_FWD/FWD_GLOBAL/CALL_LEA/STG_FWD/RA_SLOTALIAS 全关；`IDX组`=IDX_FAST/LEN_CMP/INT_TESTFUSE 全关；`MISC`=EXIT_DEC_ELIDE/I2S_RANGE 关（STR_INT_INLINE 不在消融内）。

归因结论：

1. **VECT 是 matmul/nbody/spectral_norm 的唯一主因**：关 VECT 慢 3.47/4.17/2.53×，而契约 env（VECT 开、RA 关）与生产几乎同速（1.03/1.00/0.99）。pa 对这三例的 -O2 asm 缺向量化 → 这是「M4 剩余缺口」在 12 基准上的直接体现（与 [159 VECT 预算](159-r69-vect-budget.md) 一致：模板 A 只覆盖 3 个 canonical 例，benchmark 形状未覆盖）。
2. **RA 是 fib/mandelbrot 的主因，且这两例门已通过**：契约 env 全关 1.23/1.68，NO_RA 单关 1.23/1.69，VECT=0 对 fib 无影响。也就是说：**当前交付的自举产物 = 契约 env 产物，缺的就是生产 RA**；mandelbrot 的 VECT=0 也慢 1.68×，说明它的向量化形态 pa 已复刻（asm 逐字节），只是缺 RA 后向量化循环的寄存器压力吃不消。→ **先修 RA 能立刻把 mandelbrot 拉回 ~1.0**。
3. **其余开关 ≤1.2×**：nqueens 契约/NO_RA/IDX 各 1.06–1.10（且当前回退）；binary_trees FWD 1.20、契约 1.32（当前回退，且 pa 拒绝编译）；collatz/sieve/wordfreq 全在噪声内。
4. **`--hybrid` 列的读法修正**：`tools/pa_o2_e2e.py --hybrid` 的 hyb = 契约 env + `VECT=0`，现在它 ≈ pa2（差 <5%），容易被误读成「pa 发射质量差」。实际主因是 **VECT 没发**；归因请用本节的单开关消融（§7.3）。

## 4. 用户程序（tests/run 大例）端到端与回退成本

### 4.1 tests/run 最大 10 例（按行数；默认 env、-O2；编译 3 次中位，运行 pin-min 5 轮）

| 用例 | wrapper 路径 | wrapper 编译 ms | stage0 编译 ms | 编译倍数 | 运行 wrapper/s2 ms | wrapper/s2 输出一致 |
|---|---|---|---|---|---|---|
| 403_decimal | 回退 | 409.6 | 289.3 | 1.42 | 5.76 / 5.75 | 是 |
| 361_tarfile_memory | 回退 | 742.8 | 459.0 | 1.62 | 4.27 / 3.96 | 是 |
| 380_statistics | 回退 | 740.5 | 241.8 | **3.06** | 3.81 / 3.46 | 是 |
| vect_stride_scatter | 回退 | 397.4 | 109.7 | **3.62** | 3.14 / 3.10 | 是 |
| 344_vect | 回退 | 272.0 | 162.4 | 1.67 | 3.40 / 3.33 | 是 |
| 473_vect_jvec_edges | 回退 | 377.5 | 120.2 | 3.14 | 3.14 / 2.83 | 是 |
| 471_vect_intdiv_edges | 回退 | 415.6 | 129.6 | 3.21 | 2.73 / 2.66 | 是 |
| exc_direct_shapes | 回退 | 216.4 | 123.2 | 1.76 | 3.21 / 3.16 | 是 |
| 232_json_hard | 回退 | 242.9 | 119.6 | 2.03 | 3.30 / 3.02 | 是 |
| 360_tarfile_tarinfo | 回退 | 557.0 | 400.8 | 1.39 | 3.84 / 3.62 | 是 |

**10/10 全部回退**：运行期与 stage0 同二进制（比值 1.00–1.08，噪声内），**端到端差异全部在编译期（1.39–3.62×）**。最大例 `380_statistics` 的额外 ~0.50s 来自「seed canonical 接受但门不一致」的完整 seed 尝试（seed 发射 428ms）——这是回退成本上界（[165](165-r72-fallback-matrix.md) 的 median 20–25ms 只覆盖小例/早退拒绝）。

### 4.2 tests/run 全量 765 例编译扫描（-O2 默认档，16 路并行）

| 指标 | 值 |
|---|---|
| 分母 | 765（767 例中 2 例 stage0 自身 -O2 build 失败：`340_exc_class_value`/`341_io_stringio`，与 165 号记录的 3 例 skip 同源，剔除） |
| wrapper 成功 | 765/765（回退后均成功） |
| 自举接管 | **167（21.8%）** |
| 回退 | **600（78.4%）**：seed 拒绝/不支持 357 + 门不一致 192 + 链接失败 51 |
| 编译耗时 wrapper/stage0（每例） | 中位 **2.0×**（+163ms）、p90 3×（+447ms）、p95 4×（+617ms）、max 16×（+2963ms，`path_dynamic_receiver` 1254→2016ms） |
| └ 回退组 | 中位 2×（+123ms）、p95 3×（+452ms） |
| └ 自举组 | 中位 **3×**（+243ms）、p95 4×（+705ms） |
| 合计浪费 | 765 例合计 +171.2s（约 224ms/例；16 路并行下墙钟约 +11s） |

注意：本扫描 16 路并行，绝对 ms 偏大；**倍数是每例 wrapper/stage0 同窗口比值**，可作成本量级。自举路径贵在「seed 发射 + 门参考 stage0 asm + as/cc」三段；回退路径贵在「失败的 seed 尝试 + stage0 完整 build」。

### 4.3 现有工具交叉校验（`tools/quickbench.sh`，bench/realistic）

`PYADAMAS_BIN` 指向 wrapper / stage0 各跑 7 次：`queue_sim` **49ms vs 46ms**、`str_build` **59ms vs 59ms**，输出逐字节相同（两例均回退；运行期无差异，编译期 wrapper 更慢，与 §4.1 同结论）。

## 5. G3 判定与「≤1.10 还需什么」

### 5.1 判定（对照 162 §4 的 G3 原文）

| 分支 | 162 原文 | 本轮实测 | 判定 |
|---|---|---|---|
| asm 逐字节 | 12 基准 asm 同 stage0 -O2（**契约 env**） | 契约 env **3/12**；生产 env **0/12** | 未达 |
| 比值 | pa -O2/C++ -O2 ≤1.10（建议阈值；R71 中位 1.45/最差 3.69，g++ 分母） | wrapper 交付面 中位 **1.01×** / 最差 **1.71×**；ungated seed 中位 **1.49×** / 最差 **4.15×**；g++ 分母复现 1.44/3.66 | 未达（最差超阈；中位靠 75% 回退） |

**结论：G3 不通过。** 且注意「wrapper 中位 1.01」不是自举性能达标，而是 G2 覆盖不足（78.4% 回退）把运行期差异盖住了；随 M4/覆盖提升，若不先补 RA/VECT，用户面会单调退化到 ungated 的 1.49/4.15。

### 5.2 「G3 ≤1.10」的排序清单（收益来自本轮实测；工作量为粗估）

| 排序 | 后端优化 | 实测收益（本审计依据） | 解锁 | 工作量粗估 |
|---|---|---|---|---|
| 1 | **RA：线性扫描 + caller-saved 池** | fib 1.26→~1.00、mandelbrot 1.71→~1.00（契约为 1.23/1.68）；nqueens 1.10→1.00、binary_trees 1.11（FWD 另 1.20） | 当前交付里**唯二超阈值的例**；全部标量基准 | 1–2 轨（4–8h）：C++ `regalloc_scan.cpp` 283 行 + `regalloc_temp.cpp` 的 caller-saved 部分（[140](140-r61-m4-ra.md) 明确未移植）+ pa asm 侧发射；风险=caller-saved/跨块候选/池容量 |
| 2 | **VECT：benchmark 形状的通用循环向量化** | matmul 3.37→~1.03、nbody 4.15→~1.00、spectral_norm 2.97→~0.99（契约 env 已达生产速度）；3/12 asm 失配→通过 | 3 个最差基准 + asm 门覆盖 | 2–4 轨（16–32h）：C++ `vect*.cpp` 整族 7,255 行/24 文件；[159](159-r69-vect-budget.md) 最小子集 ~2,300 行只覆盖 3 个 canonical 例；benchmark 的 int/float map+reduction 模板另算 |
| 3 | **nqueens -O2 正确性 + asm parity** | nqueens seed -O2 **SIGSEGV（rc=139）**；asm 1838 vs 2749 行 | 正确性硬门（G1/G2），非性能收益 ~1.10 | 1–2 轨：M4 剩余 VECT B–F 之外 + 165 号 -O2 新增 P0 5 例（发射/优化语义 bug） |
| 4 | 其余 peephole：IDX_FAST/LEN_CMP/INT_TESTFUSE、FWD 组、EXIT_DEC/I2S | nqueens 1.06、binary_trees 1.20（FWD）；其余 ≤1.05 | 只影响回退例 | 0.5–1 轨；建议并入 1) 一起做，不单独立项 |
| 5 | 编译期门控/回退成本（工程项） | 编译 2.0–2.3×（bench 中位 2.31×；全量 2.0×），回退浪费 p95 452ms、大例上界 ~0.5s | 默认切换的编译期回归 | 0.5–1 轨：stage0 契约 asm 按 (src-sha, opt, env) 缓存；或门控结果缓存；M4 达标后取消门 |

**投影**：完成 1)+2) 后，matmul/nbody/spectral 的 ungated 比值 ≈ 契约 env 比值（1.03/1.00/0.99）→ ≤1.10；fib/mandelbrot 从当前的 1.26/1.71（= 契约 env 的 1.23/1.68）回到 ~1.0（补 RA）；nqueens 修好正确性后 ~1.10。此时 G3-runtime 与 G3-structural 可同时达标；G3-compile 仍需第 5 项。

### 5.3 口径修订建议（R74）

1. **拆四个子门**（判据写死）：G3-asm（vs 生产 -O2 逐字节，目标 12/12 或显式冻结）、G3-runtime（wrapper 交付面，12 例中位+最差 ≤1.10）、G3-structural（ungated seed，中位+最差 ≤1.10）、G3-compile（编译墙钟 ≤1.5×）。只考核一个「中位」会被回退率掩盖。
2. **契约 env 不能作性能基准**：M4 99.1% 是「契约 env asm 复刻率」，本轮 fib/mandelbrot 是反例（asm 逐字节但慢 1.26/1.71）。RA/VECT 移植后契约 env 需同步升级（把 RA/VECT 纳入参考）或直接切生产 env，否则门会开始误拒正确产物。
3. **硬门**：seed -O2 产物必须通过 12 基准运行正确性（nqueens SIGSEGV 一票否决），并把「回退率」写进 G3 报告（本轮 bench 75% / tests/run 78.4%）。

## 6. 负结论与风险

1. **M4 99.1%（契约口径）不能外推为生产性能**：门通过的 fib/mandelbrot 仍慢 1.26/1.71；「asm 逐字节」只说明发射器复刻了**简化 env** 的产物。
2. **wrapper 中位达标是回退的副产品**：9/12 bench 回退、78.4% tests/run 回退；G3 若只看 wrapper 中位，会在覆盖提升后突然爆雷。
3. **自举 -O2 正确性**：nqueens SIGSEGV（rc=139）；wordfreq -O2 asm fail-closed；seed -O2 可运行 8/12。性能审计不能只看「能编译」。
4. **编译期成本是用户可感知的**：默认切换后，即使运行期不变，bench/用户大例编译 1.4–3.6×、全量中位 2.0×；`380_statistics` 单例 +0.50s。当前 G3 不含此项，建议补 G3-compile。
5. **小样本噪声**：binary_trees/sieve/wordfreq 等 3–14ms 例的 ±5–8% 波动当噪声处理；绝对墙钟受共享机 load 影响，只做同窗口比值（loadavg 均记录）。
6. **4/10 大例 stdout 与 CPython 不一致**（403_decimal/380_statistics/344_vect/232_json_hard），但 wrapper 与 stage0 输出**相同**（非自举回归；属 PyAdamas 既有语义/格式差异）；12 基准则 12/12 与 CPython 一致。

## 7. 复现命令

所有命令在 worktree 根（`@58853a2f`）执行；`TMPDIR` 用磁盘卷（`build/<name>/tmp`），不要用 `/tmp`（R69 事故防护）。被测产物路径=`/src/luo-proj/pyadamas/build/selfhost-switch/artifacts`（R73 夜构建；若用别处产物，替换 `ART`）。

### 7.1 12 基准 asm parity + 主表（`tools/pa_o2_e2e.py`）

```bash
ART=/src/luo-proj/pyadamas/build/selfhost-switch/artifacts
TMPDIR=$PWD/build/r73-perf-audit/tmp python3 tools/pa_o2_e2e.py bench \
  --stage0 $ART/bin/pyadamas-stage0 \
  --work build/r73-perf-audit/pa-o2 --rounds 5 --no-callgrind --hybrid
# 输出：build/r73-perf-audit/pa-o2/results/bench.{json,md}
```

复核要点：`o2_ir_eq=7`、`o2_asm_eq=3`（契约 env）、`pa2==seed asm` 9/9；`--hybrid` 列 = 契约+VECT=0，归因见 §3（不要单看该列下结论）。

### 7.2 wrapper / seed / stage0 三向 A/B + 门/回退判定 + CPython（§2、§4.1、§4.3）

```bash
ART=/src/luo-proj/pyadamas/build/selfhost-switch/artifacts; W=build/r73-perf-audit/g3; mkdir -p $W/bin
export ART W
python3 - <<'PY'
import os, sys, json, subprocess, statistics
sys.path.insert(0, 'bench'); import pinbench
ROOT=os.getcwd(); ART=os.environ['ART']; W=os.environ['W']; OUT=W+'/bin'
WRAP,SEED,ST0,RT,STD=ART+'/bin/pyadamas',ART+'/bin/pyadamas-selfhost',ART+'/bin/pyadamas-stage0',ART+'/bin/rt.o',ART+'/stdlib'
CONTRACT={'PYADAMAS_NO_RA':'1','PYADAMAS_FWD_TEMP':'0','PYADAMAS_SLOT_FWD':'0','PYADAMAS_FWD_GLOBAL':'0','PYADAMAS_CALL_LEA':'0','PYADAMAS_INT_TESTFUSE':'0','PYADAMAS_STG_FWD':'0','PYADAMAS_LEN_CMP':'0','PYADAMAS_IDX_FAST':'0','PYADAMAS_RA_SLOTALIAS':'0','PYADAMAS_EXIT_DEC_ELIDE':'0','PYADAMAS_STR_INT_INLINE':'1','PYADAMAS_I2S_RANGE':'0'}
def env(x=None):
    e={k:v for k,v in os.environ.items() if not k.startswith('PYADAMAS_')}; e['PYADAMAS_STDLIB']=STD; e['LC_ALL']='C'
    if x: e.update(x)
    return e
def sh(c,x=None,t=300): return subprocess.run(c,capture_output=True,env=env(x),timeout=t,cwd=ROOT)
cpu=pinbench.pick_cpu('auto'); print('cpu',cpu,'load',pinbench.loadavg())
rows={}
for src in sorted(__import__('glob').glob('bench/compare/*.py')):
    if 'run_compare' in src: continue
    n=os.path.basename(src)[:-3]; r={}
    p=sh([WRAP,'build','-O2','--rebuild','-o',OUT+'/'+n+'.wrap',src]); r['wrap_ok']=p.returncode==0; r['fallback']='自动回退' in p.stderr.decode()
    p=sh([ST0,'build','-O2','--rebuild','-o',OUT+'/'+n+'.s2',src]); r['s2_ok']=p.returncode==0
    p=sh([SEED,'canonical',src,OUT+'/'+n+'.seed.s','--opt-level=2']); seedok=p.returncode==0
    if seedok:
        p=sh(['as','--64','-o',OUT+'/'+n+'.seed.o',OUT+'/'+n+'.seed.s']); seedok=p.returncode==0
    if seedok:
        p=sh(['cc','-O0','-o',OUT+'/'+n+'.seed',OUT+'/'+n+'.seed.o',RT,'-lm','-lpthread','-ldl']); seedok=p.returncode==0
    r['seed_ok']=seedok
    l={'s2':[OUT+'/'+n+'.s2']}
    if r['wrap_ok']: l['wrap']=[OUT+'/'+n+'.wrap']
    if seedok: l['seed']=[OUT+'/'+n+'.seed']
    try:
        m=pinbench.measure_case(n,l,cpu,rounds=7)   # nqueens 的 seed 变体崩溃会抛异常
        r['min_ms']={k:round(m['stats'][k]['min']*1000,2) for k in l}
        r['ratio']={k2:round(r['min_ms'][k2]/r['min_ms']['s2'],3) for k2 in l}
        cp=sh(['python3',src])
        r['out_eq_cpython']=all(sh([OUT+'/'+n+'.'+v]).stdout==cp.stdout for v in ('s2','wrap'))
    except Exception as ex:
        r['measure_error']=str(ex)   # 崩溃变体单独记录（本轮 nqueens seed SIGSEGV）
    rows[n]=r; print(n,r)
json.dump(rows,open(W+'/ab.json','w'),indent=1)
PY
```

说明：脚本用 `export ART W` 传入路径；`measure_case` 遇到会崩溃的变体直接抛异常（nqueens 的 seed -O2 二进制 SIGSEGV，本审计实测 rc=139），脚本已用 try/except 单独记录。本机复跑本段（loadavg 7.50/7.63/6.82）得到与 §2 同量级数字：collatz 1.01、fib 1.26、mandelbrot 1.72、matmul 3.42、nbody 4.15、spectral 2.94（seed/st0），12/12 输出==CPython。

### 7.3 单开关消融（§3）

在 §7.2 的 `CONTRACT` 基础上按组构造 env：`NO_RA={'PYADAMAS_NO_RA':'1'}`、`VECT0={'PYADAMAS_VECT':'0'}`、`FWD={FWD_TEMP,SLOT_FWD,FWD_GLOBAL,CALL_LEA,STG_FWD,RA_SLOTALIAS}=0`、`IDX={IDX_FAST,LEN_CMP,INT_TESTFUSE}=0`、`MISC={EXIT_DEC_ELIDE,I2S_RANGE}=0`、`CTR=CONTRACT`；对每个基准用 `stage0 build -O2 --rebuild` 各编一份，然后把 `(s2,ctr,no_ra,vect0,fwd,idx,misc)` 一次性交给 `pinbench.measure_case(..., rounds=5)`，报各变体 min / s2 min。`--rebuild` 必须带（modcache 的 key 不含编译器版本）。

### 7.4 tests/run 全量回退/编译成本扫描（§4.2）

对 `tests/run/*.py` 每例（16 路并行）跑两条：`wrapper build -O2 --rebuild -o <tmp>` 与 `stage0 build -O2 --rebuild -o <tmp>`，记录 rc、stderr 是否含「自动回退」、墙钟；统计回退率/耗时分布。等价的重型替代（只做接受矩阵与分类）：

```bash
python3 tools/selfhost_fallback_matrix.py matrix \
  --stage0 /src/luo-proj/pyadamas/build/selfhost-switch/artifacts/bin/pyadamas-stage0 \
  --seed   /src/luo-proj/pyadamas/build/selfhost-switch/artifacts/bin/pyadamas-selfhost \
  --work build/r73-perf-audit/fb --jobs 16 --pa-extra='--opt-level=2'
```

注意：该工具矩阵口径不含 wrapper 门/回退的编译耗时，只给接受/拒绝/parity 分类；编译成本需要 §7.4 的自建两路扫描（本审计实现见原始脚本，产物 `sweep.json`）。

### 7.5 环境记录

每次测量前记录 `cat /proc/loadavg` 与 `pinbench.pick_cpu('auto')` 的核号；本文各窗口值见 §1。重跑时若 loadavg 与本审计窗口（约 5.5–8.6）差异大，比值仍可用，但绝对 ms 会漂移。

