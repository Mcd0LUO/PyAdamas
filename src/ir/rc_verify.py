# Conservative verification of reference transfers on fresh allocations.
# Unknown calls, publications, redefinitions, aliases and non-local exceptions
# drop tracking; joins keep only facts true on every incoming path.

RCV_RC_CAP: int = 8
# Low nibble: known strong count. Upper nibble: 0 untracked, 1 pushed, 2 taken.


class RCVerifyState:
    def __init__(self) -> None:
        self.vmap: dict[int, int] = {}
        self.roots: dict[int, int] = {}


def rcv_copy_state(st: RCVerifyState) -> RCVerifyState:
    out: RCVerifyState = RCVerifyState()
    for v in st.vmap:
        out.vmap[v] = st.vmap[v]
    for r in st.roots:
        out.roots[r] = st.roots[r]
    return out


def rcv_drop_root(st: RCVerifyState, root: int) -> None:
    nr: dict[int, int] = {}
    for r in st.roots:
        if r != root:
            nr[r] = st.roots[r]
    st.roots = nr
    nv: dict[int, int] = {}
    for v in st.vmap:
        if st.vmap[v] != root:
            nv[v] = st.vmap[v]
    st.vmap = nv


def rcv_drop_all(st: RCVerifyState) -> None:
    st.vmap = {}
    st.roots = {}


def rcv_unmap(st: RCVerifyState, v: int) -> None:
    if v in st.vmap:
        nv: dict[int, int] = {}
        for k in st.vmap:
            if k != v:
                nv[k] = st.vmap[k]
        st.vmap = nv


def rcv_merge_state(st: RCVerifyState, other: RCVerifyState) -> bool:
    nr: dict[int, int] = {}
    for r in st.roots:
        if r in other.roots and st.roots[r] == other.roots[r]:
            nr[r] = st.roots[r]
    nv: dict[int, int] = {}
    for v in st.vmap:
        if v in other.vmap and st.vmap[v] == other.vmap[v]:
            root: int = st.vmap[v]
            if root in nr:
                nv[v] = root
    changed: bool = len(nr) != len(st.roots) or len(nv) != len(st.vmap)
    st.roots = nr
    st.vmap = nv
    return changed


def rcv_drop_used_roots(st: RCVerifyState, ins: IRInst) -> None:
    k: int = 0
    while k < len(ins.uses):
        root: int = st.vmap.get(ins.uses[k], -1)
        if root >= 0:
            rcv_drop_root(st, root)
        k += 1


def rcv_reaches(edges: list[list[int]], start: int, target: int, nb: int) -> bool:
    if start < 0 or start >= nb:
        return False
    seen: list[int] = ir_zero_list(nb)
    stack: list[int] = [start]
    while stack:
        x: int = stack.pop()
        if x < 0 or x >= nb or seen[x] == 1:
            continue
        if x == target:
            return True
        seen[x] = 1
        if x < len(edges):
            k: int = 0
            while k < len(edges[x]):
                stack.append(edges[x][k])
                k += 1
    return False


def rcv_in_cycle(edges: list[list[int]], block: int, nb: int) -> bool:
    if block < 0 or block >= nb or block >= len(edges):
        return False
    k: int = 0
    while k < len(edges[block]):
        succ: int = edges[block][k]
        if succ == block:
            return True
        if rcv_reaches(edges, succ, block, nb):
            return True
        k += 1
    return False


def rcv_step(st: RCVerifyState, ins: IRInst, root_id: int) -> str:
    op: str = ins.op
    if root_id >= 0:
        # New allocation: its operands are captured/published into the new object.
        rcv_drop_used_roots(st, ins)
        st.roots[root_id] = 1
        if ins.dst >= 0:
            st.vmap[ins.dst] = root_id
        return ""
    if op == "mov":
        if len(ins.uses) != 1:
            rcv_drop_used_roots(st, ins)
            if ins.dst >= 0:
                rcv_unmap(st, ins.dst)
            return ""
        src_root: int = st.vmap.get(ins.uses[0], -1)
        if src_root >= 0 and src_root not in st.roots:
            src_root = -1
        if ins.dst >= 0:
            if src_root >= 0:
                st.vmap[ins.dst] = src_root
            else:
                rcv_unmap(st, ins.dst)
        return ""
    if op in ("call.direct", "call.rt", "call.extern", "vcall", "vcall.static",
              "call", "super.vcall", "import.module"):
        if op == "call.rt":
            sym: str = ins.operands.symbol
            protocol: str = runtime_entry(sym).protocol
            if protocol == "temp":
                if len(ins.uses) == 1:
                    root: int = st.vmap.get(ins.uses[0], -1)
                    if root >= 0 and root in st.roots:
                        code: int = st.roots[root]
                        if code // 16 == 1:
                            # More than one outstanding push cannot be encoded.
                            rcv_drop_root(st, root)
                        else:
                            st.roots[root] = 16 + (code % 16)
                else:
                    rcv_drop_used_roots(st, ins)
                if ins.dst >= 0:
                    rcv_unmap(st, ins.dst)
                return ""
            if protocol == "take":
                if len(ins.uses) == 1:
                    root = st.vmap.get(ins.uses[0], -1)
                    if root >= 0 and root in st.roots:
                        code = st.roots[root]
                        temp: int = code // 16
                        if temp == 2:
                            return "double pa_rc_temp_take on fresh reference %" + str(ins.uses[0])
                        st.roots[root] = 32 + (code % 16)
                else:
                    rcv_drop_used_roots(st, ins)
                if ins.dst >= 0:
                    rcv_unmap(st, ins.dst)
                return ""
            if protocol == "retain":
                if len(ins.uses) == 1:
                    root = st.vmap.get(ins.uses[0], -1)
                    if root >= 0 and root in st.roots:
                        code = st.roots[root]
                        rc: int = code % 16
                        temp = code // 16
                        if rc <= 0 or rc >= RCV_RC_CAP:
                            rcv_drop_root(st, root)
                        else:
                            st.roots[root] = temp * 16 + (rc + 1)
                else:
                    rcv_drop_used_roots(st, ins)
                if ins.dst >= 0:
                    rcv_unmap(st, ins.dst)
                return ""
            if protocol == "dec":
                if len(ins.uses) == 1:
                    root = st.vmap.get(ins.uses[0], -1)
                    if root >= 0 and root in st.roots:
                        code = st.roots[root]
                        rc = code % 16
                        temp = code // 16
                        if rc <= 0:
                            return "double pa_rc_dec on fresh reference %" + str(ins.uses[0])
                        st.roots[root] = temp * 16 + (rc - 1)
                else:
                    rcv_drop_used_roots(st, ins)
                if ins.dst >= 0:
                    rcv_unmap(st, ins.dst)
                return ""
            if sym in ("pa_rc_cleanup", "pa_rc_shutdown", "pa_gc_shutdown", "pa_vt_shutdown"):
                rcv_drop_all(st)
                if ins.dst >= 0:
                    rcv_unmap(st, ins.dst)
                return ""
        rcv_drop_used_roots(st, ins)
        if ins.dst >= 0:
            rcv_unmap(st, ins.dst)
        return ""
    if op == "branch" or op == "len" or op.startswith("cmp.") or op.startswith("index.get") or op.startswith("field.get") or op.startswith("ptr.load"):
        if ins.dst >= 0:
            rcv_unmap(st, ins.dst)
        return ""
    # Publication, writes, and unknown operations invalidate tracked fresh roots.
    rcv_drop_used_roots(st, ins)
    if ins.dst >= 0:
        rcv_unmap(st, ins.dst)
    return ""


def ir_verify_reference_transfers(f: IRFunc, edges: list[list[int]], phase: str) -> None:
    nb: int = len(f.blocks)
    if nb == 0:
        return
    if f.handler_flag == 1:
        return
    alloc_ids: list[list[int]] = []
    root_count: int = 0
    has_transfer: bool = False
    skip: bool = False
    bi: int = 0
    while bi < nb:
        cycle: int = -1
        ids: list[int] = []
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            op: str = ins.op
            if op in ("eh.begin", "eh.end", "eh.landing.pad", "setjmp") or op.startswith("gen."):
                skip = True
            if op == "call.rt":
                sym: str = ins.operands.symbol
                if runtime_entry(sym).protocol in ("temp", "take", "retain", "dec"):
                    has_transfer = True
                if sym.startswith("pa_eh_") or sym.startswith("pa_handler_") or verify_terminator(ins):
                    skip = True
            rid: int = -1
            if op in ("list.new", "tuple.new", "obj.new") and ins.dst >= 0:
                if cycle < 0:
                    cycle = 1 if rcv_in_cycle(edges, bi, nb) else 0
                if cycle == 0:
                    rid = root_count
                    root_count += 1
            ids.append(rid)
            ii += 1
        alloc_ids.append(ids)
        bi += 1
    if skip or root_count == 0 or not has_transfer:
        return
    states: list[RCVerifyState] = []
    bi = 0
    while bi < nb:
        states.append(RCVerifyState())
        bi += 1
    seen: list[int] = ir_zero_list(nb)
    seen[0] = 1
    work: list[int] = [0]
    while work:
        bi = work.pop()
        st: RCVerifyState = rcv_copy_state(states[bi])
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            rcv_step(st, ins, alloc_ids[bi][ii])
            if verify_terminator(ins):
                break
            ii += 1
        if bi < len(edges):
            k: int = 0
            while k < len(edges[bi]):
                target: int = edges[bi][k]
                if target >= 0 and target < nb:
                    if seen[target] == 0:
                        seen[target] = 1
                        states[target] = rcv_copy_state(st)
                        work.append(target)
                    else:
                        if rcv_merge_state(states[target], st):
                            work.append(target)
                k += 1
    bi = 0
    while bi < nb:
        if seen[bi] == 1:
            st = rcv_copy_state(states[bi])
            insts = f.blocks[bi].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                reason: str = rcv_step(st, ins, alloc_ids[bi][ii])
                if reason != "":
                    raise ValueError("IR check " + phase + ": " + f.label + " bb" + str(bi) +
                                     " instruction " + str(ii) + ": " + reason + ": " + ir_inst_line(ins))
                if verify_terminator(ins):
                    break
                ii += 1
        bi += 1
