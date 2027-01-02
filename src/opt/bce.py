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
    return idx_is_list_or_tuple(t)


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


def bce_buf_u_name(rt: str) -> str:
    if rt == "pa_buffer_get_f64_h":
        return "pa_buffer_get_f64_u"
    if rt == "pa_buffer_set_f64_h":
        return "pa_buffer_set_f64_u"
    if rt == "pa_buffer_get_i64_h":
        return "pa_buffer_get_i64_u"
    if rt == "pa_buffer_set_i64_h":
        return "pa_buffer_set_i64_u"
    return ""


def bce_buf_want_kind(rt: str) -> int:
    if rt == "pa_buffer_get_f64_h" or rt == "pa_buffer_set_f64_h":
        return 0
    if rt == "pa_buffer_get_i64_h" or rt == "pa_buffer_set_i64_h":
        return 1
    return -1


def bce_buf_reaching_store(f: IRFunc, pred: list[list[int]], dom: list[list[int]],
                           in_loop: list[int], h: int, base_slot: int) -> tuple[int, int]:
    # Find the unique last store.slot(base_slot) reaching h backwards outside the loop.
    # Post-loop RC-zeroing stores (e.g. epilogue `s = 0`) cannot reach h and are ignored.
    nb: int = len(f.blocks)
    seen: list[int] = ir_zero_list(nb)
    work: list[int] = []
    for p in pred[h]:
        if in_loop[p] == 0 and seen[p] == 0:
            seen[p] = 1
            work.append(p)
    hit_blk: int = -1
    hit_val: int = -1
    while work:
        cur: int = work.pop()
        insts: list[IRInst] = f.blocks[cur].insts
        last_val: int = -1
        found_s: int = 0
        for ins in insts:
            if ins.op == "store.slot" and bce_slot_index(ins) == base_slot:
                found_s = 1
                last_val = ins.uses[0] if len(ins.uses) >= 1 else -1
        if found_s == 1:
            if hit_blk >= 0 and hit_blk != cur:
                return (-1, -1)
            hit_blk = cur
            hit_val = last_val
            continue
        if cur == 0 or not pred[cur]:
            return (-1, -1)
        for p2 in pred[cur]:
            if seen[p2] == 0:
                seen[p2] = 1
                work.append(p2)
    if hit_blk < 0 or not ir_dominates(dom, hit_blk, h):
        return (-1, -1)
    return (hit_blk, hit_val)


def bce_buf_new_kind(f: IRFunc, def_blk: list[int], def_pos: list[int], ndefs: list[int],
                     nv: int, val_v: int) -> int:
    if val_v < 0 or val_v >= nv or ndefs[val_v] != 1:
        return -1
    ins: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, val_v)
    if ins.op != "call.rt" or bce_rt_name(ins) != "pa_buffer_new" or len(ins.uses) < 2:
        return -1
    kv: int = ins.uses[1]
    if kv < 0 or kv >= nv or ndefs[kv] != 1:
        return -1
    ki: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, kv)
    if ki.op != "const.int":
        return -1
    return ir_parse_int_text(ki.operands.immediate, "bce buf kind")


def bce_buf_data_slot_ok(f: IRFunc, def_blk: list[int], def_pos: list[int], ndefs: list[int],
                         nv: int, ds: int, base_slot: int, slot_addr: list[int]) -> bool:
    if ds < 0 or ds >= len(f.slot_tys) or slot_addr[ds] == 1:
        return False
    seen_ok: int = 0
    for blk in f.blocks:
        for ins in blk.insts:
            if ins.op == "store.slot" and bce_slot_index(ins) == ds:
                if len(ins.uses) < 1:
                    return False
                sv: int = ins.uses[0]
                if blk.name == "bptr.chk":
                    if not bce_is_const(f, def_blk, def_pos, ndefs, nv, sv, 0):
                        return False
                elif blk.name == "bptr.ok":
                    if sv < 0 or sv >= nv or ndefs[sv] != 1:
                        return False
                    sd: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, sv)
                    if sd.op != "field.get" or len(sd.uses) < 1 or sd.operands.offset != 8:
                        return False
                    if not bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, sd.uses[0], base_slot):
                        return False
                    seen_ok = 1
                else:
                    return False
    return seen_ok == 1


def bce_buf_trace_len(f: IRFunc, def_blk: list[int], def_pos: list[int], ndefs: list[int],
                      nv: int, ns: int, slot_addr: list[int], stores_loop: list[int],
                      stores_out: list[int], store_out_block: list[int], store_out_val: list[int],
                      dom: list[list[int]], in_loop: list[int], h: int, iv_slot: int,
                      bound_v: int) -> int:
    cur: int = bound_v
    depth: int = 0
    while depth <= 4:
        if cur < 0 or cur >= nv or ndefs[cur] != 1:
            return -1
        d2: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, cur)
        if d2.op == "call.rt" and bce_rt_name(d2) == "pa_buffer_len" and len(d2.uses) >= 1:
            lbv: int = d2.uses[0]
            if lbv < 0 or lbv >= nv or ndefs[lbv] != 1:
                return -1
            lb: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, lbv)
            if lb.op != "load.slot":
                return -1
            bs: int = bce_slot_index(lb)
            if bs < 0 or bs >= ns or slot_addr[bs] == 1 or stores_loop[bs] != 0:
                return -1
            if not ir_dominates(dom, def_blk[lbv], h) or in_loop[def_blk[lbv]] == 1:
                return -1
            return bs
        if d2.op == "load.slot":
            ts: int = bce_slot_index(d2)
            if ts < 0 or ts >= ns or ts == iv_slot or slot_addr[ts] == 1 or stores_loop[ts] != 0:
                return -1
            if stores_out[ts] != 1 or not ir_dominates(dom, store_out_block[ts], h):
                return -1
            cur = store_out_val[ts]
            depth += 1
            continue
        return -1
    return -1


def bce_buf_iv_ok(f: IRFunc, def_blk: list[int], def_pos: list[int], ndefs: list[int], nv: int,
                  ns: int, slot_addr: list[int], stores_loop: list[int], stores_out: list[int],
                  store_out_block: list[int], store_out_val: list[int], dom: list[list[int]],
                  in_loop: list[int], h: int, iv_slot: int) -> bool:
    if iv_slot < 0 or iv_slot >= ns or not bce_ty_int(f.slot_tys[iv_slot]):
        return False
    if slot_addr[iv_slot] == 1 or stores_loop[iv_slot] < 1 or stores_out[iv_slot] != 1:
        return False
    if not ir_dominates(dom, store_out_block[iv_slot], h):
        return False
    if not bce_is_const(f, def_blk, def_pos, ndefs, nv, store_out_val[iv_slot], 0):
        return False
    nb: int = len(f.blocks)
    b: int = 0
    while b < nb:
        if in_loop[b] == 1:
            for ins in f.blocks[b].insts:
                if ins.op == "store.slot" and bce_slot_index(ins) == iv_slot:
                    if len(ins.uses) < 1:
                        return False
                    v: int = ins.uses[0]
                    if v < 0 or v >= nv or ndefs[v] != 1:
                        return False
                    d: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, v)
                    if d.op != "bin.add" or len(d.uses) < 2:
                        return False
                    ok2: bool = False
                    if bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, d.uses[0], iv_slot):
                        if bce_is_const(f, def_blk, def_pos, ndefs, nv, d.uses[1], 1):
                            ok2 = True
                    if bce_is_const(f, def_blk, def_pos, ndefs, nv, d.uses[0], 1):
                        if bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, d.uses[1], iv_slot):
                            ok2 = True
                    if not ok2:
                        return False
        b += 1
    return True


def bce_buf_guard_ok(f: IRFunc, pred: list[list[int]], dom: list[list[int]], in_loop: list[int],
                     h: int, iv_slot: int, bound_v: int) -> bool:
    # Walk outside-loop entry predecessors (through bptr.* trampolines) back to a
    # single dominating cmp.lt(iv_slot, bound_v) guard whose true edge enters h.
    nb: int = len(f.blocks)
    seen: list[int] = ir_zero_list(nb)
    work: list[int] = []
    for p in pred[h]:
        if in_loop[p] == 0:
            work.append(p)
            seen[p] = 1
    if not work:
        return False
    while work:
        cur: int = work.pop()
        lbl: str = f.blocks[cur].name
        if lbl in ("bptr.chk", "bptr.mg", "bptr.ek", "bptr.ok"):
            if not pred[cur]:
                return False
            for p2 in pred[cur]:
                if seen[p2] == 0:
                    seen[p2] = 1
                    work.append(p2)
            continue
        insts: list[IRInst] = f.blocks[cur].insts
        if len(insts) < 2:
            return False
        br: IRInst = insts[len(insts) - 1]
        cmp: IRInst = insts[len(insts) - 2]
        if br.op != "branch" or len(br.uses) < 1 or cmp.op != "cmp.lt" or cmp.dst != br.uses[0]:
            return False
        if len(cmp.uses) < 2 or cmp.uses[1] != bound_v:
            return False
        # Guard must compare load.slot iv_slot < bound_v and branch true to a bptr/h block.
        iv_ok: bool = False
        for g_ins in insts:
            if g_ins.op == "load.slot" and g_ins.dst == cmp.uses[0] and bce_slot_index(g_ins) == iv_slot:
                iv_ok = True
                break
        if not iv_ok or not ir_dominates(dom, cur, h):
            return False
        tb: list[int] = ir_inst_bb_targets(br)
        t_lbl: str = f.blocks[tb[0]].name if tb[0] >= 0 and tb[0] < nb else ""
        if tb[0] != h and t_lbl not in ("bptr.chk", "bptr.mg", "bptr.ek", "bptr.ok"):
            return False
    return True


def bce_buffer_h_function(f: IRFunc, stats: OptStats) -> int:
    # Promote hoisted pa_buffer_{get,set}_{f64,i64}_h calls to branchless _u when
    # 0 <= iv < pa_buffer_len(buf) and buf is guaranteed from pa_buffer_new(_, kind).
    nb: int = len(f.blocks)
    if nb < 3 or ir_func_has_handlers(f) == 1:
        return 0
    has_h: bool = False
    for blk in f.blocks:
        for ins in blk.insts:
            if ins.op == "call.rt":
                nm: str = bce_rt_name(ins)
                if nm == "pa_buffer_release_data":
                    return 0
                if bce_buf_u_name(nm) != "":
                    has_h = True
    if not has_h:
        return 0
    (succ, pred, reach) = ir_normal_cfg(f, BCE_NORETURN_RT)
    dom: list[list[int]] = ir_dominators(pred, reach)
    nv: int = ir_func_vreg_count(f)
    ns: int = len(f.slot_tys)
    def_blk: list[int] = ir_minus_list(nv)
    def_pos: list[int] = ir_minus_list(nv)
    ndefs: list[int] = ir_zero_list(nv)
    slot_addr: list[int] = ir_zero_list(ns)
    b: int = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        k: int = 0
        while k < len(insts):
            ins = insts[k]
            if ins.dst >= 0 and ins.dst < nv:
                ndefs[ins.dst] += 1
                def_blk[ins.dst] = b
                def_pos[ins.dst] = k
            if ins.op == "slot.addr":
                s0: int = bce_slot_index(ins)
                if s0 >= 0 and s0 < ns:
                    slot_addr[s0] = 1
            k += 1
        b += 1
    removed: int = 0
    loops: int = 0
    h: int = 0
    while h < nb:
        # Require a single dominating back-edge latch.
        back: int = -1
        for p in pred[h]:
            if ir_dominates(dom, h, p):
                if back >= 0:
                    back = -1
                    break
                back = p
        if back < 0:
            h += 1
            continue
        in_loop: list[int] = ir_zero_list(nb)
        ir_add_latch(pred, h, back, in_loop)
        # Try rotated shape (back ends in cmp.lt) first, then unrotated header (h ends in cmp.lt).
        test_blk: int = -1
        body_blk: int = -1
        rotated: int = 0
        for cand in (back, h):
            ci: list[IRInst] = f.blocks[cand].insts
            if len(ci) >= 2 and ci[len(ci) - 1].op == "branch" and ci[len(ci) - 2].op == "cmp.lt":
                if ci[len(ci) - 2].dst == ci[len(ci) - 1].uses[0] and len(ci[len(ci) - 2].uses) >= 2:
                    tb: list[int] = ir_inst_bb_targets(ci[len(ci) - 1])
                    if cand == back and tb[0] == h:
                        test_blk = back
                        body_blk = h
                        rotated = 1
                        break
                    if cand == h and tb[0] != h and in_loop[tb[0]] == 1 and len(pred[tb[0]]) == 1 and pred[tb[0]][0] == h:
                        test_blk = h
                        body_blk = tb[0]
                        rotated = 0
                        break
        if test_blk < 0:
            h += 1
            continue
        ti: list[IRInst] = f.blocks[test_blk].insts
        cmp: IRInst = ti[len(ti) - 2]
        iv_slot: int = -1
        bound_v: int = cmp.uses[1]
        for t_ins in ti:
            if t_ins.op == "load.slot" and t_ins.dst == cmp.uses[0]:
                iv_slot = bce_slot_index(t_ins)
                break
        if iv_slot < 0 or bound_v < 0 or bound_v >= nv or ndefs[bound_v] != 1:
            h += 1
            continue
        if in_loop[def_blk[bound_v]] == 1 or not ir_dominates(dom, def_blk[bound_v], h):
            h += 1
            continue
        if rotated == 1 and not bce_buf_guard_ok(f, pred, dom, in_loop, h, iv_slot, bound_v):
            h += 1
            continue
        stores_loop: list[int] = ir_zero_list(ns)
        stores_out: list[int] = ir_zero_list(ns)
        store_out_block: list[int] = ir_minus_list(ns)
        store_out_val: list[int] = ir_minus_list(ns)
        b = 0
        while b < nb:
            for ins in f.blocks[b].insts:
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
            b += 1
        if not bce_buf_iv_ok(f, def_blk, def_pos, ndefs, nv, ns, slot_addr, stores_loop,
                             stores_out, store_out_block, store_out_val, dom, in_loop, h, iv_slot):
            h += 1
            continue
        base_slot: int = bce_buf_trace_len(f, def_blk, def_pos, ndefs, nv, ns, slot_addr,
                                           stores_loop, stores_out, store_out_block,
                                           store_out_val, dom, in_loop, h, iv_slot, bound_v)
        if base_slot < 0:
            h += 1
            continue
        (base_sblk, base_sval) = bce_buf_reaching_store(f, pred, dom, in_loop, h, base_slot)
        if base_sblk < 0:
            h += 1
            continue
        buf_kind: int = bce_buf_new_kind(f, def_blk, def_pos, ndefs, nv, base_sval)
        if buf_kind != 0 and buf_kind != 1:
            h += 1
            continue
        if rotated == 0:
            iv_stored: bool = False
            for chk_b in (h, body_blk):
                for ins in f.blocks[chk_b].insts:
                    if ins.op == "store.slot" and bce_slot_index(ins) == iv_slot:
                        iv_stored = True
            if iv_stored:
                h += 1
                continue
        changed_here: int = 0
        bi2: list[IRInst] = f.blocks[body_blk].insts
        k = 0
        while k < len(bi2):
            ins = bi2[k]
            if rotated == 1 and ins.op == "store.slot" and bce_slot_index(ins) == iv_slot:
                break
            if ins.op == "call.rt":
                nm = bce_rt_name(ins)
                unm: str = bce_buf_u_name(nm)
                wk: int = bce_buf_want_kind(nm)
                is_set: int = 1 if (nm == "pa_buffer_set_f64_h" or nm == "pa_buffer_set_i64_h") else 0
                want_len: int = 5 if is_set == 1 else 4
                if unm != "" and wk == buf_kind and len(ins.uses) == want_len:
                    bv: int = ins.uses[0]
                    iv: int = ins.uses[1]
                    dv: int = ins.uses[3 if is_set == 1 else 2]
                    if (bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, bv, base_slot) and
                            bce_is_slot_load(f, def_blk, def_pos, ndefs, nv, iv, iv_slot) and
                            (def_blk[iv] == body_blk or def_blk[iv] == h) and
                            dv >= 0 and dv < nv and ndefs[dv] == 1):
                        di: IRInst = bce_def_ins(f, def_blk, def_pos, ndefs, nv, dv)
                        if di.op == "load.slot":
                            ds: int = bce_slot_index(di)
                            if bce_buf_data_slot_ok(f, def_blk, def_pos, ndefs, nv, ds, base_slot, slot_addr):
                                ins.operands.symbol = unm
                                ir_inst_rebuild(ins)
                                changed_here += 1
                                removed += 1
            k += 1
        if changed_here > 0:
            loops += 1
        h += 1
    if removed > 0:
        stats.bce[0] += removed
        stats.bce[1] += loops
    return removed
