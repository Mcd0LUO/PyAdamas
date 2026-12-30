# 15 runtime 网络/子进程/vthread/接口头

## 覆盖范围

- 逐行通读（或按函数完整阅读）：`rt_net.c`（约 1530 行）、`rt_net_win.c`（约 460 行）、`rt_subprocess.c`、`rt_subprocess_posix.c`（约 700 行）、`rt_subprocess_win.c`（约 915 行）、`rt_subprocess_private.h`、`rt_vthread.c`（约 1800 行，重点：栈分配/回收、全局状态保存恢复、调度循环、fd 等待、join/channel/sleep、destroy）、`rt_vthread_switch.c`、`rt_vthread_switch.h`，以及 `rt_api_concurrency.h`、`rt_api_containers.h`、`rt_api_layout.h`、`rt_api_memory.h`、`rt_api_platform.h`、`rt_api_stdlib.h`、`rt_api_text.h`、`rt_api_unwind.h`、`rt_api_values.h`。
- 交叉核对了编译器侧打包逻辑 `src/lower/process_calls.py`（`sp_field`/`sp_run_gen`/`sp_popen_gen`）、`tests/run/subprocess_run_streams.py`、`tests/run/subprocess_exc_imports.py`。
- 只读审计；未修改任何源码，未运行会写入 `build/` 的构建命令。

## 总体结论

未发现可由网络远端输入直接触发的越界写、`%s` 无界格式化或路径遍历（这些文件基本不做文件路径拼接；`cwd` 由调用方提供）。但发现 **2 个高置信度的功能/挂起缺陷**（子进程管道死锁、POSIX `run()` 复用只读 `/dev/null`）、**1 个中置信度的协程共享 socket 释放后使用风险**，以及若干跨平台/超时/进程组/错误语义的 P2 问题。

需要特别说明：任务点名的 **HTTP 客户端（URL 解析、TLS/证书、响应头/分块/max-length）在这 18 个 C 文件中不存在**。`rt_net.c/.h` 只提供原始 TCP/UDP socket（且 `pa_net_socket` 固定 `AF_INET`），全仓 grep 未发现 `chunked`、`Content-Length`、`Transfer-Encoding`、`SSL/TLS`、证书校验等实现；HTTP 层应在 Python stdlib/其它 glue（参见第 17 路报告），不在本次范围内。

---

## 发现

### [P1] 子进程输入写入先于输出排空，大输入+大输出可永久死锁（POSIX 与 Windows 均存在）

- **位置**：
  - POSIX `pa_subprocess_run`：`rt_subprocess_posix.c:216-235`（先循环 `write(in_w)` 全部 `input`），输出直到写入结束后的 `238-263` 才进入 `poll`/读管道循环。
  - Windows `pa_subprocess_run`：`rt_subprocess_win.c:433-444`（先 `WriteFile` 全部输入），`453-477` 才调用 `win_pipe_pump` 排空 stdout/stderr。
  - `pa_popen_communicate` 同样先写输入：POSIX `rt_subprocess_posix.c:553-572`，Windows `rt_subprocess_win.c:835-855`；之后才读输出。
- **类别**：资源等待/经典管道死锁；无超时默认永久挂起。
- **证据**：父进程在子进程 stdout/stderr 管道尚未被读取时阻塞在 stdin 写：

  ```c
  while (off < total) {
      ssize_t w = write(in_w, inp->data + off, total - off);
      ...
  }
  ```

  子进程若在消费完 stdin 前先产生超过管道容量（Linux 通常 64 KiB，Windows 匿名管道同理）的 stdout/stderr 数据并阻塞在写端，就不会再读 stdin；父进程也因此无法继续写、无法进入读输出阶段，形成双向等待。`subprocess.run(..., input=big, capture_output=True)` 且**未设置 timeout** 时不会被杀死，表现为永久挂起（设置了 timeout 才会在 `SIGKILL`/`TerminateProcess` 后抛出超时）。

  `Popen.communicate(input=...)` 同理：输入写循环（`rt_subprocess_posix.c:555-570`、`rt_subprocess_win.c:838-852`）先于任何输出排空；即使输入小于管道容量，只要子进程先塞满输出管道，后续 stdin 写仍会阻塞。

  另外，当用户提前访问了 `.stdout`/`.stderr`（已包装成文件对象）时，`communicate` 是**顺序**读取而非并发排空：

  ```c
  /* rt_subprocess_posix.c:576-596 */
  if (p->out_obj && p->err_obj) {
      PyAdamasStr* a = pa_file_read(p->out_obj, -1);   /* 阻塞到 stdout EOF */
      ...
      PyAdamasStr* b = pa_file_read(p->err_obj, -1);  /* 之后才读 stderr */
  }
  ```

  Windows 同构：`rt_subprocess_win.c:861-889`（`pa_file_read(out,-1)` 然后 `pa_file_read(err,-1)`；单包装时先读完一条，再 `win_fd_pump` 另一条）。若子进程在 stdout 关闭前持续写 stderr 且 stderr 管道填满，父进程阻塞在 stdout 读取，子进程阻塞在 stderr 写入，同样死锁（此时甚至不需要 `input`）。未提前包装文件对象的裸 fd 分支（POSIX `598-625`、Windows `882-888`）会同时 poll/排空两条管道，是正确的；问题集中在“先写输入”和“已包装管道的顺序读”。
- **触发场景**：`run()`/`communicate()` 传入较大 `input`，且子进程在读取全部 stdin 前向 stdout/stderr 写入超过管道缓冲的数据（典型如压缩/转换/过滤类程序、先大量打印再读输入的程序）；或子进程 stderr 输出量很大而 stdout 长时间不 EOF。
- **影响**：无超时的调用永久阻塞，线程/协程无法继续；设置超时后结果被丢弃（见下一条），调用方仍拿不到已产生的输出。这是相对 CPython 的明确行为偏差（CPython 用 select/poll + 非阻塞写或独立线程并发处理三条管道）。
- **修复建议**：输入、stdout、stderr 三路统一进入可写/可读事件循环（POSIX 用 `poll`+非阻塞 `write`，Windows 用重叠 IO 或独立泵线程），不要先把输入写完；对已包装为 `PaFile` 的管道也应在读取一路时并发排空另一路（或在 `communicate` 中改用底层 fd 事件循环，而不是 `pa_file_read(..., -1)` 顺序阻塞读）。
- **置信度**：高（控制流与管道容量语义明确）。是否实际触发取决于子进程写入/读取时序，因此是“特定输入下挂起”，但默认无超时使后果严重。

### [P1] 共享 socket 的接收/发送缓冲在对端 close 时被释放，阻塞中的协程恢复后存在释放后使用风险

- **位置**：
  - 接收缓冲生命周期：`rt_net.c:363-371`（`net_rbuf_del` 直接 `free(rb->data); free(rb)`，**未获取 `rb->mu`/自旋锁**），`pa_net_close` 于 `rt_net.c:1454-1462` 调用 `net_bt_del`/`net_rbuf_del`/`net_sbuf_del`。
  - 接收循环在进入阻塞前取得的 `rb` 指针在整个 `for(;;)` 期间复用：`rt_net.c:1143`（`NetRbuf* rb = net_rbuf_get(fdi);`）、`1177-1195` 加锁读取、`1255-1267` 解锁后 `net_block_until(fd, POLLIN)` 等待；唤醒后回到循环顶部继续解引用 `rb`（如 `1162-1164`、`1177-1186`、`1234` 的 `recv(fdi, rb->data, ...)`）。
  - 发送缓冲同构：`rt_net.c:605` 起的 `net_sbuf_del` 释放每 fd 发送缓冲；`pa_net_send_all` 的 M=1 合并路径持有 `NetSbuf*` 并可能在 `net_sbuf_flush_ex` 内阻塞等待（约 `960-1030`）。
- **类别**：内存安全 / use-after-free（fd 生命周期与跨协程并发关闭）。
- **证据**：`net_rbuf_del` 用 `atomic_exchange` 把表项置空（只能阻止“新的”查找拿到该对象），但不等待已经持有裸 `rb` 指针的阻塞协程退出，也没有引用计数。M=1 协作式调度下，协程 A 在 `pa_vt_wait_fd_nowait` 中 yield 后，协程 B 可以对**同一个 socket fd** 调用 `close()`；`pa_net_close` 随即释放 `rb->data/rb`。A 被 poll/POLLNVAL 唤醒后，在 `rt_net.c:1267` 之后继续执行，对已释放内存加锁、读写 `rb->len/off/eof/data`，并可能在已关闭/被复用的 fd 上 `recv`。fd 号若被新 socket 复用，旧 `rb` 内存还可能被重新分配给其它对象，形成更难预测的堆破坏。M>1（`PYADAMAS_VT_M>1`，见 `rt_vthread.c:660-697`）下为跨 OS 线程并发，且 `pthread_mutex_destroy(&rb->mu)` 与另一线程的 `NET_RB_LOCK`/`recv` 之间同样没有排空同步。发送侧 `net_sbuf` 是“按 VT 私有”的（`rt_vthread.c:227`、`pa_vt_net_sbuf_slot`），但同一 fd 的发送阻塞与另一协程 close 之间仍缺少生命周期保护。
- **触发场景**：多个 vthread/线程共享同一 socket（例如一个读任务阻塞在 `recv`，另一个任务/超时回调执行 `close`）；服务端连接关闭、超时取消、任务组 shutdown 等流程常见。
- **影响**：崩溃（UAF 读/写、对已销毁互斥量加锁）或潜在堆内存破坏；若 fd 被快速复用，还可能造成数据串扰。需要说明：上层 asyncio/任务取消逻辑可能保证“先取消读任务、再 close”，从而规避该竞态；但 C 层 API 本身未强制该顺序，且 Python 层允许跨线程/协程共享 fd。
- **修复建议**：为每 fd 的 `NetRbuf/NetSbuf` 增加引用计数（阻塞中的 IO 持有一份），`close` 仅摘除 fd 表并标记关闭/唤醒等待者，最后一个引用释放时再 `free`/`mutex_destroy`；或在 close 时显式唤醒并 join 该 fd 上的阻塞等待（类似先 `shutdown(SHUT_RDWR)` 再关闭），并确保唤醒路径不再访问旧缓冲。发送侧同理。
- **置信度**：中。代码路径与释放时序成立，但实际可触发性取决于上层是否严格串行化 close 与 recv（本次未深入 asyncio/stdlib 封装确认该不变量）。建议在 M=1 与 M>1 下分别构造“读阻塞中另一协程 close 同一 fd”的压力用例/ASan 验证。

---

## P2 问题

### 1. `subprocess.run()` 在 stdin 为 DEVNULL 且 stdout/stderr 也为 DEVNULL 时复用只读 `/dev/null`，子进程写输出失败

- **位置**：`rt_subprocess_posix.c:151-177`。stdin 分支 `open("/dev/null", O_RDONLY)` 并保存到 `devnull`；stdout/stderr 为 DEVNULL 时仅在 `devnull < 0` 时以 `O_WRONLY` 打开，否则直接复用该 fd：

  ```c
  } else if (stdin_mode == PYADAMAS_SP_DEVNULL) {
      devnull = open("/dev/null", O_RDONLY);
      child_in = devnull;
  }
  ...
  } else if (stdout_mode == PYADAMAS_SP_DEVNULL) {
      if (devnull < 0) devnull = open("/dev/null", O_WRONLY);
      child_out = devnull;   /* 可能是 O_RDONLY 打开的同一个文件描述 */
  }
  ```

  `child_setup` 随后 `dup2(child_out, 1)`。`dup2` 不改变打开文件描述的访问模式，因此子进程对 stdout/stderr 的 `write` 会得到 `EBADF`（Python 层表现为 BrokenPipe/异常退出，`check=True` 时误报 `CalledProcessError`）。
- **对照**：`Popen` 路径（`rt_subprocess_posix.c:436-460`）始终用 `O_RDWR` 打开 `/dev/null`，不受影响；Windows 用 `GENERIC_READ|GENERIC_WRITE`（`rt_subprocess_win.c` 的 `win_nul_handle`），也不受影响。问题仅限 POSIX 的 `run()`，且需要“stdin=DEVNULL 且任一输出也为 DEVNULL，并且子进程实际向该输出写数据”。
- **修复建议**：统一以 `O_RDWR` 打开 `/dev/null`（与 `Popen` 一致），或为读/写方向分别打开。
- **置信度**：高（POSIX 文件访问语义明确）；触发面较窄，定 P2。

### 2. 超时杀死不覆盖进程组/孙进程，且 `TimeoutExpired` 未携带已捕获的 stdout/stderr

- **位置**：`rt_subprocess_posix.c:245-258`（超时仅 `kill(pid, SIGKILL)`、`waitpid`，随后 `281-285` 关闭管道并 `free(obuf/ebuf)`，再 `pa_raise_c("TimeoutExpired", msg)`）；Windows 对应 `rt_subprocess_win.c:479-492`（`TerminateProcess` 后直接关闭/释放）。
- **问题**：
  1. 只杀直接子进程，未建立新进程组/作业对象，子进程派生的孙进程可能继续运行并持有管道写端（导致父进程读端 EOF 迟迟不到、资源泄漏）。CPython 在 `start_new_session`/`creationflags=CREATE_NEW_PROCESS_GROUP` 时会杀整个进程组。
  2. 超时异常只有消息字符串，没有 CPython `TimeoutExpired.stdout/stderr`（被释放的 `obuf/ebuf` 未挂到异常对象）。若上层没有另行补字段，则与 CPython 契约不一致。
  3. `Popen.kill/terminate/send_signal`（POSIX `518-535`）忽略 `kill()` 返回值；Windows `send_signal`（`rt_subprocess_win.c:786-801`）把 `CTRL_C_EVENT(0)` 当成空操作、把 `CTRL_BREAK_EVENT(1)` 当成 `TerminateProcess`，未实现 `GenerateConsoleCtrlEvent`。
- **修复建议**：默认或按 `start_new_session`/`CREATE_NEW_PROCESS_GROUP` 管理进程组并在超时时杀组；把已收集输出附加到 `TimeoutExpired`（或明确文档化差异）；透传/检查信号错误；补齐 Windows 控制台事件语义。
- **置信度**：中（异常属性是否由 Python 封装补齐未在本次范围内确认；`subprocess` 看起来是编译器直接 lower 的原生模块，未见独立 `.py` 封装）。

### 3. POSIX 多线程（M>1）下 `fork()` 后在子进程中执行非异步信号安全的分配/`execvp`，存在 fork+malloc 死锁风险；子进程 exec 失败被降级为退出码 127

- **位置**：`fork` 在 `rt_subprocess_posix.c:184`；shell 分支在子进程内 `malloc` 构造 argv（`24-35`），随后 `child_setup` 还会 `chdir`（`112`）并调用 `execvp`（`126`）；`exec` 失败统一 `_exit(127)`（`129-131`）。
- **问题**：
  1. `PYADAMAS_VT_M>1`（`rt_vthread.c:660-677`）时运行时存在多个 OS 线程；`fork` 只复制调用线程，若其它线程当时持有 libc malloc 锁或运行时分配器锁，子进程在 `fork` 与 `exec` 之间调用 `malloc`/`execvp`（内部可能分配）可能永久死锁。CPython 的规避方式是在父进程预构造好 argv/env、fork 后只使用异步信号安全函数（`dup2/close/chdir/execve`）。当前非 shell 路径的 `execvp` 也可能分配。
  2. 父进程没有 exec 结果回传管道，可执行文件不存在、权限错误、`cwd` 不存在等都表现为子进程退出码 127；`Popen` 构造阶段不会像 CPython 那样抛 `FileNotFoundError`/`NotADirectoryError`，只有 `check=True` 时经 `CalledProcessError` 间接暴露，错误类型与消息均不一致。
- **修复建议**：在父进程完成所有字符串/argv/env/`cwd` 校验与分配；子进程内避免 `malloc`（shell argv 也在 fork 前构造），或使用 `posix_spawn`（配合文件动作/`chdir`）；增加 exec 错误管道（`pipe`+`CLOEXEC`，父进程读取 errno 并抛对应异常）。
- **置信度**：中。fork+线程问题是真实的 POSIX 通用约束，但仅在显式开启多 M 并发时触发；exec 错误语义偏差确定。

### 4. Windows 以全局 `FIONBIO` 切换 socket 阻塞模式，多线程共享同一 socket 时会互相干扰

- **位置**：`rt_net_win.c:49-95`（`net_win_enter_nb`/`net_win_leave_nb` 对同一 `SOCKET` 直接 `ioctlsocket(FIONBIO, ...)`），调用点如 `pa_net_connect`（约 `313-357`）、`pa_net_accept`（约 `285-309`）、`pa_net_recv/send`。
- **问题**：Windows 的非阻塞状态是**每个 socket 的共享文件描述标志**，不是每调用/每线程的嵌套计数。两个 OS 线程同时对同一 socket 做阻塞 connect/recv 时，一个线程的 `enter/leave` 会把另一个线程正在等待的 socket 切回阻塞（或反之），造成伪 `WSAEWOULDBLOCK`、等待超时或阻塞语义错乱。POSIX 侧 `connect` 也通过 `fcntl(F_SETFL)` 临时改标志（`rt_net.c` `pa_net_connect`），存在同类但窗口更短的共享 fd 竞争。
- **修复建议**：若支持跨线程共享 socket，应使用每 fd IO 锁/引用计数串行化阻塞操作，或统一改用重叠 IO/`WSAPoll`+`WSAEventSelect`，避免在单次操作中反复改全局阻塞标志；至少在文档中明确“同一 socket 不得跨 M 线程并发阻塞调用”。
- **置信度**：中（取决于上层是否允许同一 fd 被多 OS 线程并发使用；M>1 为可选并发模式）。

### 5. 有限超时的网络等待在 vthread 内可能阻塞整个 M 调度线程，不产生协程让出

- **位置**：
  - Windows：`pa_net_wait_readable` 直接阻塞在 `WSAPoll`（`rt_net_win.c:133-156`）；`net_poll_wait` 同样是阻塞 `poll`（`rt_net.c:392-405`，POSIX 与 Windows 共用）。
  - 调度器 fd 等待入口对**有限超时**直接同步 `poll`：`rt_vthread.c:865-881`（`timeout_ms >= 0` 时 `vt_poll(..., (int)timeout_ms)`），仅无限等待（`<0`）才进入 `vt_wait_fd_sched` 让出。
  - 对照：POSIX 网络层对有限超时另有 `pa_vt_sleep(1)` 轮询循环（`rt_net.c` 的 `net_wait_events`/`net_wait_ready`），Windows 后端没有等价的“分片等待 + 让出”。
- **影响**：在协作式调度（M=1）或某 M 线程上，一个带秒级超时的等待会卡住该 M 上所有其它 vthread，直到系统调用返回/超时；与 POSIX 的分片等待行为不一致，也影响超时精度和调度活性。
- **修复建议**：统一有限超时路径——在 vthread 内把超时转为调度器定时器（`wake_ms`）+ 异步 fd 注册，或按短切片（如 1ms）poll 并 `pa_vt_sleep(0/1)` 让出；Windows 尤其需要补齐。
- **置信度**：高（控制流事实）；实际影响取决于是否有代码在 vthread 中传入有限超时（`socket.settimeout`、`wait_for` 等）。

### 6. Windows `socketpair()` 用临时监听端口+回环连接，存在本地端口抢占/连接错配窗口

- **位置**：`rt_net_win.c:255-302`（`socket(AF_INET, SOCK_STREAM)` 绑定 `127.0.0.1:0`、`listen`，再用 `getaddrinfo` 连接并 `accept`）。
- **问题**：监听套接字在 `accept` 前暴露在回环地址上，本机另一进程若在该窗口内连入，可能被当作“对端”接受（当前实现接受第一个连接且不校验来源/端口），从而把本应私密的一对 socket 交给非预期本地进程。这是经典的临时端口 TOCTOU/本地中间人问题；需要本地恶意进程与竞态窗口。
- **修复建议**：优先使用 `WSASocket` + `WSA_FLAG_OVERLAPPED` 配合 `AF_UNIX`（Windows 10 1803+ 支持 Unix domain socket），或用 `WSAStringToAddress` 绑定后立即连接并对 accepted 对端做地址/端口校验、连接后关闭监听；降低可利用性。
- **置信度**：中（需要本地攻击者且能命中毫秒级窗口；影响限于本地用户/进程间通信）。

### 7. Windows 命令行构造的边界问题：argv 内嵌 NUL 被 `strlen` 截断；`COMSPEC` 含空格时未加引号；`shell=True` 语义本身

- **位置**：
  - `rt_subprocess_win.c:145`（`wcl_arg` 中 `size_t alen = strlen(a);`），而 `PyAdamasStr` 按 `len` 保存字节且运行时允许任意字节串/字符串；参数内含 `\0` 时命令行会在首个 NUL 处截断（POSIX `execve` 本身也会因 NUL 失败，但错误表现不同）。环境变量路径已显式用 `strlen(k->data)==k->len` 拒绝内嵌 NUL（`sp_env_item`），argv 没有同等校验。
  - `rt_subprocess_win.c:92-97`：`getenv("COMSPEC")` 后直接 `wcl_puts(&c, comspec)` 再拼 ` /c "..."`，未对 `COMSPEC` 路径加引号；若路径含空格（自定义 `COMSPEC` 或某些安装位置），`CreateProcess` 的首段解析会失败。
  - `rt_subprocess_win.c:96-97` 的 `cmd /c "<原始命令串>"` 对 `shell=True` 的单字符串不做转义；这与“由调用方负责的 shell 字符串”一致，但内层引号、`cmd.exe` 的 `/S /C` 规则（首尾引号、`&`、`%` 等）与 CPython 仍可能有差异。
- **影响**：参数静默截断（可能导致错误命令/参数注入到非预期位置）或启动失败；`shell=True` 的命令注入属于调用方显式选择的功能，不计为越权漏洞，但应在文档/校验中明确“未做 shell 转义”。
- **修复建议**：argv 构造前显式拒绝（或按 CPython 抛出 `ValueError: embedded null byte`）任何 `len` 与 `strlen` 不一致的参数；对 `COMSPEC` 路径统一加引号；如要精确对齐 CPython，复用其 `list2cmdline`/`cmd.exe` 引号处理（当前 `wcl_arg` 对反斜杠和引号的处理本身是正确的，问题主要在 NUL 校验和外层 `cmd /c` 包装）。
- **置信度**：中（NUL 截断与含空格 COMSPEC 为确定性事实；实际触发需要相应输入/环境）。

### 8. 超时/等待毫秒与 double 秒在极端值下的整数转换溢出

- **位置**：
  - `rt_subprocess_posix.c:240` 与 Windows 对应逻辑：`deadline = now_ms + (int64_t)(timeout * 1000.0)`（`timeout` 为 `double`）；`rt_subprocess_posix.c:505-511` 的 `poll(..., (int)(timeout_ms))`。
  - `rt_net.c:397`：`poll(..., timeout_ms < 0 ? -1 : (int)timeout_ms)`；`rt_vthread.c:876` 同样把 `int64_t timeout_ms` 强转 `int`。
  - `rt_vthread.c:1484`：`wake_ms = vt_now_ms() + ms`（`ms` 为 `int64_t`，仅拒绝负值）。
- **问题**：`timeout` 为 `inf` 或超过 `INT64_MAX/1000` 的有限 double 时，转换为整数是未定义/实现定义行为（常见为饱和或负大数），可能导致立即超时、错误超时或 `poll` 以负数进入无限等待；`timeout_ms` 大于 `INT_MAX` 时被截断为较小正值。CPython 对过大的超时会抛 `OverflowError`。
- **修复建议**：转换前做 `isfinite` 与范围检查，超范围映射为“无限等待”或抛 `OverflowError`；内部统一用 `int64_t` 截止时间并在传给 `poll`/`Sleep` 前按平台上限钳制（`poll` 超时为 `int`，Windows `WaitForSingleObject` 为 `DWORD`）。
- **置信度**：高（数值边界事实）；需要调用方传入极端值，定 P2。

### 9. Windows `poll` 兼容层对非 socket 句柄一律报告“可读/可写”，可能造成伪就绪与忙转

- **位置**：`rt_api_platform.h:103-166`（`pa_poll`）。对无法识别为 socket 的 fd，只要 `GetHandleInformation` 成功，就把 `revents` 直接设为请求的 `POLLIN|POLLOUT`（`142-145`），并不检查管道/文件的实际可读状态或 EOF。
- **影响**：对匿名管道、普通文件等 CRT fd 调用 `poll` 时会立即返回就绪；若上层据此非阻塞读，可能得到 `EAGAIN`/无数据或在 vthread 调度器中形成“就绪—空读—再等待”的忙循环（`rt_vthread.c` 的 fd 等待集与 `rt_net` 主要处理 socket，但通用 `poll` 也可能被文件/管道路径使用）。当前子进程 Windows 泵主要用 `PeekNamedPipe`，因此暂未直接命中；属潜在平台语义偏差。
- **修复建议**：对管道使用 `PeekNamedPipe`/重叠 IO 判定可读，对普通文件保持“始终就绪”需在注释中明确（普通磁盘文件确实通常可读）；或让文件/管道等待走各自的异步机制，不套用 socket 的 `poll` 语义。
- **置信度**：中（语义偏差确定，实际性能/正确性影响依赖调用面）。

---

## 低置信度 / 待确认

1. **21 位 stdio 模式的符号扩展依赖实现定义的有符号右移**。`sp_mode`（`rt_subprocess_private.h:36-38`）为：

   ```c
   return (int64_t)(((uint64_t)modes << (43 - shift))) >> 43;
   ```

   这里先把左移结果转为 `uint64_t`，再经 `(int64_t)` 转换后对**有符号**结果做 `>>43`。按 GCC/Clang/MSVC 的常见两补码+算术右移行为，`-1/-2/-3` 能正确还原（已用 64 位算术模拟验证：字段 `0x1FFFFF` 在 shift=0/21/42 均解码为 `-1/-2/-3`），不是此前担心的“零扩展成 2097151”。但 C 标准对“负整数右移”是实现定义；若未来更换严格合规的编译器/平台，建议改成显式符号扩展（如 `int64_t x = (int64_t)((uint64_t)modes << n); return x >> 43;` 仍依赖算术移位，或用 `(x ^ (1LL<<20)) - (1LL<<20)` 之类无符号运算），并把字段宽度从 21 位与 `NET_NB_FDS`/fd 上限的关系写入契约。另：真实 fd 号若超过 `2^21-1` 会被掩码截断（常规 `NOFILE` 不会达到），建议确认是否需要加宽。
2. **`pa_net_resolve` 仅支持 IPv4**（`hints.ai_family=AF_INET`，`rt_net.c` 约 `690` 行起；`pa_net_socket` 固定 `AF_INET`），而 `pa_net_getsockname_port` 等又能处理 `sockaddr_in6`。若运行时宣称支持 IPv6 或 `socket.create_connection` 处理 IPv6 主机名，需要确认是否有另一套 IPv6 实现（本次列出的文件中未见）。更像是当前有意的 IPv4-only 范围，故只作观察。
3. **`pa_vt_join` 异常克隆顺序经复核是安全的**：阻塞分支在 `rt_vthread.c:1456-1457` 先 `exc_clone` 后释放额外引用；已完成分支的 `pa_rc_dec`（`1448`）只平衡进入时的 `pa_rc_inc`，调用方帧仍持有对象引用，`vt_destroy` 释放 `exc`（`rt_vthread.c:1777-1791`）不会早于克隆。未发现可报告的 UAF。
4. **`str_alloc_raw` 始终预留并写入结尾 NUL**（`rt_json_codec.h:41` 注释及实现），因此 `rt_net.c` 中 `buf[got]='\0'`、`rt_net_win.c` 中同类写法在 `got<=want` 时不构成越界；`recv` 长度在传入 `INT_MAX` 截断前也有 `n>0` 与分配大小约束。未发现基于 `%s` 的无界格式化（错误构造均使用带长度的 `snprintf`/`pa_raise_c`）。
5. **参数引用/注入**：POSIX 列表形式 `execv` 不经 shell，参数中的空格/引号/`;` 不会被解释；Windows 列表形式的 `wcl_arg` 对空格、制表符、引号和反斜杠的处理与 CPython `list2cmdline` 基本一致（含“仅在需要引号时加引号、引号前反斜杠翻倍”）。真正的 shell 注入只发生在显式 `shell=True` 的单字符串路径，属于调用方选择。`cwd` 由调用方给定且不做路径拼接，未发现路径穿越面（但无效 cwd 的错误语义见 P2-3）。

## 头文件契约一致性

- `rt_api_stdlib.h:300-360` 声明的 `pa_subprocess_run`（`argv/flags/timeout/cwd/modes/input/env`）、`pa_popen_new/communicate/wait/poll/kill/terminate/send_signal/stdout/stderr/...` 与 POSIX/Windows 实现的函数名、参数个数、`int64_t`/`double` 类型和返回约定一致；`modes` 三字段打包（bits 0/21/42、21 位）与编译器 `sp_field`（`src/lower/process_calls.py`）及 `sp_mode` 解码匹配。
- `rt_api_concurrency.h` 中 `pa_vt_spawn/join/sleep/wait_fd`、channel/future/event/lock/queue 等声明与 `rt_vthread.c` 定义一致；`rt_vthread_switch.h` 的 `PaVtCtx` 寄存器布局与 `rt_vthread_switch.c` 汇编保存的偏移（POSIX `rsp/rip/rdi`、Windows `rsp/rip/rcx` 及 callee-saved 寄存器）一致，且栈顶放置了 `vt_stack_underflow` 返回地址哨兵（`rt_vthread.c:505-509`），入口 ABI 对齐正确。
- `rt_api_layout.h` 的对象头/kind 枚举/静态断言与 `rt_subprocess_private.h` 的 `PYADAMAS_RC_OBJ_POPEN`、`rt_vthread.c` 的 `PYADAMAS_RC_OBJ_VT/CHAN` 等使用一致；`rt_api_memory.h` 的 GC pin/unpin、RC fast path、`rt_api_unwind.h` 的异常上下文 TLS 槽，均在 vthread 保存/恢复路径（`vt_save_globals/vt_load_globals`）中被对应处理。
- 未发现“头文件声明了实现里不存在/签名不符”的确定性问题。个别函数（如 `pa_popen_set_stdout` 等）可能由其它编译单元实现，但本路范围内未发现矛盾。

## 未覆盖与建议的后续验证

- 未审计 HTTP/TLS/证书/分块/max-length 与 Python 层 `subprocess` 封装、`asyncio` 任务取消与 socket close 的上层不变量（建议由对应 stdlib/IO 路与并发路确认）。
- 未执行编译/测试（遵守只读约束）。建议优先构造并运行：
  1. `subprocess.run` 大 `input` + 子进程先输出 >64 KiB 后读 stdin（无 timeout）的挂起用例（POSIX/Windows）；
  2. `stdin=DEVNULL, stdout=DEVNULL` 且子进程写 stdout 的退出码/输出用例；
  3. 一个读协程阻塞时另一协程 close 同一 socket 的 ASan/UBSan 用例（M=1 与 `PYADAMAS_VT_M=2`）；
  4. `communicate(input=..., stdout=PIPE, stderr=PIPE)` 且 stderr 大量输出的顺序读取用例；
  5. 极端 timeout（`1e300`、`INT64_MAX`）与超大 `sleep_ms` 的错误码/溢出检查。
