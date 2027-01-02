# 12 · 循环优化 pass 群与循环级 IR

## 汇总卡片

- **结论**：数值慢例的循环体大多没进入“证明后直访”。`buffer` 下标在降生成时就是 `pa_buffer_get/set_*` 调用（每次含 magic、负索引、越界、元素类型分派）；BCE/ILV/VB/LPTR 只覆盖 `list/tuple`，且 IV、仿射系数、写回、步长、纯算术调用等限制把矩阵乘/FFT/筛法/网格挡在门外；浮点循环携带量还因 SSA 只提升 `int/bool` 留在栈槽。
- **最大单点收益（估算，未实测）**：A5 `matmul` 9133 ms。先做 buffer 证明+数据指针直访+浮点槽提升（P0），约 **1.0–2.5 s**；再叠加逐元素浮点 SIMD（不重结合、不 FMA）与分块（P1/P2），约 **0.3–0.6 s**。C++ 138.4 ms 含 FMA/向量化/缓存优化，严格 IEEE 下不承诺追平。
- **现代模式（≤4）**：①Go `prove` 式检查外提+版本化/peeling；②LLVM 新 PM 固定点（SCEV/LSR、Rotate、LICM、Unroll、VPlan）；③带守卫 SIMD 与显式 fast-math（归约/FMA 需开关）；④循环分块/交换/融合（Polly/Pluto）。
- **优先级**：P0 统一可索引容器门与 buffer 直访、BCE 仿射下标和 `set`、浮点槽/指针提升；P1 放开纯算术 ILV 克隆预算、可变步长/余数展开、Win64 浮点向量；P2 SCEV-LSR、分块融合、fast-math。F3/E2 非循环 IR 瓶颈。

实验：`docs/opt-explore/scripts/12/{matmul_buf,list_fp_sum,sieve_i32}.py` 及 `out/`。原生 `build` 不接受 `--opt`/`--opt-report`（报 unknown option），仅得 `opt=pipe passes=32 changed_funcs=13`、`scalar_ssa promoted=3`；逐 pass 消融走 Python 驱动或测试 harness。

## 1. 摘要

1. O2 是历史槽位的线性序列：`fold`→inline/self_unroll/licm/fwd/unroll/global_fwd/dict/ifconv/gpromote/vbounds/rotate/fwd/cse/jump/ilv/bce/rotate_relaxed/scalar_replace/rc_*/parity/list_data_ptr/and_chain/arg_hoist→`fold`→`scalar_ssa`（`src/opt/pipe.py:11-93`）。`ilv/bce` 门 `loop_opt&2` 默认开；dedup/cse#2、tailr1、exc_direct、inline_tuple_load 默认关（`:68-70`）。
2. `buffer` 读在 `src/lower/expr_gen.py:245-247`、写在 `src/lower/call_b.py:729` 直接生成 runtime call；`runtime/selfhost/buffer_mod.py:150-215` 每次做 magic/负索引/len panic/`elem_kind` 分派。n=16 矩阵乘汇编 `out/mm.s:585-613`：内层每轮 2 个 get+1 个 set，无 packed 浮点指令（仅 2 `addsd`、1 `mulsd`）。
3. 边界 pass 形态窄：`bce_ty_list_or_tuple` 仅 `list[`/`tuple[`（`bce.py:37`），ILV 复用（`ilv.py:606,637`），VB 同样限定（`vbounds.py:155`）。LPTR 用更宽的 heap 判定（`lptr.py:157`），但只改写已 `unchecked` 的 int/bool 访问、取数按 list 布局 +16，而 buffer 下标在降生成时已是 call，实际没有可改的 index 指令。BCE 仅认 0 起、+1、len 链≤4 拷贝、基址稳定、entry 块内 IV 直读的 `get`，不改 `set`（`bce.py:409-443,519-540`）。ILV 是版本化而非 LSR，且要求最内层含 shape-inert 直接调用，纯算术循环被排除（`ilv.py:417-439`）；仿射仅系数 ±1+至多两偏移，`bin.mul` 失败（`:202-260`）。
4. 无 SCEV/IV 演化/数组依赖；`src/ir/flow.py` 只给自然循环体、支配树、出口边，`src/ir/analysis.py` 给 cfg/dom/loops/SlotEffects/MemorySSA。SROA 只提升 int/bool（`scalar.py:42,62`），float 累加器/`aik` 留栈槽；调用后可见 `movsd ...288(%rsp)` 溢出重载。设计文档明确矩阵内核需先做指针/步长/边界提升，且默认不做 FMA/重结合（`docs/design/generalization-dependencies.md:102,190-191`）。

## 2. 逐 pass（路径前缀 `src/opt/`）

| pass | 对象/触发与限制 | 数值循环收益 |
|---|---|---|
| `licm.py` | 自然循环不变量入 preheader；不提升 heap 槽/`addr`/`len`/raise/调用；整数 `+ - * & | ^`，浮点仅 `+ - *`（`:18-24,119-139`），float→int 等可能 raise 的转换保守 | 仅标量不变式；A2 的 sqrt 调用、浮点除法、buffer 基址/长度均提不出 |
| `unroll.py` | 仅 1..8 常量 trip 完整展开，body≤260、膨胀约≤1100；单入口单 latch、无 break、IV 唯一写、无 addr(IV)、整数（`:10-11,411-475,738-754`） | 初始化等小循环；动态/嵌套/步长/调用主循环不触发，无部分展开 |
| `bce.py` | while/for 规范化+函数 shape-inert 分析+IV/len/base 证明；只改 entry 块 IV 直读 `get`，`set` 不改；算术指令允许但不可判定调用使函数保守（`:141-226,301-550`） | 连续 list/tuple 下标。`list_fp_sum` 无 `pa_list_get`（O2 内联守卫/直访共同作用，非单 pass 归因）；`i*n+j`、写回、buffer 不行 |
| `vbounds.py` | 基址与下标均不变的 `get` 克隆版本化；禁调用（纯 rt 例外）与 `set`（`:86-155,232-330`） | 固定列/偏移只读；随 IV 变化的 `row_i+j` 与矩阵写回无效 |
| `ilv.py` | 最内层+shape-inert 直接调用；`get/set` 候选、元素 kind 与负索引/上界守卫；系数 ±1、≤2 偏移；候选/克隆预算（`:202-260,417-596,752-939`） | 主要服务带用户调用的 list 循环；纯算术矩阵/FFT/筛法被调用门排除；不是强度削减，不支持乘法系数 |
| `rotate.py` | old/relaxed 两版把 header 判定移 latch（`pipe.py:29,37`） | 间接规范化；relaxed 在 BCE 后，之后无第二轮 LICM/BCE/unroll，缺固定点 |
| `ifconv.py` | 空 else、累加器 ±1 的菱形；**仅整数，浮点显式排除**（`:22-45`） | 整数分支计数；A3 浮点/多语句更新不适用 |
| `gpromote.py` | 模块级 int/float/bool 标量提升，唯一出口回写；非入口函数需无调用无 raise（`:336-420`） | 局部为主的基准收益小；heap/容器不提升 |
| `fwd.py` | 块内槽转发、拷贝传播、分支线程、死存储/块、全局加载；跨块槽转发关闭（`:26`）；O2 两次（`pipe.py:19,30`） | 减少块内移动；不解决跨迭代下标/累加器 |
| `lptr.py` | 对 heap 容器（list 数据在 +16）已 `unchecked` 的访问缓存数据指针，≤3/循环、≤4 指针，非 inert 调用后重载；加载值仅 int/bool，定宽整数排除（`:24-27,114-150,203-229`） | 整数 list 热点；float 值与定宽元素被排，buffer 因 call 形态/布局偏移暂无候选；无 unchecked 时不改写 |
| `parity.py` | 专用奇偶相邻写融合（`pipe.py:40`） | 通用数值内核基本无收益 |
| `and_chain.py` | 短路 AND 链合并单分支（`pipe.py:45`） | 减少分支，不涉数组/浮点热点 |
| `cse/gvn/sccp/fold/dse/arg` | CSE 块内可用表达式；GVN/SCCP/DSE 偏保守且默认不占 O2 槽；fold 严格保序浮点 `+ - *`、无 FMA（`pipe.py:11-47,84-88`）；arg 前置纯参数计算（`pipe.py:46`） | 可消块内重复 `i*n`/参数算术；无跨迭代 LSR。arg/and_chain 为独立注册 pass |

## 3. 循环级 IR 提供什么

- `ir/flow.py`：迭代支配集、回边闭包求自然循环（header/body/exit）、活跃性；**无嵌套深度、trip 符号、SCEV、数组依赖**。`ir/frontier.py` 仅支配边界（供 SSA）。`ir/analysis.py:45-145` 惰性提供 cfg/dom/loops、`SlotEffects`（地址/写/来源拷贝）、`MemorySSA` 与调用效应；不能证明跨迭代别名（如 C 与 B 不重叠）或元素级写后读。
- `ir/scalar.py:39-105` 仅提升 int/bool 槽，并对后端向量模板保护区域保留；float 累加器/寄存器压力在调用后产生栈溢出。
- IV/步长/长度求值分散在 `unroll.unr_eval_const`（`:226`）、`bce`、`ilv.affine`，无共享 affine/trip 分析，是能力不一致与重复实现的根因。

## 4. 慢例剩余形态（源码 `ultra-bench/pya/main.py`）

| 用例 | 写法要点 | 剩余瓶颈/被排除原因 |
|---|---|---|
| A2 797 | `float(i)`、`sqrt`、除法、加法（`:63-74`） | 无下标；sqrt 非负时内联 `sqrtsd`（`backend/emit.py:625-655`），但转换/除法/标量加法仍在，无向量数学；浮点和不能重结合 |
| A3 759 | 复数浮点递推+分支（`:77` 起） | float 槽不提升、分支与循环携带依赖；ifconv 拒浮点；默认无 FMA/重结合 |
| A5 9133 | buffer，i-k-j，`c[row_i+j]+=aik*b[row_k+j]`（`:100-135`） | 每轮 3 个 buffer 调用+索引算术+栈溢出；`i*n` 类乘法、写回、非 0 偏移使 BCE/ILV/VB 失效，lptr 无 unchecked 且排 float；无向量模板命中 |
| A7 6185 | buffer f64，`i+k`/`i+k+half`，cos/sin 在外层（`:150-205`） | 内层仍 buffer 调用；多 IV/偏移与 set 超出 ILV 仿射和 VB 条件；复数成对布局无现成模板 |
| A8 2258 | `buffer_i32`，`j+=i` 步长、条件写（`:220-245`） | BCE 仅 +1；ILV 可表不变步长但无调用门拦截；stride 不利于连续向量；定宽 i32 需核对值类型/`_i64` 分派 |
| G13 7901 | buffer_i32 网格+list 邻居偏移，9 读 1 写、数据分支（`:1424-1480`） | 下标含 `xm[xi]` 等加载，非纯仿射；set 不被 BCE 改；多语句/分支阻止 ifconv 与掩码向量；调用与形状保守性正确 |
| G7 1686 | queue/邻接/visited，动态 `head<tail`、入队增长（`:1380-1422`） | 边界随写增长、容器别名，无法证明 len 不变；热点为 i32 runtime 访问/队列操作 |
| E2 726 / F3 1924 | socket 发送；bytes `find/count/slice` 与切片拼接（`:972,1225-1285`） | 网络/bytes 方法与分配拷贝主导；循环 pass 被调用和 shape 变化正确排除。E2 仅约 1.3 倍，未达显著阈值；F3 归容器零拷贝/缓冲协议分区 |

测试锚点（未跑全量）：`tests/run/{bce_affine,dual_iv_bce,while_bound_bce,strided_induction_var,unroll_const_range,licm_invariant_loops,licm_float_convert,loop_opt_copy_slot_bce,intloop_bce_dedup}.py`，及 `tests/compiler/asm_cases/{fp_loop_sum,for_range_*,loop_nested*}`。注意 `bce_affine.py` 注释称任意正系数，但当前 `ilv.affine` 仅 ±1；系数乘法可能由后端守卫承担或尚未实现，需以汇编/逐 pass 报告核实，不能直接当已支持。

## 5. 现代模式

1. **Go prove/边界外提+版本化**：<https://go.dev/doc/go1.7#compiler>、<https://github.com/golang/go/blob/master/src/cmd/compile/internal/ssa/prove.go>。统一基址/长度/仿射/负索引证明，失败走保留异常顺序的慢路径。
2. **LLVM 循环 PM 与 SCEV/LSR**：<https://llvm.org/docs/NewPassManager.html>、<https://llvm.org/docs/Passes.html>。现状 rotate 后无固定点、无 LCSSA/IndVar 化简；建议仅在 CFG 实际变化时追加受限二轮 `fwd/cse/licm/bce`。
3. **VPlan 与浮点语义开关**：<https://llvm.org/docs/Vectorizers.html>、<https://llvm.org/docs/LangRef.html#fast-math-flags>。A5 的逐元素独立更新可在不重结合全局和、不 FMA 时向量化；归约顺序/FMA 仅在显式 fast-math 或 PGO 下放开。
4. **分块/交换/融合**：Polly <https://polly.llvm.org/>、Pluto <https://pluto-compiler.sourceforge.net/>。A5 已 i-k-j 但缺分块；G13 是 stencil 融合。当前缺跨迭代依赖与数组别名分析，宜先做已知形状+运行时守卫的受限 kernel，而非通用多面体调度。

## 6. 落地清单（文件/函数）

**P0**
1. 可索引容器统一谓词：新增/替换 `bce_ty_list_or_tuple`（`bce.py:37`），纳入 `buffer` 与 `buffer[float]/buffer[int]`（类型串见 `src/lower/expr_type.py:631-634`）；ILV `:606,637`、VB `:155` 同步。利用 buffer 定长/无 append，并确认 `bce_shape_inert_inst`（`:172`）对标量 `set` 与元素种类的处理。
2. buffer 直访闭环：要么把读/写降生成改为 `index.get/.set`（`expr_gen.py:245-247`、`call_b.py:729`），要么在 BCE/ILV/LPTR 识别 `pa_buffer_*` call；后端参考 list 的 O2 守卫（`backend/o2_idx.py:457-496,558-655`、`o2_idx_tail.py`），buffer 偏移对齐 `runtime/selfhost/buffer_mod.py:150-157`。保留负索引、panic、kind 分派与异常顺序。
3. 仿射下标+写回：BCE 增加 `c0+stride*IV`（正不变步长、上界/溢出守卫），把改写扩到单 latch 循环内稳定基址的 `set`；`j+=i` 类用“正不变步长+可证 trip/除法余数”处理，否则回退。求值可复用 `unr_eval_const`（`unroll.py:226`）。
4. 指针与浮点槽：`lptr_scalar_int`（`lptr.py:24`）评估 float/i32 存储宽度；`ir/scalar.py:39-105` 对无逃逸、无跨调用存活的 float 槽开放提升，保留向量保护区域。前置是 P0-2 消除调用打断。

**P1**
5. ILV 用克隆体大小/寄存器/候选密度预算替代“必须有直接调用”硬门（`ilv.py:417-439`），仿射支持常量乘法并复用 P0-3；动态 trip 做 peeling/因子 2/4 余数展开，保留 break/异常/溢出语义。
6. Win64 浮点向量：泛化 `o2_fpwin`/`o2_vec*` 为 buffer 连续 f64 加载、独立 mul/add/store 与掩码/余数；FMA、归约重结合仅进显式开关/PGO。验收模式取 A5 内层 `C[j]+=A[k]*B[j]`。
7. 条件性二轮规范化：rotate/ILV/unroll 后按变更标记追加 `fwd→cse→licm→bce`，复用分析缓存。

**P2**
8. 共享 SCEV/IV 与 LSR：指针递推替代 `i*n` 重复乘法与寻址；A8 步长、FFT 复数对。
9. 分块/交换/融合/分布：需先补数组依赖/别名；先受限静态 tile 或离线专用 kernel。
10. F3/E2 不做循环展开；优先 bytes 零拷贝、切片复用、发送合并等容器/IO 改造。

**收益估算（结构性推断，非新计时）**：A5 9133→P0 约 **1.0–2.5 s**，叠加 P1/P2 约 **0.3–0.6 s**（不承诺到 138 ms）；G13 7901→**1.2–2.5 s**、后续 **0.4–0.9 s**；A8 2258→**0.4–0.9 s**；A7 6185→**1.5–3 s**；A2 循环 pass 无空间，向量数学约 **0.2–0.4 s**（L，含异常语义）；F3/E2 预期 <1.5×。

## 7. 验证与红线

- 改动后用 `scripts/12` 三例对比 call 数、边界 `cmp/jae`、浮点栈溢出、向量指令与输出（n=16 校验值 `1554736.0`）。
- 必须保持：负下标回绕、越界 panic 与异常顺序、`set` 的 RC/写屏障、容器别名、append/resize/shape 变化、浮点舍入/NaN/异常标志；快路径失败必须落到等价慢路径。
- 优先回归 `tests/run` 的 bce/ilv/vb/rotate/unroll/licm/lptr/scalar 用例与 `asm_cases` 快照（本次未跑全量）；新增 buffer 正负/越界、仿射系数与可变步长、动态余数、浮点顺序四类。
- 局限：未跑 ultra 全量与完整测试、未改源码；ms 区间引用 `docs/opt-explore/ultra-result-20260101.md` 与静态汇编，不是新测时。`changed_funcs=13` 为整管汇总，不能归到单 pass。
