# Lower emits reference transfers. These passes only remove transfers with a
# local interval proof or a must-immortal value at the exact program point.

# Runtime reference operations.
RC_RT_TEMP: str = "pa_rc_temp"
RC_RT_TEMP_UNKNOWN: str = "pa_rc_temp_unknown"
RC_RT_TEMP_TAKE: str = "pa_rc_temp_take"
RC_RT_MARK: str = "pa_rc_mark"
RC_RT_CLEANUP: str = "pa_rc_cleanup"
RC_RT_DEC: str = "pa_rc_dec"
RC_RT_DEC_UNKNOWN: str = "pa_rc_dec_unknown"

RC_ANY_RT: list[str] = [
    "pa_rc_inc", "pa_rc_dec", "pa_rc_inc_unknown", "pa_rc_dec_unknown",
    "pa_rc_temp", "pa_rc_temp_unknown", "pa_rc_temp_take",
]

# Pure memory writes that neither allocate nor decrement references.
RC_SAFE_WRITE_OPS: list[str] = [
    "store.slot", "store.global", "store.extern", "field.set", "ptr.store",
    "ptr.store1", "ptr.store2", "ptr.store4", "ptr.store4f",
    "index.set.unchecked",
]

RC_PURE_OPS: list[str] = [
    "const.int", "const.float", "const.str", "const.none", "const.big",
    "func.addr", "func.code", "mov", "load.slot", "load.global",
    "load.extern", "un.neg", "un.pos", "un.bitnot", "un.not",
    "cmp.eq", "cmp.ne", "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge",
    "len", "index.get.unchecked", "field.get", "ptr.load", "ptr.load4f",
]
RC_SAFE_INT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                               "bin.or", "bin.xor"]
RC_SAFE_FLOAT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul"]
RC_BIN_OPS: list[str] = [
    "bin.add", "bin.sub", "bin.mul", "bin.div", "bin.floordiv", "bin.mod",
    "bin.pow", "bin.and", "bin.or", "bin.xor", "bin.shl", "bin.shr",
]

# Conservative non-heap allowlist; other types are treated as heap.
RC_NONHEAP_TYS: list[str] = [
    "unknown", "None", "bool", "int", "i8", "i16", "i32", "u8", "u16",
    "u32", "u64", "float", "dylib", "Template",
]
RC_FIXED_INTS: list[str] = ["i8", "i16", "i32", "u8", "u16", "u32", "u64"]


def rc_rt_name(ins: IRInst) -> str:
    return bce_rt_name(ins)


def rc_invalidate_write(ins: IRInst, cur: list[int]) -> None:
    # Writeback calls may store a borrowed value into a slot; invalidate it.
    if ins.rw_slot >= 0 and ins.rw_slot < len(cur):
        cur[ins.rw_slot] = 0
    elif runtime_entry(rc_rt_name(ins)).protocol == "writeback":
        # Without a slot operand from deserialized text, clear all slots conservatively.
        s: int = 0
        while s < len(cur):
            cur[s] = 0
            s += 1


def rc_arg_count(ins: IRInst) -> int:
    return len(ins.uses)


def rc_single_arg(ins: IRInst) -> int:
    if len(ins.uses) != 1:
        return -1
    return ins.uses[0]


# Only optional heap types can pass the null-or-heap check.
def rc_ty_heap(t: str) -> int:
    if t == "":
        return 0
    p: int = ir_find_sub(t, " | ")
    if p >= 0:
        if len(t) >= 7 and t.endswith(" | None"):
            return rc_ty_heap(t[:p])
        return 0
    if ir_op_in(RC_NONHEAP_TYS, t) == 1:
        return 0
    if len(t) >= 7 and t.startswith("method "):
        return 0
    if t == "ptr" or t.startswith("ptr["):
        return 0
    return 1


def rc_inst_is_pure(ins: IRInst) -> int:
    op: str = ins.op
    if ir_op_in(RC_PURE_OPS, op) == 1:
        return 1
    if ir_op_in(RC_BIN_OPS, op) == 1:
        t: str = ins.typ
        if t == "str" or t == "complex":
            return 0
        if t == "float":
            return ir_op_in(RC_SAFE_FLOAT_BINS, op)
        return ir_op_in(RC_SAFE_INT_BINS, op)
    if op == "convert":
        t = ins.typ
        if t == "":
            return 0
        if t == "str" or t == "int":
            return 0
        if t == "bool" or t == "float":
            return 1
        return ir_op_in(RC_FIXED_INTS, t)
    return 0


def rc_safe_between(ins: IRInst) -> int:
    if ir_op_in(RC_SAFE_WRITE_OPS, ins.op) == 1:
        return 1
    return rc_inst_is_pure(ins)


# Plan before rewriting. Each interval must be local, non-throwing and
# free of transfers, including redefinitions of the reference itself.
def rc_transfer_plan(rows: list[IRInst]) -> set[int]:
    removed: set[int] = set()
    pending: int = -1
    value: int = -1
    for i, inst in enumerate(rows):
        if inst.op == "call.rt" and rc_rt_name(inst) == RC_RT_TEMP and len(inst.uses) == 1:
            pending = i
            value = inst.uses[0]
        elif pending >= 0:
            if inst.op == "call.rt" and rc_rt_name(inst) == RC_RT_TEMP_TAKE and rc_single_arg(inst) == value:
                removed.add(pending)
                removed.add(i)
                pending = -1
            elif inst.dst == value or not rc_safe_between(inst):
                pending = -1
    return removed


def rc_redundant_pairs_function(f: IRFunc) -> int:
    pairs: int = 0
    for block in f.blocks:
        removed: set[int] = rc_transfer_plan(block.insts)
        if removed:
            keep: list[IRInst] = []
            for pos, inst in enumerate(block.insts):
                if pos not in removed:
                    keep.append(inst)
            block.insts = keep
            pairs += len(removed) // 2
    return pairs


# Drop mark/cleanup pairs with no intervening temp stack push or pop.
def rc_mark_elide_function(f: IRFunc) -> int:
    nv: int = ir_func_vreg_count(f)
    if nv == 0:
        return 0
    uses: list[int] = ir_zero_list(nv)
    for block in f.blocks:
        for ins in block.insts:
            for v in ins.uses:
                if v >= 0 and v < nv:
                    uses[v] += 1
    deleted: int = 0
    for block in f.blocks:
        insts: list[IRInst] = block.insts
        if len(insts) < 2:
            continue
        drop: list[int] = ir_zero_list(len(insts))
        mark_idx: list[int] = []
        mark_dst: list[int] = []
        block_deleted: int = 0
        idx: int = 0
        while idx < len(insts):
            ins: IRInst = insts[idx]
            d: int = ins.dst
            if d >= 0 and len(mark_dst) > 0:
                k: int = len(mark_dst) - 1
                while k >= 0:
                    if mark_dst[k] == d:
                        mark_idx.pop(k)
                        mark_dst.pop(k)
                    k -= 1
            if ins.op == "call.rt":
                nm: str = rc_rt_name(ins)
                if nm == RC_RT_MARK:
                    if d >= 0 and d < nv and uses[d] == 1:
                        mark_idx.append(idx)
                        mark_dst.append(d)
                    else:
                        mark_idx = []
                        mark_dst = []
                elif nm == RC_RT_CLEANUP:
                    if (len(mark_dst) > 0 and rc_arg_count(ins) == 1 and
                            rc_single_arg(ins) == mark_dst[len(mark_dst) - 1]):
                        drop[mark_idx.pop()] = 1
                        mark_dst.pop()
                        drop[idx] = 1
                        block_deleted += 1
                    else:
                        mark_idx = []
                        mark_dst = []
                elif (nm == RC_RT_TEMP or nm == RC_RT_TEMP_UNKNOWN or
                      nm == RC_RT_TEMP_TAKE):
                    mark_idx = []
                    mark_dst = []
            idx += 1
        if block_deleted > 0:
            keep: list[IRInst] = []
            idx = 0
            while idx < len(insts):
                if drop[idx] == 0:
                    keep.append(insts[idx])
                idx += 1
            block.insts = keep
            deleted += block_deleted
    return deleted


def rc_immortal_elide_function(m: IRModule, f: IRFunc, analyses: FunctionAnalyses) -> int:
    nb: int = len(f.blocks)
    nv: int = ir_func_vreg_count(f)
    ns: int = len(f.slot_tys)
    if nb == 0 or nv == 0:
        return 0
    if ir_func_has_handlers(f) == 1:
        return 0
    any_rc: bool = False
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            if insts[ii].op == "setjmp" or insts[ii].op == "eh.landing.pad":
                return 0
            if insts[ii].op == "call.rt":
                if ir_op_in(RC_ANY_RT, rc_rt_name(insts[ii])) == 1:
                    any_rc = True
            ii += 1
        bi += 1
    if not any_rc:
        return 0
    # Exclude params, env slots, and addressed/unsafe slots.
    cand: list[int] = []
    s: int = 0
    while s < ns:
        cand.append(rc_ty_heap(f.slot_tys[s]))
        s += 1
    pi: int = 0
    while pi < len(f.params):
        sl: int = f.params[pi].slot
        if sl >= 0 and sl < ns:
            cand[sl] = 0
        pi += 1
    memory: SlotEffects = analyses.slots()
    for slot in range(ns):
        if memory.addressed[slot] or memory.unsafe(slot):
            cand[slot] = 0
    # Multiple definitions never establish ownership from the last definition.
    ownership: IROwnership = ir_definition_ownership(m, f)
    stat: list[int] = ir_zero_list(nv)
    for reg in range(nv):
        if ownership.kind[reg] == REF_IMMORTAL:
            stat[reg] = 1
    cfg: FlowFacts = analyses.normal()
    succ: list[list[int]] = cfg.succ
    # Must-immortal slot dataflow: meet is intersection across predecessors.
    bin: list[list[int]] = []
    bout: list[list[int]] = []
    b: int = 0
    while b < nb:
        bin.append([])
        bout.append([])
        s = 0
        while s < ns:
            bin[b].append(cand[s])
            bout[b].append(cand[s])
            s += 1
        b += 1
    rnd: int = 0
    while 1:
        if rnd > nb * 2 + 8:
            return 0
        changed: bool = False
        b = 0
        while b < nb:
            cur: list[int] = []
            s = 0
            while s < ns:
                cur.append(bin[b][s])
                s += 1
            insts = f.blocks[b].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                if ins.op == "store.slot":
                    sl = bce_slot_index(ins)
                    if sl >= 0 and sl < ns:
                        inert: int = 0
                        if rc_arg_count(ins) == 1:
                            a = ins.uses[0]
                            if a >= 0 and a < nv and stat[a] == 1:
                                inert = 1
                        cur[sl] = inert if not memory.addressed[sl] and not memory.unsafe(sl) else 0
                    ii += 1
                    continue
                if ins.op == "call.rt":
                    rc_invalidate_write(ins, cur)
                ii += 1
            s = 0
            while s < ns:
                if cur[s] != bout[b][s]:
                    bout[b][s] = cur[s]
                    changed = True
                s += 1
            k: int = 0
            while k < len(succ[b]):
                t: int = succ[b][k]
                if t > 0 and t < nb:
                    s = 0
                    while s < ns:
                        if bin[t][s] == 1 and bout[b][s] == 0:
                            bin[t][s] = 0
                            changed = True
                        s += 1
                k += 1
            b += 1
        if not changed:
            break
        rnd += 1
    deleted: int = 0
    vinert: list[int] = []
    i = 0
    while i < nv:
        vinert.append(0)
        i += 1
    b = 0
    while b < nb:
        cur = []
        s = 0
        while s < ns:
            cur.append(bin[b][s])
            s += 1
        ilist: list[IRInst] = f.blocks[b].insts
        ii = 0
        while ii < len(ilist):
            x: IRInst = ilist[ii]
            if x.dst >= 0 and x.dst < nv:
                if x.op == "load.slot":
                    sl = bce_slot_index(x)
                    if sl >= 0 and sl < ns:
                        vinert[x.dst] = cur[sl] if ownership.defs[x.dst] == 1 else 0
                    else:
                        vinert[x.dst] = 0
                else:
                    vinert[x.dst] = stat[x.dst]
            if x.op == "store.slot":
                sl = bce_slot_index(x)
                if sl >= 0 and sl < ns:
                    if rc_arg_count(x) == 1:
                        a = x.uses[0]
                        if a >= 0 and a < nv and vinert[a] == 1:
                            cur[sl] = 0 if memory.addressed[sl] or memory.unsafe(sl) else 1
                        else:
                            cur[sl] = 0
                    else:
                        cur[sl] = 0
                    ii += 1
                    continue
            if x.op == "call.rt":
                rc_invalidate_write(x, cur)
            if x.op == "call.rt" and rc_arg_count(x) == 1:
                if ir_op_in(RC_ANY_RT, rc_rt_name(x)) == 1:
                    v: int = x.uses[0]
                    if v >= 0 and v < nv and vinert[v] == 1:
                        ilist.pop(ii)
                        deleted += 1
                        continue
            ii += 1
        b += 1
    deleted += rc_mark_elide_function(f)
    return deleted


# Specialize only a statically proven heap or null argument.
def rc_unknown_specialize_function(f: IRFunc) -> int:
    nv: int = ir_func_vreg_count(f)
    vt: list[str] = bce_vreg_tys(f)
    changed: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "call.rt" and rc_arg_count(ins) == 1:
                if rc_rt_name(ins) == RC_RT_DEC_UNKNOWN:
                    v: int = ins.uses[0]
                    if v >= 0 and v < nv and rc_ty_heap(vt[v]) == 1:
                        ins.operands.symbol = RC_RT_DEC
                        ir_inst_rebuild(ins)
                        changed += 1
            ii += 1
        bi += 1
    return changed


def opt_pass_rc_unknown_specialize(m: IRModule) -> list[int]:
    """Specialize unknown-typed RC calls when static types prove concrete kinds.

    Mutates ``m`` in place and updates ``m.stats.rc_unk``. Returns
    ``[specialized, 0, 0, changed_funcs]``; preserves net RC balance.
    """
    specialized: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = rc_unknown_specialize_function(m.funcs[fi])
        if n > 0:
            changed_funcs += 1
        specialized += n
        fi += 1
    m.stats.rc_unk[0] += specialized
    m.stats.rc_unk[3] += changed_funcs
    return [specialized, 0, 0, changed_funcs]


# A list still owns the tuple during a straight-line projection. Do not
# keep another reference in a dead local across loop iterations. Reject
# any other observer, including a captured/addressed slot or a second def.
def rc_tuple_projections(f: IRFunc, bi: int, pos: int, analyses: FunctionAnalyses) -> int:
    ins: list[IRInst] = f.blocks[bi].insts
    get: IRInst = ins[pos]
    if len(get.uses) != 2 or get.dst < 0 or get.typ[0:6] != "tuple[" or get.typ[len(get.typ)-1:] != "]":
        return 0
    for element in type_split_args(get.typ[6:len(get.typ)-1]):
        if element != "int":
            return 0
    # The base must be a list slot, not an unknown container or a temporary.
    if pos < 2 or ins[pos-2].op != "load.slot" or ins[pos-2].dst != get.uses[0]:
        return 0
    if ins[pos-2].typ != "list[" + get.typ + "]" or ins[pos-1].op != "load.slot" or ins[pos-1].dst != get.uses[1]:
        return 0
    if ins[pos+1].op != "call.rt" or rc_rt_name(ins[pos+1]) != "pa_rc_inc" or rc_single_arg(ins[pos+1]) != get.dst:
        return 0
    old: IRInst = ins[pos+2]
    put: IRInst = ins[pos+3]
    if old.op != "load.slot" or put.op != "store.slot" or rc_single_arg(put) != get.dst:
        return 0
    if ins[pos+4].op != "call.rt" or rc_rt_name(ins[pos+4]) != RC_RT_DEC or rc_single_arg(ins[pos+4]) != old.dst:
        return 0
    slot: int = bce_slot_index(put)
    if slot < 0 or slot >= len(f.slot_tys) or f.slot_tys[slot] != get.typ or bce_slot_index(old) != slot:
        return 0
    for param in f.params:
        if param.slot == slot:
            return 0
    if f.closure_flag != 0 or ir_func_has_handlers(f) == 1:
        return 0
    # Only consecutive scalar projections can use the borrowed reference.
    end: int = pos + 5
    while end + 1 < len(ins):
        load: IRInst = ins[end]
        read: IRInst = ins[end+1]
        if load.op != "load.slot" or bce_slot_index(load) != slot:
            break
        if read.op != "index.get.unchecked" or read.typ != "int" or len(read.uses) != 2 or read.uses[0] != load.dst:
            return 0
        end += 2
    if end == pos + 5:
        return 0
    memory: SlotEffects = analyses.slots()
    if memory.addressed[slot] == 1 or memory.unsafe(slot):
        return 0
    ud: IRUseDef = analyses.use_def()
    # A borrowed projection may not leave this block via another path.
    if get.dst in analyses.liveness().live_out[bi]:
        return 0
    if ud.uses[get.dst] != 2 or old.dst < 0 or ud.uses[old.dst] != 1:
        return 0
    for step in range(pos+5, end, 2):
        if ins[step].dst < 0 or ud.uses[ins[step].dst] != 1:
            return 0
    # After the projection, only the normal release-and-zero epilogue
    # may refer to the slot. Leave it intact: the slot stays initially null.
    for block_id in range(len(f.blocks)):
        rows: list[IRInst] = f.blocks[block_id].insts
        i: int = 0
        while i < len(rows):
            op: IRInst = rows[i]
            if op.op == "eh.begin":
                return 0
            if block_id == bi and i >= pos and i < end:
                i = end
                continue
            if (op.op == "store.slot" or op.op == "load.slot") and bce_slot_index(op) == slot:
                if op.op != "load.slot" or i + 2 >= len(rows) or op.dst < 0 or ud.uses[op.dst] != 1:
                    return 0
                if rows[i+1].op != "call.rt" or rc_rt_name(rows[i+1]) != RC_RT_DEC or rc_single_arg(rows[i+1]) != op.dst:
                    return 0
                zero: IRInst = rows[i+2]
                if zero.op != "store.slot" or bce_slot_index(zero) != slot:
                    return 0
                z: int = rc_single_arg(zero)
                if z < 0 or ud.def_blk[z] < 0:
                    return 0
                init: IRInst = f.blocks[ud.def_blk[z]].insts[ud.def_pos[z]]
                if init.op != "const.int" or init.operands.immediate != "0":
                    return 0
                i += 2
            i += 1
    tail: list[IRInst] = []
    for k in range(pos+6, end, 2):
        lptr_set_base(ins[k], get.dst)
        tail.append(ins[k])
    rest: list[IRInst] = ins[end:]
    del ins[pos+1:]
    for projection in tail:
        ins.append(projection)
    for later in rest:
        ins.append(later)
    return 1


def rc_borrow_tuple_locals(f: IRFunc, analyses: FunctionAnalyses) -> int:
    candidate: bool = False
    for ty in f.slot_tys:
        if ty[0:6] == "tuple[":
            candidate = True
            break
    if not candidate:
        return 0
    count: int = 0
    for bi in range(len(f.blocks)):
        ins: list[IRInst] = f.blocks[bi].insts
        i: int = 0
        while i + 6 < len(ins):
            if ins[i].op == "index.get" and ins[i].typ[0:6] == "tuple[":
                removed: int = rc_tuple_projections(f, bi, i, analyses)
                if removed > 0:
                    analyses.invalidate()
                    count += removed
            i += 1
    return count


# Eliminate pa_rc_inc/pa_rc_dec pairs for read-only local copies of immutable
# parameter fields (e.g. b = self.b where recv_ty.off is only written in __init__).
RC_BORROW_RO_RTS: list[str] = [
    "pa_bytes_at", "pa_bytes_at_h", "pa_bytes_method", "pa_bytes_slice",
    "pa_buffer_get_f64", "pa_buffer_get_i64",
    "pa_buffer_get_f64_h", "pa_buffer_get_i64_h",
    "pa_buffer_get_f64_u", "pa_buffer_get_i64_u",
]


def rc_immutable_field_muts(m: IRModule) -> tuple[bool, set[str]]:
    muts: set[str] = set()
    has_vcall: bool = False
    all_offs: set[str] = set()
    for fn in m.funcs:
        is_init: bool = fn.label.find("___init__") >= 0
        self_slot: int = fn.params[0].slot if (is_init and len(fn.params) >= 1) else -1
        nv: int = ir_func_vreg_count(fn)
        vt: list[str] = []
        i: int = 0
        while i < nv:
            vt.append("")
            i += 1
        for blk in fn.blocks:
            for ins in blk.insts:
                if ins.dst >= 0 and ins.dst < nv:
                    vt[ins.dst] = ins.typ
        for blk in fn.blocks:
            fresh: set[int] = set()
            for ins in blk.insts:
                if ins.op == "call.rt":
                    nm: str = rc_rt_name(ins)
                    if nm in ("pa_dyn_set_attr", "pa_attr_set", "pa_attr_del",
                              "pa_attr_dict_view", "pa_dylib_load"):
                        return (False, muts)
                elif ins.op == "call.extern":
                    return (False, muts)
                elif ins.op == "call" or ins.op == "vcall" or ins.op == "super.vcall":
                    has_vcall = True
                elif ins.op == "func.addr" or ins.op == "func.code":
                    ci: int = ins.operands.function
                    if ci >= 0 and ci < len(m.funcs) and m.funcs[ci].label.find("___init__") >= 0:
                        return (False, muts)
                elif ins.op == "call.direct":
                    ci = ins.operands.function
                    if ci >= 0 and ci < len(m.funcs):
                        clbl: str = m.funcs[ci].label
                        if clbl.find("___init__") >= 0 and fn.label.find("__pa_new_") < 0:
                            return (False, muts)
                elif ins.op == "field.set":
                    recv_v: int = ins.uses[0] if len(ins.uses) >= 1 else -1
                    is_fresh: bool = recv_v in fresh
                    is_self_init: bool = (self_slot >= 0 and dh_slot_of(fn, recv_v) == self_slot)
                    if not is_fresh and not is_self_init:
                        off: int = ins.operands.offset
                        all_offs.add("*:" + str(off))
                        rt_ty: str = ""
                        if recv_v >= 0 and recv_v < nv:
                            rt_ty = vt[recv_v]
                        if rt_ty == "" or rt_ty == "unknown":
                            muts.add("*:" + str(off))
                        else:
                            muts.add(rt_ty + ":" + str(off))
                if len(fresh) > 0:
                    ui: int = 0
                    while ui < len(ins.uses):
                        uv: int = ins.uses[ui]
                        if uv in fresh:
                            keep: bool = False
                            if ui == 0 and (ins.op == "field.get" or ins.op == "field.set"):
                                keep = True
                            elif ins.op == "len":
                                keep = True
                            elif ins.op == "call.rt" and rc_rt_name(ins) in ("pa_rc_temp", "pa_rc_inc"):
                                keep = True
                            if not keep:
                                fresh.discard(uv)
                        ui += 1
                    if ins.dst >= 0:
                        fresh.discard(ins.dst)
                if ins.op == "obj.new" and ins.dst >= 0:
                    fresh.add(ins.dst)
    if has_vcall:
        return (True, all_offs)
    return (True, muts)


def rc_field_borrow_function(f: IRFunc, muts: set[str]) -> int:
    if ir_func_has_handlers(f) == 1 or len(f.params) == 0:
        return 0
    ns: int = len(f.slot_tys)
    if ns <= 0:
        return 0
    pslots: set[int] = set()
    for p in f.params:
        if p.slot >= 0 and p.slot < ns:
            pslots.add(p.slot)
    addr_taken: list[int] = ir_zero_list(ns)
    slot_written: list[int] = ir_zero_list(ns)
    for blk in f.blocks:
        for ins in blk.insts:
            if ins.op == "slot.addr" and ins.operands.slot >= 0 and ins.operands.slot < ns:
                addr_taken[ins.operands.slot] = 1
            elif ins.op == "store.slot" and ins.operands.slot >= 0 and ins.operands.slot < ns:
                slot_written[ins.operands.slot] += 1
    cm: tuple[list[int], list[int]] = dh_bump_const_map(f)
    has_c: list[int] = cm[0]
    vals_c: list[int] = cm[1]
    deleted: int = 0
    nb: int = len(f.blocks)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        k: int = 0
        while k + 2 < len(insts):
            fg: IRInst = insts[k]
            inc_i: IRInst = insts[k + 1]
            if (fg.op != "field.get" or inc_i.op != "call.rt" or
                    rc_rt_name(inc_i) != "pa_rc_inc" or len(fg.uses) != 1 or
                    len(inc_i.uses) != 1 or inc_i.uses[0] != fg.dst or fg.dst < 0):
                k += 1
                continue
            st_pos: int = -1
            old_ld_pos: int = -1
            old_dec_pos: int = -1
            c2: IRInst = insts[k + 2]
            if c2.op == "store.slot" and len(c2.uses) == 1 and c2.uses[0] == fg.dst:
                st_pos = k + 2
            elif (k + 4 < len(insts) and c2.op == "load.slot" and c2.dst >= 0 and
                  insts[k + 3].op == "store.slot" and
                  insts[k + 3].operands.slot == c2.operands.slot and
                  len(insts[k + 3].uses) == 1 and insts[k + 3].uses[0] == fg.dst and
                  insts[k + 4].op == "call.rt" and rc_rt_name(insts[k + 4]) == "pa_rc_dec" and
                  len(insts[k + 4].uses) == 1 and insts[k + 4].uses[0] == c2.dst and
                  dh_only_used_by(f, c2.dst, bi, [k + 2, k + 4])):
                st_pos = k + 3
                old_ld_pos = k + 2
                old_dec_pos = k + 4
            if st_pos < 0:
                k += 1
                continue
            st_i: IRInst = insts[st_pos]
            ps: int = dh_slot_of(f, fg.uses[0])
            if ps not in pslots or addr_taken[ps] != 0 or slot_written[ps] != 0:
                k += 1
                continue
            rty: str = f.slot_tys[ps]
            off: int = fg.operands.offset
            if ("*:" + str(off)) in muts or (rty + ":" + str(off)) in muts:
                k += 1
                continue
            s_loc: int = st_i.operands.slot
            if s_loc < 0 or s_loc >= ns or addr_taken[s_loc] != 0 or s_loc in pslots:
                k += 1
                continue
            # Require s_loc to have only this store and optional const 0 stores,
            # and every load.slot s_loc to be used strictly read-only or by pa_rc_dec.
            s_ok: bool = True
            decs: list[tuple[int, int, int]] = []
            bj: int = 0
            while bj < nb and s_ok:
                binsts: list[IRInst] = f.blocks[bj].insts
                j: int = 0
                while j < len(binsts):
                    if bj == bi and j == old_ld_pos:
                        j += 1
                        continue
                    y: IRInst = binsts[j]
                    if y.op == "store.slot" and y.operands.slot == s_loc:
                        if bj == bi and j == st_pos:
                            pass
                        elif len(y.uses) == 1 and y.uses[0] >= 0 and y.uses[0] < len(has_c) and has_c[y.uses[0]] == 1 and vals_c[y.uses[0]] == 0:
                            pass
                        else:
                            s_ok = False
                            break
                    elif y.op == "load.slot" and y.operands.slot == s_loc and y.dst >= 0:
                        if j + 1 < len(binsts):
                            nx: IRInst = binsts[j + 1]
                            if nx.op == "call.rt" and rc_rt_name(nx) == "pa_rc_dec" and len(nx.uses) == 1 and nx.uses[0] == y.dst and dh_only_used_by(f, y.dst, bj, [j, j + 1]):
                                decs.append((bj, j, j + 1))
                                j += 2
                                continue
                        # Otherwise allow only read-only uses of y.dst anywhere in f.
                        u_ok: bool = True
                        b2: int = 0
                        while b2 < nb and u_ok:
                            for z in f.blocks[b2].insts:
                                for ui in range(len(z.uses)):
                                    if z.uses[ui] == y.dst:
                                        if z.op == "len" or z.op == "field.get":
                                            pass
                                        elif z.op == "call.rt" and ui == 0 and rc_rt_name(z) in RC_BORROW_RO_RTS:
                                            pass
                                        elif z.op == "call.rt" and ui == 1 and rc_rt_name(z) == "pa_dict_bump_bytes_range":
                                            pass
                                        else:
                                            u_ok = False
                                            break
                                if not u_ok:
                                    break
                            b2 += 1
                        if not u_ok:
                            s_ok = False
                            break
                    j += 1
                bj += 1
            if not s_ok or len(decs) == 0:
                k += 1
                continue
            # Remove matching pa_rc_dec(+single-use load.slot) and pa_rc_inc.
            drop_map: dict[int, list[int]] = {}
            drop_map[bi] = [k + 1]
            if old_ld_pos >= 0:
                drop_map[bi].append(old_ld_pos)
                drop_map[bi].append(old_dec_pos)
            for db, dld, ddec in decs:
                if db not in drop_map:
                    drop_map[db] = []
                drop_map[db].append(dld)
                drop_map[db].append(ddec)
            for db in drop_map:
                ds: list[int] = drop_map[db]
                src_l: list[IRInst] = f.blocks[db].insts
                dst_l: list[IRInst] = []
                ii: int = 0
                while ii < len(src_l):
                    if dh_pos_in(ds, ii) == 0:
                        dst_l.append(src_l[ii])
                    ii += 1
                f.blocks[db].insts = dst_l
            deleted += 1 + len(decs)
            insts = f.blocks[bi].insts
            k = 0
            continue
        bi += 1
    return deleted


def opt_pass_rc_redundant_pairs(m: IRModule) -> list[int]:
    """Cancel redundant retain/release pairs and borrow straight-line tuple/field reads.

    Mutates ``m`` in place and updates ``m.stats.rc_pair``. Returns
    ``[deleted, 0, 0, changed_funcs]``; reduces runtime RC traffic.
    """
    fb_ok, muts = rc_immutable_field_muts(m)
    deleted: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = rc_redundant_pairs_function(m.funcs[fi])
        analyses: FunctionAnalyses = ir_function_analyses(m, fi)
        if n > 0:
            analyses.invalidate_values()
        n += rc_borrow_tuple_locals(m.funcs[fi], analyses)
        if fb_ok:
            nb_del: int = rc_field_borrow_function(m.funcs[fi], muts)
            if nb_del > 0:
                analyses.invalidate_values()
                n += nb_del
        if n > 0:
            changed_funcs += 1
        deleted += n
        fi += 1
    m.stats.rc_pair[0] += deleted
    m.stats.rc_pair[1] += deleted // 2
    m.stats.rc_pair[3] += changed_funcs
    return [deleted, 0, 0, changed_funcs]


def opt_pass_rc_immortal_elide(m: IRModule) -> list[int]:
    """Remove RC calls targeting proven-immortal values in ``m``.

    Mutates ``m`` in place and updates ``m.stats.rc_imm``. Returns
    ``[deleted, 0, 0, changed_funcs]``; eliminates no-op RC calls.
    """
    deleted: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = rc_immortal_elide_function(m, m.funcs[fi], ir_function_analyses(m, fi))
        if n > 0:
            changed_funcs += 1
        deleted += n
        fi += 1
    m.stats.rc_imm[0] += deleted
    m.stats.rc_imm[3] += changed_funcs
    return [deleted, 0, 0, changed_funcs]


def opt_rc_redundant_pairs_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_rc_redundant_pairs(m)
    return ir_emit_text(m)


def opt_rc_immortal_elide_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_rc_immortal_elide(m)
    return ir_emit_text(m)


def opt_rc_unknown_specialize_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_rc_unknown_specialize(m)
    return ir_emit_text(m)


def opt_rc_pair_report(stats: OptStats) -> str:
    return ("opt=rc_redundant_pairs deleted=" + str(stats.rc_pair[0]) +
            " pairs=" + str(stats.rc_pair[1]) + " changed_funcs=" +
            str(stats.rc_pair[3]))


def opt_rc_immortal_report(stats: OptStats) -> str:
    return ("opt=rc_immortal_elide deleted=" + str(stats.rc_imm[0]) +
            " changed_funcs=" + str(stats.rc_imm[3]) + " is_bytes=meta")


def opt_rc_unknown_report(stats: OptStats) -> str:
    return ("opt=rc_unknown_specialize specialized=" + str(stats.rc_unk[0]) +
            " changed_funcs=" + str(stats.rc_unk[3]))
