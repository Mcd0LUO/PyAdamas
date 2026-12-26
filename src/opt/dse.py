# Conservative dead-store elimination for optional IR passes. Only stores that
# MemorySSA proves dead inside one block (unaddressed local scalar slot, no
# intervening access, overwritten by another store to the same slot) are
# removed. All instructions before the store, including value evaluation and
# side effects, remain in place.

DSE_EH_OPS: list[str] = ["eh.begin", "eh.end", "eh.landing.pad", "setjmp"]
DSE_EH_RT_PREFIX: list[str] = ["pa_eh_", "pa_handler_", "pa_exc_", "pa_raise", "pa_reraise"]


def dse_eh_symbol(name: str) -> int:
    i: int = 0
    while i < len(DSE_EH_RT_PREFIX):
        if name.startswith(DSE_EH_RT_PREFIX[i]):
            return 1
        i += 1
    return 0


def dse_bailout(f: IRFunc) -> int:
    if f.handler_flag == 1 or f.closure_flag > 0:
        return 1
    bi: int = 0
    while bi < len(f.blocks):
        block: IRBlock = f.blocks[bi]
        if block.name.startswith("try.") or block.name.startswith("with."):
            return 1
        insts: list[IRInst] = block.insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            op: str = ins.op
            if ir_op_in(DSE_EH_OPS, op) == 1:
                return 1
            if op.startswith("gen."):
                return 1
            if op == "call.rt" and dse_eh_symbol(ins.operands.symbol) == 1:
                return 1
            term: int = 0
            if ir_op_in(IR_TERMINATORS, op) == 1:
                term = 1
            elif op == "call.rt" and runtime_entry(ins.operands.symbol).noreturn:
                term = 1
            if term == 1 and ii + 1 != len(insts):
                return 1
            ii += 1
        bi += 1
    return 0


def dse_scalar_ty(t: str) -> int:
    if t == "int" or t == "bool" or t == "float":
        return 1
    return 0


def dse_barrier(m: IRModule, ins: IRInst, types: list[str]) -> int:
    if ins.rw_slot >= 0 or ins.guarded_index != 0:
        return 1
    op: str = ins.op
    if op == "return":
        return 1
    if op == "branch":
        if len(ins.uses) != 1:
            return 1
        v: int = ins.uses[0]
        if v < 0 or v >= len(types) or types[v] != "bool":
            return 1
        return 0
    if op.startswith("cmp."):
        if ir_memory_inst_effect(ins, len(m.funcs)) != 0:
            return 1
        if len(ins.uses) != 2 or ins.typ != "bool":
            return 1
        v0: int = ins.uses[0]
        v1: int = ins.uses[1]
        if v0 < 0 or v1 < 0 or v0 >= len(types) or v1 >= len(types):
            return 1
        if dse_scalar_ty(types[v0]) == 0 or dse_scalar_ty(types[v1]) == 0:
            return 1
        return 0
    if ir_memory_inst_effect(ins, len(m.funcs)) != 0:
        return 1
    return 0


def dse_exact_overwrite(ssa: MemorySSA, access_at: list[list[int]],
                        b: int, pos: int, slot: int) -> int:
    if b < 0 or b >= len(access_at):
        return 0
    row: list[int] = access_at[b]
    if pos < 0 or pos >= len(row):
        return 0
    ai: int = row[pos]
    if ai < 0 or ai >= len(ssa.accesses):
        return 0
    ins: IRInst = ssa.accesses[ai].inst
    if ins.op != "store.slot" or ins.rw_slot >= 0 or ins.guarded_index != 0:
        return 0
    if ssa.scalar_local_slot_store(ai) != slot:
        return 0
    return 1


def dse_scan_block(m: IRModule, f: IRFunc, ssa: MemorySSA,
                   access_at: list[list[int]], b: int, start: int,
                   slot: int, types: list[str], self_single: list[int]) -> int:
    # 1 = exact same-slot overwrite, 0 = barrier/exit without overwrite,
    # 2 = reach a jump/branch and continue at successors.
    if b < 0 or b >= len(f.blocks):
        return 0
    insts: list[IRInst] = f.blocks[b].insts
    j: int = start
    while j < len(insts):
        ins: IRInst = insts[j]
        if dse_exact_overwrite(ssa, access_at, b, j, slot) == 1:
            if self_single[b] == 1:
                return 0
            return 1
        if dse_barrier(m, ins, types) == 1:
            return 0
        if ins.op == "jump" or ins.op == "branch":
            return 2
        if ir_op_in(IR_TERMINATORS, ins.op) == 1:
            return 0
        j += 1
    return 0


def dse_all_successors_must(succ: list[list[int]], b: int,
                            must: list[int]) -> int:
    if b < 0 or b >= len(succ):
        return 0
    row: list[int] = succ[b]
    if len(row) == 0:
        return 0
    k: int = 0
    while k < len(row):
        s: int = row[k]
        if s < 0 or s >= len(must) or must[s] == 0:
            return 0
        k += 1
    return 1


def dse_must_entry(m: IRModule, f: IRFunc, ssa: MemorySSA,
                   access_at: list[list[int]], succ: list[list[int]],
                   pred: list[list[int]], slot: int,
                   types: list[str], self_single: list[int]) -> list[int]:
    nb: int = len(f.blocks)
    kind: list[int] = ir_zero_list(nb)
    b: int = 0
    while b < nb:
        kind[b] = dse_scan_block(m, f, ssa, access_at, b, 0, slot, types, self_single)
        b += 1
    must: list[int] = ir_zero_list(nb)
    remaining: list[int] = ir_zero_list(nb)
    queue: list[int] = []
    b = 0
    while b < nb:
        if kind[b] == 1:
            must[b] = 1
            queue.append(b)
        elif kind[b] == 2:
            count: int = 0
            srow: list[int] = succ[b]
            k: int = 0
            while k < len(srow):
                s: int = srow[k]
                if s >= 0 and s < nb:
                    count += 1
                k += 1
            remaining[b] = count
        b += 1
    head: int = 0
    while head < len(queue):
        v: int = queue[head]
        head += 1
        prow: list[int] = pred[v]
        k = 0
        while k < len(prow):
            p: int = prow[k]
            if p >= 0 and p < nb and kind[p] == 2 and must[p] == 0:
                remaining[p] -= 1
                if remaining[p] == 0:
                    must[p] = 1
                    queue.append(p)
            k += 1
    return must


def dse_function_with_effects(m: IRModule, fi: int,
                              manager: AnalysisManager,
                              effects: list[IRCallEffects]) -> list[int]:
    f: IRFunc = m.funcs[fi]
    if m.observable_frames != 0 or dse_bailout(f) == 1:
        return [0, 0]
    ssa: MemorySSA = ir_memory_ssa_with_effects(m, fi, effects)
    own: IROwnership = manager.ownership(m, fi)
    types: list[str] = own.types
    cfg: tuple[list[list[int]], list[list[int]], list[int]] = ir_normal_cfg(f, [])
    succ: list[list[int]] = cfg[0]
    pred: list[list[int]] = cfg[1]
    self_single: list[int] = ir_zero_list(len(f.blocks))
    b = 0
    while b < len(f.blocks):
        srow: list[int] = succ[b]
        self_edge: int = 0
        k: int = 0
        while k < len(srow):
            if srow[k] == b:
                self_edge = 1
            k += 1
        if self_edge == 1:
            count: int = 0
            insts: list[IRInst] = f.blocks[b].insts
            j: int = 0
            while j < len(insts):
                if insts[j].op == "store.slot":
                    count += 1
                j += 1
            if count == 1:
                self_single[b] = 1
        b += 1
    access_at: list[list[int]] = []
    b = 0
    while b < len(f.blocks):
        access_at.append(ir_minus_list(len(f.blocks[b].insts)))
        b += 1
    ai: int = 0
    while ai < len(ssa.accesses):
        acc: MemoryAccess = ssa.accesses[ai]
        if acc.block >= 0 and acc.block < len(access_at):
            if acc.position >= 0 and acc.position < len(access_at[acc.block]):
                access_at[acc.block][acc.position] = ai
        ai += 1
    slot_cands: list[list[int]] = []
    si: int = 0
    while si < len(f.slot_tys):
        slot_cands.append([])
        si += 1
    used_slots: list[int] = []
    ai = 0
    while ai < len(ssa.accesses):
        acc = ssa.accesses[ai]
        slot: int = -1
        if acc.inst.op == "store.slot" and acc.inst.guarded_index == 0:
            slot = ssa.scalar_local_slot_store(ai)
        if slot >= 0 and slot < len(slot_cands):
            if len(slot_cands[slot]) == 0:
                used_slots.append(slot)
            slot_cands[slot].append(ai)
        ai += 1
    dead: list[list[int]] = []
    b = 0
    while b < len(f.blocks):
        dead.append(ir_zero_list(len(f.blocks[b].insts)))
        b += 1
    si = 0
    while si < len(used_slots):
        slot: int = used_slots[si]
        must: list[int] = dse_must_entry(m, f, ssa, access_at, succ, pred,
                                        slot, types, self_single)
        group: list[int] = slot_cands[slot]
        k = 0
        while k < len(group):
            ai = group[k]
            acc = ssa.accesses[ai]
            scan: int = dse_scan_block(m, f, ssa, access_at, acc.block,
                                       acc.position + 1, slot, types, self_single)
            is_dead: int = 0
            if scan == 1:
                is_dead = 1
            elif scan == 2:
                if dse_all_successors_must(succ, acc.block, must) == 1:
                    is_dead = 1
            if is_dead == 1 and acc.block >= 0 and acc.block < len(dead):
                if acc.position >= 0 and acc.position < len(dead[acc.block]):
                    dead[acc.block][acc.position] = 1
            k += 1
        si += 1
    deleted: int = 0
    b = 0
    while b < len(f.blocks):
        insts = f.blocks[b].insts
        bits: list[int] = dead[b]
        kept: list[IRInst] = []
        j: int = 0
        while j < len(insts):
            if j < len(bits) and bits[j] == 1 and insts[j].op == "store.slot":
                deleted += 1
            else:
                kept.append(insts[j])
            j += 1
        f.blocks[b].insts = kept
        b += 1
    changed: int = 0
    if deleted > 0:
        changed = 1
    return [deleted, changed]


def dse_function(m: IRModule, fi: int) -> list[int]:
    if m.observable_frames != 0 or dse_bailout(m.funcs[fi]) == 1:
        return [0, 0]
    manager: AnalysisManager = ir_analysis_manager(m)
    effects: list[IRCallEffects] = manager.call_effects(m)
    return dse_function_with_effects(m, fi, manager, effects)


def opt_pass_dse(m: IRModule) -> list[int]:
    """Delete dead slot stores whose values cannot be observed before overwrite.

    No-op when ``m.observable_frames != 0``; otherwise mutates ``m`` in place
    using call-effect summaries. Returns ``[deleted, changed_funcs]``.
    """
    if m.observable_frames != 0:
        return [0, 0]
    manager: AnalysisManager = ir_analysis_manager(m)
    effects: list[IRCallEffects] = []
    have_effects: int = 0
    deleted: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = [0, 0]
        if dse_bailout(m.funcs[fi]) == 0:
            if have_effects == 0:
                effects = manager.call_effects(m)
                have_effects = 1
            r = dse_function_with_effects(m, fi, manager, effects)
        deleted += r[0]
        if r[1] == 1:
            changed_funcs += 1
        fi += 1
    m.stats.dse[0] += deleted
    m.stats.dse[1] += changed_funcs
    if deleted > 0:
        ai: int = 0
        while ai < len(m.active_analyses):
            active: AnalysisManager = m.active_analyses[ai]
            active.invalidate(True)
            ai += 1
    return [deleted, changed_funcs]


def opt_dse_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_dse(m)
    return ir_emit_text(m)


def opt_dse_report(total: list[int]) -> str:
    return ("opt=dse deleted_stores=" + str(total[0]) +
            " changed_funcs=" + str(total[1]))
