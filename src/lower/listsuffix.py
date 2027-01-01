# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# -O2 post-lowering refinement: shrink unique-owner list suffix in place.
# Matches lower_copy_range_idiom's two-edge diamond:
#   %m = list.new{}  ; rest = [] (with optional rc_temp/rc_temp_take pair)
#   %old = load.slot d; store.slot d, %m; rc_dec(%old)
#   copy_range(dst, src, lo, hi, heap)
#   cmp.lt lo, hi; branch -> kfinal / end
#   kfinal: const 1; bin.sub hi, 1; store.slot k; jump end
#   end: load d; rc_inc; load s; store s; rc_dec; jump next (src = rest)
# Rewrites to: %rv = list.self_suffix(src, lo, hi); jump next.
# Dead kfinal/end blocks are left for later pruning.
# Fail-closed: exact diamond, unobservable k, unaliased owned non-param
# non-unknown lists, provable lo >= 0 and hi <= len(src).


NO_CONST: int = -1000000


def ls_slot(r: Rec) -> int:
    if r.op in ("load.slot", "store.slot", "slot.addr"):
        return rec_slot(r)
    return -1


def ls_operand(r: Rec, i: int) -> int:
    # i-th operand vreg (excluding dst), or -1 if out of range.
    ops: list[int] = borrow_operands(r)
    if i >= 0 and i < len(ops):
        return ops[i]
    return -1


def ls_loads(r: Rec, slot: int) -> bool:
    if r.op != "load.slot" or r.dst < 0:
        return False
    return ls_slot(r) == slot


def ls_unary_rt(r: Rec, name: str, v: int) -> bool:
    # Single argument vreg of call.rt name.
    if r.op != "call.rt":
        return False
    if borrow_rt_name(r) != name:
        return False
    a: list[int] = borrow_operands(r)
    if len(a) != 1 or a[0] != v:
        return False
    return True


def ls_bb_first(r: Rec) -> int:
    tg: list[int] = borrow_bb_targets(r)
    if len(tg) >= 1:
        return tg[0]
    return -1


def ls_bb_second(r: Rec) -> int:
    tg: list[int] = borrow_bb_targets(r)
    if len(tg) >= 2:
        return tg[1]
    return -1


def ls_def_const(f: IrFn, v: int) -> int:
    # Constant int value of first definition, or NO_CONST.
    if v < 0:
        return NO_CONST
    bi: int = 0
    while bi < len(f.blocks):
        ins: list[Rec] = f.blocks[bi].insts
        j: int = 0
        while j < len(ins):
            if ins[j].dst == v:
                if ins[j].op == "const.int":
                    return borrow_const_int(ins[j])
                return NO_CONST
            j += 1
        bi += 1
    return NO_CONST


def ls_list_kind(imports_ctx: PyImportContext, ty: str) -> int:
    # Unknown/missing element domain maps to 3 so it fails copy_range matching.
    if ty == "list":
        return 3
    et: str = container_elem_ty(imports_ctx, ty)
    if et == "":
        return 3
    if et == IR_FLOAT:
        return 4
    if is_heap(imports_ctx, et) == True:
        return 1
    return 0


def ls_local_list(imports_ctx: PyImportContext, f: IrFn, slot: int) -> bool:
    # Local list slot: non-param, owned, non-unknown.
    if slot < 0 or slot >= len(f.slot_ty):
        return False
    if ty_is_list_ty(f.slot_ty[slot]) != 1:
        return False
    p: int = 0
    while p < len(f.params):
        if f.params[p] == slot:
            return False
        p += 1
    if not slot_frame_owned(imports_ctx, f, slot):
        return False
    if slot < len(f.ownership.dynamic) and f.ownership.dynamic[slot] != 0:
        return False
    return True


class LsProof:
    # Snapshot of operand use counts and predecessors (tracks last use only).
    f: IrFn
    nv: int
    use_count: list[int]
    use_b: list[int]
    use_p: list[int]
    pred: list[list[int]]

    def __init__(self, f: IrFn) -> None:
        self.f = f
        self.nv = f.nv
        self.use_count = borrow_zero_list(f.nv)
        self.use_b = borrow_minus_list(f.nv)
        self.use_p = borrow_minus_list(f.nv)
        self.pred = []
        nb: int = len(f.blocks)
        b: int = 0
        while b < nb:
            e: list[int] = []
            self.pred.append(e)
            b += 1
        b = 0
        while b < nb:
            ins: list[Rec] = f.blocks[b].insts
            j: int = 0
            while j < len(ins):
                r: Rec = ins[j]
                ops: list[int] = borrow_operands(r)
                k: int = 0
                while k < len(ops):
                    u: int = ops[k]
                    if u >= 0 and u < self.nv:
                        self.use_count[u] += 1
                        self.use_b[u] = b
                        self.use_p[u] = j
                    k += 1
                if r.op == "branch":
                    tg: list[int] = borrow_bb_targets(r)
                    k = 0
                    while k < len(tg):
                        t: int = tg[k]
                        if t >= 0 and t < nb:
                            self.pred[t].append(b)
                        k += 1
                elif r.op == "jump":
                    tg2: list[int] = borrow_bb_targets(r)
                    if len(tg2) >= 1 and tg2[0] >= 0 and tg2[0] < nb:
                        self.pred[tg2[0]].append(b)
                j += 1
            b += 1


def ls_fresh(imports_ctx: PyImportContext, pr: LsProof, v: list[Rec], st: int, heap: int, empty: int) -> int:
    # Return MakeList position for store.slot d, %m, or -1 (empty=1 requires empty).
    if st < 2 or st + 1 >= len(v):
        return -1
    old: Rec = v[st - 1]
    dslot: int = ls_slot(v[st])
    if dslot < 0:
        return -1
    if not ls_loads(old, dslot):
        return -1
    if old.dst < 0 or old.dst >= pr.nv:
        return -1
    if pr.use_count[old.dst] != 1:
        return -1
    if not ls_unary_rt(v[st + 1], "pa_rc_dec", old.dst):
        return -1
    m: int = rec_value(v[st])
    mk: int = st - 2
    if mk >= 2 and ls_unary_rt(v[mk], "pa_rc_temp_take", m) and ls_unary_rt(v[mk - 1], "pa_rc_temp", m):
        mk -= 2
    mkrec: Rec = v[mk]
    if mkrec.op != "list.new" or mkrec.dst != m:
        return -1
    if ls_list_kind(imports_ctx, mkrec.typ) != heap:
        return -1
    if empty == 1 and len(borrow_operands(mkrec)) != 0:
        return -1
    if m < 0 or m >= pr.nv:
        return -1
    if pr.use_count[m] != st - mk - 1:
        return -1
    return mk


def ls_diamond(pr: LsProof, b: int, i: int, d: int, s: int, out: list[int]) -> bool:
    # Match only the exact kfinal -> end / end diamond.
    f: IrFn = pr.f
    v: list[Rec] = f.blocks[b].insts
    if i + 3 != len(v):
        return False
    cmp_i: Rec = v[i + 1]
    br: Rec = v[i + 2]
    cargs: list[int] = borrow_operands(v[i])
    if cmp_i.op != "cmp.lt":
        return False
    cops: list[int] = borrow_operands(cmp_i)
    if len(cops) != 2 or cops[0] != cargs[2] or cops[1] != cargs[3]:
        return False
    if br.op != "branch":
        return False
    bops: list[int] = borrow_operands(br)
    if len(bops) != 1 or bops[0] != cmp_i.dst:
        return False
    if cmp_i.dst < 0 or cmp_i.dst >= pr.nv or pr.use_count[cmp_i.dst] != 1:
        return False
    setb: int = ls_bb_first(br)
    endb: int = ls_bb_second(br)
    if setb <= 0 or endb <= 0 or setb == endb:
        return False
    if setb >= len(f.blocks) or endb >= len(f.blocks):
        return False
    if len(pr.pred[setb]) != 1 or len(pr.pred[endb]) != 2:
        return False
    a: list[Rec] = f.blocks[setb].insts
    if len(a) != 4:
        return False
    if a[0].op != "const.int" or borrow_const_int(a[0]) != 1:
        return False
    if a[1].op != "bin.sub":
        return False
    aops: list[int] = borrow_operands(a[1])
    if len(aops) != 2 or aops[0] != cargs[3] or aops[1] != a[0].dst:
        return False
    if a[2].op != "store.slot" or rec_value(a[2]) != a[1].dst:
        return False
    if a[3].op != "jump" or ls_bb_first(a[3]) != endb:
        return False
    if a[0].dst < 0 or pr.use_count[a[0].dst] != 1:
        return False
    if a[1].dst < 0 or pr.use_count[a[1].dst] != 1:
        return False
    k: int = ls_slot(a[2])
    if k < 0 or k >= len(f.slot_ty):
        return False
    if f.slot_ty[k] != IR_INT:
        return False
    t: list[Rec] = f.blocks[endb].insts
    if len(t) != 6:
        return False
    if not ls_loads(t[0], d):
        return False
    if t[0].dst < 0 or t[0].dst >= pr.nv or pr.use_count[t[0].dst] != 2:
        return False
    if not ls_unary_rt(t[1], "pa_rc_inc", t[0].dst):
        return False
    if not ls_loads(t[2], s):
        return False
    if t[2].dst < 0 or t[2].dst >= pr.nv or pr.use_count[t[2].dst] != 1:
        return False
    if t[3].op != "store.slot" or ls_slot(t[3]) != s or rec_value(t[3]) != t[0].dst:
        return False
    if not ls_unary_rt(t[4], "pa_rc_dec", t[2].dst):
        return False
    if t[5].op != "jump":
        return False
    out[0] = endb
    out[1] = k
    return True


def ls_lower_bound(pr: LsProof, b: int, lo_pos: int) -> bool:
    # lo is a non-negative constant or guarded by unique predecessor head > 0.
    f: IrFn = pr.f
    v: list[Rec] = f.blocks[b].insts
    lo: Rec = v[lo_pos]
    if lo.op == "const.int":
        return borrow_const_int(lo) >= 0
    if b <= 0 or lo.op != "load.slot":
        return False
    if len(pr.pred[b]) != 1:
        return False
    pb: int = pr.pred[b][0]
    if pb < 0 or pb >= len(f.blocks):
        return False
    p: list[Rec] = f.blocks[pb].insts
    if len(p) < 3:
        return False
    n: int = len(p)
    cmpr: Rec = p[n - 2]
    br: Rec = p[n - 1]
    if cmpr.op != "cmp.gt" and cmpr.op != "cmp.ge":
        return False
    cops: list[int] = borrow_operands(cmpr)
    if len(cops) != 2 or ls_def_const(f, cops[1]) != 0:
        return False
    if n >= 4 and p[n - 3].op == "const.int" and p[n - 3].dst == cops[1]:
        x: Rec = p[n - 4]
    else:
        x = p[n - 3]
    if not ls_loads(x, ls_slot(lo)):
        return False
    if x.typ != IR_INT:
        return False
    if cops[0] != x.dst:
        return False
    if br.op != "branch" or ls_bb_first(br) != b:
        return False
    bops: list[int] = borrow_operands(br)
    if len(bops) != 1 or bops[0] != cmpr.dst:
        return False
    slot: int = ls_slot(lo)
    j: int = 0
    while j < lo_pos:
        q: Rec = v[j]
        if q.op == "store.slot" and ls_slot(q) == slot:
            return False
        j += 1
    return True


def ls_upper_bound(pr: LsProof, b: int, pos: int, s: int) -> bool:
    # Walk incoming edges backward for n = len(src); reject if src is rebound.
    f: IrFn = pr.f
    v: list[Rec] = f.blocks[b].insts
    if pos < 0 or pos >= len(v):
        return False
    hi: Rec = v[pos]
    if hi.op != "load.slot":
        return False
    hslot: int = ls_slot(hi)
    if hslot < 0:
        return False
    nb: int = len(f.blocks)
    work: list[int] = [b]
    seen: list[int] = borrow_zero_list(nb)
    while work:
        cur: int = work.pop()
        if cur < 0 or cur >= nb:
            return False
        if seen[cur] != 0:
            continue
        seen[cur] = 1
        vv: list[Rec] = f.blocks[cur].insts
        start: int = len(vv)
        if cur == b:
            start = pos
        found: bool = False
        j: int = start - 1
        while j >= 0:
            r: Rec = vv[j]
            if r.op == "store.slot":
                if ls_slot(r) == s:
                    return False
                if ls_slot(r) == hslot:
                    if j < 2:
                        return False
                    if not ls_loads(vv[j - 2], s):
                        return False
                    if vv[j - 1].op != "len":
                        return False
                    lops: list[int] = borrow_operands(vv[j - 1])
                    if len(lops) != 1 or lops[0] != vv[j - 2].dst:
                        return False
                    if rec_value(vv[j]) != vv[j - 1].dst:
                        return False
                    found = True
                    break
            j -= 1
        if found:
            continue
        if cur == 0:
            return False
        if len(pr.pred[cur]) == 0:
            return False
        k: int = 0
        while k < len(pr.pred[cur]):
            work.append(pr.pred[cur][k])
            k += 1
    return True


def ls_safe(imports_ctx: PyImportContext, pr: LsProof, b: int, i: int, out: list[int]) -> bool:
    # Prove rewrite safety; outputs [mk, next] on success.
    f: IrFn = pr.f
    v: list[Rec] = f.blocks[b].insts
    if i < 7 or i >= len(v):
        return False
    cargs: list[int] = borrow_operands(v[i])
    if len(cargs) != 5:
        return False
    lo: Rec = v[i - 5]
    hi: Rec = v[i - 4]
    dst: Rec = v[i - 3]
    src: Rec = v[i - 2]
    heapr: Rec = v[i - 1]
    if lo.dst != cargs[2] or hi.dst != cargs[3] or dst.dst != cargs[0] or src.dst != cargs[1] or heapr.dst != cargs[4]:
        return False
    if dst.op != "load.slot" or src.op != "load.slot":
        return False
    if heapr.op != "const.int":
        return False
    heap: int = borrow_const_int(heapr)
    if heap != 0 and heap != 1 and heap != 4:
        return False
    d: int = ls_slot(dst)
    s: int = ls_slot(src)
    if d < 0 or s < 0:
        return False
    if s == d:
        return False
    if not ls_local_list(imports_ctx, f, s) or not ls_local_list(imports_ctx, f, d):
        return False
    if src.typ != dst.typ:
        return False
    st: int = i - 7
    if v[st].op != "store.slot" or ls_slot(v[st]) != d:
        return False
    mk: int = ls_fresh(imports_ctx, pr, v, st, heap, 1)
    if mk < 0:
        return False
    dout: list[int] = [-1, -1]
    if not ls_diamond(pr, b, i, d, s, dout):
        return False
    endb: int = dout[0]
    kslot: int = dout[1]
    if not ls_lower_bound(pr, b, i - 5):
        return False
    if not ls_upper_bound(pr, b, i - 4, s):
        return False
    t: list[Rec] = f.blocks[endb].insts
    nxt: int = ls_bb_first(t[len(t) - 1])
    if nxt < 0 or nxt >= len(f.blocks):
        return False
    hislot: int = ls_slot(hi)
    loslot: int = ls_slot(lo)
    # Reject if src or dst is read/written outside the matched pattern.
    initialized: bool = False
    nb: int = len(f.blocks)
    bb: int = 0
    while bb < nb:
        if bb == endb:
            bb += 1
            continue
        ins: list[Rec] = f.blocks[bb].insts
        j: int = 0
        while j < len(ins):
            q: Rec = ins[j]
            qslot: int = ls_slot(q)
            if q.op == "slot.addr":
                if qslot == s or qslot == d or qslot == kslot or qslot == hislot:
                    return False
                if lo.op == "load.slot" and qslot == loslot:
                    return False
            if q.op == "load.slot" and qslot == kslot:
                return False
            if qslot != s and qslot != d:
                j += 1
                continue
            if q.op == "store.slot":
                if bb == b and j == st:
                    j += 1
                    continue
                qa: int = rec_value(q)
                zc: int = ls_def_const(f, qa)
                is_ret: bool = False
                if len(ins) > 0 and ins[len(ins) - 1].op == "return":
                    is_ret = True
                if is_ret and zc == 0:
                    j += 1
                    continue
                if qslot != s or bb != 0 or initialized:
                    return False
                init_mk: int = ls_fresh(imports_ctx, pr, ins, j, heap, 0)
                if init_mk < 0:
                    return False
                initialized = True
                j += 1
                continue
            if q.op != "load.slot":
                j += 1
                continue
            if q.dst < 0 or q.dst >= pr.nv:
                return False
            if pr.use_count[q.dst] != 1 or pr.use_b[q.dst] != bb:
                return False
            ub: int = pr.use_b[q.dst]
            up: int = pr.use_p[q.dst]
            if ub < 0 or up < 0 or ub >= nb:
                return False
            uins: list[Rec] = f.blocks[ub].insts
            if up >= len(uins):
                return False
            u: Rec = uins[up]
            if ls_unary_rt(u, "pa_rc_dec", q.dst):
                j += 1
                continue
            if bb == b and (j == i - 3 or j == i - 2):
                j += 1
                continue
            if qslot != s:
                return False
            if (u.op == "len" or u.op == "index.get" or u.op == "index.get.unchecked") and ls_operand(u, 0) == q.dst:
                j += 1
                continue
            if u.op == "call.rt" and borrow_rt_name(u) == "pa_list_append":
                ua: list[int] = borrow_operands(u)
                if len(ua) == 3 and ua[0] == q.dst:
                    kc: int = ls_def_const(f, ua[2])
                    if kc == heap:
                        j += 1
                        continue
            return False
        bb += 1
    if not initialized:
        return False
    out[0] = mk
    out[1] = nxt
    return True


def ls_block_reaches(f: IrFn, start: int, target: int) -> bool:
    nb: int = len(f.blocks)
    if start < 0 or start >= nb or target < 0 or target >= nb:
        return True
    seen: list[int] = borrow_zero_list(nb)
    work: list[int] = [start]
    while work:
        cur: int = work.pop()
        if cur == target:
            return True
        if cur < 0 or cur >= nb or seen[cur] != 0:
            continue
        seen[cur] = 1
        ins: list[Rec] = f.blocks[cur].insts
        if len(ins) == 0:
            continue
        term: Rec = ins[len(ins) - 1]
        if term.op == "jump" or term.op == "branch":
            tg: list[int] = borrow_bb_targets(term)
            k: int = 0
            while k < len(tg):
                work.append(tg[k])
                k += 1
        elif term.op != "return" and term.op != "unreachable":
            return True
    return False


def ls_fresh_init(imports_ctx: PyImportContext, pr: LsProof, ins: list[Rec], st: int, heap: int) -> bool:
    if ls_fresh(imports_ctx, pr, ins, st, heap, 0) >= 0:
        return True
    # First assignment to a local list slot in bb0 has no prior load/rc_dec.
    m: int = rec_value(ins[st])
    mk: int = st - 1
    if mk >= 2 and ls_unary_rt(ins[mk], "pa_rc_temp_take", m) and ls_unary_rt(ins[mk - 1], "pa_rc_temp", m):
        mk -= 2
    if mk < 0 or ins[mk].op != "list.new" or ins[mk].dst != m:
        return False
    return ls_list_kind(imports_ctx, ins[mk].typ) == heap


def ls_slice_self_safe(imports_ctx: PyImportContext, pr: LsProof, b: int, i: int) -> list[int]:
    # Match `s = s[lo:]` on an unaliased local owned list where lo >= 0 is proven
    # and no rc-incrementing/escaping use of s can reach this block.
    # Returns [src_pos, lo_pos] on match, or empty list.
    f: IrFn = pr.f
    v: list[Rec] = f.blocks[b].insts
    if i < 2 or i + 5 >= len(v):
        return []
    cargs: list[int] = borrow_operands(v[i])
    if len(cargs) != 4:
        return []
    int_min: int = -9223372036854775807 - 1
    if ls_def_const(f, cargs[2]) != int_min or ls_def_const(f, cargs[3]) != int_min:
        return []
    # Skip constant stop/step defs emitted between lo and pa_list_slice.
    p: int = i - 1
    while p >= 0 and (v[p].dst == cargs[2] or v[p].dst == cargs[3]) and v[p].op == "const.int":
        p -= 1
    lo_pos: int = p
    src_pos: int = p - 1
    if src_pos < 0:
        return []
    src: Rec = v[src_pos]
    lo: Rec = v[lo_pos]
    if src.op != "load.slot" or src.dst != cargs[0] or lo.dst != cargs[1]:
        return []
    if lo.op != "load.slot" and lo.op != "const.int":
        return []
    s: int = ls_slot(src)
    if s < 0 or not ls_local_list(imports_ctx, f, s):
        return []
    heap: int = ls_list_kind(imports_ctx, f.slot_ty[s])
    if heap != 0 and heap != 1 and heap != 4:
        return []
    rv: int = v[i].dst
    if rv < 0 or rv >= pr.nv or pr.use_count[rv] != 3:
        return []
    if not ls_unary_rt(v[i + 1], "pa_rc_temp", rv):
        return []
    if not ls_unary_rt(v[i + 2], "pa_rc_inc", rv):
        return []
    oldr: Rec = v[i + 3]
    st: Rec = v[i + 4]
    decr: Rec = v[i + 5]
    if not ls_loads(oldr, s) or oldr.dst < 0 or oldr.dst >= pr.nv or pr.use_count[oldr.dst] != 1:
        return []
    if st.op != "store.slot" or ls_slot(st) != s or rec_value(st) != rv:
        return []
    if not ls_unary_rt(decr, "pa_rc_dec", oldr.dst):
        return []
    if not ls_lower_bound(pr, b, lo_pos):
        return []
    loslot: int = ls_slot(lo)
    initialized: bool = False
    nb: int = len(f.blocks)
    bb: int = 0
    while bb < nb:
        ins: list[Rec] = f.blocks[bb].insts
        j: int = 0
        while j < len(ins):
            q: Rec = ins[j]
            qslot: int = ls_slot(q)
            if q.op == "slot.addr" and (qslot == s or (lo.op == "load.slot" and qslot == loslot)):
                return []
            if qslot != s:
                j += 1
                continue
            if q.op == "store.slot":
                if bb == b and j == i + 4:
                    j += 1
                    continue
                zc: int = ls_def_const(f, rec_value(q))
                if len(ins) > 0 and ins[len(ins) - 1].op == "return" and zc == 0:
                    j += 1
                    continue
                if bb != 0 or initialized:
                    return []
                if not ls_fresh_init(imports_ctx, pr, ins, j, heap):
                    return []
                initialized = True
                j += 1
                continue
            if q.op != "load.slot":
                j += 1
                continue
            if bb == b and (j == src_pos or j == i + 3):
                j += 1
                continue
            # Any read in a block that cannot reach b cannot alias or bump rc before b.
            if not ls_block_reaches(f, bb, b):
                j += 1
                continue
            if q.dst < 0 or q.dst >= pr.nv or pr.use_count[q.dst] != 1 or pr.use_b[q.dst] != bb:
                return []
            up: int = pr.use_p[q.dst]
            if up < 0 or up >= len(ins):
                return []
            u: Rec = ins[up]
            if ls_unary_rt(u, "pa_rc_dec", q.dst):
                j += 1
                continue
            if (u.op == "len" or u.op == "index.get" or u.op == "index.get.unchecked") and ls_operand(u, 0) == q.dst:
                j += 1
                continue
            if u.op == "call.rt" and borrow_rt_name(u) == "pa_list_append":
                ua: list[int] = borrow_operands(u)
                if len(ua) == 3 and ua[0] == q.dst and ls_def_const(f, ua[2]) == heap:
                    j += 1
                    continue
            return []
        bb += 1
    if not initialized:
        return []
    return [src_pos, lo_pos]


def list_suffix_refine_fn(imports_ctx: PyImportContext, f: IrFn) -> None:
    # Run only on functions without legacy handlers, zero-cost EH, or coroutines.
    if f.has_handlers != 0 or f.is_coro != 0:
        return
    has_eh: bool = False
    b0: int = 0
    while b0 < len(f.blocks):
        ins0: list[Rec] = f.blocks[b0].insts
        for item in ins0:
            if item.op == "eh.begin":
                has_eh = True
        b0 += 1
    if has_eh:
        return
    pr: LsProof = LsProof(f)
    b: int = 0
    while b < len(f.blocks):
        v: list[Rec] = f.blocks[b].insts
        i: int = 0
        while i < len(v):
            r: Rec = v[i]
            if r.op == "call.rt" and borrow_rt_name(r) == "pa_list_slice":
                match_pos: list[int] = ls_slice_self_safe(imports_ctx, pr, b, i)
                if len(match_pos) == 2:
                    cargs_s: list[int] = borrow_operands(r)
                    s_slot: int = ls_slot(v[match_pos[0]])
                    hv: int = fn_alloc(f)
                    f.vtypes[hv] = IR_INT
                    lr: Rec = rec_unary("len", cargs_s[0])
                    lr.dst = hv
                    lr.typ = IR_INT
                    rec_seal(lr)
                    rv_s: int = fn_alloc(f)
                    f.vtypes[rv_s] = f.slot_ty[s_slot]
                    call_s: Rec = rec_call("call.rt", "pa_list_self_suffix", [cargs_s[0], cargs_s[1], hv])
                    call_s.dst = rv_s
                    call_s.typ = f.slot_ty[s_slot]
                    rec_seal(call_s)
                    v[i:i + 6] = [lr, call_s]
                    # Rebuild proof indices after mutating v so subsequent checks stay valid.
                    pr = LsProof(f)
                    i += 2
                    continue
                i += 1
                continue
            if r.op != "call.rt" or borrow_rt_name(r) != "pa_list_copy_range":
                i += 1
                continue
            out: list[int] = [-1, -1]
            if not ls_safe(imports_ctx, pr, b, i, out):
                i += 1
                continue
            mk: int = out[0]
            nxt: int = out[1]
            if mk < 0 or nxt < 0 or nxt >= len(f.blocks):
                i += 1
                continue
            cargs: list[int] = borrow_operands(r)
            src_slot: int = ls_slot(v[i - 2])
            rv: int = fn_alloc(f)
            if src_slot >= 0 and src_slot < len(f.slot_ty):
                f.vtypes[rv] = f.slot_ty[src_slot]
            call: Rec = rec_call("call.rt", "pa_list_self_suffix", [cargs[1], cargs[2], cargs[3]])
            call.dst = rv
            rec_seal(call)
            jmp: Rec = rec_simple("jump")
            jmp.operands.target = nxt
            rec_seal(jmp)
            del v[i:]
            del v[mk:i - 5]
            v.append(call)
            v.append(jmp)
            i += 1
        b += 1
