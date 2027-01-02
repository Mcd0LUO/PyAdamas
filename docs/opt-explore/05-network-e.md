# 05 · E 网络 I/O

## 0. 汇总卡片

- **根因**：E3 不是每连接 OS 线程、`epoll` 全量扫描或每连接 64KB 缓冲；主因是默认 **M=1 协作式 vthread 调度**把 40,000 次往返串行化，叠加 Win64 每次 I/O 的非阻塞状态切换、精确长度分配和调度等待。
- **最大收益（估算，未实测）**：同 M=1 口径，E3 `7163.7ms→3500–5000ms`，难度 M/L；若完成每 M 事件循环、M>1 和隔离友好的结果聚合，理想可估到 `1000–1800ms`，难度 L。当前基准明确默认 M=1，后者不能记为现有分数的确定收益。
- **现代模式**：IOCP/epoll/kqueue/io_uring；fd 索引 slab、接收缓冲、writev/WSASend；每 M 事件循环、accept 分片和 SO_REUSEPORT；定时器轮、sendfile/TransmitFile、curl 连接池。
- **P0**：Win64 socket 非阻塞状态/等待快路径；E3 分配与调度开销采样；保留“M=1 是基准契约”的结论。
- **P1**：IOCP/重叠 accept 与连接缓冲池；M>1 fd 归属、per-M 网络循环和标量结果聚合。
- **P2**：HTTP 聚集写、定时器、文件零拷贝、curl multi/keep-alive 池、E2 原生跨步校验。

## 1. 结论

1. **E3 成本随消息数线性增长，而不是随连接数平方增长。** 100 连接×400 轮共 40,000 条 16B 消息，`7163.7/40000≈179.1μs/消息`；E1 为 `716.5/4000≈179.1μs/消息`。E3 对 Go/C++ 约慢 7.45–7.65 倍，且噪声约 1.01–1.03，是本分区唯一达到强结论阈值的项。
2. **E3 的并发是 vthread，不是 100 个 OS 线程。** 服务端每连接 `go e3_echo`，客户端也是 `go e3_client`（`ultra-bench/pya/main.py:1023-1086`）。`README.md:157-159` 说明默认 `PYADAMAS_VT_M=1`，且 E3 共享 `sums` 列表，不满足 M>1 隔离契约，因此当前分数反映单核协作调度。C++ E3 用 100 个 `std::thread`（`cpp/cases_e.cpp:153-204`），Go 用 goroutine + netpoller（`go/cases_e.go:123-191`）；结果文件记录机器为 32 逻辑核，E/D 多线程用例不绑核。
3. **Win64 网络热路径缺少 POSIX 优化。** `runtime/rt_net_win.c:123-180` 用 SRW 锁内线性表判断非阻塞状态，每次进入/退出都可能 `ioctlsocket(FIONBIO)`；`pa_net_recv` 按请求长度分配 bytes（`rt_net_win.c:423-453`）。POSIX 的每 fd 读缓冲、发送聚合、自旋预取在 Win64 多为 no-op（`rt_net.c:149-168,446-451`；`rt_net_win.c:682-688`；`docs/design/net.md:177,199,292`）。
4. **E2 主要不是 socket 缓冲不足，E4 也不是 HTTP 解析过慢。** E2 每块 64KB 接收并逐 64 字节采样（`main.py:944-969`），64MiB/726.4ms≈88.1MiB/s，C++ 约 121.2MiB/s；但 Py 噪声 2.14，差距仅约 1.37 倍，只能判为方向一致。E4 为 `441.5ms`、约 `147.2μs/请求`，C++ 为 `439.8ms`、约 `146.6μs/请求`；其噪声 1.35，不能声称稳定领先，只能说单连接 keep-alive 路径已接近 C++。
5. **curl 不是 E1–E4 的实际路径。** 基准直接用原生 `net` 和手写 HTTP；`stdlib/curl_glue.c:82-176` 每次 `curl_easy_init/perform/cleanup`，没有连接池或 CURLM。它只适合作为未来高并发 HTTP 客户端的 P2 方向。

## 2. 证据与代码形状

### 2.1 基准与 API

结果来自 `ultra-bench/build/ultra-result.md:82-85`：E1 Go/C++/Py 为 383.4/542.7/716.5ms，得分 53.5；E2 为 548.5/529.7/726.4ms，72.9；E3 为 937.0/961.3/7163.7ms，13.1；E4 为 778.5/439.8/441.5ms，99.6。

E1–E4 均调用 `net.socket/bind/listen/accept/connect/setsockopt_int/send_all/recv/close`。原生映射见 `src/lower/native.py:251-275`，签名见 `stdlib/sigs/net.pysig:24-44`。`net` 是整数 fd，不是 Python 连接对象（`docs/design/net.md:8-14`）。E4 的 `SockBuf` 用 `find`、切片、`buf+b` 解析 `Content-Length`，见 `main.py:1089-1172`。

E1/E3 每次发送前把 `list[int]` 转 bytes；`bytes(list)` 调用 `pa_bytes_from_list`（`src/lower/sequence_ops.py:320-322`），其自托管实现逐元素检查并复制（`runtime/selfhost/range_sb_mod.py:140-154`）。`read_full` 为短读维护 `parts`，一次读满时直接返回，避免无意义 join（`main.py:885-897`）。这些循环在 E3 约百万次量级，未必是 7 秒中的最大头，但会与 RC、列表分配和调度切换叠加。

### 2.2 E3 的调度和等待复杂度

默认 M=1 时，所有 vthread 共享一个 OS 线程；`runtime/rt_vthread.c:265-268` 保存每 M 的 `poll_fds/poll_vts/poll_n`，`vt_poll_ready` 调用 poll/WSAPoll 后扫描就绪集合（`rt_vthread.c:796-836`）。N=100、每次主要唤醒一个 fd 时，粗估每侧可能有数百万次 C 数组检查，但这是 O(N) 级扫描，不是 O(N²)：fd 被唤醒后交换删除（`rt_vthread.c:789-794`）。

每轮 RTT 还包含客户端 send/recv、服务端 recv/send 及阻塞/唤醒。E3 有 40,000 次请求，按每次往返数次 vthread 状态切换估算，约为十万至数十万次协作切换；该数字是静态估算，需用采样或运行时计数器确认。C++ 的多核线程池使 E3 能把连接上的用户态校验和系统调用分散到多个核，而 M=1 的吞吐上限近似等于单连接服务时间的串行累加。

### 2.3 E2 的拷贝与发送缓冲

E2 初始化时 `bytes(pat_l)` 构造一次 64KB 模式；服务端直接 `net.recv(cfd,65536)`，得到的 bytes 被校验循环使用，没有额外 `read_full` 拼接。客户端按 64KB 块 `send_all`，本基准总长度恰为 64MiB，通常无尾块切片。常见数据路径是：用户 bytes→Winsock 内核缓冲的一次发送拷贝，以及内核→接收 bytes 的一次接收拷贝；不是每字节用户态复制。

因此 E2 的潜在热点是：每块一次接收对象分配、可能的短读/发送部分写、标量跨步校验，以及 Windows 非阻塞模式切换。`sendfile/TransmitFile` 不适用，因为数据由程序生成且必须抽样校验；若数据源是文件，零拷贝才有直接收益。

### 2.4 E4 与 curl

E4 只有一条 keep-alive 连接、3000 个请求，且显式设置 `TCP_NODELAY`（`main.py:1149`）。请求和响应中的头部、body 拼接确实产生临时 bytes，但规模小、无百连接事件扫描。其 147μs/请求与 C++ 146.6μs/请求接近，说明在该负载下 HTTP 解析和 bytes 构造已不是独立的大差距；不过 1.35 的噪声比意味着不能把“略快/完全无开销”作为稳定结论。

`stdlib/http/client.py:201-219,257-279` 是另一套 HTTP 客户端缓冲和超时等待实现，但 E4 没有使用。curl 包装当前为单次同步请求：动态响应缓冲后复制到 Python bytes，再释放 C 缓冲（`curl_glue.c:22-42,82-176`）；`_curlc.cpya:27-32` 未暴露 CURLM、连接复用或事件集成。

## 3. 根因排序与排除项

1. **M=1 串行吞吐（主因，置信度高但占比未实测）。** E1/E3 每消息墙钟几乎相同，而 C++/Go 的 E3 能利用 100 连接和多核。M>1 不能只改环境变量：当前 E3 写共享 `sums` 列表，而 M>1 跨 M 只建议传标量、channel、vthread 句柄（`docs/design/mn-concurrency.md:102-105,171-173`）。可把每连接结果通过完成 channel 聚合，避免共享数组。
2. **Win64 I/O 系统调用和等待路径（重要，具体占比待 profile）。** 每次操作可能经历 FIONBIO、线性 fd 状态查询、调度注册/唤醒、精确长度分配；POSIX 的快速路径和缓冲尚未移植。Linux 单连接 ping-pong 文档值约 5.4μs p50/7.7μs p99（`docs/design/net.md:271`），不能直接外推 Windows，但说明平台差异值得单独验证。
3. **小消息对象/列表转换与 E2 标量校验（次要或条件性热点）。** 40,000 次 16B 转换的循环总量不大，但 RC、分配、函数调用和调度可能叠加；E2 的百万次跨步循环可能在单核上更明显。若没有原生 stride 校验或可写 buffer，属于标准库/编译器能力缺口。

排除：

- **不是每连接固定 64KB 分配**：Win64 按 `n` 分配，E1/E3 是 16B，E2 才是 64KB。
- **不是 accept 忙等或明显唤醒丢失**：accept 遇 EAGAIN 会让出（`rt_net_win.c:309-330`）；M=1 协作模型下，EAGAIN 后立即注册等待，同一 M 不会在该 C 帧内抢占关闭 fd。跨 M 迁移、外部 close 和混合阻塞模式仍有竞态，但不是当前基准的直接证据。
- **不是 Nagle**：E1/E3/E4 均设置 `TCP_NODELAY`。
- **不是典型 O(N²) poll**：当前是每 M poll 集合上的 O(N) 就绪扫描和交换删除；N=100 时应低于每次系统调用/切换成本，除非 profile 证明相反。

## 4. 可借鉴的现代模式

1. **完成/就绪事件模型。** Windows 用 IOCP、重叠 `AcceptEx/WSARecv/WSASend`；Linux 用 epoll edge-triggered，BSD 用 kqueue，新内核可选 io_uring。机制是批量完成 I/O、避免每连接一线程和重复阻塞切换。来源：<https://learn.microsoft.com/en-us/windows/win32/fileio/i-o-completion-ports>、<https://learn.microsoft.com/en-us/windows/win32/api/mswsock/nf-mswsock-acceptex>、<https://man7.org/linux/man-pages/man7/epoll.7.html>、<https://man.freebsd.org/cgi/man.cgi?kqueue(2)>、<https://man7.org/linux/man-pages/man7/io_uring.7.html>。
2. **fd 索引 slab、缓冲复用与聚集写。** 高频小消息用固定大小接收块/连接元数据池，避免每轮通用分配；HTTP 头和 body 用 `writev/sendmsg` 或 `WSASend` 一次提交。来源：<https://man7.org/linux/man-pages/man2/writev.2.html>、<https://learn.microsoft.com/en-us/windows/win32/api/winsock2/nf-winsock2-wsasend>。POSIX `NetRbuf/NetSbuf` 可作为移植基础；Python bytes 不可变，短期可“内核读到复用块再复制到 RC bytes”，直接暴露零拷贝 view 需处理悬空指针和所有权（`docs/design/net.md:286`）。
3. **每 M 事件循环、accept 分片和多核扩展。** 每 worker 独立 fd 表、定时器、运行队列和 accept 队列；POSIX 可评估 `SO_REUSEPORT`，Windows 更适合 IOCP 多 worker 与预投递 accept，而非把 `SO_REUSEPORT` 当等价标志。Go 的 netpoller 与调度器可作对照：<https://github.com/golang/go/blob/master/src/net/netpoll.go>。当前 per-M poll 结构已存在，但 `docs/design/mn-concurrency.md:154-157,295` 仍记录网络等待曾集中 M0、poll 归属未完成。
4. **定时器轮、文件零拷贝和 HTTP 连接池。** 生产超时/keep-alive 用 O(1) 定时器轮，替代 Windows 当前 1ms 等待切片（`rt_net_win.c:654-661`）；文件响应可用 `sendfile`/`splice` 或 `TransmitFile`；curl 场景用 multi 接口和 easy/连接池。来源：<https://man7.org/linux/man-pages/man2/sendfile.2.html>、<https://learn.microsoft.com/en-us/windows/win32/api/mswsock/nf-mswsock-transmitfile>、<https://curl.se/libcurl/c/libcurl-multi.html>。这些主要改善文件传输、长连接和尾延迟，不是 E3 小报文 RTT 的首要解。

## 5. 落地建议

### P0

1. **Win64 非阻塞 fd 快路径。** 改 `rt_net_win.c` 的 fd 状态表和 enter/leave 逻辑，使 net 拥有的 socket 一次进入非阻塞，vthread 内统一用现有等待函数模拟阻塞语义；显式 `set_nonblocking`、外部 close、超时和 fd 复用保持兼容，并提供 `PYADAMAS_NET_WIN_FASTIO=0` 回退。难度 M。风险是模式切换、EAGAIN、关闭竞态和跨 vthread 复用；预期先消除每 RTT 的重复 ioctl/线性查找，但收益需 syscall 计数和配对 benchmark 验证，粗估 E3 可到 4.5–6.0s，若对象分配同时优化可到 3.5–5.0s。
2. **E3 开销分解。** 用短脚本统计 ioctl、WSAPoll、send/recv、vthread 切换、bytes 分配和 FNV/求和耗时；同时验证 `bytes(list)` 与预构造/可变缓冲的差异。没有 profile 前，不把固定数字当成已测收益。难度 S/M。
3. **保留 M=1 口径和多核变体边界。** 报告/benchmark 说明当前 E3 是单核协作吞吐；若评估 M>1，应把共享 `sums` 改为每连接标量 channel 或每 M 局部聚合，避免把跨 M 堆对象竞争混入网络优化。难度 S（聚合）/L（运行时）。

### P1

1. **Win64 IOCP + accept 批处理 + 连接 slab。** 用重叠 I/O、预投递 `AcceptEx`、per-connection 接收/发送队列替代同步 socket 模式；POSIX 同步演进 epoll/kqueue，保留 poll 回退。难度 L。风险包括取消、超时、重叠 buffer 存活、关闭后复用和 vthread 栈上 C 帧的 GC 扫描。E3 若仍受 M=1 用户态处理限制，IOCP 单独难以达到 C++/Go 的 0.9–1.0s，预期是在 P0 上继续获得两位数百分比。
2. **M>1 网络扩展。** 完成 per-M poll、fd 归属、跨 M wakeup 和关闭协议；E3 按连接分散到 M，主线程归并结果。难度 L。理想情况下 E3 可进入约 1.0–1.8s，但这依赖多核、网络和用户态对象路径同时成立，属于未实测的架构估算。
3. **E2 批量校验/可写 buffer。** 若采样证明循环或 bytes 构造显著，增加原生 stride checksum、`bytearray`/`buffer` 发送或 `send_into`；README 已记录当前无 `bytearray`（`ultra-bench/README.md:162`）。难度 M，需处理 RC、切片视图和 native 调用期间的内存所有权。

### P2

1. HTTP 响应聚集写与 keep-alive 状态机优化；E4 已接近 C++，收益有限。
2. 定时器轮、`sendfile/TransmitFile`、curl CURLM/连接池；面向生产长连接和文件下载。
3. `stdlib/http` 连接池与超时路径对齐，避免每个请求重新建连；当前 E4 已复用连接，优先级低于 E3/E2 的可验证热点。

## 6. 验证与度量

实现后至少运行 `docs/design/net.md:204-226` 列出的 16 个 `net_*` 测试，重点覆盖短读/EOF、`shutdown`/close 顺序、超时、poll 竞态、`TCP_NODELAY`、`SO_REUSEADDR`、M=1/3/8 的 ping-pong、stream、receive buffer 和 M>1 压力；M>1 改造另跑并发、channel、vthread 与跨 M 唤醒测试。

性能实验保持 warmup 1、timed 5、min 口径；E2/E4 噪声高，建议至少 7 轮配对 A/B，并报告 median/min、CPU 时间、上下文切换和 socket 系统调用。验收上，E3 必须在同一 M=1 语义下可重复改善，E1/E4 不出现超出噪声的回退，E2 同时报告吞吐、校验结果和 CPU 时间；所有新后端均需独立开关和回退路径。

本轮为只读静态分析，未修改源码、未重新编译或运行基准；以上时间目标均为基于现有结果、代码路径和机器规格的估算，不是已验证承诺。
