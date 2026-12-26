# Conservative temporary fixed-container elimination for optional IR passes.
# Removes only fresh scalar list/tuple literals whose every observer is a
# constant in-range index or len, plus the matching pa_rc_temp push. Element
# evaluations, side effects and all other RC bookkeeping remain in place.
# Escape, identity, mutation, unknown calls, slot/alias uses, RC take/inc/dec,
# negative or dynamic indices, EH/generator control flow and non-unique
# definitions all reject the candidate.

ESCAPE_SCALAR_TYPES: list[str] = ["int", "bool", "float"]
ESCAPE_EH_OPS: list[str] = ["eh.begin", "eh.end", "eh.landing.pad", "setjmp"]
ESCAPE_EH_RT_PREFIX: list[str] = ["pa_eh_", "pa_handler_", "pa_exc_", "pa_raise", "pa_reraise"]
ESCAPE_OBJECT_LIMIT: int = 128


def escape_scalar_ty(t: str) -> bool:
    return ir_op_in(ESCAPE_SCALAR_TYPES, t) == 1


def escape_eh_symbol(name: str) -> int:
    i: int = 0
    while i < len(ESCAPE_EH_RT_PREFIX):
        if name.startswith(ESCAPE_EH_RT_PREFIX[i]):
            return 1
        i += 1
    return 0


def escape_bailout(f: IRFunc, facts: IROwnership) -> int:
    if f.closure_flag > 0 or f.handler_flag == 1:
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
            if ir_op_in(ESCAPE_EH_OPS, op) == 1:
                return 1
            if op.startswith("gen."):
                return 1
            if op == "call.rt" and escape_eh_symbol(ins.operands.symbol) == 1:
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
    i: int = 0
    while i < len(facts.defs):
        if facts.defs[i] > 1:
            return 1
        i += 1
    return 0


def escape_candidate(ins: IRInst, facts: IROwnership) -> int:
    if ins.op != "list.new" and ins.op != "tuple.new":
        return 0
    v: int = ins.dst
    if v < 0 or v >= len(facts.kind):
        return 0
    if facts.defs[v] != 1 or facts.kind[v] != REF_OWNED or facts.root[v] != v:
        return 0
    if facts.local_read_only(v) == False:
        return 0
    if ins.rw_slot >= 0 or ins.guarded_index != 0 or len(ins.uses) == 0:
        return 0
    et0: str = ""
    spelling: str = "tuple["
    i: int = 0
    while i < len(ins.uses):
        part: int = ins.uses[i]
        if part < 0 or part >= len(facts.types) or facts.defs[part] != 1:
            return 0
        t: str = facts.types[part]
        if not escape_scalar_ty(t):
            return 0
        if ins.op == "list.new":
            if i == 0:
                et0 = t
            elif t != et0:
                return 0
        else:
            if i > 0:
                spelling += ", "
            spelling += t
        i += 1
    if ins.op == "list.new":
        if ins.typ != "list[" + et0 + "]":
            return 0
    else:
        spelling += "]"
        if ins.typ != spelling:
            return 0
    return 1


def escape_consts(f: IRFunc, facts: IROwnership) -> dict[int, int]:
    consts: dict[int, int] = {}
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "const.int" and ins.dst >= 0 and facts.defs[ins.dst] == 1:
                consts[ins.dst] = ir_parse_int_text(ins.operands.immediate, "escape const.int")
            ii += 1
        bi += 1
    return consts


def escape_object_candidate(m: IRModule, ins: IRInst, facts: IROwnership) -> int:
    if ins.op != "obj.new":
        return 0
    v: int = ins.dst
    if v < 0 or v >= len(facts.kind):
        return 0
    if facts.defs[v] != 1 or facts.kind[v] != REF_OWNED or facts.root[v] != v:
        return 0
    if ins.rw_slot >= 0 or ins.guarded_index != 0:
        return 0
    cid: int = ins.operands.class_id
    if cid < 0 or cid >= len(m.classes):
        return 0
    if ins.typ != m.classes[cid].name:
        return 0
    if cid >= len(m.class_field_tys):
        return 0
    if len(m.class_field_tys[cid]) == 0:
        return 0
    if len(m.class_field_tys[cid]) != m.classes[cid].nfields:
        return 0
    return 1


def escape_object_class_ok(m: IRModule, cid: int, manager: AnalysisManager) -> int:
    if cid < 0 or cid >= len(m.classes):
        return 0
    if cid >= len(m.class_field_tys):
        return 0
    fields: list[str] = m.class_field_tys[cid]
    if len(fields) == 0 or len(fields) != m.classes[cid].nfields:
        return 0
    fi: int = 0
    while fi < len(fields):
        if not escape_scalar_ty(fields[fi]):
            return 0
        fi += 1
    if len(m.classes[cid].vtable) != 1:
        return 0
    ctor_idx: int = m.classes[cid].vtable[0]
    if ctor_idx < 0 or ctor_idx >= len(m.funcs):
        return 0
    ctor: IRFunc = m.funcs[ctor_idx]
    name: str = m.classes[cid].name
    if not ctor.label.startswith(name + "___init___"):
        return 0
    if ctor.ret != "None" or len(ctor.params) < 1:
        return 0
    if ctor.params[0].ty != name or ctor.params[0].slot != 0:
        return 0
    if len(ctor.blocks) != 1:
        return 0
    ctor_facts: IROwnership = manager.ownership(m, ctor_idx)
    if escape_bailout(ctor, ctor_facts) == 1:
        return 0
    param_slots: list[int] = []
    pi: int = 0
    while pi < len(ctor.params):
        param_slots.append(ctor.params[pi].slot)
        pi += 1
    insts: list[IRInst] = ctor.blocks[0].insts
    self_vregs: list[int] = []
    seen: list[int] = ir_zero_list(len(fields))
    ii: int = 0
    while ii < len(insts):
        ins: IRInst = insts[ii]
        op: str = ins.op
        if op == "return":
            if ii + 1 != len(insts) or len(ins.uses) != 0 or ins.dst >= 0:
                return 0
        elif op == "load.slot":
            if ins.dst < 0 or ins.dst >= len(ctor_facts.defs) or ctor_facts.defs[ins.dst] != 1:
                return 0
            s: int = ins.operands.slot
            if s not in param_slots:
                return 0
            if s == 0:
                if ctor_facts.types[ins.dst] != name:
                    return 0
                self_vregs.append(ins.dst)
            elif not escape_scalar_ty(ctor_facts.types[ins.dst]):
                return 0
        elif op == "field.set":
            if len(ins.uses) != 2:
                return 0
            off: int = ins.operands.offset
            if off < 8 or off % 8 != 0:
                return 0
            idx: int = (off - 8) // 8
            if idx < 0 or idx >= len(fields) or seen[idx] != 0:
                return 0
            val: int = ins.uses[1]
            if val < 0 or val >= len(ctor_facts.defs) or ctor_facts.defs[val] != 1:
                return 0
            if ctor_facts.types[val] != fields[idx]:
                return 0
            seen[idx] = 1
        elif (op == "const.int" or op == "const.float" or op == "mov" or op == "convert" or
              op.startswith("bin.") or op.startswith("cmp.") or op.startswith("un.")):
            if ins.dst < 0 or ins.dst >= len(ctor_facts.defs) or ctor_facts.defs[ins.dst] != 1:
                return 0
            if not escape_scalar_ty(ctor_facts.types[ins.dst]):
                return 0
        else:
            return 0
        ii += 1
    if len(insts) == 0 or insts[len(insts) - 1].op != "return":
        return 0
    si: int = 0
    while si < len(seen):
        if seen[si] != 1:
            return 0
        si += 1
    ii = 0
    while ii < len(insts):
        ins = insts[ii]
        if ins.op == "field.set":
            if ins.uses[0] not in self_vregs:
                return 0
        u_i: int = 0
        while u_i < len(ins.uses):
            u: int = ins.uses[u_i]
            if u in self_vregs:
                if not (ins.op == "field.set" and u_i == 0):
                    return 0
            u_i += 1
        ii += 1
    return 1
def escape_object_scan(m: IRModule, f: IRFunc, facts: IROwnership, v: int, cid: int, blk_idx: int) -> list[int]:
    fields: list[str] = m.class_field_tys[cid]
    nfields: int = len(fields)
    insts: list[IRInst] = f.blocks[blk_idx].insts
    pos: int = -1
    ii: int = 0
    while ii < len(insts):
        ins = insts[ii]
        if ins.op == "obj.new" and ins.dst == v:
            pos = ii
        ii += 1
    if pos < 0:
        return [0]
    ii = 0
    while ii < pos:
        ins = insts[ii]
        u_i = 0
        while u_i < len(ins.uses):
            if ins.uses[u_i] == v:
                return [0]
            u_i += 1
        ii += 1
    phase: int = 0
    temp_seen: int = 0
    take_seen: int = 0
    dec_seen: int = 0
    read_seen: int = 0
    seen: list[int] = ir_zero_list(nfields)
    set_vals: list[int] = []
    get_pairs: list[int] = []
    ii = pos + 1
    while ii < len(insts):
        ins = insts[ii]
        has_v: int = 0
        u_i = 0
        while u_i < len(ins.uses):
            if ins.uses[u_i] == v:
                has_v = 1
            u_i += 1
        if has_v == 1:
            if ins.rw_slot >= 0 or ins.guarded_index != 0:
                return [0]
            if ins.op == "call.rt" and ins.operands.symbol == "pa_rc_temp":
                if (phase != 0 or temp_seen != 0 or len(ins.uses) != 1 or
                        ins.uses[0] != v or ins.dst >= 0):
                    return [0]
                temp_seen = 1
                phase = 1
            elif ins.op == "field.set":
                if phase != 1 or len(ins.uses) != 2 or ins.uses[0] != v:
                    return [0]
                off: int = ins.operands.offset
                if off < 8 or off % 8 != 0:
                    return [0]
                idx: int = (off - 8) // 8
                if idx < 0 or idx >= nfields or seen[idx] != 0:
                    return [0]
                val: int = ins.uses[1]
                if val == v or val < 0 or val >= len(facts.types) or facts.defs[val] != 1:
                    return [0]
                if not escape_scalar_ty(facts.types[val]) or facts.types[val] != fields[idx]:
                    return [0]
                seen[idx] = 1
                set_vals.append(off)
                set_vals.append(val)
            elif ins.op == "field.get":
                if phase != 1 and phase != 2:
                    return [0]
                if len(ins.uses) != 1 or ins.uses[0] != v or ins.dst < 0:
                    return [0]
                if facts.defs[ins.dst] != 1 or not escape_scalar_ty(ins.typ):
                    return [0]
                off = ins.operands.offset
                if off < 8 or off % 8 != 0:
                    return [0]
                idx = (off - 8) // 8
                if idx < 0 or idx >= nfields or seen[idx] != 1:
                    return [0]
                val = -1
                k: int = 0
                while k < len(set_vals):
                    if set_vals[k] == off:
                        val = set_vals[k + 1]
                    k += 2
                if val < 0 or facts.types[val] != ins.typ or fields[idx] != ins.typ:
                    return [0]
                get_pairs.append(ins.dst)
                get_pairs.append(val)
                read_seen += 1
                phase = 2
            elif ins.op == "call.rt" and ins.operands.symbol == "pa_rc_temp_take":
                if (phase != 2 or take_seen != 0 or len(ins.uses) != 1 or
                        ins.uses[0] != v or ins.dst >= 0):
                    return [0]
                take_seen = 1
                phase = 3
            elif ins.op == "call.rt" and ins.operands.symbol == "pa_rc_dec":
                if (phase != 3 or dec_seen != 0 or len(ins.uses) != 1 or
                        ins.uses[0] != v or ins.dst >= 0):
                    return [0]
                dec_seen = 1
                phase = 4
            else:
                return [0]
        else:
            if (ins.op == "call.rt" and ins.operands.symbol == "pa_rc_cleanup" and
                    phase >= 1 and phase <= 3):
                return [0]
        ii += 1
    if temp_seen != 1 or take_seen != 1 or dec_seen != 1 or read_seen < 1 or phase != 4:
        return [0]
    fi: int = 0
    while fi < nfields:
        if seen[fi] != 1:
            return [0]
        fi += 1
    res: list[int] = [1]
    pi = 0
    while pi < len(get_pairs):
        res.append(get_pairs[pi])
        res.append(get_pairs[pi + 1])
        pi += 2
    return res
def escape_function(m: IRModule, fi: int, manager: AnalysisManager) -> list[int]:
    f: IRFunc = m.funcs[fi]
    facts: IROwnership = manager.ownership(m, fi)
    if escape_bailout(f, facts) == 1:
        return [0, 0, 0, 0]
    cand: dict[int, IRInst] = {}
    ocand: dict[int, IRInst] = {}
    ocls: dict[int, int] = {}
    oblk: dict[int, int] = {}
    oclass_ok: dict[int, int] = {}
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if escape_candidate(ins, facts) == 1:
                cand[ins.dst] = ins
            elif ins.op == "obj.new" and escape_object_candidate(m, ins, facts) == 1:
                cid0: int = ins.operands.class_id
                if cid0 not in oclass_ok:
                    oclass_ok[cid0] = escape_object_class_ok(m, cid0, manager)
                if oclass_ok[cid0] == 1 and len(ocand) < ESCAPE_OBJECT_LIMIT:
                    ocand[ins.dst] = ins
                    ocls[ins.dst] = cid0
                    oblk[ins.dst] = bi
            ii += 1
        bi += 1
    obj_bad: dict[int, int] = {}
    if len(ocand) > 0:
        bi = 0
        while bi < len(f.blocks):
            insts = f.blocks[bi].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                u_i: int = 0
                while u_i < len(ins.uses):
                    u: int = ins.uses[u_i]
                    if u in ocand and bi != oblk[u]:
                        obj_bad[u] = 1
                    u_i += 1
                ii += 1
            bi += 1
    local_slot: dict[int, int] = {}
    local_bad: dict[int, int] = {}
    if len(ocand) > 0:
        bi = 0
        while bi < len(f.blocks):
            insts = f.blocks[bi].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                if ins.op == "store.slot" and len(ins.uses) == 1:
                    u: int = ins.uses[0]
                    if u in ocand:
                        if u in local_slot:
                            local_bad[u] = 1
                        else:
                            local_slot[u] = ins.operands.slot
                ii += 1
            bi += 1
        slot_owner: dict[int, int] = {}
        for v in local_slot:
            if v in local_bad:
                continue
            s: int = local_slot[v]
            if s in slot_owner:
                local_bad[v] = 1
                local_bad[slot_owner[s]] = 1
            else:
                slot_owner[s] = v
    if len(cand) == 0 and len(ocand) == 0:
        return [0, 0, 0, 0]
    consts: dict[int, int] = escape_consts(f, facts)
    ok: dict[int, int] = {}
    temps: dict[int, int] = {}
    observers: dict[int, int] = {}
    for v in cand:
        ok[v] = 1
        temps[v] = 0
        observers[v] = 0
    bi = 0
    while bi < len(f.blocks):
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            u_i: int = 0
            while u_i < len(ins.uses):
                u: int = ins.uses[u_i]
                if u in cand:
                    if ok[u] == 1:
                        if ins.rw_slot >= 0 or ins.guarded_index != 0:
                            ok[u] = 0
                        elif ins.op == "call.rt" and ins.operands.symbol == "pa_rc_temp":
                            if len(ins.uses) != 1 or u_i != 0 or ins.dst >= 0:
                                ok[u] = 0
                            else:
                                temps[u] += 1
                                if temps[u] > 1:
                                    ok[u] = 0
                        elif ins.op == "len":
                            if (len(ins.uses) != 1 or u_i != 0 or ins.dst < 0 or
                                    facts.defs[ins.dst] != 1 or ins.typ != "int"):
                                ok[u] = 0
                            else:
                                observers[u] += 1
                        elif ins.op == "index.get" or ins.op == "index.get.unchecked":
                            if (len(ins.uses) != 2 or u_i != 0 or ins.dst < 0 or
                                    facts.defs[ins.dst] != 1 or not escape_scalar_ty(ins.typ)):
                                ok[u] = 0
                            else:
                                idxv: int = ins.uses[1]
                                if (idxv == u or idxv < 0 or idxv >= len(facts.types) or
                                        facts.defs[idxv] != 1 or facts.types[idxv] != "int" or
                                        idxv not in consts):
                                    ok[u] = 0
                                else:
                                    idx: int = consts[idxv]
                                    if idx < 0 or idx >= len(cand[u].uses):
                                        ok[u] = 0
                                    elif facts.types[cand[u].uses[idx]] != ins.typ:
                                        ok[u] = 0
                                    else:
                                        observers[u] += 1
                        else:
                            ok[u] = 0
                u_i += 1
            ii += 1
        bi += 1
    for v in cand:
        if ok[v] == 1 and (observers[v] == 0 or temps[v] != 1):
            ok[v] = 0
    lists: int = 0
    tuples: int = 0
    changed: int = 0
    objects: int = 0
    bi = 0
    while bi < len(f.blocks):
        insts = f.blocks[bi].insts
        keep: list[IRInst] = []
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            remove: int = 0
            if (ins.op == "list.new" or ins.op == "tuple.new") and ins.dst in cand and ok[ins.dst] == 1:
                if ins.op == "list.new":
                    lists += 1
                else:
                    tuples += 1
                remove = 1
                changed = 1
            elif (ins.op == "call.rt" and ins.operands.symbol == "pa_rc_temp" and
                    len(ins.uses) == 1 and ins.uses[0] in cand and ok[ins.uses[0]] == 1):
                remove = 1
                changed = 1
            elif ins.op == "len" and len(ins.uses) == 1 and ins.uses[0] in cand and ok[ins.uses[0]] == 1:
                v: int = ins.uses[0]
                ir_set_number(ins, ins.dst, "const.int", str(len(cand[v].uses)))
                changed = 1
            elif ((ins.op == "index.get" or ins.op == "index.get.unchecked") and
                    len(ins.uses) == 2 and ins.uses[0] in cand and ok[ins.uses[0]] == 1):
                v = ins.uses[0]
                idxv2: int = ins.uses[1]
                idx2: int = consts[idxv2]
                elem: int = cand[v].uses[idx2]
                ir_inst_set(ins, ins.dst, 0, "mov", "%" + str(elem))
                changed = 1
            if remove == 0:
                keep.append(ins)
            ii += 1
        f.blocks[bi].insts = keep
        bi += 1
    obj_ok: dict[int, int] = {}
    obj_get: dict[int, int] = {}
    if len(ocand) > 0:
        for v in ocand:
            if v in obj_bad:
                continue
            r2: list[int] = escape_object_scan(m, f, facts, v, ocls[v], oblk[v])
            if r2[0] == 1:
                obj_ok[v] = 1
                pi2: int = 1
                while pi2 < len(r2):
                    obj_get[r2[pi2]] = r2[pi2 + 1]
                    pi2 += 2
        if len(obj_ok) > 0:
            bi = 0
            while bi < len(f.blocks):
                insts = f.blocks[bi].insts
                keep2: list[IRInst] = []
                ii = 0
                while ii < len(insts):
                    ins = insts[ii]
                    remove = 0
                    if ins.op == "obj.new" and ins.dst in obj_ok:
                        objects += 1
                        remove = 1
                        changed = 1
                    elif ins.op == "field.set" and len(ins.uses) == 2 and ins.uses[0] in obj_ok:
                        remove = 1
                        changed = 1
                    elif ins.op == "field.get" and len(ins.uses) == 1 and ins.uses[0] in obj_ok:
                        val2: int = obj_get[ins.dst]
                        ir_inst_set(ins, ins.dst, 0, "mov", "%" + str(val2))
                        changed = 1
                    elif (ins.op == "call.rt" and len(ins.uses) == 1 and ins.uses[0] in obj_ok and
                          (ins.operands.symbol == "pa_rc_temp" or
                           ins.operands.symbol == "pa_rc_temp_take" or
                           ins.operands.symbol == "pa_rc_dec")):
                        remove = 1
                        changed = 1
                    if remove == 0:
                        keep2.append(ins)
                    ii += 1
                f.blocks[bi].insts = keep2
                bi += 1
    if len(local_slot) > 0:
        flow: FlowFacts = manager.function(f).normal()
        dom: list[list[int]] = flow.dominators()
        loop_count: int = flow.loops()[1]
        if loop_count == 0:
            for v in local_slot:
                if v in local_bad or v not in ocand:
                    continue
                use_counts: list[int] = escape_use_counts(f)
                defs: list[list[int]] = escape_local_defs(f)
                def_blk: list[int] = defs[0]
                def_pos: list[int] = defs[1]
                r3: list[int] = escape_local_object(
                    m, f, facts, v, ocls[v], oblk[v], local_slot[v], consts,
                    flow, dom, loop_count, def_blk, def_pos, use_counts)
                if r3[0] == 1:
                    objects += 1
                    changed = 1
    return [lists, tuples, changed, objects]
def opt_pass_escape(m: IRModule) -> list[int]:
    """Scalarize non-escaping temporary lists, tuples, and local objects in ``m``.

    No-op when ``m.observable_frames != 0``; otherwise mutates ``m`` in place
    and removes eliminated allocations and matching RC calls. Returns
    ``[lists, tuples, changed_funcs]``.
    """
    if m.observable_frames != 0:
        return [0, 0, 0]
    manager: AnalysisManager = ir_analysis_manager(m)
    lists: int = 0
    tuples: int = 0
    objects: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = escape_function(m, fi, manager)
        lists += r[0]
        tuples += r[1]
        if r[2] == 1:
            changed_funcs += 1
        objects += r[3]
        fi += 1
    m.stats.escape[0] += lists
    m.stats.escape[1] += tuples
    m.stats.escape[2] += changed_funcs
    m.stats.escape_objects += objects
    if lists + tuples + objects > 0:
        manager.invalidate(True)
        ai: int = 0
        while ai < len(m.active_analyses):
            active: AnalysisManager = m.active_analyses[ai]
            active.invalidate(True)
            ai += 1
    return [lists, tuples, changed_funcs]
def opt_escape_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_escape(m)
    return ir_emit_text(m)
def opt_escape_report(total: list[int], objects: int) -> str:
    report: str = ("opt=escape lists=" + str(total[0]) +
                   " tuples=" + str(total[1]) +
                   " changed_funcs=" + str(total[2]))
    if objects > 0:
        report += " objects=" + str(objects)
    return report
