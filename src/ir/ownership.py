# Definition provenance is not a lifetime state. A consuming USE transfers
# one reference; it does not prove all aliases have become invalid.
REF_UNKNOWN: int = 0
REF_BORROWED: int = 1
REF_OWNED: int = 2
REF_IMMORTAL: int = 3

# May-effects on the referenced object, independent of the slot holding it.
REF_READ: int = 1
REF_WRITE: int = 2
REF_CAPTURE: int = 4
REF_CONSUME: int = 8
REF_ALL: int = 15


class IROwnership:
    def __init__(self, nv: int, ns: int) -> None:
        self.kind: list[int] = ir_zero_list(nv)
        self.root: list[int] = ir_minus_list(nv)
        self.defs: list[int] = ir_zero_list(nv)
        self.types: list[str] = []
        self.effects: list[int] = ir_zero_list(nv)
        self.slots: list[int] = ir_zero_list(ns)
        self.params: list[int] = []
        for i in range(nv):
            self.types.append("")

    def may_alias(self, a: int, b: int) -> bool:
        if a < 0 or b < 0 or a >= len(self.root) or b >= len(self.root):
            return True
        # Only different, unique fresh allocation sites prove disjointness.
        return self.root[a] < 0 or self.root[b] < 0 or self.root[a] == self.root[b]

    def local_read_only(self, v: int) -> bool:
        return v >= 0 and v < len(self.effects) and (self.effects[v] & (REF_CAPTURE | REF_CONSUME | REF_WRITE)) == 0


def ir_reference_kind(m: IRModule, ins: IRInst, types: list[str]) -> int:
    op: str = ins.op
    if op == "const.none" or (op == "const.int" and ins.operands.immediate == "0"):
        return REF_IMMORTAL
    if op == "const.str":
        k: int = ins.operands.literal
        if k >= 0 and k < len(m.strings) and ins.typ == "str" and (k >= len(m.str_bytes) or not m.str_bytes[k]):
            text: str = m.strings[k].text
            if len(text) == 1 and ord(text[0]) < 128:
                return REF_IMMORTAL
    if op == "call.rt":
        result: str = runtime_entry(ins.operands.symbol).result
        if result == "fresh":
            return REF_OWNED
        if result == "borrow" and ins.typ not in ("", "unknown", "int", "bool", "float"):
            return REF_BORROWED
    if op in ("tuple.new", "list.new", "obj.new"):
        return REF_OWNED
    if op == "index.get" and ins.typ == "str" and len(ins.uses) == 2 and types[ins.uses[0]] == "str":
        return REF_IMMORTAL
    if op in ("load.slot", "load.global", "field.get", "index.get", "index.get.unchecked"):
        if ins.typ not in ("", "unknown", "int", "bool", "float"):
            return REF_BORROWED
    return REF_UNKNOWN


def ir_definition_ownership(m: IRModule, f: IRFunc) -> IROwnership:
    nv: int = ir_func_vreg_count(f)
    facts: IROwnership = IROwnership(nv, len(f.slot_tys))
    for block in f.blocks:
        for ins in block.insts:
            v: int = ins.dst
            if v >= 0:
                facts.defs[v] += 1
                facts.types[v] = ins.typ if facts.defs[v] == 1 else ""
    copies: dict[int, list[int]] = {}
    queue: list[int] = []
    for block in f.blocks:
        for ins in block.insts:
            v = ins.dst
            if v < 0 or facts.defs[v] != 1:
                continue
            if ins.op == "mov" and len(ins.uses) == 1:
                source: int = ins.uses[0]
                if source not in copies:
                    copies[source] = []
                copies[source].append(v)
                continue
            facts.kind[v] = ir_reference_kind(m, ins, facts.types)
            if facts.kind[v] == REF_OWNED:
                facts.root[v] = v
            if facts.kind[v] != REF_UNKNOWN:
                queue.append(v)
    while queue:
        source = queue.pop()
        if source in copies:
            for target in copies[source]:
                # A bitwise copy does not produce a second owned reference.
                facts.root[target] = facts.root[source]
                facts.kind[target] = REF_IMMORTAL if facts.kind[source] == REF_IMMORTAL else REF_BORROWED
                queue.append(target)
    return facts


def ir_reference_use(ins: IRInst, position: int) -> int:
    op: str = ins.op
    if op == "call.rt":
        effect: str = runtime_entry(ins.operands.symbol).effect(position)
        if effect == "t":
            return REF_CONSUME
        if effect == "r":
            return REF_READ
        if effect == "w":
            return REF_READ | REF_WRITE
        if effect == "c":
            return REF_READ | REF_CAPTURE
        return REF_ALL
    if op in IRC_UNKNOWN_CALL_OPS or op == "call.direct":
        return REF_ALL
    if op in IRC_MEMORY_WRITE_OPS:
        if position == 0 and op != "struct.copy":
            return REF_WRITE | REF_READ
        return REF_CAPTURE | REF_READ
    if op == "return":
        return REF_CAPTURE | REF_READ
    if op in IRC_GLOBAL_WRITE_OPS or op in ("tuple.new", "list.new", "gen.yield", "gen.await"):
        return REF_CAPTURE | REF_READ
    if op in ("len", "branch", "index.get", "index.get.unchecked") or op.startswith("cmp."):
        return REF_READ
    if op.startswith("field.get") or op.startswith("ptr.load"):
        return REF_READ
    # Unknown transformations, dynamic calls and derived addresses may publish.
    return REF_ALL


class ReferenceFlow:
    # Each function has a private interval of registers followed by slot nodes.
    # A transfer src -> dst propagates may-effects back from dst to src.
    def __init__(self) -> None:
        self.offsets: list[int] = []
        self.slots: list[int] = []
        self.mask: list[int] = []
        self.sources: dict[int, list[int]] = {}

    def link(self, source: int, target: int) -> None:
        if target not in self.sources:
            self.sources[target] = []
        self.sources[target].append(source)

    def mark(self, node: int, effect: int) -> None:
        self.mask[node] = self.mask[node] | effect

    def solve(self) -> None:
        work: list[int] = []
        for node in self.sources:
            if self.mask[node]:
                work.append(node)
        while work:
            dst: int = work.pop()
            for src in self.sources[dst]:
                before: int = self.mask[src]
                self.mark(src, self.mask[dst])
                if before != self.mask[src] and src in self.sources:
                    work.append(src)


def ir_reference_edges(m: IRModule, fi: int, flow: ReferenceFlow) -> None:
    base: int = flow.offsets[fi]
    slots: int = flow.slots[fi]
    for block in m.funcs[fi].blocks:
        for ins in block.insts:
            op: str = ins.op
            if op == "slot.addr":
                flow.mark(slots + ins.operands.slot, REF_ALL)
            if ins.rw_slot >= 0:
                flow.mark(slots + ins.rw_slot, REF_ALL)
            if op == "load.slot" and ins.dst >= 0:
                flow.link(slots + ins.operands.slot, base + ins.dst)
            for pos, v in enumerate(ins.uses):
                src: int = base + v
                if op == "mov" and ins.dst >= 0:
                    flow.link(src, base + ins.dst)
                elif op == "store.slot":
                    flow.link(src, slots + ins.operands.slot)
                elif op == "call.direct":
                    callee: int = ins.operands.function
                    if callee < 0 or callee >= len(m.funcs) or pos >= len(m.funcs[callee].params) or not m.funcs[callee].blocks:
                        flow.mark(src, REF_ALL)
                    else:
                        param: int = m.funcs[callee].params[pos].slot
                        flow.link(src, flow.slots[callee] + param)
                        flow.mark(src, REF_READ)
                else:
                    flow.mark(src, ir_reference_use(ins, pos))


def ir_reference_graph(m: IRModule) -> list[IROwnership]:
    # Flow insensitive union across blocks and call sites. Recursion is just
    # another cycle in the same finite bit lattice, never a recursion cutoff.
    result: list[IROwnership] = []
    flow: ReferenceFlow = ReferenceFlow()
    size: int = 0
    for f in m.funcs:
        facts: IROwnership = ir_definition_ownership(m, f)
        result.append(facts)
        flow.offsets.append(size)
        size += len(facts.kind)
        flow.slots.append(size)
        size += len(f.slot_tys)
    flow.mask = ir_zero_list(size)
    for fi in range(len(m.funcs)):
        ir_reference_edges(m, fi, flow)
    flow.solve()
    for fi, f in enumerate(m.funcs):
        facts = result[fi]
        for v in range(len(facts.effects)):
            facts.effects[v] = flow.mask[flow.offsets[fi] + v]
        for slot in range(len(f.slot_tys)):
            facts.slots[slot] = flow.mask[flow.slots[fi] + slot]
        for p in f.params:
            facts.params.append(facts.slots[p.slot])
    return result
