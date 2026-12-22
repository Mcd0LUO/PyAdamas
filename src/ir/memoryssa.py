# Conservative memory-effect, alias and cross-block memory-token foundation.
# Tokens form a per-function memory SSA-lite: block entry merge tokens are
# explicit and resolve to a unique dominating DEF only when every reachable
# predecessor agrees; loops, one-sided writes, unknown calls, may-raise
# instructions and EH recovery blocks stay unknown/CLOBBER barriers. This is
# not a complete heap MemorySSA: dynamic containers and unknown pointers stay
# MayAlias and cross-block forwarding is limited to proven scalar local slots.
# Merge resolution uses a per-query memo and a depth cap so deep diamond chains
# stay bounded and conservatively return MERGE instead of overflowing.
# SlotEffects supplies slot.addr origins only, never memory SSA state.

# Alias results: local slots/globals/externs and proven fresh object scalar
# fields can be disjoint or identical. Dynamic containers and unknown
# pointers stay MayAlias.
MEM_ALIAS_NO: int = 0
MEM_ALIAS_MAY: int = 1
MEM_ALIAS_MUST: int = 2

# Per-instruction effects. WRITE includes read-modify-write stores. Unknown
# calls, exception paths, allocation and address escape are barriers for
# deletion/reordering; READ is an observer, not a memory clobber by itself.
MEM_EFFECT_READ: int = 1
MEM_EFFECT_WRITE: int = 2
MEM_EFFECT_UNKNOWN_CALL: int = 4
MEM_EFFECT_EXCEPTION: int = 8
MEM_EFFECT_ALLOCATE: int = 16
MEM_EFFECT_ESCAPE: int = 32
MEM_EFFECT_UNKNOWN: int = 64

MEM_TOKEN_ENTRY: int = 0
MEM_TOKEN_DEF: int = 1
MEM_TOKEN_USE: int = 2
MEM_TOKEN_CLOBBER: int = 3
MEM_TOKEN_MERGE: int = 4

MEM_RESOLVE_DEPTH: int = 64

MEM_SCALAR_TYPES: list[str] = ["int", "bool", "float"]
MEM_SAFE_INT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                               "bin.or", "bin.xor"]
MEM_SAFE_FLOAT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul"]
MEM_KNOWN_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.div",
                             "bin.floordiv", "bin.mod", "bin.pow", "bin.and",
                             "bin.or", "bin.xor", "bin.shl", "bin.shr"]
MEM_SAFE_UNS: list[str] = ["un.neg", "un.bitnot", "un.not"]
MEM_SAFE_CMPS: list[str] = ["cmp.lt", "cmp.le", "cmp.gt", "cmp.ge",
                            "cmp.eq", "cmp.ne"]


def mem_all_effects() -> int:
    return (MEM_EFFECT_READ | MEM_EFFECT_WRITE | MEM_EFFECT_UNKNOWN_CALL |
            MEM_EFFECT_EXCEPTION | MEM_EFFECT_ALLOCATE | MEM_EFFECT_ESCAPE |
            MEM_EFFECT_UNKNOWN)


def mem_effect_reads(effect: int) -> bool:
    return (effect & MEM_EFFECT_READ) != 0


def mem_effect_writes(effect: int) -> bool:
    return (effect & MEM_EFFECT_WRITE) != 0


def mem_effect_barrier(effect: int) -> bool:
    return (effect & (MEM_EFFECT_WRITE | MEM_EFFECT_UNKNOWN_CALL |
                      MEM_EFFECT_EXCEPTION | MEM_EFFECT_ALLOCATE |
                      MEM_EFFECT_ESCAPE | MEM_EFFECT_UNKNOWN)) != 0


def mem_effect_clobbers(effect: int) -> bool:
    return (effect & (MEM_EFFECT_UNKNOWN_CALL | MEM_EFFECT_EXCEPTION |
                      MEM_EFFECT_ALLOCATE | MEM_EFFECT_ESCAPE |
                      MEM_EFFECT_UNKNOWN)) != 0


class MemoryLocation:
    def __init__(self, kind: str, ident: int, root: int) -> None:
        self.kind: str = kind
        self.ident: int = ident
        self.root: int = root
        self.owner: IRInst = IRInst()


def mem_slot_location(slot: int) -> MemoryLocation:
    return MemoryLocation("slot", slot, -1)


def mem_global_location(gid: int) -> MemoryLocation:
    return MemoryLocation("global", gid, -1)


def mem_extern_location(gid: int) -> MemoryLocation:
    return MemoryLocation("extern", gid, -1)


def mem_heap_location(root: int) -> MemoryLocation:
    return MemoryLocation("heap", -1, root)


def mem_heap_field_location(root: int, offset: int) -> MemoryLocation:
    return MemoryLocation("heap.field", offset, root)


def mem_heap_field_location_owned(owner: IRInst, root: int, offset: int) -> MemoryLocation:
    loc: MemoryLocation = MemoryLocation("heap.field", offset, root)
    loc.owner = owner
    return loc


def mem_unknown_location() -> MemoryLocation:
    return MemoryLocation("unknown", -1, -1)


def mem_alias(left: MemoryLocation, right: MemoryLocation) -> int:
    # Only a valid local slot/global identity is a reliable unique proof.
    # Externs, dynamic containers, unknown pointers and invalid ids stay May.
    if left.kind != "slot" and left.kind != "global":
        return MEM_ALIAS_MAY
    if right.kind != "slot" and right.kind != "global":
        return MEM_ALIAS_MAY
    if left.kind != right.kind:
        return MEM_ALIAS_NO
    if left.ident < 0 or right.ident < 0:
        return MEM_ALIAS_MAY
    if left.ident == right.ident:
        return MEM_ALIAS_MUST
    return MEM_ALIAS_NO


def mem_locations_may_alias(left: MemoryLocation, right: MemoryLocation) -> bool:
    return mem_alias(left, right) != MEM_ALIAS_NO


def mem_locations_cover(writes: list[MemoryLocation],
                        overwrite: list[MemoryLocation]) -> bool:
    for wanted in writes:
        covered: bool = False
        for candidate in overwrite:
            if mem_alias(wanted, candidate) == MEM_ALIAS_MUST:
                covered = True
        if not covered:
            return False
    return True


def ir_memory_inst_effect(ins: IRInst, nf: int) -> int:
    op: str = ins.op
    effect: int = 0
    if op in ("const.int", "const.float", "const.str", "const.big",
              "const.none", "func.addr", "func.code", "class.addr",
              "class.extaddr", "mov", "branch", "jump", "return"):
        effect = 0
    elif op == "convert":
        effect = MEM_EFFECT_EXCEPTION | MEM_EFFECT_ALLOCATE
    elif op in ("load.slot", "load.global", "load.extern", "len"):
        effect = MEM_EFFECT_READ
    elif op in ("store.slot", "store.global", "store.extern"):
        effect = MEM_EFFECT_WRITE
    elif op in ("slot.addr", "field.addr"):
        effect = MEM_EFFECT_ESCAPE
    elif op == "index.get" or op == "index.get.unchecked":
        effect = MEM_EFFECT_READ
    elif op == "index.set" or op == "index.set.unchecked":
        effect = MEM_EFFECT_WRITE
    elif op.startswith("field.get"):
        effect = MEM_EFFECT_READ
    elif op.startswith("field.set"):
        effect = MEM_EFFECT_WRITE
    elif op.startswith("ptr.load"):
        effect = MEM_EFFECT_READ
    elif op.startswith("ptr.store"):
        effect = MEM_EFFECT_WRITE
    elif op in ("list.new", "tuple.new", "obj.new", "struct.new", "gen.new"):
        effect = MEM_EFFECT_ALLOCATE
    elif op == "struct.copy":
        effect = MEM_EFFECT_READ | MEM_EFFECT_WRITE
    elif op == "gen.set":
        effect = MEM_EFFECT_WRITE
    elif op in ("gen.state", "gen.closing", "gen.sent", "gen.exc", "gen.done"):
        effect = MEM_EFFECT_READ
    elif op == "gen.take.exc" or op == "gen.rethrow":
        effect = MEM_EFFECT_READ | MEM_EFFECT_WRITE | MEM_EFFECT_EXCEPTION
    elif op == "gen.yield" or op == "gen.await":
        effect = (MEM_EFFECT_READ | MEM_EFFECT_WRITE | MEM_EFFECT_EXCEPTION |
                  MEM_EFFECT_UNKNOWN)
    elif op == "call.rt":
        entry: RuntimeEntry = runtime_entry(ins.operands.symbol)
        if entry.arity < 0:
            effect = mem_all_effects()
        else:
            effect = MEM_EFFECT_READ | MEM_EFFECT_WRITE
            if entry.may_raise:
                effect = effect | MEM_EFFECT_EXCEPTION
            if entry.allocates:
                effect = effect | MEM_EFFECT_ALLOCATE
    elif op == "call.direct":
        target: int = ins.operands.function
        if target < 0 or target >= nf:
            effect = mem_all_effects()
        else:
            effect = MEM_EFFECT_READ | MEM_EFFECT_WRITE | MEM_EFFECT_EXCEPTION
    elif op in ("call.extern", "call", "vcall", "vcall.static",
                "super.vcall", "import.module", "setjmp"):
        effect = mem_all_effects()
    elif op in ("eh.begin", "eh.end", "eh.landing.pad"):
        effect = MEM_EFFECT_EXCEPTION
    elif (ir_op_in(MEM_SAFE_INT_BINS, op) == 1 or
          ir_op_in(MEM_SAFE_FLOAT_BINS, op) == 1):
        if ((ins.typ == "int" or ins.typ == "bool") and
                ir_op_in(MEM_SAFE_INT_BINS, op) == 1):
            effect = 0
        elif ins.typ == "float" and ir_op_in(MEM_SAFE_FLOAT_BINS, op) == 1:
            effect = 0
        else:
            # Dynamic/string/unknown operands may allocate, raise or dispatch.
            effect = mem_all_effects()
    elif ir_op_in(MEM_KNOWN_BINS, op) == 1:
        if ir_op_in(MEM_SCALAR_TYPES, ins.typ) == 1:
            effect = MEM_EFFECT_EXCEPTION | MEM_EFFECT_ALLOCATE
        else:
            effect = mem_all_effects()
    elif ir_op_in(MEM_SAFE_UNS, op) == 1:
        if ir_op_in(MEM_SCALAR_TYPES, ins.typ) == 1:
            effect = 0
        else:
            effect = mem_all_effects()
    elif ir_op_in(MEM_SAFE_CMPS, op) == 1:
        effect = 0
    else:
        # Unknown or future opcodes fail closed.
        effect = mem_all_effects()
    if ins.rw_slot >= 0:
        effect = effect | MEM_EFFECT_WRITE
    if verify_may_raise(ins):
        effect = effect | MEM_EFFECT_EXCEPTION
    return effect


def ir_value_locations(v: int, slots: SlotEffects) -> list[MemoryLocation]:
    out: list[MemoryLocation] = []
    if v >= 0 and v in slots.origins:
        for origin in slots.origins[v]:
            out.append(mem_slot_location(origin))
        if len(out) > 0:
            return out
    out.append(mem_heap_location(-1))
    return out


def ir_fresh_field_locations(ins: IRInst, base: int, fresh: dict[int, list[int]],
                            block: int, pos: int, dom: list[list[int]],
                            owner: IRInst) -> list[MemoryLocation]:
    out: list[MemoryLocation] = []
    if base < 0 or base not in fresh:
        return out
    span: list[int] = fresh[base]
    if len(span) != 2:
        return out
    db: int = span[0]
    dp: int = span[1]
    if db == block:
        if pos <= dp:
            return out
    elif ir_dominates(dom, db, block) == False:
        return out
    off: int = ins.operands.offset
    if off < 8 or (off & 7) != 0:
        return out
    if ins.op == "field.get":
        if (ins.rw_slot >= 0 or ins.guarded_index != 0 or len(ins.uses) != 1 or
                ir_op_in(MEM_SCALAR_TYPES, ins.typ) == 0):
            return out
    elif ins.op == "field.set":
        if ins.rw_slot >= 0 or ins.guarded_index != 0 or len(ins.uses) != 2:
            return out
    else:
        return out
    out.append(mem_heap_field_location_owned(owner, base, off))
    return out


def ir_inst_memory_locations_fresh(ins: IRInst, effect: int, slots: SlotEffects,
                                   fresh: dict[int, list[int]], block: int,
                                   pos: int, dom: list[list[int]],
                                   owner: IRInst) -> tuple[list[MemoryLocation], list[MemoryLocation]]:
    op: str = ins.op
    reads: list[MemoryLocation] = []
    writes: list[MemoryLocation] = []
    base: int = -1
    if len(ins.uses) > 0:
        base = ins.uses[0]
    if op == "load.slot":
        reads.append(mem_slot_location(ins.operands.slot))
    elif op == "store.slot":
        writes.append(mem_slot_location(ins.operands.slot))
    elif op == "load.global":
        reads.append(mem_global_location(ins.operands.global_id))
    elif op == "store.global":
        writes.append(mem_global_location(ins.operands.global_id))
    elif op == "load.extern":
        reads.append(mem_extern_location(ins.operands.global_id))
    elif op == "store.extern":
        writes.append(mem_extern_location(ins.operands.global_id))
    elif op == "len" or op.startswith("index.get") or op.startswith("field.get") or op.startswith("ptr.load"):
        if op.startswith("field.get"):
            flocs: list[MemoryLocation] = ir_fresh_field_locations(ins, base, fresh, block, pos, dom, owner)
            if len(flocs) > 0:
                for loc in flocs:
                    reads.append(loc)
            else:
                for loc in ir_value_locations(base, slots):
                    reads.append(loc)
        else:
            for loc in ir_value_locations(base, slots):
                reads.append(loc)
    elif op.startswith("index.set") or op.startswith("field.set") or op.startswith("ptr.store"):
        if op.startswith("field.set"):
            flocs = ir_fresh_field_locations(ins, base, fresh, block, pos, dom, owner)
            if len(flocs) > 0:
                for loc in flocs:
                    writes.append(loc)
            else:
                for loc in ir_value_locations(base, slots):
                    writes.append(loc)
        else:
            for loc in ir_value_locations(base, slots):
                writes.append(loc)
    elif op == "struct.copy":
        for loc in ir_value_locations(base, slots):
            reads.append(loc)
            writes.append(loc)
    elif op == "gen.set" or op == "gen.take.exc" or op == "gen.rethrow" or op == "gen.yield" or op == "gen.await":
        if mem_effect_reads(effect):
            reads.append(mem_heap_location(-1))
        if mem_effect_writes(effect):
            writes.append(mem_heap_location(-1))
    elif op in ("gen.state", "gen.closing", "gen.sent", "gen.exc", "gen.done"):
        reads.append(mem_heap_location(-1))
    if op in ("call.rt", "call.direct", "call.extern", "call", "vcall",
              "vcall.static", "super.vcall", "import.module", "setjmp"):
        if mem_effect_reads(effect):
            reads.append(mem_unknown_location())
        if mem_effect_writes(effect):
            writes.append(mem_unknown_location())
    if ins.rw_slot >= 0:
        writes.append(mem_slot_location(ins.rw_slot))
    if mem_effect_reads(effect) and len(reads) == 0:
        reads.append(mem_unknown_location())
    if mem_effect_writes(effect) and len(writes) == 0:
        writes.append(mem_unknown_location())
    return (reads, writes)


def ir_inst_memory_locations(ins: IRInst, effect: int, slots: SlotEffects) -> tuple[list[MemoryLocation], list[MemoryLocation]]:
    fresh: dict[int, list[int]] = {}
    return ir_inst_memory_locations_fresh(ins, effect, slots, fresh, -1, -1, [], IRInst())


class MemoryToken:
    def __init__(self, kind: int, block: int, position: int, prev: int,
                 effect: int, locations: list[MemoryLocation], unknown: int,
                 access_index: int, preds: list[int]) -> None:
        self.kind: int = kind
        self.block: int = block
        self.position: int = position
        self.prev: int = prev
        self.effect: int = effect
        self.locations: list[MemoryLocation] = locations
        self.unknown: int = unknown
        self.access_index: int = access_index
        self.slot_preserved: int = 0
        self.preds: list[int] = preds


class MemoryAccess:
    def __init__(self, index: int, block: int, position: int, inst: IRInst,
                 effect: int, reads: list[MemoryLocation],
                 writes: list[MemoryLocation], before: int, after: int,
                 use_token: int, def_token: int) -> None:
        self.index: int = index
        self.block: int = block
        self.position: int = position
        self.inst: IRInst = inst
        self.effect: int = effect
        self.reads: list[MemoryLocation] = reads
        self.writes: list[MemoryLocation] = writes
        self.before: int = before
        self.after: int = after
        self.use_token: int = use_token
        self.def_token: int = def_token
        self.slot_preserved: int = 0


class MemorySSA:
    # Intra-block memory token chain plus explicit unknown block merges.
    def __init__(self, func: IRFunc, nf: int, nglobals: int, slots: SlotEffects,
                 class_nfields: list[int] = [], class_field_tys: list[list[str]] = [],
                 class_names: list[str] = []) -> None:
        self.func: IRFunc = func
        self.nf: int = nf
        self.nglobals: int = nglobals
        self.slots: SlotEffects = slots
        self.class_nfields: list[int] = class_nfields
        self.class_field_tys: list[list[str]] = class_field_tys
        self.class_names: list[str] = class_names
        self.owner_mark: IRInst = IRInst()
        self.accesses: list[MemoryAccess] = []
        self.tokens: list[MemoryToken] = []
        self.block_entry: list[int] = []
        self.block_exit: list[int] = []
        self.dom: list[list[int]] = []
        self.fresh_objects: dict[int, list[int]] = {}
        self.fresh_class: dict[int, list[int]] = {}
        self.build()

    def add_token(self, kind: int, block: int, position: int, prev: int,
                  effect: int, locations: list[MemoryLocation], unknown: int,
                  access_index: int, preds: list[int]) -> int:
        index: int = len(self.tokens)
        self.tokens.append(MemoryToken(kind, block, position, prev, effect,
                                       locations, unknown, access_index, preds))
        return index

    def simple_writes(self, locations: list[MemoryLocation]) -> bool:
        if len(locations) == 0:
            return False
        for loc in locations:
            if loc.kind == "heap.field":
                if loc.root < 0 or loc.ident < 0:
                    return False
                continue
            if loc.kind != "slot" and loc.kind != "global" and loc.kind != "extern":
                return False
        return True

    def scalar_local_slot_access(self, access_index: int, op: str) -> int:
        # Unaddressed, unescaped scalar local slot access; otherwise -1.
        if access_index < 0 or access_index >= len(self.accesses):
            return -1
        access: MemoryAccess = self.accesses[access_index]
        if access.inst.op != op or access.inst.rw_slot >= 0:
            return -1
        loc: MemoryLocation = mem_slot_location(-1)
        if op == "store.slot":
            if access.effect != MEM_EFFECT_WRITE or len(access.reads) != 0 or len(access.writes) != 1:
                return -1
            loc = access.writes[0]
        else:
            if access.effect != MEM_EFFECT_READ or len(access.reads) != 1 or len(access.writes) != 0:
                return -1
            loc = access.reads[0]
        if loc.kind != "slot":
            return -1
        slot: int = loc.ident
        if slot < 0 or slot >= len(self.func.slot_tys):
            return -1
        if ir_op_in(MEM_SCALAR_TYPES, self.func.slot_tys[slot]) == 0:
            return -1
        if slot >= len(self.slots.addressed) or slot >= len(self.slots.escaped):
            return -1
        if self.slots.addressed[slot] != 0 or self.slots.escaped[slot] != 0:
            return -1
        return slot

    def scalar_local_slot_load(self, access_index: int) -> int:
        return self.scalar_local_slot_access(access_index, "load.slot")

    def scalar_local_slot_store(self, access_index: int) -> int:
        return self.scalar_local_slot_access(access_index, "store.slot")

    def exception_barrier(self) -> int:
        # Any EH/setjmp/generator control flow disables cross-block forwarding.
        if self.func.handler_flag == 1:
            return 1
        for block in self.func.blocks:
            if block.name.startswith("try.") or block.name.startswith("with."):
                return 1
            for ins in block.insts:
                op: str = ins.op
                if op in ("eh.begin", "eh.end", "eh.landing.pad", "setjmp"):
                    return 1
                if len(op) > 4 and op.startswith("gen.") and op != "gen.new" and op != "gen.set":
                    return 1
        return 0

    def build_fresh_objects(self, succ: list[list[int]], pred: list[list[int]],
                            reach: list[int], eh: int) -> dict[int, list[int]]:
        fresh: dict[int, list[int]] = {}
        self.fresh_class = {}
        if eh != 0:
            return fresh
        f: IRFunc = self.func
        nv: int = ir_func_vreg_count(f)
        ndefs: list[int] = ir_zero_list(nv)
        defop: list[str] = []
        defblock: list[int] = ir_minus_list(nv)
        defpos: list[int] = ir_minus_list(nv)
        defcid: list[int] = ir_minus_list(nv)
        dtype: list[str] = []
        i: int = 0
        while i < nv:
            defop.append("")
            dtype.append("")
            i += 1
        bi: int = 0
        while bi < len(f.blocks):
            insts: list[IRInst] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                d: int = ins.dst
                if d >= 0 and d < nv:
                    ndefs[d] += 1
                    defop[d] = ins.op
                    defblock[d] = bi
                    defpos[d] = ii
                    if ins.op == "obj.new":
                        defcid[d] = ins.operands.class_id
                    if ins.typ != "":
                        dtype[d] = ins.typ
                ii += 1
            bi += 1
        cand: list[int] = []
        v: int = 0
        while v < nv:
            if ndefs[v] == 1 and defop[v] == "obj.new":
                cid: int = defcid[v]
                if cid >= 0 and cid < len(self.class_nfields) and cid < len(self.class_names):
                    nfld: int = self.class_nfields[cid]
                    if (nfld > 0 and cid < len(self.class_field_tys) and
                            len(self.class_field_tys[cid]) == nfld and
                            dtype[v] == self.class_names[cid]):
                        cand.append(v)
            v += 1
        if len(cand) == 0:
            return fresh
        # Conservative non-recursive cycle peeling: irreducible CFGs leave
        # active blocks and are treated like loops, never as fresh identities.
        nb: int = len(f.blocks)
        active: list[int] = ir_zero_list(nb)
        indeg: list[int] = ir_zero_list(nb)
        outdeg: list[int] = ir_zero_list(nb)
        b: int = 0
        while b < nb:
            if reach[b] == 1:
                active[b] = 1
            b += 1
        b = 0
        while b < nb:
            if active[b] == 1:
                k: int = 0
                while k < len(pred[b]):
                    p: int = pred[b][k]
                    if p >= 0 and p < nb and active[p] == 1:
                        indeg[b] += 1
                    k += 1
                k = 0
                while k < len(succ[b]):
                    s: int = succ[b][k]
                    if s >= 0 and s < nb and active[s] == 1:
                        outdeg[b] += 1
                    k += 1
            b += 1
        queue: list[int] = []
        b = 0
        while b < nb:
            if active[b] == 1 and (indeg[b] == 0 or outdeg[b] == 0):
                queue.append(b)
            b += 1
        head: int = 0
        while head < len(queue):
            b = queue[head]
            head += 1
            if active[b] == 0:
                continue
            active[b] = 0
            k = 0
            while k < len(pred[b]):
                p = pred[b][k]
                if p >= 0 and p < nb and active[p] == 1:
                    outdeg[p] -= 1
                    if outdeg[p] == 0:
                        queue.append(p)
                k += 1
            k = 0
            while k < len(succ[b]):
                s = succ[b][k]
                if s >= 0 and s < nb and active[s] == 1:
                    indeg[s] -= 1
                    if indeg[s] == 0:
                        queue.append(s)
                k += 1
        v = 0
        while v < len(cand):
            root: int = cand[v]
            b = defblock[root]
            if b >= 0 and b < nb and reach[b] == 1 and active[b] == 0:
                fresh[root] = [b, defpos[root]]
                cid = defcid[root]
                self.fresh_class[root] = [cid, self.class_nfields[cid]]
            v += 1
        field_types: dict[str, str] = {}
        bi = 0
        while bi < len(f.blocks):
            insts = f.blocks[bi].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                op: str = ins.op
                ui: int = 0
                while ui < len(ins.uses):
                    val: int = ins.uses[ui]
                    if val in fresh and len(fresh[val]) > 0:
                        span: list[int] = fresh[val]
                        db: int = span[0]
                        dp: int = span[1]
                        dominated: int = 0
                        if db == bi:
                            if ii > dp:
                                dominated = 1
                        elif ir_dominates(self.dom, db, bi):
                            dominated = 1
                        ok: int = 0
                        typ: str = ""
                        if dominated == 1:
                            if (op == "field.get" and ui == 0 and len(ins.uses) == 1 and
                                    ins.rw_slot < 0 and ins.guarded_index == 0):
                                off: int = ins.operands.offset
                                typ = ins.typ
                                if (ins.dst >= 0 and ins.dst < nv and ndefs[ins.dst] == 1 and
                                        off >= 8 and (off & 7) == 0 and
                                        ir_op_in(MEM_SCALAR_TYPES, typ) == 1):
                                    ok = 1
                            elif (op == "field.set" and ui == 0 and len(ins.uses) == 2 and
                                    ins.rw_slot < 0 and ins.guarded_index == 0):
                                off = ins.operands.offset
                                vt: int = ins.uses[1]
                                if vt >= 0 and vt < nv and ndefs[vt] == 1:
                                    typ = dtype[vt]
                                if off >= 8 and (off & 7) == 0 and ir_op_in(MEM_SCALAR_TYPES, typ) == 1:
                                    ok = 1
                            elif op == "call.rt" and ui == 0 and len(ins.uses) == 1:
                                sym: str = ins.operands.symbol
                                if sym == "pa_rc_temp" or sym == "pa_rc_temp_take" or sym == "pa_rc_dec":
                                    ok = 1
                        if ok == 1 and (op == "field.get" or op == "field.set"):
                            off = ins.operands.offset
                            fc: list[int] = self.fresh_class[val]
                            cid = fc[0]
                            nfld = fc[1]
                            idx: int = off // 8 - 1
                            if (idx < 0 or idx >= nfld or cid < 0 or
                                    cid >= len(self.class_field_tys) or
                                    len(self.class_field_tys[cid]) != nfld):
                                ok = 0
                            else:
                                ft: str = self.class_field_tys[cid][idx]
                                if ir_op_in(MEM_SCALAR_TYPES, ft) == 0 or ft != typ:
                                    ok = 0
                        if ok == 0:
                            fresh[val] = []
                        elif op == "field.get" or op == "field.set":
                            off = ins.operands.offset
                            key: str = str(val) + ":" + str(off)
                            if key in field_types and field_types[key] != typ:
                                fresh[val] = []
                            else:
                                field_types[key] = typ
                    ui += 1
                ii += 1
            bi += 1
        out: dict[int, list[int]] = {}
        outc: dict[int, list[int]] = {}
        for v in fresh:
            if len(fresh[v]) > 0:
                out[v] = fresh[v]
                if v in self.fresh_class:
                    outc[v] = self.fresh_class[v]
        self.fresh_class = outc
        return out

    def build(self) -> None:
        func: IRFunc = self.func
        nb: int = len(func.blocks)
        cfg: tuple[list[list[int]], list[list[int]], list[int]] = ir_normal_cfg(func, [])
        succ: list[list[int]] = cfg[0]
        pred: list[list[int]] = cfg[1]
        reach: list[int] = cfg[2]
        self.dom = ir_dominators(pred, reach)
        eh: int = self.exception_barrier()
        self.fresh_objects = self.build_fresh_objects(succ, pred, reach, eh)
        landing: list[int] = ir_zero_list(nb)
        b: int = 0
        while b < nb:
            for ins in func.blocks[b].insts:
                if ins.op == "eh.landing.pad":
                    landing[b] = 1
            b += 1
        b = 0
        while b < nb:
            entry: int = -1
            if b == 0:
                entry = self.add_token(MEM_TOKEN_ENTRY, b, -1, -1, 0, [], 1, -1, [])
            elif reach[b] == 0 or landing[b] == 1 or eh == 1:
                entry = -1
            else:
                rp: list[int] = []
                for p in pred[b]:
                    if p >= 0 and p < nb and reach[p] == 1:
                        rp.append(p)
                if len(rp) == 1 and rp[0] < b and rp[0] < len(self.block_exit):
                    entry = self.block_exit[rp[0]]
                else:
                    entry = self.add_token(MEM_TOKEN_MERGE, b, -1, -1, 0, [], 0, -1, [])
            if entry < 0:
                # No dominance/predecessor proof: merge is an unknown clobber.
                entry = self.add_token(MEM_TOKEN_CLOBBER, b, -1, -1,
                                       MEM_EFFECT_UNKNOWN, [mem_unknown_location()], 1, -1, [])
            current: int = entry
            block: IRBlock = func.blocks[b]
            pos: int = 0
            while pos < len(block.insts):
                ins: IRInst = block.insts[pos]
                effect: int = ir_memory_inst_effect(ins, self.nf)
                if effect == 0:
                    pos += 1
                    continue
                pair: tuple[list[MemoryLocation], list[MemoryLocation]] = ir_inst_memory_locations_fresh(ins, effect, self.slots, self.fresh_objects, b, pos, self.dom, self.owner_mark)
                reads: list[MemoryLocation] = pair[0]
                writes: list[MemoryLocation] = pair[1]
                before: int = current
                access_index: int = len(self.accesses)
                use_token: int = -1
                def_token: int = -1
                if mem_effect_reads(effect):
                    use_token = self.add_token(MEM_TOKEN_USE, b, pos, current, effect, reads, 0, access_index, [])
                    current = use_token
                if mem_effect_writes(effect) or mem_effect_clobbers(effect):
                    clobber: bool = mem_effect_clobbers(effect) or not self.simple_writes(writes)
                    if clobber:
                        def_token = self.add_token(MEM_TOKEN_CLOBBER, b, pos, current, effect, writes, 1, access_index, [])
                    else:
                        def_token = self.add_token(MEM_TOKEN_DEF, b, pos, current, effect, writes, 0, access_index, [])
                    current = def_token
                self.accesses.append(MemoryAccess(access_index, b, pos, ins, effect,
                                                  reads, writes, before, current,
                                                  use_token, def_token))
                pos += 1
            self.block_entry.append(entry)
            self.block_exit.append(current)
            b += 1
        # Merge predecessors are wired after every block exit token exists so
        # backedges and out-of-order blocks cannot be mistaken for no-write.
        ti: int = 0
        while ti < len(self.tokens):
            token: MemoryToken = self.tokens[ti]
            if token.kind == MEM_TOKEN_MERGE:
                mb: int = token.block
                if mb >= 0 and mb < len(pred):
                    for p in pred[mb]:
                        if p >= 0 and p < len(self.block_exit) and reach[p] == 1:
                            token.preds.append(self.block_exit[p])
                if len(token.preds) == 0:
                    token.unknown = 1
            ti += 1

    def may_alias(self, left: MemoryLocation, right: MemoryLocation) -> int:
        if left.kind == "heap.field" or right.kind == "heap.field":
            if left.kind != "heap.field" or right.kind != "heap.field":
                return MEM_ALIAS_MAY
            if self.fresh_field_ok(left) == False or self.fresh_field_ok(right) == False:
                return MEM_ALIAS_MAY
            if left.root != right.root:
                return MEM_ALIAS_NO
            if left.ident == right.ident:
                return MEM_ALIAS_MUST
            return MEM_ALIAS_NO
        if left.kind == "slot" and (left.ident < 0 or left.ident >= len(self.func.slot_tys)):
            return MEM_ALIAS_MAY
        if right.kind == "slot" and (right.ident < 0 or right.ident >= len(self.func.slot_tys)):
            return MEM_ALIAS_MAY
        if left.kind == "global" and (left.ident < 0 or left.ident >= self.nglobals):
            return MEM_ALIAS_MAY
        if right.kind == "global" and (right.ident < 0 or right.ident >= self.nglobals):
            return MEM_ALIAS_MAY
        return mem_alias(left, right)

    def fresh_field_ok(self, location: MemoryLocation) -> bool:
        if location.kind != "heap.field" or location.owner is not self.owner_mark:
            return False
        if location.root < 0 or location.ident < 8 or (location.ident & 7) != 0:
            return False
        if location.root not in self.fresh_objects or location.root not in self.fresh_class:
            return False
        span: list[int] = self.fresh_objects[location.root]
        fc: list[int] = self.fresh_class[location.root]
        if len(span) != 2 or len(fc) != 2:
            return False
        cid: int = fc[0]
        nfld: int = fc[1]
        if cid < 0 or cid >= len(self.class_nfields) or self.class_nfields[cid] != nfld:
            return False
        if cid >= len(self.class_field_tys):
            return False
        if len(self.class_field_tys[cid]) != nfld:
            return False
        idx: int = location.ident // 8 - 1
        if idx < 0 or idx >= nfld or idx >= len(self.class_field_tys[cid]):
            return False
        return ir_op_in(MEM_SCALAR_TYPES, self.class_field_tys[cid][idx]) == 1

    def access_may_read(self, access_index: int, location: MemoryLocation) -> bool:
        if access_index < 0 or access_index >= len(self.accesses):
            return True
        access: MemoryAccess = self.accesses[access_index]
        if not mem_effect_reads(access.effect):
            return False
        if len(access.reads) == 0:
            return True
        for read in access.reads:
            if self.may_alias(read, location) != MEM_ALIAS_NO:
                return True
        return False

    def access_may_write(self, access_index: int, location: MemoryLocation) -> bool:
        if access_index < 0 or access_index >= len(self.accesses):
            return True
        access: MemoryAccess = self.accesses[access_index]
        if not mem_effect_writes(access.effect):
            return False
        if len(access.writes) == 0:
            return True
        for write in access.writes:
            if self.may_alias(write, location) != MEM_ALIAS_NO:
                return True
        return False

    def resolve_merge(self, merge_id: int, location: MemoryLocation,
                      active: dict[int, int], memo: dict[int, int], depth: int) -> int:
        # A merge resolves only when every reachable predecessor agrees on the
        # same dominating DEF token. Loops, one-sided writes, cycles and EH
        # barriers return the recognizable MERGE token as unknown.
        if merge_id in active:
            return merge_id
        if merge_id in memo:
            return memo[merge_id]
        if depth >= MEM_RESOLVE_DEPTH:
            memo[merge_id] = merge_id
            return merge_id
        merge: MemoryToken = self.tokens[merge_id]
        if merge.unknown != 0 or len(merge.preds) == 0:
            memo[merge_id] = merge_id
            return merge_id
        active[merge_id] = 1
        result: int = -1
        for pred_token in merge.preds:
            resolved: int = self.resolve_token(pred_token, location, active, memo, depth + 1)
            if resolved < 0 or self.tokens[resolved].kind != MEM_TOKEN_DEF or self.tokens[resolved].unknown != 0:
                del active[merge_id]
                memo[merge_id] = merge_id
                return merge_id
            if result < 0:
                result = resolved
            elif result != resolved:
                del active[merge_id]
                memo[merge_id] = merge_id
                return merge_id
        if result < 0 or not ir_dominates(self.dom, self.tokens[result].block, merge.block):
            del active[merge_id]
            memo[merge_id] = merge_id
            return merge_id
        del active[merge_id]
        memo[merge_id] = result
        return result

    def preserves_slot_location(self, location: MemoryLocation) -> bool:
        # A call proven not to touch caller scalar slots can only be pierced
        # for unaddressed, unescaped scalar local slots. Heap/global/extern
        # queries and addressed/escaped slots keep the generic CLOBBER.
        if location.kind != "slot":
            return False
        slot: int = location.ident
        if slot < 0 or slot >= len(self.func.slot_tys):
            return False
        if ir_op_in(MEM_SCALAR_TYPES, self.func.slot_tys[slot]) == 0:
            return False
        if slot >= len(self.slots.addressed) or slot >= len(self.slots.escaped):
            return False
        return self.slots.addressed[slot] == 0 and self.slots.escaped[slot] == 0

    def apply_call_preserves(self, m: IRModule, fi: int,
                             effects: list[IRCallEffects]) -> None:
        ai: int = 0
        while ai < len(self.accesses):
            acc: MemoryAccess = self.accesses[ai]
            if acc.inst.op == "call.direct" and ir_call_preserves_slots(m, fi, acc.inst, effects):
                acc.slot_preserved = 1
                if acc.def_token >= 0 and self.tokens[acc.def_token].kind == MEM_TOKEN_CLOBBER:
                    self.tokens[acc.def_token].slot_preserved = 1
                if acc.use_token >= 0:
                    self.tokens[acc.use_token].slot_preserved = 1
            ai += 1

    def resolve_token(self, token_id: int, location: MemoryLocation,
                      active: dict[int, int], memo: dict[int, int], depth: int) -> int:
        if token_id < 0:
            return -1
        if token_id in memo:
            return memo[token_id]
        visited: list[int] = []
        cur: int = token_id
        result: int = -1
        while cur >= 0:
            if cur in memo:
                result = memo[cur]
                break
            token: MemoryToken = self.tokens[cur]
            if token.kind == MEM_TOKEN_ENTRY or token.kind == MEM_TOKEN_CLOBBER:
                if (token.kind == MEM_TOKEN_CLOBBER and token.slot_preserved == 1 and
                        self.preserves_slot_location(location)):
                    visited.append(cur)
                    cur = token.prev
                    continue
                result = cur
                visited.append(cur)
                break
            if token.kind == MEM_TOKEN_DEF:
                matched: bool = False
                for written in token.locations:
                    if self.may_alias(written, location) != MEM_ALIAS_NO:
                        matched = True
                if matched:
                    result = cur
                    visited.append(cur)
                    break
            elif token.kind == MEM_TOKEN_MERGE:
                result = self.resolve_merge(cur, location, active, memo, depth)
                visited.append(cur)
                break
            visited.append(cur)
            cur = token.prev
        for seen in visited:
            memo[seen] = result
        return result

    def reaching_token(self, access_index: int, location: MemoryLocation) -> int:
        # Latest DEF/CLOBBER/ENTRY/MERGE before the access that may write
        # location. -1 means no token evidence; MERGE/CLOBBER/ENTRY are unknown
        # barriers, only a DEF token is a proven store for forwarding.
        if access_index < 0 or access_index >= len(self.accesses):
            return -1
        active: dict[int, int] = {}
        memo: dict[int, int] = {}
        return self.resolve_token(self.accesses[access_index].before, location, active, memo, 0)

    def token_kind(self, token_id: int) -> int:
        if token_id < 0 or token_id >= len(self.tokens):
            return -1
        return self.tokens[token_id].kind

    def token_is_def(self, token_id: int) -> bool:
        if token_id < 0 or token_id >= len(self.tokens):
            return False
        token: MemoryToken = self.tokens[token_id]
        return token.kind == MEM_TOKEN_DEF and token.unknown == 0

    def reaching_def_access(self, access_index: int, location: MemoryLocation) -> int:
        token_id: int = self.reaching_token(access_index, location)
        if not self.token_is_def(token_id):
            return -1
        token: MemoryToken = self.tokens[token_id]
        if len(token.locations) != 1:
            return -1
        if self.may_alias(token.locations[0], location) != MEM_ALIAS_MUST:
            return -1
        def_index: int = token.access_index
        if def_index < 0 or def_index >= len(self.accesses):
            return -1
        access: MemoryAccess = self.accesses[def_index]
        if access.effect != MEM_EFFECT_WRITE or len(access.writes) != 1:
            return -1
        return def_index

    def store_dead_in_block(self, access_index: int) -> bool:
        # Very conservative DSE query: only an adjacent pure scalar local
        # store.slot (unaddressed, unescaped int/bool/float) overwritten by a
        # same-slot store can prove the first store dead. Global/extern/pointer
        # writes, heap/dynamic/unknown slots, reads, barriers, EH and
        # cross-block uses refuse.
        if access_index < 0 or access_index >= len(self.accesses):
            return False
        first: MemoryAccess = self.accesses[access_index]
        first_slot: int = self.scalar_local_slot_store(access_index)
        if first_slot < 0:
            return False
        next_index: int = access_index + 1
        if next_index >= len(self.accesses):
            return False
        second: MemoryAccess = self.accesses[next_index]
        if second.block != first.block:
            return False
        if self.scalar_local_slot_store(next_index) != first_slot:
            return False
        return True


def ir_memory_ssa_with_effects(m: IRModule, fi: int,
                               effects: list[IRCallEffects]) -> MemorySSA:
    f: IRFunc = m.funcs[fi]
    class_nfields: list[int] = []
    class_names: list[str] = []
    ci: int = 0
    while ci < len(m.classes):
        class_nfields.append(m.classes[ci].nfields)
        class_names.append(m.classes[ci].name)
        ci += 1
    ssa: MemorySSA = MemorySSA(f, len(m.funcs), len(m.globals), ir_slot_effects(f),
                              class_nfields, m.class_field_tys, class_names)
    ssa.apply_call_preserves(m, fi, effects)
    return ssa


def ir_memory_ssa(m: IRModule, fi: int) -> MemorySSA:
    effects: list[IRCallEffects] = ir_analysis_manager(m).call_effects(m)
    return ir_memory_ssa_with_effects(m, fi, effects)


def ir_memory_module_ssa(m: IRModule) -> list[MemorySSA]:
    out: list[MemorySSA] = []
    effects: list[IRCallEffects] = ir_analysis_manager(m).call_effects(m)
    fi: int = 0
    while fi < len(m.funcs):
        out.append(ir_memory_ssa_with_effects(m, fi, effects))
        fi += 1
    return out


class MemorySummary:
    def __init__(self, effect: int, calls: list[int], recursive: int) -> None:
        self.effect: int = effect
        self.calls: list[int] = calls
        self.recursive: int = recursive

    def may_read(self) -> bool:
        return mem_effect_reads(self.effect)

    def may_write(self) -> bool:
        return mem_effect_writes(self.effect)

    def may_raise(self) -> bool:
        return (self.effect & MEM_EFFECT_EXCEPTION) != 0

    def may_allocate(self) -> bool:
        return (self.effect & MEM_EFFECT_ALLOCATE) != 0

    def unknown_call(self) -> bool:
        return (self.effect & MEM_EFFECT_UNKNOWN_CALL) != 0

    def barrier(self) -> bool:
        return mem_effect_barrier(self.effect)


def ir_memory_summaries(m: IRModule) -> list[MemorySummary]:
    # Reuse the shared direct-call graph for edges, recursion and propagation.
    graph: IRCallGraph = ir_direct_calls(m)
    nf: int = len(m.funcs)
    effects: list[int] = []
    fi: int = 0
    while fi < nf:
        effect: int = 0
        f: IRFunc = m.funcs[fi]
        for block in f.blocks:
            for ins in block.insts:
                effect = effect | ir_memory_inst_effect(ins, nf)
        effects.append(effect)
        fi += 1
    queue: list[int] = []
    in_queue: list[int] = ir_zero_list(nf)
    fi = 0
    while fi < nf:
        if effects[fi] != 0:
            queue.append(fi)
            in_queue[fi] = 1
        fi += 1
    head: int = 0
    while head < len(queue):
        callee: int = queue[head]
        head += 1
        in_queue[callee] = 0
        callers: list[int] = graph.callers[callee]
        ci: int = 0
        while ci < len(callers):
            caller: int = callers[ci]
            ci += 1
            before: int = effects[caller]
            effects[caller] = effects[caller] | effects[callee]
            if effects[caller] != before and in_queue[caller] == 0:
                in_queue[caller] = 1
                queue.append(caller)
    out: list[MemorySummary] = []
    fi = 0
    while fi < nf:
        out.append(MemorySummary(effects[fi], graph.edges[fi][:], graph.recursive[fi]))
        fi += 1
    return out


def ir_memory_function_effects(m: IRModule) -> list[int]:
    summaries: list[MemorySummary] = ir_memory_summaries(m)
    out: list[int] = []
    for summary in summaries:
        out.append(summary.effect)
    return out
