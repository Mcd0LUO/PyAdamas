# PyAdamas 审计处置状态（2026-12-31）

> 基线：`HEAD=8aecaa18`。工作树另有 6 个未提交修改（`docs/design/architecture.md`、`docs/development/development.md`、`docs/development/testing.md`、`src/backend/parse.py`、`stdlib/functools.py`、`tools/README.md`），本轮只新增/修改文档，未触碰它们，也未改动 `01-*.md` … `20-*.md` 原始报告。
> 范围：只记录 2026-12-30 20 分区审计（[00-summary.md](00-summary.md)、`01-*.md` … `20-*.md`、[BRIEF.md](BRIEF.md)）之后仍未收口的条目。P1–P16 修复批次据交接已完成，逐条记录见“同日产出指引”。

## 状态图例

| 状态 | 含义 |
|---|---|
| OPEN-DECISION | 硬缺口，需决策后才能动手 |
| ACCEPTED | 已作为文档化偏差接受，并写入用户可见文档（`docs/reference/compatibility.md`、`docs/reference/known-issues.md`），不再按缺陷跟踪 |
| LOW-CONFIDENCE | 审计自评低置信、未最小复现的潜在问题；保留观察，不据此改代码 |
| 待复核 | 本轮未逐条核对，状态以同日产出的 22 号报告为准 |

## A. 硬缺口（OPEN-DECISION）：Win64 完整运行时 `rt_win64_full.a` 构建目标退役

### 现状（已复核）
- `CMakeLists.txt:165-168` 只定义 `pyadamas_rt_win_min`（由 `runtime/win_min/rt_win_min.c` 生成 `rt_win_min.o`）；`CMakeLists.txt:172-176` 在 `_pa_target_win64` 时发出 WARNING："Full Win64 C runtime (rt_win64_full.a / rt_win64_seed.a) is unavailable after retiring 65 runtime/rt_*.c units; only pyadamas_rt_win_min can be built on Win64."
- 全仓已无 `pyadamas_rt_win64` 目标定义（仅旧文档、测试断言、CI 命令仍引用它）。

### 仍强制依赖 `rt_win64_full.a` 的位置
- 构建入口：`bootstrap/build.py:201`（向子构建传 `PYADAMAS_WIN64_RT=<build>/rt_win64_full.a`）、`bootstrap/build.py:299-301`（缺失即 `SystemExit "Missing rt_win64_full.a; build the runtime target first"`）；`bootstrap/parallel.py:149-157`（`win64_runtime()` 默认返回 `rt_win64_full.a`，仅 pre-TLS seed 改用 `rt_win64_seed.a`）。
- 门禁：`bootstrap/gate.py:797-798`（`--win64` 读取并哈希 `<dir>/rt_win64_full.a`）、`bootstrap/gate.py:929-930`（`build_targets("win64")` 返回 `["compiler", "pyadamas_rt_win64"]`，该目标已不存在）、`bootstrap/gate.py:686,905`（报告记录 compiler/runtime 双 sha256；跨报告一致性校验见 `gate.py:438,451,481`）。
- 验证 / CI：`bootstrap/verify_win64.py:49`；`.github/workflows/selfhost.yml:253`（`cmake --build build/native --target pyadamas_rt_win64`）、`:258`（`PYADAMAS_WIN64_RT: build/native/rt_win64_full.a`）。
- 工具：`tools/win_smoke.py:85`、`tools/win_corpus.py:375,405`、`tools/compile_suite.py:206`、`tools/multilang_bench.py:269`、`tools/table_suite.py:580`。
- 编译器链接查找：`src/backend/abi.py:111-120`（`TARGET_WIN64` 先找 `rt_win64_full.a` / `win64/rt_win64_full.a`，找不到才退到 `rt_win_min.o` / `win64/rt_win_min.o`）。
- 单元测试断言：`bootstrap/test_build.py:21`、`bootstrap/test_gate.py:130`。
- 仍按完整运行时描述的文档：`bootstrap/README.md:494,552`；`tools/README.md:600,628,635`（该文件已有未提交修改，本轮未改）；`docs/reference/targets.md:15,37-38,60,70,76`；`docs/development/testing.md:61,70,193`（`testing.md:61` 已注明该目标当前退役、干净主机使用前需恢复）。

### 旧产物事实（均不能作为当前证据）
| 产物 / 报告 | 修改时间 | sha256 前缀 | 说明 |
|---|---|---|---|
| `build/win/pyadamas.exe` | 2026-12-31 19:37 | `6589b74baa347251` | 当前重建的编译器 |
| `build/win/rt_win64_full.a` | 2026-12-26 22:06 | `f25191543317afa2` | 旧归档，早于当前编译器 |
| `build/native/rt_win64_full.a` | 2026-12-19 18:53 | `64e708ee9ca4871c` | 旧归档，早于当前编译器 |
| `build/win/gate-win64.json` | 2026-12-26 16:58 | 报告记录 bin `adb58cfa…`、rt `ecfe6961…` | 旧报告；其记录的 rt sha 与现存 `build/win/rt_win64_full.a`（`f251…`，22:06 覆盖过）也不一致 |
| `build/native/gate-merge.json` | 2026-12-26 16:10 | 报告记录 bin `c21d5f7a…`、rt `080fd559…` | 旧报告，与当前编译器不符 |

`gate.py` 会分别在运行前后哈希 compiler 与 runtime 并要求报告中的 `binary_sha256` / `rt_sha256` 全部一致（`bootstrap/gate.py:438,451,481,686,797-799`）；旧 `.a` 过不了当前编译器的校验，旧报告也不能当作当前 HEAD 的证据。

### 两条出路与待决策点
1. **恢复 Win64 完整运行时产线**：重建 `pyadamas_rt_win64`（及 `rt_win64_seed.a`）、重新生成归档并重跑 `--win64` 验收。方案由同日产出的 `docs/development/win64-runtime-plan.md` 给出（见“同日产出指引”）。
2. **正式把 `--win64` 验收降级为 `rt_win_min.o` 的有限验收**，并清理 / 参数化上列强制检查：`gate.py:929-930` 的构建目标、`gate.py:797` 与 `parallel.py:150`、`build.py:300`、`verify_win64.py:49`、`selfhost.yml:253,258`、各 `tools/*.py` 的默认文件名、`abi.py:116` 的查找顺序，以及对应文档与两项单元测试断言。

待决策：选 1 还是 2；若选 1，是否先处理 `gate.py:930` 对已退役目标的构建依赖；若选 2，`win_min` 有限验收保留哪些 lane、哪些固定记为 skipped，需要主代理确认。

## B. 已核对仍存在的残余项

### B1. 子进程超时只终止直接子进程、`TimeoutExpired` 不带 stdout/stderr（ACCEPTED）
- 位置（复核一致）：`runtime/rt_subprocess_posix.c:295-307`（超时只 `kill(pid, SIGKILL)` + `waitpid`，关闭管道并 `free(obuf/ebuf)` 后 `pa_raise_c("TimeoutExpired", msg)`）；`Popen` 路径同见 `rt_subprocess_posix.c:616`。Windows：`runtime/rt_subprocess_win.c:505-514`、`:531-544` 只 `TerminateProcess(hproc, 1)` 终止直接子进程句柄并释放已收集输出；`Popen` 路径 `rt_subprocess_win.c:831`。
- 文档现状：`docs/reference/compatibility.md:54` 已记录 `subprocess` 的限制，包括 `start_new_session`、`communicate(timeout=)` 未实现且编译期显式拒绝，异常属性（如 `.returncode`）不支持——因此 `TimeoutExpired` 只有消息，也没有 `.stdout` / `.stderr`。
- 对照（已核对）：CPython 的 `Popen.kill()` 同样只对直接子进程执行 `os.kill(self.pid, sig)`（本机 CPython 3.14 `Lib/subprocess.py:2243`）；PyAdamas 的差异是未提供 `start_new_session` 等进程组入口，而非默认超时只杀子进程本身。
- 建议状态：**ACCEPTED**（`compatibility.md:54` 已覆盖，无需新增条目）。

### B2. Windows 平台 / 并发边界（ACCEPTED）
- **#4 全局 `FIONBIO` 切换**（`15-runtime-net.md:113`）：`runtime/rt_net_win.c:163-179`（`net_win_enter_nb` / `net_win_reassert_nb` / `net_win_leave_nb` 直接 `ioctlsocket(FIONBIO, ...)`，调用点 `:312-508`），显式接口 `rt_net_win.c:615-622`（`pa_net_set_nonblocking`）。同一 socket 不得跨 OS 线程（`PYADAMAS_VT_M>1`）并发阻塞调用。
- **#6 `socketpair` 用 loopback TCP**（`15-runtime-net.md:130`）：`runtime/rt_net_win.c:223-287`。**与审计原文有出入**：当前实现（`:257-276`）会校验 `accept` 到的对端地址/端口与本地 `connect` 源一致，不一致则 `closesocket` 并重试，已不是审计所写的“接受第一个连接且不校验来源”。残余风险是临时端口竞争窗口导致的 accept 重试 / 被本地进程干扰，而非错配交付。
- **#9 `poll` 对非 socket 句柄伪就绪**（`15-runtime-net.md:157`）：`runtime/rt_api_platform.h:103-166`，非 socket 但有效的句柄直接把请求的 `POLLIN|POLLOUT` 写入 `revents`（`:143`），无效句柄报 `POLLNVAL`（`:138`）。
- **#5 vthread 内有限超时同步阻塞整个 M**（`15-runtime-net.md:120`）：`runtime/rt_vthread.c:865-881`（`!vt_current || timeout_ms >= 0` 走同步 `vt_poll`，只有无限等待才进入调度让出）；设计说明见 `docs/design/net.md:199`（Windows 在 vthread 内临时切 `FIONBIO` 并通过 `pa_vt_wait_fd_nowait` 让出）。
- 建议状态：**ACCEPTED**，已写入 `docs/reference/compatibility.md`（`socket` / `net` 行）与 `docs/reference/known-issues.md`（Windows Socket, `poll` and vthread Boundaries）。

### B3. lptr 在 preheader 无条件插入 `field.get`（LOW-CONFIDENCE）
- 位置：`src/opt/lptr.py:309-320` 在 preheader 终止符前无条件插入 `field.get(base, 16)` 缓存初始化，无“基址非空 / 已被 preheader 支配”证明；堆类型门放行 `Optional[list]`（审计正文引 `lptr.py:155-159`）。
- 审计评估：`docs/audit/09-opt-b.md:48`（正文 `:113-115`）自评低置信——只有前端在未证明非空支配时发出 `.unchecked` 下标才可能触发，当前流水线可能不可达。
- 建议状态：**LOW-CONFIDENCE**（先确认前端是否产出该 IR 形状 / 做最小复现，再决定关闭或补支配检查）；仅记录在本文件，不改代码、不写入用户文档。

### B4. `shutil.rmtree` 符号链接 TOCTOU（ACCEPTED）
- 位置：`stdlib/shutil.py:207-230` 仍是 `_islink(path)` 检查 → `os.listdir` → 逐项 `_islink` / `isdir` → `unlink` / 递归删除。静态符号链接会被拒绝，但被遍历目录若在进入时的 `_islink` 检查与随后的 `listdir` / 逐项操作之间被换成指向别处的符号链接，后续删除会作用到链接目标。模块 docstring（`stdlib/shutil.py:19-20`）已自述 "rmtree is a plain recursion (not the fd-based race-free variant)"。
- 审计证据：`docs/audit/17-stdlib-b.md:211`（P2，置信度中）。
- 建议状态：**ACCEPTED**（文档化边界 + 规避：不要对父目录或子项可被不可信 / 共享用户写入的目录调用 `rmtree`），已写入 `docs/reference/compatibility.md` 与 `docs/reference/known-issues.md`。

### B5. 其余 P2 / P3（待复核）
本轮未逐条复核，**不得**据本文件视为已修复。逐条状态以同日产出的 `docs/audit/22-round2-residuals.md`（残余清单）与 `docs/audit/21-round2-fixes.md`（第二轮修复记录）为准。

## 文档收录（本轮写入的用户可见文档）
- `docs/reference/compatibility.md`：主表新增 `shutil.rmtree` 行（符号链接 TOCTOU 边界与规避）和 `socket` / `net` (Win64) 行（`FIONBIO`、`socketpair`、`poll`、vthread 有限超时四条）。
- `docs/reference/known-issues.md`：`Remaining Limitations and Workarounds` 下新增 `shutil.rmtree Symbolic-Link TOCTOU Race` 与 `Windows Socket, poll and vthread Boundaries` 两节（含 Symptom / Scope / Workaround）。
- 低置信的 lptr 条目只保留在本文件（B3）；`known-issues.md` 无合适的内部实现边界章节。

## 验证证据说明
- **P16 / WSL**：据交接，WSL 全量 `gate --merge` 通过；但本机 `build/native/gate-merge.json` 是 2026-12-26 16:10 的旧报告（记录 bin `c21d5f7a…` / rt `080fd559…`，与 12-31 19:37 重建的编译器 `6589b74b…` 不符），不能当作当前 HEAD 的证据。若报告需引用通过结论，应在当前 HEAD 重新运行 `--merge`。
- **Windows**：编译器 `build/win/pyadamas.exe` 已于 12-31 19:37 重建，但 `build/win/gate-win64.json`（12-26 16:58）与两份 `rt_win64_full.a`（12-26 22:06 / 12-19 18:53）均为旧产物，且 `--win64` 验收因 A 项目前无法跑通；在该缺口收口前，不得引用任何 Windows 全量验收报告。
- 本轮只做静态复核与文档修改：未构建、未运行测试、未提交。

## 同日产出指引
以下文件为同日并行产出，截至本文件写入时尚未出现在工作树中；本文不声称其已存在，也不转述其内容：
- `docs/audit/21-round2-fixes.md`：第二轮修复记录。
- `docs/audit/22-round2-residuals.md`：残余项逐条状态（B5 以此为准）。
- `docs/development/win64-runtime-plan.md`：Win64 完整运行时恢复方案（A 项出路 1 以此为准）。

## 更新（2027-01-01，接手收口）

- 工作树已含第二轮两项新 P1 的修复与回归（未提交）：ZIP/TAR 盘符相对路径（`_safe_name` 首组件去盘符；`tests/run/zipfile_basic_ops.py`、`tarfile_extract_safety.py`）；POSIX `subprocess` PATH 缺失不再回落裸名（`rt_subprocess_posix.c` `sp_resolve_path` 返回绝对路径、缺失抛 `FileNotFoundError`；`tests/run/subprocess_posix_closefds.py`）。
- 本轮补修残余：`int.to_bytes` 关键字按源码顺序求值（`src/lower/intbytes.py`，回归 `tests/run/to_bytes_keyword_order.py`）；`rt_vthread.c` 两处超时截断钳制（`vt_nanosleep_ms` 分块、`vt_poll_ready` 入参钳 `INT_MAX`）；`stdlib/curl_glue.c` 对 `method`/`headers` 的 CR/LF 做 C 层拒绝。
- 文档补齐：`compatibility.md` 增 dataclass `compare=/repr=` fail-closed 行、超时不杀进程组、`shell=True` 不转义、`with` 目标/`__exit__` 条件，更新 vthread 有限超时描述；`known-issues.md` 同步；`weakref.md`/`mn-concurrency.md`/`vthread.md` 补迁移说明。
- 仍开放：Win64 完整运行时产线（A 项，OPEN-DECISION，方案见 `docs/development/win64-runtime-plan.md`，未动）；lptr preheader 低置信项（B3）；tar/zip 校验-写入间 TOCTOU 与 `rt_vthread.c` 通用入口有限超时（已文档化）。

## 更新（2027-01-01 晚，Win64 运行时）

- `pyadamas_rt_win64` 目标已恢复：13 个共享 C part + rt_win32_init/rt_win_abi/win_shim/posix_compat + 自举桥/叶/模块（COFF 分支）→ `rt_win64_full.a`；导入/导出闭合由 `bootstrap/win64_rt_exports.txt` / `win64_rt_imports.txt` 校验。`runtime/win_shim/posix_compat.c` 提供 Linux 布局的 POSIX 入口（stat/statvfs/tm/poll/dirent/iconv、UTF-8 路径包装、stdio/environ 数据符号）。
- 已验证：CMake 目标构建归档、编译器重链并运行；`int_bytes_signed`、`zipfile_basic_ops`、`tarfile_extract_safety` 等通过；76 个运行时相关用例失败数 35→19（其余多为 posix-only/平台期望差异）。
- 仍开放：自举 path 模块（os_path_mod/path_pure_mod/path_mod）在 Win64 上仍是 POSIX 字符串规则，`C://...` 驱动盘路径未按绝对路径解析（编译器需设 `PYADAMAS_WIN64_RT` 才能定位同目录运行时）；Linux `rt.o` 未在本次重跑。

## 更新（2027-01-01 收尾，Win64 路径语义）

- 自举 path/os 模块（path_pure_mod、os_path_mod、path_mod、os_mod）按 `pa_host_is_windows()` 分支实现 ntpath/WindowsPath 规则（盘符、UNC、root、join/split/normpath/abspath/relpath/expanduser、Path 各方法、glob、makedirs）；输出分隔符风格跟随输入（`/` 输入保持 `/`），POSIX 分支未改。
- `runtime/win_shim/posix_compat.c` 增加 clock_gettime/nanosleep/递归 pthread_mutex_* 自实现与 64 位 fseeko/ftello；`stat` 以卷序列号+文件索引填 st_dev/st_ino（samefile 正确）；`iconv_open` 返回 intptr_t 修复 -1 比较；新增回归 `tests/run/os_path_windows_rules.py`。
- 验证：编译器无需 `PYADAMAS_WIN64_RT` 即可定位同目录运行时；76 个运行时相关用例中 69 个可运行项全部通过（7 个 posix-only/requires-symlink 按标签跳过）；`subprocess_env_more` 因去除 libwinpthread 依赖恢复通过。

## 更新（2027-01-01 第二轮审计 P1 + P2 修复批次，Win64 定向验证）

- **已修复并在 Win64 验证通过**（最终构建 `binary_sha256=ce2e4e9fd7820858...`、`rt_sha256=93d2c2709a005f28...`）：
  - `06-P1` / `06-P2`（`src/lower/builtin2_a.py`）：`enumerate()` 先求值可迭代对象、再在 temp slot 保活下求值 `start`；`builtin_single_keyword` 放行空 `**{}`。回归：`tests/run/enumerate_eval_order.py`（`-O0`/`-O2`）。
  - `10-P1`（`src/lower/op_eq.py`、`src/backend/emit.py`、`src/backend/emit_alu.py`）：`Optional[str]` / `Optional[bytes]` 双可选相等/不等生成 NULL 安全分支（改用 `e_store_slot` 与 `int 0` 比较）；验证 `-O2` 内联时额外发现并修复 `gen_cmp_branch`/`gen_cmp` 未校验右操作数类型导致 `cmp.eq %str_const, %int_0` 误入字符串内联比较解引用 `0x8` 的缺陷。回归：`tests/run/optional_str_equality.py`（`-O0`/`-O2`）及跨类型 `str | None == bytes | None` 内联验证。
  - `04-P2`（`src/lower/intbytes.py`）：移除 `from_bytes`/`to_bytes` 对 `Name` 标识符的字面量回退。回归：`tests/unsupported/to_bytes_var_order.py`（`check`/`build`）。
  - `19-P2 #1` / `#2`（`runtime/selfhost/random_mod.py`、`runtime/selfhost/str_numconv_mod.py`）：`pa_random_randrange` 拒绝 `step == 0` 并在 `u64` 内计算全区间宽度与步长绝对值；`pa_str_to_f64` 拒绝 `(` / `)` 以统一拒绝 `nan(payload)`。回归：`tests/run/random_randrange_full_int64.py`（`-O0`/`-O2`）。
  - `17-P2 #1`（`stdlib/zipfile.py`、`stdlib/tarfile.py`）：盘符前缀剥离与 `tarfile._linkname_within` 盘符拒绝限定为 `os.name == "nt"`。回归：`tests/run/archive_drive_prefix_platform.py`（`-O0`/`-O2` 及 CPython 3.14 对照）与 `tarfile` 内联验证。
  - `01-P2 #1` / `#2` / `#3`（`src/frontend/{class_desugar,frontend,atom,parser_methods2,desugar_dataclass}.py`）：类体推导式海象运算符报错、嵌套上限收紧至 150 并捕获 `RecursionError`、`@dataclass` 过滤被遮蔽的 `field` 别名。回归：`tests/fail/class_comp_walrus.py`、170 层嵌套括号与被遮蔽 `field` 内联检查。
  - `02-P2 #1` / `#2` / `#3` / `#4`（`src/typecheck/{decl,expr,main,stmt}.py`、`src/lower/{builtin2_a,builtin3}.py`）：`nonlocal` 同步外层 `Var` 声明信息；`sum()` 扫描全部元组元素（验证中发现 lower 仍只读 `elems[0]` 导致 `sum((1, 2.5))` 按整数加 IEEE-754 位模式，已同步补上 `sum_builtin_ret_ty` 与 `sum_hetero_tuple`）；方法默认值检查透传 `kw_star`（补齐 `Checker` 包装与两个调用点）；`scan_self_writes` 跳过重绑定 `self` 的嵌套函数（剥离 `:<annot>` 与 `/`）。回归：`tests/fail/nonlocal_float_conflict.py`、`sum((1, 2.5))` 等 `-O0`/`-O2` 内联验证与 `method_kwstar_default`。
  - `05-P2 #2`（`src/lower/indirect.py`）：旧间接调用回退在 `dfi > 0 and hv == 1 and nkw > 0` 时 `unsup` fail-closed（默认 `call_binding=True` 下普通局部函数值已走 `gen_call_bind`）。
  - `07-P2 #1`（`src/lower/stmt.py`）：`unknown` 下标赋值拒绝 `big` 键（内联 `check`/`build` 验证）。
  - `18-P2`（`bootstrap/build.py`、`bootstrap/gate.py`）：`build.json` 写入 `rt_sha256`（本次实测已输出），`verify_win64` 对其做一致性校验。
  - `03-P3`（`src/lower/native2.py`）、`20-P2` / `03-P2` / `07-P2 #2`（`tools/README.md`、`docs/design/frontier-assessment.md`、`tests/check_imports.sh`、`docs/reference/language.md`、`docs/reference/compatibility.md`）：同步注释、文档描述与循环导入断言。
- **已修改代码但未在 Linux / ASan 运行时验证**：
  - `15-P2 #1`（`runtime/rt_subprocess_posix.c` 惰性 `getcwd()`）、`15-P2 #2`（`runtime/rt_net.c` `net_sbuf_flush_ex` 返回错误码并在 `net_raise` 前 `net_sbuf_unref`）、`13-P2`（`src/driver/cli.py` `cli_tool_q` 保留尾部 `" -c"` 在引号外）、`17-P2 #2`（`stdlib/urllib/request.py` `try/finally` 关闭并清理失败临时文件）。`rt_net.c` 涉及运行时内存/错误处理路径，合入前需在 Linux 上跑生成代码 `--asan` 验证。
  - `15-P1`（`rt_subprocess_posix.c` 缺失 PATH 不回落裸名）已在前序提交 `4fef3fc3` 修复，Win64 无法运行 POSIX 用例 `subprocess_posix_closefds.py`。
- **验证中顺带发现并已修复（Win64 已验证）**：
  - `runtime/selfhost/dict_mod.py`：精确 RC 模式（`pa_disable_unknown_index` → `rc_index_off = 1`）下，`_key_int_value`、`_hash_key`、`_key_matches`、`pa_dict_set` 仍对 `key < 0 or key >= 65536` 的裸 `int` 键调用 `pa_any_int_box_value` / `pa_any_intlike_box_value`，经 `pilot_pa_unknown_is_heap_slow` 解引用任意 16 字节对齐的整数（如 `INT64_MIN`、`INT64_MIN + 16`、`INT64_MAX - 15`、`0x100000`、`0x10000000000`、`0x00007fffffffffe0`），导致 `set[int]` / `dict[int, V]` 崩溃（退出码 `3221225477`）。已在上述入口（及无所有权键值的 `_gc_insert_barrier`）补上 `rt.rc_index_off` 守卫并重建 `rt_win64_full.a` / `pyadamas.exe`（`binary_sha256=262d7ae2ed7cd09e...`、`rt_sha256=76b4f215f7d7de1a...`）。回归：`tests/run/dict_set_aligned_ints.py`（`-O0`/`-O2` 及 CPython 3.14 对照）与动态 `dict[int, int]`/`object` 装箱键检查均通过；Linux/ASan 仍待后续补跑。
- **门禁与收尾验证（2027-01-01，WSL Debian ext4 + Win64）**：
  - 补齐 `10-P2`（[methods.py](../../src/typecheck/methods.py) 拒绝未窄化的 `Optional[str]` / `Optional[bytes]` 排序；因 `src/typecheck/` 为独立类型检查器，`pyadamas check` 走 `frontend + lower`，新增 [optional_str_order.py](../../tests/fail/optional_str_order.py) 对齐 `unsupported: comparison str with str | None/str`）；确认 `03-P2 InitVar` 已被编译期 fail-closed（`unsupported: annotation InitVar[...]`）并补记至 `compatibility.md`；同步语料计数 `1022` / `1032`（`docs/development/testing.md`、`docs/development/development.md`）。
  - 首轮 WSL `gate --merge` 中 49/50 lane 通过，仅 `oracle` 的 3 个 `enumerate` `asm_cases`（`builtin_enumerate.py`、`for_enumerate.py`、`for_nested_unpack.py`）与锁定种子的 `--mode=canonical` 汇编不同；按仓库既有 `EmissionPolicy` 契约在 `src/lower/builtin2_a.py` 用 `m.policy.single_evaluation` 门控 `gen_enumerate_call`（正常编译均先求值可迭代对象，仅 `--mode=canonical` 保留旧顺序）。
  - **Linux `--merge` 全绿（50/50 lane，`failed=[]`，116.87s）**：`binary_sha256=8b3a5d83ac084d7bd2d59ae87c4c15ac425ac1c928836059651e3c4cd5223a11`、`rt_sha256=c8e64e6d8fa45d012af1803f3030f12bbef904e5035bd4de8f6c6b31db73f28d`（报告与二进制哈希一致）；`selfbuild` 22 单元冷构、`ctest` 8/8、`oracle`（`e2e_neg=26` / `io_neg=3` / `e2e=36` / `io=10` / `asm=572`）、`compile_suite`（250/250）、`O0` / `O2`（312+10=322/322 native+standalone）、`semantic_diff`（24/24）。
  - **Linux 定向验证**：`dict_set_aligned_ints.py`、`stdlib_http_loopback.py`、`subprocess_posix_closefds.py`（`15-P1`）、`optional_str_equality.py`、`enumerate_eval_order.py`、`random_randrange_full_int64.py`、`archive_drive_prefix_platform.py`（POSIX 保留 `C:`，且与 CPython 3.14 一致）`-O0`/`-O2` 全通过；`15-P2 #1`（已删除 cwd 下绝对 `PATH` 解析 `true`）返回 `0`；`13-P2` `cli_tool_q("/path with space/cc -c")` 返回 `"'/path with space/cc' -c"`；`runtime/rt_net.c` 与 `runtime/rt_subprocess_posix.c` 通过 `gcc -std=gnu11 -Wall -Wextra -Werror -fsanitize=address -fsyntax-only`。
  - **Win64 增量重编**：`build/win/pyadamas.exe` 更新至 `binary_sha256=c2237c44b84c37e6f257530ecf76a253e43eb4ca43944177f2579eb8d38d1cf3`（`rt_sha256=76b4f215f7d7de1a6d349dcdbf968e20328c75930c9dcf6a200df5c6c81c5b3d`），`enumerate_eval_order.py`（`-O0`/`-O2`）与 `builtin_keyword_start.py`（`-O2`）通过；`zipfile_basic_ops.py` 需短路径 `TEMP=D:/tmp_pa_run` 规避本机 AppData 权限问题。
  - **ASan 运行时恢复与真实链接验证（2027-01-01，WSL Debian ext4）**：
    - 已恢复 `CMakeLists.txt` 的按需 `pyadamas_rt_asan` 目标（为 `bootstrap/runtime_selfhost.py` / `bootstrap/runtime_selfhost_build.py` 增加 `--prefix` / `--asan` 参数，`rt_asan.o` 6.4M 一次构通）。
    - 首轮真实链接 ASan + `PYADAMAS_GC_STRATEGY=incr` `-O2` 立即捕获并修复 `runtime/selfhost/list_mod.py` 的同类缺陷：`pa_list_append` / `pa_list_insert` 原先对裸标量（`heap == 0/4`）也调用 `_gc_insert_barrier` → `_is_heap_val` → `unknown_is_heap` 解引用 `INT64_MIN` 崩溃；已补上 `if heap != 0 and heap != 4:` 守卫（`slice_mod.py` 已有 `sown != 0` 守卫，`rt_gc.c` `gc_mark` 走 `gc_tab_find` 对非堆值安全）。
    - **ASan + `PYADAMAS_GC_STRATEGY=incr` `-O2` 全通**：`dict_set_aligned_ints.py`、`stdlib_http_loopback.py`、`subprocess_posix_closefds.py`、`optional_str_equality.py`、`enumerate_eval_order.py`、`random_randrange_full_int64.py`、`archive_drive_prefix_platform.py`、`gc_incremental_midwrite.py`、`list_aligned`（`list[int].append/insert` 对齐值 + `list[float]`）及 `11-P2` 探针（4000 个循环 `Holder` × 40 轮覆盖写 `h.child`，`1567998000 == 1567998000`，无 UAF）。
    - **`11` SysV `xmm8-xmm15` 结案（误报）**：System V AMD64 ABI 下 `%xmm0`–`%xmm15` 全部为 caller-saved（`src/backend/func.py:420` 注释正确）；Win64 已在 `src/backend/o2_fpslot.py:7-9` 将浮点槽限定为易失 `%xmm4`。
    - **`17-P2 #2` 故障注入通过**：`urllib.request.urlretrieve` 临时文件与显式文件分支在 `write()` 抛 `OSError` 时均关闭句柄，临时文件分支同时删除残留文件。
    - **最终门禁与构建**：WSL `--merge` **50/50 lane 全绿**（`failed=[]`，`122.40s`，`binary_sha256=ef032c0f345e49de36456bccecd2a44c0447316215469d7b87799337d0283290`，`rt_sha256=28cabeab6c068e963d7cd9207a25cf91cacee1a59c766f9e153f32075078c4b7`，`selfbuild`/`ctest 8/8`/`oracle 572 asm`/`compile_suite 250/250`/`O0 322/322`/`O2 322/322`/`semantic_diff 24/24`）；Win64 `build/win` 重编通过（`binary_sha256=aefe422ea522567eb65dd7fd7b017de4c9cab28687a452a31220df5b2750c69b`，`rt_sha256=feba51833f466d4f35395c433192e2b3305482b85024750173659992a9ca90e2`），`PYADAMAS_GC_STRATEGY=incr` 下 `dict_set_aligned_ints.py`（`-O0`/`-O2`）与 `gc_incremental_midwrite.py`（`-O2`）均通过。
  - **仍保留的旧工具 / 设计边界**：`tests/check_imports.sh` 仍调用自举驱动已移除的旧 `--imports` 选项（其中循环导入断言本身通过 `rc=2`）；`05-P2 #1`（`list[unknown]` 展开至 `*args: float` 运行时转换）；`02-P2 #2` 的 `pow(2, -1)`（文档约定返回 `0`）；`11-P2` 仅完成压力探针无复现（未新增静态字段写屏障）；Win64 全量验收仍需 `--win64`。

## 更新（2027-01-01，Win64 运行时修复与全量语料）

- **Win64 修复项（已重编 `build/win`）**：
  - `bootstrap/runtime_selfhost_modules.py`：Win64 构建跳过对 `weak_bss`（`pa_has_del_classes`）的 `--weaken-symbol`，修复 `rust-lld: error: undefined symbol: pa_has_del_classes`。
  - `runtime/rt_core_gc_stats.c`、`runtime/selfhost/rt_abi.cpya`、`runtime/selfhost/os_system_mod.py`、`bootstrap/runtime_selfhost_modules.py`、`bootstrap/win64_rt_exports.txt`：新增 `pa_host_urandom`（Win32 复用 `pa_win_urandom`，POSIX 返回 `-2`）及非可变参封装 `pa_snprintf_f64` / `pa_snprintf_if` / `pa_snprintf_pif`（规避 Win64 `cimport` 调用可变参 `snprintf` 未将 XMM 浮点参数镜像到整数寄存器），修复 `os.urandom` 与浮点格式化相关 7 个用例；导出表共 1475 项。
  - `tests/run/dict_set_aligned_ints.py`：补全 `# False 9` 后缺失的尾随换行。
- **最新产物哈希**：
  - Win64 `build/win`：`binary_sha256=59b3219374b376f7b6bcc06b6e96fb1455df21e4a889de3952422cce8e823449`、`rt_sha256=b07e9bdce7541ee64cef66bf8285eeb11c4ea8dd0004de189aa335a43468f225`（与两份 `win-corpus-*.json` 的 `compiler_sha256` / `runtime_sha256` 一致）。
  - WSL Linux `--merge`（50/50 lane 全绿，`failed=[]`，112.22s）：`binary_sha256=445dd46b7a082f0da86eded42b2a11cfdb5de1e2de92b187dc1cf0a38e39ebdc`、`rt_sha256=658226a980ce6028cd1abf84403ed40ca300208472398d3fa8ab9686f03b3180`（`selfbuild` 22 单元冷构、`ctest` 8/8、`oracle` `e2e_neg=26`/`io_neg=3`/`e2e=36`/`io=10`/`asm=572`、`compile_suite` 250/250、`O0`/`O2` 322/322、`semantic_diff` 24/24）。
- **Win64 独立语料结果**（`tools/win_corpus.py --jobs 6`，`selected=1032`、`runnable=1013`、`skipped=19`：`requires-openblas: 2` / `posix-only: 12` / `symlink-privilege: 3` / `requires-curl: 2`）：
  - `build/win/win-corpus-0.json`（`-O0`）：`ok=988`、`failed=25`（`timeout=14`、`mismatch=6`、`runtime_error=5`）。
  - `build/win/win-corpus-2.json`（`-O2`）：`ok=990`、`failed=23`（`timeout=12`、`mismatch=6`、`runtime_error=5`）。
  - 本批修复的 8 项（`dict_set_aligned_ints.py`、`secrets_api_compare.py`、`stdlib_secrets_tokens.py`、`stdlib_uuid4_parse.py`、`uuid_api_compare.py`、`float_methods_hex_isinteger.py`、`numeric_round_extremes.py`、`vect_tail_scalar.py`）与第二轮新增 4 项 `tests/run/*.py`（`archive_drive_prefix_platform.py`、`enumerate_eval_order.py`、`optional_str_equality.py`、`random_randrange_full_int64.py`）在 `-O0` 与 `-O2` 下均 `ok`（12/12）。
- **仍存在的 Win64 失败项与门禁缺口**（未宣称 `--win64` 全绿；`build/win/gate-win64.json` 仍为前一次构建 `aefe422ea522567e` / `feba51833f466d4f` 的旧报告，且 `tools/win_smoke.py` 缺少子进程超时，会在 `async_frame_binding.py` 上无限挂起）：
  - 双优化级均失败（10 项）：`mismatch` 为 `callback_mixed_regs.py`、`none_identity_error_msgs.py`、`selfhost_affix_decode_text.py`、`subprocess_env_more.py`（`ff_child_survived: False`）、`uncaught_traceback_stderr.py`；`runtime_error` 为 `dynamic_property_object.py`（O0 `rc=1` / O2 `rc=3221225477`）、`dynattr_method_value.py`（`rc=3221225477`）、`in_unknown_dynamic.py`（`rc=3221225477`）、`traceback_exc_info.py`（`rc=1`）、`traceback_limit_none.py`（`rc=1`）。
  - 单优化级差异（2 项）：`fd_wait_invalid_range.py`（O0 `mismatch`: `timeout` vs `ready`，O2 `ok`）；`codepoint_iter_linear.py`（O2 `mismatch`: `len_o1 False`，O0 `ok`）。
  - 超时（O0 14 项、O2 12 项，共 17 个文件，均 `rc=124`）：双超时 `async_comprehensions.py`、`async_coroutine_basics.py`、`async_exit_identity.py`、`async_frame_binding.py`、`async_iteration.py`、`async_semantics_regress.py`、`async_with_cancel_propagates.py`、`asyncgen_await_result.py`、`asyncio_future_task_runtime.py`；仅 O0 超时 `async_cancel_semantics.py`、`async_run_drain.py`、`async_with_for_protocol.py`、`asyncio_task_await.py`、`coroutine_cancel_slot_release.py`；仅 O2 超时 `async_with_lock_cancel_sleep0.py`、`borrow_generator_skip.py`、`gather_first_failure_keeps_siblings.py`。

## 更新（2027-01-01，Win64 全量失败清零与 `--win64` 全绿）

- **已定位并修复全部 7 处根因**：
  1. `runtime/win_shim/posix_compat.c`（`clock_gettime`）：新增 `PaLinuxTimespec`（`int64_t tv_sec; int64_t tv_nsec;`），避免 Win64 LLP64 32 位 `long tv_nsec` 在 Linux 16B `timespec` 高 32 位遗留垃圾（曾导致 `time.perf_counter()` / `time.monotonic()` / `time.time()` 跳变 ±9×10⁶ 秒），一并修复全部 17 项 `async_*`/`asyncio_*`/`borrow_generator_skip`/`gather_first_failure_keeps_siblings` 超时、`fd_wait_invalid_range.py`、`codepoint_iter_linear.py`、`subprocess_env_more.py` 及 `win_smoke.py` 在 `async_frame_binding.py` 的挂起。
  2. `runtime/win_shim/posix_compat.c`（`iconv`）：Windows CRT `EILSEQ`（42）映射为 Linux `EILSEQ`（84），匹配 `runtime/selfhost/file_mod.py` 的 `e == 84` 分支。
  3. `bootstrap/runtime_selfhost_modules.py` + `bootstrap/win64_rt_imports.txt`：Win64 构建将 `path_mod.mod.o` 的 1 参 `_setjmp` 重定义为 `pa_win_setjmp`（原误调 MinGW `_setjmp`，与 `pa_win_longjmp` 偏移布局不兼容导致 `selfhost_affix_decode_text.py` 抛 `UnicodeDecodeError` 时跳入堆地址崩溃）；并从 `win64_rt_imports.txt` 移除 `_setjmp`。
  4. `bootstrap/runtime_selfhost_dyn_finish.c`：为 `_WIN32` 新增带 `.seh_proc` 的 `pa_dyn_boundm_tramp`，按 Win64 ABI 将 `a4` 与 `%r10`（closure `env`）写入 `32(%rsp)` / `40(%rsp)` 再调用 `pa_dyn_boundm_body`（修复 `dynamic_property_object.py` 与 `dynattr_method_value.py`）。
  5. `bootstrap/runtime_selfhost.py`：`TARGET == "win64"` 跳过 `ld -r -o bridge.o`，直接将各 adapter `.o` 放入 `rt_win64_full.a`（规避 GNU binutils `ld -r` 在 PE/COFF 上合并损坏 `.pdata`/`.xdata` 导致 `_Unwind_Backtrace` 中断），修复 `traceback_exc_info.py`、`traceback_limit_none.py`、`uncaught_traceback_stderr.py`。
  6. `runtime/selfhost/class_container_mod.py`：`pa_any_contains` 将 `_rd64(hay + 64)` 改为 `ptr[i32]`（`key_kind` 为 32 位字段，原误读相邻 `key_own` 导致 `3 in {"k": 1}` 走数值查找崩溃，修复 `in_unknown_dynamic.py`）；`pa_any_iter_list` 与 `pa_any_iter_list_t` 补充 `k == 10`（`PYADAMAS_RC_JSONNULL`）与 `k == 11`（`PYADAMAS_RC_JSONBOOL`）分支（修复 `none_identity_error_msgs.py`）。
  7. `tests/run/callback_mixed_regs.c`：`long` 改为 `int64_t` 以匹配 `.cpya` 的 64 位 `int` 与 Win64 LLP64（原 `cbm_spill_order` 栈上传 32 位导致高 32 位为垃圾，修复 `callback_mixed_regs.py`）。
  - 工具加固：`tools/win_smoke.py` 为子进程增加 `timeout=60` 防止无声挂起。
- **验收结果（磁盘产物与报告哈希完全一致）**：
  - **Win64 `build/win/gate-win64.json` 全绿（`failed=[]`，`149.58s`）**：`binary_sha256=1b5eab6ecd80f4d93d730fba1c220fcc83eda9907031941ebb4e489a35baf0cc`、`rt_sha256=a9c49e81ae9547539cb768d5e94e77c5948fe418e2b4f95bf217f34a8d64d8d4`；`layout`（205 源 ≤ 1200 行，6 split 组 OK）、`test_win_corpus`（7/7）、`fixedpoint`（三代冷自举不动点 `22 objects equal; stage2 == stage3`，`83.76s`）、`win_smoke`（60/60，`21.74s`）、`ctest`（3/3，`34.11s`）、`O0`（`1013/1013`，`skipped=19`，`failed=0`，`124.87s`）、`O2`（`1013/1013`，`skipped=19`，`failed=0`，`138.14s`）。注：并行重压下 `codepoint_iter_linear.py` 的墙钟斜率判定（`iter_slope_ok`）曾受 CPU 抢占偶发影响，无外部争抢下已通过。
  - **WSL Linux `--merge` 全绿（50/50，`failed=[]`，`157.08s`）**：`binary_sha256=27b04649febc20a54a0b30aa898375406f9cf750dffaf98bb48750b892893c9a`、`rt_sha256=a1996a1cdfaac9d60eb5d8fbed00f51654bb0e44ea70a96c9b7a45b79a4f7811`（`selfbuild` 22 单元、`oracle` 572 asm、`O0`/`O2` 322/322、`semantic_diff` 24/24、`test_codegen` 44/44、`test_pgo_native` 4/4）。
