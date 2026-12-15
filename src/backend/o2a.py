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

def idx_store_val_kind(types: TargetTypes, ty: str) -> int:
    # R61 T-COV B15：pa_list_set 第 4 实参 = 新值静态写入种类（stage0
    # backend/index.cpp idx_store_heap_kind 同口径：0/1/2/4；此前误用容器元素种类）。
    if ty == "float":
        return 4
    if ty == "" or ty == "unknown":
        return 2
    if ty_is_heap(types, ty) == 1:
        return 1
    return 0
def container_elem_kind(types: TargetTypes, ty: str) -> int:
    # lower 的 list_kind：0 非堆 / 1 堆 / 2 mixed/unknown / 4 全 float。
    t: str = ty
    if t[0:5] == "list[":
        inner: str = t[5:len(t) - 1]
        if inner == "float":
            return 4
        if inner == "unknown":
            # stage0 list_kind：元素类型 unknown（空 list 的洞，未细化时）→ 3。
            return 3
        if ty_is_heap(types, inner) == 1:
            return 1
        if ty_class(types, inner) == 0:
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

def o2_frame_unknown_overrides(f: Func) -> list[int]:
    # -O2 帧记录 scan 清单的精确 slot_unknown 池（-O0 返回空 → 文本启发式，契约不变）。
    out: list[int] = []
    if f is None or f.plan.opt2 != 1:
        return out
    ov: list[int] = f.frame.unknown
    n: int = len(ov)
    if n > f.n_named:
        n = f.n_named
    i: int = 0
    while i < n:
        out.append(ov[i])
        i += 1
    eo: list[int] = f.inlined.unknown
    i = 0
    while i < len(eo):
        out.append(eo[i])
        i += 1
    return out


def inl_unk_fix(frame: FrameFacts, unk: list[int]) -> None:
    # R68 M4：inline 的 callee.slot_unknown 取 lower 交出的精确池（stage0
    # inline_at 把 callee.slot_unknown 随槽拷进调用方；文本启发式看不出
    # 「曾 unknown 后升级」的历史位）。只覆盖 lower 期基础槽前缀。
    ov: list[int] = frame.unknown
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
            cls = ty_class(f.types, f.slot_ty[s])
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
    if f.plan.opt2 != 1:
        return nbits
    flags: list[int] = f.frame.maybe_ptr
    n: int = len(flags)
    if n > f.nv:
        n = f.nv
    v: int = 0
    while v < n:
        if flags[v] == 1:
            nbits = o2_mask_set(f, mask, v, nbits)
        v += 1
    for i in range(len(f.inlined.vregs)):
        vv: int = f.inlined.vregs[i]
        if f.inlined.maybe_ptr[i] == 1 and vv >= n and vv < f.nv:
            nbits = o2_mask_set(f, mask, vv, nbits)
    return nbits

def entry_ref(plan: OutputPlan, fi: int) -> str:
    # stage0 backend/core.h entry_ref：INLINE_OPT（-O2 默认开）下函数入口引用
    # 统一改用 .LfNe 别名标签（对齐入口，P0 对齐入口别名）。
    if plan.opt2 == 1:
        return ".Lf" + str(fi) + "e"
    return ".Lf" + str(fi)


def next_block_is(st: EmitState, f: Func, tgt: int) -> int:
    # stage0 backend/core.h layout_next_is：tgt 是否就是当前块在发射顺序里的下一块。
    # R62 M4：layout_next 由 asm_o2_layout.o2_layout_plan 填入（未重排 = 恒等 b+1）。
    if f.plan.opt2 == 0:
        return 0
    if tgt < 0 or tgt >= len(f.blocks):
        return 0
    nxt: list[int] = f.layout_next
    if len(nxt) == len(f.blocks):
        cur: int = st.cur_block
        if cur >= 0 and cur < len(nxt):
            if nxt[cur] == tgt:
                return 1
        return 0
    if st.cur_block + 1 == tgt:
        return 1
    return 0



def o2_emit_cmp_branch_int(st: EmitState, f: Func, br: Inst, is_u64: int, ival: int) -> None:
    # stage0 -O2 落点省跳（backend/fuse.cpp gen_cmp_branch 末段）。
    if next_block_is(st, f, br.tgt) == 1:
        emit1(st, CMP_INV_U[ival] if is_u64 == 1 else CMP_INV[ival], block_label(f.idx, br.tgt2))
        return
    emit1(st, CMP_JCC_U[ival] if is_u64 == 1 else CMP_JCC[ival], block_label(f.idx, br.tgt))
    if next_block_is(st, f, br.tgt2) == 0:
        emit1(st, "jmp", block_label(f.idx, br.tgt2))


def o2_emit_cmp_branch_fp_tail(st: EmitState, f: Func, br: Inst, kind: int,
                               jcc: str, inv: str, ordered: int) -> None:
    # stage0 -O2 落点省跳（backend/fuse.cpp gen_cmp_branch_fp）。
    if kind == 5:
        if next_block_is(st, f, br.tgt) == 1:
            emit1(st, "jp", block_label(f.idx, br.tgt))
            emit1(st, "je", block_label(f.idx, br.tgt2))
        elif next_block_is(st, f, br.tgt2) == 1:
            emit1(st, "jp", block_label(f.idx, br.tgt))
            emit1(st, "jne", block_label(f.idx, br.tgt))
        else:
            emit1(st, "jp", block_label(f.idx, br.tgt))
            emit1(st, "jne", block_label(f.idx, br.tgt))
            emit1(st, "jmp", block_label(f.idx, br.tgt2))
        return
    if next_block_is(st, f, br.tgt) == 1:
        if ordered == 1:
            emit1(st, "jp", block_label(f.idx, br.tgt2))
        emit1(st, inv, block_label(f.idx, br.tgt2))
        return
    if next_block_is(st, f, br.tgt2) == 1:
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
    if next_block_is(st, f, br.tgt) == 1:
        if eq == 1:
            emit1(st, "je", tgt_f)
        else:
            emit1(st, "jne", tgt_f)
        return
    if next_block_is(st, f, br.tgt2) == 1:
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


# Only a comment may intervene. A label, instruction or debug directive
# ends the local proof that the stored index is still in the accumulator.
def just_stored_index(st: EmitState, index: str) -> int:
    if is_mem(index) == 0:
        return 0
    prev: int = len(st.out) - 1
    if prev >= 0 and st.out[prev][0:3] == "\t# ":
        prev -= 1
    return 1 if prev >= 0 and st.out[prev] == "\tmovq %rax, " + index else 0


# The range proof belongs to the producer. Consume its single-use word
# directly in the accumulator; no address or alias survives this pair.
def fold_index_or(st: EmitState, f: Func, rows: list[Inst], i: int) -> int:
    if i + 1 >= len(rows) or rows[i+1].op != "bin.or":
        return 0
    read: Inst = rows[i]
    op: Inst = rows[i+1]
    if read.typ != "int" or op.typ != "int" or op.dst < 0 or read.dst < 0:
        return 0
    if len(op.uses) != 2 or op.uses[1] != read.dst or single_use_in_block(f, read.dst) == 0:
        return 0
    acc: str = src_mop(f, st, op.uses[0])
    if is_gpr_opnd(acc) == 0 or acc != vreg_mop(f, op.dst) or vec_scratch_unsafe(acc) == 1:
        return 0
    addr: str = direct_index_addr(st, f, read, 1)
    if addr == "":
        return 0
    set_loc(st, f, read.line, read.origin)
    emit2(st, "orq", addr, acc)
    return 1

# In read-only projections guarded loads can be consumed directly by the
# arithmetic. In a mutating window only delay an immediately adjacent RHS.
def fp_delay_read(f: Func, rows: list[Inst], i: int, end: int, projecting: int) -> int:
    if projecting == 1:
        v: int = rows[i].dst
        use: int = i + f.last_use[v] - f.def_pos[v]
        return 1 if i < use and use < end and m4_simple_fp_binop(rows[use].op) == 1 else 0
    if i + 1 < end:
        nx: Inst = rows[i+1]
        if (nx.typ == "float" and m4_simple_fp_binop(nx.op) == 1 and
                len(nx.uses) == 2 and nx.uses[1] == rows[i].dst):
            return 1
    return 0


def fp_window_dst(f: Func, store: Inst, v: int, fallback: str) -> str:
    # The result has a single consumer. The next iteration checks the full
    # store contract before any code is published.
    s: int = store.sidx
    if (store.op == "store.slot" and 0 <= s and s < f.n_named and
            len(store.uses) == 1 and store.uses[0] == v):
        target: str = slot_mop(f, s)
        if fpslot_is_xmm(target) == 1 and vec_scratch_unsafe(target) == 0:
            return target
    return fallback


# Reuse the final promoted slot for the first half of (a op b) op c.
# Only the left operand dies here. If c aliases the old slot, writing
# early would destroy its value. Do not reorder or contract the operations.
def fp_chain_dst(st: EmitState, f: Func, rows: list[Inst], i: int) -> str:
    cur: Inst = rows[i]
    nx: Inst = rows[i+1]
    store: Inst = rows[i+2]
    if len(nx.uses) != 2 or nx.uses[0] != cur.dst or nx.uses[1] < 0:
        return ""
    if store.op != "store.slot" or can_fuse_store(f, nx, store) == 0:
        return ""
    dst: str = slot_mop(f, store.sidx)
    if fpslot_is_xmm(dst) == 0 or src_mop(f, st, nx.uses[1]) == dst:
        return ""
    if f.def_count[cur.dst] != 1 or f.def_count[nx.dst] != 1:
        return ""
    return dst


def o2_fp_bin_inplace(st: EmitState, f: Func, d: str, sa: str, sb: str, mn: str) -> int:
    # stage0 -O2 浮点就地算（backend/ops.cpp gen_bin_fp 的 opt_ >= 1 快路径）。
    if f.plan.opt2 == 0:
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
    if m.plan.opt2 != 1 or f.is_gen == 1 or f.rec_words != 0:
        return no
    if m.tags_on == 1 or m.types.tagged == 1:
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


def o2_peel_entry(st: EmitState, f: Func, peel: list[object]) -> None:
    # 序言之前的入口比较（用目标 ABI 原始实参寄存器）。
    emit2(st, "cmpq", "$" + str(peel[4]), str(peel[3]))
    emit1(st, str(peel[5]), str(peel[2]))
    # A self-call can test the already proven leaf at the call site. Its
    # arguments are in ABI registers; the non-leaf enters just before the
    # prologue, including the full stack guard and unwind information.
    if (f.self_rec == 1 and len(f.params) == 1 and f.has_env == 0 and f.is_gen_wrapper == 0
            and f.plan.linear_ra == 1 and str(peel[3]) == ARG_REGS[0]):
        f.self_body = fresh_label(st, "self_body")
        f.self_limit = "$" + str(peel[4])
        f.self_jcc = str(peel[5])
        emit(st, f.self_body + ":")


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
