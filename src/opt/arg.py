# Hoist pure read-only argument computation chains before the first call in a
# block when every path from function entry to that block is call-free.

ARG_CALL_OPS: list[str] = ["call", "call.rt", "call.direct", "vcall", "vcall.static", "super.vcall", "setjmp"]

ARG_CONST_OPS: list[str] = ["const.int", "const.float", "const.none", "mov"]


def arg_is_call(op: str) -> int:
    return ir_op_in(ARG_CALL_OPS, op)


# Excludes fixed-width integers.
def arg_int_bool(t: str) -> bool:
    if t in ("int", "bool"):
        return True
    return False


# Return explicit call argument vregs (skipping callee/receiver slots).
def arg_call_args(ins: IRInst) -> list[int]:
    res: list[int] = []
    op: str = ins.op
    start: int = 0
    if op == "call":
        start = 1
    elif op in ("vcall", "super.vcall"):
        start = 2
    elif op == "vcall.static":
        # vcall.static keeps receiver at uses[0] for dispatch only.
        start = 1
    elif op == "setjmp":
        return res
    k: int = start
    while k < len(ins.uses):
        res.append(ins.uses[k])
        k += 1
    return res


# Only pure, non-raising ops on known-type operands may be hoisted.
def arg_inst_ok(ins: IRInst, vt: list[str], ro: list[int]) -> int:
    op: str = ins.op
    if ir_op_in(ARG_CONST_OPS, op) == 1:
        return 1
    if op == "load.slot":
        idx: int = bce_slot_index(ins)
        if idx >= 0 and idx < len(ro):
            return ro[idx]
        return 0
    if op.startswith("bin.") or op.startswith("un."):
        if licm_may_raise(ins, vt):
            return 0
        # Reject unknown/missing operand types (`not unknown` calls into runtime).
        if len(ins.uses) < 1:
            return 0
        a: int = ins.uses[0]
        at: str = ""
        if a >= 0 and a < len(vt):
            at = vt[a]
        if at == "" or at == "unknown":
            return 0
        if arg_int_bool(ins.typ) or ins.typ == "float":
            return 1
        return 0
    if op == "convert":
        if licm_may_raise(ins, vt):
            return 0
        if arg_int_bool(ins.typ) or ins.typ == "float":
            return 1
        return 0
    if op.startswith("cmp."):
        if len(ins.uses) != 2:
            return 0
        ta: str = ""
        if ins.uses[0] >= 0 and ins.uses[0] < len(vt):
            ta = vt[ins.uses[0]]
        tb: str = ""
        if ins.uses[1] >= 0 and ins.uses[1] < len(vt):
            tb = vt[ins.uses[1]]
        if ta != "" and not arg_int_bool(ta):
            return 0
        if tb != "" and not arg_int_bool(tb):
            return 0
        return 1
    return 0


def arg_call_free_in(f: IRFunc) -> list[int]:
    nb: int = len(f.blocks)
    has_call: list[int] = ir_zero_list(nb)
    preds: list[list[int]] = []
    b: int = 0
    while b < nb:
        preds.append([])
        b += 1
    b = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        ii: int = 0
        while ii < len(insts):
            if arg_is_call(insts[ii].op) == 1:
                has_call[b] = 1
            ii += 1
        if not insts:
            if b + 1 < nb:
                preds[b + 1].append(b)
        else:
            last: IRInst = insts[len(insts) - 1]
            if last.op == "jump":
                t: int = ir_inst_bb_targets(last)[0]
                if t >= 0 and t < nb:
                    preds[t].append(b)
            elif last.op == "branch":
                tg: list[int] = ir_inst_bb_targets(last)
                if tg[0] >= 0 and tg[0] < nb:
                    preds[tg[0]].append(b)
                if tg[1] >= 0 and tg[1] < nb:
                    preds[tg[1]].append(b)
            elif last.op == "return" or last.op == "gen.yield" or last.op == "gen.await":
                pass
            elif last.op == "gen.rethrow" or last.op == "gen.done":
                pass
            else:
                if b + 1 < nb:
                    preds[b + 1].append(b)
        b += 1
    ins_ok: list[int] = ir_zero_list(nb)
    out_ok: list[int] = ir_zero_list(nb)
    if nb > 0:
        ins_ok[0] = 1
    changed: bool = True
    guard: int = 0
    while changed and guard < 2000:
        changed = False
        guard += 1
        b = 0
        while b < nb:
            nin: int = 0
            if b == 0:
                nin = 1
            elif len(preds[b]) == 0:
                nin = 0
            else:
                nin = 1
                pi: int = 0
                while pi < len(preds[b]):
                    if out_ok[preds[b][pi]] == 0:
                        nin = 0
                        break
                    pi += 1
            nout: int = 0
            if nin == 1 and has_call[b] == 0:
                nout = 1
            if nin != ins_ok[b] or nout != out_ok[b]:
                ins_ok[b] = nin
                out_ok[b] = nout
                changed = True
            b += 1
    return ins_ok


def arg_function(f: IRFunc) -> list[int]:
    if ir_func_has_handlers(f) == 1:
        return [0, 0, 0]
    if rot_is_generator(f):
        return [0, 0, 0]
    if inl_has_eh(f) == 1:
        return [0, 0, 0]
    ns: int = len(f.slot_tys)
    if ns == 0 or len(f.params) == 0:
        return [0, 0, 0]
    written: list[int] = ir_zero_list(ns)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "store.slot" or ins.op == "slot.addr":
                sidx: int = bce_slot_index(ins)
                if sidx >= 0 and sidx < ns:
                    written[sidx] = 1
            elif ins.op == "call.rt":
                if runtime_entry(bce_rt_name(ins)).protocol == "writeback":
                    # Writeback calls omit target slot numbers; conservatively mark all slots written.
                    k: int = 0
                    while k < ns:
                        written[k] = 1
                        k += 1
            ii += 1
        bi += 1
    ro: list[int] = ir_zero_list(ns)
    pi: int = 0
    while pi < len(f.params):
        pp: IRParam = f.params[pi]
        s: int = pp.slot
        if s >= 0 and s < ns:
            if arg_int_bool(pp.ty) and written[s] == 0:
                ro[s] = 1
        pi += 1
    any_ro: bool = False
    s = 0
    while s < ns:
        if ro[s] == 1:
            any_ro = True
            break
        s += 1
    if not any_ro:
        return [0, 0, 0]
    call_free: list[int] = arg_call_free_in(f)
    nv: int = ir_func_vreg_count(f)
    vt: list[str] = bce_vreg_tys(f)
    moved_total: int = 0
    sites: int = 0
    changed: bool = False
    b: int = 0
    while b < len(f.blocks):
        if call_free[b] == 0:
            b += 1
            continue
        insts = f.blocks[b].insts
        has_call: bool = False
        need: bool = False
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            if arg_is_call(ins.op) == 1:
                has_call = True
            elif has_call and ins.op == "load.slot":
                sidx2: int = bce_slot_index(ins)
                if sidx2 >= 0 and sidx2 < ns and ro[sidx2] == 1:
                    need = True
            ii += 1
        if not need:
            b += 1
            continue
        it: int = 0
        while it < 8:
            n: int = len(insts)
            fc: int = -1
            i: int = 0
            while i < n:
                if arg_is_call(insts[i].op) == 1:
                    fc = i
                    break
                i += 1
            if fc < 0:
                break
            # Track per-block definition index; -2 marks multiple definitions.
            defpos: list[int] = ir_minus_list(nv)
            i = 0
            while i < n:
                d: int = insts[i].dst
                if d >= 0 and d < nv:
                    if defpos[d] >= 0:
                        defpos[d] = -2
                    elif defpos[d] == -1:
                        defpos[d] = i
                i += 1
            did_move: bool = False
            i = fc + 1
            while i < n and not did_move:
                call: IRInst = insts[i]
                if arg_is_call(call.op) == 0:
                    i += 1
                    continue
                work: list[int] = arg_call_args(call)
                cone: list[int] = []
                in_cone: list[int] = ir_zero_list(n)
                ok: bool = True
                has_ro_load: bool = False
                while len(work) > 0 and ok:
                    v: int = work.pop()
                    if v < 0:
                        continue
                    if v >= nv:
                        ok = False
                        break
                    d2: int = defpos[v]
                    if d2 < 0:
                        ok = False
                        break
                    if d2 <= fc:
                        continue
                    if d2 >= i:
                        ok = False
                        break
                    if in_cone[d2] == 1:
                        continue
                    h: IRInst = insts[d2]
                    if arg_inst_ok(h, vt, ro) == 0:
                        ok = False
                        break
                    in_cone[d2] = 1
                    cone.append(d2)
                    if h.op == "load.slot":
                        has_ro_load = True
                    q: int = 0
                    while q < len(h.uses):
                        work.append(h.uses[q])
                        q += 1
                if not ok or not has_ro_load or len(cone) == 0:
                    i += 1
                    continue
                ci: int = 1
                while ci < len(cone):
                    cj: int = ci
                    while cj > 0:
                        if cone[cj - 1] <= cone[cj]:
                            break
                        tmp: int = cone[cj - 1]
                        cone[cj - 1] = cone[cj]
                        cone[cj] = tmp
                        cj -= 1
                    ci += 1
                # Insert after the latest external operand def (pre-removal indices).
                insert_pos: int = 0
                ck: int = 0
                while ck < len(cone):
                    h = insts[cone[ck]]
                    q = 0
                    while q < len(h.uses):
                        v2: int = h.uses[q]
                        if v2 >= 0 and v2 < nv:
                            d3: int = defpos[v2]
                            if d3 >= 0 and in_cone[d3] == 0 and d3 + 1 > insert_pos:
                                insert_pos = d3 + 1
                        q += 1
                    ck += 1
                moved_insts: list[IRInst] = []
                ck = 0
                while ck < len(cone):
                    moved_insts.append(ir_inst_clone(insts[cone[ck]]))
                    ck += 1
                shifted: int = 0
                ck = 0
                while ck < len(cone):
                    if cone[ck] < insert_pos:
                        shifted += 1
                    ck += 1
                ck = len(cone) - 1
                while ck >= 0:
                    insts.pop(cone[ck])
                    ck -= 1
                insert_at: int = insert_pos - shifted
                ck = 0
                while ck < len(moved_insts):
                    insts.insert(insert_at + ck, moved_insts[ck])
                    ck += 1
                moved_total += len(moved_insts)
                sites += 1
                changed = True
                did_move = True
            if not did_move:
                break
            it += 1
        b += 1
    if changed:
        return [moved_total, sites, 1]
    return [moved_total, sites, 0]


def opt_pass_arg_hoist(m: IRModule) -> list[int]:
    """Hoist loop-invariant call-argument computations out of loops in ``m``.

    Mutates ``m`` in place and updates ``m.stats.arg_hoist``. Returns
    ``[moved, sites, 0, changed_funcs]``. Does not introduce RC operations.
    """
    moved: int = 0
    sites: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = arg_function(m.funcs[fi])
        moved += r[0]
        sites += r[1]
        if r[2] == 1:
            changed_funcs += 1
        fi += 1
    m.stats.arg_hoist[0] += moved
    m.stats.arg_hoist[1] += sites
    m.stats.arg_hoist[2] += changed_funcs
    return [moved, sites, 0, changed_funcs]


def opt_arg_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_arg_hoist(m)
    return ir_emit_text(m)


def opt_arg_report(stats: OptStats) -> str:
    return ("opt=arg_hoist moved_insts=" + str(stats.arg_hoist[0]) +
            " sites=" + str(stats.arg_hoist[1]) +
            " changed_funcs=" + str(stats.arg_hoist[2]))
