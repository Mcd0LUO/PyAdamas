# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


# Promoted float slot register pool (SysV).
FP_SLOT_REGS: list[str] = ["%xmm8", "%xmm9", "%xmm10", "%xmm11",
                           "%xmm12", "%xmm13", "%xmm14", "%xmm15"]
# On Win64, xmm10-xmm15 are callee-saved and unused by SIMD/fpwin/call scratch helpers.
WIN64_FP_SLOT_REGS: list[str] = ["%xmm10", "%xmm11", "%xmm12", "%xmm13", "%xmm14", "%xmm15"]


def fpslot_win64_pool(f: Func) -> list[str]:
    return WIN64_FP_SLOT_REGS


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
    f.saved_xmms = []
    f.xmm_save_off = 0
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
    if m.plan.abi.win64 == 1:
        for xr in WIN64_FP_SLOT_REGS:
            used_xr: bool = False
            for sj in f.fp_slots:
                if f.slot_reg[sj] == xr:
                    used_xr = True
                    break
            if used_xr:
                f.saved_xmms.append(xr)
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
            if reg in f.saved_xmms:
                continue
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


def fpsd_def_in_block(b: Block, v: int) -> int:
    i: int = 0
    while i < len(b.insts):
        if b.insts[i].dst == v:
            return i
        i += 1
    return -1


def fpsd_is_d(b: Block, d_v: int, d_slot: int, v0: int) -> bool:
    if v0 == d_v:
        return True
    if d_slot >= 0:
        di0: int = fpsd_def_in_block(b, v0)
        return di0 >= 0 and b.insts[di0].op == "load.slot" and b.insts[di0].sidx == d_slot
    return False


def fpsd_inv_op(f: Func, st: EmitState, v: int, bi: int, cond_bi: int,
                i_slot: int, is_fp: int) -> str:
    if v < 0 or v >= f.nv:
        return ""
    if f.def_count[v] == 1:
        db: int = f.def_block[v]
        dp: int = f.def_pos[v]
        if db >= 0 and db < len(f.blocks):
            pos: int = dp
            k: int = 0
            while k < db:
                pos -= len(f.blocks[k].insts)
                k += 1
            if pos >= 0 and pos < len(f.blocks[db].insts):
                di: Inst = f.blocks[db].insts[pos]
                if is_fp == 0 and di.op == "const.int":
                    iv: int = di.ival
                    if iv >= -2147483648 and iv <= 2147483647:
                        return "$" + str(iv)
                    return ""
                if di.op == "load.slot" and di.sidx >= 0 and di.sidx < f.n_named:
                    if di.sidx != i_slot:
                        sm: str = slot_mop(f, di.sidx)
                        if sm != "" and sm not in ("%rax", "%rcx", "%rdx", "%r8", "%r9", "%r10", "%r11", "%xmm0", "%xmm1", "%xmm2", "%xmm3", "%xmm5"):
                            return sm
                    return ""
        if db == bi or db == cond_bi:
            return ""
    if f.def_block[v] == bi or f.def_block[v] == cond_bi:
        return ""
    op: str = vreg_mop(f, v)
    if op == "" or op in ("%rax", "%rcx", "%rdx", "%r8", "%r9", "%r10", "%r11", "%xmm0", "%xmm1", "%xmm2", "%xmm3", "%xmm5"):
        return ""
    return op


def o2_fp_sqrt_div_sum_try(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    # Strict-IEEE 4-lane AVX2 / 2-lane SSE2 batching for:
    #   while i < limit (or <= limit): d = float(i); s = s +/- sqrt(d) / (d + c); i += 1
    # Computes sqrt/div lanes in parallel, then adds into s strictly left-to-right.
    if m.plan.opt2 != 1 or f.is_gen != 0 or f.is_gen_wrapper != 0:
        return 0
    if m.tags_on == 1 or m.types.tagged == 1:
        return 0
    if f.idx >= 0 and f.idx < len(m.handler_flags) and m.handler_flags[f.idx] != 0:
        return 0
    ins: list[Inst] = b.insts
    nins: int = len(ins)
    if nins < 8 or nins > 20:
        return 0
    if ins[nins - 1].op != "jump":
        return 0
    cond_bi: int = ins[nins - 1].tgt
    if cond_bi < 0 or cond_bi >= len(f.blocks) or cond_bi == bi:
        return 0
    cins: list[Inst] = f.blocks[cond_bi].insts
    if len(cins) != 3:
        return 0
    if cins[0].op != "load.slot" or cins[1].op not in ("cmp.lt", "cmp.le") or cins[2].op != "branch":
        return 0
    is_le: int = 1 if cins[1].op == "cmp.le" else 0
    i_slot: int = cins[0].sidx
    if i_slot < 0 or i_slot >= f.n_named or f.slot_ty[i_slot] != "int":
        return 0
    if len(cins[1].uses) != 2 or cins[1].uses[0] != cins[0].dst:
        return 0
    if len(cins[2].uses) != 1 or cins[2].uses[0] != cins[1].dst or cins[2].tgt != bi:
        return 0
    i_mop: str = slot_mop(f, i_slot)
    if i_mop == "" or i_mop in ("%rax", "%rcx", "%rdx", "%r8", "%r9", "%r10", "%r11"):
        return 0
    limit_op: str = fpsd_inv_op(f, st, cins[1].uses[1], bi, cond_bi, i_slot, 0)
    if limit_op == "":
        return 0
    # Scan body ops.
    sqrt_i: int = -1
    div_i: int = -1
    conv_i: int = -1
    store_d: int = -1
    store_s: int = -1
    store_i: int = -1
    k: int = 0
    while k < nins - 1:
        x: Inst = ins[k]
        if x.op == "call.rt":
            if x.rt != "pa_math_sqrt" or len(x.uses) != 1 or x.dst < 0 or sqrt_i >= 0:
                return 0
            sqrt_i = k
        elif x.op == "convert":
            if x.typ != "float" or len(x.uses) != 1 or x.dst < 0 or conv_i >= 0:
                return 0
            conv_i = k
        elif x.op == "bin.div":
            if x.typ != "float" or len(x.uses) != 2 or x.dst < 0 or div_i >= 0:
                return 0
            div_i = k
        elif x.op == "store.slot":
            if len(x.uses) != 1 or x.sidx < 0 or x.sidx >= f.n_named:
                return 0
            if x.sidx == i_slot:
                if store_i >= 0:
                    return 0
                store_i = k
            elif f.slot_ty[x.sidx] == "float":
                di_s: int = fpsd_def_in_block(b, x.uses[0])
                if di_s >= 0 and ins[di_s].op == "convert":
                    if store_d >= 0:
                        return 0
                    store_d = k
                else:
                    if store_s >= 0:
                        return 0
                    store_s = k
            else:
                return 0
        elif x.op not in ("load.slot", "const.int", "bin.add", "bin.sub"):
            return 0
        k += 1
    if sqrt_i < 0 or div_i < 0 or conv_i < 0 or store_s < 0 or store_i < 0:
        return 0
    if store_i < store_s:
        return 0
    s_slot: int = ins[store_s].sidx
    d_slot: int = ins[store_d].sidx if store_d >= 0 else -1
    if s_slot == d_slot or s_slot == i_slot or d_slot == i_slot:
        return 0
    s_mop: str = slot_mop(f, s_slot)
    if s_mop == "" or s_mop in ("%xmm0", "%xmm1", "%xmm2", "%xmm3", "%xmm5"):
        return 0
    # Verify convert takes load.slot(i_slot).
    ci_u: int = fpsd_def_in_block(b, ins[conv_i].uses[0])
    if ci_u < 0 or ins[ci_u].op != "load.slot" or ins[ci_u].sidx != i_slot:
        return 0
    d_v: int = ins[conv_i].dst
    # Verify sqrt(d).
    if not fpsd_is_d(b, d_v, d_slot, ins[sqrt_i].uses[0]):
        return 0
    # Verify div(sqrt(d), d + c).
    if ins[div_i].uses[0] != ins[sqrt_i].dst:
        return 0
    den_i: int = fpsd_def_in_block(b, ins[div_i].uses[1])
    if den_i < 0 or ins[den_i].op != "bin.add" or ins[den_i].typ != "float" or len(ins[den_i].uses) != 2:
        return 0
    c_v: int = -1
    if fpsd_is_d(b, d_v, d_slot, ins[den_i].uses[0]):
        c_v = ins[den_i].uses[1]
    elif fpsd_is_d(b, d_v, d_slot, ins[den_i].uses[1]):
        c_v = ins[den_i].uses[0]
    else:
        return 0
    c_op: str = fpsd_inv_op(f, st, c_v, bi, cond_bi, i_slot, 1)
    if c_op == "" or c_op == s_mop:
        return 0
    # Verify s = s +/- div_res.
    acc_i: int = fpsd_def_in_block(b, ins[store_s].uses[0])
    if acc_i < 0 or ins[acc_i].op not in ("bin.add", "bin.sub") or ins[acc_i].typ != "float" or len(ins[acc_i].uses) != 2:
        return 0
    is_sub: int = 1 if ins[acc_i].op == "bin.sub" else 0
    s_ld_i: int = fpsd_def_in_block(b, ins[acc_i].uses[0])
    if s_ld_i < 0 or ins[s_ld_i].op != "load.slot" or ins[s_ld_i].sidx != s_slot:
        return 0
    if ins[acc_i].uses[1] != ins[div_i].dst:
        return 0
    # Verify i = i + 1.
    inc_i: int = fpsd_def_in_block(b, ins[store_i].uses[0])
    if inc_i < 0 or ins[inc_i].op != "bin.add" or len(ins[inc_i].uses) != 2:
        return 0
    il_i: int = fpsd_def_in_block(b, ins[inc_i].uses[0])
    if il_i < 0 or ins[il_i].op != "load.slot" or ins[il_i].sidx != i_slot:
        return 0
    one_v: int = ins[inc_i].uses[1]
    if one_v < 0 or one_v >= len(f.cdef_val) or f.cdef_val[one_v] != 1:
        return 0
    # Ensure d_slot is not read outside bi (if written, update at exit isn't needed).
    if d_slot >= 0:
        for bb in f.blocks:
            if bb.blk == bi:
                continue
            for ui in bb.insts:
                if ui.op == "load.slot" and ui.sidx == d_slot:
                    return 0
    # Ensure no body vreg escapes.
    for x2 in ins:
        if x2.dst >= 0:
            if x2.dst in (ins[sqrt_i].dst, ins[div_i].dst, ins[den_i].dst, ins[acc_i].dst):
                if f.use_count[x2.dst] != 1:
                    return 0
    # Emit AVX2 (4-wide) / SSE2 (2-wide) strict-IEEE loop using only ymm0-3, xmm5, rax, rcx.
    slow: str = fresh_label(st, "fpsdslow")
    c_off: str = fresh_label(st, "fpsdoff")
    c_s4: str = fresh_label(st, "fpsds4")
    c_s2: str = fresh_label(st, "fpsds2")
    avx_loop: str = fresh_label(st, "fpsdavx")
    avx_end: str = fresh_label(st, "fpsdavxend")
    sse_chk: str = fresh_label(st, "fpsdssechk")
    sse_loop: str = fresh_label(st, "fpsdsse")
    done: str = fresh_label(st, "fpsddone")
    v_acc: str = "vsubsd" if is_sub == 1 else "vaddsd"
    s_acc: str = "subsd" if is_sub == 1 else "addsd"
    abi_ro_section_begin(st)
    emit(st, "\t.p2align 5")
    emit(st, c_off + ":")
    emit(st, "\t.double 0.0, 1.0, 2.0, 3.0")
    emit(st, c_s4 + ":")
    emit(st, "\t.double 4.0, 4.0, 4.0, 4.0")
    emit(st, c_s2 + ":")
    emit(st, "\t.double 2.0, 2.0")
    abi_ro_section_end(st)
    emit(st, "\t# VECT fp_sqrt_div_sum: strict-IEEE parallel sqrt/div, left-to-right sum")
    # Guard i0 >= 0, limit <= 2^52 - 4, count >= 2.
    emit2(st, "movq", i_mop, "%rax")
    emit2(st, "testq", "%rax", "%rax")
    emit1(st, "js", slow)
    emit2(st, "movq", limit_op, "%rcx")
    emit1(st, "movabsq", "$4503599627370490, %rdx")
    emit2(st, "cmpq", "%rdx", "%rcx")
    emit1(st, "jg", slow)
    emit2(st, "subq", "%rax", "%rcx")
    emit1(st, "jo", slow)
    if is_le == 1:
        emit1(st, "incq", "%rcx")
        emit1(st, "jo", slow)
    emit2(st, "cmpq", "$2", "%rcx")
    emit1(st, "jl", slow)
    # Load running sum s -> xmm5, initial d = float(i0) -> xmm2, c -> xmm3.
    move_fp(st, "%xmm5", s_mop)
    emit2(st, "cvtsi2sdq", "%rax", "%xmm2")
    move_fp(st, "%xmm3", c_op)
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", sse_chk)
    emit2(st, "cmpq", "$4", "%rcx")
    emit1(st, "jl", sse_chk)
    emit2(st, "vbroadcastsd", "%xmm2", "%ymm2")
    emit(st, "\tvaddpd " + c_off + "(%rip), %ymm2, %ymm2")
    emit2(st, "vbroadcastsd", "%xmm3", "%ymm3")
    emit(st, "\t.p2align 4")
    emit(st, avx_loop + ":")
    emit(st, "\tvsqrtpd %ymm2, %ymm0")
    emit(st, "\tvaddpd %ymm3, %ymm2, %ymm1")
    emit(st, "\tvdivpd %ymm1, %ymm0, %ymm0")
    emit(st, "\tvaddpd " + c_s4 + "(%rip), %ymm2, %ymm2")
    emit(st, "\tvextractf128 $1, %ymm0, %xmm1")
    emit(st, "\t" + v_acc + " %xmm0, %xmm5, %xmm5")
    emit(st, "\tvunpckhpd %xmm0, %xmm0, %xmm0")
    emit(st, "\t" + v_acc + " %xmm0, %xmm5, %xmm5")
    emit(st, "\t" + v_acc + " %xmm1, %xmm5, %xmm5")
    emit(st, "\tvunpckhpd %xmm1, %xmm1, %xmm1")
    emit(st, "\t" + v_acc + " %xmm1, %xmm5, %xmm5")
    emit2(st, "addq", "$4", "%rax")
    emit2(st, "subq", "$4", "%rcx")
    emit2(st, "cmpq", "$4", "%rcx")
    emit1(st, "jge", avx_loop)
    emit(st, avx_end + ":")
    emit(st, "\tvzeroupper")
    emit(st, sse_chk + ":")
    emit2(st, "cmpq", "$2", "%rcx")
    emit1(st, "jl", done)
    emit2(st, "unpcklpd", "%xmm2", "%xmm2")
    emit2(st, "addpd", c_off + "(%rip)", "%xmm2")
    emit2(st, "unpcklpd", "%xmm3", "%xmm3")
    emit(st, "\t.p2align 4")
    emit(st, sse_loop + ":")
    emit2(st, "sqrtpd", "%xmm2", "%xmm0")
    emit2(st, "movapd", "%xmm2", "%xmm1")
    emit2(st, "addpd", "%xmm3", "%xmm1")
    emit2(st, "divpd", "%xmm1", "%xmm0")
    emit2(st, "addpd", c_s2 + "(%rip)", "%xmm2")
    emit2(st, s_acc, "%xmm0", "%xmm5")
    emit2(st, "unpckhpd", "%xmm0", "%xmm0")
    emit2(st, s_acc, "%xmm0", "%xmm5")
    emit2(st, "addq", "$2", "%rax")
    emit2(st, "subq", "$2", "%rcx")
    emit2(st, "cmpq", "$2", "%rcx")
    emit1(st, "jge", sse_loop)
    emit(st, done + ":")
    move_fp(st, s_mop, "%xmm5")
    emit2(st, "movq", "%rax", i_mop)
    if d_slot >= 0:
        d_mop: str = slot_mop(f, d_slot)
        if d_mop != "":
            emit1(st, "decq", "%rax")
            emit2(st, "cvtsi2sdq", "%rax", "%xmm0")
            move_fp(st, d_mop, "%xmm0")
            emit1(st, "incq", "%rax")
    emit1(st, "jmp", block_label(f.idx, cond_bi))
    emit(st, slow + ":")
    return 1
