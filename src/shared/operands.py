# A payload is owned by one instruction. The spelling of numeric constants is
# preserved until target conversion (notably float bits and unsigned values).
class IROperands:
    def __init__(self) -> None:
        self.slot: int = -1
        self.global_id: int = -1
        self.literal: int = -1
        self.target: int = -1
        self.target2: int = -1
        self.function: int = -1
        self.method: int = -1
        self.class_id: int = -1
        self.module_id: int = -1
        self.frame: int = -1
        self.offset: int = -1
        self.state: int = -1
        self.immediate: str = ""
        self.symbol: str = ""

    def copy(self) -> IROperands:
        out: IROperands = IROperands()
        out.slot = self.slot
        out.global_id = self.global_id
        out.literal = self.literal
        out.target = self.target
        out.target2 = self.target2
        out.function = self.function
        out.method = self.method
        out.class_id = self.class_id
        out.module_id = self.module_id
        out.frame = self.frame
        out.offset = self.offset
        out.state = self.state
        out.immediate = self.immediate
        out.symbol = self.symbol
        return out

    def same(self, other: IROperands) -> bool:
        return (self.slot == other.slot and self.global_id == other.global_id and
                self.literal == other.literal and self.target == other.target and
                self.target2 == other.target2 and self.function == other.function and
                self.method == other.method and self.class_id == other.class_id and
                self.module_id == other.module_id and self.frame == other.frame and
                self.offset == other.offset and self.state == other.state and
                self.immediate == other.immediate and self.symbol == other.symbol)


def operand_registers(args: str) -> list[int]:
    result: list[int] = []
    start: int = args.find("%")
    while start >= 0:
        end: int = start + 1
        while end < len(args) and "0" <= args[end] and args[end] <= "9":
            end += 1
        if end == start + 1:
            raise ValueError("ir_model: '%' without vreg digits: " + args)
        result.append(int(args[start + 1:end]))
        start = args.find("%", end)
    return result


def operand_number(text: str, prefix: str) -> int:
    # References are unsigned decimal IDs. A missing ID must not alias zero.
    if not text.startswith(prefix) or len(text) <= len(prefix):
        return -1
    for i in range(len(prefix), len(text)):
        if text[i] < "0" or text[i] > "9":
            return -1
    return int(text[len(prefix):])


def decode_operands(op: str, args: str) -> IROperands:
    # Compatibility boundary for serialized IR and passes that still supply
    # canonical arguments. Builders can provide these fields directly.
    out: IROperands = IROperands()
    if op in ("const.int", "const.float", "struct.new"):
        out.immediate = args
    elif op in ("const.str", "const.big"):
        out.literal = operand_number(args, "#")
    elif op in ("load.slot", "store.slot", "slot.addr"):
        out.slot = operand_number(args.split(",")[0], "s")
    elif op in ("load.global", "store.global"):
        out.global_id = operand_number(args.split(",")[0], "g")
    elif op in ("load.extern", "store.extern"):
        out.global_id = operand_number(args.split(",")[0], "v")
    elif op == "jump":
        out.target = operand_number(args.strip(), "bb")
    elif op == "branch":
        parts: list[str] = args.split(",")
        if len(parts) == 3:
            out.target = operand_number(parts[1].strip(), "bb")
            out.target2 = operand_number(parts[2].strip(), "bb")
    elif op in ("func.addr", "func.code"):
        out.function = operand_number(args, "f")
    elif op == "call.direct":
        out.function = operand_number(args[:args.find("(")], "f")
    elif op in ("call.rt", "call.extern"):
        out.symbol = args[:args.find("(")]
    elif op == "class.extaddr":
        out.symbol = args
    elif op in ("class.addr", "obj.new"):
        out.class_id = operand_number(args, "c")
    elif op in ("vcall", "vcall.static", "super.vcall"):
        left: int = args.find("[")
        right: int = args.find("]")
        if op == "super.vcall":
            out.class_id = operand_number(args[:right], "[")
            left = args.find("[", right + 1)
            right = args.find("]", left + 1)
        if left >= 0 and right > left:
            out.method = operand_number(args[left:right], "[")
    elif op == "import.module":
        out.module_id = operand_number(args, "m")
    elif op == "gen.new":
        out.frame = operand_number(args, "g")
    elif op == "gen.set":
        fields: list[str] = args.split(",")
        if len(fields) == 3:
            out.slot = operand_number(fields[1].strip(), "s")
    elif op in ("gen.await", "gen.yield"):
        out.state = operand_number(args[args.find("=") + 1:], "")
    elif op.startswith("field."):
        off: str = args[args.find("+") + 1:]
        if op.startswith("field.set"):
            off = off.split(" ")[0]
        out.offset = int(off)
    elif op == "struct.copy":
        out.immediate = args[args.find(",") + 1:].strip()
    return out


def operand_list(values: list[int], first: int) -> str:
    words: list[str] = []
    for i in range(first, len(values)):
        words.append("%" + str(values[i]))
    return ", ".join(words)


def operand_args(op: str, data: IROperands, regs: list[int]) -> str:
    # Shared spelling for newly constructed records and remapped optimizer copies.
    if op in ("const.int", "const.float", "struct.new"):
        return data.immediate
    if op == "const.str" or op == "const.big":
        return "#" + str(data.literal)
    if op in ("func.addr", "func.code"):
        return "f" + str(data.function)
    if op in ("class.addr", "obj.new"):
        return "c" + str(data.class_id)
    if op == "class.extaddr":
        return data.symbol
    if op == "import.module":
        return "m" + str(data.module_id)
    if op in ("load.slot", "store.slot", "slot.addr", "load.global", "store.global",
              "load.extern", "store.extern", "global.addr"):
        ref: str = "s" + str(data.slot)
        if op.endswith(".extern"):
            ref = "v" + str(data.global_id)
        elif op.endswith(".global") or op == "global.addr":
            ref = "g" + str(data.global_id)
        if op.startswith("store."):
            ref += ", %" + str(regs[0])
        return ref
    if op == "branch":
        return "%" + str(regs[0]) + ", bb" + str(data.target) + ", bb" + str(data.target2)
    if op == "jump":
        return "bb" + str(data.target)
    if op == "call.rt" or op == "call.extern":
        return data.symbol + "(" + operand_list(regs, 0) + ")"
    if op == "call.direct":
        return "f" + str(data.function) + "(" + operand_list(regs, 0) + ")"
    if op == "call":
        return "%" + str(regs[0]) + "(" + operand_list(regs, 1) + ")"
    if op in ("vcall", "vcall.static", "super.vcall"):
        receiver: str = "%" + str(regs[0]) + "[" + str(data.method) + "]"
        if op == "super.vcall":
            receiver = "[" + str(data.class_id) + "] " + receiver
        return receiver + "(" + operand_list(regs, 1) + ")"
    if op in ("list.new", "tuple.new"):
        return "{" + operand_list(regs, 0) + "}"
    if op.startswith("field."):
        field: str = "%" + str(regs[0]) + "+" + str(data.offset)
        if op.startswith("field.set"):
            field += " = %" + str(regs[1])
        return field
    if op.startswith("ptr.") or op.startswith("index."):
        access: str = "%" + str(regs[0]) + "[%" + str(regs[1]) + "]"
        if op.startswith("ptr.store") or op.startswith("index.set"):
            access += " = %" + str(regs[2])
        return access
    if op == "struct.copy":
        return "%" + str(regs[0]) + ", " + data.immediate
    if op == "gen.new":
        return "g" + str(data.frame)
    if op == "gen.set":
        return "%" + str(regs[0]) + ", s" + str(data.slot) + ", %" + str(regs[1])
    if op == "gen.await" or op == "gen.yield":
        return "%" + str(regs[0]) + ", state=" + str(data.state)
    if op == "return" and not regs:
        return "none"
    return operand_list(regs, 0)
