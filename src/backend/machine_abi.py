# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


class MachineArg:
    def __init__(self, abi: TargetABI, typ: str, reg: int, slot: int) -> None:
        self.typ: str = typ
        self.is_fp: int = 1 if typ == "float" else 0
        self.reg: int = reg
        self.slot: int = slot
        self.offset: int = -1
        self.incoming_offset: int = -1
        self.phys: str = ""
        self.kind: str = "stack"
        if slot >= 0:
            self.offset = abi.shadow_space + slot * abi.stack_slot
            self.incoming_offset = self.offset + abi.stack_slot
        elif self.is_fp:
            self.kind = "fp"
            self.phys = abi.fp_prefix + str(reg)
        else:
            self.kind = "gpr"
            self.phys = abi.arg_int[reg]


class MachineCall:
    # Stack offsets are relative to the call site, before pushing the return PC.
    def __init__(self, abi: TargetABI, types: list[str]) -> None:
        self.target: str = abi.name
        self.args: list[MachineArg] = []
        gp: int = 0
        fp: int = 0
        stack: int = 0
        for i, ty in enumerate(types):
            floating: bool = ty == "float"
            reg: int = fp if floating else gp
            if abi.positional:
                reg = i
            limit: int = abi.n_arg_fp if floating else abi.n_arg_int
            if reg < limit:
                self.args.append(MachineArg(abi, ty, reg, -1))
                if floating:
                    fp += 1
                else:
                    gp += 1
            else:
                self.args.append(MachineArg(abi, ty, -1, stack))
                stack += 1
        self.stack_area: int = abi.shadow_space + stack * abi.stack_slot

    def legacy(self) -> list[list[int]]:
        # Compatibility for indirect calls, C arguments, and tag helpers.
        result: list[list[int]] = []
        for arg in self.args:
            result.append([arg.is_fp, arg.reg, arg.offset])
        return result

    def verify(self, abi: TargetABI, types: list[str]) -> None:
        if self.target != abi.name or len(self.args) != len(types):
            raise ValueError("machine call: ABI or arity mismatch")
        # Check slot order independently, advancing the incoming stack cursor.
        cursor: int = abi.shadow_space
        gp: int = 0
        fp: int = 0
        for i, arg in enumerate(self.args):
            floating: bool = types[i] == "float"
            if arg.typ != types[i] or arg.is_fp != (1 if floating else 0):
                raise ValueError("machine call: argument type mismatch")
            if abi.positional:
                gp = i
                fp = i
            if floating and fp < abi.n_arg_fp:
                if arg.kind != "fp" or arg.reg != fp or arg.phys != abi.fp_prefix + str(fp):
                    raise ValueError("machine call: invalid FP argument")
                fp += 1
            elif not floating and gp < abi.n_arg_int:
                if arg.kind != "gpr" or arg.reg != gp or arg.phys != abi.arg_int[gp]:
                    raise ValueError("machine call: invalid integer argument")
                gp += 1
            else:
                if (arg.kind != "stack" or arg.reg != -1 or arg.phys != "" or arg.offset != cursor or
                        arg.slot != (cursor - abi.shadow_space) // abi.stack_slot or arg.incoming_offset != cursor + abi.stack_slot):
                    raise ValueError("machine call: invalid stack argument")
                cursor += abi.stack_slot
                continue
            if arg.slot != -1 or arg.offset != -1 or arg.incoming_offset != -1:
                raise ValueError("machine call: register argument has stack home")
        if cursor != self.stack_area:
            raise ValueError("machine call: invalid outgoing area")


# Machine opcode IDs are shared by text IR, the in-process bridge and verification.
def cmp_kind(op: str) -> int:
    return relation_ir(op)


def bin_kind(op: str) -> int:
    if op == "bin.add":
        return BIN_ADD
    if op == "bin.sub":
        return BIN_SUB
    if op == "bin.mul":
        return BIN_MUL
    if op == "bin.div":
        return BIN_DIV
    if op == "bin.floordiv":
        return BIN_FLOORDIV
    if op == "bin.mod":
        return BIN_MOD
    if op == "bin.pow":
        return BIN_POW
    if op == "bin.and":
        return BIN_BITAND
    if op == "bin.or":
        return BIN_BITOR
    if op == "bin.xor":
        return BIN_BITXOR
    if op == "bin.shl":
        return BIN_SHL
    if op == "bin.shr":
        return BIN_SHR
    return -1


def un_kind(op: str) -> int:
    if op == "un.neg":
        return UN_NEG
    if op == "un.pos":
        return UN_POS
    if op == "un.bitnot":
        return UN_BITNOT
    if op == "un.not":
        return UN_NOT
    return -1


# Target-specific condition suffixes. Negation and operand reflection
# are different operations. FP unordered handling stays in the FP emitter.
class X64Condition:
    def __init__(self, kind: str, signed: str, unsigned: str, negated: str, negated_u: str) -> None:
        self.kind: str = kind
        self.signed: str = signed
        self.unsigned: str = unsigned
        self.negated: str = negated
        self.negated_u: str = negated_u


X64_INT_CONDITIONS: list[X64Condition] = [
    X64Condition("lt", "l",  "b",  "ge", "ae"),
    X64Condition("le", "le", "be", "g",  "a"),
    X64Condition("gt", "g",  "a",  "le", "be"),
    X64Condition("ge", "ge", "ae", "l",  "b"),
    X64Condition("eq", "e",  "e",  "ne", "ne"),
    X64Condition("ne", "ne", "ne", "e",  "e"),
]


# Index all branch and setcc tables by the shared relation ID, not descriptor order.
CMP_NAMES: list[str] = []
CMP_JCC: list[str] = []
CMP_INV: list[str] = []
CMP_SETCC: list[str] = []
CMP_SETCC_U: list[str] = []
CMP_JCC_U: list[str] = []
CMP_INV_U: list[str] = []


def init_x64_conditions() -> None:
    for rel in RELATIONS:
        CMP_NAMES.append(rel.kind)
        for cc in X64_INT_CONDITIONS:
            if rel.kind == cc.kind:
                CMP_JCC.append("j" + cc.signed)
                CMP_INV.append("j" + cc.negated)
                CMP_SETCC.append("set" + cc.signed)
                CMP_SETCC_U.append("set" + cc.unsigned)
                CMP_JCC_U.append("j" + cc.unsigned)
                CMP_INV_U.append("j" + cc.negated_u)
        if len(CMP_JCC) != len(CMP_NAMES):
            raise ValueError("missing or duplicate x86 condition: " + rel.kind)


init_x64_conditions()
