# 22 残余项复核审计（第二轮，只读）

审计日期：2026-12-31。对象：`D:/code/py/PyAdamas`，HEAD `8aecaa18`，工作树含 6 个未提交修改（`docs/design/architecture.md`、`docs/development/development.md`、`docs/development/testing.md`、`src/backend/parse.py`、`stdlib/functools.py`、`tools/README.md`），本次未触碰。原始审计：`docs/audit/00-summary.md` + `01..20`（2026-12-30）。

约束遵守：只读仓库（仅新建本文件）；未运行 gate/`--merge`/`--win64`/任何写 `build/` 的命令；计数通过只读 Python（`python` 3.13.14 / `py` 3.14.11）导入函数得到；`python tools/check_docs_links.py` 为只读运行；未提交任何改动。

## 1. 覆盖范围

- 重点逐项核实：`15-runtime-net.md`（P1 两条 + P2 #1..#9）、`09-opt-b.md`（lptr preheader）、`17-stdlib-b.md`（P1 三条 + P2 rmtree）、`18-bootstrap.md`（Win64 完整运行时）。
- 原始审计 20 份报告全部 `### [P1]` 标题（17 条）做静态抽查，并在现行源码定位修复证据；P0 三条顺带抽查。
- 文档/验收一致性：`tests/run` 文件数、`select_cases(full=True)`、`--merge` 核心集、CTest 数、`docs/development/testing.md` / `tools/README.md` / `docs/design/architecture.md` / `docs/development/development.md` / `AGENTS.md`、旧 runtime C 文件引用、`tools/check_docs_links.py`。
- 未运行编译器/测试；语义类修复仅“能在现行代码找到修复逻辑”，未做运行时复现。

## 2. 残余项核实表

分类：**ACCEPTED** = 可接受且已文档化的偏差；**LOW-CONF** = 低置信/未证实；**FIX** = 仍需修复；**FIXED** = 已修复（非残余，仅留档）。

| 项 | 报告出处 | 现行证据（file:line） | 文档状态 | 建议分类 | 置信度 |
|---|---|---|---|---|---|
| 15 P1 子进程输入先写导致死锁（POSIX/Windows） | `15-runtime-net.md:19` | POSIX 已改为单 `poll` 循环同时写 stdin、读 stdout/stderr：`runtime/rt_subprocess_posix.c:295-423`（写输入 344-369，读输出 372-388）；`communicate` 同构 `:684-762`。Windows：`run()` 用写线程 `CreateThread` + 主线程排空 `runtime/rt_subprocess_win.c:467-492,531-566`；`communicate` 同样异步写 `:960-993` | 已记录：`docs/reference/compatibility.md:54`（"`input` is pumped concurrently with stdout/stderr draining"） | FIXED | 高 |
| 15 P1 共享 socket 缓冲 close 后 UAF | `15-runtime-net.md:56` | 已加引用计数：`runtime/rt_net.c:158`（`_Atomic int refs`）、`:351-358`（release）、`:360-386`（acquire）、`:388-396`（del 只摘表+release）；recv 在阻塞等待前后显式释放/重取：`:1236-1241,1284-1288,1349-1351`；各错误/返回路径均有 release（`:1193,1216,1259,1266,1272,1337,1341`）；发送侧 `:461,529-556` 同类引用计数 | 无需记录（缺陷已修） | FIXED | 高（静态；未 ASan 压测） |
| 15 P2#1 POSIX `run()` 复用只读 `/dev/null` | `15-runtime-net.md:73` | 已统一 `O_RDWR`：`runtime/rt_subprocess_posix.c:208,220,232`（Popen 路径 `:535,545,558`） | 无需记录 | FIXED | 高 |
| 15 P2#2 超时只杀直接子进程；`TimeoutExpired` 无 stdout/stderr；信号返回值/CTRL 事件 | `15-runtime-net.md:94` | **仍存在**。POSIX：`rt_subprocess_posix.c:296-307` 仅 `kill(pid,SIGKILL)`（297）+ `waitpid`（298），随后 `free(obuf/ebuf)`（303-304），`pa_raise_c("TimeoutExpired", msg)` 仅消息（307）；无进程组/`setpgid`。Windows：`rt_subprocess_win.c:506-513,532-543` 仅 `TerminateProcess(hproc,1)`，无 Job Object；异常仅 msg。`Popen.kill/terminate/send_signal` POSIX 忽略返回值 `:622-632`；Windows 三者一律 `TerminateProcess`（`:837-849`，无 `GenerateConsoleCtrlEvent`） | 部分记录：`compatibility.md:54` 已写 `start_new_session` 未实现、异常属性（`.returncode` 等）不支持、timeout 文案不同；**未明确写“超时只杀直接子进程、不杀进程组”** | ACCEPTED（建议在 compatibility 补一句进程组语义） | 高 |
| 15 P2#3 POSIX `fork` 后子进程 `malloc`/`execvp`；exec 失败 127 | `15-runtime-net.md:104` | **子进程内分配已消除**：shell argv 在父进程构造 `rt_subprocess_posix.c:28-37,240`；PATH 解析在父进程 `:39-76,241`；`child_setup` 只做 `dup2`/`child_close_fds`/`chdir`/`execve` `:89-99`。**残留**：exec 失败仍 `_exit(127)`（`:98`），无 errno 回传管道；`child_close_fds` 回退路径调用 `sysconf`（`:83`，非严格 async-signal-safe，Linux `close_range` 正常时不走） | 127 已记录：`compatibility.md:54`（"POSIX exec failure exits with code 127, while Win64 CreateProcessW failure raises OSError"） | ACCEPTED（127 已文档化；`sysconf` 仅备注） | 高 |
| 15 P2#4 Windows 全局 `FIONBIO` 切换阻塞模式 | `15-runtime-net.md:113` | **仍存在**：`runtime/rt_net_win.c:163-180`（`net_win_enter_nb`/`leave_nb`/`reassert_nb`），调用点 `:312,339,374,396,430,463,492`；用户接口 `:615-622`（619 `ioctlsocket(FIONBIO)`） | 已记录：`docs/reference/known-issues.md:113-116`；`compatibility.md:92` 第 (1) 条 | ACCEPTED | 高 |
| 15 P2#5 有限超时等待阻塞整个 M | `15-runtime-net.md:120` | **网络路径已修**：`rt_net.c:1588-1605` 有限超时改为 `poll(0)`+`pa_vt_sleep(1)` 分片（`:1601-1603`）；`rt_net_win.c:654-662` 同构（`:660` `pa_vt_sleep(1)`）；网络层只对无限超时调用 `pa_vt_wait_fd`（`rt_net.c:898,1597`；`rt_net_win.c:667,676`）。**残留**：通用 `pa_vt_wait_fd` 有限超时仍直接阻塞 `runtime/rt_vthread.c:865-880`（`:870` 条件、`:877` 直接 `vt_poll`）；全仓未发现以 `timeout_ms >= 0` 调用它的现成路径 | **文档过时**：`known-issues.md:128-131`、`compatibility.md:92` 第 (4) 条、`docs/design/net.md:104` 仍称有限超时“直接 poll 阻塞整个 M”；与网络层现行分片+让出实现不一致（仅对通用入口成立） | ACCEPTED（通用入口）＋文档需更新 | 中高 |
| 15 P2#6 Windows `socketpair` 回环 TCP 端口抢占/错配 | `15-runtime-net.md:130` | **仍用回环 TCP**：`runtime/rt_net_win.c:223-289`（bind 127.0.0.1:0 + listen + connect + accept）。**错配已修**：accept 后校验对端地址/端口，不匹配则关闭重试 `:266-271`；失败路径 `:283-288` | 已记录：`known-issues.md:117-123`；`compatibility.md:92` 第 (2) 条（明确“no mis-delivery，但本地抢占端口可致 accept 重试，非敌对本地用户的私密通道”） | ACCEPTED | 高 |
| 15 P2#7 argv 内嵌 NUL；`COMSPEC` 含空格未加引号；`shell=True` 语义 | `15-runtime-net.md:137` | **已修**：Windows `win_command_line` 先拒绝内嵌 NUL（`strlen != len` → `ValueError("embedded null byte")`）`rt_subprocess_win.c:89-93`；`COMSPEC` 已加引号 `:97-101`。POSIX 同校验 `rt_subprocess_posix.c:17-26,160,518`。仅余 `shell=True` 单字符串原样传入 `:102-103`（调用方责任，审计本身认定不计漏洞） | `compatibility.md:54` 列出 `shell` 支持但未显式写“单字符串不转义”；属轻微记录缺口 | FIXED（建议补一句 shell 不转义） | 高 |
| 15 P2#8 超时/等待毫秒转整数溢出 | `15-runtime-net.md:147` | **主体已修**：子进程改用 `double deadline` + 钳制 `wait_ms`（`rt_subprocess_posix.c:292,332-336,404-410`；`rt_subprocess_win.c:500,506,532` 用 `Sleep(1)` 循环）；`rt_net.c:423,1589` 钳 `INT_MAX`；`rt_net_win.c:642,655` 钳 `INT_MAX`；`rt_vthread.c:876` 钳 `INT_MAX`；`pa_vt_sleep` 饱和加法 `rt_vthread.c:1486`。**残留边界**：`rt_vthread.c:1181-1185` 把 `int64_t wait_ms` 直接 `(int)` 传给 `vt_poll_ready`（超大定时器会截断）；非 vthread `pa_vt_sleep` 在 Windows 走 `Sleep((DWORD)ms)` 截断 `rt_vthread.c:97-99`（POSIX `nanosleep` 无此问题） | 未记录（边界极窄，需 `sleep`/定时器传 >2^31ms 值） | LOW-CONF（残留边界）/ 主体 FIXED | 高（事实）；实际影响低 |
| 15 P2#9 Windows `poll` 对非 socket 句柄伪就绪 | `15-runtime-net.md:157` | **仍存在**：`runtime/rt_api_platform.h:142-144` 对 `GetHandleInformation` 成功的非 socket fd 直接 `revents = events & (POLLIN|POLLOUT)` | 已记录：`known-issues.md:124-127`；`compatibility.md:92` 第 (3) 条 | ACCEPTED | 高 |
| 09 lptr preheader 无条件 `field.get(base,16)` | `09-opt-b.md:48` | **仍存在**：`src/opt/lptr.py:309-327`（原 309-320，现插入逻辑到 327）无条件在 preheader 终止符前生成 `field.get`；但类型门已收紧：`:157` 新增 `find("|") < 0 and find("None") < 0`，把 `Optional[list]` 直接排除，原报告“`Optional[list]` 经收窄产生 unchecked”的触发链进一步变窄。仍无非空/支配证明 | **未记录**（`compatibility.md`/`known-issues.md`/设计文档均未提及 lptr 限制） | LOW-CONF | 低（报告自评低；本次未构造复现） |
| 17 P2 `shutil.rmtree` TOCTOU | `17-stdlib-b.md:211`（原文置信度“中”，非“低”） | **仍存在**：`stdlib/shutil.py:207-230` 逻辑未变（`lstat` 检查 → `listdir` → 按路径 `unlink`/递归 → `rmdir`），无 dir_fd/`O_NOFOLLOW` | 已记录：`known-issues.md:96-110`（症状/范围/workaround）；`compatibility.md:91`（`shutil.rmtree` 行） | ACCEPTED | 中 |
| 18 P1 Win64 完整运行时退役但工具链仍依赖 `rt_win64_full.a` | `18-bootstrap.md:19` | **仍未修复**。`CMakeLists.txt:160-176` 仅 `pyadamas_rt_win_min`，`:172-175` 配置期警告完整运行时不可用；但 `bootstrap/build.py:201,237,300`、`bootstrap/parallel.py:148-173`、`bootstrap/gate.py:797,930`（`pyadamas_rt_win64`）、`bootstrap/verify_win64.py:49`、`.github/workflows/selfhost.yml:253,258`、`bootstrap/README.md:494,552`、`tools/compile_suite.py:206`、`tools/multilang_bench.py:269`、`tools/table_suite.py:580`、`tools/win_corpus.py:375,405`、`tools/win_smoke.py:85`、`tools/build_win64_rt.sh:26` 仍要求完整 `.a`。磁盘现状：`build/native/rt_win64_full.a` 2026-12-19 18:53、`build/win/rt_win64_full.a` 与 `rt_win64_seed.a` 2026-12-26 22:06，均早于 `build/win/pyadamas.exe` 2026-12-31 19:37；`build/native/gate-merge.json` 12-26 16:10、`build/win/gate-win64.json` 12-26 16:58 为旧报告 | **已记录于开发文档**：`docs/development/testing.md:61` 明确写 “requires a full `rt_win64_full.a`; its CMake build target is currently retired and must be restored before clean-host use”；`compatibility.md`/`known-issues.md` 未提（属开发者验收链路，非用户语义） | **FIX** | 高 |

### 2.1 原始审计 P1 抽查（17 条标题；不含上表已列的 15/18）

| 报告:行 | P1 摘要 | 现行代码证据 | 结论 |
|---|---|---|---|
| `02-typecheck-ir.md:14` | `**dict` 解包误报 | `src/typecheck/methods.py:881-884`（`**dict` 可满足必需/可选关键字） | 已修（静态） |
| `03-lower-core.md:13` | 多继承字段偏移错位 | `src/lower/inherit.py:486-499` 冲突布局改为 `unsup("multiple inheritance conflicting field layout")`（fail-closed） | 已修（改为拒绝） |
| `03-lower-core.md:78` | `re.Pattern.findall` 多捕获组 | `src/lower/natcls.py:704-706`（≥2 组走 `pa_re_findall_groups_str`）、`:779-780` | 已修 |
| `04-lower-expr-op.md:12` | dataclass `compare=False`/`repr=False` 静默丢弃 | `src/typecheck/main.py:730-733` 拒绝装饰器 `repr=False/eq=False`；`src/frontend/desugar_dataclass.py:168-175,303` 对 `field(compare=/repr=/...)` 抛错 fail-closed。**不再静默丢弃，但改为编译期拒绝** | 已修（fail-closed）；**未写入 compatibility.md/architecture.md**（文档缺口） |
| `05-lower-call.md:14` | 内建方法专用 lower 忽略关键字 | 抽查 `src/lower/call.py:39,205,231,245,386-392` 对 class/file/open 关键字改为 `unsup` fail-closed；未逐内建复核 | 部分核实（趋势 fail-closed） |
| `05-lower-call.md:91` | 动态 `*args` 后随位置参数丢元素 | 未定位到对应修复代码 | **未核实** |
| `06-lower-builtins.md:95` | `isinstance` 静态折叠跳过求值 | `src/lower/builtin2.py:143-145` 先 `gen_expr` 求值主体 | 已修 |
| `07-lower-controlflow.md:12` | `with` 目标赋值抛异常时 `__exit__` 未注册 | 目标仅允许简单名（`src/lower/with_stmt.py:280-286`，复杂目标 fail-closed），但简单名赋值仍在 `e_push_handler` 之前（`:663-672`）；若该赋值可抛（类型强制/堆槽）仍无 `__exit__` | **部分修复/理论残留**，未复现 |
| `07-lower-controlflow.md:90` | 自定义 `__exit__` 收不到真实异常对象 | `src/lower/with_stmt.py:395-480`：仅 `lang-gaps` 且参数为动态/基类/富异常时传真实类对象/实例（`:414-455`）；注解 `str` 等仍走旧 `(type_name, message, None)` | 已文档化偏差（`compatibility.md:37`），非缺陷 |
| `11-backend-o2.md:16` | O2 内联 `list[i]=堆对象` 跳写屏障 | `src/backend/o2_idx.py:592`、`src/backend/o2_idx_tail.py:60` 快速路径前检查 `pa_gc_incr_mark_fast` | 已修（静态） |
| `17-stdlib-b.md:68` | ZIP/TAR 反斜杠路径穿越 | `stdlib/zipfile.py:30,62`、`stdlib/tarfile.py:49-53,1191-1239`（`\` 归一、剥离盘符、拒绝经符号链接解压/覆盖/越界链接） | 已修 |
| `17-stdlib-b.md:99` | `urlopen` 头/方法 CRLF 注入 | `stdlib/urllib/request.py:222-224,286-296` 校验 CR/LF/冒号/方法；另 `stdlib/curl_glue.c:77-79` 已限制 `CURLOPT_REDIR_PROTOCOLS_STR="http,https"`（P2 跨协议重定向也修） | 已修 |
| `17-stdlib-b.md:140` | `urlretrieve` `mktemp` TOCTOU | `stdlib/urllib/request.py:348` 改用 `tempfile.mkstemp` | 已修 |
| `19-runtime-selfhost.md:83` | `random.randint()` 全区间宽度回绕 | `runtime/selfhost/random_mod.py:255-264` `width == 0` 分支用 `_rng_randbelow_full64` 拼 64 位 | 已修 |
| 18 / 15×2 | 见上表 | — | 18 仍 FIX；15 两条 FIXED |

P0 抽查：`enumerate(start=)` 已处理关键字（`src/lower/builtin2_a.py:156-169`）；`sum(start=)` 有 start 分支（`src/lower/builtin3.py:29-43`）；`gpromote` 已有 addr-taken 守卫（`src/opt/gpromote.py:306`）；tar 符号链接拒绝见 `stdlib/tarfile.py:1215-1234`。均能在现行代码找到修复痕迹，未运行验证。

## 3. 未修复或缺失记录清单

**仍需修复（代码层）**
1. Win64 完整运行时链路（P1，`18-bootstrap.md:19`）：CMake 仅最小运行时，而 `bootstrap/build.py:300`、`gate.py:797,930`、`verify_win64.py:49`、`parallel.py:148-173`、`selfhost.yml:253,258`、README/tools 仍硬依赖 `rt_win64_full.a`/`pyadamas_rt_win64`。现有 `.a` 与 `gate-*.json` 均早于当前编译器，`--win64` 无法在干净环境通过。

**未修复但已文档化（ACCEPTED）**
2. 超时只杀直接子进程、`TimeoutExpired` 无 stdout/stderr、信号语义（`15-runtime-net.md:94`）；`compatibility.md:54` 覆盖大部分，缺“不杀进程组”一句。
3. Windows `FIONBIO` 共享标志（`15-runtime-net.md:113`）→ `known-issues.md:113-116`、`compatibility.md:92(1)`。
4. Windows `socketpair` 回环 TCP（`15-runtime-net.md:130`，错配已修）→ `known-issues.md:117-123`、`compatibility.md:92(2)`。
5. Windows `poll` 非 socket 伪就绪（`15-runtime-net.md:157`）→ `known-issues.md:124-127`、`compatibility.md:92(3)`。
6. `shutil.rmtree` TOCTOU（`17-stdlib-b.md:211`）→ `known-issues.md:96-110`、`compatibility.md:91`。
7. 通用 `pa_vt_wait_fd` 有限超时直接阻塞（`rt_vthread.c:870`）→ `known-issues.md:128-131`、`compatibility.md:92(4)`、`net.md:104`；但网络 API 已分片让出，文档描述已过时。

**低置信（LOW-CONF，未文档化）**
8. `src/opt/lptr.py:309-327` preheader 推测性 `field.get`（类型门已在 `:157` 排除联合/Optional）。未记录于任何用户/设计文档。
9. `15-runtime-net.md:147` 残留边界：`rt_vthread.c:1185` `(int)wait_ms` 截断、`rt_vthread.c:98` Windows `Sleep((DWORD)ms)` 截断。

**缺失记录（文档缺口，非代码缺陷）**
10. dataclass 字段级 `compare=/repr=` 及装饰器 `repr=False/eq=False` 现改为编译期拒绝，未在 `compatibility.md`/`language.md`/`architecture.md` 记录（非审计文档中仅 `docs/design/frontend-review.md` 提到实现，不是兼容性表）。
11. `shell=True` 单字符串不做转义未在 `compatibility.md:54` 明确一句。
12. `with` 的异常路径对注解 `str` 参数仍传 `(type_name, message, None)` 已在 `compatibility.md:37` 记录；但“仅 `lang-gaps`/动态参数才收到真实异常对象”的条件未细化（`with_stmt.py:400-460`）。

## 4. 文档/验收一致性

**4.1 计数（只读实测 vs 文档）——全部一致**

| 指标 | 实测（命令/函数） | 文档声明 |
|---|---|---|
| `tests/run/*.py` | **1012**（`ls tests/run/*.py \| wc -l`；目录共 1030 项含非 `.py`/`__pycache__`） | `docs/development/development.md:72`（1012）；`testing.md:70`（1012） |
| `select_cases(full=True)` | **1022**（`tools/selfhost_standalone.py:383-398`，1012 + 10 EXTRA） | `testing.md:53,70`（1022） |
| `--merge` 核心集（默认 `select_cases()`） | **322**（`REQUIRED=312` + `EXTRA=10`） | `testing.md:16`、`tools/README.md:56`、`docs/design/architecture.md:96`（均 322，与 4 个未提交文档改动一致） |
| CTest Linux | **8**（`CMakeLists.txt:282-294` 3 个 runtime + `:296-304` 3 个 + `:313-318` 2 个 Linux-only） | `development.md:69-71`（8：3 runtime + smoke + 2 Python + 2 Linux-only）；`testing.md:36,45`（8） |
| CTest Windows | **3**（`CMakeLists.txt:282` `if(NOT WIN32)` 排除 runtime 测试，仅 `:296-304`） | `development.md:69`（3）；`testing.md:18,37,45,65`（3）；`AGENTS.md:61`（8/3） |

- `docs/development/testing.md:76` 仍写 `ctest 7/7`，但该段明确标注 “measured on an earlier 939-case corpus”，属历史基线，不计过时。
- `tools/README.md:314` 已补 `--check-manifest`，与 `tools/table_suite.py:562,566` 一致（原 `20-tools-docs.md` P2 已修）。
- 4 个未提交文档改动（testing.md、development.md、architecture.md、tools/README.md）的计数/选项说法与现行代码一致；`src/backend/parse.py`（index.get/set 缺 `=` 时报错）与 `stdlib/functools.py`（`_Key` 直接持有 `cmp`，移除全局 `_cmp_fns`）与文档无冲突。未修改、未提交。

**4.2 链接检查**

- `python tools/check_docs_links.py` → “检查 776 个相对链接，0 个失效”，退出码 0。原 `20-tools-docs.md` 提到的 `p2-review.md:99` 链接当前不再失效（`stdlib/sigs/random.pysig` 路径存在）。

**4.3 指向已删除旧 runtime C 文件的引用（仍存在）**

非审计文档共 11 个文件、64 处引用 `runtime/rt_*.c|h` 中已不存在的文件：
- 已声明历史：`docs/reference/known-issues.md:3-5`（开头声明“Historical entries below cite pre-migration C runtime paths”）、`docs/design/exceptions.md:34-35`。
- **未声明且仍按现状描述**（应更新或补“已迁移至 `runtime/selfhost/`”说明）：
  - `docs/design/gc.md`（13 处：`:19,97,98,289-297` 等引用 `rt_core.c`/`rt_list.c`/`rt_dict.c`/`rt_dyn.c`）
  - `docs/design/runtime.md`（7 处：`:6,37,46,143,333,339,341` 引用 `rt_core.c`/`rt_exc.c`/`rt_class.c`/`rt_debug.c` 等）
  - `docs/development/debugging.md`（9 处：`:64,72-74,85,159-160,172-180,196,200,215` 的 allocator/调试指引指向已删 `rt_core.c`/`rt_any.c`/`rt_list.c`/`rt_exc.c`）
  - `docs/design/weakref.md`（5 处：`:21,48,53,101,184-200` 引用 `rt_core.c`）
  - `docs/design/mn-concurrency.md`（`:22,51,53,198-199` 引用 `rt_core.c`/`rt_exc.c`）
  - `docs/design/p0-review.md:161`、`docs/design/p2-review.md:95,99`（`rt_gen.c`/`rt_time.c`/`rt_random.c` 已标注“已退役”，可接受）、`docs/development/gate-review.md`（`rt_list.c`）
- `tools/check_docs_links.py` 只校验 Markdown 相对链接，不校验行内 `runtime/rt_*.c` 代码引用，因此 0 失效不能覆盖该问题。

## 5. 未核实项

- 所有 P1/P0 修复仅做静态定位，未用 `build/win/pyadamas.exe` 或 Linux 编译器运行反例；尤其 `05-lower-call.md:91`（动态 `*args` 尾部）未找到对应修复代码，状态未核实。
- `04-lower-expr-op.md:12` 的 fail-closed 报错路径是否对 `compare=False`/`repr=False` 给出清晰诊断，未实编译确认。
- `07-lower-controlflow.md:12`：简单名 `as` 目标赋值在 `push_handler` 之前，是否会实际抛出异常未构造用例，故只列为“理论残留”。
- `rt_vthread.c:1185`/`:98` 的整数截断仅代码事实，未构造超大 `sleep`/定时器复现。
- 未对 `rt_subprocess_posix.c`/`rt_subprocess_win.c` 做真实大输入/大输出死锁回归（遵守不运行构建/测试约束；POSIX 侧 `subprocess_posix_closefds.py` 新用例存在但未执行）。
- `gate-win64.json`/`gate-merge.json` 未打开核对其内容字段，只核对文件时间戳（12-26，早于 12-31 编译器）。

## 6. 与主代理初步核对不一致/需修正处

1. **15 P2#5 不是“原样仍存在”**：网络层 `wait_readable`/`wait_writable` 有限超时已改为 `poll(0)+pa_vt_sleep(1)` 分片让出（`rt_net.c:1599-1604`、`rt_net_win.c:654-662`）；仅通用 `pa_vt_wait_fd` 的有限超时分支仍直接阻塞（`rt_vthread.c:870-880`），且未找到有限超时调用方。反而 `known-issues.md:128-131`、`compatibility.md:92(4)`、`net.md:104` 仍在描述旧行为，属文档过时。
2. **15 P2#6 `socketpair` 错配已修**：`rt_net_win.c:266-271` 校验对端地址/端口并重试，不再是“不校验来源直接接受第一个连接”；残留仅是回环 TCP 实现与端口竞争导致的重试，且已记录于 `known-issues.md:117-123`。
3. **15 P2#3 子进程 `malloc` 已消除**：`rt_subprocess_posix.c:28-37,39-76,240-243` 将 shell argv/PATH 解析移到 fork 前，子进程只 `dup2/close/chdir/execve`；残留仅 exec 失败 127（已文档化）与 `child_close_fds` 的 `sysconf`。
4. **15 P2#7 已修**（POSIX `sp_check_args` + Windows `win_command_line` 拒绝 NUL；COMSPEC 已加引号）；**15 P2#8 主体已修**（各处已钳 `INT_MAX`/改 double deadline），仅 `rt_vthread.c:1185` 与 Windows `Sleep((DWORD)ms)` 两处截断边界残留。
5. **17 rmtree 报告置信度是“中”不是“低”**（`17-stdlib-b.md:211` 正文“置信度：中”），且已完整记录于 `known-issues.md:96-110` 与 `compatibility.md:91`，应归为 ACCEPTED 而非 LOW-CONF。
6. **09 lptr 触发面已收窄**：`src/opt/lptr.py:157` 新增 `find("|") < 0 and find("None") < 0`，原报告“`Optional[list]` 收窄”路径被直接排除；无条件插入本身仍在 `:309-327`（非 309-320）。
7. **18 Win64 并非完全未记录**：`docs/development/testing.md:61` 已明确写出完整运行时目标“currently retired and must be restored before clean-host use”；但仍是代码/验收链路未修复的 P1，且 `compatibility.md`/`known-issues.md` 未提。
8. 行号微移：`rt_subprocess_posix.c` 超时块现为 `295-308`（原 292-306）；`rt_net_win.c` socketpair 为 `223-289`（原 222-287）；`lptr.py` 插入为 `309-327`。
9. 文档/验收计数（1012 / 1022 / 322 / CTest 8/3）与 6 个未提交改动中的 4 个文档改动全部一致，未发现新的计数不一致；`check_docs_links.py` 通过。
