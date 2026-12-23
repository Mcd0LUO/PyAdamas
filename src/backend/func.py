# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_func.py —— selfhost/asm.py 第 1/2 段（原行 1-710，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：asm_func.py → asm_data.py → asm.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def gen_tuple_new(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/call.cpp gen_make_list（IrOp::MakeTuple，-O0 口径）三条路径：
    #   imm==0 且元素数 1..4 且全整型字 → 内联池快路径（gen_tuple_inline）；
    #   imm==1 且元素数 1..4 且全整型字 → pa_list_new_filled；
    #   其余 → pa_list_new + 逐元素 pa_list_append。
    n: int = len(ins.uses)
    d: str = dst_mop(f, st, ins.dst)
    kind: int = tuple_owner_kind(f.types, ins.typ)
    # cov-set：空 tuple 的 owner kind 是 3（stage0 list_kind(tuple[]) 口径；
    # 非空时才按混合域 2 兜底）。
    if kind == 3 and n != 0:
        kind = 2
    all_word: bool = True
    i: int = 0
    while i < n:
        vt: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
        if is_fp_ty(vt) == 1 or vt == "":
            all_word = False
        i += 1
    if kind == 0 and n >= 1 and n <= 4 and all_word:
        gen_tuple_new_inline(st, f, ins, d, n)
        return
    if kind == 1 and n >= 1 and n <= 4 and all_word:
        abi_emit_int_arg(st, 0, "$" + str(n))
        abi_emit_int_arg(st, 1, "$1")
        ai: int = 0
        while ai < 4:
            abi_emit_int_arg(st, 2 + ai, src_mop(f, st, ins.uses[ai]) if ai < n else "$0")
            ai += 1
        emit1(st, "call", "pa_list_new_filled")
        emit2(st, "movq", "%rax", d)
        return
    emit2(st, "movq", "$" + str(n), st.abi.arg_int[0])
    emit2(st, "movq", "$" + str(kind), st.abi.arg_int[1])
    emit1(st, "call", "pa_list_new")
    emit2(st, "movq", "%rax", d)
    i = 0
    while i < n:
        hk: int = kind
        if kind != 0 and kind != 1:
            hk = 2
            vt2: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
            if vt2 == "float":
                hk = 4
            elif vt2 != "":
                et2: int = ty_class(f.types, vt2)
                if et2 == 1:
                    hk = 1
                elif et2 == 0:
                    hk = 0
        emit2(st, "movq", d, st.abi.arg_int[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[i]), st.abi.arg_int[1])
        emit2(st, "movq", "$" + str(hk), st.abi.arg_int[2])
        emit1(st, "call", "pa_list_append")
        i += 1

def gen_tuple_new_inline(st: EmitState, f: Func, ins: Inst, d: str, n: int) -> None:
    if st.abi.win64 == 1:
        abi_emit_tuple_inline_win64(st, f, ins, d, n)
        return
    # cpp-final:src/backend/inline_containers.cpp gen_tuple_inline：ITUPLE 默认开时 imm==0 的
    # 内联池快路径。标签分配顺序必须与 stage0 一致（slow/full/finish/done）。
    slow: str = ".Ltupslow_" + asm_number(st, st.lc[0], 0)
    st.lc[0] += 1
    full: str = ".Ltupfull_" + asm_number(st, st.lc[0], 0)
    st.lc[0] += 1
    finish: str = ".Ltupfinish_" + asm_number(st, st.lc[0], 0)
    st.lc[0] += 1
    done: str = ".Ltupdone_" + asm_number(st, st.lc[0], 0)
    st.lc[0] += 1
    ai: int = 0
    while ai < n:
        emit2(st, "movq", src_mop(f, st, ins.uses[ai]), ARG_REGS[2 + ai])
        ai += 1
    emit1(st, "cmpl", "$0, gc_need_check(%rip)")
    emit1(st, "jne", slow)
    emit1(st, "cmpl", "$0, pa_diag_rc_on(%rip)")
    emit1(st, "jne", slow)
    emit1(st, "movq", "%fs:pa_tuple_itup_pool@tpoff, %rax")
    emit1(st, "testq", "%rax, %rax")
    emit(st, "jz " + full)  # stage0 这两条 jz 不带缩进（逐字节契约）
    emit1(st, "movq", "(%rax), %r10")
    emit1(st, "movq", "%r10, %fs:pa_tuple_itup_pool@tpoff")
    emit1(st, "decl", "%fs:pa_tuple_itup_pool_count@tpoff")
    emit1(st, "movl", "$1, 16(%rax)")
    emit2(st, "movq", "$" + str(n), "32(%rax)")
    ai = 0
    while ai < n:
        emit2(st, "movq", ARG_REGS[2 + ai], str(80 + 8 * ai) + "(%rax)")
        ai += 1
    emit1(st, "jmp", finish)
    emit(st, full + ":")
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
    # cpp-final:src/backend/call.cpp gen_index_unchecked_load（IDX_FAST=0 的通用路径）：
    # pa_list 布局 +0 len / +16 data，直接 data[idx]（调用方已证 bounds）。
    d: str = dst_mop(f, st, ins.dst)
    if f.plan.opt2 == 1 and vreg_tagged(f, ins.dst) == 0 and ins.typ == "int":
        direct: str = direct_index_addr(st, f, ins)
        if direct != "":
            move_to(st, d, direct)
            return
    addr: str = unchecked_address(st, f, ins)
    if is_fp_ty(ins.typ) == 1:
        emit1(st, "movsd", addr + ", %xmm0")
        move_fp(st, d, "%xmm0")
        return
    emit2(st, "movq", addr, "%rax")
    move_to(st, d, "%rax")
    if f.plan.opt2 == 1 and vreg_tagged(f, ins.dst) == 1:
        # 裸 data 只有元素地址，没有种类和位图头；按值探测。
        base: int = ins.uses[0]
        raw: int = f.raw_base[base] if base >= 0 and base < len(f.raw_base) else 0
        o2i_index_load_tag(st, f, ins, 0 if raw == 1 else 1)

def gen_index_get(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/call.cpp gen_index_load（opt<1）：pa_list_get(base, idx)。
    # str 下标走 pa_str_char_at(base, idx)（返回单字符 str；负索引/越界语义
    # 由 runtime 处理）。
    base_ty: str = f.vtypes[ins.uses[0]]
    if base_ty == "bytes":
        fail("bytes subscript out of subset: " + ins.text)
    if base_ty == "str":
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), st.abi.arg_int[1])
        emit1(st, "call", "pa_str_char_at")
        d0: str = dst_mop(f, st, ins.dst)
        if d0 != "%rax":
            emit2(st, "movq", "%rax", d0)
        return
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), st.abi.arg_int[1])
    emit1(st, "call", "pa_list_get")
    d: str = dst_mop(f, st, ins.dst)
    if d != "%rax":
        emit2(st, "movq", "%rax", d)
def gen_index_set(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/index.cpp gen_index_store（opt<1）：4 实参 pa_list_set。
    hk: int = idx_store_val_kind(f.types, f.vtypes[ins.uses[2]])
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), st.abi.arg_int[1])
    emit2(st, "movq", src_mop(f, st, ins.uses[2]), st.abi.arg_int[2])
    emit2(st, "movq", "$" + str(hk), st.abi.arg_int[3])
    emit1(st, "call", "pa_list_set")

# ILV：守卫已证的 unchecked 存储（C++ cpp-final:src/backend/index.cpp gen_index_store_unchecked
# 的 imm==1 kind0 快路径；ILV 克隆专用）。调用方（opt_ilv 入口守卫）已证
# 0 <= idx < len 且 elem_kind==0、写入值是非堆标量 ⇒ 无需边界/种类检查，也无旧值 RC。
# pa_list 布局：+0 len / +16 data；按值的静态类型选 movq/movsd 裸写。
def gen_index_set_unchecked(st: EmitState, f: Func, ins: Inst) -> None:
    addr: str = ""
    if f.plan.opt2 == 1 and f.vtypes[ins.uses[2]] == "int":
        addr = direct_index_addr(st, f, ins)
    if addr == "":
        addr = unchecked_address(st, f, ins)
    vop: str = src_mop(f, st, ins.uses[2])
    if is_fp_ty(f.vtypes[ins.uses[2]]) == 1:
        move_fp(st, "%xmm0", vop)
        emit1(st, "movsd", "%xmm0, " + addr)
        return
    # 大整数立即数（> 32 位）需要 movabsq；其余操作数经 %rax 统一落位。
    if vop != "" and vop[0] == "$":
        vi: int = int(vop[1:])
        if vi < -2147483648 or vi > 2147483647:
            emit1(st, "movabsq", "$" + hex64(vi) + ", %rax")
        elif f.plan.opt2 == 1 and f.vtypes[ins.uses[2]] == "int":
            emit2(st, "movq", vop, addr)
            return
        else:
            emit2(st, "movq", vop, "%rax")
    else:
        move_to(st, "%rax", vop)
    emit1(st, "movq", "%rax, " + addr)

def gen_len(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/ops.cpp IrOp::Len（静态已知容器）：movq a,%rax; movq (%rax),%rax
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", "(%rax)", "%rax")
    d: str = dst_mop(f, st, ins.dst)
    if d != "%rax":
        emit2(st, "movq", "%rax", d)
# ── classself：类指令发射（cpp-final:src/backend/ops.cpp + call.cpp + vcall_inline.cpp）──
def gen_obj_new(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    nf: int = m.cls_nfields[ins.ival]
    if m.cls_dict_off[ins.ival] != 0:
        nf += 1
    emit2(st, "movq", "$" + str(8 * (nf + 1)), st.abi.arg_int[0])
    emit1(st, "xorl", st.abi.arg_int32[1] + ", " + st.abi.arg_int32[1])
    emit1(st, "xorl", st.abi.arg_int32[2] + ", " + st.abi.arg_int32[2])
    emit1(st, "call", "pa_obj_new")
    emit2(st, "leaq", ".Lvt" + str(ins.ival) + "(%rip)", "%rcx")
    emit2(st, "movq", "%rcx", "(%rax)")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_field_get(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    if ins.op == "field.get1s":
        emit2(st, "movsbq", str(ins.ival) + "(%rax)", "%rax")
    elif ins.op == "field.get2s":
        emit2(st, "movswq", str(ins.ival) + "(%rax)", "%rax")
    elif ins.op == "field.get1":
        emit2(st, "movzbl", str(ins.ival) + "(%rax)", "%eax")
    elif ins.op == "field.get1s":
        emit2(st, "movsbl", str(ins.ival) + "(%rax)", "%eax")
    elif ins.op == "field.get2":
        emit2(st, "movzwl", str(ins.ival) + "(%rax)", "%eax")
    elif ins.op == "field.get2s":
        emit2(st, "movswl", str(ins.ival) + "(%rax)", "%eax")
    elif ins.op == "field.get4":
        emit2(st, "movslq", str(ins.ival) + "(%rax)", "%rax")
    elif ins.op == "field.get4u":
        emit2(st, "movl", str(ins.ival) + "(%rax)", "%eax")
    elif ins.op == "field.get4f":
        # C float 字段：4 字节装载后提升成 PyAdamas 的 double。
        emit2(st, "movss", str(ins.ival) + "(%rax)", "%xmm0")
        emit1(st, "cvtss2sd", "%xmm0, %xmm0")
        move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        return
    else:
        # 定宽字段按 dst 类型扩展（char/short/... 的符号或零扩展）。
        if ins.typ == "i8":
            emit2(st, "movsbq", str(ins.ival) + "(%rax)", "%rax")
        elif ins.typ == "u8":
            emit2(st, "movzbl", str(ins.ival) + "(%rax)", "%eax")
        elif ins.typ == "i16":
            emit2(st, "movswq", str(ins.ival) + "(%rax)", "%rax")
        elif ins.typ == "u16":
            emit2(st, "movzwl", str(ins.ival) + "(%rax)", "%eax")
        elif ins.typ == "i32":
            emit2(st, "movslq", str(ins.ival) + "(%rax)", "%rax")
        elif ins.typ == "u32":
            emit2(st, "movl", str(ins.ival) + "(%rax)", "%eax")
        else:
            emit2(st, "movq", str(ins.ival) + "(%rax)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_field_set(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    if ins.op == "field.set4f":
        # C float 字段：double 先降成单精度再按 4 字节写回。
        move_fp(st, "%xmm0", src_mop(f, st, ins.uses[1]))
        emit1(st, "cvtsd2ss", "%xmm0, %xmm0")
        emit2(st, "movss", "%xmm0", str(ins.ival) + "(%rax)")
        return
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rcx")
    if ins.op == "field.set1":
        emit2(st, "movb", "%cl", str(ins.ival) + "(%rax)")
    elif ins.op == "field.set2":
        emit2(st, "movw", "%cx", str(ins.ival) + "(%rax)")
    elif ins.op == "field.set4":
        emit2(st, "movl", "%ecx", str(ins.ival) + "(%rax)")
    elif ins.op == "field.set4f":
        # double -> C float：收窄后写 4 字节。
        move_fp(st, "%xmm0", src_mop(f, st, ins.uses[1]))
        emit1(st, "cvtsd2ss", "%xmm0, %xmm0")
        emit2(st, "movss", "%xmm0", str(ins.ival) + "(%rax)")
    else:
        emit2(st, "movq", "%rcx", str(ins.ival) + "(%rax)")

def gen_field_addr(st: EmitState, f: Func, ins: Inst) -> None:
    # 内联嵌套 struct / 定长数组字段：返回字段地址视图（payload 指针）。
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "leaq", str(ins.ival) + "(%rax)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_struct_new(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # struct.new N -> pa_struct_new(N)；payload 指针 = 值表示。
    emit2(st, "movq", "$" + str(ins.ival), st.abi.arg_int[0])
    emit1(st, "call", "pa_struct_new")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_struct_copy(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # struct.copy %a, N -> pa_struct_copy(%a, N)。
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "movq", "$" + str(ins.ival), st.abi.arg_int[1])
    emit1(st, "call", "pa_struct_copy")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_class_addr(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "leaq", ".Lvt" + str(ins.ival) + "(%rip)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_class_extaddr(st: EmitState, f: Func, ins: Inst) -> None:
    # 导入类 vtable 的地址（模块间导出符号；类对象构造用）。
    emit2(st, "leaq", ins.rt + "(%rip)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_vcall(st: EmitState, f: Func, ins: Inst, keep_int_result: int, direct_fn: int) -> None:
    # cpp-final:src/backend/vcall_inline.cpp gen_vcall：self 只装一次 arg0，vtable 经 %r11。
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
    locs: list[list[int]] = classify_args_abi(st.abi, types)
    k = 1
    while k < len(ins.uses):
        off: int = locs[k][2]
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[k])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        k += 1
    move_to(st, st.abi.arg_int[0], src_mop(f, st, ins.uses[0]))
    emit2(st, "movq", "(" + st.abi.arg_int[0] + ")", "%r11")
    k = 1
    while k < len(ins.uses):
        fp: int = locs[k][0]
        reg: int = locs[k][1]
        if reg >= 0:
            s3: str = src_mop(f, st, ins.uses[k])
            if fp == 1:
                move_fp(st, "%xmm" + str(reg), s3)
            else:
                emit2(st, "movq", s3, st.abi.arg_int[reg])
        k += 1
    emit1(st, "xorl", "%r10d, %r10d")
    # m4-parity：P2（type_tags）虚调用点清 ptag 侧信道（stage0
    # call_abi.cpp 的三个虚/裸地址调用发射器同形：只清一对，不传 tag 数组）。
    if f.types.tagged == 1:
        abi_ptag_clear_r10(st)
    if f.plan.opt2 == 0:
        # M4：stage0 -O2 省掉虚调用前的 xorl %eax（cpp-final:src/backend/call_abi.cpp 的
        # opt_ < 2 门控；-O0 逐字节不变）。
        emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", entry_ref(f.plan, direct_fn) if direct_fn >= 0 else "*" + str(ins.ival * 8) + "(%r11)")
    if keep_int_result == 0 and ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            move_fp(st, d, "%xmm0")
        elif d != "%rax":
            emit2(st, "movq", "%rax", d)

def super_slot_name(m: Module, cid: int, slot: int) -> str:
    # 槽 -> 方法名（pa_super_lookup 的 name 实参）。槽号在本模块按方法名全局
    # 分配，但**调用 super().m() 的类不必自己声明 m**（如 E.tag 里的
    # super().who()）——所以扫全模块各类的自有槽表，而不是只看 owner 类。
    # 导入基类保留的槽（未在本地类方法表出现）由模块槽名表提供。
    if cid >= 0 and cid < len(m.layouts):
        sn: list[str] = m.layouts[cid].slot_names
        if slot >= 0 and slot < len(sn):
            nm0: str = sn[slot]
            if len(nm0) > 0 and nm0[0] != chr(1):
                return nm0
    i: int = 0
    while i < len(m.ns_names):
        names: list[str] = m.ns_names[i]
        slots: list[int] = m.ns_slots[i]
        for k, item in enumerate(slots):
            if item == slot:
                return names[k]
        i += 1
    fail("super.vcall: no class owns slot " + str(slot) + " (class c" + str(cid) + ")")
    return ""

def module_str_index(m: Module, s: str) -> int:
    # .LstrK 池下标（lower 的 const.str 已把限定名/方法名驻留）。
    i: int = 0
    while i < len(m.strings):
        if m.strings[i] == s:
            return i
        i += 1
    fail("super.vcall: string not in pool: " + s)
    return -1

def gen_super_vcall(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # stage0 cpp-final:src/backend/call_abi.cpp gen_super_vcall：先 pa_super_lookup(self,
    # owner_qualname, slot, name) 取实现地址，再按普通调用 ABI 间接调用。
    # uses[0] = 查找用 self（也是实参 0）；uses[1:] = 实参表（首项同为 self）。
    cid: int = ins.ival
    slot: int = ins.sidx
    if cid < 0 or cid >= len(m.cls_quals):
        fail("super.vcall: class index out of range: " + str(cid))
    if len(ins.uses) < 2:
        fail("super.vcall: missing receiver")
    qual: str = m.cls_quals[cid]
    name: str = super_slot_name(m, cid, slot)
    qi: int = module_str_index(m, qual)
    ni: int = module_str_index(m, name)
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "leaq", ".Lstr" + str(qi) + "(%rip)", st.abi.arg_int[1])
    emit2(st, "movq", "$" + str(slot), st.abi.arg_int[2])
    emit2(st, "leaq", ".Lstr" + str(ni) + "(%rip)", st.abi.arg_int[3])
    # 查找调用会顺手清 caller-saved 的 xmm8-15：-O2 提升到这些寄存器的浮点
    # 实参在实参装填前必须先进栈副本（stage0 gen_super_vcall 的
    # spill_fp_slots()/reload_fp_slots() 位置；-O0 无提升槽，零发射）。
    k: int = 0
    while k < len(f.fp_slots):
        emit2(st, "movsd", f.slot_reg[f.fp_slots[k]], fpslot_smem(f, f.fp_slots[k]))
        k += 1
    emit1(st, "call", "pa_super_lookup")
    emit2(st, "movq", "%rax", "%r11")
    k = 0
    while k < len(f.fp_slots):
        emit2(st, "movsd", fpslot_smem(f, f.fp_slots[k]), f.slot_reg[f.fp_slots[k]])
        k += 1
    # 调用实参表 = uses[1:]（首项 self）；types[0] 给查找用 self 占位，
    # uses[k]（k >= 2）对应 locs[k - 1]（stage0 in.args 的前缀口径）。
    types: list[str] = []
    types.append("unknown")
    k = 2
    while k < len(ins.uses):
        u: int = ins.uses[k]
        if u >= 0 and u < len(f.vtypes):
            types.append(f.vtypes[u])
        else:
            types.append("")
        k += 1
    locs: list[list[int]] = classify_args_abi(st.abi, types)
    k = 2
    while k < len(ins.uses):
        off: int = locs[k - 1][2]
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[k])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        k += 1
    move_to(st, st.abi.arg_int[0], src_mop(f, st, ins.uses[1]))
    k = 2
    while k < len(ins.uses):
        fp: int = locs[k - 1][0]
        reg: int = locs[k - 1][1]
        if reg >= 0:
            s3: str = src_mop(f, st, ins.uses[k])
            if fp == 1:
                move_fp(st, "%xmm" + str(reg), s3)
            else:
                emit2(st, "movq", s3, st.abi.arg_int[reg])
        k += 1
    emit1(st, "xorl", "%r10d, %r10d")
    if m.types.tagged == 1:
        abi_ptag_clear_r10(st)
    if m.plan.opt2 == 0:
        # stage0 -O2 省掉间接调用前的 xorl %eax（opt_ < 2 门控，与 vcall 同）。
        emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", "*%r11")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            move_fp(st, d, "%xmm0")
        elif d != "%rax":
            emit2(st, "movq", "%rax", d)

def gen_func_code(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # T-COV-2：cpp-final:src/backend/ops.cpp IrOp::FuncCode —— dst = &funcs[imm]。
    # 堆闭包的 +0 必须是 shim：间接调用统一约定从 %rax 取返回值，而函数本体
    # 用真实 SysV ABI（浮点返回在 %xmm0）；浮点签名取 shim，其余取函数本体
    # （stage0 closure_needs_shim 口径）。
    t: int = ins.tgt
    if t < 0 or t >= len(m.funcs):
        fail("func.code target out of range: f" + str(t))
    # stage0 closure_needs_shim：除生成器/协程外**所有**函数都需要 shim（统一
    # 调用约定 vs 真实 SysV ABI 的浮点/栈实参差异），所以 FuncCode 恒取 shim。
    sym: str = ".Lshim" + str(t)
    if m.plan.opt2 == 1 and m.funcs[t].is_gen == 1:
        # stage0 ops.cpp FuncCode：closure_needs_shim 为假（生成器/协程 resume）
        # 时直接取函数入口（-O2 下是 .LfNe 别名）。
        sym = entry_ref(m.plan, t)
    emit2(st, "leaq", sym + "(%rip)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_import_module(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # stage0 cpp-final:src/backend/ops.cpp ImportModule：
    #   leaq <prefix>$ready(%rip), %rdi
    #   leaq <prefix>$init(%rip), %rsi
    #   call pa_import_module
    # 模块名池由 canonical 路径在进程内注入（IR dump 不含 imports 表）。
    if ins.ival < 0 or ins.ival >= len(m.imports):
        fail("import.module: imports pool missing (canonical path must pass it)")
    pre: str = module_prefix(m.imports[ins.ival])
    emit2(st, "leaq", pre + "$ready(%rip)", st.abi.arg_int[0])
    emit2(st, "leaq", pre + "$init(%rip)", st.abi.arg_int[1])
    emit1(st, "call", "pa_import_module")

def gen_call_indirect(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # stage0 cpp-final:src/backend/call_inst.cpp gen_call（统一调用约定）：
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
        if i >= st.abi.n_arg_int:
            # 寄存器用完的实参落出参区：out_base + (i-n_arg_int)*8（%r10 当搬运 scratch）。
            emit2(st, "movq", src_mop(f, st, u), "%r10")
            emit2(st, "movq", "%r10", str(st.abi.shadow_space + (i - st.abi.n_arg_int) * 8) + "(%rsp)")
        elif is_fp_ty(uty) == 1:
            xscr: str = "%xmm5" if st.abi.win64 == 1 else "%xmm15"
            emit2(st, "movq", src_mop(f, st, u), xscr)
            emit2(st, "movq", xscr, st.abi.arg_int[i])
        else:
            emit2(st, "movq", src_mop(f, st, u), st.abi.arg_int[i])
        i += 1
    # P0：type_tags 间接调用按静态签名传 tag 数组（asm_sort.emit_indirect_ptag）。
    rtag: int = 0
    if m.types.tagged == 1:
        rtag = emit_indirect_ptag(st, f, ins)
    # setjmp1：unknown 结果按 unknown 域收 —— 先告诉 shim 把 float 返回值装箱
    # （stage0 cpp-final:src/backend/call_inst.cpp 的 pa_dyn_boxret；只对间接调用点发射）。
    unk_ret: bool = False
    if ins.dst >= 0 and ins.dst < len(f.vtypes) and f.vtypes[ins.dst] == "unknown":
        unk_ret = True
        abi_dyn_flag_store(st, "pa_dyn_boxret", "$1", "%r10", "%rax")
    # 仅内部转发闭包接收已装箱的参数；目标 shim 消费 TLS，返回时清零。
    boxed: bool = False
    if f.irname[0:14] == "__pa$dynbound_" or dyn_boxed_call(m, f.idx, ins.dst):
        boxed = True
        abi_dyn_flag_store(st, "pa_dyn_argbox", "$1", "%r10", "%rax")
    emit2(st, "movq", "%r11", "%r10")
    if m.plan.opt2 == 0:
        # M4：stage0 -O2 省掉闭包间接调用前的 xorl %eax（cpp-final:src/backend/call_inst.cpp）。
        emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", "*(%r11)")
    if unk_ret:
        abi_dyn_flag_store(st, "pa_dyn_boxret", "$0", "%r10", "%r11")
    if boxed:
        abi_dyn_flag_store(st, "pa_dyn_argbox", "$0", "%r10", "%r11")
    if m.types.tagged == 1:
        emit_ptag_call_post(st)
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
            # P0：unknown 返回的 tag 在被调 %rdx（shim 重排不碰时可读）。
            if rtag == 1 and dty == "unknown" and vreg_tagged(f, ins.dst) == 1:
                emit2(st, "movq", "%rdx", tag_mem(f, ins.dst))

def gen_inst(st: EmitState, m: Module, f: Func, mi: MachineInst) -> None:
    ins: Inst = mi.source
    opcode: str = mi.opcode
    if opcode == "imm":
        gen_const(st, f, ins, mi.mnemonic)
    elif opcode == "import.module":
        gen_import_module(st, m, f, ins)
    elif opcode == "call":
        gen_call_indirect(st, m, f, ins)
    elif opcode == "const.float":
        gen_const_float(st, f, ins)
    elif opcode == "convert":
        gen_convert_f(st, f, ins)
    elif opcode == "const.str":
        lit: str = m.strings[ins.sidx]
        dst_ty: str = f.vtypes[ins.dst] if ins.dst >= 0 and ins.dst < f.nv else ""
        u8: list[int] = u_utf8(lit)
        if len(u8) == 1 and (u8[0] & 0x80) == 0 and dst_ty != "bytes":
            emit2(st, "movq", "pa_char_tab+" + str((u8[0] & 0xFF) * 8) + "(%rip)", "%rax")
        else:
            emit2(st, "leaq", ".Lstr" + str(ins.sidx) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
        emit_tag_imm(st, f, ins.dst, 4)
    elif opcode == "const.big":
        gen_const_big(st, m, f, ins)
    elif opcode == "load.global":
        emit2(st, "movq", global_sym(m, ins.gidx) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
        if vreg_tagged(f, ins.dst) == 1:
            if global_tag_eligible(m, ins.gidx):
                emit2(st, "movq", global_tag_sym(m, ins.gidx) + "(%rip)", "%rax")
                move_to(st, tag_mem(f, ins.dst), "%rax")
            else:
                emit_tag_imm(st, f, ins.dst, 0)
    elif opcode == "store.global":
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", global_sym(m, ins.gidx) + "(%rip)")
        if m.tags_on == 1 and global_tag_eligible(m, ins.gidx):
            ts: str = tag_src(f, ins.uses[0])
            if ts.startswith("$"):
                emit(st, "movq " + ts + ", " + global_tag_sym(m, ins.gidx) + "(%rip)")
            else:
                emit2(st, "movq", ts, "%rax")
                emit(st, "movq %rax, " + global_tag_sym(m, ins.gidx) + "(%rip)")
    elif opcode == "load.extern":
        gen_load_extern(st, m, f, ins)
    elif opcode == "store.extern":
        gen_store_extern(st, m, f, ins)
    elif opcode == "func.addr":
        emit2(st, "leaq", ".Lclos" + str(ins.tgt) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
    elif opcode == "func.code":
        gen_func_code(st, m, f, ins)
    elif opcode == "load.slot":
        gen_load_slot(st, m, f, ins)
    elif opcode == "setjmp":
        gen_setjmp(st, f, ins)
    elif opcode == "store.slot":
        gen_store_slot(st, m, f, ins)
    elif opcode == "copy":
        move_to(st, dst_mop(f, st, ins.dst), src_mop(f, st, ins.uses[0]))
        if vreg_tagged(f, ins.dst) == 1:
            move_to(st, tag_mem(f, ins.dst), tag_src(f, ins.uses[0]))
    elif opcode == "slot.addr":
        gen_slot_addr(st, f, ins)
    elif opcode == "alu":
        gen_bin(st, f, ins, mi.mnemonic)
    elif opcode == "unary":
        gen_un(st, f, ins)
    elif opcode == "compare":
        gen_cmp(st, f, ins)
    elif opcode == "branch":
        gen_branch(st, f, ins)
    elif opcode == "jump":
        gen_jump(st, f, ins)
    elif opcode == "return":
        gen_return(st, m, f, ins)
    elif opcode == "call.direct":
        gen_call_direct(st, m, f, ins, mi.call[0])
    elif opcode == "obj.new":
        gen_obj_new(st, m, f, ins)
    elif opcode == "struct.new":
        gen_struct_new(st, m, f, ins)
    elif opcode == "struct.copy":
        gen_struct_copy(st, m, f, ins)
    elif (opcode == "field.get" or opcode == "field.get1" or opcode == "field.get1s" or
          opcode == "field.get2" or opcode == "field.get2s" or
          opcode == "field.get4" or opcode == "field.get4u" or
          opcode == "field.get4f"):
        gen_field_get(st, f, ins)
    elif (opcode == "field.set" or opcode == "field.set1" or opcode == "field.set2" or
          opcode == "field.set4" or opcode == "field.set4f"):
        gen_field_set(st, f, ins)
    elif opcode == "field.addr":
        gen_field_addr(st, f, ins)
    elif opcode == "ptr.load" or opcode == "ptr.load4f":
        gen_ptr_load(st, f, ins)
    elif (opcode == "ptr.store" or opcode == "ptr.store1" or opcode == "ptr.store2" or
          opcode == "ptr.store4" or opcode == "ptr.store4f"):
        gen_ptr_store(st, f, ins)
    elif opcode == "class.addr":
        gen_class_addr(st, f, ins)
    elif opcode == "class.extaddr":
        gen_class_extaddr(st, f, ins)
    elif opcode == "vcall.static":
        gen_vcall_static(st, f, ins)
    elif opcode == "vcall":
        if o2_try_guarded_vcall(st, m, f, ins) == 0:
            gen_vcall(st, f, ins, 0, -1)
    elif opcode == "super.vcall":
        gen_super_vcall(st, m, f, ins)
    elif opcode == "call.rt":
        if m.plan.opt2 == 1 and ins.rt == "pa_list_append" and len(ins.uses) == 3:
            gen_append_o2(st, f, ins)
        else:
            gen_call_rt(st, m, f, ins)
    elif opcode == "call.extern":
        gen_call_extern(st, m, f, ins)
    elif opcode == "list.new":
        gen_list_new(st, f, ins)
    elif opcode == "tuple.new":
        gen_tuple_new(st, f, ins)
    elif opcode == "index.get":
        gen_index_get_dispatch(st, f, ins)
    elif opcode == "index.get.unchecked":
        gen_index_unchecked(st, f, ins)
    elif opcode == "index.set":
        gen_index_set_dispatch(st, f, ins)
    elif opcode == "index.set.unchecked":
        gen_index_set_unchecked(st, f, ins)
    elif opcode == "len":
        gen_len(st, f, ins)
    elif opcode == "gen.new":
        gen_gen_new(st, m, f, ins)
    elif opcode == "gen.set":
        gen_gen_set(st, m, f, ins)
    elif opcode == "gen.state":
        gen_gen_frame_field(st, m, f, ins, 0)
    elif opcode == "gen.closing":
        gen_gen_frame_field(st, m, f, ins, 40)
    elif opcode == "gen.exc":
        gen_gen_frame_field(st, m, f, ins, 64)
    elif opcode == "gen.take.exc":
        gen_gen_take_exc(st, m, f, ins)
    elif opcode == "gen.sent":
        gen_gen_sent(st, m, f, ins)
        if vreg_tagged(f, ins.dst) == 1:
            emit_tag_imm(st, f, ins.dst, 0)
    elif opcode == "gen.await":
        gen_gen_suspend(st, m, f, ins, 1)
    elif opcode == "gen.yield":
        gen_gen_suspend(st, m, f, ins, 0)
    elif opcode == "gen.rethrow":
        gen_gen_rethrow(st, m, f, ins)
    elif opcode == "gen.done":
        gen_gen_done(st, m, f, ins)
    elif opcode == "eh.begin":
        if st.ehb_seq[0] < len(st.ehb):
            emit(st, st.ehb[st.ehb_seq[0]] + ":")
            st.ehb_seq[0] += 1
        emit1(st, "call", "pa_eh_enter")
    elif opcode == "eh.end":
        emit1(st, "call", "pa_eh_leave")
        if st.ehe_seq[0] < len(st.ehe):
            emit(st, st.ehe[st.ehe_seq[0]] + ":")
            st.ehe_seq[0] += 1
    elif opcode == "eh.landing.pad":
        if st.ehlp_seq[0] < len(st.ehlp):
            emit(st, st.ehlp[st.ehlp_seq[0]] + ":")
            st.ehlp_seq[0] += 1
    else:
        fail("unsupported IR op: " + ins.text)

def can_fuse_store(f: Func, ins: Inst, nx: Inst) -> bool:
    if ins.dst < 0:
        return False
    if ins.op == "store.slot" or ins.op == "store.global":
        return False
    if nx.op != "store.slot":
        return False
    if len(nx.uses) < 1 or nx.uses[0] != ins.dst:
        return False
    # P3：unknown 结果/目标槽都不融合 —— 融合绕过 StoreSlot 的 tag 搬运
    # 只检查源还不够：向 unknown 槽写具体类型也必须覆盖上一个值的 tag。
    if f.n_tag_words > 0 and ins.dst < len(f.vtypes) and ty_is_unknown(f.vtypes[ins.dst]):
        return False
    if slot_tagged(f, nx.sidx):
        return False
    s: int = nx.sidx
    if s < 0 or s >= f.n_named:
        return False
    # 值与目标槽的寄存器类不同（典型：入口把 const.int 0 写进提升到 xmm 的
    # float 槽）时不能融合：融合会绕过 store_slot_checked 对「xmm 槽 + 立即数」
    # 的 %rax 中转，直接发出非法的 `movq $imm, %xmmN`（stage0 can_fuse 同判据；
    # 反例 563_float_slot_zero_init）。留给普通 StoreSlot 走 store_slot_checked。
    if s < len(f.slot_ty) and ins.dst < len(f.vtypes):
        if is_fp_ty(f.vtypes[ins.dst]) != is_fp_ty(f.slot_ty[s]):
            return False
    # -O0 只融合到已提升到寄存器的槽（can_fuse 的 opt_<1 判据）。
    # M4：stage0 -O2 允许直接写变量栈槽（dst_loc = 槽内存），但 GC/异常
    # 展开要按槽地址读值的槽不能融合（cpp-final:src/backend/fuse.cpp can_fuse）。
    if f.slot_reg[s] == "":
        if not o2_store_fuse_extra(f, ins, s):
            return False
    if f.use_count[ins.dst] != 1:
        return False
    return f.cross_block[ins.dst] == 0

def invalidate_slot(st: EmitState, f: Func, slot: int) -> None:
    # T-SPEED：只扫本块产生过的别名（alias_set），不再全 vreg 扫。
    r: str = f.slot_reg[slot]
    if r == "":
        return
    j: int = 0
    while j < len(st.alias_set):
        v: int = st.alias_set[j]
        if st.alias_gen[v] == st.gen and st.alias[v] == r:
            st.alias_gen[v] = -1
        j += 1

def slot_write_clobbers(f: Func, slot: int, target: int) -> bool:
    # A StoreSlot to target clobbers an alias of slot when it is the same
    # named slot, or another slot promoted to the same physical register.
    # Distinct stack slots have distinct addresses and never alias each other.
    if slot == target:
        return True
    if slot < 0 or target < 0:
        return False
    if slot >= len(f.slot_reg) or target >= len(f.slot_reg):
        return False
    rs: str = f.slot_reg[slot]
    if rs == "":
        return False
    rt: str = f.slot_reg[target]
    return rt != "" and rt == rs

def slot_alias_ok(st: EmitState, f: Func, ins: Inst) -> bool:
    # T-SPEED：块内首用位置/槽 store 点的按需扫描（等价于原 first_use_block +
    # stores_block 逐块表判据；只在「提升槽单次使用别名」分支调用，稀热路径）。
    bl: list[Inst] = st.cur_insts
    us: int = BIG
    kk: int = 0
    while kk < len(bl):
        for u in bl[kk].uses:
            if u == ins.dst and kk < us:
                us = kk
        kk += 1
    if us <= st.cur_pos or us >= len(bl):
        return False
    kk = st.cur_pos + 1
    while kk < us:
        iu: Inst = bl[kk]
        if iu.op == "store.slot" and slot_write_clobbers(f, ins.sidx, iu.sidx):
            return False
        kk += 1
    return True

def emit_block(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> None:
    pgo_emit_block_probe(st, m, f, bi)
    nv: int = f.nv
    # T-SPEED：块内状态用世代戳惰性失效（gen+1），列表只在 nv 增长时扩容。
    st.gen += 1
    # A versioned block already has a fast path. Leave its fallback intact.
    versioned: int = 0
    if m.plan.opt2 == 1:
        versioned = o2_vec_try(st, m, f, b, bi)
    st.outline_reads = 1 if versioned == 0 and bi < len(f.loop_depth) and f.loop_depth[bi] > 0 else 0
    st.cur_insts = b.insts
    st.alias_set = []
    while len(st.alias) < nv:
        st.alias.append("")
        st.alias_gen.append(-1)
        st.cv_gen.append(-1)
        st.cv_str.append("")
    st.cur_block = bi
    window_end: int = -1
    window_done: str = ""
    i: int = 0
    while i < len(b.insts):
        selected: MachineInst = f.machine.blocks[bi][i]
        ins: Inst = selected.source
        st.dst_loc = ""
        st.cur_pos = i
        if i == window_end:
            emit(st, window_done + ":")
        if (i >= window_end and m.plan.opt2 == 1 and ins.op == "load.slot" and
                ins.typ == "list[float]" and i + 8 < len(b.insts)):
            window_done = ".Lfp_window_" + str(f.idx) + "_" + str(bi) + "_" + str(i)
            window_end = fp_try_window(st, m, f, b, i, window_done)
        # 1) cmp + branch 融合（条件只用于分支）
        if m.plan.opt2 == 1 and ((ins.op == "index.get.unchecked" and direct_index_branch(st, f, b.insts, i)) or
                                 (ins.op == "bin.mod" and odd_divisible(st, f, b.insts, i)) or
                                 ((ins.op == "bin.mod" or ins.op == "bin.and") and
                                  int_test_branch(st, f, b.insts, i))):
            i += 3
            continue
        if i + 1 < len(b.insts):
            nx: Inst = b.insts[i + 1]
            if cmp_kind(ins.op) >= 0 and nx.op == "branch":
                if len(nx.uses) > 0 and nx.uses[0] == ins.dst and single_use_in_block(f, ins.dst):
                    if can_fuse_branch_f(f, ins):
                        gen_cmp_branch(st, f, ins, nx)
                        i += 2
                        continue
        # P33：相邻 int mul const + add const -> LEA（默认 SysV/Win64 O2/O3）。
        if m.plan.opt2 == 1 and ins.op == "bin.mul":
            if int_affine_lea(st, m, f, b, i) == 2:
                i += 2
                continue
        # 2) 生产者 -> store.slot 融合（-O0：目标槽必须在寄存器）
        fused_slot: int = -1
        if i + 1 < len(b.insts):
            nx2: Inst = b.insts[i + 1]
            if can_fuse_store(f, ins, nx2):
                fused_slot = nx2.sidx
                st.dst_loc = slot_mop(f, fused_slot)
        # 3) 可延迟常量：不生成指令，使用者直接当立即数
        if fused_slot < 0 and (ins.op == "const.int" or ins.op == "const.none") and ins.dst >= 0:
            # P3：unknown dst 的常量不折叠（折叠会跳过 tag 字写入）。
            if (f.n_tag_words > 0 and ins.dst < len(f.vtypes) and
                    ty_is_unknown(f.vtypes[ins.dst])):
                pass
            elif single_use_in_block(f, ins.dst):
                v2: int = ins.ival
                if v2 >= -2147483648 and v2 <= 2147483647:
                    st.cv_str[ins.dst] = "$" + str(v2)
                    st.cv_gen[ins.dst] = st.gen
                    i += 1
                    continue
            elif o2_imm_only(f, ins):
                # M4：整函数常量（多次使用）也一条指令不发，使用者从
                # src_mop 直接拿立即数（stage0 -O2 global_imm_ 口径）。
                i += 1
                continue
        # 4) M4：单次使用生产者结果留在 %rax / %xmm1（stage0 -O2 的
        # 相邻融合；判据见 asm_o2.py 的 fuse_* 与 cpp-final:src/backend/fuse.cpp）。
        fuse_code: int = o2_fuse_plan(st, m, f, b, i, fused_slot)
        if fuse_code == 0 and o2_fuse_reads(st, f, b, i) == 1:
            i += 2
            continue
        set_loc(st, f, ins.line, ins.origin)
        comment(st, ins.text)
        o_start: int = len(st.out)
        gen_inst(st, m, f, selected)
        if o2_fuse_after(st, m, b, i, fuse_code):
            # M4 fpslot：本指令发射出的 call 行前后插浮点提升槽 spill/reload。
            fpslot_patch_calls(st, f, bi, i, o_start)
            i += 2
            continue
        fpslot_patch_calls(st, f, bi, i, o_start)
        if fused_slot >= 0:
            invalidate_slot(st, f, fused_slot)
            i += 2
        else:
            i += 1
    if window_end == len(b.insts):
        emit(st, window_done + ":")
