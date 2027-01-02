# 20 · 现代运行时工程方法论与性能工具体系

## 0. 汇总卡片

- **根因**：当前不只是“少一个 pass”，而是缺少调用栈、分配、RSS、指令数、调度等待的统一归因，以及统计化 A/B 门禁；优化仍容易停留在逐 pass 试错。
- **最大收益**：以 `H2` 1930.1ms 对 C++ 107.1ms、`D1` 4393.8ms 对 253.2ms 为线索（`BRIEF.md:56-64`），但未 profile 前不承诺目标 ms；先定位，再按 BRIEF 的 ≥2 倍门槛判定。
- **可借鉴模式**：完整 PGO/后链接布局；采样剖析与符号映射；benchstat/Criterion/Bencher 统计门禁；分层分配器与 M:P:G/work-stealing。
- **优先级**：P0＝资源遥测、统计基准、采样采集；P1＝指令/微基准、PGO v2；P2＝分配器尺寸类、跨 M 窃取/迁移。

## 1. 现有设施与核实缺口

### 已具备

1. **块 PGO**：训练期插桩、最终构建无探针；记录 source/opt/target/CFG hash 与块计数，校验失败则不应用。`src/backend/pgo.py:40-50,104-119,154-254`；`docs/design/pgo.md:3-30`。
2. **显式 LTO**：仅 `--lto`/`PYADAMAS_LTO=1`、Linux SysV、O2/O3、非 ASan/compile-only 时启用，只处理可证明的整数叶调用；与 PGO 互斥。`src/driver/lto.py:3-22`；`docs/design/lto.md:11-24`。
3. **三档与 pass 观测**：O0/O2/O3、Win64 独立档、fixed-point、语义 diff；`PYADAMAS_PASS_TRACE` 给 pass 耗时，`--opt-report` 给 IR 指令数。`docs/development/testing.md:18-25,116-124`；`src/opt/pipe.py:126-167`。
4. **ultra 协议**：warmup 1、timed 5、P 核绑定、ABBA 与脚本顺序反转、checksum；输出 min/p10/median/max/mean，`noise=median/min`，>1.10 标 noisy。`../../../ultra-bench/run_ultra.py:14-18,199-204,310-333,390-399`。
5. **P36–P38**：P36 为 PyAdamas/C++/C/Go/Rust 五语言 15 轮基线；P37 分记编译、汇编链接、增量、Job Object RSS、cache 和最慢单元；P38 记 page hint、payload bytes、RSS/CPU。`bench/p36/README.md:5-9,42-50`；`docs/design/roadmap.md:79-91`；`bench/p38/measure.py:20-70`。
6. **运行时统计**：GC 有 runs、暂停、扫描对象、`live_objs/live_bytes`、保守保留字节等；RC/mstat 有释放数、跨 M 释放数；M:N 有 per-M alloc/free、路由和调度状态。`runtime/rt_core_gc_stats.c:65-124`；`runtime/rt_rc.c:234-240`；`docs/design/mn-concurrency.md:124-134,248-282`。

### 缺口（均按当前仓库检索核实）

| 缺口 | 证据与边界 |
|---|---|
| **RSS 恒为 0** | PyAdamas 输出 `PEAK_KB 0`，解析器把 0 当缺失且只取非零最大值；因此是测量桩缺陷，不是“零内存”。`../../../ultra-bench/pya/main.py:1802-1805`；`run_ultra.py:170-175,310-311`。P37/P38 另有 RSS 采集，但未并入 ultra 每 case JSON。 |
| **分配字节/次数不完整** | `live_bytes` 是 GC 回收时存活字节，不是累计分配；RC/mstat 主要是释放和跨 M 路由计数。未发现统一的 alloc count/bytes、尺寸直方图或每操作分配指标。 |
| **无动态机器指令数/PMU** | `opt_pipe_insts` 是 IR 指令数；未发现 instructions、IPC、cache-miss、分支误预测等硬件计数器。静态汇编体积和 IR 变化不能替代动态执行计数。 |
| **无一键采样剖析** | `pa_speed_profile.py`、`as_profile.py` 是编译/汇编期插桩，不是最终 exe 的 CPU 采样；`tools/` 未发现 perf/ETW/WPA/VTune/pprof 封装。手工工具可用，但缺符号、源码行、Python 调用链和火焰图脚本。 |
| **CI 无性能门禁** | Linux/Windows workflow 跑 gate、fixed-point、ASan 等，未调用 ultra/P36/P37/P38。`.github/workflows/selfhost.yml:46-49,189-201`；`release.yml:81-85,188-190`。本地 `compile_compare` 的回归阈值仍是中位数百分比，无置信区间/p 值。 |
| **PGO 维度窄** | 现有 profile 是块计数和后继分支概率；无调用边、间接调用、类型分布、内联收益、采样 profile、函数热布局或 BOLT/Propeller 后链接。`src/backend/pgo.py:328-353`；`docs/design/pgo.md:23-30`。 |
| **并发非 work-stealing** | vthread 按 `home_m` 固定、不迁移；per-M 队列和全局条件变量，FD 仍由 M0 轮询。`docs/design/mn-concurrency.md:6,23,124-128,154-157`。直接窃取会触及 owner-M 堆、GC roots、RC 路由和共享页表。 |
| **符号链不完整** | Linux 正式 runtime 为 `-O2`，仅 ASan 加 `-g`；生成代码的 `-g<id>` 是缓存目录名而非调试选项。`CMakeLists.txt:113-114,132-135`；`src/driver/mod.py:338-345`。函数标签仍可粗粒度采样，源行/内联映射需单独 profiler 构建。 |

## 2. 现代实践、适配与成本

| 模式 | 机制、代表系统与真实来源 | PyAdamas 适配建议 | 成本 |
|---|---|---|---|
| **完整 PGO/后链接** | instrumentation 精度高、sample PGO 开销低；PGO 可驱动内联、去虚、布局和调用优化；BOLT/Propeller 做链接后函数/块重排；ThinLTO 并行跨模块分析。[LLVM Profiling](https://llvm.org/docs/Profiling.html)、[PGO](https://llvm.org/docs/PGOInstrumentation.html)、[BOLT](https://llvm.org/docs/BOLT.html)、[Propeller](https://github.com/google/propeller)、[ThinLTO](https://clang.llvm.org/docs/ThinLTO.html)。 | 先扩 profile schema：调用边、间接目标、分配点、可选类型桶；再接入 `o2_devirt.py`、布局和调用特化。AOT 不做运行时重编译，训练产物离线生成。BOLT 级方案需先解决异常、GC、SEH/帧和加载地址稳定性。 | 调用边/类型 **M**；后链接/ThinLTO **L**。 |
| **采样剖析** | perf 采 CPU/PMU 与调用栈；ETW/WPA 覆盖 CPU、分配、IO、上下文切换；VTune 看微架构和锁；FlameGraph/cargo-flamegraph/pprof 聚合栈。[perf](https://perf.wiki.kernel.org/index.php/Tutorial)、[ETW](https://learn.microsoft.com/en-us/windows/win32/etw/about-event-tracing)、[WPA](https://learn.microsoft.com/en-us/windows-hardware/test/wpt/windows-performance-analyzer)、[VTune](https://www.intel.com/content/www/us/en/developer/tools/oneapi/vtune-profiler.html)、[FlameGraph](https://github.com/brendangregg/FlameGraph)、[cargo-flamegraph](https://github.com/flamegraph-rs/flamegraph)、[pprof](https://github.com/google/pprof)、[Go pprof](https://go.dev/blog/pprof)、[llvm-symbolizer](https://llvm.org/docs/CommandGuide/llvm-symbolizer.html)。 | 建 `perf-collect` 脚本和独立调试构建：Windows 用 `wpr`/WPA，WSL/Linux 用 `perf record -g`；归档 PDB/DWARF、汇编、runtime 符号和源码映射，输出折叠栈/火焰图。区分生成代码、C runtime、GC/RC、IO 和锁等待。 | 采集与符号归档 **S-M**；Python 源行/跨语言映射 **M-L**。 |
| **统计基准/CI** | Go 用配对实验、历史基线和 benchstat 置信区间；Criterion 用校准、bootstrap、回归与显著性分析；Bencher 管理阈值、历史和告警。[Go perf](https://tip.golang.org/wiki/PerformanceMonitoring)、[benchstat](https://pkg.go.dev/golang.org/x/perf/cmd/benchstat)、[Criterion 分析](https://bheisler.github.io/criterion.rs/book/analysis.html)、[Bencher](https://bencher.dev/docs/explanation/thresholds/)、[Google Benchmark](https://github.com/google/benchmark)、[LLVM 基准](https://llvm.org/docs/Benchmarking.html)。 | 新增 `perf_compare.py`：固定 CPU/频率/负载，ABBA 配对，输出 n、median、MAD/SD、95% CI、效应量、p 值或 bootstrap；区分噪声带、显著差异和 BRIEF 2 倍强结论。PR 只阻断高置信大回归，每日保存原始样本和编译器/runtime hash。 | 统计与存储 **S-M**；测试机/CI 告警 **M**。 |
| **内存/分配器** | mimalloc/jemalloc/tcmalloc 用线程本地 cache、size class、central/global 链；glibc 多 arena；Go 用 per-P `mcache`、`mcentral`、`mheap` 和堆增长策略。[mimalloc](https://microsoft.github.io/mimalloc/)、[jemalloc](https://jemalloc.net/)、[tcmalloc](https://google.github.io/tcmalloc/)、[Go malloc](https://github.com/golang/go/blob/master/src/runtime/malloc.go)。 | 先统计每尺寸类申请/字节/池命中/外部 malloc、RSS、堆保留、碎片和 GC 前后存活；现有 per-M 专用池、延迟释放和 owner 路由已经是基础。不要先换通用分配器；任何替换都要保持对象头、对齐、清零、RC owner、跨 M free、GC 扫描和退出顺序。P38 已说明 page hint 需按负载选择且默认关闭。 | 埋点 **S-M**；尺寸类/池调整 **M**；替换分配器 **L**。 |
| **并发运行时** | Go M:P:G 的 P 本地队列、空闲窃取、park/unpark、netpoller；Tokio 多 worker、本地/全局队列和 IO driver；Rayon 工作窃取；`FuturesUnordered` 聚合就绪 future；Java 虚拟线程与 ForkJoin 分治窃取。[Go runtime2](https://github.com/golang/go/blob/master/src/runtime/runtime2.go)、[Tokio](https://docs.rs/tokio/latest/tokio/runtime/)、[Rayon](https://docs.rs/rayon/latest/rayon/)、[FuturesUnordered](https://docs.rs/futures/latest/futures/stream/struct.FuturesUnordered.html)、[Java VT](https://docs.oracle.com/en/java/javase/21/core/virtual-threads.html)、[ForkJoin](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ForkJoinPool.html)。 | 先加队列长度、等待、窃取候选、channel/FD/IO 等待和迁移计数。完整窃取受 owner-M 堆、TLS、GC roots、跨 M 释放、共享页表和 M0 FD poller 限制；MVP 可为 spawn 均衡、全局队列或仅窃取无本地堆引用的纯任务。通用迁移/per-M IO 是大改。 | 指标/均衡 **M**；受限窃取 **L**；完整迁移和 IO 重构 **L**。 |
| **性能文化** | 先定义指标和假设，再用 profile、计数器、A/B 与火焰图决策；Google SWE 书覆盖工程度量、性能测试和 A/B diff，Meta Performance@Scale 强调生产指标与自动分诊。[Google SWE 度量](https://abseil.io/resources/swe-book/html/ch07.html)、[测试与性能](https://abseil.io/resources/swe-book/html/ch14.html)、[Meta](https://engineering.fb.com/2016/02/29/developer-tools/performance-scale-2016-recap/)、[Rust Perf Book](https://nnethercote.github.io/perf-book/)、[火焰图](https://queue.acm.org/detail.cfm?id=2927308)。 | 性能 PR 模板要求热点证据、样本数、配对命令、原始 JSON、代码 hash、语义 diff、回退开关；优化归入计算/复制/容器/调用/分配/IO/调度/GC。题目所引 Abseil《On the cost of small things》未核实到稳定官方 URL，故不伪造链接，以 Google SWE 可核验章节替代。 | 流程 **S**；看板/自动分诊 **M**。 |

## 3. 未来六项基础设施

| 优先级 | 项目与最小版本 | 依赖现有文件 | 验收指标/成本 |
|---|---|---|---|
| **P0-1** | **统一资源 JSON**：`PA_PERF_JSON` 输出 RSS peak、alloc count/bytes、GC、RC、per-M 调度；Windows 用进程内存 API，Linux 读 status/getrusage。默认关闭。 | `rt_core_gc_stats.c`、`rt_rc.c`、`rt_vthread.c`、`run_ultra.py` | 每个 bench 有可解析资源字段；关闭时 M=1 输出和固定点不变；外部 RSS 误差有记录。**S-M**。 |
| **P0-2** | **配对统计与门禁**：`tools/perf_compare.py` 支持 ultra/P36/P22 JSON，做 ABBA、CI、效应量和显著性；PR 只阻断高置信大回归。 | `multilang_bench.py`、`p22_bench.py`、`compile_compare.py`、`run_daily.py` | 注入已知波动/回归可验证检出率和误报率；<1.5 倍标未定论，≥2 倍且可复现才下结论。**S-M**。 |
| **P0-3** | **采样剖析包**：一键采集、符号归档、源码/IR/生成标签映射和火焰图；提供 Windows 与 WSL/Linux 文档。 | 汇编/函数生成、driver 缓存目录、`CMakeLists.txt`、`testing.md` | `B2/H2/D1/E3` 各有火焰图并归因到 Python/runtime/生成块；干净机器可复现；默认发布体积不显著膨胀。**M**。 |
| **P1-1** | **微基准与指令/PMU**：函数级迭代校准，避免常量折叠；支持时采集 instructions/IPC/cache/branch miss，并对齐 IR 与机器码。 | `src/opt/pipe.py`、`bench/p36/`、`bench/daily/`、`tools/p22_bench.py` | 每个新 pass 有微基准、端到端、语义和计数器；平台不支持时明确 N/A。**M**。 |
| **P1-2** | **PGO v2**：兼容 v1，增加调用边、间接目标、分配点、类型桶、多次合并和增量 hash；先用于高置信布局/去虚/调用特化。 | `pgo.py`、`o2_layout.py`、`o2_devirt.py`、`lto.py` | 报告覆盖率、训练开销、命中率和最终收益；错误 profile、O0/O2/O3、Win/Linux、LTO 互斥均有测试；无收益可关闭。**M-L**。 |
| **P2-1** | **分配器与并发容量模型**：先出尺寸类、池命中、碎片、跨 M 路由、队列/等待/IO 指标；再做 spawn 均衡、受限窃取或 per-M size class，最后评估通用分配器/完整迁移。 | `rt_vthread.c`、`rt_rc.c`、`mn-concurrency.md`、`rt_core.c` | 有 per-M 延迟、分配和调度报告；任何调度改动通过 TSan、M=1 字节级固定点、M=2/4/8 语义与性能测试；无收益默认关闭。**M-L，完整迁移/换分配器为 L**。 |

## 4. 验证、优先级与边界

本次只做只读检索和文档核对，未重建、跑 gate 或全量基准。新指标默认关闭，不得改变对象头、RC/GC 触发、跨 M 释放、channel 顺序、取消语义、异常展开或退出销毁。每个候选同时记录墙钟分布、RSS、分配、GC 暂停、IR/机器码、代码 hash、checksum 和并发等待；样本不足或 CI 跨 0 时写“未定论”。

执行顺序建议：**P0 先让内存、样本和火焰图可解释；P1 把指令、微基准和 PGO 反馈接入优化闭环；P2 才处理分配器替换、work-stealing 和 vthread 迁移。** P37/P38 已证明编译成本和页面提示不能只看总耗时，应继续与运行时资源、增量构建和冷启动指标分开报告。

**来源完整性**：外部 URL 均为调研时使用的官方文档或权威项目页；本地引用为仓库相对路径。Abseil《On the cost of small things》未找到可核实官方链接，已用 Google SWE 第 7/14 章替代；未把推测链接写成已验证来源。
