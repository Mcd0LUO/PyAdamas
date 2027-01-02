# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


class MachineOperand:
    # An index denotes a logical object, not a byte offset. Distinct virtual
    # registers may intentionally share one spill object after allocation.
    def __init__(self, kind: str, index: int, reg: str, offset: int) -> None:
        self.kind: str = kind
        self.index: int = index
        self.reg: str = reg
        self.offset: int = offset
        self.text: str = self.render()

    def render(self) -> str:
        if self.kind == "gpr" or self.kind == "fp":
            return self.reg
        if self.kind == "imm":
            return "$" + str(self.index)
        if self.kind == "dead":
            return ""
        return str(self.offset) + "(" + self.reg + ")"


def machine_register(name: str) -> MachineOperand:
    kind: str = "fp" if name.startswith("%xmm") else "gpr"
    return MachineOperand(kind, -1, name, 0)


MACHINE_PSEUDOS: dict[str, int] = {
    "import.module": 1, "call": 1, "const.float": 1, "convert": 1, "const.str": 1,
    "const.big": 1, "load.global": 1, "store.global": 1, "load.extern": 1, "store.extern": 1,
    "func.addr": 1, "func.code": 1, "load.slot": 1, "setjmp": 1, "store.slot": 1,
    "slot.addr": 1, "branch": 1, "jump": 1, "return": 1, "call.direct": 1,
    "obj.new": 1, "struct.new": 1, "struct.copy": 1, "field.get": 1, "field.get1": 1,
    "field.get1s": 1, "field.get2": 1, "field.get2s": 1, "field.get4": 1, "field.get4u": 1,
    "field.get4f": 1, "field.set": 1, "field.set1": 1, "field.set2": 1, "field.set4": 1,
    "field.set4f": 1, "field.addr": 1, "ptr.load": 1, "ptr.load4f": 1, "ptr.store": 1,
    "ptr.store1": 1, "ptr.store2": 1, "ptr.store4": 1, "ptr.store4f": 1, "class.addr": 1,
    "class.extaddr": 1, "vcall.static": 1, "vcall": 1, "super.vcall": 1, "call.rt": 1,
    "call.extern": 1, "list.new": 1, "tuple.new": 1, "index.get": 1, "index.get.unchecked": 1,
    "index.set": 1, "index.set.unchecked": 1, "len": 1, "gen.new": 1, "gen.set": 1,
    "gen.state": 1, "gen.closing": 1, "gen.exc": 1, "gen.take.exc": 1, "gen.sent": 1,
    "gen.await": 1, "gen.yield": 1, "gen.rethrow": 1, "gen.done": 1, "eh.begin": 1,
    "eh.end": 1, "eh.landing.pad": 1,
}


class MachineInst:
    source: Inst
    opcode: str
    original: str
    symbol: str
    function: int
    encoding: int
    typ: str
    mnemonic: str
    dst: int
    reads: list[int]
    call: list[MachineCall]
    slot: int
    targets: list[int]

    # Target pseudos keep the structured source for type-specific expansion,
    # relocations and debug origins. No emitted assembly is parsed back.
    def __init__(self, ins: Inst) -> None:
        self.source: Inst = ins
        self.opcode: str = ins.op
        self.original: str = ins.op
        self.symbol: str = ins.rt
        self.function: int = ins.func
        self.encoding: int = ins.ival
        self.typ: str = ins.typ
        self.mnemonic: str = ""
        self.dst: int = ins.dst
        self.reads: list[int] = ins.uses[:]
        self.call: list[MachineCall] = []
        self.slot: int = -1
        self.targets: list[int] = []
        op: str = ins.op
        if op == "jump" or op == "branch":
            self.targets.append(ins.tgt)
            if op == "branch":
                self.targets.append(ins.tgt2)
        elif op in ("load.slot", "store.slot", "slot.addr"):
            self.slot = ins.sidx
        elif op == "mov":
            self.opcode = "copy"
            self.mnemonic = "movq"
        elif op == "const.int" or op == "const.none":
            self.opcode = "imm"
            self.mnemonic = "movq" if ins.ival >= -2147483648 and ins.ival <= 2147483647 else "movabsq"
        elif op.startswith("bin.") and bin_kind(op) >= 0:
            self.opcode = "alu"
            if ins.typ == "float":
                if op == "bin.add":
                    self.mnemonic = "addsd"
                elif op == "bin.sub":
                    self.mnemonic = "subsd"
                elif op == "bin.mul":
                    self.mnemonic = "mulsd"
                elif op == "bin.div":
                    self.mnemonic = "divsd"
            elif op in ("bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or", "bin.xor"):
                self.mnemonic = bin_mnem(ins.ival)
        elif op.startswith("un.") and un_kind(op) >= 0:
            self.opcode = "unary"
        elif op.startswith("cmp.") and cmp_kind(op) >= 0:
            self.opcode = "compare"
        elif op not in MACHINE_PSEUDOS:
            raise ValueError("machine: unsupported operation " + op)


class MachineFunction:
    def __init__(self) -> None:
        self.blocks: list[list[MachineInst]] = []
        self.succ: list[list[int]] = []
        self.interval_regs: list[int] = []
        self.interval_starts: list[int] = []
        self.interval_ends: list[int] = []
        self.interval_order: list[int] = []
        self.slots: list[MachineOperand] = []
        self.vregs: list[MachineOperand] = []
        self.records: list[MachineOperand] = []
        self.tags: list[MachineOperand] = []
        self.frame: list[MachineFrame] = []
        self.entry: list[MachineCall] = []
        self.compact: bool = False


def machine_select(f: Func) -> None:
    unit: MachineFunction = MachineFunction()
    formals: list[str] = []
    for param in f.params:
        if param.slot < 0 or param.slot >= f.n_named:
            raise ValueError("machine: invalid parameter slot in " + f.irname)
        formals.append(param.ty)
    unit.entry.append(MachineCall(f.plan.abi, formals))
    for bi, block in enumerate(f.blocks):
        if bi != block.blk:
            raise ValueError("machine: invalid block number in " + f.irname)
        rows: list[MachineInst] = []
        for ins in block.insts:
            inst: MachineInst = MachineInst(ins)
            if inst.opcode == "call.rt":
                runtime_check_call(ins.rt, len(inst.reads))
            for v in inst.reads:
                if v < 0 or v >= f.nv:
                    raise ValueError("machine: invalid virtual register in " + f.irname)
            if inst.opcode in ("load.slot", "store.slot", "slot.addr") and (inst.slot < 0 or inst.slot >= f.n_named):
                raise ValueError("machine: invalid slot in " + f.irname)
            for target in inst.targets:
                if target < 0 or target >= len(f.blocks):
                    raise ValueError("machine: invalid branch target in " + f.irname)
            rows.append(inst)
        edges: list[int] = []
        if rows:
            edges = rows[-1].targets[:]
        if not edges and bi + 1 < len(f.blocks) and not block_terminated(block):
            edges.append(bi + 1)
        unit.blocks.append(rows)
        unit.succ.append(edges)
    f.machine = unit


def machine_bind_calls(f: Func) -> None:
    for rows in f.machine.blocks:
        for inst in rows:
            if inst.opcode == "call.direct":
                types: list[str] = []
                for v in inst.reads:
                    types.append(f.vtypes[v])
                inst.call.append(MachineCall(f.plan.abi, types))


def machine_assign_spills(f: Func, rs_v: list[int], rs_s: list[int], rs_e: list[int],
                          dead: list[int], total_pos: int) -> None:
    # Inclusive intervals; retain sort tie order for deterministic frame numbering.
    nv: int = f.nv
    order: list[int] = []
    i2: int = 0
    while i2 < len(rs_v):
        order.append(i2)
        i2 += 1
    std_sort_ranges(order, rs_s, rs_e)
    # Sorted starts are unchanged. Release in lexicographic (end, slot)
    # order; the free stack must see exactly the original tie breaking.
    slots: list[int] = zero_list(nv)
    nslots: int = 0
    stride: int = nv + 1
    active: list[int] = []
    free: list[int] = []
    for r in order:
        boundary: int = rs_s[r] * stride
        while len(active) > 0 and active[0] < boundary:
            free.append(active[0] % stride)
            tail_key: int = active.pop()
            if active:
                hole: int = 0
                while hole * 2 + 1 < len(active):
                    child: int = hole * 2 + 1
                    if child + 1 < len(active) and active[child + 1] < active[child]:
                        child += 1
                    if active[child] >= tail_key:
                        break
                    active[hole] = active[child]
                    hole = child
                active[hole] = tail_key
        s: int = 0
        if free:
            s = free.pop()
        else:
            s = nslots
            nslots += 1
        slots[rs_v[r]] = s
        # Whole-function intervals can never become free during this sweep.
        if rs_e[r] < total_pos:
            key: int = rs_e[r] * stride + s
            pos2: int = len(active)
            active.append(key)
            while pos2 > 0:
                parent: int = (pos2 - 1) >> 1
                if active[parent] <= key:
                    break
                active[pos2] = active[parent]
                pos2 = parent
            active[pos2] = key
    if dead:
        sent: int = nslots
        nslots += 1
        for dv in dead:
            slots[dv] = sent
    f.vreg_slot = slots
    f.n_vreg_slots = nslots
    unit: MachineFunction = f.machine
    unit.interval_regs = rs_v
    unit.interval_starts = rs_s
    unit.interval_ends = rs_e
    unit.interval_order = order


def machine_verify_intervals(f: Func) -> None:
    unit: MachineFunction = f.machine
    occupied: list[int] = neg_list(f.n_vreg_slots)
    for index in unit.interval_order:
        reg: int = unit.interval_regs[index]
        home: int = f.vreg_slot[reg]
        start: int = unit.interval_starts[index]
        end: int = unit.interval_ends[index]
        if start > end or start <= occupied[home]:
            raise ValueError("machine: overlapping spill lifetimes in " + f.irname)
        occupied[home] = end


def machine_layout(f: Func, total: int) -> None:
    frame: MachineFrame = MachineFrame(f, total)
    f.machine.frame = [frame]
    f.machine.records.clear()
    for i in range(frame.record):
        f.machine.records.append(MachineOperand("record", i, "%rsp", frame.pad - 8 * (frame.record - i)))


def machine_promote(f: Func) -> None:
    for v, name in enumerate(f.o2_vreg_reg):
        if name != "":
            f.machine.vregs[v] = machine_register(name)


def machine_compact(f: Func) -> None:
    # Preserve equivalence classes, not the obsolete uncompressed offsets.
    unit: MachineFunction = f.machine
    unit.compact = True
    word: int = 0
    for s, operand in enumerate(unit.slots):
        if operand.kind == "local":
            unit.slots[s] = MachineOperand("local", s, "%rsp", f.out_bytes + 8 * word)
            word += 1
    offsets: list[int] = neg_list(f.n_vreg_slots)
    for v, operand in enumerate(unit.vregs):
        if operand.kind != "spill":
            continue
        if f.def_count[v] == 0:
            unit.vregs[v] = MachineOperand("dead", v, "", 0)
            continue
        index: int = operand.index
        if offsets[index] < 0:
            offsets[index] = f.out_bytes + 8 * word
            word += 1
        unit.vregs[v] = MachineOperand("spill", index, "%rsp", offsets[index])
    layout_stack_words(f, word)


def machine_verify_register(f: Func, operand: MachineOperand, name: str, ty: str) -> None:
    if operand.reg != name or operand.text != name or operand.index != -1 or operand.offset != 0:
        raise ValueError("machine: stale physical register")
    if operand.kind == "fp":
        if ty != "float" or (name not in FP_SLOT_REGS and name not in ("%xmm3", "%xmm4", "%xmm5", "%xmm6", "%xmm7")):
            raise ValueError("machine: invalid FP allocation " + name)
        if f.plan.abi.win64 and name not in ("%xmm3", "%xmm4", "%xmm5") and name not in f.saved_xmms:
            raise ValueError("machine: unsaved Win64 XMM register " + name)
    elif operand.kind == "gpr":
        if name not in f.saved_regs and name not in ("%r8", "%r9") and name not in f.plan.abi.var_caller:
            raise ValueError("machine: unavailable integer register " + name)
        if name in f.pin_entry:
            raise ValueError("machine: pinned parameter conflict " + name)
    else:
        raise ValueError("machine: allocation is not a register")


def machine_verify_object(op: MachineOperand, kind: str, index: int, offset: int) -> None:
    base: str = "%r15" if kind == "generator" else "%rsp"
    if op.kind != kind or op.index != index or op.reg != base or op.offset != offset or op.text != op.render():
        raise ValueError("machine: invalid " + kind + " object " + str(index))


def machine_verify_allocations(f: Func, frame: MachineFrame) -> None:
    unit: MachineFunction = f.machine
    if len(unit.slots) != f.n_named or len(unit.vregs) != f.nv or len(unit.tags) != f.n_tag_words:
        raise ValueError("machine: incomplete allocation in " + f.irname)
    if len(f.slot_reg) != f.n_named or (f.o2_vreg_reg and len(f.o2_vreg_reg) != f.nv):
        raise ValueError("machine: incomplete register map")
    if unit.compact and (frame.record or frame.tags or f.is_gen):
        raise ValueError("machine: cannot compact a managed frame")
    word: int = 0
    for s, place in enumerate(unit.slots):
        if f.is_gen:
            machine_verify_object(place, "generator", s, (10 + s) * 8)
        elif f.slot_reg[s] != "":
            machine_verify_register(f, place, f.slot_reg[s], f.slot_ty[s])
        else:
            machine_verify_object(place, "local", s, f.out_bytes + 8 * (word if unit.compact else s))
            word += 1
    if not unit.compact:
        word = f.n_named
    offsets: list[int] = neg_list(f.n_vreg_slots)
    for v, place in enumerate(unit.vregs):
        if f.o2_vreg_reg and f.o2_vreg_reg[v] != "":
            machine_verify_register(f, place, f.o2_vreg_reg[v], f.vtypes[v])
        elif unit.compact and not f.def_count[v]:
            if place.kind != "dead" or f.use_count[v]:
                raise ValueError("machine: live value has no home")
        else:
            home: int = f.vreg_slot[v]
            if unit.compact:
                if offsets[home] < 0:
                    offsets[home] = word
                    word += 1
                home_word: int = offsets[home]
            else:
                home_word = f.n_named + home
            machine_verify_object(place, "spill", home, f.out_bytes + 8 * home_word)
    if unit.compact:
        if word != frame.total:
            raise ValueError("machine: compact frame size mismatch")
    elif frame.compressed:
        raise ValueError("machine: unexpected frame compression")
    for i, tag in enumerate(unit.tags):
        machine_verify_object(tag, "tag", i, f.out_bytes + 8 * (f.n_named + f.n_vreg_slots + i))
    if len(unit.records) != frame.record:
        raise ValueError("machine: missing frame record")
    for i, record in enumerate(unit.records):
        machine_verify_object(record, "record", i, f.pad - 8 * (frame.record - i))


def machine_double_source(f: Func, v: int) -> bool:
    ty: str = f.vtypes[v]
    if ty == "float" or (ty == "float | None" and not f.types.boxed_optionals):
        return True
    # asyncio_run_vreg_ty deliberately carries an unboxed double as a word.
    # Never infer that arbitrary dynamic values or integer words are doubles.
    if ty != "unknown" or not machine_unique_def(f, v):
        return False
    for producer in f.machine.blocks[f.def_block[v]]:
        if producer.dst == v:
            return producer.opcode == "call.rt" and runtime_entry(producer.symbol).protocol == "unboxed_word"
    return False


def machine_verify_runtime_result(f: Func, mi: MachineInst, entry: RuntimeEntry) -> None:
    if mi.dst < 0 or mi.dst >= len(f.vtypes):
        return
    if f.use_count[mi.dst] == 0:
        return
    dty: str = mi.typ
    if dty == "":
        dty = f.vtypes[mi.dst]
    sig: str = entry.signature
    if len(sig) == 0:
        return
    proto: str = entry.protocol
    if proto == "raw":
        return
    if proto == "tagged" or proto == "writeback" or proto == "unboxed_word":
        if is_fp_ty(dty) == 1:
            raise ValueError("machine: runtime " + mi.symbol + " result class mismatch")
        return
    r0: str = sig[0]
    if r0 == "v":
        raise ValueError("machine: void runtime result used: " + mi.symbol)
    if r0 == "f":
        if is_fp_ty(dty) == 0:
            raise ValueError("machine: runtime " + mi.symbol + " result class mismatch")
        return
    if is_fp_ty(dty) == 1:
        raise ValueError("machine: runtime " + mi.symbol + " result class mismatch")


def machine_verify_runtime(f: Func, mi: MachineInst, outgoing: int) -> None:
    if mi.symbol != mi.source.rt:
        raise ValueError("machine: stale runtime target " + mi.symbol)
    entry: RuntimeEntry = runtime_entry(mi.symbol)
    if entry.arity < 0:
        # Native module gateways use their own signature and marshalling.
        return
    abi: TargetABI = f.plan.abi
    for i, v in enumerate(mi.reads):
        if entry.signature[i + 1] == "f" and not machine_double_source(f, v):
            raise ValueError("machine: expected double in " + mi.symbol + " argument " + str(i))
    if abi.win64:
        # Budget the largest expansion. Pair results add a hidden pointer
        # before the tagged arguments and need a disjoint result buffer.
        argc: int = len(entry.signature) - 1
        if entry.protocol == "tagged":
            argc = len(runtime_entry(mi.symbol + "_t").signature)
            if WIN_PAIR_OFFSET + RT_DYNAMIC_BYTES > outgoing or argc * RT_WORD_BYTES > WIN_PAIR_OFFSET:
                raise ValueError("machine: invalid pair return area for " + mi.symbol)
        if outgoing < abi.shadow_space or outgoing < argc * RT_WORD_BYTES:
            raise ValueError("machine: runtime arguments exceed frame for " + mi.symbol)
    machine_verify_runtime_result(f, mi, entry)


# Independent of the selector and bin_mnem: an empty mnemonic denotes a
# multi-instruction expansion, never a wildcard.
MACHINE_WORD_OPS: dict[str, str] = {
    "bin.add": "addq", "bin.sub": "subq", "bin.mul": "imulq",
    "bin.and": "andq", "bin.or": "orq", "bin.xor": "xorq",
}
MACHINE_DOUBLE_OPS: dict[str, str] = {
    "bin.add": "addsd", "bin.sub": "subsd", "bin.mul": "mulsd", "bin.div": "divsd",
}


def machine_verify_selection(mi: MachineInst, ins: Inst) -> None:
    op: str = ins.op
    expected: str = op
    mnemonic: str = ""
    if op == "mov":
        expected = "copy"
        mnemonic = "movq"
    elif op == "const.int" or op == "const.none":
        expected = "imm"
        mnemonic = "movq" if -2147483648 <= ins.ival and ins.ival <= 2147483647 else "movabsq"
    elif op.startswith("bin."):
        expected = "alu"
        if ins.ival < 0 or bin_kind(op) != ins.ival:
            raise ValueError("machine: invalid ALU selection")
        if ins.typ == "float":
            mnemonic = MACHINE_DOUBLE_OPS.get(op, "")
        else:
            mnemonic = MACHINE_WORD_OPS.get(op, "")
    elif op.startswith("cmp."):
        expected = "compare"
        if ins.ival < 0 or cmp_kind(op) != ins.ival:
            raise ValueError("machine: invalid comparison selection")
    elif op.startswith("un."):
        expected = "unary"
        if ins.ival < 0 or un_kind(op) != ins.ival:
            raise ValueError("machine: invalid unary selection")
    elif op not in MACHINE_PSEUDOS:
        raise ValueError("machine: unknown source operation " + op)
    if mi.opcode != expected or mi.mnemonic != mnemonic:
        raise ValueError("machine: opcode or mnemonic mismatch for " + op)
    if mi.symbol != ins.rt or mi.function != ins.func:
        raise ValueError("machine: stale instruction target")
    if op != "call.direct" and mi.call:
        raise ValueError("machine: unexpected call layout")


def machine_verify_direct(m: Module, f: Func, mi: MachineInst, outgoing: int) -> None:
    ins: Inst = mi.source
    if ins.func < 0 or ins.func >= len(m.funcs) or len(mi.call) != 1:
        raise ValueError("machine: invalid direct call")
    callee: Func = m.funcs[ins.func]
    if callee.idx != ins.func or callee.plan.abi.name != f.plan.abi.name:
        raise ValueError("machine: invalid direct target " + callee.irname)
    # lower_skip_fn reserves an index without a body or formal slots. A
    # declaration carrying formals still has a checkable calling convention.
    signature: bool = len(callee.blocks) > 0 or len(callee.params) > 0
    if signature and len(mi.reads) != len(callee.params):
        raise ValueError("machine: direct arity mismatch for " + callee.irname)
    types: list[str] = []
    for i, v in enumerate(mi.reads):
        actual: str = f.vtypes[v]
        # Explicit conversions already define a new vreg. Nominal types may
        # differ within the word bank; even spilled doubles retain FP class.
        if signature and (actual == "float") != (callee.params[i].ty == "float"):
            raise ValueError("machine: direct argument class mismatch for " + callee.irname + " argument " + str(i))
        types.append(actual)
    if mi.dst >= 0 and f.use_count[mi.dst] > 0 and (f.vtypes[mi.dst] == "float") != (callee.ret == "float"):
        raise ValueError("machine: direct result class mismatch for " + callee.irname)
    mi.call[0].verify(f.plan.abi, types)
    if mi.call[0].stack_area + 8 * call_ptag_words_direct(m, ins) > outgoing:
        raise ValueError("machine: outgoing arguments exceed frame in " + f.irname)


def machine_verify(m: Module, f: Func) -> None:
    unit: MachineFunction = f.machine
    if len(unit.frame) != 1 or len(unit.entry) != 1 or f.plan.abi.name != m.plan.abi.name:
        raise ValueError("machine: missing frame or incompatible ABI in " + f.irname)
    frame: MachineFrame = unit.frame[0]
    frame.verify(f)
    machine_verify_intervals(f)
    machine_verify_allocations(f, frame)
    types: list[str] = []
    for param in f.params:
        types.append(param.ty)
    unit.entry[0].verify(f.plan.abi, types)
    if len(unit.blocks) != len(f.blocks) or len(unit.succ) != len(f.blocks):
        raise ValueError("machine: missing blocks")
    for bi, rows in enumerate(unit.blocks):
        if f.blocks[bi].blk != bi:
            raise ValueError("machine: non-contiguous block labels in " + f.irname)
        if len(rows) != len(f.blocks[bi].insts):
            raise ValueError("machine: stale instruction stream")
        if rows:
            tail: MachineInst = rows[-1]
            if tail.targets and unit.succ[bi] != tail.targets:
                raise ValueError("machine: inconsistent successors")
        for i, mi in enumerate(rows):
            ins: Inst = f.blocks[bi].insts[i]
            if mi.source is not ins or mi.dst != ins.dst or mi.dst >= f.nv or mi.dst < -1 or mi.reads != ins.uses:
                raise ValueError("machine: stale operands in " + f.irname)
            if ins.op != mi.original or ins.ival != mi.encoding or ins.typ != mi.typ:
                raise ValueError("machine: stale instruction selection")
            machine_verify_selection(mi, ins)
            if mi.opcode == "imm" and (mi.reads or mi.dst < 0):
                raise ValueError("machine: invalid immediate")
            if mi.slot >= 0 and (mi.slot >= f.n_named or mi.slot != ins.sidx):
                raise ValueError("machine: stale slot")
            if mi.targets and (mi.targets[0] != ins.tgt or (len(mi.targets) == 2 and mi.targets[1] != ins.tgt2)):
                raise ValueError("machine: stale branch")
            if mi.opcode in ("alu", "compare") and len(mi.reads) != 2:
                raise ValueError("machine: missing binary operand")
            if mi.opcode in ("copy", "unary", "branch", "store.slot") and len(mi.reads) != 1:
                raise ValueError("machine: missing source operand")
            if mi.opcode == "slot.addr" and unit.slots[mi.slot].kind not in ("local", "generator"):
                raise ValueError("machine: address of promoted slot")
            if mi.opcode == "call.rt":
                machine_verify_runtime(f, mi, frame.outgoing)
            if mi.opcode == "call.direct":
                machine_verify_direct(m, f, mi, frame.outgoing)
