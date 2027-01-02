# Intra-function forward available-expressions CSE.
# Keys encode load.slot as Slot(s), constants by value (floats by text pool ID),
# and sort commutative binary operands by key. store.slot kills all expressions
# transitively depending on that slot. Meet intersects predecessor out-states
# requiring matching key and vreg so replacements are defined on all paths.
# Only removes definitions whose uses remain within the same block, and skips
# functions with handlers, EH markers, or slot.addr.


# Candidate opcodes indexed into key op_id (keep in sync with cse_candidate).
CSE_OPS: list[str] = [
    "bin.add", "bin.sub", "bin.mul", "bin.div", "bin.and", "bin.or", "bin.xor",
    "bin.shl", "bin.shr", "un.neg", "un.pos", "un.bitnot", "un.not", "convert",
]

CSE_BIN_COMMUTATIVE: list[str] = ["bin.add", "bin.mul", "bin.and", "bin.or", "bin.xor"]

# bin.div is only allowed for float; floordiv/mod/pow are excluded.
CSE_BIN_SAFE: list[str] = [
    "bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or", "bin.xor",
    "bin.shl", "bin.shr",
]

# Non-heap scalar types; unlisted types are treated conservatively as heap.
CSE_NONHEAP_TYS: list[str] = [
    "int", "float", "bool", "u64", "i8", "i16", "i32", "i64",
    "u8", "u16", "u32", "unknown", "none", "None", "ptr",
]

# Definitions, memoized slot dependencies and float identities belong to
# one function. Dataflow states share this index until rewriting finishes.
class CseIndex:
    def __init__(self, nv: int) -> None:
        self.ndefs: list[int] = [0] * nv
        self.op: list[str] = [""] * nv
        self.slot: list[int] = [-1] * nv
        self.imm: list[int] = [0] * nv
        self.text: list[str] = [""] * nv
        self.a: list[int] = [-1] * nv
        self.b: list[int] = [-1] * nv
        self.c: list[int] = [-1] * nv
        self.first_use: list[int] = [-1] * nv
        self.multi_use: list[int] = [0] * nv
        self.dep_all: list[int] = [0] * nv
        self.dep_slots: list[list[int]] = []
        self.done: list[int] = [0] * nv
        self.busy: list[int] = [0] * nv
        self.floats: list[str] = [""]
        for i in range(nv):
            self.dep_slots.append([])



def cse_op_in(table: list[str], x: str) -> bool:
    return x in table


def cse_op_id(op: str) -> int:
    i: int = 0
    while i < len(CSE_OPS):
        if CSE_OPS[i] == op:
            return i
        i += 1
    raise ValueError("cse: candidate op missing from key table: " + op)


def cse_ty_class(t: str) -> int:
    if t == "":
        return 0
    if t == "int":
        return 1
    if t == "float":
        return 2
    if t == "bool":
        return 3
    return 4


def cse_heap_like(t: str) -> bool:
    if t == "":
        return True
    if t in ("str", "bytes", "complex"):
        return True
    if cse_op_in(CSE_NONHEAP_TYS, t):
        return False
    return True


def cse_candidate(ins: IRInst) -> bool:
    op: str = ins.op
    if len(op) >= 4 and op.startswith("bin."):
        if cse_heap_like(ins.typ):
            return False
        if cse_op_in(CSE_BIN_SAFE, op):
            return True
        if op == "bin.div":
            return ins.typ == "float"
        return False
    if len(op) >= 3 and op.startswith("un."):
        if cse_heap_like(ins.typ):
            return False
        return True
    if op == "convert":
        if ins.typ == "bool" or ins.typ == "int" or ins.typ == "float":
            return True
        return False
    return False


# Secondary guard alongside ir_func_has_handlers.
def cse_has_eh_markers(f: IRFunc) -> bool:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        for item in insts:
            op: str = item.op
            if op in ("eh.begin", "eh.end", "eh.landing.pad"):
                return True
        bi += 1
    return False


def cse_slot_of(ins: IRInst) -> int:
    return ins.operands.slot


def cse_defidx(ins: IRInst) -> int:
    if ins.op == "load.slot":
        return cse_slot_of(ins)
    return -1


def cse_defimm(ins: IRInst) -> int:
    if ins.op == "const.int":
        return ir_parse_int_text(ins.operands.immediate, "cse const.int")
    return 0


def cse_deftx(ins: IRInst) -> str:
    if ins.op == "const.float":
        return ins.operands.immediate
    return ""


def cse_dep_op(op: str) -> bool:
    if len(op) >= 4 and op.startswith("bin."):
        return True
    if len(op) >= 4 and op.startswith("cmp."):
        return True
    if len(op) >= 3 and op.startswith("un."):
        return True
    if op in ("convert", "mov"):
        return True
    return False


def cse_sort_uniq(xs: list[int]) -> None:
    i: int = 1
    while i < len(xs):
        j: int = i
        while j > 0:
            if xs[j - 1] > xs[j]:
                tmp: int = xs[j]
                xs[j] = xs[j - 1]
                xs[j - 1] = tmp
                j -= 1
            else:
                break
        i += 1
    i = 0
    while i + 1 < len(xs):
        if xs[i] == xs[i + 1]:
            xs.pop(i + 1)
        else:
            i += 1


# Flat dependency encoding: [all, s0, s1, ...]; slots are ignored when all == 1.
def cse_deps_empty() -> list[int]:
    r: list[int] = [0]
    return r


def cse_deps_all() -> list[int]:
    r: list[int] = [1]
    return r


# Multi-def or cyclic definitions conservatively depend on all slots.
def cse_deps_of(index: CseIndex, v: int, nv: int) -> list[int]:
    if v < 0:
        return cse_deps_empty()
    if v >= nv or index.ndefs[v] != 1 or index.busy[v] == 1:
        return cse_deps_all()
    if index.done[v] == 1:
        rr: list[int] = [index.dep_all[v]]
        k: int = 0
        while k < len(index.dep_slots[v]):
            rr.append(index.dep_slots[v][k])
            k += 1
        return rr
    index.busy[v] = 1
    op: str = index.op[v]
    allf: int = 0
    slots: list[int] = []
    if op == "load.slot":
        if index.slot[v] >= 0:
            slots.append(index.slot[v])
    elif cse_dep_op(op):
        ops: list[int] = [index.a[v], index.b[v], index.c[v]]
        k = 0
        while k < len(ops):
            d: list[int] = cse_deps_of(index, ops[k], nv)
            if d[0] == 1:
                allf = 1
            else:
                m: int = 1
                while m < len(d):
                    slots.append(d[m])
                    m += 1
            k += 1
    index.busy[v] = 0
    if allf == 0:
        cse_sort_uniq(slots)
    index.dep_all[v] = allf
    while len(index.dep_slots[v]) > 0:
        index.dep_slots[v].pop()
    k = 0
    while k < len(slots):
        index.dep_slots[v].append(slots[k])
        k += 1
    index.done[v] = 1
    res: list[int] = [allf]
    k = 0
    while k < len(slots):
        res.append(slots[k])
        k += 1
    return res


def cse_merge_deps(index: CseIndex, a: int, b: int, c: int, nv: int) -> list[int]:
    r: list[int] = cse_deps_of(index, a, nv)
    allf: int = r[0]
    slots: list[int] = []
    k: int = 1
    while k < len(r):
        slots.append(r[k])
        k += 1
    ops: list[int] = [b, c]
    k = 0
    while k < len(ops):
        if allf == 1:
            k += 1
            continue
        d: list[int] = cse_deps_of(index, ops[k], nv)
        if d[0] == 1:
            allf = 1
        else:
            m: int = 1
            while m < len(d):
                slots.append(d[m])
                m += 1
        k += 1
    if allf == 0:
        cse_sort_uniq(slots)
    out: list[int] = [allf]
    k = 0
    while k < len(slots):
        out.append(slots[k])
        k += 1
    return out


def cse_slot_has(slots: list[int], s: int) -> bool:
    lo: int = 0
    hi: int = len(slots)
    while lo < hi:
        mid: int = (lo + hi) // 2
        if slots[mid] < s:
            lo = mid + 1
        else:
            hi = mid
    if lo < len(slots) and slots[lo] == s:
        return True
    return False


# Sorted map from 8-int key [op_id, tyk, ak, av, atx, bk, bv, btx] to vreg.
# tx is the float text pool ID (0 for non-floats).
class CseState:
    def __init__(self) -> None:
        self.keys: list[list[int]] = []
        self.vals: list[int] = []
        self.depall: list[int] = []
        self.depsl: list[list[int]] = []


def cse_state_new() -> CseState:
    return CseState()


# Shallow copy; key and depsl entries are immutable after insertion.
def cse_state_copy(a: CseState) -> CseState:
    r: CseState = CseState()
    i: int = 0
    while i < len(a.keys):
        r.keys.append(a.keys[i])
        r.vals.append(a.vals[i])
        r.depall.append(a.depall[i])
        r.depsl.append(a.depsl[i])
        i += 1
    return r


def cse_key_eq(x: list[int], y: list[int]) -> bool:
    i: int = 0
    while i < 8:
        if x[i] != y[i]:
            return False
        i += 1
    return True


def cse_key_lt(x: list[int], y: list[int]) -> bool:
    i: int = 0
    while i < 8:
        if x[i] < y[i]:
            return True
        if x[i] > y[i]:
            return False
        i += 1
    return False


def cse_state_find(st: CseState, key: list[int]) -> int:
    lo: int = 0
    hi: int = len(st.keys)
    while lo < hi:
        mid: int = (lo + hi) // 2
        if cse_key_lt(st.keys[mid], key):
            lo = mid + 1
        else:
            hi = mid
    if lo < len(st.keys) and cse_key_eq(st.keys[lo], key):
        return lo
    return -1


def cse_state_add(st: CseState, key: list[int], v: int, depall: int,
                  depsl: list[int]) -> None:
    pos: int = 0
    while pos < len(st.keys) and cse_key_lt(st.keys[pos], key):
        pos += 1
    st.keys.insert(pos, key)
    st.vals.insert(pos, v)
    st.depall.insert(pos, depall)
    st.depsl.insert(pos, depsl)


def cse_state_kill(st: CseState, s: int) -> None:
    i: int = 0
    while i < len(st.keys):
        hit: bool = False
        if st.depall[i] == 1:
            hit = True
        elif cse_slot_has(st.depsl[i], s):
            hit = True
        if hit:
            st.keys.pop(i)
            st.vals.pop(i)
            st.depall.pop(i)
            st.depsl.pop(i)
        else:
            i += 1


# Compares keys and vregs only (ignores deps); both states are sorted by key.
def cse_state_same(x: CseState, y: CseState) -> bool:
    if len(x.keys) != len(y.keys):
        return False
    i: int = 0
    while i < len(x.keys):
        if not cse_key_eq(x.keys[i], y.keys[i]):
            return False
        if x.vals[i] != y.vals[i]:
            return False
        i += 1
    return True


def cse_state_meet(st: CseState, other: CseState) -> CseState:
    r: CseState = CseState()
    i: int = 0
    while i < len(st.keys):
        pos: int = cse_state_find(other, st.keys[i])
        if pos >= 0 and other.vals[pos] == st.vals[i]:
            r.keys.append(st.keys[i])
            r.vals.append(st.vals[i])
            r.depall.append(st.depall[i])
            r.depsl.append(st.depsl[i])
        i += 1
    return r


# Operand kind: 0=reg, 1=slot, 2=const.int, 3=const.float.
def cse_ftxt_id(index: CseIndex, txt: str) -> int:
    i: int = 1
    while i < len(index.floats):
        if index.floats[i] == txt:
            return i
        i += 1
    index.floats.append(txt)
    return len(index.floats) - 1


def cse_encode(index: CseIndex, v: int, nv: int) -> list[int]:
    if v < 0:
        zero: list[int] = [2, 0, 0]
        return zero
    if v < nv and index.ndefs[v] == 1:
        op: str = index.op[v]
        if op == "load.slot" and index.slot[v] >= 0:
            sl: list[int] = [1, index.slot[v], 0]
            return sl
        if op == "const.int":
            ci: list[int] = [2, index.imm[v], 0]
            return ci
        if op == "const.float":
            cf: list[int] = [3, 0, cse_ftxt_id(index, index.text[v])]
            return cf
    reg: list[int] = [0, v, 0]
    return reg


def cse_opnd_lt(x: list[int], y: list[int]) -> bool:
    i: int = 0
    while i < 3:
        if x[i] < y[i]:
            return True
        if x[i] > y[i]:
            return False
        i += 1
    return False


def cse_make_key(index: CseIndex, ins: IRInst, a: int, b: int, nv: int) -> list[int]:
    key: list[int] = [cse_op_id(ins.op), cse_ty_class(ins.typ)]
    oa: list[int] = cse_encode(index, a, nv)
    ob: list[int] = cse_encode(index, b, nv)
    if cse_op_in(CSE_BIN_COMMUTATIVE, ins.op):
        if cse_opnd_lt(ob, oa):
            tmp: list[int] = oa
            oa = ob
            ob = tmp
    k: int = 0
    while k < 3:
        key.append(oa[k])
        k += 1
    k = 0
    while k < 3:
        key.append(ob[k])
        k += 1
    return key


def cse_rn_idx(rf: list[int], v: int) -> int:
    for i, item in enumerate(rf):
        if item == v:
            return i
    return -1


def cse_rn(rf: list[int], rt: list[int], v: int) -> int:
    if v < 0:
        return v
    guard: int = 0
    while guard < 32:
        p: int = cse_rn_idx(rf, v)
        if p < 0:
            break
        v = rt[p]
        guard += 1
    return v


def cse_rename_reads(ins: IRInst, rf: list[int], rt: list[int]) -> None:
    changed: bool = False
    for i, reg in enumerate(ins.uses):
        replacement: int = cse_rn(rf, rt, reg)
        if reg != replacement:
            ins.uses[i] = replacement
            changed = True
    if changed:
        ir_inst_rebuild(ins)

def cse_build_index(index: CseIndex, f: IRFunc, nv: int) -> None:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            k: int = 0
            while k < len(ins.uses):
                v: int = ins.uses[k]
                if v >= 0 and v < nv:
                    if index.first_use[v] < 0:
                        index.first_use[v] = bi
                    elif index.first_use[v] != bi:
                        index.multi_use[v] = 1
                k += 1
            dst: int = ins.dst
            if dst >= 0 and dst < nv:
                index.ndefs[dst] += 1
                index.op[dst] = ins.op
                index.slot[dst] = cse_defidx(ins)
                index.imm[dst] = cse_defimm(ins)
                index.text[dst] = cse_deftx(ins)
                index.a[dst] = -1
                index.b[dst] = -1
                index.c[dst] = -1
                if len(ins.uses) > 0:
                    index.a[dst] = ins.uses[0]
                if len(ins.uses) > 1:
                    index.b[dst] = ins.uses[1]
                if len(ins.uses) > 2:
                    index.c[dst] = ins.uses[2]
            ii += 1
        bi += 1


# Explicit jump/branch edges only; no layout fallthrough.
def cse_succ(f: IRFunc) -> list[list[int]]:
    nb: int = len(f.blocks)
    succ: list[list[int]] = []
    i: int = 0
    while i < nb:
        succ.append([])
        i += 1
    i = 0
    while i < nb:
        insts: list[IRInst] = f.blocks[i].insts
        tg: list[int] = []
        if insts:
            t: IRInst = insts[len(insts) - 1]
            if t.op == "jump":
                tg = ir_inst_bb_targets(t)
                if tg[0] >= 0 and tg[0] < nb:
                    succ[i].append(tg[0])
            elif t.op == "branch":
                tg = ir_inst_bb_targets(t)
                if tg[0] >= 0 and tg[0] < nb:
                    succ[i].append(tg[0])
                if tg[1] >= 0 and tg[1] < nb:
                    succ[i].append(tg[1])
        i += 1
    return succ


# transform=0 computes out-state while tracking renames; transform=1 applies deletions.
def cse_process(index: CseIndex, f: IRFunc, b: IRBlock, st: CseState, transform: int, bi: int,
                nv: int) -> int:
    rf: list[int] = []
    rt: list[int] = []
    dead: list[int] = []
    insts: list[IRInst] = b.insts
    i: int = 0
    while i < len(insts):
        ins: IRInst = insts[i]
        a: int = -1
        bb: int = -1
        c: int = -1
        if len(ins.uses) > 0:
            a = ins.uses[0]
        if len(ins.uses) > 1:
            bb = ins.uses[1]
        if len(ins.uses) > 2:
            c = ins.uses[2]
        a = cse_rn(rf, rt, a)
        bb = cse_rn(rf, rt, bb)
        c = cse_rn(rf, rt, c)
        if transform == 1:
            cse_rename_reads(ins, rf, rt)
        if ins.rw_slot >= 0:
            cse_state_kill(st, ins.rw_slot)
        if ins.op == "store.slot":
            s: int = cse_slot_of(ins)
            if s >= 0:
                cse_state_kill(st, s)
                i += 1
                continue
        dst: int = ins.dst
        if dst < 0 or dst >= nv or index.ndefs[dst] != 1:
            i += 1
            continue
        if not cse_candidate(ins):
            i += 1
            continue
        # Only delete definitions whose uses stay within this block.
        local_use: bool = False
        if index.first_use[dst] < 0:
            local_use = True
        elif index.first_use[dst] == bi and index.multi_use[dst] == 0:
            local_use = True
        key: list[int] = cse_make_key(index, ins, a, bb, nv)
        pos: int = cse_state_find(st, key)
        if pos >= 0 and st.vals[pos] != dst and local_use:
            rf.append(dst)
            rt.append(st.vals[pos])
            if transform == 1:
                dead.append(i)
            i += 1
            continue
        if pos < 0:
            dep: list[int] = cse_merge_deps(index, a, bb, c, nv)
            dsl: list[int] = []
            k: int = 1
            while k < len(dep):
                dsl.append(dep[k])
                k += 1
            cse_state_add(st, key, dst, dep[0], dsl)
        i += 1
    if transform == 1 and len(dead) > 0:
        kept: list[IRInst] = []
        di: int = 0
        k = 0
        while k < len(b.insts):
            if di < len(dead) and dead[di] == k:
                di += 1
            else:
                kept.append(b.insts[k])
            k += 1
        b.insts = kept
        return len(dead)
    return 0


def cse_run_function(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    nv: int = ir_func_vreg_count(f)
    if nb == 0 or nv == 0:
        return 0
    if ir_func_has_handlers(f) == 1:
        return 0
    if cse_has_eh_markers(f):
        return 0
    # Indirect writes via slot.addr invalidate slot dependency tracking.
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        for item in insts:
            if item.op == "slot.addr":
                return 0
        bi += 1
    index: CseIndex = CseIndex(nv)
    cse_build_index(index, f, nv)
    succ: list[list[int]] = cse_succ(f)
    pred: list[list[int]] = []
    bi = 0
    while bi < nb:
        pred.append([])
        bi += 1
    bi = 0
    while bi < nb:
        k: int = 0
        while k < len(succ[bi]):
            pred[succ[bi][k]].append(bi)
            k += 1
        bi += 1
    in_states: list[CseState] = []
    out_states: list[CseState] = []
    ready: list[int] = []
    bi = 0
    while bi < nb:
        in_states.append(cse_state_new())
        out_states.append(cse_state_new())
        ready.append(0)
        bi += 1
    # Entry block always starts empty.
    ready[0] = 1
    st0: CseState = cse_state_new()
    cse_process(index, f, f.blocks[0], st0, 0, 0, nv)
    out_states[0] = st0
    work: list[int] = []
    k = 0
    while k < len(succ[0]):
        work.append(succ[0][k])
        k += 1
    wpos: int = 0
    while wpos < len(work):
        b: int = work[wpos]
        wpos += 1
        if b == 0:
            continue
        st: CseState = cse_state_new()
        first: bool = True
        pi: int = 0
        while pi < len(pred[b]):
            p: int = pred[b][pi]
            if ready[p] == 0:
                pi += 1
                continue
            if first:
                st = cse_state_copy(out_states[p])
                first = False
            else:
                st = cse_state_meet(st, out_states[p])
            pi += 1
        if first:
            continue
        if ready[b] == 1 and cse_state_same(st, in_states[b]):
            continue
        in_states[b] = st
        o: CseState = cse_state_copy(st)
        cse_process(index, f, f.blocks[b], o, 0, b, nv)
        changed: bool = False
        if ready[b] == 0:
            changed = True
        elif not cse_state_same(o, out_states[b]):
            changed = True
        ready[b] = 1
        out_states[b] = o
        if changed:
            k = 0
            while k < len(succ[b]):
                work.append(succ[b][k])
                k += 1
    deleted: int = 0
    for block_id in range(nb):
        if ready[block_id] == 1:
            st = cse_state_copy(in_states[block_id])
            deleted += cse_process(index, f, f.blocks[block_id], st, 1, block_id, nv)
    return deleted


def cse_slot_load_def(insts: list[IRInst], limit: int, v: int) -> tuple[int, int]:
    # Returns (def_pos, slot_idx) if v is defined by load.slot in insts[:limit], else (-1, -1).
    k: int = limit - 1
    while k >= 0:
        ins: IRInst = insts[k]
        if ins.dst == v:
            if ins.op == "load.slot" and ins.operands.slot >= 0:
                return (k, ins.operands.slot)
            return (-1, -1)
        k -= 1
    return (-1, -1)


def cse_bytes_pair_clean(insts: list[IRInst], start: int, end: int, sb: int, si: int) -> bool:
    k: int = start
    while k < end:
        ins: IRInst = insts[k]
        op: str = ins.op
        if op == "store.slot" and (ins.operands.slot == sb or ins.operands.slot == si):
            return False
        if op in ("call", "call.direct", "call.extern", "vcall", "vcall.static",
                  "super.vcall", "setjmp", "gen.yield", "gen.await", "raise") or op.startswith("ptr.store"):
            return False
        if op == "call.rt" and (ins.rw_slot == sb or ins.rw_slot == si):
            return False
        if op == "call.rt" and ins.operands.symbol != "pa_bytes_at":
            return False
        k += 1
    return True


def cse_bytes_at_pred_forward(f: IRFunc) -> int:
    # Forward pa_bytes_at(b_slot, i_slot) from all predecessors into a successor
    # block (e.g. rotated `while b[i] != K:` header/latch into loop body).
    nb: int = len(f.blocks)
    ns: int = len(f.slot_tys)
    if nb < 2 or ns < 2:
        return 0
    if ir_func_has_handlers(f) == 1 or cse_has_eh_markers(f):
        return 0
    for blk in f.blocks:
        for ins in blk.insts:
            if ins.op == "slot.addr" or ins.op.startswith("ptr.store"):
                return 0
    succ: list[list[int]] = cse_succ(f)
    pred: list[list[int]] = []
    bi: int = 0
    while bi < nb:
        pred.append([])
        bi += 1
    bi = 0
    while bi < nb:
        for t in succ[bi]:
            if bi not in pred[t]:
                pred[t].append(bi)
        bi += 1
    changed: int = 0
    bi = 1
    while bi < nb and changed < 16:
        ps: list[int] = pred[bi]
        if len(ps) == 0 or len(ps) > 4 or bi in ps:
            bi += 1
            continue
        binsts: list[IRInst] = f.blocks[bi].insts
        # Locate first pa_bytes_at(load sb, load si) near top of bi with no intervening writes/calls.
        b_idx: int = -1
        sb: int = -1
        si: int = -1
        k: int = 0
        while k < len(binsts):
            ins: IRInst = binsts[k]
            op: str = ins.op
            if (op == "call.rt" and ins.operands.symbol == "pa_bytes_at" and
                    len(ins.uses) == 2 and ins.dst >= 0):
                pb, sb_cand = cse_slot_load_def(binsts, k, ins.uses[0])
                pi, si_cand = cse_slot_load_def(binsts, k, ins.uses[1])
                if (pb >= 0 and pi >= 0 and sb_cand < ns and si_cand < ns and
                        f.slot_tys[sb_cand] == "bytes" and f.slot_tys[si_cand] == "int" and
                        cse_bytes_pair_clean(binsts, 0, k, sb_cand, si_cand)):
                    b_idx = k
                    sb = sb_cand
                    si = si_cand
                    break
            if op in ("call", "call.direct", "call.rt", "call.extern", "vcall",
                      "vcall.static", "super.vcall", "setjmp", "store.slot") or op.startswith("ptr.store"):
                break
            k += 1
        if b_idx < 0:
            bi += 1
            continue
        # Verify every predecessor computes pa_bytes_at(sb, si) without later modifying sb/si.
        p_sites: list[tuple[int, int, int]] = []
        all_ok: bool = True
        for p in ps:
            pinsts: list[IRInst] = f.blocks[p].insts
            found_p: int = -1
            found_dst: int = -1
            j: int = len(pinsts) - 1
            while j >= 0:
                pj: IRInst = pinsts[j]
                if (pj.op == "call.rt" and pj.operands.symbol == "pa_bytes_at" and
                        len(pj.uses) == 2 and pj.dst >= 0):
                    ppb, psb = cse_slot_load_def(pinsts, j, pj.uses[0])
                    ppi, psi = cse_slot_load_def(pinsts, j, pj.uses[1])
                    if (ppb >= 0 and ppi >= 0 and psb == sb and psi == si and
                            cse_bytes_pair_clean(pinsts, ppb + 1, j, sb, si) and
                            cse_bytes_pair_clean(pinsts, ppi + 1, j, sb, si) and
                            cse_bytes_pair_clean(pinsts, j + 1, len(pinsts), sb, si)):
                        found_p = j
                        found_dst = pj.dst
                        break
                j -= 1
            if found_p < 0:
                all_ok = False
                break
            p_sites.append((p, found_p, found_dst))
        if not all_ok:
            bi += 1
            continue
        s_tmp: int = len(f.slot_tys)
        f.slot_tys.append("int")
        ns += 1
        for p, p_idx, p_dst in p_sites:
            pinsts = f.blocks[p].insts
            p_line: int = pinsts[p_idx].line
            st_ins: IRInst = ir_make("store.slot", -1, "", [p_dst], s_tmp, p_line)
            pinsts.insert(p_idx + 1, st_ins)
        b_ins: IRInst = binsts[b_idx]
        binsts[b_idx] = ir_make("load.slot", b_ins.dst, "int", [], s_tmp, b_ins.line)
        changed += 1
        bi += 1
    return changed


def cse_bytes_at_dom(f: IRFunc, analyses: FunctionAnalyses) -> int:
    # Dominator-tree CSE for immutable bytes reads pa_bytes_at(load sb, iv).
    nb: int = len(f.blocks)
    ns: int = len(f.slot_tys)
    if nb < 2 or ns < 1:
        return 0
    if ir_func_has_handlers(f) == 1 or cse_has_eh_markers(f):
        return 0
    flow: FlowFacts = analyses.normal()
    if len(flow.pred[0]) > 0:
        return 0
    nv: int = ir_func_vreg_count(f)
    def_cnt: list[int] = ir_zero_list(nv)
    slot_writes_post: list[int] = ir_zero_list(ns)
    entry_store_pos: list[int] = ir_minus_list(ns)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "slot.addr" or ins.op.startswith("ptr.store"):
                return 0
            if ins.dst >= 0 and ins.dst < nv:
                def_cnt[ins.dst] += 1
            if ins.op == "store.slot":
                s: int = ins.operands.slot
                if s >= 0 and s < ns:
                    if bi == 0 and entry_store_pos[s] < 0:
                        entry_store_pos[s] = ii
                    elif len(flow.succ[bi]) > 0:
                        # Stores in terminal exit blocks cannot reach any other block.
                        slot_writes_post[s] = 1
            elif ins.op == "call.rt" and ins.rw_slot >= 0 and ins.rw_slot < ns:
                slot_writes_post[ins.rw_slot] = 1
            ii += 1
        bi += 1
    vreg_bslot: list[int] = ir_minus_list(nv)
    bi = 0
    while bi < nb:
        for ins in f.blocks[bi].insts:
            if ins.op == "load.slot" and ins.dst >= 0 and ins.dst < nv and def_cnt[ins.dst] == 1:
                s = ins.operands.slot
                if s >= 0 and s < ns and f.slot_tys[s] == "bytes" and slot_writes_post[s] == 0:
                    vreg_bslot[ins.dst] = s
        bi += 1
    # Group candidate sites by (sb, iv) -> list of (block, pos, dst).
    groups: dict[str, list[tuple[int, int, int]]] = {}
    bi = 0
    while bi < nb:
        if flow.reach[bi] == 1 and len(flow.succ[bi]) > 0:
            insts = f.blocks[bi].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                if (ins.op == "call.rt" and ins.operands.symbol == "pa_bytes_at" and
                        len(ins.uses) == 2 and ins.dst >= 0):
                    bv: int = ins.uses[0]
                    iv: int = ins.uses[1]
                    if bv >= 0 and bv < nv and iv >= 0 and iv < nv and def_cnt[iv] == 1:
                        sb: int = vreg_bslot[bv]
                        if sb >= 0 and (bi != 0 or ii > entry_store_pos[sb]):
                            key: str = str(sb) + ":" + str(iv)
                            if key not in groups:
                                groups[key] = []
                            groups[key].append((bi, ii, ins.dst))
                ii += 1
        bi += 1
    if len(groups) == 0:
        return 0
    dom: list[list[int]] = flow.dominators()
    changed: int = 0
    for key in groups:
        sites: list[tuple[int, int, int]] = groups[key]
        if len(sites) < 2:
            continue
        roots: list[tuple[int, int, int]] = []
        i_a: int = 0
        while i_a < len(sites):
            sa_b, sa_i, sa_d = sites[i_a]
            dominated: bool = False
            i_b: int = 0
            while i_b < len(sites):
                if i_b != i_a:
                    sb_b, sb_i, sb_d = sites[i_b]
                    if (sb_b == sa_b and sb_i < sa_i) or (sb_b != sa_b and ir_dominates(dom, sb_b, sa_b)):
                        dominated = True
                        break
                i_b += 1
            if not dominated:
                roots.append((sa_b, sa_i, sa_d))
            i_a += 1
        for s_b, s_i, s_d in sites:
            rep_d: int = -1
            for r_b, r_i, r_d in roots:
                if (r_b == s_b and r_i < s_i) or (r_b != s_b and ir_dominates(dom, r_b, s_b)):
                    rep_d = r_d
                    break
            if rep_d >= 0:
                b_ins: IRInst = f.blocks[s_b].insts[s_i]
                f.blocks[s_b].insts[s_i] = ir_make("mov", s_d, "int", [rep_d], -1, b_ins.line)
                changed += 1
    return changed


def opt_pass_cse(m: IRModule) -> list[int]:
    """Eliminate redundant common subexpressions within each function in ``m``.

    Mutates ``m`` in place and updates ``m.stats.cse``. Returns
    ``[0, 0, deleted, changed_funcs]``. Does not introduce RC operations.
    """
    deleted: int = 0
    changed: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        f: IRFunc = m.funcs[fi]
        removed: int = cse_run_function(f)
        removed += cse_bytes_at_pred_forward(f)
        dom_rm: int = cse_bytes_at_dom(f, ir_function_analyses(m, fi))
        removed += dom_rm
        if removed > 0:
            deleted += removed
            changed += 1
        fi += 1
    m.stats.cse[0] += deleted
    m.stats.cse[1] += changed
    return [0, 0, deleted, changed]


def opt_cse_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_cse(m)
    return ir_emit_text(m)


def opt_cse_report(stats: OptStats) -> str:
    return ("opt=cse deleted=" + str(stats.cse[0]) + " changed_funcs=" +
            str(stats.cse[1]))
