# 15 runtime 网络/子进程/vthread/接口头（第二轮）

## 覆盖范围

本轮以当前磁盘工作树为准，复核以下文件：

- `runtime/rt_net.c`（1615 行）、`runtime/rt_net_win.c`（690 行）
- `runtime/rt_subprocess.c`（68 行）、`runtime/rt_subprocess_posix.c`（911 行）、`runtime/rt_subprocess_win.c`（1012 行）、`runtime/rt_subprocess_private.h`（102 行）
- `runtime/rt_vthread.c`（1807 行）、`runtime/rt_vthread_switch.c`（172 行）、`runtime/rt_vthread_switch.h`（27 行）
- `runtime/rt_api_concurrency.h`、`rt_api_containers.h`、`rt_api_layout.h`、`rt_api_memory.h`、`rt_api_platform.h`、`rt_api_stdlib.h`、`rt_api_text.h`、`rt_api_unwind.h`、`rt_api_values.h`

`5d4bc06f..HEAD` 中触及本分区的提交为 `e70c6ce8`、`f0fccb23`、`c5901edb`、`3786cfa9`、`8aecaa18`。提交范围内的主要改动统计：

```text
rt_api_stdlib.h        |   2 +-
rt_api_values.h        |   4 +-
rt_net.c               | 149 +++++++++---
rt_net_win.c           |  43 +++-
rt_subprocess.c        |   2 +-
rt_subprocess_posix.c  | 467 +++++++++++++++++++++++++++---------------
rt_subprocess_win.c    | 220 ++++++++++++++------
rt_vthread.c           |   6 +-
```

当前未提交工作树中，本分区只有：

- `runtime/rt_subprocess_posix.c`：新增父进程 PATH 解析、相对 PATH/空 PATH 处理、裸名未命中时在 `fork` 前抛异常。
- `runtime/rt_vthread.c`：修复 Windows 超大 `Sleep` 毫秒截断和调度器 `poll` 超时钳制。

第一轮报告中的 HTTP 客户端、URL、TLS/证书、响应头、chunked 编码、max-length 等内容仍不在这组 C 文件中；`rt_net.c/.h` 只提供原始 socket 能力。该结论未因本轮改动变化。

### 轻量验证脚本

脚本位于 `docs/audit/round-2/scripts/15-runtime-net/`：

- `path_resolution_model.py`：独立建模当前 POSIX PATH 解析算法，不编译或导入 PyAdamas。运行结果为 7/7 PASS，覆盖裸名未命中、空 PATH、相对 PATH、绝对 PATH、`EACCES` 记忆和 `getcwd` 失败边界。
- `cpython_partial_pipe_read.py`：验证宿主 CPython 在 `read(1)` 后调用 `communicate()` 时不会丢失已缓冲数据。实际输出：

```text
first=b'a' communicate_stdout=b'bcdef' stderr=None
combined= b'abcdef'
```

未运行 PyAdamas 二进制、gate、构建、ASan 或真实子进程死锁复现；POSIX `execve`/PATH 结论为静态分析加独立算法模型。

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| P1-1 | P1 | 子进程输入先写完、输出后排空，大输入+大输出可死锁 | **已修复** | POSIX `runtime/rt_subprocess_posix.c:399-527` 使用单 `poll` 循环，stdin 非阻塞写在 `455-471`，stdout/stderr 读在 `476-491`；`pa_popen_communicate` 同构位于 `:807-885`。Windows `runtime/rt_subprocess_win.c:470-492,531-566` 用写线程并发排空；`pa_popen_communicate` 位于 `:916-989`。回归用例 `tests/run/subprocess_pipe_deadlock.py:11-27` | 静态；脚本仅验证 CPython 管道语义，未执行 PyAdamas 死锁用例 | 修复方向与 CPython 一致。超时路径仍会丢弃已收集输出，见 P2-2。 |
| P1-2 | P1 | 共享 socket 缓冲在 close 时释放，阻塞协程恢复后可能 UAF | **已修复（原内存生命周期问题）** | 接收缓冲引用计数：`rt_net.c:155-165`、`:351-358`、`:360-386`、`:388-396`；等待前 release、唤醒后重新 acquire：`:1236-1242`、`:1283-1289`、`:1349-1351`；错误/返回路径的 release 见 `:1193`、`:1216`、`:1259-1272`、`:1337-1341`。发送缓冲为 `NetSbuf.refs/dead`：`:453-465`、`:528-558`、`:669-678` | 静态；未做 ASan、M>1 或 fd 复用压测 | 引用计数解决了旧对象被释放后解引用的问题。仍存在“close 与另一线程/协程并发使用同一 fd”的通用 fd 生命周期竞争：fd 号复用后，旧等待者可能对新 fd 执行系统调用。该问题需要上层串行化 close/cancel 或额外 fd 代际/join 机制，不宜再算作原 UAF。 |
| P2-1 | P2 | POSIX `run()` 复用只读 `/dev/null`，子进程写输出失败 | **已修复** | `runtime/rt_subprocess_posix.c:292-298` 以 `O_RDWR` 打开 stdin 空设备；stdout/stderr 复用同一 fd 的分支在 `:302-321`。Popen 路径同样为 `O_RDWR`：`:638-664` | 静态 | 与第一轮建议一致。 |
| P2-2 | P2 | 超时只杀直接子进程；`TimeoutExpired` 无 stdout/stderr；信号和 Windows CTRL 事件不完整 | **仍存在** | POSIX 超时仅 `kill(pid, SIGKILL)` 并 `waitpid`：`rt_subprocess_posix.c:400-411`；输出在 `:407-408` 释放，异常消息不含输出。Windows 对应 `rt_subprocess_win.c:532-543`。POSIX 信号发送忽略 `kill()` 返回值：`rt_subprocess_posix.c:745-755`；Windows `kill/terminate/send_signal` 均走 `TerminateProcess`：`rt_subprocess_win.c:837-849`。无新进程组/Job Object 实现 | 静态；未构造孙进程或 Windows 控制台事件实验 | `docs/reference/compatibility.md:55` 已明确记录不支持 `start_new_session`、超时只杀直接子进程、`TimeoutExpired` 只有消息、异常属性不支持等。文档已覆盖大部分行为差异，但“孙进程继续持有管道写端”的资源语义仍建议在兼容性文档中明确。 |
| P2-3 | P2 | fork 后子进程分配/`execvp`；exec 失败退化为 127，cwd 无效错误不回传 | **部分修复** | shell argv 与环境已移到父进程：`rt_subprocess_posix.c:28-37`、`:187-224`、`:324-328`、`:666-670`；PATH 解析也在父进程完成：`:88-151`。子进程只剩 `dup2`、`child_close_fds`、`chdir`、`execve`：`:174-184`。exec/chdir 失败仍 `_exit(127)`：`:181-183`；Linux `close_range` 失败回退仍可能调用 `sysconf`：`:164-172` | 静态；未在真实 fork+多线程环境复现 | 第一轮指出的 fork 后 malloc/`execvp` 风险已显著降低。`cwd` 无效、解释器缺失等仍不能在 `Popen` 构造阶段得到精确 `FileNotFoundError/NotADirectoryError`；`docs/reference/compatibility.md:55` 已记录 exec 失败为 127。PATH 裸名安全问题见“第二轮新发现 N-02”。 |
| P2-4 | P2 | Windows 全局 `FIONBIO` 改变共享 socket 阻塞状态，跨线程并发可能互相干扰 | **仍存在** | `runtime/rt_net_win.c:163-180` 直接 `ioctlsocket(FIONBIO)`；调用点包括 connect/accept/read/write 等路径。socket 被显式设置为非阻塞的状态由 `:120-160` 的全局/线程跟踪列表维护，但底层模式仍是每个 socket 一份 | 静态；未做 M>1 并发压测 | `docs/reference/known-issues.md:112-117` 和 `docs/reference/compatibility.md:55` 已记录“同一 socket 不要被多个 OS 线程并发阻塞调用”的限制。 |
| P2-5 | P2 | 有限超时网络等待在 vthread 内可能阻塞整个 M；Windows 缺少分片让出 | **部分修复** | 网络层有限超时已改为 `poll(0)` 后 `pa_vt_sleep(1)`：POSIX `rt_net.c:1588-1604`，Windows `rt_net_win.c:654-661`；无限等待才进入调度器 fd 注册：`rt_net.c:1595-1598`、`rt_net_win.c:666-678`。通用 `pa_vt_wait_fd` 对有限超时仍直接 `vt_poll`：`rt_vthread.c:870-886`（`:881` 已钳到 `INT_MAX`） | 静态；未验证所有潜在调用方的超时参数来源 | `docs/reference/known-issues.md:128-133` 已更新为“网络等待已分片，仅通用 `pa_vt_wait_fd` 有限超时直接 poll，且当前未发现有限超时调用方”。剩余风险从“网络 API 普遍阻塞 M”缩小为内部通用入口的边界问题。 |
| P2-6 | P2 | Windows `socketpair()` 用临时回环 TCP 端口，存在本地端口抢占/错配窗口 | **部分修复** | `runtime/rt_net_win.c:223-289` 仍使用 `127.0.0.1:0`、listen、connect、accept；accept 后校验对端地址和端口，不匹配时关闭并重试：`:260-271`。监听 socket 在 `:273-274` 关闭 | 静态；未做本地恶意进程竞态实验 | 第一轮指出的“第一个任意连接被当作对端”已修复。残留是临时端口和本地进程抢连/重试造成的可用性与本地攻击面；`docs/reference/known-issues.md:118-123` 已明确不把它当作对抗本地恶意用户的私密通道。 |
| P2-7 | P2 | Windows argv 内嵌 NUL 被截断；`COMSPEC` 含空格未加引号；`shell=True` 注入语义 | **已修复** | POSIX argv/cwd NUL 校验：`rt_subprocess_posix.c:17-26`；Windows argv NUL 校验：`rt_subprocess_win.c:88-93`。`COMSPEC` 已整体加引号：`:95-101`。列表参数转义见 `wcl_arg`：`:54-86`。显式 shell 单字符串仍原样拼接：`:102-110`；POSIX shell 分支为 `sh -c <原始字符串>`：`rt_subprocess_posix.c:28-36`、`:346-347` | 静态；未运行 Windows 命令行解析用例 | 列表形式不经过 shell，参数中的空格、引号、`;` 等不会被解释。`shell=True` 的命令注入属于调用方显式选择；`docs/reference/compatibility.md:55` 已说明不额外转义。 |
| P2-8 | P2 | 超大 `timeout`/等待毫秒和 double 截止时间可能整数转换溢出或截断 | **已修复（当前工作树补完两个残留点）** | 子进程使用 double deadline，并在 `poll` 前钳制：`rt_subprocess_posix.c:396-444`、`:508-515`；Windows 主循环按 1ms 分片：`rt_subprocess_win.c:500-565`。网络层钳制：`rt_net.c:418-424,1588-1589`、`rt_net_win.c:637-643,654-655`。通用 vthread 入口：`rt_vthread.c:875-882`；调度器定时器等待：`:1180-1190`。未提交修复将 Windows 非 vthread `Sleep` 改为分块：`rt_vthread.c:98-104`；`pa_vt_sleep` 对饱和截止时间做保护：`:1490-1494` | 静态；未构造 `1e300`、`INT64_MAX` 等极端值运行 | 未再发现可导致负超时、`INT_MAX` 截断或 `Sleep(DWORD)` 截断的常规路径。极大有限 double 超时在浮点精度下可能退化为近似无限等待；CPython 的严格 `OverflowError` 语义仍未完全对齐，但没有整数溢出 UB。 |
| P2-9 | P2 | Windows `pa_poll` 对非 socket 句柄伪就绪，可能造成忙转 | **仍存在** | `runtime/rt_api_platform.h:103-165` 对 socket 走 `WSAPoll`；对能通过 `GetHandleInformation` 的非 socket fd，在 `:133-144` 直接把请求的 `POLLIN|POLLOUT` 置位。无效句柄返回 `POLLNVAL`：`:137-140` | 静态 | 对磁盘文件而言“通常可读”基本成立；对管道/CRT fd 的真实可读性仍不精确。当前子进程 Windows 泵主要使用 `PeekNamedPipe`/`ReadFile`，未直接依赖该伪就绪行为。`docs/reference/known-issues.md:124-127` 已记录读取方必须容忍空读/EAGAIN。 |

### 低置信观察与第一轮末尾线索

1. **`sp_mode` 有符号右移的标准层面问题仍存在，但主流 ABI 下可正确还原**：`runtime/rt_subprocess_private.h:36-38` 先转 `uint64_t` 左移，再转有符号 `int64_t` 算术右移。GCC/Clang/MSVC 的常见行为与第一轮模拟一致；严格的标准合规编译器仍可能不定义负右移。建议后续改为无符号位运算或显式符号扩展，优先级低。
2. **网络解析和 socket 仍以 IPv4 为主**：`rt_net.c:74-82,911-915,1358-1362`、`rt_net_win.c:190-209,212-220` 使用 `AF_INET`/`AI_FAMILY=AF_INET`；部分 `getsockname` 路径能处理 `AF_INET6`。若产品目标包含 IPv6 客户端，需要另查 Python/stdlib 或后续网络层；当前更像有意的 IPv4-only 范围。
3. **`pa_vt_join` 异常克隆引用顺序未发现新问题**：`rt_vthread.c:1461-1468` 先 `exc_clone` 再释放等待引用，随后设置当前异常并 longjmp；克隆对象不依赖即将释放的 VT。
4. **网络字符串结尾 NUL 未越界**：`str_alloc_raw` 为结尾 NUL 预留空间，`rt_net.c:1132-1135`、`:1181-1184` 的写入长度来自 `recv` 返回值；当前 `n` 在进入直接读取前有正数和容量检查。
5. **列表式参数不存在 shell 注入**：POSIX 走 `execve`，Windows 走命令行引号/反斜杠转义；只有显式 `shell=True` 的单字符串按调用方提供的 shell 语义执行。`docs/reference/compatibility.md:55` 已记录不做额外 shell 转义。

### 头文件契约与本轮 ABI 变化

- 子进程、vthread、socket 相关声明在 `5d4bc06f..HEAD` 中没有函数签名变化。`rt_api_stdlib.h:337-360` 的 `pa_subprocess_run`、`pa_popen_new/wait/poll/kill/terminate/send_signal/communicate` 与 POSIX/Windows 定义一致；`modes` 三字段打包仍由 `rt_subprocess_private.h:8-38` 和编译器 `src/lower/process_calls.py` 对应。
- `pa_popen_communicate` 当前只有 `(Popen, input)` 两个参数：`rt_api_stdlib.h:360`、`rt_subprocess_posix.c:758`、`rt_subprocess_win.c:891`。编译器对 `communicate(timeout=...)` 显式拒绝：`src/lower/process_calls.py:341-357`；`docs/reference/compatibility.md:55` 已记录该限制。这不是本轮新引入的签名漂移。
- `rt_subprocess.c:24-38` 在 POSIX 上把管道文件对象的缓冲参数从 `-1` 改为 `0`，并以 `rb/wb` 二进制模式打开；`pa_file_open` 对二进制流设置无缓冲（`runtime/selfhost/file_mod.py:586-587`）。因此 `communicate()` 直接使用底层 fd 时不会遗留 C `FILE` 读缓冲。宿主 CPython 的简单部分读取实验也未发现字节丢失。若未来在管道上叠加 Python 文本编码/`TextIOWrapper` 层，仍需单独保证 `communicate()` 前 flush/消费该层缓冲。
- 本轮范围中另外两个头文件 ABI 变化是：
  - `pa_path_write_text` 增加 `encoding/errors`：`rt_api_stdlib.h:153`；自宿主实现为 `runtime/selfhost/path_mod.py:295`。
  - `pa_int_to_bytes` 增加 `signed_flag`，并新增 `pa_int_from_bytes_signed`、`pa_class_eq_any`：`rt_api_values.h:212,334-336`；对应自宿主实现为 `runtime/selfhost/class_mod.py:209`、`runtime/selfhost/bytes_mod.py:552,583`。
- `rt_vthread_switch.h` 与 `rt_vthread_switch.c` 在提交范围内未改动；第一轮关于寄存器偏移、栈哨兵和 ABI 对齐的静态结论没有出现反证。

## 第二轮新发现

### [P1] POSIX 裸程序 PATH 未命中曾回退执行子进程 cwd 同名文件；当前未提交工作树已在 fork 前拒绝

- **位置**：问题代码位于提交 `8aecaa18` 的 `runtime/rt_subprocess_posix.c`；当前修复位于未提交工作树。关键函数：
  - `sp_path_join`：`runtime/rt_subprocess_posix.c:39-47`
  - `sp_resolve_base`：`:63-82`
  - `sp_resolve_path`：`:88-151`
  - `run()` 的 fork 前异常路径：`:324-346`
  - `Popen()` 的同构路径：`:666-688`
  - 子进程 `chdir(cwd)` 后执行：`:174-184`
- **类别**：安全 / 路径搜索与命令执行语义回归。
- **证据**：HEAD 版本的 `sp_resolve_path` 对找不到的裸名返回 `NULL`，而调用方仍使用原始 `cargv[0]`：

```c
char* resolved = ... sp_resolve_path(cargv[0], envp);
const char* exec_file = resolved ? resolved : cargv[0];
...
if (cwd && cwd[0] && chdir(cwd) != 0) _exit(127);
execve(exec_file, argv, envp ? envp : environ);
```

裸名不含 `/` 时，`execve` 不搜索 PATH，而是相对子进程当前目录解析；父进程又可能已 `chdir(cwd)`，因此 PATH 未命中时可能执行 `cwd/<program>`。当前工作树改为在父进程解析并在裸名未命中时关闭已创建管道、释放参数和环境后抛出：

```c
if (!shell && !resolved &&
    (!cargv[0] || strchr(cargv[0], '/') == NULL)) {
    /* close op/ep/ip/devnull ... */
    const char* exc = sp_missing_exc(rerr, msg, sizeof msg,
                                    cargv[0] ? cargv[0] : "");
    sp_env_free(envp);
    free(shell_argv);
    free(cargv);
    pa_raise_c(exc, msg);
}
```

相对 PATH 条目的语义也被修正为相对子进程 `cwd`：`sp_resolve_base()` 先得到绝对 base，再拼接 PATH 中的相对目录和空条目（`runtime/rt_subprocess_posix.c:108-135`）。独立模型的 7 个用例均符合“普通 PATH 不搜索 cwd、显式空 PATH 才搜索 cwd、相对 PATH 相对子进程 cwd”的预期。
- **触发场景**：调用方把不可信/可写目录作为 `cwd`，传入不在 PATH 中的裸程序名（例如 `subprocess.run(["tool"], cwd=untrusted_dir)`），且该目录存在可执行的同名文件。
- **影响**：在调用方未预期的工作目录中执行本地可执行文件；普通“找不到命令”的错误被替换成实际执行本地文件，可能造成安全边界突破。
- **修复建议**：当前父进程拒绝裸名未命中的方向正确；还应补两类回归：
  1. `PATH` 指向空目录、`cwd` 放同名可执行文件时，`run()` 和 `Popen()` 均应抛 `FileNotFoundError`，且不得执行该文件。
  2. `PATH=bin:`（空条目）或 `PATH=bin`（相对条目）分别验证 cwd 下的 `tool` 与 `cwd/bin/tool` 解析结果。
  含 `/` 的显式相对路径仍应保留给子进程 `chdir(cwd)` 后解析；当前逻辑没有把 `./tool` 误判为 PATH 搜索问题。
- **置信度**：高（POSIX `execve`/PATH 语义和当前控制流明确）；未在 Linux/WSL 实际运行 PyAdamas，也未执行真实恶意脚本。

### [P2] 父进程 cwd 不可获取时，绝对 PATH 候选也会被整体判为 ENOENT

- **位置**：`runtime/rt_subprocess_posix.c:63-82`、`runtime/rt_subprocess_posix.c:108-112`。
- **类别**：边界错误处理 / 与 POSIX 路径搜索语义的偏差。
- **证据**：

```c
char* base = sp_resolve_base(cwd);
if (!base) {
    *found_err = ENOENT;
    return NULL;
}
```

`sp_resolve_base()` 只在 `cwd` 为非空绝对路径时直接复制；当 `cwd == NULL` 或 `cwd` 是相对路径时调用 `sp_getcwd()`。若进程当前工作目录已被删除（或 `getcwd` 因权限/其他文件系统错误失败），即使 PATH 中全是 `/bin`、`/usr/bin` 等绝对目录，也会在遍历 PATH 前直接返回 `ENOENT`。
- **触发场景**：父进程当前目录被删除或 `getcwd()` 失败；`subprocess.run(["ls"], cwd=None)` 或传入相对 `cwd`，且目标位于绝对 PATH。
- **影响**：本可通过绝对路径启动的程序被误报为不存在；相对 PATH/空 PATH 在 cwd 无效时本来就无法可靠解析，但绝对 PATH 不依赖当前目录。该场景较窄，定 P2。
- **修复建议**：将 `base` 改为惰性计算：只有遇到空 PATH 条目或非绝对相对条目时才需要绝对 base；绝对条目继续使用 `sp_path_join(p, dlen, prog, plen)`。若所有相关条目都因 base 失败而无法 stat，再返回 `ENOENT`。
- **置信度**：高（控制流和 `getcwd` 失败条件明确）；未在真实“已删除 cwd”环境运行。独立模型 `path_resolution_model.py` 复现了当前“绝对 PATH 也返回 ENOENT”的行为。

### [P2] 缓冲发送遇到致命错误并异常展开时，调用方持有的 `NetSbuf` 引用可能泄漏

- **位置**：
  - 发送缓冲获取与释放：`runtime/rt_net.c:547-558`、`:637-666`
  - 致命发送错误路径：`runtime/rt_net.c:587-592`
  - 直接 flush 入口：`:616-634`
  - 引用释放函数：`:532-538`
  - `pa_raise_c` 为 `_Noreturn`：`runtime/rt_api_unwind.h:143`
- **类别**：错误路径资源泄漏 / 引用计数平衡。
- **证据**：`net_sbuf_get()` 把表引用和调用方引用都计为 2；正常返回时 `net_sbuf_append()` 在 `:665` 调用一次 `net_sbuf_unref()`。但缓冲满后调用的 `net_sbuf_flush_ex()` 在致命 `send` 错误时先清空状态，然后调用 `net_raise()`：

```c
if (errno != EAGAIN && errno != EWOULDBLOCK) {
    sb->len = 0;
    sb->off = 0;
    net_sbuf_unpend(sb);
    if (!noraise) net_raise("send_all", errno);
    return;
}
```

`net_raise()` 最终进入不返回的 `pa_raise_c()`，因此 `net_sbuf_append()` 末尾的 `net_sbuf_unref()` 不会执行；`net_sbuf_flush_fd()` 的 `:633` 和 `net_sbuf_flush_all()` 的循环释放同样可能被跳过。`net_sbuf_del()` 只释放表引用（`:669-678`），无法替代异常展开时遗漏的调用方引用。
- **触发场景**：启用 M=1 发送合并缓冲（默认条件包含 `PYADAMAS_NET_SNDBUF`），在缓冲发送过程中遇到连接重置、管道破裂、网络不可达等致命错误，且异常通过 longjmp/运行时展开传播。
- **影响**：每次失败的缓冲发送可能遗留一份 `NetSbuf` 及其 `data` 分配；若对应 fd 随后关闭，表引用被释放但调用方引用仍在，对象不会被 `free`。长期处理大量异常短连接时可能累积堆内存泄漏。单次分配有上限（常规 64 KiB，M>1 私有发送缓冲为另一套机制），因此定 P2 而非 P1。
- **修复建议**：不要在底层 flush 函数内直接 longjmp；让 `net_sbuf_flush_ex()` 返回 errno/状态，由 `net_sbuf_append()`、`net_sbuf_flush_fd()`、`net_sbuf_flush_all()` 在释放当前调用引用后统一抛异常。或者为每个调用方的 `sb` 使用编译期 cleanup 清理器，并确保正常路径不会双重释放。`net_sbuf_del(..., noraise=1)` 的关闭路径应保持不抛异常。
- **置信度**：中高。静态引用计数和 `_Noreturn` 控制流明确；但未运行 ASan/LeakSanitizer，也未确认上层是否在异常后通过其他机制强制释放该 fd 的所有资源。

## 仍存疑 / 无法验证

1. 未实际构建或运行 PyAdamas，因此子进程三路 poll、Windows 写线程、`communicate()` 并发排空、超大超时和 N02 的真实系统调用结果均未做运行时复现；当前结论来自源码、提交 diff、CPython 源码语义和独立 Python 模型。
2. 未做 M>1、跨线程共享 socket、close/recv 竞争、fd 复用和 ASan/UBSan 压测。P1-2 的堆释放风险已由引用计数缓解，但 fd 生命周期竞争和调度器唤醒时序仍建议用压力测试确认。
3. N02 的 POSIX 执行验证未在 Linux/WSL 完成；建议在临时目录中用假可执行文件验证 `PATH` 未命中、空 PATH、相对 PATH、显式 `./prog`、`cwd` 无效和 `Popen`/`run` 两条路径。
4. N04 的泄漏需要 ASan/LeakSanitizer 或专门的分配计数测试确认；当前未执行编译和测试。
5. `communicate(timeout=...)`、进程组/作业对象、`TimeoutExpired.stdout/stderr`、Windows CTRL 事件和 `Popen.returncode` 运行中返回 0 等均为已文档化的兼容差异；本轮未把它们重复计为新的代码缺陷，但建议后续补端到端测试与 CPython 行为对照。
6. HTTP/TLS/证书、chunked 与响应体 max-length 不在本分区 C 文件中；若这些能力由 `stdlib`、`curl_glue.c` 或其他运行时模块实现，应由对应分区继续复核。
