# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_mod.py ——模块模式发射段（多模块编译链：模块 .s 的 init/ready/
#   符号导出；入口 main 包装器从 asm.py 尾段原样移入）。
# 顺序契约：asm_func.py → asm.py → asm_mod.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def emit_module_head(st: EmitState, m: Module) -> None:
    # B13：与入口 pa_disable_unknown_index 判据同口径。
    if len(m.cls_names) != 0 or module_has_unknown_vreg(m) != 0 or module_has_big(m) != 0:
        st.unknown_index_on = 1
    if m.plan.link_closure == 1 and (len(m.imports) > 0 or m.plan.identity.entry == 0):
        st.unknown_index_on = 1
    path: str = m.srcpath
    abi_section_relro(st)
    i: int = 0
    while i < len(m.strings):
        s: str = m.strings[i]
        emit(st, "\t.align 8")
        emit(st, "\t.quad 0")
        emit(st, "\t.quad 0")
        emit(st, "\t.long 0x80000000")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, ".Lstr" + str(i) + ":")
        emit(st, q(str(m.pubs[i])))
        nb: int = len(s.encode())
        emit(st, q(str(nb)))
        # Keep the established literal encoding by default. At O2, seed the
        # compact hash slot for short literals too; the trailing copy is
        # still required by older runtime objects and the Windows ABI.
        cached: str = q("0x" + hex64(str_hash(s))[2:])
        emit(st, cached if nb > 7 or m.plan.opt2 == 1 else "\t.quad 0")
        emit(st, q(".Lstr" + str(i) + "_c"))
        emit(st, cached)
        emit(st, ".Lstr" + str(i) + "_c:")
        emit(st, "\t.ascii \"" + asm_escape_bytes(s) + "\"")
        emit(st, "\t.byte 0")
        i += 1
    if len(m.bigs) > 0:
        # P3 big 字面量：永生 BigInt 静态对象，RC 头/limb 与 rt_big.c 一致。
        abi_section_relro(st)
        i = 0
        while i < len(m.bigs):
            bl: list[int] = big_limbs(m.bigs[i])
            emit(st, "\t.align 8")
            emit(st, "\t.quad 0")
            emit(st, "\t.quad 0")
            emit(st, "\t.long 0x80000000")
            emit(st, "\t.long " + str(32 + (len(bl) - 1) * 4))
            emit(st, "\t.long 9")
            emit(st, "\t.long 0")
            emit(st, ".Lbig" + str(i) + ":")
            emit(st, "\t.quad " + str(bl[0]))
            j: int = 1
            while j < len(bl):
                emit(st, "\t.long " + str(bl[j]))
                j += 1
            i += 1
    abi_section_relro(st)
    emit(st, "\t.align 8")
    emit(st, ".Lstrtab:")
    i = 0
    while i < len(m.strings):
        emit(st, q(".Lstr" + str(i)))
        i += 1
    # big 字面量与 str 共用登记表（pa_register_literals 按 RC 头登记）。
    i = 0
    while i < len(m.bigs):
        emit(st, q(".Lbig" + str(i)))
        i += 1
    if len(m.strings) == 0 and len(m.bigs) == 0:
        emit(st, "\t.quad 0")
    emit(st, "\t.bss")
    emit(st, "\t.align 8")
    i = 0
    while i < len(m.globals):
        # 跨模块 extern 全局（debug 名含点号 / 模块类 ctor 符号）的存储
        # 属于对方模块，本模块只引用符号（stage0 codegen.cpp 的 external 跳过）。
        if extern_global_name(m.globals[i]) == 0:
            g: str = global_sym(m, i)
            emit(st, "\t.globl " + g)
            emit(st, g + ":")
            emit(st, "\t.zero 8")
            # P3：unknown 全局的平行 tag 字（cpp-final:src/backend/codegen.cpp 的
            # global_tag_eligible 口径）。初值 0 = UNK 探针回退。
            if m.tags_on == 1 and global_tag_eligible(m, i):
                gt: str = global_tag_sym(m, i)
                emit(st, "\t.globl " + gt)
                emit(st, gt + ":")
                emit(st, "\t.zero 8")
        i += 1
    abi_section_relro(st)
    emit(st, "\t.align 8")
    emit(st, m.plan.prefix + "$roots:")
    i = 0
    while i < len(m.globals):
        # 外部全局不在本模块的 GC 根表里（存储属于对方模块）。
        if extern_global_name(m.globals[i]) == 0:
            emit(st, q(global_sym(m, i)))
        i += 1
    # 非入口模块的一次性初始化标志（.bss $ready；入口模块不发）。
    asm_emit_module_ready(st, m)
    # 类元数据（vtable/MRO/own_slots/dunder 槽/named 表）在 roots 之后、
    # 闭包池之前（cpp-final:src/backend/codegen.cpp 同一位置）。
    if len(m.cls_names) > 0:
        abi_section_relro(st)
        emit_class_meta(m, st)
    abi_section_relro(st)
    emit_dyn_arity(st, m)
    i = 0
    while i < len(m.funcs):
        emit(st, "\t.align 8")
        emit(st, "\t.quad 0")
        emit(st, "\t.quad 0")
        emit(st, "\t.long 0x80000000")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        emit(st, ".Lclos" + str(i) + ":")
        # T-COV async：resume 函数不是函数值参与者，闭包描述符直接指函数
        # 本体（stage0 closure_needs_shim 对可挂起函数返回 false）。
        if m.funcs[i].is_gen == 1:
            emit(st, q(entry_ref(m.plan, i)))
        else:
            emit(st, q(".Lshim" + str(i)))
        emit(st, "\t.quad 0")
        i += 1
    # P0：程序里有类实现 __del__ → 给运行期一个强符号覆盖 rt_del.c 的弱定义
    # （stage0 cpp-final:src/backend/codegen.cpp 同一位置：闭包描述符之后、.rodata 之前）。
    # 多个被导入模块都可能有 __del__ 类；非入口发 weak 定义避免重复符号
    # 链接失败（强定义仍优先，入口有 __del__ 时语义不变）。Win64 由运行期 init 置位。
    if m.has_del_class == 1 and st.abi.win64 == 0:
        emit(st, "\t.data")
        emit(st, "\t.align 8")
        if m.plan.identity.entry == 1:
            emit(st, "\t.globl pa_has_del_classes")
        else:
            emit(st, "\t.weak pa_has_del_classes")
        emit(st, "pa_has_del_classes:")
        emit(st, "\t.quad 1")
    abi_section_rodata(st)
    emit(st, "\t.Ldbfile: .asciz \"" + asm_escape(path) + "\"")
    i = 0
    while i < len(m.funcs):
        emit(st, "\t.Lfnname" + str(i) + ": .asciz \"" + asm_escape(fn_name(m, m.funcs[i])) + "\"")
        i += 1
    emit(st, "\t.text")
    emit(st, "\t.file 1 \"" + asm_escape(path) + "\"")
    # T-COV async：生成器帧释放函数（gcrel）在函数之前发射（stage0
    # cpp-final:src/backend/codegen.cpp 同一位置；槽种类/顺序来自 lower 的 gen_meta 侧通道）。
    # opt 管线可能在 resume 里追加临时槽（如 join 物化），而 gen_meta 是
    # lower 期快照。帧尺寸按 resume 声明的实际槽数取大值，并把晚加的堆槽补登记
    # 进 gcrel（否则 pa_gen_new 少分配 → resume 越界读写）。
    gi4: int = 0
    while gi4 < len(m.gen_n_slots):
        ridx: int = m.gen_resume[gi4]
        if ridx >= 0 and ridx < len(m.funcs):
            rf: Func = m.funcs[ridx]
            if rf.n_named > m.gen_n_slots[gi4]:
                sx: int = m.gen_n_slots[gi4]
                while sx < rf.n_named:
                    if generator_slot_heap(m.types, rf.slot_ty[sx]):
                        m.gen_kinds[gi4].append(sx)
                        m.gen_kinds[gi4].append(1)
                    sx += 1
                m.gen_n_slots[gi4] = rf.n_named
        gi4 += 1
    gi3: int = 0
    sh3: int = st.abi.shadow_space
    a0: str = st.abi.arg_int[0]
    a1: str = st.abi.arg_int[1]
    while gi3 < len(m.gen_n_slots):
        emit(st, "")
        emit(st, "# ---- gcrel gen g" + str(gi3) + " ----")
        emit(st, "\t.align 8")
        emit(st, ".Lgengcrel" + str(gi3) + ":")
        abi_cfi(st, "\t.cfi_startproc")
        emit(st, "\tpushq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 16")
        abi_cfi(st, "\t.cfi_offset %rbx, -16")
        if sh3 > 0:
            emit(st, "\tsubq $" + str(sh3) + ", %rsp")
        emit(st, "\tmovq " + a0 + ", %rbx")
        # stage0 codegen.cpp 两阶段：异常上下文槽（种类 3/4）在 status 检查**之前**
        # 无条件释放（正常终止时 gen_finish 的 exc_leave 才写回槽，release_slots 已跑
        # 完）；其余 RC 槽（1 堆 / 2 unknown owned）只在 status != 1（异常逃出/GC）时
        # 释放，正常终止 status==1 直接跳过。
        kk3: int = 0
        while kk3 + 1 < len(m.gen_kinds[gi3]):
            slot3: int = m.gen_kinds[gi3][kk3]
            kind3: int = m.gen_kinds[gi3][kk3 + 1]
            if kind3 >= 3:
                emit(st, "\tleaq " + str(8 * (10 + slot3)) + "(%rbx), " + a0)
                emit(st, "\tmovq $" + str(kind3) + ", " + a1)
                emit(st, "\tcall pa_gen_slot_release")
            kk3 += 2
        emit(st, "\tcmpq $1, 8(%rbx)")
        emit(st, "\tje .Lgengcreldone" + str(gi3))
        kk3 = 0
        while kk3 + 1 < len(m.gen_kinds[gi3]):
            slot3 = m.gen_kinds[gi3][kk3]
            kind3 = m.gen_kinds[gi3][kk3 + 1]
            if kind3 == 1 or kind3 == 2:
                emit(st, "\tleaq " + str(8 * (10 + slot3)) + "(%rbx), " + a0)
                emit(st, "\tmovq $" + str(kind3) + ", " + a1)
                emit(st, "\tcall pa_gen_slot_release")
            kk3 += 2
        emit(st, ".Lgengcreldone" + str(gi3) + ":")
        if sh3 > 0:
            emit(st, "\taddq $" + str(sh3) + ", %rsp")
        emit(st, "\tpopq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 8")
        abi_cfi(st, "\t.cfi_restore %rbx")
        emit(st, "\tret")
        abi_cfi(st, "\t.cfi_endproc")
        gi3 += 1
    if len(m.cls_names) > 0:
        emit_class_dynwrappers(m, st)
    if len(m.cls_names) > 0:
        emit_class_dtors(m, st)

def emit_body_span(st: EmitState, m: Module, lo: int, hi: int) -> list[str]:
    # Spill insertion only looks back into the current function. Compact
    # completed lines between functions; both consumers join with LF.
    chunks: list[str] = []
    ix: int = lo
    while ix < hi:
        emit_func(st, m, m.funcs[ix])
        ix += 1
        if len(st.out) >= 16384:
            chunks.append("\n".join(st.out))
            st.out.clear()
    return chunks

def emit_debug_span(st: EmitState, lo: int, hi: int) -> None:
    # emit_func appends debug records in function order. Consume each exactly once.
    ri: int = 0
    fi: int = lo
    while fi < hi:
        emit(st, q(".LdbgStart" + str(fi)))
        emit(st, q(".Lfnname" + str(fi)))
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        while ri < len(st.rec_fn) and st.rec_fn[ri] == fi:
            emit(st, q(st.rec_label[ri]))
            emit(st, q(".Lfnname" + str(st.rec_origin[ri])))
            emit(st, "\t.long " + str(st.rec_line[ri]))
            emit(st, "\t.long 0")
            ri += 1
        emit(st, q(".LdbgEnd" + str(fi)))
        emit(st, "\t.quad 0")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        fi += 1
    if ri != len(st.rec_fn):
        raise ValueError("out-of-order debug locations")

def emit_module_tail(st: EmitState, m: Module, rows: list[str], count: int) -> None:
    i: int = 0
    while i < len(m.funcs):
        # T-COV async：resume 函数没有闭包 shim（不可作为函数值调用）。
        if m.funcs[i].is_gen == 0:
            emit_closure_shim(st, m.funcs[i], i)
        i += 1
    # C 回调跳板（call.extern 的回调实参在 emit_func 期间登记）。
    emit_callback_trampolines(st)
    abi_section_relro(st)
    emit(st, "\t.align 8")
    emit(st, ".Ldbgtab:")
    emit(st, q(".Ldbfile"))
    emit(st, q(".Ldbg_entries"))
    emit(st, q(str(2 * len(m.funcs) + count)))
    emit(st, ".Ldbg_entries:")
    if not rows:
        emit_debug_span(st, 0, len(m.funcs))
    else:
        for part in rows:
            emit(st, part)
    # 入口 main / 被导入模块 init 包装器分派（两者都在 asm_mod.py；
    # 入口分支的发射文本与逐字节相同）。
    if m.plan.identity.entry == 1:
        asm_emit_main(st, m)
    else:
        asm_emit_module_init(st, m)

def emit_module(m: Module) -> list[str]:
    st: EmitState = new_state_for_plan(0, m.plan)
    emit_module_head(st, m)
    chunks: list[str] = emit_body_span(st, m, 0, len(m.funcs))
    rows: list[str] = []
    emit_module_tail(st, m, rows, len(st.rec_line))
    if not chunks:
        return st.out
    if len(st.out) > 0:
        chunks.append("\n".join(st.out))
    return chunks


# T-COV：subprocess 模块 rt 入口。pa_subprocess_run 是混合整型/浮点实参的
# 手写编组（stage0 cpp-final:src/backend/call_rt.cpp gen_rt_subprocess_run：argv/flags/cwd/modes
# 走 %rdi/%rsi/%rdx/%rcx，timeout 走 %xmm0）；属性 getter 与 pa_str_wrap_list /
# pa_file_fileno 是普通 ABI（%rdi.. 实参，返回值 %rax/%xmm0）。
NATIVE_RT_PREFIXES += ["pa_subprocess_", "pa_popen_"]
GENERIC_RTS += ["pa_str_wrap_list", "pa_file_fileno"]
# dict 计数器融合入口（stage0 RtFn::DictBump；普通 ABI：dict*/key/def/delta
# 进 %rdi/%rsi/%rdx/%rcx，void 返回；str 键快入口 pa_dict_bump_str 在
# asm_emit.gen_call_rt 的 _str 判定里，与 stage0 inline_strdict 同判据）。
GENERIC_RTS.append("pa_dict_bump")
# 模块编译链（docs/arch/171-r73-selfhost-modules.md）：canonical 单文件发射的
# 对偶 —— 被导入模块的 .s 必须定义 pyadamas$<enc(mod)>$v$0$ 前缀的全局符号、
# ready/init 与 roots，并额外导出类 vtable/own_slots/方法别名（C++ codegen 的
# export_cls 口径）。入口模块仍走 main（进程级初始化），被导入模块走 init
# 包装器（只登记本模块字面量/元数据后尾跳 __pa_init；GC 根表在 __pa_init
# 序言里交给运行时，见 asm_func.emit_func）。


def has_dyn_adapter(m: Module) -> bool:
    i: int = 0
    while i < len(m.funcs):
        if m.funcs[i].irname[0:14] == "__pa$dynbound_":
            return True
        i += 1
    return False


def emit_dyn_arity(st: EmitState, m: Module) -> None:
    # 实例字典与钩子可返回普通堆闭包。用闭包自身的 shim 地址查找形参个数；
    # 不把异步/生成器的 resume 入口当作用户可调用值。
    if not has_dyn_adapter(m):
        return
    count: int = 0
    i: int = 0
    while i < len(m.funcs):
        if m.funcs[i].is_gen == 0:
            count += 1
        i += 1
    emit(st, "\t.align 8")
    emit(st, ".Ldynarity:")
    emit(st, q(str(count)))
    i = 0
    while i < len(m.funcs):
        if m.funcs[i].is_gen == 0:
            emit(st, q(".Lshim" + str(i)))
            emit(st, q(str(len(m.funcs[i].params))))
        i += 1


def register_dyn_arity(st: EmitState, m: Module) -> None:
    if has_dyn_adapter(m):
        emit(st, "\tleaq .Ldynarity(%rip), " + st.abi.arg_int[0])
        emit(st, "\tcall pa_dyn_register_arity")


def asm_emit_main(st: EmitState, m: Module) -> None:
    # 入口模块 main：进程级初始化 + call __pa_main。原 asm.py emit_module 尾段
    # 原样移入（canonical 572 逐字节不变；只把 ENTRY_SYM 换成 mod_sym()）。
    a0: str = st.abi.arg_int[0]
    a1: str = st.abi.arg_int[1]
    a2: str = st.abi.arg_int[2]
    sh: int = st.abi.shadow_space
    off0: str = "" if sh == 0 else str(sh)
    emit(st, "\t.text")
    emit(st, "\t.globl main")
    abi_emit_type_func(st, "main")
    emit(st, "main:")
    abi_func_start(st, "main")
    emit(st, "\tpushq %rbp")
    abi_func_push(st, "%rbp", 16)
    emit(st, "\tmovq %rsp, %rbp")
    abi_cfi(st, "\t.cfi_def_cfa_register %rbp")
    emit(st, "\tsubq $" + str(16 + sh) + ", %rsp")
    if st.abi.win64 == 1:
        emit(st, "\t.seh_stackalloc " + str(16 + sh))
        emit(st, "\t.seh_endprologue")
    emit(st, "\tmovq " + a0 + ", " + off0 + "(%rsp)")
    emit(st, "\tmovq " + a1 + ", " + str(sh + 8) + "(%rsp)")
    if m.has_del_class == 1 and st.abi.win64 == 1:
        emit(st, "\tmovq $1, pa_has_del_classes(%rip)")
    emit(st, "\tleaq " + m.plan.prefix + "$roots(%rip), " + a0)
    # GC 根表只数本模块全局（stage0 local_global_count 跳过 external）。
    local_n: int = 0
    gi2: int = 0
    while gi2 < len(m.globals):
        if extern_global_name(m.globals[gi2]) == 0:
            local_n += 1
        gi2 += 1
    emit(st, "\tmovq $" + str(local_n) + ", " + a1)
    emit(st, "\tmovq %rbp, " + a2)
    emit(st, "\tcall pa_gc_init")
    emit(st, "\tcall pa_rc_stats_init")
    # 索引开关是进程级的：外部模块可能用动态值探针，即使入口本身没有 unknown。
    if st.span_needs_index == 0 and (m.plan.link_closure == 0 or len(m.imports) == 0) and module_has_unknown_vreg(m) == 0 and module_has_big(m) == 0:
        emit(st, "\tcall pa_disable_unknown_index")
    emit(st, "\tleaq .Lstrtab(%rip), " + a0)
    emit(st, "\tmovq $" + str(len(m.strings) + len(m.bigs)) + ", " + a1)
    emit(st, "\tcall pa_register_literals")
    emit(st, "\tcall pa_static_strs_init")
    if m.has_named_classes == 1:
        emit(st, "\tleaq .Lvtnamesreg(%rip), " + a0)
        emit(st, "\tcall pa_dyn_register_meta")
    register_dyn_arity(st, m)
    emit(st, "\tleaq .Ldbgtab(%rip), " + a0)
    emit(st, "\tcall pa_debug_register")
    emit(st, "\tmovslq " + off0 + "(%rsp), " + a0)
    emit(st, "\tmovq " + str(sh + 8) + "(%rsp), " + a1)
    emit(st, "\tcall pa_sys_set_args")
    if sh == 0:
        emit(st, "\taddq $16, %rsp")
    emit(st, "\tcall " + entry_ref(m.plan, 0))
    if sh > 0:
        emit(st, "\taddq $" + str(16 + sh) + ", %rsp")
    emit(st, "\tpopq %rbp")
    abi_cfi(st, "\t.cfi_def_cfa %rsp, 8")
    emit(st, "\tret")
    abi_func_end(st)
    abi_emit_size_func(st, "main")
    emit_eh_tables(st)
    abi_emit_gnu_stack(st)


def asm_emit_module_init(st: EmitState, m: Module) -> None:
    # 被导入模块 init（stage0 codegen.cpp 的非入口分支）：登记本模块字面量/类元
    # 数据/调试表后尾跳 __pa_init。进程级初始化（gc_init/sys_set_args/...）只在
    # 入口 main 做；GC 根表在 __pa_init 序言里交给运行时。
    sym: str = m.plan.prefix + "$init"
    a0: str = st.abi.arg_int[0]
    a1: str = st.abi.arg_int[1]
    sh: int = st.abi.shadow_space
    emit(st, "\t.text")
    emit(st, "\t.globl " + sym)
    abi_emit_type_func(st, sym)
    emit(st, sym + ":")
    abi_func_start(st, sym)
    emit(st, "\tpushq %rbp")
    abi_func_push(st, "%rbp", 16)
    emit(st, "\tmovq %rsp, %rbp")
    abi_cfi(st, "\t.cfi_def_cfa_register %rbp")
    if sh > 0:
        emit(st, "\tsubq $" + str(sh) + ", %rsp")
        abi_func_alloc(st, sh, 0)
    abi_seh_endprolog(st)
    if m.has_del_class == 1 and st.abi.win64 == 1:
        emit(st, "\tmovq $1, pa_has_del_classes(%rip)")
    emit(st, "\tleaq .Lstrtab(%rip), " + a0)
    emit(st, "\tmovq $" + str(len(m.strings) + len(m.bigs)) + ", " + a1)
    emit(st, "\tcall pa_register_literals")
    emit(st, "\tcall pa_static_strs_init")
    if m.has_named_classes == 1:
        emit(st, "\tleaq .Lvtnamesreg(%rip), " + a0)
        emit(st, "\tcall pa_dyn_register_meta")
    register_dyn_arity(st, m)
    emit(st, "\tleaq .Ldbgtab(%rip), " + a0)
    emit(st, "\tcall pa_debug_register")
    if sh > 0:
        emit(st, "\taddq $" + str(sh) + ", %rsp")
    emit(st, "\tpopq %rbp")
    abi_cfi(st, "\t.cfi_def_cfa %rsp, 8")
    emit(st, "\tjmp " + entry_ref(m.plan, 0))
    abi_func_end(st)
    emit_eh_tables(st)
    abi_emit_gnu_stack(st)


def asm_emit_module_ready(st: EmitState, m: Module) -> None:
    # 非入口模块的一次性初始化标志（stage0 codegen.cpp：.bss 里的 $ready）。
    # 放在 roots 之后、类元数据之前（与 stage0 的段顺序一致，便于对拍）。
    if m.plan.identity.entry == 1:
        return
    sym: str = m.plan.prefix + "$ready"
    emit(st, "\t.bss")
    emit(st, "\t.align 8")
    emit(st, "\t.globl " + sym)
    emit(st, sym + ":")
    emit(st, "\t.zero 8")


def asm_emit_gc_add_roots(st: EmitState, m: Module) -> None:
    # 被导入模块的 __pa_init 序言：先把本模块全局根表交给 GC（stage0
    # cpp-final:src/backend/block.cpp：!is_entry && fi == entry 时发 pa_gc_add_roots）。
    local_n: int = 0
    gi: int = 0
    while gi < len(m.globals):
        if extern_global_name(m.globals[gi]) == 0:
            local_n += 1
        gi += 1
    emit(st, "\tleaq " + m.plan.prefix + "$roots(%rip), " + st.abi.arg_int[0])
    emit(st, "\tmovq $" + str(local_n) + ", " + st.abi.arg_int[1])
    emit(st, "\tcall pa_gc_add_roots")


def asm_export_class_syms(m: Module, st: EmitState, i: int, export: bool) -> None:
    # 导出的表符号必须指向表首；方法符号指向代码而非表中保存的地址。
    emit(st, ".Lvt" + str(i) + ":")
    cn: str = m.cls_names[i]
    if export:
        emit_export_label(st, m.plan.prefix + "$vt$" + cn)
    vt: list[int] = m.cls_vtables[i]
    exts: list[str] = []
    if i < len(m.layouts):
        exts = m.layouts[i].vtable_ext
    if not vt:
        emit(st, "\t.quad 0")
    k: int = 0
    while k < len(vt):
        if vt[k] >= 0:
            emit(st, q(entry_ref(m.plan, vt[k])))
        elif k < len(exts) and exts[k] != "":
            emit(st, q(exts[k]))
        else:
            emit(st, "\t.quad 0")
        k += 1
    if export:
        pre: str = m.plan.prefix + "$ms$" + cn + "$"
        k = 0
        while k < len(vt):
            impl: str = ""
            if vt[k] >= 0:
                impl = entry_ref(m.plan, vt[k])
            elif k < len(exts) and exts[k] != "":
                impl = exts[k]
            if impl != "":
                sym: str = pre + str(k)
                emit(st, "\t.globl " + sym)
                abi_emit_hidden(st, sym)
                emit(st, "\t.set " + sym + ", " + impl)
            k += 1

def asm_append_ext_mro(m: Module, mro: list[int], i: int) -> None:
    # 导入基类在运行期 MRO 里用负数编码（-1-j → .Lvtmetaext<i>_j）。
    if i >= len(m.layouts):
        return
    j: int = 0
    while j < len(m.layouts[i].ext_bases):
        mro.append(-1 - j)
        j += 1

def emit_class_ext_meta(m: Module, st: EmitState, i: int) -> None:
    # stage0 IRClassBaseSymbols 的镜像元数据（vtable/own_slots 指向定义模块导出表）。
    if i >= len(m.layouts):
        return
    exts: list[BaseSymbols] = m.layouts[i].ext_bases
    j: int = 0
    while j < len(exts):
        e: BaseSymbols = exts[j]
        emit(st, "\t.align 8")
        emit(st, ".Lvtmetaext" + str(i) + "_" + str(j) + ":")
        emit(st, "\t.quad 0")
        emit(st, "\t.quad -1")
        emit(st, q(e.vtable))
        emit(st, q(e.offsets))
        emit(st, q(".Lcnameext" + str(i) + "_" + str(j)))
        emit(st, "\t.quad 0")
        emit(st, "\t.quad 0")
        emit(st, "\t.quad " + str(fnv1a64_str(e.qual)))
        emit(st, "\t.quad 0")
        emit(st, "\t.quad 0")
        emit(st, ".Lcnameext" + str(i) + "_" + str(j) + ":")
        emit(st, "\t.asciz \"" + asm_escape(e.qual) + "\"")
        j += 1


def emit_export_label(st: EmitState, sym: str) -> None:
    emit(st, "\t.globl " + sym)
    abi_emit_hidden(st, sym)
    emit(st, sym + ":")
