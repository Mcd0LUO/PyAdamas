# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


# Promoted float slot register pool (SysV).
FP_SLOT_REGS: list[str] = ["%xmm8", "%xmm9", "%xmm10", "%xmm11",
                           "%xmm12", "%xmm13", "%xmm14", "%xmm15"]
# On Win64 only xmm0-5 are volatile (xmm0-3 carry args); restrict promoted slots
# to xmm4/xmm5 to avoid saving non-volatile XMM regs in prologue.
WIN64_FP_SLOT_REGS: list[str] = ["%xmm4"]


def fpslot_win64_pool(f: Func) -> list[str]:
    # On Win64 promote at most 1 float slot in xmm4 so xmm3/xmm5 stay available as temps.
    return ["%xmm4"]


def fpslot_is_xmm(s: str) -> bool:
    if len(s) > 4 and s.startswith("%xmm"):
        return True
    return False


def fpslot_smem(f: Func, s: int) -> str:
    # Stack home address of a promoted slot (used for spill/reload).
    return str(f.out_bytes + 8 * s) + "(%rsp)"


def o2_fpslot_analyze(m: Module, f: Func) -> None:
    # -O2 float named-slot promotion and call-site spill/reload masks (no-op at -O0).
    f.fp_slots = []
    f.fp_masks = []
    if m.plan.opt2 != 1:
        return
    if f.is_gen == 1:
        return
    if m.plan.abi.win64 == 1:
        hf0: int = 0
        if f.idx >= 0 and f.idx < len(m.handler_flags):
            hf0 = m.handler_flags[f.idx]
        if hf0 == 1:
            return
    ns: int = f.n_named
    if ns == 0:
        return
    slot_pool: list[str] = FP_SLOT_REGS
    if m.plan.abi.win64 == 1:
        slot_pool = fpslot_win64_pool(f)
    # 1. Score candidates (loads + stores; exclude address-taken slots).
    addr_taken: list[int] = zero_list(ns)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "slot.addr" and ins.sidx >= 0 and ins.sidx < ns:
                addr_taken[ins.sidx] = 1
    score: list[int] = zero_list(ns)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "load.slot" or ins.op == "store.slot":
                if ins.sidx >= 0 and ins.sidx < ns:
                    if addr_taken[ins.sidx] == 0:
                        score[ins.sidx] += 1
    # 2. Exclude handler-hazard slots (longjmp reverts registers).
    hz: list[int] = zero_list(ns)
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    nb: int = len(f.blocks)
    if hf == 1:
        in_handler: list[int] = zero_list(nb)
        if m.plan.policy.modern_frames:
            seen_depth: list[int] = [-1] * nb
            work_b: list[int] = [0]
            work_d: list[int] = [0]
            while len(work_b) > 0:
                cb: int = work_b.pop()
                cd: int = work_d.pop()
                if cb < 0 or cb >= nb or cd <= seen_depth[cb]:
                    continue
                seen_depth[cb] = cd
                d_cur: int = cd
                if d_cur > 0:
                    in_handler[cb] = 1
                for ins in f.blocks[cb].insts:
                    if ins.op == "call.rt" and ins.rt == "pa_handler_push":
                        d_cur += 1
                        in_handler[cb] = 1
                    elif ins.op == "call.rt" and (ins.rt == "pa_handler_leave" or
                                                   ins.rt == "pa_handler_discard"):
                        if d_cur > 0:
                            d_cur -= 1
                if d_cur > 16:
                    d_cur = 16
                if len(f.blocks[cb].insts) > 0:
                    last_ins: Inst = f.blocks[cb].insts[len(f.blocks[cb].insts) - 1]
                    if last_ins.op == "jump":
                        if last_ins.tgt >= 0 and last_ins.tgt < nb and d_cur > seen_depth[last_ins.tgt]:
                            work_b.append(last_ins.tgt)
                            work_d.append(d_cur)
                    elif last_ins.op == "branch":
                        if last_ins.tgt >= 0 and last_ins.tgt < nb and d_cur > seen_depth[last_ins.tgt]:
                            work_b.append(last_ins.tgt)
                            work_d.append(d_cur)
                        if last_ins.tgt2 >= 0 and last_ins.tgt2 < nb and d_cur > seen_depth[last_ins.tgt2]:
                            work_b.append(last_ins.tgt2)
                            work_d.append(d_cur)
        else:
            opened: int = 0
            b: int = 0
            while b < nb:
                for ins in f.blocks[b].insts:
                    if ins.op == "call.rt" and ins.rt == "pa_handler_push":
                        opened += 1
                    elif ins.op == "call.rt" and (ins.rt == "pa_handler_leave" or
                                                   ins.rt == "pa_handler_discard"):
                        if opened > 0:
                            opened -= 1
                if opened > 0:
                    in_handler[b] = 1
                b += 1
        s0: int = 0
        while s0 < ns:
            wrote: bool = False
            readv: bool = False
            b = 0
            while b < nb:
                for ins in f.blocks[b].insts:
                    if ins.op == "store.slot":
                        if ins.sidx == s0 and in_handler[b] == 1:
                            wrote = True
                    elif ins.op == "load.slot":
                        if ins.sidx == s0:
                            readv = True
                b += 1
            if wrote and readv:
                hz[s0] = 1
            s0 += 1
    # 3. Select candidates via linear scan (or frequency path when PYADAMAS_NO_RA=1).
    hot_s: list[int] = []
    hot_r: list[int] = []
    lin: bool = False
    if f.is_gen == 0 and f.plan.linear_ra == 1:
        lin = True
    if lin:
        hot_s = ra2_fp_slots(m, f, addr_taken, hz, slot_pool)
        hot_r = ra2_fp_regidx(f, hot_s, slot_pool)
    else:
        hot_n: list[int] = []
        s: int = 0
        while s < ns:
            if score[s] > 0 and hz[s] == 0 and addr_taken[s] == 0:
                # Exclude pinned entry-arg parameter slots.
                if f.pin_entry[s] == "":
                    if is_fp_ty(f.slot_ty[s]) == 1:
                        hot_s.append(s)
                        hot_n.append(score[s])
            s += 1
        i: int = 1
        while i < len(hot_s):
            j: int = i
            while j > 0:
                a3: int = j - 1
                swap2: bool = False
                if hot_n[j] > hot_n[a3]:
                    swap2 = True
                elif hot_n[j] == hot_n[a3] and hot_s[j] < hot_s[a3]:
                    swap2 = True
                if swap2:
                    tn: int = hot_n[j]
                    hot_n[j] = hot_n[a3]
                    hot_n[a3] = tn
                    tv: int = hot_s[j]
                    hot_s[j] = hot_s[a3]
                    hot_s[a3] = tv
                    j -= 1
                else:
                    j = 0
            i += 1
    # Linear scan may promote more slots than physical xmm regs (non-overlapping slots
    # share regs), so mask bits index slots rather than physical registers.
    # The frequency path caps at 8 promoted slots.
    kf: int = len(hot_s)
    if not lin and kf > len(slot_pool):
        kf = len(slot_pool)
    # Spill mask is 64 bits wide; keep slots beyond bit 63 on the stack so none go unprotected.
    while kf > 64:
        kf -= 1
        f.slot_reg[hot_s[kf]] = ""
    if kf == 0:
        return
    fpidx: list[int] = neg_list(ns)
    j = 0
    while j < kf:
        f.fp_slots.append(hot_s[j])
        regi: int = j
        if lin:
            regi = hot_r[j]
        f.slot_reg[hot_s[j]] = slot_pool[regi]
        fpidx[hot_s[j]] = j
        j += 1
    # 4. Block-level liveness restricted to promoted slots.
    use_b: list[int] = zero_list(nb)
    def_b: list[int] = zero_list(nb)
    b = 0
    while b < nb:
        defined: int = 0
        used: int = 0
        for ins in f.blocks[b].insts:
            if ins.sidx >= 0 and ins.sidx < ns:
                fi: int = fpidx[ins.sidx]
                if fi >= 0:
                    if ins.op == "load.slot":
                        if (defined & (1 << fi)) == 0:
                            used = used | (1 << fi)
                    elif ins.op == "store.slot":
                        defined = defined | (1 << fi)
        use_b[b] = used
        def_b[b] = defined
        b += 1
    succ: list[list[int]] = []
    b = 0
    while b < nb:
        sl: list[int] = []
        insts: list[Inst] = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 < nb:
                sl.append(b + 1)
        else:
            last: Inst = insts[len(insts) - 1]
            if last.op == "jump":
                if last.tgt >= 0 and last.tgt < nb:
                    sl.append(last.tgt)
            elif last.op == "branch":
                if last.tgt >= 0 and last.tgt < nb:
                    sl.append(last.tgt)
                if last.tgt2 >= 0 and last.tgt2 < nb:
                    sl.append(last.tgt2)
            elif last.op == "return" or last.op == "gen.yield" or last.op == "gen.await":
                pass
            elif last.op == "gen.rethrow" or last.op == "gen.done":
                pass
            else:
                if b + 1 < nb:
                    sl.append(b + 1)
        succ.append(sl)
        b += 1
    live_in: list[int] = zero_list(nb)
    live_out: list[int] = zero_list(nb)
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
        o: int = 0
        for sb in succ[b]:
            o = o | live_in[sb]
        inn: int = use_b[b] | (o & (0 - 1 - def_b[b]))
        if o != live_out[b] or inn != live_in[b]:
            live_out[b] = o
            live_in[b] = inn
            for pb in pred[b]:
                if inq[pb] == 0:
                    inq[pb] = 1
                    work.append(pb)
    # 5. Per-instruction live-after masks (aliased single-use loads extend liveness to their use).
    f.fp_masks = []
    b = 0
    while b < nb:
        insts = f.blocks[b].insts
        n: int = len(insts)
        firstpos: list[int] = big_list(f.nv)
        k: int = 0
        while k < n:
            x: Inst = insts[k]
            for v in x.uses:
                if v >= 0 and v < f.nv and firstpos[v] == BIG:
                    firstpos[v] = k
            k += 1
        alias_use: list[int] = zero_list(n)
        k = 0
        while k < n:
            x = insts[k]
            if x.op == "load.slot" and x.dst >= 0 and x.dst < f.nv:
                fi = -1
                if x.sidx >= 0 and x.sidx < ns:
                    fi = fpidx[x.sidx]
                if fi >= 0 and f.use_count[x.dst] == 1 and f.cross_block[x.dst] == 0:
                    us: int = firstpos[x.dst]
                    if us > k and us < n:
                        clob: bool = False
                        q: int = k + 1
                        while q < us:
                            y: Inst = insts[q]
                            if y.op == "store.slot" and slot_write_clobbers(f, x.sidx, y.sidx):
                                clob = True
                                q = us
                            q += 1
                        if not clob:
                            alias_use[us] = alias_use[us] | (1 << fi)
            k += 1
        masks: list[int] = zero_list(n)
        cur: int = live_out[b]
        k = n - 1
        while k >= 0:
            masks[k] = cur
            cur = cur | alias_use[k]
            x = insts[k]
            if x.sidx >= 0 and x.sidx < ns:
                fi = fpidx[x.sidx]
                if fi >= 0:
                    if x.op == "store.slot":
                        cur = cur & (0 - 1 - (1 << fi))
                    elif x.op == "load.slot":
                        cur = cur | (1 << fi)
            k -= 1
        f.fp_masks.append(masks)
        b += 1


def fpslot_call_mask(f: Func, bi: int, pos: int) -> int:
    if bi < 0 or bi >= len(f.fp_masks) or pos < 0 or pos >= len(f.fp_masks[bi]):
        return 0
    mask: int = f.fp_masks[bi][pos]
    if mask != 0 and fpslot_preserved_by_index(f, bi, pos):
        return 0
    return mask


def emit_fp_homes(st: EmitState, f: Func, mask: int, restore: bool) -> None:
    for i in range(len(f.fp_slots)):
        if mask & (1 << i):
            slot: int = f.fp_slots[i]
            reg: str = f.slot_reg[slot]
            home: str = fpslot_smem(f, slot)
            if restore:
                emit2(st, "movsd", home, reg)
            else:
                emit2(st, "movsd", reg, home)


def emit_machine_call(st: EmitState, callee: str) -> None:
    # Protect actual calls, including implicit helpers and indirect calls.
    # A fast path jumping past the call also jumps past the spill pair.
    mask: int = 0
    if st.fp_owner:
        mask = fpslot_call_mask(st.fp_owner[0], st.cur_block, st.cur_pos)
    if st.in_step:
        step: EmissionStep = st.steps[len(st.steps) - 1]
        step.calls.append(callee)
        step.spill_masks.append(mask)
    if mask != 0:
        emit_fp_homes(st, st.fp_owner[0], mask, False)
    emit(st, "\tcall " + callee)
    if mask != 0:
        emit_fp_homes(st, st.fp_owner[0], mask, True)


def fpslot_preserved_by_index(f: Func, bi: int, i: int) -> bool:
    if f.plan.abi.win64 == 1:
        # On Win64 promoted slots use volatile xmm4/5, so index.get slow path must also spill/reload.
        return False
    b: Block = f.blocks[bi]
    if i < 0 or i >= len(b.insts):
        return False
    ins: Inst = b.insts[i]
    if ins.op != "index.get" or vreg_tagged(f, ins.dst) == 1:
        return False
    if len(ins.uses) > 0 and ins.uses[0] >= 0 and ins.uses[0] < len(f.vtypes):
        if f.vtypes[ins.uses[0]] == "str":
            return False
    return True
