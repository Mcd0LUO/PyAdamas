# 20 开发者工具、测试设施与文档一致性（第二轮）

审计日期：2027-01-01。基线 `HEAD=8aecaa18`，并以当前磁盘工作树（含未提交改动）为准。本轮只做静态阅读、只读检查脚本和独立 Python 统计；未运行 `cmake`/`gate`/`merge`/编译/完整语料/ASan，未修改源码、测试、配置或任何审计既有文件，未 `git add/commit`。

## 覆盖范围

### 第一轮之后发生变化、本轮重点复查的区域

- 提交区间 `5d4bc06f..HEAD` 共 7 个提交（`9aa509dd`、`e70c6ce8`、`fe838042`、`f0fccb23`、`c5901edb`、`3786cfa9`、`8aecaa18`）。与本分区直接相关的改动：
  - `tests/gc_conservative.sh`、`tests/check_imports.sh`（均最后由 `fe838042` 改动）；
  - `tests/opt_levels.sh`、`tests/runtime/dyn_meta_test.c`（`c5901edb` 有 3 行改动）；
  - `tools/README.md`、`tools/selfhost_manifest.py`、`tools/selfhost_standalone.py`；
  - `CMakeLists.txt`（`d3853168` 之后仍有较大改动，本轮实测当前注册情况）。
- 未提交工作树中与文档/测试有关的文件：`docs/development/{development,testing}.md`、`docs/index.md`、`docs/reference/{compatibility,known-issues}.md`、`docs/design/{architecture,mn-concurrency,vthread,weakref}.md`、`tools/README.md`、3 个已跟踪 `tests/run` 用例；未跟踪新增 `tests/run/to_bytes_keyword_order.py`、`docs/design/frontier-assessment.md`、`docs/development/win64-runtime-plan.md`。
- 完整重读：第一轮报告 `docs/audit/20-tools-docs.md`、第二轮 `BRIEF.md`、`docs/audit/00-status.md`、`docs/audit/21-round2-fixes.md`、`docs/audit/22-round2-residuals.md`；定向复读 `docs/development/testing.md`、`docs/development/development.md`、`docs/reference/known-issues.md`、`docs/design/frontier-assessment.md`、`docs/development/win64-runtime-plan.md`、`tools/README.md`、`tests/README.md`、`tests/check_imports.sh`、`tests/gc_conservative.sh`、`CMakeLists.txt`、`bootstrap/gate.py`、`src/driver/cli.py`。
- 第一轮报告未把 `tests/check_imports.sh` 列为正式发现；本轮发现其循环导入断言在 `fe838042` 后变弱，见新发现 N4。

### 本轮实际运行的只读脚本/检查

脚本均保留在 `docs/audit/round-2/scripts/20-tools-docs/`：

- `round1_verify.py`（第一轮复核统计，本轮重跑）：语料计数、`REQUIRED/EXTRA`、`select_cases()`、CTest 名称、旧 C 路径扫描、GC/CLI/p2 链接/清单关键行。
- `stale_cpaths_scan.py`（本轮新建并修正根相对路径解析）：扫描 `docs/**/*.md`（排除 `docs/audit`）中不存在的 `runtime/*.c|*.h` 提及。注意脚本会把 `tests/runtime/...` 与仍存在的公共头误报，已人工排除（见 P2-3）。
- `anchor_scan.py`（本轮新建）：近似 GitHub slug 锚点扫描，结果 5 个带 fragment 的相对链接、0 个高置信缺失锚点；仅作分流，不覆盖 URL 编码等全部边界。

仓库只读检查结果（均不写 `build/`、不编译）：

- `python tools/check_docs_links.py`：**检查 777 个相对链接，0 个失效，exit 0**。
- `python tools/table_suite.py --check-manifest`：**`table_suite: manifest ok (275 cases)`**。
- `bash tests/check_size.sh`：**exit 0**；输出 `compiler layout: 205 declared sources, all <= 1200 lines`、`runtime layout: 13 Linux units, 48 C/header files, 13655 lines, 2 above 1200 (advisory)`、`selfhost_split_check: OK (6 groups...)`。

## 第一轮发现复核

第一轮正式发现为 **5 条 P2，无 P0/P1**；另有 7 条备注/待验证线索。逐条状态如下。

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| P2-1 | P2 | `dyn_meta_test` 与 Windows 3 个 runtime CTest 消失，文档曾写 9/7 | **部分修复** | 计数文档已改：`docs/development/testing.md:18,36-37,45`、`docs/development/development.md:69-71`、`AGENTS.md:61` 均为 Linux 8 / Windows 3；`tools/README.md:122-123` **仍写 Win64 `native CTest (7 items)`**。`CMakeLists.txt:281` 为 `if(NOT WIN32)`，`:282-294` 仅注册 `nanbox_test/list_self_suffix_test/pending_free_test`；当前 `add_test NAME` 共 8 个，Windows 仅 `compiler_smoke/value_and_handoff/register_liveness`。`tests/runtime/dyn_meta_test.c` 仍在（`:228` 有 `printf("dyn_meta ok")`），但全仓非审计检索只剩 `CHANGELOG.md:27`、`docs/reference/known-issues.md:56` 历史叙述及 `src/` 中无关的编译器字段；无 CMake/gate/CI 注册。`docs/development/win64-runtime-plan.md:110` 只把恢复三个旧 Windows runtime 测试列为可选项，**未提 `dyn_meta`**。 | 静态 + 只读脚本；CTest 名称与文件存在性实测 | 文档计数主体已修复，但 `tools/README.md` 漏改；`dyn_meta` 是有意随 runtime 迁移废弃、还是遗漏等价覆盖，仍无法仅凭静态材料确认。第一轮“若无意删除可上调 P1”的条件未被本轮证据满足：迁移提交与 Win64 计划显示 runtime C 单元在系统性退役，但也未找到 Python 等价的 name→slot/vtable ABI 回归。 |
| P2-2 | P2 | 语料“当前值”过期（旧口径 245/944/934 等） | **部分修复** | HEAD 口径已更新并实测一致：`tests/run` 跟踪 `.py` **1012**；`REQUIRED=312`、`EXTRA=10`、默认 core `select_cases()=322`、`full=True=1022`、`micro=6`、`smoke=24`；`docs/development/testing.md:16,53,70`、`docs/development/development.md:72`、`tools/README.md:56` 均为 322/1012/1022。残留 1：工作树有未跟踪有效回归 `tests/run/to_bytes_keyword_order.py`（尾部为 `# ['signed','length']` 等 expect 输出），磁盘顶层 `.py` 为 **1013**，`full=True` 实测 **1023**；该文件未加入 `REQUIRED`，默认 core 仍为 322，只在 full/light/win64 等全量选择中出现。残留 2：`testing.md:72,78` 仍以 “Current measured baseline” 记录 2026-12-26 的 Windows/WSL 旧报告（WSL 段 `:80-82` 为 O0/O2 各 206 例、`binary_sha256=c21d5f7a…`；`build/native/gate-merge.json` mtime 为 `2026-12-26 16:10:06`），`docs/audit/00-status.md:80-83` 明确该报告早于后续修复与当前二进制；本轮按约束未重跑 gate，无法确认当前 WSL/Windows 绿测。`testing.md:52` 有“旧报告不得当作当前结果”的总提醒，但 Linux 段本身无日期/哈希失效的行内标注。 | 只读导入 `selfhost_standalone.select_cases` 计数；文件 mtime；文档行号核对 | 已提交文档与 HEAD 一致；未提交新用例造成的是“工作树漂移 + 未入 core”，不是已提交文档的算术错误。旧 WSL 数字在历史报告语境可保留，但章节标题 “Current” 易被误读。另：`docs/design/p2-review.md:190` 仍有“merge 核心 245”，属于带日期的历史评审快照；`compiler-style-refactor.md:12` 的 245 是代码行数，均非当前验收口径。 |
| P2-3 | P2 | 多篇当前/操作文档引用已删除的旧 `runtime/rt_*.c` | **部分修复** | 已修复/缓解：`docs/index.md` 现存 7 个 runtime 引用均可解析；`docs/reference/container-boundary.md:15` 的 `runtime/rt_api_values.h` 存在；`docs/reference/known-issues.md:3-5` 新增“historical entries cite pre-migration C runtime paths”总声明；未提交 diff 为 `weakref.md`、`mn-concurrency.md`、`vthread.md` 加了迁移说明；`docs/reference/language.md` 第一轮的 `rt_buffer.c` 已不在缺失列表。仍为旧实现路径的**真实缺失提及约 54 处、10 个文档文件**（脚本口径见下），集中在当前操作/设计叙述：`development/debugging.md` 9 处（`:64,85,159,160,172,179,180,196,215`）、`design/gc.md` 13 处（如 `:19-20,94-101,289-294`）、`design/runtime.md` 7 处（`:37,46,143,333,341,349,847`）、`design/exceptions.md` 5 处（`:464,474,479,495,496`）、`design/weakref.md` 5 处、`design/mn-concurrency.md:25` 2 处、`development/gate-review.md:153`、`reference/known-issues.md:4,41,46,48,50,53` 的 Fixed 表。`design/p0-review.md:142,161`、`p2-review.md:98-99`、`runtime-review.md:24` 是历史评审快照。 | 本轮脚本 + `Test-Path` 人工核验 | 扫描口径：第一轮 `round1_verify.py` 为 17 个含路径文件、55 个缺失 token；其中 `win64-runtime-plan.md:107` 是把现存 `runtime/selfhost/rt_abi.cpya` 截成 `rt_abi.c` 的误报。本轮新脚本（含根相对解析）另出现两类前缀/现存头误报：`tests/runtime/dyn_meta_test.c`、`tests/runtime/sort_allocation_failure.c` 因 `tests/` 前缀被截而误报；`runtime/rt_internal.h` 经 `Test-Path` 确认**仍存在**且被当前 C 单元包含（`runtime/rt_eh.c`、`rt_gc.c` 等）。剔除后约为 10 个文件、54 处旧 `rt_any/rt_core/rt_exc/rt_dyn/rt_class/rt_list/rt_dict/rt_format/rt_debug/rt_gen/rt_time/rt_random` 等路径。`docs/audit/22-round2-residuals.md` 记为 11 文件/64 处；文件数差异来自是否计入仅含 `tests/runtime/` 前缀或历史快照的文件，出现次数差异来自是否统计现存 C 头/原始提及，结论方向一致：当前操作文档与 Fixed 表仍有旧路径。`known-issues` 已有总声明，但若读者直接打开具体行，正文未逐处映射到 `runtime/selfhost/*_mod.py` 或 `rt_api_*.h`。 |
| P2-4 | P2 | `tests/gc_conservative.sh` 使用被拒的 `-O1`，必然编译失败 | **已修复** | `tests/gc_conservative.sh:22` 现为 `build -O2`（提交 `fe838042`）。CLI 仍只接受 `-O0/-O2/-O3`：`src/driver/cli.py:68`；`-O1/-Os/-Ofast` 在 `:462,:533,:596,:648` 命中 `cli_bad_opt_level`（`:75-77` 返回 3）。 | 静态 + 第一轮脚本重跑；未执行构建 | 残留仅为注释/断言强度问题（见备注 B1）：脚本头 `:3` 称 “must not crash (UAF/fragmentation must both be 0)”，但正文只做默认/保守输出比对与退出码检查，未运行 ASan，也没有 GC 统计断言；该句是历史意图说明，不是可执行契约。脚本仍不在 gate lane，属手动回归。 |
| P2-5 | P2 | `docs/design/p2-review.md:99` 失效链接 `bootstrap/runtime_selfhost_random.c` | **已修复** | 现 `docs/design/p2-review.md:99` 为 `[随机数声明](../../stdlib/sigs/random.pysig)`（文件存在），同段另有 `../../runtime/selfhost/random_mod.py`（存在）。`check_docs_links.py` 全量 **777 链接 0 失效、exit 0**。 | 只读链接检查器 + 路径存在性 | 同段 `:98-99` 仍有纯文本旧 C 文件名 `rt_time.c`/`rt_random.c`，属历史评审正文，不是 Markdown 链接，链接检查器不会覆盖（见 P2-3）。 |

### 第一轮备注/待验证线索的第二轮状态

1. **锚点检查局限**：仍成立。本轮 `anchor_scan.py` 用 NFKC/小写/去标点/空格转 `-` 并处理重复标题，扫描 5 个带 fragment 链接、**0 个近似缺失**；中文标题、URL 编码与 GitHub 精确 slug 的边界仍未完全覆盖，不能等同于 GitHub 实际跳转结果。
2. **`check_src_lint.py` 对 ASCII 连字符轮次注释的理论正则缺口**：**仍存在但当前无触发**。`R43-SPLIT-HEADER`/`R39-SPLIT-HEADER` 在 `src/` 本轮计数为 0；`tools/selfhost_split_check.py` 仍对 6 个 split 组做精确子串检查，`tests/check_size.sh` 实测 `selfhost_split_check: OK (6 groups)`。若未来在非 split 组写入同类标记，手动 lint 可能漏报；未升级为正式发现。
3. **`tests/check_size.sh` 的 runtime 清单契约**：**仍自洽且本轮实测通过**。脚本解析 CMake 的 `PYADAMAS_RT_PARTS` 与顶层 `runtime/*.c`（排除两个 Windows 适配文件），当前为 13 个 Linux 单元；`runtime/win_shim/`、`win_min/`、`arm64/`、`selfhost/` 不参与该顶层清单。`check_size` 另报 2 个 runtime 行数 advisory 超标，但不失败。新增顶层 C 文件若漏登记会因集合不一致而失败，不是静默通过；子目录 C 的构建归属仍由 CMake 其他规则负责，本脚本不验证。
4. **`table_suite --check-manifest` 未列入 `tools/README.md`**：**已修复**。`tools/README.md:314` 已列 `--check-manifest`；`tests/README.md:63` 也有说明；本轮实跑 275 cases 正常。
5. **`compile_suite.py` 空期望不会静默通过**：本轮未发现新的反例；`tests/README.md:43-45` 对四个 suite 与默认 O0/O2 的描述与脚本用法一致。
6. **第一轮 P0/P1 为 0；`dyn_meta` 条件性上调 P1**：维持“分区内无 P0/P1”。但跨分区的 Win64 完整 runtime 退役/旧归档依赖已由 **18-bootstrap 分区记为 P1-19**（`docs/audit/round-2/18-bootstrap.md:19-22`），主控应去重；本分区只把其中的**文档命令矛盾**记为 P2（N1）。
7. **未验证跨模块线索**：
   - `**kwargs` 导出限制：`docs/reference/known-issues.md:74-83` 仍在；本轮静态检索仍见 “module member table not modeled” 诊断（`src/lower/expr_gen.py:302,311`、`src/lower/expr_type.py:181,189`），但未运行对应包导出用例，不能证明所有 `*args/**kwargs` 组合仍失败；文档至少未被代码明显推翻。
   - `np.gradient` 容器类型：`known-issues.md:85-91` 仍在；在 `tests/run` 按 `gradient(` 文本未直接命中文件名（可能位于 stdlib/其他测试目录），**无法确认**。
   - O2 32 pass / O3 33 pass（`testing.md:124,144,158`）、`semantic_diff` 235 秒预算（`testing.md:86`）、当前 merge/win64 通过率：均需构建或 gate 运行，本轮被禁止，**无法确认**。
   - `known-issues.md` 中仓库外 `D:/code/py/pya-dogfood/...` 绝对路径无法在本仓核验，且不是相对链接。

## 第二轮新发现

### [P2] Win64 完整运行时退役后，仍有可执行文档命令把 `pyadamas_rt_win64`/`rt_win64_full.a` 当默认路径；`testing.md` 同文件内存在“必须先恢复”与直接执行命令两种口径

- **位置**：
  - `docs/development/testing.md:61`：明确 Win64 验收需要完整 `rt_win64_full.a`，而 “its CMake build target is currently retired and must be restored before clean-host use”；但同文件 `:193` 仍给出无内联警告的本地交叉检查：
    ```bash
    cmake --build build/native --target pyadamas_rt_win64
    PYADAMAS_BIN=... PYADAMAS_WIN64_RT=build/native/rt_win64_full.a \
      bash tools/check_win64_target.sh
    ```
  - `tools/README.md:599-600`（`win_corpus.py` 默认 `--runtime` 为同级 `rt_win64_full.a`）、`:627-629`（`win64_corpus.py` “links against `rt_win64_full.a`”）、`:635-641`（`build_win64_rt.sh` 仍被描述为 “archives exactly the current source list” 的独立完整运行时构建；`:636-637` 虽称 CMake 已改为逐对象规则、不再调用该脚本，但未说明完整归档产线已退役）。
  - `docs/development/win64-runtime-plan.md:105-110` 给出恢复步骤，并在 `:108` 要求恢复 `pyadamas_rt_win64` 与 Win64 依赖；`docs/audit/00-status.md:15-42` 与 `18-bootstrap.md` 另列 `docs/reference/targets.md`、`bootstrap/README.md`、CI/`build.py`/`gate.py`/`verify_win64.py` 的依赖位置。本轮直接复核了 CMake、gate 与 testing/README，未逐行重读 `targets.md`、`bootstrap/README.md` 的全部相关行（沿用 00-status/18 号证据，置信度相应降低）。
- **类别**：文档不一致 / 工具链（跨分区，代码侧 P1 已由 18 分区跟踪为 P1-19、`00-status` 记为 OPEN-DECISION A）。
- **证据**：
  - `CMakeLists.txt:147` 注释 “full Win64 C runtime … is retired”；`:153-170` 只定义 `pyadamas_rt_win_min`（`runtime/win_min/rt_win_min.c`）；`:172-176` 当 `_pa_target_win64` 时打印警告，说明 `rt_win64_full.a/rt_win64_seed.a` 在退役 65 个 `runtime/rt_*.c` 单元后不可用。
  - `bootstrap/gate.py:797-798` 仍把 `<build>/rt_win64_full.a` 作为运行时路径并哈希；`:929-930` 的 Win64 构建目标仍返回 `["compiler", "pyadamas_rt_win64"]`。
  - 现存 `build/win/rt_win64_full.a` 等是退役前遗留产物（`00-status.md:34-36` 记录时间戳/哈希），不能证明干净主机可重建。
- **触发场景**：新贡献者按 `testing.md:193` 或 `tools/README.md` 的默认参数在干净 Linux/Windows 主机做 Win64 交叉检查，会遇到不存在的 CMake target、缺失归档或 `gate` 前置哈希失败；阅读 `testing.md:61` 之外的平台文档（`targets.md`、`bootstrap/README.md`、`tools/README.md` 平台段）时可能以为完整运行时仍是当前标准产线。
- **影响**：文档给出的快速验证命令在干净环境不可执行，且可能诱导使用来源/摘要不明的旧 `rt_win64_full.a`（18 分区已说明 `build.py` 只检查文件存在性）。不会影响当前 Linux 主 gate；Win64 原生验收在遗留归档与旧二进制仍存在的机器上可能暂时通过，但不构成可复现的干净构建证据。
- **修复建议**：在 OPEN-DECISION 落定前，把 `testing.md:193`、`tools/README.md:599-600,627-641` 及 `targets.md`/`bootstrap/README.md` 对应命令统一标注为“退役前/需先按 `win64-runtime-plan.md` 恢复”，或改为当前实际可用的 `pyadamas_rt_win_min` 路径；恢复产线后再移除临时警告。更根本的归档来源校验/显式 legacy 开关属于 18 分区 P1-19。
- **置信度**：高（本轮直接读到 CMake/gate/testing/README 行与警告）；`targets.md`、`bootstrap/README.md`、CI 行未在本轮逐字复核，标“中”，但 00-status 与 18 号报告相互印证。

### [P2] 未跟踪的新回归 `to_bytes_keyword_order.py` 使磁盘语料为 1013/1023，但未进入 `REQUIRED`；文档的“当前 1012/1022”只覆盖已提交 HEAD

- **位置**：`tests/run/to_bytes_keyword_order.py`（未跟踪）；`tools/selfhost_standalone.py` 的 `REQUIRED/EXTRA/select_cases`；文档 `docs/development/testing.md:16,53,70`、`docs/development/development.md:72`、`tools/README.md:56`。
- **类别**：测试设施 / 计数与回归覆盖（工作树 WIP 口径）。
- **证据**：
  - 脚本实测：`tests/run` 顶层 `.py` 1013 个，其中 git 跟踪 1012、未跟踪仅 `to_bytes_keyword_order.py`；`REQUIRED=312`、`EXTRA=10`，默认 `select_cases()` 322，`full=True` 1023。
  - 新文件含合法 expect 输出块（尾部可见 `# b'\x00\x07'`、`# ['signed','length']` 等），对应未提交的 `src/lower/intbytes.py` 改动；但 `REQUIRED` 列表无该文件名，因此 `--merge` core 集合不会运行它，只有 `--light/--release/--win64` 等全量选择会纳入。
- **触发场景**：维护者提交 `intbytes.py` 修复时只跑 merge/core 门禁；若该用例依赖未被 core 覆盖的参数顺序/字节转换路径，快速门禁可能不执行新增回归。另一种可能是它属于临时 WIP，尚未决定是否随修复提交；此时“文档写 1012/1022”与磁盘现状的差异是预期的。
- **影响**：不会造成 gate 假绿或报告选择集校验失败（全量模式按磁盘动态枚举并做精确集合校验），但 merge 快速集的覆盖边界与“当前文件数”在未提交状态下会漂移；若最终提交但未加 `REQUIRED`，core 口径与文档说明需要同步。
- **修复建议**：若该用例是 `intbytes` 修复的固定回归，提交时一并加入 `REQUIRED`（或确认其属于全量专属/慢用例并在文档说明），随后把计数更新为实际提交口径；若不保留，删除未跟踪文件。文档可考虑把“当前”改为“HEAD/已跟踪”，并提示未跟踪用例不计入提交计数。
- **置信度**：高（计数、expect 块、未跟踪状态均为本轮实测/直接读取）；“是否应进 `REQUIRED`”是流程判断，未运行编译器验证其通过或耗时，影响评为低。

### [P2] 新增前沿评估把自托管模块数写成 47，而同仓当前统计与迁移计划为 51；历史提交口径缺少时间限定

- **位置**：`docs/design/frontier-assessment.md:28`：“65 个 `rt_*.c` 退役、**47 个自托管模块**”；`docs/development/win64-runtime-plan.md:15,33` 称 `RUNTIME_MODULES` 共 **51** 个；`runtime/selfhost/*_mod.py` 实测 **51** 个。迁移提交 `d3853168` 标题为 “retire 65 `rt_*.c` units and 79 C bridges into **47 self-hosted modules**”。
- **类别**：文档计数不一致（可能是“迁移当时”与“当前”两种口径）。
- **证据**：本轮 `Get-ChildItem runtime/selfhost -Filter *_mod.py` 为 51；`win64-runtime-plan.md:33` 给出 `runtime_selfhost_modules.py:15-703` 与 `RUNTIME_MODULES` 51。`frontier-assessment.md:3` 声明基于 2026-12-31/`8aecaa18` 工作树，且 `:24` 已说明旧 gate 报告过期，因此读者容易把 `:28` 的 47 当作当前规模。
- **触发场景**：用该评估判断 runtime 迁移完成度、模块数或“65→47”的净减少量时，与当前目录和 Win64 恢复方案的 51 不一致。
- **影响**：低。47 很可能准确描述 `d3853168` 迁移提交当时的模块/桥接数，之后又新增了若干 `*_mod.py`（本轮未做逐提交模块增删核对，不能断言新增原因）；问题主要是评估文档没有标注“迁移提交时为 47，当前为 51”。
- **修复建议**：改为“迁移提交 `d3853168` 时为 47 个模块；截至当前工作树 `runtime/selfhost/*_mod.py` 为 51 个（以 `RUNTIME_MODULES` 为准）”，或明确 47 的统计定义（如仅首批桥接模块，排除后续拆分/新增）。
- **置信度**：中。文件数 51 与提交信息 47 是硬证据，但“47 与 51 是否同一口径（模块、桥接、`*_mod.py` 文件）”未通过逐文件映射或 `RUNTIME_MODULES` 动态求值最终确认；本轮 AST 解析未覆盖其赋值形式（可能为带注解的元组/由其他常量构造），故保留口径差异说明。

### [P2] `tests/check_imports.sh` 的循环导入断言放宽到退出码 ≤2，且始终不校验循环诊断文本；非循环的参数/夹具错误以 rc=2 退出时会被记为“terminated ok”

- **位置**：`tests/check_imports.sh:96-104`：
  ```bash
  "$PA" check --imports -I "$work" "$work/cyc_a.py" >"$work/cyc.log" 2>&1
  cyc_rc=$?
  if [ $cyc_rc -le 2 ]; then
      echo "  check --imports cyclic import: terminated (rc=$cyc_rc, ok)"
  else
      echo "  check --imports cyclic import: CRASHED (rc=$cyc_rc)"
      sed -n '1,6p' "$work/cyc.log"
      fail=1
  fi
  ```
  该阈值由 `fe838042` 从 `$cyc_rc -le 1` 放宽为 `-le 2`（`git log -1` 与提交区间确认）。CLI 中参数/输入类错误明确使用退出码 2（如 `src/driver/cli.py:92-94`、`:307`、`:380`、`:403`、`:452`），不支持的优化级别则为 3（`:75-77`）。
- **类别**：测试设施盲区（断言强度不足）。
- **证据**：脚本只判断进程是否未以 >2 的码退出，没有断言 `cyc.log` 包含循环导入诊断，也没有区分“预期的编译期拒绝”与“参数/路径/夹具自身错误”。当前调用参数固定、夹具由脚本内联生成（`tests/check_imports.sh:88-94` 的 `depth()` 等），实际触发无关 rc=2 的概率不高；但该脚本的注释/输出把成功条件表述为 “cyclic import … terminated”，而不是“报告了循环导入”。
- **触发场景**：未来 `check --imports` 的 `-I` 语义、错误退出码、工作目录或内联夹具生成发生回归，导致任意编译/参数错误以 2 退出（例如模块解析失败、输入文件无法读取、生成脚本异常），该用例仍可能打印 `ok`；反之，若循环导入的预期退出码被调整为 3 或信号退出，也可能误红。
- **影响**：低到中。这是手动脚本（不在 `gate.py` 主 lane 的典型集合中，具体以当前 gate 配置为准），不会造成自动 gate 假绿；但它对“循环导入被正确诊断”的保护弱于 `compile_suite.py` 对 expect/诊断片段的校验。
- **修复建议**：在退出码之外增加诊断断言（例如匹配循环导入/模块依赖相关固定文本或期望错误码），并把“夹具生成/参数错误”与“被测编译器拒绝”分开；若该场景已被 `tests/fail` 或 `compile_suite` 覆盖，可在 `tests/README.md` 标注其仅为无崩溃冒烟。
- **置信度**：中。退出码语义与脚本现状已静态确认；**未实际运行编译器**，因此不能确认循环导入当前究竟返回 1 还是 2、也不能确认 `cyc_a.py` 在所有错误路径下的输出。

## 仍存疑 / 无法验证

1. **所有需要构建或运行编译器的结论均未验证**（按本轮禁令）：`testing.md` 的 O2/O3 pass 数（32/33）、`semantic_diff` 235 秒预算与 24 个程序、`table_suite`/`compile_suite` 的实际通过数、merge/WSL 与 Win64 gate 的当前结果、`gc_conservative.sh` 的输出一致性和 ASan/GC 统计、新增 `to_bytes_keyword_order.py` 的实际编译结果。
2. **`dyn_meta_test` 是否存在等价 Python/CI 覆盖、是否为有意废弃**：静态确认 CTest/gate/CI 无注册且文件仍在；`win64-runtime-plan.md:110` 仅把旧 Windows 三个 runtime 测试列为可选项，未提 `dyn_meta`。需要维护者确认迁移设计意图，或恢复注册/显式删除并更新 `known-issues.md:52-57`。
3. **旧 C 路径的函数级映射**：本轮只确认文件是否存在与文档行号；未逐一证明每个旧函数迁移到哪个 `runtime/selfhost/*_mod.py` 或 `rt_*_internal.h`。`rt_internal.h` 仍存在且被当前 C 单元包含，不应按“已删除”处理。
4. **Win64 文档与 `targets.md`/`bootstrap/README.md`/CI 的逐字一致性**：`CMakeLists.txt`、`gate.py`、`testing.md`、`tools/README.md` 已直接复核；其余文件采用 `00-status.md` 与 18 分区报告的线索，未在本轮逐行打开（或仅做了目录级检索）。代码侧归档缺失/遗留二进制哈希问题以 18 分区 P1-19 和 `00-status` OPEN-DECISION A 为准。
5. **`RUNTIME_MODULES` 的精确列表长度**：文件计数 51 与 `win64-runtime-plan.md` 一致，但 AST 未解析出动态/注解赋值的列表长度；“47 是首批迁移口径”来自提交标题的强线索，尚缺逐提交模块增减表。
6. **`check_imports.sh` 循环导入的真实退出码与诊断文本**：需构建产物或最小复现才能确认；当前只证明“退出码阈值放宽且无日志内容断言”这一静态事实。
7. 仓库外绝对路径 `D:/code/pya-dogfood/...`（`known-issues.md` 等）无法在本仓核验，也不受相对链接检查覆盖。
