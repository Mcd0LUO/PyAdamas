# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_emit_fixed.py —— B02：定宽整数（i8/i16/i32/u8/u16/u32/u64）的
# asm 发射（cpp-final:src/backend/int_fixed.cpp 的 gen_bin_int_fixed/norm_int_rax 逐位复刻）。
# 顺序契约：asm_emit_alu.py → asm_emit_fixed.py → asm_emit.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def is_fixed_ty_a(t: str) -> int:
    # 定宽整数的 IR 类型文本（i64 在 IR 里是 int，故不在表内）。
    if t in ("i8", "i16", "i32", "u8"):
        return 1
    if t in ("u16", "u32", "u64"):
        return 1
    return 0

def norm_fixed_rax(st: EmitState, t: str) -> None:
    # cpp-final:src/backend/int_fixed.cpp norm_int_rax：按宽度回绕成规范值（符号/零扩展）。
    # 64 位（u64）不归一化（宽度已满）；i64 的 IR 类型文本是 int，不走本表。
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
    # cpp-final:src/backend/ops_cmp.cpp gen_convert 的定宽整数目标分支：截断到宽度 + 扩展。
    from_ty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if is_fp_ty(from_ty) == 1:
        emit2(st, "cvttsd2siq", src_mop(f, st, ins.uses[0]), "%rax")
    else:
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    norm_fixed_rax(st, ins.typ)
    emit2(st, "movq", "%rax", dst_mop(f, st, ins.dst))

def gen_div_fixed(st: EmitState, f: Func, ins: Inst, mode: int) -> None:
    # gen_div 的「不落槽」版：调用方统一 norm + move_to（-O0 口径逐位复刻，
    # 区别只在结尾不 move_to；常数除数走 gen_div_const 的同一强度削减）。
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
    emit1(st, "call", "pa_panic_div0")
    emit(st, ok + ":")
    emit2(st, "cmpq", "$-1", "%rcx")
    emit1(st, "jne", ok2)
    emit1(st, "movabsq", "$0x8000000000000000, %r8")
    emit2(st, "cmpq", "%r8", "%rax")
    emit1(st, "jne", ok2)
    emit1(st, "call", "pa_panic_overflow")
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
    # cpp-final:src/backend/int_fixed.cpp gen_bin_int_fixed 的「宽度 <64」路径：左操作数落
    # %rax、按 op 直接算、定宽除数走 2 的幂快路径或 floor/mod 序列，最后按
    # 结果宽度回绕（norm_fixed_rax）再落目标槽。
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
        # 宽度 <64 的定宽槽内值恒非负 → sar == shr（stage0 同口径）。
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
        emit1(st, "call", "pa_pow_i64")
    else:
        fail("unsupported fixed-width binop: " + ins.text)
    norm_fixed_rax(st, ins.typ)
    move_to(st, d, "%rax")
