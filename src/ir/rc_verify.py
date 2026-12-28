# Conservative verification of reference transfers on fresh allocations.
# Unknown calls, publications, redefinitions, aliases and non-local exceptions
# drop tracking; joins keep only facts true on every incoming path.

RCV_RC_CAP: int = 8
# Low nibble: known strong count. Upper nibble: 0 untracked, 1 pushed, 2 taken.


class RCVerifyCoverage:
    # Explicit reachable transfer sites and terminators, not a proof of cleanup
    # on implicit throws. Only ordinary returns can have full path coverage.
    def __init__(self) -> None:
        self.status: str = "skipped"
        self.reasons: list[str] = []
        self.roots: int = 0
        self.cyclic_roots: int = 0
        self.transfers: int = 0
        self.checked: int = 0
        self.normal_exits: int = 0
        self.exceptional_exits: int = 0
        self.suspensions: int = 0
        self.covered_returns: int = 0

    def limit(self, reason: str) -> None:
        if reason not in self.reasons:
            self.reasons.append(reason)


def rcv_boundary(ins: IRInst) -> str:
    op: str = ins.op
    if op in ("eh.begin", "eh.end", "eh.landing.pad", "setjmp"):
        return "exception handling"
    if op.startswith("gen."):
        return "generator"
    if op == "call.rt":
        sym: str = ins.operands.symbol
        if sym.startswith("pa_eh_") or sym.startswith("pa_handler_"):
            return "exception handling"
        if runtime_entry(sym).noreturn:
            return "non-returning runtime call"
    return ""


def rcv_transfer(ins: IRInst) -> bool:
    return ins.op == "call.rt" and runtime_entry(ins.operands.symbol).protocol in ("temp", "take", "retain", "dec")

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
    # A path-dependent alias can still retain or publish its root. Merely
    # forgetting the alias would leave a stale count on that path.
    ambiguous: set[int] = set()
    for key in st.vmap:
        if other.vmap.get(key, -1) != st.vmap[key]:
            ambiguous.add(st.vmap[key])
    for key2 in other.vmap:
        if st.vmap.get(key2, -1) != other.vmap[key2]:
            ambiguous.add(other.vmap[key2])
    for r in st.roots:
        if r not in ambiguous and r in other.roots and st.roots[r] == other.roots[r]:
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
    if rcv_boundary(ins) != "":
        rcv_drop_all(st)
        return ""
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
            # Conditional heap probes need not change the reference count.
            if sym in ("pa_rc_inc_unknown", "pa_rc_dec_unknown", "pa_rc_temp_unknown"):
                rcv_drop_used_roots(st, ins)
                if ins.dst >= 0:
                    rcv_unmap(st, ins.dst)
                return ""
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
                            return "double pa_rc_temp_take on fresh reference %" + str(ins.uses[0]) + " (protocol violation; take may miss)"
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


def ir_verify_reference_transfers(f: IRFunc, edges: list[list[int]], phase: str) -> RCVerifyCoverage:
    report: RCVerifyCoverage = RCVerifyCoverage()
    nb: int = len(f.blocks)
    if nb == 0:
        report.limit("empty function")
        return report
    if f.handler_flag == 1:
        report.limit("handler flag")
    seen: list[int] = ir_zero_list(nb)
    seen[0] = 1
    work: list[int] = [0]
    while work:
        bi: int = work.pop()
        if bi < len(edges):
            for target in edges[bi]:
                if target >= 0 and target < nb and seen[target] == 0:
                    seen[target] = 1
                    work.append(target)
    alloc_ids: list[list[int]] = []
    for block in range(nb):
        ids: list[int] = []
        alloc_ids.append(ids)
        if seen[block] == 0:
            continue
        cycle: int = -1
        for ins in f.blocks[block].insts:
            op: str = ins.op
            boundary: str = rcv_boundary(ins)
            if boundary != "":
                report.limit(boundary)
            fresh: bool = op in ("list.new", "tuple.new", "obj.new")
            if op == "call.rt":
                entry: RuntimeEntry = runtime_entry(ins.operands.symbol)
                fresh = entry.result == "fresh"
                if rcv_transfer(ins):
                    report.transfers += 1
            rid: int = -1
            if fresh and ins.dst >= 0:
                if cycle < 0:
                    cycle = 1 if rcv_in_cycle(edges, block, nb) else 0
                if cycle == 0:
                    rid = report.roots
                    report.roots += 1
                else:
                    report.cyclic_roots += 1
            ids.append(rid)
            if verify_terminator(ins):
                if op in ("return", "gen.done"):
                    report.normal_exits += 1
                elif op in ("gen.yield", "gen.await"):
                    report.suspensions += 1
                elif op == "gen.rethrow" or op == "call.rt":
                    if op == "call.rt" and not runtime_entry(ins.operands.symbol).may_raise:
                        report.normal_exits += 1
                    else:
                        report.exceptional_exits += 1
                break
    # Synthetic landing edges and resumptions do not carry the block-end
    # state. Check only fresh straight-line segments in these functions.
    local_only: bool = len(report.reasons) != 0
    if report.cyclic_roots > 0:
        report.limit("cyclic allocation")
    if report.roots == 0:
        report.limit("no eligible roots")
    if report.transfers == 0:
        report.limit("no transfers")
    if report.roots == 0 or report.transfers == 0:
        return report
    states: list[RCVerifyState] = []
    for index in range(nb):
        states.append(RCVerifyState())
    if not local_only:
        seen = ir_zero_list(nb)
        seen[0] = 1
        work.append(0)
    while work:
        bi = work.pop()
        st: RCVerifyState = rcv_copy_state(states[bi])
        insts: list[IRInst] = f.blocks[bi].insts
        for ii in range(len(alloc_ids[bi])):
            rcv_step(st, insts[ii], alloc_ids[bi][ii])
        if bi < len(edges):
            for dest in edges[bi]:
                if dest >= 0 and dest < nb:
                    if seen[dest] == 0:
                        seen[dest] = 1
                        states[dest] = rcv_copy_state(st)
                        work.append(dest)
                    else:
                        if rcv_merge_state(states[dest], st):
                            report.limit("inconsistent join")
                            work.append(dest)
                        elif len(states[dest].roots) != len(st.roots):
                            report.limit("inconsistent join")
    for bb in range(nb):
        if seen[bb] == 0:
            continue
        st = rcv_copy_state(states[bb])
        for pos in range(len(alloc_ids[bb])):
            current: IRInst = f.blocks[bb].insts[pos]
            root: int = -1
            if rcv_transfer(current) and len(current.uses) == 1:
                root = st.vmap.get(current.uses[0], -1)
            before: int = len(st.roots)
            reason: str = rcv_step(st, current, alloc_ids[bb][pos])
            if reason != "":
                raise ValueError("IR check " + phase + ": " + f.label + " bb" + str(bb) +
                                 " instruction " + str(pos) + ": " + reason + ": " + ir_inst_line(current))
            if root >= 0 and root in st.roots:
                report.checked += 1
            if current.op != "return" and len(st.roots) < before + (1 if alloc_ids[bb][pos] >= 0 else 0):
                report.limit("lost root")
    if report.checked < report.transfers:
        report.limit("untracked transfer")
    if report.checked > 0:
        report.status = "partial"
        if not report.reasons:
            report.status = "full"
            report.covered_returns = report.normal_exits
    return report
