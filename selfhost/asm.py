# ── R39-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm.py —— R39 从 selfhost/asm.py 拆出的第 4/4 段（按原文件行序切分，无逻辑改动）。
# 顺序契约：asm_parse.py → asm_analysis.py → asm_emit.py → asm.py（各 harness 用显式文件列表 cat，禁止 glob 排序）。
# 职责：类指令与类元数据（vtable/字段/类 id）+ 模块发射 emit_module + 入口 main。
# 注意：本文件不是独立程序；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R39-SPLIT-HEADER 结束 ──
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


def gen_vcall(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/vcall_inline.cpp gen_vcall：self 只装一次 arg0，vtable 经 %r11。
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
    emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", "*" + str(ins.ival * 8) + "(%r11)")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            move_fp(st, d, "%xmm0")
        elif d != "%rax":
            emit2(st, "movq", "%rax", d)


def gen_inst(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if ins.op == "const.int" or ins.op == "const.none":
        gen_const(st, f, ins)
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
    elif ins.op == "const.big":
        gen_const_big(st, m, f, ins)
    elif ins.op == "load.global":
        emit2(st, "movq", global_sym(m, ins.gidx) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
    elif ins.op == "store.global":
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", global_sym(m, ins.gidx) + "(%rip)")
    elif ins.op == "func.addr":
        emit2(st, "leaq", ".Lclos" + str(ins.tgt) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
    elif ins.op == "load.slot":
        gen_load_slot(st, m, f, ins)
    elif ins.op == "store.slot":
        gen_store_slot(st, m, f, ins)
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
        gen_vcall(st, f, ins)
    elif ins.op == "call.rt":
        gen_call_rt(st, m, f, ins)
    elif ins.op == "list.new":
        gen_list_new(st, f, ins)
    elif ins.op == "tuple.new":
        gen_tuple_new(st, f, ins)
    elif ins.op == "index.get":
        gen_index_get(st, f, ins)
    elif ins.op == "index.get.unchecked":
        gen_index_unchecked(st, f, ins)
    elif ins.op == "index.set":
        gen_index_set(st, f, ins)
    elif ins.op == "len":
        gen_len(st, f, ins)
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
    s: int = nx.sidx
    if s < 0 or s >= f.n_named:
        return 0
    # -O0 只融合到已提升到寄存器的槽（can_fuse 的 opt_<1 判据）。
    if f.slot_reg[s] == "":
        return 0
    if f.use_count[ins.dst] != 1:
        return 0
    if f.cross_block[ins.dst] != 0:
        return 0
    return 1


def invalidate_slot(st: EmitState, f: Func, slot: int) -> None:
    r: str = f.slot_reg[slot]
    if r == "":
        return
    v: int = 0
    while v < f.nv:
        if st.alias[v] == r:
            st.alias[v] = ""
        v += 1


def emit_block(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> None:
    nv: int = f.nv
    st.alias = []
    st.cv_has = []
    st.cv_val = []
    v: int = 0
    while v < nv:
        st.alias.append("")
        st.cv_has.append(0)
        st.cv_val.append(0)
        v += 1
    st.first_use_block = big_list(nv)
    st.stores_block = []
    s: int = 0
    while s < f.n_named:
        st.stores_block.append([])
        s += 1
    k: int = 0
    for ins in b.insts:
        for u in ins.uses:
            if k < st.first_use_block[u]:
                st.first_use_block[u] = k
        if ins.op == "store.slot":
            st.stores_block[ins.sidx].append(k)
        k += 1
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
            if single_use_in_block(f, ins.dst) == 1:
                v2: int = ins.ival
                if v2 >= -2147483648 and v2 <= 2147483647:
                    st.cv_has[ins.dst] = 1
                    st.cv_val[ins.dst] = v2
                    i += 1
                    continue
        set_loc(st, f, ins.line)
        comment(st, ins.text)
        gen_inst(st, m, f, ins)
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
    cfa: int = 8
    i: int = 0
    while i < f.n_saved:
        emit1(st, "pushq", SLOT_REGS[i])
        cfa += 8
        emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
        emit(st, "\t.cfi_offset " + SLOT_REGS[i] + ", -" + str(cfa))
        i += 1
    if f.pad > 0:
        emit2(st, "subq", "$" + str(f.pad), "%rsp")
        cfa = 8 + 8 * f.n_saved + f.pad
        emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
    is_param: list[int] = zero_list(f.n_named)
    for pp in f.params:
        if pp.slot >= 0 and pp.slot < f.n_named:
            is_param[pp.slot] = 1
    s: int = 0
    while s < f.n_named:
        if is_param[s] == 0:
            emit2(st, "movq", "$0", slot_mop(f, s))
        s += 1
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
        if off2 >= 0:
            emit2(st, "movq", str(f.bytes + 8 + off2) + "(%rsp)", "%rax")
            move_to(st, slot_mop(f, p.slot), "%rax")
        elif fp == 1:
            emit2(st, "movsd", "%xmm" + str(reg), slot_mop(f, p.slot))
        else:
            move_to(st, slot_mop(f, p.slot), ARG_REGS[reg])
        i += 1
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
    bi: int = 0
    for b in f.blocks:
        if bi != b.blk:
            fail("non-contiguous block labels in " + f.irname)
        if f.loop_header[bi] == 1:
            emit(st, "\t.p2align 5")
        emit(st, block_label(f.idx, bi) + ":")
        emit_block(st, m, f, b, bi)
        bi += 1
    # backend/block.cpp 同口径：最后发射的块为空或无终结指令（lower 漏终止
    # 指令；dict 迭代的 end_unreachable 死块就是这种）→ 兜底尾声。
    last_b: Block = f.blocks[len(f.blocks) - 1]
    if len(last_b.insts) == 0 or block_terminated(last_b) == 0:
        emit(st, "\txorl %eax, %eax")
        emit_epilogue(st, f)
    if f.self_rec == 1:
        emit(st, cold + ":")
        emit1(st, "call", "pa_recursion_guard")
        emit1(st, "jmp", ok)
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
    out: list[int] = []
    i: int = 0
    while i < len(s):
        cp: int = ord(s[i])
        if cp < 0x80:
            out.append(cp)
        elif cp < 0x800:
            out.append(0xC0 | (cp >> 6))
            out.append(0x80 | (cp & 0x3F))
        elif cp < 0x10000:
            out.append(0xE0 | (cp >> 12))
            out.append(0x80 | ((cp >> 6) & 0x3F))
            out.append(0x80 | (cp & 0x3F))
        else:
            out.append(0xF0 | (cp >> 18))
            out.append(0x80 | ((cp >> 12) & 0x3F))
            out.append(0x80 | ((cp >> 6) & 0x3F))
            out.append(0x80 | (cp & 0x3F))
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
    tt: str = ty_norm_asm(t)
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
    i: int = 0
    while i < len(m.cls_names):
        if m.cls_names[i] == tt:
            return 1
        i += 1
    fail("class field type not modeled: " + t)
    return 0


def build_class_meta(m: Module, src: Src) -> None:
    if len(m.cls_names) != len(src.cls_names):
        fail("class count mismatch: IR=" + str(len(m.cls_names)) + " src=" +
             str(len(src.cls_names)))
    i: int = 0
    while i < len(m.cls_names):
        cname: str = m.cls_names[i]
        if src.cls_names[i] != cname:
            fail("class order mismatch: " + cname + " vs " + src.cls_names[i])
        fields: list[str] = src.cls_fields[i]
        methods: list[str] = src.cls_methods[i]
        if len(fields) != m.cls_nfields[i]:
            fail("class field count mismatch: " + cname)
        vt: list[int] = m.cls_vtables[i]
        meth_of_slot: list[str] = []
        k: int = 0
        while k < len(vt):
            meth_of_slot.append("")
            k += 1
        nfilled: int = 0
        k = 0
        while k < len(vt):
            if vt[k] >= 0:
                if vt[k] >= len(m.funcs):
                    fail("vtable entry out of range: " + cname)
                meth_of_slot[k] = ir_method_name(m.funcs[vt[k]].irname, cname)
                nfilled += 1
            k += 1
        if nfilled != len(methods):
            fail("class " + cname + " vtable/method count mismatch (继承未建模)")
        own: list[int] = []
        ns_names: list[str] = []
        ns_slots: list[int] = []
        ns_min: list[int] = []
        ns_max: list[int] = []
        mi: int = 0
        while mi < len(methods):
            mn: str = methods[mi]
            slot: int = -1
            k = 0
            while k < len(vt):
                if meth_of_slot[k] == mn:
                    slot = k
                k += 1
            if slot < 0:
                fail("method not in vtable: " + cname + "." + mn)
            f: Func = m.funcs[vt[slot]]
            fi2: int = 0
            while fi2 < len(f.params):
                pt: str = f.params[fi2].ty
                if find_sub(pt, "float") >= 0 or find_sub(pt, "f32") >= 0 or find_sub(pt, "f64") >= 0:
                    fail("float method param metadata not modeled: " + cname + "." + mn)
                fi2 += 1
            if find_sub(f.ret, "float") >= 0:
                fail("float method return metadata not modeled: " + cname + "." + mn)
            if len(f.params) < 1:
                fail("method without self param: " + cname + "." + mn)
            own.append(slot)
            ns_names.append(mn)
            ns_slots.append(slot)
            ns_min.append(len(f.params) - 1)
            ns_max.append(len(f.params) - 1)
            mi += 1
        # own_slots 的顺序来自 class_lower.cpp 的 std::map<string, SlotPlan>
        # （按方法名字典序），不是声明序；named_slots 才是声明序。
        srt: list[int] = []
        mi = 0
        while mi < len(methods):
            srt.append(mi)
            mi += 1
        a: int = 1
        while a < len(srt):
            b: int = a
            while b > 0 and methods[srt[b]] < methods[srt[b - 1]]:
                t: int = srt[b]
                srt[b] = srt[b - 1]
                srt[b - 1] = t
                b -= 1
            a += 1
        own_sorted: list[int] = []
        mi = 0
        while mi < len(srt):
            own_sorted.append(own[srt[mi]])
            mi += 1
        m.cls_own.append(own_sorted)
        m.ns_names.append(ns_names)
        m.ns_slots.append(ns_slots)
        m.ns_min.append(ns_min)
        m.ns_max.append(ns_max)
        nf_names: list[str] = []
        nf_offs: list[int] = []
        fi3: int = 0
        while fi3 < len(fields):
            nf_names.append(fields[fi3])
            nf_offs.append(8 * (1 + fi3))
            fi3 += 1
        m.nf_names.append(nf_names)
        m.nf_offs.append(nf_offs)
        qual: str = "__main__." + cname
        m.cls_quals.append(qual)
        m.cls_ids.append(fnv1a64_str(qual))
        tys: list[str] = src.cls_field_tys[i]
        if len(tys) != len(fields):
            fail("class field annotation count mismatch: " + cname)
        heapv: list[int] = []
        fi4: int = 0
        while fi4 < len(tys):
            heapv.append(field_heap_of(m, tys[fi4]))
            fi4 += 1
        m.cls_field_heap.append(heapv)
        hd: int = 0
        fi5: int = 0
        while fi5 < len(heapv):
            if heapv[fi5] != 0:
                hd = 1
            fi5 += 1
        m.cls_has_dtor.append(hd)
        if len(ns_names) > 0 or len(nf_names) > 0:
            m.cls_named.append(1)
            m.has_named_classes = 1
        else:
            m.cls_named.append(0)
        i += 1


def emit_class_meta(m: Module, st: EmitState) -> None:
    i: int = 0
    while i < len(m.cls_names):
        emit(st, "\t.align 8")
        emit(st, ".Lvtmeta" + str(i) + ":")
        emit(st, q(".Lvtmro" + str(i)))
        emit(st, q(str(i)))
        emit(st, q(".Lvt" + str(i)))
        emit(st, q(".Lvtown" + str(i)))
        emit(st, q(".Lcname" + str(i)))
        emit(st, "\t.quad 0")
        emit(st, q(".Lvtdun" + str(i)))
        emit(st, q(str(m.cls_ids[i])))
        # 0.694：元数据第 9/10 字是该类的 dtor/gcrel；无堆字段时为 0。
        if m.cls_has_dtor[i] == 1:
            emit(st, q(".Ldtor" + str(i)))
            emit(st, q(".Lgcrel" + str(i)))
        else:
            emit(st, "\t.quad 0")
            emit(st, "\t.quad 0")
        emit(st, ".Lvt" + str(i) + ":")
        vt: list[int] = m.cls_vtables[i]
        if len(vt) == 0:
            emit(st, "\t.quad 0")
        k: int = 0
        while k < len(vt):
            if vt[k] >= 0:
                emit(st, q(".Lf" + str(vt[k])))
            else:
                emit(st, "\t.quad 0")
            k += 1
        emit(st, ".Lvtmro" + str(i) + ":")
        emit(st, "\t.quad 1")
        emit(st, q(".Lvtmeta" + str(i)))
        emit(st, ".Lvtown" + str(i) + ":")
        own: list[int] = m.cls_own[i]
        emit(st, q(str(len(own))))
        k = 0
        while k < len(own):
            emit(st, q(str(own[k])))
            k += 1
        emit(st, ".Lvtdun" + str(i) + ":")
        k = 0
        while k < 6:
            emit(st, "\t.quad -1")
            k += 1
        emit(st, ".Lcname" + str(i) + ":")
        emit(st, "\t.asciz \"" + asm_escape(m.cls_quals[i]) + "\"")
        ns: list[str] = m.ns_names[i]
        if len(ns) > 0:
            k = 0
            while k < len(ns):
                emit(st, "\t.Lvtnm" + str(i) + "_" + str(k) + ": .asciz \"" +
                     asm_escape(ns[k]) + "\"")
                k += 1
            emit(st, "\t.align 8")
            emit(st, ".Lvtnames" + str(i) + ":")
            emit(st, q(str(len(ns))))
            k = 0
            while k < len(ns):
                emit(st, q(".Lvtnm" + str(i) + "_" + str(k)))
                emit(st, q(str(m.ns_slots[i][k])))
                emit(st, "\t.quad 0")
                emit(st, q(str(m.ns_min[i][k])))
                emit(st, q(str(m.ns_max[i][k])))
                emit(st, "\t.quad 0")
                k += 1
        nf: list[str] = m.nf_names[i]
        if len(nf) > 0:
            k = 0
            while k < len(nf):
                emit(st, "\t.Lvtfnm" + str(i) + "_" + str(k) + ": .asciz \"" +
                     asm_escape(nf[k]) + "\"")
                k += 1
            emit(st, "\t.align 8")
            emit(st, ".Lvtfields" + str(i) + ":")
            emit(st, q(str(len(nf))))
            k = 0
            while k < len(nf):
                emit(st, q(".Lvtfnm" + str(i) + "_" + str(k)))
                emit(st, q(str(m.nf_offs[i][k])))
                k += 1
        i += 1
    if m.has_named_classes == 1:
        emit(st, "\t.align 8")
        emit(st, ".Lvtnamesreg:")
        nn: int = 0
        i = 0
        while i < len(m.cls_named):
            nn += m.cls_named[i]
            i += 1
        emit(st, q(str(nn)))
        i = 0
        while i < len(m.cls_named):
            if m.cls_named[i] == 1:
                emit(st, q(str(m.cls_ids[i])))
                if len(m.ns_names[i]) == 0:
                    emit(st, "\t.quad 0")
                else:
                    emit(st, q(".Lvtnames" + str(i)))
                if len(m.nf_names[i]) == 0:
                    emit(st, "\t.quad 0")
                else:
                    emit(st, q(".Lvtfields" + str(i)))
            i += 1


def emit_class_dtors(m: Module, st: EmitState) -> None:
    # 每个有堆字段的类生成析构器/GC 释放函数（backend/codegen.cpp 同文本）。
    i: int = 0
    while i < len(m.cls_names):
        if m.cls_has_dtor[i] == 0:
            i += 1
            continue
        fh: list[int] = m.cls_field_heap[i]
        emit(st, "")
        emit(st, "# ---- dtor class " + m.cls_names[i] + " ----")
        emit(st, "\t.align 8")
        emit(st, ".Ldtor" + str(i) + ":")
        emit(st, "\t.cfi_startproc")
        emit(st, "\tpushq %rbx")
        emit(st, "\t.cfi_def_cfa_offset 16")
        emit(st, "\t.cfi_offset %rbx, -16")
        emit(st, "\tmovq %rdi, %rbx")
        f: int = 0
        while f < len(fh):
            if fh[f] != 0:
                emit(st, "\tmovq " + str(8 * (f + 1)) + "(%rbx), %rdi")
                emit(st, "\tcall pa_rc_dec")
            f += 1
        emit(st, "\tpopq %rbx")
        emit(st, "\t.cfi_def_cfa_offset 8")
        emit(st, "\t.cfi_restore %rbx")
        emit(st, "\tret")
        emit(st, "\t.cfi_endproc")
        emit(st, "")
        emit(st, "# ---- gc release class " + m.cls_names[i] + " ----")
        emit(st, "\t.align 8")
        emit(st, ".Lgcrel" + str(i) + ":")
        emit(st, "\t.cfi_startproc")
        emit(st, "\tpushq %rbx")
        emit(st, "\t.cfi_def_cfa_offset 16")
        emit(st, "\t.cfi_offset %rbx, -16")
        emit(st, "\tmovq %rdi, %rbx")
        f = 0
        while f < len(fh):
            if fh[f] != 0:
                emit(st, "\tmovq " + str(8 * (f + 1)) + "(%rbx), %rdi")
                emit(st, "\tcall pa_gc_unref_child")
            f += 1
        emit(st, "\tpopq %rbx")
        emit(st, "\t.cfi_def_cfa_offset 8")
        emit(st, "\t.cfi_restore %rbx")
        emit(st, "\tret")
        emit(st, "\t.cfi_endproc")
        i += 1


def shim_any_fp(f: Func) -> int:
    # backend/block_shim.cpp emit_closure_shim 的 any_fp：返回或任一形参是 float。
    if is_fp_ty(f.ret) == 1:
        return 1
    i: int = 0
    while i < len(f.params):
        if is_fp_ty(f.params[i].ty) == 1:
            return 1
        i += 1
    return 0


def emit_closure_shim(st: EmitState, f: Func, fi: int) -> None:
    # backend/block_shim.cpp emit_closure_shim：签名无浮点时尾跳快路径；
    # 含浮点（形参或返回）走慢路径，按真实 ABI 重排实参/返回值。
    emit(st, "\t.Lshim" + str(fi) + ":")
    emit(st, "\t.cfi_startproc")
    if shim_any_fp(f) == 0:
        emit(st, "\tmovq %fs:pa_dyn_ret_f64@tpoff, %rax")
        emit(st, "\tmovq $0, %fs:pa_dyn_ret_f64@tpoff")
        emit(st, "\ttestq %rax, %rax")
        emit(st, "\tjne .Lshimfastf64" + str(fi))
        emit(st, "\tjmp .Lf" + str(fi))
        emit(st, "\t.Lshimfastf64" + str(fi) + ":")
        emit(st, "\tsubq $8, %rsp")
        emit(st, "\t.cfi_def_cfa_offset 16")
        emit(st, "\tcall .Lf" + str(fi))
        emit(st, "\tmovq %rax, %rdi")
        emit(st, "\tcall pa_any_to_f64")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\taddq $8, %rsp")
        emit(st, "\t.cfi_def_cfa_offset 8")
        emit(st, "\t.cfi_endproc")
        emit(st, "\tret")
        return
    n: int = len(f.params)
    ptypes: list[str] = []
    ip: int = 0
    while ip < n:
        ptypes.append(f.params[ip].ty)
        ip += 1
    locs: list[list[int]] = classify_args(ptypes)
    nstack: int = 0
    i1: int = 0
    while i1 < n:
        if locs[i1][2] >= 0:
            nstack += 1
        i1 += 1
    spill: int = 8 * n
    stack_bytes: int = 8 * nstack
    tmp: int = ((spill + stack_bytes + 15) // 16) * 16
    while ((8 - tmp + spill) % 16) != 0:
        tmp += 8
    tmp += 32
    fpad: int = (16 - ((8 - tmp) % 16)) % 16
    emit(st, "\tsubq $" + str(tmp) + ", %rsp")
    emit(st, "\t.cfi_def_cfa_offset " + str(8 + tmp))
    emit2(st, "movq", "%r10", str(tmp - 24) + "(%rsp)")
    emit2(st, "movq", "%fs:pa_dyn_argbox@tpoff", "%rax")
    emit2(st, "movq", "%rax", str(tmp - 16) + "(%rsp)")
    emit(st, "\tmovq $0, %fs:pa_dyn_argbox@tpoff")
    emit2(st, "movq", "%fs:pa_dyn_boxret@tpoff", "%rax")
    emit2(st, "movq", "%rax", str(tmp - 8) + "(%rsp)")
    emit(st, "\tmovq $0, %fs:pa_dyn_boxret@tpoff")
    emit2(st, "movq", "%fs:pa_dyn_ret_f64@tpoff", "%rax")
    emit2(st, "movq", "%rax", str(tmp - 32) + "(%rsp)")
    emit(st, "\tmovq $0, %fs:pa_dyn_ret_f64@tpoff")
    i2: int = 0
    while i2 < n:
        if i2 < len(ARG_REGS):
            emit2(st, "movq", ARG_REGS[i2], str(8 * i2) + "(%rsp)")
        else:
            emit2(st, "movq", str(tmp + 8 + 8 * (i2 - len(ARG_REGS))) + "(%rsp)", "%rax")
            emit2(st, "movq", "%rax", str(8 * i2) + "(%rsp)")
        i2 += 1
    any_fp_arg: int = 0
    i3: int = 0
    while i3 < n:
        if locs[i3][0] == 1:
            any_fp_arg = 1
        i3 += 1
    if any_fp_arg == 1:
        emit(st, "\tmovq " + str(tmp - 16) + "(%rsp), %rax")
        emit(st, "\ttestq %rax, %rax")
        emit(st, "\tje .Lshimskip" + str(fi))
        if fpad > 0:
            emit(st, "\tsubq $" + str(fpad) + ", %rsp")
        i4: int = 0
        while i4 < n:
            if locs[i4][0] == 1:
                emit(st, "\tmovq " + str(fpad + 8 * i4) + "(%rsp), %rdi")
                emit(st, "\tcall pa_dyn_unbox_f64")
                emit(st, "\tmovsd %xmm0, " + str(fpad + 8 * i4) + "(%rsp)")
            i4 += 1
        if fpad > 0:
            emit(st, "\taddq $" + str(fpad) + ", %rsp")
        emit(st, "\t.Lshimskip" + str(fi) + ":")
    emit(st, "\tmovq " + str(tmp - 24) + "(%rsp), %r10")
    sslot: int = 0
    i5: int = 0
    while i5 < n:
        fp: int = locs[i5][0]
        reg: int = locs[i5][1]
        off: int = locs[i5][2]
        if off >= 0:
            emit(st, "\tmovq " + str(8 * i5) + "(%rsp), %rax")
            emit(st, "\tmovq %rax, " + str(spill + 8 * sslot) + "(%rsp)")
            sslot += 1
        elif fp == 1:
            emit(st, "\tmovsd " + str(8 * i5) + "(%rsp), %xmm" + str(reg))
        else:
            emit(st, "\tmovq " + str(8 * i5) + "(%rsp), " + ARG_REGS[reg])
        i5 += 1
    if spill > 0:
        emit(st, "\taddq $" + str(spill) + ", %rsp")
        emit(st, "\t.cfi_def_cfa_offset " + str(8 + tmp - spill))
    emit(st, "\tcall .Lf" + str(fi))
    if spill > 0:
        emit(st, "\tsubq $" + str(spill) + ", %rsp")
        emit(st, "\t.cfi_def_cfa_offset " + str(8 + tmp))
    if is_fp_ty(f.ret) == 1:
        emit(st, "\tmovq " + str(tmp - 8) + "(%rsp), %r10")
        emit(st, "\ttestq %r10, %r10")
        emit(st, "\tje .Lshimraw" + str(fi))
        if fpad > 0:
            emit(st, "\tsubq $" + str(fpad) + ", %rsp")
        emit(st, "\tcall pa_any_from_f64")
        if fpad > 0:
            emit(st, "\taddq $" + str(fpad) + ", %rsp")
        emit(st, "\tjmp .Lshimdone" + str(fi))
        emit(st, "\t.Lshimraw" + str(fi) + ":")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\t.Lshimdone" + str(fi) + ":")
    else:
        emit(st, "\tmovq " + str(tmp - 32) + "(%rsp), %r10")
        emit(st, "\ttestq %r10, %r10")
        emit(st, "\tje .Lshimrawret" + str(fi))
        emit(st, "\tmovq %rax, %rdi")
        if fpad > 0:
            emit(st, "\tsubq $" + str(fpad) + ", %rsp")
        emit(st, "\tcall pa_any_to_f64")
        if fpad > 0:
            emit(st, "\taddq $" + str(fpad) + ", %rsp")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\t.Lshimrawret" + str(fi) + ":")
    emit(st, "\taddq $" + str(tmp) + ", %rsp")
    emit(st, "\t.cfi_def_cfa_offset 8")
    emit(st, "\tret")
    emit(st, "\t.cfi_endproc")


def emit_eh_tables(st: EmitState) -> None:
    # stage0 backend/eh_emit.cpp emit_eh_lsda / emit_eh_dwref：所有函数的
    # .gcc_except_table + 每个 TU 一份 DW.ref 间接指针槽（text 发完之后）。
    # 本子集只走「catch-all 形态」：ttype=0x9b + TType null 项 + filter=1。
    n: int = 0
    while n < len(st.eh_plan_func):
        fsym: str = st.eh_plan_func[n]
        nstr: str = str(n)
        emit(st, "")
        emit(st, "# ---- LSDA " + nstr + "：catch-all 形态（ttype=0x9b + TType null 项 + filter=1） ----")
        emit(st, "\t.section .gcc_except_table,\"a\",@progbits")
        emit(st, "\t.align 4")
        emit(st, ".LLSDA" + nstr + ":")
        emit(st, "\t.byte 0xff")
        emit(st, "\t.byte 0x9b")
        emit(st, "\t.uleb128 .LLSDATT" + nstr + "-.LLSDATTD" + nstr)
        emit(st, ".LLSDATTD" + nstr + ":")
        emit(st, "\t.byte 0x1")
        emit(st, "\t.uleb128 .LLSDACSE" + nstr + "-.LLSDACSB" + nstr)
        emit(st, ".LLSDACSB" + nstr + ":")
        k: int = 0
        beg: list[str] = st.eh_plan_beg[n]
        end: list[str] = st.eh_plan_end[n]
        lp: list[str] = st.eh_plan_lp[n]
        while k < len(beg):
            emit(st, "\t.uleb128 " + beg[k] + "-" + fsym)
            emit(st, "\t.uleb128 " + end[k] + "-" + beg[k])
            emit(st, "\t.uleb128 " + lp[k] + "-" + fsym)
            # ABI：action 字段是 action 表内 1 起的字节偏移，不是记录序号；
            # 每条记录 (filter=1,next=0) 固定 2 字节 ⇒ 第 k 条偏移 = 2k+1。
            emit(st, "\t.uleb128 " + str(2 * k + 1))
            k += 1
        emit(st, ".LLSDACSE" + nstr + ":")
        k = 0
        while k < len(beg):
            emit(st, "\t.byte 0x01")
            emit(st, "\t.byte 0x00")
            k += 1
        emit(st, "\t.align 4")
        emit(st, "\t.long 0")
        emit(st, ".LLSDATT" + nstr + ":")
        n += 1
    if len(st.eh_plan_func) > 0:
        emit(st, "")
        emit(st, "# ---- personality 间接指针槽（0x9b 要求；每个 TU 只发一次）----")
        emit(st, "\t.section .data.rel.local,\"aw\",@progbits")
        emit(st, "\t.align 8")
        emit(st, "DW.ref.pa_personality:")
        emit(st, "\t.quad pa_personality")

def big_limbs(dec: str) -> list[int]:
    # backend/big.cpp big_literal_limbs：十进制串（可带负号）→ 基 2^32 小端
    # limb。返回 [nd, limb0, limb1, ...]：nd 为带符号 limb 数（与 rt_big.c
    # 的 PyAdamasBig.nd 同口径），limbs 是 uint32 值。pa int 是 i64：
    # limb*10+carry < 2^36，安全。
    t: str = dec
    neg: int = 0
    if len(t) > 0 and t[0] == "-":
        neg = 1
        t = t[1:]
    elif len(t) > 0 and t[0] == "+":
        t = t[1:]
    limbs: list[int] = []
    i: int = 0
    while i < len(t):
        c: str = t[i]
        if c == "_":
            i += 1
            continue
        digit: int = ord(c) - 48
        if digit < 0 or digit > 9:
            fail("bad big literal decimal: " + dec)
        carry: int = digit
        k: int = 0
        while k < len(limbs):
            cur: int = limbs[k] * 10 + carry
            limbs[k] = cur & 0xFFFFFFFF
            carry = cur >> 32
            k += 1
        while carry > 0:
            limbs.append(carry & 0xFFFFFFFF)
            carry = carry >> 32
        i += 1
    while len(limbs) > 0 and limbs[len(limbs) - 1] == 0:
        limbs.pop()
    out: list[int] = []
    if neg == 1:
        out.append(0 - len(limbs))
    else:
        out.append(len(limbs))
    k = 0
    while k < len(limbs):
        out.append(limbs[k])
        k += 1
    return out


def emit_module(m: Module) -> list[str]:
    st: EmitState = EmitState(0)
    path: str = m.srcpath
    emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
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
        nb: int = len(u_utf8(s))
        emit(st, q(str(nb)))
        hv: int = str_hash(s)
        if nb > 7:
            emit(st, q("0x" + hex64(hv)[2:]))
        else:
            emit(st, "\t.quad 0")
        emit(st, q(".Lstr" + str(i) + "_c"))
        emit(st, q("0x" + hex64(hv)[2:]))
        emit(st, ".Lstr" + str(i) + "_c:")
        emit(st, "\t.ascii \"" + asm_escape_bytes(s) + "\"")
        emit(st, "\t.byte 0")
        i += 1
    if len(m.bigs) > 0:
        # P3 big 字面量：永生 BigInt 静态对象，RC 头/limb 与 rt_big.c 一致。
        emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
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
    emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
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
        g: str = global_sym(m, i)
        emit(st, "\t.globl " + g)
        emit(st, g + ":")
        emit(st, "\t.zero 8")
        i += 1
    emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
    emit(st, "\t.align 8")
    emit(st, ENTRY_SYM + "$roots:")
    i = 0
    while i < len(m.globals):
        emit(st, q(global_sym(m, i)))
        i += 1
    # R34：类元数据（vtable/MRO/own_slots/dunder 槽/named 表）在 roots 之后、
    # 闭包池之前（backend/codegen.cpp 同一位置）。
    if len(m.cls_names) > 0:
        emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
        emit_class_meta(m, st)
    emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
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
        emit(st, q(".Lshim" + str(i)))
        emit(st, "\t.quad 0")
        i += 1
    emit(st, "\t.section .rodata")
    emit(st, "\t.Ldbfile: .asciz \"" + asm_escape(path) + "\"")
    i = 0
    while i < len(m.funcs):
        emit(st, "\t.Lfnname" + str(i) + ": .asciz \"" + asm_escape(fn_name(m, m.funcs[i])) + "\"")
        i += 1
    emit(st, "\t.text")
    emit(st, "\t.file 1 \"" + asm_escape(path) + "\"")
    if len(m.cls_names) > 0:
        emit_class_dtors(m, st)
    for f in m.funcs:
        emit_func(st, m, f)
    i = 0
    while i < len(m.funcs):
        emit_closure_shim(st, m.funcs[i], i)
        i += 1
    emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
    emit(st, "\t.align 8")
    emit(st, ".Ldbgtab:")
    emit(st, q(".Ldbfile"))
    emit(st, q(".Ldbg_entries"))
    emit(st, q(str(2 * len(m.funcs) + len(st.rec_line))))
    emit(st, ".Ldbg_entries:")
    fi: int = 0
    while fi < len(m.funcs):
        emit(st, q(".LdbgStart" + str(fi)))
        emit(st, q(".Lfnname" + str(fi)))
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        ri: int = 0
        while ri < len(st.rec_fn):
            if st.rec_fn[ri] == fi:
                emit(st, q(st.rec_label[ri]))
                emit(st, q(".Lfnname" + str(fi)))
                emit(st, "\t.long " + str(st.rec_line[ri]))
                emit(st, "\t.long 0")
            ri += 1
        emit(st, q(".LdbgEnd" + str(fi)))
        emit(st, "\t.quad 0")
        emit(st, "\t.long 0")
        emit(st, "\t.long 0")
        fi += 1
    emit(st, "\t.text")
    emit(st, "\t.globl main")
    emit(st, "\t.type main, @function")
    emit(st, "main:")
    emit(st, "\t.cfi_startproc")
    emit(st, "\tpushq %rbp")
    emit(st, "\t.cfi_def_cfa_offset 16")
    emit(st, "\t.cfi_offset %rbp, -16")
    emit(st, "\tmovq %rsp, %rbp")
    emit(st, "\t.cfi_def_cfa_register %rbp")
    emit(st, "\tsubq $16, %rsp")
    emit(st, "\tmovq %rdi, (%rsp)")
    emit(st, "\tmovq %rsi, 8(%rsp)")
    emit(st, "\tleaq " + ENTRY_SYM + "$roots(%rip), %rdi")
    emit(st, "\tmovq $" + str(len(m.globals)) + ", %rsi")
    emit(st, "\tmovq %rbp, %rdx")
    emit(st, "\tcall pa_gc_init")
    emit(st, "\tcall pa_rc_stats_init")
    if len(m.cls_names) == 0 and module_has_unknown_vreg(m) == 0 and module_has_big(m) == 0:
        # stage0：big 模块令 needs_dynamic_big=true → needs_unknown_index=true，
        # 入口不发 pa_disable_unknown_index（未知域探针要查存活堆索引）。
        emit(st, "\tcall pa_disable_unknown_index")
    emit(st, "\tleaq .Lstrtab(%rip), %rdi")
    emit(st, "\tmovq $" + str(len(m.strings) + len(m.bigs)) + ", %rsi")
    emit(st, "\tcall pa_register_literals")
    emit(st, "\tcall pa_static_strs_init")
    if m.has_named_classes == 1:
        emit(st, "\tleaq .Lvtnamesreg(%rip), %rdi")
        emit(st, "\tcall pa_dyn_register_meta")
    emit(st, "\tleaq .Ldbgtab(%rip), %rdi")
    emit(st, "\tcall pa_debug_register")
    emit(st, "\tmovslq (%rsp), %rdi")
    emit(st, "\tmovq 8(%rsp), %rsi")
    emit(st, "\tcall pa_sys_set_args")
    emit(st, "\taddq $16, %rsp")
    emit(st, "\tcall .Lf0")
    emit(st, "\tpopq %rbp")
    emit(st, "\t.cfi_def_cfa %rsp, 8")
    emit(st, "\tret")
    emit(st, "\t.cfi_endproc")
    emit(st, "\t.size main, .-main")
    emit_eh_tables(st)
    emit(st, "\t.section .note.GNU-stack,\"\",@progbits")
    return st.out


def main() -> int:
    args: list[str] = sys.argv
    if len(args) < 3:
        sys.stderr.write("usage: asm <ir.txt> <source.py>\n")
        return 2
    irpath: str = args[1]
    srcpath: str = args[2]
    m: Module = parse_ir(irpath)
    src: Src = parse_ir_source(srcpath)
    m.srcpath = srcpath
    m.defnames = src.names
    m.deflines = src.lines
    build_class_meta(m, src)
    while len(CLASS_TYPE_NAMES) > 0:
        CLASS_TYPE_NAMES.pop()
    i: int = 0
    while i < len(m.cls_names):
        CLASS_TYPE_NAMES.append(m.cls_names[i])
        i += 1
    if len(m.funcs) == 0:
        fail("no functions in IR")
    for f in m.funcs:
        analyze_func(m, f)
    lines: list[str] = emit_module(m)
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


sys.exit(main())
