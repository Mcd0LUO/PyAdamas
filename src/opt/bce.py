# While-loop bounds-check elimination for shape-inert loops.
# Proves an int IV starts at 0, increments by +1, is bounded by len(base_slot)
# traced through up to 4 slot copies, and base is unmodified and shape-inert,
# then rewrites matching index.get ops in the loop body entry to unchecked.

# Loop body allowlist; any unlisted op disqualifies the loop.
BCE_LOOP_SAFE_OPS: list[str] = [
    "const.int", "const.float", "const.str", "const.none", "const.big",
    "func.addr", "mov", "load.slot", "store.slot", "load.global", "len",
    "index.get", "index.get.unchecked", "index.set", "index.set.unchecked",
    "jump", "branch",
]

# Excludes rc_dec/rc_cleanup because they may invoke finalizers.
BCE_RT_PURE: list[str] = [
    "pa_math_sqrt", "pa_math_fabs",
    "pa_rc_inc", "pa_rc_temp", "pa_rc_temp_take", "pa_rc_mark",
]


# Flow caches key on this exact set; unconditional throws have no fallthrough.
BCE_NORETURN_RT: list[str] = RUNTIME_ABI.stops

# Conservative non-heap allowlist; Optional checks its inner type.
BCE_NONHEAP_NAMES: list[str] = [
    "unknown", "None", "bool", "int", "i8", "i16", "i32", "u8", "u16",
    "u32", "u64", "float", "method", "ptr", "dylib", "Template",
]


# Excludes bool and fixed-width integers.
def bce_ty_int(t: str) -> bool:
    return t == "int"


# Reject Optional/Union strings instead of matching by prefix.
def bce_ty_list_or_tuple(t: str) -> bool:
    if ir_find_sub(t, " | ") >= 0:
        return False
    if t in ("list", "tuple"):
        return True
    if len(t) >= 5 and t[0] == "l" and t.startswith("list["):
        return True
    if len(t) >= 6 and t[0] == "t" and t.startswith("tuple["):
        return True
    return False


# Empty type string means untyped (treated as non-heap).
def bce_ty_heap(t: str) -> int:
    if t == "":
        return 0
    p: int = ir_find_sub(t, " | ")
    if p >= 0:
        return bce_ty_heap(t[:p])
    if ir_op_in(BCE_NONHEAP_NAMES, t) == 1:
        return 0
    return 1


def bce_rt_name(ins: IRInst) -> str:
    return ins.operands.symbol


def bce_direct_idx(ins: IRInst) -> int:
    return ins.operands.function


def bce_slot_index(ins: IRInst) -> int:
    if ins.operands.slot < 0:
        raise ValueError("opt_bce: bad slot arg: " + ins.args)
    return ins.operands.slot


# Runtime calls that cannot return terminate a block too.
def bce_terminator(ins: IRInst) -> int:
    if ins.op == "jump" or ins.op == "branch" or ins.op == "return":
        return 1
    if ins.op == "call.rt":
        nm: str = bce_rt_name(ins)
        if ir_op_in(BCE_NORETURN_RT, nm) == 1:
            return 1
    return 0


def bce_vreg_tys(f: IRFunc) -> list[str]:
    nv: int = ir_func_vreg_count(f)
    vt: list[str] = []
    i: int = 0
    while i < nv:
        vt.append("")
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                vt[ins.dst] = ins.typ
            ii += 1
        bi += 1
    return vt


def bce_def_ins(f: IRFunc, def_blk: list[int], def_pos: list[int],
                ndefs: list[int], nv: int, v: int) -> IRInst:
    e: IRInst = IRInst()
    if v < 0 or v >= nv or ndefs[v] != 1:
        return e
    b: int = def_blk[v]
    p: int = def_pos[v]
    if b < 0 or b >= len(f.blocks):
        return e
    if p < 0 or p >= len(f.blocks[b].insts):
        return e
    return f.blocks[b].insts[p]


def bce_is_slot_load(f: IRFunc, def_blk: list[int], def_pos: list[int],
                     ndefs: list[int], nv: int, r: int, slot: int) -> bool:
    if r < 0 or r >= nv or ndefs[r] != 1:
        return False
    d: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, r)
    if d.op != "load.slot":
        return False
    return bce_slot_index(d) == slot


def bce_is_const(f: IRFunc, def_blk: list[int], def_pos: list[int],
                 ndefs: list[int], nv: int, r: int, val: int) -> bool:
    if r < 0 or r >= nv or ndefs[r] != 1:
        return False
    d: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, r)
    if d.op != "const.int":
        return False
    return ir_parse_int_text(d.operands.immediate, "bce const.int") == val


# Direct callees must be shape_inert so proven lengths remain valid.
def bce_loop_op_safe(ins: IRInst, shape_inert: list[int], nf: int) -> int:
    op: str = ins.op
    if ir_op_in(BCE_LOOP_SAFE_OPS, op) == 1:
        return 1
    if op == "call.direct":
        idx: int = bce_direct_idx(ins)
        if idx < 0 or idx >= nf:
            return 0
        return shape_inert[idx]
    if op == "call.rt":
        name: str = bce_rt_name(ins)
        if ir_op_in(BCE_RT_PURE, name) == 1 and runtime_entry(name).arity >= 0:
            return 1
        return 0
    is_arith: bool = False
    if len(op) >= 4 and op.startswith("bin."):
        is_arith = True
    if len(op) >= 3 and op.startswith("un."):
        is_arith = True
    if len(op) >= 4 and op.startswith("cmp."):
        is_arith = True
    if op == "convert":
        is_arith = True
    if is_arith:
        if ins.typ == "int" or ins.typ == "float" or ins.typ == "bool":
            return 1
        return 0
    return 0


# Local shape changes are narrower than arbitrary memory writes.
def bce_shape_inert_inst(ins: IRInst, vt: list[str], inert: list[int],
                         nf: int) -> int:
    op: str = ins.op
    if op == "return":
        return 0
    if op in ("index.set", "index.set.unchecked"):
        # Only the stored value can widen the container element kind.
        if len(ins.uses) < 3:
            return 1
        c: int = ins.uses[2]
        ct: str = ""
        if c >= 0 and c < len(vt):
            ct = vt[c]
        if ct == "" or ct == "unknown":
            return 1
        return bce_ty_heap(ct)
    # A runtime signature or read-only input alone cannot rule out callbacks.
    # Use the same positive proof as in the loop, not a mutation blacklist.
    return 1 - bce_loop_op_safe(ins, inert, nf)


# Shape changes propagate to direct callers. Local checks run once, even
# for mutually recursive components; a pure cycle stays inert.
def bce_shape_inert(m: IRModule) -> list[int]:
    manager: AnalysisManager = ir_analysis_manager(m)
    nf: int = len(m.funcs)
    if manager.meter.reuse(len(manager.shapes) == nf and nf > 0):
        return manager.shapes
    graph: IRCallGraph = manager.direct_calls(m)
    inert: list[int] = [1] * nf
    pending: list[int] = []
    for fi, f in enumerate(m.funcs):
        if (graph.effects[fi] & IR_EFFECT_UNKNOWN_CALL) != 0:
            inert[fi] = 0
            pending.append(fi)
            continue
        if (graph.effects[fi] & IR_EFFECT_WRITE) == 0:
            continue
        vt: list[str] = bce_vreg_tys(f)
        for block in f.blocks:
            for inst in block.insts:
                if bce_shape_inert_inst(inst, vt, inert, nf) == 1:
                    inert[fi] = 0
                    pending.append(fi)
                    break
            if inert[fi] == 0:
                break
    while pending:
        bad: int = pending.pop()
        for caller in graph.callers[bad]:
            if inert[caller] == 1:
                inert[caller] = 0
                pending.append(caller)
    manager.shapes = inert
    return inert


# Walk backwards from the header, including every latch and side path,
# stopping at the base load (not len: the slot may change between them).
# Dominance guarantees no path from entry bypasses that load.
def bce_stable_base(f: IRFunc, pred: list[list[int]], h: int, origin: int,
                    pos: int, slot: int, inert: list[int]) -> bool:
    seen: list[int] = ir_zero_list(len(f.blocks))
    pending: list[int] = [h]
    seen[h] = 1
    while pending:
        block: int = pending.pop()
        insts: list[IRInst] = f.blocks[block].insts
        start: int = 0
        if block == origin:
            start = pos + 1
        for k in range(start, len(insts)):
            ins: IRInst = insts[k]
            if ins.op == "store.slot" and bce_slot_index(ins) == slot:
                return False
            if bce_loop_op_safe(ins, inert, len(inert)) == 0:
                return False
        if block != origin:
            for parent in pred[block]:
                if seen[parent] == 0:
                    seen[parent] = 1
                    pending.append(parent)
    return seen[origin] == 1


def bce_candidate(f: IRFunc) -> int:
    # Bounds elimination needs both a supported header and a checked load.
    # Keep the full proof below: these are necessary, not sufficient.
    if len(f.blocks) < 3:
        return 0
    header: int = 0
    load: int = 0
    for block in f.blocks:
        insts: list[IRInst] = block.insts
        n: int = len(insts)
        if n >= 3 and insts[n-1].op == "branch" and insts[n-2].op == "cmp.lt":
            header = 1
        for ins in insts:
            if ins.op == "eh.begin" or ins.op == "eh.end" or ins.op == "eh.landing.pad":
                return 0
            if ins.op == "index.get" and len(ins.uses) >= 2:
                load = 1
    return header * load


def bce_loop_bound_function(f: IRFunc, analyses: FunctionAnalyses, shape_inert: list[int]) -> list[int]:
    nb: int = len(f.blocks)
    flow: FlowFacts = analyses.flow(BCE_NORETURN_RT)
    pred: list[list[int]] = flow.pred
    dom: list[list[int]] = flow.dominators()
    nv: int = ir_func_vreg_count(f)
    ns: int = len(f.slot_tys)
    vt: list[str] = bce_vreg_tys(f)
    def_blk: list[int] = ir_minus_list(nv)
    def_pos: list[int] = ir_minus_list(nv)
    ndefs: list[int] = ir_zero_list(nv)
    slot_addr: list[int] = ir_zero_list(ns)
    b: int = 0
    while b < nb:
        insts = f.blocks[b].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if ins.dst >= 0 and ins.dst < nv:
                ndefs[ins.dst] += 1
                def_blk[ins.dst] = b
                def_pos[ins.dst] = k
            if ins.op == "slot.addr":
                s: int = bce_slot_index(ins)
                if s >= 0 and s < ns:
                    slot_addr[s] = 1
            k += 1
        b += 1
    any_changed: int = 0
    removed: int = 0
    loops: int = 0
    h: int = 0
    while h < nb:
        hi: list[IRInst] = f.blocks[h].insts
        if len(hi) < 3:
            h += 1
            continue
        br: IRInst = hi[len(hi) - 1]
        if br.op != "branch" or len(br.uses) < 1:
            h += 1
            continue
        cmp: IRInst = hi[len(hi) - 2]
        if cmp.op != "cmp.lt" or cmp.dst != br.uses[0] or len(cmp.uses) < 2:
            h += 1
            continue
        iv_load_pos: int = -1
        bound_v: int = -1
        k = 0
        while k + 2 < len(hi):
            if hi[k].op == "load.slot" and hi[k].dst >= 0:
                if hi[k].dst == cmp.uses[0]:
                    iv_load_pos = k
                    bound_v = cmp.uses[1]
                    break
            k += 1
        if iv_load_pos < 0 or bound_v < 0:
            h += 1
            continue
        iv_slot: int = bce_slot_index(hi[iv_load_pos])
        if iv_slot < 0 or iv_slot >= ns:
            h += 1
            continue
        if not bce_ty_int(f.slot_tys[iv_slot]):
            h += 1
            continue
        # The induction proof below uses a single latch.
        back: int = -1
        pi: int = 0
        while pi < len(pred[h]):
            n: int = pred[h][pi]
            if ir_dominates(dom, h, n):
                if back >= 0:
                    back = -1
                    break
                back = n
            pi += 1
        if back < 0:
            h += 1
            continue
        in_loop: list[int] = ir_zero_list(nb)
        ir_add_latch(pred, h, back, in_loop)
        tb: list[int] = ir_inst_bb_targets(br)
        entry: int = tb[0]
        if entry < 0 or entry >= nb or entry == h or entry == tb[1] or in_loop[entry] == 0:
            h += 1
            continue
        if len(pred[entry]) != 1 or pred[entry][0] != h:
            h += 1
            continue
        # If multiple external stores exist, keep the last in layout order.
        stores_loop: list[int] = ir_zero_list(ns)
        stores_out: list[int] = ir_zero_list(ns)
        store_out_block: list[int] = ir_minus_list(ns)
        store_out_val: list[int] = ir_minus_list(ns)
        b = 0
        while b < nb:
            insts = f.blocks[b].insts
            k = 0
            while k < len(insts):
                ins = insts[k]
                if ins.op == "store.slot":
                    si: int = bce_slot_index(ins)
                    if si >= 0 and si < ns:
                        if in_loop[b] == 1:
                            stores_loop[si] += 1
                        else:
                            stores_out[si] += 1
                            store_out_block[si] = b
                            if len(ins.uses) >= 1:
                                store_out_val[si] = ins.uses[0]
                k += 1
            b += 1
        if slot_addr[iv_slot] == 1 or stores_loop[iv_slot] < 1:
            h += 1
            continue
        if stores_out[iv_slot] != 1:
            h += 1
            continue
        if not ir_dominates(dom, store_out_block[iv_slot], h):
            h += 1
            continue
        ov: int = store_out_val[iv_slot]
        if ov < 0 or ov >= nv or ndefs[ov] != 1:
            h += 1
            continue
        od: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, ov)
        if od.op != "const.int":
            h += 1
            continue
        if ir_parse_int_text(od.operands.immediate, "bce iv init") != 0:
            h += 1
            continue
        iv_ok: bool = True
        b = 0
        while b < nb and iv_ok:
            if in_loop[b] == 1:
                insts = f.blocks[b].insts
                k = 0
                while k < len(insts):
                    ins = insts[k]
                    if ins.op == "store.slot" and bce_slot_index(ins) == iv_slot:
                        if len(ins.uses) < 1:
                            iv_ok = False
                            break
                        v: int = ins.uses[0]
                        if v < 0 or v >= nv or ndefs[v] != 1:
                            iv_ok = False
                            break
                        d: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, v)
                        if d.op != "bin.add" or len(d.uses) < 2:
                            iv_ok = False
                            break
                        ok2: bool = False
                        if bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, d.uses[0], iv_slot):
                            if bce_is_const(f, def_blk, def_pos, ndefs, nv, d.uses[1], 1):
                                ok2 = True
                        if bce_is_const(f, def_blk, def_pos, ndefs, nv, d.uses[0], 1):
                            if bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, d.uses[1], iv_slot):
                                ok2 = True
                        if not ok2:
                            iv_ok = False
                            break
                    k += 1
            b += 1
        if not iv_ok:
            h += 1
            continue
        if bound_v < 0 or bound_v >= nv or ndefs[bound_v] != 1:
            h += 1
            continue
        bd_blk: int = def_blk[bound_v]
        if bd_blk < 0 or bd_blk >= nb or in_loop[bd_blk] == 1:
            h += 1
            continue
        if not ir_dominates(dom, bd_blk, h):
            h += 1
            continue
        # Trace bound through up to 4 slot copies to len(load.slot base).
        base_slot: int = -1
        lbv: int = -1
        trace_ok: bool = False
        cur: int = bound_v
        depth: int = 0
        while depth <= 4:
            if cur < 0 or cur >= nv or ndefs[cur] != 1:
                break
            d2: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, cur)
            if d2.op == "len":
                if len(d2.uses) < 1:
                    break
                lbv = d2.uses[0]
                if lbv < 0 or lbv >= nv or ndefs[lbv] != 1:
                    break
                lb: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, lbv)
                if lb.op != "load.slot":
                    break
                bs: int = bce_slot_index(lb)
                if bs < 0 or bs >= ns:
                    break
                if slot_addr[bs] == 1 or stores_loop[bs] != 0:
                    break
                if not ir_dominates(dom, def_blk[lbv], h) or in_loop[def_blk[lbv]] == 1:
                    break
                if not bce_stable_base(f, pred, h, def_blk[lbv], def_pos[lbv], bs, shape_inert):
                    break
                base_slot = bs
                trace_ok = True
                break
            if d2.op == "load.slot":
                ts: int = bce_slot_index(d2)
                if ts < 0 or ts >= ns or ts == iv_slot:
                    break
                if slot_addr[ts] == 1 or stores_loop[ts] != 0:
                    break
                if stores_out[ts] != 1:
                    break
                if not ir_dominates(dom, store_out_block[ts], h):
                    break
                cur = store_out_val[ts]
                depth += 1
                continue
            break
        if not trace_ok or base_slot < 0:
            h += 1
            continue
        safe: bool = True
        for head_ins in hi:
            if head_ins.op == "store.slot" and bce_slot_index(head_ins) == iv_slot:
                safe = False
                break
        # Reject IV stores in the entry block so IV matches the header compare.
        ei: list[IRInst] = f.blocks[entry].insts
        k = 0
        while k < len(ei):
            ins = ei[k]
            if ins.op == "store.slot" and bce_slot_index(ins) == iv_slot:
                safe = False
                break
            k += 1
        if not safe:
            h += 1
            continue
        changed_here: int = 0
        e2: list[IRInst] = f.blocks[entry].insts
        k = 0
        while k < len(e2):
            ins = e2[k]
            if ins.op == "index.get" and len(ins.uses) >= 2:
                base_v: int = ins.uses[0]
                idx_v: int = ins.uses[1]
                ok3: bool = False
                if base_v >= 0 and base_v < nv and idx_v >= 0 and idx_v < nv:
                    if bce_ty_list_or_tuple(vt[base_v]):
                        if ins.typ != "" and ins.typ != "unknown":
                            if bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, base_v, base_slot):
                                if bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, idx_v, iv_slot):
                                    # Do not reuse a stale load from before the proof.
                                    if base_v == lbv or def_blk[base_v] == entry or def_blk[base_v] == h:
                                        ok3 = def_blk[idx_v] == entry or def_blk[idx_v] == h
                if ok3:
                    ins.op = "index.get.unchecked"
                    changed_here += 1
                    removed += 1
            k += 1
        if changed_here > 0:
            any_changed = 1
            loops += 1
        h += 1
    res: list[int] = [any_changed, removed, loops]
    return res


def opt_pass_bce(m: IRModule) -> list[int]:
    """Eliminate proven-in-bounds index checks for shape-inert loops in ``m``.

    Skips functions without candidates; mutates ``m`` in place and updates
    ``m.stats.bce``. Returns ``[removed, loops, 0, changed_funcs]``; no RC changes.
    """
    eligible: list[int] = []
    for fn in m.funcs:
        eligible.append(bce_candidate(fn))
    if 1 not in eligible:
        return [0, 0, 0, 0]
    shape_inert: list[int] = bce_shape_inert(m)
    removed: int = 0
    loops: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        if eligible[fi] == 0:
            fi += 1
            continue
        r: list[int] = bce_loop_bound_function(m.funcs[fi], ir_function_analyses(m, fi), shape_inert)
        if r[0] == 1:
            changed_funcs += 1
        removed += r[1]
        loops += r[2]
        fi += 1
    m.stats.bce[0] += removed
    m.stats.bce[1] += loops
    m.stats.bce[2] += changed_funcs
    res: list[int] = [removed, loops, 0, changed_funcs]
    return res


def opt_bce_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_bce(m)
    return ir_emit_text(m)


def opt_bce_report(stats: OptStats) -> str:
    return ("opt=bce removed=" + str(stats.bce[0]) + " loops=" + str(stats.bce[1]) +
            " changed_funcs=" + str(stats.bce[2]))


def bce_lists_eq(a: list[int], b: list[int]) -> bool:
    if len(a) != len(b):
        return False
    for i, item in enumerate(a):
        if item != b[i]:
            return False
    return True
