# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

class BodyTransport:
    # Per-request speculation and projection state; never a source of type facts.
    def __init__(self) -> None:
        self.packets: list[str] = []
        self.restored: int = 0
        self.lazy: int = 0  # allow deferred decode only for in-memory O0
        self.lanes: list[int] = []
        self.rank: int = -1
        self.workers: int = 0


def lower_body_lanes(m: IrMod, body: list[Node], jobs: int) -> list[list[int]]:
    if jobs < 2 or len(m.fn_names) < 64 or len(m.fn_names) != len(m.fn_info):
        return []
    # Reject the speculation before forking, not while binding lexical facts.
    for binding in m.body_plans:
        if m.body_plans[binding].facts.declared_globals:
            return []
    for owner in m.imports.registry.items:
        for method in owner.body_plans:
            if method.facts.declared_globals:
                return []
    lanes: list[list[int]] = []
    weights: list[int] = [0] * jobs
    while len(lanes) < jobs:
        lanes.append([])
    for n in body:
        if n.kind == "FUNCDEF":
            fi: int = fn_find(m, head_args(n.head))
            if fi < 1 or m.fn_info[fi-1].line != n.line or m.fn_async[fi-1] != 0:
                return []
            if fi < len(m.fn_info) and m.fn_info[fi].parent == fi:
                continue
            if ft_has_lru_decorator(m.imports, n) != 0 or cm_func_has(m, fi) != 0:
                return []
            target: int = 0
            j: int = 1
            while j < jobs:
                if weights[j] < weights[target]:
                    target = j
                j += 1
            size: int = 8 + len(grp(n, "body:"))
            if fi < len(m.fn_info) and m.fn_info[fi].line > n.line:
                size += m.fn_info[fi].line - n.line
            weights[target] += size
            lanes[target].append(fi)
    for lane in lanes:
        if len(lane) == 0:
            return []
    return lanes


def emit_selected_bodies(m: IrMod, env: Env, f0: IrFn, body: list[Node], lanes: list[list[int]], rank: int) -> list[str]:
    # Only the forked worker installs selection state. The parent always
    # traverses the original module in source order, with or without packets.
    m.transport.rank = rank
    m.transport.workers = len(lanes)
    m.transport.lanes = [0] * (len(m.fn_names) + 1)
    for group in lanes:
        for idx in group:
            m.transport.lanes[idx] = 1
    batch: list[int] = lanes[rank]
    m.transport.packets = [""] * m.fn_scan_count
    for idx in batch:
        m.transport.lanes[idx] = 2
    gen_stmts(m, f0, env, body)
    for fi in batch:
        if m.transport.packets[m.fn_expected[fi-1]] == "":
            return []
    records: list[str] = []
    i: int = 1
    while i < len(m.transport.packets):
        if m.transport.packets[i] != "":
            records.append(str(i) + chr(2) + m.transport.packets[i] + chr(1))
        i += 1
    return records


def lower_stage_payload(staged: list[str], payload: str) -> bool:
    if len(payload) == 0 or payload[len(payload)-1] != chr(1):
        return False
    for packet in payload.split(chr(1)):
        if packet == "":
            continue
        split: int = packet.find(chr(2))
        if split < 1 or split + 1 >= len(packet):
            return False
        key: int = 0
        pos: int = 0
        while pos < split:
            digit: int = ord(packet[pos]) - 48
            if digit < 0 or digit > 9:
                return False
            pos += 1
            key = key * 10 + digit
            if key >= len(staged):
                return False
        if key == 0 or staged[key] != "":
            return False
        staged[key] = packet[split+1:]
    return True


def lower_publish_bodies(m: IrMod, lanes: list[list[int]], payloads: list[str]) -> bool:
    # Accept method packets in addition to scheduled top-level functions.
    # A failed batch leaves no worker data visible to lower_finish_module.
    if not lanes or len(payloads) != len(lanes):
        return False
    staged: list[str] = [""] * m.fn_scan_count
    for rank in range(len(lanes)):
        # Another lane cannot satisfy this worker’s scheduled declarations.
        for fi in lanes[rank]:
            if fi < 1 or fi > len(m.fn_expected):
                return False
            key: int = m.fn_expected[fi-1]
            if key <= 0 or key >= len(staged) or staged[key] != "":
                return False
        if not lower_stage_payload(staged, payloads[rank]):
            return False
        for expected in lanes[rank]:
            if staged[m.fn_expected[expected-1]] == "":
                return False
    m.transport.packets = staged
    return True


# Workers own a frozen declaration snapshot. Transfer the original
# Rec fields, not a dump/reparse: hidden slot, ownership and vreg facts
# never appear in textual IR. Control separators are checked before use.
def lower_pack_ints(xs: list[int]) -> str:
    values: list[str] = []
    for x in xs:
        values.append(str(x))
    return ",".join(values)

def lower_unpack_ints(text: str) -> list[int]:
    out: list[int] = []
    if text != "":
        for field in text.split(","):
            out.append(int(field))
    return out

# Fixed-width packet record: opcode, destination, prefix, type, source line,
# ordered reads, primary payload, secondary payload. Never ship rendered IR.
def lower_pack_record(fields: list[str], r: Rec) -> None:
    op: str = r.op
    data: IROperands = r.operands
    first: str = ""
    second: str = ""
    if op in ("load.slot", "store.slot", "slot.addr", "gen.set"):
        first = str(data.slot)
    elif op in ("load.global", "store.global", "load.extern", "store.extern", "global.addr"):
        first = str(data.global_id)
    elif op in ("const.str", "const.big"):
        first = str(data.literal)
    elif op in ("jump", "branch"):
        first = str(data.target)
    elif op in ("call.direct", "func.addr", "func.code"):
        first = str(data.function)
    elif op in ("vcall", "vcall.static", "super.vcall"):
        first = str(data.method)
    elif op in ("class.addr", "obj.new"):
        first = str(data.class_id)
    elif op == "import.module":
        first = str(data.module_id)
    elif op == "gen.new":
        first = str(data.frame)
    elif op in ("gen.await", "gen.yield"):
        first = str(data.state)
    elif op in ("const.int", "const.float", "struct.new", "struct.copy"):
        first = data.immediate
    elif op in ("call.rt", "call.extern", "class.extaddr"):
        first = data.symbol
    elif op.startswith("field."):
        first = str(data.offset)
    if op == "branch":
        second = str(data.target2)
    elif op == "super.vcall":
        second = str(data.class_id)
    fields.append(op)
    fields.append(str(r.dst))
    fields.append(str(r.dash))
    fields.append(r.typ)
    fields.append(str(r.line))
    fields.append(lower_pack_ints(r.uses))
    fields.append(first)
    fields.append(second)


def lower_packet_record(fn: IrFn, fields: list[str], pos: int) -> Rec:
    op: str = fields[pos]
    r: Rec = rec_simple(op)
    r.dst = int(fields[pos + 1])
    r.dash = int(fields[pos + 2])
    r.typ = fields[pos + 3]
    r.line = int(fields[pos + 4])
    r.uses = lower_unpack_ints(fields[pos + 5])
    data: IROperands = r.operands
    first: str = fields[pos + 6]
    if op in ("load.slot", "store.slot", "slot.addr", "gen.set"):
        data.slot = int(first)
    elif op in ("load.global", "store.global", "load.extern", "store.extern", "global.addr"):
        data.global_id = int(first)
    elif op in ("const.str", "const.big"):
        data.literal = int(first)
    elif op in ("jump", "branch"):
        data.target = int(first)
    elif op in ("call.direct", "func.addr", "func.code"):
        data.function = int(first)
    elif op in ("vcall", "vcall.static", "super.vcall"):
        data.method = int(first)
    elif op in ("class.addr", "obj.new"):
        data.class_id = int(first)
    elif op == "import.module":
        data.module_id = int(first)
    elif op == "gen.new":
        data.frame = int(first)
    elif op in ("gen.await", "gen.yield"):
        data.state = int(first)
    elif op in ("const.int", "const.float", "struct.new", "struct.copy"):
        data.immediate = first
    elif op in ("call.rt", "call.extern", "class.extaddr"):
        data.symbol = first
    elif op.startswith("field."):
        data.offset = int(first)
    if op == "branch":
        data.target2 = int(fields[pos + 7])
    elif op == "super.vcall":
        data.class_id = int(fields[pos + 7])
    elif op == "const.str" or op == "const.big":
        ids: list[int] = fn.literal_ids if op == "const.str" else fn.big_ids
        if data.literal < 0 or data.literal >= len(ids):
            unsup("invalid packet literal")
        data.literal = ids[data.literal]
    rec_seal(r)
    return r


def lower_pack_body(m: IrMod, fn: IrFn, dyn: int) -> str:
    sep: str = chr(4)
    fields: list[str] = [str(m.cur_line), str(m.expr_line), str(fn.has_handlers),
        lower_pack_ints(fn.params), sep.join(fn.param_ty), sep.join(fn.slot_ty),
        lower_pack_ints(fn.ownership.acquired), lower_pack_ints(fn.ownership.dynamic),
        lower_pack_ints(fn.ownership.written_params), lower_pack_ints(fn.ownership.borrowed),
        lower_pack_ints(fn.ownership.refined), sep.join(fn.vtypes), lower_pack_ints(fn.vnn),
        str(fn.nv), str(len(m.strings)), str(len(m.bigs)), sep.join(m.facts.dyn_box_sites[dyn:])]
    i: int = 0
    while i < len(m.strings):
        if m.strings[i].find(chr(3)) >= 0 or m.strings[i].find(chr(5)) >= 0:
            return ""
        fields.append(str(m.str_bytes[i]) + m.strings[i])
        i += 1
    for dec in m.bigs:
        fields.append(dec)
    header: str = chr(3).join(fields)
    fields.clear()
    weight: int = 0
    eager: bool = False
    for block in fn.blocks:
        weight += len(block.insts)
        if block.name.startswith("for.gen.body") or block.name.startswith("for.iter.fetch"):
            eager = True
        fields.append(block.name)
        fields.append(str(len(block.insts)))
        for r in block.insts:
            if r.op in ("call", "store.global", "global.addr", "func.code"):
                eager = True
            if r.op == "call.rt" and r.operands.symbol.startswith("pa_any_"):
                eager = True
            lower_pack_record(fields, r)
    mode: str = "E" if eager else "L"
    wire: str = header + chr(5) + mode + str(weight) + chr(5) + chr(3).join(fields)
    if wire.find(chr(1)) >= 0 or wire.find(chr(2)) >= 0:
        return ""
    return wire


def lower_restore_body(m: IrMod, fn: IrFn) -> None:
    parts: list[str] = m.transport.packets[fn.idx].split(chr(5))
    if len(parts) != 3 or len(parts[1]) < 2 or parts[1][0] not in ("E", "L"):
        unsup("invalid parallel packet header")
    m.transport.packets[fn.idx] = ""
    m.transport.restored += 1
    fields: list[str] = parts[0].split(chr(3))
    sep: str = chr(4)
    m.cur_line = int(fields[0])
    m.expr_line = int(fields[1])
    fn.has_handlers = int(fields[2])
    fn.params = lower_unpack_ints(fields[3])
    if fields[4] != "":
        fn.param_ty = fields[4].split(sep)
    if fields[5] != "":
        fn.slot_ty = fields[5].split(sep)
    fn.ownership.acquired = lower_unpack_ints(fields[6])
    fn.ownership.dynamic = lower_unpack_ints(fields[7])
    fn.ownership.written_params = lower_unpack_ints(fields[8])
    fn.ownership.borrowed = lower_unpack_ints(fields[9])
    fn.ownership.refined = lower_unpack_ints(fields[10])
    fn.ownership.check(len(fn.slot_ty), len(fn.params))
    fn.vtypes = fields[11].split(sep)
    fn.vnn = lower_unpack_ints(fields[12])
    fn.nv = int(fields[13])
    if len(fn.vtypes) != fn.nv or len(fn.vnn) != fn.nv or len(fn.params) != len(fn.param_ty):
        unsup("invalid parallel function metadata")
    m.funcs.append(fn)
    m.releases.pending_blocks.clear()
    m.releases.pending_owned.clear()
    strings: list[int] = []
    bigs: list[int] = []
    pos: int = 17
    while len(strings) < int(fields[14]):
        item: str = fields[pos]
        if item[0] == "0":
            strings.append(intern_str(m, item[1:]))
        else:
            strings.append(intern_bytes(m, item[1:]))
        pos += 1
    while len(bigs) < int(fields[15]):
        bigs.append(intern_big(m, fields[pos]))
        pos += 1
    if fields[16] != "":
        for note in fields[16].split(sep):
            m.facts.dyn_box_sites.append(note)
    fn.literal_ids = strings
    fn.big_ids = bigs
    fn.wire_weight = int(parts[1][1:])
    fn.wire = parts[2]
    # Global facts, captures, loop metadata and dump output need eager IR.
    if m.transport.lazy == 0 or len(m.imports.registry.items) == 0 or parts[1][0] == "E":
        lower_load_blocks(fn)


def lower_load_blocks(fn: IrFn) -> None:
    fn.blocks = lower_packet_blocks(fn)
    fn.wire = ""
    fn.wire_weight = 0


def lower_packet_blocks(fn: IrFn) -> list[BBlk]:
    # Both eager restoration and deferred workers decode into private blocks.
    fields: list[str] = fn.wire.split(chr(3))
    blocks: list[BBlk] = []
    pos: int = 0
    while pos < len(fields):
        if pos + 2 > len(fields):
            unsup("short parallel block header")
        b: BBlk = BBlk(fields[pos])
        count: int = int(fields[pos + 1])
        pos += 2
        if count < 0 or count > (len(fields) - pos) // 8:
            unsup("invalid parallel block size")
        for j in range(count):
            b.insts.append(lower_packet_record(fn, fields, pos))
            pos += 8
        blocks.append(b)
    return blocks


def lower_skip_fn(m: IrMod, stub: IrFn) -> None:
    m.funcs.append(stub)
    m.releases.pending_blocks.clear()
    m.releases.pending_owned.clear()

def lower_start_packet(m: IrMod) -> list[int]:
    m.strings = []
    m.smap = {}
    m.str_bytes = []
    m.bigs = []
    return [len(m.globals_n), len(m.imports.registry.slots), len(m.funcs), len(m.releases.functions), len(m.facts.dyn_box_sites),
            len(m.wrappers), len(m.facts.imports), len(m.fn_names), len(m.fn_defaults),
            len(m.facts.extern_vars), m.dynamic_sites]

def lower_end_packet(m: IrMod, state: list[int]) -> None:
    before: int = state[2]
    if (len(m.funcs) != before + 1 or len(m.globals_n) != state[0] or len(m.imports.registry.slots) != state[1] or
            len(m.wrappers) != state[5] or len(m.facts.imports) != state[6] or
            len(m.fn_names) != state[7] or len(m.fn_defaults) != state[8] or
            len(m.facts.extern_vars) != state[9] or m.dynamic_sites != state[10]):
        unsup("parallel function changed declarations")
    fn: IrFn = m.funcs[before]
    if len(fn.cells) != 0 or fn.env_slot >= 0 or len(m.vt_wrappers) != 0:
        unsup("parallel function requires module wrappers")
    fixup_early_range(m, state[3])
    data: str = lower_pack_body(m, fn, state[4])
    if data == "":
        unsup("invalid parallel IR")
    m.transport.packets[before] = data
