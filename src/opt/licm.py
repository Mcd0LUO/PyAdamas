# Loop-invariant code motion into newly appended loop preheaders.
# Skips exception-protected and generator functions; excludes heap-typed
# slots, addressed slots, and potentially raising operations.

# Conservative non-heap allowlist; unlisted types are treated as heap.
LICM_NONHEAP: list[str] = ["int", "bool", "float", "None", "unknown",
                           "i8", "i16", "i32", "u8", "u16", "u32", "u64",
                           "ptr", "method"]

# Must include indirect `call` so loop-local load.global is not hoisted.
LICM_CALL_OPS: list[str] = ["call.direct", "call.rt", "vcall", "vcall.static", "call", "super.vcall"]
# Potentially raising ops; index.get.unchecked does not raise.
LICM_RAISE_OPS: list[str] = ["index.get", "index.set", "bin.div", "bin.floordiv",
                             "bin.mod"]
# Const strings are immutable heap values and safe to hoist.
LICM_CONST_OPS: list[str] = ["const.int", "const.float", "const.str", "const.none",
                             "const.big", "func.addr"]
LICM_UN_OPS: list[str] = ["un.neg", "un.pos", "un.bitnot", "un.not"]
LICM_SAFE_INT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                                 "bin.or", "bin.xor"]
LICM_SAFE_FLOAT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul"]
LICM_BIN_OPS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.div", "bin.floordiv",
                           "bin.mod", "bin.pow", "bin.and", "bin.or", "bin.xor",
                           "bin.shl", "bin.shr"]


# Excludes fixed-width integer kinds such as u64.
def licm_numeric_ty(t: str) -> int:
    if t in ("bool", "int", "float"):
        return 1
    return 0


def licm_float_ty(t: str) -> bool:
    return t == "float"


# Empty type string means untyped (treated as non-heap).
def licm_heap_ty(t: str) -> int:
    if t == "":
        return 0
    return 1 - ir_op_in(LICM_NONHEAP, t)


# Non-terminators fall through by layout order.
def licm_terminator(op: str) -> int:
    if op in ("jump", "branch", "return"):
        return 1
    return 0


# Kept self-contained for standalone opt harnesses; excludes gen.new/gen.set.
def licm_is_generator(f: IRFunc) -> bool:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        for item in insts:
            op: str = item.op
            if len(op) > 4 and op.startswith("gen.") and op != "gen.new" and op != "gen.set":
                return True
        bi += 1
    return False


# Reconstruct the register type table from definitions.
def licm_vreg_tys(f: IRFunc) -> list[str]:
    nv: int = ir_func_vreg_count(f)
    vt: list[str] = []
    i: int = 0
    while i < nv:
        vt.append("")
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                vt[ins.dst] = ins.typ
            ii += 1
        bi += 1
    return vt


# Convert raises only when targeting int from float, unknown, or missing type.
def licm_may_raise(ins: IRInst, vt: list[str]) -> bool:
    op: str = ins.op
    if ir_op_in(LICM_CALL_OPS, op) == 1:
        return True
    if ir_op_in(LICM_RAISE_OPS, op) == 1:
        return True
    if op == "convert":
        if ins.typ != "int":
            return False
        vs: list[int] = ins.uses
        if len(vs) < 1:
            return True
        a: int = vs[0]
        if a < 0 or a >= len(vt):
            return True
        at: str = vt[a]
        if at == "":
            return True
        if at in ("float", "unknown"):
            return True
        return False
    return False


def licm_operand_ok(r: int, hoisted_dst: list[int], multi_def: list[int],
                    def_block: list[int], body: list[int],
                    dom: list[list[int]], h: int) -> int:
    if r < 0:
        return 1
    if r < len(hoisted_dst) and hoisted_dst[r] == 1:
        return 1
    if r < len(multi_def) and multi_def[r] == 1:
        return 0
    if r >= len(def_block):
        return 1
    db: int = def_block[r]
    if db < 0:
        return 1
    if body[db] == 1:
        return 0
    return 1 if ir_dominates(dom, db, h) else 0


def licm_operand_numeric(r: int, vt: list[str]) -> int:
    if r < 0 or r >= len(vt):
        return 0
    return licm_numeric_ty(vt[r])


def licm_hoistable(ins: IRInst, h: int, body: list[int], dom: list[list[int]],
                   hoisted_dst: list[int], multi_def: list[int],
                   def_block: list[int], vt: list[str],
                   slot_written: list[int], slot_addr: list[int],
                   global_written: list[int], has_call: int,
                   slot_tys: list[str], n_globals: int) -> int:
    if licm_may_raise(ins, vt):
        return 0
    if ins.dst < 0:
        return 0
    op: str = ins.op
    if ir_op_in(LICM_CONST_OPS, op) == 1:
        return 1
    vs: list[int] = ins.uses
    if relation_ir(op) >= 0:
        if len(vs) != 2:
            return 0
        if licm_operand_ok(vs[0], hoisted_dst, multi_def, def_block, body, dom, h) == 0:
            return 0
        if licm_operand_ok(vs[1], hoisted_dst, multi_def, def_block, body, dom, h) == 0:
            return 0
        if licm_operand_numeric(vs[0], vt) == 0:
            return 0
        if licm_operand_numeric(vs[1], vt) == 0:
            return 0
        return 1
    if ir_op_in(LICM_UN_OPS, op) == 1:
        if len(vs) != 1:
            return 0
        if licm_operand_numeric(vs[0], vt) == 0:
            return 0
        return licm_operand_ok(vs[0], hoisted_dst, multi_def, def_block, body, dom, h)
    if ir_op_in(LICM_BIN_OPS, op) == 1:
        if licm_numeric_ty(ins.typ) == 0:
            return 0
        ok: int = 0
        if licm_float_ty(ins.typ):
            ok = ir_op_in(LICM_SAFE_FLOAT_BINS, op)
        else:
            ok = ir_op_in(LICM_SAFE_INT_BINS, op)
        if ok == 0:
            return 0
        if len(vs) != 2:
            return 0
        if licm_operand_ok(vs[0], hoisted_dst, multi_def, def_block, body, dom, h) == 0:
            return 0
        if licm_operand_ok(vs[1], hoisted_dst, multi_def, def_block, body, dom, h) == 0:
            return 0
        if licm_operand_numeric(vs[0], vt) == 0:
            return 0
        if licm_operand_numeric(vs[1], vt) == 0:
            return 0
        return 1
    if op == "convert":
        if len(vs) != 1:
            return 0
        a: int = vs[0]
        if licm_numeric_ty(ins.typ) == 0:
            return 0
        if a < 0 or a >= len(vt):
            return 0
        if licm_numeric_ty(vt[a]) == 0:
            return 0
        return licm_operand_ok(a, hoisted_dst, multi_def, def_block, body, dom, h)
    if op == "load.slot":
        idx: int = ins.operands.slot
        if idx < 0 or idx >= len(slot_written):
            return 0
        # Never hoist heap slots: unwinding reads slot addresses and writes may alias.
        if idx < len(slot_tys) and licm_heap_ty(slot_tys[idx]) == 1:
            return 0
        if slot_written[idx] == 1:
            return 0
        if slot_addr[idx] == 1:
            return 0
        return 1
    if op == "load.global":
        idx = ins.operands.global_id
        if idx < 0 or idx >= n_globals:
            return 0
        if has_call == 1:
            return 0
        if global_written[idx] == 1:
            return 0
        return 1
    return 0


def licm_retarget(ins: IRInst, from_bb: int, to_bb: int) -> int:
    if ins.op == "jump":
        if ir_inst_bb_targets(ins)[0] == from_bb:
            ir_set_jump(ins, to_bb)
            return 1
        return 0
    if ins.op == "branch":
        tg: list[int] = ir_inst_bb_targets(ins)
        n1: int = tg[0]
        n2: int = tg[1]
        hit: bool = False
        if n1 == from_bb:
            hit = True
        if n2 == from_bb:
            hit = True
        if not hit:
            return 0
        if n1 == from_bb:
            n1 = to_bb
        if n2 == from_bb:
            n2 = to_bb
        ir_set_branch(ins, ins.uses[0], n1, n2)
        return 1
    return 0


def licm_facts(f: IRFunc) -> tuple[list[int], list[int], list[int], list[str]]:
    # Preheaders only move existing definitions and add jumps. Slot escapes
    # and definition multiplicity are therefore invariant across loop visits.
    vt: list[str] = licm_vreg_tys(f)
    defs: list[int] = ir_minus_list(len(vt))
    multi: list[int] = ir_zero_list(len(vt))
    addr: list[int] = ir_zero_list(len(f.slot_tys))
    b: int = 0
    for block in f.blocks:
        for inst in block.insts:
            if inst.op == "slot.addr":
                slot: int = inst.operands.slot
                if slot >= 0 and slot < len(addr):
                    addr[slot] = 1
            if inst.dst >= 0 and inst.dst < len(vt):
                if defs[inst.dst] < 0:
                    defs[inst.dst] = b
                else:
                    multi[inst.dst] = 1
        b += 1
    return (addr, defs, multi, vt)


def licm_has_retreat(succ: list[list[int]], reach: list[int]) -> bool:
    # Every reachable cycle has a non-increasing edge, including self loops.
    for n in range(len(succ)):
        if reach[n] == 1:
            for target in succ[n]:
                if target <= n:
                    return True
    return False


def licm_hoist_loop(f: IRFunc, h: int, body: list[int], dom: list[list[int]],
                    n_globals: int, incoming: list[int], slot_addr: list[int],
                    def_block: list[int], multi_def: list[int], vt: list[str]) -> list[int]:
    nb: int = len(f.blocks)
    slot_tys: list[str] = f.slot_tys
    nslots: int = len(slot_tys)
    outside: list[int] = []
    # Predecessors are ordered by block, with adjacent duplicate edges.
    b: int = 0
    insts: list[IRInst] = []
    for src in incoming:
        if body[src] == 0 and (len(outside) == 0 or outside[len(outside)-1] != src):
            outside.append(src)
    if not outside:
        return [0, 0]
    slot_written: list[int] = ir_zero_list(nslots)
    global_written: list[int] = ir_zero_list(n_globals)
    has_call: int = 0
    b = 0
    while b < nb:
        if body[b] == 1:
            insts = f.blocks[b].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                op: str = ins.op
                if ins.rw_slot >= 0 and ins.rw_slot < nslots:
                    slot_written[ins.rw_slot] = 1
                if op == "store.slot":
                    idx: int = ins.operands.slot
                    if idx >= 0 and idx < nslots:
                        slot_written[idx] = 1
                elif op == "store.global":
                    idx = ins.operands.global_id
                    if idx >= 0 and idx < n_globals:
                        global_written[idx] = 1
                elif ir_op_in(LICM_CALL_OPS, op) == 1:
                    has_call = 1
                ii += 1
        b += 1
    nv: int = len(vt)

    hoisted: list[IRInst] = []
    hoisted_dst: list[int] = ir_zero_list(nv)
    again: bool = True
    while again:
        again = False
        b = 0
        while b < nb:
            if body[b] == 1:
                insts = f.blocks[b].insts
                i: int = 0
                while i < len(insts):
                    ins = insts[i]
                    hit: int = licm_hoistable(ins, h, body, dom, hoisted_dst,
                                              multi_def, def_block, vt, slot_written,
                                              slot_addr, global_written, has_call,
                                              slot_tys, n_globals)
                    if hit == 0:
                        i += 1
                        continue
                    hoisted.append(ins)
                    hoisted_dst[ins.dst] = 1
                    insts.pop(i)
                    again = True
            b += 1
    if not hoisted:
        return [0, 0]
    pidx: int = nb
    k: int = 0
    while k < len(outside):
        b = outside[k]
        insts = f.blocks[b].insts
        terminated: int = 0
        redirected: int = 0
        if len(insts) > 0:
            terminated = licm_terminator(insts[len(insts) - 1].op)
            redirected = licm_retarget(insts[len(insts) - 1], h, pidx)
        if terminated == 0 and redirected == 0 and b + 1 == h:
            j: IRInst = IRInst()
            ir_set_jump(j, pidx)
            insts.append(j)
        k += 1
    pre: IRBlock = IRBlock(pidx, "licm.pre", hoisted)
    j2: IRInst = IRInst()
    ir_set_jump(j2, h)
    pre.insts.append(j2)
    f.blocks.append(pre)
    for moved in hoisted:
        # Multi-def operands are rejected by licm_operand_ok. The type map
        # uses the last definition in block order, now the appended one.
        def_block[moved.dst] = pidx
        vt[moved.dst] = moved.typ
    return [1, len(hoisted)]


# Splitting every external edge to a non-entry loop header preserves
# dominance between old blocks. The new preheader has exactly the strict
# dominators of h plus itself. It dominates h and every block h dominated.
def licm_split_entry(f: IRFunc, h: int, body: list[int], pred: list[list[int]],
                     dom: list[list[int]]) -> bool:
    p: int = len(dom)
    if h == 0 or p != len(f.blocks) - 1 or not ir_dominates(dom, h, h):
        return False
    # Appending after a non-terminator also creates a fallthrough edge.
    tail: list[IRInst] = f.blocks[p - 1].insts
    if len(tail) == 0 or licm_terminator(tail[len(tail)-1].op) == 0:
        return False
    inner: list[int] = []
    outer: list[int] = []
    for src in pred[h]:
        if body[src] == 0:
            outer.append(src)
        else:
            # An unredirected side entry invalidates the split-edge proof.
            if ir_dominates(dom, src, src) and not ir_dominates(dom, h, src):
                return False
            inner.append(src)
    if not outer:
        return False
    inner.append(p)
    pred[h] = inner
    pred.append(outer)
    word: int = p >> 6
    bit: int = 1 << (p & 63)
    for row in dom:
        if len(row) == word:
            row.append(0)
        if ((row[h >> 6] >> (h & 63)) & 1) != 0:
            row[word] = row[word] | bit
    fresh: list[int] = ir_clone_ints(dom[h])
    fresh[h >> 6] = fresh[h >> 6] ^ (1 << (h & 63))
    dom.append(fresh)
    return True


def licm_function(f: IRFunc, analyses: FunctionAnalyses, n_globals: int) -> list[int]:
    if licm_is_generator(f):
        return [0, 0, 0, 0]
    if ir_func_has_handlers(f) == 1:
        return [0, 0, 0, 0]
    b: int = 0
    while b < len(f.blocks):
        insts: list[IRInst] = f.blocks[b].insts
        for item in insts:
            op: str = item.op
            if op in ("eh.begin", "eh.end", "eh.landing.pad"):
                return [0, 0, 0, 0]
        b += 1
    nb0: int = len(f.blocks)
    if nb0 < 2:
        return [0, 0, 0, 0]
    flow: FlowFacts = analyses.normal()
    succ: list[list[int]] = flow.succ
    pred: list[list[int]] = flow.pred
    reach: list[int] = flow.reach
    if not licm_has_retreat(succ, reach):
        return [0, 0, 0, 0]
    dom: list[list[int]] = flow.dominators()
    lf: tuple[list[list[int]], int] = flow.loops()
    bodies: list[list[int]] = lf[0]
    if lf[1] == 0:
        return [0, 0, 0, 0]
    (addr, defs, multi, types) = licm_facts(f)
    any_changed: int = 0
    hoisted_total: int = 0
    pre_total: int = 0
    loops_total: int = 0
    # Repeat up to 64 rounds so outer loops see newly hoisted inner values.
    guard: int = 0
    while guard < 64:
        changed: bool = False
        h: int = 0
        while h < nb0:
            body: list[int] = bodies[h]
            if not body:
                h += 1
                continue
            r: list[int] = licm_hoist_loop(f, h, body, dom, n_globals, pred[h], addr, defs, multi, types)
            if r[0] == 1:
                changed = True
                any_changed = 1
                hoisted_total += r[1]
                pre_total += 1
                loops_total += 1
                # Detach the initial snapshot before incremental preheader edits.
                analyses.invalidate()
                if not licm_split_entry(f, h, body, pred, dom):
                    flow = analyses.normal()
                    pred = flow.pred
                    dom = flow.dominators()
                # New preheader belongs to outer loops containing h, not loop h itself.
                i: int = 0
                while i < nb0:
                    bi2: list[int] = bodies[i]
                    if bi2:
                        inside: int = 0
                        if i != h and bi2[h] == 1:
                            inside = 1
                        bi2.append(inside)
                    i += 1
            h += 1
        if not changed:
            break
        guard += 1
    res: list[int] = [any_changed, hoisted_total, pre_total, loops_total]
    return res


def opt_pass_licm(m: IRModule) -> list[int]:
    """Hoist loop-invariant instructions into loop preheaders across ``m``.

    Mutates ``m`` in place and updates ``m.stats.licm``. Returns
    ``[hoisted, preheaders, loops, changed_funcs]``; no RC changes.
    """
    hoisted: int = 0
    preheaders: int = 0
    loops: int = 0
    changed_funcs: int = 0
    n_globals: int = len(m.globals)
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = licm_function(m.funcs[fi], ir_function_analyses(m, fi), n_globals)
        if r[0] == 1:
            changed_funcs += 1
        hoisted += r[1]
        preheaders += r[2]
        loops += r[3]
        fi += 1
    m.stats.licm[0] += hoisted
    m.stats.licm[1] += preheaders
    m.stats.licm[2] += loops
    m.stats.licm[3] += changed_funcs
    res: list[int] = [hoisted, preheaders, loops, changed_funcs]
    return res


def opt_licm_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_licm(m)
    return ir_emit_text(m)


def opt_licm_report(stats: OptStats) -> str:
    return ("opt=licm hoisted=" + str(stats.licm[0]) + " preheaders=" +
            str(stats.licm[1]) + " loops=" + str(stats.licm[2]) +
            " changed_funcs=" + str(stats.licm[3]))


def ir_clone_ints(src: list[int]) -> list[int]:
    return src[:]
