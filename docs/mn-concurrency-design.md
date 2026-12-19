# 真 M:N 并发 —— 尝试路线（0.737 设计；R18 已落地：无 GIL）

> 状态：**设计与阶段记录**。§1–§P2 中出现的 GIL 方案是 R18 之前的历史设计；当前实现见文末「R18：GIL 彻底移除」——M=1 为默认协作调度，M>1 为 per-M 堆无 GIL 并发（Linux 与 Win64 均支持）。

> **R18 状态（2026-12-10）**：GIL 已**彻底删除**，代码里不再有 GIL 概念。支持矩阵只有两种：
> **M=1**（单线程协作调度，零锁原路径不变）与 **M>1**（per-M 堆 + 无 GIL 并发；
> `PYADAMAS_VT_M>1` 强制 per-M 堆，`PYADAMAS_HEAP_PER_M=0` 与之组合直接报错退出）。
> `PYADAMAS_VT_NO_GIL` / `PYADAMAS_VT_SPIN_GIL` 已从运行时删除（registry 记 `stale` 留档）。
> 本文 §1–§P2 各步中出现的 GIL 字样均是 R18 之前的历史设计/压测记录，不再代表当前实现；
> 当前实现见文末「R18：GIL 彻底移除」。

## 1. 现状与约束（实测盘点）

- vthread 调度器：单 OS 线程、专用调度器栈（libco 式）、run queue 是 `PyAdamasList`、
  timer/fd poll 集都是**单线程静态数组**，零锁。
- RC/GC/分配器：全部状态是**全局静态**。`runtime/` 盘点（2026-11-29，脚本按
  `^static` 全局与 `pa_*` 全局变量统计）：**265 个可变全局**，其中
  `rt_core.c` **123 个**（分配器池、GC 标记/增量状态、defer 缓冲、roots、temp 栈、
  计数器…），其余分布在 `rt_list`(18)/`rt_diag`(17)/`rt_personality`(16)/`rt_vthread`(15)/
  `rt_exc`(13)/`rt_eh`(11)/`rt_cpy`(11) 等。
- 生成代码对运行时是**直接调用**（RtFn → `pa_*` 符号），没有线程分派层；
  加锁不能靠「外面包一层」，必须落在运行期实现里。
- 结论：**真 CPU 并行 = 每 M 一份堆状态**（或 123 个全局全部原子化），这是本目标最大的
  一块工程量；先做 GIL 形态拿到「多 OS 线程调度 + I/O 并发」，再按 per-M 堆路线推进。

## 1.5 P1 进度（0.740）

`runtime/rt_vthread.c` 的调度器状态已拆成 `PaVtM`（每 M 一份：current / sched /
rq / timers / id），代码里通过宏 `vt_current/vt_sched/vt_rq/vt_timers` 访问；
本轮只有 M0 实例，M=1 语义与性能零变化（套件 606/difftest 549 全绿）。
下一步才是把 `vt_m` 变 `__thread`、加 GIL/condvar 与 worker pthread——
**注意**：纯 GIL 路线只带来 I/O 并发、没有 CPU 并行（评估见 §2 表 A），
真正目标是 §2 的表 B（per-M 隔离堆）。

### P1.a 进度（0.749）：线程骨架已落地

- `PYADAMAS_VT_M=N`（1–8，默认 1）：`vt_ensure` 起 N-1 个 worker M，各自建独立
  调度器上下文（并入 `vt_all`）后空转待命；`pa_vt_shutdown` 广播 stop 并 join。
- 调度器状态改 TLS 感知（`_Thread_local PaVtM*`，M0 仍静态实例），新增全局 GIL
  （pthread mutex/condvar）与 worker 就绪/退出协议；**M=1 所有新分支不执行**。
- 闸门 `mn_skeleton`：`PYADAMAS_VT_M=3` 起 3 线程、输出与 M=1 逐字节一致。
- 下一步（P1.b）：共享 run queue + 执行期间持 GIL、`vt_block` 放锁、worker 调度循环；
  再之后才是 P2 per-M 堆。
### P1.b 实施清单（下一轮）

1. **GIL 不变量**：M>1 时，vthread 执行用户代码期间持有 `vt_gil`；`pa_vt_spawn`/`join`/`sleep`/`chan`/`wait_fd` 都在持锁下改调度结构。M=1 时 `gil_lock/unlock` 是空操作，零变化。
2. **切换放锁**：`vt_block`/`vt_finish` 保存全局水位后 `gil_unlock()` 再 `vt_do_swap` 到本 M 调度器；调度器切回 vthread 前 `gil_lock()`。任一时刻只有一个 M 在跑用户代码。
3. **调度循环**：入口取锁；全局 run queue 用 `vt_q_lock` 保护，`rq_push` 广播 `vt_q_cond`。无活时按需处理本 M 定时器（到期 push 回全局队列）、M0 处理全局 poll 集（fd 等待），否则 `pthread_cond_timedwait` 空转（2ms）等待；M>1 不再 panic 死锁检测。
4. **poll 归属**：fd 等待集仍全局一份，只有 M0 的调度循环调用 `vt_poll_ready`；为免与正在执行的 M 竞争 poll 数组，M0 持 GIL 轮询且单次等待上限 2ms，其它 M 有间隙推进。
5. **shutdown**：root drain 后置 `vt_stop`、广播两个条件变量、释放 GIL 再 `pthread_join` worker。
6. **验收**：M=1 套件/difftest 逐位不变；`PYADAMAS_VT_M=2/4` 下 vthread/sleep/chan/net 混合用例输出与 M=1 一致（可排序后比较）且无死锁；`mn_skeleton` 断言线程数；新增 `PYADAMAS_VT_TRACE=1` 打印执行过 vthread 的 M id，gate 断言出现 ≥2 个 M。

## 2. 两条路线对比

| | A. GIL 形态（先做） | B. per-M 隔离堆（后做） |
|---|---|---|
| 线程安全 | 一个全局锁保护所有 VM 状态，任意时刻只有一个 M 执行 pyadamas 代码 | 每 M 独立 RC/GC/池/temp 栈；跨 M 只允许标量/共享通道 |
| CPU 并行 | 无（仅 I/O 并发与调度重叠） | 有（vthread 钉在 M 上，各自堆内运行） |
| 改动面 | 调度器 ~300 行 + 阻塞放锁点（sleep/chan/join/fd/net） | `rt_core` 等 265 个全局 TLS 化 + 根扫描/异常上下文 per-M + 跨 M 原语 |
| 风险 | 低（锁序简单；套件可全绿） | 高（GC/RC 跨栈、roots、池、异常状态都要 per-M） |
| 可验证 | 线程数/调度分布、M 线程上的 I/O 并发测试 | CPU 密集型 vthread 的加速比、跨 M 通道正确性 |

## 3. 阶段计划

### P1（下一轮）GIL 骨架

1. `PYADAMAS_VT_M=N`（默认 1）：启动时创建 N-1 个 worker pthread，各自有独立
   `PaVt` 调度器上下文（复用 `vt_sched_ensure` 的形态，per-M 保存）。
2. 全局 `vt_g_lock`（mutex）+ `vt_g_cond`（condvar）：run queue、timer 链、chan 等待队列、
   joinq、fd poll 集全部在持锁下访问；vthread 执行期间持锁，`vt_block` 放锁并等待，
   被唤醒后重新抢锁再 resume。**任意时刻只有一个 M 跑用户代码**（与 M=1 语义一致）。
3. fd 等待集中到 M0 的事件循环：M0 在无锁窗口 `poll(fds, timeout)`，就绪后抢锁把等待
   vthread 推入 run queue；worker M 用 condvar 等 run queue 非空。
4. 验收：`PYADAMAS_VT_M=4` 下 8 个 vthread 在 socketpair/TCP 上 ping-pong、sleep/chan 混用，
   输出与 M=1 逐字一致；进程线程数 = N（用 `/proc/self/task` 或新运行期 API 断言）；
   套件 606 + difftest 549 + ASan 单用例全绿；M=1 时零行为/零性能变化。

### P2 per-M 堆（CPU 并行）

> **0.854 澄清**：P2 **不做全局停世界（stop-the-world）**。每个 M 的堆互相隔离后，GC 只需要
> 暂停**正在收集的那个 M**（它自己的栈/寄存器/vthread 帧作根），其它 M 继续跑用户代码。
> 这是 BEAM/Erlang 的 per-process GC 模型。只有到 P3（共享堆）才需要并发标记 + 短暂停
> （Go 式 mark setup/termination，亚毫秒）或读屏障方案，仍不是「全量 STW」。

1. `PA_MT` 编译模式：`rt_core` 的分配器池/GC 状态/roots/temp 栈/计数器改 `__thread`
   （约 123 个，按用途分组逐块迁，每块迁移都跑全量套件确认 M=1 零变化）。
2. 异常/vthread 上下文（`rt_exc`/`rt_eh`/`rt_vthread` 的 ~30 个全局）同样 per-M；
   `pa_gc_add_roots` 支持 per-M 根表。
3. vthread 创建时钉在某个 M（spawn 时选 M；不迁移，避免跨堆引用）；
   `go` 出来的 vthread 在自己的 M 上跑；join 跨 M 用 condvar + 标量结果。
4. 跨 M 只允许：int/float/bool 参数与返回值、int-only channel（per-M 无锁队列或
   小锁）。堆对象跨 M 传入 = 编译期/运行期明确拒绝（先例：M=1 的引用纪律不变）。
5. 验收：4 M × 每 M 8 个 CPU 密集 vthread（纯 int 计算，结果经 int channel 汇总），
   墙钟相对 M=1 有近似线性收益；M=1 全套件零差异。

### P3 共享堆 + 原子化（只有 P2 收益不足才做）

`rt_core` 的 123 个全局改为原子/锁（池用 per-M 缓存 + 全局锁兜底），跨 M 堆引用合法化。
GC 走**并发标记 + 写屏障**，只有根快照/标记终止需要**短暂停**（Go 式：所有 M 在 safepoint
停亚毫秒级，不是全量 STW）；更激进的是读屏障（ZGC 式，全程不停）。工作量最大，
作为「真的跟 Go 一样」的可选项。

## 4. 关键正确性点

1. **GC 与暂停**：P1 由 GIL 天然保证「同一时刻只有一个 M 跑用户代码」，收集在持锁的 M 上完成；
   P2（隔离堆）**只暂停本 M**，根是本 M 的栈/寄存器/vthread 帧，不需要其它 M 配合；
   P3（共享堆）才需要 safepoint 协议做**短暂停**（根快照/标记终止）或读屏障。
2. **挂起栈扫描**：现有 `vt_all` 帧链扫描按 VT 走；per-M 后每 M 的 roots 要包含自己的
   `vt_current/vt_rq/vt_all`，全局注册（`pa_gc_add_roots` 需线程安全登记）。
3. **栈池**：`vt_stack_pool` 跨 M 复用要加锁（P1 持锁下天然安全；P2 每 M 独立池）。
4. **temp 栈**：当前是每 vthread 一份指针（`temp_stack/temp_len`），由切换 save/load；
   P2 下保持 per-vthread 即可，无需 per-M。
5. **信号/退出**：`pa_vt_shutdown` 的 drain 语义在 M>1 时要定义「所有 M 的 run queue 都空」；
   P1 先取「M 全部 join 后退出」的保守语义。

## 5. 验证与度量

- M=1：套件 606 / difftest 549 / ASan / 基准必须逐位不变（P1 的硬门槛）。
- M>1：新增 `tests/run/mn_*.py`（仅 M>1 生效；M=1 下等价输出），用 `PYADAMAS_VT_M` 门控；
- 线程数断言：新增运行期入口 `pa_vt_m_count()`（或 `sys` 私有属性）暴露实际 M 数；
- CPU 并行收益（P2）：`quickbench.sh` + 手写 int 计算基准，报告 M=1/2/4 墙钟；
- 数据竞争：P1 用 TSan 构建跑 `mn_*`（GIL 下应无报告）；P2 再评。

### P1.b 落地（0.763）

- GIL 归属与切换放锁、全局 run queue（`vt_g_rq` + `vt_q_lock` + `vt_q_cond`）、worker 调度循环、root 钉 M0、shutdown join 全部落地；M=1 全路径零变化。
- 验收：M=3 下 mn_threads/net_vthread/net_udp_vthread 输出与 M=1 逐字节一致；`PYADAMAS_VT_TRACE=1` 可见 M0/M1/M2 都执行过 vthread。
- 下一步（P2）：per-M 隔离堆（`rt_core` 等全局 TLS 化 + 跨 M 只允许标量与 int channel），才能真正拿到 CPU 并行；当前 GIL 形态只提供多 OS 线程调度与 I/O/阻塞重叠。

### P1.b 加固（0.764）

- `vt_busy` 原子计数（只计非 root vthread）+ 各 M 定时器空 + 全局 rq 空，作为 `VT_WAIT_DRAIN` 的完成条件；
- M>1 空闲路径也要接 drain（否则 root 等 drain 时调度循环空转）；
- 遗留：`228_vthread_drain` 在 M>1 退出时多一次 trampoline 下溢告警——疑似死 vthread 的 rq 残留被重复 resume，下一轮定位。

### P1.b 修复（0.765）

- drain 的 direct-resume 只允许 M0（`VTM == &vt_m0`）：否则任一空闲 M 会把 root 搬走，root 与 M0 调度器状态/主栈串台；
- worker 在 stop 时改 `pthread_exit(NULL)`：`vt_sched_loop` 返回会 ret 进栈顶的 underflow 哨兵；
- `gate_mn` 纳入 `228_vthread_drain`，M=3 下四个用例逐字节一致。

### 压力与 ASan（0.766）

- `tests/run/mn_stress.py`：channel/ sleep/ churn 混合压力，M=1/3/8 输出逐字节一致，纳入 `gate_mn`；
- ASan 构建强制 M=1：worker 栈的 ASan 纤维注解（start/finish switch）尚未接，先保证 ASan 可用；补齐后再放开 M>1 ASan。

### 已知缺陷（0.767）：M=8 偶发 stack smashing

- `PYADAMAS_VT_M=8` 循环跑 `mn_stress` 约 3–5% 概率 `*** stack smashing detected ***`（M=3 未复现）；
- 复现脚本 `tools/mn_stress_loop.sh 30 8`；failure 输出保留在 `/tmp/mn_stress_loop/fail*.out`；
- 待查方向：worker `pthread_exit` 与调度器栈/栈池交互、跨 M 复用 `vt_stack_pool`、多 M 退出水位恢复顺序；
- 在修好前 `gate_mn` 固定 M=3，M=8 走专项脚本。

### 稳定性（0.777 长跑）

- 默认 M=8：`mn_stress` 连续 **300 次 0 失败**（0.776 修复后）；
- 诊断模式 `PYADAMAS_VT_NOPOOL=1`：200 次 1 次失败（非正式路径，保留作定位工具）；
- 结论：P1.b（GIL + 全局 run queue + worker 执行 vthread）默认路径已可用于后续 P2；剩余极低频问题记录在案。

### P2 启动数据（0.786 实测盘点）

| 文件 | `static` 声明行数（含函数） |
|---|---|
| `runtime/rt_core.c` | 213 |
| `runtime/rt_vthread.c` | 71 |
| `runtime/rt_list.c` | 46 |
| `runtime/rt_str.c` | 38 |
| `runtime/rt_exc.c` | 15 |
| `runtime/rt_eh.c` | 7 |

`rt_core.c` 里可变全局的类型分布：`int64_t` 45、`int` 30、`size_t` 17、指针/RC 12+（含 3 个已是 `__thread` 的变量、3 个 leaf page 池全局）。
P2 建议顺序（每步以「套件 616 + difftest 559 + mn_skeleton(M=3/M=8) 全绿」为门槛）：

1. 只读/诊断类（`rt_diag` 计数器）→ TLS；
2. temp 栈/RC 内联路径所需全局（`temp_len/temp_cap/temp_stack`，生成代码直接引用）→ 先经「每 M 上下文指针」间接化，再 TLS；
3. GC 标记/增量状态、池（`leaf page`/`list inline`）→ **per-M**（隔离堆下每 M 自己收集，同堆对象不跨 M，索引也不必共享）+ per-M 池缓存；
4. 根表/异常上下文 → per-M 注册；最后才允许 vthread 钉 M 跑 CPU 并行。

### P2 第 1 步白名单（0.787 实测）

`rt_diag.c` 的全局里，**只有 `pa_diag_rc_on` 被生成代码直接引用**（backend 2 个文件），
其余（`pa_diag_temp`/`pa_diag_rc_alloc`/`pa_diag_rc_free`/`pa_diag_check_use`/`pa_diag_snapshot`/
`pa_debug_lookup_pc`/`pa_exc_trace_*`）只被运行期 C 使用，可安全 TLS 化。
第 1 步范围：先 TLS 化这 8 个；`pa_diag_rc_on` 走「每 M 上下文指针间接化」之后再动（与 temp 栈同批）。

### P2 第 2 步修正（0.794 实测）

对 `temp_len`/`temp_cap`/`temp_stack`/`pa_diag_rc_on`/`pa_gc_phase_fast` 在 `src/backend`、`src/lower`
做引用盘点：生成代码引用**只集中在** `backend/call_rc.cpp`（temp_len 10 处、temp_cap 1、temp_stack 2、
pa_diag_rc_on 1、pa_gc_phase_fast 1）与 `backend/inline_containers.cpp`（pa_diag_rc_on 2）。

结论：temp 栈全局本来就在 `vt_save_globals/vt_load_globals` 里**按 vthread 保存/恢复**；P1 的 GIL
保证同一时刻只有一个 M 跑用户代码，所以它们现在语义正确。P2 真正需要的不是「间接化 temp 栈」，
而是：
1. 让 GC/池状态（`rt_core.c` 的那批全局）per-M 化（隔离堆下收集只在**本 M** 发生，不停其它 M）；
2. 移除 GIL（或改成可并发执行段）；
3. 那时才需要把 codegen 对上述 5 个符号的访问改成「当前 M 上下文」寻址（共 16 处，集中在两个文件）。

### P2 第 3 步进展（0.829）

- `rt_core.c` 的 free-list 池（`list_pool`/`list_pool_count`、`dict_pool`/`dict_pool_count`/`dict_last_got`、
  `float_box_pool`/`float_box_pool_count`）已 TLS 化：每 M 各自复用，GIL 下语义不变；
- 验证：套件 618-0 + 全量 ASan 618 例零报告；M=8 mn_stress 40 次无失败；
- 下一步：GC 标记/增量状态与 leaf page 池按「**per-M**（隔离堆内自收集）+ per-M 缓存」推进；不引入全局停世界。


- 0.831：`gc_defer_buf`/`gc_defer_len`（增量标记期间的 deferred free 缓冲）TLS 化；
  标记在 GIL 下由单 M 执行，缓冲随执行线程走语义不变；全量 ASan 618 例零报告。

- 0.832：`gc_incr_calls`/`gc_incr_objs`/`gc_incr_ms`（增量 GC 统计计数器）TLS 化；
  只在标记内自增并在同线程汇报；M>1 时 `pa_alloc_stats` 只统计执行收集的 M（诊断口径）。

- 0.833：`stat_rc_*` / `stat_gc_*` / `stat_take_*` 共 14 个统计计数器 TLS 化；
  只计数不参与 GC 判定，M=1 不变；M>1 时 `pa_alloc_stats` 只反映执行线程。

- 0.834：保守扫描统计（`gc_cons_*` ×4）与 `pa_dbg_mode_cache` TLS 化；
  保守扫描在单次收集内完成（无 vthread 挂起点），语义不变。

- **0.838 修正**：`rt_diag` 的 14MB 诊断表（`diag_tab`/`diag_exc`）**不能**直接做成 `__thread` 数组——
  静态 TLS 块在启动时被清零，binary_trees +39% instructions；改为每线程惰性 `calloc` 后回到基线。
  结论：P2 的「每 M 状态」要区分**常驻大表**（惰性分配）与**小计数器**（可直接 TLS）。

### P2 基线度量（0.850，工具 `tools/mn_cpu_scaling.sh`）

P1.b（GIL）下的真实并行度基线，8 个 vthread、每配置 3 次取最小（本机，2026-11-29）：

| M | CPU-bound（8×spin 4M） | sleep-bound（8×sleep(50ms)） |
|---|---|---|
| 1 | 82 ms | 61 ms |
| 2 | 72 ms | 65 ms |
| 4 | 80 ms | 62 ms |
| 8 | 70 ms | 66 ms |

结论（也是 P2 的动机）：

- **CPU-bound 完全不随 M 扩展**（82→70ms，在噪声带内，远低于 2×/4×/8×）——GIL 把用户代码串行化；
- **sleep-bound 在 M=1 就已重叠**（8 个 50ms 睡眠共 ~61ms）——vthread 定时器协作已拿到，M 不改善；
- 所以「M>1」当前只买到「多个 OS 线程 + 阻塞重叠」的骨架，真正 CPU 并行必须走 P2（per-M 堆 +
  停世界 GC + 去 GIL）；P3（共享堆原子化）是备选。

顺带盘点（未改动，记录待 P2 处理）：调度器**空闲分支**已释放 GIL 后再 `poll/nanosleep`（`vt_sched_loop`
的 `if (!next)` 之前那段），但**所有 vthread 都阻塞在 fd 上**时走的 `if (!next)` 分支里
`vt_poll_ready(wait_ms)` 仍**持 GIL 执行 `poll()`**；0.850 试过「poll 前放 GIL + 只让 M0 轮询」的补丁，
但缺少能稳定复现的判定性负载（现有测试的 fd 等待太短），**未验证即回退**，留给 P2 的 safepoint 协议一起做。

### P2 第 4 步进展（0.851）：剩余 per-M 分配缓存 TLS 化

- `rt_core.c` 本轮 TLS 化（均为**只被记录/使用线程读写**、无生成代码引用；grep `src/` 零引用确认）：
  - 字符串 freelist：`str_pool[STR_POOL_CLASSES]` / `str_pool_count[]`；
  - list 内联 4 槽块池：`pa_list_inline4_pool` / `_count`；
  - RC 索引诊断计数 12 组（`ist_*`，含 `ist_probe_hist[9]`、`ist_min_page`）；
  - leaf page 缓存：`leaf_page_cache` / `leaf_page_cache_count`（**索引表 `leaf_page_tab` 仍全局**：
    索引本身是共享结构，P2 隔离堆落地后按 M 分片/per-M）；
  - GC 诊断统计 12 组（`gc_stat_*`，与 0.833 的 `stat_*` 同口径：M>1 时只反映执行收集的 M）。
- 验证：默认闸门 `--quick` 全 PASS（suite 620-0、difftest 563-0、win64/avx512/mn）；全量 ASan **620 ran ok /
  0 报告**；`PYADAMAS_VT_M=8` `mn_stress` **40/40 无失败**；`--perf` 基线 **warn=0 fail=0**（M=1 指令数不变）。
- 仍待 P2 后续：`pa_list_inline_pool`/`temp_*`/`pa_gc_phase_fast` 等 **被生成代码直接引用**的全局（backend
  2 个文件共 16 处）需要「每 M 上下文指针」间接化；`young_buf`/`old_bytes`/`gc_incr_*`/`leaf_page_tab`/
  `rc_page_tab`/`gc_work_buf` 等 GC 核心状态在 P2 里逐步 per-M 化（隔离堆下各 M 独立收集，不需要全局停世界）；最后才去 GIL。

### P2 第 5 步进展（0.852）：temp 栈 TLS 化 + codegen TLS 访问

temp 栈是「执行中 vthread」的状态；P1 由 GIL 保证同一时刻只有一个 M 跑用户代码。本轮把它从
全局变量改成每 M 一份：

- 运行时：`void** temp_stack; int64_t temp_len, temp_cap;` → `PA_TEMP_TLS`（Linux = `__thread`；
  **Win32 仍是普通全局**——mingw/COFF 的 TLS 模型不同，且 Windows 运行期不支持 vthread，
  生成代码仍按 `%rip` 访问）。`vt_save_globals/vt_load_globals` 继续按 vthread 搬进搬出，语义不变。
- 生成代码：`backend/call_rc.cpp` 里 11 处 `temp_len/temp_cap/temp_stack(%rip)` 改成 **SysV
  x86-64 initial-exec TLS 访问** `%fs:temp_len@tpoff`（一条指令、无额外 load/call；实测 gcc 默认
  PIE 下可链接）；Win64 目标走原 `%rip` 分支，win64 闸门 asm 不变。
- 顺带修复：`tools/build_win64_rt.sh` 原来只按 `.c` 时间戳跳过编译，**头文件变化不会重编** →
  陈旧对象带旧声明，和 Linux 侧 TLS 声明混用会 mingw undefined reference（本轮实测踩到）。
  现在把 `runtime/**/*.h` 的最新时间也算进依赖。
- 其它 codegen 直接引用的全局（`pa_ptag_len/pa_ptag_in`、`pa_frame_top`、`pa_list_inline_pool*`、
  `pa_diag_rc_on`、`pa_gc_phase_fast`、`pa_rc_stats_on_fast`、`pa_gc_incr_mark_fast`、`gc_need_check`）
  仍为全局，下一批处理。

验证：默认闸门 `--quick` **全 PASS**（suite 620-0、difftest 563-0、win64/wine 12 例、mn_skeleton）；
`--perf` 基线 **warn=0 fail=0**（M=1 指令数不变）；`PYADAMAS_VT_M=8` `mn_stress` **40/40**；
全量 ASan **620 ran ok / 0 报告**。

### P2 第 6 步进展（0.853）：异常帧顶与 list 内联池 TLS 化

又一批 codegen 直接引用的 per-M 全局改成 `PA_MT_TLS`（Linux `__thread`；Win32 仍普通全局，
生成代码按 `%rip`，win64 闸门不变）：

- `pa_frame_top`（异常帧链顶，`rt_exc.c` 定义）：每 M 一份；`vt_save_globals/vt_load_globals`
  本来就按 vthread 保存/恢复它，语义不变。生成代码 3 处（`block.cpp` 2、`regalloc.cpp` 1）改走
  `tls_sym()` → `%fs:pa_frame_top@tpoff`；
- `pa_list_inline_pool` / `pa_list_inline_pool_count`（list 内联头块 freelist）：每 M 各自的缓存；
  生成代码 3 处（`inline_containers.cpp`）改走 TLS；
- `tls_sym()` 提升为 backend 公共助手（`backend/impl.h` 声明、`backend/call_rc.cpp` 定义）：
  SysV → `%fs:sym@tpoff`，Win64 → 原 `sym(%rip)`。

两个坑（都已修）：
1. `PA_MT_TLS` 宏必须在头文件里**先于第一次使用**定义（inline pool 的 extern 在 515 行、宏原本在 816 行，
   Win64 构建先炸）；
2. `tls_sym` 定义必须放在 `namespace pyadamas` 内（第一次放在 include 之后、namespace 外，
   链接期 `undefined reference to pyadamas::tls_sym`）。

验证：`checkall --quick` **全 PASS**（suite 620-0、difftest 563-0、win64+COFF+PE32+/wine 12 例、mn_skeleton）；
`--perf` **warn=0 fail=0**；M=8 `mn_stress` **40/40**；全量 ASan **620 ran ok / 0 报告**。

### P2 第 7 步进展（0.855）：类型标签侧信道 TLS 化

`pa_ptag_in` / `pa_ptag_len` 是 **P3 shadow tag 的调用侧信道**：调用方把 tag 数组指针/字数写进这两个
全局，被调函数序言读走并清零（`call.cpp`/`call_inst.cpp`/`call_abi.cpp`/`tag.cpp` 等 7 个后端文件，
共 31 处生成代码引用）。写入与读取发生在同一次调用、同一个 M 上（中间没有 vthread 切换），
所以做成每 M 一份是安全的：

- 运行时：`pa_ptag_in`/`pa_ptag_len`（`rt_any.c` 定义）→ `PA_MT_TLS`；
- 生成代码：31 处全部改走 `tls_sym()`（SysV `%fs:...@tpoff`；Win64 仍 `%rip`，闸门 asm 不变）；
- 验证（type_tags 相关）：`isinstance_dynamic`/`isinstance_neg_branch`/`narrow_walrus_isinstance`
  `ran ok`；`PYADAMAS_TYPE_TAGS=1` 生成汇编可见 `movq $0, %fs:pa_ptag_in@tpoff`。

**剩余仍是全局的 codegen 引用**（本轮**不** TLS 化，理由记录在案）：

- `pa_diag_rc_on` / `pa_rc_stats_on_fast` / `pa_gc_incr_mark_fast` / `gc_need_check`：启动期环境开关或
  全局 GC 相位常量，改成 TLS 需要在每个 worker 线程初始化并跨 M 传播，**等 per-M GC 状态一起做**；
- `pa_gc_phase_fast`：GC 期间由执行的 M 切换；P2 隔离堆下每 M 各自收集时才需要 per-M（与 GC 核心
  状态同批）；目前保持全局（GIL 保证同一时刻只有一个 M 在切换/读它）。

验证：`checkall --quick` **全 PASS**（suite 620-0、difftest 563-0、win64/wine、mn_skeleton）；`--perf`
**warn=0 fail=0**；M=8 `mn_stress` **40/40**；全量 ASan **620 ran ok / 0 报告**。

### P2 第 8 步进展（0.856）：vthread 钉 M（不迁移）

P2 隔离堆的前置条件：vthread 的根（栈/寄存器/异常帧）必须始终落在**同一个 M** 上，否则堆隔离
会被「根随 vthread 迁移」破坏。本轮把调度器改成**按 home M 过滤**：

- `PaVt` 新增 `home_m`：spawn 时按 `vt_next_home++ % vt_nm` 轮转分配（root 固定 M0）；
- `rq_pop` 只取 `home_m == VTM->id` 的条目（root 条目只由 M0 取）；队列仍是一个全局队列 + 一把锁，
  按 home 过滤，未命中的条目留给各自的 M（后续可换成 per-M 队列进一步降锁竞争）；
- `PYADAMAS_VT_TRACE=1` 的 trace 行追加 `home=N`；M=1 路径**逐字节不变**（`vt_nm<=1` 分支照旧）。

实测（M=8 `mn_stress`，trace 2936 行）：**0 条 M 与 home 不一致**，8 个 M 都有任务
（M0 691 / M1 353 / M2 302 / M3 321 / M4 302 / M5 334 / M6 302 / M7 331 行）。

验证：`checkall --quick` **全 PASS**（suite 620-0、difftest 563-0、win64/wine、mn_skeleton M=3/M=8 输出
与 M=1 一致）；`--perf` **warn=0 fail=0**（M=1 路径不变）；M=8 `mn_stress` **40/40**；全量 ASan
**620 ran ok / 0 报告**。

### P2 第 9 步进展（0.858）：per-M run queue + 条件变量唤醒

0.856 钉 M 之后，vthread 只会由 home M 执行；本轮把全局队列（按 home 过滤）换成**每个 M 自己的
run queue**：

- `vt_m_rq[M]`（M≤8）各自一把全局锁保护（`vt_q_lock`），每个队列都注册进 GC 根表；
- `rq_push` 只进 `vthread->home_m` 的队列，`rq_pop` 只出本 M 的队列（不再有跨 M 扫描/过滤）；
- `rq_len()` 求和（drain 判定用），`rq_discard()` 只在 home 队列里摘除；
- M=1 路径仍走原来的 `vt_rq`，逐字节不变。

**踩到的性能坑（关键）**：换成 per-M 队列后 `mn_skeleton` 从 2.0s 变成 **7.7s**——原因是空闲 M 只靠
2ms `nanosleep` 轮询自己的队列，而被唤醒的 vthread 只 push 到 home M 的队列，唤醒延迟最多 2ms，
gate 里串行 join 累积放大。修法：空闲 M 改成在全局条件变量上 `pthread_cond_timedwait`（2ms 超时），
`rq_push` 的 broadcast 会立刻叫醒目标 M，等待期间不持 GIL；修后 `mn_skeleton` **2.11s**。

验证：`checkall --quick` **全 PASS**（suite 620-0、difftest 563-0、win64/wine、mn_skeleton 2.11s）；
`--perf` **warn=0 fail=0**；M=8 `mn_stress` **40/40**，trace 2928 行 **0 条 M≠home**；全量 ASan
**620 ran ok / 0 报告**。

### P2 第 10 步进展（0.860）：隔离模式的编译期边界检查（`PYADAMAS_VT_ISOLATE=1`）

P2 隔离堆的硬约束是「跨 M 不传堆引用」。本轮先把这个约束**在编译期显式化**（opt-in，默认关，
不影响现有程序）：

- `go f(args)`：隔离模式下实参只允许标量（int/bool/float/None）、channel 与 vthread 句柄；
  堆值（list/dict/set/tuple/str/bytes/用户类/闭包等）→ 报
  `go 的实参是堆值（P2 隔离模式只允许标量与 channel）：'list[int]'`；
- `make_chan(T, cap)`：隔离模式下元素类型只允许 int/float/bool（str/unknown 拒绝）；
- 检查在 **typecheck 阶段**完成（`check` 就能报），不改生成代码：不设该变量时行为/产物逐字节不变；
- 已知边界：实参静态类型是 `unknown` 时放行（运行期可能是堆值，静态挡不住）——这是第一道闸，
  真正的运行期隔离（跨 M 引用检测/复制）留给后续步骤。

验证：新增正例 `tests/run/vt_isolate_ok.py`（int go + int channel，输出 `5 / 45`；ASan 构建运行干净）
与两条负例 `tests/fail/vt_isolate_heap_go.py` / `vt_isolate_chan_str.py`（`check` 报隔离模式错误）；
harness 新增 `# pyadamas: vt-isolate` 门控（顺带补上 0.846 遗漏的 `# pyadamas: list-suffix` 门控——
之前 marker 没真正进 `run_tests.sh`，`list_suffix_rebuild.py` 一直在默认路径上跑）。
默认闸门：suite **622 ran ok / 0 失败**、difftest **564-0**、win64/avx512/mn PASS、`--perf` warn=0。

### P2 第 11 步进展（0.862）：隔离模式的运行期兜底（spawn 时检查闭包捕获值）

0.860 的检查只看静态类型：`go f(y)` 里 `y` 是 unknown 时放行。本轮补上**运行期兜底**：

- `pa_vt_spawn` 在隔离模式下遍历闭包捕获的 cell（布局 `[code, n_caps, cell0..]`，与
  `pa_closure_new` 一致；cell 是单元素 list），逐个判「是不是堆值」；
- 堆值里**允许** channel（`PYADAMAS_RC_OBJ_CHAN`）与 vthread 句柄（`PYADAMAS_RC_OBJ_VT`）——它们是
  跨 M 共享句柄，不破坏隔离堆；其余堆值（list/dict/str/实例/闭包…）抛
  `RuntimeError: go 的实参含堆值（P2 隔离模式只允许标量、channel 与 vthread 句柄）`；
- 不设 `PYADAMAS_VT_ISOLATE` 时零开销（一次 `getenv` 缓存的布尔判断）；
- 覆盖场景：静态 unknown 实参在运行期是堆值 → 拒绝；正例（int go + int channel）不受影响。

顺带修闸门 flake：`228_vthread_drain` 的「未 join 的 vthread 与主线程谁先 print」在多 M 下天然
竞态（M=1 时 drain 在退出时跑、M>1 时 worker 可能先 print），闸门改为对**这一个用例**比较
排序后的输出（验证「都跑了、没死锁」），其余用例仍逐字节比较。

验证：新增 `tests/run/vt_isolate_runtime_guard.py`（堆实参 → `rejected`，标量实参 → `worker ran`）；
`checkall --quick` **全 PASS**（suite 624-0、difftest 565-0、win64/avx512、mn_skeleton 2.17s）；
`--perf` warn=0；M=8 `mn_stress` **40/40**；全量 ASan **624 ran ok / 0 报告**。

### P2 第 12 步进展（0.863）：判定性隔离负载 + CPU 扩展基线

去 GIL 之后要拿到「真 M:N」的收益，需要一个**跨 M 只传标量**的判定性负载当验收基准。本轮补上：

- 新用例 `tests/run/mn_isolate_stress.py`：8 个 worker（`go worker(ch, w, n)`）各算一段整数和
  （`(w+k)%13`），结果经 **buffered int channel** 回传，输出与调度顺序无关（恒为 `960000`）；
  该用例带 `# pyadamas: vt-isolate` 标记，同时回归 0.860 编译期边界与 0.862 spawn 运行期守卫
  （channel 句柄必须放行、标量实参必须放行）；
- 闸门 `checkall --quick` 新增隔离负载项：`PYADAMAS_VT_ISOLATE=1` 编译，M=1/3/8 输出必须一致
  （M>1 同时验证运行期守卫在规模下不误杀）；
- `tools/mn_cpu_scaling.sh` 增加第三列 `iso_ms`（隔离模式的标量负载，同样 8×4M 次循环）。

基线（Linux x86-64，Release，本机，取 3 次最好值）：

| M | cpu_ms | sleep_ms | iso_ms |
|---|---|---|---|
| 1 | 69 | 58 | 70 |
| 2 | 67 | 62 | 79 |
| 4 | 70 | 61 | 80 |
| 8 | 78 | 62 | 72 |

结论：两类 CPU-bound 负载（`cpu`/`iso`）**都不随 M 扩展**——这是当前 P1.b 的 GIL 决定的，
正是 P2（per-M 隔离堆 + 去 GIL）要消除的部分。`iso_ms` 就是去 GIL 后的验收指标：目标随 M
近似线性下降（8 核上 M=8 应接近 M=1 的 1/8）；sleep-bound 的 `sleep_ms` 在 M=1 已能重叠
（vthread 定时器协作），不受影响。

验证：`checkall --quick` 全 PASS（suite **625-0**、difftest **566-0**、win64/wine、avx512、
mn_skeleton 2.25s、新增 mn_isolate_stress M=1/3/8 一致）；`--perf` warn=0；M=8 mn_stress 40/40。

### P2 第 13 步进展（0.865）：堆对象 M 归属统计（`PYADAMAS_VT_STATS=1`）

per-M 隔离堆上线前，需要先量清楚「有多少堆对象在**别的 M** 上被释放」——那部分必须留在共享堆或
走特殊句柄；隔离干净的程序应当接近 0。本轮加观测（默认关，不改语义）：

- RC 头里的 `pad`（uint16，原本无使用者）在 `rc_alloc_core` 里写入**分配时的 M id**
  （`pa_cur_m`，root=0，worker 在 `vt_worker_main` 里设置）；
- `pa_rc_dec_slow` 的 rc==0 分支与 `rc_leaf_free` 记录：本 M 释放数、owner != 当前 M 的**跨 M
  释放数**；
- `pa_vt_shutdown` 在 `PYADAMAS_VT_STATS=1` 时打印 `[vt-stats]` 表（M/alloc/free/crossM + 合计）；
- 开关关时只有一次可预测分支（`mstat_on`），不写 pad、不计数；`--perf` 实测 warn=0。

实测（本机 Release）：

- `mn_stress` M=8：M0 alloc 2667 / free 2597，M1–M7 各 1（worker 只建调度上下文），**crossM=0**；
- 分配密集负载（8 个 worker 各 `len(str(i))` 2000 次）：M0 2035、M1–M7 各 1991，**crossM=0**
  ——分配按 M 归属正确，字符串都在分配它的 M 上释放。

结论：当前 mn 语料里跨 M 释放为 0，说明共享堆的主要压力来自「channel/vthread 句柄 / 模块级共享
对象」而不是普通容器；per-M 堆实现时应把这些句柄归到共享堆（或加 heap-id），普通对象直接下沉到 M。

验证：`checkall --quick` **全 PASS**（suite 626-0、difftest 566-0、win64/wine、avx512、mn_skeleton、
隔离负载）；`--perf` **warn=0 fail=0**；M=8 mn_stress 40/40（此前的 40 次回归）。

### P2 第 14 步进展（0.880）：每 M 堆状态容器 `PaHeap`（纯移动，单实例）

- 目的：为「per-M 隔离堆 + 每 M GC 局部收集」做结构准备。把 rt_core.c 里的 GC 记账状态
  （young_buf/len/cap、old_bytes、分代阈值、alloc_since_major、zero_free_streak、
  增量标记 state/sweep_pos/countdown/remaining/major）收进 `PaHeap` 结构；
- 当前是**单实例**（`g_heaps[16]` 全部 M 共用 index 0），通过 `pa_heap()` 访问 + 宏别名，
  **行为/热路径/asm 不变**；后续步骤：
  1. `pa_heap()` 按 `pa_cur_m` 索引（vthread worker 已设置 TLS `pa_cur_m`）；
  2. 把 RC 对象堆链、字符串池、RC 索引页表、leaf 页表、GC work buf 一起下沉；
  3. 跨 M 引用改由 heap-id 路由（共享堆白名单：channel/vthread 句柄/模块级共享对象）；
  4. 用户代码段不再持 GIL，用 `tools/mn_cpu_scaling.sh` 的 iso_ms 验收（M=8 接近 1/8）。
- 验证：`checkall --quick` 全 PASS（suite 188-0、difftest 127-0）；
  `ctest -R 'gc_strategy|gc_conservative|dyn_meta'` 3/3；`PYADAMAS_TEST_ASAN=1` 单用例
  （dyn_attr）通过。本步只搬存储位置、不改对象布局/RC kind，故未跑全量 ASan。
### P2 第 15 步进展（0.881）：每 M GC 记账（实验开关）

- `PYADAMAS_HEAP_PER_M=1`：`pa_heap()` 按 TLS `pa_cur_m` 索引 `g_heaps[16]`，每 M 独立的
  young/old/阈值/增量标记状态；默认关 = 单实例。
- 实测（隔离语料）：`mn_isolate_stress` M=1/3/8 输出逐字节一致；非隔离 `mn_stress` M=1/8 一致。
- 尚未下沉：RC 对象堆链（next/prev）、字符串池、RC 索引页表、leaf 页表、GC work buf
  —— 这些仍全局共享，所以本开关只是「记账分离」验证，不是最终 per-M 堆。
- 后续：下沉共享结构 → 跨 M 引用 heap-id 路由（共享堆白名单：channel/vthread 句柄/模块级
  共享对象）→ 用户代码段去 GIL → iso_ms 验收（M=8 接近 1/8）。
### P2 第 16 步进展（0.882）：堆链下沉 + 页表分离的负结果

- `heap_head`、`gc_work_buf`/cap 下沉进 `PaHeap`（默认单实例，行为不变）。
- **负结果**：`leaf_page_tab` / `rc_page_tab` 按 M 分离后，`PYADAMAS_HEAP_PER_M=1` 下
  隔离语料 M=3/8 与 mn M=8 输出与默认不一致。原因：隔离模式只限制 vthread 闭包捕获，
  模块级全局对象仍跨 M 共享；对象在 M0 的索引/堆链中，M1 的 unknown 域 RC/GC 判断查不到 →
  错值/漏释放。**结论：per-M 索引与堆链必须先有跨 M 引用路由（heap-id + 共享索引/转发表），
  再拆堆。** 页表因此保持全局单实例。
- 后续顺序修正为：① 跨 M 路由基础设施（owner 路由 + 共享表）→ ② 再下沉索引/堆链/池 →
  ③ `HEAP_PER_M` 转默认 → ④ 去 GIL + iso_ms 验收。
### P2 第 17 步进展（0.883）：owner M 总是记录

- `rc_alloc_core` 无条件写 `h->pad = pa_cur_m`（RC 头现成字段，零额外内存）；统计开关只控制计数。
- 复测 mn_stress M=8：M0 2667/2597、M1–7 各 1、crossM=0（与 0.865 一致）。
- 用途：跨 M 路由（下一步）按 owner 决定 free/索引查询归属，而不是当前 M；这是「先路由、再拆堆」
  顺序里路由所需的最小信息。
### P2 第 18 步进展（0.884）：跨 M 释放路由

- 规则：per-M 模式下，外来 M 的**最后一个引用**释放不本地执行，挂到 owner 的延迟释放队列。
- 排空点：owner 分配路径入口（空队列零成本）、vthread 退出、GC shutdown；排空时临时把 TLS
  `pa_cur_m` 切到 owner，确保释放/unlink/池归属都在 owner 上下文。
- 实测（mn_cross_m_free：worker 分配、主 M 丢弃）：输出默认一致；vt-stats 总释放 574 = 默认 574，
  跨 M 计数 0（路由后按 owner 计）；隔离与 mn 语料 M=1/3/8、1/8 输出仍一致；ASan cross-M 用例通过。
- 剩余：把「共享索引/页表 + 池」在路由之上安全下沉（0.882 负结果的解）、`HEAP_PER_M` 转默认、
  去 GIL + iso_ms 验收。
### P2 第 19 步进展（0.885）：per-M 堆默认开（M>1）

- 默认策略：`M>1` 时 per-M 堆（堆链 + GC 记账 + 跨 M 释放路由）；单线程程序（M<=1）保持单实例，
  热路径与以前一致，避免无谓的 TLS/分支开销。`PYADAMAS_HEAP_PER_M=0/1` 可强制。
- 验证：`checkall --quick` 全 PASS（suite 189-0、difftest 128-0、mn_skeleton M=3、win64/avx512）；
- 性能：`checkall --perf` PASS（warn=1）——wordfreq **+3.18%（WARN，阈值内）**，sieve −10.18%、
  spectral_norm −1.96%；warn 来自 `pa_heap()` 的间接层（后续可换 TLS 直指针消除）。
- 说明：页表/字符串池仍是共享单实例（跨 M 路由已保证堆链安全），去 GIL 仍未做。
### P2 第 20 步（0.886）：per-M 页表重测——仍判负

- 在 0.884 跨 M 释放路由之上，重试「`leaf_page_tab` / `rc_page_tab` 按 M 分离」：
  - 隔离语料 M=3/8 输出与默认不一致（两个 M 的 hash 相同但都错）；
  - `mn_stress` M=8 直接空输出（崩溃）。
- 结论：**仅修好释放路由不足以拆索引**。共享的模块全局根、静态/驻留对象、跨 M 可见的
  channel/vthread 句柄仍依赖单一索引；在「去 GIL + 每 M 索引」之前，需要先设计：
  ① 每 M GC 根集合（哪些全局根属于哪个 M / 共享根表）；② 共享对象表（静态串、模块全局、
  句柄）与 per-M 索引的双层查询；③ channel 等跨 M 通信的线程安全协议。
- 页表因此继续全局共享；`PYADAMAS_HEAP_PER_M` 默认策略（M>1 开）不变，
  per-M **堆链/GC 记账/释放路由**已验证安全。
- 去 GIL 验收基准（`tools/mn_cpu_scaling.sh`，GIL 仍开）：iso_ms = 69/77/72/82（M=1/2/4/8，
  基本不随 M 下降）。目标：M=8 ≈ 1/8 的 69ms ≈ 9ms。
### P2 第 21 步（0.887）：per-M 页表失败点精确定位

关掉 GIL 前必须先解决的**可见性问题**已定位到具体调用点：

- `chan_check` / `vt_check` 用 `pa_unknown_is_heap`（= `rc_index_has`）验证 channel / vthread 句柄；
- 一旦页表按 M 分离，M1 看不到 M0 创建的 channel/handle → `send() expects a channel`、
  `join() expects a vthread handle`（隔离语料 M=3/8 实测）。

结论（去 GIL 的必要条件收敛为）：

1. **共享对象表**：channel、vthread 句柄、被 `pa_gc_pin` 的跨 M 对象、静态/驻留串进
   「全局可见表」，查询先查共享表再查本 M 表；对象创建时按 kind 决定归属；
2. **每 M GC 根集合**：模块全局/寄存器根按 M 归属，major 只在主 M 做；
3. **跨 M 通信线程安全**：channel 队列在去 GIL 后需要锁/原子（当前靠 GIL 串行）。

这三项完成前，页表保持全局单实例；`PYADAMAS_HEAP_PER_M` 默认策略（M>1 开）只覆盖
堆链/GC 记账/释放路由（已验证安全）。
### P2 第 22 步进展（0.888）：共享对象表 + 每 M 索引

- 共享索引：channel / vthread 句柄（`pad=PA_SHARED_PAD`）进全局表；`rc_index_put/del` 按 pad 选表，
  `rc_index_has` 先查本 M 再查共享表（has 的入参可能非法，不能解引用）。
- 效果：`chan_check` / `vt_check` 的 `pa_unknown_is_heap` 从任意 M 都能命中 → 隔离语料 M=3/8
  不再报 `send() expects a channel`，首次得到正确结果 960000；`mn_stress` M=8 也正确。
- 验证：隔离 M=1/3/8 = 960000；mn M=1/8 一致；cross-M 用例正确；
  `checkall --quick` 全 PASS（suite 189-0、difftest 128-0）。
- 全量 ASan：629 ran ok；7 个 **ASan-only 既有 OUTPUT DIFF**（float 累加 487/488、tarfile 361/363/364、
  async_cancel、stdlib_c）——用改动前 runtime 复现 487 同样 DIFF，确认与本次改动无关；无 ASan 报告。
- 下一关（去 GIL 前）：① major GC 只在主 M 做、每 M 根集合划清；② channel 队列的锁/原子协议
  （当前靠 GIL 串行）。
### P2 第 23 步进展（0.889）：去 GIL MVP（隔离模式）

- 开关：`PYADAMAS_VT_NO_GIL=1` + `PYADAMAS_VT_ISOLATE=1` + per-M 堆（M>1）→ GIL 的原子 token
  变为 no-op，多个 M 可同时跑用户代码；其余情况行为不变（默认关）。
- 配套：
  1. **GC 门控**：去 GIL 时只有「主 M 且 `vt_busy==0`（没有其它 M 在跑用户代码）」才允许推进
     GC/增量标记——把「暂停即 STW」退化成「只在静止点收集」，不做异步抢占；
  2. **channel per-channel 互斥**：send/recv 的缓冲/等待队列操作加锁（阻塞前解锁、唤醒后不再持锁），
     兼容同 M 协作切换（阻塞前不持锁 → 不会递归死锁）；
  3. 隔离模式下面是跨 M 只传标量/标量 channel 的语义前提（runtime 强制要求 VT_ISOLATE 才生效）。
- **实测**（`tools/mn_cpu_scaling.sh`，含新增 nogil_ms 列；最小 3 次）：

  | M | cpu_ms | sleep_ms | iso_ms(GIL) | nogil_ms |
  |---|---|---|---|---|
  | 1 | 81 | 60 | 71 | 74 |
  | 2 | 75 | 64 | 85 | 47 |
  | 4 | 77 | 62 | 70 | 33 |
  | 8 | 70 | 63 | 79 | 27 |

  → M=8 相对 M=1 加速 **2.7×**（GIL 下 71→79 不动）；串行部分（进程/线程启动、join、
  单核 turbo 频率差异）占比较大，故未达 8×。
- 正确性：隔离语料 M=1/2/4/8 全 960000；ASan（VT_M=4、NO_GIL）单例通过；`checkall --quick` 全 PASS。
- 局限（记录）：① 去 GIL 期间 GC 在忙时被推迟（长驻纯计算任务内存会涨，需要 STW/信号抢占才能完善）；
  ② 只验证了标量 channel 形态，堆值跨 M 通道仍按隔离语义禁止；③ 共享对象表目前只含
  channel/vthread 句柄，模块全局可写共享对象不在保证范围。
### P2 第 23b 步（0.890）：去 GIL 进入闸门

- `checkall` 的 mn_skeleton 闸门新增 NO_GIL 验收：隔离语料 `VT_ISOLATE=1 VT_NO_GIL=1 VT_M=4`
  输出必须与 M=1 逐字节一致（无死锁/无错值）；quick 全 PASS 已包含该步。
### P2 第 23c 步进展（0.891）：去 GIL 的并发正确性收尾

把 0.889 MVP 的竞态逐一钉死，并补富负载验收：

1. **索引表选择上下文线程局部化**：`idx_ctx_shared` 改成 `_Thread_local`——去 GIL 后多个 M 并发
   访问索引，全局上下文会被互相踩掉（表现为 channel 偶发 `send() expects a channel`）。
2. **共享索引加锁**：channel/vthread 句柄所在的全局共享表在 NO_GIL 下用一把互斥保护（put/del/has），
   per-M 表仍无锁（只有 owner 访问）。
3. **GC 门控收紧**：NO_GIL 下只有「主 M + `vt_busy==0` + 除 root 外没有存活 vthread」才收集——
   这样 GC 看到的所有 vthread 栈都是死的/静止的，避免运行中 worker 根扫描漏对象导致
   `refcount decrement on a freed object`。
4. **异常 longjmp 修复**：glibc 的 `__longjmp_chk` 按 OS 线程栈校验，vthread 的 mmap 栈被误判成
   「longjmp 到未初始化栈帧」而 abort；CMake 只对 `rt_exc.c` 关掉 `_FORTIFY_SOURCE`（`-U_FORTIFY_SOURCE
   -D_FORTIFY_SOURCE=0`），其余运行时保持 fortify。worker vthread 里抛异常现在正常打印。

**实测**（NO_GIL=1 + VT_ISOLATE=1）：
- 富负载 `mn_isolate_chan`（channel + sleep + 两轮 join）M=1/4/8 输出逐字节一致；连续 40 次 M=8 无失败；
- worker vthread 抛异常（ValueError）连续 20 次不再 abort；
- 隔离/M:N 语料 M=1/4/8、1/8 输出不变；`checkall --quick` 全 PASS（含 NO_GIL M=4/M=8 验收）；
- ASan 定向 `mn_isolate_chan` + NO_GIL 通过。
### P2 第 24 步进展（0.892）：去 GIL 压力测试——竞态定位与闸门收敛

对 0.891 的 NO_GIL 做了**重复压力测试**（不是单次验收）：

- `mn_isolate_stress` M=8 × 300 次、`mn_isolate_chan` M=8 × 200 次、主 M 分配+8 sleeper × 20 次。
- 结果：仍有 ~2–3% 的失败，形态为 `refcount decrement on a freed object`、`free(): invalid size`、
  `munmap_chunk(): invalid pointer`，以及偶发挂死（退出前 root 自旋）。
- 已修：GC 门控从「非 root VT 都 DEAD」收紧为「vt_all 里只剩 root」——DEAD 但仍在
  worker 调度器销毁中的 VT 会与主 M 事件并发（栈退役/池释放），单看 state 不够；收紧后
  `mn_isolate_stress` ×200 无失败，但 `mn_isolate_chan` 与混合负载仍有少量失败。
- 结论：剩余竞态在 **vthread 调度器生命周期**（`vt_all` 插入/摘除、VT 栈池 `vt_stack_alloc/retire`、
  `vt_next_id`、timer/drain 全局）而不是 GC 本身；去 GIL 要转默认前需要一次调度器线程安全审计
  （所有多 M 共享结构加锁/原子化，或改成单写者协议）。
- **闸门收敛**：NO_GIL 拒绝进 quick 闸门（单次通过不代表无竞态，进闸门会导致 CI 偶发失败）；
  `mn_cpu_scaling.sh` 的 nogil 列保留作性能参考；手动验收命令见 `docs/experiment-switches.md`。
- 当前状态：`PYADAMAS_VT_NO_GIL` 仍为**实验开关**；默认路径/GIL 路径不受影响。
### P2 第 25 步进展（0.893）：调度器线程安全第一批

针对 0.892 定位的调度器生命周期竞态，加锁/原子化：

1. **VT 栈池**：`vt_stack_alloc/retire` 的 freelist 操作加 `vt_pool_lock`（spawn 在 M0、
   死亡调度器在 worker M，并发访问）。
2. **`vt_all`**：spawn 插入与 `vt_destroy` 摘除都持 `vt_q_lock`（GC 根扫描的可见性前提）。
3. **VT `state` 原子化**（`_Atomic int64_t`），`vt_next_id` 改原子自增。
4. **joinq**：等待者登记与死亡唤醒都用 `vt_q_lock`；注意死亡路径不能持锁调 `rq_push`
   （rq_push 内部也拿这把锁——自死锁，实测直接挂死；改成逐个摘出再推）。
5. **channel 销毁**：`chan_destroy` 在 NO_GIL 下加 per-channel 锁再遍历等待队列。
6. **跨 M 延迟释放队列**：`PaHeap.pend_lock` 保护投递/排空（多 M 并发投递给同一 owner）。

**压力结果（NO_GIL=1 + ISOLATE=1, M=8）**：
- `mn_isolate_stress` ×300：1 例 `munmap_chunk(): invalid pointer`；
- `mn_isolate_chan` ×200：3 例退出期 `refcount decrement on a freed object`（输出正确后崩）；
- 主 M 分配 + 8 sleeper ×20：0 例。
→ 比 0.892（iso 2–4/300、chan 类似）有改善但**未归零**；剩余集中在**退出/worker 收尾**
（`pa_vt_shutdown` 的 drain 判定与 worker 调度器仍在收尾重叠）以及 VT 生命周期的单写者语义。

**结论**：`PYADAMAS_VT_NO_GIL` 仍是实验开关（不进 quick 闸门）；下一轮做「退出阶段先静默 worker、
再做堆/索引收尾」与 worker 队列交接，之后才能重新压测到 1000× 绿。
### P2 第 26 步（0.894）：退出期静默顺序尝试——判负

针对 0.893 剩余退出期竞态（主 M 拆堆时 worker 还在销毁 DEAD VT），尝试：

- drain 条件加「`vt_all` 里只剩 root」；drain 完成后立刻 `vt_stop` + join worker，再拆堆/索引。
- **结果更差**：`mn_isolate_stress` ×300 出现大量超时挂死（drain 永远等不到 `vt_all` 只剩 root）
  ——存在「DEAD 但仍有调用方引用（handle）」的 VT，它们在 vt_all 里合法地留着，直到调用方引用释放；
  把 vt_all 当退出静默信号会自锁。另有偶发 `free(): invalid size`。
- 结论：退出静默不能看 vt_all 内容，需要**独立的「worker 已进入调度器空闲点」计数/握手**
  （类似 GC 的 STW ack，但只在 shutdown 使用），并保持「drain 先跑完所有 runnable VT」语义。
- 本次改动已回退；0.893 的调度器锁保留。NO_GIL 仍为实验开关。
### P2 第 27 步进展（0.895）：共享对象原子 RC

**问题**：NO_GIL 下 VT 句柄/`join`、channel 等跨 M 共享对象的引用计数被多个 M 并发
`++/--`（普通 load/store），会丢失更新导致提前释放（`free(): invalid size` / `munmap_chunk`）。

**实现**（`pa_rc_atomic_enabled`，NO_GIL 生效时由 `vt_ensure` 置 1，默认 0）：

- `pa_rc_inc_fast/pa_rc_dec_fast`：原子模式下走 `__atomic_*`（默认模式仅多一条可预测分支，
  仍是原普通 `++/--`）；
- `pa_rc_dec_slow`：归零改 CAS 循环；命中「外来 M 释放最后一个引用」时先 CAS 1→0，再把计数
  恢复成 1 投递到 owner 的延迟释放队列（owner 按正常 rc=1 释放）；
- `pa_rc_dec_heap_batch`：原子模式退化为逐个 dec；
- 默认（非 NO_GIL）路径逐字不变。

**压力（NO_GIL=1 ISOLATE=1 M=8）**：
- `mn_isolate_stress` ×300：**2** 例 `free(): invalid size`/`munmap_chunk`（0.7%）；
- `mn_isolate_chan` ×300：**0** 例；
- ASan 构建 ×60：0 例、无 sanitizer 报告。

**回退记录**：「drain 后先 stop+join worker 再拆堆」的退出重排**回退**：它让未 join 的
vthread 用例（`228_vthread_drain`）在 M=3 下确定性 segfault——drain 语义要求先把剩余
vthread 跑完，提前停 worker 会破坏该路径。退出期静默需要独立握手（不影响 drain），列下轮。

**状态**：`PYADAMAS_VT_NO_GIL` 仍实验开关（不进闸门）。
### P2 第 28 步进展（0.896）：generated code 的 RC 入口也原子化

0.895 只覆盖了运行时 C 内部的内联 `pa_rc_inc_fast/pa_rc_dec_fast`；**生成的机器码走的是
rt_core 的实体符号 `pa_rc_inc`/`pa_rc_dec`/`pa_rc_inc_unknown`**，它们的快路径仍是普通
`h->rc++/--`——NO_GIL 下共享对象的引用计数仍有一大半路径未原子化。

- `pa_rc_inc`：原子模式 `__atomic_add_fetch`；
- `pa_rc_dec`：原子模式统一走 `pa_rc_dec_slow`（CAS 归零 + 跨 M 路由）；
- `pa_rc_inc_unknown`：原子模式原子加。

**压力（NO_GIL=1 ISOLATE=1 M=8）**：
- `mn_isolate_stress` ×500：4 例 `free(): invalid size`（0.8%）；
- `mn_isolate_chan` ×500：1 例超时挂死（0.2%）。
→ 与 0.895 同量级，说明**剩余失败不在引用计数路径**；嫌疑收敛到 VT 生命周期/栈池/退出
收尾等非 RC 共享状态。

**状态**：NO_GIL 仍实验开关；默认路径不变。下轮接 TSan 竞态检测（ASan 只查内存错误）。
### P2 第 28 步进展（0.897）：TSan 归零——去 GIL 的无已知数据竞争

**TSan 基础设施**：新增 `tools/tsan_build.sh`——用 `-fsanitize=thread` 编译全部运行期分区 +
测试程序（生成代码不插桩，但运行期 C 全插桩）；用法与筛选/复现命令写在脚本头。

**TSan 报告（56 条）定位到三类真实问题并修复**：

1. **异常/处理器上下文全局不是 TLS**：`handler_top`/`pending_exc`/`current_exc`/
   `current_exc_inst`/`exc_save_top`/`pending_exc_args`/`pa_eh_depth`/`exc_node_top`/
   `pa_exc_node_depth` 是普通全局、按 vthread 手工换入换出——vthread 钉 M 后应为 per-thread。
   全部改 `PA_MT_TLS`（与已有 TLS 的 `pa_frame_top`/`temp_stack` 一致）。
2. **GC 记账跨 M 共享**：`alloc_since_gc` 收进 `PaHeap`（per-M）；`gc_need_check`、
   `gc_tracked_count`、`gc_conservative_count` 改原子访问（生成码仍普通读 32 位标志，x86 等价）。
3. **`vt_sched_ensure` 并发插入 `vt_all`**（多个 worker 首次建调度器上下文）→ 加 `vt_q_lock`。

**结果**：

| 项 | 修复前 | 修复后 |
|---|---|---|
| TSan 竞争报告 | 56 | **0** |
| `mn_isolate_stress` NO_GIL M=8 ×1000 | ~0.5% 失败 | **0** |
| `mn_isolate_chan` NO_GIL M=8 ×1000 | ~0.2% 失败 | **0** |
| quick 闸门 NO_GIL 验收（M=4/M=8 vs M=1） | 撤销 | **恢复并通过** |
| ASan 定向（`mn_isolate_chan` + NO_GIL M=4） | — | 通过 |

性能（`mn_cpu_scaling.sh`）：nogil_ms M=1/2/4/8 = **74/52/37/29**（M=8 ≈ 2.55×）。

**状态**：`PYADAMAS_VT_NO_GIL` 仍默认关（isolate + per-M + 显式 env 才启用），但已无已知竞态；
下一步可评估「隔离模式默认 NO_GIL」与更多负载覆盖。
### P2 第 29 步进展（0.898）：去 GIL 成为隔离模式的默认行为

**彻底移除 GIL 开关**（在能保证安全的语义内）：隔离模式 + per-M 堆（M>1）下现在**默认无 GIL**，
不再需要 `PYADAMAS_VT_NO_GIL=1`；`PYADAMAS_VT_NO_GIL=0` 是唯一逃生口（强制回 GIL）。

边界（重要）：

- 「隔离语义」= 跨 M 只传标量 / 标量 channel（isolate 模式的编译期与运行期约束）；
- 非隔离程序（跨 M 共享可变堆对象，如共享 list/dict 并发写）仍走 GIL——彻底删掉 GIL 对这类
  程序等于要求运行期所有容器线程安全（大规模并发容器改造，且 Python 语义本身不保证），不在本轮范围；
- 因此「彻底移除」的准确口径是：**隔离模式不再有 GIL 开关，默认无 GIL**；GIL 仅作为非隔离
  共享语义的兜底保留。

验证：

- 默认（不设 NO_GIL）隔离语料 `mn_isolate_stress` ×300、`mn_isolate_chan` ×300（M=8）全 0 失败；
- `checkall --quick` 全 PASS（suite 190-0、difftest 129-0、NO_GIL M=4/M=8 验收、win64/avx512、mn_skeleton——
  其中 isolate 负载现在默认就在无 GIL 下跑）；
- 性能：`mn_cpu_scaling.sh` 的 iso_ms 列现在即无 GIL 口径（见下）。
### P2 第 31 步进展（0.899）：尝试「M>1 一律无 GIL」——隔离外负载判负，保留三项真修复

目标：把「隔离模式默认无 GIL」升级为「M>1 一律无 GIL」。

**结论：非隔离负载还不行**。默认无 GIL 下 `mn_stress`（channel 传标量、但共享闭包/channel/VT 句柄）
M=8 ×150 出现 3 次退出期 `refcount decrement on a freed object` / `free(): invalid size`；
隔离语料（跨 M 只传标量）则 ×100 全绿。说明剩余问题不在 GC/RC 原子路径，而在
**非隔离共享对象在退出/收尾阶段的跨 M 生命周期**（worker 收尾与主 M 拆堆的静默握手仍不完整）。
因此本版回退为「隔离模式默认无 GIL」，并保留本轮真修复：

1. **print 语句级输出锁**：去 GIL 下一条 print 由多段 fwrite 组成，多 M 并发会揉成半行；
   新增 `pa_print_lock/unlock`（recursive mutex，仅 NO_GIL 生效）+ 未捕获异常打印共享同一把锁，
   `228_vthread_drain` M=8 ×200 由 2% 交错降到 **0**；
2. **drain 窗口修复**：`vt_inflight` 计数（弹出→开始执行之间的窗口），并修正 drain 直接 resume
   root 时的计数泄漏（此前会导致退出挂死）；
3. **死 VT 队列条目防御**：resume 前检查 `state==VT_DEAD` 直接丢弃（stale 条目不 panic）；
4. `mn_stress` 改写为隔离语义（结果经 channel 回传），减少对共享可变对象的依赖。

验证：`checkall --quick` 全 PASS（suite 190-0、difftest 129-0、mn_skeleton、win64/avx512）；
性能（`mn_cpu_scaling.sh`，隔离默认无 GIL）：iso_ms M=1/2/4/8 = 76/50/40/33，nogil_ms = 70/38/36/29。

**下一步**：补非隔离负载的退出期静默握手（drain 完成后让 worker 全部停到空闲点再拆堆，不影响
unjoined-vthread drain 语义），然后用 1000× 非隔离压测验证，再放开 M>1 全面无 GIL。
### P2 第 32 步进展（0.900）：静默握手正常化 + 去 GIL 时序修复（非隔离仍判负，保持隔离默认）

**修了两个真问题**：

1. **`pa_heap_per_m_mode()` 早于 `gc_init` 返回 0**：`vt_ensure` 可能先于 `gc_init` 调用，导致
   无 GIL 开关时有时无（表现为 no-gil 有时完全不生效）。改为未初始化时按 env 现算（与 gc_init 同规则）。
2. **退出静默握手**：drain 后让 worker 停到调度循环顶部再拆堆；但 GIL 模式下 root 持锁，worker 卡在
   `gil_lock` 永远到不了顶部——改为「只在 NO_GIL 模式做静默等待」，并在等待前释放 GIL（GIL 模式直接跳过，
   退出延迟从 ~2s 恢复到 ~20ms）。

**非隔离全面无 GIL 仍判负**（强制 `PYADAMAS_VT_NO_GIL=1` M=8）：

- `mn_stress` ×300：1 次 churn 阶段中途退出（输出缺 `churn` 行）；
- `228_vthread_drain` ×300：0；
- 隔离语料：×100 全绿。

因此本版默认仍是「隔离模式 + per-M（M>1）无 GIL」，`PYADAMAS_VT_NO_GIL=1` 可强制全量验证、`=0` 回 GIL。

**验证**：`checkall --quick` 全 PASS；`mn_skeleton` 退出延迟恢复正常（~4s 档）；
性能：`mn_cpu_scaling.sh` 的 iso_ms/nogil_ms 见下。
### P2 第 33 步进展（0.901）：join 语义修正——等到「收尾完成」而非 state==DEAD

**真 bug**：`join()` 原来在目标 `state == VT_DEAD` 就返回，但 VThread 的收尾（栈退役、
闭包/共享对象 rc_dec、调度器引用释放）是**死亡后由调度器**做的。去 GIL 下 root 一 join 返回就
丢弃共享对象（如 channel/闭包），worker 还在销毁这些对象 → UAF / `free(): invalid size`。

修法：

- `PaVt` 增加 `finished` 标志，**收尾完成后**由调度器置位；
- `join()` 等待 `finished`（`VT_WAIT_JOIN` 谓词）；
- join 等待者推迟到 `finished` 后再唤醒（在调度器里逐个摘出 joinq 再 `rq_push`）；
- join 的入队与 `finished` 判定在同一把 `vt_q_lock` 下做（避免「先判 0 再入队，而唤醒循环已结束」的挂起窗口）。

验证：`tiny` M=2/8 正常；强制非隔离 no-gil `mn_stress` M=8 ×400 = **1 次**（仅剩退出期 `free(): invalid size`，
输出全对）、`228_vthread_drain` ×200 = 0。非隔离全面无 GIL 仍差退出期这一项，默认保持隔离。
### P2 第 34 步进展（0.902）：共享对象保留 owner M——退出期 `free(): invalid size` 归零

**根因**：per-M 隔离堆的 GC 堆链 / `young_buf` / 索引都**按分配 M 分离**，但 channel/VT 等共享对象
在 RC 头 `pad` 里只写哨兵 `0xFFFF`，**丢了 owner M**。去 GIL 下共享对象的最后一个引用可能落在任意 M，
旧 `pa_rc_dec_slow` 对共享对象**跳过跨 M 路由、就地 `rc_unlink`** → unlink 落到释放者自己的堆上
（摘错链/清错 `young_buf`）；当对象恰是 owner M 的堆链头时，`heap_head` 留成悬垂指针，退出期
`pa_gc_shutdown` 二次释放 → `free(): invalid size/pointer`。

实测触发路径：`join` 的 `finished` 早于调度器 `pa_rc_dec(vt)` 发布，主 M 先丢 handle 时调度器的 dec
成为最后引用 → **VT 在 worker M 上被释放**（调试日志 7/12 次运行直接看到 `kind=36(OBJ_VT) pad=0xFFFF`
在 worker 上就地 free）。

**修法**（仅 `runtime/rt_core.c`，+25/−10）：

- `pad` 改为归属 M 编码：共享对象 = `0xF000 | owner_m`，非共享仍是 `0..15`；新增 `pa_rc_is_shared()` / `pa_rc_owner_m()`；
- `pa_rc_dec_slow` 两处跨 M 路由条件统一为 `owner_m != cur_m`：**共享对象的最后引用也挂回 owner 的 pend_free**，由 owner 在自己上下文里 unlink/free；
- 共享索引表选择、route 队列选择同步改用新判定；默认 M=1 / 单堆 / GIL 路径行为不变。

**验证**（强制非隔离 no-gil M=8）：

| 口径 | 修复前 | 修复后 |
|---|---|---|
| 并行 6000 次（3×2000） | 退出期崩 **57**、churn 期 12 | 退出期崩 **0**、churn 期 1 |
| 顺序压测 | 1500 次：退出期 12、churn 3 | 2100 次：退出期 **0**、churn 2 |
| 官方 600 次循环 | — | 第一批 0 崩、第二批 **600/600 全绿** |
| 回归 | — | mn_* 5/5、isolate ×300、228 no-gil ×150、worker 建毁 channel ×100、mn_stress ASan 定向 |
| 闸门 | — | `checkall --quick` 全 PASS（suite 190-0、difftest 129-0、TOTAL 1:20.87） |

**残余风险**：churn 期既有偶发（本次修复前就存在，~1/600~1/1500）未归零，签名是缺 churn 行 +
`SIGSEGV at PC=0`/`pthread_mutex_lock owner==0`/超时——嫌疑仍是调度器 rq 幽灵条目/重复 resume
（现有 `state==VT_DEAD` 防御不够），需要「队列条目持引用 / 谓词与 push 同锁」级别的调度器改造，单独一轮。
默认仍保持「隔离模式 + per-M（M>1）无 GIL」。
### 0.902 外部复测记录（`RETEST_0902.md`，2026-11-30）

**多核加速生效**（2 万并发 CPU-bound 任务，隔离模式无 GIL）：

| M（OS 线程） | 3 轮 | 中位 | vs M=1 |
|---|---|---|---|
| 1 | 459 / 466 / 508 ms | 466 | 1× |
| 2 | 305 / 302 / 296 ms | 302 | **1.54×** |
| **4** | 229 / 218 / 250 ms | **229** | **2.04×** |
| 8 | 257 / 264 / 261 ms | 261 | 1.79× |

- 对比 0.851（GIL）：M=1 410ms、M=8 708ms（慢 75%）；0.902：M=4 229ms（快 2×）。
- M=8 略回退（超线程/调度开销），当前最佳点 M=4。coroutine await 密集场景不受 M 影响（符合 I/O 密集预期）。
- 结论：**真去 GIL 只在隔离模式（值类型边界 + owner-M 路由）下成立**；全面共享堆去 GIL（0.899–0.900 尝试）仍判负，保持当前默认。

**旧 bug 状态**：`BUG_XMOD_CALLBACK_RC` 未修（49–50ms，之前 37–39ms）；容器元素无标注调方法被契约检查挡住；
numpy 端到端正常。

复现：`cd <repo>/gochan/pya && pya build --rebuild -O3 -o /tmp/b3 b3_many_vthreads.py && PYADAMAS_VT_M=4 PYADAMAS_VT_ISOLATE=1 /tmp/b3`。
### P2 第 35 步进展（0.903）：M>1 全面默认无 GIL 落地

**最后两个阻塞都修掉后，默认条件放开**：`PYADAMAS_VT_NO_GIL` 从「实验开关（隔离模式默认）」正式升级为
**M>1 一律默认无 GIL**；`=0` 是唯一逃生口（排查用），`=1` 保留兼容写法。

**rq 幽灵条目竞态（churn 期最后阻塞）**：

- 根因（诊断日志实抓）：唤醒方「置谓词 + `rq_push`」与阻塞方「`vt_woken` 判定 + 换出」之间存在窗口，
  队列里会留下指向已醒/已死 VT 的幽灵条目；旧实现条目只借指针不持引用，`join` 的 `finished` 早于
  调度器 `pa_rc_dec(vt)` 时主 M 立刻丢 handle → PaVt 被释放后内存被下一次 spawn 复用 → 条目「变成」
  另一个 VT，调度器在错误 M 上 resume 正在别处运行的同一 vthread → `PC=0 SIGSEGV`/`stack smashing`/挂死。
- 修法：rq 条目持引用（`rq_push` inc、resume 前/丢弃时 dec）、`rq_discard` 归还引用、resume 前
  `vt_rq_entry_sane()` 校验（magic/state/scheduler_ref/home_m/ctx.rip/栈区间），不合格条目丢弃并归还引用；
  仅在 `M>1 && NO_GIL` 启用（GIL 下无该并发窗口且 RC 非原子）。
- 数据：修复前官方循环第 389 次 SIGSEGV；修复后 `mn_stress` 强制 no-gil M=8 并行 6000/6000 全绿、
  churn 放大版 400/400、228 ×300、定向 ASan 全过。

**默认放开后的本机验证**（不设任何 NO_GIL 环境变量，M=8 自动无 GIL）：

| 项 | 结果 |
|---|---|
| `mn_stress` 默认口径并行 2×2000 | **4000/4000 全绿** |
| `228_vthread_drain` ×300 | 0 |
| 隔离语料 ×300 | 0 |
| 闸门 mn 全测试矩阵 ×20（含 net_*） | 全 0 |
| `checkall --quick` | 全 PASS（suite 190-0、difftest 129-0、TOTAL ~1:20） |

**性能（`mn_cpu_scaling.sh`，默认口径）**：

| M | cpu_ms | sleep_ms | iso_ms | nogil_ms |
|---|---|---|---|---|
| 1 | 83 | 63 | 84 | 77 |
| 2 | 40 | 113 | 51 | 48 |
| 4 | 38 | 114 | 29 | 38 |
| 8 | **30** | 66 | 32 | 32 |

`cpu_ms` M=8 = 30ms vs M=1 83ms ≈ **2.77×**（GIL 时代 cpu_ms 一直是平的 75–81ms）。

**已知限制**：`sleep_ms` 在 M=2/4 出现 113–114ms（预期 ~63ms）——疑似 sleep 定时器在单 M 上
出现两轮 50ms 串行等待（timer 唤醒/重入队路径），列为下一步优化；非隔离共享可变容器仍属违约
（数据竞争），隔离语义是契约。
### P2 第 36 步进展（0.905）：sleep 定时器空闲等待修复——同 M 多 sleeper 不再串成两轮

**现象**：8 个 `sleep(50)` vthread（n=4/8/16）在 M=2/4/8 实测 ~120ms（M=1 为 ~65ms），即同一 M 上
第 2 个及以后的 sleeper 被推迟一整轮 50ms。

**根因**：worker M 空闲且本 M 有 timer 时走 `nanosleep(到最早 timer 的剩余时间)`；而别的 M 可能在这期间
`rq_push` 新 vthread 到本 M 队列（spawn/唤醒），`nanosleep` 收不到 `vt_q_cond` 的 broadcast，必须等 timer
到期才会重新检查队列 → 新入队的 sleeper 白等一个周期。

**修法**：空闲分支的 timer 等待改为在 `vt_q_cond` 上带 deadline 的 `pthread_cond_timedwait`（deadline =
最早 timer），新工作入队 broadcast 立刻唤醒；GIL 模式/M=1 行为不变。

**验证**：`sleep(50)` × n（n=2/4/8/16）在 M=1/2/4/8 全部 ~65–77ms（修前 n≥4 时 M=2/4/8 为 120–126ms）；
`mn_cpu_scaling.sh` 的 sleep_ms 列 M=1/2/4/8 = 58/66/66/65（修前 56/114/114/69）。
### P2 第 37 步进展（0.906）：协作式 GC 抢占（实验，默认关）

**动机**：GC 原来只在「除 root 外没有存活 vthread」时收集，长时多线程程序（M>1、vthread 常驻）
堆内存只涨不收。

**实现**（`PYADAMAS_VT_GC_PREEMPT=1` 开启，默认关）：

- 主 M 要收集时置 `vt_gc_stop_req`；worker 在安全点（调度循环顶、`vt_block`、chan send/recv、sleep、join）
  停住：先 `vt_save_globals` 把 TLS 水位写回 VT 结构，再把**全部通用寄存器**落到本帧栈上，登记
  `setjmp` 快照，然后 `pthread_cond_wait` 等放行；
- 主 M 等全部 worker 停住后 GC：既有帧链扫描 + 扫各 worker 的 `jmp_buf` 与「寄存器转储 + 栈区间」
  保守根；收完释放；
- worker 堆越过阈值时置远程请求，主 M 在自己的分配慢路径里临时切 `pa_cur_m` 代收该堆；
- 等待 worker 最多 ~100ms，超时放弃本次收集（退回旧行为，不会挂死）。

**状态：实验，默认关。** 开启后确实能在多 vthread 存活时收集（`PYADAMAS_GC_STATS=1` 可见 mid-run 收集），
但稳定性未达标：sleep-only 工作负载 M=4 ×4 次里 3 次崩溃（`PC=0` 恢复/`stack smashing`/超时），
根因未定位。已知疑点：

1. 运行中 VT 的 C 运行时帧/寄存器根是否被完整覆盖（保守栈扫描的区间/时机）；
2. 调度器队列/定时器与 GC 扫描的交互（是否漏扫 worker 侧的临时根）；
3. VT 生命周期与 rq 条目引用在跨 M 收集下的边界。

**默认路径（不设 `PYADAMAS_VT_GC_PREEMPT`）与 0.905 逐字一致**：`checkall --quick` 全 PASS
（suite 194-0、difftest 133-0、win64/avx512/mn_skeleton）。下一步：用 ASan/TSan + 更细的停点日志把
「PC=0 恢复」的现场钉死，再决定是否默认开启。
### P2 第 39 步（0.908）：C1——unknown 回调返回值直接给 double（结果装箱省掉）

**背景**（BOOTSTRAP_BUGS C1）：跨模块 `f: Any` 回调每轮多 `pa_rc_inc_unknown` + 2×`pa_rc_inc_slow`；
100k 次 73ms（同模块 0–2ms）。

**根因（profiling）**：`perf` 显示热点是 `rc_index_del_ctx` / `rc_index_has_ctx` / `pa_rc_dec_slow` /
`pa_any_from_f64` / `rc_alloc_core` —— 每轮都要为「float 返回值」新建/回收一个 CPYFLOAT 盒（堆对象 +
RC 索引插入/删除），再加上调用点的 `pa_any_to_f64` 解盒。实参侧的装箱同样有成本，但那是箱缓存命中，
成本远小于返回侧的**新值**盒（回调返回值每轮不同，箱缓存无法命中）。

**修法（0.908）**：调用点做**期望类型推断**——当 RHS 是「签名未知的调用」且赋值目标静态类型是 float
（列表元素 / 名字槽）时，把这条调用标记成 `ret_raw_f64`：

- 调用点向 shim 传 TLS 标志 `pa_dyn_ret_f64=1`，不再要求装箱；
- shim：若真实返回类型是 float，直接 `movq %xmm0,%rax` 给 double 位模式；若是 int 等其它类型，
  用 `pa_any_to_f64` 转成 double（与原来 `coerce(unknown→float)` 语义一致）；
- 无浮点签名的 shim 快路径新增「rawret 检查」（先调真实函数再转换，否则保持原来的尾跳）。

**实测**（`/tmp/xmod4/cbmain.py`：跨模块 `f: Any` float 回调 100k 次 ×2 段，含进程启动 ~10ms）：

| 版本 | 中位数 |
|---|---|
| 0.907（修前） | 约 52ms |
| 0.908（修后） | **约 24ms**（min 17ms） |

语义回归：int 回调写 float 列表 → 1.0/2.0/3.0（自动转换）；str 回调仍按原语义抛 TypeError。
新增用例 `tests/run/any_callback_float_ret.py`；`tests/modules/xmod_callback_float` 仍 3.0/4.0/4.0。
### P2 第 40 步（0.909）：C1——期望类型补全（增量赋值 / 返回 / 已知 float 形参）

0.908 只覆盖了「单目标赋值（列表元素/名字槽）」。0.909 把同一条 `ret_raw_f64` 提示接到另外三个
常见上下文，省掉回调返回值的装箱：

- **增量赋值**：`acc: float; acc += f(i)`（f 签名未知）→ 右侧直接要 double；
- **float 返回函数**：`def g() -> float: return f(x)` → 返回处直接要 double；
- **已知签名 float 形参**：`xs.append(f(i))`（append 的形参是 float）→ 实参直接要 double。

**实测**（`/tmp/xmod4/cbacc.py`：跨模块 `f: Any` 回调，100k 次 acc 累加 + 100k 次 append，含启动 ~10ms）：

| 版本 | 中位数 |
|---|---|
| 0.907（修前） | 约 48–52ms |
| 0.908（仅赋值提示） | 31–37ms |
| 0.909（补全上下文） | **26–34ms** |

主基准 `cbmain.py`（列表元素赋值 ×2 段）保持 0.908 的约 24ms；`checkall --quick` 195-0、
difftest 134-0、全量套件 636 ran ok（仅 7 个既有失败）。

## R18：GIL 彻底移除（2026-12-10）

**目标**：默认语义早已是「M>1 一律无 GIL」（0.903 起），`PYADAMAS_VT_NO_GIL=0` 只剩一个
已知不安全的逃生口。R18 把这个逃生口与全部 GIL 互斥机制删掉，代码里不再有 GIL 概念。

**删除清单**（`runtime/rt_vthread.c`）：

- GIL 状态/锁：`vt_gil_atomic`、`gil_lock/gil_unlock/gil_ensure`、`gil_depth/gil_last_depth/
  gil_last_vt`（递归/未持锁诊断），以及调度循环/block/finish/worker 初始化/退出路径上的全部
  加锁/放锁点；
- 开关读取：`PYADAMAS_VT_NO_GIL`（含 `vt_no_gil` 状态与默认/逃生口分支）、
  `PYADAMAS_VT_SPIN_GIL`（R17 的「非并发模式自动关 spin」门槛）——registry 中记 `stale`；
- `pa_vt_no_gil_mode()` 重命名为 `pa_mt_concurrent_mode()`，语义 =「M>1 且 per-M 堆」；
  `rt_core.c`/`rt_math.c` 中调用点原样保留（它们保护的是真并发路径：print 输出锁、共享 RC
  索引锁、跨 M 释放队列锁、RC 原子开关、print 行尾 flush），只换判定函数名。

**支持矩阵（唯一两种）**：

| M | 执行模型 | RC | 跨 M 共享 | 锁 |
|---|---|---|---|---|
| 1 | 单线程协作调度（原路径） | 非原子 | 不存在跨 M | 零锁（`pa_mt_concurrent_mode()==0`） |
| >1 | per-M 堆 + 无 GIL 并发（`PYADAMAS_VT_M`） | 共享对象原子 RC | 只允许标量/标量 channel 传值（跨 M 共享可变堆对象 = 数据竞争） | 输出锁/共享索引锁/per-channel 锁/跨 M 释放队列锁 |

**契约与拒绝**：`PYADAMAS_VT_M>1` 时 per-M 堆是强制的；显式 `PYADAMAS_HEAP_PER_M=0` 与之
组合会在 `vt_ensure` 里直接 `panic`（与其退化成「无锁并发 + 共享堆」的静默 UB，不如启动即报错）。
M=1 仍默认单实例堆（性能路径与 0.95x 一致）。

**不变的部分**：调度器架构（per-M run queue、rq 条目持引用、drain/静默握手、协作式 GC
抢占、print 锁、channel 锁、跨 M 释放路由）全部保留；ASYNC/网络/fd 等待路径不变。

**验证**：回归口径与 R17 相同——全量 suite、difftest、`tools/netbench/stress.py`
（M=1/2/3/8 × spin 默认/0 × pp/udp/stream/fanin）、`mn_*`/`net_*`/vthread 用例输出一致；
改动只碰运行期 C，12 基准 asm 应逐字节不变（详见 R18 交付报告）。
