# 03 · 确定性 / 后端与 ABI / 分配器 / 度量

> 主题：压榨运行时性能的「机器层」与「可信度量」。范围限定为 (1) 确定性（输出/顺序/析构/GC/哈希/浮点/构建/并发），
> (2) ABI/寄存器/指令选择/代码布局/调用开销/TLS/启动，(3) 分配器与内存系统，(4) 度量方法学。
> 不涉及表示/消对象/特化（B 组）与 RC 消除策略本身（A/B 组）；凡与它们耦合处标「依赖 B/C 组」。
>
> 事实口径：`[实测]` = 仓库文档里已有的实跑数字（带 path:line）；`[文档]` = 设计/结账文档的既有结论；
> `估算（未实测）` = 我按已知机理与既有数据的推算，**不是**实测值。本文未运行任何构建/基准/测试（按分工纪律）。
> 工作树状态：`git status` 干净，HEAD = `78c22ef3`。lead 列的「在途改动」文件（rt_core.c / rt_internal.h /
> rt_stdlib.c / call_rt.cpp / inline_containers.cpp / rtfn* / lower/call.cpp / typecheck/call.cpp /
> itertools_chain_from_iterable.py）已包含在该提交内（`git show --stat HEAD` 11 个文件 +129 行）；
> 本文对它们的引用只当「已提交事实」，不作为结论支点。

## 0. TL;DR（5 条最高杠杆）

1. **【机制建设·P0】建「四层判据」度量链**（asm 逐字节 → 指令多重集/size → callgrind Ir+D1/LL miss → 绑核墙钟 min/median）：本机 `perf_event_paranoid=4` 使 `instructions:u` 永久不可用（`docs/next-round-plan.md:26`、`:358`），而本仓库**代码布局位移单例可达 ±10–17%**（`docs/ra-opt-design.md:244`、`docs/inline-devirt-design.md:73`），比要判定的效应大一个量级——没有这层，「消对象」类改动只能靠猜。成本 ~3 人日；风险：无（不动生成代码）。
2. **【收益兑现·P1】callee-saved shrink-wrapping**（叶子路径免 push/pop）：`fib` 在 5 个提升寄存器下 push 占 27%、pop 占 15%（`docs/ra-opt-design.md:208`），只提升 1 个仍 0.962×（`:209`）；shrink-wrap 是让这批寄存器在递归/叶子函数上**由负转正**的唯一手段。估算 fib 3–6%、12 基准聚合 ≈0.3%（未实测）。成本 4–6 人日；风险：CFI/帧记录/异常展开三处必须同步。
3. **【收益兑现·P1】`--static` 产物链接 + 启动削减**：产物启动 0.82 ms（`bench/RESULTS.md:7`，dev 口径）/~0.5 ms（`docs/daily-corpus.md:126`），而 `binary_trees`/`fasta` 全程只有 2.3 ms（`bench/compare/RESULTS-0.951.md:13,16`）→ 启动占 20%+。静态链接省 ld.so + 三个 so 的符号解析，估算 −0.15~−0.35 ms（未实测）= 小基准 6–15%、12 基准合计 0.3–0.7%。成本 2–3 人日；风险：dlopen/cffi 与 NSS 行为、体积 +~1 MB。
4. **【机制建设·P1】`gc` 模块 + 确定性观测面**（`disable/enable/collect/set_threshold/stats`，落点为 `runtime/` + `stdlib/sigs`，零 codegen）：当前程序**无法**关环收集、无法设定收集点，只有环境变量（`runtime/rt_core.c:3789-3824`）。这是「消 GC」在应用层的唯一正解，也是把 GC 从「时间不确定源」变成「显式保险丝」的开关。成本 2–3 人日；风险：语义面扩张（需 lead 拍板）。
5. **【不做】自建 size-class 分配器 / bump arena / 更低延迟 GC**：池化 80B 展开包装的实测是 **+1.3% 更慢**（`docs/exc-path-performance.md:95-104`），根因 glibc tcache 一次 malloc 只要 ~40 cycles；GC 增量/后台线程的代价是 **−32~−52% / 再 −24%**（`docs/experiment-switches.md:25,27`），且 §9 数据显示墙钟差由 **cache miss（433K→1.92M）而非指令数（+5.7%~+14%）** 解释——这是内存带宽/局部性问题，换算法救不回来。

## 1. 现状事实（带 path:line）

### 1.1 硬约束（语义 / ABI / 度量）

| # | 约束 | 证据 | 对本文的后果 |
|---|---|---|---|
| C1 | 输出与 CPython 逐字节可比，difftest 以 -O0 vs -O2 对拍 | `AGENTS.md` §4、`docs/next-round-plan.md:395` | 任何改浮点顺序/迭代序/异常时序的方案必须先过 difftest |
| C2 | 私有调用约定：`%r10` = 闭包环境（非 SysV 参数序列），方法调用清零 | `docs/codegen.md:218`、`:298` | 不能把它交给 C 编译器；任何 ABI 改动要同时改 codegen + shim + 跨模块单态回填 |
| C3 | 跨模块 ABI **冻结**：只有本模块定义的签名才做单态回填 | `docs/codegen.md:833-836` | 「延迟 RC 跨调用」（`docs/rc-cost-analysis.md:61`）这类改 ABI 的方案 = module_format/abi 版本 bump |
| C4 | `rsp` 在函数体内不动、无帧指针、CFA 全程由 rsp 定义 | `docs/codegen.md:140-180`、`:702-705` | shrink-wrap / red zone / 动态栈都以这条为前提重写 |
| C5 | 栈对齐不变量：`call` 时 rsp ≡ 0 (mod 16)，`PYADAMAS_ALIGN_CHECK=1` 自检 | `docs/stack-alignment.md:143-209` | 新增任何手写汇编/跳板必须挂这个自检跑一遍 |
| C6 | 表驱动异常的 landing pad 必须在 `.cfi_startproc/endproc` 内，入口 rsp = call 前 rsp | `docs/zero-cost-exceptions.md:159-172` | 改序言/尾声会直接炸 LP，必须配 `tests/cfi` + z1_rt |
| C7 | 度量：本机 perf 不可用；`instructions:u` 是确定性指标（±0.001%）但拿不到 | `docs/next-round-plan.md:26`、`docs/testing.md:263`、`tools/checkall.sh:178-188` | 判定链必须换成 callgrind/计数/多重集（§4.0） |
| C8 | 12 基准单轮绝对值可差 2 倍（多租户） | `bench/compare/RESULTS-0.951.md:37` | 只有「交替 + 多轮 + 全集中位」能作数；单例 ±5% 不可判 |

### 1.2 确定性现状（逐项）

| 项 | 现状 | 证据 | 等级 |
|---|---|---|---|
| dict 迭代 | **插入序**（entry 双向链 + `order[]` 快照） | `runtime/rt_internal.h:367-410`、`runtime/rt_dict.c:685-706` | ✅ 确定 |
| set 迭代 | 复用 dict，val=0 → 也是**插入序**；`set.pop()` 明确取「最后插入项」 | `runtime/rt_dict.c:1087-1094` | ✅ 确定（但**与 CPython 不同**，属兼容性缺口不是不确定性） |
| str/int/float 哈希 | FNV-1a + `mix64`，**无进程种子**（`chash` 缓存在对象里） | `runtime/rt_dict.c:76-87`、`:111-161` | ✅ 确定（代价：无 collision-DoS 防护；CPython 用随机 SipHash） |
| 实例/unknown 键哈希 | 无 `__hash__` 时 `mix64(机器字)`＝**堆指针** | `runtime/rt_dict.c:130-160`、`docs/language.md:1236` | ⚠️ 进程内稳定、跨进程随 ASLR 变；只影响桶位不影响输出序 |
| `id(x)` | 返回机器字本身（堆指针 / 整数 / 浮点位模式） | `src/lower/builtin/builtin_reflect.cpp:276-286`、`docs/language.md:1236` | ⚠️ 打印即不可复现（`tests/run` 里没有 `print(id(...))`，所以现有套件抓不到这类泄漏——正是 D11 要补的） |
| 对象默认 `repr` | `<Name object>`，**不含地址** | `runtime/rt_class.c:120-131` | ✅ 确定（CPython 含 `0x...`，我们是更确定的） |
| 排序 | 自实现 TimSort，稳定；`sorted(key=)` 用下标回退钉稳定性 | `runtime/rt_list.c:810-904`、`:1288`、`:1422` | ✅ 确定且 CPython 一致 |
| `__del__` 时机 | RC 归零那一点调用（防重入）；**GC 环清扫不跑用户代码** → 环里的 `__del__` 永不执行 | `docs/runtime.md:1009-1014` | ✅ 确定（与 CPython 的差异是已文档化契约） |
| GC 触发 | 纯分配字节驱动：`alloc_since_gc >= young_threshold`；阈值 = `live + (live + temp_len*8)`，下限 2 MB | `runtime/rt_core.c:2359-2410`、`:4598-4651` | ✅ 单线程下确定（是分配流的函数）；阈值含 `temp_len` 使其**历史相关但可复现** |
| GC 对输出可见性 | 只影响 RSS/统计；不改输出、不跑 `__del__`、无 weakref | `docs/runtime.md:1010-1014`、`:996-997` | ✅ 近乎观测不可见（这是设计优点，应在文档里写成契约） |
| 浮点顺序 | 标量代码按源码顺序发 `addsd/mulsd`；产物由 `as`/`cc -O0` 汇编，**无 FMA**；runtime 用 `-O2` 但无 `-march`（基线 x86-64 无 FMA） | `CMakeLists.txt:284`、`src/driver/build.cpp:362-366` | ✅ 确定；唯一改序开关是 `PYADAMAS_VECT_FASTFLOAT`（opt-in） |
| `--fast-math` | **空实现**：只进 manifest/缓存键，`LowerOptions::fast_math` 无消费者 | `src/main.cpp:571`、`src/driver/build.cpp:407`、`src/lower/lower.h:56` | ⚠️ 名字骗人；不要以为它改写了浮点语义 |
| 构建可复现 | 汇编里发 `.file 1 "<绝对路径>"`（进 `.debug_line`）；modcache 键 = 模块名+版本+源码哈希，**不含编译器版本** | `src/backend/codegen.cpp:557-559`、`tools/abbench.sh:71-73` | ⚠️ 换路径/换编译器字节就变；A/B 必须 `--rebuild` |
| codegen 里的哈希容器 | `codegen.cpp:291 last_cls` 只做查表；标签分配用计数器，不按 map 序 | `src/backend/codegen.cpp:291-293`、`src/backend/vcall_inline.cpp:240-255` | ✅ 目前确定（但依赖 libstdc++ 的 `std::hash` 稳定，属脆弱） |
| 未初始化槽 | -O2 只清零「must 分析判定可能读未赋值」的槽；含 handler 函数全清 | `src/backend/block.cpp:405-425`、`:414` | ✅ 保守（多清不少清）；读脏值的风险面只在 lowering bug 上 |
| 并发（M>1） | 0.903 起 M>1 默认无 GIL；GC 只在「除 root 外全死」时收（忙时推迟） | `docs/experiment-switches.md:31`、`runtime/rt_core.c:4309-4313` | ⚠️ 线程交错本身就是不确定源（与 CPython 同类）；提供 `M=1` 逃生口 |

### 1.3 机器层现状

- **调用约定**：SysV；整数 6 参、浮点 8 参、两类独立计数；第 7 个起压栈；`xorl %eax,%eax` 在 `-O2` **已省略**（`src/backend/call.cpp:332`、`call_abi.cpp:95/143/182`、`call_inst.cpp:82`）——这条「白捡」已经捡过了。
- **寄存器**：6 个 callee-saved 槽池（`rbx/r12–r15/rbp`）+ 8 个 xmm 槽（`docs/codegen.md:134-138`）；`r8/r9` 是参数寄存器、`r10/r11` 是闭包/临时，故 caller 池只借 `r10/r11`（`docs/regalloc.md:87-89`）。
- **序言**：`push` 只压实际用到的 callee-saved，**全部在函数入口压**（无 shrink-wrap）；`subq` 一次留够出参区+局部区，`rsp` 全程不动（`src/backend/block.cpp:391-398`、`docs/codegen.md:168-172`）。
- **对齐**：函数入口 `.p2align 5`、循环头（回边目标）也 32B（`src/backend/block.cpp:350`、`:546`）；0.163 去帧指针时靠这条把 nqueens 拉回（`docs/codegen.md:186-188`）。
- **代码布局**：无 PGO/BOLT、无冷热分离、无函数重排；函数按 IR 顺序、模块按 import 顺序进 `.o`（`docs/codegen.md:390-405`）。
- **结构化机器层已存在**：`MachFunc{items,insts}` + `render()`（`src/backend/mach_instr.h:183-246`）——**这是加 late peephole 的唯一低风险插点**，且「render 输出必须逐字节一致」是既有铁律（`mach_instr.h:9`）。
- **TLS**：per-M 全局走 initial-exec（`%fs:sym@tpoff`，一条指令），Win64 退化 `%rip`（`src/backend/call_rc.cpp:21-25`）。
- **链接**：默认 PIE + 动态 libc/libm/libgcc_s，`-Wl,--eh-frame-hdr` 恒开，`--gc-sections` 是 **opt-in**（`PYADAMAS_GC_SECTIONS=1`，`src/driver/build.cpp:930-937`）；direct-ld 与 cc 两条路要求产物逐字节相同（`:896-898`）。
- **启动**：`main` 只做 7 件事（`pa_gc_init`/`pa_rc_stats_init`/可选 `pa_disable_unknown_index`/`pa_register_literals`/`pa_static_strs_init`/`pa_dyn_register_meta`/`pa_sys_set_args`，`src/backend/codegen.cpp:923-941`）——启动成本主要是 exec + ld.so + 页错误，不是我们的代码。

### 1.4 分配器与内存现状

| 项 | 数值 | 证据 |
|---|---|---|
| RC 头 | **32 B**（`next/prev` 16 + `rc:u32`/`size:u32` 8 + `kind/marked/pad` 4 + `young_idx:u32` 4） | `runtime/rt_internal.h:500-509`、`docs/runtime.md:21-37` |
| 头压缩收益 | 64→32 B 使 gcbench RSS 41.7→34.8 MB（−16.6%） | `docs/runtime.md:175-176` |
| 48 B 中间方案 | **判负**：RSS 只 −6.7%，验收线 8%；且 `marked` 高位存 young 下标，压 u16 会静默 UAF | `docs/mem-rc-header.md:33-50` |
| 分 kind freelist | str 16 档（≤128 B）、list 8 槽/4 槽/普通三池、dict 池、float 盒池；上限 512 | `runtime/rt_core.c:1199-1247`、`docs/runtime.md:108` |
| 记账粒度 | `alloc_since_gc += alloc_size + PYADAMAS_RC_HDR`，只对**被跟踪**对象；exact-RC 下 str/range/struct/无字段实例根本不进链也不记账 | `runtime/rt_core.c:2525-2530`、`:1356-1367`（`rc_leaf_untracked`）、`:2233-2246`（`rc_link` 的 untracked 分支） |
| GC 的根 | 帧记录（槽地址+临时区位图）+ `setjmp` 扫 callee-saved；`gc_stack_top` 只当「GC 已初始化」的守卫，**不扫整段栈** | `runtime/rt_core.c:3622-3640`、`:3603-3606`、`:4315` |
| 保守面 | 只有 unknown 槽 / 未精确化的字走 `gc_mark`（哈希查 `gc_tab`）；精确堆槽走 `gc_mark_direct`（直接读头，无哈希） | `runtime/rt_core.c:3552-3575` |
| RC 索引 | 页表 + 16 B 槽位图，命中 1 次访存（不是概率结构） | `runtime/rt_core.c:1608-1637` |

### 1.5 度量现状（这是本主题最重要的现实）

- `instructions:u` 不可用：`perf_event_paranoid=4`（本机实测 `cat /proc/sys/kernel/perf_event_paranoid` → 4），`checkall --perf` 会 12/12 MISSING（`docs/next-round-plan.md:26`）。0.951 已加 `probe_perf()`（`tools/checkall.sh:178-188`）改为 SKIP，但**基线本身仍需 perf**（`tools/perf_baseline.txt`）。
- 现有脚本：`tools/abbench.sh`（独立 worktree + `--rebuild` + 每轮打乱 + 奇偶交换 + BURST=5 + 中位/p25，`tools/abbench.sh:26-29,91-119`）、`tools/quickbench.sh`（同版本 min-of-N，`tools/quickbench.sh:26-37`）、`tools/flagbench.sh`（单开关 A/B）、`tools/checkall.sh --perf`（12 基准 × 3 轮 min）。
- 自检噪声带：文档口径 ±2%（`docs/regalloc-architecture.md:285`）；单轮绝对值可差 2 倍（`bench/compare/RESULTS-0.951.md:37`）。
- **没有**的指标：RSS 峰值、minor/major fault、分配次数（按 kind）、GC pause 分位、D1/LL cache miss、退出前 peak live。`PYADAMAS_GC_STATS` 有每轮 ms + `avg_ms/max_ms`（`runtime/rt_core.c:915-954`），`PYADAMAS_RC_STATS` 有慢路径 inc/dec 计数（**只统计落回慢路径的**，`docs/rc-cost-analysis.md:43`），都不是结构性改动的充分判据。

### 1.6 与本主题直接相关的已判负条目（不重试）

| 条目 | 结论 | 出处 | 本文如何避开 |
|---|---|---|---|
| RA_SPLIT / RA_GRAPH / 池容量第三层 | +27~28%；6→3 只掉 0–8%（容量不是瓶颈） | `docs/regalloc.md:248-265`、`docs/regalloc-architecture.md:335-375` | §3 只做 shrink-wrap（不动分配算法） |
| RA_OPT 默认化 | classic +3.2%、realistic −0.0%；根因白名单只收 Int/Bool | `docs/next-round-plan.md:92-100` | 不碰 |
| 堆槽提升 | −5.5%（池饱和） | `docs/regalloc-architecture.md:258-272` | 不碰 |
| GC 阶段 2 / 标记位外移 | 后台线程再 −24%；外移判负 | `docs/concurrent-cycle-gc-design.md:266-311` | §3 不重启 GC 并发，只做控制面 |
| 分配池化（异常包装 80B） | +1.3% 更慢 | `docs/exc-path-performance.md:91-106` | 反证「自建分配器」不做 |
| 48 B RC 头 | RSS 只 −6.7% | `docs/mem-rc-header.md:33-50` | 不碰头布局 |
| 特化 SIMD / VECT 7 例 | 全失配 / 逐条判负 | `docs/experiment-switches.md:21,32` | 不碰 |
| IVSR、边界检查版本化、SIMD 模板 | 判负 / 未落地 | `docs/next-round-plan.md:364-373` | 不碰 |
| P1-A 槽号 vcall devirt | 跨类不健全、收益为零 | `docs/experiment-switches.md:61-76` | 不碰 |

### 1.7 五个必答问题的直接回答（细节在 §3）

**Q1 已知确定性漏洞？** 会直接导致「同输入不同输出」的只有两类：(a) `id()`（`builtin_reflect.cpp:276`）与无 `__hash__` 实例的 `hash()`（`rt_dict.c:138`）把**指针**交给用户；(b) 用户程序自己用未播种 `random`（`runtime/rt_random.c:135-153` 用 time+pid）。**不会**导致输出变化的：GC 触发点（只影响 RSS/统计）、`set` 迭代序（插入序，确定但与 CPython 不同）、浮点（无 FMA、无重结合）。**构建期**：`.file` 绝对路径（`codegen.cpp:559`）与 modcache 不含编译器版本（`tools/abbench.sh:71`）会让「同一源码、不同环境」字节不同——这是复现性问题，不是运行期不确定性。

**Q2 「GC 线程 −24% / 增量 −32~52%」说明什么？** 说明该方向的瓶颈是**内存系统**不是算法：增量标记把指令数只推高 5.7%（937.8→991.0M），cache-miss 却 +92%（433K→833K）；加线程后指令 +14%，miss 再 ×2.2（→1.92M），IPC 2.47→2.17（`docs/concurrent-cycle-gc-design.md:283-285`）。也就是 mutator 与 marker 争同一批 cache line/带宽，且 termination 仍是 STW。**所以低延迟 GC 应先改「减少被标记对象数/减少保守探针」而不是加线程**；而这两件事本质是 B 组的「消对象」。结论：本仓库**放弃**低延迟 GC 主线（与既有决策一致），只做控制面（`gc` 模块）。

**Q3 后端还有多少「白捡」？** 大头已经捡完（常量除法魔数、cmp+branch 融合、setcc、6 寄存器、无帧指针、32B 对齐、`%al` 省略、div0 守卫）。剩下的上限我估在**聚合 3–8%**（未实测），且集中在 fib/nqueens/collatz 三个 call/branch 密集例：shrink-wrap 3–6% fib、cmov if-conv 3–8% collatz、分支布局 1–3% 全局、peephole 1–2% 全局。**注意 fib 对 C++ 的 2.25× 不是调用开销**：gcc -O2 把 fib 展开成迭代+显式栈（`docs/ra-opt-design.md:212-213`），所以这条差距靠 ABI 优化追不平。

**Q4 度量子系统要不要改？** 必须改，且是本文第一优先级。12 基准 + `instructions:u`：指标拿不到（C7），覆盖面也不对（只有 `binary_trees`/`wordfreq` 是分配形；5 个 ≤8 ms 的例子里启动占 20%+）。补：callgrind Ir/D1/LL（确定性）、分配计数（按 kind）、RSS 峰值与 minor fault、GC pause 的 max/p99、以及 **A/A 空对照**。

**Q5 只能做一件事？** 做 §3-D1「四层判据 + 确定性计数器 + A/A 空对照」的**最小版**（1 人日可出结论）。理由：它同时是「消对象/消 RC」的判定前提——borrow 的教训（单例 −32.7%、daily 44 案 ±0%）本质就是判定口径失效，而 perf 消失把这个洞放大了。若必须选一个**代码**改动，选 §3-D2（`--static`），因为它隔离、可用纯墙钟判定。

## 2. 理论全景表

> 状态：**已有** = 已在默认路径；**已试判负** = 试过并归档；**未试** = 本仓库没做过。收益列凡不带 `[实测]` 的都是估算。

### 族 A：确定性（Determinism）

| 技术名 | 出处/代表 | 核心条件 | pyadamas 落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| Insertion-ordered dict/set | CPython 3.7+ / Rust IndexMap | 迭代序 = 插入序，哈希只决定桶 | `rt_dict.c:685-706` | 输出可复现（无收益，是正确性） | — | 与 CPython set 序不同 | **已有** |
| Deterministic hash (no seed) | FNV-1a + mix64 | 同值同哈希 | `rt_dict.c:76-161` | 省一次 getenv/初始化；跨进程稳定 | — | 无 collision-DoS 防护 | **已有** |
| Seeded/randomized hash | CPython SipHash + PYTHONHASHSEED | 进程随机种子 | 未接 | 安全（DoS） | 1 人日 | **破坏逐字节对拍**（set 序会变） | 未试（建议不做） |
| Content hash for str/bytes | 常见 | 键按内容而非指针 | `rt_dict.c:76-87` | 正确性 | — | — | **已有** |
| Identity hash escape hatch | CPython `id()` 派生 | 保留 `__hash__=None` 语义 | `rt_dict.c:130-160` | 兼容 | — | 指针入输出 | **已有（有洞）** |
| GC trigger by allocated bytes | Go pacer / GOGC | 触发点只依赖分配流 | `rt_core.c:2359-2410` | 可复现的收集点 | — | 阈值含 `temp_len`，历史相关 | **已有** |
| Pacer: target = live + (live+roots) | Go runtime | 用存活堆调频率 | `rt_core.c:4611-4618` | 大堆少扫、小堆不碎扫 | — | 与确定性正交 | **已有** |
| GC only at safepoints | Go / JVM | 显式安全点 | 单线程全同步；M>1 只在全静止 | `rt_core.c:4309-4313` | 确定性（单线程） | — | **已有（隐式）** |
| `gc.disable()/freeze()` 区间 | CPython gc module | 应用层控制收集 | 只有 env（`rt_core.c:3789-3824`） | 延迟可控 + 确定性收集点 | 2–3 人日 | 语义面扩张 | 未试 |
| finalizer 队列确定性 | Java ReferenceQueue | 析构排队可观测 | 无（RC 同步析构、GC 不跑用户代码） | — | — | — | **已有（更强）** |
| Deterministic `__del__` on cycles | CPython 会调 | GC 时执行用户代码 | 明示**不执行** | 确定性优先 | — | 与 CPython 差异 | **已有（契约）** |
| Stable sort | CPython TimSort | 相等键保序 | `rt_list.c:1288` | 输出可复现 | — | — | **已有** |
| FP contraction control | `-ffp-contract=off` / `FP_CONTRACT` | 禁止 FMA 融合 | 无 FMA（无 `-mfma`） | 位级可复现 | — | 性能（放弃 FMA） | **已有（隐式）** |
| Fast-math opt-in | `-ffast-math` | 允许重结合/改序 | 只有 `VECT_FASTFLOAT`；`--fast-math` 是空实现 | 归约 −18% [实测] | — | 与 -O0 不一致 | **已有（opt-in）** |
| Path-free debug info | `-fdebug-prefix-map` / `-ffile-prefix-map` | 汇编不含绝对路径 | `codegen.cpp:559` 发绝对路径 | 构建可复现 | 0.5 人日 | 调试器改路径 | 未试 |
| Reproducible cache key | Bazel/Nix 思路 | 键覆盖全部输入 | modcache 不含编译器版本 | 度量可信 | 0.5 人日 | 缓存命中率下降 | 部分 |
| Determinism regression test | LLVM `-fno-...` 对拍 | 同输入多跑逐字节同 | 无（`gc_strategy.sh` 只比策略间） | 抓指针泄漏进输出 | 1 人日 | 无明显 | 未试 |

### 族 B：ABI / 调用约定

| 技术名 | 出处/代表 | 核心条件 | pyadamas 落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| Callee-saved shrink-wrapping | LLVM/GCC shrink-wrapping | 只在需要路径上 push/pop | `block.cpp:391-397` 入口全压 | fib 3–6%（估），call 密集例通用 | 4–6 人日 | CFI/帧记录/异常展开三同步 | 未试（已知需求） |
| Tail call / musttail | LLVM `musttail`、Chez | 尾位调用不建帧 | 无 | 栈深与 1 条 `call/ret` | 3 人日 | **traceback 深度可观测**（CPython 语义） | 未试（建议不做） |
| Red zone for leaf frames | SysV ABI 128B | 叶子不再 `subq` | 未用 | 每条 call 边省 1–2 条 | 2 人日 | 信号/异常展开会踩红区 | 未试 |
| Frame-pointer omission | `-fomit-frame-pointer` | CFI 完整 | **已有** | nqueens 类 | — | — | **已有** |
| Stack alignment invariant + 自检 | SysV + `ud2` probe | call 时 rsp≡0 | `stack-alignment.md:143-209` | 防 `movaps` 崩 | — | — | **已有** |
| Hidden env reg (`%r10`) | 私有 ABI | 不占参数位 | `codegen.md:218` | 闭包零成本 | — | 与 C 互操作需 shim | **已有** |
| `%al` zeroing elision | SysV varargs | 仅变参需要 | `call.cpp:332`（-O2 已省） | 1 条/调用 | — | — | **已有** |
| Signature freeze across modules | 本仓库约定 | 只回填本模块签名 | `codegen.md:833-836` | ABI 稳定 | — | 跨模块 unknown 变慢 | **已有（约束）** |
| sret / MEMORY class | SysV | >2 eightbyte 走内存 | `call_abi.cpp` | 正确性 | — | — | **已有** |
| Per-M heap + TLS IE | 本仓库 P2 | 每 M 一份记账 | `rt_core.c:367-435`、`call_rc.cpp:21` | M 扩展性 | — | 跨 M 引用路由 | **已有（opt-in）** |
| Cross-module ABI versioning | module_abi=2 / format=20 | 改 ABI 必 bump | `next-round-plan.md:18` | 兼容 | — | 需重编全部 .o | **已有（约束）** |

### 族 C：指令选择 / 代码布局（机器层）

| 技术名 | 出处/代表 | 核心条件 | pyadamas 落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| Constant-divisor magic multiply | Granlund-Montgomery | 除数为常量 | `div_const.cpp` | idivq 47.6%/71.9% 采样消失 [实测] | — | 已验证 3e7 组 | **已有** |
| cmp+branch fusion | 常见 peephole | cmp 结果单用 | `codegen.md:80` | 每条比较省 3 条 | — | — | **已有** |
| setcc for bool materialization | x86 | 结果为 0/1 | `codegen.md:594` | — | — | — | **已有** |
| lea for scaled address | x86 | `base+idx*8` | 已用寻址模式 | — | — | — | **已有** |
| Late peephole over MIR | LLVM PeepholeOptimizer | 结构化指令流 | `mach_instr.h:202-246` 已有 `MachFunc` | 1–2% 聚合（估） | 3–5 人日 | 字节不变铁律；收益小 | 未试（机制缺失） |
| Branch layout / cold splitting | PGO/BOLT、`__builtin_expect` | 有概率信息 | 无（源码序 fallthrough） | 1–3%（估） | 3–4 人日 | **布局位移 ±10–17% 噪声** | 未试 |
| cmov if-conversion | LLVM `cmov`、if-conv | 两侧无副作用且便宜 | 只有累加器 ±1 菱形（`if_convert`） | collatz 3–8%（估） | 4 人日 | 求值顺序/异常时机改变 | 未试 |
| Loop unrolling | 编译器常规 | 小 trip count 已知 | 无（VECT 只做向量化） | 1–3%（估） | 3 人日 | I-cache；与 VECT 冲突 | 未试 |
| Function/loop alignment (32B) | 本仓库 0.163 | 热入口对齐 | `block.cpp:350/546` | nqueens 10% 已兑现 | — | 冷函数白付 padding | **已有** |
| PGO / BOLT | LLVM BOLT | 需要 profile | 无（perf 不可用！） | 5–15%（业界） | 10+ 人日 | **本机无法采集 profile**；可复现性 | 明确不做 |
| `-march`/AVX2 全面默认 | gcc | 目标机支持 | 只有 `PYADAMAS_AVX2` 门控 | 数值核 | — | 可移植性/输出变 | 明确不做 |

### 族 D：启动 / 链接 / 系统接口

| 技术名 | 出处/代表 | 核心条件 | pyadamas 落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| Static link (`-static`) | Go/Rust 默认 | 无 dlopen 需求 | `build.cpp:959-968` 两条链接路 | 启动 −0.15~−0.35 ms（估） | 2–3 人日 | cffi/NSS、体积 +1 MB | 未试 |
| `--gc-sections` 默认化 | 链接器 | 无 dlsym 兜底 | `build.cpp:935`（opt-in） | 体积 −X%（估 <20%） | 1 人日 | dlsym 保守关闭已实现 | 未试（已有机制） |
| Direct-ld（省 gcc 驱动 11 ms） | 本仓库 | 复刻 ld 命令行 | `build.cpp:959-962` | 编译期，不是运行期 | — | — | **已有** |
| Lazy binding (`-z lazy`) | 默认 RELRO 关了 | 首调延迟 | Ubuntu 默认 BIND_NOW | 省启动解析，付首调 | 0.5 人日 | 安全（RELRO） | 未试 |
| TLS initial-exec | `-ftls-model=initial-exec` | 不 dlopen 运行时 | `call_rc.cpp:21-25` | 1 条指令 | — | — | **已有** |
| 启动期惰性化 | Go/Rust runtime | 首用才初始化 | `pa_register_literals` 全量 O(#lit) | 小（#lit 少） | 1 人日 | 复杂度 | 未试 |
| THP for heap | `MADV_HUGEPAGE`、glibc `malloc.hugetlb` | 堆 ≥2 MB 且系统 `madvise` | 无 | 大堆 TLB −X%（估） | 1 人日 | RSS 上升、基准失真 | 未试 |
| `mallopt(M_ARENA_MAX)` for M>1 | glibc | 多 M 时防 arena 爆炸 | 无（只在测量脚本里设） | M≥4 RSS −10~30%（估） | 1 人日 | 分配竞争 | 未试 |
| `malloc_trim` after major | glibc | 长驻进程 | 无 | RSS 回落 | 1 人日 | 时间抖动 | 未试 |
| IO buffering | stdio | 全缓冲 | `fwrite` 到 stdout | 已有（管道下全缓冲） | — | tty 行缓冲 | **已有** |

### 族 E：度量方法学

| 技术名 | 出处/代表 | 核心条件 | pyadamas 落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| Callgrind Ir（确定性指令数） | Valgrind | 不需 perf_event | 本机可用（已探通） | **替代 instructions:u** | 1 人日 | 50–100× 慢，只能小输入 | 未试 |
| Cachegrind D1/LL miss | Valgrind | 同上 | 同上 | 解释「指令少但更慢」 | 0.5 人日 | 模拟≠真机预取 | 未试 |
| asm 逐字节 gate | 本仓库纪律 | 两侧 `--rebuild` | `tools/flagbench.sh` 已在用 | 零假阳性 | — | 只证「没变」 | **已有** |
| 指令多重集比较 | 编译器等价性检查 | 顺序无关 | 未做 | 区分「布局位移」与「真省指令」 | 0.5 人日 | 需归一化寄存器名 | 未试 |
| A/A 空对照 | 实验方法学 | 同一二进制跑两遍 | `abbench` 未做 | 标定当轮假阳性带 | 0.5 人日 | 无 | 未试 |
| min 与 median 双报 + 同号 | 统计纪律 | 两统计量同向 | `abbench` 只报 median/p25 | 抗干扰尖峰 | — | 无 | 部分 |
| 确定性运行期计数器 | gprof/PGO counters | 计数不依赖时间 | `PYADAMAS_RC_STATS/GC_STATS` 部分 | 结构性改动的硬指标 | 2 人日 | 计数本身有开销 | 部分 |
| RSS / minor fault | getrusage | 确定性 | 无 | 「消对象」的正指标 | 1 人日 | THP 影响 | 未试 |
| 分配次数按 kind | DHAT/heaptrack | 需插桩 | 无 | 同上 | 1–2 人日 | 开销 | 未试 |
| GC pause 分位 | Go `GODEBUG=gctrace` | 每轮 ms | `PYADAMAS_GC_STATS` 有 max_ms | 延迟承诺 | 0.5 人日 | — | **部分已有** |
| 基准代表性（12 vs daily 44） | 本仓库教训 | 合成为主 → 日常为准 | borrow 教训 | 防「只对合成有效」 | — | — | **已有（纪律）** |

## 3. 逐项可行性分析

### D1【P0·机制建设】四层判据度量链 + 确定性计数器 + A/A 空对照

**现状证据**：perf 不可用（C7）；`abbench` 只报 median/p25（`tools/abbench.sh:118-119`）；无 RSS/分配计数；布局位移单例 ±10–17%（`docs/ra-opt-design.md:244`）。
**算法要点**（伪代码级）：
```text
layer1: build A,B with --rebuild; asm_A == asm_B ? effect := 0 (stop)
layer2: multiset(instr_A) == multiset(instr_B) ? claim nothing (layout-only)
        else report delta_instr_static, delta_text_bytes
layer3: valgrind --tool=callgrind --cache-sim=yes ./A_small  -> Ir, D1mr, LLmr
        (小输入：把 bench 的 N 缩到 callgrind 可跑的 1/1000)
layer4: taskset + A,B alternating, shuffle, BURST, N>=21 -> {min, median}
        claim only if sign(min)==sign(median) and aggregate>=2%
layer0: A/A null run (same binary twice) -> 当轮噪声带; 落在带内一律 '不可判'
```
**落点**：`tools/abctl.sh`（新，壳层）、`tests/determinism.sh`（新）、`runtime/` 只读计数器（`PYADAMAS_ALLOC_STATS`）。**不改 codegen**。
**预期收益**：不改性能，但把「消对象」从不可判变为可判；后续每条建议的验收都靠它。
**成本**：3 人日（最小版 1 人日：layer0+layer2+layer4 与一次 callgrind 跑通）。
**风险**：callgrind 与真机 cache 层次不同（模拟 L1/L2/LL，无预取）→ 只用于**方向**判断；计数器若默认开会有开销 → 必须默认关、`-1` 惰性判断（照抄 `pa_diag_rc_on` 的写法 `rt_core.c:2573`）。
**验证**：跑一次 `--static` A/B（已知有 ~0.2 ms 启动差）与一次「ABA 空改动」，看四层判据是否分别给出「可判/不可判」。
**与判负关系**：borrow 的「单例 −32.7% vs daily ±0%」正是缺 layer4 的全集与 layer0 的噪声带（`docs/experiment-switches.md:18`）。

### D2【P1·收益兑现】`--static` 产物链接与启动削减

**现状证据**：启动 0.82 ms（`bench/RESULTS.md:7`）/~0.5 ms（`docs/daily-corpus.md:126`）；小基准 2.3 ms（`RESULTS-0.951.md:13,16`）；产物 232 KB、PIE、`BIND_NOW`、3 个 NEEDED so（本机对 `/tmp/pyadamas-quickbench/str_build` 的 `readelf` 实测，只读检查）。
**算法要点**：链接期加 `-static`（或 `-static-pie`）→ 去掉 ld.so 与 `libm/libgcc_s/libc` 的符号解析；`--gc-sections` 一并开（`build.cpp:935` 已有机制）。不动 codegen、不动 rt.o。
**落点**：`src/driver/build.cpp:887-975` 的 `link_program()`；新增 `PYADAMAS_STATIC=1` 门控 + manifest 行（`build_manifest.cpp:173` 同款）。
**预期收益**：启动 −0.15~−0.35 ms（估算，未实测）→ `binary_trees`/`fasta`/`matmul` 各 6–15%，12 基准合计 0.3–0.7%（估算）；daily 44 案 1–4%（估算，短脚本多）。
**成本**：2–3 人日（含 cffi/dlopen 的报错路径与 win64 不受影响的门控）。
**风险**：`cffi`/`from c import` 用 `dlopen(RTLD_DEFAULT)`（`build.cpp:933-935`）在静态产物下必须显式失败退出（不能静默 dlsym 到空指针）；`socket.getaddrinfo` 静态 glibc 的 NSS 警告；体积 +~0.8 MB。
**验证**：layer1（asm 相同）+ layer4（N=21，`min` 与 `median` 同号）；`tests/run` 全套 + `ctest`（cffi 相关组必须显式 SKIP 或报错）；`size` 与 `readelf -d` 现状对比。
**与判负关系**：无前例；不与任何判负项冲突（不动生成代码）。**注意**：这是「小基准占比高」的效应，必须同时报 daily 44 聚合，否则就是 borrow 式的「只对合成有效」。

### D3【P1·收益兑现】callee-saved shrink-wrapping

**现状证据**：序言一次性 push 全部用到的 callee-saved（`src/backend/block.cpp:391-397`）；fib 实测 push 27% / pop 15%（5 寄存器，`docs/ra-opt-design.md:208`），1 寄存器仍 0.962×（`:209`）；gcc 把 fib 变迭代（`:212-213`）所以对 C++ 的 2.25× 追不平。
**算法要点**：
```text
// 只在「使用该 callee-saved 的块」的支配边界上保存
entry: subq frame           // 不变，rsp 仍不动
  ... 不需要寄存器的路径直接 ret
hot_path: push rbx (once)   // 用标记位防二次 push
          ... body ...
          pop rbx; ret
```
实现要点：因为 `rsp` 全程不动（C4），**不能**用 push/pop 改变 rsp —— 必须改成「在帧内预留 save 槽 + 在路径上 `movq %rbx, save_off(%rsp)`」并在 CFI 里用 `.cfi_offset` 描述「该 PC 处 rbx 已保存」。这是与 LLVM shrink-wrap 的关键差异（那边可以改 rsp）。
**落点**：`src/backend/block.cpp`（序言/尾声）、`src/backend/regalloc.cpp`（`n_saved_regs_` 与 save 槽分配）、CFI 发射点（`cfi_offset`）。**pass 插点**：在 `assign_slot_regs()` 之后、`layout_frame()` 之前做「callee-saved 使用块集合 → 支配边界」分析（`block.cpp:251-316` 之间）。
**预期收益**：fib 3–6%、nqueens 1–3%、binary_trees 1–2%（估算，未实测）；12 基准聚合 ≈0.3%。
**成本**：4–6 人日（CFI 最容易错）。
**风险**：(a) CFI 描述错 → gdb/traceback 展开断（`tests/cfi` 会抓）；(b) 帧记录（`pa_frame_top`）不涉及寄存器，但 `gc_scan_registers` 靠 setjmp 快照，若某路径寄存器未保存而值已死则无害、值活着则**必须**保存——支配边界分析要保守（宁可多保存）；(c) 与 `has_handlers` 门禁叠加（`codegen.md:88`）。
**验证**：layer1（asm 必变）+ layer2（指令数应降）+ layer4；`PYADAMAS_ALIGN_CHECK=1` 全套件；`tests/cfi` + `tests/exc/z1_rt/run.sh`；fib/nqueens/binary_trees 单例 N≥21；回退条件：任一例 median 变慢 >2% 且 p25 同向 → 撤销。
**与判负关系**：RA_OPT 判负的根因就是「叶子白付税」（`docs/ra-opt-design.md:208-211`），shrink-wrap 正是该判负文档点名的前置条件；**不是重复提议，是补上被判负方案缺的那一半**。

### D4【P1·机制建设】`gc` 模块与控制面（把 GC 变成保险丝）

**现状证据**：只有环境变量（`runtime/rt_core.c:3789-3824`）与内部 `pa_gc_collect`（`:4662`），stdlib 无 `gc.py`；`PYADAMAS_GC_STATS` 已给每轮 ms/`max_ms`（`:915-954`）。
**算法要点**：`gc.disable()` 走 `gc_off_req`（与 `PYADAMAS_GC_DISABLE` 同一份判定，`runtime/rt_core.c:3854-3855`；效果见 `docs/runtime.md:1033`），`gc.enable()` 恢复并**重置** `alloc_since_gc=0`（保证 enable 后触发点确定），`gc.collect()` → `gc_collect(1)`，`gc.set_threshold(n)` → 覆盖 young（major=4n，同 `rt_core.c:3810-3815` 的口径），`gc.stats()` 返回上次/累计计数。全部走既有 C 入口，**零 codegen 改动**。
**落点**：`runtime/rt_gc_mod.c`（新 TU，需进 `CMakeLists.txt:258` 的 `PYADAMAS_RT_PARTS`）+ `stdlib/gc.py` + `stdlib/sigs/gc.pysig`（照 `native-stdlib-cookbook.md` 的 (b) 方案）。
**预期收益**：不直接提性能；把「GC 何时发生」从环境依赖变成程序可控，从而让延迟敏感区段（如 IO 循环）可确定性关闭。对 `gcbench` 类负载可测「关闭后 max pause = 0」。
**成本**：2–3 人日。
**风险**：(a) `gc.disable()` 后环泄漏 → 必须文档化「会漏环」；(b) 语义面扩张需 lead 拍板（§6-Q3）；(c) 与 `PYADAMAS_GC_STRATEGY` 的优先级要写死（建议：显式 API > env > 默认）。
**验证**：`tests/run/gc_control.py`（disable 后环不回收、enable+collect 后回收、输出与 CPython 一致——CPython 的 `gc` 语义可对拍子集）；`ctest` 新增一项；`gc_strategy.sh` 扩一行；判据用**计数器**（`PYADAMAS_GC_STATS` 的 runs 数）而非墙钟。
**与判负关系**：不与「GC 阶段 2」冲突——那是并发化，这是控制面。

### D5【P2·收益兑现】MIR late peephole（`MachFunc` 上的一遍）

**现状证据**：`MachFunc` 已是结构化 MIR，`render()` 有「逐字节不变」铁律（`src/backend/mach_instr.h:9,202-246`）；今天没有 peephole（全仓 grep 无命中）。
**算法要点**：只在**单个基本块内**（`MItem` 的 Label 之间）做局部重写：`movq %r,%r`→删；`movq $0,%r`→`xorl %r32,%r32`；`addq $0`/`imulq $1`→删；`movq %r,%r2` + 紧接 `movq %r2,%r3`→折叠；`testq`+`je` 与紧邻 `cmpq $0` 合并。**必须**跳过 `kRaw`/注释/标签边界，并保持 `.loc` 关联（`codegen.md:689`）。
**落点**：`src/backend/mach_emit.cpp`（新增 `peephole(MachFunc&)`）在 `render(emit_.out)` 之前调用（`src/backend/codegen.cpp:958`）。**默认关**（`PYADAMAS_PEEPHOLE=1`），flag-off 逐字节不变。
**预期收益**：1–2% 聚合（估算）；`mov` 类冗余在 6 寄存器高压代码里更常见。
**成本**：3–5 人日。
**风险**：(a) 删掉「有副作用」的 mov（如 `%al` 约定、`movq %rax, -16(%rsp)` 的 rc 写回）→ 必须白名单操作码 + 只处理 reg-reg；(b) 改变指令数会移动布局 → 用 layer2 判「真省」；(c) 与 `render` 字节铁律冲突 → 全部新路径默认关。
**验证**：layer1（flag-off 全 12 基准 asm 逐字节同）+ layer2（指令多重集应减少）+ layer4；`difftest` 全量。
**与判负关系**：无前例；但优先级低于 D3，因为收益上限低且与 D3 共享「布局噪声」风险。

### D6【P2·收益兑现】分支布局与冷块分离

**现状证据**：块按 IR 顺序发射，`if` 的正体 fallthrough、else 跳转（`src/backend/block.cpp` 的块循环）；无 `__builtin_expect` 等价物、无 PGO。
**算法要点**：对 `Branch` 终结符，若两个后继中一个是「循环外/含 `panic`/含 `call.rt` 冷调用」则把它排到函数尾部（cold section 或 `.text.unlikely`），热后继 fallthrough。判据只用静态信息（块是否含调用、是否在循环内、是否 EH landing）。
**落点**：`src/backend/block.cpp` 的块发射顺序 + `layout` 阶段。
**预期收益**：1–3%（估算）；对 collatz/nqueens 这类分支密集例可能更高，但**无法与布局位移区分**。
**成本**：3–4 人日。
**风险**：**这是本文风险最高的收益项**——本仓库有 ±10–17% 布局位移先例（`docs/ra-opt-design.md:244`、`docs/inline-devirt-design.md:73,165`），任何「重排」都可能在单例上量出假收益/假回归。必须 layer2+layer4 双判据，且以 12+44 全集聚合为准。
**验证**：layer0 先跑 A/A 标定当轮噪声；只接受「指令多重集不变 + 全集聚合 ≥2% + 逐例同号过半」。
**与判负关系**：`abbench.sh` 头部就记录了「布局位移误判成 17% 回归」（`tools/abbench.sh:7`），本项必须以此为前提。

### D7【P2·收益兑现】cmov if-conversion（asm 级 select 菱形）

**现状证据**：IR 级 `if_convert_accumulators` 只处理累加器 ±1 菱形（`docs/optimization-roadmap.md:213-222`）；`collatz.steps` 的 `if n % 2 == 0` 是不可预测分支（`bench/compare/collatz.py:9-13`），对 Go 慢 2.66×（`RESULTS-0.951.md:14`）。
**算法要点**：匹配 `cmp; jcc L; mov A; jmp M; L: mov B; M:` 且 A/B 均为**无副作用的值**（寄存器/立即数）→ 改 `cmp; cmovcc`。只对 `int` 域，不碰 float（NaN 语义）与堆值（RC 副作用）。
**落点**：`src/backend/ops.cpp`（branch 发射）或 D5 的 peephole（更安全，因为看到的是最终指令流）。
**预期收益**：collatz 3–8%（估算），nqueens 1–3%；其余基本 0。
**成本**：4 人日（含判定健全性）。
**风险**：cmov 把「分支预测成功时 0 周期」变成「必付一次 load/cmov」——在**可预测**分支上是负收益，必须只对「两侧都是寄存器/立即数」且分支密度高的形状开，且默认关。
**验证**：collatz 单例 N≥21（layer4）+ layer2（指令数应降）；difftest 全量；回退条件：collatz median 未改善或任一例 >+2% → 撤销。
**与判负关系**：无前例；与 `if_convert` 的既有门禁同源，不重复。

### D8【P2·机制建设】构建可复现（路径无关 + 缓存键完整）

**现状证据**：`.file 1 "<绝对路径>"`（`src/backend/codegen.cpp:557-559`）；modcache 键不含编译器版本（`tools/abbench.sh:71-73` 明确警告「会量出完全相同的二进制」）。
**算法要点**：`--remap-path-prefix=<srcroot>=.`（或直接发相对路径）让 `.file` 只含相对路径；modcache 键追加 `compiler_version + git_describe + rt.o 内容哈希`（已有 `file_digest` 工具，`build.cpp:910` 在用）。
**落点**：`codegen.cpp:559`、`src/driver/build_cache.cpp`。
**预期收益**：0 性能；让「同源码 → 同 asm 字节」在换目录/换构建后仍成立，A/B 与 bisect 才可信。
**成本**：1 人日（含 cache 失效验证）。
**风险**：调试器里源路径变相对（`docs/codegen.md:673-680` 的 addr2line 用法要跟着改文档）；缓存失效导致首次构建变慢（可接受）。
**验证**：同一源码在两个不同父目录各编译一次，`cmp` asm 与二进制（除 build-id）逐字节同；`tests/progcache.sh` 不回归。
**与判负关系**：无；这是让既有判负结论「可复算」的基础设施。

### D9【P2·机制建设】`M>1` 的确定性/资源边界（`mallopt` + 默认 M=1 提示）

**现状证据**：M>1 默认无 GIL、per-M 堆（`docs/experiment-switches.md:30-31`）；测量脚本固定 `MALLOC_ARENA_MAX=1`（`tools/checkall.sh:197`、`tools/abbench.sh`），**但运行的产物没有**——即「测量的多 M 行为」与「用户拿到的多 M 行为」不一致。
**算法要点**：`pa_gc_init` 里当 `pa_heap_per_m_fast && M>1` 时 `mallopt(M_ARENA_MAX, min(M,4))`；并在 `--help`/文档里给「要确定性就设 `PYADAMAS_VT_M=1`」。
**落点**：`runtime/rt_core.c:3826-3860`（`pa_gc_init` 的 per-M 段）。
**预期收益**：M≥4 时 RSS −10~30%（估算）；确定性不受损（M=1 行为不变）。
**成本**：1 人日。
**风险**：arena 数量下降 → 分配竞争上升，M=8 CPU-bound 可能变慢（须实测）；`mallopt` 必须在任何分配前调用（`pa_gc_init` 已是这个点，但 `pa_heap()` 首次分配可能更早——需核对）。
**验证**：`tests/mn_*` 一致性套件 + `tools/mn_cpu_scaling.sh`（已有）；RSS 用 `getrusage(RUSAGE_SELF).ru_maxrss`；判据「输出不变 + RSS 降 + cpu_ms 不劣化 >3%」。
**与判负关系**：不与 `HEAP_PER_M`/`VT_NO_GIL` 判负项冲突（那是功能面，这是分配器参数）。

### D10【P2·分析】32B 头 + 内联缓冲的 cache-line 代价（只测不改）

**现状证据**：2 元素 list 块 = 32+48+64 = 144 B（`docs/runtime.md:72-74`、`docs/mem-rc-header.md:26-28`），跨 3 条 cache line；头在 payload 前 32 B → 读 `rc` 常与 `len` 同行、读 `next/prev` 不常驻。
**算法要点**：不做布局改动（48 B 已判负）。只做 callgrind `--cache-sim=yes` 的定量：对 `binary_trees`/`gcbench` 小输入测 D1mr / LLmr，按 kind 归因；若 LL miss 占比 <5%，则「头布局」永远不是杠杆，写进文档封口。
**落点**：`tools/`（分析脚本），无源码改动。
**预期收益**：0 直接；封口一个反复被提起的方向（依赖 B 组的「消对象」来减少分配次数，而不是改头）。
**成本**：1 人日。
**风险**：cachegrind 的 LL 是统一 8 MB 模型，与真实 36 MB L3 不同 → 只看相对量。
**验证**：报告 D1mr/LLmr 与 `gcbench` RSS；若结论是「<5%」则写入 `docs/mem-rc-header.md` 作为后续封口依据。
**与判负关系**：为 48 B 判负补上「为什么 32 B 也不必再动」的量化。

### D11【P1·机制建设】确定性回归测试（`tests/determinism.sh`）

**现状证据**：`gc_strategy.sh` 只覆盖「策略间输出一致」；没有「同二进制多次运行输出一致」的测试；`id()`/`hash(instance)` 是已知指针出口（§1.2）。
**算法要点**：对一组用例（含 set 打印、dict 打印、`hash(obj)`、`id()`、异常 traceback、`__del__` 顺序）编译一次，跑 5 次，`cmp` stdout；再以 `PYADAMAS_GC_STATS=1` 比对 runs/minor/major 计数是否 5 次相同（**计数**确定，ms 不必相同）。
**落点**：`tests/determinism.sh` + `ctest` 一项；用例放 `tests/run/det_*.py`。
**预期收益**：0 性能；把「同输入不同输出」变成 CI 红灯。
**成本**：1 人日。
**风险**：`id()` 用例必须**不**打印原始值（否则测试本身不稳定）——用 `id(x) == id(x)` 与「是否落在堆地址范围」来断言；`random` 用例必须播种。
**验证**：自我验证——故意在 lowering 里把一个指针打印出来，看测试是否红。
**与判负关系**：无；但它让 `PYADAMAS_VECT_FASTFLOAT` 这类「改序」开关的边界有据可依。

### D12【P2·分析】`--fast-math` 清理（删或实现，二选一）

**现状证据**：`prog.fast_math` 只进 manifest 与缓存键，无消费者（§1.2）。
**算法要点**：要么**删掉**这个 flag（连带 manifest 行），要么实现为 `VECT_FASTFLOAT + 归约重结合` 的别名并**明确文档化**它改变结果。
**落点**：`src/main.cpp:820`、`src/driver/build.cpp:407`、`src/lower/lower.h:56`。
**预期收益**：0；消除「以为开了 fast-math 其实没有」的误判。
**成本**：0.5 人日（删）。
**风险**：删 flag 会改变 CLI 兼容（无人依赖，风险极低）。建议**删**，并把 FASTFLOAT 的语义写进 `docs/experiment-switches.md`。
**验证**：`--help` 与 `tests/opt_levels.sh`；`grep fast_math` 归零。
**与判负关系**：无。

## 4. 推荐实验序列

### 4.0 先立判定协议（所有实验共用，违反即结论作废）

| 层 | 判据 | 命令/工具 | 何时足以作结论 |
|---|---|---|---|
| L0 | A/A 空对照：同一二进制跑两遍 | `tools/abctl.sh aa`（新） | 给出当轮噪声带；带内一律「不可判」 |
| L1 | asm 逐字节 | `cmp` 两侧 `--rebuild` 产物 | **相同 → 效应为 0，停止**（borrow 的 flag-off 纪律） |
| L2 | 指令多重集 + `.text` 字节数 | `objdump -d` 归一化后排序比较 | 多重集相同 → 只可能布局位移，**不得声称收益** |
| L3 | 确定性动态计数 | `valgrind --tool=callgrind`（Ir/D1mr/LLmr）或运行期计数器 | 小输入即可；判「工作量是否真降」 |
| L4 | 墙钟 | `taskset` + 交替 + 打乱 + BURST + N≥21，`min` 与 `median` 双报 | 两统计量同号 + 12 基准聚合 + daily 44 聚合 |

- **为什么必须四层**：本机 perf 不可用（C7），而布局位移单例可达 ±10–17%（`docs/ra-opt-design.md:244`）——L4 单独无法把 3% 的真效应从 10% 的布局噪声里分出来；L2/L3 与布局无关，正好补这个洞。
- **callgrind 已在本机探通**（`valgrind --tool=callgrind /bin/true` → `I refs: 149,795`，确定性）。代价是 50–100× 慢 → 只跑缩小的输入（例如把 bench 的 N 缩到 1/1000，保持同一热循环）。
- **对「消对象」类改动的额外要求**：必须给 ①分配次数（按 kind）②RSS 峰值 ③minor/major GC 次数 三个数，缺一不可——因为这类改动的收益可能表现为「指令数不降但 miss 降」。

### 4.1 P0（先做什么才能解锁什么）

| 步 | 内容 | 类型 | 依赖 | 验收 | 回退 |
|---|---|---|---|---|---|
| P0-1 | D1 最小版：L0+L2+L4 脚本 + 一次 callgrind 跑通 | 机制 | 无 | 用「ABA 空改动」自证：L1 判 0、L2 判同、L4 判不可判 | 无（不动生成代码） |
| P0-2 | D11 确定性测试 | 机制 | 无 | 故意注入指针输出 → 必红；正常树 5/5 绿 | 删 `tests/determinism.sh` |
| P0-3 | D1 完整版：分配/RSS/GC 计数（默认关） | 机制 | P0-1 | 关时 asm 逐字节不变；开时计数可复现（5 次相同） | 关掉 env 即回到基线 |

**解锁关系**：P0-1 之后，D3/D5/D6/D7 才有可信验收；P0-3 之后，「消对象」（B 组）与「消 RC」（A 组）才能被判定。P0-2 让 D11 成为后续所有语义改动的护栏。

### 4.2 P1（收益兑现，按 ROI）

| 步 | 内容 | 类型 | 依赖 | 验收阈值 | 回退条件 |
|---|---|---|---|---|---|
| P1-1 | D2 `--static`（opt-in） | 收益 | P0-1 | L1 同、L4 `binary_trees`/`fasta`/`matmul` 各 ≥5% 且 `min`/`median` 同号；12 基准聚合 ≥0.3%；daily 44 ≥0.5% | 任一例聚合为负 → 保持 opt-in 不默认 |
| P1-2 | D3 shrink-wrap | 收益 | P0-1、C5 自检 | fib ≥3%、nqueens ≥1%、全集聚合 ≥0.2%；`tests/cfi` 与 z1_rt 全绿 | 任一例 median >+2% 且 p25 同向 → 撤销 |
| P1-3 | D4 `gc` 模块 | 机制 | 无 | 计数判据：disable 后 major 次数 = 0；enable+collect 后环被回收；输出与 CPython 子集一致 | 只留 env 路径 |

### 4.3 P2（低优先，收益天花板低或风险高）

| 步 | 内容 | 类型 | 依赖 | 说明 |
|---|---|---|---|---|
| P2-1 | D5 peephole | 收益 | P0-1 | 1–2%（估）；flag-off 字节不变是硬门槛 |
| P2-2 | D7 cmov if-conv | 收益 | P0-1 | 只对 collatz 类；必须默认关 |
| P2-3 | D6 分支布局 | 收益 | P0-1 + L0 噪声带 | 风险最高；没有 L2 判据不许做 |
| P2-4 | D8 构建可复现 | 机制 | 无 | 1 人日，先做（低成本高价值） |
| P2-5 | D9 `mallopt` + D10 cache 归因 | 机制/分析 | 无 | 各自 1 人日，可与主线并行 |
| P2-6 | D12 删 `--fast-math` | 清理 | 无 | 0.5 人日 |

### 4.4 每条建议的「最小可信实验」（≤1 人日，能否出可判定结论）

> 对任何**新增 pass**（D5/D6/D7 属此类），另加 `docs/optimization-roadmap.md:243-253` 的口径：① pass 前后做**函数级 IR/指令指纹**，指纹不变即「未生效」；② 0 命中必须有证据（最小形状用例证明判据能触发，或实测「本就没形态」）；③ 放宽判据必须配最小形状用例。

| 项 | ≤1 人日的最小实验 | 判据（可判定/不可判定） |
|---|---|---|
| D1 | 用同一二进制跑 A/A 两轮 + 对一次已知有差的 A/B（`RA_OPT`）走 L1/L2/L4 | 能复现「RA_OPT 在 classic 上 +3.2%」→ 工具可信；否则工具本身有问题 |
| D2 | 只做「hello world」的 `-static` 手动链接 + 两个产物各跑 101 次取 min | 启动差 ≥0.1 ms 且 `min`/`median` 同号 → 值得继续；否则放弃 |
| D3 | 只对 `fib` 一个函数手改序言（save 槽 + 支配边界） | fib 指令数（L3）下降且 L4 median ≥3% → 继续；只降指令不降墙钟 → 记「前端 bound」并停 |
| D4 | 只加 `gc.disable/enable/collect` 三个函数 + 一个测试 | `disable` 后 `PYADAMAS_GC_STATS` 的 major 次数 = 0，`enable+collect` 后环被回收 → 机制可用 |
| D5 | 只实现「`movq %r,%r` 删除」一条规则 | L2 指令多重集真降 且 L4 全集不劣化 → 再扩规则；否则收益 <噪声，停 |
| D6 | 只对 `if (cond) { return }`（early-exit）一种形状做尾部下沉 | collatz/nqueens 的 L2 分支数不变但 fallthrough 变热 → 用 L4 判；L4 不可判则归「不做」 |
| D7 | 只对 `x = a if c else b`（三目）一种形状 | collatz 的 L3 指令数与 L4 median 同向改善 → 继续；任一反号 → 停 |
| D8 | 两个不同父目录各编一次，`cmp` asm | 逐字节相同 → 完成；不同则定位到 `.file`/标签/哈希序 |
| D9 | 在 `gcbench` 上设 `MALLOC_ARENA_MAX=1` vs 默认，测 RSS | RSS 降 ≥10% 且输出/`mn_cpu_scaling` 不劣化 → 值得进 runtime；否则不做 |
| D10 | 对 `binary_trees` 缩小 1000 倍跑 cachegrind | LL miss 占比 <5% → 写「头布局不是杠杆」并封口；>15% → 转给 B 组（消对象） |
| D11 | 5 次重复运行 + 一个故意泄漏指针的补丁 | 泄漏补丁必红、正常树 5/5 绿 → 可用 |
| D12 | `grep fast_math` 后删 flag 跑 `tests/opt_levels.sh` | 删除后无编译错误、help 文案一致 → 完成 |
### 4.5 「机制建设」与「收益兑现」的分界（lead 要求显式区分）

- **机制建设**（不改生成代码、不承诺性能）：P0-1、P0-2、P0-3、P1-3（`gc` 模块）、P2-4、P2-5、D12。它们的验收是**可判定性**（能/不能得出结论），不是百分比。
- **收益兑现**（改生成代码或产物，必须给百分比）：D2、D3、D5、D6、D7。它们的验收必须走 L1–L4 全链，且**先声明目标值再测**（防止事后挑数字）。

## 5. 明确不做（及理由）

| 方向 | 为什么不做 |
|---|---|
| 自建 size-class 分配器 / bump arena / object pool 扩展 | 实测反证：80 B 展开包装池化后 **+1.3% 更慢**，因为 glibc tcache 一次 malloc ~40 cycles（`docs/exc-path-performance.md:95-104`）。bump arena 还要求「成批同生命周期释放」，而 RC 是逐对象释放，回收不了。 |
| 更低延迟 GC（并发标记 / 增量 / 后台线程） | 增量 −32~52%、后台再 −24%（`docs/experiment-switches.md:25,27`）；根因是 cache miss（433K→1.92M）与 termination STW，不是指令数（+5.7%）。这是内存系统问题，换算法/换线程救不回来（`docs/concurrent-cycle-gc-design.md:283-305`）。**已封口**（`docs/next-round-plan.md:366`）。 |
| 改 48 B / 更小 RC 头，或把 marked 挪出对象头 | 48 B 只 −6.7% RSS（`docs/mem-rc-header.md:47-50`）；标记位外移 0.710 已判负（`docs/concurrent-cycle-gc-design.md:311`）。 |
| 引入哈希随机种子（SipHash） | 会让 `set`/`dict`（含 unknown 键）的桶序变化，破坏「与 CPython 逐字节对拍」的可行性；而且本仓库的威胁模型里没有 collision-DoS。**要做也只在 `PYTHONHASHSEED` 显式设置时**，不改默认。 |
| `id()`/`hash(instance)` 改成稳定序号 | 会与 CPython 的「id 是地址、同进程稳定」语义背离更远；且用户代码拿 id 做身份键的场景会变慢。**只做测试护栏**（D11），不改语义。 |
| PGO / BOLT / 函数重排按 profile | 生成代码没有插桩式 profile 通路（`rt.o` 可以用 `-fprofile-generate`，但我们关心的是**用户程序**的生成汇编）；采样式又需要 perf，本机不可用（C7）。BOLT 还要重链接与可复现性让步。**没有 profile 的 PGO 是伪优化**。 |
| Tail call / musttail | 改 traceback 深度（可观测语义，`docs/codegen.md:683-689`），CPython 不保证；收益集中在少数尾递归形状，与「语义逐字节可比」冲突。 |
| `-march=native` / AVX2 全面默认 | 产物可移植性 + 输出可能变（FMA 收缩）；数值核已有 `PYADAMAS_AVX2` 门控与 `VECT`，不需要全局开。 |
| 把 `r8`–`r11` 全纳入分配池 / 图着色 / 区间分裂 | 与既有判负重复：池 6→3 只掉 0–8%（`docs/regalloc-architecture.md:346-357`）；RA_SPLIT +27~28%（`docs/regalloc.md:248-254`）。 |
| 帧记录搬出栈 / 每函数 prologue 调 runtime | 违背「非抛出路径零开销」（`docs/exc-frame-cleanup.md:175` F 方案已否决）。 |
| `--gc-sections` 立即默认开 | 机制已有但默认关（`build.cpp:930-937`）；收益只是体积/启动的零头，先做 D2 再看是否有增量，避免为 <1% 冒 dlsym 风险。 |

## 6. 开放问题（需 lead 拍板，最多 5 条）

1. **「确定性」的承诺边界**：是否把「`id()`/`hash(instance)`/`set` 迭代序在跨进程也稳定」写进语言契约？若承诺，就必须引入固定哈希种子 + 稳定 id（性能与兼容代价）；若不承诺，就应在 `docs/language.md:1236` 旁明确写「不可用于输出/持久化」，并由 D11 守住。
2. **`--static` 是否允许作为 opt-in 产物**：它破坏 `from c import`（dlopen）与 NSS，换来小基准 6–15%。要不要为「一次性脚本」场景单独提一个 `--static` 档？
3. **是否新增 stdlib `gc` 模块**（语义面扩张）——这是把 GC 变成「保险丝」的唯一应用层入口，但会引入一个 CPython 有、我们语义不完全一致的模块（环里的 `__del__` 永不执行）。
4. **性能验收闸门**：daily 44 聚合是否升为硬门槛（borrow 教训要求「通用性」），还是继续「12 基准 + 参考 daily」？这决定 D2/D3 能否默认化。
5. **`--fast-math` 删除 vs 实现**：删除最省事；实现则要接受「同源码不同 flag 输出不同」并写进实验开关表。

---

### 附：本文未做的事（纪律声明）

- 未运行任何构建、基准、测试、编译器（包括 `pyadamas asm`——它会写 modcache）；所有「现状」均来自源码/文档的只读阅读与既有实测数字。
- 未修改除本文件外的任何路径；未执行任何 git 写操作。
- 文中所有 `估算（未实测）` 均为按已知机理推算的量级，落地前必须按 §4.0 的 L0–L4 复测。
