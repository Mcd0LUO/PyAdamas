# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_ra.py —— M4 新增段：-O2 caller-saved 变量池。
# stage0 cpp-final:src/backend/regalloc_temp.cpp assign_global_vreg_regs 的 caller 池段逐位复刻：
# callee-saved 池排满后，单定义、非拷贝定义、int/bool 的跨块 vreg 若「定义块到每个
# 使用块的每条路径」都没有写 caller 池寄存器的指令（块级 must-clean 数据流），
# 就放进 caller-saved 变量池（SysV 只有 %r11，见 target_abi.cpp kSysVVarCaller）。
# 破坏指令 = 不满足 temp_reg_op_ok 的指令（调用/整数除模/容器分配/虚拟调用…）与
# 泛型 Cmp 的非数值操作数（str/unknown 比较快路径借 %r10/%r11）。
# 门控：stage0 由 PYADAMAS_RA_CALLER=1 显式开启（默认关）；pa 侧读同一个环境变量，
# 因此默认 -O2 / -O0 产物逐字节不变（-O0 路径零调用：ASM_OPT2 门控内才会走到）。
# 帧布局/cfi 不受影响：%r11 是 caller-saved，不需要进 saved_regs/序言保存。
# 顺序契约：asm_o2.py → asm_o2_ra.py（o2_assign_global_vregs 运行时调 ra_caller_assign）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

import os

# stage0 cpp-final:src/common/target_abi.cpp kSysVVarCaller（Win64 池为空；pa 只发 SysV）。
RA_VAR_CALLER: list[str] = ["%r11"]
RA_N_VAR_CALLER: int = 1
# PYADAMAS_RA_CALLER 门控（默认关，与 stage0 regalloc_temp.cpp ra_caller_on 同口径）。
def ra_ty_num(t: str) -> int:
    # stage0 TyKind::Int/Bool/Float：整型（含 i8..u64 定宽）、bool、float 都算数值。
    if t in ("int", "bool", "float"):
        return 1
    return is_fixed_ty_a(t)


def ra_cmp_nonnum(f: Func, ins: Inst) -> bool:
    # stage0：Cmp 的操作数不是 Int/Bool/Float 时为非数值比较（str/unknown 快路径
    # 把 data 指针装进 %r10/%r11 逐字节比较，会破坏 caller 池）。kNoReg 忽略。
    for r in ins.uses:
        if r < 0 or r >= f.nv:
            continue
        if ra_ty_num(m4_ty_of(f, r)) == 0:
            return True
    return False


def ra_block_clob(f: Func, b: int) -> int:
    # 块级「会写 caller 池寄存器」标记（stage0 regalloc_temp.cpp clob lambda）。
    for ins in f.blocks[b].insts:
        if m4_temp_reg_op_ok(f, ins) == 0:
            return 1
        if ins.op == "cmp":
            if ra_cmp_nonnum(f, ins):
                return 1
    return 0


def ra_block_preds(f: Func) -> list[list[int]]:
    # CFG 前驱（与 assign_vreg_slots 同口径；后继用 asm_o2 的 m4_block_succ）。
    nb: int = len(f.blocks)
    succ: list[list[int]] = m4_block_succ(f)
    preds: list[list[int]] = []
    b: int = 0
    while b < nb:
        preds.append([])
        b += 1
    b = 0
    while b < nb:
        for s in succ[b]:
            preds[s].append(b)
        b += 1
    return preds


def ra_copy_def(f: Func, v: int, db: int) -> bool:
    # LoadSlot/常量定义的值放栈上本来就能被使用点直接当内存操作数，放寄存器不省
    # 指令（stage0 copy_def 判据）。
    for ins in f.blocks[db].insts:
        if ins.dst == v:
            if ins.op == "load.slot" or ins.op == "const.int" or ins.op == "const.none":
                return True
    return False


def ra_region(f: Func, d: int, succ: list[list[int]], preds: list[list[int]],
              block_clob: list[int], seen_def: list[int],
              reg_reach: list[list[int]], reg_out: list[list[int]]) -> int:
    # 从定义块 d 出发的 must-clean 块状态（stage0 region lambda 逐位复刻）：
    # out[b] = 从 d 入口到 b 出口的**每条**路径都无破坏指令；回到 d 的路径按
    # 「def 会重新定义」处理（out[d] 只由 d 块自身是否干净决定，单定义 SSA 性质）。
    for i, item in enumerate(seen_def):
        if item == d:
            return i
    nb: int = len(f.blocks)
    reach: list[int] = zero_list(nb)
    work: list[int] = [d]
    reach[d] = 1
    while work:
        b: int = work[len(work) - 1]
        work.pop()
        for s in succ[b]:
            if reach[s] == 0:
                reach[s] = 1
                work.append(s)
    out: list[int] = []
    b = 0
    while b < nb:
        out.append(reach[b])
        b += 1
    if block_clob[d] == 1:
        out[d] = 0
    else:
        out[d] = 1
    chg: bool = True
    while chg:
        chg = False
        b = 0
        while b < nb:
            if reach[b] == 0 or b == d:
                b += 1
                continue
            anyp: bool = False
            must: bool = True
            for p in preds[b]:
                if reach[p] == 1:
                    anyp = True
                    if out[p] == 0:
                        must = False
                        break
            v2: int = 0
            if anyp and must and block_clob[b] == 0:
                v2 = 1
            if v2 != out[b]:
                out[b] = v2
                chg = True
            b += 1
    seen_def.append(d)
    reg_reach.append(reach)
    reg_out.append(out)
    return len(seen_def) - 1

# A pure scalar self-call with only register parameters needs no outgoing
# argument area. Once register allocation is complete, reserve homes only
# for actual stack operands. Preserve all existing spill equivalence classes.
def compact_self_frame(m: Module, f: Func) -> None:
    has_call: bool = False
    if (f.rec_words != 0 or f.n_tag_words != 0 or f.has_env == 1 or f.is_gen_wrapper == 1 or
            m.tags_on == 1 or m.types.tagged == 1 or len(f.params) > m.plan.abi.n_arg_int or
            len(f.fp_slots) > 0 or f.ret not in ["int", "bool"]):
        return
    for ty in f.slot_ty:
        if ty != "int" and ty != "bool":
            return
    for bb in f.blocks:
        for x in bb.insts:
            if x.op == "call.direct":
                if x.func != f.idx or len(x.uses) != len(f.params) or call_ptag_words_direct(m, x) != 0:
                    return
                has_call = True
            elif (x.op not in ["const.int", "load.slot", "store.slot", "mov", "jump", "branch", "return"]
                  and m4_gpr_binop(x.op) == 0 and not m4_is_cmp_op(x.op)):
                return
            if x.dst >= 0 and x.typ != "int" and x.typ != "bool":
                return
    f.out_bytes = m.plan.abi.shadow_space if has_call else 0
    at: int = 0
    for s in range(f.n_named):
        if is_mem(f.mop_slot[s]):
            f.mop_slot[s] = str(f.out_bytes + at * 8) + "(%rsp)"
            at += 1
    homes: list[int] = neg_list(f.n_vreg_slots)
    for v in range(f.nv):
        if f.def_count[v] == 0 or not is_mem(f.mop_vreg[v]):
            continue
        old: int = f.vreg_slot[v]
        if homes[old] < 0:
            homes[old] = at
            at += 1
        f.mop_vreg[v] = str(f.out_bytes + 8 * homes[old]) + "(%rsp)"
    layout_stack_words(f, at)

# Cross-block scalar reuse. The stack-slot allocator already computed the
# CFG fixed point, including loop backedges. Share only when the closed
# envelopes are disjoint; never borrow a named slot or a GC-visible value.
def ra_reuse_saved(f: Func, candidates: list[int], first: int, used: int) -> None:
    if f.is_gen_wrapper == 1 or used == 0 or used == len(candidates) or len(f.live_lo) != f.nv:
        return
    lo: list[int] = []
    hi: list[int] = []
    regs: list[str] = []
    for j in range(used):
        u: int = candidates[j]
        if f.def_count[u] != 1 or (f.vtypes[u] != "int" and f.vtypes[u] != "bool"):
            continue
        lo.append(f.live_lo[u])
        hi.append(f.live_hi[u])
        regs.append(SLOT_REGS[first+j])
    if not regs:
        return
    for i in range(used, len(candidates)):
        v: int = candidates[i]
        if f.o2_vreg_reg[v] != "" or f.def_count[v] != 1:
            continue
        if f.vtypes[v] != "int" and f.vtypes[v] != "bool":
            continue
        for r in range(len(regs)):
            if f.live_hi[v] < lo[r]:
                lo[r] = f.live_lo[v]
            elif f.live_lo[v] > hi[r]:
                hi[r] = f.live_hi[v]
            else:
                continue
            f.o2_vreg_reg[v] = regs[r]
            break


def ra_pure_scalar(f: Func) -> bool:
    # No indexing/vector substitution, helpers, ABI scratch, or boxed math.
    for bb in f.blocks:
        for x in bb.insts:
            if x.op not in ["const.int", "const.float", "load.slot", "store.slot", "mov",
                            "branch", "jump", "return", "convert", "bin.add", "bin.sub",
                            "bin.mul", "bin.div"] and not m4_is_cmp_op(x.op):
                return False
            if x.dst >= 0 and f.vtypes[x.dst] not in ["float", "int", "bool"]:
                return False
            for u in x.uses:
                if m4_ty_of(f, u) not in ["float", "int", "bool"]:
                    return False
    return True


def ra_caller_assign(f: Func, cand_v: list[int], ci: int) -> None:
    # stage0 regalloc_temp.cpp:560-767 的 caller-saved 池分配（一值一寄存器）。
    # cand_v = 按（权重降序, vreg 升序）排好的跨块候选；ci = callee-saved 池 +
    # 无调用块内池用剩的起点，本段只从 ci 起挑「排满后剩下的最热」候选。
    if f.plan.caller_ra == 0:
        return
    nv: int = f.nv
    nb: int = len(f.blocks)
    if nv == 0 or nb == 0:
        return
    # 1) 块级破坏标记。
    block_clob: list[int] = zero_list(nb)
    b: int = 0
    while b < nb:
        block_clob[b] = ra_block_clob(f, b)
        b += 1
    # 2) CFG 后继/前驱（与 assign_vreg_slots 同口径）。
    succ: list[list[int]] = m4_block_succ(f)
    preds: list[list[int]] = ra_block_preds(f)
    # 3) 剩余候选里挑 int/bool、还没分配位置的（stage0 rem/rem_idx）。
    rem: list[int] = []
    rem_idx: list[int] = []
    v: int = 0
    while v < nv:
        rem_idx.append(-1)
        v += 1
    k: int = ci
    while k < len(cand_v):
        v = cand_v[k]
        k += 1
        if v < 0 or v >= nv:
            continue
        if f.o2_vreg_reg[v] != "":
            continue
        if f.gimm_val[v] != BIG:
            continue
        vt: str = m4_ty_of(f, v)
        if vt not in ("int", "bool"):
            continue
        db: int = f.def_block[v]
        if db < 0:
            continue
        if ra_copy_def(f, v, db):
            continue
        rem_idx[v] = len(rem)
        rem.append(v)
    if not rem:
        return
    # 4) 一次扫描：每个候选的定义块/定义次数/使用块。
    nr: int = len(rem)
    dcount: list[int] = zero_list(nr)
    dblk: list[int] = []
    ublk: list[list[int]] = []
    stamp: list[int] = []
    i: int = 0
    while i < nr:
        dblk.append(-1)
        ublk.append([])
        stamp.append(-1)
        i += 1
    b = 0
    while b < nb:
        for ins in f.blocks[b].insts:
            for r in ins.uses:
                if r < 0 or r >= nv:
                    continue
                ri: int = rem_idx[r]
                if ri < 0:
                    continue
                if stamp[ri] == b:
                    continue
                stamp[ri] = b
                ublk[ri].append(b)
            if ins.dst >= 0 and ins.dst < nv:
                ri2: int = rem_idx[ins.dst]
                if ri2 >= 0:
                    dcount[ri2] += 1
                    dblk[ri2] = b
        b += 1
    # 5) 每个不同定义块算一次 must-clean 块状态（region memo）。
    seen_def: list[int] = []
    reg_reach: list[list[int]] = []
    reg_out: list[list[int]] = []
    # 6) 按 weight 顺序（cand_v 已排序）分配 caller 池，一值一寄存器。
    vc: list[str] = f.plan.abi.var_caller
    nc_used: int = 0
    k = ci
    while k < len(cand_v) and nc_used < len(vc):
        v = cand_v[k]
        k += 1
        if v < 0 or v >= nv:
            continue
        ri3: int = rem_idx[v]
        if ri3 < 0:
            continue
        if dcount[ri3] != 1 or dblk[ri3] < 0:
            continue
        if len(ublk[ri3]) == 0:
            continue
        gi: int = ra_region(f, dblk[ri3], succ, preds, block_clob, seen_def, reg_reach, reg_out)
        ok: bool = True
        for ub in ublk[ri3]:
            if reg_out[gi][ub] == 0:
                ok = False
                break
        if not ok:
            continue
        f.o2_vreg_reg[v] = vc[nc_used]
        nc_used += 1
