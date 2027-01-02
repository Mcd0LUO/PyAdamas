# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# vreg_nonneg handoff pool: preserves lowering's non-negative bits across inlining/opt
# (IR text omits them, and recomputing after folding can over-mark unsigned div fast paths).
# For-range window bits can only upgrade 0->1 when pool bits are absent; -O0 ignores the pool.


def inl_nn_flag(extra: InlineFacts, v: int) -> int:
    for i in range(len(extra.vregs)):
        if extra.vregs[i] == v:
            return extra.nonnegative[i]
    return 0


def asm_nn_propagate(ins: Inst, nn: list[int]) -> None:
    # add/mul/sub are excluded (i64 wraps); load.slot is 0 at -O0.
    if ins.op == "bin.mod":
        if len(ins.uses) > 1 and nn[ins.uses[1]] == 1:
            nn[ins.dst] = 1
    elif ins.op == "bin.and":
        if len(ins.uses) > 1 and (nn[ins.uses[0]] == 1 or nn[ins.uses[1]] == 1):
            nn[ins.dst] = 1
    elif ins.op == "bin.shr":
        if len(ins.uses) > 0 and nn[ins.uses[0]] == 1:
            nn[ins.dst] = 1
    elif ins.op == "mov":
        if len(ins.uses) > 0 and nn[ins.uses[0]] == 1:
            nn[ins.dst] = 1


def asm_nn_window_bits(f: Func, nv: int) -> list[int]:
    # Recover for-range non-negative counter slots (non-negative start, step 1)
    # from for.cond/for.incr block names.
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
            if machine_unique_def(f, ins.dst):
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
            if (ins.op == "load.slot" and machine_unique_def(f, ins.dst) and
                    ins.sidx >= 0 and ins.sidx < f.n_named and ctr[ins.sidx] == 7):
                seed[ins.dst] = 1
    return seed


def o2_nn_apply(f: Func, nn: list[int], seed: list[int]) -> None:
    # At -O2, override text recomputation with the handoff pool; window bits only upgrade.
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
                if not machine_unique_def(f, ins.dst):
                    continue
                asm_nn_propagate(ins, win)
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


def asm_nn_local_slots(f: Func, ub: list[int], blocked: list[int]) -> int:
    # Within a block, a covered store gives the following loads a non-negative bound.
    nb: int = len(f.blocks)
    ns: int = f.n_named
    nv: int = f.nv
    if nb <= 0 or ns <= 0 or nv <= 0:
        return 0
    changed: int = 0
    b: int = 0
    while b < nb:
        loc: dict[int, int] = {}
        for ins in f.blocks[b].insts:
            if ins.op == "store.slot" and ins.sidx >= 0 and ins.sidx < ns and blocked[ins.sidx] == 0:
                s0: int = ins.sidx
                if len(ins.uses) > 0:
                    v0: int = ins.uses[0]
                    if v0 >= 0 and v0 < nv and ub[v0] >= 0:
                        loc[s0] = ub[v0]
                    elif s0 in loc:
                        loc.pop(s0)
                elif s0 in loc:
                    loc.pop(s0)
            elif (ins.op == "load.slot" and ins.dst >= 0 and ins.dst < nv and
                  ins.sidx >= 0 and ins.sidx < ns and blocked[ins.sidx] == 0):
                if ins.sidx in loc and ub[ins.dst] < 0:
                    ub[ins.dst] = loc[ins.sidx]
                    changed = 1
        b += 1
    return changed


def asm_nn_slot_loop(f: Func, ub: list[int], blocked: list[int],
                     ind: list[int], slot_ub: list[int]) -> int:
    # Prove guarded step-1 loop counter slots for CFG shapes not promoted to SSA.
    nb: int = len(f.blocks)
    ns: int = f.n_named
    nv: int = f.nv
    if nb <= 0 or ns <= 0 or nv <= 0:
        return 0
    i64_max: int = 9223372036854775807
    starts: list[int] = zero_list(nb)
    pos: int = 0
    b: int = 0
    while b < nb:
        starts[b] = pos
        pos += len(f.blocks[b].insts)
        b += 1
    succs: list[list[int]] = []
    b = 0
    while b < nb:
        succs.append([])
        insts0: list[Inst] = f.blocks[b].insts
        if len(insts0) > 0:
            last0: Inst = insts0[len(insts0)-1]
            if last0.op == "jump":
                if last0.tgt >= 0 and last0.tgt < nb:
                    succs[b].append(last0.tgt)
            elif last0.op == "branch":
                if last0.tgt >= 0 and last0.tgt < nb:
                    succs[b].append(last0.tgt)
                if last0.tgt2 >= 0 and last0.tgt2 < nb and last0.tgt2 != last0.tgt:
                    succs[b].append(last0.tgt2)
            elif last0.op != "return":
                return 0
        b += 1
    preds: list[list[int]] = []
    b = 0
    while b < nb:
        preds.append([])
        b += 1
    b = 0
    while b < nb:
        t0: int = 0
        while t0 < len(succs[b]):
            preds[succs[b][t0]].append(b)
            t0 += 1
        b += 1
    gslot: list[int] = neg_list(nb)
    gtgt: list[int] = neg_list(nb)
    b = 0
    while b < nb:
        insts0 = f.blocks[b].insts
        if len(insts0) > 0:
            last0 = insts0[len(insts0)-1]
            if last0.op == "branch" and len(last0.uses) == 1 and last0.tgt != last0.tgt2:
                cond0: int = last0.uses[0]
                if (cond0 >= 0 and cond0 < nv and machine_unique_def(f, cond0) and
                        f.def_block[cond0] == b):
                    cidx0: int = f.def_pos[cond0] - starts[b]
                    if cidx0 >= 0 and cidx0 < len(insts0):
                        ci0: Inst = insts0[cidx0]
                        if ci0.op == "cmp.lt" and len(ci0.uses) == 2:
                            lv0: int = ci0.uses[0]
                            bnd0: int = ci0.uses[1]
                            if (lv0 >= 0 and lv0 < nv and bnd0 >= 0 and bnd0 < nv and
                                    f.vtypes[bnd0] == "int" and
                                    machine_unique_def(f, lv0) and f.def_block[lv0] == b):
                                lidx0: int = f.def_pos[lv0] - starts[b]
                                if lidx0 >= 0 and lidx0 < cidx0:
                                    li0: Inst = insts0[lidx0]
                                    if li0.op == "load.slot" and li0.sidx >= 0 and li0.sidx < ns:
                                        okg0: int = 1
                                        k0: int = lidx0 + 1
                                        while k0 < len(insts0):
                                            if insts0[k0].op == "store.slot" and insts0[k0].sidx == li0.sidx:
                                                okg0 = 0
                                                break
                                            k0 += 1
                                        if okg0 == 1:
                                            gslot[b] = li0.sidx
                                            gtgt[b] = last0.tgt
        b += 1
    base_cnt: list[int] = zero_list(ns)
    inc_cnt: list[int] = zero_list(ns)
    bad: list[int] = zero_list(ns)
    base_blks: list[list[int]] = []
    inc_blks: list[list[int]] = []
    s: int = 0
    while s < ns:
        base_blks.append([])
        inc_blks.append([])
        s += 1
    b = 0
    while b < nb:
        insts0 = f.blocks[b].insts
        i0: int = 0
        while i0 < len(insts0):
            ins0: Inst = insts0[i0]
            if ins0.op == "store.slot":
                s = ins0.sidx
                if s >= 0 and s < ns and blocked[s] == 0 and ind[s] == 0:
                    if len(ins0.uses) != 1:
                        bad[s] = 1
                    else:
                        v0: int = ins0.uses[0]
                        if v0 < 0 or v0 >= nv:
                            bad[s] = 1
                        elif ub[v0] >= 0 and ub[v0] < i64_max:
                            base_cnt[s] += 1
                            base_blks[s].append(b)
                        else:
                            isinc0: int = 0
                            if machine_unique_def(f, v0) and f.def_block[v0] == b:
                                aidx0: int = f.def_pos[v0] - starts[b]
                                if aidx0 >= 0 and aidx0 < i0 and aidx0 < len(insts0):
                                    add0: Inst = insts0[aidx0]
                                    if add0.op == "bin.add" and len(add0.uses) == 2:
                                        u00: int = add0.uses[0]
                                        u10: int = add0.uses[1]
                                        lv1: int = -1
                                        c1: int = -1
                                        if u00 >= 0 and u00 < nv and u10 >= 0 and u10 < nv:
                                            if f.cdef_known[u10] == 1 and f.cdef_val[u10] == 1:
                                                c1 = u10
                                                lv1 = u00
                                            elif f.cdef_known[u00] == 1 and f.cdef_val[u00] == 1:
                                                c1 = u00
                                                lv1 = u10
                                        if (c1 >= 0 and lv1 >= 0 and lv1 < nv and
                                                machine_unique_def(f, lv1) and f.def_block[lv1] == b):
                                            lidx1: int = f.def_pos[lv1] - starts[b]
                                            if lidx1 >= 0 and lidx1 < aidx0:
                                                li1: Inst = insts0[lidx1]
                                                if li1.op == "load.slot" and li1.sidx == s:
                                                    isinc0 = 1
                            if isinc0 == 1:
                                dup0: int = 0
                                for ib0 in inc_blks[s]:
                                    if ib0 == b:
                                        dup0 = 1
                                for bb0 in base_blks[s]:
                                    if bb0 == b:
                                        dup0 = 1
                                if dup0 == 1:
                                    bad[s] = 1
                                else:
                                    inc_cnt[s] += 1
                                    inc_blks[s].append(b)
                            else:
                                bad[s] = 1
            i0 += 1
        b += 1
    newly: int = 0
    s = 0
    while s < ns:
        if inc_cnt[s] > 0 and bad[s] == 0 and blocked[s] == 0 and ind[s] == 0 and base_cnt[s] > 0:
            all_reach: list[int] = zero_list(nb)
            all_reach[0] = 1
            work0: list[int] = [0]
            while len(work0) > 0:
                cur0: int = work0.pop()
                for t1 in succs[cur0]:
                    if all_reach[t1] == 0:
                        all_reach[t1] = 1
                        work0.append(t1)
            has_base: list[int] = zero_list(nb)
            for bb1 in base_blks[s]:
                has_base[bb1] = 1
            in_base: list[int] = zero_list(nb)
            b = 0
            while b < nb:
                if b != 0 and all_reach[b] == 1:
                    in_base[b] = 1
                b += 1
            it0: int = 0
            while it0 < nb + 2:
                ch0: int = 0
                b = 0
                while b < nb:
                    if b != 0 and all_reach[b] == 1:
                        nb_in: int = 1
                        for p0 in preds[b]:
                            if all_reach[p0] == 0:
                                continue
                            pout: int = 0
                            if in_base[p0] == 1 or has_base[p0] == 1:
                                pout = 1
                            if pout == 0:
                                nb_in = 0
                                break
                        if nb_in != in_base[b]:
                            in_base[b] = nb_in
                            ch0 = 1
                    b += 1
                if ch0 == 0:
                    break
                it0 += 1
            ok: int = 1
            gfound: int = 0
            b = 0
            while b < nb:
                if gslot[b] == s:
                    gfound = 1
                    if all_reach[b] == 1 and in_base[b] == 0 and has_base[b] == 0:
                        ok = 0
                        break
                b += 1
            if gfound == 0:
                ok = 0
            reach: list[int] = zero_list(nb)
            reach[0] = 1
            work1: list[int] = [0]
            while len(work1) > 0:
                cur1: int = work1.pop()
                for t2 in succs[cur1]:
                    if gslot[cur1] == s and t2 == gtgt[cur1]:
                        continue
                    if reach[t2] == 0:
                        reach[t2] = 1
                        work1.append(t2)
            if ok == 1:
                is_inc: list[int] = zero_list(nb)
                for ib1 in inc_blks[s]:
                    is_inc[ib1] = 1
                    if reach[ib1] == 1:
                        ok = 0
                if ok == 1:
                    for ib2 in inc_blks[s]:
                        seen: list[int] = zero_list(nb)
                        work2: list[int] = []
                        for t3 in succs[ib2]:
                            if gslot[ib2] == s and t3 == gtgt[ib2]:
                                continue
                            if t3 == ib2:
                                ok = 0
                            elif seen[t3] == 0:
                                seen[t3] = 1
                                work2.append(t3)
                        while len(work2) > 0 and ok == 1:
                            cur2: int = work2.pop()
                            if is_inc[cur2] == 1:
                                ok = 0
                                break
                            for t4 in succs[cur2]:
                                if gslot[cur2] == s and t4 == gtgt[cur2]:
                                    continue
                                if t4 == ib2:
                                    ok = 0
                                elif seen[t4] == 0:
                                    seen[t4] = 1
                                    work2.append(t4)
                        if ok == 0:
                            break
            if ok == 1:
                ind[s] = 1
                slot_ub[s] = i64_max
                newly = 1
        s += 1
    return newly


def asm_nn_bounded_bits(f: Func, seed: list[int]) -> None:
    # Prove non-negative no-overflow int64 values via upper-bound dataflow at -O2/-O3
    # (e.g. rolling modular hashes `(h * k + ord(s[i])) % m`), upgrading seed only.
    if f.plan.opt2 != 1 or f.types.tagged != 0:
        return
    nv: int = f.nv
    if nv <= 0:
        return
    i64_max: int = 9223372036854775807
    ns: int = f.n_named
    ub: list[int] = neg_list(nv)
    slot_blocked: list[int] = zero_list(ns)
    for pp in f.params:
        if pp.slot >= 0 and pp.slot < ns:
            slot_blocked[pp.slot] = 1
    s: int = 0
    while s < ns:
        if s >= len(f.slot_ty) or f.slot_ty[s] != "int":
            slot_blocked[s] = 1
        s += 1
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "slot.addr" and ins.sidx >= 0 and ins.sidx < ns:
                slot_blocked[ins.sidx] = 1
            if ins.dst >= 0 and ins.dst < nv and machine_unique_def(f, ins.dst):
                if ins.op == "const.int" and ins.dst < len(f.cdef_known) and f.cdef_known[ins.dst] == 1:
                    if f.cdef_val[ins.dst] >= 0:
                        ub[ins.dst] = f.cdef_val[ins.dst]
                elif ins.op == "call.rt" and ins.rt == "pa_ord":
                    ub[ins.dst] = 1114111
                elif ins.op == "call.rt" and (ins.rt == "pa_bytes_at" or ins.rt == "pa_bytes_at_h"):
                    ub[ins.dst] = 255
                elif ins.op == "bin.mod" and len(ins.uses) > 1:
                    c: int = ins.uses[1]
                    if c >= 0 and c < len(f.cdef_known) and f.cdef_known[c] == 1 and f.cdef_val[c] > 0:
                        ub[ins.dst] = f.cdef_val[c] - 1
                elif ins.op == "bin.and" and len(ins.uses) > 1:
                    c0: int = ins.uses[0]
                    c1: int = ins.uses[1]
                    if c1 >= 0 and c1 < len(f.cdef_known) and f.cdef_known[c1] == 1 and f.cdef_val[c1] >= 0:
                        ub[ins.dst] = f.cdef_val[c1]
                    elif c0 >= 0 and c0 < len(f.cdef_known) and f.cdef_known[c0] == 1 and f.cdef_val[c0] >= 0:
                        ub[ins.dst] = f.cdef_val[c0]
    # Forward known non-negative store.global -> load.global within a basic block
    # (ignoring pure pa_rc_mark/pa_rc_cleanup calls) so gpromoted loop slots keep their bound.
    for bb in f.blocks:
        g_ub: dict[int, int] = {}
        for ins in bb.insts:
            if ins.op == "store.global" and ins.gidx >= 0:
                if len(ins.uses) > 0 and ins.uses[0] >= 0 and ins.uses[0] < nv and ub[ins.uses[0]] >= 0:
                    g_ub[ins.gidx] = ub[ins.uses[0]]
                elif ins.gidx in g_ub:
                    g_ub.pop(ins.gidx)
            elif ins.op == "load.global" and ins.gidx in g_ub and ins.dst >= 0 and ins.dst < nv and machine_unique_def(f, ins.dst):
                if ub[ins.dst] < 0:
                    ub[ins.dst] = g_ub[ins.gidx]
            elif ins.op.startswith("call.") and not (ins.op == "call.rt" and (ins.rt == "pa_rc_mark" or ins.rt == "pa_rc_cleanup")):
                g_ub.clear()
    ind: list[int] = zero_list(ns)
    slot_ub: list[int] = neg_list(ns)
    s_ub: list[int] = neg_list(ns)
    s_bad: list[int] = zero_list(ns)
    s_seen: list[int] = zero_list(ns)
    rounds: int = 0
    while rounds < 6:
        local_changed: int = asm_nn_local_slots(f, ub, slot_blocked)
        s = 0
        while s < ns:
            s_ub[s] = -1
            s_bad[s] = 0
            s_seen[s] = 0
            s += 1
        for bb in f.blocks:
            for ins in bb.insts:
                if ins.op != "store.slot" or ins.sidx < 0 or ins.sidx >= ns:
                    continue
                si: int = ins.sidx
                if slot_blocked[si] != 0 or ind[si] == 1:
                    continue
                if len(ins.uses) < 1 or ins.uses[0] < 0 or ins.uses[0] >= nv or ub[ins.uses[0]] < 0:
                    s_bad[si] = 1
                    continue
                s_seen[si] = 1
                if ub[ins.uses[0]] > s_ub[si]:
                    s_ub[si] = ub[ins.uses[0]]
        s = 0
        while s < ns:
            if ind[s] == 1:
                slot_ub[s] = i64_max
            elif slot_blocked[s] == 0 and s_bad[s] == 0 and s_seen[s] == 1:
                slot_ub[s] = s_ub[s]
            else:
                slot_ub[s] = -1
            s += 1
        any_changed: int = local_changed
        p: int = 0
        while p < 4:
            changed: int = 0
            for bb in f.blocks:
                for ins in bb.insts:
                    d: int = ins.dst
                    if d < 0 or d >= nv or ub[d] >= 0 or not machine_unique_def(f, d):
                        continue
                    if ins.op == "load.slot" and ins.sidx >= 0 and ins.sidx < ns:
                        if slot_ub[ins.sidx] >= 0:
                            ub[d] = slot_ub[ins.sidx]
                            changed = 1
                    elif ins.op == "mov" and len(ins.uses) > 0:
                        ua_m: int = ins.uses[0]
                        if ua_m >= 0 and ua_m < nv and ub[ua_m] >= 0:
                            ub[d] = ub[ua_m]
                            changed = 1
                    elif ins.op == "bin.add" and len(ins.uses) > 1:
                        ua: int = ins.uses[0]
                        ub_i: int = ins.uses[1]
                        if ua >= 0 and ua < nv and ub_i >= 0 and ub_i < nv and ub[ua] >= 0 and ub[ub_i] >= 0:
                            if ub[ua] <= i64_max - ub[ub_i]:
                                ub[d] = ub[ua] + ub[ub_i]
                                changed = 1
                    elif ins.op == "bin.mul" and len(ins.uses) > 1:
                        ua = ins.uses[0]
                        ub_i = ins.uses[1]
                        if ua >= 0 and ua < nv and ub_i >= 0 and ub_i < nv and ub[ua] >= 0 and ub[ub_i] >= 0:
                            if ub[ub_i] == 0 or ub[ua] <= i64_max // ub[ub_i]:
                                ub[d] = ub[ua] * ub[ub_i]
                                changed = 1
                    elif ins.op == "bin.shr" and len(ins.uses) > 1:
                        ua = ins.uses[0]
                        sh: int = ins.uses[1]
                        if (ua >= 0 and ua < nv and ub[ua] >= 0 and sh >= 0 and
                                sh < len(f.cdef_known) and f.cdef_known[sh] == 1 and
                                f.cdef_val[sh] >= 0 and f.cdef_val[sh] < 64):
                            ub[d] = ub[ua] >> f.cdef_val[sh]
                            changed = 1
            if changed == 0:
                break
            any_changed = 1
            p += 1
        need_ind: int = 0
        for bb in f.blocks:
            for ins in bb.insts:
                if ins.op == "store.slot" and ins.sidx >= 0 and ins.sidx < ns:
                    si = ins.sidx
                    if slot_blocked[si] == 0 and ind[si] == 0:
                        if len(ins.uses) < 1 or ins.uses[0] < 0 or ins.uses[0] >= nv or ub[ins.uses[0]] < 0:
                            need_ind = 1
        if need_ind == 1:
            if asm_nn_slot_loop(f, ub, slot_blocked, ind, slot_ub) == 1:
                any_changed = 1
        if any_changed == 0:
            break
        rounds += 1
    for v in range(nv):
        if ub[v] >= 0:
            seed[v] = 1
    asm_nn_ssa_bits(f, ub, seed)


def asm_nn_ssa_bits(f: Func, ub: list[int], seed: list[int]) -> None:
    # scalar_ssa turns slot counters and joins into mov phis. Recover non-negative
    # facts through pure mov chains/joins and guarded step-1 induction phis.
    nv: int = f.nv
    if nv <= 0:
        return
    nb: int = len(f.blocks)
    nn2: list[int] = zero_list(nv)
    def_total: list[int] = zero_list(nv)
    def_op: list[str] = [""] * nv
    def_u0: list[int] = neg_list(nv)
    def_u1: list[int] = neg_list(nv)
    mov_cnt: list[int] = zero_list(nv)
    mov_srcs: list[list[int]] = []
    mov_blks: list[list[int]] = []
    v: int = 0
    while v < nv:
        mov_srcs.append([])
        mov_blks.append([])
        if ub[v] >= 0 or seed[v] == 1:
            nn2[v] = 1
        v += 1
    pred_cnt: list[int] = zero_list(nb)
    pred_b: list[int] = neg_list(nb)
    b: int = 0
    while b < nb:
        insts: list[Inst] = f.blocks[b].insts
        if len(insts) > 0:
            last: Inst = insts[len(insts) - 1]
            if last.op == "jump":
                t: int = last.tgt
                if t >= 0 and t < nb:
                    pred_cnt[t] += 1
                    pred_b[t] = b
            elif last.op == "branch":
                t = last.tgt
                if t >= 0 and t < nb:
                    pred_cnt[t] += 1
                    pred_b[t] = b
                t = last.tgt2
                if t >= 0 and t < nb:
                    pred_cnt[t] += 1
                    pred_b[t] = b
        b += 1
    b = 0
    while b < nb:
        for ins in f.blocks[b].insts:
            d: int = ins.dst
            if d < 0 or d >= nv:
                continue
            def_total[d] += 1
            def_op[d] = ins.op
            if len(ins.uses) > 0:
                def_u0[d] = ins.uses[0]
            if len(ins.uses) > 1:
                def_u1[d] = ins.uses[1]
            if ins.op == "mov":
                mov_cnt[d] += 1
                if len(ins.uses) > 0:
                    mov_srcs[d].append(ins.uses[0])
                else:
                    mov_srcs[d].append(-1)
                mov_blks[d].append(b)
        b += 1
    passes: int = 0
    while passes < 8:
        changed: int = 0
        b = 0
        while b < nb:
            for ins in f.blocks[b].insts:
                d: int = ins.dst
                if d < 0 or d >= nv or nn2[d] != 0:
                    continue
                if ins.op == "mov" and len(ins.uses) > 0 and def_total[d] == 1:
                    s: int = ins.uses[0]
                    if s >= 0 and s < nv and nn2[s] == 1:
                        nn2[d] = 1
                        seed[d] = 1
                        changed = 1
                elif machine_unique_def(f, d):
                    before: int = nn2[d]
                    asm_nn_propagate(ins, nn2)
                    if nn2[d] == 1 and before == 0:
                        seed[d] = 1
                        changed = 1
            b += 1
        v = 0
        while v < nv:
            if nn2[v] == 0 and f.vtypes[v] == "int" and mov_cnt[v] > 0 and def_total[v] == mov_cnt[v]:
                ok: int = 1
                base: int = 0
                k: int = 0
                while k < len(mov_srcs[v]):
                    s: int = mov_srcs[v][k]
                    if s >= 0 and s < nv and nn2[s] == 1:
                        base = 1
                        k += 1
                        continue
                    step_ok: int = 0
                    if (s >= 0 and s < nv and def_total[s] == 1 and def_op[s] == "bin.add" and
                            f.vtypes[s] == "int"):
                        c: int = -1
                        if def_u0[s] == v:
                            c = def_u1[s]
                        elif def_u1[s] == v:
                            c = def_u0[s]
                        if (c >= 0 and c < len(f.cdef_known) and f.cdef_known[c] == 1 and
                                f.cdef_val[c] == 1):
                            eb: int = mov_blks[v][k]
                            if eb >= 0 and eb < nb and pred_cnt[eb] == 1:
                                pb: int = pred_b[eb]
                                if pb >= 0 and pb < nb:
                                    pinsts: list[Inst] = f.blocks[pb].insts
                                    if len(pinsts) > 0:
                                        last: Inst = pinsts[len(pinsts) - 1]
                                        if (last.op == "branch" and last.tgt == eb and
                                                last.tgt2 != eb and len(last.uses) == 1):
                                            cond: int = last.uses[0]
                                            if (cond >= 0 and cond < nv and def_total[cond] == 1 and
                                                    def_op[cond] == "cmp.lt" and
                                                    def_u0[cond] == s and def_u1[cond] != s):
                                                bnd: int = def_u1[cond]
                                                if (bnd >= 0 and bnd < nv and
                                                        f.vtypes[bnd] == "int"):
                                                    step_ok = 1
                    if step_ok == 0:
                        ok = 0
                        break
                    k += 1
                if ok == 1 and base == 1:
                    nn2[v] = 1
                    seed[v] = 1
                    changed = 1
            v += 1
        if changed == 0:
            break
        passes += 1


def asm_nn_window(f: Func, nn: list[int]) -> None:
    # Merge window bits into text recomputation before applying -O2 handoff overrides.
    seed: list[int] = asm_nn_window_bits(f, f.nv)
    asm_nn_bounded_bits(f, seed)
    o2_nn_apply(f, nn, seed)

# Exact unsigned upper bound, or -1 when the sign or bound is unknown.
def word_ceiling(f: Func, st: EmitState, v: int) -> int:
    if not machine_unique_def(f, v) or f.vtypes[v] != "int":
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
    # The int32 immediate cache is not a separate proof of the value.
    if v < 0 or v >= len(f.cdef_val):
        return BIG
    if v < len(f.cdef_known) and f.cdef_known[v] == 1:
        return f.cdef_val[v]
    return BIG


def int_test_branch(st: EmitState, f: Func, rows: list[Inst], i: int) -> bool:
    # Fuse x % 2^k == 0 / (x & mask) == 0 with branch into testq + jcc.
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
    # Fuse single-use same-block int `mul const` + `add const` into LEA (scales 1/2/3/4/5/8/9).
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
        # Reuse o2_fuse_plan check so LEA does not attempt to write a memory destination.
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
    # mulq clobbers %rax; if dividend is already in %rax, save it to %r9 before subtracting.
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


def emit_udiv64_const(st: EmitState, bop: int, d: int) -> int:
    # Full-range u64 constant div/mod via Hacker's Delight 65-bit magic:
    # q = mulhu(x, m_lo); res = (((x - q) >> 1) + q) >> (L - 1).
    mg: list[int] = udiv_magic(d)
    if mg[0] == 0:
        return 0
    mp: int = mg[1]
    L: int = mg[2]
    emit2(st, "movq", "%rax", "%r10")
    if st.abi.gnu_cfi == 1:
        lab: str = emit_ro_const64(st, mp)
        emit1(st, "mulq", lab + "(%rip)")
    else:
        emit1(st, "movabsq", "$" + hex64_16(mp) + ", %rcx")
        emit1(st, "mulq", "%rcx")
    emit2(st, "movq", "%r10", "%rcx")
    emit2(st, "subq", "%rdx", "%rcx")
    emit_imm_i(st, "shrq", 1, "%rcx")
    emit2(st, "addq", "%rdx", "%rcx")
    if L > 1:
        emit_imm_i(st, "shrq", L - 1, "%rcx")
    if bop != BIN_MOD:
        emit2(st, "movq", "%rcx", "%rax")
        return 1
    if d <= 2147483647:
        emit_imm_i(st, "imulq", d, "%rcx")
    else:
        emit1(st, "movabsq", "$" + hex64_16(d) + ", %rax")
        emit2(st, "imulq", "%rax", "%rcx")
    emit2(st, "subq", "%rcx", "%r10")
    emit2(st, "movq", "%r10", "%rax")
    return 1


def gen_vcall_static(st: EmitState, f: Func, ins: Inst) -> None:
    # VCallStatic: self (uses[0]) is used only for vtable lookup; args start at uses[1].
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
    emit_machine_call(st, "*" + str(ins.ival * 8) + "(%r11)")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            move_fp(st, d, "%xmm0")
        elif d != "%rax":
            emit2(st, "movq", "%rax", d)
