# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

# Float resident pool (declared locally to avoid ordering dependencies).
RA2_FP_REGS: list[str] = ["%xmm8", "%xmm9", "%xmm10", "%xmm11",
                         "%xmm12", "%xmm13", "%xmm14", "%xmm15"]
def m4_is_optional_ty(t: str) -> bool:
    # Top-level Optional check ("T | None"): do not use substring lookup,
    # which misclassifies nested Optionals inside containers.
    if len(t) < 7:
        return False
    if not t.endswith(" | None"):
        return False
    return True


# Instruction position encoding: (block << 20) | inst_index.
RA2_BLK_STRIDE: int = 1048576
# Lazily read PYADAMAS_NO_RA once (-O0 never triggers).
def ra2_addr_taken(f: Func) -> list[int]:
    # Address-taken slots are excluded from promotion.
    ns: int = f.n_named
    at: list[int] = zero_list(ns)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "slot.addr" and ins.sidx >= 0 and ins.sidx < ns:
                at[ins.sidx] = 1
    return at


def ra2_hazard(f: Func, m: Module) -> list[int]:
    # Handler-hazard slots: store inside protected region plus any load in the function.
    ns: int = f.n_named
    hz: list[int] = zero_list(ns)
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf == 0:
        return hz
    nb: int = len(f.blocks)
    in_handler: list[int] = zero_list(nb)
    opened: int = 0
    b: int = 0
    while b < nb:
        for ins in f.blocks[b].insts:
            if ins.op == "call.rt" and ins.rt == "pa_handler_push":
                opened += 1
            elif ins.op == "call.rt" and (ins.rt == "pa_handler_leave" or ins.rt == "pa_handler_discard"):
                if opened > 0:
                    opened -= 1
        if opened > 0:
            in_handler[b] = 1
        b += 1
    s: int = 0
    while s < ns:
        wrote: bool = False
        readv: bool = False
        b = 0
        while b < nb:
            for ins in f.blocks[b].insts:
                if ins.op == "store.slot":
                    if ins.sidx == s and in_handler[b] == 1:
                        wrote = True
                elif ins.op == "load.slot":
                    if ins.sidx == s:
                        readv = True
            b += 1
        if wrote and readv:
            hz[s] = 1
        s += 1
    return hz


def ra2_runtime_write(f: Func) -> list[int]:
    # DictTryGet writes its output slot directly from runtime; keep it in memory.
    ns: int = f.n_named
    w: list[int] = zero_list(ns)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[Inst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: Inst = insts[ii]
            if ins.op == "call.rt" and runtime_entry(ins.rt).protocol == "writeback":
                s0: int = dict_tryget_slot(f, bi, ii)
                if s0 >= 0 and s0 < ns:
                    w[s0] = 1
            ii += 1
        bi += 1
    return w


def ra2_freq_skip_runtime_write(f: Func, hz: list[int]) -> None:
    # A try_get hit updates the frame, never the promoted register.
    # This applies to both O0 and the non-linear O2 allocator.
    if f.is_gen == 1:
        return
    w: list[int] = ra2_runtime_write(f)
    s: int = 0
    while s < len(w):
        if w[s] == 1:
            hz[s] = 1
        s += 1


def ra2_cand_slots(f: Func, at: list[int], hz: list[int], want_fp: int) -> list[int]:
    # Linear-scan candidates: non-heap, non-unknown, non-pinned, unaddressed,
    # non-hazard, non-runtime-written; want_fp selects int vs float pool.
    ns: int = f.n_named
    dw: list[int] = ra2_runtime_write(f)
    cands: list[int] = []
    s: int = 0
    while s < ns:
        t: str = f.slot_ty[s]
        cls: int = ty_class(f.types, t)
        skip: bool = False
        if cls == 1 or cls == 2 or cls == -1:
            skip = True
        if f.pin_entry[s] != "":
            skip = True
        if at[s] == 1 or hz[s] == 1 or dw[s] == 1:
            skip = True
        fp: int = 0
        if is_fp_ty(t) == 1:
            fp = 1
        if fp != want_fp:
            skip = True
        if not skip:
            cands.append(s)
        s += 1
    return cands


def ra2_liveness(f: Func, cands: list[int]) -> list[list[list[int]]]:
    # Block-level use/def bitsets and liveness fixed point -> [live_in, live_out].
    nb: int = len(f.blocks)
    ns: int = f.n_named
    nc: int = len(cands)
    words: int = (nc + 63) // 64
    cin: list[int] = neg_list(ns)
    i: int = 0
    while i < nc:
        cin[cands[i]] = i
        i += 1
    succ: list[list[int]] = m4_block_succ(f)
    use_b: list[list[int]] = []
    def_b: list[list[int]] = []
    b: int = 0
    while b < nb:
        ub: list[int] = zero_list(words)
        db: list[int] = zero_list(words)
        for ins in f.blocks[b].insts:
            if ins.sidx < 0 or ins.sidx >= ns:
                continue
            ci: int = cin[ins.sidx]
            if ci < 0:
                continue
            w: int = ci >> 6
            bit: int = 1 << (ci & 63)
            if ins.op == "load.slot":
                if (db[w] & bit) == 0:
                    ub[w] = ub[w] | bit
            elif ins.op == "store.slot":
                db[w] = db[w] | bit
        use_b.append(ub)
        def_b.append(db)
        b += 1
    live_in: list[list[int]] = []
    live_out: list[list[int]] = []
    b = 0
    while b < nb:
        live_in.append(zero_list(words))
        live_out.append(zero_list(words))
        b += 1
    pred: list[list[int]] = []
    b = 0
    while b < nb:
        pred.append([])
        b += 1
    b = 0
    while b < nb:
        for sb in succ[b]:
            pred[sb].append(b)
        b += 1
    work: list[int] = []
    inq: list[int] = zero_list(nb)
    b = 0
    while b < nb:
        work.append(b)
        inq[b] = 1
        b += 1
    while len(work) > 0:
        b = work.pop()
        inq[b] = 0
        ob: list[int] = zero_list(words)
        for sb in succ[b]:
            w: int = 0
            while w < words:
                ob[w] = ob[w] | live_in[sb][w]
                w += 1
        inn: list[int] = zero_list(words)
        changed: bool = False
        w = 0
        while w < words:
            inn[w] = use_b[b][w] | (ob[w] & (0 - 1 - def_b[b][w]))
            if ob[w] != live_out[b][w] or inn[w] != live_in[b][w]:
                changed = True
            w += 1
        if changed:
            live_out[b] = ob
            live_in[b] = inn
            for pb in pred[b]:
                if inq[pb] == 0:
                    inq[pb] = 1
                    work.append(pb)
    return [live_in, live_out]


def ra2_pos_first(nc: int) -> list[int]:
    lst: list[int] = []
    i: int = 0
    while i < nc:
        lst.append(BIG)
        i += 1
    return lst


def ra2_scan(f: Func, cands: list[int], regs: list[str], live: list[list[list[int]]]) -> list[str]:
    # Linear scan over slot live intervals sorted by (start, cand_idx);
    # spills the active interval with the farthest endpoint when full.
    ns: int = f.n_named
    nb: int = len(f.blocks)
    nc: int = len(cands)
    nreg: int = len(regs)
    first: list[int] = ra2_pos_first(nc)
    last: list[int] = neg_list(nc)
    cin: list[int] = neg_list(ns)
    i: int = 0
    while i < nc:
        cin[cands[i]] = i
        i += 1
    live_in: list[list[int]] = live[0]
    live_out: list[list[int]] = live[1]
    # Compute dominator-based loop depth for spill-cost weighting when opt2 is active.
    bdepth: list[int] = zero_list(nb)
    if f.plan.opt2 == 1 and nb >= 3 and nb <= 256:
        dg: LayCfg = LayCfg()
        lay_build_succ(f, dg)
        lay_compute_doms(dg)
        lay_compute_loop_depth(dg)
        b = 0
        while b < nb and b < len(dg.depth):
            bdepth[b] = dg.depth[b]
            b += 1
    cost: list[int] = zero_list(nc)
    b = 0
    while b < nb:
        blk_lo: int = b * RA2_BLK_STRIDE
        blk_hi: int = blk_lo + len(f.blocks[b].insts)
        d0: int = bdepth[b]
        if d0 > 4:
            d0 = 4
        wt: int = 1 << (d0 * 4)
        pos: int = blk_lo
        for ins in f.blocks[b].insts:
            if ins.sidx >= 0 and ins.sidx < ns:
                ci: int = cin[ins.sidx]
                if ci >= 0 and (ins.op == "load.slot" or ins.op == "store.slot"):
                    if pos < first[ci]:
                        first[ci] = pos
                    if pos > last[ci]:
                        last[ci] = pos
                    cost[ci] += wt
            pos += 1
        ci = 0
        while ci < nc:
            w: int = ci >> 6
            bit: int = 1 << (ci & 63)
            if (live_in[b][w] & bit) != 0 or (live_out[b][w] & bit) != 0:
                if blk_lo < first[ci]:
                    first[ci] = blk_lo
                if blk_hi > last[ci]:
                    last[ci] = blk_hi
            ci += 1
        b += 1
    # Bottom-up stable merge sort of intervals by (start asc, cand_idx asc).
    lbeg: list[int] = []
    lend: list[int] = []
    lci: list[int] = []
    i = 0
    while i < nc:
        if last[i] >= 0:
            lbeg.append(first[i])
            lend.append(last[i])
            lci.append(i)
        i += 1
    nl: int = len(lbeg)
    if nl >= 2:
        tbeg: list[int] = zero_list(nl)
        tend: list[int] = zero_list(nl)
        tci: list[int] = zero_list(nl)
        width: int = 1
        while width < nl:
            lo: int = 0
            while lo < nl:
                mid: int = lo + width
                hi: int = mid + width
                if mid > nl:
                    mid = nl
                if hi > nl:
                    hi = nl
                ia: int = lo
                ib: int = mid
                ik: int = lo
                while ia < mid and ib < hi:
                    take_b: bool = False
                    if lbeg[ib] < lbeg[ia]:
                        take_b = True
                    elif lbeg[ib] == lbeg[ia] and lci[ib] < lci[ia]:
                        take_b = True
                    if take_b:
                        tbeg[ik] = lbeg[ib]
                        tend[ik] = lend[ib]
                        tci[ik] = lci[ib]
                        ib += 1
                    else:
                        tbeg[ik] = lbeg[ia]
                        tend[ik] = lend[ia]
                        tci[ik] = lci[ia]
                        ia += 1
                    ik += 1
                while ia < mid:
                    tbeg[ik] = lbeg[ia]
                    tend[ik] = lend[ia]
                    tci[ik] = lci[ia]
                    ia += 1
                    ik += 1
                while ib < hi:
                    tbeg[ik] = lbeg[ib]
                    tend[ik] = lend[ib]
                    tci[ik] = lci[ib]
                    ib += 1
                    ik += 1
                lo += width * 2
            im: int = 0
            while im < nl:
                lbeg[im] = tbeg[im]
                lend[im] = tend[im]
                lci[im] = tci[im]
                im += 1
            width *= 2
    out: list[str] = []
    s: int = 0
    while s < ns:
        out.append("")
        s += 1
    if nl == 0:
        return out
    end_of: list[int] = neg_list(nc)
    i = 0
    while i < nl:
        end_of[lci[i]] = lend[i]
        i += 1
    owner: list[int] = neg_list(nreg)
    active: list[int] = []
    i = 0
    while i < nl:
        ci = lci[i]
        beg: int = lbeg[i]
        # Expire active intervals ending strictly before current start (end < beg).
        w2: int = 0
        while w2 < len(active):
            a: int = active[w2]
            if end_of[a] < beg:
                r: int = 0
                while r < nreg:
                    if owner[r] == a:
                        owner[r] = -1
                    r += 1
                active.pop(w2)
            else:
                w2 += 1
        free_r: int = -1
        r = 0
        while r < nreg:
            if owner[r] < 0:
                free_r = r
                r = nreg
            else:
                r += 1
        if free_r >= 0:
            owner[free_r] = ci
            out[cands[ci]] = regs[free_r]
            active.append(ci)
            i += 1
            continue
        # Spill the active interval with the lowest loop-depth-weighted cost
        # (tie-break: farthest endpoint, then earliest added).
        worst: int = 0
        w2 = 1
        while w2 < len(active):
            aw: int = active[worst]
            a2: int = active[w2]
            if cost[a2] < cost[aw] or (cost[a2] == cost[aw] and end_of[a2] > end_of[aw]):
                worst = w2
            w2 += 1
        if cost[ci] > cost[active[worst]] or (
                cost[ci] == cost[active[worst]] and end_of[active[worst]] > end_of[ci]):
            freed: int = -1
            r = 0
            while r < nreg:
                if owner[r] == active[worst]:
                    freed = r
                    r = nreg
                else:
                    r += 1
            if freed >= 0:
                out[cands[active[worst]]] = ""
                owner[freed] = ci
                out[cands[ci]] = regs[freed]
                active[worst] = ci
        i += 1
    return out


def ra2_int_slots(m: Module, f: Func, at: list[int], hz: list[int]) -> list[str]:
    # Integer-pool linear scan slot assignment (empty string = stack).
    cands: list[int] = ra2_cand_slots(f, at, hz, 0)
    live: list[list[list[int]]] = ra2_liveness(f, cands)
    return ra2_scan(f, cands, m.plan.abi.slot_regs, live)


def ra2_n_saved(slot_reg: list[str], abi: TargetABI) -> int:
    # n_saved_regs is highest register index used + 1 (prefix push covers gaps).
    n_used: int = 0
    r: int = 0
    while r < abi.max_slot_regs:
        any_s: bool = False
        for item in slot_reg:
            if item == abi.slot_regs[r]:
                any_s = True
        if any_s:
            n_used = r + 1
        r += 1
    return n_used


def ra2_fp_slots(m: Module, f: Func, at: list[int], hz: list[int],
                 regs: list[str]) -> list[int]:
    # Float-pool linear scan; returns promoted slots sorted by slot index.
    cands: list[int] = ra2_cand_slots(f, at, hz, 1)
    live: list[list[list[int]]] = ra2_liveness(f, cands)
    out: list[str] = ra2_scan(f, cands, regs, live)
    slots: list[int] = []
    s: int = 0
    while s < f.n_named:
        if out[s] != "":
            f.slot_reg[s] = out[s]
            slots.append(s)
        s += 1
    return slots


def ra2_fp_regidx(f: Func, slots: list[int], regs: list[str]) -> list[int]:
    # Map promoted slot to its index in the float pool (fpslot mask bit).
    idx: list[int] = []
    j: int = 0
    while j < len(slots):
        s: int = slots[j]
        rg: str = f.slot_reg[s]
        r: int = 0
        while r < len(regs):
            if regs[r] == rg:
                idx.append(r)
                r = len(regs)
            else:
                r += 1
        j += 1
    return idx


def ra2_slot_alias(f: Func) -> list[int]:
    # Read-only slot aliasing (PYADAMAS_RA_SLOTALIAS, default on):
    # alias single-def LoadSlot of an unmodified, uniquely-assigned GPR slot.
    nv: int = f.nv
    ns: int = f.n_named
    aliased: list[int] = zero_list(nv)
    if nv == 0 or ns == 0:
        return aliased
    if f.plan.slot_alias == 0:
        return aliased
    # 1) Detect written/address-taken/runtime-written slots.
    sw: list[int] = ra2_runtime_write(f)
    def_cnt: list[int] = zero_list(nv)
    def_op: list[str] = []
    def_idx: list[int] = neg_list(nv)
    v: int = 0
    while v < nv:
        def_op.append("")
        v += 1
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.sidx >= 0 and ins.sidx < ns:
                if ins.op == "store.slot" or ins.op == "slot.addr" or ins.op == "call.rt":
                    sw[ins.sidx] = 1
            if ins.dst >= 0 and ins.dst < nv:
                if def_cnt[ins.dst] == 0:
                    def_op[ins.dst] = ins.op
                    def_idx[ins.dst] = ins.sidx
                def_cnt[ins.dst] += 1
    # 2) Require register to be assigned exclusively to one slot across the function.
    sregs: list[str] = f.plan.abi.slot_regs
    msregs: int = f.plan.abi.max_slot_regs
    reg_users: list[int] = zero_list(msregs)
    s: int = 0
    while s < ns:
        r: int = 0
        while r < msregs:
            if f.slot_reg[s] != "" and f.slot_reg[s] == sregs[r]:
                reg_users[r] += 1
            r += 1
        s += 1
    # 3) Alias eligible int/bool loads.
    v = 0
    while v < nv:
        skip: bool = False
        if f.o2_vreg_reg[v] != "":
            skip = True
        if f.use_count[v] == 0:
            skip = True
        if def_cnt[v] != 1 or def_op[v] != "load.slot":
            skip = True
        s2: int = def_idx[v]
        if s2 < 0 or s2 >= ns:
            skip = True
        if not skip:
            if sw[s2] == 1 or f.slot_reg[s2] == "":
                skip = True
        if not skip:
            excl: bool = False
            r = 0
            while r < msregs:
                if f.slot_reg[s2] == sregs[r] and reg_users[r] == 1:
                    excl = True
                r += 1
            if not excl:
                skip = True
        if not skip:
            ts: str = f.slot_ty[s2]
            tv: str = m4_ty_of(f, v)
            if ty_class(f.types, ts) != 0 or is_fp_ty(ts) == 1:
                skip = True
            if ts in ("", "None"):
                skip = True
            if ty_class(f.types, tv) != 0 or is_fp_ty(tv) == 1:
                skip = True
        if not skip:
            aliased[v] = 1
            f.o2_vreg_reg[v] = f.slot_reg[s2]
        v += 1
    return aliased
