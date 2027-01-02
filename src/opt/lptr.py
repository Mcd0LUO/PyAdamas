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


# Merge all natural-loop latches sharing header h and order loops by body size.
def lptr_find_loops(succ: list[list[int]], pred: list[list[int]], reach: list[int],
                    dom: list[list[int]], nb: int) -> list[list[int]]:
    loops: list[list[int]] = []
    hdr_idx: list[int] = ir_minus_list(nb)
    n: int = 0
    while n < nb:
        if reach[n] == 1:
            k: int = 0
            while k < len(succ[n]):
                h: int = succ[n][k]
                if ir_dominates(dom, h, n):
                    hi: int = hdr_idx[h]
                    if hi < 0:
                        ent: list[int] = ir_zero_list(nb + 1)
                        ent[0] = h
                        hdr_idx[h] = len(loops)
                        loops.append(ent)
                    else:
                        ent = loops[hi]
                    body: list[int] = ir_zero_list(nb)
                    ir_add_latch(pred, h, n, body)
                    b: int = 0
                    while b < nb:
                        if body[b] == 1:
                            ent[1 + b] = 1
                        b += 1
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
              nv0: int, inert: list[int], handled: list[list[int]], budget: list[int]) -> list[int]:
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
            if not bptr_is_handled(handled, s, h):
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
            hbi: int = 0
            while hbi < nb:
                if entry[1 + hbi] == 1:
                    handled[s].append(hbi)
                hbi += 1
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
    handled: list[list[int]] = []
    hi0: int = 0
    while hi0 < ns0:
        handled.append([])
        hi0 += 1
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
    li: int = len(loops) - 1
    while li >= 0:
        r: list[int] = lptr_loop(f, loops[li], addr_taken, def_cnt, nv0, inert,
                                 handled, budget)
        if r[0] == 1:
            any = 1
            nslots += r[1]
            nloops += 1
        li -= 1
    return [any, nslots, nloops]


# Hoist loop-invariant PaBuffer and bytes (data, len) into int cache slots.
# Failed header guards store len=0 so the unsigned bounds check falls back safely.
BPTR_MAX_PER_LOOP: int = 4
BPTR_MAX_CACHES: int = 8
BPTR_MAGIC: int = 0x4255464600000001


def bptr_slot_kind(t: str) -> int:
    # 0=buffer[float], 1=buffer[int], 2=bytes, -1=unsupported.
    return idx_bptr_kind(t)


def bptr_is_handled(handled: list[list[int]], s: int, h: int) -> bool:
    if s >= len(handled):
        return False
    blks: list[int] = handled[s]
    bi: int = 0
    while bi < len(blks):
        if blks[bi] == h:
            return True
        bi += 1
    return False


def bptr_match_rt(nm: str, sk: int) -> str:
    if sk == 0:
        if nm == "pa_buffer_get_f64":
            return "pa_buffer_get_f64_h"
        if nm == "pa_buffer_set_f64":
            return "pa_buffer_set_f64_h"
    elif sk == 1:
        if nm == "pa_buffer_get_i64":
            return "pa_buffer_get_i64_h"
        if nm == "pa_buffer_set_i64":
            return "pa_buffer_set_i64_h"
    elif sk == 2:
        if nm == "pa_bytes_at":
            return "pa_bytes_at_h"
    return ""


def bptr_loop(f: IRFunc, entry: list[int], addr_taken: list[int], def_cnt: list[int],
              nv0: int, handled: list[list[int]], budget: list[int]) -> list[int]:
    h: int = entry[0]
    nb: int = len(f.blocks)
    nb0: int = len(entry) - 1
    ns: int = len(f.slot_tys)
    pre: int = -1
    n_out: int = 0
    b: int = 0
    while b < nb:
        in_b: int = entry[1 + b] if b < nb0 else 0
        if in_b == 0 and len(f.blocks[b].insts) > 0:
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
    # Track single-def load.slot vregs inside the loop body for buffer/bytes slots.
    vreg_slot: list[int] = ir_minus_list(nv0)
    b = 0
    while b < nb0:
        if entry[1 + b] == 1:
            for ins in f.blocks[b].insts:
                if ins.op == "load.slot" and ins.dst >= 0 and ins.dst < nv0 and def_cnt[ins.dst] == 1:
                    sidx: int = lptr_slot_of(ins)
                    if sidx >= 0 and sidx < ns and bptr_slot_kind(f.slot_tys[sidx]) >= 0:
                        if sidx >= len(addr_taken) or addr_taken[sidx] == 0:
                            vreg_slot[ins.dst] = sidx
        b += 1
    slot_written: list[int] = ir_zero_list(ns)
    b = 0
    while b < nb0:
        if entry[1 + b] == 1:
            for ins in f.blocks[b].insts:
                if ins.op == "store.slot":
                    sidx = lptr_slot_of(ins)
                    if sidx >= 0 and sidx < ns:
                        slot_written[sidx] = 1
        b += 1
    rewrites: list[list[int]] = []
    b = 0
    while b < nb0:
        rewrites.append([])
        b += 1
    cand_cnt: list[int] = ir_zero_list(ns)
    b = 0
    while b < nb0:
        if entry[1 + b] == 1:
            insts: list[IRInst] = f.blocks[b].insts
            ii: int = 0
            while ii < len(insts):
                ins = insts[ii]
                if ins.op == "call.rt" and len(ins.uses) >= 2:
                    bv: int = ins.uses[0]
                    if bv >= 0 and bv < nv0:
                        s: int = vreg_slot[bv]
                        if s >= 0 and slot_written[s] == 0 and not bptr_is_handled(handled, s, h):
                            sk: int = bptr_slot_kind(f.slot_tys[s])
                            if bptr_match_rt(bce_rt_name(ins), sk) != "":
                                rewrites[b].append(ii)
                                rewrites[b].append(s)
                                cand_cnt[s] += 1
                ii += 1
        b += 1
    cands: list[int] = []
    s = 0
    while s < ns:
        if cand_cnt[s] >= 1 and not bptr_is_handled(handled, s, h):
            cands.append(s)
        s += 1
    if not cands:
        return [0, 0, 0]
    i: int = 1
    while i < len(cands):
        j: int = i
        while j > 0:
            if cand_cnt[cands[j - 1]] < cand_cnt[cands[j]] or (cand_cnt[cands[j - 1]] == cand_cnt[cands[j]] and cands[j - 1] > cands[j]):
                tmp: int = cands[j - 1]
                cands[j - 1] = cands[j]
                cands[j] = tmp
                j -= 1
            else:
                break
        i += 1
    while len(cands) > BPTR_MAX_PER_LOOP:
        cands.pop()
    while len(cands) > budget[0]:
        cands.pop()
    if not cands:
        return [0, 0, 0]
    budget[0] = budget[0] - len(cands)
    d_of: list[int] = ir_minus_list(ns)
    l_of: list[int] = ir_minus_list(ns)
    k: int = 0
    while k < len(cands):
        s = cands[k]
        ds: int = len(f.slot_tys)
        f.slot_tys.append("int")
        ls: int = len(f.slot_tys)
        f.slot_tys.append("int")
        d_of[s] = ds
        l_of[s] = ls
        k += 1
    nv: list[int] = [ir_func_vreg_count(f)]
    n_access: int = 0
    b = 0
    while b < nb0:
        rw: list[int] = rewrites[b]
        if len(rw) > 0:
            insts = f.blocks[b].insts
            nin: list[IRInst] = []
            ri: int = 0
            ii = 0
            while ii < len(insts):
                if ri < len(rw) and rw[ri] == ii and d_of[rw[ri + 1]] >= 0:
                    s = rw[ri + 1]
                    sk = bptr_slot_kind(f.slot_tys[s])
                    op: IRInst = insts[ii]
                    dv: int = lptr_alloc(nv)
                    lv: int = lptr_alloc(nv)
                    nin.append(ir_make("load.slot", dv, "int", [], d_of[s], 0))
                    nin.append(ir_make("load.slot", lv, "int", [], l_of[s], 0))
                    op.operands.symbol = bptr_match_rt(bce_rt_name(op), sk)
                    op.uses.append(dv)
                    op.uses.append(lv)
                    ir_inst_rebuild(op)
                    nin.append(op)
                    n_access += 1
                    ri += 2
                else:
                    if ri < len(rw) and rw[ri] == ii:
                        ri += 2
                    nin.append(insts[ii])
                ii += 1
            f.blocks[b].insts = nin
        b += 1
    # Build guarded preheader trampoline chain: each slot sets data=0, len=0 first,
    # then validates null (+ magic and elem_kind for buffers) before loading fields.
    first_bi: int = len(f.blocks)
    k = 0
    while k < len(cands):
        s = cands[k]
        sk = bptr_slot_kind(f.slot_tys[s])
        ds = d_of[s]
        ls = l_of[s]
        is_last: bool = (k + 1 == len(cands))
        chk_bi: int = len(f.blocks)
        if sk == 2:
            ok_bi: int = chk_bi + 1
            next_bi: int = h if is_last else (chk_bi + 2)
            zv: int = lptr_alloc(nv)
            pv: int = lptr_alloc(nv)
            cv: int = lptr_alloc(nv)
            cinsts: list[IRInst] = [
                ir_make("const.int", zv, "int", [], 0, 0),
                ir_make("store.slot", -1, "", [zv], ds, 0),
                ir_make("store.slot", -1, "", [zv], ls, 0),
                ir_make("load.slot", pv, f.slot_tys[s], [], s, 0),
                ir_make("cmp.ne", cv, "bool", [pv, zv], -1, 0),
            ]
            br0: IRInst = IRInst()
            ir_set_branch(br0, cv, ok_bi, next_bi)
            cinsts.append(br0)
            f.blocks.append(IRBlock(chk_bi, "bptr.chk", cinsts))
            dv2: int = lptr_alloc(nv)
            lv2: int = lptr_alloc(nv)
            oinsts: list[IRInst] = [
                ir_make("field.get", dv2, "int", [pv], 24, 0),
                ir_make("field.get", lv2, "int", [pv], 8, 0),
                ir_make("store.slot", -1, "", [dv2], ds, 0),
                ir_make("store.slot", -1, "", [lv2], ls, 0),
                ir_make("jump", -1, "", [], next_bi, 0),
            ]
            f.blocks.append(IRBlock(ok_bi, "bptr.ok", oinsts))
        else:
            mg_bi: int = chk_bi + 1
            ek_bi: int = chk_bi + 2
            ok_bi = chk_bi + 3
            next_bi = h if is_last else (chk_bi + 4)
            zv = lptr_alloc(nv)
            pv = lptr_alloc(nv)
            cv = lptr_alloc(nv)
            cinsts = [
                ir_make("const.int", zv, "int", [], 0, 0),
                ir_make("store.slot", -1, "", [zv], ds, 0),
                ir_make("store.slot", -1, "", [zv], ls, 0),
                ir_make("load.slot", pv, f.slot_tys[s], [], s, 0),
                ir_make("cmp.ne", cv, "bool", [pv, zv], -1, 0),
            ]
            br0 = IRInst()
            ir_set_branch(br0, cv, mg_bi, next_bi)
            cinsts.append(br0)
            f.blocks.append(IRBlock(chk_bi, "bptr.chk", cinsts))
            mgv: int = lptr_alloc(nv)
            mcv: int = lptr_alloc(nv)
            cmv: int = lptr_alloc(nv)
            minsts: list[IRInst] = [
                ir_make("field.get", mgv, "int", [pv], 0, 0),
                ir_make("const.int", mcv, "int", [], BPTR_MAGIC, 0),
                ir_make("cmp.eq", cmv, "bool", [mgv, mcv], -1, 0),
            ]
            br1: IRInst = IRInst()
            ir_set_branch(br1, cmv, ek_bi, next_bi)
            minsts.append(br1)
            f.blocks.append(IRBlock(mg_bi, "bptr.mg", minsts))
            ekv: int = lptr_alloc(nv)
            ecv: int = lptr_alloc(nv)
            cev: int = lptr_alloc(nv)
            einsts: list[IRInst] = [
                ir_make("field.get", ekv, "int", [pv], 24, 0),
                ir_make("const.int", ecv, "int", [], sk, 0),
                ir_make("cmp.eq", cev, "bool", [ekv, ecv], -1, 0),
            ]
            br2: IRInst = IRInst()
            ir_set_branch(br2, cev, ok_bi, next_bi)
            einsts.append(br2)
            f.blocks.append(IRBlock(ek_bi, "bptr.ek", einsts))
            dv2 = lptr_alloc(nv)
            lv2 = lptr_alloc(nv)
            oinsts = [
                ir_make("field.get", dv2, "int", [pv], 8, 0),
                ir_make("field.get", lv2, "int", [pv], 16, 0),
                ir_make("store.slot", -1, "", [dv2], ds, 0),
                ir_make("store.slot", -1, "", [lv2], ls, 0),
                ir_make("jump", -1, "", [], next_bi, 0),
            ]
            f.blocks.append(IRBlock(ok_bi, "bptr.ok", oinsts))
        k += 1
    gp_retarget_block(f.blocks[pre], h, first_bi)
    k = 0
    while k < len(cands):
        s = cands[k]
        if s < len(handled):
            hbi: int = 0
            while hbi < nb0:
                if entry[1 + hbi] == 1:
                    handled[s].append(hbi)
                hbi += 1
        k += 1
    return [1, len(cands), n_access]


def bptr_function(f: IRFunc, analyses: FunctionAnalyses) -> list[int]:
    if ir_func_has_handlers(f) == 1 or rot_is_generator(f):
        return [0, 0, 0]
    nb0: int = len(f.blocks)
    ns0: int = len(f.slot_tys)
    if nb0 < 3 or ns0 <= 0:
        return [0, 0, 0]
    has_buf: bool = False
    for st0 in f.slot_tys:
        if bptr_slot_kind(st0) >= 0:
            has_buf = True
            break
    if not has_buf:
        return [0, 0, 0]
    addr_taken: list[int] = ir_zero_list(ns0)
    for blk in f.blocks:
        for ins in blk.insts:
            if ins.op == "slot.addr":
                sidx: int = lptr_slot_of(ins)
                if sidx >= 0 and sidx < ns0:
                    addr_taken[sidx] = 1
    flow: FlowFacts = analyses.normal()
    loops: list[list[int]] = lptr_find_loops(flow.succ, flow.pred, flow.reach, flow.dominators(), nb0)
    if not loops:
        return [0, 0, 0]
    # Walk outermost-first (descending body size) so nested loops share one hoist.
    # Track hoisted loop bodies per slot so nested loops share one hoist while sibling loops each hoist.
    handled: list[list[int]] = []
    hi0: int = 0
    while hi0 < ns0:
        handled.append([])
        hi0 += 1
    nv0: int = ir_func_vreg_count(f)
    def_cnt: list[int] = ir_zero_list(nv0)
    for blk in f.blocks:
        for ins in blk.insts:
            if ins.dst >= 0 and ins.dst < nv0:
                def_cnt[ins.dst] += 1
    budget: list[int] = [BPTR_MAX_CACHES]
    any_ch: int = 0
    nslots: int = 0
    nloops: int = 0
    li: int = len(loops) - 1
    while li >= 0:
        # Restrict loop entry bitmap to original block count nb0 (trampoline blocks are external).
        r: list[int] = bptr_loop(f, loops[li], addr_taken, def_cnt, nv0, handled, budget)
        if r[0] == 1:
            any_ch = 1
            nslots += r[1]
            nloops += 1
        li -= 1
    return [any_ch, nslots, nloops]


# Eliminate pa_bytes_slice(src, lo, hi, 1|None) stored in a local slot when every
# read is len() or bytes.count(sub, 0, INT64_MAX) in the same block (no escapes).
BSLC_INT64_MIN: int = -9223372036854775807 - 1
BSLC_INT64_MAX: int = 9223372036854775807


def bslc_is_rc_temp(ins: IRInst) -> bool:
    if ins.op != "call.rt" or len(ins.uses) != 1:
        return False
    return bce_rt_name(ins) in ("pa_rc_temp", "pa_rc_temp_take", "pa_rc_inc", "pa_rc_dec")


def bslc_emit_clamp_chain(f: IRFunc, nv: list[int], raw_v: int, slen_v: int,
                          out_slot: int, done_bi: int) -> int:
    # Normalize a single step=1 slice bound against slen and store into out_slot.
    # Handles INT64_MIN sentinel, negative wrap, and clamping to [0, slen].
    chk_min_bi: int = len(f.blocks)
    is_neg_bi: int = chk_min_bi + 1
    add_neg_bi: int = chk_min_bi + 2
    chk_hi_bi: int = chk_min_bi + 3
    set_zero_bi: int = chk_min_bi + 4
    set_slen_bi: int = chk_min_bi + 5
    mv: int = lptr_alloc(nv)
    zv: int = lptr_alloc(nv)
    cm: int = lptr_alloc(nv)
    c_insts: list[IRInst] = [
        ir_make("const.int", mv, "int", [], BSLC_INT64_MIN, 0),
        ir_make("const.int", zv, "int", [], 0, 0),
        ir_make("store.slot", -1, "", [raw_v], out_slot, 0),
        ir_make("cmp.eq", cm, "bool", [raw_v, mv], -1, 0),
    ]
    br_m: IRInst = IRInst()
    ir_set_branch(br_m, cm, set_zero_bi, is_neg_bi)
    c_insts.append(br_m)
    f.blocks.append(IRBlock(chk_min_bi, "bslc.min", c_insts))
    cn: int = lptr_alloc(nv)
    in_insts: list[IRInst] = [
        ir_make("cmp.lt", cn, "bool", [raw_v, zv], -1, 0),
    ]
    br_n: IRInst = IRInst()
    ir_set_branch(br_n, cn, add_neg_bi, chk_hi_bi)
    in_insts.append(br_n)
    f.blocks.append(IRBlock(is_neg_bi, "bslc.neg", in_insts))
    av: int = lptr_alloc(nv)
    c0: int = lptr_alloc(nv)
    an_insts: list[IRInst] = [
        ir_make("bin.add", av, "int", [raw_v, slen_v], -1, 0),
        ir_make("store.slot", -1, "", [av], out_slot, 0),
        ir_make("cmp.lt", c0, "bool", [av, zv], -1, 0),
    ]
    br_0: IRInst = IRInst()
    ir_set_branch(br_0, c0, set_zero_bi, done_bi)
    an_insts.append(br_0)
    f.blocks.append(IRBlock(add_neg_bi, "bslc.addn", an_insts))
    ch: int = lptr_alloc(nv)
    hi_insts: list[IRInst] = [
        ir_make("cmp.gt", ch, "bool", [raw_v, slen_v], -1, 0),
    ]
    br_h: IRInst = IRInst()
    ir_set_branch(br_h, ch, set_slen_bi, done_bi)
    hi_insts.append(br_h)
    f.blocks.append(IRBlock(chk_hi_bi, "bslc.hi", hi_insts))
    f.blocks.append(IRBlock(set_zero_bi, "bslc.z", [
        ir_make("store.slot", -1, "", [zv], out_slot, 0),
        ir_make("jump", -1, "", [], done_bi, 0),
    ]))
    f.blocks.append(IRBlock(set_slen_bi, "bslc.s", [
        ir_make("store.slot", -1, "", [slen_v], out_slot, 0),
        ir_make("jump", -1, "", [], done_bi, 0),
    ]))
    return chk_min_bi


def bslc_elide_function(f: IRFunc) -> int:
    if ir_func_has_handlers(f) == 1 or rot_is_generator(f):
        return 0
    ns: int = len(f.slot_tys)
    if ns <= 0 or len(f.blocks) == 0:
        return 0
    has_bytes: bool = False
    for ty in f.slot_tys:
        if ty == "bytes":
            has_bytes = True
            break
    if not has_bytes:
        return 0
    changed: int = 0
    guard: int = 0
    while guard < 16:
        guard += 1
        nb: int = len(f.blocks)
        cm: tuple[list[int], list[int]] = dh_bump_const_map(f)
        has_c: list[int] = cm[0]
        vals_c: list[int] = cm[1]
        addr_taken: list[int] = ir_zero_list(len(f.slot_tys))
        for blk in f.blocks:
            for ins in blk.insts:
                if ins.op == "slot.addr":
                    s0: int = lptr_slot_of(ins)
                    if s0 >= 0 and s0 < len(addr_taken):
                        addr_taken[s0] = 1
        did: bool = False
        bi: int = 0
        while bi < nb and not did:
            insts: list[IRInst] = f.blocks[bi].insts
            sl_i: int = 0
            while sl_i < len(insts):
                sl: IRInst = insts[sl_i]
                if not (sl.op == "call.rt" and bce_rt_name(sl) == "pa_bytes_slice" and len(sl.uses) == 4 and sl.dst >= 0):
                    sl_i += 1
                    continue
                if not dh_is_slice_step_one(has_c, vals_c, sl.uses[3]):
                    sl_i += 1
                    continue
                tok_v: int = sl.dst
                # Find matching store.slot s_tok in this block.
                st_i: int = -1
                drop: list[int] = [sl_i]
                tok_uses: list[int] = [sl_i]
                ok: bool = True
                p: int = sl_i + 1
                while p < len(insts):
                    x: IRInst = insts[p]
                    if x.op == "store.slot" and len(x.uses) == 1 and x.uses[0] == tok_v:
                        st_i = p
                        drop.append(p)
                        tok_uses.append(p)
                        break
                    if bslc_is_rc_temp(x) and x.uses[0] == tok_v:
                        drop.append(p)
                        tok_uses.append(p)
                    elif x.op == "load.slot":
                        pass
                    elif x.op == "const.int" or (x.op == "call.rt" and bce_rt_name(x) in ("pa_rc_mark", "pa_rc_cleanup")):
                        pass
                    else:
                        ok = False
                        break
                    p += 1
                if not ok or st_i < 0:
                    sl_i += 1
                    continue
                s_tok: int = lptr_slot_of(insts[st_i])
                if s_tok < 0 or s_tok >= len(f.slot_tys) or f.slot_tys[s_tok] != "bytes" or addr_taken[s_tok] != 0:
                    sl_i += 1
                    continue
                if not dh_only_used_by(f, tok_v, bi, tok_uses):
                    sl_i += 1
                    continue
                # Drop old-value load.slot s_tok + pa_rc_dec right around st_i.
                p = sl_i + 1
                while p < st_i:
                    x = insts[p]
                    if x.op == "load.slot" and lptr_slot_of(x) == s_tok:
                        if st_i + 1 < len(insts) and insts[st_i + 1].op == "call.rt" and bce_rt_name(insts[st_i + 1]) == "pa_rc_dec" and len(insts[st_i + 1].uses) == 1 and insts[st_i + 1].uses[0] == x.dst and dh_only_used_by(f, x.dst, bi, [p, st_i + 1]):
                            drop.append(p)
                            drop.append(st_i + 1)
                        else:
                            ok = False
                            break
                    p += 1
                if not ok:
                    sl_i += 1
                    continue
                # Collect len/count consumers of s_tok after st_i in this block.
                len_pos: list[int] = []
                cnt_pos: list[int] = []
                ld_pos: list[int] = []
                last_use: int = st_i
                p = st_i + 1
                while p < len(insts):
                    if dh_pos_in(drop, p) == 1:
                        p += 1
                        continue
                    x = insts[p]
                    if x.op == "load.slot" and lptr_slot_of(x) == s_tok and x.dst >= 0:
                        if p + 1 < len(insts) and insts[p + 1].op == "len" and len(insts[p + 1].uses) == 1 and insts[p + 1].uses[0] == x.dst and dh_only_used_by(f, x.dst, bi, [p, p + 1]):
                            ld_pos.append(p)
                            len_pos.append(p + 1)
                            last_use = p + 1
                            p += 2
                            continue
                        if (p + 1 < len(insts) and insts[p + 1].op == "call.rt" and
                                bce_rt_name(insts[p + 1]) == "pa_bytes_method" and
                                len(insts[p + 1].uses) == 5 and insts[p + 1].uses[0] == x.dst and
                                insts[p + 1].uses[1] >= 0 and insts[p + 1].uses[1] < len(has_c) and
                                has_c[insts[p + 1].uses[1]] == 1 and vals_c[insts[p + 1].uses[1]] == 16 and
                                insts[p + 1].uses[3] >= 0 and insts[p + 1].uses[3] < len(has_c) and
                                has_c[insts[p + 1].uses[3]] == 1 and vals_c[insts[p + 1].uses[3]] == 0 and
                                insts[p + 1].uses[4] >= 0 and insts[p + 1].uses[4] < len(has_c) and
                                has_c[insts[p + 1].uses[4]] == 1 and vals_c[insts[p + 1].uses[4]] == BSLC_INT64_MAX and
                                dh_only_used_by(f, x.dst, bi, [p, p + 1])):
                            ld_pos.append(p)
                            cnt_pos.append(p + 1)
                            last_use = p + 1
                            p += 2
                            continue
                        if (p + 2 < len(insts) and insts[p + 2].op == "call.rt" and
                                bce_rt_name(insts[p + 2]) == "pa_bytes_method" and
                                len(insts[p + 2].uses) == 5 and insts[p + 2].uses[0] == x.dst and
                                insts[p + 2].uses[1] >= 0 and insts[p + 2].uses[1] < len(has_c) and
                                has_c[insts[p + 2].uses[1]] == 1 and vals_c[insts[p + 2].uses[1]] == 16 and
                                insts[p + 2].uses[3] >= 0 and insts[p + 2].uses[3] < len(has_c) and
                                has_c[insts[p + 2].uses[3]] == 1 and vals_c[insts[p + 2].uses[3]] == 0 and
                                insts[p + 2].uses[4] >= 0 and insts[p + 2].uses[4] < len(has_c) and
                                has_c[insts[p + 2].uses[4]] == 1 and vals_c[insts[p + 2].uses[4]] == BSLC_INT64_MAX and
                                dh_only_used_by(f, x.dst, bi, [p, p + 2])):
                            ld_pos.append(p)
                            cnt_pos.append(p + 2)
                            last_use = p + 2
                            p += 1
                            continue
                    p += 1
                if len(len_pos) + len(cnt_pos) == 0:
                    sl_i += 1
                    continue
                # Ensure no intervening writes to slice inputs or unknown calls between st_i and last_use.
                prot_slots: set[int] = set()
                for pv_u in (sl.uses[0], sl.uses[1], sl.uses[2]):
                    ps_u: int = dh_slot_of(f, pv_u)
                    if ps_u >= 0:
                        prot_slots.add(ps_u)
                for cp_i in cnt_pos:
                    sub_u: int = insts[cp_i].uses[2]
                    ps_s: int = dh_slot_of(f, sub_u)
                    if ps_s >= 0:
                        prot_slots.add(ps_s)
                mid: int = st_i + 1
                while mid < last_use:
                    if dh_pos_in(drop, mid) == 0 and dh_pos_in(ld_pos, mid) == 0 and dh_pos_in(len_pos, mid) == 0 and dh_pos_in(cnt_pos, mid) == 0:
                        mx: IRInst = insts[mid]
                        if mx.op == "store.slot":
                            if lptr_slot_of(mx) in prot_slots:
                                ok = False
                                break
                        elif mx.op == "store.global" or mx.op == "slot.addr":
                            ok = False
                            break
                        elif mx.op.startswith("call") and not (mx.op == "call.rt" and bce_rt_name(mx) in ("pa_rc_mark", "pa_rc_cleanup", "pa_bytes_method")):
                            ok = False
                            break
                    mid += 1
                if not ok:
                    sl_i += 1
                    continue
                # Verify s_tok has no other non-zero stores and no non-pa_rc_dec loads anywhere.
                s_ok: bool = True
                bj: int = 0
                while bj < nb and s_ok:
                    bi2: list[IRInst] = f.blocks[bj].insts
                    j: int = 0
                    while j < len(bi2):
                        if bj == bi and (dh_pos_in(drop, j) == 1 or dh_pos_in(ld_pos, j) == 1):
                            j += 1
                            continue
                        y: IRInst = bi2[j]
                        if y.op == "store.slot" and lptr_slot_of(y) == s_tok:
                            if len(y.uses) != 1 or y.uses[0] < 0 or y.uses[0] >= len(has_c) or has_c[y.uses[0]] == 0 or vals_c[y.uses[0]] != 0:
                                s_ok = False
                                break
                        elif y.op == "load.slot" and lptr_slot_of(y) == s_tok:
                            if not (j + 1 < len(bi2) and bi2[j + 1].op == "call.rt" and bce_rt_name(bi2[j + 1]) == "pa_rc_dec" and len(bi2[j + 1].uses) == 1 and bi2[j + 1].uses[0] == y.dst and dh_only_used_by(f, y.dst, bj, [j, j + 1])):
                                s_ok = False
                                break
                        j += 1
                    bj += 1
                if not s_ok:
                    sl_i += 1
                    continue
                # Transform: split block bi right before sl_i, emit fast-path + exact clamp blocks.
                src_v: int = sl.uses[0]
                lo_v: int = sl.uses[1]
                hi_v: int = sl.uses[2]
                clo_s: int = len(f.slot_tys)
                f.slot_tys.append("int")
                chi_s: int = len(f.slot_tys)
                f.slot_tys.append("int")
                span_s: int = len(f.slot_tys)
                f.slot_tys.append("int")
                nv: list[int] = [ir_func_vreg_count(f)]
                head: list[IRInst] = insts[:sl_i]
                tail_src: list[IRInst] = insts[sl_i:]
                dmask: list[int] = ir_zero_list(len(insts))
                for di in drop:
                    dmask[di] = 1
                for di in ld_pos:
                    dmask[di] = 1
                rest: list[IRInst] = []
                k: int = 0
                while k < len(tail_src):
                    orig_i: int = sl_i + k
                    if dmask[orig_i] == 1:
                        k += 1
                        continue
                    cur_ins: IRInst = tail_src[k]
                    if dh_pos_in(len_pos, orig_i) == 1:
                        rest.append(ir_make("load.slot", cur_ins.dst, "int", [], span_s, cur_ins.line))
                    elif dh_pos_in(cnt_pos, orig_i) == 1:
                        lv_c: int = lptr_alloc(nv)
                        hv_c: int = lptr_alloc(nv)
                        rest.append(ir_make("load.slot", lv_c, "int", [], clo_s, cur_ins.line))
                        rest.append(ir_make("load.slot", hv_c, "int", [], chi_s, cur_ins.line))
                        cur_ins.uses[0] = src_v
                        cur_ins.uses[3] = lv_c
                        cur_ins.uses[4] = hv_c
                        ir_inst_rebuild(cur_ins)
                        rest.append(cur_ins)
                    else:
                        rest.append(cur_ins)
                    k += 1
                rest_bi: int = len(f.blocks)
                f.blocks.append(IRBlock(rest_bi, "bslc.rest", rest))
                fast_bi: int = len(f.blocks)
                sp_v: int = lptr_alloc(nv)
                f.blocks.append(IRBlock(fast_bi, "bslc.fast", [
                    ir_make("store.slot", -1, "", [lo_v], clo_s, 0),
                    ir_make("store.slot", -1, "", [hi_v], chi_s, 0),
                    ir_make("bin.sub", sp_v, "int", [hi_v, lo_v], -1, 0),
                    ir_make("store.slot", -1, "", [sp_v], span_s, 0),
                    ir_make("jump", -1, "", [], rest_bi, 0),
                ]))
                span_bi: int = len(f.blocks)
                lc_v: int = lptr_alloc(nv)
                hc_v: int = lptr_alloc(nv)
                df_v: int = lptr_alloc(nv)
                zv_f: int = lptr_alloc(nv)
                cp_v: int = lptr_alloc(nv)
                sp_z_bi: int = span_bi + 1
                f.blocks.append(IRBlock(span_bi, "bslc.span", [
                    ir_make("load.slot", lc_v, "int", [], clo_s, 0),
                    ir_make("load.slot", hc_v, "int", [], chi_s, 0),
                    ir_make("bin.sub", df_v, "int", [hc_v, lc_v], -1, 0),
                    ir_make("store.slot", -1, "", [df_v], span_s, 0),
                    ir_make("const.int", zv_f, "int", [], 0, 0),
                    ir_make("cmp.lt", cp_v, "bool", [df_v, zv_f], -1, 0),
                ]))
                br_sp: IRInst = IRInst()
                ir_set_branch(br_sp, cp_v, sp_z_bi, rest_bi)
                f.blocks[span_bi].insts.append(br_sp)
                f.blocks.append(IRBlock(sp_z_bi, "bslc.spz", [
                    ir_make("store.slot", -1, "", [zv_f], span_s, 0),
                    ir_make("jump", -1, "", [], rest_bi, 0),
                ]))
                slen_v: int = lptr_alloc(nv)
                chi_chk_bi: int = bslc_emit_clamp_chain(f, nv, hi_v, slen_v, chi_s, span_bi)
                clo_chk_bi: int = bslc_emit_clamp_chain(f, nv, lo_v, slen_v, clo_s, chi_chk_bi)
                # Fast-path guard in head: 0 <= lo <= hi <= slen.
                or_v: int = lptr_alloc(nv)
                z_h: int = lptr_alloc(nv)
                c_neg: int = lptr_alloc(nv)
                c_hi_s: int = lptr_alloc(nv)
                c_ord: int = lptr_alloc(nv)
                g1_bi: int = len(f.blocks)
                g2_bi: int = g1_bi + 1
                head.append(ir_make("len", slen_v, "int", [src_v], -1, 0))
                head.append(ir_make("const.int", z_h, "int", [], 0, 0))
                head.append(ir_make("bin.or", or_v, "int", [lo_v, hi_v], -1, 0))
                head.append(ir_make("cmp.lt", c_neg, "bool", [or_v, z_h], -1, 0))
                br_g0: IRInst = IRInst()
                ir_set_branch(br_g0, c_neg, clo_chk_bi, g1_bi)
                head.append(br_g0)
                f.blocks[bi].insts = head
                br_g1: IRInst = IRInst()
                ir_set_branch(br_g1, c_hi_s, clo_chk_bi, g2_bi)
                f.blocks.append(IRBlock(g1_bi, "bslc.g1", [
                    ir_make("cmp.gt", c_hi_s, "bool", [hi_v, slen_v], -1, 0),
                    br_g1,
                ]))
                br_g2: IRInst = IRInst()
                ir_set_branch(br_g2, c_ord, clo_chk_bi, fast_bi)
                f.blocks.append(IRBlock(g2_bi, "bslc.g2", [
                    ir_make("cmp.gt", c_ord, "bool", [lo_v, hi_v], -1, 0),
                    br_g2,
                ]))
                changed += 1
                did = True
                break
            bi += 1
        if not did:
            break
    return changed


def opt_pass_list_data_ptr(m: IRModule) -> list[int]:
    """Cache raw data pointers for shape-inert lists and buffers/bytes across loop bodies in ``m``.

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
        rb: list[int] = bptr_function(m.funcs[fi], ir_function_analyses(m, fi))
        rs: int = bslc_elide_function(m.funcs[fi])
        slots += r[1] + rb[1] + rs
        loops += r[2] + rb[2]
        if r[0] == 1 or rb[0] == 1 or rs > 0:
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
