# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_func.py —— selfhost/asm.py 第 1/2 段（原行 1-710，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：asm_func.py → asm.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
    emit1(st, "movq", "%fs:pa_list_inline_pool@tpoff, %rax")
    emit1(st, "testq", "%rax, %rax")
    emit(st, "jz " + slow)
    emit1(st, "movq", "(%rax), %r10")
    emit1(st, "movq", "%r10, %fs:pa_list_inline_pool@tpoff")
    emit1(st, "decl", "%fs:pa_list_inline_pool_count@tpoff")
    emit1(st, "movq", "$0, (%rax)")
    emit1(st, "movq", "$0, 8(%rax)")
    emit1(st, "movl", "$1, 16(%rax)")
    emit1(st, "movl", "$112, 20(%rax)")
    emit1(st, "movb", "$1, 24(%rax)")
    emit1(st, "movb", "$66, 25(%rax)")
    emit2(st, "movq", "$" + str(n), "32(%rax)")
    emit1(st, "movq", "$8, 40(%rax)")
    emit1(st, "leaq", "80(%rax), %r10")
    emit1(st, "movq", "%r10, 48(%rax)")
    emit1(st, "movq", "$0, 56(%rax)")
    emit1(st, "movq", "$0, 64(%rax)")
    emit1(st, "movq", "$0, 72(%rax)")
    ai = 0
    while ai < n:
        emit2(st, "movq", ARG_REGS[2 + ai], str(80 + 8 * ai) + "(%rax)")
        ai += 1
    emit(st, finish + ":")
    if st.unknown_index_on == 1:
        emit2(st, "movq", "%rax", "%rdi")
        emit1(st, "call", "pa_tuple_inline_finish")
    else:
        emit1(st, "leaq", "32(%rax), %rax")
    emit1(st, "jmp", done)
    emit(st, slow + ":")
    emit2(st, "movq", "$" + str(n), ARG_REGS[0])
    emit2(st, "movq", "$0", ARG_REGS[1])
    ai = n
    while ai < 4:
        emit2(st, "movq", "$0", ARG_REGS[2 + ai])
        ai += 1
    emit1(st, "call", "pa_tuple_new_filled")
    emit(st, done + ":")
    emit2(st, "movq", "%rax", d)

def gen_index_unchecked(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call.cpp gen_index_unchecked_load（IDX_FAST=0 的通用路径）：
    # pa_list 布局 +0 len / +16 data，直接 data[idx]（调用方已证 bounds）。
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), ARG_REGS[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[1])
    emit1(st, "movq", "16(%rdi), %rdx")
    d: str = dst_mop(f, st, ins.dst)
    if is_fp_ty(ins.typ) == 1:
        emit1(st, "movsd", "(%rdx,%rsi,8), %xmm0")
        move_fp(st, d, "%xmm0")
        return
    emit1(st, "movq", "(%rdx,%rsi,8), %rax")
    move_to(st, d, "%rax")

def gen_index_get(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call.cpp gen_index_load（opt<1）：pa_list_get(base, idx)。
    # str 下标走 pa_str_char_at(base, idx)（返回单字符 str；负索引/越界语义
    # 由 runtime 处理）。
    base_ty: str = f.vtypes[ins.uses[0]]
    if base_ty == "bytes":
        fail("bytes subscript out of subset: " + ins.text)
    if base_ty == "str":
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), ARG_REGS[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[1])
        emit1(st, "call", "pa_str_char_at")
        d0: str = dst_mop(f, st, ins.dst)
        if d0 != "%rax":
            emit2(st, "movq", "%rax", d0)
        return
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), ARG_REGS[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[1])
    emit1(st, "call", "pa_list_get")
    d: str = dst_mop(f, st, ins.dst)
    if d != "%rax":
        emit2(st, "movq", "%rax", d)
def gen_index_set(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/index.cpp gen_index_store（opt<1）：4 实参 pa_list_set。
    hk: int = idx_store_val_kind(f.vtypes[ins.uses[2]])
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), ARG_REGS[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[1])
    emit2(st, "movq", src_mop(f, st, ins.uses[2]), ARG_REGS[2])
    emit2(st, "movq", "$" + str(hk), ARG_REGS[3])
    emit1(st, "call", "pa_list_set")

# R49 ILV：守卫已证的 unchecked 存储（C++ backend/index.cpp gen_index_store_unchecked
# 的 imm==1 kind0 快路径；ILV 克隆专用）。调用方（opt_ilv 入口守卫）已证
# 0 <= idx < len 且 elem_kind==0、写入值是非堆标量 ⇒ 无需边界/种类检查，也无旧值 RC。
# pa_list 布局：+0 len / +16 data；按值的静态类型选 movq/movsd 裸写。
def gen_index_set_unchecked(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), ARG_REGS[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[1])
    emit1(st, "movq", "16(%rdi), %rdx")
    vop: str = src_mop(f, st, ins.uses[2])
    if is_fp_ty(f.vtypes[ins.uses[2]]) == 1:
        move_fp(st, "%xmm0", vop)
        emit1(st, "movsd", "%xmm0, (%rdx,%rsi,8)")
        return
    # 大整数立即数（> 32 位）需要 movabsq；其余操作数经 %rax 统一落位。
    if vop != "" and vop[0] == "$":
        vi: int = int(vop[1:])
        if vi < -2147483648 or vi > 2147483647:
            emit1(st, "movabsq", "$" + hex64(vi) + ", %rax")
        else:
            emit2(st, "movq", vop, "%rax")
    else:
        move_to(st, "%rax", vop)
    emit1(st, "movq", "%rax, (%rdx,%rsi,8)")

def gen_len(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops.cpp IrOp::Len（静态已知容器）：movq a,%rax; movq (%rax),%rax
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", "(%rax)", "%rax")
    d: str = dst_mop(f, st, ins.dst)
    if d != "%rax":
        emit2(st, "movq", "%rax", d)
# ── R34 classself：类指令发射（backend/ops.cpp + call.cpp + vcall_inline.cpp）──
def gen_obj_new(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    nf: int = m.cls_nfields[ins.ival]
    emit2(st, "movq", "$" + str(8 * (nf + 1)), ARG_REGS[0])
    emit1(st, "xorl", "%esi, %esi")
    emit1(st, "xorl", "%edx, %edx")
    emit1(st, "call", "pa_obj_new")
    emit2(st, "leaq", ".Lvt" + str(ins.ival) + "(%rip)", "%rcx")
    emit2(st, "movq", "%rcx", "(%rax)")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_field_get(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", str(ins.ival) + "(%rax)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_field_set(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rcx")
    emit2(st, "movq", "%rcx", str(ins.ival) + "(%rax)")

def gen_class_addr(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "leaq", ".Lvt" + str(ins.ival) + "(%rip)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_vcall(st: EmitState, f: Func, ins: Inst, keep_int_result: int, direct_fn: int) -> None:
    # backend/vcall_inline.cpp gen_vcall：self 只装一次 arg0，vtable 经 %r11。
    # direct_fn >= 0 = devirt 守卫直调版（入口标签）；keep_int_result == 1 = 结果留 %rax。
    types: list[str] = []
    types.append("unknown")
    k: int = 1
    while k < len(ins.uses):
        u: int = ins.uses[k]
        if u >= 0 and u < len(f.vtypes):
            types.append(f.vtypes[u])
        else:
            types.append("")
        k += 1
    locs: list[list[int]] = classify_args(types)
    k = 1
    while k < len(ins.uses):
        off: int = locs[k][2]
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[k])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        k += 1
    move_to(st, ARG_REGS[0], src_mop(f, st, ins.uses[0]))
    emit2(st, "movq", "(%rdi)", "%r11")
    k = 1
    while k < len(ins.uses):
        fp: int = locs[k][0]
        reg: int = locs[k][1]
        if reg >= 0:
            s3: str = src_mop(f, st, ins.uses[k])
            if fp == 1:
                move_fp(st, "%xmm" + str(reg), s3)
            else:
                emit2(st, "movq", s3, ARG_REGS[reg])
        k += 1
    emit1(st, "xorl", "%r10d, %r10d")
    # R59 m4-parity：P2（type_tags）虚调用点清 ptag 侧信道（stage0
    # call_abi.cpp 的三个虚/裸地址调用发射器同形：只清一对，不传 tag 数组）。
    if asm_type_tags() == 1:
        emit2(st, "movq", "$0", TLS_PTAG_IN)
        emit2(st, "movq", "$0", TLS_PTAG_LEN)
    if ASM_OPT2[0] == 0:
        # R61 M4：stage0 -O2 省掉虚调用前的 xorl %eax（backend/call_abi.cpp 的
        # opt_ < 2 门控；-O0 逐字节不变）。
        emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", entry_ref(direct_fn) if direct_fn >= 0 else "*" + str(ins.ival * 8) + "(%r11)")
    if keep_int_result == 0 and ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            move_fp(st, d, "%xmm0")
        elif d != "%rax":
            emit2(st, "movq", "%rax", d)

def gen_func_code(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # R56 T-COV-2：backend/ops.cpp IrOp::FuncCode —— dst = &funcs[imm]。
    # 堆闭包的 +0 必须是 shim：间接调用统一约定从 %rax 取返回值，而函数本体
    # 用真实 SysV ABI（浮点返回在 %xmm0）；浮点签名取 shim，其余取函数本体
    # （stage0 closure_needs_shim 口径）。
    t: int = ins.tgt
    if t < 0 or t >= len(m.funcs):
        fail("func.code target out of range: f" + str(t))
    # stage0 closure_needs_shim：除生成器/协程外**所有**函数都需要 shim（统一
    # 调用约定 vs 真实 SysV ABI 的浮点/栈实参差异），所以 FuncCode 恒取 shim。
    sym: str = ".Lshim" + str(t)
    if ASM_OPT2[0] == 1 and m.funcs[t].is_gen == 1:
        # stage0 ops.cpp FuncCode：closure_needs_shim 为假（生成器/协程 resume）
        # 时直接取函数入口（-O2 下是 .LfNe 别名）。
        sym = entry_ref(t)
    emit2(st, "leaq", sym + "(%rip)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_import_module(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # R46：stage0 backend/ops.cpp ImportModule：
    #   leaq <prefix>$ready(%rip), %rdi
    #   leaq <prefix>$init(%rip), %rsi
    #   call pa_import_module
    # 模块名池由 canonical 路径在进程内注入（IR dump 不含 imports 表）。
    if ins.ival < 0 or ins.ival >= len(m.imports):
        fail("import.module: imports pool missing (canonical path must pass it)")
    pre: str = module_prefix(m.imports[ins.ival])
    emit2(st, "leaq", pre + "$ready(%rip)", "%rdi")
    emit2(st, "leaq", pre + "$init(%rip)", "%rsi")
    emit1(st, "call", "pa_import_module")

def gen_call_indirect(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # R46：stage0 backend/call_inst.cpp gen_call（统一调用约定）：
    # 保留 callee 到 %r11；第 i 个实参放第 i 个整型实参寄存器（浮点按位模式
    # 先搬 %xmm15 再入整型寄存器）；%r10 = 闭包环境；xorl %eax；call *(%r11)。
    # uses[0] = callee vreg（也是 use-def 使用）；实参从 uses[1] 起。
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%r11")
    i: int = 0
    while i + 1 < len(ins.uses):
        u: int = ins.uses[i + 1]
        uty: str = ""
        if u >= 0 and u < len(f.vtypes):
            uty = f.vtypes[u]
        if i >= 6:
            # 寄存器用完的实参落出参区：out_base(0) + (i-6)*8（stage0
            # call_inst.cpp 的栈实参路径；%r10 当搬运 scratch）。
            emit2(st, "movq", src_mop(f, st, u), "%r10")
            emit2(st, "movq", "%r10", str((i - 6) * 8) + "(%rsp)")
        elif is_fp_ty(uty) == 1:
            emit2(st, "movq", src_mop(f, st, u), "%xmm15")
            emit2(st, "movq", "%xmm15", ARG_REGS[i])
        else:
            emit2(st, "movq", src_mop(f, st, u), ARG_REGS[i])
        i += 1
    # R50 setjmp1：unknown 结果按 unknown 域收 —— 先告诉 shim 把 float 返回值装箱
    # （stage0 backend/call_inst.cpp 的 pa_dyn_boxret；只对间接调用点发射）。
    unk_ret: int = 0
    if ins.dst >= 0 and ins.dst < len(f.vtypes) and f.vtypes[ins.dst] == "unknown":
        unk_ret = 1
        emit2(st, "movq", "$1", "%fs:pa_dyn_boxret@tpoff")
    emit2(st, "movq", "%r11", "%r10")
    if ASM_OPT2[0] == 0:
        # R61 M4：stage0 -O2 省掉闭包间接调用前的 xorl %eax（backend/call_inst.cpp）。
        emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", "*(%r11)")
    if unk_ret == 1:
        emit2(st, "movq", "$0", "%fs:pa_dyn_boxret@tpoff")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = ""
        if ins.dst < len(f.vtypes):
            dty = f.vtypes[ins.dst]
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            emit2(st, "movq", "%rax", "%xmm0")
            move_fp(st, d, "%xmm0")
        else:
            move_to(st, d, "%rax")

def gen_inst(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if ins.op == "const.int" or ins.op == "const.none":
        gen_const(st, f, ins)
    elif ins.op == "import.module":
        # R46：pa_import_module(&ready, &init)（stage0 backend/ops.cpp ImportModule）。
        gen_import_module(st, m, f, ins)
    elif ins.op == "call":
        # R46：函数值间接调用（跨模块导入函数）：统一调用约定（all-int regs，
        # 浮点按位模式搬入整型寄存器；闭包环境 %r10 = callee）。
        gen_call_indirect(st, m, f, ins)
    elif ins.op == "const.float":
        gen_const_float(st, f, ins)
    elif ins.op == "convert":
        gen_convert_f(st, f, ins)
    elif ins.op == "const.str":
        # backend/ops.cpp ConstStr：单字节 ASCII 的 str 字面量直接用运行时驻留
        # 表（pa_char_tab，main 序言 pa_static_strs_init 建好）；bytes 不参与。
        lit: str = m.strings[ins.sidx]
        dst_ty: str = f.vtypes[ins.dst] if ins.dst >= 0 and ins.dst < f.nv else ""
        # stage0 判据是「UTF-8 字节数 == 1 且 <0x80」（impl.cpp char_tab_literal：
        # lit.text.size()==1），不是码点数 —— "あ" 的 pub 是 1 但字节数 3。
        u8: list[int] = u_utf8(lit)
        if len(u8) == 1 and (u8[0] & 0x80) == 0 and dst_ty != "bytes":
            emit2(st, "movq", "pa_char_tab+" + str((u8[0] & 0xFF) * 8) + "(%rip)", "%rax")
        else:
            emit2(st, "leaq", ".Lstr" + str(ins.sidx) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
        # R51 P3：unknown dst 的 const.str 落 STR tag。
        emit_tag_imm(st, f, ins.dst, 4)
    elif ins.op == "const.big":
        gen_const_big(st, m, f, ins)
    elif ins.op == "load.global":
        emit2(st, "movq", global_sym(m, ins.gidx) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
        # R51 P3：unknown 全局装载同时装 tag；无 tag 字的全局落 UNK。
        if vreg_tagged(f, ins.dst) == 1:
            if global_tag_eligible(m, ins.gidx) == 1:
                emit2(st, "movq", global_tag_sym(m, ins.gidx) + "(%rip)", "%rax")
                move_to(st, tag_mem(f, ins.dst), "%rax")
            else:
                emit_tag_imm(st, f, ins.dst, 0)
    elif ins.op == "store.global":
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", global_sym(m, ins.gidx) + "(%rip)")
        # R51 P3：unknown 全局写入同时写平行 tag 字。含 '$' 的 mangled 符号
        # 在 stage0 的 MOperand 文法里是 Raw → 整条指令列 0（无缩进）。
        if m.tags_on == 1 and global_tag_eligible(m, ins.gidx) == 1:
            ts: str = tag_src(f, ins.uses[0])
            if ts[0:1] == "$":
                emit(st, "movq " + ts + ", " + global_tag_sym(m, ins.gidx) + "(%rip)")
            else:
                emit2(st, "movq", ts, "%rax")
                emit(st, "movq %rax, " + global_tag_sym(m, ins.gidx) + "(%rip)")
    elif ins.op == "func.addr":
        emit2(st, "leaq", ".Lclos" + str(ins.tgt) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
    elif ins.op == "func.code":
        gen_func_code(st, m, f, ins)
    elif ins.op == "load.slot":
        gen_load_slot(st, m, f, ins)
    elif ins.op == "setjmp":
        gen_setjmp(st, f, ins)
    elif ins.op == "store.slot":
        gen_store_slot(st, m, f, ins)
    elif ins.op == "mov":
        # R49 P0：stage0 backend IrOp::Mov（Gpr→Gpr / 栈槽之间按位拷贝）。
        move_to(st, dst_mop(f, st, ins.dst), src_mop(f, st, ins.uses[0]))
        # R51 P3：unknown dst 的搬运同时搬 tag（tag 跟值走）。
        if vreg_tagged(f, ins.dst) == 1:
            move_to(st, tag_mem(f, ins.dst), tag_src(f, ins.uses[0]))
    elif ins.op == "slot.addr":
        gen_slot_addr(st, f, ins)
    elif bin_kind(ins.op) >= 0:
        gen_bin(st, f, ins)
    elif un_kind(ins.op) >= 0:
        gen_un(st, f, ins)
    elif cmp_kind(ins.op) >= 0:
        gen_cmp(st, f, ins)
    elif ins.op == "branch":
        gen_branch(st, f, ins)
    elif ins.op == "jump":
        gen_jump(st, f, ins)
    elif ins.op == "return":
        gen_return(st, m, f, ins)
    elif ins.op == "call.direct":
        gen_call_direct(st, m, f, ins)
    elif ins.op == "obj.new":
        gen_obj_new(st, m, f, ins)
    elif ins.op == "field.get":
        gen_field_get(st, f, ins)
    elif ins.op == "field.set":
        gen_field_set(st, f, ins)
    elif ins.op == "class.addr":
        gen_class_addr(st, f, ins)
    elif ins.op == "vcall":
        if o2_try_guarded_vcall(st, m, f, ins) == 0:
            gen_vcall(st, f, ins, 0, -1)
    elif ins.op == "call.rt":
        # R63 M4 append：-O2 的 list.append 内联快路径（stage0 call_inst.cpp 的
        # ListAppend → backend/inline_containers.cpp gen_append_inline）；-O0 保持
        # 通用 pa_list_append 调用路径。
        if opt2_on() == 1 and ins.rt == "pa_list_append" and len(ins.uses) == 3:
            gen_append_o2(st, f, ins)
        else:
            gen_call_rt(st, m, f, ins)
    elif ins.op == "list.new":
        gen_list_new(st, f, ins)
    elif ins.op == "tuple.new":
        gen_tuple_new(st, f, ins)
    elif ins.op == "index.get":
        gen_index_get_dispatch(st, f, ins)
    elif ins.op == "index.get.unchecked":
        gen_index_unchecked(st, f, ins)
    elif ins.op == "index.set":
        gen_index_set_dispatch(st, f, ins)
    elif ins.op == "index.set.unchecked":
        gen_index_set_unchecked(st, f, ins)
    elif ins.op == "len":
        gen_len(st, f, ins)
    elif ins.op == "gen.new":
        gen_gen_new(st, m, f, ins)
    elif ins.op == "gen.set":
        gen_gen_set(st, m, f, ins)
    elif ins.op == "gen.state":
        gen_gen_frame_field(st, m, f, ins, 0)
    elif ins.op == "gen.closing":
        gen_gen_frame_field(st, m, f, ins, 40)
    elif ins.op == "gen.exc":
        gen_gen_frame_field(st, m, f, ins, 64)
    elif ins.op == "gen.take.exc":
        gen_gen_take_exc(st, m, f, ins)
    elif ins.op == "gen.sent":
        gen_gen_sent(st, m, f, ins)
    elif ins.op == "gen.await":
        gen_gen_suspend(st, m, f, ins, 1)
    elif ins.op == "gen.yield":
        gen_gen_suspend(st, m, f, ins, 0)
    elif ins.op == "gen.rethrow":
        gen_gen_rethrow(st, m, f, ins)
    elif ins.op == "gen.done":
        gen_gen_done(st, m, f, ins)
    elif ins.op == "eh.begin":
        # stage0 gen_eh_begin：落保护区起点标签（紧随其后的第一条指令地址）
        # 后进表驱动展开区。
        if st.ehb_seq[0] < len(st.ehb):
            emit(st, st.ehb[st.ehb_seq[0]] + ":")
            st.ehb_seq[0] += 1
        emit1(st, "call", "pa_eh_enter")
    elif ins.op == "eh.end":
        # stage0 gen_eh_end：先退标记再落终点标签（标签之后不在保护区里）。
        emit1(st, "call", "pa_eh_leave")
        if st.ehe_seq[0] < len(st.ehe):
            emit(st, st.ehe[st.ehe_seq[0]] + ":")
            st.ehe_seq[0] += 1
    elif ins.op == "eh.landing.pad":
        # stage0 gen_eh_landing_pad：%rax 是展开包装指针，紧随的 EhLand 用它。
        if st.ehlp_seq[0] < len(st.ehlp):
            emit(st, st.ehlp[st.ehlp_seq[0]] + ":")
            st.ehlp_seq[0] += 1
    else:
        fail("unsupported IR op: " + ins.text)

def can_fuse_store(f: Func, ins: Inst, nx: Inst) -> int:
    if ins.dst < 0:
        return 0
    if ins.op == "store.slot" or ins.op == "store.global":
        return 0
    if nx.op != "store.slot":
        return 0
    if len(nx.uses) < 1 or nx.uses[0] != ins.dst:
        return 0
    # R51 P3：unknown 结果不融合 —— 融合绕过 StoreSlot 的 tag 搬运
    # （stage0 backend/fuse.cpp can_fuse 的同一判据；unknown vreg 一定带
    # tag 字，所以 f.n_tag_words>0 等价于门控开）。
    if f.n_tag_words > 0 and ins.dst < len(f.vtypes) and ty_is_unknown(f.vtypes[ins.dst]) == 1:
        return 0
    s: int = nx.sidx
    if s < 0 or s >= f.n_named:
        return 0
    # -O0 只融合到已提升到寄存器的槽（can_fuse 的 opt_<1 判据）。
    # R61 M4：stage0 -O2 允许直接写变量栈槽（dst_loc = 槽内存），但 GC/异常
    # 展开要按槽地址读值的槽不能融合（backend/fuse.cpp can_fuse）。
    if f.slot_reg[s] == "":
        if o2_store_fuse_extra(f, ins, s) == 0:
            return 0
    if f.use_count[ins.dst] != 1:
        return 0
    if f.cross_block[ins.dst] != 0:
        return 0
    return 1

def invalidate_slot(st: EmitState, f: Func, slot: int) -> None:
    # R60 T-SPEED：只扫本块产生过的别名（alias_set），不再全 vreg 扫。
    r: str = f.slot_reg[slot]
    if r == "":
        return
    j: int = 0
    while j < len(st.alias_set):
        v: int = st.alias_set[j]
        if st.alias_gen[v] == st.gen and st.alias[v] == r:
            st.alias_gen[v] = -1
        j += 1

def slot_alias_ok(st: EmitState, f: Func, ins: Inst) -> int:
    # R60 T-SPEED：块内首用位置/槽 store 点的按需扫描（等价于原 first_use_block +
    # stores_block 逐块表判据；只在「提升槽单次使用别名」分支调用，稀热路径）。
    bl: list[Inst] = st.cur_insts
    us: int = BIG
    kk: int = 0
    while kk < len(bl):
        for u in bl[kk].uses:
            if u == ins.dst and kk < us:
                us = kk
        kk += 1
    kk = st.cur_pos + 1
    while kk < len(bl) and kk < us:
        iu: Inst = bl[kk]
        if iu.op == "store.slot" and iu.sidx == ins.sidx:
            return 0
        kk += 1
    return 1

def emit_block(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> None:
    nv: int = f.nv
    # R60 T-SPEED：块内状态用世代戳惰性失效（gen+1），列表只在 nv 增长时扩容。
    st.gen += 1
    if ASM_OPT2[0] == 1: o2_vec_try(st, m, f, b, bi)  # R69 M4：-O2 向量化最小子集（-O0 零调用）
    st.cur_insts = b.insts
    st.alias_set = []
    while len(st.alias) < nv:
        st.alias.append("")
        st.alias_gen.append(-1)
        st.cv_gen.append(-1)
        st.cv_str.append("")
    EMIT_BLK[0] = bi
    i: int = 0
    while i < len(b.insts):
        ins: Inst = b.insts[i]
        st.dst_loc = ""
        st.cur_pos = i
        # 1) cmp + branch 融合（条件只用于分支）
        if i + 1 < len(b.insts):
            nx: Inst = b.insts[i + 1]
            if cmp_kind(ins.op) >= 0 and nx.op == "branch":
                if len(nx.uses) > 0 and nx.uses[0] == ins.dst and single_use_in_block(f, ins.dst) == 1:
                    if can_fuse_branch_f(f, ins) == 1:
                        gen_cmp_branch(st, f, ins, nx)
                        i += 2
                        continue
        # 2) 生产者 -> store.slot 融合（-O0：目标槽必须在寄存器）
        fused_slot: int = -1
        if i + 1 < len(b.insts):
            nx2: Inst = b.insts[i + 1]
            if can_fuse_store(f, ins, nx2) == 1:
                fused_slot = nx2.sidx
                st.dst_loc = slot_mop(f, fused_slot)
        # 3) 可延迟常量：不生成指令，使用者直接当立即数
        if fused_slot < 0 and (ins.op == "const.int" or ins.op == "const.none") and ins.dst >= 0:
            # R51 P3：unknown dst 的常量不折叠（折叠会跳过 tag 字写入）。
            if (f.n_tag_words > 0 and ins.dst < len(f.vtypes) and
                    ty_is_unknown(f.vtypes[ins.dst]) == 1):
                pass
            elif single_use_in_block(f, ins.dst) == 1:
                v2: int = ins.ival
                if v2 >= -2147483648 and v2 <= 2147483647:
                    st.cv_str[ins.dst] = "$" + str(v2)
                    st.cv_gen[ins.dst] = st.gen
                    i += 1
                    continue
            elif o2_imm_only(f, ins) == 1:
                # R61 M4：整函数常量（多次使用）也一条指令不发，使用者从
                # src_mop 直接拿立即数（stage0 -O2 global_imm_ 口径）。
                i += 1
                continue
        # 4) R61 M4：单次使用生产者结果留在 %rax / %xmm1（stage0 -O2 的
        # 相邻融合；判据见 asm_o2.py 的 fuse_* 与 backend/fuse.cpp）。
        fuse_code: int = o2_fuse_plan(st, m, f, b, i, fused_slot)
        if fuse_code == 0 and o2_ord_fuse(st, f, b, i) == 1:
            i += 2
            continue
        set_loc(st, f, ins.line)
        comment(st, ins.text)
        o_start: int = len(st.out)
        gen_inst(st, m, f, ins)
        if o2_fuse_after(st, m, f, ins, fuse_code) == 1:
            # R63 M4 fpslot：本指令发射出的 call 行前后插浮点提升槽 spill/reload。
            fpslot_patch_calls(st, f, bi, i, o_start)
            i += 2
            continue
        fpslot_patch_calls(st, f, bi, i, o_start)
        if fused_slot >= 0:
            invalidate_slot(st, f, fused_slot)
            i += 2
        else:
            i += 1

def def_line(m: Module, fidx: int) -> int:
    if fidx <= 0 or fidx - 1 >= len(m.deflines):
        fail("no source line for function " + str(fidx))
    return m.deflines[fidx - 1]

def fn_name(m: Module, f: Func) -> str:
    # R59 m4-parity：lang_gaps 下 stage0 lower 给 IRFunction 填 debug_name（入口
    # "<module>"、类方法 = 方法名）；IR dump 不带 debug_name，asm 侧按同一判据
    # 重建（lower.cpp：is_entry → "<module>"；owner 存在 → f.name）。
    if ASM_TYPE_TAGS[0] == 1:
        if f.idx == 0:
            return "<module>"
        i0: int = 0
        while i0 < len(m.cls_names):
            pre: str = m.cls_names[i0] + "_"
            if len(f.irname) > len(pre) and f.irname[0:len(pre)] == pre:
                rest: str = f.irname[len(pre):]
                pos9: int = rest.rfind("_")
                if pos9 > 0:
                    return rest[:pos9]
                return rest
            i0 += 1
    if f.idx == 0:
        return "__pa_main"
    # backend/codegen.cpp debug_display_name：IR 函数名在 '$' 处截断，再去掉
    # 末尾的 "_<数字>" 实例后缀（方法名因此是 <Class>_<method> 形式）。
    nm: str = f.irname
    d: int = find_sub(nm, "$")
    if d >= 0:
        nm = nm[:d]
    pos: int = nm.rfind("_")
    if pos > 0 and pos + 1 < len(nm):
        digs: int = 1
        i: int = pos + 1
        while i < len(nm):
            c: str = nm[i]
            if c < "0" or c > "9":
                digs = 0
            i += 1
        if digs == 1:
            return nm[:pos]
    return nm

def emit_func(st: EmitState, m: Module, f: Func) -> None:
    # R61 M4：-O2 后端形态的前置分析（常量折叠/寄存器分配）；-O0 零调用。
    o2_analyze(m, f)
    # R66 M4：入口剥离计划（stage0 backend/block.cpp PYADAMAS_ENTRY_PEEL）。
    peel: list[object] = o2_peel_plan(st, m, f)
    # R62 M4：-O2 块发射顺序计划（stage0 backend/layout.cpp）；-O0 零成本（直返）。
    # 剥离 bb0 时保持 IR 原序（stage0 同口径：peel.ok 不计算布局计划）。
    if peel[0] == 0:
        o2_layout_plan(m, f)
    EMIT_BLK[0] = -1
    # 零开销异常（Z2-b2）：预扫本函数的 EH 标记、按块/指令发射顺序分配标签
    #（stage0 codegen_eh.cpp prepare_eh_plan），一个函数合成一份 LSDA 计划。
    st.ehb = []
    st.ehe = []
    st.ehlp = []
    st.ehb_seq[0] = 0
    st.ehe_seq[0] = 0
    st.ehlp_seq[0] = 0
    for b in f.blocks:
        for ins in b.insts:
            if ins.op == "eh.begin":
                st.ehb.append(fresh_label(st, "ehB"))
            elif ins.op == "eh.end":
                st.ehe.append(fresh_label(st, "ehE"))
            elif ins.op == "eh.landing.pad":
                st.ehlp.append(fresh_label(st, "ehLP"))
    eh_idx: int = -1
    if len(st.ehb) > 0:
        if len(st.ehe) != len(st.ehb) or len(st.ehlp) != len(st.ehb):
            fail("zero-cost EH: begin/end/landing-pad marker count mismatch")
        eh_idx = len(st.eh_plan_func)
        st.eh_plan_func.append(f_sym(f))
        st.eh_plan_beg.append(st.ehb)
        st.eh_plan_end.append(st.ehe)
        st.eh_plan_lp.append(st.ehlp)
    emit(st, "")
    emit(st, "# ---- " + f.irname + " (" + f.ret + ") ----")
    emit(st, "\t.p2align 5")
    emit(st, ".Lf" + str(f.idx) + ":")
    emit(st, ".LdbgStart" + str(f.idx) + ":")
    if ASM_OPT2[0] == 1:
        # R61 M4：stage0 -O2 的入口别名标签（backend/block.cpp，INLINE_OPT 默认开）。
        emit(st, ".Lf" + str(f.idx) + "e:")
    sym: str = f_sym(f)
    emit(st, "\t.type " + sym + ", @function")
    emit(st, sym + ":")
    emit(st, "\t.cfi_startproc")
    st.cur_loc = 0
    if eh_idx >= 0:
        # personality / LSDA 必须落在 .cfi_startproc 与 .cfi_endproc 之间；
        # 空计划（老 setjmp 路径函数）一个字节不发。
        emit(st, "\t.cfi_personality 0x9b, DW.ref.pa_personality")
        emit(st, "\t.cfi_lsda 0x1b, .LLSDA" + str(eh_idx))
    if fn_ptag_words(m, f) > 0:
        # P3-1b：直调 tag ABI 双入口 gadget（stage0 backend/block.cpp：
        # emit_ptag_entry 在 cfi/EH 之后、帧序言之前）。
        emit_ptag_entry(st, f)
    if peel[0] == 1:
        # 序言之前用原始实参寄存器复刻入口比较；命中直接返回形参值。
        o2_peel_entry(st, peel)
    cfa: int = 8
    if f.is_gen == 1:
        # R57 T-COV async：resume 序言 —— %rdi = pa_gen_new 分配的堆帧，先保住
        # %r15（callee-saved）再接管为帧基址；槽/参数/帧记录都不在 C 栈上。
        emit1(st, "pushq", "%r15")
        emit(st, "\t.cfi_def_cfa_offset 16")
        emit(st, "\t.cfi_offset %r15, -16")
        emit2(st, "movq", "%rdi", "%r15")
        if f.pad > 0:
            emit2(st, "subq", "$" + str(f.pad), "%rsp")
            emit(st, "\t.cfi_def_cfa_offset " + str(16 + f.pad))
    else:
        i = 0
        while i < f.n_saved:
            emit1(st, "pushq", f.saved_regs[i])
            cfa += 8
            emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
            emit(st, "\t.cfi_offset " + f.saved_regs[i] + ", -" + str(cfa))
            i += 1
        if f.pad > 0:
            emit2(st, "subq", "$" + str(f.pad), "%rsp")
            cfa = 8 + 8 * f.n_saved + f.pad
            emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
        # R51 P3：tag 区清零（UNK=0 探针回退），在帧分配之后、槽清零之前
        # （stage0 backend/block.cpp emit_body_prologue 的同一位置）。
        w: int = 0
        while w < f.n_tag_words:
            emit2(st, "movq", "$0", tag_off_str(f, w))
            w += 1
        is_param: list[int] = zero_list(f.n_named)
        for pp in f.params:
            if pp.slot >= 0 and pp.slot < f.n_named:
                is_param[pp.slot] = 1
        s: int = 0
        need_zero: list[int] = o2_need_zero(m, f)
        while s < f.n_named:
            if is_param[s] == 0:
                if len(need_zero) == 0 or need_zero[s] == 1:
                    loc0: str = slot_mop(f, s)
                    # R63 M4 fpslot：提升到 xmm 的浮点槽用 xorpd 清零
                    # （stage0 backend/block.cpp：Reg 且 xmm → kXorpd；movq $0 非法）。
                    if fpslot_is_xmm(loc0) == 1:
                        emit2(st, "xorpd", loc0, loc0)
                    else:
                        emit2(st, "movq", "$0", loc0)
            s += 1
        # R59 m4-parity：P2（type_tags）侧信道清零（stage0 backend/block.cpp：
        # 无带 tag 形参的函数每次进入都清一次 —— 被调若不读，调用点的 stale
        # 值可能被之后的运行时回调误读）。
        if asm_type_tags() == 1 and fn_ptag_words(m, f) == 0:
            emit2(st, "movq", "$0", TLS_PTAG_IN)
            emit2(st, "movq", "$0", TLS_PTAG_LEN)
        # P3-1b：带 tag 形参的函数从 %r11 数组（非 type_tags）或 pa_ptag_in
        # 侧信道（type_tags）装载形参 tag；%r11==0 → 保持 UNK 回退。
        if fn_ptag_words(m, f) > 0:
            emit_ptag_param_load(st, f)
        # 形参落位（backend/block.cpp emit_function）：SysV 整型/浮点各自计数；
        # 栈实参在返回地址上面：rsp + 帧长 + 8 + stack_off（movq 原样搬）。
        ptypes: list[str] = []
        ip: int = 0
        while ip < len(f.params):
            ptypes.append(f.params[ip].ty)
            ip += 1
        plocs: list[list[int]] = classify_args(ptypes)
        i = 0
        while i < len(f.params):
            p: Param = f.params[i]
            fp: int = plocs[i][0]
            reg: int = plocs[i][1]
            off2: int = plocs[i][2]
            # R62 M4：形参入口寄存器直通的槽不落实参（值一直在入口实参寄存器里）。
            if pin_skip_param(f, p) == 1:
                i += 1
                continue
            if off2 >= 0:
                emit2(st, "movq", str(f.bytes + 8 + off2) + "(%rsp)", "%rax")
                move_to(st, slot_mop(f, p.slot), "%rax")
            elif fp == 1:
                emit2(st, "movsd", "%xmm" + str(reg), slot_mop(f, p.slot))
            else:
                move_to(st, slot_mop(f, p.slot), ARG_REGS[reg])
            i += 1
        if f.has_env == 1:
            # R56 T-COV-2：有捕获的嵌套函数入口从 %r10 拿闭包环境（stage0
            # backend/block.cpp：f.env_slot >= 0 → movq %r10, slot；位置在形参落位
            # 之后、帧记录之前）。
            emit2(st, "movq", "%r10", slot_mop(f, f.env_slot))
        if f.rec_words > 0:
            # 压帧记录（PyAdamasFrame）：prev/n/临时区起点/字数/位图/CFA/槽地址×n
            emit2(st, "movq", "%fs:pa_frame_top@tpoff", "%rax")
            emit2(st, "movq", "%rax", rec_off(f, 0))
            emit2(st, "movq", "$" + str(f.rec_entries), rec_off(f, 1))
            if f.scan_words > 0:
                emit2(st, "leaq", str(f.out_bytes + 8 * f.n_named) + "(%rsp)", "%rax")
                emit2(st, "movq", "%rax", rec_off(f, 2))
            else:
                emit2(st, "movq", "$0", rec_off(f, 2))
            emit2(st, "movq", "$" + str(f.scan_words), rec_off(f, 3))
            if len(f.scan_mask) > 0:
                emit2(st, "leaq", ".Lscanmask" + str(f.idx) + "(%rip)", "%rax")
                emit2(st, "movq", "%rax", rec_off(f, 4))
            else:
                emit2(st, "movq", "$0", rec_off(f, 4))
            ri: int = 6
            k2: int = 0
            while k2 < len(f.owned):
                emit2(st, "leaq", slot_mop(f, f.owned[k2]), "%rax")
                if f.owned_unknown[k2] == 1:
                    emit1(st, "orq", "$1, %rax")
                emit2(st, "movq", "%rax", rec_off(f, ri))
                ri += 1
                k2 += 1
            for sc in f.scan:
                emit2(st, "leaq", slot_mop(f, sc), "%rax")
                emit1(st, "orq", "$2, %rax")
                emit2(st, "movq", "%rax", rec_off(f, ri))
                ri += 1
            emit2(st, "leaq", str(f.bytes + 8) + "(%rsp)", "%rax")
            emit2(st, "movq", "%rax", rec_off(f, 5))
            emit2(st, "leaq", rec_off(f, 0), "%rax")
            emit1(st, "movq", "%rax, %fs:pa_frame_top@tpoff")
    cold: str = ""
    ok: str = ""
    if f.self_rec == 1:
        cold = fresh_label(st, "gdc")
        ok = fresh_label(st, "gdo")
        emit2(st, "cmpq", "pa_stack_floor(%rip)", "%rsp")
        emit1(st, "jb", cold)
        emit(st, ok + ":")
    else:
        emit2(st, "cmpq", "pa_stack_floor(%rip)", "%rsp")
        emit1(st, "jae", "1f")
        emit1(st, "call", "pa_recursion_guard")
        emit(st, "\t1:")
    if peel[0] == 1:
        o2_peel_body_entry(st, f, peel)
    # R62 M4：按布局计划的顺序发射块（未重排 = IR 序；对齐链与顺序落入判据
    # 同口径，见 asm_o2_layout.lay_emit_func_blocks）。
    last_bi = lay_emit_func_blocks(st, m, f, peel[0])
    # backend/block.cpp 同口径：最后发射的块为空或无终结指令（lower 漏终止
    # 指令；dict 迭代的 end_unreachable 死块就是这种）→ 兜底尾声。
    last_b: Block = f.blocks[last_bi]
    if len(last_b.insts) == 0 or block_terminated(last_b) == 0:
        emit(st, "\txorl %eax, %eax")
        emit_epilogue(st, f)
    if f.self_rec == 1:
        emit(st, cold + ":")
        emit1(st, "call", "pa_recursion_guard")
        emit1(st, "jmp", ok)
    if peel[0] == 1:
        o2_peel_tail(st, f, peel)
    emit(st, ".LdbgEnd" + str(f.idx) + ":")
    emit(st, "\t.cfi_endproc")
    emit(st, "\t.size " + sym + ", .-" + sym)
    if len(f.scan_mask) > 0:
        # 临时区保守扫描位图：静态只读数据，地址编译期可定。
        emit(st, "\t.pushsection .rodata")
        emit(st, "\t.align 8")
        emit(st, ".Lscanmask" + str(f.idx) + ":")
        for w in f.scan_mask:
            emit(st, "\t.quad 0x" + hexpad16(w))
        emit(st, "\t.popsection")

def asm_escape(s: str) -> str:
    r: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == "\\":
            r += "\\\\"
        elif c == "\"":
            r += "\\\""
        elif c == "\n":
            r += "\\n"
        elif c == "\t":
            r += "\\t"
        else:
            r += c
        i += 1
    return r

def mul64(a: int, b: int) -> int:
    al: list[int] = [a & 0xFFFF, (a >> 16) & 0xFFFF, (a >> 32) & 0xFFFF, (a >> 48) & 0xFFFF]
    bl: list[int] = [b & 0xFFFF, (b >> 16) & 0xFFFF, (b >> 32) & 0xFFFF, (b >> 48) & 0xFFFF]
    r: list[int] = [0, 0, 0, 0]
    i: int = 0
    while i < 4:
        j: int = 0
        while j + i < 4:
            r[i + j] += al[i] * bl[j]
            j += 1
        i += 1
    carry: int = 0
    i = 0
    while i < 4:
        v: int = r[i] + carry
        r[i] = v & 0xFFFF
        carry = v >> 16
        i += 1
    return r[0] | (r[1] << 16) | (r[2] << 32) | (r[3] << 48)

def lshr(h: int, k: int) -> int:
    return (h >> k) & ((1 << (64 - k)) - 1)

def str_hash(s: str) -> int:
    h: int = 1469598103934665603
    data: list[int] = u_utf8(s)
    i: int = 0
    while i < len(data):
        c: int = data[i]
        h = h ^ c
        h = mul64(h, 1099511628211)
        i += 1
    h = h ^ lshr(h, 30)
    h = mul64(h, -4658895280553007687)
    h = h ^ lshr(h, 27)
    h = mul64(h, -7723592293110705685)
    h = h ^ lshr(h, 31)
    if h == 0:
        h = 1
    return h

def u_utf8(s: str) -> list[int]:
    # R62 T-COV B05：按**字节**取串（s.encode()）：正常 UTF-8 串与 bytes 字面量的
    # 非 UTF-8 原始字节都得到精确字节内容；stage0 侧常量池/哈希全是 std::string
    # 字节口径（含 len/asm_escape/str_literal_hash）。
    out: list[int] = []
    bv: bytes = s.encode()
    i: int = 0
    while i < len(bv):
        out.append(bv[i])
        i += 1
    return out

def asm_escape_bytes(s: str) -> str:
    data: list[int] = u_utf8(s)
    out: str = ""
    i: int = 0
    while i < len(data):
        c: int = data[i]
        if c == 34:
            out += chr(92) + chr(34)
        elif c == 92:
            out += chr(92) + chr(92)
        elif c == 10:
            out += chr(92) + "n"
        elif c == 9:
            out += chr(92) + "t"
        elif c == 13:
            out += chr(92) + "r"
        elif c < 32 or c >= 127:
            out += chr(92) + octal3(c)
        else:
            out += chr(c)
        i += 1
    return out

def octal3(c: int) -> str:
    out: str = ""
    x: int = c
    i: int = 0
    while i < 3:
        out = chr(48 + (x & 7)) + out
        x = x >> 3
        i += 1
    return out

def hex64(v: int) -> str:
    digits: str = "0123456789abcdef"
    out: str = ""
    x: int = v
    i: int = 0
    while i < 16:
        d: int = x & 15
        out = digits[d] + out
        x = lshr(x, 4)
        i += 1
    j: int = 0
    while j < 15 and out[j] == "0":
        j += 1
    return "0x" + out[j:]

def hexpad16(v: int) -> str:
    digits: str = "0123456789abcdef"
    x: int = v
    out: str = ""
    i: int = 0
    while i < 16:
        out = digits[x & 15] + out
        x = lshr(x, 4)
        i += 1
    return out

def q(s: str) -> str:
    return "\t.quad " + s

# ── R34 classself：类元数据（vtable / named slots / named fields / 稳定类 id）──
def u_mul64_asm(a: int, b: int) -> int:
    # pa 的 int 是 i64：64 位无符号乘用 16 位分肢做，避免有符号溢出。
    al: list[int] = [a & 0xFFFF, (a >> 16) & 0xFFFF, (a >> 32) & 0xFFFF, (a >> 48) & 0xFFFF]
    bl: list[int] = [b & 0xFFFF, (b >> 16) & 0xFFFF, (b >> 32) & 0xFFFF, (b >> 48) & 0xFFFF]
    r: list[int] = [0, 0, 0, 0]
    i: int = 0
    while i < 4:
        j: int = 0
        while j + i < 4:
            r[i + j] += al[i] * bl[j]
            j += 1
        i += 1
    carry: int = 0
    i = 0
    while i < 4:
        v: int = r[i] + carry
        r[i] = v & 0xFFFF
        carry = v >> 16
        i += 1
    return r[0] | (r[1] << 16) | (r[2] << 32) | (r[3] << 48)

def fnv1a64_str(s: str) -> int:
    # src/ir/module_symbols.cpp 的 fnv1a64：offset basis 1469598103934665603。
    data: list[int] = u_utf8(s)
    h: int = 1469598103934665603
    i: int = 0
    while i < len(data):
        h = u_mul64_asm(h ^ data[i], 1099511628211)
        i += 1
    return h

def ir_method_name(irname: str, cname: str) -> str:
    pre: str = cname + "_"
    if len(irname) <= len(pre) or irname[0:len(pre)] != pre:
        fail("method func not owned by class " + cname + ": " + irname)
    rest: str = irname[len(pre):]
    r: int = rest.rfind("_")
    if r <= 0 or r + 1 >= len(rest):
        fail("bad method func name: " + irname)
    i: int = r + 1
    while i < len(rest):
        c: str = rest[i]
        if c < "0" or c > "9":
            fail("bad method func suffix: " + irname)
        i += 1
    return rest[:r]

def ir_method_name_opt(irname: str, cname: str) -> str:
    # R55 cover2：ir_method_name 的非致命版本——函数名不属于 cname 时返回 ""
    #（继承来的 vtable 槽指向基类实现，不是本类方法）。
    pre: str = cname + "_"
    if len(irname) <= len(pre) or irname[0:len(pre)] != pre:
        return ""
    rest: str = irname[len(pre):]
    r: int = rest.rfind("_")
    if r <= 0 or r + 1 >= len(rest):
        return ""
    i: int = r + 1
    while i < len(rest):
        c: str = rest[i]
        if c < "0" or c > "9":
            return ""
        i += 1
    return rest[:r]

def ir_name_owned_by_ancestor(irname: str, cid: int) -> int:
    # 继承 vtable 槽里的实现必须属于某个祖先类（R68：多继承按 MRO 表检查）。
    if cid < 0 or cid >= len(CLASSES):
        return 0
    ms: list[int] = CLASSES[cid].mro
    if len(ms) > 1:
        k: int = 1
        while k < len(ms):
            if ir_method_name_opt(irname, CLASSES[ms[k]].name) != "":
                return 1
            k += 1
        return 0
    k = CLASSES[cid].base_cid
    while k >= 0:
        if ir_method_name_opt(irname, CLASSES[k].name) != "":
            return 1
        k = CLASSES[k].base_cid
    return 0

def ty_norm_asm(t: str) -> str:
    # 去掉注解文本里的空白（dict[str, str] 与 dict[str,str] 同口径）。
    out: str = ""
    i: int = 0
    while i < len(t):
        c: str = t[i]
        if c != " " and c != "\t":
            out += c
        i += 1
    return out

def field_heap_of(m: Module, t: str) -> int:
    # 字段类型 -> ir_is_heap 位（1 = 已知堆指针）。canonical 子集外的类型
    # 一律 fail-closed（float/bytes/unknown 字段的 dtor 口径未建模）。
    tt: str = ty_norm_asm(ty_strip_optional(t))  # R63 B02：Optional[T] 按 T 定堆位
    if tt == "int" or tt == "bool" or tt == "float":
        # R39：float 字段在 -O0 里就是 8 字节原始字（field.get/set 都 movq，
        # double 位模式直接搬），dtor/gcrel 口径与 int 相同（非堆）。
        return 0
    if tt == "str":
        return 1
    if tt == "big":
        # R39 G10：big 字段是 8 字节 RC 堆指针（dtor/gcrel 口径与 str 同）。
        return 1
    if tt[0:5] == "list[" or tt[0:5] == "dict[" or tt[0:5] == "type[":
        return 1
    # R61 B01：unknown 域字段（object/Any 注解，或 None join 的隐式字段）：
    # stage0 field_heap=2 —— 析构/GC 释放都走注册表 pa_rc_dec_unknown。
    if tt == "unknown":
        return 2
    i: int = 0
    while i < len(m.cls_names):
        if m.cls_names[i] == tt:
            return 1
        i += 1
    fail("class field type not modeled: " + t)
    return 0

# ── R57 T-COV async：gen.* 指令发射（stage0 backend/ops.cpp Gen* 分支）────────
def gen_gen_new(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # backend/ops.cpp IrOp::GenNew：n_slots / resume / gcrel / frame_kind 四实参。
    gi: int = ins.ival
    if gi < 0 or gi >= len(m.gen_n_slots):
        fail("gen.new: generator metadata missing (canonical lower side channel required)")
    emit2(st, "movq", "$" + str(m.gen_n_slots[gi]), ARG_REGS[0])
    emit2(st, "leaq", entry_ref(m.gen_resume[gi]) + "(%rip)", ARG_REGS[1])
    emit2(st, "leaq", ".Lgengcrel" + str(gi) + "(%rip)", ARG_REGS[2])
    emit2(st, "movq", "$" + str(m.gen_fk[gi]), ARG_REGS[3])
    emit1(st, "call", "pa_gen_new")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_set(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # backend/ops.cpp IrOp::GenSetSlot：基址 %rax + 值暂存 %rcx -> 8*(10+slot)。
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rcx")
    emit2(st, "movq", "%rcx", str(8 * (10 + ins.sidx)) + "(%rax)")

def gen_gen_frame_field(st: EmitState, m: Module, f: Func, ins: Inst, off: int) -> None:
    emit2(st, "movq", str(off) + "(%r15)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_take_exc(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    emit2(st, "movq", "64(%r15)", "%rax")
    emit2(st, "movq", "$0", "64(%r15)")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_sent(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    emit2(st, "movq", "16(%r15)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_suspend(st: EmitState, m: Module, f: Func, ins: Inst, is_await: int) -> None:
    # backend/ops.cpp GenYield/GenAwait：值 -> 24(%r15)，state -> 0(%r15)，
    # 返回 0 前走尾声；await 额外置 status=3（运行时区分 yield/await）。
    if len(ins.uses) > 0 and ins.uses[0] >= 0:
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    else:
        emit2(st, "xorl", "%eax", "%eax")
    emit2(st, "movq", "%rax", "24(%r15)")
    emit2(st, "movq", "$" + str(ins.ival), "0(%r15)")
    if is_await == 1:
        emit2(st, "movq", "$3", "8(%r15)")
    emit2(st, "xorl", "%eax", "%eax")
    emit_epilogue(st, f)

def gen_gen_rethrow(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    emit2(st, "movq", "%r15", ARG_REGS[0])
    emit1(st, "call", "pa_coro_rethrow")
    emit(st, "\tud2")

def gen_gen_done(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if len(ins.uses) > 0 and ins.uses[0] >= 0:
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", "24(%r15)")
    emit2(st, "movq", "$1", "8(%r15)")
    emit2(st, "xorl", "%eax", "%eax")
    emit_epilogue(st, f)

def apply_gen_meta(m: Module) -> None:
    # gen_flags：每函数 1 = resume（gen 帧 ABI）。
    i: int = 0
    while i < len(m.gen_flags):
        if i < len(m.funcs) and m.gen_flags[i] == 1:
            m.funcs[i].is_gen = 1
        elif i < len(m.funcs) and m.gen_flags[i] == 2:
            m.funcs[i].is_gen_wrapper = 1
        i += 1
    # gen_meta："<n_slots>|<resume_fidx>|<frame_kind>|<slot>:<kind>,..."。
    i = 0
    while i < len(m.gen_meta):
        parts: list[str] = m.gen_meta[i].split("|")
        if len(parts) != 4:
            fail("bad gen meta row: " + m.gen_meta[i])
        m.gen_n_slots.append(int(parts[0]))
        m.gen_resume.append(int(parts[1]))
        m.gen_fk.append(int(parts[2]))
        ks: list[int] = []
        if parts[3] != "":
            pairs: list[str] = parts[3].split(",")
            k: int = 0
            while k < len(pairs):
                pb: list[str] = pairs[k].split(":")
                ks.append(int(pb[0]))
                ks.append(int(pb[1]))
                k += 1
        m.gen_kinds.append(ks)
        i += 1

# ── R59 B07：asyncio 模块成员表 / Task·Future 方法集的 asm 侧（段尾，避开
# canonical splice 的 asm.py 裁尾）──────────────────────────────────────
# stage0 ir/rtfn.def 的分组：i1/i2/none 走普通 ABI（GENERIC_RTS）。pa_queue_new 在
# stage0 声明成 i1（IR 的第二实参 result_kind 按 gen_rt_args_n 截断丢弃）；f1 的
# pa_timeout_new 与 i1f1 的 pa_asyncio_wait_for 走浮点编组，单独发射。
GENERIC_RTS += [
    "pa_asyncio_future_new", "pa_event_new", "pa_lock_new", "pa_sem_new",
    "pa_taskgroup_new", "pa_asyncio_gather", "pa_asyncio_create_task",
    "pa_asyncio_wait_fd", "pa_asyncio_task_done", "pa_asyncio_task_cancel",
    "pa_asyncio_task_cancelled", "pa_future_done", "pa_future_cancel",
    "pa_future_cancelled", "pa_queue_new",
]
# R60 covasync3：asyncio 原语实例方法（Event/Lock/Semaphore/Queue）的 rt 入口
# （stage0 ir/rtfn.def：i1/i2/none 全走普通 ABI；float 编组只用于 timeout 类）。
GENERIC_RTS += [
    "pa_event_set", "pa_event_is_set", "pa_event_wait",
    "pa_lock_acquire", "pa_lock_release", "pa_lock_locked",
    "pa_sem_acquire", "pa_sem_release", "pa_sem_locked",
    "pa_queue_put", "pa_queue_get", "pa_queue_qsize", "pa_queue_empty",
    "pa_queue_full", "pa_queue_join", "pa_queue_task_done",
    "pa_queue_put_nowait", "pa_queue_get_nowait", "pa_gen_next", "pa_gen_send",
