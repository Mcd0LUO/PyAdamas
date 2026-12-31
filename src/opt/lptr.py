# Loop-invariant list data-pointer caching into dedicated int cache slots.
# For natural loops whose unchecked int/bool accesses on a heap slot are all
# rewritable, caches base+16 in the preheader and reloads after non-inert calls.

LPTR_CALL_OPS: list[str] = ["call", "call.rt", "call.direct", "vcall", "vcall.static", "super.vcall", "setjmp"]

# Op-only terminator set; excludes noreturn call.rt.
LPTR_TERM_OPS: list[str] = ["jump", "branch", "return", "gen.yield", "gen.await",
                            "gen.rethrow", "gen.done"]

LPTR_MAX_PER_LOOP: int = 3
LPTR_MAX_CACHES: int = 4


def lptr_is_call(op: str) -> int:
    return ir_op_in(LPTR_CALL_OPS, op)


def lptr_is_terminator(ins: IRInst) -> int:
    return ir_op_in(LPTR_TERM_OPS, ins.op)


# Excludes fixed-width integers.
def lptr_scalar_int(t: str) -> bool:
    if t in ("int", "bool"):
        return True
    return False


# Only shape-inert direct calls preserve the cached list data pointer.
def lptr_call_inert(ins: IRInst, inert: list[int]) -> int:
    if ins.op != "call.direct":
        return 0
    idx: int = bce_direct_idx(ins)
    if idx < 0 or idx >= len(inert):
        return 0
    return inert[idx]


def lptr_slot_of(ins: IRInst) -> int:
    return bce_slot_index(ins)




def lptr_alloc(nv: list[int]) -> int:
    v: int = nv[0]
    nv[0] = v + 1
    return v


def lptr_set_base(ins: IRInst, tv: int) -> None:
    if len(ins.uses) < 2:
        raise ValueError("list_data_ptr: bad index op: " + ins.args)
    ins.uses[0] = tv
    ir_inst_rebuild(ins)


# This specialization uses only the first latch and orders loops by body size.
def lptr_find_loops(succ: list[list[int]], pred: list[list[int]], reach: list[int],
                    dom: list[list[int]], nb: int) -> list[list[int]]:
    loops: list[list[int]] = []
    seen: list[int] = ir_zero_list(nb)
    n: int = 0
    while n < nb:
        if reach[n] == 1:
            k: int = 0
            while k < len(succ[n]):
                h: int = succ[n][k]
                if ir_dominates(dom, h, n):
                    if seen[h] == 0:
                        seen[h] = 1
                        body: list[int] = ir_zero_list(nb)
                        ir_add_latch(pred, h, n, body)
                        entry: list[int] = [h]
                        b: int = 0
                        while b < nb:
                            entry.append(body[b])
                            b += 1
                        loops.append(entry)
                k += 1
        n += 1
    # Sort by ascending body size, then header block index.
    i: int = 1
    while i < len(loops):
        j: int = i
        while j > 0:
            ea: list[int] = loops[j - 1]
            eb: list[int] = loops[j]
            ca: int = 0
            cb: int = 0
            q: int = 1
            while q < len(ea):
                ca += ea[q]
                q += 1
            q = 1
            while q < len(eb):
                cb += eb[q]
                q += 1
            swap: bool = False
            if ca > cb:
                swap = True
            elif ca == cb and ea[0] > eb[0]:
                swap = True
            if not swap:
                break
            loops[j - 1] = eb
            loops[j] = ea
            j -= 1
        i += 1
    return loops


# Returns [changed, n_slots, n_access]; updates handled and budget in place.
def lptr_loop(f: IRFunc, entry: list[int], addr_taken: list[int], def_cnt: list[int],
              nv0: int, inert: list[int], handled: list[int], budget: list[int]) -> list[int]:
    h: int = entry[0]
    nb: int = len(f.blocks)
    ns: int = len(f.slot_tys)
    # Require a single external predecessor as the unique preheader.
    pre: int = -1
    n_out: int = 0
    b: int = 0
    while b < nb:
        if entry[1 + b] == 0 and len(f.blocks[b].insts) > 0:
            last: IRInst = f.blocks[b].insts[len(f.blocks[b].insts) - 1]
            to_h: bool = False
            if last.op == "jump":
                if ir_inst_bb_targets(last)[0] == h:
                    to_h = True
            elif last.op == "branch":
                tg: list[int] = ir_inst_bb_targets(last)
                if tg[0] == h or tg[1] == h:
                    to_h = True
            if to_h:
                pre = b
                n_out += 1
        b += 1
    if pre < 0 or n_out != 1:
        return [0, 0, 0]
    vreg_slot: list[int] = ir_minus_list(nv0)
    b = 0
    while b < nb:
        if entry[1 + b] == 1:
            insts: list[IRInst] = f.blocks[b].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                if ins.op == "load.slot" and ins.dst >= 0:
                    dv: int = ins.dst
                    single_def: bool = True
                    if dv < nv0 and def_cnt[dv] != 1:
                        single_def = False
                    if single_def:
                        sidx: int = lptr_slot_of(ins)
                        if sidx >= 0 and sidx < ns:
                            if bce_ty_heap(f.slot_tys[sidx]) == 1 and f.slot_tys[sidx].find("|") < 0 and f.slot_tys[sidx].find("None") < 0:
                                if sidx >= len(addr_taken) or addr_taken[sidx] == 0:
                                    while len(vreg_slot) <= dv:
                                        vreg_slot.append(-1)
                                    vreg_slot[dv] = sidx
                ii += 1
        b += 1
    if not vreg_slot:
        return [0, 0, 0]
    slot_written: list[int] = ir_zero_list(ns)
    call_blocks: list[int] = []
    n_calls: int = 0
    b = 0
    while b < nb:
        if entry[1 + b] == 1:
            has_call: bool = False
            insts = f.blocks[b].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                if ins.op == "store.slot":
                    sidx = lptr_slot_of(ins)
                    if sidx >= 0 and sidx < ns:
                        slot_written[sidx] = 1
                elif lptr_is_call(ins.op) == 1:
                    if lptr_call_inert(ins, inert) == 0:
                        has_call = True
                        n_calls += 1
                ii += 1
            if has_call:
                call_blocks.append(b)
        b += 1
    vreg_tys: list[str] = bce_vreg_tys(f)
    rewrites: list[list[int]] = []
    b = 0
    while b < nb:
        rewrites.append([])
        b += 1
    cand_cnt: list[int] = ir_zero_list(ns)
    b = 0
    while b < nb:
        if entry[1 + b] == 1:
            insts = f.blocks[b].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                if ins.op == "index.get.unchecked" or ins.op == "index.set.unchecked":
                    base_ok: bool = False
                    s: int = -1
                    if len(ins.uses) > 0 and ins.uses[0] >= 0:
                        base: int = ins.uses[0]
                        if base < len(vreg_slot):
                            s = vreg_slot[base]
                            if s >= 0:
                                base_ok = True
                    if base_ok and slot_written[s] == 0:
                        ok: bool = False
                        if ins.op == "index.get.unchecked":
                            if lptr_scalar_int(ins.typ):
                                ok = True
                        else:
                            # Rewrite stores only when value is proven scalar int/bool.
                            if len(ins.uses) >= 3:
                                vv: int = ins.uses[2]
                                vty: str = ""
                                if vv >= 0 and vv < len(vreg_tys):
                                    vty = vreg_tys[vv]
                                if lptr_scalar_int(vty):
                                    ok = True
                        if ok:
                            rewrites[b].append(ii)
                            rewrites[b].append(s)
                            cand_cnt[s] += 1
                ii += 1
        b += 1
    cands: list[int] = []
    s = 0
    while s < ns:
        if cand_cnt[s] >= 2 and cand_cnt[s] >= n_calls + 1:
            if s >= len(handled) or handled[s] == 0:
                cands.append(s)
        s += 1
    if not cands:
        return [0, 0, 0]
    # Prefer slots with more accesses, breaking ties by slot index.
    i = 1
    while i < len(cands):
        j = i
        while j > 0:
            sa: int = cand_cnt[cands[j - 1]]
            sb: int = cand_cnt[cands[j]]
            sw: bool = False
            if sa < sb:
                sw = True
            elif sa == sb and cands[j - 1] > cands[j]:
                sw = True
            if not sw:
                break
            tmp: int = cands[j - 1]
            cands[j - 1] = cands[j]
            cands[j] = tmp
            j -= 1
        i += 1
    while len(cands) > LPTR_MAX_PER_LOOP:
        cands.pop()
    while len(cands) > budget[0]:
        cands.pop()
    if not cands:
        return [0, 0, 0]
    budget[0] = budget[0] - len(cands)
    t_of: list[int] = ir_minus_list(ns)
    k: int = 0
    while k < len(cands):
        t: int = len(f.slot_tys)
        f.slot_tys.append("int")
        t_of[cands[k]] = t
        k += 1
    b = 0
    while b < nb:
        keep: list[int] = []
        rw: list[int] = rewrites[b]
        q: int = 0
        while q < len(rw):
            if t_of[rw[q + 1]] >= 0:
                keep.append(rw[q])
                keep.append(rw[q + 1])
            q += 2
        rewrites[b] = keep
        b += 1
    nv: list[int] = [ir_func_vreg_count(f)]
    b = 0
    while b < nb:
        rw = rewrites[b]
        if len(rw) > 0:
            insts = f.blocks[b].insts
            nin: list[IRInst] = []
            ri: int = 0
            ii = 0
            while ii < len(insts):
                if ri < len(rw) and rw[ri] == ii:
                    t = t_of[rw[ri + 1]]
                    tv: int = lptr_alloc(nv)
                    nin.append(ir_make("load.slot", tv, "int", [], t, 0))
                    op: IRInst = insts[ii]
                    lptr_set_base(op, tv)
                    nin.append(op)
                    ri += 2
                else:
                    nin.append(insts[ii])
                ii += 1
            f.blocks[b].insts = nin
        b += 1
    # Initialize cache slots with field.get base+16 before the preheader terminator.
    add: list[IRInst] = []
    k = 0
    while k < len(cands):
        s = cands[k]
        p: int = lptr_alloc(nv)
        add.append(ir_make("load.slot", p, f.slot_tys[s], [], s, 0))
        d: int = lptr_alloc(nv)
        add.append(ir_make("field.get", d, "int", [p], 16, 0))
        add.append(ir_make("store.slot", -1, "", [d], t_of[s], 0))
        k += 1
    if add:
        pre_insts: list[IRInst] = f.blocks[pre].insts
        last_inst: IRInst = pre_insts.pop()
        k = 0
        while k < len(add):
            pre_insts.append(add[k])
            k += 1
        pre_insts.append(last_inst)
    # Reload cache slots after every non-inert non-terminating call.
    cbi: int = 0
    while cbi < len(call_blocks):
        cb: int = call_blocks[cbi]
        src: list[IRInst] = f.blocks[cb].insts
        nin = []
        ii = 0
        while ii < len(src):
            ins = src[ii]
            nin.append(ins)
            if lptr_is_call(ins.op) == 1 and lptr_is_terminator(ins) == 0:
                if lptr_call_inert(ins, inert) == 0:
                    k = 0
                    while k < len(cands):
                        s = cands[k]
                        p = lptr_alloc(nv)
                        nin.append(ir_make("load.slot", p, f.slot_tys[s], [], s, 0))
                        d = lptr_alloc(nv)
                        nin.append(ir_make("field.get", d, "int", [p], 16, 0))
                        nin.append(ir_make("store.slot", -1, "", [d], t_of[s], 0))
                        k += 1
            ii += 1
        f.blocks[cb].insts = nin
        cbi += 1
    k = 0
    while k < len(cands):
        s = cands[k]
        if s < len(handled):
            handled[s] = 1
        k += 1
    n_access: int = 0
    k = 0
    while k < len(cands):
        n_access += cand_cnt[cands[k]]
        k += 1
    return [1, len(cands), n_access]


def lptr_function(f: IRFunc, analyses: FunctionAnalyses, inert: list[int]) -> list[int]:
    if ir_func_has_handlers(f) == 1:
        return [0, 0, 0]
    if rot_is_generator(f):
        return [0, 0, 0]
    nb0: int = len(f.blocks)
    ns0: int = len(f.slot_tys)
    if nb0 < 3 or ns0 <= 0:
        return [0, 0, 0]
    addr_taken: list[int] = ir_zero_list(ns0)
    b: int = 0
    while b < nb0:
        insts: list[IRInst] = f.blocks[b].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "slot.addr":
                sidx: int = lptr_slot_of(ins)
                if sidx >= 0 and sidx < ns0:
                    addr_taken[sidx] = 1
            ii += 1
        b += 1
    flow: FlowFacts = analyses.normal()
    loops: list[list[int]] = lptr_find_loops(flow.succ, flow.pred, flow.reach, flow.dominators(), nb0)
    if not loops:
        return [0, 0, 0]
    handled: list[int] = ir_zero_list(ns0)
    nv0: int = ir_func_vreg_count(f)
    def_cnt: list[int] = ir_zero_list(nv0)
    b = 0
    while b < nb0:
        insts = f.blocks[b].insts
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            if ins.dst >= 0 and ins.dst < nv0:
                def_cnt[ins.dst] += 1
            ii += 1
        b += 1
    budget: list[int] = [LPTR_MAX_CACHES]
    any: int = 0
    nslots: int = 0
    nloops: int = 0
    li: int = 0
    while li < len(loops):
        r: list[int] = lptr_loop(f, loops[li], addr_taken, def_cnt, nv0, inert,
                                 handled, budget)
        if r[0] == 1:
            any = 1
            nslots += r[1]
            nloops += 1
        li += 1
    return [any, nslots, nloops]


def opt_pass_list_data_ptr(m: IRModule) -> list[int]:
    """Cache raw data pointers for shape-inert lists across loop bodies in ``m``.

    Mutates ``m`` in place and updates ``m.stats.lptr``. Returns
    ``[slots, loops, 0, changed_funcs]``; does not introduce RC operations.
    """
    inert: list[int] = bce_shape_inert(m)
    slots: int = 0
    loops: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = lptr_function(m.funcs[fi], ir_function_analyses(m, fi), inert)
        slots += r[1]
        loops += r[2]
        if r[0] == 1:
            changed_funcs += 1
        fi += 1
    m.stats.list_ptr[0] += slots
    m.stats.list_ptr[1] += loops
    m.stats.list_ptr[2] += changed_funcs
    return [slots, loops, 0, changed_funcs]


def opt_lptr_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_list_data_ptr(m)
    return ir_emit_text(m)


def opt_lptr_report(stats: OptStats) -> str:
    return ("opt=list_data_ptr cached_slots=" + str(stats.list_ptr[0]) +
            " loops=" + str(stats.list_ptr[1]) +
            " changed_funcs=" + str(stats.list_ptr[2]))
