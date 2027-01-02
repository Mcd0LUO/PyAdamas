# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def emit_dec(st: EmitState, f: Func, v: int) -> None:
    decle1: int = st.lc[0]
    st.lc[0] += 1
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    check: int = is_str_ty(f, v)
    a0: str = st.abi.arg_int[0]
    emit2(st, "movq", src_mop(f, st, v), a0)
    emit(st, "\ttestq " + a0 + ", " + a0)
    emit(st, "\tje .Ldecslow_" + asm_number(st, slow, 0))
    emit(st, "\tcmpl $0, pa_gc_phase_fast(%rip)")
    emit(st, "\tjne .Ldecslow_" + asm_number(st, slow, 0))
    rc_mem: str = rc_count_operand(a0)
    emit2(st, "movl", rc_mem, "%eax")
    if check == 1:
        emit(st, "\tcmpl $0x80000000, %eax")
        emit(st, "\tje .Ldecdone_" + asm_number(st, done, 0))
        emit(st, "\tcmpl $1, %eax")
        emit(st, "\tjle .Ldecslow_" + asm_number(st, slow, 0))
        emit(st, "\tsubl $1, %eax")
        emit2(st, "movl", "%eax", rc_mem)
        emit(st, "\tjmp .Ldecdone_" + asm_number(st, done, 0))
    else:
        emit(st, "\tsubl $1, %eax")
        emit(st, "\tjle .Ldecle1_" + asm_number(st, decle1, 0))
        emit2(st, "movl", "%eax", rc_mem)
        emit(st, "\tjmp .Ldecdone_" + asm_number(st, done, 0))
        emit(st, ".Ldecle1_" + asm_number(st, decle1, 0) + ":")
        emit(st, "jo .Ldecdone_" + asm_number(st, done, 0))
    emit(st, ".Ldecslow_" + asm_number(st, slow, 0) + ":")
    emit_machine_call(st, "pa_rc_dec_slow")
    emit(st, ".Ldecdone_" + asm_number(st, done, 0) + ":")

def gen_const_float(st: EmitState, f: Func, ins: Inst) -> None:
    # const.float: movabsq bit pattern -> %rax -> %xmm0 -> slot.
    emit1(st, "movabsq", "$" + hex64(ins.ival) + ", %rax")
    emit2(st, "movq", "%rax", "%xmm0")
    move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")

def gen_convert_f(st: EmitState, f: Func, ins: Inst) -> None:
    # Value conversion dispatched by target type (-O0).
    from_ty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    d: str = dst_mop(f, st, ins.dst)
    if ins.typ == "float":
        if is_fp_ty(from_ty) == 1:
            move_fp(st, d, src_mop(f, st, ins.uses[0]))
            return
        sa: str = src_mop(f, st, ins.uses[0])
        if len(sa) > 0 and sa[0] == "$":
            emit2(st, "movq", sa, "%rax")
            sa = "%rax"
        if from_ty == "u64":
            emit_u64_to_f64(st, sa)
        else:
            emit2(st, "cvtsi2sdq", sa, "%xmm0")
        move_fp(st, d, "%xmm0")
        return
    if is_fixed_ty_a(ins.typ) == 1:
        # Fixed-width integer target: truncate and sign/zero-extend.
        gen_convert_fixed(st, f, ins)
        return
    if ins.typ == "bool":
        gen_convert_bool(st, f, ins)
        return
    if ins.typ == "int":
        if is_fp_ty(from_ty) == 1:
            # float->int: cvttsd2siq returns INT64_MIN sentinel on NaN/overflow; branch to slow path.
            sa2: str = src_mop(f, st, ins.uses[0])
            emit2(st, "cvttsd2siq", sa2, "%rax")
            ok: int = st.lc[0]
            st.lc[0] += 1
            nanp: int = st.lc[0]
            st.lc[0] += 1
            emit1(st, "movabsq", "$0x8000000000000000, %rcx")
            emit2(st, "cmpq", "%rcx", "%rax")
            emit1(st, "jne", ".Lf2iok_" + asm_number(st, ok, 0))
            move_fp(st, "%xmm0", sa2)
            emit1(st, "cvtsi2sdq", "%rcx, %xmm1")
            emit2(st, "ucomisd", "%xmm1", "%xmm0")
            emit1(st, "jp", ".Lf2inan_" + asm_number(st, nanp, 0))
            emit1(st, "je", ".Lf2iok_" + asm_number(st, ok, 0))
            emit(st, ".Lf2inan_" + asm_number(st, nanp, 0) + ":")
            emit_machine_call(st, "pa_int_from_f64_check")
            emit(st, ".Lf2iok_" + asm_number(st, ok, 0) + ":")
            emit2(st, "movq", "%rax", d)
            return
        # bool->int passes machine word directly.
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", d)
        return
    if ins.typ == "str":
        if is_fp_ty(from_ty) == 1:
            move_fp(st, "%xmm0", src_mop(f, st, ins.uses[0]))
            emit_machine_call(st, "pa_str_from_f64")
            if d != "%rax":
                emit2(st, "movq", "%rax", d)
            return
        if from_ty == "None":
            # None -> str via pa_str_from_none.
            emit_machine_call(st, "pa_str_from_none")
            if d != "%rax":
                emit2(st, "movq", "%rax", d)
            return
        # Inline fast path for single-digit str(int) (0 <= v < 10 -> pa_char_tab['0'+v]);
        # preserve fresh_label allocation order.
        if from_ty == "bool":
            emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
            emit_machine_call(st, "pa_str_from_bool")
            if d != "%rax":
                emit2(st, "movq", "%rax", d)
            return
        if from_ty in ("int", "i32", "u64"):
            if f.plan.opt2 == 1 and from_ty == "int":
                bound: int = word_ceiling(f, st, ins.uses[0])
                if bound >= 0 and bound <= 9:
                    move_to(st, "%rax", src_mop(f, st, ins.uses[0]))
                    emit1(st, "leaq", "pa_char_tab+384(%rip), %r10")
                    move_to(st, d, "(%r10,%rax,8)")
                    return
            slow: int = st.lc[0]
            st.lc[0] += 1
            done: int = st.lc[0]
            st.lc[0] += 1
            a0: str = st.abi.arg_int[0]
            emit2(st, "movq", src_mop(f, st, ins.uses[0]), a0)
            emit2(st, "cmpq", "$10", a0)
            emit1(st, "jae", ".Li2sslow_" + asm_number(st, slow, 0))
            emit1(st, "leaq", "pa_char_tab+384(%rip), %r10")
            emit2(st, "movq", "(%r10," + a0 + ",8)", "%rax")
            emit1(st, "jmp", ".Li2sdone_" + asm_number(st, done, 0))
            emit(st, ".Li2sslow_" + asm_number(st, slow, 0) + ":")
            if from_ty == "u64":
                emit_machine_call(st, "pa_str_from_u64")
            else:
                emit_machine_call(st, "pa_str_from_i64")
            emit(st, ".Li2sdone_" + asm_number(st, done, 0) + ":")
            if d != "%rax":
                emit2(st, "movq", "%rax", d)
            return
        fail("unsupported convert " + from_ty + " to str: " + ins.text)
    fail("unsupported convert target: " + ins.text)

def gen_convert_bool(st: EmitState, f: Func, ins: Inst) -> None:
    # Bool conversion: emit_truth dispatches by source static type.
    #   emit_truth(in.a, "%al") -> movzbq %al,%rax -> movq %rax,dst.
    from_ty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    d: str = dst_mop(f, st, ins.dst)
    sa: str = src_mop(f, st, ins.uses[0])
    if is_fp_ty(from_ty) == 1:
        move_fp(st, "%xmm0", sa)
        emit1(st, "xorpd", "%xmm1, %xmm1")
        emit2(st, "ucomisd", "%xmm1", "%xmm0")
        emit1(st, "setne", "%al")
        emit1(st, "setp", "%r10b" if f.plan.opt2 == 1 else "%cl")
        emit2(st, "orb", "%r10b" if f.plan.opt2 == 1 else "%cl", "%al")
        emit2(st, "movzbq", "%al", "%rax")
        emit2(st, "movq", "%rax", d)
        return
    if is_heap_truth_ty(f, from_ty):
        emit2(st, "movq", sa, "%rax")
        emit2(st, "cmpq", "$0", "(%rax)")
        emit1(st, "setne", "%al")
        emit2(st, "movzbq", "%al", "%rax")
        emit2(st, "movq", "%rax", d)
        return
    src: str = sa
    if len(src) > 0 and src[0] == "$":
        emit2(st, "movq", sa, "%rax")
        src = "%rax"
    emit2(st, "cmpq", "$0", src)
    emit1(st, "setne", "%al")
    emit2(st, "movzbq", "%al", "%rax")
    emit2(st, "movq", "%rax", d)

def gen_un_fp(st: EmitState, f: Func, ins: Inst, sa: str, d: str) -> None:
    # Float unary ops.
    uop: int = ins.ival
    if uop == UN_NEG:
        move_fp(st, "%xmm0", sa)
        emit1(st, "movabsq", "$0x8000000000000000, %rax")
        emit2(st, "movq", "%rax", "%xmm1")
        emit2(st, "xorpd", "%xmm1", "%xmm0")
        move_fp(st, d, "%xmm0")
        return
    if uop == UN_NOT:
        # Float truthiness: NaN is true (setne + setp).
        move_fp(st, "%xmm0", sa)
        emit1(st, "xorpd", "%xmm1, %xmm1")
        emit2(st, "ucomisd", "%xmm1", "%xmm0")
        emit1(st, "setne", "%al")
        emit1(st, "setp", "%r10b" if f.plan.opt2 == 1 else "%cl")
        emit2(st, "orb", "%r10b" if f.plan.opt2 == 1 else "%cl", "%al")
        emit2(st, "xorb", "$1", "%al")
        emit2(st, "movzbq", "%al", "%rax")
        emit2(st, "movq", "%rax", d)
        return
    fail("unsupported float unop: " + ins.text)

def gen_cmp_fp(st: EmitState, f: Func, ins: Inst) -> None:
    # Float comparison: ucomisd + setcc (+ setnp to exclude NaN).
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    move_fp(st, "%xmm0", sa)
    emit2(st, "ucomisd", sb, "%xmm0")
    kind: int = ins.ival
    if kind == 0:
        emit1(st, "setb", "%al")
        emit1(st, "setnp", "%r10b" if f.plan.opt2 == 1 else "%cl")
        emit2(st, "andb", "%r10b" if f.plan.opt2 == 1 else "%cl", "%al")
    elif kind == 1:
        emit1(st, "setbe", "%al")
        emit1(st, "setnp", "%r10b" if f.plan.opt2 == 1 else "%cl")
        emit2(st, "andb", "%r10b" if f.plan.opt2 == 1 else "%cl", "%al")
    elif kind == 2:
        emit1(st, "seta", "%al")
    elif kind == 3:
        emit1(st, "setae", "%al")
    elif kind == 4:
        emit1(st, "sete", "%al")
        emit1(st, "setnp", "%r10b" if f.plan.opt2 == 1 else "%cl")
        emit2(st, "andb", "%r10b" if f.plan.opt2 == 1 else "%cl", "%al")
    else:
        emit1(st, "setne", "%al")
        emit1(st, "setp", "%r10b" if f.plan.opt2 == 1 else "%cl")
        emit2(st, "orb", "%r10b" if f.plan.opt2 == 1 else "%cl", "%al")
    emit2(st, "movzbq", "%al", "%rax")
    emit2(st, "movq", "%rax", d)

def gen_cmp_branch_fp(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    # Float compare+branch (-O0, no fallthrough elision).
    comment(st, ins.text + " -> " + br.text)
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    kind: int = ins.ival
    jcc: str = "je"
    inv: str = "jne"
    ordered: int = 1
    swap: bool = False
    if kind == 0:
        swap = True
        jcc = "ja"
        inv = "jbe"
        ordered = 0
    elif kind == 1:
        swap = True
        jcc = "jae"
        inv = "jb"
        ordered = 0
    elif kind == 2:
        jcc = "ja"
        inv = "jbe"
        ordered = 0
    elif kind == 3:
        jcc = "jae"
        inv = "jb"
        ordered = 0
    elif kind == 4:
        jcc = "je"
        inv = "jne"
        ordered = 1
    else:
        jcc = "jne"
        inv = "je"
        ordered = 0
    if swap:
        t: str = sa
        sa = sb
        sb = t
    if len(sa) > 4 and sa[0:4] == "%xmm":
        emit2(st, "ucomisd", sb, sa)
    else:
        move_fp(st, "%xmm0", sa)
        emit2(st, "ucomisd", sb, "%xmm0")
    # -O2 float compare+branch fallthrough elision.
    o2_emit_cmp_branch_fp_tail(st, f, br, kind, jcc, inv, ordered)

def gen_const(st: EmitState, f: Func, ins: Inst, mnemonic: str) -> None:
    d: str = dst_mop(f, st, ins.dst)
    if ins.op == "const.none":
        move_to(st, d, "$0")
        # None uses tag NONE(6) when type_tags is enabled, else INT(1).
        if f.types.tagged == 1:
            emit_tag_imm(st, f, ins.dst, 6)
        else:
            emit_tag_imm(st, f, ins.dst, 1)
        return
    v: int = ins.ival
    # Emit tag before payload; bool constants use BOOL(7) under type_tags.
    t: int = 1
    if f.types.tagged == 1 and ins.dst >= 0 and ins.dst < len(f.vtypes):
        if f.vtypes[ins.dst] == "bool":
            t = 7
    emit_tag_imm(st, f, ins.dst, t)
    if mnemonic == "movq":
        move_to(st, d, "$" + str(v))
    else:
        emit1(st, mnemonic, "$" + hex64(v) + ", %rax")
        move_to(st, d, "%rax")

def gen_const_big(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # const.big: immortal static object loaded via leaq (%rip).
    if ins.sidx >= len(m.bigs):
        fail("const.big without big literal pool (asm IR mode; use --canonical)")
    emit2(st, "leaq", ".Lbig" + str(ins.sidx) + "(%rip)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_load_slot(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # Unknown slots cannot use aliasing (would drop tag); copy both payload and tag.
    if slot_tagged(f, ins.sidx):
        move_to(st, dst_mop(f, st, ins.dst), slot_mop(f, ins.sidx))
        if vreg_tagged(f, ins.dst) == 1:
            move_to(st, tag_mem(f, ins.dst), slot_tag_mem(f, ins.sidx))
        else:
            emit_tag_imm(st, f, ins.dst, 0)
        return
    # Parameter entry ABI register pinning.
    if pin_load_slot(st, f, ins):
        return
    sop: str = slot_mop(f, ins.sidx)
    if st.dst_loc == "" and ins.dst >= 0 and f.use_count[ins.dst] == 1 and f.cross_block[ins.dst] == 0:
        # At -O0 only promoted register slots alias single uses; -O2 also allows memory slots.
        ok_alias: bool = False
        if f.slot_reg[ins.sidx] != "":
            ok_alias = True
        elif m.plan.opt2 == 1:
            ok_alias = True
        if ok_alias:
            if slot_alias_ok(st, f, ins):
                st.alias[ins.dst] = sop
                st.alias_gen[ins.dst] = st.gen
                st.alias_set.append(ins.dst)
                return
    move_to(st, dst_mop(f, st, ins.dst), sop)

def gen_store_slot(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    move_to(st, slot_mop(f, ins.sidx), src_mop(f, st, ins.uses[0]))
    # Write tag word alongside payload for unknown slots.
    if slot_tagged(f, ins.sidx):
        move_to(st, slot_tag_mem(f, ins.sidx), tag_src(f, ins.uses[0]))

def gen_slot_addr(st: EmitState, f: Func, ins: Inst) -> None:
    # SlotAddr: leaq stack slot address -> dst (disables register promotion).
    emit2(st, "leaq", slot_mop(f, ins.sidx), "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

# Constant-divisor strength reduction (power-of-two shift/mask, mulhi, 65-bit magic).
#
# Simulate unsigned __int128 with 16-bit limbs and 128-bit long division.
def hex64_16(v: int) -> str:
    s: str = hex64(v)[2:]
    while len(s) < 16:
        s = "0" + s
    return "0x" + s

def imm_parse(s: str) -> list[int]:
    # Return [ok, value]; only int32 constants encode as immediates.
    if len(s) < 2 or s[0] != "$":
        return [0, 0]
    neg: bool = False
    i: int = 1
    if s[i] == "-":
        neg = True
        i += 1
    v: int = 0
    while i < len(s):
        c: str = s[i]
        if c < "0" or c > "9":
            return [0, 0]
        v = v * 10 + (ord(c) - 48)
        i += 1
    if neg:
        v = 0 - v
    return [1, v]

def pow2_log2_i(k: int) -> int:
    if k < 2:
        return -1
    p: int = 1
    n: int = 0
    while p < k and n < 62:
        p = p * 2
        n += 1
    if p == k:
        return n
    return -1

def emit_imm_i(st: EmitState, mn: str, v: int, reg: str) -> None:
    emit2(st, mn, "$" + str(v), reg)

def u64_lt(a: int, b: int) -> int:
    # Unsigned comparison on i64 two's-complement bit patterns.
    if a < 0:
        if b < 0:
            if a < b:
                return 1
            return 0
        return 0
    if b < 0:
        return 1
    if a < b:
        return 1
    return 0

def u64_ge(a: int, b: int) -> int:
    return 1 - u64_lt(a, b)

def mulh64(a: int, b: int) -> int:
    # High 64 bits of unsigned 64x64 multiply using 16-bit limbs.
    al: list[int] = [a & 0xFFFF, (a >> 16) & 0xFFFF, (a >> 32) & 0xFFFF, (a >> 48) & 0xFFFF]
    bl: list[int] = [b & 0xFFFF, (b >> 16) & 0xFFFF, (b >> 32) & 0xFFFF, (b >> 48) & 0xFFFF]
    r: list[int] = [0, 0, 0, 0, 0, 0, 0, 0]
    i: int = 0
    while i < 4:
        j: int = 0
        while j < 4:
            r[i + j] += al[i] * bl[j]
            j += 1
        i += 1
    carry: int = 0
    i = 0
    while i < 8:
        v: int = r[i] + carry
        r[i] = v & 0xFFFF
        carry = v >> 16
        i += 1
    return r[4] | (r[5] << 16) | (r[6] << 32) | (r[7] << 48)

def udiv128_small(hi: int, lo: int, d: int) -> list[int]:
    # 128-bit unsigned divide by small divisor (d < 2^31); returns [q_hi, q_lo, rem].
    q_hi: int = 0
    q_lo: int = 0
    rem: int = 0
    bit: int = 127
    while bit >= 0:
        rem = rem * 2
        if bit >= 64:
            rem += (hi >> (bit - 64)) & 1
        else:
            rem += (lo >> bit) & 1
        if rem >= d:
            rem -= d
            if bit >= 64:
                q_hi = q_hi | (1 << (bit - 64))
            else:
                q_lo = q_lo | (1 << bit)
        bit -= 1
    return [q_hi, q_lo, rem]

def udiv_magic(d: int) -> list[int]:
    # 65-bit magic: [ok, m', L] such that (mulhu(x, m') + x) >> L == x / d.
    L: int = 0
    while L < 62 and (1 << L) < d:
        L += 1
    qr: list[int] = udiv128_small(1 << L, 0, d)
    m_hi: int = qr[0]
    m_lo: int = qr[1] + 1
    if m_lo == 0:
        m_hi += 1
    # Requires 2^64 < m < 2^65.
    if m_hi != 1 or m_lo == 0:
        return [0, 0, 0]
    return [1, m_lo, L]

def udiv_magic_mulhi(d: int) -> list[int]:
    # Single mulhi magic: [ok, m, s] such that mulhi(x, m) >> s == x / d (x < 2^63).
    L: int = 0
    while L < 64:
        p_hi: int = 1 << L
        qr: list[int] = udiv128_small(p_hi, 0, d)
        m_hi: int = qr[0]
        m_lo: int = qr[1]
        if qr[2] != 0:
            m_lo += 1
            if m_lo == 0:
                m_hi += 1
        if m_hi != 0:
            L += 64
            break
        # e = m*d - p (m < 2^64; e < d fits in low 64 bits).
        prod_hi: int = mulh64(m_lo, d)
        e: int = mul64(m_lo, d)
        if prod_hi != p_hi:
            L += 1
            continue
        # qmax * e < 2^63 (e < d), so signed multiply is safe.
        qmax: int = (9223372036854775807 - (d - 1)) // d
        t1: int = qmax * e
        h2: int = mulh64(d - 1, m_lo)
        l2: int = mul64(d - 1, m_lo)
        s_lo: int = l2 + t1
        s_hi: int = h2
        if l2 < 0 and t1 < 0:
            s_hi += 1
        elif (l2 < 0) != (t1 < 0):
            if s_lo >= 0:
                s_hi += 1
        if u64_ge(s_hi, p_hi) == 1:
            L += 1
            continue
        return [1, m_lo, L]
    return [0, 0, 0]

def emit_ro_const64(st: EmitState, v: int) -> str:
    # Shares the fresh_label counter for .rodata 64-bit constant labels.
    lab: str = ".Ldivm_" + asm_number(st, st.lc[0], 0)
    st.lc[0] += 1
    abi_ro_section_begin(st)
    emit(st, "\t.align 8")
    emit(st, lab + ":")
    emit(st, "\t.quad " + hex64_16(v))
    abi_ro_section_end(st)
    return lab

def gen_div_const_emit(st: EmitState, d: int, mode: int, a_nn: int) -> None:
    ad: int = d
    if ad < 0:
        ad = 0 - ad
    pl: int = pow2_log2_i(ad)
    mp: int = 0
    L: int = 0
    ok: int = 0
    if pl >= 0:
        L = pl
        ok = 1
    else:
        mg: list[int] = udiv_magic(ad)
        ok = mg[0]
        mp = mg[1]
        L = mg[2]
    if ok == 0:
        fail("div_const: no magic for constant divisor " + str(d))
    if a_nn == 1 and d > 0:
        if pl >= 0:
            emit2(st, "movq", "%r9", "%rax")
            if mode == DIV_MODE_MOD:
                if pl > 0:
                    emit_imm_i(st, "andq", ad - 1, "%rax")
            elif pl > 0:
                emit_imm_i(st, "shrq", pl, "%rax")
            return
        emit2(st, "movq", "%r9", "%r11")
        lab: str = emit_ro_const64(st, mp)
        emit1(st, "mulq", lab + "(%rip)")
        emit2(st, "addq", "%r11", "%rdx")
        emit_imm_i(st, "shrq", L, "%rdx")
        if mode != DIV_MODE_MOD:
            emit2(st, "movq", "%rdx", "%rax")
            return
        emit2(st, "movq", "%rdx", "%rcx")
        emit_imm_i(st, "imulq", d, "%rcx")
        emit2(st, "movq", "%r9", "%rax")
        emit2(st, "subq", "%rcx", "%rax")
        return
    if pl >= 0:
        emit2(st, "movq", "%r9", "%rax")
        if pl > 0:
            emit2(st, "movq", "%rax", "%rcx")
            emit_imm_i(st, "sarq", 63, "%rcx")
            emit_imm_i(st, "andq", ad - 1, "%rcx")
            emit2(st, "addq", "%rcx", "%rax")
            emit_imm_i(st, "sarq", pl, "%rax")
    else:
        emit2(st, "movq", "%r9", "%r8")
        emit_imm_i(st, "sarq", 63, "%r8")
        emit2(st, "movq", "%r9", "%rax")
        emit2(st, "xorq", "%r8", "%rax")
        emit2(st, "subq", "%r8", "%rax")
        emit2(st, "movq", "%rax", "%r11")
        lab2: str = emit_ro_const64(st, mp)
        emit1(st, "mulq", lab2 + "(%rip)")
        emit2(st, "addq", "%r11", "%rdx")
        emit_imm_i(st, "shrq", L, "%rdx")
        emit2(st, "movq", "%rdx", "%rax")
        emit2(st, "xorq", "%r8", "%rax")
        emit2(st, "subq", "%r8", "%rax")
    if d < 0:
        emit1(st, "negq", "%rax")
    if mode == DIV_MODE_TRUNC:
        return
    emit2(st, "movq", "%rax", "%rcx")
    emit_imm_i(st, "imulq", d, "%rcx")
    emit2(st, "movq", "%r9", "%rdx")
    emit2(st, "subq", "%rcx", "%rdx")
    done: str = fresh_label(st, "dcdiv")
    emit2(st, "testq", "%rdx", "%rdx")
    if d > 0:
        emit1(st, "jns", done)
    else:
        emit1(st, "jle", done)
    if mode == DIV_MODE_FLOOR:
        emit1(st, "decq", "%rax")
        emit(st, done + ":")
        return
    emit_imm_i(st, "addq", d, "%rdx")
    emit(st, done + ":")
    emit2(st, "movq", "%rdx", "%rax")

def gen_div_const(st: EmitState, f: Func, ins: Inst, mode: int, sa: str, sb: str) -> int:
    # Return 1 if emitted in %rax, 0 to fall back to idivq.
    sv: list[int] = imm_parse(sb)
    if sv[0] == 0:
        # Also handle materialized ConstInt vregs (e.g. 2^31) so `% 2147483648` lowers to AND.
        if len(ins.uses) < 2:
            return 0
        bv: int = ins.uses[1]
        if bv < 0 or bv >= len(f.cdef_val) or bv >= len(f.cdef_known) or f.cdef_known[bv] == 0:
            return 0
        d: int = f.cdef_val[bv]
    else:
        d: int = sv[1]
    if d == 0 or d == -1 or d == -9223372036854775807 - 1:
        return 0
    if d < -2147483648 or d > 2147483647:
        # Allow wide constants only for positive powers of two up to 2^31 (mask d-1 fits imm32).
        if not (d > 0 and d <= 2147483648 and (d & (d - 1)) == 0):
            return 0
    if mode == DIV_MODE_MOD and d == 1:
        emit2(st, "xorq", "%rax", "%rax")
        return 1
    if d == 1:
        return 1
    if d > 0 and (d & (d - 1)) == 0:
        pl: int = pow2_log2_i(d)
        if mode == DIV_MODE_MOD:
            emit_imm_i(st, "andq", d - 1, "%rax")
        else:
            emit_imm_i(st, "sarq", pl, "%rax")
        return 1
    a_nn: int = 0
    if ins.uses[0] < len(f.nn):
        a_nn = f.nn[ins.uses[0]]
    if a_nn == 1 and d > 0:
        mg: list[int] = udiv_magic_mulhi(d)
        if mg[0] == 1:
            return emit_nn_mulhi(st, mode, sa, d, mg)
    emit2(st, "movq", sa, "%r9")
    gen_div_const_emit(st, d, mode, a_nn)
    return 1

def gen_div(st: EmitState, f: Func, ins: Inst, mode: int) -> None:
    # Signed integer division/modulo via gen_floordiv/gen_mod.
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    if sa != "%rax":
        emit2(st, "movq", sa, "%rax")
    if gen_div_const(st, f, ins, mode, sa, sb) == 1:
        move_to(st, d, "%rax")
        return
    tag: str = "fdiv"
    if mode == DIV_MODE_MOD:
        tag = "mod"
    done: str = fresh_label(st, tag)
    emit2(st, "movq", sb, "%rcx")
    # Guard against division by zero and INT64_MIN / -1 overflow.
    ok: str = fresh_label(st, "divok")
    ok2: str = fresh_label(st, "divok2")
    emit2(st, "testq", "%rcx", "%rcx")
    emit1(st, "jne", ok)
    emit_machine_call(st, "pa_panic_div0")
    emit(st, ok + ":")
    emit2(st, "cmpq", "$-1", "%rcx")
    emit1(st, "jne", ok2)
    emit1(st, "movabsq", "$0x8000000000000000, %r8")
    emit2(st, "cmpq", "%r8", "%rax")
    emit1(st, "jne", ok2)
    if mode == DIV_MODE_MOD and f.plan.policy.numeric_protocol:
        # MIN % -1 is zero even though the quotient would overflow.
        emit2(st, "xorq", "%rdx", "%rdx")
        emit1(st, "jmp", done)
    else:
        emit_machine_call(st, "pa_panic_overflow")
    emit(st, ok2 + ":")
    emit(st, "\tcqto")
    emit1(st, "idivq", "%rcx")
    emit2(st, "testq", "%rdx", "%rdx")
    emit1(st, "je", done)
    emit2(st, "movq", "%rdx", "%r8")
    emit2(st, "xorq", "%rcx", "%r8")
    emit1(st, "jns", done)
    if mode == DIV_MODE_FLOOR:
        emit1(st, "decq", "%rax")
    else:
        emit2(st, "addq", "%rcx", "%rdx")
    emit(st, done + ":")
    if mode == DIV_MODE_MOD:
        emit2(st, "movq", "%rdx", "%rax")
    move_to(st, d, "%rax")

def bin_mnem(bop: int) -> str:
    if bop == BIN_SUB:
        return "subq"
    if bop == BIN_MUL:
        return "imulq"
    if bop == BIN_BITAND:
        return "andq"
    if bop == BIN_BITOR:
        return "orq"
    if bop == BIN_BITXOR:
        return "xorq"
    return "addq"

def gen_udiv64(st: EmitState, f: Func, ins: Inst) -> None:
    # u64 division: divq matches truncating division; only divide-by-zero guard needed.
    # Still consume the second fresh_label to preserve label numbering.
    sb: str = src_mop(f, st, ins.uses[1])
    emit2(st, "movq", sb, "%rcx")
    ok: str = fresh_label(st, "divok")
    fresh_label(st, "divok2")
    emit2(st, "testq", "%rcx", "%rcx")
    emit1(st, "jne", ok)
    emit_machine_call(st, "pa_panic_div0")
    emit(st, ok + ":")
    emit1(st, "xorq", "%rdx, %rdx")
    emit1(st, "divq", "%rcx")

def gen_bin_u64(st: EmitState, f: Func, ins: Inst, bop: int) -> None:
    # u64 binary ops: power-of-two shift/mask, divq for Div/FloorDiv, %rdx for Mod.
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    if sa != "%rax":
        emit2(st, "movq", sa, "%rax")
    sv: list[int] = imm_parse(sb)
    cdiv: int = 0
    pow2_const: bool = False
    if sv[0] == 1:
        cdiv = sv[1]
        if cdiv > 1 and (cdiv & (cdiv - 1)) == 0:
            pow2_const = True
    if bop == BIN_ADD:
        emit2(st, "addq", sb, "%rax")
    elif bop == BIN_SUB:
        emit2(st, "subq", sb, "%rax")
    elif bop == BIN_MUL:
        emit2(st, "imulq", sb, "%rax")
    elif bop == BIN_BITAND:
        emit2(st, "andq", sb, "%rax")
    elif bop == BIN_BITOR:
        emit2(st, "orq", sb, "%rax")
    elif bop == BIN_BITXOR:
        emit2(st, "xorq", sb, "%rax")
    elif bop == BIN_SHL or bop == BIN_SHR:
        smn: str = "shlq" if bop == BIN_SHL else "shrq"
        if sv[0] == 1 and sv[1] >= 0 and sv[1] < 64:
            emit_imm_i(st, smn, sv[1], "%rax")
        else:
            emit2(st, "movq", sb, "%rcx")
            emit2(st, smn, "%cl", "%rax")
    elif bop == BIN_DIV or bop == BIN_FLOORDIV:
        if pow2_const:
            emit_imm_i(st, "shrq", pow2_log2_i(cdiv), "%rax")
        elif not (sv[0] == 1 and cdiv > 1 and emit_udiv64_const(st, bop, cdiv) == 1):
            gen_udiv64(st, f, ins)
    elif bop == BIN_MOD:
        if pow2_const:
            emit_imm_i(st, "andq", cdiv - 1, "%rax")
        elif not (sv[0] == 1 and cdiv > 1 and emit_udiv64_const(st, bop, cdiv) == 1):
            gen_udiv64(st, f, ins)
            emit2(st, "movq", "%rdx", "%rax")
    elif bop == BIN_POW:
        emit2(st, "movq", sa, st.abi.arg_int[0])
        emit2(st, "movq", sb, st.abi.arg_int[1])
        emit_machine_call(st, "pa_pow_i64")
    else:
        fail("unsupported u64 binop: " + ins.text)
    move_to(st, d, "%rax")

def gen_bin(st: EmitState, f: Func, ins: Inst, selected: str) -> None:
    bop: int = ins.ival
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    if ins.typ == "float":
        if sa.startswith("$"):
            fail("float binop with immediate operand: " + ins.text)
        if bop == BIN_ADD or bop == BIN_SUB or bop == BIN_MUL or bop == BIN_DIV:
            mn: str = selected
            # -O2 fast path: load lhs into destination xmm register and operate in place.
            if o2_fp_bin_inplace(st, f, d, sa, sb, mn):
                return
            move_fp(st, "%xmm0", sa)
            emit2(st, mn, sb, "%xmm0")
            move_fp(st, d, "%xmm0")
            return
        if bop == BIN_FLOORDIV:
            move_fp(st, "%xmm0", sa)
            emit2(st, "divsd", sb, "%xmm0")
            emit_machine_call(st, "floor")
            move_fp(st, d, "%xmm0")
            return
        if bop == BIN_MOD:
            move_fp(st, "%xmm0", sa)
            emit2(st, "movsd", sb, "%xmm1")
            emit_machine_call(st, "fmod")
            emit2(st, "movsd", sb, "%xmm1")
            emit1(st, "xorpd", "%xmm2, %xmm2")
            emit2(st, "ucomisd", "%xmm2", "%xmm0")
            done: int = st.lc[0]
            st.lc[0] += 1
            nz: int = st.lc[0]
            st.lc[0] += 1
            emit1(st, "jp", ".Lfmod_" + asm_number(st, done, 0))
            emit1(st, "jne", ".Lfmodnz_" + asm_number(st, nz, 0))
            emit2(st, "movq", "%xmm1", "%rdx")
            emit1(st, "movabsq", "$0x8000000000000000, %rax")
            emit2(st, "andq", "%rdx", "%rax")
            emit2(st, "movq", "%rax", "%xmm0")
            emit1(st, "jmp", ".Lfmod_" + asm_number(st, done, 0))
            emit(st, ".Lfmodnz_" + asm_number(st, nz, 0) + ":")
            emit2(st, "movq", "%xmm0", "%rax")
            emit2(st, "movq", "%xmm1", "%rdx")
            emit2(st, "xorq", "%rdx", "%rax")
            emit1(st, "jns", ".Lfmod_" + asm_number(st, done, 0))
            emit2(st, "addsd", "%xmm1", "%xmm0")
            emit(st, ".Lfmod_" + asm_number(st, done, 0) + ":")
            move_fp(st, d, "%xmm0")
            return
        if bop == BIN_POW:
            move_fp(st, "%xmm0", sa)
            emit2(st, "movsd", sb, "%xmm1")
            emit_machine_call(st, "pow")
            move_fp(st, d, "%xmm0")
            return
        fail("unsupported float binop: " + ins.text)
        return
    if ins.typ == "str" or ins.typ == "bytes":
        # String concatenation via pa_str_concat.
        if bop != BIN_ADD:
            fail("unsupported string operator: " + ins.text)
        emit2(st, "movq", sa, st.abi.arg_int[0])
        emit2(st, "movq", sb, st.abi.arg_int[1])
        emit_machine_call(st, "pa_str_concat")
        move_to(st, d, "%rax")
        return
    if ins.typ == "u64":
        gen_bin_u64(st, f, ins, bop)
        return
    if is_fixed_ty_a(ins.typ) == 1:
        # Fixed-width integers narrower than 64 bits normalize after arithmetic.
        gen_bin_fixed(st, f, ins, bop)
        return
    if bop == BIN_FLOORDIV or bop == BIN_MOD:
        if o2_int_inplace_div(st, f, d, sa, sb, bop):
            return
        mode: int = DIV_MODE_FLOOR
        if bop == BIN_MOD:
            mode = DIV_MODE_MOD
        gen_div(st, f, ins, mode)
        return
    if bop == BIN_SHL or bop == BIN_SHR:
        mn2: str = "shlq"
        if bop == BIN_SHR:
            mn2 = "sarq"
        if len(d) > 0 and d[0] == "%" and sa == d:
            emit2(st, "movq", sb, "%rcx")
            emit2(st, mn2, "%cl", d)
            return
        if sa != "%rax":
            emit2(st, "movq", sa, "%rax")
        emit2(st, "movq", sb, "%rcx")
        emit2(st, mn2, "%cl", "%rax")
        move_to(st, d, "%rax")
        return
    if bop == BIN_POW:
        if sa != "%rax":
            emit2(st, "movq", sa, "%rax")
        emit2(st, "movq", sa, st.abi.arg_int[0])
        emit2(st, "movq", sb, st.abi.arg_int[1])
        emit_machine_call(st, "pa_pow_i64")
        move_to(st, d, "%rax")
        return
    mn: str = selected
    if len(d) > 0 and d[0] == "%" and sa == d:
        emit2(st, mn, sb, d)
        return
    if o2_commutative_swap(st, f, d, sa, sb, bop, mn):
        return
    if sa != "%rax":
        emit2(st, "movq", sa, "%rax")
    emit2(st, mn, sb, "%rax")
    move_to(st, d, "%rax")

def gen_un(st: EmitState, f: Func, ins: Inst) -> None:
    uop: int = ins.ival
    sa: str = src_mop(f, st, ins.uses[0])
    d: str = dst_mop(f, st, ins.dst)
    oty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if is_fp_ty(oty) == 1:
        gen_un_fp(st, f, ins, sa, d)
        return
    if uop == UN_NOT:
        if is_heap_truth_ty(f, oty):
            gen_un_not_heap(st, f, ins)
            return
        # Bool/int truthiness: cmpq $0, src; setne %al.
        src: str = sa
        if len(sa) > 0 and sa[0] == "$":
            emit2(st, "movq", sa, "%rax")
            src = "%rax"
        emit2(st, "cmpq", "$0", src)
        emit1(st, "setne", "%al")
        emit2(st, "xorb", "$1", "%al")
        emit2(st, "movzbq", "%al", "%rax")
        emit2(st, "movq", "%rax", d)
        return
    if sa != "%rax":
        emit2(st, "movq", sa, "%rax")
    if uop == UN_NEG:
        emit1(st, "negq", "%rax")
    elif uop == UN_BITNOT:
        emit1(st, "notq", "%rax")
    # Wrap fixed-width -/~ results to width.
    if is_fixed_ty_a(ins.typ) == 1 and (uop == UN_NEG or uop == UN_BITNOT):
        norm_fixed_rax(st, ins.typ)
    move_to(st, d, "%rax")

def cmp_compare(st: EmitState, f: Func, ins: Inst) -> None:
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    if is_mem(sa) and is_mem(sb):
        emit2(st, "movq", sa, "%rax")
        emit2(st, "cmpq", sb, "%rax")
    elif is_mem(sa) or sa[0] == "%":
        emit2(st, "cmpq", sb, sa)
    else:
        emit2(st, "movq", sa, "%rax")
        emit2(st, "cmpq", sb, "%rax")

# Str/bytes comparison and <=8-byte constant specialization.
def cmp_strconst_operand(f: Func, ins: Inst) -> list[int]:
    # Return [x_vreg, c_vreg, byte_len] for Eq/Ne with a <=8-byte literal, else [].
    if ins.ival != 4 and ins.ival != 5:
        return []
    ib: int = -1
    ia: int = -1
    if ins.uses[1] < len(f.cstr_len) and machine_unique_def(f, ins.uses[1]):
        ib = f.cstr_len[ins.uses[1]]
    if ins.uses[0] < len(f.cstr_len) and machine_unique_def(f, ins.uses[0]):
        ia = f.cstr_len[ins.uses[0]]
    x: int = -1
    c: int = -1
    n: int = -1
    if ib >= 0:
        x = ins.uses[0]
        c = ins.uses[1]
        n = ib
    elif ia >= 0:
        x = ins.uses[1]
        c = ins.uses[0]
        n = ia
    else:
        return []
    if n > 8:
        return []
    r: list[int] = []
    r.append(x)
    r.append(c)
    r.append(n)
    return r

def emit_str_order(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), st.abi.arg_int[1])
    emit_machine_call(st, "pa_str_cmp")
    emit2(st, "cmpq", "$0", "%rax")
    emit1(st, CMP_SETCC[ins.ival], "%al")
    emit2(st, "movzbq", "%al", "%rax")


def gen_cmp_str(st: EmitState, f: Func, ins: Inst) -> None:
    # str/bytes Eq/Ne: pointer-equality fast path, <=8-byte literal fast path, or pa_str_eq.
    eq: bool = False
    if ins.ival == 4:
        eq = True
    d: str = dst_mop(f, st, ins.dst)
    a0: str = st.abi.arg_int[0]
    a1: str = st.abi.arg_int[1]
    if ins.ival == 4 or ins.ival == 5:
        same: str = fresh_label(st, "streq")
        done: str = fresh_label(st, "streqd")
        sc: list[int] = cmp_strconst_operand(f, ins)
        if len(sc) == 3:
            n: int = sc[2]
            data: list[int] = u_utf8(f.cstr_txt[sc[1]])
            sc_done: str = fresh_label(st, "scdone")
            if st.canonical_serialization:
                # Legacy canonical serializer keeps the pa_str_eq fallback.
                sc_slow: str = fresh_label(st, "scslow")
                sc_ne0: str = fresh_label(st, "scne")
                emit2(st, "movq", src_mop(f, st, sc[0]), a0)
                emit2(st, "cmpq", "$" + str(n), "8(" + a0 + ")")
                emit1(st, "jne", sc_slow)
                if n > 0:
                    emit2(st, "movq", "24(" + a0 + ")", "%r10")
                    k0: int = 0
                    while k0 + 1 < n:
                        emit2(st, "cmpb", "$" + str(data[k0]), str(k0) + "(%r10)")
                        emit1(st, "jne", sc_ne0)
                        k0 += 1
                    emit2(st, "cmpb", "$" + str(data[n - 1]), str(n - 1) + "(%r10)")
                    if eq:
                        emit1(st, "sete", "%al")
                    else:
                        emit1(st, "setne", "%al")
                    emit2(st, "movzbq", "%al", "%rax")
                    emit1(st, "jmp", sc_done)
                    emit(st, sc_ne0 + ":")
                    if eq:
                        emit2(st, "movq", "$0", "%rax")
                    else:
                        emit2(st, "movq", "$1", "%rax")
                    emit1(st, "jmp", sc_done)
                else:
                    if eq:
                        emit2(st, "movq", "$1", "%rax")
                    else:
                        emit2(st, "movq", "$0", "%rax")
                    emit1(st, "jmp", sc_done)
                emit(st, sc_slow + ":")
                emit2(st, "movq", src_mop(f, st, sc[1]), a1)
                emit_machine_call(st, "pa_str_eq")
                if not eq:
                    emit2(st, "xorq", "$1", "%rax")
                emit(st, sc_done + ":")
                emit2(st, "movq", "%rax", d)
                return
            sc_ne: str = fresh_label(st, "scne")
            emit2(st, "movq", src_mop(f, st, sc[0]), a0)
            emit2(st, "cmpq", "$" + str(n), "8(" + a0 + ")")
            emit1(st, "jne", sc_ne)
            if n > 0:
                emit2(st, "movq", "24(" + a0 + ")", "%r10")
                k: int = 0
                while k + 1 < n:
                    emit2(st, "cmpb", "$" + str(data[k]), str(k) + "(%r10)")
                    emit1(st, "jne", sc_ne)
                    k += 1
                emit2(st, "cmpb", "$" + str(data[n - 1]), str(n - 1) + "(%r10)")
                if eq:
                    emit1(st, "sete", "%al")
                else:
                    emit1(st, "setne", "%al")
                emit2(st, "movzbq", "%al", "%rax")
                emit1(st, "jmp", sc_done)
            else:
                if eq:
                    emit2(st, "movq", "$1", "%rax")
                else:
                    emit2(st, "movq", "$0", "%rax")
                emit1(st, "jmp", sc_done)
            emit(st, sc_ne + ":")
            if eq:
                emit2(st, "movq", "$0", "%rax")
            else:
                emit2(st, "movq", "$1", "%rax")
            emit1(st, "jmp", sc_done)
            emit(st, sc_done + ":")
            emit2(st, "movq", "%rax", d)
            return
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), a0)
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), a1)
        emit2(st, "cmpq", a1, a0)
        emit1(st, "je", same)
        slow: str = fresh_label(st, "strslow")
        emit2(st, "cmpq", "$1", "8(" + a0 + ")")
        emit1(st, "jne", slow)
        emit2(st, "cmpq", "$1", "8(" + a1 + ")")
        emit1(st, "jne", slow)
        emit2(st, "movq", "24(" + a0 + ")", "%r10")
        emit2(st, "movq", "24(" + a1 + ")", "%r11")
        emit1(st, "movzbq", "(%r10), %rax")
        emit1(st, "cmpb", "(%r11), %al")
        emit1(st, "je", same)
        if eq:
            emit2(st, "movq", "$0", "%rax")
        else:
            emit2(st, "movq", "$1", "%rax")
        emit1(st, "jmp", done)
        emit(st, slow + ":")
        emit_machine_call(st, "pa_str_eq")
        if not eq:
            emit2(st, "xorq", "$1", "%rax")
        emit1(st, "jmp", done)
        emit(st, same + ":")
        if eq:
            emit2(st, "movq", "$1", "%rax")
        else:
            emit2(st, "movq", "$0", "%rax")
        emit(st, done + ":")
        emit2(st, "movq", "%rax", d)
        return
    emit_str_order(st, f, ins)
    emit2(st, "movq", "%rax", d)

def can_fuse_branch_f(f: Func, ins: Inst) -> bool:
    # Only Eq/Ne with a <=8-byte literal may fuse with a branch (ordering cannot fuse).
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if aty in ("str", "bytes"):
        if ins.ival != 4 and ins.ival != 5:
            return False
        return len(cmp_strconst_operand(f, ins)) == 3
    return True

def gen_cmp_branch_str(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    # Compare length and literal bytes inline; unequal lengths go straight to the unequal edge.
    eq: int = 0
    if ins.ival == 4:
        eq = 1
    a0: str = st.abi.arg_int[0]
    a1: str = st.abi.arg_int[1]
    tgt_t: str = block_label(f.idx, br.tgt)
    tgt_f: str = block_label(f.idx, br.tgt2)
    sc: list[int] = cmp_strconst_operand(f, ins)
    if len(sc) != 3:
        # Unreachable fallback when can_fuse_branch guards properly; emit full pa_str_eq.
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), a0)
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), a1)
        emit_machine_call(st, "pa_str_eq")
        emit2(st, "testq", "%rax", "%rax")
        emit1(st, "jne" if eq == 1 else "je", tgt_t)
        emit1(st, "jmp", tgt_f)
        return
    n: int = sc[2]
    data: list[int] = u_utf8(f.cstr_txt[sc[1]])
    ne_tgt: str = tgt_f
    if eq == 0:
        ne_tgt = tgt_t
    eq_tgt: str = tgt_t
    if eq == 0:
        eq_tgt = tgt_f
    # Reuse x directly when already in a register; reload into da on the slow path.
    xm: str = src_mop(f, st, sc[0])
    xb: str = a0
    if len(xm) > 1 and xm[0] == "%" and not xm.startswith("%xmm"):
        xb = xm
    else:
        emit2(st, "movq", xm, a0)
    if st.canonical_serialization:
        # Legacy canonical serializer keeps the pa_str_eq fallback on length mismatch.
        slow: str = fresh_label(st, "scbslow")
        emit2(st, "cmpq", "$" + str(n), "8(" + xb + ")")
        emit1(st, "jne", slow)
        if n > 0:
            emit2(st, "movq", "24(" + xb + ")", "%r10")
            k0: int = 0
            while k0 < n:
                emit2(st, "cmpb", "$" + str(data[k0]), str(k0) + "(%r10)")
                emit1(st, "jne", ne_tgt)
                k0 += 1
        emit1(st, "jmp", eq_tgt)
        emit(st, slow + ":")
        if xb != a0:
            emit2(st, "movq", xb, a0)
        emit2(st, "movq", src_mop(f, st, sc[1]), a1)
        emit_machine_call(st, "pa_str_eq")
        emit2(st, "testq", "%rax", "%rax")
        o2_emit_str_slow_branch(st, f, br, eq)
        return
    emit2(st, "cmpq", "$" + str(n), "8(" + xb + ")")
    emit1(st, "jne", ne_tgt)
    if n > 0:
        emit2(st, "movq", "24(" + xb + ")", "%r10")
        k: int = 0
        while k < n:
            emit2(st, "cmpb", "$" + str(data[k]), str(k) + "(%r10)")
            emit1(st, "jne", ne_tgt)
            k += 1
    emit1(st, "jmp", eq_tgt)

def gen_cmp_branch_strorder(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    # Ordering fallback: pa_str_cmp + setcc.
    comment(st, ins.text + " -> " + br.text + " (str order)")
    emit_str_order(st, f, ins)
    emit2(st, "testq", "%rax", "%rax")
    emit1(st, "jne", block_label(f.idx, br.tgt))
    emit1(st, "jmp", block_label(f.idx, br.tgt2))

def gen_cmp(st: EmitState, f: Func, ins: Inst) -> None:
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if aty in ("str", "bytes", "str | None", "bytes | None") and len(ins.uses) > 1 and ins.uses[1] < len(f.vtypes) and f.vtypes[ins.uses[1]] in ("str", "bytes", "str | None", "bytes | None"):
        gen_cmp_str(st, f, ins)
        return
    if is_fp_ty(aty) == 1:
        gen_cmp_fp(st, f, ins)
        return
    cmp_compare(st, f, ins)
    d: str = dst_mop(f, st, ins.dst)
    emit1(st, CMP_SETCC_U[ins.ival] if aty == "u64" else CMP_SETCC[ins.ival], "%al")
    emit2(st, "movzbq", "%al", "%rax")
    move_to(st, d, "%rax")
