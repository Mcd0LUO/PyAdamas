# 20 开发者工具、测试设施与文档一致性

审计日期：2026-12-30。只读审计；未运行任何会写 `build/` 的构建，未改源码/测试/配置。`tests/run` 等以磁盘当前内容为准（`git status` 显示 `CMakeLists.txt`、`bootstrap/*` 等有大量未提交改动）。

## 覆盖范围

**完整阅读（含关键函数体/命令拼接）**

- `tools/README.md`、`tools/check_docs_links.py`、`tools/check_src_lint.py`、`tools/selfhost_manifest.py`、`tools/compiler_layout.py`、`tools/selfhost_split_check.py`
- `tests/check_size.sh`、`tests/check_imports.sh`、`tests/gc_conservative.sh`、`tests/gc_strategy.sh`、`tests/README.md`
- `tools/checkall.sh`、`bootstrap/gate.py`（参数校验、lane 调度、CTest/语料/自检命令、报告校验相关段落）、`bootstrap/units.py`（前 80 行）
- `docs/index.md`、`docs/development/testing.md`、`docs/reference/known-issues.md`、`docs/reference/dynamic-representation.md`
- `CMakeLists.txt` 测试与 runtime 目标相关区段（约 80–125、195–326 行）、`src/driver/cli.py`（`cli_opt_level`/`cli_cmd_build` 等）、`tools/table_suite.py`（清单校验/报告校验/CLI）、`tools/win_corpus.py`（选例与 skip 相关行）、`tools/compile_suite.py`（expect/unsupported 判定相关行）

**抽样/静态扫描（未逐行通读）**

- 全部 `docs/**/*.md` 的 `runtime/*.c`、`tests/run/*.py`、`tools/*.py`、`tests/*.sh` 路径引用（脚本化提取并 `Test-Path` 核验）；`docs/design/*`、`docs/guide/*`、`docs/reference/language.md`、`compatibility.md`、`type-narrowing.md` 等只做了定向 grep 与计数核对。
- `tools/dev.py`、`impact.py`、`architecture.py`、`win64_corpus.py`、`win_smoke.py`、`win_corpus.py` 主体：依据 README 契约 + 关键选择/退出码片段核对，未发现可确认的静默失败 bug（不代表逐行无问题）。
- `tests/` 顶层其余脚本（`cache_*.sh`、`modcache_*.sh`、`mode3_*.sh`、`opt_levels.sh`、`traceback_lines.sh` 等）仅列名/抽样。
- `runtime/` 目录树、`tests/runtime/`、`tests/run/`、`tests/compiler/standalone_cases/` 实际文件清单；`git show HEAD:CMakeLists.txt` 与未提交 diff。

**未覆盖**：`docs/reference/language.md`（1383 行）与 `compatibility.md`（666 行）的语义级逐条核对；各 `.sh` 在 Windows Git Bash/WSL 下的实际执行（本机未跑 gate）；`tools/*.py` 的运行时行为（未执行编译器/测试）。

## 发现

### [P2] CTest 运行时单测 `pyadamas_dyn_meta` 与 Windows 4 个 runtime 用例在当前 CMake 中消失，文档仍称 Linux 9 项 / Win64 7 项

- **位置**：
  - `CMakeLists.txt:282-294`：`foreach(_rt_test IN ITEMS nanbox_test list_self_suffix_test pending_free_test)`，只有 3 个 `add_test`；且整块在 `if(NOT WIN32)`（282 行）内。
  - `CMakeLists.txt:296-318`：`pyadamas_compiler_smoke`、`pyadamas_value_and_handoff`、`pyadamas_register_liveness`，以及仅 Linux 的 `pyadamas_vector_paths`、`pyadamas_application_paths`。
  - `CMakeLists.txt:280`：`set(_pa_native_checks_deps compiler)`（仅依赖编译器）；`CMakeLists.txt:321` 的 `native_checks` 目标随之只含编译器。
  - 对照 HEAD：`git show HEAD:CMakeLists.txt` 中 Linux 块（约 478–506 行）与 Windows 块（约 509–541 行）都定义并注册了第 4 个运行时测试 `dyn_meta_test`（`pyadamas_dyn_meta`），并加入 `native_checks` 依赖（HEAD 572、574 行）。
  - 文档仍写旧数量：`docs/development/testing.md:18`（Win64 “native CTest (7 items)”）、`:36`（Linux “9 items”）、`:45`（“Linux registers 9 items (**4 runtime tests** + compiler smoke + 4 Python-driven tests)”；Windows “7 items (4 runtime tests + …)”）、`:65`、`:67`（“22 units” 之外的 CTest 描述）；`tools/README.md:122-125`（Win64 “native CTest (7 items)”）；`AGENTS.md:61`（“Linux CTest 9 items / Win64 7 items”）。
- **类别**：测试设施（测试覆盖盲区）/ 文档不一致。
- **证据**：
  - 磁盘上 `tests/runtime/dyn_meta_test.c` 仍存在，文件头说明它直接构造 class metadata/vtable/MRO/name table 并校验 name→slot 解析（动态分发 ABI 的底层契约）；`docs/reference/known-issues.md:52-53` 还记录过为其修 Linux 链接（补 `int pa_nanbox_on;` stub）。
  - 全仓检索 `dyn_meta_test`/`pyadamas_dyn_meta`：除 `known-issues.md` 外，**没有任何 `tools/`、`bootstrap/`、CI 或脚本再引用它**（不像 `tests/runtime/sort_allocation_failure.c` 仍由 `bootstrap/test_codegen.py:81` 以 `--wrap_malloc` 方式驱动）。
  - gate 的 CTest lane 只依赖 `ctest --no-tests=error`：`bootstrap/gate.py:231-233`（Linux）、`:165`（Win64）。`--no-tests=error` 只在“零个测试”时失败；当前 Linux 仍有 8 项、Windows 仍有 3 项，因此 gate 不会因少了 `dyn_meta` 或 Windows runtime 用例而变红，也没有断言 CTest 总数。
  - 计数核对：当前 Linux = 3 runtime + 1 smoke + 4 Python = **8**；Windows 因 `if(NOT WIN32)` 包住全部 3 个 runtime 测试，且 vector/application 也仅 Linux，只剩 smoke + p0 + register = **3**。
- **触发场景**：任何人按文档运行 `ctest --test-dir build/native`（或 `build/win`）并对照“9/7 项”；或后续改动 class 布局、vtable/MRO、动态 name 解析时，原有的 C 层回归不再进入 gate/CI。
- **影响**：动态分发/对象布局 ABI 的一条自动化回归静默丢失（Windows 侧同时少了 3 个 C runtime 用例）；文档与实际验收项不符。考虑到 `runtime/` 正从 C 实现迁移到 `runtime/selfhost/*.py`（现有 129 个 `.py` 内核模块），这可能是未完成重构的临时状态；但当前工作树中**未发现替代的 CTest/脚本覆盖**，也无说明性注释或文档标注“已移除/被 X 取代”。
- **修复建议**：若新 runtime 仍可编译，在 CMake 重构中恢复 `dyn_meta_test` 的 `add_executable/add_test` 与 `native_checks` 依赖（含 Windows 分支）；若确实废弃，应删除 `tests/runtime/dyn_meta_test.c` 与 `known-issues.md:52-53` 的“仍在跑”暗示，或把等价检查接入 `bootstrap/test_*.py` 并在 `testing.md`/`tools/README.md`/`AGENTS.md` 改成实际数量。建议给 gate 增加“CTest 数量/名称快照”校验，避免以后再次静默丢测试。
- **置信度**：高（当前 CMake、HEAD diff、文件存在性、无替代引用均已核实）。“删除是否有意为之、是否已有 Python 等价覆盖”为**中**，静态审计无法确认；这是未提交重构的一部分（`CMakeLists.txt` 状态为 `M`）。

### [P2] 语料规模的“当前值”文档过期：merge 核心 245 实际为 288，全量 944（934+10）实际为 988（978+10）

- **位置**：
  - `docs/development/testing.md:16`：merge “runs the `REQUIRED+EXTRA` core dual-tier corpus (**currently 245 cases**)”；`:53`：Win64 报告与 `select_cases(full=True)` 精确一致，“**currently 944 files**”；`:70`：“currently **944** files = **934** `tests/run/*.py` plus **10** fixed named special cases”。
  - `tools/README.md:56`：`--merge` “`REQUIRED+EXTRA` core dual-tier corpus (**245 cases**)”。
  - 代码：`tools/selfhost_standalone.py:349-366`（`select_cases`），`REQUIRED`/`EXTRA` 定义于同文件（`REQUIRED` 列表约 100–240 行）；`bootstrap/gate.py:301-317`（merge 不传 `--all/--subset`，O0/O2 调 `selfhost_standalone.py`）；`tools/win_corpus.py:399-408`（无 `--core/--subset/--case` 时 `full=True`）。
- **类别**：文档与代码/测试设施计数不一致。
- **证据（只读导入，`PYTHONDONTWRITEBYTECODE=1`）**：
  - `tests/run/` 顶层 `*.py` = **978**（另有一个 `__pycache__` 目录；`git ls-files tests/run` 共 995 个跟踪文件，差额为非 `.py` 资源/说明文件）。
  - `REQUIRED=278`、`EXTRA=10`；`select_cases()`（merge 默认）= **288**；`select_cases(full=True)`（light/release/win64 全量）= **988**；`select_cases(subset="micro")=6`、`subset="smoke")=24`。
  - 278 个 `REQUIRED` 文件名在 `tests/run/` 全部存在；10 个 `EXTRA` 路径全部存在。
  - 历史测量段 `docs/development/testing.md:76`（“earlier 939-case corpus”）与 `:81`（“206 cases + 10 specials”）明确标注为既往基线，不算过期；但 `:16/:53/:70` 是无日期的“当前/精确匹配”表述，与当前磁盘计数冲突。
- **触发场景**：读者据文档判断 merge/Win64 覆盖规模、核算覆盖率或写发布说明；维护者用旧数字做 gate 报告核对。
- **影响**：不会造成错误通过（gate 对选中集合是动态比较，Win64 还校验文件名逐一相等，`testing.md:53`、`tools/win_corpus.py` 的 `verify_report` 逻辑），但文档给出的验收规模错误，且容易掩盖“REQUIRED 持续增长但文档未更新”的趋势。
- **修复建议**：以一次实际 gate/standalone 运行的 `selected` 与机器可读报告更新 `245→288`、`944/934→988/978`，并注明统计口径（顶层 `*.py`、`EXTRA=10`、是否含被归类为 reject/module_reject 的条目）与测量日期；或把数字改成“以 `select_cases()` 输出/报告 JSON 为准”，避免手写易腐数字。
- **置信度**：高（文件数与列表长度均实际计算）。注意：报告里的 `ok/skipped/failed` 还受运行时分类影响，本发现只针对**选择列表规模**，未运行编译器，不能确认通过数。

### [P2] 多篇“当前态”文档仍引用已不存在的旧 C runtime 源文件（`rt_any.c`、`rt_class.c`、`rt_core.c` 等 15 个路径）

- **位置（当前态/导航类文档，示例）**：
  - `docs/index.md:40`：container-boundary “Main sources … `runtime/rt_class.c`”；`:41`：dynamic-representation “`runtime/rt_any.c`, `runtime/rt_json.c`”；`:59`：GC 文档 “`runtime/rt_core.c`”。
  - `docs/reference/container-boundary.md:14`：`runtime/rt_class.c`。
  - `docs/reference/known-issues.md:37`（`runtime/rt_dyn.c`）、`:40-41`（`runtime/rt_any.c`、`rt_str.c`、`rt_core.c`、`rt_format.c`、`rt_dyn.c`）、`:44`（同上 + `src/lower/...`）、`:46`（`runtime/rt_internal.h`、`runtime/rt_any.c`）。
  - `docs/development/debugging.md:169,193`：`runtime/rt_any.c`。
  - `docs/reference/language.md:1335`：`runtime/rt_buffer.c`。
  - 另有历史/评审快照 `docs/design/gc.md:9,15,90,97,285,288,290`（`rt_core.c`/`rt_dict.c`/`rt_list.c`/`rt_dyn.c`）、`docs/design/exceptions.md:34,462,472,477,494`（`rt_exc.c`/`rt_debug.c`）、`docs/design/runtime.md:140,338`、`docs/design/runtime-review.md:24`（`rt_sort.c`）、`docs/design/p0-review.md:161`（`rt_gen.c`）、`docs/design/p2-review.md:98-99`（`rt_time.c`、`runtime_selfhost_random.c`）。
- **类别**：文档与当前代码结构不一致（失效源码路径）。
- **证据**：对 `runtime/` 递归列文件，顶层现存 C 仅 `rt_cffi.c`、`rt_core_gc_stats.c`、`rt_eh.c`、`rt_gc.c`、`rt_net.c`、`rt_net_win.c`、`rt_personality.c`、`rt_rc.c`、`rt_subprocess*.c`、`rt_vthread*.c`、`rt_win32_init.c`、`rt_win_abi.c`，以及 `arm64/scalar.c`、`win_min/rt_win_min.c`、`win_shim/win_shim.c`；旧的 `rt_any.c/rt_str.c/rt_core.c/rt_format.c/rt_dyn.c/rt_class.c/rt_json.c/rt_dict.c/rt_list.c/rt_buffer.c/rt_exc.c/rt_gen.c/rt_debug.c/rt_random.c/rt_time.c/rt_sort.c` 均不存在。新的对象/字符串/容器/JSON 实现主要以 Python 内核位于 `runtime/selfhost/`（129 个 `.py`，如 `any_num_cmp.py`、`class_dyn.py`、`dict_core.py`、`list_core.py`、`json_parser.py`、`core_str_finish.py`、`formatting.py` 等），公共 C 声明拆到 `runtime/rt_api_*.h` 与 `rt_*_internal.h`。符号并非全部消失：例如 `pa_dyn_none` 仍出现在 `runtime/rt_api_values.h`、`rt_json_value.h`、`rt_subprocess_*.c`、`rt_vthread.c`。
  - 注意：`known-issues.md:52` 的 `tests/runtime/dyn_meta_test.c` 是**存在的**（初版扫描把 `tests/` 前缀裁掉造成误报），不要把它并入“缺失路径”。
- **触发场景**：开发者按文档路径找运行时实现、断点或历史修复点；新贡献者据此判断模块边界（`docs/index.md:48-64` 还把 `runtime/rt_*.c` 作为多篇设计文档的“Main sources”）。
- **影响**：源码导航与调试指引失效；`known-issues.md` 的“Fixed”表本应是修复出处索引，其中多个文件路径已无法打开（它们是正文文本而非 Markdown 链接，`tools/check_docs_links.py` 不会检查）。历史评审文档（p0/p1/p2-review、runtime-review）记录的是重构前快照，可保留，但建议加“重构前路径”标注，避免与当前导航混淆。
- **修复建议**：对**当前态**文档（`index.md`、`container-boundary.md`、`known-issues.md`、`debugging.md`、`language.md` 中仍作为现状描述的部分）把旧 C 文件名映射到 `runtime/selfhost/*.py` 与 `rt_api_*.h`（或改为“旧实现已迁移，见 X”）；历史评审表可显式标注“路径为重构前”。`docs/index.md:56` 的 `runtime/rt_*.c` 通配仍部分成立（GC/RC/异常/线程/网络/进程仍为 C），无需整行删除。
- **置信度**：高（“这些路径当前不存在”经递归清单与 `Test-Path` 双重确认）；“每个符号都有一一对应的新文件”为**中**（未做函数级映射，`pa_dyn_none` 等仅抽样确认仍有声明/使用）。

### [P2] 手工 GC 等价回归 `tests/gc_conservative.sh` 使用已被拒绝的 `-O1`，当前必然在编译阶段失败

- **位置**：`tests/gc_conservative.sh:22-26`
  ```bash
  if ! "$PA" build -O1 -o "$prog" "$src" > "$work/build.log" 2>&1; then
      echo "  build 161: FAILED"
      sed -n '1,6p' "$work/build.log"
      exit 1
  fi
  ```
  拒绝逻辑：`src/driver/cli.py` 的 `cli_opt_level`（约 324–330 行）只接受 `-O0/-O2/-O3`：
  ```python
  if a not in ("-O0", "-O2", "-O3"):
      return False
  ```
  而 `cli_cmd_build`（`src/driver/cli.py:369` 起）在 `:395-399` 对未被识别的级别调用 `cli_bad_opt_level`：
  ```python
  if cli_opt_level(request, a):
      i += 1; continue
  if a in ("-O1", "-Os", "-Ofast"):
      return cli_bad_opt_level(a)
  ```
  `cli_bad_opt_level` 输出 “not supported by the selfhost frontend (use -O0, -O2 or -O3)” 并返回 **3**。
- **类别**：测试设施（过期脚本）/ 文档与代码行为不一致。
- **证据**：`docs/development/testing.md:124,144` 与 `tools/README.md` 均明确 `-O1/-Os/-Ofast` 被拒绝；`AGENTS.md` 也写明 selfhost 前端只支持 `-O0/-O2/-O3`。`tests/gc_strategy.sh:18,73` 用的是 `-O2`，不受影响。
  该脚本不在 gate 任务列表（`bootstrap/gate.py:224-297` 的 layout/ctest/compile_suite/各 test_* 中没有它），`tests/README.md:26-29` 的“active gate/CTest entries”也未列它，因此不会造成 CI 假绿或假红，属于**手动回归脚本腐化**。
- **触发场景**：维护者按 `tests/gc_conservative.sh <build> <compiler>` 复现保守 GC 模式等价性时，脚本在第一步 `build -O1` 就 `exit 1`，无法执行后续默认/保守输出比对（脚本 `:28` 的 expect 提取、`:36-52` 的 diff 都不会运行）。
- **影响**：一条针对 GC 根/保守扫描的历史回归（注释引用 3.10 节的 161 个 segfault 与 `closure_cycle_gc_skips_finalizer.py`）实际不可运行；错误信息是选项不支持而非 GC 失败，容易误判为编译器回归。
- **修复建议**：把 `-O1` 改为受支持的 `-O0` 或 `-O2`（该用例比较的是 GC 模式输出，优化级别不是断言核心；若要保持原意图可两种都跑），并更新脚本头注释中的级别说明。若该脚本已被 `tools/run_targeted_asan.sh` 或 gate 取代，应在 `tests/README.md` 明确标注废弃/删除，避免保留必然失败的入口。
- **置信度**：高（CLI 拒绝路径与脚本失败处理均已读源码确认；未实际执行，因为需要构建产物且只读约束）。

### [P2] 文档中唯一被链接检查器确认的失效相对文件链接：`docs/design/p2-review.md:99` 指向已删除的 `bootstrap/runtime_selfhost_random.c`

- **位置**：`docs/design/p2-review.md:99`
  ```markdown
  ... [runtime_random.c](../../bootstrap/runtime_selfhost_random.c) ...
  ```
  实际行内容为对 `runtime_selfhost_random.c` 的 Markdown 链接（同段还引用 `runtime_time.c` 等）。
- **类别**：文档（失效链接）。
- **证据**：
  - `git status --porcelain -- bootstrap/runtime_selfhost_random.c` 输出 `D  bootstrap/runtime_selfhost_random.c`（工作树/暂存区删除）；新实现为 `runtime/selfhost/random.py`、`random_mod.py`（`runtime/selfhost/` 下现存）。
  - 只读运行 `python tools/check_docs_links.py`（脚本仅 `os.walk`/读文件，不写仓库）输出：
    `docs\design\p2-review.md:99: 链接指向不存在的文件: ../../bootstrap/runtime_selfhost_random.c`
    `检查 766 个相对链接，1 个失效`，退出码 1。
- **触发场景**：读者在 GitHub/编辑器点击该设计评审中的源码链接，得到 404；也说明 `check_docs_links.py` 目前没有被任何 gate lane 调用（`bootstrap/gate.py` 的任务列表未见），否则该删除会让文档检查失败（取决于是否接入 CI；本次未查 `.github/workflows`，列为待验证）。
- **影响**：历史评审中的取证链接失效。该文件属于带日期的 P2 评审快照，严重度低；但这是“可被自动检查发现且当前确实失败”的具体条目。
- **修复建议**：把链接改到 `runtime/selfhost/random.py`（或对应 `random_mod.py`），或按历史快照约定使用 `git show <rev>:bootstrap/runtime_selfhost_random.c` 形式（`docs/index.md:93-95` 已规定用 `cpp-final:`/`git show` 表达被删 C++ 路径，可同样适用于被删的生成 C 文件）。建议把 `tools/check_docs_links.py` 接入 CI 或 `tests/check_size.sh` 末尾（可选）。
- **置信度**：高（删除状态与检查器输出一致）。

## 备注 / 待验证线索

1. **`check_docs_links.py` 不检查锚点，且有意跳过无扩展名/无 `/` 的目标**（`tools/check_docs_links.py:8` 文档串、`:45-47`）。本次额外做了静态 GitHub 风格 slug 扫描：仅 5 个带 `#fragment` 的相对链接，**未发现**高置信失效锚点（中文标题按 NFKC/小写/去标点/空格转 `-` 近似）。因此这是“覆盖局限”而非已证实缺陷，不单独计发现；若后续要报“失效锚点”，需注意 GitHub 对重复标题追加 `-1/-2`、以及代码围栏/行内代码中的伪链接已被该脚本剥离（`strip_code`，:20-25），但当前锚点扫描对重复标题的处理较粗略。
2. **`check_src_lint.py` 的轮次注释正则对 ASCII 连字符后缀有一个理论缺口**：`ROUND_COMMENT_PY_RE`（`:35`）在 `R\d+[a-zA-Z]?` 之后要求空白/冒号/中文标点/行尾，**不含 ASCII `-`**，故 `# R43-SPLIT-HEADER` 不会被 `check_no_round_comments` 命中。但 `tools/selfhost_split_check.py:25,79` 用精确子串 `R43-SPLIT-HEADER`/`R39-SPLIT-HEADER` 检查 parser/desugar/typecheck/asm/lower/pc 六个组；当前 `src/` 全树这两个标记计数为 **0**。残余风险仅在非 split 组（shared/facts/number/lexer/ir/opt/arm）写入同类标记时，且 `check_src_lint` 本身不在 `bootstrap/gate.py` 的 lane 列表里（疑似手动/CI 工具）。无当前违规，列为低优先工具健壮性问题，未计 P2 正式发现。
3. **`tests/check_size.sh` 的 runtime 清单契约当前自洽，但覆盖面有明确边界**：`:38-46` 要求 `CMakeLists.txt` 中单行 `set(PYADAMAS_RT_PARTS ...)` 与 `runtime/*.c`（排除 `rt_win32_init.c`、`rt_win_abi.c`）一一对应；实测 CMake 为 13 个裸名（`core_gc_stats rc gc eh subprocess subprocess_posix subprocess_win personality cffi vthread vthread_switch net net_win`），顶层 15 个 `.c` 正好减去 2 个 Win 文件。子目录 `arm64/`、`win_min/`、`win_shim/` 以及 `runtime/selfhost/` 内核不参与该集合（由 CMake 其他规则/`runtime_selfhost_build.py` 构建），`:47-51` 的行数统计用 `rglob` 仅作 advisory。新增 runtime 顶层 C 文件若忘记加入 CMake 单行清单会**响亮失败**（元组解包/集合不等），不是静默通过；但“子目录 C 是否纳入构建”靠 CMake 其它 GLOB/规则，本脚本不验证。
4. **`table_suite.py --check-manifest` 未列入 `tools/README.md:308-315` 的选项表**，但 `tests/README.md:39,63` 与脚本 `:562` 都支持它（实现完整：校验 source 存在、禁止内联 source/expect/modules、P0 目录无未索引项、run 用例必须有 expect 块，`check_manifest_index` 见 `:495-523`）。属文档遗漏，影响很小；建议补到 tools/README 选项列表。`table_suite.verify_report`（`:526-537`）只接受 `ok/skipped` 与白名单 skip reason；失败行由进程退出码（main 末尾）体现，未发现“失败被当成功”的路径（未逐行读到 main 最末退出逻辑，建议主控必要时复核 `:580-680`）。
5. **编译套件的空期望不会静默通过**：`compile_suite.py:108` 把空诊断片段标为 `missing_expectation` 失败态；`first_line`（`:41-45`）对首行前缀缺失会抛错；modules 输出做整行归一化比较（`:174-177`）。未发现明显假阴性。
6. **P0/P1 数量为 0**：本轮在“工具正确性/测试设施/文档”范围内未确认会导致错误编译结果、内存破坏或数据损坏的问题。最严重的是 P2-1（ABI 回归测试脱离 gate）与 P2-2（验收数字失真）；若主控核实“`dyn_meta_test` 被无意删除且无等价覆盖”，建议把 P2-1 上调为 **P1（测试设施盲区/契约回归）**。
7. **未验证的跨模块线索**（需运行或进一步读实现，不在本分区下定论）：
   - `docs/reference/known-issues.md:70-87` 的两条剩余限制（导出包函数的动态 `**kwargs`、`np.gradient` 返回 `ndarray` 而非 `list`）可能已被 `src/lower/lower_pymod*.py`、`lower_methodargs.py` 等近期改动解决或改变；静态搜索未找到明确的 “unsupported **kwargs in exported” 诊断，也未跑对应包导出用例，无法确认。建议下一轮用 `tests/run` 中 `**kwargs`/`gradient` 相关用例与实际编译器验证后更新 known-issues。
   - `docs/development/testing.md:124,144` 称默认 `-O2` 为 32 个 pass、`-O3` 为 33 个；`tools/selfhost_manifest.py` 的 `opt` 组有 28 个文件，pass 实际数量由 `opt_pipe_plan` 动态生成，未展开计数（文件数≠pass 数），故未报“数字错误”；如要核对应以一次 `--opt-report`/计划输出为准。
   - `docs/development/testing.md:86` 称 `semantic_diff` 总预算 235 秒、固定 16+4×2=24 程序；`bootstrap/semantic_diff.py` 未逐行审计预算与退出码，仅确认 gate 以 `--seeds 2 --seconds 120` 调用（`gate.py:270-271`）。
   - 文档中 `D:/code/py/pya-dogfood/...` 为仓库外绝对路径（`known-issues.md:11-15`），无法在本仓核验；它们不是 Markdown 相对链接，链接检查器不覆盖。
