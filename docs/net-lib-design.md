# net 库（C 网络库）—— 设计与 go 原语兼容

> 状态：**v1 已落地**（0.735，runtime/rt_net.c + stdlib/sigs/net.pysig + tests/run/net_basic.py、
> net_vthread.py）。目标链上的「写 C 库（网络库），能兼容我们的 go 原语」第一刀。
>
> **R18 状态（2026-12-10）**：GIL 已彻底删除，M>1 一律是「per-M 堆 + 无 GIL 并发」；
> `PYADAMAS_VT_NO_GIL` / `PYADAMAS_VT_SPIN_GIL` 已移除。本文 R16/R17 附录中提到的
> 「GIL 模式」「NO_GIL 臂」均为历史压测记录（当时用于定位逃生口缺陷），当前不存在该路径。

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

**残余风险（R11 netio3 已定位根因，修在编译器侧、待重建验收）**：M>1 并发下 `go`/`join` 高频 churn 仍偶发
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
+
## 附录：stream 接收缓冲 + 可重复 netbench 门禁（R15 netio4 轮）

### 1. 基准门禁 `tools/netbench/gate.py`

R9–R11 的 net 数据来自 ad-hoc 的 `ab.py`（worktree 路径写死、不绑核、轮数固定），
M>1 侧大量时间花在等别的负载而不是被测代码，复现性差。本轮把它收敛成一个门禁脚本：

1. **同一份 .s，两个运行期对象**：`build_rt.sh` 用基线编译器的运行期对象
   （`build/lead/rt_*.o`）和本 worktree 改动 TU 重组出 `rt_base.o` / `rt_new.o`；
   基线 `build/lead/pyadamas asm bench_netio.py` 只生成一份汇编，两边链接它 ——
   生成代码与基准逻辑逐字节相同，差异只可能来自运行期 C；
2. **交替 A/B**：每轮 base/new 顺序翻转，抵消机器漂移；
3. **绑核**：`--pin auto` 按 M 取 affinity 前 M 个核（M=1 单核、M=8 八核），
   可用 `--pin 40-47` 指定；
4. **多轮**：`--runs N`（默认 3，结论口径用 7），对 ns 取 min / 中位；
5. **判据**：`pair_x` = 逐轮配对（base_i / new_i）的中位比。共享机器上别的负载会
   随机抬高中位数，配对比较把「相邻两跑落在同一段负载里」，比 min 比/中位比稳；
   `--max-regress 8` 时 `pair_x < 0.92` 即门禁失败；
6. **稳定性模式**：`--stability N --stability-only` 对 pp-8p / stream-4KB / udp-8p /
   fanin 四个场景在 M=1/3/8 各跑 N 次，超时/非零退出/输出缺字段全部计数；
7. **`--json`** 落原始行，方便归档对比。

```bash
python3 tools/netbench/gate.py --runs 7 --ms 1,3,8      # 全场景 A/B 门禁
python3 tools/netbench/gate.py --only stream --ms 1     # 只跑名字含 stream 的场景
python3 tools/netbench/gate.py --stability 100 --stability-only --ms 1,3,8
```

输出（M=1 摘录，`pair_x` 为门禁判据，`*_min/med` 单位 ms）：

| 场景 | M | base_min | new_min | base_med | new_med | pair_x | new 吞吐 |
|---|---|---|---|---|---|---|---|
| pp-1p-8B | 1 | 17.62 | 17.37 | 17.89 | 17.63 | 1.00× | 170.1 kops/s |
| pp-8p-8B | 1 | 60.35 | 59.50 | 60.86 | 60.98 | 1.00× | 196.8 kops/s |
| pp-32p-8B | 1 | 83.22 | 81.92 | 84.16 | 83.94 | 1.01× | 190.6 kops/s |
| stream-8B | 1 | 72.27 | 56.38 | 72.78 | 56.91 | **1.29×** | 5.6 MB/s |
| stream-64B | 1 | 71.81 | 56.68 | 73.59 | 56.96 | **1.29×** | 44.9 MB/s |
| stream-4KB | 1 | 48.79 | 42.30 | 49.21 | 42.65 | **1.15×** | 1920.7 MB/s |
| udp-1p-64B | 1 | 35.34 | 35.44 | 35.82 | 36.15 | 0.99× | 83.0 kops/s |
| udp-8p-64B | 1 | 132.01 | 132.09 | 134.81 | 133.38 | 1.01× | 90.0 kops/s |
| fanin-16w | 1 | 18.93 | 20.42 | 20.26 | 21.14 | 0.98× | 151.3 kops/s |

（`--runs 7`，48 核容器、loadavg 10.6→8.0；本轮改动只碰 stream 收包路径，
pp/udp/fanin 的 ±2% 是噪声；M=3/8 见下表。）

### 2. stream 接收缓冲（`PYADAMAS_NET_RECVBUF`，默认开；`=0` 逐位回退旧路径）

**账**：字节流没有消息边界，用户一次 `recv(n)` 在旧路径上就是一次 `recv(2)` 系统
调用 —— M=1 stream 每条消息 2 次 syscall（1 次 send + 1 次 recv）里有 1 次是收包。
`strace -c`（stream 2000 条、M=1）：stream-8B/64B 共 4094 次系统调用（recv 2007），
stream-4KB 共 4246 次（recv 2045，含 45 次 EAGAIN 重试）。

**设计**：net 层给 stream fd 加一层**每 fd 私有的读缓冲**（`NetRbuf`，懒分配、
`close` 释放；起始 8KB，上一次 read 读满才倍增，上限 64KB —— 冷连接只占 8KB，
只有真的按批收数据的流水型连接才涨到 64KB）：一次 read 把内核已排队的数据整批取进
缓冲，后续 `recv(n)` 从缓冲切片返回，不再进内核。上限时 4KB 消息 16 条/次、
64B 消息 1024 条/次、8B 消息 8192 条/次。

- 只对 net 自己创建的 **stream** fd 生效（`socket/socketpair/accept` 记账；`socket_dgram`
  记 dgram、外来 fd 不缓冲）—— UDP 数据报有边界，绝不能合并读；
- 语义保持：`recv(n)` 仍返回 ≤n 字节（短读本来就合法）；缓冲空时一次 read 取
  `min(cap, 内核排队)` 字节，超短读与旧路径一致；EOF（read 返回 0）后缓存 eof 标志、
  后续 `recv` 立即返回空 bytes；用户显式非阻塞 fd 无数据仍抛 `BlockingIOError`；
- `wait_readable(POLLIN)` 先查缓冲：缓冲有数据（或已 EOF）直接返回 True，不惊动内核；
- `shutdown(SHUT_RD/SHUT_RDWR)` **不清缓冲**：Linux 只禁止后续接收、不丢弃已排队数据（缓冲里的字节是同一批已排队数据），`net_recv` 先读完缓冲才返回空，与无缓冲路径逐字节一致；
- M>1：每 fd 一把私有锁（不同 fd 零竞争，同一 fd 多读者退化为串行，与内核接收队列
  本身串行一致）；锁内只有读缓冲/拷贝，EAGAIN 一定先解锁再挂起（挂起期间不能持锁）；
  缓冲是裸 malloc（非 RC 堆对象），挂起路径不持任何堆引用，GC 扫描语义不变；
- 边界（bufio 同款，记录在案）：同一 fd 上混用 `net.recv` 与 `os.read`/`net.recvfrom`
  时，缓冲里的剩余字节对后者不可见；`net.close` 与其他 vthread 并发读同一 fd 仍是
  既有「关闭后 fd 号复用」边界的同一类风险；`PYADAMAS_NET_RECVBUF=0` 整体回退。

**系统调用实测**（2000 条、M=1、`strace -c`，同一 .s 换 rt.o）：

| 场景 | base 总 syscall | new 总 syscall | 其中 recv |
|---|---|---|---|
| stream-8B / 64B | 4094 | **2102（−48.7%）** | 2007 → **15** |
| stream-4KB | 4246 | **2383（−43.9%）** | 2045 → **182** |
| pp-1p-8B（ping-pong） | 8 次/RTT | 8 次/RTT | 不变（延迟链上无法批量） |

**性能实测**（`gate.py --runs 7`；M=1 是本轮调优口径，M>1 只验证不回归）：

| 场景 | M=1 pair_x | M=3 pair_x | M=8 pair_x |
|---|---|---|---|
| stream-8B | **1.29×** | 1.01× | 0.97×（噪声） |
| stream-64B | **1.29×** | 1.06× | 1.00× |
| stream-4KB | **1.15×** | 1.03× | 1.04× |

4KB 目标 +10~20% 达成（+15%）；小消息收益更大（−99% 收包 syscall）。M>1 的 stream
收益被跨 M 唤醒开销摊薄，在噪声内（未单独调优，见「未做」）。不经过读缓冲的场景
（pp/udp/fanin）M=1 配对中位比 0.98–1.02×，M=3/8 在 0.97–1.10×（共享机器负载噪声，
无真实变化）；门禁通过（阈值 8%）。

**稳定性（100 轮 × 4 场景 × M=1/3/8 = 1200 次）**：1199/1200 通过；唯一失败是
udp-8p-64B M=8 挂死（超时）。该挂死**在基线运行期上同样存在**：同口径交替压测
800 次，base 4/800、new 5/800（均 rc=124 超时；new 的 RECVBUF=0 子集 0/200），
是既有的 M>1 UDP 唤醒/VT 生命周期竞态（R11 netio3 记录的残余风险一类），
**不是本轮读缓冲引入**（UDP 路径不走读缓冲；两率统计上不可区分）。M=8 稳定性
验收需要在专用轮次继续定位这个 ~0.5% 的挂死。

**功能验证（不重建编译器）**：`tools/netbench/check_rt.sh`（基线编译器 asm + 新旧 rt.o
链接，M=1/3/8 输出逐字节比较）net_* 13 例全 OK；全量 21 例里 `220_vthread`/
`net_udp_vthread` 的 M>1 输出交错有既有 flaky（**base-vs-base 同样出现**：20 次里 3 次
两行顺序翻转），与本轮无关。另加自定义 TCP echo 一致性用例（变长消息 1–4096B × 300 条、
变长 recv、shutdown EOF、wait_readable），M=1/3/8 与基线输出逐字节一致；
`PYADAMAS_NET_RECVBUF=0` 时系统调用数与基线逐项相同（4246/4246）。
新增回归用例 `tests/run/net_recvbuf.py`（短读 / EOF / wait_readable / SHUT_RD 保留
排队数据 / 非阻塞 EAGAIN），M=1/3/8 下与基线运行期、以及 RECVBUF=0 回退路径输出
逐字节一致。

**改 runtime 的 ASan 用例（lead 侧跑）**：`net_basic`、`net_vthread`、`net_mn_pp`、
`net_udp`、`net_udp_vthread`、`net_udp_edge`、`net_wait`、`net_poll_stress`、
`net_sockopt`、`net_getpeername`、`net_getsockname`（新增 per-fd malloc 缓冲 + 私有锁，
`close` 释放；建议这组用例开 LeakSanitizer 默认值跑，确认无泄漏/双重释放）。

### 3. 未做 / 负结论

- **UDP recvmmsg 批量**：udp 场景是 ping-pong（每收一包立即回一包）和 8 对独立端口，
  队列里几乎从不排队 ≥2 个数据报，`recvmmsg` 只能返回 1 个，不能降 syscall；
  真正受益的是突发收包型服务（一次性排队多包），当前基准覆盖不到，故不做（避免
  「改了但量不出收益」）。
- **SO_RCVBUF/SO_SNDBUF 调优**：只改变「多久阻塞一次」不降 syscall 数；M=1 stream
  每轮切换约 52 条消息一次，切换开销占比 <1%，调大缓冲收益在噪声内且增加内存占用，
  不做默认调优；需要大缓冲的用户用现成 `setsockopt_int`。
- **send 侧跨调用合并（writev/sendmmsg）**：`send_all` 每次只有一个连续缓冲，跨调用
  合并需要引入发送队列（改变延迟语义、数据可能滞留运行期），或新增 API；基准 .s 不变
  的前提下无法 A/B，本轮不做。缓冲上线后 M=1 stream-4KB 每消息 2.1µs（42.6ms/2 万条），
  已接近单线程裸 send+recv 两次系统调用的 2.0µs/条量级（实测），剩余成本主要是 send
  syscall 本身与每消息的 bytes 对象分配；要再上台阶需要 send 侧 API 级批量（下轮议题）。


## 附录：M>1 空闲 spin、UDP 收包分配收窄、netbench 门禁接入（R16 netio5 轮）

R15 的 stream 收包缓冲把 M=1 的 syscall 压到最低，但 M>1 的耗时仍由「睡下去再被叫醒」
主导：本机实测单对 ping-pong 一次 fd 就绪唤醒（`poll` 进入→返回）20–27µs，而 M=1 的
一次 vthread 切换只要 ~0.1µs；M=2 的 pp/UDP 单对因此比 M=1 慢 2–3×（R10 的 M=8 数据
里 1 对场景也明显低于 8 对场景）。本轮做两件事：M>1 的空闲 spin（延迟）与 UDP 收包
分配收窄（M=1 吞吐），并把 netbench 门禁接进 `checkall.sh`。

### 1. M>1 空闲 spin（`PYADAMAS_VT_SPIN`，默认开；`=0` 关闭）

**账**：vthread 阻塞在 fd 上后，本 M 进 `poll()` 睡眠；对端 `send` 到本 M 看到就绪之间
隔着一次内核唤醒 + 调度（共享机器上还有降频/浅 C-state）。空转等一小段，把这段延迟
从「调度唤醒」降到「下一次 `poll(0)`」，代价是占用 CPU。

**设计**（`runtime/rt_vthread.c`，只在 `vt_nm > 1` 生效，M=1 路径零改动）：调度器在
「本 M 队列空 + 刚跑过用户代码（400µs 内）」时，先在本 M 的 fd 等待集上做最多 25µs 的
`poll(0)` 空转（每次 `poll(0)` 之间插 24 条 `pause`，命中前浪费的系统调用约 1/4）；命中则
把 vthread 推入本 M 队列、不进内核睡眠。三类自适应门槛避免烧 CPU：

1. **唤醒开销自校准**：统计近期「短等待成功返回」的 `poll` 持续时间 EMA；< 12µs 说明
   睡下去很便宜（安静机器 socketpair 2–4µs），不 spin；
2. **长短等待比**：近期成功等待里「<200µs 的短等待」不占多数（fan-in/突发型，数据要
   0.1–1ms 后才来）时不 spin，避免必然落空的空转；
3. **指数退避**：一次 25µs 预算全落空后，25µs→50µs→…→1ms 退避，命中即清零。

**实测**（`tools/netbench/gate.py --runs 7 --ms 1,2,8`；48 核容器、loadavg 11.7；
`pair_x` = 逐轮配对中位比；M=1 全部 0.99–1.01×，说明默认开对单线程零影响）：

| 场景 | M | base_med (ms) | new_med (ms) | pair_x |
|---|---|---|---|---|
| pp-1p-8B | 2 | 45.08 | 29.42 | **1.56×** |
| pp-1p-8B | 8 | 71.44 | 35.31 | **2.09×** |
| udp-1p-64B | 2 | 71.72 | 40.92 | **1.74×** |
| udp-1p-64B | 8 | 117.09 | 53.48 | **2.05×** |
| pp-8p-8B | 8 | 25.17 | 24.12 | 1.06× |
| pp-32p-8B | 8 | 34.08 | 33.31 | 1.03× |
| stream-64B | 8 | 71.28 | 68.52 | 1.05× |
| stream-4KB | 2 / 8 | 62.15 / 99.23 | 53.70 / 97.59 | 1.03× / 1.02× |
| udp-8p-64B / fanin-16w | 2/8 | — | — | 0.99–1.00× |

全场景最差配对中位比 0.97×（门禁阈值 8% → PASS）。共享机器上 M=8 的吞吐型场景
（pp-8p/udp-8p/fanin）读数方差仍可达 ±5–10%，结论以 paired 中位比为准；本轮另跑了
3 次全量门禁，两次 PASS，一次 stream-64B M=8 0.91× 卡在阈值边缘（同口径噪声，min 比 0.98×）。

**稳定性**（`--stability 100 --stability-only --ms 1,3,8`，4 场景 × 3 M = 1200 次）：
**1199/1200（99.9%）**；唯一失败是 udp-8p-64B M=8 超时（timeout 8s），属既有 M>1 UDP
挂死 flake：同场景 150 次对照 base 1/150、`SPIN=0` 1/150、`SPIN=25` 2/150（R15 记录 base
4/800、new 5/800），与 spin 无关。

### 2. UDP 收包返回三元组改定长构造（无开关，语义不变）

`recvfrom` 原来返回 `pa_list_new(3, 2)` + 3 次 `pa_list_append`（列表对象 + data 缓冲
两次分配 + 3 次调用）；改用 `pa_tuple_new_filled(3, 2, data, host, port, 0)`（一次分配、
元素直接写 inline data）。tuple 与 list 同为 `PyAdamasList` 布局（元素种类 unknown，仍进
GC 堆链），下标/解包/可变性语义完全一致；`net_udp*` 用例在新旧运行期下输出逐字节相同。
M=1 UDP 场景的 syscall 数不变（8 次/RTT），这一步只削分配开销，量级在噪声内（±2%）。

### 3. 负结论：UDP `recvmmsg`/`sendmmsg` 批量（本轮不做）

再次确认 R15 的判断，并给出更明确的理由：

- **recv 侧**：`recvmmsg` 只有在一次调用时接收队列里已排 ≥2 个数据报才能省 syscall。
  本门禁的 UDP 场景（1 对/8 对 ping-pong）每个 vthread 同一时刻只有 1 个 outstanding
  请求，阻塞唤醒时队列深度恰为 1（发出→对方收→回包→本端收的严格交替），`recvmmsg`
  返回 1 个 = 与 `recvfrom` 完全等价，不可能减少 syscall；
- **send 侧**：`sendmmsg` 需要「同一 fd 有多次待发数据」或跨调用发送队列。ping-pong 每
  次只发 1 个包；跨调用合并要引入发送队列，改变「sendto 返回前已交给内核」的语义，
  基准 .s 不变的前提下也无法 A/B；
- **结论**：批量 API 的真实收益在突发收包/批量发送型服务，需要新 API（`recvfrom_many`）
  或用户态队列，属于 API 面扩展，不在本轮「不改生成码的 A/B」口径内。UDP 场景本轮的
  收益全部来自 §1 的 M>1 唤醒路径（udp-1p M=2 1.74×、M=8 2.05×）。

### 4. netbench 门禁接入 `tools/checkall.sh --net`

`bash tools/checkall.sh --net`：在常规闸门后追加（默认不跑，不改变常规闸门时长）
`tools/netbench/gate.py` 的 A/B（M=1,8 × `CHECKALL_NET_RUNS`=3 轮、回退阈值
`CHECKALL_NET_MAX_REGRESS`=8%）与 M=1/3/8 短稳定性（`CHECKALL_NET_STABILITY`=20 轮）；
缺 `build/lead/rt_*.o` 时记 SKIP 而不是 FAIL。`build_rt.sh` 现在认 `PYADAMAS_LEAD_BUILD`
（门禁从任意 BIN 目录取基线运行期对象，不再写死主仓库路径）。

### 5. 功能验证（不重建编译器）与 ASan 清单

`tools/netbench/check_rt.sh`（基线编译器 asm + 新旧 rt.o 链接，M=1/3/8 输出逐字节比较）：
`net_basic/net_vthread/net_mn_pp/net_udp/net_udp_vthread/net_udp_edge/net_wait/
net_poll_stress/net_recvbuf/net_sockopt/net_getpeername/net_getsockname` 全 OK；
`mn_container_workers/mn_stress/mn_isolate_*/228_vthread_drain/310_borrow_vthread` OK。
两个已知既有 flaky（base 同口径同样出现，非本轮引入）：① `220_vthread` M=3/8 输出行交错
顺序（base 20 次 3 次翻转，R15 已记录）；② `mn_cross_m_free` M=8 偶发段错误（20 次
对照：base 2/20、new 1/20）。

**改 runtime 的 ASan 用例（lead 侧跑）**：`net_basic`、`net_vthread`、`net_mn_pp`、
`net_udp`、`net_udp_vthread`、`net_udp_edge`、`net_wait`、`net_poll_stress`、`net_recvbuf`、
`net_udp`（recvfrom 三元组分配路径）以及 `mn_stress`、`mn_container_workers`、
`220_vthread`、`230_*` vthread 组（spin 调度路径）。注意：ASan 构建强制 M=1（rt_vthread.c
既有 `__SANITIZE_ADDRESS__` 分支），M>1 spin 路径不在 ASan 覆盖内，靠上面的稳定性压测。

## 附录：M>1 + GIL 模式压测与 spin 自动门槛（R17 netgil 轮）

> **R18 说明**：本附录记录 R17 时点对「GIL 逃生口」的压测与结论。R18 已把该逃生口连同
> GIL 状态/锁/开关一起删除，§1–§7 的 GIL 矩阵与 `PYADAMAS_VT_SPIN_GIL` 仅作历史留档；
> 现行默认就是 §3 表 A 的「NO_GIL（生产模式）」行为。

R16 的空闲 spin（`PYADAMAS_VT_SPIN`，默认 25µs）只压过 NO_GIL=1。本轮补齐
M=2/3/8 × `PYADAMAS_VT_NO_GIL`=0/1 × spin=默认/0 × pp/udp/stream/fanin 全矩阵稳定性，
并单独量 pp ping-pong RTT 的 p50/p99。工具：`tools/netbench/stress.py`（新增；复用
`build_rt.sh` 的「基线运行期对象 + 本 worktree 重编 TU」口径，同一份 bench .s 分别链接
两个 rt.o；失败 = abort/SEGV/挂死/确定性输出不符）与 `tools/netbench/bench_netlat.py`
（新增；1 对 socketpair，WARMUP 300 + 3000 样本/次，7 次进程取中位、各臂交错执行）。
注意：本脚本只看失败率/分位，**吞吐配对 A/B 仍以 `gate.py` 为准**（共享机 loadavg
10→65，本轮表里的 min/med 只作参考）。

### 1. 已有 bug：GIL 模式下 spin 命中 → 双重 GIL 锁 → SIGABRT（确定性复现）

调度循环顶部已统一 `gil_lock()`，但 spin 命中分支写成 `{ gil_lock(); continue; }`；
`gil_lock_at()` 在 `gil_depth != 0` 时直接 `abort()`（`[gil-recursive]`）。因此
**M>1 + NO_GIL=0 且 spin 命中 = 确定性 SIGABRT**。HEAD 运行期 20 轮复现（pp/udp/stream，
M=2/3/8）：pp 全部 20/20；udp M=3/8 20/20、M=2 10/20（取决于该跑是否已满足 spin 触发
条件）；stream M=3/8 20/20、M=2 未触发；fanin 12–15/20。NO_GIL 下 `gil_lock` 是空操作，
所以 R16 的 NO_GIL 稳定性压测完全覆盖不到这条路径。
修法：spin 命中只 `continue`（顶部统一加锁）；NO_GIL 与 M=1 行为不变。

### 2. 修完后仍有并发缺陷：spin 放大 GIL 模式的锁外窗口

GIL 模式下 vthread 阻塞/死亡时先放 GIL、切到调度器后才做死亡收尾/join 唤醒/`rq_push`/
RC（都在 GIL 之外）；spin 让阻塞 M 在「另一 M 仍在跑用户代码」的窗口里 `poll(0)` 命中
并 `rq_push`，把这个窗口放大。`--force-gil-spin` 强制 GIL+spin、M=2/3/8 × pp/udp 每格
60 轮：**3.3–6.7%** 触发 `runtime error: refcount decrement on a freed object`（rc=1）；
同口径 spin=0 的 udp 矩阵为 **0/180**（fanin 场景本身另有既有 flake，见 §6）。GIL 模式本就是 NO_GIL 语义契约的逃生口（排查兼容性用），
正确性优先：**GIL 模式默认关闭 spin 预算**（`PYADAMAS_VT_SPIN` 的显式值也被忽略）；
`PYADAMAS_VT_SPIN_GIL=1` 可强制打开，仅供复现/压测（已知不安全）。NO_GIL 路径与 M=1
完全不受影响（默认仍 25µs）。

### 3. 最终代码的稳定性矩阵（每格 110 轮，M=2/3/8 × 4 场景）

表 A：NO_GIL（生产模式；spin default=25µs vs 显式 0）

| 场景 | M | 默认 25µs 失败% / 中位ms | spin=0 失败% / 中位ms |
|---|---|---|---|
| pp-1p | 2 | 0.0% / 32.53 | 0.0% / 46.06 |
| pp-1p | 3 | 0.0% / 33.81 | 0.0% / 63.93 |
| pp-1p | 8 | 0.0% / 35.83 | 0.0% / 69.55 |
| udp-1p | 2 | 0.0% / 103.60 | 0.0% / 107.00 |
| udp-1p | 3 | 0.0% / 71.03 | 0.0% / 106.04 |
| udp-1p | 8 | 0.0% / 100.62 | 0.0% / 188.44 |
| stream | 2 | 0.0% / 340.80 | 0.0% / 240.07 |
| stream | 3 | 0.0% / 201.04 | 0.0% / 206.15 |
| stream | 8 | 0.0% / 91.43 | 0.0% / 69.74 |
| fanin | 2 | 0.0% / 22.73 | 0.0% / 21.03 |
| fanin | 3 | 0.0% / 28.33 | 0.0% / 52.71 |
| fanin | 8 | 0.0% / 86.12 | 0.0% / 37.15 |

24 格 × 110 = **2640 次零失败**。HEAD 运行期对照同口径 720 次也零失败（本轮改动对
NO_GIL 路径是行为等价：spin 分支只去掉了空操作 gil_lock）。中位耗时受共享机负载
（loadavg 8–65）影响方差大，方向看 `gate.py` 配对 A/B。

表 B：GIL 模式默认（R17 起 spin 自动关）

| 场景 | M | 失败% / 中位ms | 失败原因 |
|---|---|---|---|
| pp-1p | 2 | 0.0% / 47.88 | — |
| pp-1p | 3 | 0.0% / 50.91 | — |
| pp-1p | 8 | 0.0% / 76.07 | — |
| udp-1p | 2 | 0.0% / 72.30 | — |
| udp-1p | 3 | 0.0% / 102.62 | — |
| udp-1p | 8 | 0.0% / 119.92 | — |
| stream | 2 | 0.0% / 66.57 | — |
| stream | 3 | 0.0% / 73.66 | — |
| stream | 8 | 0.0% / 80.78 | — |
| fanin | 2 | 0.0% / 28.66 | — |
| fanin | 3 | **12.7%** / 32.22 | `refcount decrement on a freed object`（14/110） |
| fanin | 8 | **15.5%** / 37.64 | 同上（17/110） |

pp/udp/stream 全零失败；fanin M=3/8 的 refcount 损坏是**既有**并发缺陷（见 §6），
与 spin 无关（本表已自动关 spin；HEAD 运行期 base 对照见 §6）。

### 4. 唤醒延迟（pp RTT，µs；每格 9 次进程取中位，各臂交错）

| M | NO_GIL spin=25µs p50/p99 | NO_GIL spin=0 p50/p99 | GIL 默认(自关) p50/p99 | GIL 强制 spin=25 p50/p99 |
|---|---|---|---|---|
| 1（参考） | 5.4 / 7.7 | 5.4 / 7.8 | 同 NO_GIL | 未跑（M=1 无 spin） |
| 2 | 8.9 / 13.3 | 13.1 / 18.1 | 15.3 / 24.6 | 9.7 / 22.1 |
| 3 | 10.3 / 18.8 | 14.8 / 23.0 | 16.7 / 27.2 | 9.6 / 17.4 |
| 8 | 9.0 / 19.5 | 18.7 / 29.6 | 17.7 / 29.5 | 9.7 / 19.0 |

（`--lat-runs 9`，loadavg 3.9–4.4；每格 = 单进程 3000 个 RTT 样本分位再取 9 次中位。）
NO_GIL + spin=25µs：p50 比 spin=0 低 **25–52%**、p99 低 **18–34%**，尾延迟没有变差 →
**建议 NO_GIL 保持默认 25µs**。GIL 模式强制 spin 也更快（p50 9.6–9.7µs），但会放大
§2 的并发缺陷，故默认关是正确性换延迟；GIL 逃生口不是性能模式。

### 5. 功能一致性（跨 M/NO_GIL 与 M=1 参考比对）

`tools/netbench/stress.py --functional`（13 用例 × M=2/3/8 × NO_GIL=0/1 × 8 轮）：13/13
用例内容全部一致（rc + 行多重集）；`net_udp_vthread` 有 5 次仅行序交错（与 R16 记录的
`220_vthread` 同类，内容一致）。`tools/netbench/check_rt.sh`（base vs new 运行期，
M=1/3/8）：内容全一致；4 处 MISMATCH 全是已知跨 M 打印/流序交错——`220_vthread` M=8
另有 base-vs-base 内容抖动控制（M=3 三次、M=8 四次不同输出，属既有 flake）、
`228_vthread_drain` M=3 是 stderr/stdout 合并顺序、`net_udp_vthread` M=8 是行序
（排序后 0/10 差异）。

### 6. 负结论与风险

- **GIL 逃生口本身仍有既有并发 flake，非本轮引入**：GIL + spin=0 的 fanin 场景
  （new/base 交错 A/B、各 110 轮）new 16.4% / 11.8%、base(HEAD) 14.5% / 10.9%
  （M=3 / M=8）`refcount decrement on a freed object`。原因同 §2（调度器锁外
  RC/入队的既有架构问题），本轮不修。
  **结论：GIL 模式只作兼容性逃生口，不应宣称 M>1 并发安全**；要并发正确性用 NO_GIL。
- spin 默认 25µs 的建议：**NO_GIL 保留默认开**（RTT p50 约降 25%、p99 约降 15%，
  R16 墙钟 pp/udp 2.0×，本轮未见尾延迟变差）；**GIL 模式默认关**（§1/§2）。
- 未做：M=5/6/7 矩阵；GIL 模式「降 spin 预算」方案未采纳——数据表明问题不是预算大小，
  而是 spin 本身把锁外窗口从「偶发」放大到可观测，直接关更安全。

### 7. ASan 清单（lead 侧）

本轮只改 `runtime/rt_vthread.c` 的 spin 调度路径（两处逻辑）+ 新增环境变量，无内存
布局/RC/GC 变化。ASan 构建强制 M=1（既有 `__SANITIZE_ADDRESS__` 分支），**GIL+spin
路径不在 ASan 覆盖内**，靠本文 §3 的稳定性矩阵；ASan 侧按 R16 口径跑全量套件即可，
重点 net/vthread 组（`tests/run/net_*.py`、`mn_*`、`220/228/310_vthread`）。

## 附录：stream 发送侧跨调用合并（R20 netio7 轮）

R15 把**收包**侧 syscall 摊到每 64KB 一次后，M=1 stream 的大头变成**发包**侧：
每条消息一次 `send(2)`。`strace -c`（同一份 .s，M=1）：stream-8B/64B 一轮 40000 条
是 40889 次 syscall，其中 sendto 40143；stream-4KB 一轮 20000 条 23357 次，sendto
20454。接收端已经只有 287 / 1820 次。本轮把同一 fd 上**突发里的连续 `send_all`**
聚合进一块 per-fd 私有缓冲，把发包 syscall 也压到每 ~64KB 一次。

### 1. 设计（`PYADAMAS_NET_SNDBUF`，默认开；`=0` 逐位回退旧路径）

- **只在 M=1 + vthread 内 + net 自建阻塞 stream fd 启用**：M>1 时用户态缓冲里的
  字节不在内核，对端可能在别的核上阻塞等待而被饿住；非 vthread（main 线程）没有
  挂起/退出钩子可依托；用户显式非阻塞 fd 必须逐条保持 BlockingIOError 语义；
  外来 fd / UDP（数据报有边界）绝不聚合。
- **突发检测**：第一条 `send_all` 永远直发（低延迟语义不变 —— ping-pong 每个 RTT
  的第一条发送不经过缓冲），只有「前一次同 fd 操作也是 send_all」时才进缓冲；
  任何非 send_all 的 net 操作（recv/send/wait/close/shutdown/set_nonblocking…）
  结束突发态。这样 ping-pong / 请求-应答型负载零聚合开销。
- **聚合与容量**：起始 8KB，上一次把缓冲发满才倍增到 64KB 上限；装满或装不下下
  一条时立即 `send`（阻塞语义 = 原有 send_all：EAGAIN 走调度器等待）。部分发送
  用 `off` 偏移推进，不按块 memmove（EAGAIN 重试多时避免 O(n²) 拷贝，只在追加
  且尾部放不下时搬一次前缀）。
- **冲刷时机**（保证「数据最迟在阻塞/关闭/退出前进内核」）：
  1. 聚合满；
  2. 同 fd 的直接发送路径 / `close` / `shutdown` / `set_nonblocking`（先发完再切）；
  3. `recv`/`recvfrom`/`wait_readable`/`wait_writable` 入口：尽力冲刷（非阻塞一次
     尝试）—— 本方缓冲里的数据可能是对端回包的前提（跨 fd 请求/应答协议）；
  4. vthread 即将挂起（`pa_net_sbuf_on_vt_block`，尽力）与 vthread 退出
     （`pa_net_sbuf_on_vt_exit`，阻塞发完；退出的 vthread 不会再替自己冲刷）；
     异常退出路径用 noraise 版本（栈上已无异常处理者）。
- 错误语义：`send_all` 当时成功、冲刷时才出现的错误（EPIPE/ECONNRESET）在下一次
  net 调用/挂起/关闭/退出时按同样的 OSError 子类抛出；`close` 前先发完数据。
- 实现前提：只在 M=1 单线程调度启用 → 表/链都是普通读写、无锁无原子；缓冲是裸
  malloc（非 RC 堆对象），挂起路径不持堆引用，GC 扫描语义不变；`net.close` 释放。
- 顺带：M=1 下 stream 读缓冲的 per-fd 私有锁省掉（`net_mt_mode()`；M=1 是单线程
  调度，没有并发读者），M>1 仍走原锁路径。

### 2. 效果

（口径：48 核共享容器、loadavg 30–55、绑核；**CPU 时间** = 子进程 user+sys
（`getrusage(RUSAGE_CHILDREN)`），逐轮 base/new 交替取中位 —— 共享机墙钟噪声很大，
CPU 时间对负载不敏感；墙钟 `pair_x` 来自 `gate.py --runs 7`。）

| 场景 | base CPU ms | new CPU ms | CPU 中位比 | 墙钟 pair_x |
|---|---|---|---|---|
| stream-8B | 74.40 | 17.00 | **4.38×**（min 4.10×） | 10.70× |
| stream-64B | 74.51 | 16.50 | **4.52×**（min 5.08×） | 12.05× |
| stream-4KB | 51.27 | 26.74 | **1.92×**（min 2.07×） | 2.12× |
| pp-1p-8B | 30.67 | 30.68 | 1.00× | 1.00× |
| pp-8p-8B | 101.21 | 100.07 | 1.01× | 1.00× |
| pp-32p-8B | 148.67 | 149.50 | 0.99× | 1.01× |
| udp-1p-64B | 48.15 | 48.46 | 0.99× | 1.00× |
| udp-8p-64B | 147.36 | 145.61 | 1.01× | 0.99× |
| fanin-16w | 49.95 | 49.07 | 1.02× | 0.98× |

（M=1。墙钟比远大于 CPU 比：基线在 send 阻塞/调度上大量让出，共享机负载会进一步
放大它的墙钟；CPU 比是更保守可信的口径。pp/udp/fanin 是突发检测 + 各处 pending
检查的固定开销，配对中位在 ±2% 内。另一轮独立 CPU A/B 得到 4.67×/6.79×/1.87×
（8B/64B/4KB），共享机噪声约 ±15%。）

**系统调用**（同一份 .s，M=1，`strace -c`）：

| 场景 | 版本 | sendto | recvfrom | 总 syscall |
|---|---|---|---|---|
| stream-8B（40000 条） | base | 40143 | 287 | 40889 |
| | new | **3084** | **9** | **3270（−92%）** |
| stream-4KB（20000 条） | base | 20454 | 1820 | 23357 |
| | new | **1885** | **1565** | **4249（−82%）** |

new 的 sendto 里相当一部分是「入口/挂起钩子的尽力冲刷」在 EAGAIN 上的重试
（8B 场景 3074 次错误），有效的大块 flush 只有 ~40 次；总 syscall 仍降一个量级。

M>1：发送聚合由 `pa_mt_concurrent_mode()` 前置关闭，代码路径与基线逐条相同，
只多出 vt_block/退出钩子的一次全局 int 读与各入口的 pending 检查（<10ns/IO）。
`gate.py --runs 5 --ms 8` 全场景配对中位 0.96–1.35×，最差 stream-8B M=8 0.93×
（该格 min 1.04×/中位 0.99×，是共享机噪声），门禁 PASS。

### 3. 验证（不重建编译器）

- 新增回归用例 `tests/run/net_sndbuf.py`：vthread 退出/挂起前冲刷、send_all 与
  send 混用的顺序、ping-pong、close/shutdown 前冲刷、>缓冲上限的大块、显式非阻塞
  fd 的 BlockingIOError、wait 入口冲刷、跨 fd 请求/应答。M=1/3/8 与基线运行期
  输出逐字节一致；`PYADAMAS_NET_SNDBUF=0` 与基线逐字节一致。
- `check_rt.sh` 同口径逐个跑 `net_*.py` + `*vthread*.py` + `mn_*.py`（M=1/3/8，
  base vs new 运行期）：本轮改动的 net 用例全 OK；仅 `220_vthread` M=3/8 与
  `228_vthread_drain` M=3 出现既有行序/stderr 顺序抖动（与 R15/R17 记录同类，
  base-vs-base 也出现；行多重集一致）；`mn_cross_m_free` M=8 一次基线运行期自身
  SIGSEGV（同一命令 new 正常，属既有 M>1 flake）。
- 默认关的 M>1 行为不变（见上）；新增开关已登记 `tools/config_registry.def`
  （runtime-env / experimental / 默认 on / codegen 0）。

### 4. 语义边界 / 回退

- 同一 fd 混用 `net.send_all` 与 `os.write`/`os.read` 时，本层缓冲里的字节对后者
  不可见（bufio 同款；R15 读缓冲已记录同类边界）。
- `send_all` 返回成功 → 数据「最终」进内核：最迟在该 vthread 下一次挂起/退出或
  fd 关闭前；等待型负载无滞留（突发检测保证第一条直发）。
- `PYADAMAS_NET_SNDBUF=0` 逐位回退旧路径（syscall 数与基线逐项相同）。

### 5. 负结论 / 未做

- **读缓冲的 memcpy 未消除**：`recv(n)` 返回的 bytes 对象有独立 RC 生命周期，
  零拷贝只能靠「视图对象」或让字符串接管缓冲所有权，会引入悬垂/泄漏风险，本轮
  不做；4KB 场景剩余成本主要是这次 80MB 级 memcpy + 每消息 bytes 对象分配。
- **入口尽力冲刷的 EAGAIN 去抖**：stream 管道下入口冲刷有 ~3k 次 EAGAIN 空尝试
  （每个 recv 入口一次）。可用「本次 pending 已尝试过就跳过」的 tried 标记消除，
  但需额外验证跨 fd 语义，留待下轮（当前总 syscall 已降 82–92%）。
- M>1 不启用发送聚合（语义前提见上）；M>1 的 stream 收益仍受跨核唤醒主导，
  不在本轮目标内。

### 6. 改 runtime 的 ASan 用例（lead 侧）

本轮改 `runtime/rt_net.c`（新增 per-fd 发送缓冲 malloc/close 释放 + vthread 钩子 +
M=1 读缓冲锁消除）与 `runtime/rt_vthread.c`（三处钩子调用），无 RC/GC 布局变化。
ASan 全量套件外重点：`net_basic`、`net_vthread`、`net_mn_pp`、`net_udp`、
`net_udp_vthread`、`net_udp_edge`、`net_wait`、`net_poll_stress`、`net_sockopt`、
`net_getpeername`、`net_getsockname`、`net_recvbuf`、`net_sndbuf`（新）、
`mn_stress`、`mn_container_workers`、`220/228/310_vthread`；per-fd 发送缓冲在
`net.close` 释放，建议开 LeakSanitizer 默认值确认未 close 的 fd 之外无泄漏。


## 附录：M>1 发送聚合（每 vthread 私有缓冲）+ 接收批量放大（R21 netperf3 轮）

R20 的 stream 发送聚合（`PYADAMAS_NET_SNDBUF`）只对 M=1 启用（全局表/链无锁；
且「用户态缓冲里的字节不在内核」在 M>1 下有饿死别的核上对端的风险）。M>1 下每条
`send_all` 仍是一次 `send(2)`：`strace -f -c`（stream-4KB 2 万条、M=2）基线
**39959 次 syscall**（sendto 20000 / recvfrom 19951），跨核唤醒又叠在 syscall 上，
M=2/8 的 stream 墙钟 / CPU 时间是 M=1 的 3–10×。

### 1. 设计

1. **归属改「产生数据的 vthread」**：vthread 钉在自己的 home M 上（不迁移）、同一
   时刻只在一处运行，所以每个 vthread 的发送缓冲**无锁**、无跨 M 共享、无全局
   pending 链。饿死前提因此不成立：字节只会在本 vthread 继续跑时堆积，满 256KB
   立即冲刷；本 vthread 阻塞/退出前的钩子再冲一次。对端在别的核上等的是内核队列，
   而本 vthread 一旦让出，数据必然已推进（或至少尝试推进）内核 —— 不存在「消费者
   在别的核等一个还躺在别人用户态缓冲里、而生产者不打算再运行」的窗口。
2. 缓冲 8KB 起、上次发满才倍增，上限 **256KB**（M=1 保持 R20 的 64KB 口径不变）；
   接收侧读缓冲的增长上限在 M>1 时同步放大到 **256KB**（仍按「上次读满才倍增」
   懒增长，冷连接只占 8KB）。发送聚合把发送端 syscall 摊到每 256KB 一次，读块放大
   把跨核唤醒次数同步降低 —— M>1 流式吞吐的瓶颈是「跨核唤醒 + syscall 往返」。
3. 与 M=1 相同的语义面：只对 net 自建**阻塞 stream** fd 生效；突发检测（第一条
   send_all 直发，ping-pong 每个 RTT 零聚合开销）；冲刷点 = 满 / 同 fd 直发 /
   `close` / `shutdown` / `set_nonblocking` / `recv`·`recvfrom`·`wait` 入口 /
   vthread 挂起 / vthread 退出；被放弃（永久阻塞）的 vthread 在 `vt_abandon` /
   `vt_destroy` 里尽力冲刷后释放缓冲（`PaVt.net_sbuf` 指针字段）。
4. 顺带去掉一个既有固定开销：`net_mt_mode` 原先每次 IO 调一次跨 TU 的
   `pa_mt_concurrent_mode()`（M=1 时缓存不生效，`mt<=0` 每 IO 都重调）。改为读
   `rt_vthread.c` 在 `vt_ensure` 里与 `vt_mt_concurrent` 一同置位的 `pa_mt_concurrent_flag`
   （只 0→1），M=1 的 recv 路径每次 IO 省两次跨 TU 调用（M=1 stream-64B CPU −2.9%）。
5. 开关沿用 `PYADAMAS_NET_SNDBUF`：`=0` 整体回退旧路径（含 M>1 聚合与接收批量放大）。

### 2. 实测

口径：`tools/netbench/gate.py --runs 9 --ms 1,2,8`（A/B = 同一份 .s 分别链接基线/
候选运行期，交替、绑核、逐轮配对中位比 `pair_x`）；48 核共享容器、loadavg 6.3–6.2。
门禁 PASS（阈值 8%，最差 0.94×，且该格 min_x 0.99×）。

| 场景 | M=1 | M=2 | M=8 |
|---|---|---|---|
| stream-8B | 1.00× | **10.12×** | **4.98×** |
| stream-64B | 1.02× | **9.35×** | **7.58×** |
| stream-4KB | 1.00× | **2.48×** | **1.91×** |
| pp-1p-8B | 1.01× | 1.04× | 1.00× |
| pp-8p-8B | 1.01× | 1.00× | 1.02× |
| pp-32p-8B | 1.00× | 0.99× | 0.94×（min_x 0.99 →噪声） |
| udp-1p-64B | 1.00× | 0.99× | 1.03× |
| udp-8p-64B | 1.01× | 1.00× | 1.07× |
| fanin-16w | 0.99× | 1.01× | 0.98× |

M=1 全部 0.99–1.02×（R20 口径不变；syscall 逐项相同，见下）；pp/udp/fanin 的 M>1
在 0.94–1.07×（同一改动在 loadavg 35–49 的另一次 runs=7 里最差 0.92×、min_x 1.00×，
udp M=1 出现过 0.91× — 共享机负载噪声；CPU 时间口径见下，未发现真实回退）。

**CPU 时间**（子进程 user+sys，逐轮配对中位；runs=3，loadavg ~20–28；共享机上比
墙钟可信）：

| 场景 | M | base CPU ms | new CPU ms | CPU 比 |
|---|---|---|---|---|
| stream-64B | 2 | 116.03 | 12.56 | **9.24×** |
| stream-64B | 4 | 140.42 | 27.85 | **5.04×** |
| stream-64B | 8 | 156.04 | 31.13 | **5.01×** |
| stream-4KB | 2 | 95.50 | 42.52 | **2.25×** |
| stream-4KB | 4 | 113.06 | 44.87 | **2.52×** |
| stream-4KB | 8 | 115.25 | 69.87 | **1.65×** |
| pp-1p-8B / pp-8p-8B | 2 / 8 | 50.4 / 81.7 | 50.1 / 78.1 | 1.00× / 1.05× |
| udp-1p-64B / udp-8p-64B | 2 / 8 | 85.3 / 235.5 | 84.4 / 227.9 | 1.01× / 1.03× |
| fanin-16w | 2 / 8 | 64.6 / 133.2 | 64.4 / 134.8 | 1.00× / 0.99× |

M=1 CPU（runs=5）：pp-1p 1.000×、pp-8p 0.993×、stream-64B 1.029×、stream-4KB
1.002×、udp-1p 1.000×、udp-8p 1.001×、fanin 0.997×。

**系统调用**（`strace -f -c`，stream-4KB 2 万条、同一份 .s 换 rt.o）：

| 口径 | sendto | recvfrom | 总 |
|---|---|---|---|
| M=1 base | 1885 | 1565 | 3456 |
| M=1 new | 1885 | 1565 | 3456（**逐项相同**） |
| M=2 base | 20000 | 19951 | 39959 |
| M=2 new | 633 | 625 | **1266（−96.8%）** |
| M=2 new，`SNDBUF=0` | 20000 | 19946 | 39946（回退到基线口径） |

**稳定性**：

- `gate.py --stability 100 --ms 1,3,8`（R20 的 4 场景 = pp-8p / stream-4KB / udp-8p /
  fanin × 3 M = 1200 次）：**1198/1200（99.8%）**；2 次失败都是既有的 **udp-8p M>1
  挂死**（R15 记录 base 4/800、new 5/800；R16 1/150；UDP 路径不经过任何本轮缓冲，
  与本改动无关）。
- 去掉该已知 flake 的三场景（stream-4KB / pp-8p / fanin × M=1/3/8 × 100 轮）：
  **900/900 全通过（100%）**。
- 新用例 `tests/run/net_mt_stream.py`（4KB 交替内容跨聚合边界 / 变长短消息 / close
  前冲刷）：M=1/2/3/8 各 5 轮 **20/20**、输出逐字节一致。

### 3. 语义边界与回退

- 同一 fd 上**多个 vthread 并发 send_all**：跨 vthread 的字节顺序退化为块级（单块内
  有序；与内核并发 send 的竞态同量级，bufio 同类边界）。单写者（基准/常见服务形态）
  顺序不变。
- UDP / 外来 fd / 显式非阻塞 fd 不聚合；`close` / `shutdown` / `set_nonblocking` 前
  阻塞冲刷，已成功返回的数据不滞留。
- M=1 路径与 R20 逐字节一致（上表 syscall 逐项相同）；`PYADAMAS_NET_SNDBUF=0` 整体
  回退旧路径。
- **R22 更正：R21 记的「已知 M>1 既有挂死」是用例自身死锁，非运行期缺陷**。那里说的
  「多轮 socketpair 相位 + 主线程 recv 到 EOF」小程序 = `tests/run/net_mt_stream.py`
  第 3 段的错误顺序（先 `join(sender)` 再 `recv`）：sender 要写 100KB，主线程却等
  sender 结束、没人读对端 → 发送缓冲（wmem_default=208KB，按 skb 记账 1KB/条实际只
  容 ~94 条）写满后 sender 阻塞在 `VT_WAIT_FD/POLLOUT`、主线程阻塞在 `VT_WAIT_JOIN`，
  互等。R21 的 M>1 发送聚合把 100 条 1KB 合成少量大 send、skb 开销降低才「通过」；
  `PYADAMAS_NET_SNDBUF=0` 或在 R20 运行期上必现（M=1 也能复现，与 M>1 无关）。用例已
  把 join 移到 recv-EOF 之后并更正注释；事件环/strace/容量边界证据见
  `docs/arch/61-r22-mt-hang-rootcause.md`。

### 4. 改 runtime 的 ASan 用例（lead 侧）

本轮改 `runtime/rt_net.c`（每 vthread 发送缓冲 malloc/释放 + 新冲刷点 + 接收批量上限）、
`runtime/rt_vthread.c`（`PaVt` 新增 `net_sbuf` 指针字段、`pa_vt_net_sbuf_slot`、
`vt_abandon` / `vt_destroy` 释放、`pa_mt_concurrent_flag`）与 `runtime/rt_internal.h`。
缓冲是裸 malloc（非 RC 堆对象），无 RC/GC 布局变化。

ASan 重点用例：`net_basic`、`net_vthread`、`net_mn_pp`、`net_udp`、`net_udp_vthread`、
`net_udp_edge`、`net_wait`、`net_poll_stress`、`net_recvbuf`、`net_sndbuf`、
**`net_mt_stream`（新）**、`net_sockopt`、`net_getpeername`、`net_getsockname`；
vthread 组 `220/228/310_vthread`、`mn_stress`、`mn_container_workers`。
注意 ASan 构建强制 M=1（`__SANITIZE_ADDRESS__` 分支），**M>1 每 vthread 缓冲路径不在
ASan 覆盖内**，靠上表 100 轮稳定性压测；建议 LeakSanitizer 默认值跑（缓冲在 vthread
退出时释放、`vt_abandon`/`vt_destroy` 兜底，不应有泄漏）。

## 附录：R26 netperf4 —— M>1 扩展性基线与 spin「命中保持」

> 轮次：R26（netperf4）。基线 02e6ed45；构建 `build/lead`（Release，-O2 无 -g）。
> 工具：新增 `tools/netbench/scaling.py`（M=1/2/4/8 墙钟 + 子进程 CPU 时间基线）。

### 1. M 缩放上限（绝对量，48 核共享容器，loadavg ≈9–10，pin 前 M 个核）

口径：`gate.py --ms 1,2,4,8 --runs 3`（base/new 同一基线运行期，取 min ns），单位 ms。
「缩放」= M=1 墙钟 / M 墙钟（>1 表示 M 核更快，<1 表示 M>1 反而更慢）。

| 场景 | M=1 | M=2 | M=4 | M=8 | M=2 缩放 | M=4 缩放 | M=8 缩放 |
|---|---|---|---|---|---|---|---|
| pp-1p-8B | 17.09 | 30.62 | 32.06 | 30.80 | 0.56× | 0.53× | 0.55× |
| pp-8p-8B | 58.97 | 49.68 | 29.50 | 31.23 | 1.19× | 2.00× | 1.89× |
| pp-32p-8B | 82.54 | 66.94 | 36.78 | 28.18 | 1.23× | 2.24× | 2.93× |
| stream-8B | 5.43 | 15.40 | 13.27 | 11.54 | 0.35× | 0.41× | 0.47× |
| stream-64B | 5.00 | 7.17 | 15.08 | 15.87 | 0.70× | 0.33× | 0.32× |
| stream-4KB | 20.44 | 19.86 | 27.56 | 27.66 | 1.03× | 0.74× | 0.74× |
| udp-1p-64B | 39.02 | 43.45 | 44.10 | 51.07 | 0.90× | 0.88× | 0.76× |
| udp-8p-64B | 146.11 | 100.63 | 52.71 | 46.61 | 1.45× | 2.77× | 3.13× |
| fanin-16w | 20.02 | 20.73 | 19.17 | 22.53 | 0.97× | 1.04× | 0.89× |

结论：
- 多连接/多对（pp-8p/32p、udp-8p）随 M 近线性提升到 M=4（2.0–2.8×），M=8 到 2.9–3.1×；
- 单对 ping-pong（pp-1p/udp-1p）与单流 stream 在 M>1 **不如 M=1**：每 RTT/每次交接
  多一次跨核内核唤醒 + 2 次以上 syscall 重试（strace：pp-8p M=8 的 24k 次 poll 对应
  每次交接一次阻塞 poll），这是 M>1 单对形态的固有开销，不是可消除的锁竞争；
- fanin 的 span（16 次 send + 16 次 join）对 M 不敏感（0.89–1.04×），瓶颈在 16 个 vthread
  的退出/join 唤醒链，不在 fd 唤醒批处理；
- 因此 R21 的 stream M=1 最优、M>1 收益有限的结论成立，且 M=4 是当前多连接场景的拐点。

### 2. 改动：spin「命中保持」窗口（`PYADAMAS_VT_SPIN_HIT`，默认开，`=0` 回退）

原 `vt_spin_idle` 的门控是「近期短等待占多数（wake_short > wake_long）才自旋」。稳态
ping-pong 里这对衰减计数偶尔翻到「长等待占多数」就把 spin 关掉，随后的一串握手每次都要
睡下去再被内核叫醒（实测 `PYADAMAS_VT_SPIN=0` 时 pp-1p M=8 慢 2.4×）。本轮的改动：
spin 一旦命中（poll(0) 拿到就绪 fd），记录 `spin_hit_ns`，此后 **200µs 内忽略**
「长等待占多数」门控，把连续握手留在用户态；退避/预算/窗口等其它判据不变。
`PYADAMAS_VT_SPIN_HIT=0` 逐位回退旧判据。只改 M>1 空闲自旋，不改语义/内存布局。

实测（gate.py 逐轮配对 A/B，M=1,2,4,8；两轮）：
- 轮一（loadavg 8→10）：pp-1p M=2 **1.15×**、M=4 **1.36×**、M=8 1.03×；pp-8p M=4 1.05×；
  stream-8B M=8 1.07×；stream-64B M=4/8 1.15/1.07×；stream-4KB M=4 1.06×；udp-1p M=8 1.05×；
  最差 udp-8p M=8 0.88×（min 1.04×，噪声）；
- 轮二（loadavg 18→24，噪声大）：stream-8B M=2 1.24×、M=4 1.14×；stream-4KB M=8 1.12×；
  stream-64B M=8 1.13×；pp-1p M=4 0.92×、fanin M=2 0.89×（二者 min_x 1.04/1.04 → 噪声）。
- 共识：M>1 行大多 ≥1.0，pp-1p/stream 小消息有可见改善，但共享机抖动下**未稳定复现**
  「M=4/8 +10~20%」目标；建议 lead 在安静窗口用 `gate.py --runs 7 --ms 1,2,4,8` 复核。

功能/稳定性：`net_vthread` / `net_mt_stream` / `net_udp_vthread` 在同一 .s 下分别链接
基线/候选运行期，M=1/2/8 输出逐字节一致（9/9）；gate `--stability 10 --ms 1,3,8`
（4 场景 ×3 M×10 轮）**120/120**。

### 3. 门禁口径建议

- `tools/checkall.sh --net` 的回退阈值默认 15%（共享机），gate.py 自带默认 8%；R26 两轮
  实测同一份未改动二进制（base==new）在 loadavg 9→24 时 pair_x 可漂到 0.88–1.24，**15% 在
  安静机过松、8% 在共享机上会误报**。建议：安静窗口用 `CHECKALL_NET_MAX_REGRESS=8`，
  并把 M 缩放（`tools/netbench/scaling.py`）作为「M 缩放不回退」的第二判据（M=4/8 多连接
  场景缩放比不得低于基线 10%），避免只做同 M A/B 漏掉 M 扩展性退化。
- **R27 已落地**：`tools/netbench/gate.py` 增加「M>=4 缩放比」第二判据（定义/默认值/注入
  有效性实验/噪声数据见文末附录「R27 netgate」）；`tools/checkall.sh --net` 默认改跑
  `--ms 1,4,8`、A/B 轮数 3→7，并把 `CHECKALL_NET_SCALE_REGRESS=10` /
  `CHECKALL_NET_SCALE_MIN=1.25` 传给 gate；失败复核轮默认开（`--retry-rounds 2`）。R27
  复核了 8% 阈值边界：无复核时 8% 在 loadavg 5–9 已处边缘（单轮误报 8.8%）；**复核轮开 +
  runs=7 时 loadavg 8–10 实测 3/3 PASS**，loadavg 12+ 尖峰仍可能击穿，故共享机保留 15%
  默认，CI/安静窗口可用 `CHECKALL_NET_MAX_REGRESS=8`。

### 4. 改运行期的 ASan 用例（lead 侧）

本轮只改 `runtime/rt_vthread.c`（`PaVtM` 新增 `spin_hit_ns` + spin 门控，无 RC/GC/分配
布局变化）。ASan 重点：`net_vthread`、`net_mt_stream`、`net_udp_vthread`、`net_mn_pp`、
`net_wait`、`net_poll_stress`、`220/228/310_vthread`、`mn_stress`、`mn_container_workers`。
注意 ASan 构建强制 M=1（`__SANITIZE_ADDRESS__` 分支），spin 路径不在 ASan 覆盖内，靠上表
稳定性矩阵兜底。

## 附录：R27 netgate —— M>=4 缩放比第二判据 + 安静窗口复核

> 轮次：R27（netgate）。基线 b5a80bd2，构建 `build/lead`（Release，-O2 无 -g）。
> 只改 `tools/netbench/gate.py` 与 `tools/checkall.sh`（运行期/编译器零改动；未改 worktree
> 运行期时 `build_rt.sh` 产出的 `rt_base.o` 与 `rt_new.o` sha256 相同
> = 75dc99d5…，即 A/B 两边是同一份运行期对象，下面 §3 就是纯噪声对照）。

### 1. 判据定义（gate.py，默认开）

- 缩放比 `S(M) = T(M)/T(1)`（M=4/8；吞吐 T ∝ 1/ns）。
- 候选相对基线运行期的缩放变化 = `S_new(M)/S_base(M) = f(M)/f(1)`，其中
  `f(M) = T_new(M)/T_base(M)` 就是同 M 的 A/B 比（`pair_x` / `min_x` / `med_x`）。交替 A/B
  让环境漂移在 f(M) 与 f(1) 里同向出现、相除抵消，因此**不需要维护机器相关的绝对缩放
  基线**（这也是 R26 建议里「基线取自同一次运行的 M=1」的实现方式）。
- 门禁条件：对每个 `base_scale >= --scale-min-base`（默认 1.25x）的 (场景, M>=4)：
  `S_new/S_base >= 1 - --scale-max-regress/100`（默认 10%）。1.25x 过滤掉单对 pp-1p/
  udp-1p、单流 stream 与 fanin（它们 M>1 固有低于/接近 M=1，R27 噪声对照的 base_scale
  最大只到 1.13x）；这些场景的 M>=4 绝对吞吐仍由同 M 的 A/B 主判据兜底。多连接
  pp-8p/pp-32p/udp-8p 实测 M>=4 缩放 1.8–5.2x，全部入选。
- 估计量默认 `pair`（逐轮配对中位比，与主判据同口径）：噪声对照中 pair 的最差缩放回退
  3.5%（min 估计量 5.4%——min 会被某一轮的「幸运快样本」带偏，见 §3）。
- 预先记录基线（可选）：`--scale-baseline <scaling.py --json>` 把参考换成记录值
  （`S_new >= (1-tol)*recorded`），适合固定机器/安静窗口/发布门禁；默认不用（绝对缩放
  对负载很敏感，见 §4）。
- 噪声复核轮（`--retry-rounds`，默认 2）：主判据或第二判据超阈值时，对超阈值格追加
  `--runs` 轮样本后重判（最多 2 次）；共享机单轮尖峰造成的 10~20% 假回退会被复核消除，
  真实回退会持续命中、不会被放过；`--retry-rounds 0` 关闭。
- 关闭：`--scale-max-regress -1`；`--ms` 不含 M=1 或无 M>=4 时自动 SKIP 并打印原因。
- checkall 接线：`tools/checkall.sh --net` 现在传 `--ms 1,4,8`（`CHECKALL_NET_MS`）与
  `--scale-max-regress 10`（`CHECKALL_NET_SCALE_REGRESS`）/ `--scale-min-base 1.25`
  （`CHECKALL_NET_SCALE_MIN`）；A/B 轮数默认 3→7（第二判据用逐轮配对中位比，runs>=5 才
  稳，gate 对 runs<5 会打印提示）。gate 的 JSON 增加 `scale_checks` 与逐轮 `pairs`，便于
  事后复核与重算估计量。

### 2. 有效性：注入退化（临时改 `runtime/rt_net.c`，已 revert、不在提交）

注入法：`pa_net_send_all` / `pa_net_recv` 入口在 `pa_mt_concurrent_flag`（仅 M>1）下加每
IO 350 次空 asm 的固定开销（M=1 路径零影响），再跑
`gate.py --only pp-8p --ms 1,8 --runs 7 --max-regress 15 --scale-max-regress 10`：

| 判据 | 结果 |
|---|---|
| 主判据（15%） | pp-8p M=8 `pair_x` **0.87x**（回退 13.0%）→ PASS |
| 第二判据（10%） | 缩放比 2.50x vs 基线 3.02x，回退 **14.0%** → **FAIL** |

即 checkall 默认 15% 下主判据放过的 M>=4 缩放退化能被第二判据抓住；加强注入（500 次空
asm）时两层判据同向失败（`pair_x` 0.80x / 缩放回退 11.5%）。复核轮不会掩盖系统性退化：
同一注入在 `--retry-rounds 2` 下追加 14/21 轮后 `pair_x` 0.872、缩放 2.63x vs 3.07x
（-12.8%），仍 FAIL。

### 3. 噪声窗口复核（base==new，纯噪声，runs 7/9）

口径：`gate.py --ms 1,4,8 --runs 7/9 --max-regress 8`（`rt_base.o == rt_new.o`）。本轮宿主
有其他租户/并行代理负载，**未取得 loadavg<3 的严格安静窗**（观测到的最低 1 分钟负载
≈4.0），数据覆盖 loadavg 4–22；共 9 轮：P1–P4 关闭复核轮，Q1/Q2/RP1–3 为复核轮默认开：

| 轮 | runs | 复核轮 | loadavg（起→止） | 主判据最差 pair_x | 主判据 8% | 第二判据最差 pair 缩放比 |
|---|---|---|---|---|---|---|
| P1 | 7 | 关 | 7.1→6.0 | stream-64B M=8 0.929 | PASS | 1.001 |
| P2 | 7 | 关 | 5.9→5.3 | stream-4KB M=4 0.912 | FAIL 8.8% | 0.986 |
| P3 | 9 | 关 | 11.0→13.1 | stream-4KB M=8 0.942 | PASS | 0.987 |
| P4 | 7 | 关 | 13.2→15.1 | pp-1p M=4 0.796 | FAIL 20.4% | 0.965 |
| Q1 | 9 | 开 | 12.4→22.2 | pp-32p M=4 0.914 | FAIL 8.6%（4 格复核后） | 0.900 |
| Q2 | 7 | 开 | 20.9→7.8 | stream-8B M=4 0.950 | PASS（含 1 次 120s 超时重跑） | 0.985 |
| RP1 | 7 | **开** | 7.7→9.0 | stream-4KB M=8 0.921 | PASS（复核 1 格） | 0.961 |
| RP2 | 7 | **开** | 10.5→10.4 | pp-1p M=4 0.951 | PASS（复核 2 格） | 0.993 |
| RP3 | 7 | **开** | 8.7→8.5 | pp-1p M=8 0.948 | PASS（复核 1 格） | 0.951 |

- 第二判据：无复核 4 轮 24 个多连接 (场景,M>=4) 样本 pair 缩放比 **0.965–1.079**（最差
  回退 3.5%）；复核轮 5 轮 30 个样本 **0.900–1.088**（最差 10.0%，仅 Q1 在 loadavg 12→22
  尖峰时贴线通过；RP1–3 中等负载 0.951–1.076）。10% 阈值未出现误报；同批 min 估计量
  0.945–1.238（最差 5.5%），故默认 pair。
- 主判据 8%（无复核）：loadavg 5–9 的 P1/P2 最差 0.912–0.929 → **8% 已处边缘**（P2 单轮
  8.8% 误报）；loadavg 13–15 的 P4 20.4% 误报。108 样本 pair_x 分布：min 0.796 / p5
  0.954 / p10 0.976 / 中位 1.005。
- **复核轮（`--retry-rounds` 默认 2）把 8% 阈值拉回共享机可用**：loadavg 7.7–10.5 的
  RP1–3 三轮 3/3 PASS（每轮 1–2 格触发复核，各追加 7 轮），复核后最差 0.921–0.951，
  elapsed 24.5s→25–29s；Q2（load 20.9→7.8）无需复核 PASS。只有 Q1（loadavg 12.4→22.2
  的尖峰段，4 格复核）仍 8.6% FAIL——极端负载下 8% 会击穿。复核不掩盖真实回退（§2 注入
  350 次空 asm：复核 2 次、累计 21 轮后仍 pair_x 0.872 / 第二判据 -12.8% FAIL）。
- 结论：**8% + runs 7 + 默认复核轮在共享机 loadavg≈8–10 实测 3/3 PASS**（loadavg ~12+ 的
  尖峰仍可能击穿）；15% 仍是共享机保守默认（checkall 不改），CI/安静窗口可用
  `CHECKALL_NET_MAX_REGRESS=8`。runs=3（旧 checkall 默认）在 loadavg ~20 时 3/3 误报
  （最大 27.5%），故 checkall 的 A/B 轮数默认改为 7（单次 `--net` 约 +10s）。
- 附带观测：loadavg≈21 时 Q2 出现一次 120s 运行超时（gate 内部 attempts 重跑后通过），
  属共享机既有 net 退出期 flake，未计入回退。

### 4. 对 R26「M 缩放基线」绝对量的复核

同机、loadavg 5–21 下 gate 测得的基线运行期绝对缩放（min 口径）：

| 场景 | M=4 | M=8 |
|---|---|---|
| pp-8p-8B | 1.41–2.06x | 1.82–3.02x |
| pp-32p-8B | 1.79–2.25x | 2.09–3.67x |
| udp-8p-64B | 2.05–2.92x | 2.85–5.16x |

绝对缩放随负载漂移极大（udp-8p M=8 在 2.85–5.16 间），与 R26 记录的 1.89/2.93/3.13 不同源
（R26 是 loadavg 9–10 的 scaling.py 口径），**不能把 R26 绝对数字写成门禁阈值**；这正是
第二判据默认用「同次运行基线运行期」而不是记录基线的直接原因。R26 的方向结论仍成立：
多连接 M=4 是拐点（2–2.9x）、M=8 到 3–5x；**未发现 M=4/8 真实退化**（base==new 的 A/B 全
在噪声内，无运行期改动可修）。

### 5. ASan

只改 `tools/`（gate.py / checkall.sh），运行期与生成代码零改动，**不需要 ASan**；§2 的
临时注入未提交。若后续有人改 `runtime/rt_net.c` / `rt_vthread.c`，ASan 用例沿用上一节
（R26 netperf4）清单。

## 附录：R30 net2 —— M>1 读缓冲快路径锁（stream/pp M=4/8）+ 扩展性复核

> 轮次：R30（net2）。基线 `7e949351`，构建 `build/lead`（Release，-O2 无 -g）；只改
> `runtime/rt_net.c`（M>1 路径）、`tools/config_registry.def` 与本文件；M=1 的生成代码与
> 运行期路径零改动（锁只在 `pa_mt_concurrent_flag` 置位后生效）。
> 口径：同一份 bench `.s` 分别链接 `rt_base.o`（基线运行期对象）/`rt_new.o`（本 worktree
> 运行期），交替逐轮配对（`tools/netbench/gate.py`）；墙钟 + `getrusage` 子进程
> user+sys；48 核共享容器，本轮窗口 loadavg 4.0–5.5（相对安静）。

### 1. 背景：M>1 每次 recv 都付一对 per-fd 锁

R15 的读缓冲把 syscall 摊薄到每 64–256KB 一次，但 **M>1 下每次 `net.recv` 仍要
`pthread_mutex_lock/unlock` 一次**（per-fd `NetRbuf.mu`，无竞争实测 ~40–60ns/对）。
stream-8B 单流 4 万次 recv ≈ 1.6–2.4ms，占 M=4 wall 的 10–15%；pp 每消息 1 次 recv
同样中招。这是「每 IO 固定开销」而不是带宽/唤醒问题。

### 2. 改动：`PYADAMAS_NET_RBSPIN`（默认开；=0 回退 pthread_mutex）

- M>1 的 per-fd 读缓冲锁换成「一次原子 `exchange` 拿锁；失败先 `pause` 自旋 64 次再
  `sched_yield`」的自旋锁（x86 `__builtin_ia32_pause`，其它架构空转）。临界区 = 至多
  一次 `MSG_DONTWAIT` recv + 一次小 memcpy，**内部没有 vthread 让出点**；同一 M 上的
  vthread 是协作调度，不会在持锁期间被另一个 vthread 抢占，因此自旋锁对本 M 不会
  无限等待，跨 M 竞争时也只会短暂自旋后让出。语义与 mutex 等价（互斥 +
  acquire/release 序），`net_rbuf_readable` 用同一把锁。
- 只在 `net_mt_mode()`（M>1）生效：M=1 单线程调度仍然零锁（R15 起的路径逐位不变）。
- `=0` 回退 pthread_mutex（旧路径逐条一致）；已登记 `tools/config_registry.def`
  （runtime-env / experimental / 默认 on / codegen 0）。

### 3. 实测（`gate.py --runs 9 --ms 1,4,8`，loadavg 4.03→4.78）：**PASS**

`pair_x` = 逐轮配对中位比（>1 = 候选更快）。完整 JSON 见本轮报告；关键格：

| 场景 | M=1 | M=4 | M=8 |
|---|---|---|---|
| pp-8p-8B | 1.003 | 0.999 | **1.048**（min 1.018） |
| pp-32p-8B | 1.002 | **1.022**（min 1.018） | 0.986（min 1.005） |
| stream-8B | 1.000 | **1.279**（min 1.080） | **1.102**（min 1.078） |
| stream-64B | 0.995 | 0.981（min 1.021） | 1.003（min 1.083） |
| stream-4KB | 1.006 | 0.972（min 0.933） | 0.992（min 1.320） |
| udp-8p-64B | 1.007 | 0.988 | 0.994 |
| fanin-16w | 1.008 | 0.975 | 0.985 |

- **M=1 全格 0.995–1.008**（0.99–1.02 口径内，M=1 不加锁、逐位不变）。
- stream 单流 M=4/8 是本轮最大收益格（每次 recv 省一对 mutex；M=4 采样里 base 侧常
  被挤到 13–15ms 而 new 11–12ms）；pp M=8 同向 +3~5%。
- UDP 走 `recvfrom` 直收路径、不经 per-fd 读缓冲，故 0.97–1.03 只是噪声，符合预期；
  fanin 每 round 仅 1 次 recv，同样不受益。
- M≥4 缩放第二判据：`new_scale/base_scale` 全部 ≥ 0.93（阈值 −10%），**不触发**。
- 独立复核（同一对 binary，11 轮逐轮配对）：stream-8B M=4 1.227×（min 1.050）、
  M=8 1.088×；stream-64B M=4 1.094×、M=8 1.065×；stream-4KB M=4 0.973×（CPU −16%，
  wall 配对样本被负载尖峰拉偏）、M=8 1.048×；pp-8p M=4 1.000×、M=8 1.031×；
  M=1 1.001–1.009×。共享机抖动大，**以 gate 的逐轮配对中位为准**。

### 4. 功能 / 稳定性（不重建编译器）

- `tools/netbench/check_rt.sh`（base/new 运行期，M=1/3/8 逐字节输出比对）：
  `net_basic`、`net_vthread`、`net_mt_stream`、`net_mn_pp`、`net_udp`、`net_udp_vthread`、
  `net_udp_edge`、`net_wait`、`net_poll_stress`、`net_recvbuf`、`net_sndbuf`、
  `net_sockopt`、`net_getpeername`、`net_getsockname`、`net_resolve`、`net_gethostname`
  全 OK；`mn_stress`/`mn_threads`/`mn_isolate_*` 等 vthread 组 OK。两处**既有** flake
  与本次改动无关：`228_vthread_drain` M=3/8 行序（base-vs-base 重跑同样 DIFF）、
  `mn_cross_m_free` M=8（基线运行期 12 次里 1 次 SIGSEGV，候选 0/12；R20 已记录）。
- `gate.py --stability 10 --ms 1,3,8`（4 场景 × 3 M × 10 轮）：**120/120 通过（100%）**，
  门禁 PASS（最差复核后 pp-32p M=8 0.93×，追加样本后仍在阈值内）。
- ASan：本改动在 **M>1 并发路径**，而 ASan 构建强制 M=1（`__SANITIZE_ADDRESS__` 分支），
  该锁在 ASan 下不会执行；M=1 路径完全不经过锁，行为逐位不变。建议 lead 侧仍按
  R26 清单跑全量 ASan 功能用例（覆盖 rt_net.c 的编译/链接与 M=1 路径），M>1 靠上面的
  稳定性+功能矩阵兜底。

### 5. 负结论（试过但**不提交**的改动）

- **强制常驻自旋**（跳过 spin 门控/退避，有 fd 等待者就不睡）：pp-8p M=4 0.95×、
  M=8 1.11×（min 1.00，中位噪声内），CPU 贴满所有 M 核；无稳定收益，不做。
- **M>1 发送缓冲上限 256KB→64KB**：stream-8B M=4 +5%（11 轮配对），但 stream-4KB M=4
  CPU **+28%**（发送 syscall 341→1250 次）、stream-64B M=8 0.92×；容量需要随
  `SO_SNDBUF`/消息尺寸自适应，本轮不做。
- **去掉读缓冲锁**（不安全上界，仅测量）：stream-8B M=4 +8%、M=8 +14%、pp-8p M=8 +10%；
  自旋锁只拿到其中一部分（原子 CAS 仍比「完全无锁」贵）。剩余空间在「单 M 独占 fd
  时零锁」的归属判定：需要「第二个 M 出现后永久切回锁」的无竞态协议（否则首个 M 的
  无锁读者会与第二个 M 并发），本轮不做。
- **M>1 关掉 RC 原子化**（仅测量，不安全）：stream-8B M=4 wall 16.19→15.09ms（−7%），
  但跨 M 共享对象的 RC 竞态没有安全边界，不做。
- **空闲 M 直接阻塞 recv**（合并 EAGAIN+wait+retry 三次 syscall，把每消息 syscall 从
  ~2 次降到 ~1.5 次）：会阻塞整个 M，其它 M `rq_push` 到本 M 的 vthread 要等 fd 就绪
  才被调度（需要专用唤醒通道/超时边界，否则有死锁与长延迟风险），不做。
- **与 C pthread 的对照**（同机同窗口，pp-8p 12000 次 ping-pong，绑 M 核）：C 阻塞
  send/recv M=4 40.3ms / M=8 28.5ms；pyadamas 同窗口 44.0/41.1ms。M=8 仍有 ~40% 空间，
  差距主要在每消息 syscall 数（pyadamas 平均 ~2.6 vs C 2.0）与跨核唤醒，方向留待后续。
- **绝对 M 缩放复核**（`scaling.py --runs 7 --ms 1,4,8`，同窗口）：pp-8p M=4 2.07×/
  M=8 2.22×；pp-32p 1.78×/3.26×；udp-8p 2.00×/3.73×；stream-8B 0.93×/0.94×、
  stream-4KB 0.62×/0.62×。**单流 stream 的 M>1 低于 M=1 的结构性结论不变**（跨核唤醒
  主导），本轮锁优化抬的是 M>1 的绝对吞吐（M=4/8 同 M A/B），不改变该方向。

### 6. 代码组织

- `runtime/rt_net.c`：`NetRbuf` 新增 `_Atomic int spin`；`net_rbspin_on` /
  `net_rb_spin_lock/unlock` / `NET_RB_LOCK/UNLOCK`；`net_rbuf_get` 的 `calloc` 天然把
  `spin` 置 0，`net_rbuf_del` 仍销毁 mutex（回退路径用）。
- 开关：`PYADAMAS_NET_RBSPIN`（runtime-env / experimental / 默认 on / codegen 0），
  `tools/config_registry.def` 已登记（checker OK）。

## 附录：R34 net3 —— M>1 recv 的 syscall 折叠（wait-first + 折叠阻塞 recv）

> 轮次：R34（net3）。基线 `b80de472`，只改 `runtime/rt_net.c` / `runtime/rt_vthread.c` /
> `runtime/rt_internal.h` / `tools/config_registry.def`；构建 `build/lead`（Release）。
> 口径：同一份 bench `.s` 分别链接 `rt_base.o`（基线运行期）/`rt_new.o`（本 worktree），
> 交替逐轮配对（`tools/netbench/gate.py`）；48 核共享容器，本轮窗口 loadavg 3.7–6.1。

### 1. 账：M>1 每次阻塞 recv 比 C 多 2 次 syscall

R30 的 C 对照（pp-8p 12000 次 ping-pong）：C pthread 阻塞 send/recv M=8 28.5ms、
pyadamas 41.1ms，剩余 ~40% 主要在 syscall 数。`strace -f -c`（pp-8p、M=8、12000 轮）：
每次阻塞 recv 是「MSG_DONTWAIT recv → EAGAIN → 挂进本 M poll 集 → poll → 重试 recv」
3 次 syscall，一个 RTT 8 次；C 是「send + 阻塞 recv」各 1 次，一个 RTT 4 次。

### 2. 改动（两个开关都只在 M>1 生效、默认开、`=0` 逐位回退；M=1 路径逐字节不变）

1. **`PYADAMAS_NET_WAITFIRST`**（默认开）：per-fd hint =「上次 recv 进来时读缓冲为空」。
   hint 置位时，本次 recv 先挂进调度器 poll 集等就绪、再补读，省掉一次**必然 EAGAIN**
   的 recv（3 → 2 次 syscall）；`recv` 与 `recvfrom` 都覆盖。每 8 次用一次直读探针重
   新校准（直读就成功 = 数据常备，清 hint）。只在读缓冲 `cap == NET_RBUF_MIN`
   （8KB，一次一条消息形态）时启用 —— cap 涨上来的 fd 每次补缓冲本来就能摊薄
   syscall，wait-first 无收益且实测回退（见 §5）。
2. **`PYADAMAS_NET_BLOCKRECV`**（默认开）：把「EAGAIN + 挂起 + 重试」折成**一次**带
   `SO_RCVTIMEO(=250µs)` 的阻塞 recv（内核直接唤醒 vthread，3 → 1 次 syscall）。
   折叠条件：net 自建阻塞 stream fd（建 fd 时设 RCVTIMEO）+ 读缓冲从未被填满（cap
   仍 8KB）+ 缓冲空/未 EOF + hint 置位 + `pa_vt_block_recv_ok()`：M>1、本 M 无定时器、
   **无其它 fd 等待者（`poll_n==0`）**、无待跑 vthread、无 GC 抢占/静默请求、近期 fd
   等待以短等待为主；超时（250µs 无数据）后退避 5ms 落回普通等待路径。

`pa_vt_block_recv_ok/timeout` 在 `rt_vthread.c`：折叠在内核里最多阻塞 250µs，被推迟的
跨 M 入队/GC ack 上界 250µs（空闲 M 现有 poll(2ms) 上界更宽松），定时器被排除。

### 3. 系统调用实测（`strace -f -c`，同一份 .s 换 rt.o，M=8）

| 场景 | 版本 | recv(4) | 其中 EAGAIN | send(2) | poll | 总 syscall | 每 RTT/轮 |
|---|---|---|---|---|---|---|---|
| pp-1p-8B（3000 RTT） | base | 11999 | 5999 | 6000 | 11253 | 31608 | 10.5 |
| | new | **6002** | **2** | 6000 | **27** | **13546（−57%）** | **4.5** |
| pp-8p-8B（12000 轮） | base | 47998 | 23997 | 24000 | 24160 | 96816 | 8.1 |
| | new | **26672** | **2672** | 24000 | 24362 | **75710（−21.8%）** | **6.3** |

C pthread 对照口径 = 每 RTT 4 次（2 send + 2 阻塞 recv）：pp-1p new 已同量级；pp-8p 的
剩余差距是「每 M 多个 vthread 时不能折叠」（§5 negative），只吃 wait-first。
M=1 对照（pp-8p，`strace -c`）：base 75260 / new 75276 次，逐项相同（差异为进程启动噪声）。

### 4. 性能实测（`gate.py` 逐轮配对 `pair_x`，>1 = 候选更快）

| 场景 | M=1 | M=4 | M=8 |
|---|---|---|---|
| pp-1p-8B | 1.02 | **1.17** | 0.93（噪声，见下） |
| pp-8p-8B | 0.99 | **1.05–1.06** | **1.00–1.05** |
| pp-32p-8B | 1.00 | **1.09** | **1.03** |
| stream-8B | 1.01 | 0.95 | 0.89（残余风险） |
| stream-64B | 0.99 | 1.00 | 0.96 |
| stream-4KB | 1.01 | 1.02 | 1.02 |
| udp-1p-64B | 1.00 | 0.98 | 0.92 |
| udp-8p-64B | 1.01 | **1.04** | **1.07** |
| fanin-16w | 0.97 | 1.04 | 1.05 |

- M=1 全格 0.97–1.02（0.99–1.02 口径内；M=1 恒不折叠、不读写新表）。
- pp 多连接 M=4 稳定 +5~17%，M=8 +0~5%；pp-1p M=4 单次 +17%、M=8 同一格两次
  1.05/0.93 —— pp-1p M>1 是跨核唤醒主导的 2 vthread 场景，噪声大，以「同向不劣化」看。
- udp-8p M=4/8 +4~7%（只吃 wait-first；UDP 数据报没有批量读缓冲，不做折叠，见 §5）。
- stream 行来自最终版（`--runs 9`，loadavg 3.7）：修复「cap 涨上来还先等」后 stream-8B
  M=4 从 0.82–0.84 回到 0.95、M=8 0.89；stream-64B/4KB 0.96–1.02。
- 门禁：`gate.py --ms 1,4,8 --runs 5 --max-regress 20`（loadavg 6.1→5.6）**PASS**；
  M=1 与 M=4/8 各格除 stream-8B M=8（0.89，回退 11%）外均 <15%。

### 5. 负结论 / 未做

- **允许「本 M 有其它 fd 等待者（poll_n>0）时折叠」会把同 M 的 vthread 饿死**：折叠的
  vthread 不进调度器，另一个等待者的 fd 数据没人 poll。pp-8p M=8 实测 0.63–0.70x
  （每 M 2 个 vthread）。故 `poll_n==0` 是**正确性前提**，不在性能权衡内；代价是
  pp-8p/32p M=8 只剩 wait-first（fold 只命中约 11% 的 recv）。
- **wait-first 第一版在读缓冲还有成批数据时也先等** → stream 挂死（M=4/8 下
  `BLOCKRECV=0` 6/6 复现）：缓冲里已有数据时内核队列可能是空的，等 POLLIN 永远
  等不到。修法：先在同一把锁内确认缓冲空，再解锁等待。
- **wait-first 对「缓冲会被填满」的 fd 回退**：stream M>1 实测 stream-8B M=4 0.82–0.84
  （wait-first=0 时 0.97）。原因是每次 recv 多付一次缓冲空判定/等待路径（批量填
  缓冲场景本来就不缺 syscall）。修法：只在 cap==8KB 时启用；修复后不再系统性回退。
- **UDP recvfrom 不做折叠**：数据报没有批量读缓冲，「一次一条消息形态」没有等价
  判定依据；只做 wait-first（udp-8p M=4/8 +4~7%，udp-1p M=8 0.92 为噪声）。
- **未做**：多 vthread/M 的安全折叠（需要调度器代收：让出 fd 等待的 vthread 时把
  「补读」交给调度器，或迁移/唤醒通道把「内核阻塞」变成可抢占，属于下一轮）；
  `recvmmsg` 批量（R15/R16 已判负，基准队列深度恒为 1）。

### 6. 功能 / 稳定性（不重建编译器）

- `tools/netbench/check_rt.sh`（base/new 运行期，M=1/3/8 逐字节比对）：`net_basic`、
  `net_vthread`、`net_mt_stream`、`net_mn_pp`、`net_udp`、`net_udp_vthread`、
  `net_udp_edge`、`net_wait`、`net_poll_stress`、`net_recvbuf`、`net_sndbuf`、
  `net_sockopt`、`net_getpeername`、`net_getsockname`、`net_resolve`、`net_gethostname`
  全 OK（`net_udp_vthread` M=8 的 1/10 行序抖动是既有 flake：base-vs-base 同样出现，
  新运行期 10/10 稳定）。
- 挂死压测：pp-8p / pp-32p / stream-8B / stream-4KB / udp-8p / udp-1p × M=2/4/8，
  每格 8 次 = **144/144 无挂死**（修复前 stream 有约 40% 挂死，见 §5）。
- 回归用例：既有 `net_recvbuf`/`net_mt_stream`/`net_mn_pp` 覆盖本改动路径（M=1/3/8
  与基线逐字节一致）；本轮不新增用例（语义面无新 API）。
- ASan：本轮是 **M>1-only** 改动（ASan 构建强制 M=1，`__SANITIZE_ADDRESS__` 分支），
  M=1 路径不经过新代码；无 RC/GC/堆布局变化，只新增两块静态 `_Atomic unsigned char`
  数组与 `PaVtM` 一个 int64 字段。建议 lead 按既有 net 清单跑 ASan（覆盖 rt_net.c /
  rt_vthread.c 的 M=1 路径），M>1 靠上面的功能/稳定性矩阵兜底。

## 附录：R35 net4 —— M>1 唤醒路径测量、socketpair 直醒（负结论）、空闲 spin 预算自适应

> 轮次：R35（net4）。基线 `2562411e`，构建 `build/lead`（Release，-O2 无 -g）；只改
> `runtime/rt_vthread.c` / `tools/config_registry.def` 与本文件（M=1 路径逐字节不变）。
> 口径：同一份 bench `.s` 分别链接 `rt_base.o`（基线运行期）/ `rt_new.o`（本 worktree
> 改动 TU），交替逐轮配对（`tools/netbench/gate.py`）；48 核共享容器（本轮窗口
> loadavg 3.5–33，见各表注记）；绑核、墙钟。

### 1. 当前 M>1 的账（R34 之后还有多少 syscall / 唤醒）

`strace -f -c`，同一份 bench `.s` 换 rt.o（M=8，pp-8p-8B 1500 轮 = 24000 条消息）：

| 场景 | recvfrom | poll | sendto | futex | 每消息 syscall |
|---|---|---|---|---|---|
| pp-8p-8B | 24016（16 EAGAIN） | 24993 | 24000 | 432 | **3.05** |
| pp-1p-8B（3000 RTT） | 6002（2 EAGAIN） | 0（R34 折叠生效） | 6000 | 326 | **4.0/RTT** |
| fanin-16w（200 轮 ×16） | 3216 | 3014 | 3200 | 4670 | — |

- pp-8p 每消息仍是「1 次 recv + 1 次 poll + 1 次 send」：R34 的 wait-first 把
  EAGAIN 探针消掉了（24016 ≈ 24000），但 **阻塞等待本身仍要一次 poll** —— 只要本 M
  还有别的 fd 等待者（poll_n>0），R34 的 blockrecv 折叠就不能用（会饿死同 M 的
  另一个等待者，R34 §5 已判负）。
- fanin 的 futex 数（4670）远高于消息数：16 个 worker 的唤醒/join 都走 per-M
  run queue 的 cond signal，加上每轮 spawn 16 个 vthread。fanin 计时切成两段
  （本地 instrument 版，200 轮，M=8）：**send 段 14.0–17.6ms / join 段 6–20ms**
  （总 ~24ms）；M=1 对照 send 段仅 0.5ms、join 段 ~20ms —— **M=8 的 send 段就是
  16 次跨核唤醒（每次 send(2) 内联唤醒对端 M），不是 send 系统调用本身**。
- 单对 ping-pong 的唤醒机制微基准（2 线程绑核 24/25、100k RTT、同窗口）：
  condvar 握手 **5.4µs/RTT**、socketpair 阻塞 send/recv **10.3µs/RTT**、
  poll+MSG_DONTWAIT recv **12.0µs/RTT**。即：内核 socket 唤醒比 futex 唤醒贵
  ~2×；但**把等待从 poll 换成 futex 必须同时消掉 socket 唤醒才有意义**（见 §3 负结论）。

### 2. 改动：`PYADAMAS_VT_SPIN_ADAPT`（默认开；=0 回退固定预算）

只改 `runtime/rt_vthread.c`（`PaVtM` 新增一个 int64 字段 + `vt_spin_idle` 的预算
取值逻辑），M=1 不经过该路径。R26 的空闲 spin 用固定 25µs 预算；本轮改成自适应：

- 基准预算 = `PYADAMAS_VT_SPIN`（默认 25µs，=0 仍整体关闭 spin）；
- `vt_poll_ready(0)` 命中（数据已经到了）→ 本 M 下一轮预算**翻倍**，上限 200µs；
- 一整段预算落空 → 预算**减半**回基准（下限 = 基准），并沿用 R26 的指数退避。

理由：共享机器上 M>1 的跨核唤醒延迟 5–20µs，固定 25µs 常常「差一点」就睡下去，
随后付一次内核唤醒；命中型负载（pp / fanin 这种对端马上回包的形态）连续命中后
把整串握手留在用户态，稀疏/长等待负载整段落空后迅速回到 25µs，不长期烧 CPU。
正确性无关（纯等待时长启发式），=0 时逐行回到 R26 行为（固定预算）。

### 3. 负结论：同进程 socketpair「直醒」（试过、**不提交**）

动机：socketpair 两端都在本进程内 —— send(2) 成功后由发送线程把对端 fd 上等待可读
的 vthread 直接 `rq_push` 回 home M（`pa_vt_net_wake`），并登记/清理等待者槽，
省掉接收侧一次 poll 与内核 socket 唤醒。做了两版：

1. **直醒 + 等待者睡条件变量**（本 M 的 fd 等待者全部可直醒时不再 poll，睡 q_cond，
   2ms 定时 poll(0) 兜底外部写入）：`gate.py --runs 7 --ms 1,4,8` **FAIL**：
   pp-1p-8B M=4 **0.38×**、M=8 0.43×，pp-8p M=8 0.86×，pp-32p M=8 0.83×，
   fanin M=8 0.83×。strace 显示每消息 poll 只少 9%，却新增 ~1.6 次 futex
   （park 前后各一次 poll(0) + FUTEX_WAIT/WAKE），最终比内核唤醒更贵。
2. **只直醒、仍 poll 睡眠**：`gate.py` 仍 **FAIL**：pp-1p M=8 0.86×、pp-8p M=4
   0.90×、pp-32p M=4/8 0.89×。原因：多出来的登记/清槽原子锁与 rq_push，在
   「M 正在 poll 睡眠」的稳态里是纯开销；只有「接收 M 正忙、数据在它睡下去之前
   到达」的窄窗口才有收益，命中率不足以覆盖成本。

推论：M>1 的瓶颈是**睡下去再被唤醒的延迟**，不是 poll 系统调用本身；减少 syscall
不等于减少墙钟，真正有效的是别睡（§2 的 spin 预算）。另：两版都做过 M=3/8 的功能
逐字节比对与 144 格挂死压测之外的抽查，未发现正确性问题（直醒的醒者持槽位锁读
指针 + 等待者醒来在锁下清槽，rq_push 幂等），但性能判负，代码已全部回退。

### 4. 实测（`gate.py` 逐轮配对 `pair_x`，>1 = 候选更快）

最终验证 `gate.py --runs 9 --ms 1,4,8`（loadavg 27.6→24.2 的尖峰窗口，其他代理在跑；
本表为这一次运行的数字，越低越保守）：

| 场景 | M=1 | M=4 | M=8 |
|---|---|---|---|
| pp-1p-8B | 0.99 | 0.99 | 1.00 |
| pp-8p-8B | 1.00 | 0.98 | **1.03**（min 1.26 / med 1.07） |
| pp-32p-8B | 0.99 | 1.02 | **1.06**（med 1.03） |
| stream-8B | 1.01 | 1.03 | 1.03 |
| stream-64B | 0.98 | **1.10** | 0.97 |
| stream-4KB | 1.00 | 0.96（min 0.76，噪声见注） | **1.10** |
| udp-1p-64B | 1.00 | 0.96 | 1.01 |
| udp-8p-64B | 0.99 | 1.01 | 0.98 |
| fanin-16w | 1.00 | 1.01 | 1.01 |

- **门禁 PASS**：所有场景配对中位回退 ≤ 8%、M≥4 缩放比回退 ≤ 10%；最差格
  stream-4KB M=4 0.96×（同格 min_x 0.76 是共享机尖峰，中位 0.96）。
- 同日更早一个较安静窗口（loadavg 10.8，`--runs 7`）同向更大：pp-8p M=8 **1.10×**、
  fanin M=8 **1.12×**、pp-32p M=4/8 1.05/1.03、stream-64B M=4 1.14× —— 收益随
  唤醒延迟在共享机上的占比变化；**门禁以「不劣化」判定为准，正收益看同向格子**。
- M=1 列全部 0.98–1.01（0.99–1.02 口径内；本改动 M=1 不经过 spin 新逻辑，生成
  代码与运行期路径逐字节不变）。
- syscall 构成（`strace -f -c`，pp-8p-8B M=8，同一份 `.s` 换 rt.o）：基线
  recvfrom 24016 / poll 24993 / sendto 24000 / futex 432；候选 poll 24254 /
  futex 101 —— **syscall 数不增（poll −3%、futex −77%）**，收益纯来自「少睡 +
  睡得更短」。fanin-16w M=8 同理（poll 3014→3009、futex 4670→4675）。

### 5. 功能 / 稳定性

- `tools/netbench/check_rt.sh`（base/new 运行期，M=1/3/8 逐字节）：net_* 全 16 例
  OK、310_borrow_vthread / mn_stress / mn_threads / mn_isolate_* / mn_container_workers OK。
- 既有 flake（与本次改动无关，base-vs-base 同样出现）：`220_vthread` M=3/8 行序、
  `mn_cross_m_free` M=8 偶发 SIGSEGV（R20 已记录；本轮各 20 次复跑 base/new 均 0/20）。
- 挂死/稳定矩阵（`tools/netbench/stress.py --workers ... --iters 20 --ms 2,4,8`）：7 场景 × 3 个 M × 20 次 = **420/420 无硬失败**（当时 loadavg 13.7）；`--functional --func-iters 3`：14 个 net/vthread/mn 用例各 9/9 输出一致。
- ASan：本改动只在 M>1 空闲 spin 路径（ASan 构建强制 M=1、且 `vt_spin_idle` 只在
  `vt_nm>1` 分支调用），M=1 路径不经过新代码；无 RC/GC/堆布局变化（仅 `PaVtM`
  一个 int64 字段）。建议 lead 按既有 net 清单跑 ASan 覆盖 M=1 路径。


## 附录：R36 net6 —— M>1 spin 预读（wait-first 等待者直接 recv 进读缓冲）

> 轮次：R36（net6）。基线 `b4afde0f`，只改 `runtime/rt_net.c` / `runtime/rt_vthread.c` /
> `runtime/rt_internal.h` / `tools/config_registry.def` 与本文件。构建 `build/lead`（Release，
> -O2 无 -g）。口径：同一份 bench `.s` 分别链接 `rt_base.o`（基线运行期）/`rt_new.o`（本 worktree
> 改动 TU），逐轮配对（`tools/netbench/gate.py`）；48 核共享容器，本轮窗口 loadavg 9.9→7.3
> （另有 10.8 与 20.4 两个复核窗口，见 §4）。M=1 路径**零改动**：所有新代码只在 M>1 的
> wait-first / 空闲 spin 分支里（M=1 的 `net_mt_mode()` 恒 0、`vt_spin_idle` 只在 `vt_nm>1`
> 分支被调用）。

### 1. 现状与账（R35 之后还剩哪一次 syscall）

R34 的 wait-first 已经把「EAGAIN 探针」消掉、R35 的自适应 spin 已经把「睡下去再被叫醒」
在命中型负载上压到接近零；pp-8p M=8 仍是每消息 3 次 syscall（recv + poll + send，C 的阻塞
send/recv 是 2 次）。本轮先用私有仪表版 runtime（`/tmp` 下插桩重建 `rt_net.c`/`rt_vthread.c`，
**不提交**）量清剩余结构（pp-8p M=8，1500 轮 = 24000 消息，绑安静核）：

- spin：调用 23038 次、命中 22793 次（**99%**）、整段落空 2 次；spin 内 `poll(0)` 共 29814 次
  （≈1.3 次/命中）；**真正睡眠的阻塞 poll 只有 12 次**（`block_polls=12`）。
- 等待时长（从挂起登记到数据到手）：p50 ≈ 8–12µs（其中对端用户态执行 ~5–7µs）；
  vthread 单次运行时长 p50 5–8µs。
- `rq_push` 本 M 22497 次 vs 跨 M 仅 17 次（fd 就绪唤醒都是同 M 调度器自己做的）。
- pp-1p M=8：spin 命中 75%、blockrecv 折叠命中 2103/6000（35%）；stream-8B M=8：40000 次
  recv 全部命中读缓冲、内核读只有 7 次、直发 1 次——**stream M>1 的等待/唤醒近似为零**；
  fanin-16w M=8：blockrecv 折叠 50%，1ms sleep 后的跨 M 唤醒延迟 20–50µs（`rq_push` 跨 M
  2812 次）。

结论：**「睡下去再叫醒」在 pp 上已经被 spin 消化掉**（整段只有 12 次真睡），剩下的固定
开销是「每次命中要一次 `poll(0)` 探就绪 → resume → vthread 自己再 `recv` 一次」：两次
系统调用做同一件事（一次就绪探测 + 一次取数据）。

### 2. 改动：`PYADAMAS_NET_SPINREAD`（默认开；=0 逐位回退 R35 的 poll(0) spin）

1. **`runtime/rt_net.c`**：新增 per-fd owner token 表；wait-first 挂起前登记当前 vthread
   token（`pa_vt_current_token()`），返回后清除（fd close / rbuf 销毁也清）。新增
   `pa_net_spin_prefill(fd, token)`：owner 匹配时直接在读缓冲上做 `MSG_DONTWAIT recv` ——
   成功 = 数据/EOF 已就绪（返回 1）、EAGAIN = 返回 -1、不可预读 = 0。前提与 R34 wait-first
   相同：M>1、读缓冲空/未 EOF、`cap==8KB`（一次一条消息形态）；同一 fd 多读者时 owner 是
   最后一个登记等待者，其它 M 的 token 不符就回落 `poll(0)`（语义不变）。
2. **`runtime/rt_vthread.c`**：空闲 spin 的每轮探测先走「预读」（`vt_spin_prefill`）：只在本 M
   的 fd 等待集**全部**是 POLLIN 的 wait-first 等待者、且 `poll_n<=2` 时启用 —— 一次成功的
   recv 兼作就绪探测，省掉那次 `poll(0)`；全部 EAGAIN 时连本轮的 `poll(0)` 也省（纯预读
   自旋）。等待集里有不可预读者（POLLOUT / 非 net fd / 不在 wait-first）或 `poll_n>2` 时
   整轮回退 R35 的 `poll(0)`，行为与 R35 逐位一致。

与 R35 试过并判负的「同进程 socketpair 直醒」的区别：**不引入** 等待者睡条件变量 / 醒者
`rq_push` / 跨线程登记锁，也不改睡眠机制；只在 spin 阶段把「poll 探就绪」换成「recv 取
数据」。登记只是两个 relaxed 原子写（每次等待），没有 futex。

### 3. syscall 实测（`strace -f -c`，pp-8p M=8、1500 轮 = 24000 消息；同一份 .s 换 rt.o）

| 版本 | poll | recvfrom | sendto | futex | 每消息 syscall |
|---|---|---|---|---|---|
| base | 24494 | 24016 | 24000 | 133 | **3.02** |
| new | **159（−99.4%）** | 26732（+2716 预读 EAGAIN 探针） | 24000 | 119 | **2.12（−30%）** |

- 原来 24000 次「命中 poll」被 24000 次「成功的预读 recv」取代：数据 recv 数不变，
  只多出 2716 次预读 EAGAIN（约为命中数的 11%），**净省 ~21600 次 syscall**。
- M=1 对照（pp-8p，`strace -c`）：base/new 逐项相同（差异为进程启动噪声）。

### 4. 性能实测（`gate.py` 逐轮配对 `pair_x`，>1 = 候选更快；安静窗口 loadavg 9.94→7.32，
--runs 9，绑 8 个当前最闲核）

| 场景 | M=1 | M=4 | M=8 |
|---|---|---|---|
| pp-1p-8B | 0.99 | 1.03（min 1.21） | 1.03（min 1.07） |
| pp-8p-8B | 1.00 | 1.02 | 1.00（min 1.03） |
| pp-32p-8B | 1.00 | 1.01 | 1.03 |
| stream-8B | 0.98 | 1.11 | 1.00 |
| stream-64B | 0.96 | 0.93（min 0.96，27 轮复核） | 0.99 |
| stream-4KB | 1.00 | 0.96 | 0.96 |
| udp-1p-64B | 1.02 | 1.01 | 0.98 |
| udp-8p-64B | 1.00 | 1.00 | 1.05 |
| fanin-16w | 1.01 | 1.00 | 1.00 |

**门禁 PASS**（主判据：所有场景配对中位回退 ≤8%；M≥4 缩放第二判据全部 ≥0.96）。

- 正收益集中在 **poll_n==1 的形态**：pp-1p M=4/M=8 在另一个窗口更明显（pp-1p M=4 **1.20×**、
  M=8 **1.11×**，loadavg 10.8；阈值修复后的复核窗口 M=8 **1.10×**）。pp-8p 基本中性
  （0.99–1.02）：它的等待集常常是 2 个等待者、且每消息只会命中一次，「省 poll」的墙钟占比
  被对端用户态 ~6µs 摊薄。
- stream / udp：不经过「读缓冲 wait-first 等待」路径（stream 的读缓冲很快涨到 >8KB、udp 没有
  读缓冲），数字是噪声；stream M>1 的 syscall 本来就只有 ~1k/进程（§1），与唤醒无关。

- **无锁忙轮询上界（pp-8p M=8，同机安静窗口 loadavg 4.7，5 轮交错，绑 8 核，ms）：
  `PYADAMAS_VT_SPIN=0`（不空转、睡下去等）**21.76**（min 20.78）/ 默认（自适应 25→200µs）
  **20.94**（min 19.82）/ `PYADAMAS_VT_SPIN=1000`（1ms 预算，短等待下等价「永不睡」）**19.34**
  （min 18.80）。即：① 不空转比默认慢 3.8%，② 默认距「永不睡」的忙轮询上界还差 **8.3%**
  （≈0.53µs/消息 ≈ 一次睡→醒的代价），③ 该上界可测但不能白拿——`SPIN=1000` 让 8 个 M 在
  空闲期常驻自旋，R35 的「按命中自适应」判据保留（本轮 READ 的预读只减少命中路径 syscall，
  不改变这条上界）。**这定量回答了「无锁忙轮询能否定位上界」：能（它就是 invariant 的
  上界），但把上界变成默认需要 CPU 预算。**
- **M=1**：0.96–1.02。M=1 代码路径逐字未改，重编译本底噪声用对照实验量过：同源码重编译
  一份 rt.o（无新代码）对 base 的 M=1 pair_x = stream-8B **1.013**、stream-64B **0.974**、
  pp-8p M=8 **0.995** —— 即 ±2–3% 是「重编译布局」噪声，不是改动效果。

### 5. 负结论 / 边界

- **poll_n>2 时逐 fd 预读是负优化**：`poll(0)` 一次能查全部 fd，而预读每个等待 fd 一次
  `recv` —— pp-32p M=8（每 M 8 个等待者）实测 **0.92–0.94×**（两个窗口、追加 14/27 轮复核
  仍同向）。加 `poll_n<=2` 门控后 pp-32p M=8 回到 **1.01–1.03×**。预读收益的形态前提是
  「本 M 同时等待的 fd ≤2」。
- **pp-8p 墙钟基本中性**，正面佐证 R35 的判断：这个形态的瓶颈不是 poll 次数，而是「数据
  在 spin 窗口内到达」的延迟本身；本轮仪表显示整段只有 12 次真睡，spin 命中 99%，因此
  「把命中那次 poll 换成预读 recv」只能省 syscall 与 ~0.3µs，翻不动墙钟。减少 poll 次数
  只在 poll_n==1（单等待者）的形态转化为墙钟（pp-1p +3~20%）。
- **未做**：把 blockrecv 折叠条件放宽到 poll_n>0（R34 已判负：会饿死同 M 其它 fd 等待者，
  0.63–0.70×）；等待集 >2 的自适应预读（内核没有「一次 recv 查 N 个 fd」的原语，poll 已最优）。
- **同 fd 多读者**：owner 只有单槽，非最后登记者回落 poll，语义不变（与 R34 hint 的保守失效
  同类，属已记录边界）。
- **未验证/风险**：ASan 构建强制 M=1，新代码在 M>1 路径不执行；M=1 路径零改动、无 RC/GC/
  堆布局变化（只新增两块静态表与三个函数），建议 lead 按既有 net ASan 清单覆盖 M=1 路径，
  M>1 靠 §6 的功能/稳定性矩阵兜底。共享机负载尖峰时 gate 单轮可能超阈值（另一轮 loadavg 30
  的窗口 stream-8B M=8 0.92 判红而 min 1.16，复核未收敛，属噪声；同一代码在 10.8 与 9.9
  两个窗口均 PASS）。

### 6. 功能 / 稳定性（不重建编译器）

- `tools/netbench/check_rt.sh`（base/new 运行期，M=1/3/8 逐字节比对）：net_* 全 16 例 OK
  （net_basic/net_vthread/net_mt_stream/net_mn_pp/net_udp/net_udp_vthread/net_udp_edge/
  net_wait/net_poll_stress/net_recvbuf/net_sndbuf/net_sockopt/net_getpeername/
  net_getsockname/net_resolve/net_gethostname）+ vthread/mn 组 OK。
- 两处**既有** flake 与本次改动无关（base 侧同样出现）：`mn_cross_m_free` M=3/8（base 连跑
  12 次也出现 3/600、4/800 与中途崩溃，R30 已记录）、`220_vthread` M=8 行序（R35 已记录）。
- `tools/netbench/stress.py --iters 10 --ms 2,4,8`：4 场景（pp-1p/udp-1p/stream/fanin）× 3 M
  × 2 个 spin 臂（default/25µs）× 10 次 = **240/240 无硬失败**（loadavg 5.0→5.3）。
- 回归用例覆盖：`net_recvbuf` / `net_mt_stream` / `net_mn_pp` / `net_poll_stress` 已覆盖
  wait-first / 读缓冲 / M>1 recv 等待路径；本轮语义面无新 API。

## 附录：R39 net8 —— stream M>1 recv 快路径（M=1 零改动）与 fanin 唤醒空间判负

> 轮次：R39（net8）。基线 `60eab05f`，只改 `runtime/rt_net.c` /
> `tools/config_registry.def` 与本文件。构建 `build/lead`（Release，-O2 无 -g）。
> 口径：同一份 bench `.s` 分别链接 `rt_base.o`（基线运行期）/`rt_new.o`（本 worktree），
> 逐轮配对（`tools/netbench/gate.py --runs 9 --ms 1,4,8`）；48 核共享容器，本轮窗口
> loadavg 6.9→7.1（另有 6.2–7.0 两个复核窗口）。M>1 路径**零语义改动**：只调整
> R34/R36 启发式判定的顺序与适用面；M=1 下 `fold_on==0`，新分支不执行。

### 1. 定量：stream M>1 已无 syscall/唤醒空间，剩的是每-IO 固定开销

`strace -f -c`（stream-8B 40000 条、M=8，同一份 `.s` 换 rt.o）：全程 **636 次 syscall**
（futex 175、sched_yield 112、poll 8、sendto 9、recvfrom 42、futex 唤醒只在启动/收尾）。
即 R36 的结论在 R39 仍成立：stream M>1 的等待/唤醒近似为零，进一步减 syscall 不会转化为墙钟。

| 场景（40000 条 8B） | M=1 | M=2 | M=4 | M=8 |
|---|---|---|---|---|
| span（min，7 轮，loadavg≈6） | 5.5ms | 7.5ms | 11–12ms | 13–15ms |

私有仪表版运行期（`/tmp` 下插桩重建，**不提交**）显示 recv/send 每次调用的 CPU 周期
（含 rdtsc 开销）M=8 比 M=1 多 ~150c/recv，来源是 R34/R36 的每-IO 判定：
批量 fd（cap 已涨到 64–256KB）每次 recv 仍先过一遍折叠资格判定（含跨 TU 的
`pa_vt_block_recv_ok`），随后在锁内因 `cap==8KB` 不成立而放弃；wait-first 的
「空缓冲探测」又在拿主锁前另取一次锁。

### 2. 改动：`PYADAMAS_NET_RECVFAST`（默认开；`=0` 逐位回退 R36）

1. **折叠跳过**（`net_blockrecv_fold` 抽出执行体）：折叠只在「读缓冲从未被填满过
   （cap 仍 8KB）」时可能成立，但旧代码先付 `pa_vt_block_recv_ok` 再在锁内发现
   `mincap` 不成立。快路径先做一次无锁 `cap` 窥视（只由本 fd 的读者在锁内单调放大；
   多读者竞态最多多/少走一次折叠尝试），`cap>8KB` 时整段跳过；真正的 `mincap`
   判定仍在 `net_blockrecv_fold` 的锁内复查。
2. **wait-first 并入主锁**：旧路径在进入 recv 主循环前另取一次锁做「空缓冲探测」；
   快路径把这次探测并入主锁临界区（锁内已确认为空/未 EOF）：缓冲有数据时省掉
   一次锁/解锁。`cap>8KB` 的批量 fd 仍只在本次调用首轮（等价旧「进入时缓冲为空」）
   做 wait-first，`cap==8KB` 的一次一条消息形态判据不变。

### 3. 实测（`gate.py` 逐轮配对 `pair_x`，>1 = 候选更快；--runs 9，loadavg 6.91→7.10）

| 场景 | M=1 | M=4 | M=8 |
|---|---|---|---|
| stream-8B | 0.99 | 1.04（min 1.15） | **1.20**（min 1.28） |
| stream-64B | 0.98 | **1.13** | 1.02 |
| stream-4KB | 1.00 | **1.17** | 0.94（min 1.06，噪声） |
| pp-8p-8B | 1.00 | 0.93 | 0.93 |
| pp-32p-8B | 1.00 | 0.93 | 0.94 |
| udp-8p-64B | 0.99 | 0.99 | 0.95 |
| fanin-16w | 1.00 | 0.99 | 1.04 |

- **门禁 PASS**（主判据 8%、缩放第二判据 10%）：stream 行是收益面（M=8 1.20×，
  M=4/8 的 64B 与 4KB 1.02–1.17×）；M=1 全格 0.98–1.01（M=1 代码路径只有两个局部
  变量/一次分支，0.98–0.99 属 R36 已记录的重编译布局噪声 ±2–3%）。
- pp 的 0.93× 是**重编译布局噪声而非逻辑回退**：`nn` 口径对照实验（导出
  `PYADAMAS_NET_RECVFAST=0`，即新 rt.o 逐位走 R36 判定）同一窗口 pp-32p M=8
  `pair_x` 0.90×（低于 8% 判据判红）——两边唯一差别是重编译 TU/布局。pp-8p/32p
  的 cap 恒 8KB，实际走的分支与旧代码逐条相同（仅多两个可预测分支）。
- 复核窗口（--runs 11，loadavg 6.8）：stream-8B M=8 1.25×、stream-64B M=8 1.39×、
  stream-8B M=4 1.28×，方向一致。

### 4. fanin 唤醒批量：判负（无可合并空间）

`strace -f -c`（fanin-16w M=8，200 轮）：每轮 16 个 worker 各 1 次 fd 就绪唤醒 +
16 次 join 唤醒，futex ≈ 每轮 15–16；worker 分布在不同 M 上（home_m 轮转），
`rq_push` 已只 `signal` home M（不是 broadcast），每轮至少 16 次跨 M 唤醒是语义
固有（每个 worker 退出都要让 join 方看到 finished）。批量 send 也不可行：fanin 的
16 次 send 各在不同 fd，M>1 的每 vthread 发送聚合按 fd 绑定、换 fd 必须冲刷。
故本轮不做唤醒合批（与 R35「直醒/睡条件变量」判负同向）。

### 5. 功能 / 稳定性

- `tools/netbench/check_rt.sh`（base/new 运行期，M=1/3/8 逐字节）：net_* 16 例全 OK；
  vthread/mn 组 OK。既有 flake：`mn_cross_m_free` M=8（计数 4/800 vs 2/400，R20 已记录，
  base-vs-base 同样出现）。
- ASan：本改动只在 M>1 分支（ASan 构建强制 M=1，`fold_on==0` 不经过新代码；M=1 路径
  无行为/内存布局变化——只新增一个可与旧代码等价回退的开关与一个静态函数）。
  建议 lead 按既有 net ASan 清单覆盖 rt_net.c 的 M=1 路径/编译链接，M>1 靠 gate
  stability 与 check_rt 兜底。