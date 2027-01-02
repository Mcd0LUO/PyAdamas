# 04 · D 并发异步：串行并行度、通道搬移与伪原子分

> 按磁盘工作树只读分析；未重建、未跑整套基准。数字来自 `build/ultra-result.md`，除法/流量为标注的估算。

## 0. 汇总卡片

- 一句话根因：默认 `M=1` 时 D1/D6/D9 的 8 个 `go` 是同一 OS 线程上的协作式 vthread；D4/D9 有界通道又从 list 队头搬移元素，容量越大复制越多。
- 最大收益（估算）：D1 安全改标量结果回传并以 M8 运行，**4393.8→450–650ms，L**；D4 改环形缓冲，**1217.9→300–700ms，M**；D9 环形化 **2440.6→600–1200ms，M**，叠加 M8/批处理可更低但需实测。
- 现代模式（≤4）：分段局部槽/批量合并（OpenMP、LongAdder）；定长环形 MPMC 与批量取任务（Vyukov、Go）；每 M 队列/工作窃取（Go、ForkJoin）；parking lot/eventcount 与批量唤醒（parking_lot、WaitOnAddress/futex）。
- 优先级：P0 做 M8 安全结果通道、M1/M8 基准矩阵和 channel 环形化；P1 批量收发/水位唤醒、D9 任务批处理、切换热路径 profile；P2 窃取与 vthread 迁移、结构化取消、IOCP/epoll（主要利好 E 类）。

## 1. 结论摘要

1. **D1 不是每项原子操作，而是 M1 串行。** worker 循环只有局部 `s/i`，`out[k]` 仅结束写一次（`ultra-bench/pya/main.py:708-716`）；无让出点时一个 vthread 跑完整段。估算约 **1.83ns/迭代**。
2. **D4/D9 主要成本可能是队头 `memmove`。** 接收调用 `list_take_at(buf,0)`（`runtime/rt_vthread.c:1574-1594`），其实现移动 `len-1` 个 8 字节槽（`bootstrap/runtime_selfhost_async_finish.c:230-234`）。满缓冲稳态估算：D4 约 **20.5GB**、D9 约 **49.2GB** 复制量，等效约 16.8/20.2GB/s。
3. **D6 的 100 分不是真原子指令。** 源码是 `cnt[0]=cnt[0]+1`（`ultra-bench/pya/main.py:800-804`），未发现用户态 `atomic_inc`；RC 原子只用于引用计数（`docs/design/mn-concurrency.md:115-122`）。M1 下无切换，约 **4.70ns/次**。M8 共享 list 还违反 isolate 契约。
4. **D5 无缓冲握手约 511ns/轮，高于旧文档 150–300ns/轮，但差异不足 2 倍，不能断言确定回归。** 正常 M1 收发没有系统调用，主要是 channel 检查、等待链、状态保存和两次栈切换。
5. **M>1 是每 M 固定队列、轮询绑定，不是工作窃取。** Windows 用 `CreateThread`、SRWLOCK、`SleepConditionVariableSRW`（`runtime/rt_vthread.c:16-61,728-760,1137-1163`）；vthread 不迁移，且跨 M 只保证标量/channel/handle（`docs/design/mn-concurrency.md:20-23,124-132,185-199`）。

## 2. 现状与证据

| 用例 | Py | Go | C++ | 分 | 写法 |
|---|---:|---:|---:|---:|---|
| D1 | 4393.8ms | 470.3 | 253.2 | 5.8 | 8 worker×3 亿，末尾写 `out[k]` |
| D4 | 1217.9ms | 644.2 | 106.3 | 8.7 | cap1024，500 万 int |
| D5 | 511.2ms | 879.9 | 344.1 | 67.3 | 双 cap0 channel，100 万往返 |
| D6 | 112.7ms | 633.3 | 542.0 | 100.0 | 8 worker 共享 list[0] 自增 |
| D9 | 2440.6ms | 404.4 | 1117.7 | 16.6 | cap4096，300 万任务 |

基准未给 Py 子进程注入 `PYADAMAS_VT_M`（`run_ultra.py:43-47,154-158,183-189`），故默认按 **M=1** 解释；除非外层 shell 另设变量。D 类没走 `threading.Lock` 或 `queue.Queue`：`threading.Lock` 是布尔标志+1ms 轮询，`Queue` 是单线程队列和 sleep 等待（`stdlib/threading.py:1-24,33-54`；`stdlib/queue.py:1-13,88-144`）。`make_chan/send/recv/go/join` 分别降级到 `pa_chan_*`、`pa_vt_spawn/join`（`src/lower/vthread.py:26-62,128`）。

M1 只有主 OS 线程、调度栈和 `PyAdamasList` run queue；`go` 入队，阻塞或结束才切回调度器（`docs/design/vthread.md:6,12,21-23`；`rt_vthread.c:1118-1212,1285-1306`）。Win64 切换保存 rbx/rbp/rdi/rsi/r12-r15 和 xmm6-xmm15，栈用 `VirtualAlloc`+guard page（`rt_vthread.c:16-80`；`runtime/rt_vthread_switch.c:11-80`）。

M>1 时每 M 有队列和锁，空闲等待 condvar；`rq_push` 按 `home_m` 入队并 signal，`rq_pop` 取本 M 队头，vthread 固定 home（`rt_vthread.c:625-688,728-760`；`mn-concurrency.md:124-132`）。`pa_vt_join` 等 `finished` 而非仅死亡状态（`rt_vthread.c:1438` 起）。

channel 结构含 GC list、FIFO 等待链、cap、elem kind 和仅 M>1 使用的锁（`rt_vthread.c:236-250`）。M1 的 `CHAN_LOCK` 为空，但每次仍有 GC safepoint/写屏障分支、类型检查、链表操作和可能的栈切换。有界接收先搬队头，再把等待 sender 的值 append 并唤醒；满缓冲发送则把值挂在 VT 上阻塞（`rt_vthread.c:1541-1618`）。无缓冲且有 receiver 时直接交接（同段）。

D5 一轮为 main `send`→server `recv`→server `send`→main `recv`，通常两次切换（`main.py:775-797`）。旧文档的 150–300ns/轮是 10 万轮数据（`vthread.md:126`）；本次 511ns/轮不足 2 倍断言阈值，需 profile 才能定位。

D6 的 C++ 是 `std::atomic<uint64_t>`（`cpp/cases_d.cpp:111-123`），Go 是 `atomic.AddUint64`（`go/cases_d.go:78-95`）；Py 侧 M1 协作式执行且循环无让出点，所以没有跨核缓存行竞争，但这不是合法的 M8 原子实现。M8 下共享 list 的数据、长度、kind/bitmap、旧值 RC 和 GC barrier 都可能竞争；isolate 模式默认关闭，开启后会拒绝把 list 作为 `go` 参数（`mn-concurrency.md:22,100-105,185-191`）。D1/D9 的 `out` 也有同样问题，即使不同 worker 写不同下标。

## 3. 根因

1. **并行度缺失（D1/D6/D9）。** D1 总循环 24 亿次，估算串行 1.83ns/次；8 个 vthread 不是 8 个 OS 核。D6 的 2400 万次 list RMW 估算 4.70ns/次，且最终校验只在 join 后。若 M8 且结果传输合法，D1 墙钟粗估约 `4393.8/8` 量级；代码生成、跨 M 唤醒和 join 会影响实际值，**450–650ms 是估算，不是实测**。
2. **有界 channel 的 O(cap) 搬移（D4/D9）。** 满缓冲稳态下，D4 每次接收平均移动约 512.5 个槽（4.10KB），500 万次约 20.5GB；D9 平均约 2048.5 个槽（16.39KB），300 万次约 49.2GB。计算假设生产者持续阻塞、首批 append 后消费者连续排空；真实批次和缓存命中会改变带宽。D4/D9 的算术量相对较小，D9 每任务还有乘移异或，但不足以单独解释秒级差异。
3. **M1 握手税与 M>1 跨 M 税（D5/D9）。** D5 没有 cap0 搬移，成本在调度器、全局/TLS 状态、GC 分支和两次切换。M>1 时 D4/D5 还增加 per-channel SRW、条件变量、原子 RC、共享 handle 表和 owner 路由；紧密 ping-pong 未必因 M8 变快。
4. **无窃取和静态分片。** 当前固定 home、每 M 队列和轮转 spawn；D1/D9 任务数静态均分，短期不需要窃取，但细粒度/不均任务或阻塞型 worker 缺少动态再平衡。迁移 vthread 牵涉栈、TLS、GC root、RC owner 和 per-M heap，不能只搬 run queue。
5. **基准口径陷阱（D6）。** 当前 100 分混合了单线程、非原子 list 写和最终聚合。若严格保留逐次原子语义，M8 预计接近 C++/Go 的 **450–700ms**；只有改成每 worker 本地计数并在末尾合并，才可能显著降低，但这改变中间可见性，不能伪装成原 `atomic_inc` 语义。

## 4. 可借鉴模式

1. **分段槽/批量合并（OpenMP reduction、Java `LongAdder`）。** 高频共享写改为本地槽，最后归约；`LongAdder` 用 cell 分散 CAS。D1/D9 已有局部累加，但结果仍经共享 list；D6 可做本地计数+一次提交。vthread 固定 M 时，同 M 无切换的普通局部变量即可，不必先上线程本地存储。来源：<https://www.openmp.org/spec-html/5.0/openmpse29.html>、<https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/atomic/LongAdder.html>。
2. **定长环形 MPMC/批量出队（Vyukov、Go channel）。** head/tail 掩码和每槽序号消除队头 memmove；批量取任务摊薄锁与唤醒。M1 可先做带 GC 清零/RC 的环形 `PaChan`；M>1 再为 int/float/bool 标量做原子序号、独立缓存行和 parking。来源：<http://www.1024cores.net/home/lock-free-algorithms/queues/bounded-mpmc-queue>、<https://go.dev/src/runtime/chan.go>。
3. **本地队列+工作窃取（Go、ForkJoin）。** 每 P 本地队列，空时窃取半批；全局队列和网络轮询兜底。Py 已有 M 级队列，但 vthread 迁移受 isolate/GC/RC 约束；更现实的是先窃取标量任务批，而不是迁移完整栈。来源：<https://go.dev/src/runtime/proc.go>、<https://doi.org/10.1145/329366.329368>。
4. **parking lot/eventcount/唤醒合并（Rust parking_lot、WaitOnAddress、futex）。** 等待者按地址哈希挂起，唤醒时可移到锁队列；Windows 可对 1/2/4/8 字节状态用 `WaitOnAddress/WakeByAddress*`，Linux 用 futex。D4/D9 更适合低/高水位批量唤醒，D5 仍需精确单唤醒。M1 快路径必须保持无系统调用。来源：<https://crates.io/crates/parking-lot>、<https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-waitonaddress>、<https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-wakebyaddresssingle>、<https://man7.org/linux/man-pages/man2/futex.2.html>。

结构化并发可作为 P2：Python TaskGroup 的父等待/异常取消树对应未来 worker pool；现有 asyncio 有 taskgroup 原语，但裸 `go` 仍靠 handle/join/drain（<https://docs.python.org/3/library/asyncio-task.html#task-groups>；`docs/design/vthread.md:62-66`）。IOCP/epoll 主要利好 E 网络用例；当前 Win fd 路径是 `WSAPoll`（`rt_vthread.c:63-67`），不是本批 D 类首要瓶颈。

## 5. 落地方案

- **P0-A：M8 安全结果回传与基准矩阵，L。** D1/D9 用每 worker 标量 channel 或受支持固定槽替代共享 `out`；D6 若保留原子语义则新增 atomic 类型/内建，若允许聚合则新增 local-combiner variant。`run_ultra.py` 按用例注入 M/isolate，保留 M1 原始分。风险是不能把 M8 数据竞争当加速；D6 批量合并需明确语义变化。预期 D1 **450–650ms**，D9 叠加队列优化约 **300–700ms**（均为估算）。
- **P0-B：channel 环形化，M。** 改 `PaChan`（`rt_vthread.c:236-250`）和 `pa_chan_new/send/recv`（`:1521-1618`），用 head/tail/mask；cap0 直接交接不变。heap 元素取出后清零旧槽并 RC dec/GC barrier，发送保留写屏障和所有权转移；若复用 list，GC 长度/容量必须同步。预期 D4 **300–700ms**、D9 仅 M1 约 **600–1200ms**。
- **P1-A：批量任务和水位唤醒，M。** 增加 `recv_batch/try_recv_batch` 或显式任务批；生产者在高水位、消费者取满一批时唤醒。需处理关闭、超时、剩余元素、FIFO 和异常；M1 已有按批调度的偶然收益，实测后再决定。
- **P1-B：D6 双版本，M。** 真原子版在 M>1 用 `__atomic_fetch_add`，M1 可保留普通加法；本地合并版仅用于最终计数。不要把后者分数称作原逐次原子优化。真原子预计 **450–700ms**，本地合并理论可到数十 ms，但需实测且语义不同。
- **P1/P2：调度与取消。** 先 profile 再优化 `vt_save/load_globals`、临时栈、channel 检查；M>1 再评估 eventcount、有界自旋和跨 M 唤醒。工作窃取/迁移、结构化取消、IOCP 属于 L/P2，不应阻塞队列和并行度修复。所有方案均保持 AOT、无 JIT、可独立回退。

## 6. 验证与度量

正确性复用 `tests/run/vt_isolate_ok.py`、`vt_isolate_runtime_guard.py`、`tests/fail/vt_isolate_heap_go.py`、`vt_isolate_chan_str.py`；M>1 TSan 形态见 `mn-concurrency.md:38-49`。channel 覆盖 cap=0/1/2/1024/4096、空满、多生产者消费者、FIFO、阻塞唤醒、关闭、GC/RC 和异常。golden：D1 `9858655823707583488`、D4 `13194531880828694304`、D5 `1000000`、D6 `24000000`、D9 `9913527156335870915`。

性能分别测 M=1/2/4/8、isolate 开关、固定核、warmup+5 轮；D4/D9 扫描 cap=0/1/64/1024/4096/8192，验证耗时不再随 cap 近似线性。D5 做 10 万/100 万轮和同机 A/B；`PYADAMAS_VT_STATS=1` 可看 M/crossM（`mn-concurrency.md:90`）。不足 2 倍的改进只报噪声内，不用估算冒充实测。

## 7. 优先级

1. **最小第一步：** 环形 channel + GC/RC/FIFO 回归；不依赖跨 M heap 迁移，可独立回退，直接针对 D4/D9 的确定性内存搬移。
2. **并行度与口径：** D1/D9 结果通道化、M8 矩阵；D6 分开“逐次原子”和“本地合并”，避免用非法共享 list 的 M8 结果或 M1 伪原子分误导。
3. **放大收益：** 批量收发、水位唤醒、任务批处理和 profile 驱动的 M1 切换优化。
4. **长期项：** 工作窃取/vthread 迁移、结构化取消树、IOCP/epoll；当前不作为 D 类首要投入。
