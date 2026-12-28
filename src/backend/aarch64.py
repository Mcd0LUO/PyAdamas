# Linux AArch64 scalar backend. All temporaries have stable homes across calls.
# Only immutable literals and function symbols are pointer values in this profile.
def arm_home(index: int) -> str:
    return "[sp, #" + str(index * 8) + "]"


def arm_address(symbol: str) -> str:
    return "adrp x9, " + symbol + "\nadd x9, x9, :lo12:" + symbol + "\n"


def arm_bits(value: int) -> str:
    text: str = "movz x9, #" + str(value & 65535) + "\n"
    for shift in (16, 32, 48):
        chunk: int = (value >> shift) & 65535
        if chunk != 0:
            text += "movk x9, #" + str(chunk) + ", lsl #" + str(shift) + "\n"
    return text


def arm_scalar(ty: str) -> bool:
    return ty in ("int", "bool", "float", "None", "str")


def arm_register(abi: TargetABI, place: list[int]) -> str:
    if place[0] == 1:
        return abi.fp_prefix + str(place[1])
    return abi.arg_int[place[1]]


def arm_call(module: IRModule, abi: TargetABI, ins: IRInst, base: int, types: list[str]) -> str:
    name: str = ins.args.split("(")[0]
    params: list[str] = []
    if ins.op == "call.direct":
        index: int = int(name[1:])
        if index <= 0 or index >= len(module.funcs):
            raise ValueError("arm64: invalid direct call " + name)
        callee: IRFunc = module.funcs[index]
        for param in callee.params:
            params.append(param.ty)
        name = ".Lpa_" + name
    else:
        # This profile has no heap allocations, threads, or dynamic dispatch.
        if name in ("pa_rc_inc", "pa_rc_dec", "pa_rc_dec_exit", "pa_rc_shutdown", "pa_gc_shutdown", "pa_vt_shutdown",
                    "pa_print_lock", "pa_print_unlock", "pa_rc_cleanup", "pa_rc_temp"):
            if ins.dst >= 0:
                raise ValueError("arm64: unexpected result for " + name)
            return ""
        if name == "pa_rc_mark":
            return "mov x9, #0\n"
        if name in ("pa_print_i64", "pa_print_bool", "pa_print_str", "pa_print_f64", "pa_print_none",
                    "pa_print_end", "pa_print_sep", "pa_print_flush"):
            for arg in ins.uses:
                params.append(types[arg])
        else:
            raise ValueError("arm64: unsupported runtime call " + name)
    if len(params) != len(ins.uses):
        raise ValueError("arm64: call arity mismatch " + name)
    places: list[list[int]] = classify_args_abi(abi, params)
    out: str = ""
    for i, arg in enumerate(ins.uses):
        place: list[int] = places[i]
        if (params[i] == "float") != (types[arg] == "float"):
            raise ValueError("arm64: scalar ABI mismatch " + name)
        if place[2] < 0:
            out += "ldr " + arm_register(abi, place) + ", " + arm_home(base + arg) + "\n"
        else:
            out += "ldr x9, " + arm_home(base + arg) + "\nstr x9, [sp, #" + str(place[2]) + "]\n"
    out += "bl " + name + "\n"
    if ins.dst >= 0:
        out += "fmov x9, d0\n" if ins.typ == "float" else "mov x9, x0\n"
    return out


def arm_binary(op: str, left: str, right: str, result: str) -> str:
    if left not in ("int", "bool", "float") or right not in ("int", "bool", "float"):
        raise ValueError("arm64: nonnumeric " + op)
    fp: bool = left == "float" or right == "float" or result == "float"
    out: str = ""
    if fp:
        out += "fmov d0, x9\n" if left == "float" else "scvtf d0, x9\n"
        out += "fmov d1, x10\n" if right == "float" else "scvtf d1, x10\n"
    if op.startswith("cmp."):
        cond: str = op[4:]
        if cond not in ("eq", "ne", "lt", "le", "gt", "ge"):
            raise ValueError("arm64: unsupported comparison " + op)
        if fp:
            out += "fcmp d0, d1\n"
            if cond == "lt":
                cond = "mi"
            elif cond == "le":
                cond = "ls"
        else:
            out += "cmp x9, x10\n"
        return out + "cset x9, " + cond + "\n"
    code: str = op[4:]
    if fp:
        if code in ("add", "sub", "mul"):
            return out + "f" + code + " d0, d0, d1\nfmov x9, d0\n"
        if code == "div":
            return out + "bl pa_arm_div\nfmov x9, d0\n"
    else:
        if code in ("add", "sub", "mul", "and", "or", "xor"):
            if code == "or":
                code = "orr"
            elif code == "xor":
                code = "eor"
            return code + " x9, x9, x10\n"
        if code in ("floordiv", "mod", "shl", "shr"):
            return "mov x0, x9\nmov x1, x10\nbl pa_arm_" + code + "\nmov x9, x0\n"
    raise ValueError("arm64: unsupported binary operation " + op)


def arm_instruction(m: IRModule, abi: TargetABI, ins: IRInst, label: str, slots: int, base: int, types: list[str]) -> str:
    op: str = ins.op
    args: str = ins.args
    out: str = ""
    if op == "jump":
        return "b " + label + args + "\n"
    if op == "branch":
        edges: list[int] = ir_inst_bb_targets(ins)
        cond_ty: str = types[ins.uses[0]]
        if cond_ty == "float":
            # NaN is true; -0.0 is false. FCMP sets Z=0 for unordered and unequal.
            return ("ldr x9, " + arm_home(base + ins.uses[0]) + "\nfmov d0, x9\nfcmp d0, #0.0\n" +
                    "b.ne " + label + "bb" + str(edges[0]) + "\nb " + label + "bb" + str(edges[1]) + "\n")
        if cond_ty == "str":
            return ("ldr x9, " + arm_home(base + ins.uses[0]) + "\nldr x9, [x9]\ncbnz x9, " +
                    label + "bb" + str(edges[0]) + "\nb " + label + "bb" + str(edges[1]) + "\n")
        if cond_ty != "int" and cond_ty != "bool" and cond_ty != "None":
            raise ValueError("arm64: unsupported branch type " + cond_ty)
        return ("ldr x9, " + arm_home(base + ins.uses[0]) + "\ncbnz x9, " + label + "bb" + str(edges[0]) +
                "\nb " + label + "bb" + str(edges[1]) + "\n")
    if op == "return":
        if ins.uses:
            value: int = ins.uses[0]
            reg: str = abi.result_fp if types[value] == "float" else abi.result_int
            out = "ldr " + reg + ", " + arm_home(base + value) + "\n"
        else:
            out = "mov x0, #0\n"
        return out + "mov sp, x29\nldp x29, x30, [sp], #16\nret\n"
    if op in ("call.rt", "call.direct"):
        out = arm_call(m, abi, ins, base, types)
    elif op == "const.int":
        out = arm_bits(int(args))
    elif op == "const.none":
        out = "mov x9, #0\n"
    elif op == "const.float":
        out = arm_bits(f64_bits(args))
    elif op == "const.str":
        out = arm_address(".Lpa_str" + str(int(args[1:])))
    elif op == "func.addr":
        out = arm_address(".Lpa_f" + str(int(args[1:])))
    elif op == "load.slot":
        out = "ldr x9, " + arm_home(slots + int(args[1:])) + "\n"
    elif op == "store.slot":
        return ("ldr x9, " + arm_home(base + ins.uses[0]) + "\nstr x9, " +
                arm_home(slots + int(args.split(",")[0][1:])) + "\n")
    elif op in ("load.global", "store.global"):
        idx: int = int(args.split(",")[0][1:])
        if idx < 0 or idx >= len(m.globals):
            raise ValueError("arm64: invalid global")
        out = arm_address(".Lpa_g" + str(idx))
        if op == "store.global":
            return out + "ldr x10, " + arm_home(base + ins.uses[0]) + "\nstr x10, [x9]\n"
        out += "ldr x9, [x9]\n"
    elif op.startswith("bin.") or op.startswith("cmp."):
        a: int = ins.uses[0]
        b: int = ins.uses[1]
        out = "ldr x9, " + arm_home(base + a) + "\nldr x10, " + arm_home(base + b) + "\n"
        out += arm_binary(op, types[a], types[b], ins.typ)
    elif op in ("un.neg", "un.not", "un.bitnot", "un.pos", "convert", "mov"):
        v: int = ins.uses[0]
        ty: str = types[v]
        out = "ldr x9, " + arm_home(base + v) + "\n"
        if op == "mov":
            return out + "str x9, " + arm_home(base + ins.dst) + "\n"
        if ty not in ("int", "float", "bool", "str", "None"):
            raise ValueError("arm64: unsupported conversion from " + ty)
        if op == "un.neg":
            out += "eor x9, x9, #0x8000000000000000\n" if ty == "float" else "neg x9, x9\n"
        elif op == "un.bitnot":
            out += "mvn x9, x9\n"
        elif op == "un.not" or ins.typ == "bool":
            if ty == "float":
                out += "fmov d0, x9\nfcmp d0, #0.0\n"
            elif ty == "str":
                out += "ldr x9, [x9]\ncmp x9, #0\n"
            else:
                out += "cmp x9, #0\n"
            out += "cset x9, eq\n" if op == "un.not" else "cset x9, ne\n"
        elif ins.typ == "float" and ty != "float":
            out += "scvtf d0, x9\nfmov x9, d0\n"
        elif ins.typ == "int" and ty == "float":
            out += "fmov d0, x9\nbl pa_arm_int\nmov x9, x0\n"
    else:
        raise ValueError("arm64: unsupported instruction " + op + " at line " + str(ins.line))
    if ins.dst >= 0:
        out += "str x9, " + arm_home(base + ins.dst) + "\n"
    return out


def arm_function(m: IRModule, abi: TargetABI, f: IRFunc) -> str:
    if not arm_scalar(f.ret) or not f.blocks:
        raise ValueError("arm64: unsupported function " + f.label)
    types: list[str] = []
    for i in range(ir_func_vreg_count(f)):
        types.append("")
    # Reserve outgoing spill space before locals. Incoming stack arguments
    # are above the saved FP/LR pair and remain stable through recursive calls.
    slots: int = 0
    for block in f.blocks:
        for inst in block.insts:
            if inst.dst >= 0:
                if not arm_scalar(inst.typ) and not inst.typ.startswith("func("):
                    raise ValueError("arm64: unsupported value type " + inst.typ + " for " + inst.op)
                types[inst.dst] = inst.typ
            if inst.op == "call.direct" and len(inst.uses) > slots:
                slots = len(inst.uses)
    base: int = slots + len(f.slot_tys)
    align: int = abi.stack_align
    size: int = ((base + len(types)) * 8 + align - 1) // align * align
    if size > 32752:
        raise ValueError("arm64: frame exceeds immediate addressing limit")
    symbol: str = ".Lpa_f" + str(f.index)
    label: str = symbol + "_"
    out: list[str] = []
    out.append(".p2align 2\n" + symbol + ":\nstp x29, x30, [sp, #-16]!\nmov x29, sp\n")
    out.append(arm_bits(size) + "sub sp, sp, x9\n")
    for i in range(len(f.slot_tys)):
        out.append("str xzr, " + arm_home(slots + i) + "\n")
    params: list[str] = []
    for param in f.params:
        if not arm_scalar(param.ty):
            raise ValueError("arm64: unsupported parameter " + param.ty)
        params.append(param.ty)
    places: list[list[int]] = classify_args_abi(abi, params)
    for i, param in enumerate(f.params):
        place: list[int] = places[i]
        reg: str = "x9"
        if place[2] < 0:
            reg = arm_register(abi, place)
        else:
            out.append("ldr x9, [x29, #" + str(16 + place[2]) + "]\n")
        out.append("str " + reg + ", " + arm_home(slots + param.slot) + "\n")
    for block in f.blocks:
        out.append(label + "bb" + str(block.number) + ":\n")
        for ins in block.insts:
            out.append(arm_instruction(m, abi, ins, label, slots, base, types))
    out.append("brk #0\n")
    return "".join(out)


def arm_emit_module(m: IRModule, abi: TargetABI) -> str:
    """Emit AArch64 assembly for a standalone scalar IR module without classes.

    Validates IR and scalarizes local tuples before emitting text. Raises
    ValueError when ``m`` contains classes or lacks ``__pa_main`` entry.
    """
    if m.classes or not m.funcs or m.funcs[0].label != "__pa_main":
        raise ValueError("arm64: expected a standalone scalar module without classes")
    verify_pass_ir(m, "arm64 emission")
    for fn in m.funcs:
        ir_scalarize_local_tuples(fn)
    out: list[str] = [".arch armv8-a\n.section .rodata\n"]
    for idx, literal in enumerate(m.strings):
        data: list[int] = u_utf8(literal.text)
        out.append(".balign 8\n.Lpa_str" + str(idx) + ":\n.quad " + str(len(data)) + "\n")
        for byte in data:
            out.append(".byte " + str(byte) + "\n")
    out.append(".bss\n.balign 8\n")
    for idx in range(len(m.globals)):
        out.append(".Lpa_g" + str(idx) + ": .zero 8\n")
    out.append(".text\n.global main\n.type main, %function\nmain:\nb .Lpa_f0\n")
    for func in m.funcs:
        out.append(arm_function(m, abi, func))
    out.append(".section .note.GNU-stack,\"\",%progbits\n")
    return "".join(out)
