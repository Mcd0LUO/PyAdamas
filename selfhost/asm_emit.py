# ── R39-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_emit.py —— R39 从 selfhost/asm.py 拆出的第 3/4 段（按原文件行序切分，无逻辑改动）。
# 顺序契约：asm_parse.py → asm_analysis.py → asm_emit.py → asm.py（各 harness 用显式文件列表 cat，禁止 glob 排序）。
# 职责：指令发射核心：常数/浮点/转换/除法魔数/算术/比较/分支/调用/runtime/容器/下标。
# 注意：本文件不是独立程序；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R39-SPLIT-HEADER 结束 ──
# ── 指令发射 ─────────────────────────────────────────────────
def gen_const_float(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops.cpp gen_const_float：movabsq 位模式 → %rax → %xmm0 → 槽。
    emit1(st, "movabsq", "$" + hex64(ins.ival) + ", %rax")
    emit2(st, "movq", "%rax", "%xmm0")
    move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")


def gen_convert_f(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops_cmp.cpp gen_convert：按目标类型分派（-O0 口径）。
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
        emit2(st, "cvtsi2sdq", sa, "%xmm0")
        move_fp(st, d, "%xmm0")
        return
    if ins.typ == "u64" or ins.typ == "i64" or ins.typ == "i32" or ins.typ == "i8" or ins.typ == "i16":
        # G9：整型域 convert（u64 与 i64 同机器字直通）。
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", d)
        return
    if ins.typ == "int" or ins.typ == "bool":
        if is_fp_ty(from_ty) == 1:
            # float→int：cvttsd2siq 撞 INT64_MIN 哨兵才进慢路径（NaN/越界 raise）。
            sa2: str = src_mop(f, st, ins.uses[0])
            emit2(st, "cvttsd2siq", sa2, "%rax")
            ok: int = st.lc[0]
            st.lc[0] += 1
            nanp: int = st.lc[0]
            st.lc[0] += 1
            emit1(st, "movabsq", "$0x8000000000000000, %rcx")
            emit2(st, "cmpq", "%rcx", "%rax")
            emit1(st, "jne", ".Lf2iok_" + str(ok))
            move_fp(st, "%xmm0", sa2)
            emit1(st, "cvtsi2sdq", "%rcx, %xmm1")
            emit2(st, "ucomisd", "%xmm1", "%xmm0")
            emit1(st, "jp", ".Lf2inan_" + str(nanp))
            emit1(st, "je", ".Lf2iok_" + str(ok))
            emit(st, ".Lf2inan_" + str(nanp) + ":")
            emit1(st, "call", "pa_int_from_f64_check")
            emit(st, ".Lf2iok_" + str(ok) + ":")
            emit2(st, "movq", "%rax", d)
            return
        # 非浮点源（bool→int）：机器字直通。
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", d)
        return
    if ins.typ == "str":
        if is_fp_ty(from_ty) == 1:
            move_fp(st, "%xmm0", src_mop(f, st, ins.uses[0]))
            emit1(st, "call", "pa_str_from_f64")
            if d != "%rax":
                emit2(st, "movq", "%rax", d)
            return
        # R15/R27：str(int) 的个位数内联快路径（stage0 默认开）。0 <= v < 10 的结果
        # 恒等于 pa_char_tab['0'+v] 驻留对象（= 运行时 pa_str_from_i64 同分支返回值），
        # 负数与 >=10 落回运行时，语义逐位不变。复刻 backend/ops_cmp.cpp gen_convert
        # 的 -O0 形态；两次 fresh_label 的分配顺序必须与 stage0 一致（决定后续标签号）。
        # canonical 固定开关：PYADAMAS_STR_INT_INLINE=1 / PYADAMAS_I2S_RANGE=0。
        if from_ty == "bool":
            emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
            emit1(st, "call", "pa_str_from_bool")
            if d != "%rax":
                emit2(st, "movq", "%rax", d)
            return
        if from_ty == "int" or from_ty == "i32" or from_ty == "u64":
            slow: int = st.lc[0]
            st.lc[0] += 1
            done: int = st.lc[0]
            st.lc[0] += 1
            emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
            emit2(st, "cmpq", "$10", "%rdi")
            emit1(st, "jae", ".Li2sslow_" + str(slow))
            emit1(st, "leaq", "pa_char_tab+384(%rip), %r10")
            emit2(st, "movq", "(%r10,%rdi,8)", "%rax")
            emit1(st, "jmp", ".Li2sdone_" + str(done))
            emit(st, ".Li2sslow_" + str(slow) + ":")
            if from_ty == "u64":
                emit1(st, "call", "pa_str_from_u64")
            else:
                emit1(st, "call", "pa_str_from_i64")
            emit(st, ".Li2sdone_" + str(done) + ":")
            if d != "%rax":
                emit2(st, "movq", "%rax", d)
            return
        fail("unsupported convert to str: " + ins.text)
    fail("unsupported convert target: " + ins.text)


def gen_un_fp(st: EmitState, f: Func, ins: Inst, sa: str, d: str) -> None:
    # backend/ops_cmp.cpp gen_un 的 float 路径。
    uop: int = ins.ival
    if uop == UN_NEG:
        move_fp(st, "%xmm0", sa)
        emit1(st, "movabsq", "$0x8000000000000000, %rax")
        emit2(st, "movq", "%rax", "%xmm1")
        emit2(st, "xorpd", "%xmm1", "%xmm0")
        move_fp(st, d, "%xmm0")
        return
    if uop == UN_NOT:
        # emit_truth(float)：NaN 视为真 → setne + setp。
        move_fp(st, "%xmm0", sa)
        emit1(st, "xorpd", "%xmm1, %xmm1")
        emit2(st, "ucomisd", "%xmm1", "%xmm0")
        emit1(st, "setne", "%al")
        emit1(st, "setp", "%cl")
        emit2(st, "orb", "%cl", "%al")
        emit2(st, "xorb", "$1", "%al")
        emit2(st, "movzbq", "%al", "%rax")
        emit2(st, "movq", "%rax", d)
        return
    fail("unsupported float unop: " + ins.text)


def gen_cmp_fp(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops_cmp.cpp gen_cmp_fp：ucomisd + setcc(+setnp 排除 NaN)。
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    move_fp(st, "%xmm0", sa)
    emit2(st, "ucomisd", sb, "%xmm0")
    kind: int = ins.ival
    if kind == 0:
        emit1(st, "setb", "%al")
        emit1(st, "setnp", "%cl")
        emit2(st, "andb", "%cl", "%al")
    elif kind == 1:
        emit1(st, "setbe", "%al")
        emit1(st, "setnp", "%cl")
        emit2(st, "andb", "%cl", "%al")
    elif kind == 2:
        emit1(st, "seta", "%al")
    elif kind == 3:
        emit1(st, "setae", "%al")
    elif kind == 4:
        emit1(st, "sete", "%al")
        emit1(st, "setnp", "%cl")
        emit2(st, "andb", "%cl", "%al")
    else:
        emit1(st, "setne", "%al")
        emit1(st, "setp", "%cl")
        emit2(st, "orb", "%cl", "%al")
    emit2(st, "movzbq", "%al", "%rax")
    emit2(st, "movq", "%rax", d)


def gen_cmp_branch_fp(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    # backend/fuse.cpp gen_cmp_branch_fp（-O0：不做落点优化）。
    comment(st, ins.text + " -> " + br.text)
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    kind: int = ins.ival
    jcc: str = "je"
    inv: str = "jne"
    ordered: int = 1
    swap: int = 0
    if kind == 0:
        swap = 1
        jcc = "ja"
        inv = "jbe"
        ordered = 0
    elif kind == 1:
        swap = 1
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
    if swap == 1:
        t: str = sa
        sa = sb
        sb = t
    if len(sa) > 4 and sa[0:4] == "%xmm":
        emit2(st, "ucomisd", sb, sa)
    else:
        move_fp(st, "%xmm0", sa)
        emit2(st, "ucomisd", sb, "%xmm0")
    if kind == 5:
        emit1(st, "jp", block_label(f.idx, br.tgt))
        emit1(st, "jne", block_label(f.idx, br.tgt))
        emit1(st, "jmp", block_label(f.idx, br.tgt2))
        return
    if ordered == 1:
        emit1(st, "jp", block_label(f.idx, br.tgt2))
    emit1(st, jcc, block_label(f.idx, br.tgt))
    emit1(st, "jmp", block_label(f.idx, br.tgt2))


def gen_const(st: EmitState, f: Func, ins: Inst) -> None:
    d: str = dst_mop(f, st, ins.dst)
    if ins.op == "const.none":
        move_to(st, d, "$0")
        return
    v: int = ins.ival
    if v >= -2147483648 and v <= 2147483647:
        emit2(st, "movq", "$" + str(v), d)
    else:
        # backend/ops.cpp gen_const_int：大整数常量走 movabsq（emit_imm_hex 带 $）。
        emit1(st, "movabsq", "$" + hex64(v) + ", %rax")
        move_to(st, d, "%rax")


def gen_const_big(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # backend/big.cpp gen_const_big：leaq .Lbig<k>(%rip) → dst；静态永生对象
    # 借用语义（与 const.str 同），不 push_temp。tags 门控在含 big 的模块关闭。
    if ins.sidx >= len(m.bigs):
        fail("const.big without big literal pool (asm IR mode; use --canonical)")
    emit2(st, "leaq", ".Lbig" + str(ins.sidx) + "(%rip)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")


def gen_load_slot(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    sop: str = slot_mop(f, ins.sidx)
    if st.dst_loc == "" and ins.dst >= 0 and f.use_count[ins.dst] == 1 and f.cross_block[ins.dst] == 0:
        # -O0：只有提升到寄存器的槽才走「单次使用别名」；内存槽照常搬一次。
        if f.slot_reg[ins.sidx] != "":
            clob: int = 0
            us: int = st.first_use_block[ins.dst]
            sts: list[int] = st.stores_block[ins.sidx]
            j: int = 0
            while j < len(sts):
                if sts[j] > st.cur_pos and sts[j] < us:
                    clob = 1
                j += 1
            if clob == 0:
                st.alias[ins.dst] = sop
                return
    move_to(st, dst_mop(f, st, ins.dst), sop)


def gen_store_slot(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    move_to(st, slot_mop(f, ins.sidx), src_mop(f, st, ins.uses[0]))


def gen_slot_addr(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops.cpp IrOp::SlotAddr（-O0）：leaq 栈槽地址 -> dst。
    # 取过地址的槽不参与寄存器提升（见 analyze_func 的 addr_taken 口径）。
    emit2(st, "leaq", slot_mop(f, ins.sidx), "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")


# ── 常数除数强度削减（复刻 backend/div_const.cpp；-O0 也生效）────────────
#
# idivq 在 Cascade Lake 上约 24 周期，stage0 对「除数是源级整型常量」的 // 与 %
# 走魔数乘法：正 2 的幂是一条 sarq/andq，其它常数是 mulhu 魔数或 65 位魔数。
# 魔数在编译期算，asm.py 必须逐位复刻（`udiv_magic`/`udiv_magic_mulhi` 是
# C++ 里 unsigned __int128 的等价实现，这里用 16 位分肢 + 128 位长除法）。
def hex64_16(v: int) -> str:
    s: str = hex64(v)[2:]
    while len(s) < 16:
        s = "0" + s
    return "0x" + s


def imm_parse(s: str) -> list[int]:
    # 返回 [ok, value]：asm.py 只把 int32 常量做成立即数（与 stage0 cv 口径一致）。
    if len(s) < 2 or s[0] != "$":
        return [0, 0]
    neg: int = 0
    i: int = 1
    if s[i] == "-":
        neg = 1
        i += 1
    v: int = 0
    while i < len(s):
        c: str = s[i]
        if c < "0" or c > "9":
            return [0, 0]
        v = v * 10 + (ord(c) - 48)
        i += 1
    if neg == 1:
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
    # 无符号比较（i64 的补码位模式）。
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
    # 64x64 -> 高 64 位（无符号）。16 位分肢，逐肢进位。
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
    # 128 位无符号 / 小除数（d < 2^31）：逐位长除法。返回 [q_hi, q_lo, rem]。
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
    # 65 位魔数（div.h udiv_magic）：返回 [ok, m', L]，使 (mulhu(x,m')+x)>>L == x/d。
    L: int = 0
    while L < 62 and (1 << L) < d:
        L += 1
    qr: list[int] = udiv128_small(1 << L, 0, d)
    m_hi: int = qr[0]
    m_lo: int = qr[1] + 1
    if m_lo == 0:
        m_hi += 1
    # 要求 m > 2^64 且 m - 2^64 < 2^64（即 m 落在 (2^64, 2^65)）。
    if m_hi != 1 or m_lo == 0:
        return [0, 0, 0]
    return [1, m_lo, L]


def udiv_magic_mulhi(d: int) -> list[int]:
    # 单次 mulhi 魔数（div.h udiv_magic_mulhi）：返回 [ok, m, s]，
    # 使 mulhi(x,m)>>s == x/d 对 x ∈ [0, 2^63) 成立。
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
        # e = m*d - p（m < 2^64；乘积 128 位；e < d 落在低 64 位）
        prod_hi: int = mulh64(m_lo, d)
        e: int = mul64(m_lo, d)
        if prod_hi != p_hi:
            L += 1
            continue
        # qmax = floor((2^63-1-(d-1))/d)；qmax*e < 2^63（e<d），可安全用有符号乘法。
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
    # backend/impl.cpp emit_ro_const64：标签号与 fresh_label 共用一个计数器。
    lab: str = ".Ldivm_" + str(st.lc[0])
    st.lc[0] += 1
    emit(st, "\t.pushsection .rodata")
    emit(st, "\t.align 8")
    emit(st, lab + ":")
    emit(st, "\t.quad " + hex64_16(v))
    emit(st, "\t.popsection")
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
    # 返回 1 = 已发射（结果在 %rax）；0 = 走通用 idivq 路径。
    sv: list[int] = imm_parse(sb)
    if sv[0] == 0:
        return 0
    d: int = sv[1]
    if d == 0 or d == -1:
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
            hm: int = mg[1]
            hs: int = mg[2]
            lab: str = emit_ro_const64(st, hm)
            emit1(st, "mulq", lab + "(%rip)")
            if hs > 0:
                emit_imm_i(st, "shrq", hs, "%rdx")
            if mode != DIV_MODE_MOD:
                emit2(st, "movq", "%rdx", "%rax")
                return 1
            emit_imm_i(st, "imulq", d, "%rdx")
            emit2(st, "movq", sa, "%rax")
            emit2(st, "subq", "%rdx", "%rax")
            return 1
    emit2(st, "movq", sa, "%r9")
    gen_div_const_emit(st, d, mode, a_nn)
    return 1


def gen_div(st: EmitState, f: Func, ins: Inst, mode: int) -> None:
    # backend/ops.cpp gen_bin_int -> gen_floordiv/gen_mod 的完整序列。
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
    # gen_div_guard：除零 + INT64_MIN/-1 溢出都提前挡成可读 panic。
    ok: str = fresh_label(st, "divok")
    ok2: str = fresh_label(st, "divok2")
    emit2(st, "testq", "%rcx", "%rcx")
    emit1(st, "jne", ok)
    emit1(st, "call", "pa_panic_div0")
    emit(st, ok + ":")
    emit2(st, "cmpq", "$-1", "%rcx")
    emit1(st, "jne", ok2)
    emit1(st, "movabsq", "$0x8000000000000000, %r8")
    emit2(st, "cmpq", "%r8", "%rax")
    emit1(st, "jne", ok2)
    emit1(st, "call", "pa_panic_overflow")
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
    if bop == 1:
        return "subq"
    if bop == 2:
        return "imulq"
    if bop == BIN_BITAND:
        return "andq"
    if bop == BIN_BITOR:
        return "orq"
    if bop == BIN_BITXOR:
        return "xorq"
    return "addq"


def gen_udiv64(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/int_fixed.cpp gen_udiv64：divq 的语义正好是 C 的截断除法，
    # 只需除零守卫（u64 域没有 INT64_MIN/-1 溢出）。注意 divok2 的 label 号
    # 照样消耗掉（stage0 gen_div_guard 先取两个 fresh label 再判 check_overflow）。
    sb: str = src_mop(f, st, ins.uses[1])
    emit2(st, "movq", sb, "%rcx")
    ok: str = fresh_label(st, "divok")
    fresh_label(st, "divok2")
    emit2(st, "testq", "%rcx", "%rcx")
    emit1(st, "jne", ok)
    emit1(st, "call", "pa_panic_div0")
    emit(st, ok + ":")
    emit1(st, "xorq", "%rdx, %rdx")
    emit1(st, "divq", "%rcx")


def gen_bin_u64(st: EmitState, f: Func, ins: Inst, bop: int) -> None:
    # backend/int_fixed.cpp gen_bin_int_fixed 的 u64 路径（宽度 64 不归一化）：
    #   先 movq 左操作数到 %rax（没有 int 路径的 in-place 优化）；
    #   2 的幂常数除数走 shrq/andq 快路径；
    #   Div/FloorDiv 用 divq（u64 下 // 与截断除法同语义），Mod 取 %rdx。
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    if sa != "%rax":
        emit2(st, "movq", sa, "%rax")
    sv: list[int] = imm_parse(sb)
    cdiv: int = 0
    pow2_const: int = 0
    if sv[0] == 1:
        cdiv = sv[1]
        if cdiv > 1 and (cdiv & (cdiv - 1)) == 0:
            pow2_const = 1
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
    elif bop == BIN_SHL:
        emit2(st, "movq", sb, "%rcx")
        emit2(st, "shlq", "%cl", "%rax")
    elif bop == BIN_SHR:
        emit2(st, "movq", sb, "%rcx")
        emit2(st, "shrq", "%cl", "%rax")
    elif bop == BIN_DIV:
        if pow2_const == 1:
            emit_imm_i(st, "shrq", pow2_log2_i(cdiv), "%rax")
        else:
            gen_udiv64(st, f, ins)
    elif bop == BIN_FLOORDIV:
        if pow2_const == 1:
            emit_imm_i(st, "shrq", pow2_log2_i(cdiv), "%rax")
        else:
            gen_udiv64(st, f, ins)
    elif bop == BIN_MOD:
        if pow2_const == 1:
            emit_imm_i(st, "andq", cdiv - 1, "%rax")
        else:
            gen_udiv64(st, f, ins)
            emit2(st, "movq", "%rdx", "%rax")
    elif bop == BIN_POW:
        emit2(st, "movq", sa, ARG_REGS[0])
        emit2(st, "movq", sb, ARG_REGS[1])
        emit1(st, "call", "pa_pow_i64")
    else:
        fail("unsupported u64 binop: " + ins.text)
    move_to(st, d, "%rax")


def gen_bin(st: EmitState, f: Func, ins: Inst) -> None:
    bop: int = ins.ival
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    if ins.typ == "float":
        # backend/ops.cpp gen_bin_fp（-O0 通用路径）：xmm0 装左操作数，
        # 右操作数是内存操作数；结果 move_fp 落到目标槽。
        if sa[0:1] == "$":
            fail("float binop with immediate operand: " + ins.text)
        if bop == BIN_ADD or bop == BIN_SUB or bop == BIN_MUL or bop == BIN_DIV:
            mn: str = "addsd"
            if bop == BIN_SUB:
                mn = "subsd"
            elif bop == BIN_MUL:
                mn = "mulsd"
            elif bop == BIN_DIV:
                mn = "divsd"
            move_fp(st, "%xmm0", sa)
            emit2(st, mn, sb, "%xmm0")
            move_fp(st, d, "%xmm0")
            return
        if bop == BIN_FLOORDIV:
            move_fp(st, "%xmm0", sa)
            emit2(st, "divsd", sb, "%xmm0")
            emit1(st, "call", "floor")
            move_fp(st, d, "%xmm0")
            return
        if bop == BIN_MOD:
            move_fp(st, "%xmm0", sa)
            emit2(st, "movsd", sb, "%xmm1")
            emit1(st, "call", "fmod")
            emit2(st, "movsd", sb, "%xmm1")
            emit1(st, "xorpd", "%xmm2, %xmm2")
            emit2(st, "ucomisd", "%xmm2", "%xmm0")
            done: int = st.lc[0]
            st.lc[0] += 1
            nz: int = st.lc[0]
            st.lc[0] += 1
            emit1(st, "jp", ".Lfmod_" + str(done))
            emit1(st, "jne", ".Lfmodnz_" + str(nz))
            emit2(st, "movq", "%xmm1", "%rdx")
            emit1(st, "movabsq", "$0x8000000000000000, %rax")
            emit2(st, "andq", "%rdx", "%rax")
            emit2(st, "movq", "%rax", "%xmm0")
            emit1(st, "jmp", ".Lfmod_" + str(done))
            emit(st, ".Lfmodnz_" + str(nz) + ":")
            emit2(st, "movq", "%xmm0", "%rax")
            emit2(st, "movq", "%xmm1", "%rdx")
            emit2(st, "xorq", "%rdx", "%rax")
            emit1(st, "jns", ".Lfmod_" + str(done))
            emit2(st, "addsd", "%xmm1", "%xmm0")
            emit(st, ".Lfmod_" + str(done) + ":")
            move_fp(st, d, "%xmm0")
            return
        if bop == BIN_POW:
            move_fp(st, "%xmm0", sa)
            emit2(st, "movsd", sb, "%xmm1")
            emit1(st, "call", "pow")
            move_fp(st, d, "%xmm0")
            return
        fail("unsupported float binop: " + ins.text)
        return
    if ins.typ == "str" or ins.typ == "bytes":
        # backend/ops.cpp gen_bin：字符串只有 +（拼接），走 pa_str_concat。
        if bop != 0:
            fail("unsupported string operator: " + ins.text)
        emit2(st, "movq", sa, ARG_REGS[0])
        emit2(st, "movq", sb, ARG_REGS[1])
        emit1(st, "call", "pa_str_concat")
        move_to(st, d, "%rax")
        return
    if ins.typ == "u64":
        gen_bin_u64(st, f, ins, bop)
        return
    if bop == BIN_FLOORDIV or bop == BIN_MOD:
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
        emit2(st, "movq", sa, ARG_REGS[0])
        emit2(st, "movq", sb, ARG_REGS[1])
        emit1(st, "call", "pa_pow_i64")
        move_to(st, d, "%rax")
        return
    mn: str = bin_mnem(bop)
    if len(d) > 0 and d[0] == "%" and sa == d:
        emit2(st, mn, sb, d)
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
        # backend/ops_cmp.cpp gen_un：emit_truth 后 setne/xorb/movzbq。int/bool 的
        # 真值 = 值本身：cmpq $0, src; setne %al（立即数先落 %rax）。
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
    move_to(st, d, "%rax")


def cmp_compare(st: EmitState, f: Func, ins: Inst) -> None:
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    if is_mem(sa) == 1 and is_mem(sb) == 1:
        emit2(st, "movq", sa, "%rax")
        emit2(st, "cmpq", sb, "%rax")
    elif is_mem(sa) == 1 or sa[0] == "%":
        emit2(st, "cmpq", sb, sa)
    else:
        emit2(st, "movq", sa, "%rax")
        emit2(st, "cmpq", sb, "%rax")


# ── R37 G12：str 比较（backend/ops_cmp.cpp gen_cmp 的 str/bytes 路径）──
def cmp_strconst_operand(f: Func, ins: Inst) -> list[int]:
    # 一侧是编译期 str 字面量且 UTF-8 字节数 <= 8（PYADAMAS_CMP_STRCONST 默认开）：
    # 返回 [x_vreg, c_vreg, byte_len]；不特化返回空表。只认 Eq/Ne（顺序比较不做
    # 内容立即数展开）。
    if ins.ival != 4 and ins.ival != 5:
        return []
    ib: int = -1
    ia: int = -1
    if ins.uses[1] < len(f.cstr_len):
        ib = f.cstr_len[ins.uses[1]]
    if ins.uses[0] < len(f.cstr_len):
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


def gen_cmp_str(st: EmitState, f: Func, ins: Inst) -> None:
    # str/bytes 的 Eq/Ne：同对象指针快路径 + 单字节内容快路径 + pa_str_eq 慢路；
    # 一侧是 <=8 字节字面量时走 CMP_STRCONST 立即数特化。顺序比较走 pa_str_cmp。
    eq: int = 0
    if ins.ival == 4:
        eq = 1
    d: str = dst_mop(f, st, ins.dst)
    if ins.ival == 4 or ins.ival == 5:
        same: str = fresh_label(st, "streq")
        done: str = fresh_label(st, "streqd")
        sc: list[int] = cmp_strconst_operand(f, ins)
        if len(sc) == 3:
            n: int = sc[2]
            data: list[int] = u_utf8(f.cstr_txt[sc[1]])
            sc_done: str = fresh_label(st, "scdone")
            sc_slow: str = fresh_label(st, "scslow")
            sc_ne: str = fresh_label(st, "scne")
            emit2(st, "movq", src_mop(f, st, sc[0]), "%rdi")
            emit2(st, "cmpq", "$" + str(n), "8(%rdi)")
            emit1(st, "jne", sc_slow)
            if n > 0:
                emit2(st, "movq", "24(%rdi)", "%r10")
                k: int = 0
                while k + 1 < n:
                    emit2(st, "cmpb", "$" + str(data[k]), str(k) + "(%r10)")
                    emit1(st, "jne", sc_ne)
                    k += 1
                emit2(st, "cmpb", "$" + str(data[n - 1]), str(n - 1) + "(%r10)")
                if eq == 1:
                    emit1(st, "sete", "%al")
                else:
                    emit1(st, "setne", "%al")
                emit2(st, "movzbq", "%al", "%rax")
                emit1(st, "jmp", sc_done)
                emit(st, sc_ne + ":")
                if eq == 1:
                    emit2(st, "movq", "$0", "%rax")
                else:
                    emit2(st, "movq", "$1", "%rax")
                emit1(st, "jmp", sc_done)
            else:
                if eq == 1:
                    emit2(st, "movq", "$1", "%rax")
                else:
                    emit2(st, "movq", "$0", "%rax")
                emit1(st, "jmp", sc_done)
            emit(st, sc_slow + ":")
            emit2(st, "movq", src_mop(f, st, sc[1]), "%rsi")
            emit1(st, "call", "pa_str_eq")
            if eq == 0:
                emit2(st, "xorq", "$1", "%rax")
            emit(st, sc_done + ":")
            emit2(st, "movq", "%rax", d)
            return
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
        emit2(st, "cmpq", "%rsi", "%rdi")
        emit1(st, "je", same)
        slow: str = fresh_label(st, "strslow")
        emit2(st, "cmpq", "$1", "8(%rdi)")
        emit1(st, "jne", slow)
        emit2(st, "cmpq", "$1", "8(%rsi)")
        emit1(st, "jne", slow)
        emit2(st, "movq", "24(%rdi)", "%r10")
        emit2(st, "movq", "24(%rsi)", "%r11")
        emit1(st, "movzbq", "(%r10), %rax")
        emit1(st, "cmpb", "(%r11), %al")
        emit1(st, "je", same)
        if eq == 1:
            emit2(st, "movq", "$0", "%rax")
        else:
            emit2(st, "movq", "$1", "%rax")
        emit1(st, "jmp", done)
        emit(st, slow + ":")
        emit1(st, "call", "pa_str_eq")
        if eq == 0:
            emit2(st, "xorq", "$1", "%rax")
        emit1(st, "jmp", done)
        emit(st, same + ":")
        if eq == 1:
            emit2(st, "movq", "$1", "%rax")
        else:
            emit2(st, "movq", "$0", "%rax")
        emit(st, done + ":")
        emit2(st, "movq", "%rax", d)
        return
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
    emit1(st, "call", "pa_str_cmp")
    emit2(st, "cmpq", "$0", "%rax")
    if ins.ival == 0:
        emit1(st, "setl", "%al")
    elif ins.ival == 1:
        emit1(st, "setle", "%al")
    elif ins.ival == 2:
        emit1(st, "setg", "%al")
    else:
        emit1(st, "setge", "%al")
    emit2(st, "movzbq", "%al", "%rax")
    emit2(st, "movq", "%rax", d)


def can_fuse_branch_f(f: Func, ins: Inst) -> int:
    # backend/fuse.cpp can_fuse_branch 的 str 判据：只有「一侧 <=8 字节字面量的
    # Eq/Ne」才允许融合；顺序比较绝不能融合（内容顺序 != 指针顺序）。
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if aty == "str" or aty == "bytes":
        if ins.ival != 4 and ins.ival != 5:
            return 0
        if len(cmp_strconst_operand(f, ins)) == 3:
            return 1
        return 0
    return 1


def gen_cmp_branch_str(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    # backend/ops_cmp.cpp gen_cmp_strconst_branch：长度立即数 + 逐字节立即数直接
    # 跳目标块；长度不符走 pa_str_eq 慢路。
    eq: int = 0
    if ins.ival == 4:
        eq = 1
    tgt_t: str = block_label(f.idx, br.tgt)
    tgt_f: str = block_label(f.idx, br.tgt2)
    sc: list[int] = cmp_strconst_operand(f, ins)
    if len(sc) != 3:
        # 判据与 can_fuse_branch 同源，正常到不了；兜底走完整 pa_str_eq。
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
        emit1(st, "call", "pa_str_eq")
        emit2(st, "testq", "%rax", "%rax")
        emit1(st, "jne" if eq == 1 else "je", tgt_t)
        emit1(st, "jmp", tgt_f)
        return
    n: int = sc[2]
    data: list[int] = u_utf8(f.cstr_txt[sc[1]])
    slow: str = fresh_label(st, "scbslow")
    ne_tgt: str = tgt_f
    if eq == 0:
        ne_tgt = tgt_t
    eq_tgt: str = tgt_t
    if eq == 0:
        eq_tgt = tgt_f
    emit2(st, "movq", src_mop(f, st, sc[0]), "%rdi")
    emit2(st, "cmpq", "$" + str(n), "8(%rdi)")
    emit1(st, "jne", slow)
    if n > 0:
        emit2(st, "movq", "24(%rdi)", "%r10")
        k: int = 0
        while k < n:
            emit2(st, "cmpb", "$" + str(data[k]), str(k) + "(%r10)")
            emit1(st, "jne", ne_tgt)
            k += 1
    emit1(st, "jmp", eq_tgt)
    emit(st, slow + ":")
    emit2(st, "movq", src_mop(f, st, sc[1]), "%rsi")
    emit1(st, "call", "pa_str_eq")
    emit2(st, "testq", "%rax", "%rax")
    emit1(st, "jne" if eq == 1 else "je", tgt_t)
    emit1(st, "jmp", tgt_f)


def gen_cmp_branch_strorder(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    # 顺序比较兜底（can_fuse_branch 不放行，正常到不了）：pa_str_cmp + setcc。
    comment(st, ins.text + " -> " + br.text + " (str order)")
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
    emit1(st, "call", "pa_str_cmp")
    emit2(st, "cmpq", "$0", "%rax")
    if ins.ival == 0:
        emit1(st, "setl", "%al")
    elif ins.ival == 1:
        emit1(st, "setle", "%al")
    elif ins.ival == 2:
        emit1(st, "setg", "%al")
    else:
        emit1(st, "setge", "%al")
    emit2(st, "movzbq", "%al", "%rax")
    emit2(st, "testq", "%rax", "%rax")
    emit1(st, "jne", block_label(f.idx, br.tgt))
    emit1(st, "jmp", block_label(f.idx, br.tgt2))


def gen_cmp(st: EmitState, f: Func, ins: Inst) -> None:
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if aty == "str" or aty == "bytes":
        gen_cmp_str(st, f, ins)
        return
    if is_fp_ty(aty) == 1:
        gen_cmp_fp(st, f, ins)
        return
    cmp_compare(st, f, ins)
    d: str = dst_mop(f, st, ins.dst)
    if aty == "u64":
        emit1(st, CMP_SETCC_U[ins.ival], "%al")
    else:
        emit1(st, CMP_SETCC[ins.ival], "%al")
    emit2(st, "movzbq", "%al", "%rax")
    move_to(st, d, "%rax")


def gen_cmp_branch(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if aty == "str" or aty == "bytes":
        if ins.ival == 4 or ins.ival == 5:
            gen_cmp_branch_str(st, f, ins, br)
        else:
            gen_cmp_branch_strorder(st, f, ins, br)
        return
    if is_fp_ty(aty) == 1:
        gen_cmp_branch_fp(st, f, ins, br)
        return
    comment(st, ins.text + " -> " + br.text)
    cmp_compare(st, f, ins)
    if aty == "u64":
        emit1(st, CMP_JCC_U[ins.ival], block_label(f.idx, br.tgt))
    else:
        emit1(st, CMP_JCC[ins.ival], block_label(f.idx, br.tgt))
    emit1(st, "jmp", block_label(f.idx, br.tgt2))


def gen_branch(st: EmitState, f: Func, ins: Inst) -> None:
    sa: str = src_mop(f, st, ins.uses[0])
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if is_fp_ty(aty) == 1:
        # backend/block.cpp gen_branch 的 float 路径：0.0 为假，NaN 为真。
        emit2(st, "movsd", sa, "%xmm0")
        emit1(st, "xorpd", "%xmm1, %xmm1")
        emit2(st, "ucomisd", "%xmm1", "%xmm0")
        emit1(st, "jne", block_label(f.idx, ins.tgt))
        emit1(st, "jp", block_label(f.idx, ins.tgt))
        emit1(st, "jmp", block_label(f.idx, ins.tgt2))
        return
    if is_heap_truth_ty(aty) == 1:
        # backend/call.cpp gen_branch：str/list/tuple/dict/set 的真值按 +0 的
        # len 判（空串/空容器为假）：movq src,%rax; cmpq $0,(%rax)。
        emit2(st, "movq", sa, "%rax")
        emit2(st, "cmpq", "$0", "(%rax)")
        emit1(st, "jne", block_label(f.idx, ins.tgt))
        emit1(st, "jmp", block_label(f.idx, ins.tgt2))
        return
    if len(sa) > 0 and sa[0] == "$":
        v: int = int(sa[1:])
        if v != 0:
            emit1(st, "jmp", block_label(f.idx, ins.tgt))
        else:
            emit1(st, "jmp", block_label(f.idx, ins.tgt2))
        return
    emit2(st, "cmpq", "$0", sa)
    emit1(st, "jne", block_label(f.idx, ins.tgt))
    emit1(st, "jmp", block_label(f.idx, ins.tgt2))


def gen_jump(st: EmitState, f: Func, ins: Inst) -> None:
    emit1(st, "jmp", block_label(f.idx, ins.tgt))


def is_noreturn_rtname(nm: str) -> int:
    # stage0 ir/types.h is_terminator 的 noreturn 运行时调用清单。
    if nm == "pa_raise" or nm == "pa_raise_value" or nm == "pa_raise_value_from":
        return 1
    if nm == "pa_raise_instance":
        return 1
    if nm == "pa_reraise" or nm == "pa_exc_reraise":
        return 1
    if nm == "pa_eh_raise" or nm == "pa_eh_raise_value_from":
        return 1
    if nm == "pa_eh_reraise" or nm == "pa_eh_rethrow":
        return 1
    return 0


def block_terminated(b: Block) -> int:
    if len(b.insts) == 0:
        return 0
    last: Inst = b.insts[len(b.insts) - 1]
    if last.op == "jump" or last.op == "branch" or last.op == "return":
        return 1
    if last.op == "call.rt" and is_noreturn_rtname(last.rt) == 1:
        return 1
    return 0

def emit_epilogue(st: EmitState, f: Func) -> None:
    emit(st, "\t.cfi_remember_state")
    if f.rec_words > 0:
        # 弹帧记录（先弹记录再退栈；%rcx 此时自由）——backend emit_epilogue。
        emit2(st, "movq", rec_off(f, 0), "%rcx")
        emit1(st, "movq", "%rcx, %fs:pa_frame_top@tpoff")
    cfa: int = f.pad + 8 * f.n_saved + 8
    if f.pad > 0:
        emit2(st, "addq", "$" + str(f.pad), "%rsp")
        cfa -= f.pad
        emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
    i: int = f.n_saved - 1
    while i >= 0:
        emit1(st, "popq", SLOT_REGS[i])
        emit(st, "\t.cfi_restore " + SLOT_REGS[i])
        cfa -= 8
        emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
        i -= 1
    emit(st, "\tret")
    emit(st, "\t.cfi_restore_state")


def gen_return(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if len(ins.uses) > 0 and ins.uses[0] >= 0:
        rty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
        s: str = src_mop(f, st, ins.uses[0])
        if is_fp_ty(rty) == 1:
            emit2(st, "movsd", s, "%xmm0")
        elif s != "%rax":
            emit2(st, "movq", s, "%rax")
    else:
        emit1(st, "xorl", "%eax, %eax")
    emit_epilogue(st, f)


def gen_call_direct(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # backend/call.cpp gen_call_direct：按 SysV 分类（整型/浮点各自计数）。
    # 栈实参：先逐个 movq 实参→%r10、再写 stack_off(%rsp)；寄存器实参按
    # 整型 %rdi.. / 浮点 %xmm0.. 装填。
    types: list[str] = []
    i0: int = 0
    while i0 < len(ins.uses):
        types.append(f.vtypes[ins.uses[i0]] if ins.uses[i0] < len(f.vtypes) else "")
        i0 += 1
    locs: list[list[int]] = classify_args(types)
    i = 0
    while i < len(ins.uses):
        off: int = locs[i][2]
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[i])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        i += 1
    i = 0
    while i < len(ins.uses):
        fp: int = locs[i][0]
        reg: int = locs[i][1]
        if reg >= 0:
            s: str = src_mop(f, st, ins.uses[i])
            if fp == 1:
                move_fp(st, "%xmm" + str(reg), s)
            elif s != ARG_REGS[reg]:
                emit2(st, "movq", s, ARG_REGS[reg])
        i += 1
    emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", ".Lf" + str(ins.func))
    if ins.dst >= 0:
        # backend/impl.cpp dst_unused：结果无人使用时 stage0 不发写回（顶层
        # `main()` 这类丢弃返回值的调用就是这种形态）。
        if f.use_count[ins.dst] > 0:
            dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
            d: str = dst_mop(f, st, ins.dst)
            if is_fp_ty(dty) == 1:
                move_fp(st, d, "%xmm0")
            elif d != "%rax":
                emit2(st, "movq", "%rax", d)


def is_print_rt(name: str) -> int:
    if name == "pa_print_lock" or name == "pa_print_sep" or name == "pa_print_end":
        return 1
    if name == "pa_print_unlock":
        return 1
    if name == "pa_print_i64" or name == "pa_print_f64" or name == "pa_print_str":
        return 1
    if name == "pa_print_bool":
        return 1
    return 0


# call.rt 里「普通运行时调用」白名单（实参按 ABI 寄存器装填、%rax 写回）。
GENERIC_RTS: list[str] = ["pa_str_concat", "pa_list_append", "pa_str_method",
                        "pa_int_bit_count", "pa_int_bit_length", "pa_abs_i64",
                        "pa_list_sum_i64", "pa_sorted_list", "pa_repr_str",
                        "pa_list_reverse", "pa_class_new",
                        # R35 f-string：pa_fmt_*(value, spec)。
                        "pa_fmt_i64", "pa_fmt_bool", "pa_fmt_str",
                        # R37 L1 批次 2：ord/chr、str 切片、sys 数据面（-O0 都是
                        # 普通 ABI 调用：实参 %rdi..，返回值 %rax）。
                        "pa_ord", "pa_chr", "pa_str_slice", "pa_sys_argv",
                        # R38 G1 值面：list 切片（普通 ABI 调用，返回 list*）。
                        "pa_list_slice",
                        # R38 heapval：str 迭代游标取码点（普通 ABI 调用）。
                        "pa_str_char_at_cursor",
                        # R38 heapval：dict 迭代（版本/按插入序取 key）与 RuntimeError 抛。
                        "pa_dict_version", "pa_dict_key_at", "pa_raise",
                        # R38 heapval：bytes 迭代先物化成 list[int]。
                        "pa_bytes_to_list",
                        "pa_sys_stream", "pa_file_write", "pa_sys_exit",
                        # R38 G8：open/配置/读/行读/关/刷 + sys.exit(str)。
                        "pa_file_open", "pa_file_config", "pa_file_read",
                        "pa_file_readline", "pa_file_close", "pa_file_flush",
                        "pa_sys_exit_str",
                        # R39 G2：str->float 是普通 ABI 调用（double 返回在 %xmm0）。
                        "pa_str_to_f64",
                        # R37 G7/G9：bytes 构造/解码、str 编码、u64 打印。
                        "pa_bytes_from_list", "pa_bytes_decode", "pa_str_encode",
                        "pa_print_u64",
                        # R37 G14：list.pop / list.insert（普通 ABI 调用）。
                        "pa_list_del_index", "pa_list_insert",
                        # R37 G11：dict 数据面（普通 ABI 调用）。
                        "pa_dict_new", "pa_dict_set", "pa_dict_get",
                        "pa_dict_contains", "pa_list_contains_i64",
                        "pa_list_contains_f64", "pa_list_contains_str",
                        "pa_str_contains",
                        # R39：list(x)/list() 的容器转换（普通 ABI：pa_str_to_list /
                        # pa_list_copy / 空表 pa_list_new(0, kind)）。
                        "pa_str_to_list", "pa_list_copy", "pa_list_new",
                        # R39：len_bytes（str/bytes 的 UTF-8 字节长度）与
                        # int(str) 的字符串解析 pa_str_to_i64(s, base)。
                        "pa_len_bytes", "pa_str_to_i64", "pa_str_to_f64",
                        # R39 G10（P3 big）：指针/整数实参走整型寄存器，返回值
                        # 按 dst 静态类型落 %rax/%xmm0（与 stage0 call_rt.cpp
                        # 的 gen_rt_iN / gen_rt_i1f1 分组一致）。f64 实参的特例
                        # （pa_big_from_f64 / pa_big_cmp_f64）在下面单独发。
                        "pa_big_from_i64", "pa_big_from_u64", "pa_big_to_i64",
                        "pa_big_to_f64", "pa_big_from_str", "pa_big_truth",
                        "pa_big_neg", "pa_big_not", "pa_big_abs", "pa_big_str",
                        "pa_big_add", "pa_big_sub", "pa_big_mul",
                        "pa_big_floordiv", "pa_big_mod", "pa_big_pow",
                        "pa_big_truediv", "pa_big_cmp", "pa_big_and",
                        "pa_big_or", "pa_big_xor", "pa_big_lshift",
                        "pa_big_rshift",
                        # R37 G15（部分）：raise 的异常值构造/抛出是普通 rt 调用。
                        "pa_exc_value_new", "pa_raise_value_from",
                        # R38 G15：零开销异常（表驱动）的运行时调用全是普通 ABI；
                        # landing pad 的 pa_eh_land 特例在 gen_call_rt 里单独处理。
                        "pa_eh_raise_value_from", "pa_eh_raise", "pa_reraise",
                        "pa_eh_reraise", "pa_eh_rethrow", "pa_eh_leave",
                        "pa_exc_done", "pa_exc_matches", "pa_exc_accept_value",
                        # R40 L4：str(异常值) → pa_exc_value_str(v) 返回新堆串。
                        "pa_exc_value_str",
                        # R41 L5：time.perf_counter() → 无参 double 返回（%xmm0），
                        # 普通 ABI 调用（stage0 import_native.cpp）。
                        "pa_time_perf_counter"]


def module_has_unknown_vreg(m: Module) -> int:
    # stage0 ir_module_needs_unknown_index：静态类型 unknown 的 vreg 只要不是
    # 只喂给 rc_*_unknown / 容器接收者，就必须保留存活堆索引（关索引后运行期
    # 探针退化成堆链回扫）。本子集的 unknown vreg 来自 slot.addr（str 迭代
    # 游标指针），出现即保留索引；canonical 语料无「无类 + unknown」用例。
    for f in m.funcs:
        for t in f.vtypes:
            if t == "unknown":
                return 1
    return 0


def module_has_big(m: Module) -> int:
    # stage0 load_program：mentions_big = 源码里出现 big（任一模块命中 →
    # 整程序 needs_dynamic_big → needs_unknown_index，入口不再发
    # pa_disable_unknown_index）。canonical 单文件编译按 IR 特征判定：big
    # 类型出现在全局/槽/形参/返回/vreg，或存在 const.big。
    i: int = 0
    while i < len(m.global_tys):
        if m.global_tys[i] == "big":
            return 1
        i += 1
    f: Func = Func(0, "", "", [], [], [])
    fi: int = 0
    while fi < len(m.funcs):
        f = m.funcs[fi]
        if f.ret == "big":
            return 1
        pi: int = 0
        while pi < len(f.params):
            if f.params[pi].ty == "big":
                return 1
            pi += 1
        si: int = 0
        while si < len(f.slot_ty):
            if f.slot_ty[si] == "big":
                return 1
            si += 1
        vi: int = 0
        while vi < len(f.vtypes):
            if f.vtypes[vi] == "big":
                return 1
            vi += 1
        bi: int = 0
        while bi < len(f.blocks):
            ii: int = 0
            while ii < len(f.blocks[bi].insts):
                if f.blocks[bi].insts[ii].op == "const.big":
                    return 1
                ii += 1
            bi += 1
        fi += 1
    return 0


def rt_tls(sym: str) -> str:
    return "%fs:" + sym + "@tpoff"


def emit_rc_temp(st: EmitState, f: Func, v: int) -> None:
    # backend/call_rc.cpp gen_rc_inline：RcTemp 内联快路径。
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, v), "%rdi")
    emit1(st, "testq", "%rdi, %rdi")
    emit1(st, "je", ".Ltmpdone_" + str(done))
    emit2(st, "movl", "-16(%rdi)", "%eax")
    emit2(st, "cmpl", "$0x80000000", "%eax")
    emit1(st, "je", ".Ltmpdone_" + str(done))
    emit2(st, "cmpl", "$0", "pa_rc_stats_on_fast(%rip)")
    emit1(st, "jne", ".Ltmpslow_" + str(slow))
    emit2(st, "cmpl", "$0", "pa_diag_rc_on(%rip)")
    emit1(st, "jg", ".Ltmpslow_" + str(slow))
    emit2(st, "movq", rt_tls("temp_len"), "%rax")
    emit2(st, "cmpq", rt_tls("temp_cap"), "%rax")
    emit1(st, "jge", ".Ltmpslow_" + str(slow))
    emit2(st, "movq", rt_tls("temp_stack"), "%r11")
    emit2(st, "movq", "%rdi", "(%r11,%rax,8)")
    emit1(st, "incq", rt_tls("temp_len"))
    emit1(st, "jmp", ".Ltmpdone_" + str(done))
    emit(st, ".Ltmpslow_" + str(slow) + ":")
    emit1(st, "call", "pa_rc_temp")
    emit(st, ".Ltmpdone_" + str(done) + ":")


def emit_rc_temp_take(st: EmitState, f: Func, v: int) -> None:
    # backend/call_rc.cpp：RcTempTake 内联（栈顶命中/回扫/挤出）。
    slow: int = st.lc[0]
    st.lc[0] += 1
    scan_l: int = st.lc[0]
    st.lc[0] += 1
    loop_l: int = st.lc[0]
    st.lc[0] += 1
    found: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, v), "%rdi")
    emit1(st, "testq", "%rdi, %rdi")
    emit1(st, "je", ".Ltkdone_" + str(done))
    emit2(st, "movl", "-16(%rdi)", "%eax")
    emit2(st, "cmpl", "$0x80000000", "%eax")
    emit1(st, "je", ".Ltkdone_" + str(done))
    emit2(st, "cmpl", "$0", "pa_rc_stats_on_fast(%rip)")
    emit1(st, "jne", ".Ltkslow_" + str(slow))
    emit2(st, "movq", rt_tls("temp_len"), "%rax")
    emit1(st, "testq", "%rax, %rax")
    emit1(st, "jle", ".Ltkdone_" + str(done))
    emit2(st, "movq", rt_tls("temp_stack"), "%r11")
    emit2(st, "cmpq", "%rdi", "-8(%r11,%rax,8)")
    emit1(st, "jne", ".Ltkscan_" + str(scan_l))
    emit1(st, "decq", rt_tls("temp_len"))
    emit1(st, "jmp", ".Ltkdone_" + str(done))
    emit(st, ".Ltkscan_" + str(scan_l) + ":")
    emit2(st, "subq", "$2", "%rax")
    emit(st, ".Ltkloop_" + str(loop_l) + ":")
    emit1(st, "testq", "%rax, %rax")
    emit1(st, "jl", ".Ltkdone_" + str(done))
    emit2(st, "cmpq", "%rdi", "(%r11,%rax,8)")
    emit1(st, "je", ".Ltkfound_" + str(found))
    emit1(st, "decq", "%rax")
    emit1(st, "jmp", ".Ltkloop_" + str(loop_l))
    emit(st, ".Ltkfound_" + str(found) + ":")
    emit2(st, "movq", rt_tls("temp_len"), "%rdx")
    emit1(st, "decq", "%rdx")
    emit1(st, "movq", "%rdx, " + rt_tls("temp_len"))
    emit2(st, "movq", "(%r11,%rdx,8)", "%rdx")
    emit2(st, "movq", "%rdx", "(%r11,%rax,8)")
    emit1(st, "jmp", ".Ltkdone_" + str(done))
    emit(st, ".Ltkslow_" + str(slow) + ":")
    emit1(st, "call", "pa_rc_temp_take")
    emit(st, ".Ltkdone_" + str(done) + ":")


def emit_rc_mark(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call_rc.cpp：RcMark = return temp_len（一条 load）。
    emit2(st, "movq", rt_tls("temp_len"), "%rax")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        d: str = dst_mop(f, st, ins.dst)
        if d != "%rax":
            emit2(st, "movq", "%rax", d)


def emit_rc_cleanup(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call_rc.cpp：只内联「水位没变直接返回」这一条出口。
    skip: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "cmpq", rt_tls("temp_len"), "%rdi")
    emit1(st, "je", ".Lcln_" + str(skip))
    emit1(st, "call", "pa_rc_cleanup")
    emit(st, ".Lcln_" + str(skip) + ":")


def gen_call_rt(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if ins.rt == "pa_rc_inc":
        emit_inc(st, f, ins.uses[0])
        return
    if ins.rt == "pa_rc_dec":
        emit_dec(st, f, ins.uses[0])
        return
    if ins.rt == "pa_rc_temp":
        emit_rc_temp(st, f, ins.uses[0])
        return
    if ins.rt == "pa_rc_temp_take":
        emit_rc_temp_take(st, f, ins.uses[0])
        return
    if ins.rt == "pa_rc_mark":
        emit_rc_mark(st, f, ins)
        return
    if ins.rt == "pa_rc_cleanup":
        emit_rc_cleanup(st, f, ins)
        return
    if ins.rt == "pa_vt_shutdown" or ins.rt == "pa_gc_shutdown" or ins.rt == "pa_rc_shutdown":
        emit1(st, "call", ins.rt)
        return
    if ins.rt == "pa_print_f64":
        # backend/call_rt.cpp PrintF64：单个浮点实参走 %xmm0。
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit1(st, "call", ins.rt)
        return
    if ins.rt == "pa_fmt_f64":
        # backend GenRtF1I1：实参 0 是 double（xmm0），实参 1 是 spec 串（%rdi）。
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[0])
        emit1(st, "call", ins.rt)
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            df: str = dst_mop(f, st, ins.dst)
            if df != "%rax":
                emit2(st, "movq", "%rax", df)
        return
    if ins.rt == "pa_math_fabs":
        # backend GenRtF1：单 double 实参，返回值在 %xmm0。
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit1(st, "call", ins.rt)
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        return
    if ins.rt == "pa_round_f64":
        # backend GenRtF1I1：实参 0 是 double（xmm0），实参 1 是 ndigits（%rdi）。
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[0])
        emit1(st, "call", ins.rt)
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        return
    if ins.rt == "pa_eh_land":
        # stage0 backend/call_rt.cpp：landing pad 入口的展开包装指针由 personality
        # 放进 %rax（GR0），不占普通实参位，直接搬到第一个整型实参寄存器。
        emit2(st, "movq", "%rax", "%rdi")
        emit1(st, "call", ins.rt)
        return
    if ins.rt == "pa_big_from_f64":
        # backend GenRtF1：double 实参在 %xmm0；返回 big* 在 %rax。
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit1(st, "call", ins.rt)
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            dbf: str = dst_mop(f, st, ins.dst)
            if dbf != "%rax":
                emit2(st, "movq", "%rax", dbf)
        return
    if ins.rt == "pa_big_cmp_f64":
        # backend GenRtI1F1：实参 0 big* 走 %rdi，实参 1 double 走 %xmm0；
        # 返回值 int64 在 %rax。
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), ARG_REGS[0])
        emit2(st, "movsd", src_mop(f, st, ins.uses[1]), "%xmm0")
        emit1(st, "call", ins.rt)
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            dbc: str = dst_mop(f, st, ins.dst)
            if dbc != "%rax":
                emit2(st, "movq", "%rax", dbc)
        return
    if is_print_rt(ins.rt) == 1 or rt_is_generic(ins.rt) == 1:
        callee: str = ins.rt
        # R37 G11：dict[str, 标量] 的取/写/存在性走 _str 快入口。
        if (ins.rt == "pa_dict_get" or ins.rt == "pa_dict_set" or ins.rt == "pa_dict_contains") and len(ins.uses) > 0:
            aty0: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
            if strdict_fast_shape(aty0) == 1:
                if ins.rt == "pa_dict_get":
                    callee = "pa_dict_get_str"
                elif ins.rt == "pa_dict_set":
                    callee = "pa_dict_set_str"
                else:
                    callee = "pa_dict_contains_str"
        i: int = 0
        while i < len(ins.uses):
            emit2(st, "movq", src_mop(f, st, ins.uses[i]), ARG_REGS[i])
            i += 1
        emit1(st, "call", callee)
        if ins.dst >= 0:
            if f.use_count[ins.dst] > 0:
                d: str = dst_mop(f, st, ins.dst)
                dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
                # dict 取值全家（含 _str 快入口）运行时统一返回 int64：float 值
                # 是按位模式从 %rax 拿，不能读 %xmm0。
                if ins.rt == "pa_dict_get" or ins.rt == "pa_dict_get_or":
                    if d != "%rax":
                        emit2(st, "movq", "%rax", d)
                elif is_fp_ty(dty) == 1:
                    move_fp(st, d, "%xmm0")
                elif d != "%rax":
                    emit2(st, "movq", "%rax", d)
        return
    fail("unsupported call.rt: " + ins.rt)


# R37 G11：backend/call_inst.cpp strdict_fast_shape —— dict[str, 标量] / set[str]
# 的取/写/存在性调用换运行期快入口（符号替换，实参编组不变）。
def strdict_fast_shape(ty: str) -> int:
    if ty[0:5] != "dict[":
        return 0
    cpos: int = ty.find(",")
    if cpos < 0:
        return 0
    kt: str = ty[5:cpos]
    vt: str = ty[cpos + 2:len(ty) - 1]
    if kt != "str":
        return 0
    if vt == "int" or vt == "float" or vt == "bool":
        return 1
    return 0


def rt_is_generic(name: str) -> int:
    for nm in GENERIC_RTS:
        if nm == name:
            return 1
    return 0


def gen_list_new(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call.cpp gen_make_list（-O0 路径）：pa_list_new(n, kind) + 逐元素
    # pa_list_append(list, elem, heap_kind)。
    kind: int = container_elem_kind(ins.typ)
    d: str = dst_mop(f, st, ins.dst)
    emit2(st, "movq", "$" + str(len(ins.uses)), ARG_REGS[0])
    emit2(st, "movq", "$" + str(kind), ARG_REGS[1])
    emit1(st, "call", "pa_list_new")
    emit2(st, "movq", "%rax", d)
    i: int = 0
    while i < len(ins.uses):
        hk: int = kind
        if kind != 0 and kind != 1:
            hk = 2
            vt: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
            if vt == "float":
                hk = 4
            elif vt != "":
                et: int = ty_class(vt)
                if et == 1:
                    hk = 1
                elif et == 0:
                    hk = 0
        emit2(st, "movq", d, ARG_REGS[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[i]), ARG_REGS[1])
        emit2(st, "movq", "$" + str(hk), ARG_REGS[2])
        emit1(st, "call", "pa_list_append")
        i += 1


def gen_tuple_new(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/call.cpp gen_make_list（IrOp::MakeTuple，-O0 口径）三条路径：
    #   imm==0 且元素数 1..4 且全整型字 → 内联池快路径（gen_tuple_inline）；
    #   imm==1 且元素数 1..4 且全整型字 → pa_list_new_filled；
    #   其余 → pa_list_new + 逐元素 pa_list_append。
    n: int = len(ins.uses)
    d: str = dst_mop(f, st, ins.dst)
    kind: int = tuple_owner_kind(ins.typ)
    if kind == 3:
        kind = 2
    all_word: int = 1
    i: int = 0
    while i < n:
        vt: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
        if is_fp_ty(vt) == 1 or vt == "":
            all_word = 0
        i += 1
    if kind == 0 and n >= 1 and n <= 4 and all_word == 1:
        gen_tuple_new_inline(st, f, ins, d, n)
        return
    if kind == 1 and n >= 1 and n <= 4 and all_word == 1:
        emit2(st, "movq", "$" + str(n), ARG_REGS[0])
        emit2(st, "movq", "$1", ARG_REGS[1])
        ai: int = 0
        while ai < 4:
            if ai < n:
                emit2(st, "movq", src_mop(f, st, ins.uses[ai]), ARG_REGS[2 + ai])
            else:
                emit2(st, "movq", "$0", ARG_REGS[2 + ai])
            ai += 1
        emit1(st, "call", "pa_list_new_filled")
        emit2(st, "movq", "%rax", d)
        return
    emit2(st, "movq", "$" + str(n), ARG_REGS[0])
    emit2(st, "movq", "$" + str(kind), ARG_REGS[1])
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
                et2: int = ty_class(vt2)
                if et2 == 1:
                    hk = 1
                elif et2 == 0:
                    hk = 0
        emit2(st, "movq", d, ARG_REGS[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[i]), ARG_REGS[1])
        emit2(st, "movq", "$" + str(hk), ARG_REGS[2])
        emit1(st, "call", "pa_list_append")
        i += 1


def gen_tuple_new_inline(st: EmitState, f: Func, ins: Inst, d: str, n: int) -> None:
    # backend/inline_containers.cpp gen_tuple_inline：ITUPLE 默认开时 imm==0 的
    # 内联池快路径。标签分配顺序必须与 stage0 一致（slow/full/finish/done）。
    slow: str = ".Ltupslow_" + str(st.lc[0])
    st.lc[0] += 1
    full: str = ".Ltupfull_" + str(st.lc[0])
    st.lc[0] += 1
    finish: str = ".Ltupfinish_" + str(st.lc[0])
    st.lc[0] += 1
    done: str = ".Ltupdone_" + str(st.lc[0])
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
    base_ty: str = f.vtypes[ins.uses[0]]
    hk: int = container_elem_kind(base_ty)
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), ARG_REGS[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), ARG_REGS[1])
    emit2(st, "movq", src_mop(f, st, ins.uses[2]), ARG_REGS[2])
    emit2(st, "movq", "$" + str(hk), ARG_REGS[3])
    emit1(st, "call", "pa_list_set")


def gen_len(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops.cpp IrOp::Len（静态已知容器）：movq a,%rax; movq (%rax),%rax
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", "(%rax)", "%rax")
    d: str = dst_mop(f, st, ins.dst)
    if d != "%rax":
        emit2(st, "movq", "%rax", d)


