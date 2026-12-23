# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_nn.py —— M4 新增段（-O2 vreg_nonneg 进程内交接：lower 期位 +
# inline 拷贝 + asm 侧消费；div-const 判据与 stage0 一致）。
# 顺序契约：asm_o2.py → asm_nn.py → asm_o2_ra.py；基础非负位来自本函数的 FrameFacts。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── M4：vreg_nonneg（非负打标）进程内交接 ───────────────────────────────
# stage0 的 IRFunction::vreg_nonneg 由 lower 期 nonneg_of 决定（const.int>=0 / len /
# for-range 非负窗口的 load.slot / bin.and（任一侧非负）/ bin.shr（被移位数非负）/
# bin.mod（除数非负）），inline 期随 vmap 拷贝 callee 的位（cpp-final:src/opt/inline.cpp:276），
# 其余 -O2 优化遍只 resize/pad 0。IR 文本看不到这些位：pa 从**最终** IR 文本重算会
# 在「内联/折叠把 call 改写成非负 const.int」等形态上过度打标，div-const 判据就走
# mulhi 无符号快路径而 stage0 走有符号路径（M4 calls_div_args）。
# 交接：本函数的 frame.nonnegative 保存基础 vreg 非负位；inline 追加
# vreg 走函数自己的 inlined 稀疏表；asm 侧 -O2 覆盖文本重算值，-O0 不消费（契约产物
# 逐字节不变）。for-range 窗口位区间由本文件按确定性形状还原（既有），-O2 时
# 仅作「升级位」（池=0 时保留窗口派生的 1），不覆盖池的降级。


def inl_nn_flag(extra: InlineFacts, v: int) -> int:
    for i in range(len(extra.vregs)):
        if extra.vregs[i] == v:
            return extra.nonnegative[i]
    return 0


def asm_nn_text(f: Func, nv: int) -> list[int]:
    # 非负打标（复刻 stage0 lower 在 -O0 的 nonneg_of 子集，见 cpp-final:src/lower/idiom.cpp）：
    # 常数除数走 mulhi 快路径的判据就是它。add/mul/sub 不在内（i64 加法会回绕）；
    # load.slot 在 -O0 恒 0（nonneg_slots 只在 opt>=1 的 for-range 上打标）。
    # -O2 时这里的文本值只是「窗口/无池兜底」基底，主值由 o2_nn_apply 覆盖。
    nn: list[int] = zero_list(nv)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.dst < 0 or ins.dst >= nv:
                continue
            if ins.op == "const.int":
                if ins.ival >= 0:
                    nn[ins.dst] = 1
            elif ins.op == "bin.mod":
                if len(ins.uses) > 1 and nn[ins.uses[1]] == 1:
                    nn[ins.dst] = 1
            elif ins.op == "bin.and":
                if len(ins.uses) > 1 and (nn[ins.uses[0]] == 1 or nn[ins.uses[1]] == 1):
                    nn[ins.dst] = 1
            elif ins.op == "bin.shr":
                if len(ins.uses) > 0 and nn[ins.uses[0]] == 1:
                    nn[ins.dst] = 1
    return nn


def asm_nn_window_bits(f: Func, nv: int) -> list[int]:
    # M4：复刻 stage0 lower 期 nonneg_slots 窗口（cpp-final:src/lower/idiom.cpp
    # enter_nonneg_window）：for-range（起始值可证非负 + 常量步长 1）的计数
    # 器槽在条件/循环体内 load 到非负值。IR 文本无窗口元数据，按确定性形状
    # 还原：入口 store.slot C,<非负常量>；for.cond 块里 load.slot C 参与
    # cmp.lt；for.incr 块里 const 1 与 load.slot C 相加（增量）。块名是 lower
    # 保留的（while/其它循环没有 for.* 名），据此排除 while 计数器。
    seed: list[int] = zero_list(nv)
    # Neither the increment nor comparison witness can occur elsewhere.
    has_range: bool = False
    for block in f.blocks:
        if block.name.find("for.") >= 0:
            has_range = True
            break
    if not has_range:
        return seed
    d_op: list[str] = [""] * nv
    d_si: list[int] = neg_list(nv)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.dst >= 0 and ins.dst < nv:
                d_op[ins.dst] = ins.op
                d_si[ins.dst] = ins.sidx
    # Gather the three independent witnesses per slot once. Looking through
    # every block for each candidate store is quadratic in large dispatchers.
    ctr: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        in_range: int = bb.name.find("for.")
        for ins in bb.insts:
            if (ins.op == "store.slot" and ins.sidx >= 0 and ins.sidx < f.n_named and
                    len(ins.uses) > 0 and f.cdef_val[ins.uses[0]] >= 0):
                ctr[ins.sidx] = ctr[ins.sidx] | 1
            if in_range < 0:
                continue
            if ins.op == "bin.add" and len(ins.uses) > 1:
                u_a: int = ins.uses[0]
                u_b: int = ins.uses[1]
                if (f.cdef_val[u_a] == 1 and u_b < nv and d_op[u_b] == "load.slot" and
                        d_si[u_b] >= 0 and d_si[u_b] < f.n_named):
                    ctr[d_si[u_b]] = ctr[d_si[u_b]] | 2
                if (f.cdef_val[u_b] == 1 and u_a < nv and d_op[u_a] == "load.slot" and
                        d_si[u_a] >= 0 and d_si[u_a] < f.n_named):
                    ctr[d_si[u_a]] = ctr[d_si[u_a]] | 2
            if ins.op == "cmp.lt" and len(ins.uses) > 0:
                v_cmp: int = ins.uses[0]
                if v_cmp < nv and d_op[v_cmp] == "load.slot" and d_si[v_cmp] >= 0 and d_si[v_cmp] < f.n_named:
                    ctr[d_si[v_cmp]] = ctr[d_si[v_cmp]] | 4
    for bb in f.blocks:
        for ins in bb.insts:
            if (ins.op == "load.slot" and ins.dst >= 0 and ins.dst < nv and
                    ins.sidx >= 0 and ins.sidx < f.n_named and ctr[ins.sidx] == 7):
                seed[ins.dst] = 1
    return seed


def o2_nn_apply(f: Func, nn: list[int], seed: list[int]) -> None:
    # -O2：用 lower/inline 交出的位覆盖文本重算；for-range 窗口位只做升级
    # （池/拷贝=0 时保留窗口派生的 1；import 形成的派生 mod/and/shr 由 seed
    # 传递两遍得到）。无 lower 池（纯 IR 模式）→ 退回文本重算 + 窗口位。
    nv: int = f.nv
    flags: list[int] = f.frame.nonnegative
    n: int = len(flags)
    if n > nv:
        n = nv
    v: int = 0
    while v < nv:
        if seed[v] == 1:
            nn[v] = 1
        v += 1
    if f.plan.opt2 != 1 or n == 0:
        return
    win: list[int] = zero_list(nv)
    v = 0
    while v < nv:
        win[v] = seed[v]
        v += 1
    p: int = 0
    while p < 2:
        for bb in f.blocks:
            for ins in bb.insts:
                if ins.dst < 0 or ins.dst >= nv:
                    continue
                if ins.op == "bin.mod":
                    if len(ins.uses) > 1 and win[ins.uses[1]] == 1:
                        win[ins.dst] = 1
                elif ins.op == "bin.and":
                    if len(ins.uses) > 1 and (win[ins.uses[0]] == 1 or win[ins.uses[1]] == 1):
                        win[ins.dst] = 1
                elif ins.op == "bin.shr":
                    if len(ins.uses) > 0 and win[ins.uses[0]] == 1:
                        win[ins.dst] = 1
        p += 1
    v = 0
    while v < n:
        fl: int = flags[v]
        if win[v] == 1:
            fl = 1
        nn[v] = fl
        v += 1
    while v < nv:
        fl = inl_nn_flag(f.inlined, v)
        if win[v] == 1:
            fl = 1
        nn[v] = fl
        v += 1


def asm_nn_window(f: Func, nn: list[int]) -> None:
    # M4：窗口位先按原语义并进文本重算值（-O0 契约：只看 load.slot
    # 种子，不传递——stage0 -O0 的窗口关闭），再走 -O2 交接覆盖。
    seed: list[int] = asm_nn_window_bits(f, f.nv)
    v: int = 0
    while v < f.nv:
        if seed[v] == 1:
            nn[v] = 1
        v += 1
    o2_nn_apply(f, nn, seed)

# Exact unsigned upper bound, or -1 when the sign or bound is unknown.
def word_ceiling(f: Func, st: EmitState, v: int) -> int:
    if v < 0 or f.def_count[v] != 1 or f.vtypes[v] != "int":
        return -1
    if f.cdef_val[v] >= 0:
        return f.cdef_val[v]
    if st.cur_pos < 1 or st.cur_pos >= len(st.cur_insts):
        return -1
    op: Inst = st.cur_insts[st.cur_pos-1]
    if op.dst != v or len(op.uses) != 2 or op.uses[1] < 0:
        return -1
    k: int = f.cdef_val[op.uses[1]]
    if op.op == "bin.mod" and k > 0:
        return k - 1
    if op.op == "bin.and" and k >= 0:
        return k
    return -1


# Test x % d == 0 without materializing a remainder. Odd d has an inverse
# modulo 2^64. Its signed multiples correspond exactly to quotients in
# [-floor(INT64_MAX/d), floor(INT64_MAX/d)] (odd d>1 cannot divide MIN).
def odd_divisible(st: EmitState, f: Func, rows: list[Inst], i: int) -> bool:
    if i + 3 != len(rows) or f.types.tagged == 1:
        return False
    x: Inst = rows[i]
    test: Inst = rows[i+1]
    br: Inst = rows[i+2]
    if x.typ != "int" or len(x.uses) != 2 or x.dst < 0 or test.op not in ["cmp.eq", "cmp.ne"]:
        return False
    if br.op != "branch" or len(br.uses) != 1 or test.dst < 0 or br.uses[0] != test.dst:
        return False
    if f.def_count[x.dst] != 1 or f.def_count[test.dst] != 1:
        return False
    if not single_use_in_block(f, x.dst) or not single_use_in_block(f, test.dst):
        return False
    zero: int = other_operand(test, x.dst)
    if zero < 0 or f.cdef_val[zero] != 0 or f.vtypes[zero] != "int" or x.uses[0] < 0 or x.uses[1] < 0:
        return False
    d: int = f.cdef_val[x.uses[1]]
    if f.vtypes[x.uses[0]] != "int" or f.vtypes[x.uses[1]] != "int" or d <= 1 or d > 2147483647 or (d & 1) == 0:
        return False
    inv: int = 1
    for bit in range(6):
        inv = u_mul64_asm(inv, 2 - u_mul64_asm(inv, d))
    half: int = 9223372036854775807 // d
    set_loc(st, f, x.line, x.origin)
    move_to(st, "%rax", src_mop(f, st, x.uses[0]))
    emit2(st, "imulq", emit_ro_const64(st, inv) + "(%rip)", "%rax")
    emit2(st, "addq", emit_ro_const64(st, half) + "(%rip)", "%rax")
    emit2(st, "cmpq", emit_ro_const64(st, 2 * half) + "(%rip)", "%rax")
    name: str = "cmp.le" if test.op == "cmp.eq" else "cmp.gt"
    o2_emit_cmp_branch_int(st, f, br, 1, cmp_kind(name))
    return True


def int_select_enabled(f: Func) -> int:
    if f.plan.opt2 != 1:
        return 0
    if f.plan.target != "x86_64-sysv" and f.plan.target != "x86_64-win64":
        return 0
    if f.types.tagged != 0:
        return 0
    if f.is_gen != 0 or f.is_gen_wrapper != 0:
        return 0
    return 1


def int_const_value(f: Func, v: int) -> int:
    # gimm_val 保留负数 int32 常量；cdef_val 的 -1 同时是未知哨兵，
    # 只在非负值（以及 2^31 这类 gimm 不覆盖的宽常量）上回退。
    if v < 0 or v >= len(f.cdef_val):
        return BIG
    if v < len(f.gimm_val) and f.gimm_val[v] != BIG:
        return f.gimm_val[v]
    c: int = f.cdef_val[v]
    if c >= 0:
        return c
    return BIG


def int_test_branch(st: EmitState, f: Func, rows: list[Inst], i: int) -> bool:
    # x % 2^k == 0 / (x & mask) == 0 与 branch 融合为 testq+jcc；
    # 保留 odd_divisible 的奇数除数路径，二者按除数奇偶/操作码互斥。
    if int_select_enabled(f) == 0:
        return False
    if i + 3 != len(rows):
        return False
    x: Inst = rows[i]
    test: Inst = rows[i + 1]
    br: Inst = rows[i + 2]
    if x.op != "bin.mod" and x.op != "bin.and":
        return False
    if x.typ != "int" or x.dst < 0 or len(x.uses) != 2:
        return False
    if test.op not in ("cmp.eq", "cmp.ne") or len(test.uses) != 2 or test.dst < 0:
        return False
    if br.op != "branch" or len(br.uses) != 1 or br.uses[0] != test.dst:
        return False
    if (x.line != test.line or x.origin != test.origin or
            x.line != br.line or x.origin != br.origin):
        return False
    if f.def_count[x.dst] != 1 or f.def_count[test.dst] != 1:
        return False
    if not single_use_in_block(f, x.dst) or not single_use_in_block(f, test.dst):
        return False
    zero: int = other_operand(test, x.dst)
    if (zero < 0 or zero >= len(f.vtypes) or f.vtypes[zero] != "int" or
            int_const_value(f, zero) != 0):
        return False
    src: int = -1
    mask: int = -1
    if x.op == "bin.mod":
        c: int = x.uses[1]
        d: int = int_const_value(f, c)
        if (d <= 1 or d > 2147483648 or (d & (d - 1)) != 0 or
                c < 0 or c >= len(f.vtypes) or f.vtypes[c] != "int"):
            return False
        src = x.uses[0]
        mask = d - 1
    else:
        c0: int = x.uses[0]
        c1: int = x.uses[1]
        if c0 < 0 or c1 < 0 or c0 >= len(f.vtypes) or c1 >= len(f.vtypes):
            return False
        if f.vtypes[c0] != "int" or f.vtypes[c1] != "int":
            return False
        v0: int = int_const_value(f, c0)
        v1: int = int_const_value(f, c1)
        if v0 != BIG and v1 == BIG:
            mask = v0
            src = c1
        elif v1 != BIG and v0 == BIG:
            mask = v1
            src = c0
        else:
            return False
        if mask == 0 or mask < -2147483648 or mask > 2147483647:
            return False
    if src < 0 or src >= len(f.vtypes) or f.vtypes[src] != "int":
        return False
    if int_const_value(f, src) != BIG:
        return False
    sa: str = src_mop(f, st, src)
    if len(sa) == 0 or sa[0] == "$":
        return False
    set_loc(st, f, x.line, x.origin)
    emit2(st, "testq", "$" + str(mask), sa)
    o2_emit_cmp_branch_int(st, f, br, 0, cmp_kind(test.op))
    return True


def int_affine_lea(st: EmitState, m: Module, f: Func, b: Block, i: int) -> int:
    # 仅单用、无跨块的 int `mul const` 紧接 `add const`，且源/目标均为寄存器。
    # LEA 的 64 位加法回绕与 imul/add 等价；系数只接受可编码的 1/2/3/4/5/8/9。
    if int_select_enabled(f) == 0:
        return 0
    rows: list[Inst] = b.insts
    if i + 1 >= len(rows):
        return 0
    mul: Inst = rows[i]
    add: Inst = rows[i + 1]
    if mul.op != "bin.mul" or (add.op != "bin.add" and add.op != "bin.sub"):
        return 0
    if mul.typ != "int" or add.typ != "int" or mul.dst < 0 or add.dst < 0:
        return 0
    if len(mul.uses) != 2 or len(add.uses) != 2 or mul.dst == add.dst:
        return 0
    if mul.line != add.line or mul.origin != add.origin:
        return 0
    if f.def_count[mul.dst] != 1 or f.use_count[mul.dst] != 1 or f.cross_block[mul.dst] != 0:
        return 0
    if add.op == "bin.sub":
        if add.uses[0] != mul.dst or add.uses[1] == mul.dst:
            return 0
        k_v: int = add.uses[1]
    elif add.uses[0] == mul.dst and add.uses[1] != mul.dst:
        k_v = add.uses[1]
    elif add.uses[1] == mul.dst and add.uses[0] != mul.dst:
        k_v = add.uses[0]
    else:
        return 0
    if k_v < 0 or k_v >= len(f.vtypes) or f.vtypes[k_v] != "int":
        return 0
    k: int = int_const_value(f, k_v)
    if k == BIG:
        return 0
    if add.op == "bin.sub":
        k = 0 - k
    if k < -2147483648 or k > 2147483647:
        return 0
    c0: int = mul.uses[0]
    c1: int = mul.uses[1]
    if c0 < 0 or c1 < 0 or c0 >= len(f.vtypes) or c1 >= len(f.vtypes):
        return 0
    if f.vtypes[c0] != "int" or f.vtypes[c1] != "int":
        return 0
    v0: int = int_const_value(f, c0)
    v1: int = int_const_value(f, c1)
    if v0 != BIG and v1 == BIG:
        c: int = v0
        src: int = c1
    elif v1 != BIG and v0 == BIG:
        c = v1
        src = c0
    else:
        return 0
    if c != 1 and c != 2 and c != 3 and c != 4 and c != 5 and c != 8 and c != 9:
        return 0
    if c == 1 and k == 0:
        return 0
    if src < 0 or src >= len(f.vtypes) or f.vtypes[src] != "int":
        return 0
    if int_const_value(f, src) != BIG:
        return 0
    sa: str = src_mop(f, st, src)
    if len(sa) == 0 or sa[0] != "%" or sa.startswith("%xmm"):
        return 0
    d: str = dst_mop(f, st, add.dst)
    fuse_code: int = 0
    if len(d) == 0 or d[0] != "%" or d.startswith("%xmm"):
        # 常见 -O2 形态：add 结果紧邻下一次使用，正常路径由 o2_fuse_plan
        # 把它放进 %rax；这里复用同一判据，避免 LEA 写不进内存目标。
        fuse_code = o2_fuse_plan(st, m, f, b, i + 1, -1)
        if fuse_code != 1:
            st.dst_loc = ""
            return 0
        d = dst_mop(f, st, add.dst)
    if len(d) == 0 or d[0] != "%" or d.startswith("%xmm"):
        st.dst_loc = ""
        return 0
    set_loc(st, f, mul.line, mul.origin)
    if c == 1:
        emit2(st, "leaq", str(k) + "(" + sa + ")", d)
    elif c == 2 or c == 3 or c == 5 or c == 9:
        emit2(st, "leaq", str(k) + "(" + sa + "," + sa + "," + str(c - 1) + ")", d)
    else:
        emit2(st, "leaq", str(k) + "(," + sa + "," + str(c) + ")", d)
    if fuse_code == 1:
        o2_fuse_after(st, m, b, i + 1, fuse_code)
    return 2


def emit_nn_mulhi(st: EmitState, mode: int, sa: str, d: int, mg: list[int]) -> int:
    hm: int = mg[1]
    hs: int = mg[2]
    # mulq 会改写 %rax（低半积）。取模要再减一次被除数，被除数本身就在
    # %rax 时（上一条结果别名到 %rax 是常态，如 `(i % 5) % 3` 的内层）
    # 必须先存进 %r9；否则 `movq %rax, %rax` 是空操作，减的是被破坏的
    # 值（stage0 cpp-final:src/backend/div_const.cpp 的 src_is_rax 同判据，发射顺序同）。
    src_is_rax: bool = False
    if mode == DIV_MODE_MOD and sa == "%rax":
        src_is_rax = True
        emit2(st, "movq", "%rax", "%r9")
    if st.abi.gnu_cfi == 1:
        lab: str = emit_ro_const64(st, hm)
        emit1(st, "mulq", lab + "(%rip)")
    else:
        emit1(st, "movabsq", "$" + hex64_16(hm) + ", %r10")
        emit1(st, "mulq", "%r10")
    if hs > 0:
        emit_imm_i(st, "shrq", hs, "%rdx")
    if mode != DIV_MODE_MOD:
        emit2(st, "movq", "%rdx", "%rax")
        return 1
    emit_imm_i(st, "imulq", d, "%rdx")
    if src_is_rax:
        emit2(st, "subq", "%rdx", "%r9")
        emit2(st, "movq", "%r9", "%rax")
    else:
        emit2(st, "movq", sa, "%rax")
        emit2(st, "subq", "%rdx", "%rax")
    return 1
def gen_vcall_static(st: EmitState, f: Func, ins: Inst) -> None:
    # cpp-final:src/backend/vcall_inline.cpp 的 VCallStatic 形态：self（uses[0]）只用于
    # 取 vtable，实参从 uses[1] 起按普通 ABI 装填（静态方法不占 receiver 位）。
    types: list[str] = []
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
        off: int = locs[k - 1][2]
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[k])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        k += 1
    a0: str = st.abi.arg_int[0]
    move_to(st, a0, src_mop(f, st, ins.uses[0]))
    emit2(st, "movq", "(" + a0 + ")", "%r11")
    k = 1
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
    if f.types.tagged == 1:
        abi_ptag_clear_r10(st)
    if f.plan.opt2 == 0:
        emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", "*" + str(ins.ival * 8) + "(%r11)")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            move_fp(st, d, "%xmm0")
        elif d != "%rax":
            emit2(st, "movq", "%rax", d)
