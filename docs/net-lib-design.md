# net 库（C 网络库）—— 设计与 go 原语兼容

> 状态：**v1 已落地**（0.735，runtime/rt_net.c + stdlib/sigs/net.pysig + tests/run/net_basic.py、
> net_vthread.py）。目标链上的「写 C 库（网络库），能兼容我们的 go 原语」第一刀。

## 1. 目标与边界

- **C 实现**（`runtime/rt_net.c`），走 RTFN 运行期边界，与 `os`/`file` 模块同构；
- **无新堆对象**：socket 就是一个 `int` fd（继承 CLOEXEC），RC/GC/池零改动；
- **go 原语兼容**：在 vthread 里对阻塞 fd 调用 `accept/connect/recv/send/send_all` 时，
  运行期先 poll 等待、等待期间 `pa_vt_sleep(1)` 让出给 M=1 调度器 —— 其它 vthread 可继续跑；
- **非阻塞语义不隐藏**：用户 `set_nonblocking(True)` 后仍然按 Python 语义抛 `BlockingIOError`，
  运行期不替用户等；
- **挂起点统一**：`wait_readable` / `wait_writable` 是后续 M:N/async 统一调度器的唯一接点
  （与 `asyncio.wait_readable/wait_writable` 同语义）。

## 2. API（v1，15 个函数，全部在 `stdlib/sigs/net.pysig` 声明）

| 函数 | 签名 | 说明 |
|---|---|---|
| `socket()` | `-> int` | 新建 IPv4 TCP socket，返回 fd |
| `socketpair()` | `-> tuple[int, int]` | Unix domain 全双工对（测试/进程内通信用） |
| `bind(fd, host, port)` | `(int, str, int) -> None` | `host` 用 IPv4 字面量；`port=0` 让内核选 |
| `listen(fd, backlog=128)` | | |
| `accept(fd)` | `-> int` | 返回连接 fd |
| `connect(fd, host, port)` | | vthread 里用非阻塞 connect + 可写等待 |
| `send(fd, data)` / `send_all(fd, data)` | `(int, bytes) -> int` | 单次 / 循环发完 |
| `recv(fd, n)` | `-> bytes` | `n<=0` 返回空 bytes |
| `close(fd)` / `shutdown(fd, how)` | | `how`: 0=SHUT_RD 1=SHUT_WR 2=SHUT_RDWR |
| `set_nonblocking(fd, on)` | | 打开后 recv/send 抛 `BlockingIOError` |
| `getsockname_port(fd)` | `-> int` | bound/accepted 端口（不做通用 `getsockname`：
   | | | v1 只有「取端口」这个用得上，避免 int tuple 混合堆元素暂不可建的限制） |
| `wait_readable(fd, timeout_ms=-1)` / `wait_writable(...)` | `-> bool` | vthread 里让出等待；main 线程退化为 poll |

错误映射：`EAGAIN→BlockingIOError`、`ETIMEDOUT→TimeoutError`、
`ECONNREFUSED/ECONNRESET/EPIPE→ConnectionError`，其余 `OSError`（文本 `函数名: strerror`）。

## 3. 接入方式（为什么零 C++ 签名改动）

沿用 P0 声明式原生模块（[native-stdlib-cookbook.md](native-stdlib-cookbook.md)）：

1. `stdlib/sigs/net.pysig` —— 模块表**自动登记**（`driver/modules.cpp` 扫 `stdlib/sigs/*.pysig`），
   类型检查 / `from net import ...` / 符号推导全部自动；
2. `runtime/rt_net.c` —— `pa_net_<name>` 实现，加入 `PYADAMAS_RT_PARTS`；
3. `src/ir/rtfn.def` + `src/ir/rtfn.h` + `backend/call_rt.cpp` —— 15 个 RtFn（参数分组 `none/i1/i2/i3`，
   全部机器字/指针实参，无浮点），`tools/gen_rtfn.py` 生成符号表；
4. 没有硬编码分支：`lower/module/import.cpp` 的 `native_fn()` 优先走声明式映射，
   本模块不需要任何手工装配。

## 4. go 原语兼容（v1 做法与限制）

```python
import net
def server(a: int) -> None:
    data = net.recv(a, 4)      # vthread 里：无数据 → 让出，不阻塞 M
    net.send_all(a, b"pong")
def client(b: int) -> None:
    net.send_all(b, b"ping")
    print(net.recv(b, 4) == b"pong")
a, b = net.socketpair()
h1 = go server(a)
h2 = go client(b)
join(h1); join(h2)
```

- 判定条件：`pa_vt_active()`（rt_vthread.c 新增，返回当前是否有 vthread 上下文）。
  没有 go/join/sleep 的程序 `vt_current == NULL`，直接走阻塞 syscall，**行为与性能零变化**。
- 等待方式（0.736 起）：无限等待注册进调度器 poll 集（`pa_vt_wait_fd`），fd 就绪事件直接
  唤醒对应 vthread —— 不再 1ms 轮询空转；集合满（>1024 同时等待）才退化 1ms 轮询兜底。
  有限超时的 `wait_readable/writable(timeout_ms>=0)` 仍是 1ms 轮询（事件驱动的超时路径
  留给 M:N/async 统一循环）。挂起期间本 C 帧只持标量（fd/events），所以 GC 扫描挂起栈
  （按帧链）不扫这一帧是安全的；返回值前不持有堆引用。
- 限制（记录在案）：① 单 M（调度器仍是 M=1）；② 有限超时仍是轮询，且未做
  `select`/chan+fd 多路等待；③ IPv6 未接（`net_resolve4` 固定 AF_INET）；
  ④ Windows 只有明确 panic 桩。以上按「M:N 并发」轮次演进。

## 5. 下一步（按目标链）

1. **M:N 并发**：`wait_readable/writable` 换成真正的 fd 事件注册（epoll/kqueue → 调度器 park queue），
   多个 OS 线程（M）各自跑 vthread（N），网络等待不再靠 1ms 轮询；
2. IPv6 / `getsockname` 通用返回（需要混合 tuple 构造 helper，见 runtime 限制）；
3. `async/await` 侧适配：`asyncio.wait_readable` 与 net 挂起点共用事件循环；
4. Windows target：Winsock2 实现（`WSAStartup`/`ioctlsocket`/`WSAPoll`），当前 panic 桩保证
   交叉编译可用、运行期明确报错。

## 附录：UDP（0.747）

在同一套 fd 语义上补数据报收发，不新增堆对象：

| 函数 | 语义 |
|---|---|
| `socket_dgram()` | `SOCK_DGRAM` fd（IPv4） |
| `sendto(fd, data, host, port)` | 单个数据报发送，返回字节数 |
| `recvfrom(fd, n)` | 返回 `(bytes, host, port)`；vthread 内无数据时经 `pa_vt_wait_fd(POLLIN)` 让出 |

测试：`tests/run/net_udp.py`、`tests/run/net_udp_vthread.py`（后者两个 vthread ping-pong，验证 recvfrom 的协作等待）。Win64 仍是显式 panic 桩（Winsock 接线后续）。

## 附录：DNS 解析（0.752）

`resolve(host) -> str`：`getaddrinfo(AF_INET)` 解析成点分 IPv4，失败抛 OSError。
M=1 下 getaddrinfo 直接阻塞（与 CPython 一致）；M:N/异步解析是后续轮次。
测试 `tests/run/net_resolve.py` 覆盖 localhost/字面量解析与「解析 → connect → 收发」全链路。

## 附录：通用套接字选项（0.756）

`setsockopt_int(fd, level, name, value)` / `getsockopt_int(fd, level, name) -> int`：
int 值域，level/name 直接透传（SOL_SOCKET/SO_*、IPPROTO_TCP/TCP_* 等）。
测试 `tests/run/net_sockopt.py` 覆盖 SO_REUSEADDR 设置/读取与「关闭后立即重启监听」。

## 附录：本机主机名（0.779）

`gethostname() -> str`：`gethostname(2)` 包装（256B 缓冲、NUL 兜底、失败抛 OSError）。
测试 `tests/run/net_gethostname.py`。

## 附录：对端地址（0.784）

`getpeername_host(fd) -> str`：`getpeername(2)` + `inet_ntop(AF_INET)`，返回对端 IPv4 字符串（失败抛 OSError）。
测试 `tests/run/net_getpeername.py`（TCP loopback 两端互查）。

## 附录：本端地址（0.785）

`getsockname_host(fd) -> str`：`getsockname(2)` + `inet_ntop(AF_INET)`，返回本端 IPv4 字符串（失败抛 OSError）。
测试 `tests/run/net_getsockname.py`（bind/connect/accept 三种 fd）。

## 附录：poll 等待的行为测试（0.824）

`tests/run/net_wait.py`：非阻塞客户端 50ms 无数据 → `wait_readable` False；`wait_writable` True；
对端写入后 `wait_readable` True 且能 `recv` 到数据。

## 附录：UDP 边界行为（0.825）

`tests/run/net_udp_edge.py`：超时 0 无数据 → `wait_readable` False；非阻塞空 `recvfrom` 抛 OSError；
自发自收 UDP loopback 内容/端口一致；非法主机名 `resolve` 抛 OSError。

## 附录：网络 IO 快速路径（0.952，netio 轮）

背景：0.735 起的 net 模块在每个 send/recv/recvfrom/accept 前都做 `fcntl(F_GETFL)` 判
「用户是否把 fd 设成非阻塞」，再 `poll(0)` 探一次就绪，最后才 syscall。数据已就绪的
一个 IO 因此要 3 次系统调用；socketpair ping-pong 一轮（4 次 IO + 2 次调度器唤醒）
实测 14 次系统调用，系统调用占了 RTT 的大头。

**快速路径（`PYADAMAS_NET_FASTIO`，默认开；`=0` 逐位回退旧路径）**

1. **先做 IO，再决定等不等**：send/send_all/recv/recvfrom 直接带 `MSG_DONTWAIT` 调
   syscall。就绪路径 1 次系统调用；拿到 `EAGAIN` 才 `fcntl` 判用户语义（显式非阻塞 →
   按 CPython 语义抛 `BlockingIOError`，否则等就绪重试）。`MSG_DONTWAIT` 是单次调用
   标志，不改 fd 的 `O_NONBLOCK`，阻塞/非阻塞语义与旧路径逐条一致。
   accept 没有单次非阻塞标志，改为 `poll(0)` 探就绪 + `accept4(SOCK_CLOEXEC)`。
2. **调度器 poll 集零预检**：`pa_vt_wait_fd_nowait()`（rt_vthread.c）用于「调用方刚拿到
   EAGAIN、已确知未就绪」的挂起，省掉 `pa_vt_wait_fd` 的 `poll(0)` 预检。
3. **用户 O_NONBLOCK 记账**：net 自己创建/关闭 fd、`set_nonblocking` 是唯一改状态的
   入口，于是在创建/close/set_nonblocking 处记账（4096 项、`_Atomic unsigned char`、
   relaxed），EAGAIN 路径零 `fcntl`。查不到记录的外来 fd（os.open/os.dup）不缓存、仍走
   `fcntl`。已知边界：绕过 `net.close`（如 `os.close`）关闭 fd 后该 fd 号被外部复用并按
   net API 使用时，记账可能过期；`PYADAMAS_NET_FASTIO=0` 整体回退。
4. **recv/recvfrom 直接收进目标串**：`str_alloc_raw(n)` 后把数据 recv 进 `s->data`，
   省掉临时 `malloc + memcpy + free`。注意 EAGAIN 时先 `pa_rc_dec` 再挂起：vthread
   挂起时 C 帧不被 GC 扫描，堆对象不能跨挂起点（见 rt_net.c `net_wait_ready` 注释）。
5. **数字主机名快路径**：`net_resolve4()` 先用 `inet_pton` 试数字点分地址，命中就不走
   `getaddrinfo`（实测 286ns → 32ns/次，含端口串 snprintf）；非数字主机名原样回落。
6. `socket/socketpair/socket_dgram` 走 `SOCK_CLOEXEC`、accept 走 `accept4`，省掉
   每个 fd 2 次 fcntl。

**实测**（`tools/netbench/ab.py`：同一份 .s 分别链接基线/改动运行期，交替测量取中位数；
本机 48 核、负载 ~8；`taskset -c 30` 固定单核；M=1）

| 场景 | 基线 | 优化后 | 加速 |
|---|---|---|---|
| socketpair ping-pong 8B（1 对） | 23.1 ms / 3000 RTT | 19.3 ms | **1.19x** |
| stream 4KB（单向 2 万条） | 85.5 ms | 54.6 ms | **1.57x**（958 → 1499 MB/s） |
| stream 64B（4 万条） | 118.0 ms | 85.5 ms | **1.38x**（21.7 → 29.9 MB/s） |
| fan-in 16 等待者 ×200 轮 | 24.6 ms | 18.8 ms | **1.31x** |
| UDP ping-pong 64B（1 对） | 41.8 ms / 3000 RTT | 38.6 ms | 1.08x |
| pp 8 对（走满调度器） | 80.9 ms | 76.7 ms | 1.06x |

系统调用数（strace -c，ping-pong 1000 RTT）：14 → 8 次/RTT；UDP：10 → 8；
stream 4KB：6 → 2 次/条消息。M=8 侧的耗时仍由既有 M>1 调度路径（per-M 队列 +
2ms 条件变量等待 + 惊群广播）主导，本轮不动；M=1 是默认路径，收益即上表。

**功能验证（不重建编译器）**：`tools/netbench/check_rt.sh` 用基线编译器把用例编成 .s，
分别与旧/新 `rt.o`（`ld -r` 重组）链接，M=1/3/8 下输出逐字节比较：net_* / *vthread* /
mn_* 共 21 例全 OK。改 runtime 的 ASan 用例（lead 侧跑）：`net_vthread`、`net_udp_vthread`、
`net_poll_stress`、`net_udp_edge`、`net_wait`、`mn_container_workers`（recv 零拷贝 +
非阻塞记账 + 挂起前释放路径）。

## 附录：M>1 并行网络 IO 的 fd 等待集与 run queue（0.952 后，netio2 轮）

0.952 的网络快速路径只在 M=1 口径验收过；M>1 的 pp/stream/fan-in/UDP 会偶发
挂死或段错误（R9 的 per-M cond 原型 1/5 段错误即此）。本轮定位到两个独立问题：

1. **fd 等待集是全局单例，却被多个 M 并发读写（根因，已修）**。
   `vt_poll_fds/vt_poll_vts/vt_poll_n` 原来只在 M0 的调度器里 poll，但 M>1 时
   任意 worker M 上的 vthread 在 `pa_vt_wait_fd(_nowait)` 里直接 `vt_poll_add/remove`
   这些全局数组（无锁）：`vt_poll_n++` 丢更新、`poll()` 期间数组被改写，
   结果是被等待的 fd 从集合里「消失」（挂死）或条目错位（唤醒错误的 vthread →
   双重 resume/踩栈 → 段错误）。实测 master：M=8 pp 8 对 6/6 次挂死；fan-in M=3 8/8 超时。
   **修法**：等待集按 M 私有（`PaVtM.poll_fds/poll_vts/poll_n`），每个 M 只登记、
   只 poll 自己 vthread 的 fd，跨 M 零共享。
2. **run queue 唤醒是全局 broadcast（惊群，已修）**。所有 M 共享一把 `vt_q_lock`
   和一个 `vt_q_cond`，每次 `rq_push` 都 broadcast 唤醒全部空闲 M，只有一个 M
   有活干。**修法**：per-M `q_lock/q_cond`，入队只 signal home M；join/静默握手
   等全局路径仍用 `vt_q_lock`，退出时逐 M broadcast。

**实测**（`tools/netbench/bench_netio.py` + `tools/netbench/ab.py` 口径；本机 48 核
容器、负载 ~8、`taskset -c 40-47`；M=8、每个场景 5 次中位，单位 ms）：

| 场景 | master（成功次数） | 本轮 | 加速 |
|---|---|---|---|
| pp 1 对 3000 轮 | 114.5（1/6 成功） | 60.3 | 1.90× |
| pp 8 对 800 轮 | 全部挂死（0/6） | 21.2 | — |
| pp 32 对 300 轮 | —（0/5 挂死） | 46.2 | — |
| stream 4KB 4000 条 | 27.6 | 18.1 | 1.52× |
| stream 64B 8000 条 | 20.4 | 21.5 | ≈1.0× |
| UDP 1 对 3000 轮 | 121.6（2/6 成功） | 87.0 | 1.40× |
| UDP 8 对 800 轮 | 跑不完（挂死） | 28.2 | — |
| fan-in 16×100 轮 | 38.0（1/6 成功） | 9.3 | 4.1× |

per-M 条件变量相对「只修等待集」的额外收益（同口径 5 次中位）：pp 1 对 1.60×、
pp 8 对 1.43×、fan-in 1.80×、UDP 1 对 1.46×、UDP 8 对 1.16×、stream 4KB 1.06×、
stream 64B 0.97×。M=1 路径与 master 在噪声内（中位比 0.99–1.11，负载 ~8）。

**稳定性**：pp8/stream4k/udp8/fanin/pp32 五个场景 `PYADAMAS_NET_FASTIO=1/0` 各 50 轮、
M=8，共 494/500 通过（6 次失败全部是下面「残余风险」里既有的 refcount 竞态；
pp8/stream4k/udp8/fanin 四场景 398/400）；新回归用例 `tests/run/net_mn_pp.py`
（8 对 ping-pong）M=1/3/8 逐字节一致。

**残余风险（R11 netio3 已定位根因，修在编译器侧、待重建验收）**：no-GIL M>1 下 `go`/`join` 高频 churn 仍偶发
`refcount decrement on a freed object`（VT 句柄重复 dec）——pp32 压测 ~1/50、
把等待集修复单独拿出来（保留 master 全局条件变量）同样出现（7/500），
`PYADAMAS_VT_NO_GIL=0`（GIL 模式）下 0/60。属调度的 VT 生命周期既有竞态
（设计文档 0.902/0.903 记录的 churn 期残留），不是本轮两个改动引入；
`PYADAMAS_NET_FASTIO=0` 同样可复现，与零拷贝收包无关。
**R11 根因（netio3）**：不在 VT 所有权协议，而在**生成代码的 RC 内联快路径**。
0.895/0.896 的「共享对象原子 RC」只覆盖运行时 C 内部（`pa_rc_*_fast`）与外部符号
（`pa_rc_inc/dec*`）；但 0.895 起生成码的 inc/dec 走 codegen 内联快路径，它无条件做
普通 `h->rc++/--`，从不看 `pa_rc_atomic_enabled`。主线程对 VT 句柄的 inc/dec
（循环变量/容器/临时值；`hs` 是 `list[vthread]`）与 worker 上 rq 条目持引用
（`rq_entry_inc`，原子）/调度器收尾 dec（原子）并发时丢更新 → VT 提前释放 →
teardown 释放句柄容器时再 dec 一次（输出早已正确）。插桩实抓：失败 VT 在 join 循环里
rc 比应有值少 1 后被释放；把 worker 侧 rq 条目引用关掉、只剩主线程改句柄 rc 后
300/300 通过（对照：开着 3/300 失败）。
修法（分支 `p19-netio3`，`src/backend/call_rc.cpp`）：静态类型是 `vthread`/`chan`
（契约里唯一允许跨 M 共享的堆对象）的操作数，在内联 inc/dec 前加一条
`pa_rc_atomic_enabled` 动态分派，命中走 `pa_rc_*_slow`（原子 CAS + 跨 M 路由）；
str/list/dict 等不跨 M 的类型零额外指令，M=1/GIL 下分支恒不跳。TSan 没抓到是因为
生成代码不插桩（0.897 记录），TSan 只覆盖运行期 C。验收：重建编译器后 pp8 M=8
×100 轮 0 失败、M=1/3/8 输出逐字节一致、difftest（backend 改动）。

