# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2a.py —— asm_analysis.py 之后的 R61 M4 新增段（-O2 发射形态基础：
# 开关/入口别名/落点省跳助手）。
# 顺序契约：asm_analysis.py → asm_o2a.py → asm_o2.py → asm_emit_alu.py（助手在前）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def is_heap_truth_ty(t: str) -> int:
    # backend/call.cpp gen_branch 的堆真值分支（TyKind::Str/List/Tuple/Dict/Set
    # 按 +0 的 len 判真）。bytes/float 不在内：仍走指针/浮点路径。
    # R61 T-COV B04：Optional[T]（"T | None"）的 TyKind 是 Optional 而非 T，
    # stage0 的真值判据按**原始类型**匹配 → Optional 走普通指针非零测试
    #（非空即真，与 CPython 对空串的语义不同，但这是 stage0 的既定口径）。
    t2: str = t
    if t2 == "str":
        return 1
    if t2 == "list" or t2[0:5] == "list[":
        return 1
    if t2 == "tuple" or t2[0:6] == "tuple[":
        return 1
    if t2 == "dict" or t2[0:5] == "dict[":
        return 1
    if t2 == "set" or t2[0:4] == "set[":
        return 1
    return 0

def idx_store_val_kind(ty: str) -> int:
    # R61 T-COV B15：pa_list_set 第 4 实参 = 新值静态写入种类（stage0
    # backend/index.cpp idx_store_heap_kind 同口径：0/1/2/4；此前误用容器元素种类）。
    if ty == IR_FLOAT:
        return 4
    if ty == "" or ty == "unknown":
        return 2
    if ty_is_heap(ty) == 1:
        return 1
    return 0
def container_elem_kind(ty: str) -> int:
    # lower 的 list_kind：0 非堆 / 1 堆 / 2 mixed/unknown / 4 全 float。
    t: str = ty
    if t[0:5] == "list[":
        inner: str = t[5:len(t) - 1]
        if inner == "float":
            return 4
        if inner == "unknown":
            # stage0 list_kind：元素类型 unknown（空 list 的洞，未细化时）→ 3。
            return 3
        if ty_is_heap(inner) == 1:
            return 1
        if ty_class(inner) == 0:
            return 0
        return 2
    if t == "list":
        # 裸 list（无元素类型）→ stage0 list_kind 的 unknown 口径 3。
        return 3
    if t[0:5] == "dict[":
        return 2
    return 2

def rec_off(f: Func, i: int) -> str:
    words: int = f.rec_words
    return str(f.pad - 8 * (words - i)) + "(%rsp)"

def emit_inc(st: EmitState, f: Func, v: int) -> None:
    nonpos: int = st.lc[0]
    st.lc[0] += 1
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    check: int = is_str_ty(f, v)
    emit2(st, "movq", src_mop(f, st, v), "%rdi")
    emit(st, "\ttestq %rdi, %rdi")
    emit(st, "\tje .Lincslow_" + asm_number(st, slow, 0))
    emit(st, "\tmovl -16(%rdi), %eax")
    emit(st, "\tcmpl $0x80000000, %eax")
    emit(st, "\tje .Lincdone_" + asm_number(st, done, 0))
    emit(st, "\ttestl %eax, %eax")
    if check == 1:
        emit(st, "\tjle .Lincslow_" + asm_number(st, slow, 0))
        emit(st, "\taddl $1, %eax")
        emit(st, "\tmovl %eax, -16(%rdi)")
        emit(st, "\tjmp .Lincdone_" + asm_number(st, done, 0))
    else:
        emit(st, "\tjle .Lincnonpos_" + asm_number(st, nonpos, 0))
        emit(st, "\taddl $1, %eax")
        emit(st, "\tmovl %eax, -16(%rdi)")
        emit(st, "\tjmp .Lincdone_" + asm_number(st, done, 0))
        emit(st, ".Lincnonpos_" + asm_number(st, nonpos, 0) + ":")
        emit(st, "\tjmp .Lincslow_" + asm_number(st, slow, 0))
    emit(st, ".Lincslow_" + asm_number(st, slow, 0) + ":")
    emit(st, "\tcall pa_rc_inc_slow")
    emit(st, ".Lincdone_" + asm_number(st, done, 0) + ":")

ASM_OPT2: list[int] = [0]

# R67 M4：inline 追加槽的 owned/unknown 标记交接池（C++ opt/inline.cpp inline_at
# 把 callee.slot_owned/slot_unknown 随槽拷进调用方；IR 文本不可见）。由
# opt_inline.opt_pass_inline 在每模块初始化时 reset、inl_at 映射槽时逐槽 add；
# asm_o2.o2_frame_owned_overrides 尾接读回（行下标 i = 基础槽数 + i）。
INL_EXT_OWNED: list[list[int]] = []
INL_EXT_UNK: list[list[int]] = []


def inl_ext_reset(nf: int) -> None:
    while len(INL_EXT_OWNED) > 0:
        INL_EXT_OWNED.pop()
    while len(INL_EXT_UNK) > 0:
        INL_EXT_UNK.pop()
    i: int = 0
    while i < nf:
        INL_EXT_OWNED.append([])
        INL_EXT_UNK.append([])
        i += 1


def inl_ext_add(fi: int, ow: int, uk: int) -> None:
    INL_EXT_OWNED[fi].append(ow)
    INL_EXT_UNK[fi].append(uk)


def inl_ext_owned(fi: int) -> list[int]:
    out: list[int] = []
    if fi < 0 or fi >= len(INL_EXT_OWNED):
        return out
    i: int = 0
    while i < len(INL_EXT_OWNED[fi]):
        out.append(INL_EXT_OWNED[fi][i])
        i += 1
    return out


def inl_ext_unk(fi: int) -> list[int]:
    out: list[int] = []
    if fi < 0 or fi >= len(INL_EXT_UNK):
        return out
    i: int = 0
    while i < len(INL_EXT_UNK[fi]):
        out.append(INL_EXT_UNK[fi][i])
        i += 1
    return out


# ── R68 M4：帧记录 scan 清单 / 临时区扫描位图的进程内元数据交接 ──────────────
# stage0 build_frame_scan_info 用 fn.slot_unknown（scan 清单）与 fn.vreg_ty
# （maybe_pointer → scan_mask）两个 IR dump 不可见的进程状态。lower 侧由
# lower_meta_pools_fill 交出基础槽/基础 vreg 的位（见 lower_base_a）；inline 追加
# 的 vreg 按 C++ inline.cpp inline_at「拷贝 callee.vreg_ty」的口径逐 vreg 登记
#（稀疏对，vreg 号绝对编号，-O0 零调用）。
INL_VMP_V: list[list[int]] = []
INL_VMP_F: list[list[int]] = []


def inl_vmp_reset(nf: int) -> None:
    while len(INL_VMP_V) > 0:
        INL_VMP_V.pop()
    while len(INL_VMP_F) > 0:
        INL_VMP_F.pop()
    inl_nn_reset(nf)
    i: int = 0
    while i < nf:
        INL_VMP_V.append([])
        INL_VMP_F.append([])
        i += 1


def inl_vmp_add(fi: int, v: int, fl: int) -> None:
    INL_VMP_V[fi].append(v)
    INL_VMP_F[fi].append(fl)


def inl_vmp_callee_flag(fi: int, v: int) -> int:
    # C++ inline_at 拷贝的 callee.vreg_ty[v] 的 maybe-pointer 位：基础 vreg 取
    # lower 交出的池；inline 期追加的 vreg 取本表（晚于池的绝对编号）。
    if fi < 0 or fi >= len(INL_VMP_V):
        return lower_vreg_mp_flag(fi, v)
    i: int = 0
    while i < len(INL_VMP_V[fi]):
        if INL_VMP_V[fi][i] == v:
            return INL_VMP_F[fi][i]
        i += 1
    return lower_vreg_mp_flag(fi, v)


def o2_frame_unknown_overrides(f: Func) -> list[int]:
    # -O2 帧记录 scan 清单的精确 slot_unknown 池（-O0 返回空 → 文本启发式，契约不变）。
    out: list[int] = []
    if ASM_OPT2[0] != 1 or f is None:
        return out
    ov: list[int] = lower_slot_unknown_flags(f.idx)
    n: int = len(ov)
    if n > f.n_named:
        n = f.n_named
    i: int = 0
    while i < n:
        out.append(ov[i])
        i += 1
    eo: list[int] = inl_ext_unk(f.idx)
    i = 0
    while i < len(eo):
        out.append(eo[i])
        i += 1
    return out


def inl_unk_fix(fi: int, unk: list[int]) -> None:
    # R68 M4：inline 的 callee.slot_unknown 取 lower 交出的精确池（stage0
    # inline_at 把 callee.slot_unknown 随槽拷进调用方；文本启发式看不出
    # 「曾 unknown 后升级」的历史位）。只覆盖 lower 期基础槽前缀。
    ov: list[int] = lower_slot_unknown_flags(fi)
    i: int = 0
    while i < len(ov) and i < len(unk):
        unk[i] = ov[i]
        i += 1


def o2_base_frame_entries(f: Func, base_owned: list[int],
                          base_unk: list[int]) -> list[list[int]]:
    # stage0 backend/block.cpp build_frame_scan_info 基础槽段逐条复刻：
    #   owned = slot_owned && (堆类型 || unknown 类型)
    #   owned_unknown = unknown 类型 || slot_unknown
    #   scan = !owned && (slot_unknown || unknown 类型)
    # 返回 [owned_flags, owned_unknown_flags, scan_flags]（按槽号索引）。
    nb: int = len(base_owned)
    own: list[int] = zero_list(nb)
    ou: list[int] = zero_list(nb)
    sc: list[int] = zero_list(nb)
    nk: int = len(base_unk)
    s: int = 0
    while s < nb:
        cls: int = -1
        if s < len(f.slot_ty):
            cls = ty_class(f.slot_ty[s])
        uf: int = 0
        if s < nk and base_unk[s] == 1:
            uf = 1
        if base_owned[s] == 1 and (cls == 1 or cls == 2):
            own[s] = 1
            if cls == 2 or uf == 1:
                ou[s] = 1
        elif uf == 1 or cls == 2:
            sc[s] = 1
        s += 1
    res: list[list[int]] = []
    res.append(own)
    res.append(ou)
    res.append(sc)
    return res


def o2_mask_set(f: Func, mask: list[int], v: int, nbits: int) -> int:
    if v < 0 or v >= len(f.vreg_slot):
        return nbits
    slot: int = f.vreg_slot[v]
    if slot < 0 or slot >= f.n_vreg_slots:
        return nbits
    idx: int = slot >> 6
    bit: int = 1 << (slot & 63)
    if (mask[idx] & bit) == 0:
        mask[idx] = mask[idx] | bit
        return nbits + 1
    return nbits


def o2_scan_mask_mp(f: Func, mask: list[int], nbits: int) -> int:
    # -O2 临时区扫描位图：补 lower 交出的基础 vreg maybe-pointer 位（含定义指令
    # 已被删掉的幽灵 vreg）与 inline 追加 vreg 的位（IR 文本不可见）。-O0 零调用。
    if ASM_OPT2[0] != 1:
        return nbits
    flags: list[int] = lower_vreg_mp_flags(f.idx)
    n: int = len(flags)
    if n > f.nv:
        n = f.nv
    v: int = 0
    while v < n:
        if flags[v] == 1:
            nbits = o2_mask_set(f, mask, v, nbits)
        v += 1
    if f.idx >= 0 and f.idx < len(INL_VMP_V):
        i: int = 0
        while i < len(INL_VMP_V[f.idx]):
            vv: int = INL_VMP_V[f.idx][i]
            if INL_VMP_F[f.idx][i] == 1 and vv >= n and vv < f.nv:
                nbits = o2_mask_set(f, mask, vv, nbits)
            i += 1
    return nbits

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

# ── R66 M4：入口剥离（stage0 backend/block.cpp PYADAMAS_ENTRY_PEEL）──
# 形态（纯 IR 结构判据）：bb0 = load.slot <形参槽> -> const.int K -> cmp.lt ->
# branch，一支只有 load.slot 同一形参槽 + return，且形参/返回类型都是 int。
# 序言之前用原始实参寄存器复刻比较，命中直接 mov arg,%rax; ret（不建帧、不压
# callee-saved、不查栈守卫）；bb0 不再发射，序言后落入 body 块。
# 返回块可在真分支（tgt）或假分支（tgt2）：前者发 jl（n < K 返回），后者发
# jge（n >= K 返回）。返回 [ok, body_bi, fast_label, arg_reg, K, jcc]。
def o2_peel_plan(st: EmitState, m: Module, f: Func) -> list[object]:
    no: list[object] = [0]
    if ASM_OPT2[0] != 1 or f.is_gen == 1 or f.rec_words != 0:
        return no
    if m.tags_on == 1 or asm_type_tags() == 1:
        return no
    if f.idx >= 0 and f.idx < len(m.handler_flags) and m.handler_flags[f.idx] != 0:
        return no
    if len(f.blocks) < 2 or len(f.params) == 0:
        return no
    for bb0 in f.blocks:
        for ins0 in bb0.insts:
            if ins0.op[0:3] == "eh.":
                return no
    ps: int = f.params[0].slot
    if ps < 0 or f.params[0].ty != "int" or f.ret != "int":
        return no
    b0: Block = f.blocks[0]
    if len(b0.insts) != 4:
        return no
    i0: Inst = b0.insts[0]
    i1: Inst = b0.insts[1]
    i2: Inst = b0.insts[2]
    i3: Inst = b0.insts[3]
    if i0.op != "load.slot" or i0.sidx != ps or i0.dst < 0:
        return no
    if i1.op != "const.int" or i1.ival < -2147483648 or i1.ival > 2147483647:
        return no
    if i2.op != "cmp.lt" or len(i2.uses) < 2:
        return no
    if i2.uses[0] != i0.dst or i2.uses[1] != i1.dst:
        return no
    if i3.op != "branch" or len(i3.uses) < 1 or i3.uses[0] != i2.dst:
        return no

    def ret_block_ok(bi: int) -> int:
        if bi <= 0 or bi >= len(f.blocks):
            return 0
        rb: Block = f.blocks[bi]
        if len(rb.insts) != 2:
            return 0
        l: Inst = rb.insts[0]
        r: Inst = rb.insts[1]
        if l.op != "load.slot" or l.sidx != ps or l.dst < 0:
            return 0
        if r.op != "return" or len(r.uses) != 1 or r.uses[0] != l.dst:
            return 0
        return 1

    tgt: int = i3.tgt
    tgt2: int = i3.tgt2
    rb2: int = tgt if ret_block_ok(tgt) == 1 else (tgt2 if ret_block_ok(tgt2) == 1 else -1)
    if rb2 < 0:
        return no
    body: int = tgt2 if rb2 == tgt else tgt
    if body < 1:
        return no
    # 剥离后 bb0 的标签不再发射：入口块不能被任何跳转命中。
    for ob in f.blocks:
        if len(ob.insts) == 0:
            continue
        t: Inst = ob.insts[len(ob.insts) - 1]
        if t.op == "jump" and t.tgt == 0:
            return no
        if t.op == "branch" and (t.tgt == 0 or t.tgt2 == 0):
            return no
    ptypes: list[str] = []
    for p in f.params:
        ptypes.append(p.ty)
    locs: list[list[int]] = classify_args(ptypes)
    if len(locs) == 0:
        return no
    if locs[0][0] == 1 or locs[0][2] >= 0 or locs[0][1] < 0:
        return no
    # stage0 按返回块所在后继选条件跳：真分支 jl，假分支（fall-through）jge。
    jcc: str = "jl"
    if rb2 != tgt:
        jcc = "jge"
    return [1, body, fresh_label(st, "fr"), ARG_REGS[locs[0][1]], i1.ival, jcc]


def o2_peel_entry(st: EmitState, peel: list[object]) -> None:
    # 序言之前的入口比较（用目标 ABI 原始实参寄存器）。
    emit2(st, "cmpq", "$" + str(peel[4]), str(peel[3]))
    emit1(st, str(peel[5]), str(peel[2]))


def o2_peel_tail(st: EmitState, f: Func, peel: list[object]) -> None:
    # 快速返回块：发在所有正常代码之后（不占热路径取指窗口）。CFI 把展开
    # 规则从「函数体」状态拉回「函数入口」状态（快速路径没压栈、没建帧）。
    emit(st, str(peel[2]) + ":")
    emit(st, "\t.cfi_remember_state")
    emit(st, "\t.cfi_def_cfa_offset 8")
    i: int = 0
    while i < f.n_saved:
        emit(st, "\t.cfi_restore " + f.saved_regs[i])
        i += 1
    emit2(st, "movq", str(peel[3]), "%rax")
    emit(st, "\tret")
    emit(st, "\t.cfi_restore_state")


def o2_peel_body_entry(st: EmitState, f: Func, peel: list[object]) -> None:
    # 剥离 bb0 后，序言/守卫的落点必须是 body 块（否则补一条 jmp；stage0 同口径：
    # first_emitted != body_bi 或 body 是廉价循环头时补跳）。
    # R66：peel 是 list[object]，canonical lowerer 对 unknown 下标 fail-closed；
    # 先落成 int（元素就是 int 块号），否则 stage1 自编译会报 subscript index type unknown。
    bodyi: int = peel[1]
    hdr_align: int = 0
    if bodyi >= 0 and bodyi < len(f.loop_header):
        hdr_align = f.loop_header[bodyi]
    if 1 != bodyi or hdr_align == 1:
        emit1(st, "jmp", block_label(f.idx, bodyi))
