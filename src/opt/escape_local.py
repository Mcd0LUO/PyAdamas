# P27 local unescaped object scalar replacement helpers.
# Loaded immediately after opt_escape.py in the opt group; shares its
# positive class-layout proof and strict single-definition/RC contract.

def escape_use_counts(f: IRFunc) -> list[int]:
    nv: int = ir_func_vreg_count(f)
    counts: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            uses: list[int] = insts[ii].uses
            ui: int = 0
            while ui < len(uses):
                v: int = uses[ui]
                if v >= 0 and v < nv:
                    counts[v] += 1
                ui += 1
            ii += 1
        bi += 1
    return counts
def escape_local_defs(f: IRFunc) -> list[list[int]]:
    nv: int = ir_func_vreg_count(f)
    blk: list[int] = ir_minus_list(nv)
    pos: list[int] = ir_minus_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            d: int = insts[ii].dst
            if d >= 0 and d < nv and blk[d] < 0:
                blk[d] = bi
                pos[d] = ii
            ii += 1
        bi += 1
    return [blk, pos]
def escape_local_acyclic(succ: list[list[int]], nb: int) -> int:
    indeg: list[int] = ir_zero_list(nb)
    bi: int = 0
    while bi < nb:
        srow: list[int] = succ[bi]
        k: int = 0
        while k < len(srow):
            s: int = srow[k]
            if s >= 0 and s < nb:
                indeg[s] += 1
            k += 1
        bi += 1
    queue: list[int] = []
    bi = 0
    while bi < nb:
        if indeg[bi] == 0:
            queue.append(bi)
        bi += 1
    seen: int = 0
    head: int = 0
    while head < len(queue):
        v: int = queue[head]
        head += 1
        seen += 1
        srow = succ[v]
        k = 0
        while k < len(srow):
            s = srow[k]
            if s >= 0 and s < nb:
                indeg[s] -= 1
                if indeg[s] == 0:
                    queue.append(s)
            k += 1
    if seen != nb:
        return 0
    return 1
def escape_local_cleanup_ok(f: IRFunc, obj_blk: int, store_blk: int,
                            temp_pos: int, take_pos: int,
                            dom: list[list[int]]) -> int:
    mark_blk: dict[int, int] = {}
    mark_pos: dict[int, int] = {}
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if (ins.op == "call.rt" and ins.operands.symbol == "pa_rc_mark" and
                    ins.dst >= 0):
                mark_blk[ins.dst] = bi
                mark_pos[ins.dst] = ii
            ii += 1
        bi += 1
    bi = 0
    while bi < len(f.blocks):
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            if (ins.op == "call.rt" and ins.operands.symbol == "pa_rc_cleanup" and
                    len(ins.uses) == 1):
                safe: int = 0
                if bi == obj_blk and ii < temp_pos:
                    safe = 1
                elif ir_dominates(dom, store_blk, bi) == True:
                    if bi != store_blk or ii > take_pos:
                        safe = 1
                if safe == 0:
                    arg: int = ins.uses[0]
                    if arg not in mark_blk:
                        return 0
                    mb: int = mark_blk[arg]
                    mp: int = mark_pos[arg]
                    if ir_dominates(dom, obj_blk, mb) == False:
                        return 0
                    if mb == obj_blk and mp < temp_pos:
                        return 0
                    if ir_dominates(dom, mb, bi) == False:
                        return 0
                    if mb == bi and mp > ii:
                        return 0
            ii += 1
        bi += 1
    return 1
def escape_local_object(m: IRModule, f: IRFunc, facts: IROwnership, v: int,
                        cid: int, obj_blk: int, slot: int,
                        consts: dict[int, int], flow: FlowFacts,
                        dom: list[list[int]], loop_count: int,
                        def_blk: list[int], def_pos: list[int],
                        use_counts: list[int]) -> list[int]:
    chk: list[object] = _escape_local_checks(m, f, facts, v, cid, obj_blk, slot, flow, dom, loop_count, def_blk, def_pos, use_counts)
    if chk[0] == 0:
        return [0]
    fields: list[str] = []
    nfields: int = 0
    store_blk: int = -1
    store_pos: int = -1
    field_vals: list[int] = []
    field_seen: list[int] = []
    nb: int = 0
    fields = chk[1]
    nfields = chk[2]
    store_blk = chk[3]
    store_pos = chk[4]
    field_vals = chk[5]
    field_seen = chk[6]
    nb = chk[7]
    old_load_pos: int = -1
    old_load_dst: int = -1
    old_dec_pos: int = -1
    insts0: list[IRInst] = f.blocks[store_blk].insts
    if store_pos > 0:
        prev: IRInst = insts0[store_pos - 1]
        if prev.op == "load.slot" and prev.operands.slot == slot:
            if (prev.dst < 0 or prev.dst >= len(use_counts) or
                    use_counts[prev.dst] != 1 or facts.defs[prev.dst] != 1 or
                    prev.typ != f.slot_tys[slot]):
                return [0]
            if store_pos + 1 >= len(insts0):
                return [0]
            nxt: IRInst = insts0[store_pos + 1]
            if (nxt.op != "call.rt" or nxt.operands.symbol != "pa_rc_dec" or
                    len(nxt.uses) != 1 or nxt.uses[0] != prev.dst or nxt.dst >= 0 or
                    nxt.rw_slot >= 0 or nxt.guarded_index != 0):
                return [0]
            old_load_pos = store_pos - 1
            old_load_dst = prev.dst
            old_dec_pos = store_pos + 1
    nv: int = ir_func_vreg_count(f)
    field_for_load: list[int] = ir_minus_list(nv)
    load_kind: list[int] = ir_zero_list(nv)
    use_blk: list[int] = ir_minus_list(nv)
    use_pos: list[int] = ir_minus_list(nv)
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            uses: list[int] = insts[ii].uses
            ui: int = 0
            while ui < len(uses):
                u: int = uses[ui]
                if u >= 0 and u < nv and use_counts[u] == 1:
                    use_blk[u] = bi
                    use_pos[u] = ii
                ui += 1
            ii += 1
        bi += 1
    clear_kind: list[list[int]] = []
    bi = 0
    while bi < nb:
        clear_kind.append(ir_zero_list(len(f.blocks[bi].insts)))
        bi += 1
    clear_info: list[list[int]] = []
    bare_info: list[list[int]] = []
    from_store: list[int] = ir_zero_list(nb)
    work: list[int] = []
    srow: list[int] = flow.succ[store_blk]
    k: int = 0
    while k < len(srow):
        work.append(srow[k])
        k += 1
    while len(work) > 0:
        cur: int = work.pop()
        if cur >= 0 and cur < nb and from_store[cur] == 0:
            from_store[cur] = 1
            srow = flow.succ[cur]
            k = 0
            while k < len(srow):
                work.append(srow[k])
                k += 1
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            if (ins.op == "store.slot" and ins.operands.slot == slot and
                    ins.rw_slot < 0 and ins.guarded_index == 0 and
                    len(ins.uses) == 1 and ins.uses[0] in consts and
                    consts[ins.uses[0]] == 0):
                if flow.reach[bi] == 0:
                    return [0]
                if bi == store_blk:
                    after: int = 0 if ii < store_pos else 1
                elif ir_dominates(dom, store_blk, bi) == True:
                    after = 1
                elif ir_dominates(dom, obj_blk, bi) == True and from_store[bi] == 0:
                    after = 0
                else:
                    return [0]
                j: int = ii
                while (j > 0 and insts[j - 1].op == "const.int" and
                       insts[j - 1].dst >= 0 and insts[j - 1].dst in consts and
                       consts[insts[j - 1].dst] == 0):
                    j -= 1
                paired: int = 0
                dec: IRInst = IRInst()
                ld: IRInst = IRInst()
                if j >= 2:
                    dec = insts[j - 1]
                    ld = insts[j - 2]
                    if (dec.op == "call.rt" and dec.operands.symbol == "pa_rc_dec" and
                            len(dec.uses) == 1 and dec.dst < 0 and dec.rw_slot < 0 and
                            dec.guarded_index == 0 and ld.op == "load.slot" and
                            ld.operands.slot == slot and ld.dst >= 0 and ld.dst < nv and
                            ld.dst != old_load_dst and use_counts[ld.dst] == 1 and
                            facts.defs[ld.dst] == 1 and ld.typ == f.slot_tys[slot] and
                            dec.uses[0] == ld.dst):
                        paired = 1
                if paired == 0:
                    clear_kind[bi][ii] = 2
                    if after == 1:
                        bare_info.append([bi, ii])
                else:
                    if after == 1 and bi == store_blk and j - 2 <= store_pos:
                        return [0]
                    clear_kind[bi][ii] = 2 if after == 0 else -1
                    clear_info.append([bi, ii, ld.dst, after])
            ii += 1
        bi += 1
    if len(clear_info) == 0:
        return [0]
    entry: list[int] = []
    exit: list[int] = []
    bi = 0
    while bi < nb:
        entry.append(1)
        exit.append(1)
        bi += 1
    changed: int = 1
    iterations: int = 0
    while changed == 1:
        iterations += 1
        if iterations > nb + 1:
            return [0]
        changed = 0
        ci: int = 0
        while ci < len(clear_info):
            info: list[int] = clear_info[ci]
            if info[3] == 1:
                clear_kind[info[0]][info[1]] = -1
            ci += 1
        new_entry: list[int] = ir_zero_list(nb)
        bi = 0
        while bi < nb:
            if bi == store_blk:
                new_entry[bi] = 0
            else:
                st: int = 1
                prow: list[int] = flow.pred[bi]
                k: int = 0
                while k < len(prow):
                    p: int = prow[k]
                    if p >= 0 and p < nb and exit[p] == 0:
                        st = 0
                    k += 1
                new_entry[bi] = st
            bi += 1
        new_exit: list[int] = ir_zero_list(nb)
        bi = 0
        while bi < nb:
            start: int = store_pos + 1 if bi == store_blk else 0
            state: int = 0 if bi == store_blk else new_entry[bi]
            insts = f.blocks[bi].insts
            ii = start
            while ii < len(insts):
                if clear_kind[bi][ii] == -1:
                    if state == 0:
                        clear_kind[bi][ii] = 1
                        state = 1
                    else:
                        clear_kind[bi][ii] = 2
                ii += 1
            new_exit[bi] = state
            bi += 1
        same: int = 1
        bi = 0
        while bi < nb:
            if new_entry[bi] != entry[bi] or new_exit[bi] != exit[bi]:
                same = 0
            bi += 1
        if same == 0:
            entry = new_entry
            exit = new_exit
            changed = 1
    ci = 0
    while ci < len(clear_info):
        info = clear_info[ci]
        k = clear_kind[info[0]][info[1]]
        if k == 1:
            load_kind[info[2]] = 1
        elif k == 2:
            load_kind[info[2]] = 2
        else:
            return [0]
        ci += 1
    ci = 0
    while ci < len(bare_info):
        bi0: int = bare_info[ci][0]
        pos0: int = bare_info[ci][1]
        ok: int = 0
        cj: int = 0
        while cj < len(clear_info):
            info: list[int] = clear_info[cj]
            if info[3] == 1 and clear_kind[info[0]][info[1]] in (1, 2):
                if info[0] == bi0 and info[1] < pos0:
                    ok = 1
                elif info[0] != bi0 and ir_dominates(dom, info[0], bi0) == True:
                    ok = 1
            cj += 1
        if ok == 0:
            return [0]
        ci += 1
    has_clear: list[int] = ir_zero_list(nb)
    ci = 0
    while ci < len(clear_info):
        info = clear_info[ci]
        if info[3] == 1:
            has_clear[info[0]] = 1
        ci += 1
    kind: list[int] = ir_zero_list(nb)
    bi = 0
    while bi < nb:
        if has_clear[bi] == 1:
            kind[bi] = 1
        elif len(flow.succ[bi]) == 0:
            kind[bi] = 0
        else:
            kind[bi] = 2
        bi += 1
    must: list[int] = ir_zero_list(nb)
    remaining: list[int] = ir_zero_list(nb)
    queue: list[int] = []
    bi = 0
    while bi < nb:
        if kind[bi] == 1:
            must[bi] = 1
            queue.append(bi)
        elif kind[bi] == 2:
            cnt: int = 0
            srow: list[int] = flow.succ[bi]
            k: int = 0
            while k < len(srow):
                s: int = srow[k]
                if s >= 0 and s < nb:
                    cnt += 1
                k += 1
            remaining[bi] = cnt
        bi += 1
    head: int = 0
    while head < len(queue):
        cur: int = queue[head]
        head += 1
        prow: list[int] = flow.pred[cur]
        k = 0
        while k < len(prow):
            p: int = prow[k]
            if p >= 0 and p < nb and kind[p] == 2 and must[p] == 0:
                remaining[p] -= 1
                if remaining[p] == 0:
                    must[p] = 1
                    queue.append(p)
            k += 1
    if must[store_blk] == 0:
        return [0]
    field_loads: int = 0
    field_blocks: list[int] = ir_zero_list(nb)
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        clear_seen: int = 0
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            if ((ins.op == "load.slot" or ins.op == "store.slot" or
                 ins.op == "slot.addr") and ins.operands.slot == slot):
                if ins.rw_slot >= 0 or ins.guarded_index != 0:
                    return [0]
                if ins.op == "slot.addr":
                    return [0]
                if ins.op == "store.slot":
                    if len(ins.uses) == 1 and ins.uses[0] == v:
                        clear_seen = 0
                    elif (len(ins.uses) == 1 and ins.uses[0] in consts and
                          consts[ins.uses[0]] == 0 and
                          clear_kind[bi][ii] in (1, 2)):
                        clear_seen = 1
                    else:
                        return [0]
                elif ins.op == "load.slot":
                    if ins.typ != f.slot_tys[slot]:
                        return [0]
                    if bi == store_blk and ii == old_load_pos:
                        pass
                    else:
                        dst: int = ins.dst
                        if dst < 0 or dst >= nv or facts.defs[dst] != 1 or use_counts[dst] != 1:
                            return [0]
                        if load_kind[dst] == 1 or load_kind[dst] == 2:
                            pass
                        else:
                            if flow.reach[bi] == 0 or ir_dominates(dom, store_blk, bi) == False:
                                return [0]
                            if bi == store_blk and ii <= store_pos:
                                return [0]
                            if clear_seen == 1:
                                return [0]
                            if use_blk[dst] != bi or use_pos[dst] <= ii:
                                return [0]
                            k: int = ii + 1
                            while k < use_pos[dst]:
                                mid: IRInst = f.blocks[bi].insts[k]
                                if ((mid.op == "store.slot" and mid.operands.slot == slot) or
                                        mid.op.startswith("call")):
                                    return [0]
                                k += 1
                            uins: IRInst = f.blocks[bi].insts[use_pos[dst]]
                            if (uins.op != "field.get" or len(uins.uses) != 1 or
                                    uins.uses[0] != dst or uins.dst < 0 or
                                    uins.dst >= len(facts.defs) or facts.defs[uins.dst] != 1 or
                                    uins.rw_slot >= 0 or uins.guarded_index != 0):
                                return [0]
                            off2: int = uins.operands.offset
                            if off2 < 8 or off2 % 8 != 0:
                                return [0]
                            idx2: int = (off2 - 8) // 8
                            if (idx2 < 0 or idx2 >= nfields or field_seen[idx2] != 1 or
                                    uins.typ != fields[idx2] or
                                    escape_scalar_ty(uins.typ) == False):
                                return [0]
                            field_for_load[dst] = idx2
                            field_loads += 1
                            field_blocks[bi] = 1
            ii += 1
        bi += 1
    if field_loads == 0:
        return [0]
    ci = 0
    while ci < len(clear_info):
        info = clear_info[ci]
        if info[3] == 1:
            seen: list[int] = ir_zero_list(nb)
            work: list[int] = []
            srow = flow.succ[info[0]]
            k = 0
            while k < len(srow):
                work.append(srow[k])
                k += 1
            while len(work) > 0:
                cur = work.pop()
                if cur < 0 or cur >= nb or seen[cur] == 1:
                    continue
                seen[cur] = 1
                if field_blocks[cur] == 1:
                    return [0]
                srow = flow.succ[cur]
                k = 0
                while k < len(srow):
                    work.append(srow[k])
                    k += 1
        ci += 1
    # Apply only after every proof above has completed.
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        keep: list[IRInst] = []
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            remove: int = 0
            if ins.op == "obj.new" and ins.dst == v:
                remove = 1
            elif (ins.op == "call.rt" and len(ins.uses) == 1 and ins.uses[0] == v and
                  (ins.operands.symbol == "pa_rc_temp" or
                   ins.operands.symbol == "pa_rc_temp_take")):
                remove = 1
            elif ins.op == "field.set" and len(ins.uses) == 2 and ins.uses[0] == v:
                remove = 1
            elif (ins.op == "store.slot" and ins.operands.slot == slot and
                  len(ins.uses) == 1 and ins.uses[0] == v):
                remove = 1
            elif (ins.op == "load.slot" and ins.operands.slot == slot and
                  ins.dst >= 0 and (field_for_load[ins.dst] >= 0 or load_kind[ins.dst] == 1)):
                remove = 1
            elif (ins.op == "field.get" and len(ins.uses) == 1 and
                  ins.uses[0] >= 0 and ins.uses[0] < len(field_for_load) and
                  field_for_load[ins.uses[0]] >= 0):
                idx3: int = field_for_load[ins.uses[0]]
                ir_inst_set(ins, ins.dst, 0, "mov", "%" + str(field_vals[idx3]))
            elif (ins.op == "call.rt" and ins.operands.symbol == "pa_rc_dec" and
                  len(ins.uses) == 1 and ins.uses[0] >= 0 and
                  ins.uses[0] < len(load_kind) and load_kind[ins.uses[0]] == 1):
                remove = 1
            if remove == 0:
                keep.append(ins)
            ii += 1
        f.blocks[bi].insts = keep
        bi += 1
    return [1]
def _escape_local_checks(m: IRModule, f: IRFunc, facts: IROwnership, v: int,
                        cid: int, obj_blk: int, slot: int, flow: FlowFacts,
                        dom: list[list[int]], loop_count: int,
                        def_blk: list[int], def_pos: list[int],
                        use_counts: list[int]) -> list[object]:
    """Validate whether local object ``v`` can be scalar-replaced within ``f``.

    Requires acyclic control flow and a non-loop concrete class slot. Returns
    ``[1, ...]`` with replacement metadata when eligible, or ``[0]`` otherwise;
    does not mutate IR or RC.
    """
    if loop_count != 0:
        return [0]
    if slot < 0 or slot >= len(f.slot_tys):
        return [0]
    if f.slot_tys[slot] != m.classes[cid].name:
        return [0]
    pi: int = 0
    while pi < len(f.params):
        if f.params[pi].slot == slot:
            return [0]
        pi += 1
    nb: int = len(f.blocks)
    if obj_blk < 0 or obj_blk >= nb or flow.reach[obj_blk] == 0:
        return [0]
    if escape_local_acyclic(flow.succ, nb) == 0:
        return [0]
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            if insts[ii].rw_slot == slot:
                return [0]
            ii += 1
        bi += 1
    fields: list[str] = m.class_field_tys[cid]
    nfields: int = len(fields)
    if nfields == 0:
        return [0]
    obj_pos: int = -1
    obj_count: int = 0
    bi = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "obj.new" and ins.dst == v:
                obj_count += 1
                if bi == obj_blk:
                    obj_pos = ii
            ii += 1
        bi += 1
    if obj_count != 1 or obj_pos < 0:
        return [0]
    store_blk: int = -1
    store_pos: int = -1
    store_count: int = 0
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            if (ins.op == "store.slot" and ins.operands.slot == slot and
                    len(ins.uses) == 1 and ins.uses[0] == v):
                store_count += 1
                store_blk = bi
                store_pos = ii
            ii += 1
        bi += 1
    if store_count != 1 or store_blk < 0 or store_pos < 0:
        return [0]
    if flow.reach[store_blk] == 0 or ir_dominates(dom, obj_blk, store_blk) == False:
        return [0]
    temp_pos: int = -1
    temp_count: int = 0
    take_pos: int = -1
    take_count: int = 0
    field_vals: list[int] = ir_minus_list(nfields)
    field_pos: list[int] = ir_minus_list(nfields)
    field_seen: list[int] = ir_zero_list(nfields)
    field_count: int = 0
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            vcount: int = 0
            uses: list[int] = ins.uses
            ui: int = 0
            while ui < len(uses):
                if uses[ui] == v:
                    vcount += 1
                ui += 1
            if vcount > 0:
                if vcount != 1 or ins.rw_slot >= 0 or ins.guarded_index != 0:
                    return [0]
                if (ins.op == "call.rt" and ins.operands.symbol == "pa_rc_temp" and
                        bi == obj_blk and len(uses) == 1 and ins.dst < 0):
                    temp_count += 1
                    temp_pos = ii
                elif (ins.op == "field.set" and bi == store_blk and
                      len(uses) == 2 and uses[0] == v):
                    off: int = ins.operands.offset
                    if off < 8 or off % 8 != 0:
                        return [0]
                    idx: int = (off - 8) // 8
                    if idx < 0 or idx >= nfields or field_seen[idx] != 0:
                        return [0]
                    val: int = uses[1]
                    if (val == v or val < 0 or val >= len(facts.types) or
                            facts.defs[val] != 1 or facts.types[val] != fields[idx] or
                            escape_scalar_ty(facts.types[val]) == False):
                        return [0]
                    db: int = def_blk[val]
                    dp: int = def_pos[val]
                    if db < 0 or ir_dominates(dom, db, store_blk) == False:
                        return [0]
                    if db == store_blk and dp >= ii:
                        return [0]
                    field_seen[idx] = 1
                    field_vals[idx] = val
                    field_pos[idx] = ii
                    field_count += 1
                elif (ins.op == "call.rt" and ins.operands.symbol == "pa_rc_temp_take" and
                      bi == store_blk and len(uses) == 1 and ins.dst < 0):
                    take_count += 1
                    take_pos = ii
                elif (ins.op == "store.slot" and ins.operands.slot == slot and
                      bi == store_blk and len(uses) == 1 and ins.uses[0] == v):
                    pass
                else:
                    return [0]
            ii += 1
        bi += 1
    if temp_count != 1 or take_count != 1 or field_count != nfields:
        return [0]
    if temp_pos <= obj_pos:
        return [0]
    if obj_blk == store_blk:
        if take_pos <= temp_pos or store_pos <= take_pos:
            return [0]
        fi: int = 0
        while fi < nfields:
            if field_pos[fi] <= temp_pos or field_pos[fi] >= take_pos:
                return [0]
            fi += 1
    else:
        if take_pos >= store_pos:
            return [0]
        fi = 0
        while fi < nfields:
            if field_pos[fi] >= take_pos:
                return [0]
            fi += 1
    if escape_local_cleanup_ok(f, obj_blk, store_blk, temp_pos, take_pos, dom) == 0:
        return [0]
    return [1, fields, nfields, store_blk, store_pos, field_vals, field_seen, nb]
