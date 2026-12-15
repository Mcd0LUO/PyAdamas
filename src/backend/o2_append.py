# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_append.py —— R63 M4 append 子轨新增段（-O2 的 list.append 内联快路径：
# stage0 backend/call_inst.cpp 的 ListAppend 分支 → backend/inline_containers.cpp
# gen_append_inline 的 ListAppend 部分）。
# 顺序契约：asm_o2_idx.py → asm_o2_append.py → asm_emit_alu.py（只依赖 asm_sort/asm_analysis
# 的发射原语与 asm_emit_alu 的 imm_parse；被 asm_func.py 的 gen_inst 在 call.rt 处分派）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# -O2 的 list.append 内联形态（stage0 opt_ >= 1；canonical -O0 契约里 opt_=0 走
# 「call pa_list_append」通用路径，本段只在 ASM_OPT2 时被分派调用，-O0 产物逐字节不变）。
# 判据与指令序列对照 backend/inline_containers.cpp gen_append_inline：
#   1) 无扩容（len < cap）、无增量标记期（heap==1 时）、elem_kind 与静态 heap 一致时，
#      append 就是 data[len++] = v 一条 store；任一守卫不满足落回 pa_list_append。
#   2) heap==0/4（非堆值/裸 double）不需要写屏障，只需 kind 比较；heap==1 需要先挡
#      增量标记期，再比较 kind（契约 env 下未启用 trusted kind 槽省略，故恒发 kind 比较）。
#   3) 常量值走立即数存储（APPEND_IMM 默认开）；慢路径再补装 %rsi。
#   4) 每条序列内部 fresh_label 个数与顺序必须与 C++ 一致（标签编号全局计数）：
#      appslow 先、appdone 后。

def o2_heap_from_tag(st: EmitState, f: Func, v: int, dst: str) -> None:
    # stage0 backend/tag.cpp emit_heap_from_tag（type_tags 关的文本兜底分支）：
    # tag -> 堆标志 0 非堆 / 1 堆 / 2 unknown 回退。标签顺序 h1 → h2 → go。
    h1: str = fresh_label(st, "hft_h1")
    h2: str = fresh_label(st, "hft_h2")
    go: str = fresh_label(st, "hft_go")
    emit2(st, "movq", tag_src(f, v), "%rax")
    emit2(st, "cmpq", "$3", "%rax")
    emit1(st, "jae", h1)
    emit1(st, "testq", "%rax, %rax")
    emit1(st, "je", h2)
    emit2(st, "movq", "$0", dst)
    emit1(st, "jmp", go)
    emit(st, h1 + ":")
    emit2(st, "movq", "$1", dst)
    emit1(st, "jmp", go)
    emit(st, h2 + ":")
    emit2(st, "movq", "$2", dst)
    emit(st, go + ":")

def gen_append_tagged_o2(st: EmitState, f: Func, ins: Inst) -> None:
    # stage0 backend/call_inst.cpp：tags_enabled && vreg_tagged(值) → gen_append_tagged，
    # 堆标志从 tag 导出后整段交运行时（保住 kind2 位图；候选段不进内联快路径）。
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rdi")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rsi")
    o2_heap_from_tag(st, f, ins.uses[1], "%rdx")
    emit1(st, "call", "pa_list_append")

def gen_append_o2(st: EmitState, f: Func, ins: Inst) -> None:
    if vreg_tagged(f, ins.uses[1]) == 1:
        gen_append_tagged_o2(st, f, ins)
        return
    lr: str = "%rdi"
    vr: str = "%rsi"
    hs: str = src_mop(f, st, ins.uses[2])
    hp: list[int] = imm_parse(hs)
    heap: int = -1
    if hp[0] == 1:
        heap = hp[1]
    slow: str = fresh_label(st, "appslow")
    done: str = fresh_label(st, "appdone")
    vs: str = src_mop(f, st, ins.uses[1])
    vp: list[int] = imm_parse(vs)
    v_imm: int = 0
    vval: int = 0
    if vp[0] == 1:
        vval = vp[1]
        if vval >= -2147483648 and vval <= 2147483647:
            v_imm = 1
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), lr)
    if v_imm == 0:
        emit2(st, "movq", vs, vr)
    emit2(st, "movq", "(%rdi)", "%rax")
    emit2(st, "cmpq", "8(%rdi)", "%rax")
    emit1(st, "jge", slow)
    # R9 APPEND_GUARD（默认开）：heap 0/4 只需 kind 比较；heap 1 先挡增量标记期。
    if heap == 0 or heap == 4:
        emit2(st, "cmpq", "$" + str(heap), "24(%rdi)")
        emit1(st, "jne", slow)
    elif heap == 1:
        emit1(st, "cmpl", "$0, pa_gc_incr_mark_fast(%rip)")
        emit1(st, "jne", slow)
        emit2(st, "cmpq", "$1", "24(%rdi)")
        emit1(st, "jne", slow)
    else:
        # APPEND_GUARD=0 的旧守卫（heap 非 0/1/4 或非常量时；canonical 降级不产生）。
        emit2(st, "cmpq", "$0", "32(%rdi)")
        emit1(st, "jne", slow)
        emit1(st, "cmpl", "$0, pa_gc_incr_mark_fast(%rip)")
        emit1(st, "jne", slow)
        if heap == 0 or heap == 1 or heap == 4:
            emit2(st, "cmpq", "$" + str(heap), "24(%rdi)")
            emit1(st, "jne", slow)
        else:
            emit2(st, "cmpq", "$2", "24(%rdi)")
            emit1(st, "jae", slow)
            if heap != 2:
                emit2(st, "movq", hs, "%r10")
                emit2(st, "cmpq", "24(%rdi)", "%r10")
                emit1(st, "jne", slow)
    emit2(st, "movq", "16(%rdi)", "%r10")
    if v_imm == 1:
        emit2(st, "movq", "$" + str(vval), "(%r10,%rax,8)")
    else:
        emit2(st, "movq", "%rsi", "(%r10,%rax,8)")
    emit1(st, "incq", "(%rdi)")
    emit1(st, "jmp", done)
    emit(st, slow + ":")
    if v_imm == 1:
        emit2(st, "movq", "$" + str(vval), vr)
    emit2(st, "movq", hs, "%rdx")
    emit1(st, "call", "pa_list_append")
    emit(st, done + ":")


# A one-character replacement diamond: c = text[i]; append either c or
# a constant. Keep the ordinary get/compare/append blocks as the only miss
# path, including UTF-8 decoding, negative indices, GC barriers and growth.
def try_ascii_append(st: EmitState, m: Module, f: Func, b: Block) -> int:
    a: list[Inst] = b.insts
    if len(a) != 7 or a[2].op != "index.get" or a[2].typ != "str" or a[5].op != "cmp.eq":
        return 0
    if vec_c_func_gate_ok(m, f) == 0 or a[0].op != "load.slot" or a[0].typ != "str":
        return 0
    if a[1].op != "load.slot" or a[1].typ != "int" or len(a[2].uses) != 2:
        return 0
    if a[2].uses[0] != a[0].dst or a[2].uses[1] != a[1].dst or a[3].op != "store.slot":
        return 0
    if len(a[3].uses) != 1 or a[3].uses[0] != a[2].dst or a[4].op != "load.slot" or a[4].sidx != a[3].sidx:
        return 0
    if len(a[5].uses) != 2 or a[5].uses[0] != a[4].dst or a[6].op != "branch":
        return 0
    if len(a[6].uses) != 1 or a[6].uses[0] != a[5].dst:
        return 0
    yes: int = a[6].tgt
    no: int = a[6].tgt2
    if yes < 0 or yes >= len(f.blocks) or no < 0 or no >= len(f.blocks):
        return 0
    hit: list[Inst] = f.blocks[yes].insts
    other: list[Inst] = f.blocks[no].insts
    if len(hit) != 3 or len(other) != 4 or hit[2].op != "jump" or other[3].op != "jump" or hit[2].tgt != other[3].tgt:
        return 0
    if hit[0].op != "load.slot" or other[0].op != "load.slot" or hit[0].sidx != other[0].sidx:
        return 0
    if other[1].op != "load.slot" or other[1].sidx != a[3].sidx:
        return 0
    for call in [hit[1], other[2]]:
        if call.op != "call.rt" or call.rt != "pa_list_append" or len(call.uses) != 3:
            return 0
        if call.uses[2] < 0 or f.cdef_val[call.uses[2]] != 1 or call.dst >= 0:
            return 0
    if hit[1].uses[0] != hit[0].dst or other[2].uses[0] != other[0].dst or other[2].uses[1] != other[1].dst:
        return 0
    for block in [a, hit, other]:
        for item in block:
            if item.dst >= 0 and single_use_in_block(f, item.dst) == 0:
                return 0
    key: int = a[5].uses[1]
    repl: int = hit[1].uses[1]
    for v in [key, repl]:
        if v < 0 or f.def_count[v] != 1 or f.vtypes[v] != "str" or f.cstr_len[v] != 1:
            return 0
    for s in [a[0].sidx, a[1].sidx, a[3].sidx, hit[0].sidx]:
        if s < 0 or s >= f.n_named or f.pin_entry[s] != "" or vec_scratch_unsafe(slot_mop(f, s)) != 0:
            return 0
    if f.slot_ty[hit[0].sidx] != "list[str]" or f.slot_ty[a[3].sidx] != "str":
        return 0
    literal: str = src_mop(f, st, repl)
    if vec_scratch_unsafe(literal) == 1 or literal == "%r10" or literal == "%r11":
        return 0
    slow: str = fresh_label(st, "char_map_slow")
    emit2(st, "movq", slot_mop(f, a[0].sidx), "%rdi")
    emit2(st, "movq", slot_mop(f, a[1].sidx), "%rsi")
    emit2(st, "movq", "(%rdi)", "%rax")
    emit2(st, "cmpq", "%rax", "%rsi")
    emit1(st, "jae", slow)
    emit2(st, "cmpq", "8(%rdi)", "%rax")
    emit1(st, "jne", slow)
    emit2(st, "movq", slot_mop(f, hit[0].sidx), "%rdx")
    emit2(st, "movq", "(%rdx)", "%rcx")
    emit2(st, "cmpq", "8(%rdx)", "%rcx")
    emit1(st, "jge", slow)
    emit2(st, "cmpq", "$1", "24(%rdx)")
    emit1(st, "jne", slow)
    emit2(st, "cmpl", "$0", "pa_gc_incr_mark_fast(%rip)")
    emit1(st, "jne", slow)
    emit2(st, "movq", "24(%rdi)", "%rdi")
    emit2(st, "movzbq", "(%rdi,%rsi)", "%rax")
    emit2(st, "leaq", "pa_char_tab(%rip)", "%r10")
    emit2(st, "movq", "(%r10,%rax,8)", "%rdi")
    emit2(st, "movq", "%rdi", slot_mop(f, a[3].sidx))
    emit2(st, "cmpq", "$" + str(ord(f.cstr_txt[key])), "%rax")
    emit2(st, "cmoveq", literal, "%rdi")
    emit2(st, "movq", "16(%rdx)", "%rsi")
    emit2(st, "movq", "%rdi", "(%rsi,%rcx,8)")
    emit1(st, "incq", "(%rdx)")
    emit1(st, "jmp", block_label(f.idx, hit[2].tgt))
    emit(st, slow + ":")
    return 1


# Fuse two constant integer projections from a borrowed tuple into a signed
# arithmetic test. A failed bounds check runs the original index.get; no
# caller, temporary ownership, or list mutation may intervene.
def try_tuple_test(st: EmitState, m: Module, f: Func, b: Block) -> int:
    a: list[Inst] = b.insts
    if len(a) != 8 or a[2].op != "index.get" or a[2].typ != "tuple[int, int]":
        return 0
    if a[0].op != "load.slot" or a[0].typ != "list[tuple[int, int]]" or a[1].op != "load.slot" or a[1].typ != "int":
        return 0
    if len(a[2].uses) != 2 or a[2].uses[0] != a[0].dst or a[2].uses[1] != a[1].dst:
        return 0
    if a[5].op not in ["bin.add", "bin.sub", "bin.mul"] or a[5].typ != "int" or len(a[5].uses) != 2:
        return 0
    for k in [3, 4]:
        part: Inst = a[k]
        if part.op != "index.get.unchecked" or part.typ != "int" or len(part.uses) != 2:
            return 0
        if part.uses[0] != a[2].dst or part.uses[1] < 0 or part.dst != a[5].uses[k-3]:
            return 0
        if f.cdef_val[part.uses[1]] not in [0, 1]:
            return 0
    if cmp_kind(a[6].op) < 0 or len(a[6].uses) != 2 or a[6].uses[0] != a[5].dst:
        return 0
    if a[7].op != "branch" or len(a[7].uses) != 1 or a[7].uses[0] != a[6].dst:
        return 0
    if vec_c_func_gate_ok(m, f) == 0 or can_fuse_branch_f(f, a[6]) == 0:
        return 0
    for ins in a:
        if ins.dst >= 0 and (f.def_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0):
            return 0
    rhs: int = a[6].uses[1]
    if rhs < 0 or f.vtypes[rhs] != "int" or f.def_count[rhs] != 1 or f.def_block[rhs] == f.def_block[a[2].dst]:
        return 0
    for s in [a[0].sidx, a[1].sidx]:
        if s < 0 or s >= f.n_named or f.pin_entry[s] != "" or vec_scratch_unsafe(slot_mop(f, s)) == 1:
            return 0
    limit: str = src_mop(f, st, rhs)
    if vec_scratch_unsafe(limit) == 1:
        return 0
    op: str = "addq"
    if a[5].op == "bin.sub":
        op = "subq"
    elif a[5].op == "bin.mul":
        op = "imulq"
    slow: str = fresh_label(st, "pair_guard")
    emit2(st, "movq", slot_mop(f, a[0].sidx), "%rdi")
    emit2(st, "movq", slot_mop(f, a[1].sidx), "%rsi")
    emit2(st, "cmpq", "(%rdi)", "%rsi")
    emit1(st, "jae", slow)
    emit2(st, "movq", "16(%rdi)", "%rdx")
    emit2(st, "movq", "(%rdx,%rsi,8)", "%rax")
    emit2(st, "movq", "16(%rax)", "%rdx")
    emit2(st, "movq", str(f.cdef_val[a[3].uses[1]] * 8) + "(%rdx)", "%rax")
    emit2(st, op, str(f.cdef_val[a[4].uses[1]] * 8) + "(%rdx)", "%rax")
    emit2(st, "cmpq", limit, "%rax")
    emit1(st, CMP_JCC[a[6].ival], block_label(f.idx, a[7].tgt))
    emit1(st, "jmp", block_label(f.idx, a[7].tgt2))
    emit(st, slow + ":")
    return 1
