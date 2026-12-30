# 11 backend-o2（O2 优化与寄存器分配）

审计日期：2026-12-30。对象：`src/backend/o2*.py` 15 个 shard（磁盘当前工作树，未提交改动）。只读审计，未构建、未运行任何用例。

## 覆盖范围

- 完整细读：`o2_ra.py`、`o2_ra2.py`、`o2_fpslot.py`、`o2_fpwin.py`、`o2_idx.py`、`o2_idx_tail.py`、`o2_append.py`、`o2_pin.py`、`o2_vec3.py`、`o2_devirt.py`（前 ~360 行：类索引/MRO、叶子方法判定、vtable 守卫直接调用；`dv_try_list_fold` 等 388–1150 行仅按函数与关键指令抽样）。
- 抽样阅读：`o2.py`（RA 驱动、`m4_temp_reg_op_ok`、调用者寄存器分配段）、`o2a.py`（类型/容器 kind、RC 内联、frame scan）、`o2_layout.py`（CFG/块布局前 200 行）、`o2_vec.py`（模板 A/C 主体）、`o2_vec2.py`（函数清单、`vec_f` 整数乘加模板、affine/alias 守卫）。
- 未逐行通读：`o2_vec2.py` 的字符串/流式 I/O 模板（`vec_str2_less`、`try_scaled_stream` 等约 700 行）、`o2_layout.py` 后半（块排序/分支概率）。未发现需要立即上报的问题，但不排除其中存在低概率边界缺陷。
- 为验证跨模块契约，只读参考了：`analysis.py`（栈帧/活跃区间）、`function_body.py`（prologue）、`emit.py`（epilogue/返回）、`machine_frame.py`（帧几何校验）、`machine.py`（寄存器校验）、`abi.py`、`func.py`、`emit_alu.py`、`src/lower/borrow.py`、`runtime/rt_api_memory.h`、`runtime/rt_gc.c`、`runtime/selfhost/list_core_mod.py`、`list_mod.py`、`runtime/rt_vthread_switch.{c,h}`。

总体印象：索引负索引/越界、浮点窗口的同列表与上下界、向量的非对齐访问与尾循环、去虚化的动态覆盖守卫、整数 GPR 被调用者保存与调用点溢出掩码，都有**显式的保守回退（slow/runtime 路径）**，多数“看起来危险”的路径在前置门禁处即放弃优化。下列 P1/P2 是静态可确认的契约缺口；其余列为待验证。

## 发现

### [P1] O2 内联 `list[i] = 堆对象` 跳过了增量 GC 写屏障

- **位置**：
  - SysV：`src/backend/o2_idx.py:558-655`（`gen_index_set_o2`），直接写数据槽在 `o2_idx.py:609-613`，旧值释放 `pa_rc_dec`/`pa_rc_dec_unknown` 在 `614-618、628-637`；类型不匹配才走 `pa_list_set`（`639-643`）。
  - Win64：`src/backend/o2_idx_tail.py:28-120`（`gen_index_set_o2_win64`），直接写在 `77-81`，旧值释放 `112-119`，slow 路径 `107-111`。
  - 对照（同类可变容器写操作有运行时相位守卫）：`src/backend/o2_append.py:160-172、304-308、501-505`，均为
    ```asm
    cmpl $0, pa_gc_incr_mark_fast(%rip)
    jne  <runtime slow path>
    ```
  - 运行时契约：`runtime/rt_api_memory.h:133-142`
    ```c
    extern int pa_gc_incr_mark_fast; /* Exported alias ... (gates write barrier). */
    void pa_gc_write_barrier(int64_t v);
    ... if (__builtin_expect(pa_gc_incr_mark_fast != 0, 0)) pa_gc_write_barrier(v);
    ```
    `runtime/selfhost/list_core_mod.py:50-53` 的列表写屏障：
    ```python
    if rt.pa_gc_incr_mark_fast != 0:
        rt.pa_gc_write_barrier(v)
    ```
    且运行时 `pa_list_set` 入口无条件调用 `_gc_insert_barrier(v)`（`list_core_mod.py:364-365`）；`list_mod.py:62-66` 同样。
- **类别**：内存安全 / RC-GC（写屏障遗漏，可能导致增量标记期间漏标新引用对象）。
- **证据**：
  1. O2 的 `index.set` 快路径在写入**新值**时没有任何 `pa_gc_incr_mark_fast` 读取或 `pa_gc_write_barrier` 调用（对 `o2_idx.py` 全文件检索 `gc`/`barrier`/`incr_mark` 无结果；`o2_idx_tail.py` 同样没有）。它只处理旧元素的引用计数：
     ```asm
     movq 16(%rcx), %r10
     movq (%r10,%rdx,8), %r11      # 旧值
     movq <new>, %rax
     movq %rax, (%r10,%rdx,8)      # 直接覆盖，无屏障
     ... pa_rc_dec / pa_rc_dec_unknown(%r11)
     ```
  2. 该路径对“新值是堆对象”的常见静态类型确实可达。`idx_store_val_kind` 对堆类型返回 `1`、unknown 返回 `2`（`o2a.py:19-27`）；`container_elem_kind` 对 `list[SomeClass]` 返回 `1`、混合元素返回 `2`（`o2a.py:28-48`）。SysV 分支中 `hk==1` 且列表 kind 为 `1` 或 `2` 时落入内联写（`o2_idx.py:604-627`：kind 0 走 slow、kind≥3 走 slow，kind 1/2 继续）；`hk==2` 还要求 kind==2 且位图为 0（`605-608`）。
  3. 新值的 RC 增加是另一条独立的 `pa_rc_inc`/`pa_rc_temp` 指令（见 `o2_idx.py:58、112、168、233` 的识别逻辑），它与“插入写屏障”不是同一机制：增量标记需要的是**容器存储事件**把新引用对象置灰/入缓冲（`pa_gc_write_barrier`），仅对新对象 `+1` 引用计数不能替代该屏障（RC 增加在参数传递、临时对象等大量非容器存储场景也会发生）。`emit_inc` 的常用内联快路径也不检查 `pa_gc_incr_mark_fast`（`o2a.py:56-87`）；`emit_dec` 仅在 `pa_gc_phase_fast`（另一个相位变量）时退到 `pa_rc_dec_slow`（`emit_alu.py:15-16、34-35`），同样不是对“新元素插入屏障”的保证。
  4. 编译器侧没有在 lower/后端统一为堆型 `index.set` 插入屏障：全 `src` 检索 `pa_gc_write_barrier`，仅命中 `src/lower/borrow.py:17` 的“借用运行时名”白名单（元数据）以及 `o2_append.py` 的运行时回退；没有任何 `e_call_rt(... "pa_gc_write_barrier")` 之类的插入。屏障实际只存在于 C/selfhost 运行时容器函数内部。
- **触发场景**：在增量标记进行中（`pa_gc_incr_mark_fast != 0`，通常由分配量达到阈值后的 GC 周期驱动），对 kind 1/2 的列表（例如静态类型 `list[Widget]` 或元素类型为 `object`/混合类型的列表）执行 O2 内联 `lst[i] = fresh_obj`，且该列表已被标记器扫描过（黑色）、新对象尚为白色。反复分配并在标记窗口内写入，随后触发回收/清扫。
- **影响**：标记器可能认为新写入的对象不可达而提前回收，造成 UAF、悬空指针、堆破坏或随机崩溃；在 ASan/GC 压力测试下表现为偶发内存错误，普通正确性用例因难以恰好落在标记窗口而漏检。注意：标量 `int/float` 元素（`hk==0/4`）不持有堆引用，不需要该屏障，不受影响；`kind==3`/未知列表与越界/类型不匹配仍走 `pa_list_set` 慢速路径（内含屏障）。
- **修复建议**：与 `append` 保持一致——在 `gen_index_set_o2` / `gen_index_set_o2_win64` 对 `hk==1/2`（堆值或可能为堆值）的内联写之前，运行时判断 `pa_gc_incr_mark_fast`；非零时要么直接回退到 `pa_list_set`（其内部已做 barrier、kind/bitmap 维护与负索引），要么显式以新值调用 `pa_gc_write_barrier` 后再写。注意 Win64/SysV 两套 emitter 都要改，并确认 `hk==2` 的 unknown 值也覆盖（运行时 `_gc_insert_barrier(v)` 对 `v==0` 有空判）。
- **置信度**：**中高**。“内联路径缺少 `pa_gc_incr_mark_fast` 门控/屏障、而 append 与运行时 `pa_list_set` 明确需要它”是静态确定的；**尚未在运行时构造出实际 UAF/崩溃**（只读约束，且需要精确制造增量标记相位）。建议用 GC 压力 + 强制标记开关（若有测试钩子）+ O2 编译的类型化对象列表赋值做回归。

### [P2] SysV 下 O2 浮点槽使用的 XMM6–XMM15 未在 prologue/epilogue 保存恢复（C→编译代码回调的 ABI 违背）

- **位置**：
  - 浮点提升寄存器池：`src/backend/o2_fpslot.py:5-9`
    ```python
    FP_SLOT_REGS = ["%xmm8", ..., "%xmm15"]
    WIN64_FP_SLOT_REGS = ["%xmm4"]
    ```
  - prologue 只对提升的 xmm 做清零、不保存入参/调用者旧值：`src/backend/function_body.py:145-153`（`xorpd` 清零；GPR 的 `push` 循环在其之前）。
  - epilogue 只 `pop` GPR 保存寄存器：`src/backend/emit.py:92-117`，循环 `for i in range(f.n_saved): popq SLOT_REGS[i]`，没有任何 xmm 恢复。
  - 帧几何只按 GPR 保存字数计算：`src/backend/machine_frame.py:9-16`（`saved_bytes = 8*n_saved`）、`68-87`（`n_saved` 必须等于 `SLOT_REGS` 前缀，且非生成器函数只允许 GPR）。
  - 运行时自身也把 xmm6–xmm15 视为被调用者保存上下文：`runtime/rt_vthread_switch.c:19`（注释“callee-saved set ... xmm6..xmm15”）、`45-47、68-70`（`movups %xmm8,...` 保存/恢复）、`runtime/rt_vthread_switch.h:8`。
  - 反证线索（项目注释把它们误当作易失寄存器）：`src/backend/func.py:418-422` 一带称 `pa_super_lookup` “clobbers caller-saved xmm8-15”。
- **类别**：ABI / 调用约定（SysV AMD64：xmm6–xmm15 为 callee-saved；Win64 下 xmm6–xmm15 同样非易失，但本项目 Win64 只用易失的 xmm4，见 `o2_fpslot.py:9` 与 `o2_fpwin.py` 头注释，因此 Win64 无此问题）。
- **证据**：O2 函数一旦把某个 `float` 命名槽分配到 `xmm8..15`，进入函数即 `xorpd` 覆写，返回时不恢复。编译生成代码之间的调用由调用方在调用点按活跃掩码把仍存活的浮点槽 spill 到栈、返回后 reload（`o2_fpslot.py:296-318` 的 `fpslot_call_mask`/`emit_fp_homes`，且 `fpslot_preserved_by_index` 仅对“C 运行时 helper 保留 xmm6–15”的列表索引调用豁免），因此**编译器自调用链内部通常自洽**；但普通 C 运行时（或通过 cffi/回调进入的 C 代码）若在一次对编译函数的调用前后，于 callee-saved xmm6–15 中持有活跃的 double，C 编译器不会预期被调用方破坏这些寄存器，可能导致调用方浮点状态丢失。
- **触发场景**：存在 C→PyAdamas 编译函数的回调边界（如 C 扩展/cffi 回调、运行时某些直接以函数指针调用编译帧的路径），且 C 侧在调用点附近把浮点局部量保存在 xmm12–xmm15（C 编译器在 -O2 下可能这样做），被调的 O2 函数又使用了浮点提升（`f.fp_slots` 非空、非生成器、无 EH 等门禁通过）。纯 Python 层的 oracle 测试因为 C 运行时的 Python 浮点多以堆对象/标签表示、很少在跨回调时把裸 double 留在 callee-saved xmm，可能难以复现。
- **影响**：回调返回后 C 侧浮点变量被错误改写，表现为数值错误、后续 C 计算异常或偶发崩溃；属于潜在的跨语言 ABI 契约违背。
- **修复建议**：二选一或组合：
  1. 对实际使用的 xmm6–15 在 prologue 以 16 字节 `movdqu`/`movaps` 保存、epilogue 恢复，并把保存区纳入帧大小与 16 字节对齐（当前 `MachineFrame` 仅按 8 字节 GPR 字数建模，需要同步扩展）；或
  2. 把浮点提升限制在调用者保存的 xmm0–xmm5（SysV），并确认这些寄存器在所有调用点都已按活跃掩码处理（当前 `o2_fpwin` 已刻意只用 xmm0–2，可作为参考）。
  同时修正 `func.py` 中“xmm8–15 是 caller-saved”的误导性注释。
- **置信度**：**中**。“缺少 xmm 保存/恢复”是确定的静态事实，且与运行时上下文保存约定矛盾；但**尚未构造出可观测的 C 侧失败**（需要特定 C 回调且 C 编译器恰好在该寄存器保留活值）。若主控能提供 cffi/C 扩展回调样例，建议补一个最小复现。

## 备注 / 待验证线索

以下为静态发现的可疑点或未闭合假设，**未达到正式 P 级报告标准**（缺触发路径/溢出语义确认/块序证据），供后续分区或作者复核：

1. **异常处理槽位的“handler hazard”扫描依赖块的线性顺序**。`o2_fpslot.py:62-98`（仅当 `handler_flags==1`）与 `o2_ra2.py:30-70` 的 `ra2_hazard`，都按 `f.blocks` 的下标顺序维护 `opened`（`pa_handler_push` 加一、`pa_handler_leave/discard` 减一），再据此把“保护区内 `store.slot` 且函数内有 `load.slot`”的槽标为 hazard 并禁止提升（fp 侧）/排除候选（整数侧）。若 `o2_layout.py` 的块重排使某个 try 区的 push 块与 leave 块在布局下标上不再单调（例如循环回边、冷块前置、多嵌套/重叠 try），`opened` 可能错误，导致本该因异常 longjmp 而必须留栈的槽被提升到寄存器。缓解事实：常规布局通常保持 try 体→续接块的前向顺序、handler 落地块后置，且 `pa_handler_*` 确为 `call.rt`（与 `lower/ir.py:160`、`lower/raises.py`、`with_stmt.py:207` 一致），不是旧的直接 op；Win64 还有 `handler_flags` 直接关闭 fp 提升（`o2_fpslot.py:36-41`）。**需要确认**：`o2_layout` 是否保证同一 try 的 push/leave 在线性块序中 push 在前，以及异常边是否进入 `fpslot_liveness` 的 CFG successor（当前 `o2_fpslot.py:180-207` 只处理 jump/branch/return/gen.*，未见 `eh.landing.pad` 边）。若异常边不进活跃分析，则 hazard 的正确性完全依赖上述块序假设，值得加断言或改为按 handler 区域的支配/后支配关系计算。

2. **整数向量累加/点乘的溢出语义**。`o2_vec3.py:252-256、289-293、310-328`（`vpaddq`/`paddq` 归约）、`o2_vec2.py:218-231、286-298、313-328`（32 位分解的 64 位乘法 + 累加）、`o2_vec.py:115-182`，在 `o2_vec3.py:358-417`、`o2_vec2.py:331-…` 的门控里只校验类型、单定义/单使用、寄存器安全、无 EH/生成器/标签模式，**未见数值区间或溢出检查**。若标量 `bin.add/bin.mul` 在 `tagged==0` 的原始 i64 路径下对溢出走 `pa_panic_overflow` 或转大整数（`emit_alu.py:660-677` 已确认除法/取模与 float→int 有溢出/哨兵处理，但本次未直接读到 add/mul 的溢出分支），则向量路径在“元素个数×量级使累加或乘积超过 2^63”时可能静默回绕或漏抛。现实触发需要极大列表（如累加和接近 2^63），概率低，故未定级；**需要确认** O2 整数加/乘的溢出策略（是否有区间证明、是否 panic/提升），以及向量模板是否只在可证明不溢出的循环上启用。

3. **`bytes` 下标在 O2 直接 `fail()`**。`o2_idx.py:460-466`（`gen_index_get_o2`）对 `base_ty=="bytes"` 抛出 `fail("bytes subscript out of subset: ...")`。若存在不经过前置 lower/类型门禁而直接以 O2 发射 `bytes` 下标（例如某些动态值或新语法路径），会是编译器硬失败而非错误结果；现有 corpus 全绿说明大概率在更早阶段被改写或回退，但建议确认该 `fail` 确实不可达（或改为运行时慢速回退），避免 O2 与 O0 行为不一致。

4. **`o2_devirt.py` 后半的 list 折叠（`dv_try_list_fold`/`fold_try`/`pack_weighted_sum`）本次仅抽样**。其 vtable 精确比较 + 不匹配走 `gen_vcall` 的主守卫（`o2_devirt.py:179-241、265-330`，比较在 `183-184、238-241` 与 `289-290、310-313`）对鸭子类型/动态覆盖是安全的：任何非预期函数指针都落到原始间接调用，叶子方法的字段偏移还受 `dv_field_ok`（`45-71`，要求 8 字节对齐、不越 `nfields`）和“单块、无调用、无 EH”（`dv_int_leaf:73-133`、`dv_has_eh:29-36`）约束。未发现误去虚化证据；但 `645-1150` 的 RC 计数、权重上界（如 `828-839` 的 16384/16383）与异常/生成器交互未逐行验证。

## 已核查且未发现可构造错误的关键点

- **负索引/越界（列表）**：SysV 取 `o2_idx.py:476-496`、存 `567-589`；Win64 存 `o2_idx_tail.py:38-57`。均先做无符号 `idx < len` 快判，负数经 `test/js` 后 `idx += len` 再以无符号比较；`len+idx` 对可表示的最小 i64（-2^63）不会因加法回绕而误判为越界内（实际列表长度远小于 2^63）。越界/归一化后仍非法者走 `pa_list_get/set` 并 `ud2`，没有把非法索引当合法偏移直接访问。
- **浮点窗口的同列表与边界**：`fp_try_window` 只把起始 `load.slot`（`s==obj`）标为 `"list"`（`o2_idx_tail.py:254-259`），其余列表类型的槽加载直接拒绝（`272-273`）；任何 `index.get/set` 的列表操作数必须是该 `"list"` 位置（`304-306`），因此不会把因子读错到另一个数组的基址。相对索引要求非负（`test/js`）、缩放乘法有溢出 `jo`、常量偏移 ≤1048576，并用 `len-base > max_offset` 的有符号比较覆盖上界（`399-426`）；打包下限 `pack_req` 仅用于进一步保守拒绝。窗口内浮点值要求单消费者、寄存器为 xmm（`230、322-323`），存在 store/load 顺序时不跨 store 重排（`427-429`）。
- **浮点精度/NaN**：标量与成对 SIMD 均按原表达式逐操作发射（`o2_fpwin.py` 的 `movsd/mulsd/addsd/subsd`、`movupd`+`mulpd/addpd/subpd`），不做跨 lane 求和、不做 FMA/结合律重排；`-0.0`、NaN 位与载荷按 64 位原样搬运（`movsd`/`movq`）。浮点归约向量（`o2_vec2.py`）实际是整数乘法分解，未发现浮点水平累加重排。
- **向量尾循环/别名/对齐**：`o2_vec.py`、`o2_vec3.py`、`o2_vec2.py` 的快路径都有 `j+1/j+3/j+7 < n` 与 `j>=0`（`js`）守卫、实际运行时长度二次校验、非对齐 `movupd/vmovupd`（无对齐假设）；多列表写读有独立指针相等/容量/kind/affine 守卫（如 `o2_vec2.py:134-158、198-206`），尾元素保留给标量循环。整数负除法的“算术右移+符号修正”在 `o2_vec.py:373-401` 正确实现（`psrad/pshufd/psllq/psrlq/por`）。
- **GPR 调用约定与栈帧**：被提升的整数槽位于 callee-saved 前缀 `SLOT_REGS`（rbx/rbp/r12–r15 一类），prologue/epilogue 成对 `push/pop`（`function_body.py`、`emit.py:107-116`），`MachineFrame` 校验数量、16 字节对齐、Win64 shadow 空间（`machine_frame.py:9-16、93-103`）。本地槽统一 8 字节（`analysis.py`/`machine.py` 的 `out_bytes+8*word`），fp 溢出 home 用原始槽号；在存在 `f.fp_slots` 时 `compact_self_frame` 直接返回、不做压缩（`o2_ra.py` 中 `len(f.fp_slots)>0` 即 bail），因此不会出现“寄存器提升后压缩掉栈字、却用旧槽号寻址”的重叠。调用点 fp 溢出按“指令后的活跃掩码”处理（`o2_fpslot.py:277-302`），并把单定义 load 经无 store 别名冲突的区间延长到其使用（`255-276`）。
- **参数寄存器固定**：`o2_pin.py` 的不动点传播为单调递增（仅在所有前驱 clean 时置 1），提前终止只会少固定（保守），不会把已被调用/clobber 的寄存器误判为可用；`field.set` 等对 `%rcx/%cl` 的破坏按块内最早 clobber 位置保守失效（`o2_pin.py` 相关 `clob` 判定）。
- **append 快路径**：容量/长度/kind（0 与 4 分别为整数/浮点原始元素）与负索引不适用（append 仅尾写），长度比较 `len>=cap` 走运行时；字典字符串键 bump 有哈希桶、容量、entry 有效性、键指针相等多重检查，不等即回退 `pa_dict_bump_str`（`o2_append.py` 字典段）。浮点 append 为原始 64 位搬运（`movq`/`movsd`）， tagged 值走 `gen_append_tagged_o2`。

## 结论

本路最需要跟进的是 **P1 的 O2 `index.set` 增量 GC 写屏障遗漏**（与 append 的既有守卫和运行时 `pa_list_set` 行为不一致，建议优先补回归并在 GC 压力下验证）；其次是 **P2 的 SysV 浮点 callee-saved 寄存器未保存**（跨 C 回调的 ABI 隐患，当前缺少端到端复现）。其余高风险面（负索引、越界、浮点重排、向量尾/别名、去虚化动态覆盖、栈对齐与 fp 溢出掩码）在静态阅读中均有保守回退，未形成可直接给出错误机器码的确定缺陷；两个低置信度方向（异常槽 hazard 的块序假设、整数向量溢出语义）已列入待验证。
