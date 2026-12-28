# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def is_fixed_ty_a(t: str) -> int:
    # Fixed-width integer IR type names (i64 is represented as int).
    if t in ("i8", "i16", "i32", "u8"):
        return 1
    if t in ("u16", "u32", "u64"):
        return 1
    return 0

def norm_fixed_rax(st: EmitState, t: str) -> None:
    # Wrap %rax to canonical fixed-width representation (sign/zero-extend); u64 needs no wrap.
    if t == "i8":
        emit2(st, "movsbq", "%al", "%rax")
        return
    if t == "u8":
        emit2(st, "movzbq", "%al", "%rax")
        return
    if t == "i16":
        emit_imm_i(st, "shlq", 48, "%rax")
        emit_imm_i(st, "sarq", 48, "%rax")
        return
    if t == "u16":
        emit_imm_i(st, "shlq", 48, "%rax")
        emit_imm_i(st, "shrq", 48, "%rax")
        return
    if t == "i32":
        emit2(st, "movslq", "%eax", "%rax")
        return
    if t == "u32":
        emit2(st, "movl", "%eax", "%eax")
        return

def gen_convert_fixed(st: EmitState, f: Func, ins: Inst) -> None:
    # Convert to fixed-width integer: truncate and extend.
    from_ty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if is_fp_ty(from_ty) == 1:
        emit2(st, "cvttsd2siq", src_mop(f, st, ins.uses[0]), "%rax")
    else:
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    norm_fixed_rax(st, ins.typ)
    emit2(st, "movq", "%rax", dst_mop(f, st, ins.dst))

def gen_div_fixed(st: EmitState, f: Func, ins: Inst, mode: int) -> None:
    # Like gen_div without writing back to slot; caller normalizes and stores.
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    if gen_div_const(st, f, ins, mode, sa, sb) == 1:
        return
    tag: str = "fdiv"
    if mode == DIV_MODE_MOD:
        tag = "mod"
    done: str = fresh_label(st, tag)
    emit2(st, "movq", sb, "%rcx")
    ok: str = fresh_label(st, "divok")
    ok2: str = fresh_label(st, "divok2")
    emit2(st, "testq", "%rcx", "%rcx")
    emit1(st, "jne", ok)
    emit_machine_call(st, "pa_panic_div0")
    emit(st, ok + ":")
    emit2(st, "cmpq", "$-1", "%rcx")
    emit1(st, "jne", ok2)
    emit1(st, "movabsq", "$0x8000000000000000, %r8")
    emit2(st, "cmpq", "%r8", "%rax")
    emit1(st, "jne", ok2)
    emit_machine_call(st, "pa_panic_overflow")
    emit(st, ok2 + ":")
    emit(st, "\tcqto")
    emit1(st, "idivq", "%rcx")
    emit2(st, "testq", "%rdx", "%rdx")
    emit1(st, "je", done)
    emit2(st, "movq", "%rdx", "%r8")
    emit2(st, "xorq", "%rcx", "%r8")
    emit1(st, "jns", done)
    if mode == DIV_MODE_FLOOR:
        emit1(st, "decq", "%rax")
    else:
        emit2(st, "addq", "%rcx", "%rdx")
    emit(st, done + ":")
    if mode == DIV_MODE_MOD:
        emit2(st, "movq", "%rdx", "%rax")

def gen_bin_fixed(st: EmitState, f: Func, ins: Inst, bop: int) -> None:
    # Arithmetic for fixed-width integers narrower than 64 bits; wrap result before storing.
    sa: str = src_mop(f, st, ins.uses[0])
    sb: str = src_mop(f, st, ins.uses[1])
    d: str = dst_mop(f, st, ins.dst)
    if sa != "%rax":
        emit2(st, "movq", sa, "%rax")
    cdiv: int = 0
    pow2_const: bool = False
    sv: list[int] = imm_parse(sb)
    if sv[0] == 1:
        cdiv = sv[1]
        if cdiv > 1 and (cdiv & (cdiv - 1)) == 0:
            pow2_const = True
    if bop == BIN_ADD:
        emit2(st, "addq", sb, "%rax")
    elif bop == BIN_SUB:
        emit2(st, "subq", sb, "%rax")
    elif bop == BIN_MUL:
        emit2(st, "imulq", sb, "%rax")
    elif bop == BIN_BITAND:
        emit2(st, "andq", sb, "%rax")
    elif bop == BIN_BITOR:
        emit2(st, "orq", sb, "%rax")
    elif bop == BIN_BITXOR:
        emit2(st, "xorq", sb, "%rax")
    elif bop == BIN_SHL:
        emit2(st, "movq", sb, "%rcx")
        emit2(st, "shlq", "%cl", "%rax")
    elif bop == BIN_SHR:
        # Narrow fixed-width slots hold non-negative values, so sar == shr.
        emit2(st, "movq", sb, "%rcx")
        emit2(st, "sarq", "%cl", "%rax")
    elif bop == BIN_FLOORDIV or bop == BIN_MOD:
        mode: int = DIV_MODE_FLOOR
        if bop == BIN_MOD:
            mode = DIV_MODE_MOD
        if pow2_const:
            if mode == DIV_MODE_MOD:
                emit_imm_i(st, "andq", cdiv - 1, "%rax")
            else:
                emit_imm_i(st, "shrq", pow2_log2_i(cdiv), "%rax")
        else:
            gen_div_fixed(st, f, ins, mode)
    elif bop == BIN_DIV:
        if pow2_const:
            emit_imm_i(st, "shrq", pow2_log2_i(cdiv), "%rax")
        else:
            fail("unsupported fixed-width trunc div: " + ins.text)
    elif bop == BIN_POW:
        emit2(st, "movq", sa, st.abi.arg_int[0])
        emit2(st, "movq", sb, st.abi.arg_int[1])
        emit_machine_call(st, "pa_pow_i64")
    else:
        fail("unsupported fixed-width binop: " + ins.text)
    norm_fixed_rax(st, ins.typ)
    move_to(st, d, "%rax")
