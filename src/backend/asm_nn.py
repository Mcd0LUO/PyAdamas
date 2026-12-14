# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_nn.py —— R70 M4 新增段（-O2 vreg_nonneg 进程内交接：lower 期位 +
# inline 拷贝 + asm 侧消费；div-const 判据与 stage0 一致）。
# 顺序契约：asm_o2.py → asm_nn.py → asm_o2_ra.py（依赖 asm_o2a 的 ASM_OPT2 与 lower
# 组的 NN 池/opt_inline 的 inl_nn_add；函数调用在模块加载后，-O0 零调用）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R70 M4：vreg_nonneg（非负打标）进程内交接 ───────────────────────────────
# stage0 的 IRFunction::vreg_nonneg 由 lower 期 nonneg_of 决定（const.int>=0 / len /
# for-range 非负窗口的 load.slot / bin.and（任一侧非负）/ bin.shr（被移位数非负）/
# bin.mod（除数非负）），inline 期随 vmap 拷贝 callee 的位（src/opt/inline.cpp:276），
# 其余 -O2 优化遍只 resize/pad 0。IR 文本看不到这些位：pa 从**最终** IR 文本重算会
# 在「内联/折叠把 call 改写成非负 const.int」等形态上过度打标，div-const 判据就走
# mulhi 无符号快路径而 stage0 走有符号路径（M4 calls_div_args）。
# 交接（仿 R68 SLUNK/VMP）：lower_base_a 的 NN 池给每函数基础 vreg 位；inline 追加
# vreg 走本文件的 INL_NN 稀疏表；asm 侧 -O2 覆盖文本重算值，-O0 不消费（契约产物
# 逐字节不变）。for-range 窗口位区间由本文件按确定性形状还原（R66 既有），-O2 时
# 仅作「升级位」（池=0 时保留窗口派生的 1），不覆盖池的降级。


# inline 追加 vreg 的 nn 稀疏表（与 asm_o2a 的 INL_VMP_V/INL_VMP_F 同型；
# 每 (vreg, flag) 对，vreg 号为绝对编号）。由 opt_inline 在 vmap 建立时登记、
# asm 侧 o2_nn_apply 按 f.idx 取用；inl_vmp_reset 顺带重置（同一生命期）。
INL_NN_V: list[list[int]] = []
INL_NN_F: list[list[int]] = []


def inl_nn_reset(nf: int) -> None:
    while len(INL_NN_V) > 0:
        INL_NN_V.pop()
    while len(INL_NN_F) > 0:
        INL_NN_F.pop()
    i: int = 0
    while i < nf:
        INL_NN_V.append([])
        INL_NN_F.append([])
        i += 1


def inl_nn_add(fi: int, v: int, fl: int) -> None:
    INL_NN_V[fi].append(v)
    INL_NN_F[fi].append(fl)


def inl_nn_flag(fi: int, v: int) -> int:
    # 调用方 inline 追加 vreg 的位（无登记 = 0，与 C++ 优化遍新建 vreg 补 0 同口径）。
    if fi < 0 or fi >= len(INL_NN_V):
        return 0
    i: int = 0
    while i < len(INL_NN_V[fi]):
        if INL_NN_V[fi][i] == v:
            return INL_NN_F[fi][i]
        i += 1
    return 0


def inl_nn_callee_flag(fi: int, v: int) -> int:
    # inline 前 callee 的终态位：基础 vreg 取 lower 池（含 early-release 追加），
    # 之前 inline 追加的 vreg 取本表（C++ inline_at 读的是 callee.vreg_nonneg）。
    fl: int = inl_nn_flag(fi, v)
    if fl == 1:
        return 1
    return lower_vreg_nn_flag(fi, v)


def asm_nn_text(f: Func, nv: int) -> list[int]:
    # 非负打标（复刻 stage0 lower 在 -O0 的 nonneg_of 子集，见 src/lower/idiom.cpp）：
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
    # R66 M4：复刻 stage0 lower 期 nonneg_slots 窗口（src/lower/idiom.cpp
    # enter_nonneg_window）：for-range（起始值可证非负 + 常量步长 1）的计数
    # 器槽在条件/循环体内 load 到非负值。IR 文本无窗口元数据，按确定性形状
    # 还原：入口 store.slot C,<非负常量>；for.cond 块里 load.slot C 参与
    # cmp.lt；for.incr 块里 const 1 与 load.slot C 相加（增量）。块名是 lower
    # 保留的（while/其它循环没有 for.* 名），据此排除 while 计数器。
    seed: list[int] = zero_list(nv)
    # Neither the increment nor comparison witness can occur elsewhere.
    has_range: int = 0
    for block in f.blocks:
        if block.name.find("for.") >= 0:
            has_range = 1
            break
    if has_range == 0:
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
    flags: list[int] = lower_vreg_nn_flags(f.idx)
    n: int = len(flags)
    if n > nv:
        n = nv
    v: int = 0
    while v < nv:
        if seed[v] == 1:
            nn[v] = 1
        v += 1
    if ASM_OPT2[0] != 1 or n == 0:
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
        fl = inl_nn_flag(f.idx, v)
        if win[v] == 1:
            fl = 1
        nn[v] = fl
        v += 1


def asm_nn_window(f: Func, nn: list[int]) -> None:
    # R66/R70 M4：窗口位先按原语义并进文本重算值（-O0 契约：只看 load.slot
    # 种子，不传递——stage0 -O0 的窗口关闭），再走 -O2 交接覆盖。
    seed: list[int] = asm_nn_window_bits(f, f.nv)
    v: int = 0
    while v < f.nv:
        if seed[v] == 1:
            nn[v] = 1
        v += 1
    o2_nn_apply(f, nn, seed)

def emit_nn_mulhi(st: EmitState, mode: int, sa: str, d: int, mg: list[int]) -> int:
    hm: int = mg[1]
    hs: int = mg[2]
    # mulq 会改写 %rax（低半积）。取模要再减一次被除数，被除数本身就在
    # %rax 时（上一条结果别名到 %rax 是常态，如 `(i % 5) % 3` 的内层）
    # 必须先存进 %r9；否则 `movq %rax, %rax` 是空操作，减的是被破坏的
    # 值（stage0 backend/div_const.cpp 的 src_is_rax 同判据，发射顺序同）。
    src_is_rax: int = 0
    if mode == DIV_MODE_MOD and sa == "%rax":
        src_is_rax = 1
        emit2(st, "movq", "%rax", "%r9")
    lab: str = emit_ro_const64(st, hm)
    emit1(st, "mulq", lab + "(%rip)")
    if hs > 0:
        emit_imm_i(st, "shrq", hs, "%rdx")
    if mode != DIV_MODE_MOD:
        emit2(st, "movq", "%rdx", "%rax")
        return 1
    emit_imm_i(st, "imulq", d, "%rdx")
    if src_is_rax == 1:
        emit2(st, "subq", "%rdx", "%r9")
        emit2(st, "movq", "%r9", "%rax")
    else:
        emit2(st, "movq", sa, "%rax")
        emit2(st, "subq", "%rdx", "%rax")
    return 1
def gen_vcall_static(st: EmitState, f: Func, ins: Inst) -> None:
    # R89：backend/vcall_inline.cpp 的 VCallStatic 形态：self（uses[0]）只用于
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
    locs: list[list[int]] = classify_args(types)
    k = 1
    while k < len(ins.uses):
        off: int = locs[k - 1][2]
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
        fp: int = locs[k - 1][0]
        reg: int = locs[k - 1][1]
        if reg >= 0:
            s3: str = src_mop(f, st, ins.uses[k])
            if fp == 1:
                move_fp(st, "%xmm" + str(reg), s3)
            else:
                emit2(st, "movq", s3, ARG_REGS[reg])
        k += 1
    emit1(st, "xorl", "%r10d, %r10d")
    if asm_type_tags() == 1:
        emit2(st, "movq", "$0", TLS_PTAG_IN)
        emit2(st, "movq", "$0", TLS_PTAG_LEN)
    if ASM_OPT2[0] == 0:
        emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", "*" + str(ins.ival * 8) + "(%r11)")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            move_fp(st, d, "%xmm0")
        elif d != "%rax":
            emit2(st, "movq", "%rax", d)
