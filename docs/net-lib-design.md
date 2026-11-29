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
