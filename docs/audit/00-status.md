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
