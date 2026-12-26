# Affine IV loop versioning (ILV) for innermost range(bound) loops containing
# a shape-inert direct call.
# Guards off>=0, wraparound, max<len, and elem_kind==0 before entering a cloned
# body where candidate index.get/index.set become unchecked; guard failure falls
# back to the original checked loop.
# Requires LICM beforehand to hoist loop-invariant offsets and bases, and shares
# bce_* CFG/dominator/shape-inert helpers.




def ilv_str_in(tab: list[str], s: str) -> bool:
    return s in tab


def ilv_int_in(tab: list[int], v: int) -> bool:
    return v in tab


# Keep kind guards sorted by slot index.
def ilv_sorted_insert(tab: list[int], v: int) -> None:
    i: int = 0
    while i < len(tab):
        if tab[i] == v:
            return
        if tab[i] > v:
            tab.insert(i, v)
            return
        i += 1
    tab.append(v)


def ilv_clone_mapped(src: IRInst, vmap: list[int], nv: int, blocks: list[int],
                     insert_at: int, shift: int) -> IRInst:
    ins: IRInst = ir_inst_clone(src)
    ins.dst = ilv_remap_v(vmap, nv, src.dst)
    for i, reg in enumerate(src.uses):
        ins.uses[i] = ilv_remap_v(vmap, nv, reg)
    if src.op in ("jump", "branch"):
        ins.operands.target = ilv_clone_target(src.operands.target, blocks, insert_at, shift)
        if src.op == "branch":
            ins.operands.target2 = ilv_clone_target(src.operands.target2, blocks, insert_at, shift)
    ir_inst_rebuild(ins)
    return ins


def ilv_clone_target(t: int, blocks: list[int], insert_at: int, shift: int) -> int:
    if t >= 0 and t < len(blocks) and blocks[t] >= 0:
        return blocks[t]
    return ilv_bump(t, insert_at, shift)


# Store heap kind: 0 non-heap scalar, 1 heap, 2 unknown, 4 float.
def ilv_store_hk(vt: list[str], nv: int, v: int) -> int:
    ct: str = ""
    if v >= 0 and v < nv:
        ct = vt[v]
    if ct == "float":
        return 4
    if bce_ty_heap(ct) == 1:
        return 1
    if ct == "" or ct == "unknown":
        return 2
    return 0


def ilv_has_eh(f: IRFunc) -> bool:
    b: int = 0
    while b < len(f.blocks):
        insts: list[IRInst] = f.blocks[b].insts
        for item in insts:
            op: str = item.op
            if op in ("eh.begin", "eh.end", "eh.landing.pad"):
                return True
        b += 1
    return False


# Read-only per-loop analysis context built in a single scan over the function.
class IlvCtx:
    f: IRFunc
    h: int
    in_loop: list[int]
    dom: list[list[int]]
    iv_slot: int
    nv: int
    ns: int
    def_blk: list[int]
    def_pos: list[int]
    ndefs: list[int]
    slot_addr: list[int]
    slot_stores_loop: list[int]
    slot_stores_out: list[int]
    slot_store_out_block: list[int]
    slot_store_out_val: list[int]
    slot_store_loop_block: list[int]
    slot_store_loop_pos: list[int]
    slot_store_loop_val: list[int]
    is_iv_copy: list[int]

    def __init__(self, f: IRFunc, h: int, in_loop: list[int],
                 dom: list[list[int]]) -> None:
        self.f: IRFunc = f
        self.h: int = h
        self.in_loop: list[int] = in_loop
        self.dom: list[list[int]] = dom
        self.iv_slot: int = -1
        nv: int = ir_func_vreg_count(f)
        ns: int = len(f.slot_tys)
        self.nv: int = nv
        self.ns: int = ns
        self.def_blk: list[int] = ir_minus_list(nv)
        self.def_pos: list[int] = ir_minus_list(nv)
        self.ndefs: list[int] = ir_zero_list(nv)
        self.slot_addr: list[int] = ir_zero_list(ns)
        self.slot_stores_loop: list[int] = ir_zero_list(ns)
        self.slot_stores_out: list[int] = ir_zero_list(ns)
        self.slot_store_out_block: list[int] = ir_minus_list(ns)
        self.slot_store_out_val: list[int] = ir_minus_list(ns)
        self.slot_store_loop_block: list[int] = ir_minus_list(ns)
        self.slot_store_loop_pos: list[int] = ir_minus_list(ns)
        self.slot_store_loop_val: list[int] = ir_minus_list(ns)
        self.is_iv_copy: list[int] = ir_zero_list(ns)
        b: int = 0
        while b < len(f.blocks):
            insts: list[IRInst] = f.blocks[b].insts
            k: int = 0
            while k < len(insts):
                ins: IRInst = insts[k]
                if ins.dst >= 0 and ins.dst < nv:
                    self.ndefs[ins.dst] += 1
                    self.def_blk[ins.dst] = b
                    self.def_pos[ins.dst] = k
                if ins.op == "slot.addr":
                    sa: int = bce_slot_index(ins)
                    if sa >= 0 and sa < ns:
                        self.slot_addr[sa] = 1
                if ins.op == "store.slot":
                    ss: int = bce_slot_index(ins)
                    if ss >= 0 and ss < ns:
                        if in_loop[b] == 1:
                            self.slot_stores_loop[ss] += 1
                            self.slot_store_loop_block[ss] = b
                            self.slot_store_loop_pos[ss] = k
                            if len(ins.uses) >= 1:
                                self.slot_store_loop_val[ss] = ins.uses[0]
                        else:
                            self.slot_stores_out[ss] += 1
                            self.slot_store_out_block[ss] = b
                            if len(ins.uses) >= 1:
                                self.slot_store_out_val[ss] = ins.uses[0]
                k += 1
            b += 1

    def def_ins(self, v: int) -> IRInst:
        return bce_def_ins(self.f, self.def_blk, self.def_pos, self.ndefs,
                           self.nv, v)

    def invariant_v(self, v: int) -> int:
        if v < 0 or v >= self.nv or self.ndefs[v] != 1:
            return 0
        db: int = self.def_blk[v]
        if self.in_loop[db] == 1:
            return 0
        return 1 if ir_dominates(self.dom, db, self.h) else 0

    def const_val(self, v: int, want: int) -> int:
        if v < 0 or v >= self.nv or self.ndefs[v] != 1:
            return 0
        d: IRInst = self.def_ins(v)
        if d.op != "const.int":
            return 0
        if ir_parse_int_text(d.operands.immediate, "opt_ilv const.int") != want:
            return 0
        return 1

    def const_any(self, v: int) -> list[int]:
        if v < 0 or v >= self.nv or self.ndefs[v] != 1:
            return [0, 0]
        d: IRInst = self.def_ins(v)
        if d.op != "const.int":
            return [0, 0]
        return [1, ir_parse_int_text(d.operands.immediate, "opt_ilv const.int")]

    def is_iv_load(self, v: int, lb: int, iv_slot: int) -> int:
        if v < 0 or v >= self.nv or self.ndefs[v] != 1:
            return 0
        if self.def_blk[v] != lb:
            return 0
        d: IRInst = self.def_ins(v)
        if d.op != "load.slot":
            return 0
        if bce_slot_index(d) != iv_slot:
            return 0
        return 1

    def off_ok(self, v: int) -> int:
        if v < 0:
            return 1
        return self.invariant_v(v)

    # Returns [ok, coeff, off, off2] with coeff in {-1, 0, 1}; -1 means absent.
    def affine(self, v: int, depth: int) -> list[int]:
        if v < 0:
            return [1, 0, -1, -1]
        if v >= self.nv or self.ndefs[v] != 1 or depth > 8:
            return [0, 0, -1, -1]
        d: IRInst = self.def_ins(v)
        db: int = self.def_blk[v]
        if d.op == "const.int":
            return [1, 0, v, -1]
        if self.in_loop[db] == 0:
            if ir_dominates(self.dom, db, self.h):
                return [1, 0, v, -1]
            return [0, 0, -1, -1]
        if d.op == "load.slot":
            si: int = bce_slot_index(d)
            if si >= 0 and si < self.ns and self.is_iv_copy[si] == 1:
                return [1, 1, -1, -1]
        if d.op == "mov":
            return self.affine(d.uses[0], depth + 1)
        if d.op == "bin.add" or d.op == "bin.sub":
            if len(d.uses) < 2:
                return [0, 0, -1, -1]
            x: list[int] = self.affine(d.uses[0], depth + 1)
            y: list[int] = self.affine(d.uses[1], depth + 1)
            if x[0] == 0 or y[0] == 0:
                return [0, 0, -1, -1]
            sub: int = 0
            if d.op == "bin.sub":
                sub = 1
            # Offsets are summed, never subtracted. Only subtract a bare +IV.
            if sub == 1:
                if x[1] != 0 or y[1] != 1 or y[2] >= 0 or y[3] >= 0:
                    return [0, 0, -1, -1]
                return [1, -1, x[2], x[3]]
            nc: int = x[1] + y[1]
            if nc < -1 or nc > 1:
                return [0, 0, -1, -1]
            o1: int = x[2]
            o2: int = x[3]
            if y[2] >= 0:
                if o1 < 0:
                    o1 = y[2]
                elif o2 < 0:
                    o2 = y[2]
            if y[3] >= 0:
                if o1 < 0:
                    o1 = y[3]
                elif o2 < 0:
                    o2 = y[3]
            # Do not silently discard the third offset.
            if (x[3] >= 0 and y[2] >= 0) or (x[2] >= 0 and y[3] >= 0):
                return [0, 0, -1, -1]
            if o1 >= 0 and o1 == o2:
                return [0, 0, -1, -1]
            if self.off_ok(o1) == 0 or self.off_ok(o2) == 0:
                return [0, 0, -1, -1]
            return [1, nc, o1, o2]
        return [0, 0, -1, -1]

    # IV copy stores must dominate their loads; the IV slot itself must be read before its store.
    def iv_dom_ok(self, v: int, depth: int) -> int:
        if v < 0 or depth > 12:
            return 1
        if v >= self.nv or self.ndefs[v] != 1:
            return 0
        d: IRInst = self.def_ins(v)
        db: int = self.def_blk[v]
        if self.in_loop[db] == 0:
            return 1
        if d.op == "load.slot":
            si: int = bce_slot_index(d)
            if si >= 0 and si < self.ns and self.is_iv_copy[si] == 1:
                sb: int = self.slot_store_loop_block[si]
                sp: int = self.slot_store_loop_pos[si]
                if sb < 0 or sp < 0:
                    return 0
                if si == self.iv_slot:
                    if sb == db and self.def_pos[v] < sp:
                        return 1
                    return 0
                if sb != db:
                    return 1 if ir_dominates(self.dom, sb, db) else 0
                if sp < self.def_pos[v]:
                    return 1
                return 0
        if d.op == "mov":
            return self.iv_dom_ok(d.uses[0], depth + 1)
        if d.op == "bin.add" or d.op == "bin.sub":
            if len(d.uses) < 2:
                return 0
            if self.iv_dom_ok(d.uses[0], depth + 1) == 0:
                return 0
            return self.iv_dom_ok(d.uses[1], depth + 1)
        return 1

    # For non-IV copy slots, the store must dominate the load.
    def dom_check(self, v: int, depth: int) -> int:
        if v < 0 or depth > 8:
            return 1
        if v >= self.nv or self.ndefs[v] != 1:
            return 0
        d: IRInst = self.def_ins(v)
        db: int = self.def_blk[v]
        if self.in_loop[db] == 0:
            return 1
        if d.op == "load.slot":
            si: int = bce_slot_index(d)
            if si >= 0 and si < self.ns:
                if self.is_iv_copy[si] == 1 and si != self.iv_slot:
                    sb: int = self.slot_store_loop_block[si]
                    sp: int = self.slot_store_loop_pos[si]
                    if sb < 0 or sp < 0:
                        return 0
                    if sb != db:
                        if not ir_dominates(self.dom, sb, db):
                            return 0
                    elif sp >= self.def_pos[v]:
                        return 0
                return 1
        if d.op == "mov":
            return self.dom_check(d.uses[0], depth + 1)
        if d.op == "bin.add" or d.op == "bin.sub":
            if len(d.uses) < 2:
                return 0
            if self.dom_check(d.uses[0], depth + 1) == 0:
                return 0
            return self.dom_check(d.uses[1], depth + 1)
        return 1

    # Fixed point over slots uniquely assigned from IV or another IV copy in the same block.
    def build_iv_copy(self, iv_slot: int) -> None:
        self.iv_slot = iv_slot
        self.is_iv_copy = ir_zero_list(self.ns)
        self.is_iv_copy[iv_slot] = 1
        chg: int = 1
        while chg == 1:
            chg = 0
            s: int = 0
            while s < self.ns:
                if self.is_iv_copy[s] == 0 and self.slot_addr[s] == 0 and self.slot_stores_loop[s] == 1:
                    if bce_ty_int(self.f.slot_tys[s]):
                        sv: int = self.slot_store_loop_val[s]
                        if sv >= 0 and sv < self.nv and self.ndefs[sv] == 1:
                            d: IRInst = self.def_ins(sv)
                            if d.op == "load.slot":
                                si: int = bce_slot_index(d)
                                if si >= 0 and si < self.ns:
                                    if self.slot_store_loop_block[s] == self.def_blk[sv]:
                                        if self.is_iv_copy[si] == 1:
                                            self.is_iv_copy[s] = 1
                                            chg = 1
                s += 1


# Allocate clone vregs before guard constants/temporaries for deterministic numbering.
class IlvEmit:
    f: IRFunc
    nv_cur: int
    gcompute: list[IRInst]

    def __init__(self, f: IRFunc, nv: int) -> None:
        self.f: IRFunc = f
        self.nv_cur: int = nv
        self.gcompute: list[IRInst] = []

    def alloc(self, typ: str) -> int:
        v: int = self.nv_cur
        self.nv_cur = v + 1
        return v

    def emit(self, ins: IRInst) -> None:
        self.gcompute.append(ins)

    def new_const(self, v: int) -> int:
        d: int = self.alloc("int")
        self.emit(ir_make("const.int", d, "int", [], v, 0))
        return d

    def base_of(self, slot: int) -> int:
        d: int = self.alloc(self.f.slot_tys[slot])
        self.emit(ir_make("load.slot", d, self.f.slot_tys[slot], [], slot, 0))
        return d

    # Allocate len vreg before base load to preserve expected numbering order.
    def len_of(self, slot: int) -> int:
        ln: int = self.alloc("int")
        base: int = self.base_of(slot)
        self.emit(ir_make("len", ln, "int", [base], -1, 0))
        return ln


def ilv_rebuild_blocks(f: IRFunc, insert_pos: int, gblocks: list[IRBlock],
                       clones: list[IRBlock]) -> None:
    nxt: list[IRBlock] = []
    i: int = 0
    while i < insert_pos:
        nxt.append(f.blocks[i])
        i += 1
    i = 0
    while i < len(gblocks):
        nxt.append(gblocks[i])
        i += 1
    i = 0
    while i < len(clones):
        nxt.append(clones[i])
        i += 1
    i = insert_pos
    while i < len(f.blocks):
        nxt.append(f.blocks[i])
        i += 1
    ir_replace_blocks(f, nxt)


# Returns [ok, n_checks, n_clones]; ok == 0 leaves the loop unchanged.
def ilv_loop(f: IRFunc, h: int, in_loop: list[int], dom: list[list[int]],
             is_header: list[int], shape_inert: list[int]) -> list[int]:
    fail: list[int] = [0, 0, 0]
    nb: int = len(f.blocks)
    nf: int = len(shape_inert)
    # Require a shape-inert direct call (pure arithmetic loops lose registers when cloned).
    has_si_call: bool = False
    b: int = 0
    while b < nb and not has_si_call:
        if in_loop[b] == 1:
            insts: list[IRInst] = f.blocks[b].insts
            k: int = 0
            while k < len(insts):
                ins: IRInst = insts[k]
                if ins.op == "call.direct":
                    ci: int = bce_direct_idx(ins)
                    if ci >= 0 and ci < nf and shape_inert[ci] == 1:
                        has_si_call = True
                        break
                k += 1
        b += 1
    if not has_si_call:
        return fail
    # Only version innermost loops.
    b = 0
    while b < nb:
        if b != h and in_loop[b] == 1 and is_header[b] == 1:
            return fail
        b += 1
    hi: list[IRInst] = f.blocks[h].insts
    if len(hi) < 3:
        return fail
    br: IRInst = hi[len(hi) - 1]
    if br.op != "branch" or len(br.uses) < 1:
        return fail
    cmp: IRInst = hi[len(hi) - 2]
    if cmp.op != "cmp.lt" or cmp.dst != br.uses[0] or len(cmp.uses) < 2:
        return fail
    iv_load_pos: int = -1
    bound_v: int = -1
    k = 0
    while k + 2 < len(hi):
        if hi[k].op == "load.slot" and hi[k].dst >= 0:
            if hi[k].dst == cmp.uses[0]:
                iv_load_pos = k
                bound_v = cmp.uses[1]
                break
            if hi[k].dst == cmp.uses[1]:
                iv_load_pos = k
                bound_v = cmp.uses[0]
                break
        k += 1
    if iv_load_pos < 0 or bound_v < 0:
        return fail
    iv_slot: int = bce_slot_index(hi[iv_load_pos])
    ns0: int = len(f.slot_tys)
    if iv_slot < 0 or iv_slot >= ns0:
        return fail
    if not bce_ty_int(f.slot_tys[iv_slot]):
        return fail
    tb: list[int] = ir_inst_bb_targets(br)
    if len(tb) < 2:
        return fail
    t_in: int = 0
    t2_in: int = 0
    if tb[0] >= 0 and tb[0] < nb:
        t_in = in_loop[tb[0]]
    if tb[1] >= 0 and tb[1] < nb:
        t2_in = in_loop[tb[1]]
    if t_in != 1 or t2_in != 0 or cmp.uses[0] != hi[iv_load_pos].dst:
        return fail
    ctx: IlvCtx = IlvCtx(f, h, in_loop, dom)
    nv: int = ctx.nv
    ns: int = ctx.ns
    if ctx.slot_addr[iv_slot] == 1:
        return fail
    if ctx.slot_stores_loop[iv_slot] != 1:
        return fail
    if ctx.slot_stores_out[iv_slot] != 1:
        return fail
    ov: int = ctx.slot_store_out_val[iv_slot]
    if ctx.const_val(ov, 0) == 0:
        return fail
    if not ir_dominates(dom, ctx.slot_store_out_block[iv_slot], h):
        return fail
    lb: int = ctx.slot_store_loop_block[iv_slot]
    av: int = ctx.slot_store_loop_val[iv_slot]
    if av < 0 or av >= nv or ctx.ndefs[av] != 1:
        return fail
    ad: IRInst = ctx.def_ins(av)
    if ctx.def_blk[av] != lb or ad.op != "bin.add" or len(ad.uses) < 2:
        return fail
    la: int = ad.uses[0]
    lb2: int = ad.uses[1]
    iv_ok: bool = False
    if ctx.is_iv_load(la, lb, iv_slot) == 1 and ctx.const_val(lb2, 1) == 1:
        iv_ok = True
    if ctx.is_iv_load(lb2, lb, iv_slot) == 1 and ctx.const_val(la, 1) == 1:
        iv_ok = True
    # Only the latch advances IV, immediately before returning to the header.
    latch: list[IRInst] = f.blocks[lb].insts
    if not iv_ok or ctx.slot_store_loop_pos[iv_slot] != len(latch) - 2:
        return fail
    if latch[len(latch)-1].op != "jump" or ir_inst_bb_targets(latch[len(latch)-1])[0] != h:
        return fail
    bound_reload_slot: int = -1
    if ctx.invariant_v(bound_v) == 0:
        if bound_v >= 0 and bound_v < nv and ctx.ndefs[bound_v] == 1 and \
                ctx.def_blk[bound_v] == h:
            bd: IRInst = ctx.def_ins(bound_v)
            if bd.op == "load.slot":
                bs: int = bce_slot_index(bd)
                if bs >= 0 and bs < ns and ctx.slot_addr[bs] == 0 and \
                        ctx.slot_stores_loop[bs] == 0:
                    bound_reload_slot = bs
        if bound_reload_slot < 0:
            return fail
    b = 0
    while b < nb:
        if in_loop[b] == 1:
            insts = f.blocks[b].insts
            k = 0
            while k < len(insts):
                ins = insts[k]
                if bce_loop_op_safe(ins, shape_inert, nf) == 0:
                    return fail
                # Multi-def vregs cannot be consistently remapped when cloning.
                if ins.dst >= 0 and ins.dst < nv and ctx.ndefs[ins.dst] != 1:
                    return fail
                k += 1
        b += 1
    # Reject if any loop-defined vreg is used outside the loop.
    b = 0
    while b < nb:
        if in_loop[b] == 0:
            insts = f.blocks[b].insts
            k = 0
            while k < len(insts):
                ins = insts[k]
                ui: int = 0
                while ui < len(ins.uses):
                    r: int = ins.uses[ui]
                    if r >= 0 and r < nv and ctx.ndefs[r] == 1 and \
                            in_loop[ctx.def_blk[r]] == 1:
                        return fail
                    ui += 1
                k += 1
        b += 1
    ctx.build_iv_copy(iv_slot)
    return ilv_loop_cands(f, h, ctx, bound_v, iv_slot, bound_reload_slot, t_in,
                          is_header, shape_inert)


def ilv_loop_cands(f: IRFunc, h: int, ctx: IlvCtx, bound_v: int, iv_slot: int,
                   bound_reload_slot: int, t_in: int, is_header: list[int],
                   shape_inert: list[int]) -> list[int]:
    fail: list[int] = [0, 0, 0]
    nb: int = len(f.blocks)
    nv: int = ctx.nv
    ns: int = ctx.ns
    in_loop: list[int] = ctx.in_loop
    # Every store must be scalar (hk 0 or 4) on a stable base so elem_kind==0 stays invariant.
    vt: list[str] = bce_vreg_tys(f)
    kind_slots: list[int] = []
    n_checked_stores: int = 0
    b: int = 0
    while b < nb:
        if in_loop[b] == 1:
            insts: list[IRInst] = f.blocks[b].insts
            k: int = 0
            while k < len(insts):
                ins: IRInst = insts[k]
                if ins.op == "index.set" or ins.op == "index.set.unchecked":
                    if len(ins.uses) < 3:
                        return fail
                    hk: int = ilv_store_hk(vt, nv, ins.uses[2])
                    if hk != 0 and hk != 4:
                        return fail
                    if ins.op == "index.set":
                        n_checked_stores += 1
                    base: int = ins.uses[0]
                    if base < 0 or base >= nv or ctx.ndefs[base] != 1:
                        return fail
                    bd: IRInst = ctx.def_ins(base)
                    if bd.op != "load.slot":
                        return fail
                    bs: int = bce_slot_index(bd)
                    if bs < 0 or bs >= ns:
                        return fail
                    if not bce_ty_list_or_tuple(f.slot_tys[bs]):
                        return fail
                    if ctx.slot_addr[bs] == 1 or ctx.slot_stores_loop[bs] != 0:
                        return fail
                    ilv_sorted_insert(kind_slots, bs)
                k += 1
        b += 1
    c_blk: list[int] = []
    c_pos: list[int] = []
    c_base: list[int] = []
    c_coeff: list[int] = []
    c_off: list[int] = []
    c_off2: list[int] = []
    c_store: list[int] = []
    b = 0
    while b < nb:
        if in_loop[b] == 1:
            insts = f.blocks[b].insts
            k = 0
            while k < len(insts):
                ins = insts[k]
                if ins.op == "index.get" or ins.op == "index.set":
                    if len(ins.uses) >= 2:
                        base = ins.uses[0]
                        idx: int = ins.uses[1]
                        okc: bool = False
                        if base >= 0 and base < nv and ctx.ndefs[base] == 1:
                            bd = ctx.def_ins(base)
                            if bd.op == "load.slot":
                                bs = bce_slot_index(bd)
                                if bs >= 0 and bs < ns and \
                                        bce_ty_list_or_tuple(f.slot_tys[bs]):
                                    if ctx.slot_addr[bs] == 0 and \
                                            ctx.slot_stores_loop[bs] == 0:
                                        okc = True
                        if okc:
                            af: list[int] = ctx.affine(idx, 0)
                            if af[0] == 1:
                                okd: int = 1
                                if af[1] != 0:
                                    okd = ctx.dom_check(idx, 0)
                                if okd == 1:
                                    c_blk.append(b)
                                    c_pos.append(k)
                                    c_base.append(bs)
                                    c_coeff.append(af[1])
                                    c_off.append(af[2])
                                    c_off2.append(af[3])
                                    if ins.op == "index.set":
                                        c_store.append(1)
                                    else:
                                        c_store.append(0)
                k += 1
        b += 1
    if not c_blk:
        return fail
    # Every checked store must be a candidate, or its fallback call still forces spills.
    n_store_cands: int = 0
    i: int = 0
    while i < len(c_store):
        if c_store[i] == 1:
            n_store_cands += 1
        i += 1
    if n_store_cands != n_checked_stores:
        return fail
    # Amortize guard overhead: require const bound >= 8, or >= 3 candidates when dynamic.
    const_bound: bool = False
    bval: int = 0
    if bound_v >= 0 and bound_v < nv and ctx.ndefs[bound_v] == 1:
        bd2: IRInst = ctx.def_ins(bound_v)
        if bd2.op == "const.int":
            const_bound = True
            bval = ir_parse_int_text(bd2.operands.immediate, "opt_ilv iv bound")
    if const_bound:
        if bval < 8:
            return fail
    elif len(c_blk) < 3:
        return fail
    outside: list[int] = []
    b = 0
    while b < nb:
        if in_loop[b] == 0:
            insts = f.blocks[b].insts
            to_h: bool = False
            if len(insts) > 0:
                last: IRInst = insts[len(insts) - 1]
                if last.op == "jump":
                    tg: list[int] = ir_inst_bb_targets(last)
                    if len(tg) >= 1 and tg[0] == h:
                        to_h = True
                elif last.op == "branch":
                    tg = ir_inst_bb_targets(last)
                    if len(tg) >= 1 and tg[0] == h:
                        to_h = True
                    if len(tg) >= 2 and tg[1] == h:
                        to_h = True
                elif bce_terminator(last) == 0 and b + 1 == h:
                    to_h = True
            elif b + 1 == h:
                to_h = True
            if to_h:
                outside.append(b)
        b += 1
    if not outside:
        return fail
    # Insert clones immediately after the loop body to keep block layout compact.
    body_sorted: list[int] = []
    b = 0
    while b < nb:
        if in_loop[b] == 1:
            body_sorted.append(b)
        b += 1
    insert_pos: int = body_sorted[len(body_sorted) - 1] + 1
    n_clones: int = len(body_sorted)
    # Allocate clone vmap before guard constants.
    emit: IlvEmit = IlvEmit(f, nv)
    vmap: list[int] = ir_minus_list(nv)
    i = 0
    while i < n_clones:
        bb0: int = body_sorted[i]
        insts = f.blocks[bb0].insts
        k = 0
        while k < len(insts):
            ins = insts[k]
            if ins.dst >= 0 and ins.dst < nv:
                vmap[ins.dst] = emit.alloc(ins.typ)
            k += 1
        i += 1
    cand_keys: list[str] = []
    i = 0
    while i < len(c_blk):
        cand_keys.append(str(c_blk[i]) + ":" + str(c_pos[i]))
        i += 1
    # Emit one block per check so codegen folds cmp+branch; failure falls back to h.
    zero: int = emit.new_const(0)
    one: int = emit.new_const(1)
    gbound: int = bound_v
    if bound_reload_slot >= 0:
        gbound = emit.alloc("int")
        emit.emit(ir_make("load.slot", gbound, "int", [], bound_reload_slot, 0))
    gbound_m1: int = emit.alloc("int")
    emit.emit(ir_make("bin.sub", gbound_m1, "int", [gbound, one], -1, 0))
    done_keys: list[str] = []
    ca: list[int] = []
    cb: list[int] = []
    ccop: list[str] = []
    i = 0
    while i < len(c_blk):
        cbs: int = c_base[i]
        cco: int = c_coeff[i]
        cof: int = c_off[i]
        cof2: int = c_off2[i]
        i += 1
        gk: str = str(cbs) + "," + str(cco) + "," + str(cof) + "," + str(cof2)
        if ilv_str_in(done_keys, gk):
            continue
        done_keys.append(gk)
        ln: int = emit.len_of(cbs)
        off: int = cof
        if off < 0:
            off = zero
        if cof2 >= 0:
            sm: int = emit.alloc("int")
            emit.emit(ir_make("bin.add", sm, "int", [off, cof2], -1, 0))
            off = sm
        # Skip off>=0 and use bound-1 directly when off==0.
        off_zero: bool = False
        if off == zero or ctx.const_val(off, 0) == 1:
            off_zero = True
        maxv: int = off
        if cco == 1 and not off_zero:
            maxv = emit.alloc("int")
            emit.emit(ir_make("bin.add", maxv, "int", [gbound_m1, off], -1, 0))
        elif cco == 1:
            maxv = gbound_m1
        if cco == -1:
            # A negative off could wrap the lower bound back to positive.
            ca.append(off)
            cb.append(zero)
            ccop.append("ge")
            # idx = off - IV, IV in [0, bound-1]: max=off, min=off-(bound-1).
            minv: int = emit.alloc("int")
            emit.emit(ir_make("bin.sub", minv, "int", [off, gbound_m1], -1, 0))
            ca.append(minv)
            cb.append(zero)
            ccop.append("ge")
            ca.append(off)
            cb.append(ln)
            ccop.append("lt")
        else:
            if not off_zero:
                ca.append(off)
                cb.append(zero)
                ccop.append("ge")
            # Wrap check is redundant when off==0 and the loop condition enters the body.
            if not off_zero or t_in == 0:
                ca.append(maxv)
                cb.append(off)
                ccop.append("ge")
            ca.append(maxv)
            cb.append(ln)
            ccop.append("lt")
    # elem_kind sits at offset 24; invariant 0 lets cloned scalar stores skip kind checks.
    i = 0
    while i < len(kind_slots):
        ks: int = kind_slots[i]
        kbase: int = emit.base_of(ks)
        kv: int = emit.alloc("int")
        emit.emit(ir_make("field.get", kv, "int", [kbase], 24, 0))
        ca.append(kv)
        cb.append(zero)
        ccop.append("eq")
        i += 1
    n_checks: int = len(ca)
    shift: int = 1 + n_checks + n_clones
    guard_idx: int = insert_pos
    check_base: int = insert_pos + 1
    clone_base: int = insert_pos + 1 + n_checks
    block_map: list[int] = ir_minus_list(nb)
    i = 0
    while i < n_clones:
        block_map[body_sorted[i]] = clone_base + i
        i += 1
    emit.emit(ir_make("jump", -1, "", [], check_base, 0))
    gblocks: list[IRBlock] = []
    gblocks.append(IRBlock(0, "ilv.guard", emit.gcompute))
    i = 0
    while i < n_checks:
        cv: int = emit.alloc("bool")
        cm: IRInst = ir_make("cmp." + ccop[i], cv, "bool", [ca[i], cb[i]], -1, 0)
        nxt: int = block_map[h]
        if i + 1 < n_checks:
            nxt = check_base + i + 1
        brn: IRInst = IRInst()
        ir_set_branch(brn, cv, nxt, h)
        cbl: list[IRInst] = []
        cbl.append(cm)
        cbl.append(brn)
        gblocks.append(IRBlock(0, "ilv.chk", cbl))
        i += 1
    clones: list[IRBlock] = []
    i = 0
    while i < n_clones:
        bb: int = body_sorted[i]
        insts = f.blocks[bb].insts
        cb_insts: list[IRInst] = []
        k = 0
        while k < len(insts):
            src: IRInst = insts[k]
            op: str = src.op
            outs: IRInst = ilv_clone_mapped(src, vmap, nv, block_map, insert_pos, shift)
            key: str = str(bb) + ":" + str(k)
            if ilv_str_in(cand_keys, key):
                if op == "index.get":
                    op = "index.get.unchecked"
                elif op == "index.set":
                    op = "index.set.unchecked"
            outs.op = op
            if op == "index.get.unchecked" and src.op == "index.get" and src.typ == "int":
                # Restrict speculation to int lists with an explicit kind guard.
                # The fresh guard constant identifies this clone only.
                owner: int = bce_slot_index(ctx.def_ins(src.uses[0]))
                if owner in kind_slots and f.slot_tys[owner] == "list[int]":
                    outs.guarded_index = zero + 1
            cb_insts.append(outs)
            k += 1
        clones.append(IRBlock(0, "ilv." + f.blocks[bb].name, cb_insts))
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts = f.blocks[bi].insts
        if len(insts) > 0:
            last: IRInst = insts[len(insts) - 1]
            if last.op == "jump":
                tg = ir_inst_bb_targets(last)
                if len(tg) >= 1:
                    ir_set_jump(last, ilv_bump(tg[0], insert_pos, shift))
            elif last.op == "branch":
                tg = ir_inst_bb_targets(last)
                if len(tg) >= 2 and len(last.uses) >= 1:
                    ir_set_branch(last, last.uses[0], ilv_bump(tg[0], insert_pos, shift),
                                  ilv_bump(tg[1], insert_pos, shift))
        bi += 1
    # Redirect outside predecessors to guard_idx before inserting the new blocks.
    i = 0
    while i < len(outside):
        b = outside[i]
        insts = f.blocks[b].insts
        redirected: bool = False
        if len(insts) > 0:
            last = insts[len(insts) - 1]
            if last.op == "jump":
                tg = ir_inst_bb_targets(last)
                if len(tg) >= 1 and tg[0] == h:
                    ir_set_jump(last, guard_idx)
                    redirected = True
            elif last.op == "branch":
                tg = ir_inst_bb_targets(last)
                if len(tg) >= 2 and len(last.uses) >= 1:
                    t1: int = tg[0]
                    t2: int = tg[1]
                    if t1 == h:
                        t1 = guard_idx
                        redirected = True
                    if t2 == h:
                        t2 = guard_idx
                        redirected = True
                    if redirected:
                        ir_set_branch(last, last.uses[0], t1, t2)
        if not redirected:
            term: int = 0
            if len(insts) > 0:
                term = bce_terminator(insts[len(insts) - 1])
            if term == 0 and b + 1 == h:
                insts.append(ir_make("jump", -1, "", [], guard_idx, 0))
        i += 1
    ilv_rebuild_blocks(f, insert_pos, gblocks, clones)
    res: list[int] = [1, n_checks, n_clones]
    return res


def ilv_bump(t: int, insert_pos: int, shift: int) -> int:
    if t >= insert_pos:
        return t + shift
    return t


def ilv_remap_v(vmap: list[int], nv: int, r: int) -> int:
    if r < 0 or r >= nv:
        return r
    if vmap[r] >= 0:
        return vmap[r]
    return r


def ilv_function(f: IRFunc, analyses: FunctionAnalyses, shape_inert: list[int]) -> list[int]:
    none: list[int] = [0, 0, 0, 0]
    if ilv_has_eh(f):
        return none
    any_changed: int = 0
    loops: int = 0
    checks: int = 0
    clones: int = 0
    done: list[int] = []
    rnd: int = 0
    while rnd < 8:
        nb: int = len(f.blocks)
        if nb < 2:
            break
        flow: FlowFacts = analyses.flow(BCE_NORETURN_RT)
        (bodies, found) = flow.loops()
        if not found:
            break
        dom: list[list[int]] = flow.dominators()
        is_header: list[int] = ir_zero_list(nb)
        for header in range(nb):
            if bodies[header]:
                is_header[header] = 1
        changed: bool = False
        h: int = 0
        while h < nb:
            if len(bodies[h]) > 0 and not ilv_int_in(done, h):
                done.append(h)
                r: list[int] = ilv_loop(f, h, bodies[h], dom, is_header,
                                         shape_inert)
                if r[0] == 1:
                    analyses.invalidate()
                    changed = True
                    any_changed = 1
                    loops += 1
                    checks += r[1]
                    clones += r[2]
                    break
            h += 1
        if not changed:
            break
        rnd += 1
    res: list[int] = [any_changed, loops, checks, clones]
    return res


def opt_pass_ilv(m: IRModule) -> list[int]:
    """Version loops with affine index checks for shape-inert containers in ``m``.

    Mutates ``m`` in place and accumulates stats into ``m.stats.ilv``.
    Returns ``[loops, checks, clones, changed_funcs]``; no RC changes.
    """
    shape_inert: list[int] = bce_shape_inert(m)
    loops: int = 0
    checks: int = 0
    clones: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = ilv_function(m.funcs[fi], ir_function_analyses(m, fi), shape_inert)
        if r[0] == 1:
            changed_funcs += 1
        loops += r[1]
        checks += r[2]
        clones += r[3]
        fi += 1
    m.stats.ilv[0] += loops
    m.stats.ilv[1] += checks
    m.stats.ilv[2] += clones
    m.stats.ilv[3] += changed_funcs
    res: list[int] = [loops, checks, clones, changed_funcs]
    return res


# Requires LICM first to hoist invariant offsets and bases.
def opt_ilv_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_licm(m)
    opt_pass_ilv(m)
    return ir_emit_text(m)


def opt_ilv_report(stats: OptStats) -> str:
    return ("opt=ilv loops=" + str(stats.ilv[0]) + " checks=" +
            str(stats.ilv[1]) + " clones=" + str(stats.ilv[2]) +
            " changed_funcs=" + str(stats.ilv[3]))
