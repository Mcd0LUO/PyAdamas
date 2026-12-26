# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

import os

# Caller-saved variable pool (SysV).
RA_VAR_CALLER: list[str] = ["%r11"]
RA_N_VAR_CALLER: int = 1
# Gated by PYADAMAS_RA_CALLER (default off).
def ra_ty_num(t: str) -> int:
    # Numeric types: int (including fixed-width), bool, and float.
    if t in ("int", "bool", "float"):
        return 1
    return is_fixed_ty_a(t)


def ra_cmp_nonnum(f: Func, ins: Inst) -> bool:
    # Non-numeric Cmp uses %r10/%r11 as byte-compare scratch and clobbers the caller pool.
    for r in ins.uses:
        if r < 0 or r >= f.nv:
            continue
        if ra_ty_num(m4_ty_of(f, r)) == 0:
            return True
    return False


def ra_block_clob(f: Func, b: int) -> int:
    # Per-block flag for instructions that clobber caller-pool registers.
    for ins in f.blocks[b].insts:
        if m4_temp_reg_op_ok(f, ins) == 0:
            return 1
        if ins.op == "cmp":
            if ra_cmp_nonnum(f, ins):
                return 1
    return 0


def ra_block_preds(f: Func) -> list[list[int]]:
    # CFG predecessors (paired with m4_block_succ).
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
    # LoadSlot/constant values can already be read as memory operands; skip caller reg.
    for ins in f.blocks[db].insts:
        if ins.dst == v:
            if ins.op == "load.slot" or ins.op == "const.int" or ins.op == "const.none":
                return True
    return False


def ra_region(f: Func, d: int, succ: list[list[int]], preds: list[list[int]],
              block_clob: list[int], seen_def: list[int],
              reg_reach: list[list[int]], reg_out: list[list[int]]) -> int:
    # Must-clean block state from def block d (every path from d entry to b exit is clean;
    # backedges to d are reset by the SSA def).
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
    machine_compact(f)

# Cross-block scalar reuse: one closed envelope per saved register.
# Fallback for targets other than x86_64 SysV / Win64; never borrow a named
# slot or a GC-visible value.
def ra_reuse_saved_single(f: Func, candidates: list[int], first: int, used: int) -> None:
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


def ra_saved_blocks(f: Func, v: int, live_in: list[list[int]],
                    live_out: list[list[int]]) -> list[int]:
    # Occupied CFG blocks as a bitset. The definition block is always occupied;
    # entry/exit liveness covers loop backedges and cross-block uses.
    if v < 0 or v >= f.nv or f.def_count[v] != 1:
        return []
    if f.vtypes[v] != "int" and f.vtypes[v] != "bool":
        return []
    dp: int = f.def_pos[v]
    db: int = f.def_block[v]
    nb: int = len(f.blocks)
    if dp < 0 or db < 0 or db >= nb:
        return []
    if len(live_in) != nb or len(live_out) != nb:
        return []
    mask: list[int] = [0] * ((nb + 31) >> 5)
    w: int = v >> 5
    bit: int = 1 << (v & 31)
    b: int = 0
    while b < nb:
        live: int = 0
        if b == db:
            live = 1
        else:
            if (w < len(live_in[b]) and (live_in[b][w] & bit) != 0):
                live = 1
            if (w < len(live_out[b]) and (live_out[b][w] & bit) != 0):
                live = 1
        if live == 1:
            mask[b >> 5] = mask[b >> 5] | (1 << (b & 31))
        b += 1
    return mask


def ra_saved_linear(f: Func, v: int) -> list[int]:
    # Closed linear envelope with def_pos explicitly included.
    if v < 0 or v >= f.nv or f.def_count[v] != 1:
        return []
    if f.vtypes[v] != "int" and f.vtypes[v] != "bool":
        return []
    if len(f.live_lo) != f.nv or len(f.live_hi) != f.nv:
        return []
    dp: int = f.def_pos[v]
    if dp < 0:
        return []
    lo: int = f.live_lo[v]
    hi: int = f.live_hi[v]
    if lo == BIG or dp < lo:
        lo = dp
    if hi < dp:
        hi = dp
    if hi < 0 or hi >= BIG:
        return []
    return [lo, hi]


def ra_block_masks_disjoint(a: list[int], b: list[int]) -> bool:
    for w in range(len(a)):
        if (a[w] & b[w]) != 0:
            return False
    return True


def ra_block_mask_or(a: list[int], b: list[int]) -> None:
    for w in range(len(a)):
        a[w] = a[w] | b[w]


def ra_reuse_saved(f: Func, candidates: list[int], first: int, used: int) -> None:
    # These bitsets are only needed for this one allocation; release the
    # per-function copies immediately after taking local references.
    live_in: list[list[int]] = f.live_in_bits
    live_out: list[list[int]] = f.live_out_bits
    f.live_in_bits = []
    f.live_out_bits = []
    # Keep the single-envelope path on non-target platforms.
    # CFG-block interval allocator is enabled for x86_64 SysV and Win64 linear RA.
    if f.plan.target != "x86_64-sysv" and f.plan.target != "x86_64-win64":
        ra_reuse_saved_single(f, candidates, first, used)
        return
    if f.is_gen_wrapper == 1 or f.plan.linear_ra == 0 or f.plan.opt2 == 0 or used == 0:
        return
    if used == len(candidates) or len(f.live_lo) != f.nv or len(f.live_hi) != f.nv:
        return
    nb: int = len(f.blocks)
    if len(live_in) != nb or len(live_out) != nb:
        return
    nw: int = (f.nv + 31) >> 5
    b = 0
    while b < nb:
        if len(live_in[b]) < nw or len(live_out[b]) < nw:
            return
        b += 1
    regs: list[str] = []
    reg_masks: list[list[int]] = []
    reg_lo: list[int] = []
    reg_hi: list[int] = []
    j: int = 0
    while j < used:
        u: int = candidates[j]
        mask: list[int] = ra_saved_blocks(f, u, live_in, live_out)
        lin: list[int] = ra_saved_linear(f, u)
        if len(mask) > 0 and len(lin) == 2:
            regs.append(SLOT_REGS[first + j])
            reg_masks.append(mask)
            reg_lo.append(lin[0])
            reg_hi.append(lin[1])
        j += 1
    if len(regs) == 0:
        return
    i: int = used
    while i < len(candidates):
        v: int = candidates[i]
        i += 1
        if f.o2_vreg_reg[v] != "":
            continue
        mask = ra_saved_blocks(f, v, live_in, live_out)
        lin = ra_saved_linear(f, v)
        if len(mask) == 0 or len(lin) != 2:
            continue
        r: int = 0
        while r < len(regs):
            fits: int = 0
            if ra_block_masks_disjoint(reg_masks[r], mask):
                fits = 1
            elif lin[1] < reg_lo[r] or lin[0] > reg_hi[r]:
                # Same-block non-overlapping envelope.
                # opportunity when the CFG block masks intersect.
                fits = 1
            if fits == 1:
                f.o2_vreg_reg[v] = regs[r]
                ra_block_mask_or(reg_masks[r], mask)
                if lin[0] < reg_lo[r]:
                    reg_lo[r] = lin[0]
                if lin[1] > reg_hi[r]:
                    reg_hi[r] = lin[1]
                r = len(regs)
            else:
                r += 1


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
    # Allocate caller-saved pool (one value per reg) from remaining sorted candidates starting at ci.
    if f.plan.caller_ra == 0:
        return
    nv: int = f.nv
    nb: int = len(f.blocks)
    if nv == 0 or nb == 0:
        return
    # 1) Per-block clobber flags.
    block_clob: list[int] = zero_list(nb)
    b: int = 0
    while b < nb:
        block_clob[b] = ra_block_clob(f, b)
        b += 1
    # 2) CFG successors/predecessors.
    succ: list[list[int]] = m4_block_succ(f)
    preds: list[list[int]] = ra_block_preds(f)
    # 3) Filter remaining unallocated int/bool candidates.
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
    # 4) Single scan for def block, def count, and use blocks.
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
    # 5) Compute must-clean state per distinct def block.
    seen_def: list[int] = []
    reg_reach: list[list[int]] = []
    reg_out: list[list[int]] = []
    # 6) Assign caller pool in sorted weight order.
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
