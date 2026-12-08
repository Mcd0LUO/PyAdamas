# 表示 / 消对象 / 特化与优化器：技术全景与落地可行性

> 事实基线：`HEAD 78c22ef3`（0.951 + itertools.chain 那一笔），工作区干净。
> 本文只做分析，未改任何代码、未构建、未跑基准。所有行号以该 HEAD 为准。
> 数字只有两类：**引用文档/实测记录**（给 path:line 或 docs 引用），或**明确标注「估算（未实测）」**。
>
> 关键测量前提（lead 2026-12-08 补充）：本机 `perf_event_paranoid=4`，`perf stat -e instructions:u`
> 不可用（`docs/next-round-plan.md:358`）；过去「性能无回归」实际只有墙钟，噪声 2–3×。
> 因此本文 §4 的每条验收都给了**不依赖 perf 的判定路径**（callgrind 差分 Ir / asm 逐字节 / min-of-N）。

---

## 0. TL;DR

1. **先修判定，再谈优化**：写一个 `tools/irbench.sh`——对**编译产物**跑 `valgrind --tool=callgrind` 取确定性 `Ir`，
   配 `cmp` 逐字节 asm 对比 + `taskset` min-of-11 墙钟。≈1 人日，是所有后续条目的前置；没有它，下面每一条都无法结账。
2. **12 基准上「消对象」几乎没有靶子**：10/12 个基准源码里容器字面量 ≤3 个、只有 `binary_trees` 有类（且已 0.66× C++）。
   我这条线真正的头寸是「寻址 / 检查 / 中间对象」，不是逃逸分析。
3. **头号可做项 = strided 访问包**（仿射 BCE 系数域从 {0,±1} 扩到任意常量 K，`K·IV+off` + 复合寻址）：
   nbody 估算 −5~10%、matmul 不退化，3–4 人日，不改寄存器活跃性（这是过去两次判负的死因）。
4. **唯一有真实对象靶子的是字符串构造链**：`wordfreq` 每轮 2 次 str 分配（`str(x%1000)` + `"w"+`），
   融合成一次分配，估算 wordfreq −5~10%、daily B 类同向；3–4 人日。
5. **明确不做**：逃逸分析/SROA 类实例/栈分配/arena/CHIR/字段重排/SSO 扩容/驻留表——逐条理由在 §5（0 靶子或撞 ABI/语义）。

---

## 1. 现状事实

### 1.1 表示层：六条已固化的事实（任何方案都要从这里出发）

| # | 事实 | 证据 | 对「消对象」的含义 |
|---|---|---|---|
| A | **值 = 64 位裸字，没有 tag**；`None` 与 `0` 同表示 | `docs/compatibility.md:75` | 容器元素就是裸字；`list[int]` 已经是 i64 缓冲，**「未装箱容器」这件事早做完了** |
| B | 容器可**零拷贝重解释**（`list[int]` 直接当 `list[unknown]` 传参） | `docs/nan-boxing-design.md:759-764`（0.950 float-raw 回退根因） | 任何「逐元素 tag / 元素编码」方案都是**语义级改动**，不是表示层补丁 |
| C | RC 头 **32 字节**（不是 64） | `runtime/rt_internal.h:500-507`，`_Static_assert(sizeof(PyAdamasRc)==32)` 在 `:544` | 头瘦身已在 0.695 做完；`docs/mem-rc-header.md` 的 64B/48B 讨论**已过时** |
| D | 实例 payload = vtable + `n_fields*8`（+可选 dict 槽 8B） | `src/backend/call.cpp:209`（`8*(n_fields+1) + dict_off*8`） | 用户类字段**全是 8 字节字**，没有 packing 空间（§5 的「字段重排」因此不成立） |
| E | `str` 40B：pub@0 / len@8 / hash(SSO≤7 内联)@16 / data@24 / chash@32 | `runtime/rt_internal.h:251-270` | `+24 = data` 是 codegen 契约（`codegen.cpp:192`），改布局要动生成代码 |
| F | `dict` entry 32B（hash/key/val/prev/next）+ 开放寻址索引（8 位 hash tag） | `runtime/rt_internal.h:367-373` | 值已内联（无装箱）；剩余成本是探测与 hash |

配套已存在的「省对象」设施（**不要重复提议**）：

- 字面量永生 + 编译期算好 chash，落在 `.data.rel.ro`（`src/backend/codegen.cpp:163-199`：`rc=0x80000000`、`.quad chash`）；
- 运行时字符串 hash 懒缓存进 `chash`（`runtime/rt_dict.c:76-87`）→ **短串「每次重算 FNV」的问题已经不存在**；
- 池/freelist：`str_pool`（`runtime/rt_core.c:1010`）、`list_pool`/`dict_pool`、list 内联缓冲 4/8 槽（`runtime/rt_list.c:191-217`，176B/144B 合并分配）；
- 内联容器快路径：`gen_append_inline`（`src/backend/inline_containers.cpp:101`）、`gen_tuple_inline`（`:11`）、`gen_str_index_inline`（`:158`）；
- 索引维护可整模块关闭：`ir_module_can_skip_index_maint` → `pa_set_index_readonly`（`src/driver/build.cpp:774-783`、`src/backend/codegen.cpp:927`）——**纯静态类型模块的 `rc_index_put` 成本已经被消掉**。

### 1.2 IR 与 pass 基础设施（这才是「消对象」的真正地基）

- **IR 是「单赋值 vreg + 可变槽」**：每条指令产出新 vreg（`src/ir/ops.h:76-164`），Python 变量落槽 `slot_ty/slot_owned/slot_unknown`（`src/ir/types.h:216-222`）。vreg 天然单定义，**槽是内存层**。
- **没有 use-def 索引**：`src/ir/types.h:252-260` 明确记录 `inst_by_id/def_of/uses_of` 三张表在 0.3xx 已被删除（「已经没有任何读者」，重建曾占 ~20% 编译时间），只保留 `block_by_id`。→ 任何 last-use / 所有权 / 逃逸分析都得**每次自建**（O(指令数) 扫描）；现有 pass 直接线性找定义，如 `src/lower/list_suffix.cpp:21-27` 的 `def_of`。
- **不做 SSA**：`docs/next-round-plan.md:377` 把「SSA 化 / 槽位 SSA」列入「明确不做」。
- **pass 顺序**（`src/opt/opt.cpp`）：fold+DCE(`:243`) → inline#1(`:249`) → rewrite_direct_call(`:253`) → inline#2(`:257`) → self_unroll(`:266`) → exc_direct(`:277`) → **LICM**(`:282`) → forward_slot#1(`:286`) → forward_global(`:290`) → fuse_dict_bump(`:295`) → fuse_dict_tryget(`:300`) → ifconv#1(`:306`) → promote_globals(`:312`) → tryget#2(`:318`) → ifconv#2(`:325`) → **version_bounds**(`:329`) → **rotate_loops**(`:333`) → forward_slot#2(`:337`) → cse#1(`:341`) → [LOOP_OPT: dedup+cse / thread / **affine BCE**](`:345-363`) → rc_redundant_pairs(`:368`) → rc_unknown_specialize(`:373`) → fold(`:376`)。

### 1.3 已经做到哪一步（先 grep 再提议）

| 机制 | 状态 | 位置 / 证据 |
|---|---|---|
| 去虚拟化（守卫式叶子内联） | **已有**，obj_dispatch 的 `s.area()` 已展开成 3 路 vtable 守卫、命中路径无 call | `docs/inline-devirt-design.md:46-60`；`src/backend/vcall_inline.cpp:284`（只接 ≤2 候选） |
| 内联 | 已有，判据 48 条/12 块/24 位点/256 增长；放宽到 96 条判负（nqueens +1.8%） | `src/opt/inline.cpp:642-647`；`docs/inline-devirt-design.md:161-165` |
| 自递归单层展开 | 已有（opt-in），fib −27.9%~−29.0% | `src/opt/inline.cpp:761`；`docs/inline-devirt-design.md:117-129` |
| 仿射 BCE（`IV+off`） | **已有且默认开**（LOOP_OPT bit1）：matmul −25.0%、nqueens −8.9% | `src/opt/intloop_bce.cpp`；`docs/intloop-design.md:167-181` |
| 复合寻址 `base[idx+const]` | **没有**（IR 无此形态） | `docs/ivsr-negative-result.md:106-119` 明确列为未做的三条之一 |
| 容器内建按元素类型特化 | 已有 | `src/ir/rtfn.def:185-205`（`ListSumI64/ListSumF64/ListMinI64/ListMaxI64/ListContainsI64/Str/F64`…） |
| 单态化（按调用点填洞） | **同模块已落地**（0.951/0.952） | `src/typecheck/call.cpp:230-240`（`EXPERIMENT(BARE_CONTAINER_HOLE)`）；`docs/unknown-convergence.md:970-1005` |
| 单态化（跨模块） | **未做，且已列为「暂不做」** | `docs/next-round-plan.md:83`（§2.4） |
| **逃逸分析** | **完全不存在** | 全仓 `grep -i escape src/` 的 53 处命中全是字符串转义 / regex `re_escape` / 模式匹配 `match_escape`，**零个编译器逃逸分析** |
| SROA / 栈分配 / 闭包转换 / defunctionalization | 不存在（闭包是静态 `FuncAddr` + 环境槽） | `src/ir/ops.h:84-85`；`src/ir/types.h:268`（`env_slot`） |

### 1.4 硬约束（语义 / ABI / 正确性，五条）

1. **无 tag 的值表示 + 容器零拷贝重解释**（§1.1 A/B）→ 元素级表示改动 = 语义级。这条直接否掉了 P3 tagged union 与 float-raw 的短路径。
2. **RC 精确析构 + `__del__` 时机是语言语义** → 批量释放、延迟 RC、arena/region、bump 分配全部不可行（`docs/rc-cost-analysis.md:45-48`）。
3. **GC 靠「帧记录里的槽地址 + setjmp 扫 callee-saved」找根**（`docs/heap-slot-promotion.md:14-30`）→ 栈上分配的「对象」若进了 RC/unknown 域，`rc_inc/dec` 会把它当堆指针；证明必须强到「从不进入 RC/unknown 域」。
4. **分别编译 + 模块 ABI v2**（`src/ir/module.h:80` `kModuleAbiVersion = 2`）→ 优化器看不到其它模块的函数体；跨模块特化必须 bump ABI。
5. **difftest 要求 -O0 与 -O2 逐字节可比**（AGENTS.md §4）→ 任何改变浮点顺序/求值顺序/异常时机的变换直接出局。

### 1.5 本主题相关的实测数据（全部引用，无新造）

| 数据 | 值 | 来源 |
|---|---|---|
| 一次堆引用重赋值的边际成本 | ≈26 条指令/次（int 版 4 条/轮） | `docs/rc-cost-analysis.md:9-17` |
| BORROW_OPT 命中面 | 18 基准 3 命中；obj_dispatch 指令 −43.2%/墙钟 −32.7% | `docs/experiment-switches.md:18` |
| BORROW daily 44 案聚合 | −0.1%（噪声带内） | 同上 |
| TYPE_TAGS 强制全开 | matmul +660%、spectral_norm +148% | `docs/experiment-switches.md:23` |
| int-tag | u3 +44.5%、u5 +77.1%、queue_sim +37.4%、u1 −11.1% | `docs/experiment-switches.md:24` |
| BCE 上界（`PYADAMAS_NO_BOUNDS=1`） | matmul −12%、nbody −11%、nqueens −6% | `docs/bounds-elimination-attempt.md:10-22` |
| 仿射 BCE 落地 | matmul −25.0%、nqueens −8.9%、nbody −1.1%、fasta −4.0% | `docs/intloop-design.md:167-181` |
| IVSR（乘→加） | nbody **+15.7%**（advance 1006→1929 行） | `docs/ivsr-negative-result.md:49`,`:77-78` |
| 堆槽进寄存器 | TOTAL +5.5%，nqueens +13%；峰值压力 6–8 槽 vs **6 个 GPR** | `docs/heap-slot-promotion.md:61-92` |
| 向量化覆盖 | 5/12（matmul −86.5%、spectral −59.6%、sieve −51.9%、nbody −45.2%、mandelbrot −36.3%） | `docs/vectorization-coverage.md:5-12` |
| 含内联 1-bit 位图写的热基准 | **8/26**（b1/b4/d2/d4/d6/fannkuch/matmul/nqueens） | `docs/p2-container-tag-eval.md:80-92` |
| b2_normalize 归因 | RC 机制 ~33%、str 分配 ~11%、`gc_collect` 2.6%、生成代码 ~27% | `docs/daily-corpus.md:130-133` |
| wordfreq 每轮分配 | `str(x%1000)` + `"w" + …` = **2 次 str 分配/轮**，N=200000 | `bench/compare/wordfreq.py:1-14`（源码计数） |
| 12 基准的分配靶子 | 10/12 个源码容器字面量 ≤3 个；只有 `binary_trees` 有类；0 个 `.items()` | 按 `bench/compare/*.py` 逐个 grep 统计（容器字面量数 / `class` 数 / `items()` 数）；属**本报告新增的可复核统计**，非性能数字 |

### 1.6 关键结论：12 基准不是「对象密集」语料

把上面两条放一起就能定性：**对象**（类实例/元组/释义容器）在 12 基准的热循环里几乎不存在；
存在的对象只有三类：`binary_trees` 的节点（已 0.66× C++）、`fannkuch` 每轮重建的 `temp=[]`、`wordfreq` 每轮的短 str。
所以「消对象」在这个记分板上最多只值个位数百分比，而「消 RC 记账」在对象密集的 `obj_dispatch` 上值 −43%（那属于 borrow 线，不在本文）。
同理，`bench/daily` 44 案是**通用性判据**而不是收益判据：borrow 的教训（合成 −48.8% / daily ±0% → 判负）必须复用。

---

## 2. 理论全景表

状态列：**已有** / **已试判负** / **未试** / **不做**（本文结论）。「落点」写具体文件/pass；收益只有引用实测或标「估算」。

### A. 消对象族（逃逸 / SROA / 栈 / 闭包）

| 技术（英文原名） | 代表实现 / 出处 | 核心条件 | 在 pyadamas 的落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| Escape analysis | Go/Rust/JVM C2 | 可分析分配点 + 全部使用点，且对象不进入动态域 | 新增 `src/opt/escape.cpp`，需自建 use-def | 12 基准 ≈0；daily 无 >30ms 用例 → 不可测 | 8–12 人日 | 高（无 tag 值可被任意 unknown 槽观察） | 不做 |
| Scalar replacement of aggregates (SROA) | LLVM SROA | 聚合体的全部使用点可见、无取址 | `MakeTuple` + 同块常量 `IndexLoad` | fannkuch/queue_sim 单例，估算 <2%；`enumerate/zip` 已不物化（`src/lower/stmt_for.cpp:348-349`） | 1.5–2 人日 | 中（别名 + RC 归属） | 未试（P2，先取证） |
| Stack allocation / region allocation | MLton/GHC | 生命周期可静态界定，且不逃逸 | 与 RC 精确析构冲突（§1.4-2/3） | — | — | 破坏 `__del__` 时机 | 不做 |
| Object inlining / field flattening | C# struct / Swift | 字段宽度可打包 | 用户字段全 8B（`src/backend/call.cpp:209`） | 0 | — | 改实例布局 = 改 ABI | 不做 |
| Closure conversion + lambda lifting | GHC/MLton | 闭包环境可栈化/扁平化 | 闭包已是静态 `FuncAddr` + 环境槽（`src/ir/types.h:267`） | 已基本具备；热路径无闭包 | — | — | 已有 |
| Defunctionalization | Reynolds | 高阶函数集合有限且可枚举 | 无高阶热路径 | 0 | — | — | 不做 |
| Unboxed tuples / multi-return | GHC `(# #)` | 多返回值不物化 | 现走 `MakeTuple`（`src/ir/ops.h:104`） | 与 SROA 同源 | 1 人日 | 低 | 未试 |
| Allocation sinking / loop-invariant allocation reuse | HotSpot EA | 上一轮值已死（rc==1）且形状固定 | `src/opt/loop.cpp` 新增 reuse pass | fannkuch `temp=[]` ~8%（`docs/intloop-design.md:79-86`） | 2–3 人日 | 中（`rc==1` 判定错 → 悬挂别名） | 未试（P2） |
| Object header slimming | 各家 VM | 头里没有必须的元数据 | 32B 已在 0.695 完成（`runtime/rt_internal.h:500`） | 已兑现 | — | — | 已有 |
| 死分配消除（DSE of allocations） | LLVM | 分配结果只用于 store 后丢弃 | 同 allocation sinking | 0 靶子 | 1 人日 | 低 | 不做 |

### B. 未装箱容器 / 字符串族

| 技术（英文原名） | 代表实现 / 出处 | 核心条件 | 在 pyadamas 的落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| Unboxed `list[int]`（i64 buffer） | Cython/NumPy | 元素宽度静态已知 | **已实现**：裸 64 位字 + `elem_kind`（`runtime/rt_internal.h:307-314`） | 已兑现（D 类日常 7.68×） | — | — | 已有 |
| Dict value inlining | CPython compact dict | 值 ≤ 8 字节 | **已实现**：entry 内联 key/val（`:367-373`） | 已兑现 | — | — | 已有 |
| SoA / AoS transform | 编译器 autovec | 静态结构体数组 | 只有 `buffer[T]`（`runtime/rt_buffer.c`），无结构体数组 | 0 | — | — | 不做 |
| Small String Optimization | libc++/CPython | 短串内联，不额外 malloc | **已有** ≤7（`runtime/rt_internal.h:246-247`）；扩到 15/22 需改 `+24=data` 契约 | 估算 <2%（b2 里 str 分配 11%，主体是 RC 33%） | 3 人日 | 中（codegen 硬编码偏移） | 未试（低优先） |
| String interning / .rodata 常量 | CPython | 字面量复用同一对象 | **已有**：字面量永生 + 编译期 chash；`sys.intern` 是 no-op（`runtime/rt_str.c:2169-2172`） | 已兑现 | — | — | 已有 |
| Immortal objects | CPython 3.12 | 生命周期 = 进程 | **已有**：`rc=0x80000000`（`src/backend/codegen.cpp:176`） | 已兑现 | — | — | 已有 |
| Freelist / 池化 | CPython/Mimalloc | 同尺寸高频分配 | **已有**：str/list/dict/tuple/内联缓冲（`runtime/rt_core.c:989-1100`） | 已兑现 | — | — | 已有 |
| Bump arena / region | Go/MLton | 整批同时死亡 | 与 RC 精确析构冲突 | — | — | 语义破坏 | 不做 |
| 字符串视图 / 零拷贝切片 | Rust `&str` | 不可变 + 父对象存活 | `pa_str_slice`/`split`/`strip` 返回引用父缓冲的视图 | daily B 类估算 −5~15%；12 基准无 split → 0 | 6–8 人日 | 高（`data` 需 NUL 结尾、cimport/CPY 桥、`+24` 契约） | 未试（P2，条件触发） |
| 逐元素元数据消除（`elem_kind`/`heap_bits` 维护） | — | 静态证明容器只装标量 | `gen_index_store` 的 kind0 快路径 + BCE 的 kind0 证明（`src/opt/intloop_bce.cpp:439-461`） | 8/26 基准含内联位图写（`docs/p2-container-tag-eval.md:80-92`） | 2 人日 | 中（`elem_kind` 升级漏点 = 销毁时把标量当指针） | 部分已有 |
| 中间字符串对象消除（builder fusion） | 各家 `StringBuilder` | 拼接链的中间结果不被观察 | lowering 期识别 `str(x)+...` 链 → 一次分配 | **wordfreq 估算 −5~10%**（2 次分配→1） | 3–4 人日 | 低（语义 = 逐字节拼接） | 未试（P1） |

### C. 特化族

| 技术（英文原名） | 代表实现 / 出处 | 核心条件 | 在 pyadamas 的落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| Monomorphization（同模块） | C++ templates | 调用点类型可回填 | **已落地**（`src/typecheck/call.cpp:230`） | 已兑现（container 的 78% unknown append 是它的靶子） | — | — | 已有 |
| Monomorphization（跨模块） | MLton | 接口携带「洞是否已填」 | `docs/module-hole-abi.md`；须 bump `kModuleAbiVersion` | heapq 等 stdlib 泛型（`docs/unknown-convergence.md:493-519`） | 大 | 高（推断放宽 → 静默错值） | 阻塞（已列「暂不做」） |
| 按调用点特化内建 | PyPy | 内建语义可在 lowering 期定 | **已有**：RtFn 族（`src/ir/rtfn.def:185-205`） | 已兑现 | — | — | 已有 |
| 按元素类型特化容器内建 | NumPy | 元素类型静态已知 | **已有**：`gen_append_inline`/`gen_index_store` 的 kind 分派 + kind0 纯 mov 快路径 | 已兑现 | — | — | 已有 |
| 迭代器协议去虚拟化 | HotSpot | 协议调用点单一 | pyadamas 的 `for` 直接降成计数循环，**无 `__next__` 协议** | 已兑现（结构上不存在） | — | — | 已有 |
| 生成器特化 | Kotlin | 状态机可静态展开 | 生成器帧是显式 IR（`GenNew/GenYield`，`src/ir/ops.h:144-155`） | 已兑现 | — | — | 已有 |
| PIC / 内联缓存 | Smalltalk/JVM | 动态分派热点 | 12 基准 0 处动态属性分派热点 | 0 | — | — | 不做 |
| 循环多版本（按 trip count / 元素类型） | GCC `-fversion-loops` | 收益模型正确 + 克隆廉价 | 已有 BCE 版本化；**克隆成本无模型**（见 §3-D1） | 已部分兑现 | — | — | 部分已有 |

### D. 去虚拟化族

| 技术（英文原名） | 代表实现 / 出处 | 核心条件 | 在 pyadamas 的落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| Guarded devirtualization | HotSpot/LLVM | 接收者候选集小且闭包可枚举 | **已有**（≤2 候选 + 叶子内联，`src/backend/vcall_inline.cpp:284`） | obj_dispatch 已 100% 消除 vcall | — | — | 已有 |
| CHA / RTA（全程序） | JVM | 全程序视图 | 分别编译 → 无全程序视图 | 0 | 大 | 高 | 不做 |
| Sealed / final by default | Kotlin | 类层次封闭 | Python 类可运行期改（守卫按 vtable 实际地址比较才安全） | 0 | — | 语义破坏 | 不做 |
| 槽号式跨类 devirt | — | 槽号全局唯一 | **已判负**：跨类同槽号误改（`370_textwrap` 等 OUTPUT DIFF） | 0 | — | 不健全 | 已试判负 |
| 快速类型检查（位运算化） | V8 | cid 可直接比较 | **已有**：0.531 把类名比较换成 cid 比较（1.46×，`docs/experiment-switches.md:86`） | 已兑现 | — | — | 已有 |
| vtable 槽号全局化 | C++ Itanium ABI | 方法名 → 全局槽 | **已有**：`intern_method_slot`（`src/typecheck/typecheck.h:320`） | 已兑现 | — | — | 已有 |

### E. 循环与数据流族

| 技术（英文原名） | 代表实现 / 出处 | 核心条件 | 在 pyadamas 的落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| LICM | GCC/LLVM | 循环内无重定义、可外提 | 已有（`src/opt/opt.cpp:282`），但对槽读有盲点 | nbody 的 `i*7` 没被提出（见 §3-D3） | — | — | 部分已有 |
| Induction variable canonicalization | LLVM | IV 可识别 | 已有（`src/opt/intloop_bce.cpp:390-419`），含副本槽链 | 已兑现 | — | — | 已有 |
| Strength reduction（乘→加） | GCC | 乘法使用次数 ≫ 累加更新次数 | `src/opt/loop.cpp`（代码已删） | **nbody +15.7%** | — | 收益模型错 + 12 累加器压爆寄存器 | 已试判负 |
| 循环展开 / peeling | GCC `-funroll-loops` | trip count 小且体短，布局稳定 | 无 | fannkuch（≤8 轮）估算 <3% | 2–3 人日 | **高**（布局敏感，见 §3-D11） | 未试（不建议） |
| 循环旋转 | LLVM | cond→body→incr 形状 | **已有**（`src/opt/opt.cpp:333`） | 已兑现 | — | — | 已有 |
| 循环交换（interchange） | Polly | 内层可向量化 | mandelbrot 外层已由 masked 覆盖 | 0（`docs/vectorization-coverage.md:310`） | — | — | 判负（无剩余收益） |
| Trip-count / 收益模型 | GCC | 版本化摊销门槛 | 已有（常量 bound≥8 或候选≥3，`docs/intloop-design.md:163-166`） | 已兑现 | — | — | 已有 |
| Range analysis（区间推理） | LLVM | 仿射 + 有界 | 只有 `coeff ∈ {0,±1}`（`src/opt/intloop_bce.cpp:406`） | **nbody 的 `7*j+c` 全被拒** | — | — | 部分已有 |
| 边界检查消除（ABCD / Wiedmann） | GCC/LLVM | 区间可证 | 仿射版本已默认开；ranged versioning 判负 | matmul −25% 已兑现 | — | — | 部分已有 |
| 循环版本化克隆成本控制 | GCC | 克隆不改活跃区间 | **缺**：克隆共享槽 → 活跃区间拉长 → 线性扫描退化（`docs/intloop-design.md:157-162`） | 是两次判负的共同根因 | 3–4 人日 | 中 | 未试（机制） |
| **复合寻址 `base[idx+const]`** | Go `MOVSD 0(AX)(CX*8)` | IR 能表达基址+比例+位移 | 新增 `Inst.imm` 语义（index 类 op 的 imm 目前空闲）+ `gen_index_*` | **nbody 估算 −3~6%** | 1–1.5 人日 | 低（不动活跃性） | 未试（P1） |
| GVN / CSE | LLVM | 表达式等价 | 已有跨块 CSE（`src/opt/cse.cpp`）；**同块 load 去重判负** | bit2 判负（`docs/intloop-design.md:199-202`） | — | 改槽活跃区间 | 已试判负 |
| DCE | LLVM | 无副作用 | 已有（`src/opt/fold.cpp`） | 已兑现 | — | — | 已有 |
| Copy propagation（槽复制链） | LLVM mem2reg | 单写 + 支配 | `forward_slot_loads` 只做 bool（`src/opt/opt.cpp:286`） | 是 D1/D3 的前置 | 1.5 人日 | 中（改活跃性） | 未试 |
| 尾调用 / 尾递归 | Scheme/Lua | 尾位置 + 无析构 | 无；自递归单层展开已 opt-in（fib −29%） | 其他用例无靶子 | 3 人日 | 高（`__del__` 时机） | 未试（不建议） |

### F. 融合族

| 技术（英文原名） | 代表实现 / 出处 | 核心条件 | 在 pyadamas 的落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| dict bump / tryget 融合 | — | 相邻 get/set 形态 | **已有**（`src/opt/dict_bump.cpp`、`dict_fuse.cpp`） | 已兑现 | — | — | 已有 |
| 切片拷贝惯用法（copy_range） | — | AST 形状 | **已有**（`src/lower/idiom.cpp:1-30`） | queue_sim 已受益 | — | — | 已有 |
| list 后缀原地收缩 | — | 唯一持有者 + 固定形状 | **已有**（`src/lower/list_suffix.cpp`，`-O3` 默认开） | queue_sim 指令 −1.35% | — | — | 已有 |
| `s = s + t` 原地追加 | — | 唯一所有者 | **已有**（`src/lower/str_iadd.cpp`，opt-in） | −86% 指令（合成）；daily −0.01% | — | — | 已有 |
| 推导式 / append 循环预分配 | — | 迭代源有 `len` | lowering 把 `len(xs)` 传给 `pa_list_new(cap)`（`runtime/rt_list.c:191` 已支持 cap） | 估算 <1%（增长是摊销 O(n)） | 0.5 人日 | 低 | 未试（P1，便宜） |
| Deforestation / foldr-build | GHC | 惰性中间流 | 语言无惰性 | 0 | — | — | 不做 |
| Interpreter elimination | Truffle | 有解释器 | 无 | 0 | — | — | 不做 |
| **字符串拼接链融合** | 各家 `StringBuilder` | 中间结果不可观察 | lowering 期 `str(x) + s + …` → 单次分配 | **wordfreq 估算 −5~10%** | 3–4 人日 | 低 | 未试（P1） |

### G. 内存布局族

| 技术（英文原名） | 代表实现 / 出处 | 核心条件 | 在 pyadamas 的落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| 字段重排（按对齐/频率） | C++/Rust | 字段宽度不一 | 全 8B（§1.1 D） | **0** | — | 改布局 = 改 ABI | 不做 |
| False sharing 消除 | — | 多线程写同缓存行 | 单线程语料；M>1 属并发线（C 组） | — | — | — | 不属本主题 |
| 对象大小分档 / 内联缓冲 | CPython/Mimalloc | 小对象高频 | **已有**：4/8 槽块、str_pool 分档 | 已兑现（RSS 47.8→41.4MB） | — | — | 已有 |
| 指针压缩 | JVM `-XX:+UseCompressedOops` | 32 位偏移 | 目标只有 x86-64 | 0 | — | — | 不做 |
| vtable / type tag 位置 | Itanium ABI | 首字 | **已有**：实例首字 = vtable（`src/backend/call.cpp:218-219`） | 已兑现 | — | — | 已有 |
| dict entry 瘦身（32B → 24B） | — | prev/next 可外置 | `runtime/rt_internal.h:367-373` | 估算 <1% | 3 人日 | 高（顺序链表/墓碑/free_head 全耦合） | 未试（不建议） |

### H. 编译期求值族

| 技术（英文原名） | 代表实现 / 出处 | 核心条件 | 在 pyadamas 的落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| 常量折叠 / 传播 | 所有编译器 | — | **已有**（`src/opt/fold.cpp`，内联前后各一遍） | 已兑现 | — | — | 已有 |
| 模块级常量池 | — | 字面量只读 | **已有**：str/big 永生放在 `.data.rel.ro` | 已兑现 | — | — | 已有 |
| 跨模块内联 / LTO | LLVM ThinLTO | 接口携带函数体 | 无（接口只有签名，`src/ir/module.h`） | stdlib 调用的调用开销；估算 1–3% 于 daily | 大（10+ 人日） | 高（ABI/缓存失效） | 不做（本期） |
| 死代码 / 未用 stdlib 消除 | — | 只编译被 import 的模块 | **已有**（分别编译天然如此） | 已兑现 | — | — | 已有 |

---

## 3. 逐项可行性分析

### 3.0 五个必答问题的结论（详细论证见对应小节）

| 问题 | 结论 | 依据 |
|---|---|---|
| Q1 消对象的最大单点？ | **不是逃逸分析**。按可测头寸排序：① 槽赋值上的 RC 记账（26 指令/次，obj_dispatch −43%）——属 borrow 线；② 中间 str 对象（wordfreq 2 次/轮；b2 str 分配 11%+RC 33%）；③ 逐元素元数据 + 边界检查（8/26 基准有位图写；BCE 上界 matmul −12%/nbody −11%）；④ 临时聚合（fannkuch ~8%）；⑤⑥⑦ 类实例逃逸/SROA/去虚拟化：**12 基准 0 靶子** | §1.5、§1.6、§3-D4/D6 |
| Q2 IVSR 与 BCE 克隆为什么判负？ | 三条基础设施缺陷：**(a) 没有收益模型**（IVSR 用 12 个累加器换 1 条乘法，`docs/ivsr-negative-result.md:80-97`）；**(b) 克隆共享槽 → 活跃区间拉长 → 线性扫描把热槽挤出寄存器**（`docs/intloop-design.md:157-162`、`:199-202`）；**(c) 无 SSA/无 use-def，分析只能靠形状匹配，且降级器产出的「副本槽」会让判据整体失效**（`docs/ivsr-negative-result.md:149-168`、`docs/bounds-elimination-attempt.md:60-77`）。修 (b) 值 3–4 人日且**是后续所有版本化/克隆类变换的前置**；修 SSA 不做 | 同左 |
| Q3 泛型/单态化卡在哪？ | **卡在 `module-hole-abi`，不是优化器**。同模块填洞 0.951/0.952 已落地（`src/typecheck/call.cpp:230`），跨模块冻结在定义单元（`docs/unknown-convergence.md:493-519`），且已被列为「暂不做」（`docs/next-round-plan.md:83`）。「按元素类型特化 stdlib 内建」这个子集**基本已经做完**（`src/ir/rtfn.def:185-205`），剩余可覆盖的 bench 数 ≈1（heapq 类不在 12 基准热路径上） | 同左 |
| Q4 向量化剩下 7 个的第一道门？ | 见 §3-D10 的表。**只有 1 个（fannkuch）是纯收益模型问题**且期望值为负；2 个永远不可能（`binary_trees`/`fib` 零循环块）、2 个「调用即工作」（fasta/wordfreq）、1 个递归（nqueens）、1 个能力缺口（collatz 需 masked-int + 先内联，天花板 ~2× 于 1/12 用例） | `docs/vectorization-coverage.md:56-69`,`:303-333` |
| Q5 只能做一件事？ | 若只能做「优化」：**strided 访问包（D1+D2）**——唯一在 12 基准单例上估算 >5% 且未判负、不改活跃性的东西。若只能做「任何事」：**判定路径（P0-0）**，否则后面每条都无法结账 | §4 |

### D1. Strided 仿射 BCE：把系数域从 {0,±1} 扩到任意常量 K

**现状证据**：落地版仿射 BCE 的匹配器只认 `coeff ∈ {-1,0,1}`——`src/opt/intloop_bce.cpp:406` 的 `if (nc < -1 || nc > 1) return fail;`。而 nbody 内层 24 个访问的下标是 `7*j + c`（`bench/compare/nbody.py:11-20`），系数 7，**全部被这一行拒掉**。这解释了为什么 LOOP_OPT 落地后 matmul −25.0%、nqueens −8.9%，而 nbody 只有 −1.1%（`docs/intloop-design.md:169-180`）。

**算法要点**（在既有 `version_bounds_affine_loop` 上增量，不新写 pass）：

```text
识别：idx = K*IV + off，K 为编译期常量 >0，off 循环不变（允许 1~2 个 vreg）
范围：IV ∈ [0, bound-1] ⇒ idx ∈ [off, K*(bound-1)+off]
守卫（入口一次）：
    K >= 1 && off >= 0
    t = K * (bound-1)        // imul，jo -> 落回原检查循环
    t + off  不溢出 (add, jo -> 落回)
    t + off < len(base)      // 有符号比较，与现有 max>=off 回绕检测同口径
克隆：与现有实现一致——纯复制块 + 候选 IndexLoad/Store 翻 unchecked，不外提、不重定向
```

**实现位置**：`src/opt/intloop_bce.cpp` 的 `affine` lambda（`:378-419`，放宽 `:406` 并把 `coeff` 从 int 位域扩成 int64）、守卫生成处；`IlAffine` 结构加 `int64_t k`。摊销门槛（`docs/intloop-design.md:163-166`）保持原样，**先不动**。

**预期收益**：nbody 估算 −3~8%（依据：`PYADAMAS_NO_BOUNDS=1` 的上界是 −11%，`docs/bounds-elimination-attempt.md:10-22`；但 nbody 内层 trip count 只有 4/3/2/1，守卫摊销差，取半）。**估算（未实测）**。matmul/spectral_norm 的下标已是 `IV+off`，不退化即可。

**成本**：1.5–2 人日（含 difftest）。

**风险**：低——不改槽/不改活跃性/不新增 vreg 生命周期（这正是 IVSR 与 bit2 的死因）；唯一新增风险是守卫里的整数溢出，用 `jo` 落回原路径封死。

**验证**：门控 `PYADAMAS_LOOP_OPT=2`（只 BCE）；`-O0`/`-O2` difftest；callgrind Ir on nbody 差 ≥3% 才算成立；`asm` 里 `nbody.advance` 的 `cmp/jae`（检查）计数必须下降且其它函数逐字节不变；`opt_stats` 显示 `version_bounds_affine` 在 nbody 上从 1 个循环变 2 个（**0 命中必须有证据**，`docs/optimization-roadmap.md:251-253`）。

**与判负的关系**：0.265 的 ranged versioning 判负是「外提 + cand_dsts/redirect 混用 → fannkuch 死循环」（`docs/bounds-elimination-attempt.md:79-97`）；本题**不外提**，克隆语义与已落地的 0.335 实现完全一致，只放宽一个谓词。**为什么这次不同**：不是同一份代码的第二次尝试，而是在已经默认开、已经过 difftest/ASan 的路径上扩一个常量域。

**最小可信实验（≤1 人日）**：只改 `:406` 一行为 `if (nc < -8 || nc > 8)`，在 `asm` 上数 nbody 的 `jae/jb` 数量变化 + callgrind Ir。若不值得继续就回退，零风险。

### D2. 复合寻址：把 `+const` 折进寻址模式

**现状证据**：IVSR 文档把这条路列为 nbody 三条出路之一（`docs/ivsr-negative-result.md:106-119`）：「PyAdamas 的 `index.get` 是一条完整 IR 指令（带边界检查），无法表达基址+偏移的复合寻址」。Go 的对照实现是 41 条 `LEAQ` 在循环外预计算、内层 0 条 `IMULQ`、单次索引 3 条指令（`:15-20`）。

**算法要点**：

```text
输入形态（BCE 之后，nbody 内层）：
    %t  = bin.mul %iv, 7          （或已被 LICM 提出/已由 D1 允许）
    %i  = bin.add %t, 3           （常量加）
    %v  = index.get.unchecked %base[%i]
改写成：
    %i2 = bin.add %t, 0           （或直接复用 %t）
    %v  = index.get.unchecked %base[%i2]   ; imm = 3*8 = 24（字节位移）
codegen：emit movsd 24(%data,%idx,8) / movq 24(%data,%idx,8)
```

**实现位置**：`Inst.imm` 在 index 类 op 上**当前空闲**（`IndexLoad` 用 a/b，`imm` 只被 `FieldLoad`/`CallRt` 等用）；`src/backend/index.cpp` 的 `gen_index_load*`/`gen_index_store*` 加位移分支；产生这个形态的最省事位置是 D1 的克隆里（候选重写时顺手折常量），或一个 20 行的 `fold_index_offset` 局部 peephole 在 `opt.cpp:341`（cse#1）之后。

**预期收益**：nbody 每次访问省 1 条 `add`（24 次/迭代）；估算 nbody −3~6%。**估算（未实测）**。

**成本**：1–1.5 人日。

**风险**：低（不新增 vreg、不改槽）。注意：**不要动 checked 路径**，否则 12 基准 asm 大面积变化、丧失 flag-off 逐字节可比性。

**验证**：同 D1；额外要求 `PYADAMAS_LOOP_OPT=0` 时 12 基准 asm 逐字节不变（因为该折叠只在 BCE 克隆体里产生）。

**最小可信实验**：在 `nbody` 的 `advance` 上手写 3 条候选指令的 asm 变换，只验证 `asm` 输出形状 + callgrind Ir，不接进 pass（半天）。

### D3. 副本槽消歧（LICM / 仿射的前置）—— 先取证再动手

**现状证据**：降级器把循环变量复制到「体内副本槽」：`store.slot s7, (load.slot s13)` 之后再 `load.slot s7` 参与乘法（`docs/ivsr-negative-result.md:155-168`、`docs/bounds-elimination-attempt.md:60-77`）。后果：① LICM 认为 `s7` 在循环内被写 → `i*7` 提不出去；② 同一 `s7` 在不同循环里被复用，让仿射分析看到「两个不同的值共用一槽」。落地版 BCE 用 `is_iv_copy`（`src/opt/intloop_bce.cpp:390-393`）绕过了这一点，**LICM 没绕过**。

**为什么必须先取证**：我无法在不跑编译器的前提下确认 `s7` 到底是「每个循环一份」还是「跨循环复用」。若是一份，这是降级器的槽分配缺陷，改 lowering 最干净（增槽不改语义）；若是复用，则只能在 opt 层做「单写 + 支配」的复制链传播（会改槽活跃区间 → 撞 bit2 的判负机制）。

**最小可信实验（0.5 人日）**：`build/lead/pyadamas ir -O2 bench/compare/nbody.py`（**本轮不许跑，留给下一轮**），统计 `advance` 里 `store.slot` 的槽号与它被读的位置，输出「槽 → 定义源」表。判据：若同一槽号在同一函数内被两处不同循环变量赋值 → 降级器缺陷成立。

**若成立**：改 `src/lower/stmt_for.cpp` 的循环变量槽分配（每循环独立副本槽）；**收益**：LICM 可提出 `i*7`（12 次/内层循环）⇒ nbody 估算 −2~5%；**成本** 1.5 人日；**风险** 中（槽数+1，帧变大；其它依赖副本槽形状的 pass 要复核，`dedup_block_loads`/`fuse_dict_bump` 都读过这类形状）。

### D4. 字符串构造链融合（消中间 str 对象）

**现状证据**：`wordfreq` 每轮 `w = "w" + str(x % 1000)`（`bench/compare/wordfreq.py:9`）= **2 次分配**（`pa_str_from_i64` 一次、`pa_str_concat` 一次），N=200000。`str` 是 tracked 叶子，daily 语料里 RC 机制占 ~33%、str 分配占 ~11%（`docs/daily-corpus.md:130-133`）。而现有 `str_iadd` 只认「`s = s + t` 且 s 唯一所有者」（`src/lower/str_iadd.cpp`），完全覆盖不到「表达式内部物化中间串」。

**算法要点**（lowering 级，不动 IR 语义）：

```text
识别：ExprKind::Bin(Add) 的 str 链，链上每个叶子是 {ConstStr, Convert(x, str), ReprStr}
且该链的**结果**只被一个消费者使用（不进入容器/不跨语句）
改写：一次 call.rt pa_str_build(n_parts, parts...)
    parts 放在本帧的临时槽里：SlotAddr + 类型码 + 值（int/float/str 指针）
    pa_str_build 先算总长（itoa/ftoa 到栈缓冲），再一次 malloc，再一次 memcpy
收益结构：k 次分配 → 1 次；顺带省掉 k-1 次 rc_link/rc_unlink
```

**实现位置**：`src/lower/builtin/builtin_text.cpp`（`lower_builtin_text` 已经在这里做 tuple repr 的逐个拼接，`concat` lambda 在 `:24`）；新 RtFn 走 `src/ir/rtfn.def` + `runtime/rt_str.c`。**注意**：不要在 opt 层做，因为中间串的 `chash`/RC 配对已经在降级期定型。

**预期收益**：wordfreq 估算 −5~10%（每轮省 1 次 malloc/free + 1 对 rc_link/unlink + 1 次 itoa 后的 memcpy）。**估算（未实测）**。daily B 类同向但聚合必然在噪声带内（borrow 的教训）。

**成本**：3–4 人日（含 f-string 路径，`src/syntax/expr_fstring.cpp` 是同一个消费者）。

**风险**：低（语义就是逐字节拼接，`+` 无编码转换）。**真正的风险是收益不可测**：daily 44 案聚合预期 ±0%，只有 wordfreq 单例可见。

**验证**：wordfreq callgrind Ir 差 ≥5%；`str_build`（realistic）不得退化；difftest 全量；`-O0` 与 `-O2` 输出逐字节。

**与判负的关系**：`STR_IADD` 是「命中即纯赢、daily −0.01%」（`docs/experiment-switches.md:19`）——它证明了「原地/少分配」方向有效，但形状太窄。本题是它的补集（覆盖非累积形态）。**为什么这次不同**：不依赖唯一所有者（只读源串），因此能命中 borrow/str_iadd 都命不中的表达式树形态。

**最小可信实验（1 人日）**：只手写一个 `pa_str_cat_i64(prefix, v)` 特例，在 lowering 里识别 `ConstStr + str(int)` 二元形态（约 40 行），量 wordfreq 的 Ir 与墙钟。若 <3% 就停（说明 wordfreq 的成本在 dict 探测不在分配）。

### D5. 元组 SROA（`MakeTuple` + 常量 `IndexLoad`）

**现状证据**：`enumerate`/`zip` **已经**不物化元组（`src/lower/stmt_for.cpp:348-349`：「不物化 [下标, 值] 的元组表——每个元素省一次堆分配」），所以它们的靶子已经没了。12 基准里唯一热的元组分配是 `queue_sim` 的 `(t, t % 7 + 1)`（`bench/realistic/queue_sim.py:14`），但它**逃逸进 list**，SROA 不适用。`bench/daily` 有 81 处元组字面量、`tests/run` 有 1270 处，多数是小型记录。

**算法要点**：

```text
对每个基本块：
  cand = MakeTuple(args=[a0..an])，且 n <= 4
  块内所有使用 = IndexLoad(dst, cand, ConstInt(k))，k < n
  且 cand 不被 store.slot/store.global/容器写入/返回值/参数使用
  ⇒ 删除 MakeTuple；把每个 IndexLoad 替换成 a_k 的 Mov（或直接重命名 vreg）
```

**实现位置**：新增 `src/opt/sroa_tuple.cpp`，注册在 `opt.cpp:341`（cse#1）之后、`rc_redundant_pairs` 之前（此时内联已完成、形态稳定）。

**预期收益**：**12 基准 ≈0**（唯一候选已逃逸）；daily/记录处理类估算 1–3%，不可测。**估算（未实测）**。

**成本**：1.5–2 人日。**风险**：中——`MakeTuple` 的 RC 归属（`rc_inc`/`temp_take` 配对）必须在删除时精确配平，否则 UAF；且 tuple 与 list 在运行期是同一 `kind=LIST`（`runtime/rt_internal.h:426` 注释：tuple 头 kind 仍是 LIST），`isinstance`/`type()` 可观察性要一并考虑。

**结论**：**P2，且必须先取证**（数一数 12 基准 + daily 里真正可 SROA 的 site 数）。若为 0，本项直接关闭。

**最小可信实验（0.5 人日）**：写一个只读审计脚本（`PYADAMAS_OPT_STATS` 风格）统计「MakeTuple 且全部使用是同块常量 IndexLoad」的 site 数；0 就关闭。

### D6. 循环不变量分配复用（`temp = []` 形态）

**现状证据**：`fannkuch` 每轮 `temp = []` 再 append，归因显示 `rc_alloc_core/rc_link/pa_rc_dec_slow` 合计 ~8%（`docs/intloop-design.md:79-86`）；`queue_sim` 每次 `rest = []` + copy_range 已被 `list_suffix`（`-O3`）吃掉 1.35%（`docs/experiment-switches.md:20`）。

**算法要点**：

```text
循环体内：%l = call.rt pa_list_new(0, kind); store.slot d, %l  (+ dec 旧值)
条件：d 是 local 槽；上一轮的 d 值在全函数内不再被读（除本处的 load+dec）；
      d 不被取址、不逃逸（不传参/不入容器/不返回）；
      append/prep 之外无别名写入
改写：循环前置块 %l0 = pa_list_new(0, kind); store.slot d, %l0
      循环体首：pa_list_set_len(d, 0)（复用缓冲）
      循环出口：正常 dec（与原来一致）
```

**实现位置**：`src/opt/loop.cpp`（新增 `reuse_loop_alloc`），注册在 `version_bounds` 之前。

**预期收益**：fannkuch 估算 −4~6%（8% 的一部分，因为 `set_len(0)` 仍要 release 元素）。**估算（未实测）**。

**成本**：2–3 人日。**风险**：中高——「上一轮值已死」的判定一旦错就是别名共享可观察（两块 list 是同一对象）。必须 fail-closed。

**验证**：fannkuch Ir ≥3%；`bench/daily` 输出全一致；difftest；ASan 单例（改的是 RC/分配路径，按 AGENTS.md §3 要跑）。

**最小可信实验（1 人日）**：只针对「循环体内 `pa_list_new(0)` 且槽在循环内唯一实写」的**最窄形态**做一个临时 pass，量 fannkuch。若 fannkuch 的 8% 其实来自 tuple/pair 而非 `temp=[]`，则本项关闭。

### D7. 推导式 / append 循环预分配

**现状证据**：`pa_list_new(cap, elem_kind)` 已经接受容量（`runtime/rt_list.c:191-217`，按请求容量选 4 槽/8 槽内联块），但推导式降级传的是 `const_int(0)`（`src/lower/comp.cpp:92` 一带，`MakeList`；参照 `src/lower/call.cpp:54` 的 `call_runtime(RtFn::ListNew, lty, {const_int(0), const_int(vk)})`）。

**结论**：只对「迭代源已知 `len`」的推导式（`[f(x) for x in xs]`、`list(xs)` 之外的 `for` 循环 append 形态需要更多证明）把 `len(xs)` 传进去。

**收益**：估算 <1%（增长是摊销 O(n)，realloc 总拷贝约 2n 个 word）。**12 基准里唯一可能可见的是 sieve 初始化（500k append）**，但它的时间在 `flags` 清零与计数循环里。**估算（未实测）**。
**成本**：0.5 人日。**风险**：极低（容量只是提示）。**建议**：作为 D1/D2 的搭车项，不单独立项。

### D8. `len()` / `data` 的循环不变量提升（依赖 D1/D2，且要避开判负机制）

**现状证据**：nbody 每次访问有 `len` 装载（边界检查）与堆槽 `data` 重载；`heap-slot-promotion` 已证明**把堆槽放行到寄存器会净亏 5.5%**，因为峰值压力 6–8 槽 vs 6 个 GPR（`docs/heap-slot-promotion.md:76-92`）。

**结论**：**不做**「把 base 放进通用寄存器池」这条（已判负）。可做的是**在 unchecked 克隆体里把 `data` 的装载从「每次访问」降到「每块一次」**——这是块内 CSE，而 `dedup_block_loads`（bit2）已经判负（删 load 改变槽活跃区间 → 线性扫描重排 → 热槽丢寄存器，`docs/intloop-design.md:199-202`）。

**为什么仍列在这里**：因为 D2 之后「一次访问」只剩 `mov imm(%data,%idx,8)`，如果 `data` 仍每次从栈重载，D2 的收益会被吃掉一半。**必须在 D2 的验收里专门测这一项**（`asm` 里 `mov 0x??(%rsp),%r??` 的条数），但不单独立项。

### D9. 跨模块单态化（阻塞项，不做）

**现状**：正交的「同模块填洞」已落地（`src/typecheck/call.cpp:230`）；跨模块的洞在定义单元冻结（`docs/unknown-convergence.md:493-519`），修法是 `docs/module-hole-abi.md`，需要 bump `kModuleAbiVersion`（`src/ir/module.h:80`），并且已被显式记录为「暂不做」（`docs/next-round-plan.md:83`）。

**对 12 基准的覆盖**：heapq 类泛型不在任何基准的热路径上（`container` 基准用的是 `heapq.nlargest`，不在 12 基准里）。所以**即使做了，12 基准收益 ≈0**；收益面是 unknown 收敛的**正确性**（`sorted([0,1,2])` 抛 TypeError，`docs/unknown-convergence.md:540-554`），那是正确性问题，不是性能问题。**本文不立项，建议归到正确性线。**

### D10. 剩余 7 个未向量化基准的第一道门（回答 Q4）

| 基准 | 第一道门 | 类别 | 结论 |
|---|---|---|---|
| collatz | 内层 `while n != 1` 数据依赖 + 体内 if/else（`docs/vectorization-coverage.md:191-211`） | **能力**（masked-int + 先内联 `steps`） | 天花板 ~2×，占 1/12；`docs/vectorization-coverage.md:317` 已算过投入产出不成立 |
| nqueens | 体块以 `Branch` 结尾 + 体内 `call.direct`（自递归） | **不可能**（递归） | 关闭 |
| fasta | 体块以 `Branch` 结尾 + 体内 append/str/RNG 调用 | **调用即工作** | 关闭（`:319`） |
| wordfreq | 体内 `pa_dict_contains` + str 拼接 | **调用即工作** | 关闭（`:320`） |
| fannkuch | trip count ≤8（2-lane 守卫+尾块固定开销吃掉收益） | **收益模型** | 唯一纯收益模型问题，但期望值为负（`:321`） |
| binary_trees | 0 个循环块（纯递归） | **不可能** | 永久关闭（`:322`） |
| fib | 0 个循环块（纯递归） | **不可能** | 永久关闭（`:322`） |

**结论**：7 个里 **0 个**是「判据太保守、放宽就有收益」；1 个是收益模型问题但结论为负；其余是能力缺口或结构不可能。

### D11. 循环展开 / peeling（不建议，写清理由）

**证据**：本仓库对**代码布局位移**极度敏感，已有三次记录：intloop P1 初版裁块重编号 → matmul +9.7%；二版清空死块 → matmul +8.2%（丢 `.p2align 5` 循环头对齐）；inline P1 放宽内联预算 → nqueens +1.8%（热函数 `place` 被挤走），`docs/intloop-design.md:148-156`、`docs/inline-devirt-design.md:161-165`。

**结论**：展开会改变块数 → 改变对齐与线性扫描的区间坐标，收益必须**大于布局噪声**才可判；而 fannkuch（唯一 trip count 小的用例）本身只有 8.1ms，属噪声区。**不做**。

---

## 4. 推荐实验序列

### 4.0 判定路径（P0-0，所有条目的前置，非本人可改，仅提议）

因为 `perf stat -e instructions:u` 在本机不可用（`docs/next-round-plan.md:358`：12/12 MISSING 假红、avx512 断言静默跳过假绿），每条验收必须由下面三层组成，**缺一层就不算结账**：

1. **确定性 Ir**：`valgrind --tool=callgrind --callgrind-out-file=/tmp/cg.<tag> <binary>`（`valgrind`/`callgrind_annotate` 本机已装，`/usr/bin/valgrind`）。两次运行差异必须为 0（确定性自检）；A/B 报 `Ir` 差值与热点函数前 3 名。**这是唯一能判 1–3% 级别效应的口径**。
2. **asm 逐字节**：flag-off 必须与基线 `cmp` 完全相同（沿用 `docs/experiment-switches.md` 的口径）；flag-on 的差异必须**局限在目标函数**，用 `diff` 列出改动的函数名清单。
3. **墙钟只作 sanity**：`taskset -c <n>`、`min-of-11`、交替 A/B；**只声明 ≥5% 的效应**，<5% 一律写「噪声内，不作结论」。

补充：`Ir` 降而墙钟不降 ⇒ 归因 cache/branch，**立即停**（不再追）。这条要写进每份结账记录，避免再次把「少了几条指令」当成「变快了」。

### 4.1 机制建设 vs 收益兑现（必须分开记账）

| 阶段 | 条目 | 性质 | 依赖 | 人日 | 验收（可判定） | 回退条件 |
|---|---|---|---|---|---|---|
| **P0** | P0-0 判定路径（callgrind 差分脚本 + 基线重结账） | 机制 | — | 1 | 同一二进制两次 Ir 差 0；12 基准 Ir 基线入库 | 脚本本身不稳定（两次差 ≠0）→ 先修脚本 |
| **P0** | P0-1 nbody/matmul/wordfreq 的 IR 取证（副本槽、IndexLoad 形状、分配点） | 机制 | — | 0.5 | 产出「槽→定义源」表 + 每热循环的 op 直方图，存 `docs/perf/` | 取证结论与文档冲突 → 先修文档再谈优化 |
| **P0** | P0-2 pass 有效性审计（`PYADAMAS_OPT_STATS` 指纹：BCE/内联/LICM 的命中数） | 机制 | — | 0.5 | 每个门控 pass 给出「命中函数数/命中循环数」；0 命中必须给出「本就没形态」的证据 | 任一 pass 0 命中且无证据 → 该 pass 名下所有优化冻结 |
| **P1** | P1-1 D1 strided BCE | 兑现 | P0-0、P0-1 | 1.5–2 | nbody Ir −3%（≥3% 才保留）；difftest 0；asm 差异仅 nbody | Ir 降 <1% 或 matmul/spectral 任一退化 >1% → 撤 |
| **P1** | P1-2 D2 复合寻址 | 兑现 | P1-1（共用克隆体） | 1–1.5 | nbody Ir 再 −2%；LOOP_OPT=0 时 12 基准 asm 逐字节不变 | 同上 |
| **P1** | P1-3 D4 字符串构造链融合 | 兑现 | P0-0 | 3–4 | wordfreq Ir −5%；`str_build` 不退化；difftest 0 | <3% → 停（说明成本在 dict 探测） |
| **P1** | P1-4 D7 预分配（搭车） | 兑现 | — | 0.5 | sieve 初始化循环 Ir 下降 ≥1% | 无变化 → 保留代码但记「0 收益」 |
| **P2** | P2-1 D3 副本槽消歧 | 机制→兑现 | P0-1 取证成立 | 1.5 | LICM 在 nbody 上多提出 ≥1 个不变量（`opt_stats`） | 取证不成立 → 关闭 |
| **P2** | P2-2 D6 分配复用 | 兑现 | P2-1（活跃性工具） | 2–3 | fannkuch Ir −3%；ASan 0 报告 | 出现任何别名可观察 → 撤 |
| **P2** | P2-3 D5 元组 SROA | 兑现 | P0-2（site 计数 >0） | 1.5–2 | queue_sim 或 k1_tuple_sort Ir −2% | site 计数 = 0 → 关闭 |
| **P2** | P2-4 D8 克隆体里的 data 装载消减 | 兑现 | P1-2 | 1 | nbody asm 里 `mov off(%rsp)` 条数下降 | 与 bit2 同样的活跃性退化 → 撤 |

### 4.2 解锁关系（先做什么才能做什么）

- **P0-0 解锁全部**：没有确定性 Ir，P1/P2 的任何 <5% 结论都不可信。
- **P1-1 → P1-2**：两者共享 BCE 克隆体；分开做时 P1-2 的 asm 差异面不可控。
- **P0-1 → P2-1**：副本槽是「一份还是复用」决定改 lowering 还是改 opt，不能猜。
- **P2-1 → P2-2**：分配复用需要「槽的活跃区间」工具，而 P2-1 正好建立它。
- **P1-2 → P2-4**：只有 unchecked + 位移都到位，`data` 重载才成为主项。
- **P1-3 与其它无依赖**，可并行。

### 4.3 明确不排期的条目

D9（跨模块单态化，阻塞且对 12 基准 0 收益）、D11（展开，布局敏感）、以及 §2 里所有标 **不做** 的行。

---

## 5. 明确不做 + 理由（尤其「看着很香但本仓库条件下不成立」）

| 不做的事 | 看着很香的原因 | 为什么在本仓库不成立 |
|---|---|---|
| **逃逸分析 + 栈分配对象** | 教科书第一课；Go/Java 都靠它 | 12 基准只有 1 个类（`binary_trees`，已 0.66× C++）、热循环里 0 个逃逸候选（§1.6）；且无 tag 值可被任意 `unknown` 槽观察（§1.1-B），栈对象一旦进 RC/unknown 域就崩。成本 8–12 人日换 ≤0 收益 |
| **SROA 类实例（字段拆成标量）** | 同上，且能和内联叠加 | 同上；且实例字段全是 8B 字，「拆」只能拆成栈槽，而栈槽本来就在栈上——省的是 malloc，而 12 基准里没有热循环分配实例 |
| **Arena / region / bump 分配** | 一次 bump 抵十次 malloc | RC 的**精确析构与 `__del__` 时机是语言语义**（`docs/rc-cost-analysis.md:45-48`）；arena 只能整批释放 |
| **字段重排 / 结构体打包** | 缓存友好 | 用户类字段全是 8 字节字（`src/backend/call.cpp:209`），没有 padding 可省；改布局 = 改 ABI（`kModuleAbiVersion`） |
| **SSO 扩到 15/22** | CPython 就这么干 | `+24 = data` 是 codegen 硬编码契约（`src/backend/codegen.cpp:192`、`runtime/rt_internal.h:246`）；而 str 的成本主体是 RC（33%）不是字节（11%），扩容收益估算 <2% |
| **运行时字符串驻留表** | 省 hash + 省比较 | hash 已经缓存进 `chash`（`runtime/rt_dict.c:76-87`），dict 比较本来就按内容；驻留不省分配，只在 `is` 语义上有意义（Python 不保证） |
| **CHIR / RTA 全程序去虚拟化** | 教科书 OO 优化 | 分别编译 → 无全程序视图；且 P1-A 已证明「按槽号跨类匹配」不健全（`docs/experiment-switches.md:61-76`，`370_textwrap` OUTPUT DIFF） |
| **sealed / final 默认** | 打开大量去虚拟化 | Python 类可运行期改；现有守卫必须按 **vtable 实际地址** 比较才安全（`docs/inline-devirt-design.md:91-92`） |
| **循环展开 / peeling** | 消分支、提 ILP | 本仓库对布局位移极敏感，三次记录都是 +8~10% 的回归（`docs/intloop-design.md:148-156`）；唯一候选 fannkuch 只有 8.1ms，在噪声区 |
| **同块 load 去重（bit2）** | 少一次装载 | 已判负：删 load 改变槽活跃区间 → 线性扫描重排 → 热槽丢寄存器，matmul BCE 收益被吃一半（`docs/intloop-design.md:199-202`） |
| **堆槽提升 / 栈映射** | 「GC 看不见寄存器里的指针」 | 前提就错（`gc_scan_registers` 早就有），放行后净亏 5.5%（`docs/heap-slot-promotion.md:61-99`）；6 GPR 池已饱和 |
| **把 `list[int]` 装箱/加 tag** | 让动态路径统一 | 与「容器零拷贝重解释」冲突（§1.1-B），0.950 float-raw 实测成片回归（`docs/nan-boxing-design.md:748-764`） |
| **跨模块内联 / ThinLTO** | stdlib 调用开销大 | 模块接口只有签名没有函数体（`src/ir/module.h`）；要做必须把 IR 塞进接口 + bump ABI + 全量缓存失效；10+ 人日换 daily 估算 1–3% |
| **PIC / 内联缓存** | 动态语言标配 | 12 基准没有动态属性分派热点；属性访问已是 `FieldLoad` 静态偏移 |
| **Defunctionalization / stream fusion / interpreter elimination** | 高阶抽象零成本 | 语言无惰性流、无解释器热路径；闭包已是静态 `FuncAddr` |
| **dict entry 瘦身 32B→24B** | 更好的缓存密度 | prev/next/墓碑/free_head/order 全耦合在 entry 上（`runtime/rt_internal.h:367-373`），改一处要重写插入顺序链表与删除路径；估算 <1% |

---

## 6. 开放问题（需要 lead 拍板，≤5 条）

1. **P0-0（callgrind 判定路径）要不要先立？** 如果不立，本文 P1 的所有验收（−3%、−5%）都无法判定，等于无法结账；而它是共享前置（B/C 组同样需要）。我建议**作为下一轮的唯一 P0**，其它条目等它。
2. **立项门槛要不要写死成「命中 ≥1 个 12 基准单例 ≥3% Ir，或 daily 44 案聚合 ≥2%」？** borrow 的教训是合成 −48.8% / daily ±0% → 判负。按这条门槛，D5（元组 SROA）、D7（预分配）、字符串视图都会被挡在门外，D1/D2/D4 能进。请确认这是你要的取舍。
3. **nbody 类纯浮点循环还值不值得投？** D1+D2 合计 3–4 人日、估算 −5~10%，把 nbody 从 3.44× 拉到 ~3.1×。但 nbody 的上限在**lane 映射与寄存器分配**（C 组/后端），不在我这条线；如果后端那一半不做，我这半的收益仍然成立但看不到比值改善。**要不要两组一起排？**
4. **D4 做窄版还是 builder 版？** 窄版（`ConstStr + str(int)` 二元，1 人日，只覆盖 wordfreq 形态）vs 通用 `pa_str_build`（3–4 人日，覆盖 f-string/多段拼接/daily B 类）。窄版可判定、可回退；通用版收益面大但 daily 聚合大概率仍在噪声内。
5. **「中间对象」与 borrow 线的归属边界**：D4/D6 都会改变 `rc_inc/dec` 的形状，与 borrow 的 fail-closed 判据（`src/lower/borrow.cpp:36-80` 那 6 条）直接相互影响。**谁先落地谁定形状**——请指定顺序，否则两边并行会互相把对方的模式匹配打散（这正是 `fuse_dict_bump` 被 LICM 打散的历史教训，`docs/optimization-roadmap.md:224-233`）。

