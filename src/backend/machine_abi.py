# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_machine_abi.py —— x86 SysV/Win64 结构化调用参数布局与校验（AArch64 保持旧口径兼容）。
# 顺序契约：asm_parse_meta.py → asm_machine_abi.py（本段置于 asm_parse_meta.py 之后）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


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
