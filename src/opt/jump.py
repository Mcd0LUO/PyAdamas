# Thread jump-only forwarding blocks to their final targets without deleting
# blocks or changing vregs. Skips EH/generator functions and functions with a
# single-block straight-line loop so vectorizable loops keep their layout.


# Scan eh.* directly because zero-cost regions may exist with handler flags unset.
def jump_has_eh(f: IRFunc) -> bool:
    if ir_func_has_handlers(f) == 1:
        return True
    if ir_func_is_generator(f):
        return True
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        for item in insts:
            op: str = item.op
            if op in ("eh.begin", "eh.end", "eh.landing.pad"):
                return True
        bi += 1
    return False


# Skip functions with a single-block straight-line loop to preserve vectorization.
def jump_has_straight_line_loop(f: IRFunc) -> bool:
    nb: int = len(f.blocks)
    h: int = 0
    while h < nb:
        hb: list[IRInst] = f.blocks[h].insts
        if len(hb) == 0 or hb[len(hb) - 1].op != "branch":
            h += 1
            continue
        tg: list[int] = ir_inst_bb_targets(hb[len(hb) - 1])
        ci: int = 0
        while ci < len(tg):
            b: int = tg[ci]
            if b >= 0 and b < nb and b != h:
                bi: list[IRInst] = f.blocks[b].insts
                if (len(bi) > 0 and bi[len(bi) - 1].op == "jump" and
                        ir_inst_bb_targets(bi[len(bi) - 1])[0] == h):
                    straight: bool = True
                    k: int = 0
                    while k + 1 < len(bi):
                        if ir_op_in(IR_TERMINATORS, bi[k].op) == 1:
                            straight = False
                            break
                        k += 1
                    if straight:
                        return True
            ci += 1
        h += 1
    return False


def jump_single_target(f: IRFunc, b: int) -> int:
    nb: int = len(f.blocks)
    if b < 0 or b >= nb:
        return -1
    insts: list[IRInst] = f.blocks[b].insts
    if len(insts) != 1 or insts[0].op != "jump":
        return -1
    t: int = ir_inst_bb_targets(insts[0])[0]
    if t < 0 or t >= nb or t == b:
        return -1
    return t


# On cycles, return the original target without threading.
def jump_final_target(f: IRFunc, t: int) -> int:
    nb: int = len(f.blocks)
    cur: int = t
    steps: int = 0
    while steps < nb:
        nxt: int = jump_single_target(f, cur)
        if nxt < 0:
            return cur
        if nxt == t:
            return t
        cur = nxt
        steps += 1
    return t


def jump_thread_function(f: IRFunc) -> list[int]:
    if len(f.blocks) < 2:
        return [0, 0, 0]
    if jump_has_eh(f):
        return [0, 0, 1]
    if jump_has_straight_line_loop(f):
        return [0, 0, 1]
    nb: int = len(f.blocks)
    edges: int = 0
    changed: int = 0
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        if not insts:
            bi += 1
            continue
        # Leave jump-only blocks intact as layout/alignment anchors.
        if len(insts) == 1 and insts[0].op == "jump":
            bi += 1
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "jump":
            t: int = ir_inst_bb_targets(last)[0]
            if jump_single_target(f, t) >= 0:
                nt: int = jump_final_target(f, t)
                if nt != t:
                    ir_set_jump(last, nt)
                    edges += 1
                    changed = 1
        elif last.op == "branch":
            tg: list[int] = ir_inst_bb_targets(last)
            nt1: int = tg[0]
            nt2: int = tg[1]
            did: bool = False
            if jump_single_target(f, tg[0]) >= 0:
                x1: int = jump_final_target(f, tg[0])
                if x1 != tg[0]:
                    nt1 = x1
                    did = True
                    edges += 1
            if jump_single_target(f, tg[1]) >= 0:
                x2: int = jump_final_target(f, tg[1])
                if x2 != tg[1]:
                    nt2 = x2
                    did = True
                    edges += 1
            if did:
                cond: int = last.uses[0]
                ir_set_branch(last, cond, nt1, nt2)
                changed = 1
        bi += 1
    return [edges, changed, 0]


def opt_pass_thread_jump_blocks(m: IRModule) -> list[int]:
    """Thread jump-only forwarding blocks to their final targets in ``m``.

    Mutates ``m`` in place and updates ``m.stats.jump``. Returns
    ``[edges, 0, 0, changed_funcs]``. Does not introduce RC operations.
    """
    edges: int = 0
    skipped: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = jump_thread_function(m.funcs[fi])
        edges += r[0]
        if r[2] == 1:
            skipped += 1
        if r[1] == 1:
            changed_funcs += 1
        fi += 1
    m.stats.jump[0] += edges
    m.stats.jump[1] += skipped
    m.stats.jump[2] += changed_funcs
    return [edges, 0, 0, changed_funcs]


def opt_jump_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_thread_jump_blocks(m)
    return ir_emit_text(m)


def opt_jump_report(stats: OptStats) -> str:
    return ("opt=thread_jump_blocks threaded_edges=" + str(stats.jump[0]) +
            " skipped_funcs=" + str(stats.jump[1]) +
            " changed_funcs=" + str(stats.jump[2]))
