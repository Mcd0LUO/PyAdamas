# Eagerly evaluate short-circuit `a == 0 and b == 0 and ...` chains by OR-ing
# values into a single branch and emptying intermediate test blocks for pruning.

AND_SPEC_LITERAL: list[str] = ["const.int", "const.float", "const.none", "const.big",
                               "const.str", "func.addr", "func.code", "mov", "load.slot"]

AND_MAX_DEPTH: int = 6
AND_MAX_ROUNDS: int = 64

class AndMatch:
    def __init__(self) -> None:
        self.head: int = -1
        self.body: int = -1
        self.otherwise: int = -1
        self.tests: list[int] = []
        self.values: list[int] = []
        self.cond_ty: str = ""




def and_has_eh(f: IRFunc) -> int:
    return inl_has_eh(f)


def and_collect_defs(f: IRFunc, nv: int) -> list[list[int]]:
    db: list[int] = ir_minus_list(nv)
    dp: list[int] = ir_minus_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            d: int = insts[ii].dst
            if d >= 0 and d < nv:
                db[d] = bi
                dp[d] = ii
            ii += 1
        bi += 1
    return [db, dp]


# Count explicit jump/branch edges only (fallthrough excluded).
def and_build_npred(f: IRFunc) -> list[int]:
    nb: int = len(f.blocks)
    npred: list[int] = ir_zero_list(nb)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        if insts:
            last: IRInst = insts[len(insts) - 1]
            if last.op == "jump":
                t: int = ir_inst_bb_targets(last)[0]
                if t >= 0 and t < nb:
                    npred[t] += 1
            elif last.op == "branch":
                tg: list[int] = ir_inst_bb_targets(last)
                if tg[0] >= 0 and tg[0] < nb:
                    npred[tg[0]] += 1
                if tg[1] >= 0 and tg[1] < nb:
                    npred[tg[1]] += 1
        bi += 1
    return npred


def and_build_uses(f: IRFunc, nv: int) -> list[int]:
    uses: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            us: list[int] = insts[ii].uses
            q: int = 0
            while q < len(us):
                u: int = us[q]
                if u >= 0 and u < nv:
                    uses[u] += 1
                q += 1
            ii += 1
        bi += 1
    return uses


def and_def_at(f: IRFunc, db: list[int], dp: list[int], v: int) -> IRInst:
    e: IRInst = IRInst()
    if v < 0 or v >= len(db):
        return e
    b: int = db[v]
    p: int = dp[v]
    if b < 0 or b >= len(f.blocks):
        return e
    if p < 0 or p >= len(f.blocks[b].insts):
        return e
    return f.blocks[b].insts[p]


def and_is_const_zero(f: IRFunc, v: int, db: list[int], dp: list[int]) -> bool:
    d: IRInst = and_def_at(f, db, dp, v)
    if d.op != "const.int":
        return False
    return ir_parse_int_text(d.operands.immediate, "and_chain const.int") == 0


# Return x from cmp.eq(x, 0) when x is non-Optional int/bool/untyped, else -1.
def and_cond_zero(f: IRFunc, cond: int, db: list[int], dp: list[int],
                  vt: list[str]) -> int:
    c: IRInst = and_def_at(f, db, dp, cond)
    if c.op != "cmp.eq" or len(c.uses) != 2:
        return -1
    x: int = -1
    if and_is_const_zero(f, c.uses[1], db, dp):
        x = c.uses[0]
    elif and_is_const_zero(f, c.uses[0], db, dp):
        x = c.uses[1]
    if x < 0 or x >= len(vt):
        return -1
    t: str = vt[x]
    if t == "None":
        return -1
    if ir_find_sub(t, " | ") >= 0:
        return -1
    if t not in ("", "int", "bool"):
        return -1
    return x


# Unchecked alone is insufficient: it may rely on a short-circuit edge.
def and_speculatable(ins: IRInst, vt: list[str], group: int) -> bool:
    op: str = ins.op
    if op == "index.get.unchecked":
        if group <= 0 or ins.guarded_index != group or ins.typ != "int" or len(ins.uses) != 2:
            return False
        base: int = ins.uses[0]
        return 0 <= base and base < len(vt) and vt[base] == "int"
    ok: bool = False
    if ir_op_in(AND_SPEC_LITERAL, op) == 1:
        ok = True
    elif op.startswith("bin.") or op.startswith("un.") or op.startswith("cmp."):
        ok = True
    elif op == "convert":
        ok = True
    if not ok:
        return False
    if opt_inst_pure(ins) == 0:
        return False
    if licm_may_raise(ins, vt):
        return False
    return True


def and_try_match(chain: AndMatch, f: IRFunc, bi: int, db: list[int], dp: list[int],
                  npred: list[int], vt: list[str]) -> bool:
    nb: int = len(f.blocks)
    hb: IRBlock = f.blocks[bi]
    if len(hb.insts) < 2:
        return False
    t0: IRInst = hb.insts[len(hb.insts) - 1]
    if t0.op != "branch" or len(t0.uses) < 1:
        return False
    v0: int = and_cond_zero(f, t0.uses[0], db, dp, vt)
    if v0 < 0:
        return False
    tg: list[int] = ir_inst_bb_targets(t0)
    els: int = tg[1]
    t: int = tg[0]
    if els < 0 or t < 0 or t >= nb or els >= nb or t == els:
        return False
    src: IRInst = and_def_at(f, db, dp, v0)
    group: int = 0
    if (src.op == "index.get.unchecked" and src.typ == "int" and len(src.uses) == 2 and
            0 <= src.uses[0] and src.uses[0] < len(vt) and vt[src.uses[0]] == "int" and db[v0] == bi):
        group = src.guarded_index
    cd: IRInst = and_def_at(f, db, dp, t0.uses[0])
    cond_ty: str = cd.typ
    if cond_ty == "":
        if t0.uses[0] >= 0 and t0.uses[0] < len(vt):
            cond_ty = vt[t0.uses[0]]
    tests: list[int] = []
    vals: list[int] = [v0]
    seen: list[int] = ir_zero_list(nb)
    seen[bi] = 1
    depth: int = 0
    while depth < AND_MAX_DEPTH:
        if t < 0 or t >= nb:
            return False
        if seen[t] == 1:
            return False
        seen[t] = 1
        tb: IRBlock = f.blocks[t]
        if npred[t] != 1:
            break
        if len(tb.insts) < 2:
            break
        term: IRInst = tb.insts[len(tb.insts) - 1]
        if term.op != "branch" or len(term.uses) < 1:
            break
        tg2: list[int] = ir_inst_bb_targets(term)
        if tg2[1] != els:
            break
        cv: int = and_cond_zero(f, term.uses[0], db, dp, vt)
        if cv < 0:
            break
        spec_ok: bool = True
        i: int = 0
        while i + 1 < len(tb.insts):
            if not and_speculatable(tb.insts[i], vt, group):
                spec_ok = False
                break
            i += 1
        if not spec_ok:
            break
        tests.append(t)
        vals.append(cv)
        nt: int = tg2[0]
        if nt < 0 or nt >= nb or nt == els:
            return False
        t = nt
        depth += 1
    if not tests:
        return False
    body: int = t
    if body == els:
        return False
    if npred[body] != 1:
        return False
    chain.head = bi
    chain.body = body
    chain.otherwise = els
    chain.tests = tests
    chain.values = vals
    chain.cond_ty = cond_ty
    return True


# Uses of moved defs must stay inside chain blocks or body so head dominates them.
def and_moved_uses_ok(chain: AndMatch, f: IRFunc, nv: int) -> bool:
    nb: int = len(f.blocks)
    moved: list[int] = ir_zero_list(nv)
    ntest: int = len(chain.tests)
    k: int = 0
    while k < ntest:
        tb: IRBlock = f.blocks[chain.tests[k]]
        i: int = 0
        while i + 1 < len(tb.insts):
            d: int = tb.insts[i].dst
            if d >= 0 and d < nv:
                moved[d] = 1
            i += 1
        k += 1
    allowed: list[int] = ir_zero_list(nb)
    allowed[chain.body] = 1
    k = 0
    while k < ntest:
        allowed[chain.tests[k]] = 1
        k += 1
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        for ii in range(len(insts)):
            us: list[int] = insts[ii].uses
            for item in us:
                u: int = item
                if u >= 0 and u < nv and moved[u] == 1 and allowed[bi] == 0:
                    return False
        bi += 1
    return True


def and_apply(chain: AndMatch, f: IRFunc, vt: list[str], uses: list[int]) -> list[int]:
    head: int = chain.head
    body: int = chain.body
    els: int = chain.otherwise
    ntest: int = len(chain.tests)
    nv: list[int] = [ir_func_vreg_count(f)]
    # Skip single-use cmp defs that only fed the removed branch.
    moved: list[list[IRInst]] = []
    k: int = 0
    while k < ntest:
        tb: IRBlock = f.blocks[chain.tests[k]]
        tc: int = tb.insts[len(tb.insts) - 1].uses[0]
        one_moved: list[IRInst] = []
        i: int = 0
        while i + 1 < len(tb.insts):
            ins: IRInst = tb.insts[i]
            skip: bool = False
            if ins.dst == tc and ins.op[0:4] == "cmp." and tc >= 0 and tc < len(uses):
                if uses[tc] == 1:
                    skip = True
            if not skip:
                one_moved.append(ir_inst_clone(ins))
            i += 1
        term_line: int = tb.insts[len(tb.insts) - 1].line
        while len(tb.insts) > 0:
            tb.insts.pop()
        tb.insts.append(ir_make("jump", -1, "", [], els, term_line))
        moved.append(one_moved)
        k += 1
    hb: IRBlock = f.blocks[head]
    term: IRInst = hb.insts.pop()
    vals0: int = chain.values[0]
    it: str = ""
    if vals0 >= 0 and vals0 < len(vt):
        it = vt[vals0]
    acc: int = vals0
    nmoved: int = 0
    k = 0
    while k < ntest:
        q: int = 0
        while q < len(moved[k]):
            hb.insts.append(moved[k][q])
            nmoved += 1
            q += 1
        nvv: int = nv[0]
        nv[0] = nvv + 1
        hb.insts.append(ir_make("bin.or", nvv, it, [acc, chain.values[1 + k]], -1, 0))
        acc = nvv
        k += 1
    zero: int = -1
    i = 0
    while i < len(hb.insts):
        ins: IRInst = hb.insts[i]
        if ins.op == "const.int" and ins.dst >= 0:
            if ir_parse_int_text(ins.operands.immediate, "and_chain const.int") == 0:
                zero = ins.dst
                break
        i += 1
    if zero < 0:
        zero = nv[0]
        nv[0] = zero + 1
        hb.insts.append(ir_make("const.int", zero, "int", [], 0, 0))
    cv: int = nv[0]
    nv[0] = cv + 1
    hb.insts.append(ir_make("cmp.eq", cv, chain.cond_ty, [acc, zero], -1, 0))
    # True edge must target body directly, not the emptied test block.
    ir_set_branch(term, cv, body, els)
    hb.insts.append(term)
    return [nmoved, ntest]


def and_prune(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    reach: list[int] = ir_zero_list(nb)
    if nb == 0:
        return 0
    reach[0] = 1
    work: list[int] = [0]
    while work:
        bi: int = work.pop()
        insts: list[IRInst] = f.blocks[bi].insts
        if len(insts) == 0:
            continue
        tg: list[int] = ir_inst_bb_targets(insts[len(insts) - 1])
        q: int = 0
        while q < len(tg):
            t: int = tg[q]
            if t >= 0 and t < nb and reach[t] == 0:
                reach[t] = 1
                work.append(t)
            q += 1
    all_reach: bool = True
    bi = 0
    while bi < nb:
        if reach[bi] == 0:
            all_reach = False
            break
        bi += 1
    if all_reach:
        return 0
    remap: list[int] = ir_minus_list(nb)
    kept: list[IRBlock] = []
    bi = 0
    while bi < nb:
        if reach[bi] == 1:
            remap[bi] = len(kept)
            kept.append(f.blocks[bi])
        bi += 1
    ir_replace_blocks(f, kept)
    bi = 0
    while bi < len(f.blocks):
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "jump":
                t = ir_inst_bb_targets(ins)[0]
                if t >= 0 and t < nb:
                    ir_set_jump(ins, remap[t])
            elif ins.op == "branch":
                tg = ir_inst_bb_targets(ins)
                if len(tg) == 2 and len(ins.uses) >= 1:
                    nt1: int = tg[0]
                    nt2: int = tg[1]
                    if nt1 >= 0 and nt1 < nb:
                        nt1 = remap[nt1]
                    if nt2 >= 0 and nt2 < nb:
                        nt2 = remap[nt2]
                    ir_set_branch(ins, ins.uses[0], nt1, nt2)
            ii += 1
        bi += 1
    return 1


def and_function(f: IRFunc) -> list[int]:
    if len(f.blocks) < 3:
        return [0, 0, 0, 0]
    if ir_func_vreg_count(f) == 0:
        return [0, 0, 0, 0]
    if ir_func_has_handlers(f) == 1:
        return [0, 0, 0, 0]
    if rot_is_generator(f):
        return [0, 0, 0, 0]
    if and_has_eh(f) == 1:
        return [0, 0, 0, 0]
    chains: int = 0
    movedn: int = 0
    changed: int = 0
    chain: AndMatch = AndMatch()
    rnd: int = 0
    while rnd < AND_MAX_ROUNDS:
        nv: int = ir_func_vreg_count(f)
        vt: list[str] = bce_vreg_tys(f)
        defs: list[list[int]] = and_collect_defs(f, nv)
        npred: list[int] = and_build_npred(f)
        uses: list[int] = and_build_uses(f, nv)
        did: bool = False
        bi: int = 0
        while bi < len(f.blocks):
            if and_try_match(chain, f, bi, defs[0], defs[1], npred, vt):
                if and_moved_uses_ok(chain, f, nv):
                    r: list[int] = and_apply(chain, f, vt, uses)
                    chains += 1
                    movedn += r[0]
                    did = True
                    break
            bi += 1
        if not did:
            break
        and_prune(f)
        changed = 1
        rnd += 1
    return [chains, movedn, 0, changed]


def opt_pass_and_chain(m: IRModule) -> list[int]:
    """Fold chained boolean ``and`` guard patterns across all functions in ``m``.

    Mutates ``m`` in place and updates ``m.stats.and_chain``. Returns
    ``[chains, moved, 0, changed_funcs]``. Does not introduce RC operations.
    """
    chains: int = 0
    moved: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = and_function(m.funcs[fi])
        chains += r[0]
        moved += r[1]
        if r[3] == 1:
            changed_funcs += 1
        fi += 1
    m.stats.and_chain[0] += chains
    m.stats.and_chain[1] += moved
    m.stats.and_chain[3] += changed_funcs
    return [chains, moved, 0, changed_funcs]


def opt_and_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_and_chain(m)
    return ir_emit_text(m)


def opt_and_report(stats: OptStats) -> str:
    return ("opt=and_chain chains=" + str(stats.and_chain[0]) +
            " moved_insts=" + str(stats.and_chain[1]) +
            " changed_funcs=" + str(stats.and_chain[3]))
