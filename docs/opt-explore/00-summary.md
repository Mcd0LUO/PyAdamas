# PyAdamas 深度优化探索 · 20 路并发汇总

- 日期：2027-01-02。仓库快照 `D:\code\py\PyAdamas`，git HEAD `da93b959`（工作树含约 115 项未提交改动，各分区按磁盘内容读取并已注明）。
- 基准：`D:\code\py\ultra-bench\build\ultra-result.md`（2027-01-02 00:26；Win11 32 逻辑核；warmup 1 + timed 5；单线程用例绑 P 核 CPU4；pya lane 用 `pyadamas build --target=win64 -O2` 编译，见 `run_ultra.py:157`）。
- 编译器：`build\win\pyadamas.exe`（2027-01-01 23:05）。全部 20 路为**只读探索**：未改 `src/ runtime/ stdlib/ bootstrap/`，未重建、未重跑整套基准；小实验脚本与汇编在 `docs/opt-explore/scripts/<NN>/`。
- 20 份分区报告：`docs/opt-explore/01-…` 到 `20-…`（任务书 `BRIEF.md`）。下文每条结论后的 `→ NN` 指该分区报告。

---

## 0. 一页速览

1. **最大的单一根因不是"少了某个 pass"，而是数据访问在降级时就变成了运行时函数调用。** `buffer[i]` 读写降级为 `pa_buffer_get/set_*` 调用（`src/lower/expr_gen.py:245-247`、`src/lower/call_b.py:729`），每次做 magic/负下标/长度/`elem_kind` 检查（`runtime/selfhost/buffer_mod.py:150-215`）。A5 矩阵乘内层每迭代 **2 get + 1 set 共 3 次调用**，G13 每格 **约 10 次调用**，A7 FFT 约 3.7 亿次调用（估算）；A8/G7 的 `buffer_i32` 同病。同一微基准实测：`buffer[float]` 读改写 262.8ms → 换 `list[float]` 54.2ms（**4.85×**，min3）→ 10。BCE/VB/ILV 的类型白名单只有 `list/tuple`（`src/opt/bce.py:37`），够不到 buffer。
2. **考试与训练不一致：基准跑的是 Win64，而 Win64 上被门控关掉了一整排优化。** `o2_vec_try` 遇 Win64 直接返回 0（`src/backend/o2_vec2.py:976-979`）、`o2_vec.py:207-210`、`o2_vec3.py:358-365`、`o2a.py:568-570` 同样拒绝；PGO 与 LTO 都只支持 `x86_64-sysv`（`docs/design/pgo.md`、`lto.md`），且互斥；Win64 持久 XMM 只有 `xmm4` 一个（`o2_fpslot.py:5-14`）。同编译器证据：mandelbrot Win64 405 条指令 0 条 packed，SysV 有 `vaddpd/vmulpd/vdivpd`（`generalization-dependencies.md`）→ 01/13。
3. **D 类/E3 的分差主要是"默认 M=1 协作式 vthread"与通道实现。** ultra-bench README 明言 D 组按默认 `PYADAMAS_VT_M=1` 跑（`README.md:157-159`）——8 个 `go` 在同一个 OS 线程上串行，不是 8 核并行；D4/D9 有界通道取元素是 `list_take_at(buf,0)` 队头搬移（`rt_vthread.c:1574-1594`），满缓冲稳态估算分别复制 **约 20.5GB / 49.2GB**；E3 的 100 连接同样是单核协作调度，每条消息成本与 E1 相同（179.1μs）→ 04/05。
4. **循环携带值每轮回写栈槽。** 最简循环 `i/s` 每轮 2 load + 2 store；float 槽不进 SSA（`src/ir/scalar.py:42,62` 只提升 int/bool），调用后 `movsd …(%rsp)` 溢出重载；具名槽 RA 只按"终点最远"驱逐，无循环深度/使用次数代价（`o2_ra2.py:133-215`），vreg 权重只收 `def_count==1`（`o2.py:605-649`）→ 14/12。
5. **文本/管线类的瓶颈在"消费路径"与"没有 C 加速器"**：`for c in bytes` 先整体物化成 `list[int]`（`src/lower/for_cls.py:74-83`），bytes 内部区间切片必 `memcpy`，B2 的计数分支没命中 `dict_bump` 仍走 try-get + set；CSV/heapq/json/re/sha256 都是自举源码，无 CPython 式 `_csv/_heapq/_json` 原生单元 → 02/08/17。
6. **优化器侧：不是开关问题。** O2 32 槽中 14 槽在 `rec_memo`/`str_build` 上 `changed=0`；SCCP/GVN/DSE 与 O3 的 escape 单独打开均零命中；BCE 只认 `get` 不认 `set`、只支持 IV+1；ILV 是"版本化"不是 LSR 且仿射系数只 ±1；unroll 只常量 1–8 完全展开；无外层 fixpoint；非负/范围事实在 `scalar_ssa` 之后才在 backend 求值，phi 之后丢失 → 09/12。

---

## 1. 五条结构性根因

| # | 根因 | 命中用例（当前 ms → 分区估算目标） | 关键证据 | 难度 |
|---|---|---|---|---|
| R1 | **下标/字节访问=运行时调用**（buffer、bytes、字典方法、字节迭代物化） | A5 9133→1.0–2.0s；A7 6185→1.5–2.5s；A8 2258→0.7–1.2s；G13 7901→2.0–4.0s；G7 1686→770–1200ms；B8 2182→350–600ms；F3 1924→1100–1300ms | A5 内层 3 次 `call pa_buffer_*`、`aik` 在 `232(%rsp)`；G13 每格 10 次调用（117.7ns/格 vs C++ 5.77ns）；`buffer[float]` vs `list[float]` 4.85×；`bce.py:37` 只认 list/tuple；`for_cls.py:74-83` 物化 list | M |
| R2 | **Win64 目标被门控**：循环 SIMD 模板/掩码批处理/PGO/LTO 全部缺席，只有 1 个持久 XMM | A3 759、A5、A7、A8、G13、B1、B8 的向量/布局/跨模块收益全为 0 | `o2_vec2.py:976-979`、`o2_vec.py:207-210`、`o2_vec3.py:358-365`、`o2a.py:568-570`；`pgo.md`/`lto.md` 限 SysV；`o2_fpslot.py:5-14` | M–L |
| R3 | **循环携带值走栈槽；RA/调度无循环代价模型** | A2 797→600–720（纯 RA）→300–450（含向量）；A3；G13；B8 2182→1100–1600 | 最简循环每轮 2 load+2 store；`scalar.py:42,62`；`o2_ra2.py:133-215`；`o2.py:605-649`；调度器 `machine_schedule.py:32-76` 只在 `depth==0` 跑；全后端无 `cmov` | S–M |
| R4 | **M=1 串行 + 有界通道队头 memmove**（以及"共享堆写入不在契约内"） | D1 4394→450–650（M8+标量结果）；D4 1218→300–700；D9 2441→600–1200；E3 7164→3500–5000（M=1 内）；理想 1000–1800 | `README.md:157-159`；`rt_vthread.c:1574-1594` + `runtime_selfhost_async_finish.c:230-234`；E3 179μs/消息；Win64 每 I/O 可能 `ioctlsocket(FIONBIO)`+线性 fd 表+按请求长度分配（`rt_net_win.c:123-180,423-453`） | M |
| R5 | **对象/容器表示与分配**：80B 步长三字段对象、字典三数组无 reserve、只读遍历仍 RC、GC 保守扫描长命标量实例、list 排序走 heapsort | C3 2095→1650–1900（一期）/900–1200（L）；C6 1578→1050–1300；G3 1537→510–900；G1 994→250–500；C1 781（计时含 512MiB 分配复制） | C3 步长 80B（32B RC 头+40B 载荷）vs C++ 24B；C6 约 176MiB / 三数组；G3 键 >65535 关闭整数快路径、`pop` 每次 `malloc/free(8)`；G1 走 C heapsort 分支 | M–L |
| R6 | **优化器"够不到"而非"没开"**：BCE 只 get 不 set、IV+1；ILV 仿射 ±1；unroll 仅常量 1–8；无 SCEV/外层 fixpoint；escape 仅无循环标量聚合；非负事实在 `scalar_ssa` 后丢失 | 影响以上全部；单独 SCCP/GVN/DSE/escape 零命中；关 `scalar_ssa` 后 `//7` 才出无符号 magic（9 轮 0.4% 变化） | `bce.py:409-443,519-540`、`ilv.py:202-260`、`escape.py:28-55`、`escape_local.py:539-554`、`generalization-dependencies.md` 第 3 条 | M |
| R7 | **工程度量缺口**：RSS 读数恒为 0 是测量桩缺陷；无采样剖析/分配计数/每 pass 命中；PGO 仅块布局、与 LTO 互斥 | 所有"占比"目前只能靠静态估算；20 路报告对同一用例的目标区间最大差 2–3 倍 | `pya/main.py:1802-1805` + `run_ultra.py:170-175`；`pgo.py:73-115,328-353`；`lto.md:13-50` | S–M |

---

## 2. 20 个分区速览

| # | 分区 | 一句话根因 | 最大收益（估算，未实测） | 难度 | 报告 |
|---|---|---|---|---|---|
| 01 | A 数值 | buffer 下标是带检查的调用；BCE/VB/ILV 只认 list/tuple | A5 9133→1.0–2.0s；A7 6185→1.5–2.5s；A8 2258→0.7–1.2s；A2→300–450ms | M | `01-numeric-a.md` |
| 02 | B 文本 | bytes 迭代/下标物化或跨 ABI；B2 未命中 dict_bump；扫描多阶段 | B1 591→170–280；B2 2652→550–1300；B4 1600→200–400；B5 2179→250–650；B8 2182→180–330；B10 1171→160–400 | M–H | `02-text-b.md` |
| 03 | C 内存 | 80B 对象/三数组字典无 reserve/只读遍历 RC/运行时调用 | C6 1578→1050–1300；C3 2095→1650–1900 | M | `03-memory-c.md` |
| 04 | D 并发 | M=1 串行；通道队头 memmove 20.5/49.2GB；D6 的 100 分非真原子 | D1→450–650；D4→300–700；D9→600–1200 | M–L | `04-concurrency-d.md` |
| 05 | E 网络 | M=1 串行 + Win64 无缓冲/聚合/状态缓存 | E3 7164→3500–5000（同 M=1） | M–L | `05-network-e.md` |
| 06 | F 文件 | F3 逐行切片+逐行 count；F2 `malloc`+`read`+再复制成 bytes | F3 1924→1100–1300；F2 556→250–400 | S–M | `06-fileio-f.md` |
| 07 | G 算法 | G13/G7 buffer 热下标=调用；G3 大键关整数快路径、pop 分配；G1 heapsort | G13→2.0–4.0s（位棋盘 0.5–1.2s）；G7→770–1200；G3→510–900；G1→250–500 | M–L | `07-algorithm-g.md` |
| 08 | H 管线+公平性 | H2 每词切片+RC+哈希；H3 换行扫描叠数字解析；pya lane 多数写法已合理 | H2 1930→700–1100；H3 1111→550–850 | L / M–L | `08-pipeline-h.md` |
| 09 | 优化器管线 | 无外层 fixpoint；分析失效粗；无逐 pass 命中/耗时统计 | 近期 ±2%，不承诺显著 | S–M | `09-optimizer-pipeline.md` |
| 10 | 内联/去虚化/LTO | 内联是无热度结构阈值；`call.rt` 不进调用图；PGO 仅布局、LTO 极窄且仅 SysV | buffer 展开 4.85×；A5→4.8–7.0s；G7→770–1200；G5→335–420 | M | `10-inline-devirt-lto.md` |
| 11 | 逃逸/RC/所有权 | escape 仅无循环标量聚合；借用只认稳定参数根；bytes 无构造-消费融合 | C3 2095→800–1050；B1→350–500 | L | `11-escape-rc-ownership.md` |
| 12 | 循环优化 | buffer 在降级即 call；BCE/ILV/VB 形态窄；无 SCEV；float 不提 SSA | A5→1.0–2.5s→0.3–0.6s；G13→1.2–2.5s；A8→0.4–0.9s | M–H | `12-loop-opts.md` |
| 13 | 向量化/SIMD | 形态窄且 Win64 关闭 AVX2/AVX512 模板；buffer 仍是调用 | A5→1500–3500ms；AVX2 后 600–1200ms | M–L | `13-vector-simd.md` |
| 14 | RA/调度/ABI | 循环 phi 走栈槽；具名槽 RA 无循环代价；Win64 仅 xmm4；无 cmov；循环不调度 | G13→2600–4000；B8→1100–1600；A2→600–720 | M–L | `14-regalloc-abi.md` |
| 15 | 值表示/布局 | 静态标量已未装箱；痛点是 buffer ABI、窄 dtype 不紧凑、AoS 64B、保守转换 | G13→1300–2600；C3 需 profile | M | `15-value-layout.md` |
| 16 | GC/RC | C3 长命标量实例保守扫描（1.37×）；B/H churn 的 GC≈0；immortal 已落地 | C3→1900–2000 | M–L | `16-runtime-gc-rc.md` |
| 17 | 标准库/自举 | csv/heapq/bisect/json/re 均自举源码无 C 加速器；跨模块不内联 | B4 1600→300–550；G5 502→335–420 | M | `17-stdlib-selfhost.md` |
| 18 | 前端/类型/lower | 静态标量已 i64/f64；bytes/buffer/dict/EH/闭包仍走 helper；范围/别名事实缺 | A5→4500–6500（仅首轮） | L | `18-frontend-typecheck-lower.md` |
| 19 | 编译器架构 | 高层块式 IR、MemorySSA 保守、后端直接匹配高层 IR；缺结构化访问/效应事实层 | 长期 3–10× 潜力，非承诺 | L | `19-compiler-architecture-patterns.md` |
| 20 | 方法论/工具 | 缺统一遥测、采样剖析与统计化门禁；RSS 0 是桩缺陷 | 决定其余各项能否被验证 | S–M | `20-runtime-methodology-patterns.md` |

---

## 3. 可借鉴的现代模式（按主题，带来源）

### 3.1 数据访问与循环

| 模式 | 代表 | 落到 PyAdamas 的形态 |
|---|---|---|
| 边界检查外提 + 循环版本化（运行时别名/长度检查后走快路径，失败走慢路径） | Go `prove`、LLVM 循环向量化器 | 给 `buffer` 建"可索引容器"门：长度不变、kind 不变、下标非负且上界可证 → 把 `pa_buffer_get/set` 提升为 `base + i*width` 直访；不能证明时保留慢路径。https://github.com/golang/go/blob/master/src/cmd/compile/internal/ssa/prove.go · https://llvm.org/docs/Vectorizers.html · https://go.dev/doc/go1.7#compiler |
| 归纳变量强度削减（LSR）与指针增量 | LLVM LSR | `row_i + j` 类仿射下标改为指针步进；把 ILV 从"版本化"改成真正的 SCEV/LSR。https://llvm.org/docs/LoopStrengthReduce.html |
| SLP/循环向量化 + 运行时别名检查 + 尾部标量 epilogue + 目标克隆（`target_clones`/cpuid 分派） | LLVM VPlan/SLP、GCC target_clones、Highway | Win64 先补回现有 AVX2/AVX-512 模板，再对 `c[j] += aik*b[j]` 这类连续 AXPY 做"不重结合"的打包。https://llvm.org/docs/Vectorizers.html · https://gcc.gnu.org/onlinedocs/gcc/Common-Function-Attributes.html · https://github.com/google/highway |
| GEMM 分块/打包/FMA 与多面体分块（Polly/Pluto） | BLIS、Polly | 矩阵乘 i-k-j + 分块 + 打包；FMA/重结合必须显式 opt-in（见 §5 红线）。https://github.com/flame/blis · https://polly.llvm.org/ · https://pluto-compiler.sourceforge.net/ |
| 位棋盘 + SWAR 计数 | 经典 bit-parallel Life | GoL 专用内核（或 `u8` 行内核），仅在该形状命中。https://www.cs.hiroshima-u.ac.jp/cs/_media/life-candar-final.pdf |

### 3.2 值表示、容器与分配器

| 模式 | 代表 | 落点 |
|---|---|---|
| 线程本地 size-class 分配器 / 短命 arena | mimalloc、jemalloc、bumpalo | 对象池分尺寸类；短命 str/dict 辅助数组池化；dict 的三条数组（entries/order/index）合池。https://github.com/microsoft/mimalloc · https://jemalloc.net/ · https://docs.rs/bumpalo/latest/bumpalo/ |
| SwissTable：1 字节控制位 + 16 槽分组探测 + 容量提示 reserve | Abseil SwissTable、hashbrown | 整数专用字典（`dict[int,int]`）+ 预留容量；`pop` 槽复用不做 `malloc/free(8)`。https://abseil.io/about/design/swisstables · https://github.com/rust-lang/hashbrown · https://github.com/python/cpython/blob/main/Objects/dictobject.c |
| 平坦类型数组 / SoA / 标量特化容器 | Arrow、NumPy | `buffer_u8/u16` 真正窄宽度存储；`list[int]` 已 8B 槽；C3 三字段类改 SoA/紧凑布局。https://arrow.apache.org/docs/format/Columnar.html |
| 紧凑对象头 / NaN-boxing / 低位 tag | Lilliput、LuaJIT、OCaml、JSC | P2 评估项（`static-boundary.md` 当前明确拒绝 NaN-boxing，只能列为远期）。https://openjdk.org/projects/lilliput/ · https://luajit.org/faq.html · https://v2.ocaml.org/manual/runtime.html#s:representation |
| 整数专用排序（LSD radix / pdqsort / Powersort） | `slices.Sort`、pdqsort、Powersort | `list[int].sort()` 改 radix 或 pdq 分支（G1 994→250–500）。https://github.com/orlp/pdqsort · https://power-sort.github.io/ |
| 容量增长提示 / 已知上界 reserve | CPython list | `dict`/`list` 构造函数与 update 预分配（C6 1578→1050–1300）。https://github.com/python/cpython/blob/main/Objects/listobject.c |

### 3.3 引用计数、GC、所有权

| 模式 | 代表 | 落点 |
|---|---|---|
| 偏置/属主线程 RC（非原子快速路径，跨线程才原子） | PEP 703、Biased RC 论文 | M>1 时让非共享对象走非原子计数；已有 owner 路由，缺对象级原子位。https://peps.python.org/pep-0703/ · https://dl.acm.org/doi/10.1145/3243176.3243195 |
| 精确字段位图 + 免追踪叶子（标量实例不进 GC 扫描） | CPython `gcmodule.c` | C3 型标量实例免保守扫描与代际试删（30 万节点实测 GC 开/关 1.37×）。https://github.com/python/cpython/blob/main/Modules/gcmodule.c |
| 部分逃逸分析（PEA）+ SROA + allocation sinking | Graal | 把循环内不逃逸的临时容器/临时串延迟物化到分支外。https://www.graalvm.org/research/publications/2014/escape-analysis-in-graal/ |
| 复用计数 / FBIP（析构后原地复用同尺寸构造） | Perceus、Koka | 临时 list/tuple 的 drop→reuse（`escape.py` 现仅无循环标量聚合）。https://dl.acm.org/doi/10.1145/3453483.3454032 · https://koka-lang.github.io/koka/doc/book.html |
| 借用推断（只读参数零 RC） | Koka、Swift ARC | 把 `borrow.py` 从"稳定参数根"扩到"先 append 后遍历的局部 list"。https://docs.swift.org/swift-book/documentation/the-swift-programming-language/automaticreferencecounting/ |
| immortal 对象 | PEP 683（**已落地**） | 保留；增量标记暂不建议（CPython 3.14 已回退，自有数据 -32%~-52%）。https://peps.python.org/pep-0683/ |

### 3.4 并发运行时与 I/O

| 模式 | 代表 | 落点 |
|---|---|---|
| 有界 MPMC 环形队列（批量收发 + 退避） | Vyukov bounded queue、Go chan | 替换队头 memmove；cap=1024 的 D4 稳态 20.5GB 拷贝归零。http://www.1024cores.net/home/lock-free-algorithms/queues/bounded-mpmc-queue · https://go.dev/src/runtime/chan.go |
| 每 M 本地队列 + 工作窃取 + 分段局部槽/批量合并 | Go M:P:G、ForkJoin、LongAdder/OpenMP | M=cores 后 D1 的 8 分片结果"标量结果回传"而非共享 list 写；长期做窃取与批量唤醒。https://go.dev/src/runtime/proc.go · https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/atomic/LongAdder.html |
| parking lot / eventcount / 批量唤醒 | Rust parking_lot、WaitOnAddress、futex | 减少 park/unpark 系统调用的唤醒放大（D5 511ns/轮）。https://crates.io/crates/parking-lot · https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-waitonaddress · https://man7.org/linux/man-pages/man2/futex.2.html |
| 完成事件模型：IOCP / epoll / kqueue / io_uring | Windows IOCP、Linux epoll | 每 M 一个事件循环；per-fd slab 与接收缓冲池；`WSASend`/`writev` 聚合写；`TransmitFile`/`sendfile`；定时器轮；SO_REUSEPORT。https://learn.microsoft.com/en-us/windows/win32/fileio/i-o-completion-ports · https://man7.org/linux/man-pages/man7/epoll.7.html · https://man7.org/linux/man-pages/man7/io_uring.7.html · https://learn.microsoft.com/en-us/windows/win32/api/mswsock/nf-mswsock-transmitfile |
| `Scanner.Bytes()` 复用视图 + SIMD 字节计数/memchr | Go `bufio`/`bytes.Count`、CPython fastsearch | F3 不切行（区间计数 1.54×、整块统计 1.73×，64MiB 实测）；`bytearray`/`memoryview`/`readinto` 补齐。https://go.dev/pkg/bufio/#Scanner.Bytes · https://go.dev/src/bytes/bytes.go · https://github.com/python/cpython/blob/main/Objects/stringlib/fastsearch.h |
| 无 DOM 流式解析 + SIMD UTF-8/JSON | simdjson、simdutf | B5/B8 的查表批处理；`bytes` 直接游标而非物化 list[int]。https://simdjson.org/ · https://github.com/simdutf/simdutf |

### 3.5 编译器管线、特化与标准库下沉

| 模式 | 代表 | 落点 |
|---|---|---|
| New Pass Manager：analysis manager 缓存 + 精确失效 + 文本管线 | LLVM New PM / PassBuilder | 修 `registry.py` 的"保留 CFG/全清"二值失效，加 pass 依赖声明与 `-passes=` 式管线。https://llvm.org/docs/NewPassManager.html · https://llvm.org/docs/doxygen/classllvm_1_1PassBuilder.html |
| 有界等式饱和 / e-graph 作为 IR | egg/egglog、Cranelift aegraph、ISLE | 长期：把"固定 9 指令模板"换成分层重写规则集，避免 phase-ordering。https://github.com/bytecodealliance/rfcs/blob/main/accepted/cranelift-egraph.md · https://arxiv.org/pdf/2004.03082v3 |
| PGO 驱动内联阈值 + 热冷分离 + 块布局；ThinLTO/IPA-CP 摘要 | LLVM PGO/ThinLTO、GCC IPA-CP | 给 `inline.py` 接调用边热度；`pgo.py` 从"块布局"扩到"调用边+函数级"；先让 Win64 可用。https://llvm.org/docs/PGOInstrProf.html · https://clang.llvm.org/docs/ThinLTO.html · https://gcc.gnu.org/onlinedocs/gcc/Interprocedural-optimization-passes.html |
| 类型反馈 + 守卫特化（AOT 等价形态） | CPython PEP 659 特化自适应解释器、Truffle 特化 | 离线 profile 为热站点生成"类型标签检查 + 特化体 + 回退"；动态 `Any` 已有单态 IC。https://peps.python.org/pep-0659/ |
| 模拟（"单态化"）与标注驱动特化 | Rust monomorph、Go GC shape stenciling、Cython/MyPyC | 按静态类型克隆特化体；把 `lower` 已做的 `list[int]` 特化推广到更多容器方法。https://rustc-dev-guide.rust-lang.org/backend/monomorph.html · https://go.dev/doc/go1.18 · https://mypyc.readthedocs.io/en/latest/ · https://cython.readthedocs.io/en/latest/src/userguide/basic_interfaces.html |
| 纯 Python + C 加速器双实现（`_csv`/`_heapq`/`_bisect`/`_json`/`_sre`） | CPython Modules | csv/heapq/bisect/json/re 下沉为 `.cpya` 胶水 + C 内核，或 lower 内建。https://github.com/python/cpython/blob/main/Modules/_csv.c · https://github.com/python/cpython/blob/main/Modules/_heapqmodule.c · https://github.com/python/cpython/blob/main/Modules/_json.c |
| 低位原语：两位数 itoa 表、`fmt` 栈缓冲、pdqsort | Go `strconv/itoa`、Rust `core::fmt` | B10 1171→160–400；B1 591→170–280。https://github.com/golang/go/blob/master/src/strconv/itoa.go · https://github.com/rust-lang/rust/blob/master/library/core/src/fmt/num.rs |
| 机器级 SSA + 声明式指令选择（ISLE） | Cranelift、QBE、libFirm | 长期：在后端加一层真正的机器 IR（现为 `IRInst` 直接构造 `MachineInst`）。https://github.com/bytecodealliance/wasmtime/blob/main/cranelift/codegen/src/isle/README.md |
| 代码生成质量项：代价驱动活跃区间分裂、phi 合并/重物质化、循环压力感知 callee-saved、PGO 对齐 | LLVM RAGreedy、Agner Fog's optimization manual | 14 号报告 P0：循环 phi/槽驻留、回边写回消除、Win64 持久 XMM 掩码。https://llvm.org/docs/CodeGenerator.html#register-allocation · https://www.agner.org/optimize/ |

### 3.6 工程方法论

| 模式 | 代表 | 落点 |
|---|---|---|
| 采样剖析 + 符号映射 | Linux `perf`、Windows ETW/WPA、VTune、flamegraph | 给生成的 exe 留符号/帧指针，把"估算占比"换成火焰图；20 号报告的头号 P0。https://llvm.org/docs/CommandGuide/llc.html（或 perf/ETW 文档） |
| 统计化 A/B 门禁 | Go benchstat、Criterion.rs、Bencher | ultra-bench 的 min/median/noise 口径之外补 p 值与置信区间；15 轮 × 交错已有。 |
| 后链接布局优化 | BOLT、Propeller | 给 PGO v2 之后的下一档。 |

---

## 4. 三步走路线图（按 ROI）

### Wave 1 · P0（1–2 周量级，S–M）：把"数据访问"和"考试口径"打穿

| 动作 | 改哪里 | 预期（估算） |
|---|---|---|
| **buffer 直访**：让 `buffer`/`buffer_i32/buffer_u8` 进入可索引容器门，BCE 支持仿射下标与 `set`，检查外提/循环版本化；补窄 dtype 宽度 ABI | `lower/expr_gen.py`、`lower/call_b.py`、`opt/bce.py`、`opt/ilv.py`、`opt/vbounds.py`、`backend/nn.py`、`runtime/selfhost/buffer_mod.py` | A5 9133→1.0–2.0s；A7 6185→1.5–2.5s；A8 2258→0.7–1.2s；G7 1686→770–1200；G13 7901→2.0–4.0s；B4/B8/B10/F3/H3 连带受益 |
| **bytes 直接游标**：`for c in bytes`/bytes 下标不再 `pa_bytes_to_list`/逐字节调用；内部切片改视图或直读 | `lower/for_cls.py:74-83`、`runtime/selfhost/bytes_mod.py`、`str_methods_mod.py` | B8 2182→350–600；B1 591→300–400；B10 1171→350–550；F3 1924→1100–1300 |
| **循环 phi/槽驻留**：float 槽进 SSA、回边不经栈、Win64 多留 XMM、热点循环对齐 | `ir/scalar.py`、`backend/o2_ra2.py`、`o2.py`、`o2_fpslot.py`、`machine_schedule.py` | A2 797→600–720（纯 RA）；G13/B8 纯 RA 1.1–2× |
| **Win64 对等**：把 SysV 的 SIMD 模板/掩码批处理/PGO/LTO 铺到 Win64（或官方基准改用 SysV 并注明） | `o2_vec*.py`、`o2a.py`、`pgo.py`、`driver/lto.py` | A3 759→~340–450；A5/A7/G13 的向量部分；路径不确定但方向确定 |
| **并发**：有界通道改环形缓冲；D 类结果用标量回传并以 `PYADAMAS_VT_M=cores` 提供官方 M8 口径；Win64 网络去 FIONBIO/线性 fd 表 | `runtime/rt_vthread.c:1574-1594`、`runtime_selfhost_async_finish.c:230-234`、`rt_net_win.c:123-180,423-453` | D4→300–700；D9→600–1200；D1→450–650（M8）；E3→3500–5000（M=1 内） |
| **度量先行**（可与上并行）：修 RSS 桩、加分配计数/每 pass 命中/`VECT` 命中计数 | `ultra-bench/pya/main.py:1802-1805`、`run_ultra.py:170-175`、`opt/pipe.py` | 让后续每项可验证 |

### Wave 2 · P1（M）

- **字典计数融合**：B2 分支命中 `pa_dict_bump`（一次探测完成 lookup+update）；`dict[int,int]` 专用表（Swiss 控制字节）+ 容量提示 + `pop` 槽复用 → B2 2652→550–1300；G3 1537→510–900；C6 1578→1050–1300。
- **排序**：`list[int].sort()` 整数 radix/pdq 分支 → G1 994→250–500。
- **分配器/布局**：线程本地 size-class 与对象池、dict 三条数组合池、标量实例免追踪位图 → C3 2095→1650–1900。
- **stdlib 下沉**：csv/heapq/bisect/itoa 两位表、json/re 画像后 C 化 → B4 1600→300–550；G5 502→335–420。
- **范围事实前移**：非负/范围事实在 `scalar_ssa` 前计算或让 backend 数据流穿过 `mov`/phi（`generalization-dependencies.md` 第 3 条）→ 无符号 magic 除法、边界守卫消除、P39 容器守卫外提。
- **文本内核 SIMD**：UTF-8 查表、行扫描、memchr/count（不重结合）。

### Wave 3 · P2（L）

- PGO v2：调用边 + 内联阈值 + 热冷分离（Win64 可用）；LTO 泛化到多模块/容器函数。
- Escape 深化：PEA/SROA/allocation sinking for 循环内临时容器；FBIP 复用；bytes builder 融合。
- 值表示：紧凑对象头（Lilliput 式）、GoL 位棋盘/专用内核、work-stealing 调度。
- 编译器架构：统一"shape/stride/element/effect"事实层 + 窄域规则原型（19 号报告的"最小可验证架构赌注"）；e-graph/aegraph 试验；机器级 SSA 层。
- 仍然保留"纯 AOT、无 JIT"的既定决策；不引入 NaN-boxing（除非独立分支验证通过）。

---

## 5. 分数推演（粗算，仅用于排序，不是承诺）

把各分区报告的"中位估计"代入权重几何均值（A20 B15 C15 D15 E10 F5 G15 H5，C++=100）：

| 情景 | A | B | C | D | E | F | G | H | 加权总分（估算） |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 现状（2027-01-02） | 13.4 | 10.3 | 48.0 | 22.4 | 47.5 | 49.2 | 24.2 | 21.4 | **22.84** |
| Wave 1 落地（保守） | 30 | 22 | 55 | 50 | 55 | 75 | 45 | 35 | 约 40 |
| Wave 1+2 落地 | 50 | 40 | 68 | 62 | 60 | 85 | 62 | 45 | 约 56 |

> 这只是把分区估算代进公式的算术结果；所有单项目标都来自静态阅读与小实验外推，**没有任何一项做过 15 轮正式复测**。Wave 1 里的"Win64 对等"与"M8 口径"两项属于口径/门控变化，需先与基准作者确认是否接受。

---

## 6. 分歧与不确定性

1. **A5 的目标区间最分散**：01 号 1.0–2.0s、12 号 1.0–2.5s、13 号 1.5–3.5s、18 号 4.5–6.5s、10 号 4.8–7.0s——差异来自"buffer 调用占比"没有实测。**第一件事应是拿采样剖析确认 A5/G13 里 `pa_buffer_*` 的调用占比**，再谈目标。
2. **G13 的收益上限取决于是否允许专用内核**：通用直访 2.0–4.0s；位棋盘可到 0.5–1.2s，但那已接近"换算法"，按 roadmap 的"不用任务名/固定答案换成绩"红线需要单独决定。
3. **C3/C1 的计时边界**：C1 计时内含 512MiB 分配/复制/释放，C3 是 1200 万长命实例；03 与 16 号对"能拿回多少"都只给区间，并明确指出 16 号实测 GC 开/关 1.37×（未达 2× 断言线）。
4. **D/E 的 M=1 是基准明文契约**（README:157-159），不是缺陷；但"共享堆对象跨 M 写入不在语言契约内"是语言能力缺口。建议同时给两条路径：M=1 内优化（通道环形化/网络热路径）与 M>1 的契约化（标量结果/channel/handle 安全回传），由基准明确采用哪条口径。
5. **D6 的 100 分不是原子指令测出来的**（`cnt[0]=cnt[0]+1` 在 M=1 下无竞争），不要把它当成"并发原语已经很好"的证据。

---

## 7. 语义红线与验证方法

**红线（任何优化都不许破）**
- 容器边界契约（`docs/reference/container-boundary.md`）：`list[int]` 被动态对象别名后的统一性、动态别名写入先校验后改、`Optional` 数值的 None/0/False 区分。
- 浮点：默认禁止重结合与 FMA（IEEE 顺序、异常、标量尾块）；`fast-math` 只能是显式开关；float 归约保持 Neumaier 顺序。
- RC/GC（`docs/design/gc.md`）：销毁顺序、终结器仅一次且可复活、弱引用先失效、GC 不跑循环 `__del__`；arena/批量释放/延迟释放不得绕过这些契约。
- 错误顺序：负索引/越界/类型错必须先于写入（写前校验）；`str_build` 的 Unicode 语义不能被 ASCII 快路径破坏。
- M>1 隔离：vthread 不迁移，跨 M 仅保证标量/channel/handle。
- Win64 必须继续能过三档验证，不能只修 SysV。

**验证方法**
- 遵循 `roadmap.md` 的默认开阈值：≥2 个不同来源负载（含 1 个非调优样本）、≥15 轮交错、报告 median/min/CPU 时间/启动成本、median/min >1.10 判噪声重测、关键项回退 >3% 就归因。
- 新增能力必须带"命中/未命中计数"（例如 VECT、fpwin、BCE、dict_bump 的 hit counter），避免像 `vect_*`/`simd_*` 测试名那样"名字命中但 0 条 packed 指令"。
- 先补遥测（RSS、分配次数/字节、GC 暂停、调度等待、每 pass 命中/耗时），再谈优化占比。
- 每项优化走 `--opt-report` / `PYADAMAS_PASS_TRACE` / `PYADAMAS_VERIFY_IR=1` 的既有工具链，不新增绕过。

---

## 8. 报告索引

`docs/opt-explore/` 下：
- `BRIEF.md` — 20 路任务书（环境、基准表、约束、模板）
- `00-summary.md` — 本文件
- `01-numeric-a.md` · `02-text-b.md` · `03-memory-c.md` · `04-concurrency-d.md` · `05-network-e.md` · `06-fileio-f.md` · `07-algorithm-g.md` · `08-pipeline-h.md`
- `09-optimizer-pipeline.md` · `10-inline-devirt-lto.md` · `11-escape-rc-ownership.md` · `12-loop-opts.md` · `13-vector-simd.md` · `14-regalloc-abi.md` · `15-value-layout.md` · `16-runtime-gc-rc.md` · `17-stdlib-selfhost.md` · `18-frontend-typecheck-lower.md` · `19-compiler-architecture-patterns.md` · `20-runtime-methodology-patterns.md`
- `scripts/<NN>/` — 各分区的小实验源码、汇编与输出（部分目录里有 `.exe`/`.s` 产物）

关联的既有文档：`docs/design/roadmap.md`（P39–P45 队列与验收规则）、`docs/design/generalization-dependencies.md`（第二轮 P39–P42 依赖与纠正，本轮多处引用）、`docs/design/static-boundary.md`、`pgo.md`、`lto.md`、`gc.md`、`mn-concurrency.md`、`docs/reference/dynamic-representation.md`、`container-boundary.md`。
