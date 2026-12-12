# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2a.py —— asm_analysis.py 之后的 R61 M4 新增段（-O2 发射形态基础：
# 开关/入口别名/落点省跳助手）。
# 顺序契约：asm_analysis.py → asm_o2a.py → asm_o2.py → asm_emit_alu.py（助手在前）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
        emit1(st, "jmp", ".Lincdone_" + str(done))
        emit(st, ".Lincnonpos_" + str(nonpos) + ":")
        emit1(st, "jmp", ".Lincslow_" + str(slow))
    emit(st, ".Lincslow_" + str(slow) + ":")
    emit1(st, "call", "pa_rc_inc_slow")
    emit(st, ".Lincdone_" + str(done) + ":")

ASM_OPT2: list[int] = [0]

# stage0 backend/core.h CMP 算子反条件表（CmpKind 顺序 Lt/Le/Gt/Ge/Eq/Ne，
# 与 asm_emit_alu.py 的 CMP_JCC/CMP_JCC_U 同序）。
CMP_JCC_INV: list[str] = ["jge", "jg", "jle", "jl", "jne", "je"]
CMP_JCC_INV_U: list[str] = ["jae", "ja", "jbe", "jb", "jne", "je"]


def opt2_on() -> int:
    return ASM_OPT2[0]


def entry_ref(fi: int) -> str:
    # stage0 backend/core.h entry_ref：INLINE_OPT（-O2 默认开）下函数入口引用
    # 统一改用 .LfNe 别名标签（对齐入口，P0 对齐入口别名）。
    if ASM_OPT2[0] == 1:
        return ".Lf" + str(fi) + "e"
    return ".Lf" + str(fi)


def next_block_is(f: Func, tgt: int) -> int:
    # stage0 backend/core.h layout_next_is：tgt 是否就是当前块在发射顺序里的下一块。
    # R62 M4：layout_next 由 asm_o2_layout.o2_layout_plan 填入（未重排 = 恒等 b+1）。
    if ASM_OPT2[0] == 0:
        return 0
    if tgt < 0 or tgt >= len(f.blocks):
        return 0
    nxt: list[int] = f.layout_next
    if len(nxt) == len(f.blocks):
        cur: int = EMIT_BLK[0]
        if cur >= 0 and cur < len(nxt):
            if nxt[cur] == tgt:
                return 1
        return 0
    if EMIT_BLK[0] + 1 == tgt:
        return 1
    return 0



def o2_emit_cmp_branch_int(st: EmitState, f: Func, br: Inst, is_u64: int, ival: int) -> None:
    # stage0 -O2 落点省跳（backend/fuse.cpp gen_cmp_branch 末段）。
    if next_block_is(f, br.tgt) == 1:
        if is_u64 == 1:
            emit1(st, CMP_JCC_INV_U[ival], block_label(f.idx, br.tgt2))
        else:
            emit1(st, CMP_JCC_INV[ival], block_label(f.idx, br.tgt2))
        return
    if next_block_is(f, br.tgt2) == 1:
        if is_u64 == 1:
            emit1(st, CMP_JCC_U[ival], block_label(f.idx, br.tgt))
        else:
            emit1(st, CMP_JCC[ival], block_label(f.idx, br.tgt))
        return
    if is_u64 == 1:
        emit1(st, CMP_JCC_U[ival], block_label(f.idx, br.tgt))
    else:
        emit1(st, CMP_JCC[ival], block_label(f.idx, br.tgt))
    emit1(st, "jmp", block_label(f.idx, br.tgt2))


def o2_emit_cmp_branch_fp_tail(st: EmitState, f: Func, br: Inst, kind: int,
                               jcc: str, inv: str, ordered: int) -> None:
    # stage0 -O2 落点省跳（backend/fuse.cpp gen_cmp_branch_fp）。
    if kind == 5:
        if next_block_is(f, br.tgt) == 1:
            emit1(st, "jp", block_label(f.idx, br.tgt))
            emit1(st, "je", block_label(f.idx, br.tgt2))
        elif next_block_is(f, br.tgt2) == 1:
            emit1(st, "jp", block_label(f.idx, br.tgt))
            emit1(st, "jne", block_label(f.idx, br.tgt))
        else:
            emit1(st, "jp", block_label(f.idx, br.tgt))
            emit1(st, "jne", block_label(f.idx, br.tgt))
            emit1(st, "jmp", block_label(f.idx, br.tgt2))
        return
    if next_block_is(f, br.tgt) == 1:
        if ordered == 1:
            emit1(st, "jp", block_label(f.idx, br.tgt2))
        emit1(st, inv, block_label(f.idx, br.tgt2))
        return
    if next_block_is(f, br.tgt2) == 1:
        if ordered == 1:
            emit1(st, "jp", block_label(f.idx, br.tgt2))
        emit1(st, jcc, block_label(f.idx, br.tgt))
        return
    if ordered == 1:
        emit1(st, "jp", block_label(f.idx, br.tgt2))
    emit1(st, jcc, block_label(f.idx, br.tgt))
    emit1(st, "jmp", block_label(f.idx, br.tgt2))


def o2_emit_str_slow_branch(st: EmitState, f: Func, br: Inst, eq: int) -> None:
    # stage0 -O2 慢路落点省跳（backend/ops_cmp.cpp gen_cmp_strconst_branch）。
    tgt_t: str = block_label(f.idx, br.tgt)
    tgt_f: str = block_label(f.idx, br.tgt2)
    if next_block_is(f, br.tgt) == 1:
        if eq == 1:
            emit1(st, "je", tgt_f)
        else:
            emit1(st, "jne", tgt_f)
        return
    if next_block_is(f, br.tgt2) == 1:
        if eq == 1:
            emit1(st, "jne", tgt_t)
        else:
            emit1(st, "je", tgt_t)
        return
    if eq == 1:
        emit1(st, "jne", tgt_t)
    else:
        emit1(st, "je", tgt_t)
    emit1(st, "jmp", tgt_f)


def o2_fp_bin_inplace(st: EmitState, d: str, sa: str, sb: str, mn: str) -> int:
    # stage0 -O2 浮点就地算（backend/ops.cpp gen_bin_fp 的 opt_ >= 1 快路径）。
    if ASM_OPT2[0] == 0:
        return 0
    if len(d) <= 4 or d[0:4] != "%xmm":
        return 0
    if sb == d and sa != d:
        return 0
    if sa != d:
        move_fp(st, d, sa)
    emit2(st, mn, sb, d)
    return 1
