# Loop rotation: clone the loop header condition into a latch block inserted
# after the backedge block so the body falls through to the condition check.
# Supports classic single-block loops (relaxed=0) and general loops (relaxed=1).

# Terminators that do not fall through.
ROT_NO_FALL: list[str] = ["return", "gen.yield", "gen.await", "gen.rethrow", "gen.done"]


def rot_is_cmp(ins: IRInst) -> bool:
    return relation_ir(ins.op) >= 0


def rot_no_fall(op: str) -> bool:
    i: int = 0
    while i < len(ROT_NO_FALL):
        if ROT_NO_FALL[i] == op:
            return True
        i += 1
    return False


def rot_is_generator(f: IRFunc) -> bool:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        for item in insts:
            op: str = item.op
            if op in ("gen.yield", "gen.await"):
                return True
        bi += 1
    return False

# Decode terminators once per immutable CFG. A successful rotation inserts
# a latch and renumbers targets; the caller discards this entire index.
def rot_index(f: IRFunc, nb: int) -> tuple[list[int], list[int], list[list[int]]]:
    one: list[int] = ir_minus_list(nb)
    two: list[int] = ir_minus_list(nb)
    pred: list[list[int]] = []
    for block in f.blocks:
        pred.append([])
    b: int = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        if not insts:
            # Empty blocks supply an outside predecessor but stop rot_reach.
            if b + 1 < nb:
                pred[b + 1].append(b)
        else:
            last: IRInst = insts[len(insts) - 1]
            if last.op == "jump":
                one[b] = ir_inst_bb_targets(last)[0]
            elif last.op == "branch":
                tg: list[int] = ir_inst_bb_targets(last)
                one[b] = tg[0]
                two[b] = tg[1]
            elif not rot_no_fall(last.op):
                one[b] = b + 1
            if one[b] >= 0 and one[b] < nb:
                pred[one[b]].append(b)
            if two[b] >= 0 and two[b] < nb and two[b] != one[b]:
                pred[two[b]].append(b)
        b += 1
    return (one, two, pred)


def rot_visit(reach: list[int], stack: list[int], t: int, nb: int) -> None:
    if t >= 0 and t < nb and reach[t] == 0:
        reach[t] = 1
        stack.append(t)

def rot_reach(one: list[int], two: list[int], h: int, nb: int) -> list[int]:
    reach: list[int] = ir_zero_list(nb)
    reach[h] = 1
    stack: list[int] = [h]
    while stack:
        b: int = stack.pop()
        rot_visit(reach, stack, one[b], nb)
        rot_visit(reach, stack, two[b], nb)
    return reach


def rot_backedge(f: IRFunc, h: int, incoming: list[int], reach: list[int], relaxed: int) -> int:
    latch: int = -1
    outside: bool = False
    for b in incoming:
        if reach[b] == 0:
            outside = True
        elif b != h:
            insts: list[IRInst] = f.blocks[b].insts
            if len(insts) > 0 and insts[len(insts)-1].op == "jump":
                if latch >= 0:
                    return -1
                latch = b
            elif relaxed == 1:
                return -1
    if not outside:
        return -1
    # Preserve the relaxed policy: a reachable jump immediately before
    # the header counts as another entry even if it targets another block.
    if relaxed == 1 and reach[h-1] == 1:
        prev: list[IRInst] = f.blocks[h-1].insts
        if len(prev) > 0 and prev[len(prev)-1].op == "jump":
            return -1
    return latch


def rot_external_use(f: IRFunc, h: int, hi: list[IRInst], nb: int) -> bool:
    # Test all local definitions against a single walk of external uses.
    defs: dict[int, int] = {}
    k: int = 0
    while k + 1 < len(hi):
        dv: int = hi[k].dst
        if dv >= 0:
            defs[dv] = 1
        k += 1
    b: int = 0
    while b < nb:
        if b != h:
            for inst in f.blocks[b].insts:
                for use in inst.uses:
                    if use in defs:
                        return True
        b += 1
    return False


def rot_clone_inst(src: IRInst, sub: list[int], dst: int) -> IRInst:
    ins: IRInst = ir_inst_clone(src)
    ins.dst = dst
    mapped: list[int] = []
    k: int = 0
    while k < len(src.uses):
        v: int = src.uses[k]
        if v >= 0 and v < len(sub) and sub[v] >= 0:
            v = sub[v]
        mapped.append(v)
        k += 1
    ins.uses = mapped
    ir_inst_rebuild(ins)
    return ins


def rot_bump_inst(ins: IRInst, at: int) -> None:
    if ins.op == "jump":
        t: int = ins.operands.target
        if t >= at:
            ir_set_jump(ins, t + 1)
    elif ins.op == "branch":
        t1: int = ins.operands.target
        t2: int = ins.operands.target2
        changed: bool = False
        if t1 >= at:
            t1 += 1
            changed = True
        if t2 >= at:
            t2 += 1
            changed = True
        if changed:
            ir_set_branch(ins, ins.uses[0], t1, t2)


def rot_one_loop(f: IRFunc, relaxed: int) -> bool:
    nb: int = len(f.blocks)
    (one, two, pred) = rot_index(f, nb)
    h: int = 1
    while h < nb:
        ho: int = h
        hi: list[IRInst] = f.blocks[h].insts
        h += 1
        if len(hi) < 2:
            continue
        br: IRInst = hi[len(hi) - 1]
        if br.op != "branch":
            continue
        if len(br.uses) == 0:
            continue
        cond: int = br.uses[0]
        cmp: IRInst = hi[len(hi) - 2]
        if not rot_is_cmp(cmp):
            continue
        if cmp.dst != cond:
            continue
        # A loop must have distinct outside and backedge predecessors.
        if len(pred[ho]) < 2:
            continue
        has_jump: bool = False
        for src in pred[ho]:
            tail: list[IRInst] = f.blocks[src].insts
            if len(tail) > 0 and tail[len(tail)-1].op == "jump":
                has_jump = True
                break
        if not has_jump:
            continue
        reach: list[int] = rot_reach(one, two, ho, nb)
        B: int = rot_backedge(f, ho, pred[ho], reach, relaxed)
        if B < 0:
            continue
        if relaxed == 0:
            # Classic shape: one header successor must be the backedge block B.
            E: int = -1
            if one[ho] == B:
                E = two[ho]
            elif two[ho] == B:
                E = one[ho]
            else:
                continue
            if E == ho or E == B:
                continue
        else:
            # Relaxed shape: header must not self-loop.
            if one[ho] == ho or two[ho] == ho:
                continue
        if rot_external_use(f, ho, hi, nb):
            continue
        rot_apply_latch(f, ho, B, hi, nb)
        return True
    return False


def rot_apply_latch(f: IRFunc, h: int, B: int, hi: list[IRInst], nb: int) -> None:
    base: int = ir_func_vreg_count(f)
    sub: list[int] = ir_minus_list(base)
    latch: list[IRInst] = []
    newv: int = base
    k: int = 0
    while k < len(hi):
        src: IRInst = hi[k]
        dst: int = -1
        if src.dst >= 0:
            dst = newv
            newv += 1
            sub[src.dst] = dst
        latch.append(rot_clone_inst(src, sub, dst))
        k += 1
    # Bump targets >= B+1 before inserting the latch at B+1.
    b: int = 0
    while b < len(f.blocks):
        insts: list[IRInst] = f.blocks[b].insts
        if insts:
            rot_bump_inst(insts[len(insts) - 1], B + 1)
        b += 1
    k = 0
    while k < len(latch):
        if latch[k].op == "jump" or latch[k].op == "branch":
            rot_bump_inst(latch[k], B + 1)
        k += 1
    bj: IRInst = f.blocks[B].insts[len(f.blocks[B].insts) - 1]
    ir_set_jump(bj, B + 1)
    nbs: list[IRBlock] = []
    b = 0
    while b < len(f.blocks):
        if b == B + 1:
            nbs.append(IRBlock(B + 1, "rot.latch", latch))
        nbs.append(f.blocks[b])
        b += 1
    if B + 1 == len(f.blocks):
        nbs.append(IRBlock(B + 1, "rot.latch", latch))
    ir_replace_blocks(f, nbs)


def rot_function(f: IRFunc, relaxed: int) -> int:
    if ir_func_has_handlers(f) == 1:
        return 0
    if rot_is_generator(f):
        return 0
    if len(f.blocks) < 2:
        return 0
    any: int = 0
    i: int = 0
    while i < 24:
        if rot_one_loop(f, relaxed):
            any = 1
        else:
            break
        i += 1
    return any


def rot_run(m: IRModule, relaxed: int) -> list[int]:
    rotated: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = rot_function(m.funcs[fi], relaxed)
        if n > 0:
            changed_funcs += 1
        rotated += n
        fi += 1
    m.stats.rotate[0] += rotated
    m.stats.rotate[1] += changed_funcs
    return [rotated, 0, 0, changed_funcs]


def opt_pass_rotate_old(m: IRModule) -> list[int]:
    """Rotate classic-shape loops in ``m`` before BCE/ILV passes.

    Mutates ``m`` in place and updates ``m.stats.rotate``; returns the
    4-element pass delta list. Does not introduce RC operations.
    """
    return rot_run(m, 0)


def opt_pass_rotate_relaxed(m: IRModule) -> list[int]:
    """Rotate general-shape loops in ``m`` after BCE/ILV passes.

    Mutates ``m`` in place and updates ``m.stats.rotate``; returns the
    4-element pass delta list. Does not introduce RC operations.
    """
    return rot_run(m, 1)


def opt_rotate_old_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_rotate_old(m)
    return ir_emit_text(m)


def opt_rotate_relaxed_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_rotate_relaxed(m)
    return ir_emit_text(m)


def opt_rotate_report(stats: OptStats) -> str:
    return ("opt=rotate_loops rotated=" + str(stats.rotate[0]) +
            " changed_funcs=" + str(stats.rotate[1]))
