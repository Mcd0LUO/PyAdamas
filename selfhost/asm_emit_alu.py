# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_emit_alu.py —— selfhost/asm_emit.py 第 1/2 段（原行 1-1127，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：asm_emit_alu.py → asm_emit.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def emit_dec(st: EmitState, f: Func, v: int) -> None:
    decle1: int = st.lc[0]
    st.lc[0] += 1
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    check: int = is_str_ty(f, v)
    emit2(st, "movq", src_mop(f, st, v), "%rdi")
    emit1(st, "testq", "%rdi, %rdi")
    emit1(st, "je", ".Ldecslow_" + str(slow))
    emit2(st, "cmpl", "$0", "pa_gc_phase_fast(%rip)")
    emit1(st, "jne", ".Ldecslow_" + str(slow))
    emit2(st, "movl", "-16(%rdi)", "%eax")
    if check == 1:
        emit2(st, "cmpl", "$0x80000000", "%eax")
        emit1(st, "je", ".Ldecdone_" + str(done))
        emit2(st, "cmpl", "$1", "%eax")
        emit1(st, "jle", ".Ldecslow_" + str(slow))
        emit2(st, "subl", "$1", "%eax")
        emit2(st, "movl", "%eax", "-16(%rdi)")
        emit1(st, "jmp", ".Ldecdone_" + str(done))
    else:
        emit2(st, "subl", "$1", "%eax")
        emit1(st, "jle", ".Ldecle1_" + str(decle1))
        emit2(st, "movl", "%eax", "-16(%rdi)")
        emit1(st, "jmp", ".Ldecdone_" + str(done))
        emit(st, ".Ldecle1_" + str(decle1) + ":")
        emit(st, "jo .Ldecdone_" + str(done))
    emit(st, ".Ldecslow_" + str(slow) + ":")
    emit1(st, "call", "pa_rc_dec_slow")
    emit(st, ".Ldecdone_" + str(done) + ":")

# ── R57 T-COV async：生成器/协程元数据装配（canonical 侧通道）────────────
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
    if ins.typ == "bool":
        gen_convert_bool(st, f, ins)
        return
    if ins.typ == "int":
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
        if from_ty == "None":
            # R50：None → str（stage0 ops_cmp.cpp：无实参 pa_str_from_none）。
            emit1(st, "call", "pa_str_from_none")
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

def gen_convert_bool(st: EmitState, f: Func, ins: Inst) -> None:
    # backend/ops_cmp.cpp gen_convert 的 Bool 目标分支：
    #   emit_truth(in.a, "%al") → movzbq %al,%rax → movq %rax,dst。
    # emit_truth 按源静态类型分派（float / 堆真值 / 其余机器字）。
    from_ty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    d: str = dst_mop(f, st, ins.dst)
    sa: str = src_mop(f, st, ins.uses[0])
    if is_fp_ty(from_ty) == 1:
        move_fp(st, "%xmm0", sa)
        emit1(st, "xorpd", "%xmm1, %xmm1")
        emit2(st, "ucomisd", "%xmm1", "%xmm0")
        emit1(st, "setne", "%al")
        emit1(st, "setp", "%cl")
        emit2(st, "orb", "%cl", "%al")
        emit2(st, "movzbq", "%al", "%rax")
        emit2(st, "movq", "%rax", d)
        return
    if is_heap_truth_ty(from_ty) == 1:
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
    # R61 M4：stage0 -O2 的落点省跳（backend/fuse.cpp gen_cmp_branch_fp）。
    o2_emit_cmp_branch_fp_tail(st, f, br, kind, jcc, inv, ordered)

def gen_const(st: EmitState, f: Func, ins: Inst) -> None:
    d: str = dst_mop(f, st, ins.dst)
    if ins.op == "const.none":
        move_to(st, d, "$0")
        # R51 P3：None 在 unknown 域仍是裸 0，tag 落 INT（type_tags=0 口径）。
        emit_tag_imm(st, f, ins.dst, 1)
        return
    v: int = ins.ival
    # R51 P3：tag 先写（stage0 ops.cpp gen_const_int 同一发射顺序）。
    emit_tag_imm(st, f, ins.dst, 1)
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
    # R51 P3：unknown 槽不走别名优化（别名只搬 payload 会丢 tag），
    # 老老实实搬 payload + tag 两个字（stage0 ops.cpp gen_load_slot）。
    if slot_tagged(f, ins.sidx) == 1:
        move_to(st, dst_mop(f, st, ins.dst), slot_mop(f, ins.sidx))
        if vreg_tagged(f, ins.dst) == 1:
            move_to(st, tag_mem(f, ins.dst), slot_tag_mem(f, ins.sidx))
        else:
            emit_tag_imm(st, f, ins.dst, 0)
        return
    # R62 M4 形参入口 ABI 寄存器直通（stage0 backend/ops.cpp gen_load_slot）。
    if pin_load_slot(st, f, ins) == 1:
        return
    sop: str = slot_mop(f, ins.sidx)
    if st.dst_loc == "" and ins.dst >= 0 and f.use_count[ins.dst] == 1 and f.cross_block[ins.dst] == 0:
        # -O0：只有提升到寄存器的槽才走「单次使用别名」；内存槽照常搬一次。
        # R61 M4：stage0 -O2 放宽到内存槽（backend/ops.cpp 的 opt_ >= 1 || sop 是寄存器），
        # 使用点直接吃槽内存操作数，省掉「搬一次再读」。
        ok_alias: int = 0
        if f.slot_reg[ins.sidx] != "":
            ok_alias = 1
        elif ASM_OPT2[0] == 1:
            ok_alias = 1
        if ok_alias == 1:
            if slot_alias_ok(st, f, ins) == 1:
                st.alias[ins.dst] = sop
                st.alias_gen[ins.dst] = st.gen
                st.alias_set.append(ins.dst)
                return
    move_to(st, dst_mop(f, st, ins.dst), sop)

def gen_store_slot(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    move_to(st, slot_mop(f, ins.sidx), src_mop(f, st, ins.uses[0]))
    # R51 P3：unknown 槽写入同时写 tag 字。
    if slot_tagged(f, ins.sidx) == 1:
        move_to(st, slot_tag_mem(f, ins.sidx), tag_src(f, ins.uses[0]))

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
        # R48 P0：R35 DIVPOW2WIDE —— 除数不一定以立即数操作数出现：超出 imm32
        # 的常量（典型 2^31）会被物化成寄存器/槽的 ConstInt vreg。定义唯一且是
        # ConstInt 时按同一常量处理，才能把 `% 2147483648` 从 idivq 降成一条 AND
        # （stage0 backend/div_const.cpp gen_div_const 同判据）。
        if len(ins.uses) < 2:
            return 0
        bv: int = ins.uses[1]
        if bv < 0 or bv >= len(f.cdef_val) or f.cdef_val[bv] == -1:
            return 0
        d: int = f.cdef_val[bv]
    else:
        d: int = sv[1]
    if d == 0 or d == -1 or d == -9223372036854775807 - 1:
        return 0
    if d < -2147483648 or d > 2147483647:
        # 只有正 2 的幂放宽到 2^31（掩码 d-1 仍可用 imm32 编码）。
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
            # R61 M4：目标位置是 xmm 寄存器时把左操作数装进去就地算
            # （backend/ops.cpp gen_bin_fp 的 opt_ >= 1 快路径）。
            if o2_fp_bin_inplace(st, d, sa, sb, mn) == 1:
                return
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
        # R63 M4 RA：目标位置就是左操作数寄存器时，正 2 的幂除数/取模就地算
        # （stage0 backend/ops.cpp gen_bin 的 opt_>=2 && INT_INPLACE_DIV 段）：
        # `n = n // 2` 从 mov/sar/mov 三条变一条 sarq。只接 >1 的正 2 的幂；
        # 上限与 DIVPOW2WIDE 同口径（2^31）。
        if ASM_OPT2[0] == 1 and len(d) > 0 and d[0] == "%" and sa == d:
            sv0: list[int] = imm_parse(sb)
            if sv0[0] == 1:
                cdiv0: int = sv0[1]
                if (cdiv0 > 1 and cdiv0 <= 2147483648 and
                        (cdiv0 & (cdiv0 - 1)) == 0):
                    if bop == BIN_MOD:
                        emit_imm_i(st, "andq", cdiv0 - 1, d)
                    else:
                        emit_imm_i(st, "sarq", pow2_log2_i(cdiv0), d)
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
        emit2(st, "movq", sa, ARG_REGS[0])
        emit2(st, "movq", sb, ARG_REGS[1])
        emit1(st, "call", "pa_pow_i64")
        move_to(st, d, "%rax")
        return
    mn: str = bin_mnem(bop)
    if len(d) > 0 and d[0] == "%" and sa == d:
        emit2(st, mn, sb, d)
        return
    # R63 M4 RA：右操作数已经在 %rax（紧邻 CallDirect 返回值经 alias 传进来）时，
    # 交换律 Bin 把两个操作数换过来就地算（stage0 backend/ops.cpp gen_bin 同段）：
    # `mov 槽,%rax; imul %rax,%rax`（语义错）→ `imul 槽,%rax`，且省一条 mov。
    if (ASM_OPT2[0] == 1 and sb == "%rax" and sa != "%rax" and
            (bop == BIN_ADD or bop == BIN_MUL or bop == BIN_BITAND or
             bop == BIN_BITOR or bop == BIN_BITXOR)):
        emit2(st, mn, sa, "%rax")
        move_to(st, d, "%rax")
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
        if is_heap_truth_ty(oty) == 1:
            gen_un_not_heap(st, f, ins)
            return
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
    # R61 M4：stage0 -O2 慢路落点省跳（backend/ops_cmp.cpp gen_cmp_strconst_branch）。
    o2_emit_str_slow_branch(st, f, br, eq)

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
    # R61 M4：stage0 -O2 的落点省跳（backend/fuse.cpp gen_cmp_branch）。
    is_u64: int = 0
    if aty == "u64":
        is_u64 = 1
    o2_emit_cmp_branch_int(st, f, br, is_u64, ins.ival)
