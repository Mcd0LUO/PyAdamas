# 162 — R71 默认编译器切换就绪度评估与落地计划（2026-12-13）

> 任务：评估「自举（pa 写的编译器）替代 C++ stage0 作为默认编译器」的就绪度，交付文档 + 可执行 seed 脚本；**不改 src/runtime/selfhost 行为**。
> 基线：master `fa726d35`（R70 末）；本树 `/src/luo-proj/.wt/r71-switch-plan`（分支 `r71-switch-plan`）。
> 口径：除非标注「引用」，本文数字均为本树实跑（命令见 §7）。共享机多轨并行（本树窗口 loadavg 7–18），绝对墙钟只做同窗口参考。
> 相关：[124 战役计划](124-selfhost-replace-cpp-plan.md)、[122 生产管线草案](122-selfhost-o2-bootstrap-draft.md)、[161 R70 结果](161-r70-results.md)、[tools/selfhost_seed.sh](../../tools/selfhost_seed.sh)。

## 0. 结论（先看这个）

1. **现在不建议把用户默认编译器翻成自举产物。** 自举链路本身已经工程化到可复现（本树 `tools/selfhost_seed.sh --verify` PASS），但四个功能性阻断未清：**语言覆盖 55.1%、CLI/驱动面不等价、12 基准性能判据未达成、发布/回滚通道不存在**。建议先走「双工具链 + 夜间证据」阶段（§3 Phase 1），再讨论翻默认。
2. **「默认切换」有两种读法，必须分开验收**：
   - **① 构建链切换（hybrid bootstrap）**：发布/CI 用 C++ stage0 把 L5（pa 写的整个编译器源码）编成自举二进制，C++ 只当种子。**本树已可复现**（seed 21,343,760B；P1==P2 5,475,319 行；stage2==stage3）。
   - **② 用户默认编译器切换**：用户拿到的 `pyadamas` 就是自举二进制、并承担 `build/run/check/deps` 全部语义。**当前不可切**（覆盖/CLI/性能三面都不够）。
3. **就绪度快照（本树实跑）**：M4 **567/572=99.1%**（5 例 VECT 模板 B–F，与 R70 一致）；M2 **可测 560/560=100%**（全集 560/572，12 例不可测，口径见 §2 C4）；fixedpoint **PASS**（P1==P2 5,475,319 行、stage2==stage3、行为等价 16/16）；覆盖 **423/767=55.1%**（IR 346 / asm 340，本树复测一致）。
4. **性能：语料级已接近，基准级未达成。** M4 canonical 99.1% 说明大量小程序 pa -O2 的 asm 与 stage0 -O2 **逐字节相同**；但 `bench/compare` 12 基准中 pa canonical 只接受 10 个（-O0）/9 个（-O2），其中 asm 逐字节相同仅 **3 个**（collatz/fib/mandelbrot），另有 3 个直接拒绝（binary_trees/fannkuch/wordfreq）——「12 基准性能不退化」的 M4 门**未过**（§5）。
5. **验收判据（§4）当前 0/5 个用户面判据达成，1/1 构建面判据达成。** 最小下一步不是「翻默认」，而是把 seed 接进 nightly/CI 并让「seed 作为被测编译器」跑通现有闸门子集（Phase 1）。

## 1. 口径与环境

| 项 | 值 |
|---|---|
| 机器 | 48 逻辑核 Linux x86-64；多轨并行（本树实测窗口 loadavg 1m 7–18、5m 17–19） |
| stage0 | 本树 `build/r71-switch-plan/pyadamas`（C++ Release，`pyadamas 0.952`） |
| L5（自举编译器全量拼合源） | `tools/selfhost_splice.py gen` → **82,043 行 / 3,192,794B**（sha256 `1281ab90…`；本树生成 24.9s） |
| seed（= bfp2 的 stage1） | stage0 `build -O2` 编 L5 → **21,343,760B**（sha256 `5d7b01c8…`；本树构建 23.5s，cold cache） |
| 对照 bfp2 stage1 | 21,343,816B（sha256 `8880e536…`）；**+56B = 内嵌 L5 绝对路径长度差**（与 R61 口径一致，源内容/发射逻辑相同） |
| 固定点产物（bfp2 `--fixedpoint --no-cache`） | P1=P2：**5,475,319 行 / 115,713,147B**（sha256 `120ff199…`）；stage2=stage3：**28,722,760B**（sha256 `a51de643…`）；行为等价 16/16 |
| seed 脚本 `--verify` 产物（本树） | P1=P2：**5,475,319 行 / 115,713,037B**（sha256 `74343c77…`）；stage2=stage3：**28,722,688B**（sha256 `de66955f…`）；总 **241s**（高负载窗口；L5 拼合 24.9s、seed 构建 23.5s、P1 71.3s、P2 92.6s） |
| 磁盘/TMPDIR | `TMPDIR=build/r71-switch-plan/tmp`（磁盘卷；`/tmp` 是 tmpfs，R69 曾因多轨临时件写满） |

注：R70 结果表 fixedpoint 行数 5,455,671 与本树 5,475,319 相差 +19,648 行；两者都是各自树上的真实运行值，本轮未追查差异来源（不作结论）。

## 2. 条件清单（逐项 PASS / 差距 / 决策建议）

判据目标来自战役计划 [124](124-selfhost-replace-cpp-plan.md)（M1–M4）。「状态」只描述**切换就绪度**，不否定各轨已有进展。

| # | 条件 | 本树实测 | 判据 | 状态 | 差距与决策建议 |
|---|---|---|---|---|---|
| C1 | 自举源完整性（拆分契约/行限） | `selfhost_split_check.py` OK（1.8s）；L5 82,043 行 | 每段 ≤1200 行、拼回逐字节 | **PASS** | 无。改 selfhost 拆分段必须同步 `tools/selfhost_manifest.py` + `selfhost_split_check.py` 并取 rebuilt sha 登记 |
| C2 | 自举源可编译（stage0 → seed） | seed 21,343,760B / 23.5s（cold） | 固定命令 + 可复现 + sha 登记 | **PASS** | 新增 `tools/selfhost_seed.sh` 固化（L5 拼合→seed→manifest；`--dry-run/--verify`）；产物在 `build/seed/` |
| C3 | M1 语言覆盖 | accepted **423/767（55.1%）**，IR 346 / asm 340；拒绝原因 194 组（async 21、Go bin 13、yield 11、MATCH 9…） | 100%（M1） | **GAP（最大）** | 切默认 = 44.9% 现有程序倒退。要么等 M1，要么切换时提供**自动回退 C++**（按文件/按失败重试，见 Phase 2）。建议先把「C++ 接受而 pa 拒绝」做成显式回归清单，防止覆盖回退 |
| C4 | M2（pa -O2 IR == stage0 -O2 IR） | **560/560=100%**（可测子集）；canonical 零回归 572/572、default fail 0 | 100% | **PASS（带口径）** | 12 例不可测：6 例 stage0 `ir -O2` 拒绝（u64_const/u64_divmod/u64_shift_pow2/unary_neg/unary_not_bool/unk_dyn_call），6 例 pa `--opt` 不可解析（unk_len_any/unk_list_literal/while_divmod/while_nested/while_nested_div/while_sum）。**R70 表的「572/572」在全集口径下不成立**；建议把 M2 做成显式闸门并登记分母（不可测例单列） |
| C5 | M3 fixedpoint | **PASS**：P1==P2 5,475,319 行 / 115,713,147B、stage2==stage3 28,722,760B、行为等价 16/16（e2e 12 + bench 4） | 两代自洽 | **PASS** | 冷跑本树（高负载窗口，未记录总墙钟作结论）；harness 命令见 §7。注意这是 **-O0 canonical 链**；-O2 链是 `bootstrap_o2_fixedpoint.py` 的 M3-VERIFIED（R61，引用于 122/137） |
| C6 | M4（pa -O2 asm == stage0 -O2 asm，canonical 572） | **567/572=99.1%**；失配 5 例全为 VECT 模板 B–F | 572/572 或明确冻结阈值 | **GAP（小）** | 5 例：augassign_subscript_nested/for_enumerate/for_range_expr/for_zip/list_nested_len。R70 估 8–12h 单列或冻结；for_zip 还有 caller-saved RA 2 处。**注意参考侧是 contract env 的 stage0 -O2**（见 §5），不等于生产 -O2 |
| C7 | 12 基准性能与基线一致（M4 生产门） | asm 逐字节 **3/12**（collatz/fib/mandelbrot）；3 例拒绝（binary_trees/fannkuch/wordfreq）；nqueens 接受但 IR/asm 均失配；其余 5 例接受但 asm 失配 | 12 基准不退化 | **GAP（关键）** | 3 例同码可直接宣称等价；其余需 M4 补向量化/RA/布局后重测（§5）。建议把「12 基准 asm parity」固化为 M4 验收表，而不是只看 canonical 572 |
| C8 | 编译器自身编译速度 | seed 构建 23.5s；L5 自编译 pa 52.8s vs C++ -O2 5.45s（R58 引用，9.7×） | 开发/CI 可接受 | **PASS（可接受）** | 只影响构建/开发循环与 CI 时长，不影响用户程序产物；建议 CI 只跑 seed 构建 + 抽样，不做全量 L5 自编译 |
| C9 | CLI/驱动面 | seed 的 `stage1full` 仅 **tokens/ast/check/ir/canonical/native/batch** 7 模式；无 `build/run/asm/deps/types/cdecl/resolve`、`--json/-diagnostics`、`--asan`、模块缓存、`-O0/-O1/-O3` 档 | 与 C++ CLI 等价 | **GAP（大）** | 两条落地路径：a) 薄 wrapper（`pyadamas selfhost <src>`→canonical 发射+外部 as+cc；`run/build/deps` 用 stage0 语义实现）；b) 驱动内实现子集。发布脚本 `make_release.sh` 依赖 `deps --json` 取版本，当前 seed 不支持 |
| C10 | 双工具链共存/开关 | 无标准选择开关；checkall/nightly 硬编码 `build/lead/pyadamas` | 环境变量切换 + 双二进制 | **GAP（工程）** | 建议 `PYADAMAS_BIN=build/seed/seed`（harness 大多已支持）+ 显式 `PYADAMAS_SELFHOST=1`；默认仍 C++，回退零成本 |
| C11 | CI/nightly | CI release 只构建 C++ + 3 例 smoke；nightly_t5 跑 T5（被测编译器是 C++）。fixedpoint 在 T5 内，但不构建/验证 seed | 每夜 seed 构建 + 自举闸门 + 趋势 | **GAP（工程）** | Phase 1：nightly 追加 `selfhost_seed.sh --verify`（约 3–5 分钟）+ 用 seed 跑 canonical 572/e2e/io 子集；CI release 附 seed + manifest 作为 artifact（不阻塞发版） |
| C12 | 发布布局/版本/回滚 | `make_release.sh` 只打 C++ 二进制 + stdlib；无 seed 通道、无回滚约定 | 双二进制包 + 版本/回滚 | **GAP（工程）** | 建议发布包含 `bin/pyadamas`（seed）+ `bin/pyadamas-stage0`（回退）+ `manifest.json`（stage0 版本、L5/seed sha、构建命令）；版本取 stage0 version + manifest sha；回滚 = 换回 stage0 二进制（C++ 构建链保留） |
| C13 | 确定性/可复现 | seed 固定路径 cold build + manifest sha；bfp2 完整模式有同路径冷重建判据 | 同路径重建 sha 相同 | **PASS（路径契约）** | L5 绝对路径进产物（`.file 1`/`__file__` 串块）→ 跨机器复现需固定路径或做路径归一（未做）；as/cc 版本已进 manifest |
| C14 | 回归闸门覆盖 | suite 837/0、difftest 766/0、canonical 572/572、T5 PASS（R70 引用；本树未重跑） | 全绿 | **PASS（C++ 编译器）** | **这些闸门都不跑 seed**。切换前必须补「seed 作为被测编译器」的闸门：先 canonical 572 + e2e/io，再 suite/difftest 抽样；失败面要按 C3 的拒绝原因归因 |

## 3. 切换步骤（三阶段；每阶段独立可回滚）

### Phase 0（本轮，已完成草案）：seed 脚本 + 文档

- 新增 `tools/selfhost_seed.sh`：`stage0 -O2` 从 L5 拼合源生成 seed；`--verify` 跑 P1==P2 + stage2==stage3；产物 `build/seed/{L5_full.py,seed,manifest.json, P1.s,P2.s,stage2,stage3}`。
- 固定契约：L5 固定绝对路径、清空继承 `PYADAMAS_*`、冷 cache、固定 as/cc 中间路径、sha guard；README/index 入口。
- 本树验证：`bash tools/selfhost_seed.sh --verify` → RESULT OK（数字见 §1 / §6）。

### Phase 1（建议 R72–R74）：双工具链共存（不翻默认）

1. **选择开关**：脚本/harness 统一支持 `PYADAMAS_BIN`；新增 `PYADAMAS_SELFHOST=1` 显式启用 seed。默认路径不变（C++），切换失败零成本。
2. **seed 进 nightly**：`tools/nightly_t5.sh` 增加 lane：`selfhost_seed.sh --verify`（复用 L5 指纹缓存）→ 记录 manifest sha/字节数到 `result.json`；失败不阻塞其他 T5 lane（单列 gate）。
3. **seed 作为被测编译器**：先跑 `selfhost_asm_diff.sh --canonical`（572）+ `selfhost_e2e.sh` + `selfhost_io_e2e.sh`；连续 N 夜全绿后再扩 suite 抽样。
4. **CLI 面**：实现 `pyadamas selfhost <src> -o <out.s>` 薄 wrapper（canonical 发射 + as+cc），并把 `deps --json`（版本）补到 seed 或 wrapper；未知参数必须非零退出（122 §4 B1 的静默忽略教训）。
5. **覆盖回归清单**：把「C++ 接受、pa 拒绝」的 344 例按 B 桶分类冻结成基线，每轮只允许减少；防止 Phase 1 期间覆盖回退。

### Phase 2（门禁达标后）：默认切换 + 回滚

1. **默认切换**：`make_release.sh`/CI/nightly 默认构建 seed 作为 `bin/pyadamas`；C++ 二进制作为 `bin/pyadamas-stage0` 保留。当前默认路径的闸门（checkall/nightly）sfx 切到 seed，C++ 仍用于 seed 构建与对照。
2. **发布布局（建议）**：`pyadamas-<ver>-linux-x86_64.tar.gz` 内 `bin/pyadamas`（seed）、`bin/pyadamas-stage0`（回退）、`stdlib/`、`manifest.json`；manifest 记录 stage0 版本、L5 sha、seed sha、构建命令、验证结果。
3. **版本**：版本号仍由 C++ stage0 的 `deps --json`/CMake 版本生成（单一事实来源）；manifest 记录自举链 sha，避免「同版本不同 seed」不可追溯。
4. **回滚**（四层，按触发条件）：a) 运行时 `PYADAMAS_STAGE0=1` 环境变量 → 走回退二进制；b) 发布包内同时带 `bin/pyadamas-stage0`，换软链即可；c) CI/nightly 保留「C++ 编译器 T5」作为对照 lane；d) 代码层 revert 切换 commit（seed 脚本与开关本身无副作用，保留不碍事）。
5. **回滚演练**：每次默认切换前在发布包上做一次「seed 失败 → 自动/手动回退 → 跑同一用例」演练并记录耗时。

## 4. 验收判据（默认切换门）

| 判据 | 内容 | 当前状态 |
|---|---|---|
| **G0 构建面** | `selfhost_seed.sh --verify` 可复现：同路径 cold build seed sha 稳定、P1==P2、stage2==stage3、manifest 完整 | **PASS（本树）** |
| **G1 功能等价** | seed 作为编译器跑 T5 全绿（suite/difftest/canonical/e2e/io 至少 canonical 572 + e2e/io 先绿，suite 抽样通过） | **未测（Phase 1）** |
| **G2 覆盖** | pa 接受集 ⊇ C++ 接受集（M1 100% 或自动回退覆盖全部差异） | **未达（423/767=55.1%）** |
| **G3 性能** | 12 基准 asm 同 stage0 -O2（contract env）或 pa -O2/C++ -O2 ≤ 约定阈值（建议先定 ≤1.10；当前中位 1.45×、最差 3.69×） | **未达（3/12 asm 相同）** |
| **G4 CLI/发布** | `build/run/check/deps` 语义与 C++ 等价；双二进制发布包 + 回滚演练通过 | **未达（C9/C11/C12）** |
| **G5 夜间证据** | 连续 N 晚（建议 ≥7）nightly 中 seed 构建 + seed 闸门全绿、manifest sha 稳定、无覆盖回退 | **未开始** |

**判定**：G0 PASS；G1–G5 未达 → **默认切换不通过**。G1/G2 是硬门（正确性/覆盖），G3 是产品门（性能），G4/G5 是工程门。

## 5. 性能审计（pa -O2 产物 vs C++ -O2）

### 5.1 口径提醒（重要）

本项目此前所有「M2/M4」对拍参考侧（stage0 -O2）跑在 **canonical contract env**（`PYADAMAS_NO_RA=1`、`FWD_TEMP/SLOT_FWD/FWD_GLOBAL/CALL_LEA/INT_TESTFUSE/STG_FWD/LEN_CMP/IDX_FAST/RA_SLOTALIAS=0` 等），即**关掉 C++ 后端多数 -O2 开关**，只保留 -O2 的 IR pass 链（VECT 等仍按默认）。因此：

- **M4 99.1% ≠ 「生产 C++ -O2 的性能」**：生产 `pyadamas build -O2` 还开 RA/向量化/FWD 等后端优化，pa 后端未移植，基准墙钟差距仍在（§5.3）。
- **M4 99.1% 是「发射器对 -O2 IR 的逐字节复刻率」**，不覆盖生产后端开关；性能要另立口径（本节 + `tools/pa_o2_e2e.py`）。

### 5.2 canonical 语料（572 例）

| 指标 | 本树实测 | 对照 R70 表 |
|---|---|---|
| M4 asm 逐字节 | **567/572（99.1%）** | 99.1%，一致 |
| M2 IR 逐字节（可测子集） | **560/560（100%）** | 表值 100%，但分母不同（见 C4） |
| 失配 5 例 | VECT 模板 B–F（augassign_subscript_nested/for_enumerate/for_range_expr/for_zip/list_nested_len） | 一致 |

### 5.3 bench/compare 12 基准（本树实跑，`tools/pa_o2_e2e.py bench --rounds 5 --no-callgrind`）

摘要（JSON）：`bench_total=12`、`pa_o0_ok=10`、`pa_o2_ok=9`、`o2_ir_eq=7`、`o2_asm_eq=3`、`output_same_all=true`（已成功链接的 pa 产物 stdout 与 stage0 -O2/C++ -O2 一致）。

| 用例 | pa -O2/C++ -O2 墙钟 | pa2 asm == stage0 -O2 asm | 说明 |
|---|---|---|---|
| collatz | 1.01 | 是 | 同码，性能等价（噪声内） |
| fib | 1.67 | 是 | 同码；墙钟差来自 contract-env vs 生产 -O2 + 高负载噪声，不作为性能结论 |
| mandelbrot | 1.23 | 是 | 同上 |
| fasta | 1.10 | 否 | 差 3 行 asm（-O2 IR 差异） |
| sieve | 1.11 | 否 | 差 183 行（向量化/后端开关） |
| spectral_norm | 2.65 | 否 | 差 654 行（向量化） |
| matmul | 2.76 | 否 | 差 128 行（向量化/RA） |
| nbody | 3.69 | 否 | 差 1355 行（向量化/RA/浮点） |
| wordfreq | - | - | pa -O0 可编译，-O2 asm fail-closed（`pa_dict_bump` 不在 rt 表） |
| binary_trees | - | - | pa canonical 拒绝：`annotation Constant("Optional[Node]")` |
| fannkuch | - | - | pa canonical 拒绝：`unsupported: print(...)` |
| nqueens | -（pin 计时缺失） | 否 | pa -O2 可编译但 IR/asm 均失配（1838 vs 2749 行） |

读法：

- **同码案例（3/12）可直接宣称与 C++ 编译器**（contract env 参考）**产物指令等价**；但生产 C++ -O2 另开后端开关，故墙钟仍可能不同。
- **中位 1.45×（pa -O2 / C++ -O2，8 个可测案例）**，方向与 R60（[135](135-r60-pa-o2-e2e.md)：M2 90.6%/asm 0 时中位 2.90×）一致但不可直接比较（口径/树/负载不同）。按案例看，向量化重的 matmul/nbody/spectral_norm 仍 2.65–3.69×，是 M4 剩余缺口的直接代价。
- **8 个可测案例的 stage0 -O2/C++ -O2 中位约 0.91×**（生产 C++ 编译器本身在该窗口是好于 g++ -O2 的，如 R70 bench-12x4 所验）；pa -O2 相对生产 C++ 的差距主要来自**后端开关未移植**，不是 IR pass。

### 5.4 编译器自身性能（seed / 自举二进制）

| 口径 | 值 | 说明 |
|---|---|---|
| seed 构建（stage0 -O2 编 L5 82,043 行） | 23.5s（cold cache，本树） | 每次 release/nightly 构建成本可接受 |
| L5 自编译（pa_bin 发 asm） | 52.8s vs C++ -O2 产线 5.45s（R58 引用，9.7×） | 只在「pa 编译 pa 源码」时可见；用户小语料被进程启动摊薄 |
| stage2 二进制（pa 自举 -O0 代码） | 28,722,760B | 若让 pa 编译自身（非 hybrid），体积/速度显著劣于 C++ -O2 产物（R61 G10：+55.4%，[137](137-r61-m3-driver.md)）→ **生产二进制应保持 hybrid（C++ stage0 -O2 编 L5），不要用纯自举产物** |

## 6. 剩余工作与风险

**剩余工作（按阻断强度排序）**

1. **M1 覆盖（最大，15–25 轮量级）**：423/767 → 100%（或自动回退兜底）。当前 194 个拒绝组，头部 async/Go bin/yield/MATCH/类内定义等，见语料报告。
2. **M4 收尾（8–12h + 复测）**：VECT 模板 B–F 5 例（R70 已给预算）+ RA caller-saved；完成后用「12 基准 asm parity」重测性能门（G3）。
3. **CLI/驱动面（2–4 人日）**：wrapper 路线优先（`build/run/deps` 语义 + 未知参数 fail-closed + `--json-diagnostics` 对齐）；`make_release.sh` 版本获取先走 wrapper。
4. **CI/nightly 接线（1–2 人日）**：seed lane、manifest 趋势、失败留证；nightly 的 TMPDIR 防护沿用 R70 的 `build/tmp` 约定。
5. **发布/回滚（1 人日）**：双二进制包、manifest、回滚演练脚本；发布文档更新。

**风险（未验证）**

- **纯自举（不用 C++ 种子）仍不可行**：G10（stage0 -O2 编 L5 vs pa -O2 自举 L5）仍 FAIL（R61 +55.4% 体积）；M2@L5 函数级逐字节仅 33.2%（R61）。→ 生产链保持 hybrid，C++ 构建链**不能删**。
- **determinism 跨机器**：L5 绝对路径进产物；as/cc 版本、module cache、并发构建都可能影响 sha（R66 nightly 曾见 TLS 链接差异）。发布构建建议固定路径/固定工具链版本并记录 manifest。
- **双工具链漂移**：Phase 1 期间 seed 与 C++ 两侧语言/标准库/模块格式（`module_format=20`）可能不同步；需把 seed 纳入同一 C++ 语义源（selfhost 源即 pa 源，但 stdlib/sigs 共享），并保持 T5 对照 lane。
- **覆盖回退风险**：Phase 1 只跑 seed 子集时，覆盖可能悄悄回退；用 C++ 接受集差异清单做每日对比。
- **M2 口径漂移**：R70 表值（572/572）与可测子集（560/560）不同；建议把 M2 分母/不可测例写进闸门输出，避免后续引用误读。

**负结论**

1. **不能现在翻默认**：用户面 4 项硬差距（覆盖/CLI/12 基准性能/发布回滚）都未清；「M2 100% + fixedpoint PASS + M4 99.1%」只是构建面/语料面证据。
2. **M4 99.1% 不能外推为「生产性能等价」**：M4 参考侧是 contract env；12 基准只有 3 例 asm 相同，向量化重基准仍 2.65–3.69×。
3. **R70 表「M2 572/572」在全集口径下不成立**：本树可测 560/560；12 例不可测（6 例 stage0 -O2 拒绝、6 例 pa --opt 不可解析）。
4. **纯自举产物不适合作生产二进制**：G10 +55.4% 体积、L5 自编译 9.7×；hybrid bootstrap（C++ 只当种子）是当前唯一现实形态。

## 7. 复现命令（本树全部数字）

```bash
# 0) 工作树与构建（TMPDIR 必须指到磁盘卷）
git -C /src/luo-proj/pyadamas worktree add /src/luo-proj/.wt/r71-switch-plan -b r71-switch-plan fa726d35
cd /src/luo-proj/.wt/r71-switch-plan
cmake -S . -B build/r71-switch-plan -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r71-switch-plan -j8
export TMPDIR=$PWD/build/r71-switch-plan/tmp

# 1) seed 生成 + 固定点 sha 校验（本树 ~3–5 分钟；高负载更久）
bash tools/selfhost_seed.sh --verify --stage0 build/r71-switch-plan/pyadamas --out build/r71-switch-plan/seed --keep-work

# 2) 独立 fixedpoint 闸门（冷跑；有缓存后 ~1s）
bash tools/bootstrap_fixedpoint2.sh --fixedpoint --no-cache --cache-dir build/r71-switch-plan/fp-cache

# 3) M4 canonical 572（热态 ~1–2 分钟）
python3 tools/selfhost_o2_asm_match.py --stage0 build/r71-switch-plan/pyadamas --json /tmp/m4.json

# 4) M2 可测口径（560/560；工具整体 rc 会因 [3] 双实现 spike 检查非 M2 项而 rc=1）
python3 tools/selfhost_optpipe_check.py --stage0 build/r71-switch-plan/pyadamas --no-run --m2-attr --m2-attr-json /tmp/m2.json

# 5) 覆盖 423/767（tests/run；IR 346 / asm 340）
python3 tools/selfhost_corpus_report.py build/r71-switch-plan/pyadamas tests/run

# 6) 12 基准 pa -O2 性能/parity 审计（~2–3 分钟）
python3 tools/pa_o2_e2e.py bench --stage0 build/r71-switch-plan/pyadamas --work build/r71-switch-plan/o2e2e --rounds 5 --no-callgrind

# 7) bench/compare 的 M4 asm parity（12 例，~20s；需先跑过 3）
python3 tools/selfhost_o2_asm_match.py --stage0 build/r71-switch-plan/pyadamas --cases bench/compare --json /tmp/m4-bench.json
```

## 8. 交付物

- `docs/arch/162-r71-selfhost-switch-plan.md`（本文件）：条件清单 + 三阶段切换步骤 + 验收判据 + 性能审计 + 风险/负结论。
- `tools/selfhost_seed.sh`（新增，408 行）：seed 生成/`--verify` 固定点 sha 校验/`--dry-run`；产物 `build/seed/` + `manifest.json`。
- `docs/index.md` 与 `tools/README.md` 各一条入口。
- 数据（不提交）：`build/r71-switch-plan/logs/{m4,m2,fixedpoint,corpus,seed,bench}.log`、`build/r71-switch-plan/seed/manifest.json`。
