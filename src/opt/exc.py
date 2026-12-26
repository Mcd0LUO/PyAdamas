# Direct-jump exception rewrite for same-frame raises into a secondary
# landing-pad entry when the input IR carries that layout signature.
# Functions without a land.direct entry are untouched; partial matches fail closed.

XC_RT_HANDLER_PUSH: str = "pa_handler_push"
XC_RT_HANDLER_LEAVE: str = "pa_handler_leave"
XC_RT_HANDLER_DISCARD: str = "pa_handler_discard"
XC_RT_EH_LAND: str = "pa_eh_land"
XC_RT_EH_LEAVE: str = "pa_eh_leave"
XC_RT_RC_CLEANUP: str = "pa_rc_cleanup"
XC_RT_RAISE: str = "pa_raise"
XC_RT_EH_RAISE: str = "pa_eh_raise"
XC_RT_RAISE_VALUE_FROM: str = "pa_raise_value_from"
XC_RT_EH_RAISE_VALUE_FROM: str = "pa_eh_raise_value_from"
XC_RT_RAISE_INSTANCE: str = "pa_raise_instance"
XC_RT_PREP: str = "pa_eh_raise_prep"
XC_RT_PREP_VALUE: str = "pa_eh_raise_prep_value"
XC_RT_PREP_INSTANCE: str = "pa_eh_raise_prep_instance"


def xc_def_index(b: IRBlock, v: int) -> int:
    i: int = 0
    while i < len(b.insts):
        if b.insts[i].dst == v:
            return i
        i += 1
    return -1


# Pair eh.begin/eh.end/eh.landing.pad by stack order into [begin, end, land].
def xc_infer_regions(f: IRFunc) -> list[list[int]]:
    regs: list[list[int]] = []
    stack: list[int] = []
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        if insts:
            op: str = insts[0].op
            if op == "eh.begin":
                regs.append([bi, -1, -1])
                stack.append(len(regs) - 1)
            elif op == "eh.end":
                if stack:
                    regs[stack[len(stack) - 1]][1] = bi
            elif op == "eh.landing.pad":
                if stack:
                    ri: int = stack.pop()
                    regs[ri][2] = bi
        bi += 1
    out: list[list[int]] = []
    ri: int = 0
    while ri < len(regs):
        if regs[ri][1] >= 0 and regs[ri][2] >= 0 and regs[ri][0] < regs[ri][1]:
            out.append(regs[ri])
        ri += 1
    return out


# Expected dispatch head: pa_eh_leave, load mark_slot, pa_rc_cleanup(mark).
def xc_chain_ok(f: IRFunc, d: int) -> bool:
    if d < 0 or d >= len(f.blocks):
        return False
    insts: list[IRInst] = f.blocks[d].insts
    if len(insts) < 3:
        return False
    c0: IRInst = insts[0]
    if c0.op != "call.rt" or bce_rt_name(c0) != XC_RT_EH_LEAVE:
        return False
    if len(c0.uses) != 0:
        return False
    if insts[1].op != "load.slot":
        return False
    c2: IRInst = insts[2]
    if c2.op != "call.rt" or bce_rt_name(c2) != XC_RT_RC_CLEANUP:
        return False
    if len(c2.uses) != 1 or c2.uses[0] != insts[1].dst:
        return False
    return True


# Infer unreferenced exc_slot immediately after mark_slot when DCE dropped the dead load.
def xc_refs_of_slot(f: IRFunc, slot: int) -> int:
    n: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if (ins.op == "load.slot" or ins.op == "store.slot" or
                    ins.op == "slot.addr"):
                if bce_slot_index(ins) == slot:
                    n += 1
            ii += 1
        bi += 1
    return n


def xc_chain_slot(f: IRFunc, mark_slot: int) -> int:
    slot: int = mark_slot + 1
    if slot < 0 or slot >= len(f.slot_tys):
        return -1
    if f.slot_tys[slot] != "unknown":
        return -1
    if xc_refs_of_slot(f, slot) != 0:
        return -1
    return slot


# Returns [direct_block, slot] or [-1, -1]; raises ValueError on partial signatures.
def xc_detect_direct(f: IRFunc, land_i: int, pred: list[list[int]]) -> list[int]:
    nb: int = len(f.blocks)
    land: IRBlock = f.blocks[land_i]
    if len(land.insts) != 3:
        return [-1, -1]
    if land.insts[0].op != "eh.landing.pad":
        return [-1, -1]
    l1: IRInst = land.insts[1]
    if l1.op != "call.rt" or bce_rt_name(l1) != XC_RT_EH_LAND or len(l1.uses) != 0:
        return [-1, -1]
    l2: IRInst = land.insts[2]
    if l2.op != "jump":
        return [-1, -1]
    d: int = ir_inst_bb_targets(l2)[0]
    if d <= land_i or d >= nb:
        return [-1, -1]
    if not xc_chain_ok(f, d):
        return [-1, -1]
    mark_slot: int = bce_slot_index(f.blocks[d].insts[1])
    cand: int = -1
    cand_slot: int = -1
    cand_n: int = 0
    bi: int = 0
    while bi < nb:
        if bi > land_i and len(pred[bi]) == 0:
            blk: IRBlock = f.blocks[bi]
            cur: int = -1
            cur_slot: int = -1
            if len(blk.insts) == 2:
                if (blk.insts[0].op == "load.slot" and blk.insts[1].op == "jump" and
                        ir_inst_bb_targets(blk.insts[1])[0] == d):
                    cur = bi
                    cur_slot = bce_slot_index(blk.insts[0])
            elif len(blk.insts) == 1:
                if blk.insts[0].op == "jump" and ir_inst_bb_targets(blk.insts[0])[0] == d:
                    cur = bi
                    cur_slot = -2
            if cur >= 0:
                cand_n += 1
                cand = cur
                cand_slot = cur_slot
        bi += 1
    if cand_n == 0:
        raise ValueError("opt_exc: land.direct entry missing in " + f.label)
    if cand_n > 1:
        raise ValueError("opt_exc: ambiguous land.direct entries in " + f.label)
    if cand_slot == -2:
        cand_slot = xc_chain_slot(f, mark_slot)
    if cand_slot < 0 or cand_slot >= len(f.slot_tys):
        raise ValueError("opt_exc: cannot infer direct slot in " + f.label)
    if f.slot_tys[cand_slot] != "unknown":
        raise ValueError("opt_exc: direct slot type is not unknown in " + f.label)
    res: list[int] = [cand, cand_slot]
    return res


# Stack-paired setjmp handler block ranges (inclusive).
def xc_sj_ranges(f: IRFunc) -> list[list[int]]:
    out: list[list[int]] = []
    openb: list[int] = []
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "call.rt":
                nm: str = bce_rt_name(ins)
                if nm == XC_RT_HANDLER_PUSH:
                    openb.append(bi)
                elif (nm == XC_RT_HANDLER_LEAVE or nm == XC_RT_HANDLER_DISCARD):
                    if openb:
                        r: list[int] = [openb.pop(), bi]
                        out.append(r)
            ii += 1
        bi += 1
    return out


def xc_in_ranges(rs: list[list[int]], bi: int) -> bool:
    for item in rs:
        if bi >= item[0] and bi <= item[1]:
            return True
    return False


# Track vregs defined solely by const.int 0: 0=undef, 1=only-zero, 2=other.
def xc_zero_defs(f: IRFunc, nv: int) -> list[int]:
    z: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                if ins.op == "const.int" and ir_parse_int_text(
                        ins.operands.immediate, "exc const.int") == 0:
                    if z[ins.dst] != 2:
                        z[ins.dst] = 1
                else:
                    z[ins.dst] = 2
            ii += 1
        bi += 1
    return z






def xc_function(f: IRFunc, analyses: FunctionAnalyses) -> int:
    if ir_func_has_handlers(f) == 0:
        return 0
    regions: list[list[int]] = xc_infer_regions(f)
    if not regions:
        return 0
    nb: int = len(f.blocks)
    pred: list[list[int]] = analyses.normal().pred
    dirs: list[int] = []
    slots: list[int] = []
    ri: int = 0
    while ri < len(regions):
        dr: list[int] = xc_detect_direct(f, regions[ri][2], pred)
        dirs.append(dr[0])
        slots.append(dr[1])
        ri += 1
    sj: list[list[int]] = xc_sj_ranges(f)
    nv0: int = ir_func_vreg_count(f)
    zero: list[int] = xc_zero_defs(f, nv0)
    nv_cur: int = nv0
    changed: int = 0
    ri = 0
    while ri < len(regions):
        direct: int = dirs[ri]
        slot: int = slots[ri]
        if direct < 0:
            ri += 1
            continue
        r_begin: int = regions[ri][0]
        r_end: int = regions[ri][1]
        bi: int = r_begin
        while bi < r_end:
            # Skip throws covered by an inner region so they do not jump past it.
            inner: bool = False
            for item in regions:
                if item[0] > r_begin:
                    if bi >= item[0] and bi <= item[1]:
                        inner = True
            if not inner and not xc_in_ranges(sj, bi):
                insts: list[IRInst] = f.blocks[bi].insts
                if insts:
                    call: IRInst = insts[len(insts) - 1]
                    prep: str = ""
                    if call.op == "call.rt" and len(call.uses) == 2 and call.dst < 0:
                        fnm: str = bce_rt_name(call)
                        if (fnm == XC_RT_RAISE_VALUE_FROM or
                                fnm == XC_RT_EH_RAISE_VALUE_FROM):
                            cause: int = call.uses[1]
                            zero_ok: bool = False
                            if cause >= 0 and cause < nv0 and zero[cause] == 1:
                                zero_ok = True
                            if zero_ok:
                                prep = XC_RT_PREP_VALUE
                        elif fnm == XC_RT_RAISE_INSTANCE:
                            prep = XC_RT_PREP_INSTANCE
                        elif fnm == XC_RT_RAISE or fnm == XC_RT_EH_RAISE:
                            prep = XC_RT_PREP
                    if prep != "":
                        sv: int = nv_cur
                        nv_cur += 1
                        sa: IRInst = ir_make("slot.addr", sv, "", [], slot, 0)
                        insts.insert(len(insts) - 1, sa)
                        pc: IRInst = insts[len(insts) - 1]
                        pc.operands.symbol = prep
                        pc.uses.append(sv)
                        ir_inst_rebuild(pc)
                        jm: IRInst = ir_make("jump", -1, "", [], direct, 0)
                        insts.append(jm)
                        changed += 1
            bi += 1
        ri += 1
    return changed


def opt_pass_exc_direct(m: IRModule) -> list[int]:
    """Rewrite eligible exception dispatch paths in ``m`` to direct edges.

    Mutates ``m`` in place and updates ``m.stats.exception``. Returns
    ``[rewritten, 0, 0, changed_funcs]``. Does not introduce RC operations.
    """
    rewritten: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = xc_function(m.funcs[fi], ir_function_analyses(m, fi))
        if n > 0:
            changed_funcs += 1
        rewritten += n
        fi += 1
    m.stats.exception[0] += rewritten
    m.stats.exception[3] += changed_funcs
    return [rewritten, 0, 0, changed_funcs]


def opt_exc_direct_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_exc_direct(m)
    return ir_emit_text(m)


def opt_exc_report(stats: OptStats) -> str:
    return ("opt=exc_direct rewritten=" + str(stats.exception[0]) + " changed_funcs=" +
            str(stats.exception[3]))
