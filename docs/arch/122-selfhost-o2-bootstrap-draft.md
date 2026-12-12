# 122 — 生产二进制管线（T-PROD）与 -O2 fixed-point 判据草案（R56 / 战役 M3 前哨）

> 轨道：T-PROD（战役计划 [124-selfhost-replace-cpp-plan.md](120-selfhost-replace-cpp-plan.md) 中 M3/M4 的工程化前置）。
> 基线：master `676cda66`（R54 + 战役计划；R55 collatz3 合并前），工作树 `.wt/p426-prodbin`。
> 本轨只新增 `tools/` 与 `docs/`；**不改 C++ / runtime / selfhost**；stage0（`build/lead/pyadamas`）只读使用。
> 全部数字可由 §6 的命令在本树复现；结果 JSON 在 `<work>/results/`。

## 0. 结论（先看这个）

1. **生产二进制（hybrid bootstrap）已可构建、可用**：stage0（C++ `pyadamas 0.952`，-O2）编译 L5 拼合件
   （39,921 行）→ `pa_bin`（11,523,096 B，构建 9.5 s）。`pa_bin` 以 canonical 模式编译
   `tests/selfhost/asm_cases` **417/417** 与 stage0 -O0 ref 的 IR/asm **逐字节一致**（另 as 语法、
   同输入二次发射确定性各 417/417）。
2. **现有 fixed-point 判据在 `pa_bin` 作 stage1 时成立**：P1==P2（57,217,254 B / 2,745,549 行 asm，
   逐字节）、stage2==stage3（二进制逐字节）、行为等价（e2e 12/12 stdout+rc 一致）。与
   `tools/bootstrap_fixedpoint2.sh --fixedpoint` 的判据结构相同（同源路径、同 mode；本轨用同一 L5 拼合件）。
3. **生产二进制 vs 当前链自举二进制**（同窗口）：体积 11.52 MB vs 14.44 MB（-20.2%）；L5 自编译
   54.6 s vs 68.2 s（1.25×；低负载窗口 41.3 s vs 51.5 s 的 1.245× 一致）。canonical 417 串行
   6.23 s vs 7.24 s（1.16×）——小语料被进程启动摊薄，L5 自编译才是有代表性的口径。
4. **M3 不能直接开工（阻断）**：pa 侧没有 -O2 档位/管线——只有 opt-in 的 IR 文本 pass
   （`--opt=fold|inline|licm|ilv|bce|all`），且 L5 拼合件的 `stage1full` driver **没有 --opt 入口**，
   多余参数被**静默忽略**（实测 `canonical … -O2` 与无 `-O2` 输出逐字节相同、rc=0）。采样
   `--opt=all` vs stage0 -O2：IR 0/5、asm 0/5 逐字节（5 例 asm_cases）。
5. **M3 判据草案**（§3）：主判据 = 把 bfp2 结构平移到 pa 侧 -O2 发射档（P1==P2 asm + stage2==stage3
   二进制 + 行为等价 + 确定性/源路径契约）；「P1/P2 是二进制」的强读法等价于「pa -O2 对 L5 的产物 ==
   stage0 -O2 对 L5 的产物」，**额外需要一项当前不存在的闸门**「编译器源作为语料的跨实现对拍」——
   本轨实测该 parity 在 -O0 下于 L5 上**不成立**（§4 B3），必须列为 M3/M4 前置工作项而非隐含假设。
6. **就绪条件**：M2 达成（pa -O2 在 canonical + L5 语料上 IR/asm 逐字节）；`-O2`/`--opt` CLI 入口
   （且未知参数报错）；M3 harness 扩展（`--emit-level=o2` + 缓存键 + L5 语料对拍）；预算约 200–300 s 冷跑（§3.5）。

## 1. 口径与环境（所有数字可复现）

| 项 | 值 |
|---|---|
| 机器 | 48 逻辑核（`nproc`=48；`os.cpu_count()`=96），Linux x86-64；共享机 loadavg 1 分钟在本轨运行窗口 **≈8–11**（绝对值随负载浮动，**只使用同窗口比值**） |
| stage0 | 主仓库 `build/lead/pyadamas`：`pyadamas 0.952`，10,672,584 B，sha256 `53aa576e…`；`rt.o` 1,809,440 B sha256 `40b082ca…`（只读使用，未构建） |
| 工作树 | `.wt/p426-prodbin` @ `676cda66`；自举源与 master 相同（R55 collatz3 只动 `src/`/docs，未入本基线） |
| L5 | `python3 tools/selfhost_splice.py gen --work /tmp/prodbin` → `amal/L5_full.py`：1,504,292 B、39,921 行、sha256 `81338417…`；= lexer/parser/desugar/typecheck + lower/asm/opt + pc + `stage1full` driver（**整个自举编译器**，与 `bootstrap_fixedpoint2.sh --fixedpoint` 自动生成的 L5 同一拼合件） |
| 工具 | 本轨新增 `tools/prodbin_pipeline.py`（5 子命令：`build`/`canonical`/`selfapply`/`speed`/`all`） |
| 时钟 | 墙钟含进程启动；`P1/P2` 等大件用一次发射计时；小语料并行口径注明 jobs=16 |

## 2. 生产二进制管线（本轨主产物）

### 2.1 命名与链路

| 名称 | 定义 | 本轨实测（-O0 发射，即现状） |
|---|---|---|
| stage0 | C++ -O2 编译器（种子，唯一构建者） | `pyadamas 0.952` |
| `pa_bin` | **stage0 `build -O2` 编译 L5 → 自举二进制**（hybrid bootstrap 的生产候选） | 11,523,096 B，构建 9,521 ms |
| `pa_bin_o0` | 同上但 `build -O0`（对照：隔离「C++ -O2 编译编译器自身」的收益） | 14,754,784 B，构建 12,416 ms |
| P1 | `pa_bin` 以 canonical 发射 L5 → `P1.s`（同目录 `P1.s.ir`） | 57,217,254 B / 2,745,549 行，发射 54,598 ms |
| stage2 | `as --64` + `cc -O0`（P1.s + rt.o）→ 第二代编译器（现状 = -O0 代码） | 14,437,944 B（as 16,039 ms + cc 329 ms） |
| P2 | `stage2` 以 canonical 发射 L5 | 57,217,254 B / 2,745,549 行，发射 68,218 ms |
| stage3 | `as --64` + `cc -O0`（P2.s + rt.o，**固定中间路径**）→ 第三代编译器 | 与 stage2 逐字节相同 |

关键事实：`pa_bin` 与 `bootstrap_fixedpoint2.sh --fixedpoint` 的 stage1 是**同一构建**——本树独立实测
gate 的 stage1 = 11,523,128 B / P1 57,217,311 B，与 `pa_bin` / 本轨 P1 只差 32/57 B（**全部来自内嵌
源码路径差异**：gate 的拼合件路径长于 `/tmp/prodbin/amal/L5_full.py`；源内容相同、发射逻辑相同）。

### 2.2 构建确定性

- 同一绝对 L5 路径、不同 `PYADAMAS_CACHE_DIR` 的两次独立构建 → `pa_bin` sha256 相同
  （`63b6f7ffa771599a…`），与 bfp2 完整模式的「同路径冷重建」契约一致（本轨未重跑完整模式的重建步骤）。
- **编译器输出对自身构建档位免疫**：`pa_bin`（C++ -O2 构建）、`pa_bin_o0`（C++ -O0 构建）、`stage2`
  （pa 自举构建）三者的 L5 发射产物 sha256 相同（`8e71ec24…`）；417 语料上 `pa_bin` 与 ref 逐字节一致。
  这是「同一份 pa 源、三种编译器二进制构建」的行为等价证据，也是 fixed-point 判据隐含的前提。

### 2.3 fixed-point 与生产缺口（现状 -O0 链）

| 判据 | 结果 | 证据 |
|---|---|---|
| P1 == P2（asm 逐字节） | **PASS** | 57,217,254 B / 2,745,549 行相同；sha256 `8e71ec24…` |
| stage2 == stage3（二进制逐字节） | **PASS** | 固定中间路径 `gen/link/prog.o`；`as`+`cc` 同参数 |
| 行为等价（e2e，pa_bin vs stage2 产物） | **PASS 12/12** | canonical 编译 → as+cc → 运行，stdout+rc 一致 |
| 生产候选 == 自举产物（战役消息的 P1/P2 二进制读法） | **FAIL（预期）** | `pa_bin` 11.52 MB vs stage2 14.44 MB（+2,914,848 B，+25.3%）；根因 = pa 只发 -O0 代码 |

### 2.4 编译速度（同窗口，`speed` 子命令；load≈10）

| 口径 | `pa_bin`（C++ -O2 构建） | `pa_bin_o0`（C++ -O0 构建） | `stage2`（pa 自举 -O0 代码） |
|---|---|---|---|
| canonical 417 串行（含进程启动） | **6,226 ms** | 6,968 ms（1.12×） | 7,243 ms（1.16×） |
| canonical 417 并行（jobs=16） | **434 ms** | 421 ms（0.97×，噪声内） | 944 ms（2.17×） |
| L5 自编译（2.75 M 行 asm） | **54,598 ms** | 60,688 ms（1.11×） | 68,218 ms（1.25×） |
| 二进制体积 | **11,523,096 B** | 14,754,784 B（1.28×） | 14,437,944 B（1.25×） |
| L5 发射产物 sha256 | `8e71ec24…` | 相同 | 相同 |

读法：小语料（417 例，单例 ≈15 ms）被进程启动摊薄，串行比值低估了编译器自身计算差异；L5 自编译
是有代表性的口径（C++ -O2 构建比 C++ -O0 快 1.11×、比 pa 自举 -O0 快 1.25×）。低负载窗口复测
pa_bin / pa_bin_o0 / stage2 = 41.3 / 51.5 / 51.5 s，比值同向（-O2 收益 ≈1.25×；C++ -O0 构建与
pa 自举 -O0 等价，即 pa 的 -O0 代码质量与 C++ -O0 相当）。

## 3. -O2 fixed-point harness 判据草案（M3）

### 3.1 名称映射（消除两种读法）

| 战役计划 M3 名称 | bfp2 harness 名称 | -O2 链定义 |
|---|---|---|
| stage0 | stage0 | C++ -O2 种子 |
| P1（自举二进制，-O2 产物） | stage1 | stage0 `build -O2` L5 → 自举编译器二进制 |
| （P1 的发射产物） | P1（asm） | stage1 `--o2` 发射 L5 → asm（+IR） |
| （P1 产物链接） | stage2 | `as+cc(P1 + rt.o)` |
| P2（P1 再编自己） | P2（asm）+ stage3 | stage2 `--o2` 发射 L5 → asm；`as+cc` → stage3 |

两种读法在 -O0 下同时有数据：**主判据读法**（P1/P2 = asm）现在就是 PASS（§2.3）；**二进制读法**
（P1/P2 = stage1 与 stage2 两个二进制）现在是 FAIL，缺的正是 pa -O2 档（M2）。因此 M3 门的建议是：
**主判据用 bfp2 结构（asm/二进制两层自洽），二进制相等单列为 M4 门**——理由：
二进制相等蕴含「pa -O2 对 L5 == stage0 -O2 对 L5」（跨实现 parity），而该 parity 在 -O0 下都尚未
在 L5 上成立（§4 B3）；把它放进 M3 merge gate 会让 M2 完成前永久红，且掩盖真正的根因。

### 3.2 判据（-O2 档；全部通过才 verified）

| # | 判据 | 口径 | 现状可复用部件 |
|---|---|---|---|
| G1 | stage1 构建确定性 | stage0 清 cache 同路径冷重建 sha 相同 | bfp2 完整模式 [2/8] |
| G2 | 源路径/内容契约 | P1、P2 编译同一绝对路径 + 同一内容（L5 sha guard） | bfp2 [3.5/8]/amalgam_guard |
| G3 | 双发射确定性 | 同输入两次 `--o2` 发射逐字节相同 | 本轨 canonical `det_ok=417/417` 同型 |
| G4 | **P1 == P2**（主判据） | `-O2` 档 asm 逐字节相同 | bfp2 [7/8] 判定函数 |
| G5 | stage2 == stage3（次判据） | 固定 `as` 中间路径 + 同 rt.o，二进制逐字节相同 | bfp2 [7/8]/assemble_and_link |
| G6 | 行为等价 | stage2 vs stage1 编译 e2e（12/36 抽样）+ 基准抽样，stdout+rc 一致 | bfp2 [9/9]，本轨 selfapply |
| G7 | -O2 语料 parity（M2 在 stage1 二进制上的复验） | stage1 `--o2` 对 canonical 417：IR == stage0 `ir -O2`、asm == stage0 `asm -O2`（各 417/417） | 本轨 canonical 子命令改 ref 档位即可 |
| G8 | **编译器源跨实现对拍（建议新增，M4 门）** | stage1 `--o2`(L5) == stage0 `asm -O2`(L5)（IR/asm 逐字节） | **当前不存在**；-O0 下实测不成立（§4 B3） |
| G9 | -O2 开关契约 | C++ 侧 -O2 默认开关清单（INLINE_OPT / SELF_UNROLL_LAYERS=2 / SHIFT_BCE / FRESH_SLICE / parity_fuse 等）逐个登记并复刻到 pa；harness 指纹包含全清单 | arch/94 §2、experiment-switches.md |

### 3.3 harness 扩展设计（最小改动路径）

`tools/bootstrap_fixedpoint2.sh` 的链路/判据**结构不变**，只增加「pa 发射档」维度：

1. 新选项 `--emit-level o0|o2`（默认 o0，保持现状）；stage1 的 `--o-level`（编译器二进制自身档位，
   默认 -O2）**语义不动**——两者是两个不同维度，-O2 链 = stage1 仍按 -O2 构建、但发射用 pa 的 -O2 管线。
2. [4/8]/[6/8] 的调用从 `"$S1" "$SRC" "$P2" "--mode=$MODE"` 扩为 `… "--mode=canonical" "--opt=all"`
   （或 M2 落地的等价档位开关；取决于 T-OPT 的 CLI 设计）。**前置**：L5 拼合件的 `stage1full` driver
   目前不解析 `--opt`，必须补入口并让未知参数**报错退出**（现状静默忽略，见 §4 B1）。
3. 缓存键追加 `emit_level` + pa pass 集合/顺序指纹（pass 生命周期同 C++ pass 顺序契约）。
4. [7/8] 判定函数直接复用（P1==P2、stage2==stage3、首差定位 locate_diff）；新增 [7.5/8] 仅在 M4 门开启：
   `cmp stage1 stage2` 二进制相等（G8 达成后才可能绿）。
5. 门接线：M3 完成后 T4-FIXPOINT 用 `--emit-level o2`；M2 完成前该门在 CI 上是红/跳过，建议以
   `--expect-not-ready` 语义（R40 先例）登记，而非静默跳过。

### 3.4 与 M2 的关系（判据不重叠、orthogonal）

- **M2**：pa `--o2` 产物 == stage0 `-O2` 产物（同一输入）。判据在**单个编译器实例**上，语料 = canonical + 基准。
- **M3（主判据）**：两代自举编译器（stage1、stage2）以 -O2 发射同一份 L5，输出逐字节相同。判据在
  **两代二进制之间**，不要求等于 stage0 -O2。
- **M3（二进制读法 / G8）**：stage1 == stage2 二进制，等价于 M2 判据把语料换成 L5 本身。
  因此 G8 是 M2 的「语料扩展」，不是新领域；但恰是当前 417 canonical 覆盖率没有覆盖到的部分（§4 B3）。

### 3.5 预算（本轨数据外推，load≈8–10）

| 步骤 | 现状 -O0 实测 | -O2 预估 |
|---|---|---|
| L5 gen（冷） | ≈10 s（bfp2 R43 口径） | 同 |
| stage1 构建（stage0 -O2 编 L5） | 9,521 ms | 同 |
| P1 发射 | 54,598 ms | +20~50%（优化 pass 成本，M2 实测前只能给区间） |
| stage2/stage3 链接 | 2 × (16.0 s as + 0.3 s cc) | asm 行数预计下降（C++ 对照：-O0 2.85 M 行 → -O2 2.04 M 行） |
| P2 发射 | 68,218 ms | 同上（stage2 是 -O0 代码，比 stage1 慢 ~25%） |
| 行为等价 | ≈5 s | 同 |
| **合计（冷跑）** | **≈165 s**（本窗口；R43 记录的 93 s 是更小/更低负载口径） | **≈200–300 s** |

对比：T5 当前全量 ≈11:46，其中 fixedpoint 101 s；若 M3 门进入 T5，可接受，但 `--merge` 的 T4 只在
自举源改动时触发，日常成本可控。

## 4. 阻断点清单（M3 前必须清的硬前置）

### B1. pa 侧没有 -O2 档位/管线，且 CLI 不可达（静默忽略）

- `selfhost/pa_compiler.py` 只有 opt-in 的 IR 文本 pass：`--opt=fold|inline|licm|ilv|bce|all|none`
  （R44-R50 spike；`OPT_CFG[0] == ""` 时零调用，默认产 = -O0）。没有 pass 驱动/顺序表/成本模型/
  开关登记。
- L5 拼合件的 driver（`stage1full`）**不解析** `--opt`/`-O2`；多余参数被静默忽略：
  实测 `pa_bin canonical tests/selfhost/asm_cases/while_sum.py out.s -O2` → rc=0，且 out.s 与不加
  `-O2` 的输出**逐字节相同**（`cmp` 通过）。
- 影响：M3 harness 在现有二进制上无法做任何 -O2 实验；且「参数被吞」是 harness 静默失效风险。
  就绪条件：pa CLI 增加档位入口（`-O2`/`--emit-level=o2` 或 `--opt=all` 升格为管线），并加负例
  （未知 flag 必须非零退出）。

### B2. M2 未达成：pa -O2 产物 != stage0 -O2 产物

- 采样（manifest 拼合编译器 `pa_manifest`，8,824,928 B，`--mode=canonical --opt=all`，5 例 asm_cases）：
  **IR 逐字节 0/5、asm 逐字节 0/5**（pa 全部 accept，rc=0）——与 stage0 `ir/asm -O2` 无一对上。
- stage0 `ir -O2` 是**优化后 IR**（`while_sum.py`：-O0 84 行 → -O2 110 行），pa 需要复刻 IR 文本级
  pass 链（顺序/宽度/命名/池顺序）。现有 pass 是逐 pass spike，离「≈30 pass 默认管线 + 逐字节」
  差距即 M2 的主体工作。

### B3. 编译器源跨实现 parity 缺口（-O0 下已不成立；本轨最关键新发现）

输入相同、绝对路径相同、env 契约相同，`pa_bin canonical L5` 与 stage0 `asm -O0` 的对比：

| 指标 | pa_bin（P1） | stage0 -O0 ref | 差异 |
|---|---|---|---|
| asm 行数 | 2,745,549 | 2,848,888 | **-103,339（-3.6%）** |
| asm 字节 | 57,217,254 | 59,850,852 | -2,633,598 |
| IR globals | 1,361 | 1,363 | -2（`dataclass`、`dataclasses.dataclass`） |
| IR string 池 | 3,288 | 3,633 | **-345** |
| 首个 asm 差异 | line 2,506 / offset 30,040 | — | `.Lstr` 池窗口：`__main__.Tok` vs `__init__` |

- 根因方向（已定位的样本）：L5 里 `selfhost/asm_parse_meta.py` 有 `from dataclasses import dataclass`
  的装饰器用法，stage0 -O0 会为该 import 建 2 个 native 模块全局 + 相关名字串；pa canonical 的 lower
  未建模这条路径。另有 345 条 string 池差异（native 名字串等），属 lower/import 建模覆盖面。
- 含义：**canonical 对拍语料（417 asm_cases）不能代表编译器源自身**。若 M3 采用二进制读法（§3.1/G8），
  必须先补「L5 作为语料」的跨实现对拍并清差异；当前没有任何闸门覆盖这一点（bfp2 只判 P1==P2 自洽）。
- 不影响的：现有 fixed-point（P1==P2）、stage2==stage3、行为等价 12/12 全部通过——这些判据只要求
  自洽，不要求与 C++ 逐字节。

### B4. 两个拼合件并存（M3 的口径必须先钉死）

| 来源 | 内容 | 行数/字节 | stage1 构建 | driver/CLI |
|---|---|---|---|---|
| splice `L5_full.py`（本轨 + bfp2 `--fixedpoint`） | lexer/parser/desugar/typecheck + lower/asm/opt + pc + driver | 39,921 行 / 1,504,292 B | `pa_bin` 11,523,096 B | `stage1full`（tokens/ast/check/ir/canonical/native） |
| manifest `--emit compiler`（bfp2 完整模式 [1/8]） | parser/asm/lower/ir/opt/pc（无前端 typecheck/desugar） | 31,945 行 | `pa_manifest` 8,824,928 B | `pa_compiler`（src out --mode --opt） |

- 两者自编译成本/覆盖不同（L5 多 25% 源 → P1 更大、更慢）；「M3 绿」必须声明是哪个产物，否则不能
  推论生产二进制可自举。建议：M3/M4 统一用**生产编译器源**（建议 full L5，含前端）并把 bfp2 的
  `--amalgam` 固定到它；manifest 拼合件保留为后端定向回归。

### B5. -O2 开关契约未登记

- C++ -O2 默认开关（INLINE_OPT、SELF_UNROLL_LAYERS=2、SHIFT_BCE、FRESH_SLICE、parity_fuse 等）在
  canonical -O0 契约里多数被固定关/固定形态（`STAGE0_CONTRACT_ENV`）；-O2 链需要**反向契约表**：
  固定开 + pa 逐 pass 复刻 + fingerprint 进缓存键。否则 master 默认开关一变，-O2 ref 就漂移。

### B6. 规模/资源与预算

- L5 自编译峰值 RSS **2.13 GB**（`/usr/bin/time -v`，pa_bin 单次）；P1 asm 57 MB / 2.75 M 行；
  `as --64` 单次 16 s（load≈10 窗口）、`cc` 0.33 s。
- -O2 管线会增加 IR 对象/文本开销与发射时间；预估冷跑 200–300 s（§3.5），CI 可接受但需记录 RSS。

## 5. 风险 / 未验证 / 负结论

**风险**

1. **-O2 pass 确定性**：C++ 侧已知 `unordered_map` 迭代序影响局部槽号/布局（arch/94 §2 C3），pa 侧用
   UMap 复刻该契约；-O2 新增 pass 会引入新的迭代序敏感点 → G1/G3 必须覆盖，且 -O2 产物要纳入
   「同输入两次发射逐字节」。
2. **链接确定性**：stage2==stage3 只在本机 `as 2.46 + gcc 15.2.0 + -O0` 验证过（bfp2 口径：固定
   `as` 中间路径，禁 `cc` 直编 .s 的随机临时名）；换工具链需重新建立或改归一化口径。
3. **负载敏感**：本轨数字为共享机 load≈8–11 窗口；同一 L5 发射在低负载窗口 41.3 s、本窗口 54.6 s
   （+32%）→ 绝对值不可跨窗口比较，只用同窗口比值（本轨所有比值都在同一 `all` 运行内）。

**未验证**

- pa `--opt=*` 能否接受完整 L5（39,921 行）并收敛（M2 的一部分，本轨不能替代）；
- -O2 档下 pa 的产物/确定性/内存（无产物）；
- 跨机器、跨 stage0 版本复现；native 模式 -O2；P1 与 stage0 -O2 对拍（无 pa -O2 产物）；
- 本轨未重跑 stage1 6/6（未改 selfhost 源，不适用），未跑完整模式 stage1 冷重建确定性（只做了两次
  独立构建 sha 相同）。

**负结论**

1. 不能把 bfp2 `--fixedpoint` 直接换 -O2 档就宣称 M3：B1（CLI/管线入口）+ B2（pass 管线）都未过。
2. 不能把 stage2（自举 -O0 代码）当生产二进制：体积 +25.3%、L5 自编译 1.25×；生产必须 hybrid
   （stage0 -O2 编 pa 源 = `pa_bin`）。
3. 417/417 canonical parity **不能**当作自举二进制对拍的完整证据：L5 自身 parity 不成立（B3），
   缺口是真实的 dataclass/import 建模差。
4. 生产二进制相对 stage2 的收益只有 ~1.25×（编译速度）——它不是性能杠杆（性能杠杆在 T-SPEED /
   M2 的 pa -O2 用户程序产物）；其价值是「去掉 -O0 代码、可复现、纯 pa 源产物」。

## 6. 复现

```bash
# 0) 工作树（主仓库 stage0 只读使用）：
git -C /src/luo-proj/pyadamas worktree add -b p426-prodbin /src/luo-proj/.wt/p426-prodbin 676cda66
cd /src/luo-proj/.wt/p426-prodbin

# 1) 一键全链（本轨 §2/§3 全部数据；本窗口 load≈10 实测 261.9 s）：
python3 tools/prodbin_pipeline.py all --work /tmp/prodbin
#    结果 JSON：/tmp/prodbin/results/{build,canonical,selfapply,speed}.json
#    L5：/tmp/prodbin/amal/L5_full.py；产物：/tmp/prodbin/bin/{pa_bin,pa_bin_o0,stage2,stage3}

# 2) 单步（排查用；--work 必须是固定绝对路径，源路径进产物）：
python3 tools/prodbin_pipeline.py build      --work /tmp/prodbin
python3 tools/prodbin_pipeline.py canonical  --work /tmp/prodbin --jobs 16
python3 tools/prodbin_pipeline.py selfapply  --work /tmp/prodbin --equiv-limit 12
python3 tools/prodbin_pipeline.py speed      --work /tmp/prodbin --jobs 16

# 3) 现有 fixed-point 闸门（本树实跑，见 §7）：
bash tools/bootstrap_fixedpoint2.sh --fixedpoint --no-cache --cache-dir /tmp/prodbin/fp-cache

# 4) 本轨未跑但相关的闸门（由 lead 的合并闸门覆盖）：
bash tools/checkall.sh --merge --plan      # 改动面 → tier 计划
```

## 7. 验证与闸门（本树实跑）

| 项 | 结果 | 备注 |
|---|---|---|
| canonical 417（`prodbin_pipeline.py canonical`，jobs=16） | **417/417**（accepted、ir_ok、asm_ok、as_ok、det_ok 全 417） | wall 1,668 ms；ref = stage0 -O0 契约 env |
| fixed-point（`bootstrap_fixedpoint2.sh --fixedpoint --no-cache`） | **PASS**（见 §7.1） | L5 sha 与本轨相同；stage1 只差内嵌路径 |
| 行为等价（e2e 12/36） | **12/12 equal** | pa_bin vs stage2 产物 stdout+rc |
| stage1 6/6 / 完整模式冷重建 / difftest / ASan | 未跑 | 本轨未改 selfhost/src/runtime，不触发；由 lead 合并闸门覆盖 |
| check_size（`bash tests/check_size.sh`） | **PASS** | 新增工具 738 行，低于 1200 上限；无 C++ 改动 |

### 7.1 fixed-point 闸门输出（本树，`--fixedpoint --no-cache`）

```
[1/8] amalgam          : 39921 lines / 1504292 bytes sha256=8133841704cc4d16...
[2/8] stage1 build     : 11523128B sha256=085c33c569d55ae5... build=9343ms
[3/8] stage1 smoke     : mode=canonical stdout_ok=1
[3.5/8] path contract  : same-path emit equal=1; alt-path diff=7 lines path_only=1 non_path=0
[4/8] stage1 selfapply : state=accepted asm=57217311B
[5/8] stage2 build     : 14437984B smoke_ok=1
[6/8] stage2 selfapply : state=accepted asm=57217311B
[7/8] fixed point      : P1==P2=1（2745549 行逐字节） stage2==stage3=1
[9/9] behavior equiv   : total=16 compared=16 diff=0 skip=0 asm_diff=0
RESULT: OK（stage2 fixed-point 已验证：P1==P2、stage2==stage3、行为等价 16/16）
```

口径对齐证据：gate 的 P1=57,217,311 B 与本轨 P1=57,217,254 B 差 57 B，**全部来自内嵌源路径长度**
（gate 拼合件路径 `/tmp/prodbin/fpcheck/amalgam/pa_compiler_src.py` vs 本轨 `/tmp/prodbin/amal/L5_full.py`）；
两者 asm 行数同为 **2,745,549**，证明发射逻辑与源内容一致。


### 7.2 合并闸门分层（`checkall.sh --merge --plan`，本树）

改动面仅 `tools/prodbin_pipeline.py` + `docs/**` → 命中 **T0**（build + quick 套件 + quick difftest +
check_size/binary_size/win64/avx512/mn）；T1/T2/T3/T4 全部跳过（无 src/、runtime/、selfhost 改动）。
（本机 base=origin/master=90c217d5 落后于本树基线，plan 额外列出 R54/战役计划文档；合并时 base 以
lead 的 master 为准。）

## 8. 交付物

- `tools/prodbin_pipeline.py`（新增，738 行）：5 子命令 + JSON 结果，见 §6 命令；
- `docs/arch/122-selfhost-o2-bootstrap-draft.md`（本文件）：-O2 fixed-point 判据草案 + 阻断点清单；
- `docs/index.md`、`tools/README.md` 各一条入口；
- 数据（不提交）：`/tmp/prodbin/results/*.json`、`/tmp/prodbin/gen/P1.s`、`P2.s`、`L5_ref_o0.s` 等。
