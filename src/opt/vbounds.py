# Loop versioning for invariant checked `index.get` operations.
# Hoists `0 <= idx < len(base)` into a guard before a cloned fast path when
# the loop has no calls or `index.set`, and preserves the checked fallback.

# Calls that disqualify a loop from bounds versioning.
VB_CALL_OPS: list[str] = ["call", "call.direct", "vcall", "vcall.static", "call.extern",
                          "vcall.static", "super.vcall"]

# Deliberately excludes noreturn call.rt so loop-entry predecessors stay exact.
VB_TERMINATORS: list[str] = ["jump", "branch", "return", "gen.yield",
                             "gen.await", "gen.rethrow", "gen.done"]


def vb_terminator(op: str) -> int:
    return ir_op_in(VB_TERMINATORS, op)


def vb_int_in(tab: list[int], v: int) -> bool:
    return v in tab


# Fixed-width integer kinds are excluded.
def vb_numeric_ty(t: str) -> bool:
    if t in ("int", "bool", "float"):
        return True
    return False


def vb_ty_or_unknown(t: str) -> str:
    if t == "":
        return "unknown"
    return t


class VbEmit:
    nv_cur: int

    def __init__(self, nv: int) -> None:
        self.nv_cur = nv

    def alloc(self) -> int:
        v: int = self.nv_cur
        self.nv_cur = v + 1
        return v



def vb_body_safe(f: IRFunc, body_sorted: list[int]) -> bool:
    i: int = 0
    while i < len(body_sorted):
        insts: list[IRInst] = f.blocks[body_sorted[i]].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            op: str = ins.op
            if ir_op_in(VB_CALL_OPS, op) == 1:
                return False
            if op == "call.rt":
                if ir_op_in(BCE_RT_PURE, bce_rt_name(ins)) == 0:
                    return False
            elif op == "index.set" or op == "index.set.unchecked":
                # Unchecked writes can appear with an explicit ilv,bounds pass order.
                return False
            k += 1
        i += 1
    return True


# Undefined vregs are treated as parameters; multi-def values are rejected.
def vb_invariant(r: int, nv: int, multi: list[int], def_block: list[int],
                 in_loop: list[int], dom: list[list[int]], h: int) -> int:
    if r < 0:
        return 0
    if r < nv and multi[r] == 1:
        return 0
    db: int = -1
    if r < nv:
        db = def_block[r]
    if db < 0:
        return 1
    if in_loop[db] == 1:
        return 0
    return 1 if ir_dominates(dom, db, h) else 0


def vb_loop(f: IRFunc, h: int, in_loop: list[int],
            dom: list[list[int]]) -> list[int]:
    fail: list[int] = [0, 0]
    nb: int = len(f.blocks)
    body_sorted: list[int] = []
    b: int = 0
    while b < nb:
        if in_loop[b] == 1:
            body_sorted.append(b)
        b += 1
    if not vb_body_safe(f, body_sorted):
        return fail
    nv: int = ir_func_vreg_count(f)
    def_block: list[int] = ir_minus_list(nv)
    multi: list[int] = ir_zero_list(nv)
    used_out: list[int] = ir_zero_list(nv)
    b = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if in_loop[b] == 0:
                u: int = 0
                while u < len(ins.uses):
                    r: int = ins.uses[u]
                    if r >= 0 and r < nv:
                        used_out[r] = 1
                    u += 1
            if ins.dst >= 0 and ins.dst < nv:
                if def_block[ins.dst] < 0:
                    def_block[ins.dst] = b
                else:
                    multi[ins.dst] = 1
            k += 1
        b += 1
    vt: list[str] = bce_vreg_tys(f)
    c_dst: list[int] = []
    c_base: list[int] = []
    c_idx: list[int] = []
    c_ty: list[str] = []
    b = 0
    while b < len(body_sorted):
        insts = f.blocks[body_sorted[b]].insts
        k = 0
        while k < len(insts):
            ins = insts[k]
            if ins.op == "index.get" and ins.dst >= 0:
                ok: bool = True
                if ins.dst < nv and used_out[ins.dst] == 1:
                    ok = False
                base: int = -1
                idx: int = -1
                if ok and len(ins.uses) >= 2:
                    base = ins.uses[0]
                    idx = ins.uses[1]
                    if vb_invariant(base, nv, multi, def_block, in_loop, dom, h) == 0:
                        ok = False
                    elif vb_invariant(idx, nv, multi, def_block, in_loop, dom, h) == 0:
                        ok = False
                else:
                    ok = False
                if ok:
                    bt: str = ""
                    it: str = ""
                    if base >= 0 and base < nv:
                        bt = vt[base]
                    if idx >= 0 and idx < nv:
                        it = vt[idx]
                    if not bce_ty_list_or_tuple(bt):
                        ok = False
                    elif not vb_numeric_ty(it):
                        ok = False
                if ok:
                    c_dst.append(ins.dst)
                    c_base.append(base)
                    c_idx.append(idx)
                    c_ty.append(ins.typ)
            k += 1
        b += 1
    if not c_dst:
        return fail
    # Guard must sit on every external entry edge to the loop header.
    outside: list[int] = []
    b = 0
    while b < nb:
        if in_loop[b] == 0:
            insts = f.blocks[b].insts
            to_h: bool = False
            if len(insts) > 0:
                last: IRInst = insts[len(insts) - 1]
                tg: list[int] = ir_inst_bb_targets(last)
                if last.op == "jump":
                    if len(tg) >= 1 and tg[0] == h:
                        to_h = True
                elif last.op == "branch":
                    if len(tg) >= 1 and tg[0] == h:
                        to_h = True
                    if len(tg) >= 2 and tg[1] == h:
                        to_h = True
                elif vb_terminator(last.op) == 0 and b + 1 == h:
                    to_h = True
            elif b + 1 == h:
                to_h = True
            if to_h:
                outside.append(b)
        b += 1
    if not outside:
        return fail
    # Append new blocks at the tail so existing block indices stay stable.
    guard_idx: int = nb
    entry_idx: int = nb + 1
    clone_base: int = nb + 2
    block_map: list[int] = ir_minus_list(nb)
    k = 0
    while k < len(body_sorted):
        block_map[body_sorted[k]] = clone_base + k
        k += 1
    # Allocate prefetched elements first, then cloned body defs, then guard ops.
    em: VbEmit = VbEmit(nv)
    elems: list[int] = []
    redirect: list[int] = ir_minus_list(nv)
    i: int = 0
    while i < len(c_dst):
        e: int = em.alloc()
        elems.append(e)
        redirect[c_dst[i]] = e
        i += 1
    vmap: list[int] = ir_minus_list(em.nv_cur)
    nvmap: int = len(vmap)
    # Fold candidate redirects into vmap since candidate dsts are skipped below.
    i = 0
    while i < len(c_dst):
        if c_dst[i] >= 0 and c_dst[i] < nvmap:
            vmap[c_dst[i]] = elems[i]
        i += 1
    b = 0
    while b < len(body_sorted):
        insts = f.blocks[body_sorted[b]].insts
        k = 0
        while k < len(insts):
            ins = insts[k]
            if ins.dst >= 0 and ins.dst < nvmap:
                if not vb_int_in(c_dst, ins.dst):
                    vmap[ins.dst] = em.alloc()
            k += 1
        b += 1
    guard: list[IRInst] = []
    okv: int = -1
    i = 0
    while i < len(c_dst):
        ln: int = em.alloc()
        guard.append(ir_make("len", ln, "int", [c_base[i]], -1, 0))
        zero: int = em.alloc()
        guard.append(ir_make("const.int", zero, "int", [], 0, 0))
        ge: int = em.alloc()
        guard.append(ir_make("cmp.ge", ge, "bool", [c_idx[i], zero], -1, 0))
        lt: int = em.alloc()
        guard.append(ir_make("cmp.lt", lt, "bool", [c_idx[i], ln], -1, 0))
        hit: int = em.alloc()
        guard.append(ir_make("bin.and", hit, "int", [ge, lt], -1, 0))
        if okv < 0:
            okv = hit
        else:
            both: int = em.alloc()
            guard.append(ir_make("bin.and", both, "int", [okv, hit], -1, 0))
            okv = both
        i += 1
    edge: IRInst = IRInst()
    ir_set_branch(edge, okv, entry_idx, h)
    guard.append(edge)
    entry: list[IRInst] = []
    i = 0
    while i < len(c_dst):
        entry.append(ir_make("index.get.unchecked", elems[i], vb_ty_or_unknown(c_ty[i]), [c_base[i], c_idx[i]], -1, 0))
        i += 1
    entry.append(ir_make("jump", -1, "", [], block_map[h], 0))
    # Drop candidate index.get (served by prefetch); preserve typ and line metadata.
    clones: list[IRBlock] = []
    b = 0
    while b < len(body_sorted):
        bb: int = body_sorted[b]
        src_insts: list[IRInst] = f.blocks[bb].insts
        cinsts: list[IRInst] = []
        k = 0
        while k < len(src_insts):
            src: IRInst = src_insts[k]
            if src.op == "index.get" and src.dst >= 0:
                if vb_int_in(c_dst, src.dst):
                    k += 1
                    continue
            out: IRInst = ilv_clone_mapped(src, vmap, nvmap, block_map, 0, 0)
            cinsts.append(out)
            k += 1
        clones.append(IRBlock(0, "ver." + f.blocks[bb].name, cinsts))
        b += 1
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
                term = vb_terminator(insts[len(insts) - 1].op)
            if term == 0 and b + 1 == h:
                insts.append(ir_make("jump", -1, "", [], guard_idx, 0))
        i += 1
    ir_append_block(f, IRBlock(0, "ver.guard", guard))
    ir_append_block(f, IRBlock(0, "ver.entry", entry))
    for clone in clones:
        ir_append_block(f, clone)
    return [1, len(c_dst)]


# Up to 8 rounds; rebuild flow facts and restart after each versioned loop.
def vb_function(f: IRFunc, analyses: FunctionAnalyses) -> list[int]:
    none: list[int] = [0, 0, 0]
    if ir_func_has_handlers(f) == 1:
        return none
    if rot_is_generator(f):
        return none
    any_changed: int = 0
    loops: int = 0
    cands: int = 0
    done: list[int] = []
    rnd: int = 0
    while rnd < 8:
        nb: int = len(f.blocks)
        if nb < 2:
            break
        flow: FlowFacts = analyses.normal()
        (bodies, found) = flow.loops()
        if not found:
            break
        dom: list[list[int]] = flow.dominators()
        changed: bool = False
        h: int = 0
        while h < nb and not changed:
            if len(bodies[h]) > 0 and not vb_int_in(done, h):
                done.append(h)
                r: list[int] = vb_loop(f, h, bodies[h], dom)
                if r[0] == 1:
                    analyses.invalidate()
                    changed = True
                    any_changed = 1
                    loops += 1
                    cands += r[1]
            h += 1
        if not changed:
            break
        rnd += 1
    return [any_changed, loops, cands]


def opt_pass_vbounds(m: IRModule) -> list[int]:
    """Version loops with simple bounds checks in ``m`` for unchecked fast paths.

    Mutates ``m`` in place and updates ``m.stats.vbounds``. Returns
    ``[loops, checks, changed_funcs]``. Does not introduce RC operations.
    """
    loops: int = 0
    cands: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = vb_function(m.funcs[fi], ir_function_analyses(m, fi))
        if r[0] == 1:
            changed_funcs += 1
        loops += r[1]
        cands += r[2]
        fi += 1
    m.stats.vbounds[0] += loops
    m.stats.vbounds[1] += cands
    m.stats.vbounds[2] += changed_funcs
    res: list[int] = [loops, cands, changed_funcs]
    return res


def opt_vbounds_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_vbounds(m)
    return ir_emit_text(m)


def opt_vbounds_report(stats: OptStats) -> str:
    return ("opt=vbounds loops=" + str(stats.vbounds[0]) + " checks=" +
            str(stats.vbounds[1]) + " changed_funcs=" + str(stats.vbounds[2]))
