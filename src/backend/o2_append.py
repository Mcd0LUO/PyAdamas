# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_append.py —— R63 M4 append 子轨新增段（-O2 的 list.append 内联快路径：
# stage0 backend/call_inst.cpp 的 ListAppend 分支 → backend/inline_containers.cpp
# gen_append_inline 的 ListAppend 部分）。
# 顺序契约：asm_o2_idx.py → asm_o2_append.py → asm_emit_alu.py（只依赖 asm_sort/asm_analysis
# 的发射原语与 asm_emit_alu 的 imm_parse；被 asm_func.py 的 gen_inst 在 call.rt 处分派）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# Publish one proven borrowed formal plus scalar context. A second heap
# parameter could alias the owner, so no summary is published in that case.
def strvec_reader_arg(f: Func, slot: int) -> int:
    pos: int = 0
    result: int = 0
    for p in f.params:
        pos += 1
        if p.slot == slot and p.ty == "list[str]":
            result = pos
        elif p.ty != "int" and p.ty != "bool" and p.ty != "float":
            return 0
    return result

def strvec_read_call(m: Module, op: Inst, value: int) -> int:
    if op.func < 0 or op.func >= len(m.funcs):
        return 0
    callee: Func = m.funcs[op.func]
    pos: int = callee.strvec_reader - 1
    if pos < 0 or callee.idx != op.func or len(op.uses) != len(callee.params):
        return 0
    if op.uses[pos] != value:
        return 0
    i: int = 0
    for u in op.uses:
        if i != pos and u == value:
            return 0
        i += 1
    return 1

# A later argument may read the same collection. A pinned load must be a
# real object; the list scratch descriptor may only serve an immediate read.
def strvec_pinned(f: Func, value: int, b: int, i: int) -> int:
    if value < 0 or f.def_count[value] != 1 or f.use_count[value] != 3 or f.vtypes[value] != "str":
        return 0
    code: list[Inst] = f.blocks[b].insts
    if i+1 >= len(code):
        return 0
    a: Inst = code[i]
    t: Inst = code[i+1]
    if a.op != "call.rt" or a.rt != "pa_rc_inc" or t.op != "call.rt" or t.rt != "pa_rc_temp":
        return 0
    if a.uses[0] != value or t.uses[0] != value:
        return 0
    for bb in f.blocks:
        for op in bb.insts:
            if op.op == "call.rt" and op.rt == "pa_print_str" and op.uses[0] == value:
                return 1
    return 0

# Fold an owned decimal temporary into its immediate concatenation. This
# runs before register allocation: the integer must stay live to the call.
def text_decimal_pairs(f: Func, nv: int) -> None:
    if f.plan.opt2 == 0 or f.is_gen == 1 or f.is_gen_wrapper == 1:
        return
    pairs: int = 0
    for bb in f.blocks:
        for op in bb.insts:
            if op.op == "convert" and op.typ == "str":
                pairs += 1
    if pairs == 0:
        return
    count: list[int] = zero_list(nv)
    defs: list[int] = zero_list(nv)
    types: list[str] = [""] * nv
    for b in f.blocks:
        for ins in b.insts:
            if ins.dst >= 0:
                defs[ins.dst] += 1
                types[ins.dst] = ins.typ
            for v in ins.uses:
                count[v] += 1
    for body in f.blocks:
        ops: list[Inst] = body.insts
        i: int = 0
        out: list[Inst] = []
        while i < len(ops):
            conv: Inst = ops[i]
            if i+2 < len(ops) and conv.op == "convert" and conv.typ == "str" and len(conv.uses) == 1 and conv.dst >= 0:
                u: int = conv.uses[0]
                t: int = conv.dst
                hold: Inst = ops[i+1]
                add: Inst = ops[i+2]
                if (defs[u] == 1 and types[u] == "int" and defs[t] == 1 and count[t] == 2 and
                        hold.op == "call.rt" and hold.rt == "pa_rc_temp" and len(hold.uses) == 1 and hold.uses[0] == t and
                        add.op == "bin.add" and add.typ == "str" and len(add.uses) == 2 and add.uses[1] == t and
                        defs[add.uses[0]] == 1 and types[add.uses[0]] == "str"):
                    add.op = "call.rt"
                    add.rt = "pa_str_concat_i64"
                    add.uses[1] = u
                    out.append(add)
                    i += 3
                    continue
            out.append(conv)
            i += 1
        if len(out) != len(ops):
            body.insts = out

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
    if len(a) != 7 or a[2].op != "index.get" or a[2].typ != "str" or a[5].op not in ["cmp.eq", "cmp.ne"]:
        return 0
    if vec_c_func_gate_ok(m, f) == 0 or a[0].op != "load.slot" or a[0].typ != "str":
        return 0
    if a[1].op != "load.slot" or a[1].typ != "int" or len(a[2].uses) != 2:
        return 0
    if a[2].uses[0] != a[0].dst or a[2].uses[1] != a[1].dst or a[3].op != "store.slot":
        return 0
    if len(a[3].uses) != 1 or a[3].uses[0] != a[2].dst or a[4].op != "load.slot" or a[4].sidx != a[3].sidx:
        return 0
    key: int = other_operand(a[5], a[4].dst)
    if key < 0 or a[6].op != "branch":
        return 0
    if len(a[6].uses) != 1 or a[6].uses[0] != a[5].dst:
        return 0
    yes: int = a[6].tgt if a[5].op == "cmp.eq" else a[6].tgt2
    no: int = a[6].tgt2 if a[5].op == "cmp.eq" else a[6].tgt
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
