# 16 · 运行时核心：RC、循环 GC、分配路径与内存统计

快照 `da93b959`；`runtime/rt_rc.c` 为未提交工作树改动，以磁盘为准。只读，未改源码。

## 0. 汇总卡片

- **根因（Top3）**：①C3 型**长命标量实例**仍逐字保守扫描+代际试删+按分配字节记账，GC/RC 与千万次构造、list 扩容叠加；②B/H 短命 str/dict/list 的 GC 实测可忽略，主线是约 5 次/轮的 dec/temp 栈、dict 三套数组 malloc/free 及 unknown 索引探测；③M>1 全局原子 RC+跨 M 路由是并发税，但现有语料 crossM≈0，D9 缺 M>1 实测，主因更可能在调度/通道。
- **现代模式（Top3）**：①偏置/属主线程 RC（PEP 703、BRC 论文）；②分代试删+精确字段/无环叶子元数据（CPython `gcmodule.c`；PyPy 为纯 tracing，"只对容器做 RC"不成立）；③线程本地尺寸类缓存/延迟释放/短命 arena（mimalloc、CPython obmalloc）。immortal（PEP 683）已落地；增量标记默认不开（CPython 3.14.5 已回退，自有数据 -32%~-52%）。
- **最大收益（估算，待官方 12M 复核）**：C3 `2095.2ms`；30 万节点 GC 开/关最小 `77.9/56.7ms`（1.37x，未达 2x 断言线，方向稳定）。若标量实例免追踪+字段位图成立，乐观 **`2095→约 1900–2000ms`（P1，M/L）**；线性外推不可靠，不是承诺值。
- **优先级**：P0 无代码环境矩阵；P1 标量实例元数据、dict 辅助数组池；P2 属主原子化、P38 扩展评估。

## 1. 结论

1. 短命 churn 不是 GC 成本：20 万轮 str+dict+list 触发 10 次 GC、总 `0.328ms`、`freed=0`；50 万轮开关耗时重叠（`817–832ms`）。
2. 长命实例有可测 GC 开销但非唯一大头：30 万实例（载荷 12MB）三次回收 `4.41+8.08+17.79≈30.3ms`；RC 计数 `dec=300027/inc=1`，构造引用靠 temp 栈所有权转移。
3. M>1 时所有对象走原子 RC，跨 M 末释放投递 owner 队列；`docs/design/mn-concurrency.md:112` 记录 crossM=0。D9 等并发用例不能据此定量。
4. 销毁顺序严格：GC 不跑循环 `__del__`、`__del__` 仅一次且可复活；弱引用先于 body 释放失效；标记期归零进 `gc_pend`，须在 `gc_phase=NONE` 后处理。任何 arena/批量释放不得绕过。
5. P38 是 RC **页位图**索引的 8 槽 TLS 位置缓存，不判活跃性、不复制对象；仅 unknown 密集负载 4%–6%（`bench/p38/README.md:56-66`），默认关。

## 2. 现状证据

**对象头/RC**：32B 头，`rc`@16（`0x80000000` immortal）、`size`@20、`kind`@24、`marked`@25、`pad`@26（低 4 位 owner M；共享句柄高 nibble=`0xF`）、`young_idx`@28（`rt_api_layout.h:206-227,247-261`、`rt_core_internal.h:6-9`）。标志：MARK `0x01`、UNTRACKED `0x02`、YOUNG `0x04`、CONS `0x08`、LEAF `0x10`、STR/ITUPLE `0x40`、DEL_CALLED `0x80`（`rt_gc_internal.h:11-12`、`rt_rc_internal.h:24`、`rt_api_layout.h:252-269`）。

M=1 热路径为普通自增减，`rc>1` 内联 dec，归零/GC/stats/atomic 走慢路径（`rt_api_memory.h:153-204`）；4 连无引用 tuple/list 走批量 dec 与池归还（`rt_rc.c:300-367`）。原子模式 inc 用 SEQ_CST add、dec 用 CAS；跨 M 末释放在 owner 不匹配时把计数恢复 1 并 `pa_heap_route_free`（`rt_rc.c:34-37,136-168`）；M 数由 `PYADAMAS_VT_M` 决定（`rt_vthread.c:682`）。immortal 在字面量/类型上广泛设置，GC 与 RC 均跳过（`rt_rc.c:32,129,397`；`rt_gc.c:149,867`）。

**析构**：无对象内析构函数，按 kind 查 `pa_rc_ops[64]`，INSTANCE 取类元数据；`dtor` 级联子引用，`release` 仅供 GC 减边（`rt_api_layout.h:222-245`）。trash 深度 128 迭代排空，GC 遇销毁深度推迟（`rt_rc.c:41-78,267-278`；`rt_gc.c:807`）。`__del__` 首次置位、保活调用、复活保留；弱引用在最终死亡后回调（`rt_rc.c:207-233`）。SSO/字符串 slab/内联 list/tuple/float/dict/instance 各有池或快速路径（`rt_rc.c:84-124,181-297`；`bootstrap/runtime_selfhost_core_finish.c:690-729`）。

**触发与代数**：young 2MiB、major 8MiB 初值；minor 后 `Live+(Live+temp)`（下限 2MiB），major 后 `old*2`，连续零回收乘 4/8 并设下限（`rt_api_memory.h:16`；`rt_gc.c:375-420,536-549,1008-1015`）。分配器只对**已入堆链的 tracked 对象**累加字节，UNTRACKED/LEAF 不累加；到 7/8 阈值置全局 `gc_need_check`，下次分配入口检查（`bootstrap/runtime_selfhost_core_finish.c:2240-2276,2358-2368`）。per-M 时 worker 只发远程采集请求（`rt_gc.c:872-880`）。

minor 为 trial deletion：young 集上 release 减边、外部根保活、RESTORE 晋升并清扫；`young_buf`/`young_idx` 随 `rc_link/rc_unlink` 维护（`rt_gc.c:927-994`；`..._core_finish.c:2148-2187`）。major 用整堆链快照+开放寻址 `gc_tab`；根为全局表、temp 栈、异常、frame 精确槽与位图、保守 temp/寄存器、parked vthread（`rt_gc.c:100-131,157-246,830-845`）。INSTANCE 跳过 vtable 后逐 8 字节扫描，`>=65536` 才查哈希表；**无逐字段位图**（`rt_gc.c:322-337`）。da93b959 仅跳过低位整数与 vtable。

major 标记默认同步，≥2 万对象的 sweep 按 512/步切片；`PYADAMAS_GC_INCR_MARK=1` 才开三色+屏障，默认关且实例字段写屏障的原生代码生成门未接（`rt_gc.c:48,646-657,910-923`；`gc.md:245-259,285-321,375`）。后台线程仅 POSIX 且默认关（`rt_gc.c:579-629`）。

**统计/失败**：`PYADAMAS_GC_STATS` 每轮打印并汇总，`PYADAMAS_RC_STATS` 打印 inc/dec/temp/cleanup/free（`rt_core_gc_stats.c:65-125`）；stdlib 未发现 `gc.py`（glob `**/gc*.py` 仅命中 tests），C 手动入口 `pa_gc_collect`（`rt_api_memory.h:319`），Python 绑定未确认。分配/GC 表扩容失败统一 `panic_c("out of memory")`，未见可恢复 MemoryError 分支（`..._core_finish.c:2306`；`rt_gc.c:84,856`）；容器增长的异常路径未逐行核实。

**P38**：TLS 8 个页号缓存（64B），校验基址与 live 位；不复制对象、不判活跃、不做分配选址；`PYADAMAS_RC_PAGE_HINT` 开启（`..._core_finish.c:1757-1807`；`bench/p38/README.md:18,43-45`）。实测 binary_trees -5.16%/-4.28%、records -5.77%/-6.08%，unknown inc/dec 最高约 885 万/590 万；obj_dispatch 约 0（`bench/p38/README.md:56-87`）。

**小实验**（`docs/opt-explore/scripts/16/probe_alloc.py`，现有 exe `-O2` 编译，未重建）：`churn` 每轮一个 `str`、`dict[str,int]`、两元素 list，8 槽环形覆盖；`nodes` 为 C3 同构三 int 字段类。程序内 perf_counter 计时。

| 样本 | 默认 min（三次） | `GC_DISABLE=1` min |
|---|---|---|
| nodes 30 万 | 77.94/84.09/86.85ms | 56.67/61.14/61.22ms |
| nodes 100 万 | 293.28/326.55ms（2 次） | 193.39/204.47ms（2 次） |
| churn 50 万 | 816.66/823.49ms | 822.92/831.96ms |

30 万 nodes 的 GC_STATS：minor `4.407/8.084ms`（set 29126/58256），major `17.787ms`（set 116507），合计 `30.278ms`；RC 统计（慢路径）`inc=1 dec=300027 temp=10 free=300014`，实例 `payload=12,000,000B slabs=4688`。churn 20 万：10 次 GC（8 minor/2 major）合计 `0.328ms`、`freed=0/live=440`；`dec=998029`（≈4.99/轮）、`temp=599010`、`cleanup=200003`、`free=798015`。差异 1.37–1.52x，**未达 2x 断言线**；统计开关与 young 缓冲不重置均有干扰，且非 1200 万完整规模，只作方向证据。

## 3. 根因排序

1. **C3 型长命实例的元数据工作与构造/扩容叠加**：INSTANCE 全字段逐字哈希探测（`rt_gc.c:322-337`），实例不做 memset 跳过（`..._core_finish.c:2370`），列表扩容与 append RC 同循环。GC 占比无官方数据；**保守估算约低个位数到 15%，缩模的 20–30% 仅为上界参考**，不可直接乘到 2095ms。
2. **B/H 短命容器的分配器与引用操作**：dict 仅缓存对象头，`entries/order/index` 释放时 `free`、下次重分配（`rt_gc.c:752-756`；`..._core_finish.c:2293,2374`）；每轮约 5 dec、3 temp。动态值的 unknown 索引与保守根扫描是固有成本（`gc.md:415-424`；P38 计数）。无 malloc 统计，不给百分比。
3. **M>1 原子 RC/路由**：全局原子开关与 `pad`/pending 路由并存（`rt_vthread.c:682`、`rt_rc.c:153-168`、`mn-concurrency.md:115-122`）；但 crossM≈0、worker 多在等待（`mn-concurrency.md:112,145-152`）。D9 无 M>1 对照，**不能定量**；若并行度低，主因在调度/通道。
4. **增量标记不宜默认化**：自测吞吐 -32%~-52%、后台线程约 +24%（`gc.md:381,405-413`）；CPython 3.14 增量 GC 因内存压力在 3.14.5 回退。
5. **失败仅 panic**：OOM 无恢复路径，影响服务型可用性；与"分配失败回归"的实际分支需另行核对。

## 4. 现代模式与来源

1. **偏置/属主 RC**：owner 用普通增减，跨 M 才原子，末释延迟路由。PyAdamas 已有 owner M/路由/共享 `0xF000` 标记，缺对象级"私有"判定；`pad` 高 nibble 已被共享标记占用，新标志宜走页元数据或重编码。来源：https://dl.acm.org/doi/10.1145/3243176.3243195 ；https://peps.python.org/pep-0703/ ；https://docs.python.org/3.14/whatsnew/3.14.html
2. **分代试删+精确字段/无环叶子**：CPython trial deletion 与世代阈值；PyPy 为主流 tracing+分代增量，**不使用 RC**（RC 仅 cpyext 兼容层），"只对容器做 RC"无据。PyAdamas 已有 young/trial/LEAF/`pa_rc_track` 升级，缺实例字段位图与"零引用字段类"判定。来源：https://github.com/python/cpython/blob/main/Modules/gcmodule.c ；https://doc.pypy.org/en/latest/cpython_differences.html ；https://www.pypy.org/blog/
3. **线程本地池/延迟释放/arena**：mimalloc 每线程 heap、跨线程 free 队列、abandoned segment 回收；CPython obmalloc arena。可补 dict 三数组/bytes 缓冲尺寸类缓存与"仅叶子、退出时已完成元素 dec"的迭代 arena。来源：https://github.com/microsoft/mimalloc ；https://github.com/microsoft/mimalloc/blob/dev/src/free.c ；https://github.com/python/cpython/blob/main/Objects/obmalloc.c
4. **immortal 与摊还停顿**：PEP 683 对应现有 `0x80000000`，但可写/曾归零对象不可 immortal；Go pacer 对应现有阈值公式与分配点切片（`rt_gc.c:667-716`）。AOT 下替代增量标记的是离线 PGO、类型特化与精确扫描。来源：https://peps.python.org/pep-0683/ ；https://go.dev/doc/go1.5 ；https://discuss.python.org/t/reverting-the-incremental-gc-in-python-3-14-and-3-15/107014

## 5. 落地方案

**P1-A 标量实例免追踪/精确位图（最大潜在收益，M/L）**：类型分析证明无堆字段、无动态属性字典、无自引用方法副作用；无环则用 `rc_alloc_untracked`/LEAF 分配，首次写堆字段/属性时经 `pa_rc_track` 升级（`rt_api_memory.h:119-126`；`..._core_finish.c:2208-2222,2325-2357`）。不能证明零边时生成字段掩码，让 INSTANCE 复用 `gc_scan_masked` 的 OR 语义（`rt_gc.c:169-177,322-337`）。**契约**：有 `__del__` 但无环者仍由 RC 归零走原 dtor，一次/复活/弱引用时序不变；可能入环或带动态字典者必须保守 tracked，误判只可能泄漏而非 UAF，需总开关。回归：`gc_generational_cycles`、`gc_major_during_del`、`closure_cycle_gc_skips_finalizer` 等。**目标（估算、低置信）**：C3 `2095→约 1900–2000ms`；须以官方 12M + `GC_DISABLE` 对照复核，差异不足 1.5x 不报收益。

**P1-B dict/bytes 辅助数组缓存（M）**：为 `entries/order/index`、bytes 数据按容量类建 per-M 自由链（参考 `DICT_POOL_MAX=256` 等上限，`rt_gc_internal.h:83-85`）；若做迭代 arena，仅限无 dtor 或元素已按序 dec 的块。**契约**：数组复用前键值 RC 必须已释放（dict 释放/GC release 两阶段，`rt_gc.c:631-644,741-758`）；GC 标记期归还仍受 `gc_pend`/phase 顺序约束。B/H 无 GC 收益可宣称，需 malloc 统计验证。

**P2-A M>1 属主原子化（M/L）**：仅在 isolate 契约或共享种类白名单下，对确认私有对象走非原子；共享句柄沿用 `0xF000` 与 owner 路由。默认 M=1、关开关时生成代码零变化（`gc.md:257`）。**契约/风险**：隔离外的共享可变堆本就有竞争；channel/vthread/pending 路由与 CAS 恢复计数不得破坏；需 TSan 与并发回归。无跨 M 数据前不写数字，D9 若无并行收益可降级 P3。

**P2-B P38 受控扩展（P2/P3）**：先做 `PYADAMAS_RC_PAGE_HINT` 与 hash 索引的 B/H/D9 矩阵；有稳定收益再评估槽数/尺寸分组。**不做** per-M 页表：共享全局对象与 channel 归属未解决，已有两次拆分失败记录（`mn-concurrency.md:113`）；不得把页提示用于存活判断或分配选址（`roadmap.md:27`）。

## 6. 验证与度量

- **P0 无代码矩阵**：现有 exe 跑 C3/B1/B2/B5/H2/D9，环境变量默认/`GC_DISABLE`/`GC_STATS`/`RC_STATS`/`PAGE_HINT`；每格 ≥5 次取 min 与中位数，≥2x 才下性能结论（BRIEF）。记录绑定 CPU、样本规模与阈值。
- **微基准**：`scripts/16/probe_alloc.py` 可扫 `GC_THRESHOLD_MB`；统计模式只用于计数，不用于绝对值。
- **正确性**：`tests/run/gc_*.py`、`rc_page_hint.py`、`closure_cycle_gc_skips_finalizer.py`；M>1 加 `mn_*` 与 TSan（`mn-concurrency.md:134`）。验收：循环不跑 `__del__`、finalizer 仅一次/复活、弱引用先失效、`gc_pend` 先于 phase 恢复、trash 128 排空、frame/vthread 根不丢、数组复用前元素已 dec；ASan 无泄漏、无 free 跨 M 堆链。
- **监控**：`cons_kept`/`gc_freed`/`old_bytes` 与 RC free/dec 计数；新增分配缓存需有命中/容量/碎片指标。

## 7. 优先级

1. **P0**：官方规模环境矩阵与 C3 12M 分配字节/实例数采集；先确认 GC 占比再改代码。
2. **P1**：标量类免追踪/字段位图（收益与语义风险均最高）；dict/bytes 数组池（局部、可独立回退）。
3. **P2**：属主 RC 原子收窄（依赖 isolate/共享白名单与真实并行负载）；P38 扩展仅在矩阵证明有效后进行，per-M 页表暂缓。
4. **明确不做**：默认增量/并发标记；P38 活跃性/选址化；无元素释放顺序证明的 arena 重置；重写分配器或引入 JIT（违背 AOT 约束）。
