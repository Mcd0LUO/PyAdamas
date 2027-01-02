# Slot-load forwarding, slot copy propagation, branch threading,
# unreachable-block pruning, dead slot-store removal, and global-load forwarding.
# Cross-block slot value forwarding is not enabled here.

# Pure operations eligible for DCE.
FWD_PURE_OPS: list[str] = [
    "const.int", "const.float", "const.str", "const.none", "const.big",
    "func.addr", "func.code", "mov", "load.slot", "load.global",
    "un.neg", "un.pos", "un.bitnot", "un.not",
    "cmp.eq", "cmp.ne", "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge",
    "len", "index.get.unchecked", "field.get",
]

# Div/mod/pow/shifts are excluded because they may raise or trap.
FWD_BIN_SAFE_INT: list[str] = ["add", "sub", "mul", "and", "or", "xor"]
FWD_BIN_SAFE_FLOAT: list[str] = ["add", "sub", "mul"]
# Integer conversion targets are conservatively treated as potentially raising.
FWD_CONV_PURE_TYS: list[str] = ["bool", "float"]

# Instructions that wide slot forwarding must not cross.
FWD_MAY_CALL_OPS: list[str] = [
    "call", "call.direct", "call.rt", "call.extern", "vcall", "vcall.static",
    "super.vcall", "gen.yield", "gen.await", "list.new", "tuple.new",
    "obj.new", "index.get", "index.set", "convert", "setjmp", "import.module",
]

# Runtime RC helpers that cannot re-enter user code.
FWD_GLOBAL_SAFE_RT: list[str] = [
    "pa_rc_inc", "pa_rc_inc_unknown", "pa_rc_temp", "pa_rc_temp_take",
    "pa_rc_temp_unknown", "pa_rc_mark",
]

def fwd_resolve_v(resolve: list[int], v: int) -> int:
    guard: int = 0
    while guard < 64:
        nv: int = resolve[v]
        if nv < 0:
            break
        v = nv
        guard += 1
    return v


def fwd_replace_use(ins: IRInst, from_v: int, to_v: int) -> None:
    if from_v == to_v or from_v not in ins.uses:
        return
    for i, value in enumerate(ins.uses):
        if value == from_v:
            ins.uses[i] = to_v
    ir_inst_rebuild(ins)


def fwd_mem_idx(ins: IRInst) -> int:
    if ins.op in ("load.global", "store.global"):
        return ins.operands.global_id
    if ins.op in ("load.slot", "store.slot", "slot.addr"):
        return ins.operands.slot
    return -1


def fwd_load_idx(ins: IRInst) -> int:
    if ins.op != "load.slot" and ins.op != "load.global":
        return -1
    return fwd_mem_idx(ins)


def fwd_store_idx(ins: IRInst) -> int:
    return fwd_mem_idx(ins)


def fwd_nv(f: IRFunc) -> int:
    return ir_func_vreg_count(f)


def fwd_may_raise(ins: IRInst) -> int:
    if ins.op == "convert":
        if ir_op_in(FWD_CONV_PURE_TYS, ins.typ) == 1:
            return 0
        return 1
    op: str = ins.op
    if op in ("bin.div", "bin.floordiv", "bin.mod", "bin.pow"):
        return 1
    if op in ("call", "call.direct", "call.rt", "call.extern"):
        return 1
    if op in ("vcall", "vcall.static", "super.vcall"):
        return 1
    if op in ("index.get", "index.set", "setjmp"):
        return 1
    if op in ("bin.shl", "bin.shr"):
        # Shifts are conservatively treated as raising for DCE.
        return 1
    return 0


def fwd_inst_pure(ins: IRInst) -> bool:
    op: str = ins.op
    if ir_op_in(FWD_PURE_OPS, op) == 1:
        return True
    if len(op) >= 4 and op.startswith("bin."):
        sub: str = op[4:]
        if ins.typ == "str" or ins.typ == "complex":
            return False
        if ins.typ == "float":
            return ir_op_in(FWD_BIN_SAFE_FLOAT, sub) == 1
        return ir_op_in(FWD_BIN_SAFE_INT, sub) == 1
    if op == "convert":
        if ins.typ == "":
            return False
        if ins.typ == "str":
            return False
        return ir_op_in(FWD_CONV_PURE_TYS, ins.typ) == 1
    return False


def fwd_dce_function(f: IRFunc) -> int:
    nv: int = fwd_nv(f)
    if nv == 0:
        return 0
    uses: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            k: int = 0
            while k < len(insts[ii].uses):
                r: int = insts[ii].uses[k]
                if r >= 0 and r < nv:
                    uses[r] += 1
                k += 1
            ii += 1
        bi += 1
    deleted: int = 0
    changed: bool = True
    while changed:
        changed = False
        bi = 0
        while bi < len(f.blocks):
            insts = f.blocks[bi].insts
            keep: list[IRInst] = []
            ii = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                dead: bool = False
                if ins.dst >= 0:
                    if ins.dst >= nv or uses[ins.dst] == 0:
                        if fwd_inst_pure(ins):
                            dead = True
                if dead:
                    k = 0
                    while k < len(ins.uses):
                        r = ins.uses[k]
                        if r >= 0 and r < nv:
                            uses[r] -= 1
                        k += 1
                    deleted += 1
                    changed = True
                else:
                    keep.append(ins)
                ii += 1
            f.blocks[bi].insts = keep
            bi += 1
    return deleted


# Intra-block store.slot -> load.slot forwarding for bool slots only.
def fwd_within_blocks(f: IRFunc, analyses: FunctionAnalyses) -> int:
    nb: int = len(f.blocks)
    nv: int = fwd_nv(f)
    vt: list[str] = bce_vreg_tys(f)
    nslots: int = len(f.slot_tys)
    memory: SlotEffects = analyses.slots()
    bi: int = 0
    si: int = 0
    ii: int = 0
    insts: list[IRInst] = []
    use_blocks: list[list[int]] = []
    v: int = 0
    while v < nv:
        use_blocks.append([])
        v += 1
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            k: int = 0
            while k < len(insts[ii].uses):
                r: int = insts[ii].uses[k]
                if r >= 0 and r < nv:
                    use_blocks[r].append(bi)
                k += 1
            ii += 1
        bi += 1
    total_fwd: int = 0
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        slot_val: list[int] = ir_minus_list(nslots)
        resolve: list[int] = ir_minus_list(nv)
        fwd_pos: list[int] = []
        fwd_from: list[int] = []
        fwd_to: list[int] = []
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "store.slot":
                si = fwd_store_idx(ins)
                if si >= 0 and si < nslots and not memory.unsafe(si) and len(ins.uses) >= 1:
                    slot_val[si] = fwd_resolve_v(resolve, ins.uses[0])
            elif ins.op == "slot.addr":
                si = fwd_mem_idx(ins)
                if si >= 0 and si < nslots:
                    slot_val[si] = -1
            elif ins.op == "load.slot" and ins.dst >= 0:
                si = fwd_load_idx(ins)
                if si < 0 or si >= nslots:
                    ii += 1
                    continue
                to0: int = slot_val[si]
                if to0 < 0:
                    ii += 1
                    continue
                dst: int = ins.dst
                local: bool = True
                if len(use_blocks[dst]) == 0:
                    local = False
                else:
                    k = 0
                    while k < len(use_blocks[dst]):
                        if use_blocks[dst][k] != bi:
                            local = False
                            break
                        k += 1
                if not local:
                    ii += 1
                    continue
                to: int = fwd_resolve_v(resolve, to0)
                if to == dst:
                    ii += 1
                    continue
                dt: str = ""
                st: str = ""
                if dst < nv:
                    dt = vt[dst]
                if to >= 0 and to < nv:
                    st = vt[to]
                if dt == "" or st == "" or dt != st:
                    ii += 1
                    continue
                if dt != "bool":
                    ii += 1
                    continue
                resolve[dst] = to
                fwd_pos.append(ii)
                fwd_from.append(dst)
                fwd_to.append(to)
            ii += 1
        if fwd_pos:
            fwd_map: dict[int, int] = {}
            drop_pos: set[int] = set()
            k = 0
            while k < len(fwd_pos):
                drop_pos.add(fwd_pos[k])
                fwd_map[fwd_from[k]] = fwd_to[k]
                k += 1
            keep: list[IRInst] = []
            j: int = 0
            while j < len(insts):
                if j in drop_pos:
                    j += 1
                    continue
                cur_u: IRInst = insts[j]
                changed_u: bool = False
                for ui, uv in enumerate(cur_u.uses):
                    if uv in fwd_map and fwd_map[uv] != uv:
                        cur_u.uses[ui] = fwd_map[uv]
                        changed_u = True
                if changed_u:
                    ir_inst_rebuild(cur_u)
                keep.append(cur_u)
                j += 1
            f.blocks[bi].insts = keep
            total_fwd += len(fwd_pos)
        bi += 1
    return total_fwd


# Narrow heap-only forwarding: single use within 4 insts (6 from store),
# single-def source, no intervening calls; excludes str/bytes/bool/unknown.
def fwd_wide_slot_loads(f: IRFunc, analyses: FunctionAnalyses) -> int:
    memory: SlotEffects = analyses.slots()
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    nv: int = fwd_nv(f)
    vt: list[str] = bce_vreg_tys(f)
    nslots: int = len(f.slot_tys)
    def_count: list[int] = ir_zero_list(nv)
    use_count: list[int] = ir_zero_list(nv)
    use_block: list[int] = ir_minus_list(nv)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                def_count[ins.dst] += 1
            k: int = 0
            while k < len(ins.uses):
                r: int = ins.uses[k]
                if r >= 0 and r < nv:
                    use_count[r] += 1
                    use_block[r] = bi
                k += 1
            ii += 1
        bi += 1
    total_fwd: int = 0
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        slot_v: list[int] = ir_minus_list(nslots)
        slot_p: list[int] = ir_minus_list(nslots)
        resolve: list[int] = ir_minus_list(nv)
        fwd_pos: list[int] = []
        fwd_from: list[int] = []
        fwd_to: list[int] = []
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            if ins.op == "store.slot":
                si: int = fwd_store_idx(ins)
                if si >= 0 and si < nslots and not memory.unsafe(si) and len(ins.uses) >= 1:
                    slot_v[si] = fwd_resolve_v(resolve, ins.uses[0])
                    slot_p[si] = ii
                ii += 1
                continue
            if ins.op == "slot.addr":
                si = fwd_mem_idx(ins)
                if si >= 0 and si < nslots:
                    slot_v[si] = -1
                    slot_p[si] = -1
                ii += 1
                continue
            if ins.op != "load.slot" or ins.dst < 0:
                ii += 1
                continue
            si = fwd_load_idx(ins)
            if si < 0 or si >= nslots:
                ii += 1
                continue
            if slot_v[si] < 0:
                ii += 1
                continue
            spos: int = slot_p[si]
            to: int = fwd_resolve_v(resolve, slot_v[si])
            dst: int = ins.dst
            if to < 0 or to == dst:
                ii += 1
                continue
            if to >= nv or dst >= nv:
                ii += 1
                continue
            dt: str = vt[dst]
            st: str = vt[to]
            if dt == "" or st == "" or dt != st:
                ii += 1
                continue
            if dt in ("bool", "unknown"):
                ii += 1
                continue
            if bce_ty_heap(dt) == 0:
                ii += 1
                continue
            if dt in ("str", "bytes"):
                ii += 1
                continue
            if use_count[dst] != 1:
                ii += 1
                continue
            if use_block[dst] != bi:
                ii += 1
                continue
            if def_count[to] != 1:
                ii += 1
                continue
            upos: int = -1
            j: int = ii + 1
            while j < len(insts):
                nx: IRInst = insts[j]
                k = 0
                hit: bool = False
                while k < len(nx.uses):
                    if nx.uses[k] == dst:
                        hit = True
                        break
                    k += 1
                if hit:
                    upos = j
                    break
                j += 1
            if upos < 0 or upos - ii > 4 or upos - spos > 6:
                ii += 1
                continue
            bad: bool = False
            j = spos + 1
            while j < upos:
                if ir_op_in(FWD_MAY_CALL_OPS, insts[j].op) == 1:
                    bad = True
                    break
                if insts[j].dst == to:
                    bad = True
                    break
                j += 1
            if bad:
                ii += 1
                continue
            resolve[dst] = to
            fwd_pos.append(ii)
            fwd_from.append(dst)
            fwd_to.append(to)
            ii += 1
        if fwd_pos:
            k = 0
            while k < len(fwd_pos):
                j = fwd_pos[k] + 1
                while j < len(insts):
                    fwd_replace_use(insts[j], fwd_from[k], fwd_to[k])
                    j += 1
                k += 1
            k = len(fwd_pos) - 1
            while k >= 0:
                insts.pop(fwd_pos[k])
                k -= 1
            total_fwd += len(fwd_pos)
        bi += 1
    return total_fwd


# Flat sorted [dst0, src0, dst1, src1, ...] must-alias map for scalar slot copies.
def fwd_state_copy(st: list[int]) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(st):
        out.append(st[i])
        i += 1
    return out


def fwd_state_kill(st: list[int], d: int) -> None:
    out: list[int] = []
    i: int = 0
    while i + 1 < len(st):
        k: int = st[i]
        v: int = st[i + 1]
        if k != d and v != d:
            out.append(k)
            out.append(v)
        i += 2
    while st:
        st.pop()
    i = 0
    while i < len(out):
        st.append(out[i])
        i += 1


def fwd_state_set(st: list[int], d: int, s: int) -> None:
    out: list[int] = []
    done: bool = False
    i: int = 0
    while i + 1 < len(st):
        k: int = st[i]
        if k == d:
            out.append(d)
            out.append(s)
            done = True
        elif not done and k > d:
            out.append(d)
            out.append(s)
            done = True
            out.append(k)
            out.append(st[i + 1])
        else:
            out.append(k)
            out.append(st[i + 1])
        i += 2
    if not done:
        out.append(d)
        out.append(s)
    while st:
        st.pop()
    i = 0
    while i < len(out):
        st.append(out[i])
        i += 1


# Retain only mappings agreed upon by all predecessors.
def fwd_state_meet(cur: list[int], po: list[int]) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i + 1 < len(cur):
        d: int = cur[i]
        s: int = cur[i + 1]
        k: int = 0
        while k + 1 < len(po):
            if po[k] == d:
                if po[k + 1] == s:
                    out.append(d)
                    out.append(s)
                break
            k += 2
        i += 2
    return out


def fwd_scalar_slot(slot_tys: list[str], s: int) -> bool:
    if s < 0 or s >= len(slot_tys):
        return False
    t: str = slot_tys[s]
    if t in ("int", "bool"):
        return True
    return False


def fwd_copy_step(st: list[int], insts: list[IRInst], i: int,
                 slot_tys: list[str]) -> None:
    ins: IRInst = insts[i]
    if ins.op != "store.slot":
        return
    d: int = fwd_store_idx(ins)
    if d < 0:
        return
    fwd_state_kill(st, d)
    if i == 0:
        return
    prev: IRInst = insts[i - 1]
    if prev.op != "load.slot" or prev.dst < 0:
        return
    if len(ins.uses) < 1 or prev.dst != ins.uses[0]:
        return
    s: int = fwd_load_idx(prev)
    if s < 0 or s == d:
        return
    if not fwd_scalar_slot(slot_tys, s) or not fwd_scalar_slot(slot_tys, d):
        return
    if slot_tys[s] != slot_tys[d]:
        return
    fwd_state_set(st, d, s)


def fwd_slot_copies(f: IRFunc, analyses: FunctionAnalyses) -> int:
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    if ir_func_has_handlers(f) == 1:
        return 0
    nslots: int = len(f.slot_tys)
    memory: SlotEffects = analyses.slots()
    if 1 in memory.escaped or 1 in memory.written:
        return 0
    ii: int = 0
    k: int = 0
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        if len(insts) == 0:
            return 0
        last: IRInst = insts[len(insts) - 1]
        # Treat noreturn runtime calls as terminators for predecessor tracking.
        if bce_terminator(last) == 0:
            return 0
        bi += 1
    preds: list[list[int]] = analyses.flow(BCE_NORETURN_RT).pred
    in_st: list[list[int]] = []
    out_st: list[list[int]] = []
    bi = 0
    while bi < nb:
        in_st.append([])
        out_st.append([])
        bi += 1
    converged: bool = False
    it: int = 0
    while it < nb * 4 + 8:
        changed: bool = False
        bi = 0
        while bi < nb:
            st: list[int] = []
            if bi != 0:
                first: bool = True
                k = 0
                while k < len(preds[bi]):
                    po: list[int] = out_st[preds[bi][k]]
                    if first:
                        st = fwd_state_copy(po)
                        first = False
                    else:
                        st = fwd_state_meet(st, po)
                    k += 1
            no: list[int] = fwd_state_copy(st)
            insts = f.blocks[bi].insts
            slot_tys: list[str] = f.slot_tys
            ii = 0
            while ii < len(insts):
                fwd_copy_step(no, insts, ii, slot_tys)
                ii += 1
            if not bce_lists_eq(st, in_st[bi]):
                in_st[bi] = fwd_state_copy(st)
                changed = True
            if not bce_lists_eq(no, out_st[bi]):
                out_st[bi] = fwd_state_copy(no)
                changed = True
            bi += 1
        if not changed:
            converged = True
            break
        it += 1
    if not converged:
        return 0
    rw_b: list[int] = []
    rw_i: list[int] = []
    rw_to: list[int] = []
    bi = 0
    while bi < nb:
        st = fwd_state_copy(in_st[bi])
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "load.slot":
                s: int = fwd_load_idx(ins)
                if s >= 0:
                    k = 0
                    while k + 1 < len(st):
                        if st[k] == s:
                            if st[k + 1] != s:
                                rw_b.append(bi)
                                rw_i.append(ii)
                                rw_to.append(st[k + 1])
                            break
                        k += 2
            fwd_copy_step(st, insts, ii, f.slot_tys)
            ii += 1
        bi += 1
    if not rw_b:
        return 0
    k = 0
    while k < len(rw_b):
        ins = f.blocks[rw_b[k]].insts[rw_i[k]]
        ins.operands.slot = rw_to[k]
        ir_inst_rebuild(ins)
        k += 1
    return 1

# Thread store.slot followed by jump/branch into a load.slot+branch block.
def fwd_thread_branches(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    nv: int = fwd_nv(f)
    use_count: list[int] = ir_zero_list(nv)
    first_block: list[int] = ir_minus_list(nv)
    last_block: list[int] = ir_minus_list(nv)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            k: int = 0
            while k < len(insts[ii].uses):
                r: int = insts[ii].uses[k]
                if r >= 0 and r < nv:
                    use_count[r] += 1
                    if first_block[r] < 0:
                        first_block[r] = bi
                    last_block[r] = bi
                k += 1
            ii += 1
        bi += 1
    has_info: list[int] = ir_zero_list(nb)
    info_slot: list[int] = ir_minus_list(nb)
    info_t1: list[int] = ir_minus_list(nb)
    info_t2: list[int] = ir_minus_list(nb)
    ci: int = 0
    while ci < nb:
        insts = f.blocks[ci].insts
        if len(insts) == 2:
            if insts[0].op == "load.slot" and insts[1].op == "branch":
                ld: IRInst = insts[0]
                br: IRInst = insts[1]
                dst: int = ld.dst
                if dst >= 0 and len(br.uses) >= 1 and br.uses[0] == dst:
                    local: bool = False
                    if use_count[dst] > 0:
                        if first_block[dst] == ci and last_block[dst] == ci:
                            local = True
                    tg: list[int] = ir_inst_bb_targets(br)
                    if local and len(tg) == 2 and tg[0] >= 0 and tg[1] >= 0:
                        has_info[ci] = 1
                        info_slot[ci] = fwd_load_idx(ld)
                        info_t1[ci] = tg[0]
                        info_t2[ci] = tg[1]
        ci += 1
    changed: int = 0
    pi: int = 0
    while pi < nb:
        insts = f.blocks[pi].insts
        if len(insts) < 2:
            pi += 1
            continue
        last: IRInst = insts[len(insts) - 1]
        prev: IRInst = insts[len(insts) - 2]
        if prev.op != "store.slot" or len(prev.uses) < 1:
            pi += 1
            continue
        sidx: int = fwd_store_idx(prev)
        if sidx < 0:
            pi += 1
            continue
        pv: int = prev.uses[0]
        if last.op == "jump":
            tg = ir_inst_bb_targets(last)
            if len(tg) == 1 and tg[0] >= 0 and tg[0] < nb and has_info[tg[0]] == 1:
                tgt: int = tg[0]
                if sidx == info_slot[tgt]:
                    e: IRInst = IRInst()
                    ir_set_branch(e, pv, info_t1[tgt], info_t2[tgt])
                    insts[len(insts) - 1] = e
                    changed = 1
                    pi += 1
                    continue
        if last.op == "branch" and len(last.uses) >= 1 and last.uses[0] == pv:
            tg = ir_inst_bb_targets(last)
            if len(tg) == 2:
                t1: int = tg[0]
                t2: int = tg[1]
                nt1: int = t1
                nt2: int = t2
                if t1 >= 0 and t1 < nb and has_info[t1] == 1 and sidx == info_slot[t1]:
                    nt1 = info_t1[t1]
                if t2 >= 0 and t2 < nb and has_info[t2] == 1 and sidx == info_slot[t2]:
                    nt2 = info_t2[t2]
                if nt1 != t1 or nt2 != t2:
                    ir_set_branch(last, pv, nt1, nt2)
                    changed = 1
        pi += 1
    return changed


# Keep eh.begin, eh.end, and eh.landing.pad blocks as roots.
def fwd_prune_unreachable(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    reach: list[int] = ir_zero_list(nb)
    work: list[int] = []
    reach[0] = 1
    work.append(0)
    b: int = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            # Keep eh.begin rooted so nested try regions stay grouped if normal exits die.
            if op in ("eh.landing.pad", "eh.end", "eh.begin"):
                if reach[b] == 0:
                    reach[b] = 1
                    work.append(b)
                break
            ii += 1
        b += 1
    while work:
        bi: int = work.pop()
        insts = f.blocks[bi].insts
        if len(insts) == 0:
            continue
        last: IRInst = insts[len(insts) - 1]
        tg: list[int] = ir_inst_bb_targets(last)
        k: int = 0
        while k < len(tg):
            t: int = tg[k]
            if t >= 0 and t < nb and reach[t] == 0:
                reach[t] = 1
                work.append(t)
            k += 1
    all_reach: bool = True
    b = 0
    while b < nb:
        if reach[b] == 0:
            all_reach = False
            break
        b += 1
    if all_reach:
        return 0
    remap: list[int] = ir_minus_list(nb)
    kept: list[IRBlock] = []
    b = 0
    while b < nb:
        if reach[b] == 1:
            remap[b] = len(kept)
            kept.append(f.blocks[b])
        b += 1
    ir_replace_blocks(f, kept)
    b = 0
    while b < len(f.blocks):
        insts = f.blocks[b].insts
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "jump":
                t = ir_inst_bb_targets(ins)[0]
                if t >= 0 and t < nb:
                    ir_set_jump(ins, remap[t])
            elif ins.op == "branch":
                tg = ir_inst_bb_targets(ins)
                if len(tg) == 2:
                    nt1 = tg[0]
                    nt2 = tg[1]
                    if nt1 >= 0 and nt1 < nb:
                        nt1 = remap[nt1]
                    if nt2 >= 0 and nt2 < nb:
                        nt2 = remap[nt2]
                    if len(ins.uses) >= 1:
                        ir_set_branch(ins, ins.uses[0], nt1, nt2)
            ii += 1
        b += 1
    return 1


def fwd_drop_dead_slot_stores(f: IRFunc) -> int:
    nslots: int = len(f.slot_tys)
    live: list[int] = ir_zero_list(nslots)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            if op in ("load.slot", "slot.addr"):
                s: int = fwd_mem_idx(insts[ii])
                if s >= 0 and s < nslots:
                    live[s] = 1
            if insts[ii].rw_slot >= 0 and insts[ii].rw_slot < nslots:
                live[insts[ii].rw_slot] = 1
            ii += 1
        bi += 1
    deleted: int = 0
    bi = 0
    while bi < len(f.blocks):
        insts = f.blocks[bi].insts
        keep: list[IRInst] = []
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            drop: bool = False
            if ins.op == "store.slot":
                s = fwd_store_idx(ins)
                if s >= 0 and s < nslots and live[s] == 0:
                    drop = True
            if drop:
                deleted += 1
            else:
                keep.append(ins)
            ii += 1
        f.blocks[bi].insts = keep
        bi += 1
    return deleted


def fwd_slot_loads_function(f: IRFunc, analyses: FunctionAnalyses) -> list[int]:
    if len(f.blocks) == 0:
        return [0, 0, 0, 0]
    fw: int = fwd_within_blocks(f, analyses)
    if fw > 0:
        analyses.invalidate_values()
    wide: int = fwd_wide_slot_loads(f, analyses)
    if wide > 0:
        analyses.invalidate_values()
    fw += wide
    copies: int = fwd_slot_copies(f, analyses)
    threaded: int = fwd_thread_branches(f)
    pruned: int = fwd_prune_unreachable(f)
    deleted: int = fwd_drop_dead_slot_stores(f)
    if copies == 1:
        deleted += fwd_dce_function(f)
    changed: int = 0
    if fw > 0 or copies == 1 or threaded == 1 or pruned == 1 or deleted > 0:
        changed = 1
    return [fw, deleted, pruned, changed]


# Intra-block store.global -> load.global forwarding across safe RC helpers only.
def fwd_global_loads_function(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    nv: int = fwd_nv(f)
    vt: list[str] = bce_vreg_tys(f)
    nglob: int = fwd_global_count(f)
    use_blocks: list[list[int]] = []
    v: int = 0
    while v < nv:
        use_blocks.append([])
        v += 1
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            k: int = 0
            while k < len(insts[ii].uses):
                r: int = insts[ii].uses[k]
                if r >= 0 and r < nv:
                    use_blocks[r].append(bi)
                k += 1
            ii += 1
        bi += 1
    total_fwd: int = 0
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        gval: list[int] = ir_minus_list(nglob)
        resolve: list[int] = ir_minus_list(nv)
        fwd_pos: list[int] = []
        fwd_from: list[int] = []
        fwd_to: list[int] = []
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "store.global":
                gi: int = fwd_store_idx(ins)
                if gi >= 0 and gi < nglob and len(ins.uses) >= 1:
                    gval[gi] = fwd_resolve_v(resolve, ins.uses[0])
            elif ins.op == "global.addr":
                gi = fwd_mem_idx(ins)
                if gi >= 0 and gi < nglob:
                    gval[gi] = -1
            elif ins.op == "load.global" and ins.dst >= 0:
                gi = fwd_load_idx(ins)
                if gi < 0 or gi >= nglob:
                    ii += 1
                    continue
                if gval[gi] < 0:
                    ii += 1
                    continue
                dst: int = ins.dst
                local: bool = True
                if len(use_blocks[dst]) == 0:
                    local = False
                else:
                    k = 0
                    while k < len(use_blocks[dst]):
                        if use_blocks[dst][k] != bi:
                            local = False
                            break
                        k += 1
                if not local:
                    ii += 1
                    continue
                to: int = fwd_resolve_v(resolve, gval[gi])
                if to < 0 or to == dst:
                    ii += 1
                    continue
                dt: str = ""
                st: str = ""
                if dst < nv:
                    dt = vt[dst]
                if to >= 0 and to < nv:
                    st = vt[to]
                if dt == "" or st == "" or dt != st:
                    ii += 1
                    continue
                resolve[dst] = to
                fwd_pos.append(ii)
                fwd_from.append(dst)
                fwd_to.append(to)
            elif not fwd_global_safe(ins):
                v = 0
                while v < nglob:
                    gval[v] = -1
                    v += 1
            ii += 1
        if fwd_pos:
            fwd_map: dict[int, int] = {}
            drop_pos: set[int] = set()
            k = 0
            while k < len(fwd_pos):
                drop_pos.add(fwd_pos[k])
                fwd_map[fwd_from[k]] = fwd_to[k]
                k += 1
            keep: list[IRInst] = []
            j: int = 0
            while j < len(insts):
                if j in drop_pos:
                    j += 1
                    continue
                cur_u: IRInst = insts[j]
                changed_u: bool = False
                for ui, uv in enumerate(cur_u.uses):
                    if uv in fwd_map and fwd_map[uv] != uv:
                        cur_u.uses[ui] = fwd_map[uv]
                        changed_u = True
                if changed_u:
                    ir_inst_rebuild(cur_u)
                keep.append(cur_u)
                j += 1
            f.blocks[bi].insts = keep
            total_fwd += len(fwd_pos)
        bi += 1
    return total_fwd


def fwd_global_count(f: IRFunc) -> int:
    n: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            if op in ("load.global", "store.global", "global.addr"):
                gi: int = fwd_mem_idx(insts[ii])
                if gi + 1 > n:
                    n = gi + 1
            ii += 1
        bi += 1
    return n


def fwd_global_safe(ins: IRInst) -> bool:
    op: str = ins.op
    if op == "call.rt":
        nm: str = bce_rt_name(ins)
        return ir_op_in(FWD_GLOBAL_SAFE_RT, nm) == 1
    if op in ("call", "call.direct", "call.extern") or op.startswith("ptr.store"):
        return False
    if op in ("vcall", "vcall.static", "super.vcall"):
        return False
    if op in ("gen.yield", "gen.await"):
        return False
    return True


def opt_pass_forward_slot_loads(m: IRModule) -> list[int]:
    """Forward stored values to redundant subsequent slot loads in ``m``.

    Mutates ``m`` in place and updates ``m.stats.forward``. Returns
    ``[fw, deleted, pruned, changed_funcs]``. Does not introduce RC operations.
    """
    fw: int = 0
    deleted: int = 0
    pruned: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = fwd_slot_loads_function(m.funcs[fi], ir_function_analyses(m, fi))
        fw += r[0]
        deleted += r[1]
        pruned += r[2]
        changed_funcs += r[3]
        fi += 1
    m.stats.forward[0] += fw
    m.stats.forward[1] += deleted
    m.stats.forward[2] += pruned
    m.stats.forward[3] += changed_funcs
    return [fw, deleted, pruned, changed_funcs]


def opt_pass_forward_global_loads(m: IRModule) -> list[int]:
    """Forward redundant global loads within basic-block regions of ``m``.

    Mutates ``m`` in place and updates ``m.stats.forward``. Returns
    ``[fw, 0, 0, changed_funcs]``. Does not introduce RC operations.
    """
    fw: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = fwd_global_loads_function(m.funcs[fi])
        if n > 0:
            changed_funcs += 1
        fw += n
        fi += 1
    m.stats.forward[0] += fw
    m.stats.forward[3] += changed_funcs
    return [fw, 0, 0, changed_funcs]


def opt_fwd_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_forward_slot_loads(m)
    return ir_emit_text(m)


def opt_fwg_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_forward_global_loads(m)
    return ir_emit_text(m)


def opt_fwd_report(stats: OptStats) -> str:
    return ("opt=forward_slot_loads forwarded=" + str(stats.forward[0]) +
            " deleted=" + str(stats.forward[1]) + " pruned_blocks=" + str(stats.forward[2]) +
            " changed_funcs=" + str(stats.forward[3]) + " xblock=off")


def opt_fwg_report(stats: OptStats) -> str:
    return ("opt=forward_global_loads forwarded=" + str(stats.forward[0]) +
            " changed_funcs=" + str(stats.forward[3]))
