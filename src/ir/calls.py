# Shared call-graph summaries for the IR optimizer. Effects are conservative
# bitmasks; recursion and effects propagate through the supplied call edges.

class IRCallGraph:
    def __init__(self, edges: list[list[int]], callers: list[list[int]],
                 recursive: list[int], effects: list[int]) -> None:
        self.edges: list[list[int]] = edges
        self.callers: list[list[int]] = callers
        self.recursive: list[int] = recursive
        self.effects: list[int] = effects


# Effect bits. GLOBAL_WRITE and MEMORY_WRITE are separate so callers can use
# IR_EFFECT_WRITE for the combined conservative write summary.
IR_EFFECT_GLOBAL_WRITE: int = 1
IR_EFFECT_MEMORY_WRITE: int = 2
IR_EFFECT_WRITE: int = 3
IR_EFFECT_UNKNOWN_CALL: int = 4
IR_EFFECT_EXCEPTION: int = 8
IR_EFFECT_ALLOCATE: int = 16

IRC_GLOBAL_WRITE_OPS: list[str] = ["store.global", "store.extern"]
IRC_MEMORY_WRITE_OPS: list[str] = [
    "index.set", "index.set.unchecked",
    "field.set", "field.set1", "field.set2", "field.set4", "field.set4f",
    "ptr.store", "ptr.store1", "ptr.store2", "ptr.store4", "ptr.store4f",
    "struct.copy", "gen.set",
]
# Calls whose target is not a module function in the supplied edge set.
IRC_UNKNOWN_CALL_OPS: list[str] = [
    "call", "call.rt", "call.extern", "vcall", "vcall.static",
    "super.vcall", "import.module", "setjmp",
]
# Conservative may-raise set. Calls are added separately above; unchecked
# index operations are excluded from the checked-index entries.
IRC_RAISE_OPS: list[str] = [
    "index.get", "index.set", "bin.div", "bin.floordiv", "bin.mod", "bin.pow",
    "convert", "gen.yield", "gen.await", "gen.rethrow", "gen.take.exc",
]


def irc_all_effects() -> int:
    return (IR_EFFECT_GLOBAL_WRITE | IR_EFFECT_MEMORY_WRITE |
            IR_EFFECT_UNKNOWN_CALL | IR_EFFECT_EXCEPTION | IR_EFFECT_ALLOCATE)


def irc_function_effects(f: IRFunc, nf: int) -> int:
    eff: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            op: str = ins.op
            if ir_op_in(IRC_GLOBAL_WRITE_OPS, op) == 1:
                eff = eff | IR_EFFECT_GLOBAL_WRITE
            if ir_op_in(IRC_MEMORY_WRITE_OPS, op) == 1:
                eff = eff | IR_EFFECT_MEMORY_WRITE
            if op in ("list.new", "tuple.new", "obj.new", "struct.new", "gen.new"):
                eff = eff | IR_EFFECT_ALLOCATE
            if op == "call.rt":
                entry: RuntimeEntry = runtime_entry(ins.operands.symbol)
                # A signature is not a purity proof. Keep write barriers until
                # an entry explicitly models all effects on globals and memory.
                eff = eff | IR_EFFECT_WRITE
                if entry.arity < 0:
                    eff = eff | IR_EFFECT_UNKNOWN_CALL
                if entry.may_raise:
                    eff = eff | IR_EFFECT_EXCEPTION
                if entry.allocates:
                    eff = eff | IR_EFFECT_ALLOCATE
            elif ir_op_in(IRC_UNKNOWN_CALL_OPS, op) == 1:
                eff = eff | irc_all_effects()
            elif op == "call.direct":
                eff = eff | IR_EFFECT_EXCEPTION
                target: int = ins.operands.function
                if target < 0 or target >= nf:
                    eff = eff | irc_all_effects()
            if ir_op_in(IRC_RAISE_OPS, op) == 1:
                eff = eff | IR_EFFECT_EXCEPTION
            ii += 1
        bi += 1
    return eff


def ir_call_graph(m: IRModule, edges: list[list[int]]) -> IRCallGraph:
    nf: int = len(m.funcs)
    norm: list[list[int]] = []
    callers: list[list[int]] = []
    invalid: list[int] = ir_zero_list(nf)
    fi: int = 0
    while fi < nf:
        row: list[int] = []
        if fi < len(edges):
            src: list[int] = edges[fi]
            k: int = 0
            while k < len(src):
                c: int = src[k]
                if c >= 0 and c < nf:
                    row.append(c)
                else:
                    invalid[fi] = 1
                k += 1
        norm.append(row)
        callers.append([])
        fi += 1
    fi = 0
    while fi < nf:
        k: int = 0
        while k < len(norm[fi]):
            callers[norm[fi][k]].append(fi)
            k += 1
        fi += 1
    # Recursion by iterative Kosaraju SCC over valid edges. A singleton with
    # a self-loop is recursive; every larger SCC is recursive.
    seen: list[int] = ir_zero_list(nf)
    order: list[int] = []
    start: int = 0
    while start < nf:
        if seen[start] == 0:
            seen[start] = 1
            stack_nodes: list[int] = [start]
            stack_pos: list[int] = [0]
            while len(stack_nodes) > 0:
                top: int = len(stack_nodes) - 1
                u: int = stack_nodes[top]
                pos: int = stack_pos[top]
                if pos < len(norm[u]):
                    v: int = norm[u][pos]
                    stack_pos[top] = pos + 1
                    if seen[v] == 0:
                        seen[v] = 1
                        stack_nodes.append(v)
                        stack_pos.append(0)
                else:
                    order.append(u)
                    stack_nodes.pop()
                    stack_pos.pop()
        start += 1
    comp: list[int] = ir_minus_list(nf)
    cid: int = 0
    oi: int = len(order) - 1
    while oi >= 0:
        s: int = order[oi]
        oi -= 1
        if comp[s] < 0:
            comp[s] = cid
            stack: list[int] = [s]
            while len(stack) > 0:
                u: int = stack.pop()
                k: int = 0
                while k < len(callers[u]):
                    v: int = callers[u][k]
                    if comp[v] < 0:
                        comp[v] = cid
                        stack.append(v)
                    k += 1
            cid += 1
    csize: list[int] = ir_zero_list(cid)
    self_loop: list[int] = ir_zero_list(nf)
    fi = 0
    while fi < nf:
        csize[comp[fi]] += 1
        k = 0
        while k < len(norm[fi]):
            if norm[fi][k] == fi:
                self_loop[fi] = 1
                break
            k += 1
        fi += 1
    rec: list[int] = ir_zero_list(nf)
    fi = 0
    while fi < nf:
        if csize[comp[fi]] > 1 or self_loop[fi] == 1:
            rec[fi] = 1
        fi += 1
    # Direct effects, then propagate callee effects to callers with a work
    # queue over reverse edges. Invalid edges are not in the adjacency but
    # conservatively make their source fully effectful.
    effects: list[int] = []
    fi = 0
    while fi < nf:
        eff: int = irc_function_effects(m.funcs[fi], nf)
        if invalid[fi] == 1:
            eff = eff | irc_all_effects()
        effects.append(eff)
        fi += 1
    queue: list[int] = []
    inq: list[int] = ir_zero_list(nf)
    fi = 0
    while fi < nf:
        if effects[fi] != 0:
            queue.append(fi)
            inq[fi] = 1
        fi += 1
    head: int = 0
    while head < len(queue):
        v: int = queue[head]
        head += 1
        inq[v] = 0
        k = 0
        while k < len(callers[v]):
            c: int = callers[v][k]
            old: int = effects[c]
            effects[c] = effects[c] | effects[v]
            if effects[c] != old and inq[c] == 0:
                inq[c] = 1
                queue.append(c)
            k += 1
    return IRCallGraph(norm, callers, rec, effects)


def ir_direct_calls(m: IRModule) -> IRCallGraph:
    nf: int = len(m.funcs)
    edges: list[list[int]] = []
    fi: int = 0
    while fi < nf:
        edges.append([])
        fi += 1
    fi = 0
    while fi < nf:
        f: IRFunc = m.funcs[fi]
        bi: int = 0
        while bi < len(f.blocks):
            insts: list[IRInst] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                if ins.op == "call.direct":
                    c: int = ins.operands.function
                    if c >= 0 and c < nf:
                        edges[fi].append(c)
                ii += 1
            bi += 1
        fi += 1
    return ir_call_graph(m, edges)


# P23: per-function call effects for the trusted crossing proof. Local slot
# accesses stay separate from externally observable effects; argument
# reference effects are taken from the ownership graph, not re-derived here.
IR_EFFECT_GLOBAL_READ: int = 32
IR_EFFECT_MEMORY_READ: int = 64
IR_EFFECT_CAPTURE: int = 128
IR_EFFECT_ESCAPE: int = 256
IR_EFFECT_RECURSIVE: int = 512
IR_EFFECT_DYNAMIC: int = 1024

IRC_SCALAR_TYPES: list[str] = ["int", "bool", "float"]
IRC_PURE_BIN_OPS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                               "bin.or", "bin.xor"]
IRC_PURE_UN_OPS: list[str] = ["un.neg", "un.bitnot", "un.not"]
IRC_PURE_CMP_OPS: list[str] = ["cmp.lt", "cmp.le", "cmp.gt", "cmp.ge",
                               "cmp.eq", "cmp.ne"]
IRC_OTHER_BIN_OPS: list[str] = ["bin.div", "bin.floordiv", "bin.mod",
                                "bin.pow", "bin.shl", "bin.shr"]
IRC_REF_READ: int = 1
IRC_REF_WRITE: int = 2
IRC_REF_CAPTURE: int = 4
IRC_REF_CONSUME: int = 8


class IRCallEffects:
    def __init__(self) -> None:
        self.callee: int = -1
        self.func: IRFunc = IRFunc(-1, "", "", [], [], [])
        self.has_handlers: int = 0
        self.resolved: int = 0
        self.signature_ok: int = 0
        self.trusted: int = 0
        self.recursive: int = 0
        self.effects: int = 0
        self.types: list[str] = []
        self.slot_reads: list[int] = []
        self.slot_writes: list[int] = []
        self.global_reads: list[int] = []
        self.global_writes: list[int] = []
        self.extern_reads: list[int] = []
        self.extern_writes: list[int] = []
        self.arg_effects: list[int] = []
        self.arg_reads: list[int] = []
        self.arg_writes: list[int] = []
        self.arg_captures: list[int] = []
        self.reads_slots: int = 0
        self.writes_slots: int = 0
        self.reads_global: int = 0
        self.writes_global: int = 0
        self.reads_extern: int = 0
        self.writes_extern: int = 0
        self.reads_memory: int = 0
        self.writes_memory: int = 0
        self.unknown: int = 0
        self.exception: int = 0
        self.allocates: int = 0
        self.capture: int = 0
        self.escape: int = 0
        self.dynamic: int = 0


def irc_scalar_ty(t: str) -> int:
    return ir_op_in(IRC_SCALAR_TYPES, t)


def irc_append_unique(values: list[int], value: int) -> None:
    i: int = 0
    while i < len(values):
        if values[i] == value:
            return
        i += 1
    values.append(value)


def irc_merge_list(dst: list[int], src: list[int]) -> int:
    changed: int = 0
    i: int = 0
    while i < len(src):
        before: int = len(dst)
        irc_append_unique(dst, src[i])
        if len(dst) != before:
            changed = 1
        i += 1
    return changed


def irc_mark_all(e: IRCallEffects) -> None:
    e.reads_global = 1
    e.writes_global = 1
    e.reads_extern = 1
    e.writes_extern = 1
    e.reads_memory = 1
    e.writes_memory = 1
    e.unknown = 1
    e.exception = 1
    e.allocates = 1
    e.capture = 1
    e.escape = 1


def irc_mark_dynamic(e: IRCallEffects) -> None:
    irc_mark_all(e)
    e.dynamic = 1


def irc_refresh_effects(e: IRCallEffects) -> None:
    eff: int = 0
    if e.writes_global != 0:
        eff = eff | IR_EFFECT_GLOBAL_WRITE
    if e.writes_memory != 0:
        eff = eff | IR_EFFECT_MEMORY_WRITE
    if e.unknown != 0:
        eff = eff | IR_EFFECT_UNKNOWN_CALL
    if e.exception != 0:
        eff = eff | IR_EFFECT_EXCEPTION
    if e.allocates != 0:
        eff = eff | IR_EFFECT_ALLOCATE
    if e.reads_global != 0:
        eff = eff | IR_EFFECT_GLOBAL_READ
    if e.reads_memory != 0:
        eff = eff | IR_EFFECT_MEMORY_READ
    if e.capture != 0:
        eff = eff | IR_EFFECT_CAPTURE
    if e.escape != 0:
        eff = eff | IR_EFFECT_ESCAPE
    if e.recursive != 0:
        eff = eff | IR_EFFECT_RECURSIVE
    if e.dynamic != 0:
        eff = eff | IR_EFFECT_DYNAMIC
    e.effects = eff


def irc_merge_call_effects(dst: IRCallEffects, src: IRCallEffects) -> int:
    changed: int = 0
    if irc_merge_list(dst.global_reads, src.global_reads) != 0:
        changed = 1
    if irc_merge_list(dst.global_writes, src.global_writes) != 0:
        changed = 1
    if irc_merge_list(dst.extern_reads, src.extern_reads) != 0:
        changed = 1
    if irc_merge_list(dst.extern_writes, src.extern_writes) != 0:
        changed = 1
    old: int = 0
    old = dst.reads_global
    dst.reads_global = dst.reads_global | src.reads_global
    if dst.reads_global != old:
        changed = 1
    old = dst.writes_global
    dst.writes_global = dst.writes_global | src.writes_global
    if dst.writes_global != old:
        changed = 1
    old = dst.reads_extern
    dst.reads_extern = dst.reads_extern | src.reads_extern
    if dst.reads_extern != old:
        changed = 1
    old = dst.writes_extern
    dst.writes_extern = dst.writes_extern | src.writes_extern
    if dst.writes_extern != old:
        changed = 1
    old = dst.reads_memory
    dst.reads_memory = dst.reads_memory | src.reads_memory
    if dst.reads_memory != old:
        changed = 1
    old = dst.writes_memory
    dst.writes_memory = dst.writes_memory | src.writes_memory
    if dst.writes_memory != old:
        changed = 1
    old = dst.unknown
    dst.unknown = dst.unknown | src.unknown
    if dst.unknown != old:
        changed = 1
    old = dst.exception
    dst.exception = dst.exception | src.exception
    if dst.exception != old:
        changed = 1
    old = dst.allocates
    dst.allocates = dst.allocates | src.allocates
    if dst.allocates != old:
        changed = 1
    old = dst.capture
    dst.capture = dst.capture | src.capture
    if dst.capture != old:
        changed = 1
    old = dst.escape
    dst.escape = dst.escape | src.escape
    if dst.escape != old:
        changed = 1
    old = dst.recursive
    dst.recursive = dst.recursive | src.recursive
    if dst.recursive != old:
        changed = 1
    old = dst.dynamic
    dst.dynamic = dst.dynamic | src.dynamic
    if dst.dynamic != old:
        changed = 1
    return changed


def irc_memory_read_op(op: str) -> int:
    if op == "index.get" or op == "index.get.unchecked":
        return 1
    if op.startswith("field.get"):
        return 1
    if op.startswith("ptr.load"):
        return 1
    if op == "len" or op == "struct.copy":
        return 1
    if op == "gen.state" or op == "gen.closing" or op == "gen.sent" or op == "gen.exc" or op == "gen.done":
        return 1
    return 0


def irc_function_signature_ok(f: IRFunc) -> int:
    if len(f.blocks) == 0:
        return 0
    if f.ret != "None" and irc_scalar_ty(f.ret) == 0:
        return 0
    seen: list[int] = []
    pi: int = 0
    while pi < len(f.params):
        p: IRParam = f.params[pi]
        if irc_scalar_ty(p.ty) == 0:
            return 0
        if p.slot < 0 or p.slot >= len(f.slot_tys):
            return 0
        if f.slot_tys[p.slot] != p.ty:
            return 0
        si: int = 0
        while si < len(seen):
            if seen[si] == p.slot:
                return 0
            si += 1
        seen.append(p.slot)
        pi += 1
    si = 0
    while si < len(f.slot_tys):
        if irc_scalar_ty(f.slot_tys[si]) == 0:
            return 0
        si += 1
    return 1


def irc_func_has_handlers(f: IRFunc) -> int:
    bi: int = 0
    named: int = 0
    has_eh: int = 0
    has_sj: int = 0
    gen: int = 0
    while bi < len(f.blocks):
        nm: str = f.blocks[bi].name
        if nm.startswith("try.") or nm.startswith("with."):
            named = 1
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            if op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
                has_eh = 1
            elif op == "setjmp":
                has_sj = 1
            if len(op) > 4 and op.startswith("gen.") and op != "gen.new" and op != "gen.set":
                gen = 1
            ii += 1
        bi += 1
    if gen == 1 or has_eh == 1 or has_sj == 1 or named == 1:
        return 1
    if f.handler_flag >= 0:
        return f.handler_flag
    return 0


def irc_call_signature_ok(m: IRModule, callee: int, ins: IRInst, types: list[str]) -> int:
    if callee < 0 or callee >= len(m.funcs):
        return 0
    cf: IRFunc = m.funcs[callee]
    if len(ins.uses) != len(cf.params):
        return 0
    i: int = 0
    while i < len(ins.uses):
        v: int = ins.uses[i]
        if v < 0 or v >= len(types):
            return 0
        pty: str = cf.params[i].ty
        if irc_scalar_ty(pty) == 0:
            return 0
        if types[v] != pty:
            return 0
        i += 1
    if cf.ret == "None":
        if ins.dst >= 0:
            return 0
    elif irc_scalar_ty(cf.ret) == 1:
        if ins.dst < 0 or ins.typ != cf.ret:
            return 0
    else:
        return 0
    return 1


def irc_any_non_scalar_use(ins: IRInst, types: list[str]) -> int:
    i: int = 0
    while i < len(ins.uses):
        v: int = ins.uses[i]
        if v < 0 or v >= len(types):
            return 1
        if irc_scalar_ty(types[v]) == 0:
            return 1
        i += 1
    return 0


def ir_call_effects_build(m: IRModule, arg_effects: list[list[int]],
                          slot_effects: list[list[int]],
                          value_types: list[list[str]],
                          graph: IRCallGraph) -> list[IRCallEffects]:
    nf: int = len(m.funcs)
    out: list[IRCallEffects] = []
    fi: int = 0
    while fi < nf:
        f: IRFunc = m.funcs[fi]
        e: IRCallEffects = IRCallEffects()
        e.callee = fi
        e.func = f
        e.has_handlers = irc_func_has_handlers(f)
        e.resolved = 1 if len(f.blocks) > 0 else 0
        e.signature_ok = irc_function_signature_ok(f)
        e.recursive = graph.recursive[fi] if fi < len(graph.recursive) else 0
        if fi < len(value_types):
            e.types = value_types[fi][:]
        src_args: list[int] = arg_effects[fi] if fi < len(arg_effects) else []
        raw_args: list[int] = []
        pi: int = 0
        while pi < len(f.params):
            mask: int = src_args[pi] if pi < len(src_args) else 15
            raw_args.append(mask)
            pty: str = f.params[pi].ty
            if (mask & IRC_REF_READ) != 0:
                e.arg_reads.append(pi)
            if irc_scalar_ty(pty) == 0:
                if (mask & IRC_REF_WRITE) != 0:
                    e.arg_writes.append(pi)
                    e.writes_memory = 1
                if (mask & (IRC_REF_CAPTURE | IRC_REF_CONSUME)) != 0:
                    e.arg_captures.append(pi)
                    e.capture = 1
                    e.escape = 1
                if (mask & IRC_REF_READ) != 0:
                    e.reads_memory = 1
            pi += 1
        e.arg_effects = raw_args
        src_slots: list[int] = slot_effects[fi] if fi < len(slot_effects) else []
        si: int = 0
        while si < len(f.slot_tys):
            st: str = f.slot_tys[si]
            if irc_scalar_ty(st) == 0:
                mask2: int = src_slots[si] if si < len(src_slots) else 15
                if (mask2 & IRC_REF_WRITE) != 0:
                    e.writes_memory = 1
                if (mask2 & (IRC_REF_CAPTURE | IRC_REF_CONSUME)) != 0:
                    e.capture = 1
                    e.escape = 1
                if (mask2 & IRC_REF_READ) != 0:
                    e.reads_memory = 1
            si += 1
        local_pure: int = 1
        if e.signature_ok != 1:
            local_pure = 0
        if e.has_handlers == 1:
            e.exception = 1
            e.unknown = 1
            local_pure = 0
        if f.closure_flag > 0:
            e.capture = 1
            e.escape = 1
            local_pure = 0
        if m.observable_frames != 0:
            e.unknown = 1
            local_pure = 0
        nv: int = ir_func_vreg_count(f)
        ndefs: list[int] = ir_zero_list(nv)
        bi: int = 0
        while bi < len(f.blocks):
            insts0: list[IRInst] = f.blocks[bi].insts
            ii0: int = 0
            while ii0 < len(insts0):
                d0: int = insts0[ii0].dst
                if d0 >= 0:
                    if d0 < nv:
                        ndefs[d0] += 1
                    else:
                        e.unknown = 1
                        local_pure = 0
                ii0 += 1
            bi += 1
        vi: int = 0
        while vi < nv:
            if ndefs[vi] > 1:
                e.unknown = 1
                local_pure = 0
            vi += 1
        bi = 0
        while bi < len(f.blocks):
            insts: list[IRInst] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                op: str = ins.op
                if ins.rw_slot >= 0:
                    if ins.rw_slot < len(f.slot_tys):
                        irc_append_unique(e.slot_writes, ins.rw_slot)
                    e.writes_slots = 1
                    local_pure = 0
                    if op == "call.direct" or op == "call.rt" or op == "call.extern" or op == "call" or op == "vcall" or op == "vcall.static" or op == "super.vcall":
                        e.unknown = 1
                if ins.guarded_index != 0:
                    e.dynamic = 1
                    e.unknown = 1
                    local_pure = 0
                if op == "load.slot":
                    slot: int = ins.operands.slot
                    if slot >= 0:
                        irc_append_unique(e.slot_reads, slot)
                    e.reads_slots = 1
                    st2: str = f.slot_tys[slot] if slot >= 0 and slot < len(f.slot_tys) else ""
                    if slot < 0 or slot >= len(f.slot_tys) or len(ins.uses) != 0 or ins.dst < 0 or irc_scalar_ty(st2) == 0 or irc_scalar_ty(ins.typ) == 0 or ins.typ != st2:
                        local_pure = 0
                        if slot < 0 or slot >= len(f.slot_tys):
                            e.unknown = 1
                elif op == "store.slot":
                    slot = ins.operands.slot
                    if slot >= 0:
                        irc_append_unique(e.slot_writes, slot)
                    e.writes_slots = 1
                    st2 = f.slot_tys[slot] if slot >= 0 and slot < len(f.slot_tys) else ""
                    if slot < 0 or slot >= len(f.slot_tys) or len(ins.uses) != 1 or irc_scalar_ty(st2) == 0:
                        local_pure = 0
                        if slot < 0 or slot >= len(f.slot_tys):
                            e.unknown = 1
                    else:
                        v: int = ins.uses[0]
                        if v < 0 or v >= len(e.types) or irc_scalar_ty(e.types[v]) == 0 or e.types[v] != st2:
                            local_pure = 0
                elif op == "slot.addr":
                    slot = ins.operands.slot
                    if slot >= 0:
                        irc_append_unique(e.slot_reads, slot)
                    e.reads_slots = 1
                    e.escape = 1
                    e.capture = 1
                    local_pure = 0
                elif op == "field.addr":
                    e.escape = 1
                    e.capture = 1
                    local_pure = 0
                elif op == "func.addr" or op == "func.code" or op == "class.addr" or op == "class.extaddr":
                    e.escape = 1
                    e.capture = 1
                    local_pure = 0
                elif op == "load.global" or op == "store.global":
                    gid: int = ins.operands.global_id
                    if gid < 0 or gid >= len(m.globals):
                        e.unknown = 1
                    if op == "load.global":
                        if gid >= 0:
                            irc_append_unique(e.global_reads, gid)
                        e.reads_global = 1
                    else:
                        if gid >= 0:
                            irc_append_unique(e.global_writes, gid)
                        e.writes_global = 1
                        if len(ins.uses) == 1 and ins.uses[0] >= 0 and ins.uses[0] < len(e.types) and irc_scalar_ty(e.types[ins.uses[0]]) == 0:
                            e.capture = 1
                            e.escape = 1
                    local_pure = 0
                elif op == "load.extern" or op == "store.extern":
                    eid: int = ins.operands.global_id
                    if op == "load.extern":
                        if eid >= 0:
                            irc_append_unique(e.extern_reads, eid)
                        e.reads_extern = 1
                    else:
                        if eid >= 0:
                            irc_append_unique(e.extern_writes, eid)
                        e.writes_extern = 1
                        if len(ins.uses) == 1 and ins.uses[0] >= 0 and ins.uses[0] < len(e.types) and irc_scalar_ty(e.types[ins.uses[0]]) == 0:
                            e.capture = 1
                            e.escape = 1
                    local_pure = 0
                elif op == "const.int" or op == "const.float":
                    if ins.dst < 0 or irc_scalar_ty(ins.typ) == 0:
                        local_pure = 0
                elif op == "const.none":
                    if f.ret != "None" or ins.typ != "None":
                        local_pure = 0
                elif op == "const.str" or op == "const.big":
                    local_pure = 0
                elif op == "mov":
                    if len(ins.uses) != 1 or ins.dst < 0:
                        local_pure = 0
                        e.unknown = 1
                    else:
                        v = ins.uses[0]
                        if v < 0 or v >= len(e.types) or irc_scalar_ty(e.types[v]) == 0 or irc_scalar_ty(ins.typ) == 0:
                            local_pure = 0
                elif op == "branch":
                    if len(ins.uses) != 1:
                        local_pure = 0
                        e.unknown = 1
                    else:
                        v = ins.uses[0]
                        if v < 0 or v >= len(e.types):
                            local_pure = 0
                            e.dynamic = 1
                            e.unknown = 1
                        elif e.types[v] != "bool":
                            local_pure = 0
                            if irc_scalar_ty(e.types[v]) == 0:
                                e.dynamic = 1
                                e.unknown = 1
                elif op == "jump":
                    pass
                elif op == "return":
                    if f.ret == "None":
                        if len(ins.uses) != 0:
                            local_pure = 0
                            e.unknown = 1
                    elif irc_scalar_ty(f.ret) == 1:
                        if len(ins.uses) != 1:
                            local_pure = 0
                            e.unknown = 1
                        else:
                            v = ins.uses[0]
                            if v < 0 or v >= len(e.types) or e.types[v] != f.ret:
                                local_pure = 0
                            elif irc_scalar_ty(e.types[v]) == 0:
                                local_pure = 0
                                e.capture = 1
                                e.escape = 1
                    else:
                        local_pure = 0
                elif op in IRC_PURE_BIN_OPS:
                    if len(ins.uses) != 2 or ins.dst < 0 or irc_scalar_ty(ins.typ) == 0:
                        local_pure = 0
                        irc_mark_dynamic(e)
                    else:
                        v = ins.uses[0]
                        v2: int = ins.uses[1]
                        if v < 0 or v2 < 0 or v >= len(e.types) or v2 >= len(e.types) or irc_scalar_ty(e.types[v]) == 0 or irc_scalar_ty(e.types[v2]) == 0:
                            local_pure = 0
                            irc_mark_dynamic(e)
                elif op in IRC_OTHER_BIN_OPS:
                    local_pure = 0
                    if len(ins.uses) != 2 or ins.dst < 0 or irc_scalar_ty(ins.typ) == 0:
                        irc_mark_dynamic(e)
                    else:
                        v = ins.uses[0]
                        v2 = ins.uses[1]
                        if v < 0 or v2 < 0 or v >= len(e.types) or v2 >= len(e.types) or irc_scalar_ty(e.types[v]) == 0 or irc_scalar_ty(e.types[v2]) == 0:
                            irc_mark_dynamic(e)
                        else:
                            e.exception = 1
                            e.allocates = 1
                elif op in IRC_PURE_UN_OPS:
                    if len(ins.uses) != 1 or ins.dst < 0 or irc_scalar_ty(ins.typ) == 0:
                        local_pure = 0
                        irc_mark_dynamic(e)
                    else:
                        v = ins.uses[0]
                        if v < 0 or v >= len(e.types) or irc_scalar_ty(e.types[v]) == 0:
                            local_pure = 0
                            irc_mark_dynamic(e)
                elif op in IRC_PURE_CMP_OPS:
                    if len(ins.uses) != 2 or ins.dst < 0 or ins.typ != "bool":
                        local_pure = 0
                        irc_mark_dynamic(e)
                    else:
                        v = ins.uses[0]
                        v2 = ins.uses[1]
                        if v < 0 or v2 < 0 or v >= len(e.types) or v2 >= len(e.types) or irc_scalar_ty(e.types[v]) == 0 or irc_scalar_ty(e.types[v2]) == 0:
                            local_pure = 0
                            irc_mark_dynamic(e)
                elif op == "call.direct":
                    target: int = ins.operands.function
                    if target < 0 or target >= nf:
                        irc_mark_all(e)
                        local_pure = 0
                    else:
                        if target < len(graph.recursive) and graph.recursive[target] == 1:
                            e.recursive = 1
                            local_pure = 0
                        if irc_call_signature_ok(m, target, ins, e.types) == 0:
                            e.unknown = 1
                            local_pure = 0
                elif op == "call.rt":
                    local_pure = 0
                    e.reads_global = 1
                    e.writes_global = 1
                    e.reads_memory = 1
                    e.writes_memory = 1
                    entry: RuntimeEntry = runtime_entry(ins.operands.symbol)
                    if entry.arity < 0:
                        irc_mark_all(e)
                    else:
                        if entry.may_raise:
                            e.exception = 1
                        if entry.allocates:
                            e.allocates = 1
                        if irc_any_non_scalar_use(ins, e.types) != 0:
                            e.capture = 1
                            e.escape = 1
                elif op in IRC_UNKNOWN_CALL_OPS:
                    irc_mark_all(e)
                    local_pure = 0
                elif op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
                    e.exception = 1
                    e.unknown = 1
                    local_pure = 0
                elif op == "gen.new":
                    e.allocates = 1
                    local_pure = 0
                elif op.startswith("gen."):
                    e.unknown = 1
                    e.exception = 1
                    e.capture = 1
                    e.escape = 1
                    e.reads_memory = 1
                    e.writes_memory = 1
                    local_pure = 0
                elif op == "list.new" or op == "tuple.new" or op == "obj.new" or op == "struct.new":
                    e.allocates = 1
                    local_pure = 0
                elif op == "convert":
                    e.exception = 1
                    e.allocates = 1
                    local_pure = 0
                elif ir_op_in(IRC_MEMORY_WRITE_OPS, op) == 1 or irc_memory_read_op(op) == 1:
                    if ir_op_in(IRC_MEMORY_WRITE_OPS, op) == 1:
                        e.writes_memory = 1
                    if irc_memory_read_op(op) == 1:
                        e.reads_memory = 1
                    local_pure = 0
                else:
                    irc_mark_dynamic(e)
                    local_pure = 0
                if op != "call.direct" and verify_may_raise(ins):
                    e.exception = 1
                ii += 1
            bi += 1
        e.reads_slots = 1 if len(e.slot_reads) > 0 else 0
        e.writes_slots = 1 if len(e.slot_writes) > 0 else 0
        if (e.reads_global != 0 or e.writes_global != 0 or e.reads_extern != 0 or
                e.writes_extern != 0 or e.reads_memory != 0 or e.writes_memory != 0 or
                e.unknown != 0 or e.exception != 0 or e.allocates != 0 or
                e.capture != 0 or e.escape != 0 or e.recursive != 0 or e.dynamic != 0):
            local_pure = 0
        if e.signature_ok != 1:
            local_pure = 0
        e.trusted = local_pure
        out.append(e)
        fi += 1
    queue: list[int] = []
    inq: list[int] = ir_zero_list(nf)
    fi = 0
    while fi < nf:
        e = out[fi]
        if (e.reads_global != 0 or e.writes_global != 0 or e.reads_extern != 0 or
                e.writes_extern != 0 or e.reads_memory != 0 or e.writes_memory != 0 or
                e.unknown != 0 or e.exception != 0 or e.allocates != 0 or
                e.capture != 0 or e.escape != 0 or e.recursive != 0 or e.dynamic != 0):
            queue.append(fi)
            inq[fi] = 1
        fi += 1
    head: int = 0
    while head < len(queue):
        v: int = queue[head]
        head += 1
        inq[v] = 0
        callers: list[int] = graph.callers[v] if v < len(graph.callers) else []
        k: int = 0
        while k < len(callers):
            c: int = callers[k]
            k += 1
            if c < 0 or c >= nf:
                continue
            if irc_merge_call_effects(out[c], out[v]) != 0 and inq[c] == 0:
                inq[c] = 1
                queue.append(c)
    fi = 0
    while fi < nf:
        e = out[fi]
        if (e.reads_global != 0 or e.writes_global != 0 or e.reads_extern != 0 or
                e.writes_extern != 0 or e.reads_memory != 0 or e.writes_memory != 0 or
                e.unknown != 0 or e.exception != 0 or e.allocates != 0 or
                e.capture != 0 or e.escape != 0 or e.recursive != 0 or e.dynamic != 0):
            e.trusted = 0
        if e.signature_ok != 1:
            e.trusted = 0
        fi += 1
    queue = []
    inq = ir_zero_list(nf)
    fi = 0
    while fi < nf:
        if out[fi].trusted == 0:
            queue.append(fi)
            inq[fi] = 1
        fi += 1
    head = 0
    while head < len(queue):
        v = queue[head]
        head += 1
        inq[v] = 0
        callers = graph.callers[v] if v < len(graph.callers) else []
        k = 0
        while k < len(callers):
            c = callers[k]
            k += 1
            if c < 0 or c >= nf:
                continue
            if out[c].trusted == 1:
                out[c].trusted = 0
                if inq[c] == 0:
                    inq[c] = 1
                    queue.append(c)
    fi = 0
    while fi < nf:
        irc_refresh_effects(out[fi])
        fi += 1
    return out


def ir_call_effects(m: IRModule) -> list[IRCallEffects]:
    return ir_analysis_manager(m).call_effects(m)


def ir_call_preserves_slots(m: IRModule, fi: int, ins: IRInst,
                            effects: list[IRCallEffects]) -> bool:
    # P24 must only use this as a proof to cross the call, never to delete it.
    if fi < 0 or fi >= len(m.funcs) or fi >= len(effects):
        return False
    if ins.op != "call.direct":
        return False
    if ins.rw_slot >= 0 or ins.guarded_index != 0:
        return False
    callee: int = ins.operands.function
    if callee < 0 or callee >= len(m.funcs) or callee >= len(effects):
        return False
    if effects[fi].callee != fi or effects[callee].callee != callee:
        return False
    if effects[fi].func is not m.funcs[fi] or effects[callee].func is not m.funcs[callee]:
        return False
    if m.observable_frames != 0:
        return False
    if effects[fi].recursive != 0 or effects[callee].recursive != 0:
        return False
    if effects[callee].trusted != 1 or effects[callee].signature_ok != 1:
        return False
    if effects[callee].resolved != 1:
        return False
    cf: IRFunc = m.funcs[callee]
    if effects[fi].has_handlers != 0 or effects[callee].has_handlers != 0:
        return False
    if m.funcs[fi].closure_flag > 0 or cf.closure_flag > 0:
        return False
    ce: IRCallEffects = effects[callee]
    if (ce.reads_global != 0 or ce.writes_global != 0 or ce.reads_extern != 0 or
            ce.writes_extern != 0 or ce.reads_memory != 0 or ce.writes_memory != 0 or
            ce.unknown != 0 or ce.exception != 0 or ce.allocates != 0 or
            ce.capture != 0 or ce.escape != 0 or ce.dynamic != 0 or
            len(ce.arg_writes) > 0 or len(ce.arg_captures) > 0):
        return False
    if irc_call_signature_ok(m, callee, ins, effects[fi].types) == 0:
        return False
    return True
