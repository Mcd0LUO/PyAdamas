# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_vec.py —— R69 M4 新增段：-O2 向量化（PYADAMAS_VECT）最小子集。
# stage0 src/backend/vect_planner_loop.cpp 的模板 A 逐位复刻：单层 while 形归约循环
# （体块恰 7 条：load.slot(acc) / bin.add(acc,不变量) / store.slot(acc) /
# load.slot(j) / bin.add(j,1) / store.slot(j) / jump(cond)；cond 块恰 3 条：
# load.slot(j) / cmp.lt(j,n) / branch(body,end)），发射 SSE2 2-lane + AVX2 4-lane
# （归约 unroll4）+ AVX-512 8-lane 三段（运行时派发 pa_cpu_avx2/pa_cpu_avx512）。
# 门控：仅 ASM_OPT2（--opt-level=2）路径调用；-O0 路径零调用。
# 顺序契约：asm_o2_append.py → asm_o2_vec.py → asm_emit_alu.py（asm_func.emit_block 块首分派）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def vec_find_def(f: Func, v: int) -> list[int]:
    # 唯一 vreg 定义位置；返回 [块号, 块内下标]；无定义或多定义 → []（保守拒）。
    out: list[int] = []
    hit: int = 0
    b: int = 0
    while b < len(f.blocks):
        insts: list[Inst] = f.blocks[b].insts
        i: int = 0
        while i < len(insts):
            if insts[i].dst == v:
                hit += 1
                if hit > 1:
                    return []
                out.append(b)
                out.append(i)
            i += 1
        b += 1
    return out


def vec_block_stores_slot(f: Func, bi: int, slot: int) -> int:
    # 块内是否有对该命名槽的 store.slot（不变量稳定 / 循环内写依赖判据）。
    insts: list[Inst] = f.blocks[bi].insts
    i: int = 0
    while i < len(insts):
        if insts[i].op == "store.slot" and insts[i].sidx == slot:
            return 1
        i += 1
    return 0


def vec_func_slot_addressed(f: Func, slot: int) -> int:
    # 全函数是否对槽取地址（stage0 simd_slot_unaddressed；取地址 → 间接读写不可跟踪）。
    b: int = 0
    while b < len(f.blocks):
        insts: list[Inst] = f.blocks[b].insts
        i: int = 0
        while i < len(insts):
            if insts[i].op == "slot.addr" and insts[i].sidx == slot:
                return 1
            i += 1
        b += 1
    return 0


def vec_func_has_eh(f: Func) -> int:
    # 零开销 EH 保护区函数保守跳过（stage0 本模板 A 的语料里不出现）。
    b: int = 0
    while b < len(f.blocks):
        insts: list[Inst] = f.blocks[b].insts
        i: int = 0
        while i < len(insts):
            op: str = insts[i].op
            if op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
                return 1
            i += 1
        b += 1
    return 0


def vec_scratch_unsafe(o: str) -> int:
    # stage0 simd_scratch_safe：n 的来源若是寄存器且落在循环 scratch 池
    # （%rax/%rcx/%rdx/%rsi/%rdi、xmm0-7）→ 规划期拒绝（循环会覆写它）。
    if len(o) == 0 or o[0] != "%":
        return 0
    if o == "%rax" or o == "%rcx" or o == "%rdx" or o == "%rsi" or o == "%rdi":
        return 1
    i: int = 0
    while i < 8:
        if o == "%xmm" + str(i):
            return 1
        i += 1
    return 0


def vec_emit_a(st: EmitState, f: Func, cond_bi: int, jm: str, am: str, n_op: str,
               inv_kind: int, inv_val: int, inv_mop: str) -> None:
    # stage0 vect_planner_loop.cpp 模板 A 的逐字节复刻（发射段）。
    # 9 个 fresh label 的分配序 = stage0：tail/vec/4e/8/exit512/exit/4/4u/fold。
    tail: str = fresh_label(st, "vecttail")
    vec: str = fresh_label(st, "vectvec")
    l4e: str = fresh_label(st, "vect4e")
    l8: str = fresh_label(st, "vect8")
    exit512: str = fresh_label(st, "vectexit512")
    vexit: str = fresh_label(st, "vectexit")
    l4: str = fresh_label(st, "vect4")
    l4u: str = fresh_label(st, "vect4u")
    lfold: str = fresh_label(st, "vectfold")
    emit(st, "\t# VECT generic loop (PYADAMAS_VECT): SSE2 2-lane map/reduction")
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", tail)
    emit2(st, "testq", jm, jm)
    emit1(st, "js", tail)
    # setup：不变量广播 + int acc 低 lane 装载（stage0 1011-1042）。
    if inv_kind == 0:
        emit2(st, "movq", "$" + str(inv_val), "%rax")
        emit2(st, "movq", "%rax", "%xmm0")
    else:
        emit2(st, "movq", inv_mop, "%xmm0")
    emit2(st, "movlhps", "%xmm0", "%xmm0")
    emit2(st, "movq", am, "%xmm7")
    # ── AVX-512 8-lane（运行时派发 pa_cpu_avx512；失败/无 AVX512 → 跳 4e 入口）──
    emit(st, "\t# VECT AVX512 8-lane: int map/reduction, 运行时派发 pa_cpu_avx512")
    emit2(st, "cmpl", "$0", "pa_cpu_avx512(%rip)")
    emit1(st, "je", l4e)
    emit2(st, "leaq", "7(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", l4e)
    emit2(st, "vpbroadcastq", "%xmm0", "%zmm0")
    emit(st, "\tvpxorq %ymm1, %ymm1, %ymm1")
    emit(st, "\tvinserti128 $1, %xmm1, %ymm7, %ymm7")
    emit(st, "\tvinserti64x4 $1, %ymm1, %zmm7, %zmm7")
    emit(st, l8 + ":")
    emit(st, "\tvpaddq %zmm0, %zmm7, %zmm7")
    emit2(st, "addq", "$8", jm)
    emit2(st, "leaq", "7(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l8)
    emit(st, "\tvextracti64x4 $1, %zmm7, %ymm1")
    emit(st, "\tvpaddq %ymm1, %ymm7, %ymm7")
    emit(st, "\tvextracti128 $1, %ymm7, %xmm1")
    emit(st, "\tvpaddq %xmm1, %xmm7, %xmm7")
    emit(st, "\tvzeroupper")
    emit1(st, "jmp", exit512)
    # ── AVX2 4-lane（归约 unroll4；无 AVX2 → 跳 SSE2 2-lane 入口）──
    emit(st, l4e + ":")
    emit(st, "\t# VECT AVX2 4-lane: int map/reduction, 运行时派发 pa_cpu_avx2")
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", vec)
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", vec)
    emit2(st, "vpbroadcastq", "%xmm0", "%ymm0")
    emit(st, "\tvpxor %xmm1, %xmm1, %xmm1")
    emit(st, "\tvinserti128 $1, %xmm1, %ymm7, %ymm7")
    emit2(st, "leaq", "15(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", l4)
    emit(st, "\tvpxor %xmm2, %xmm2, %xmm2")
    emit(st, "\tvpxor %xmm3, %xmm3, %xmm3")
    emit(st, "\tvpxor %xmm4, %xmm4, %xmm4")
    emit(st, l4u + ":")
    emit(st, "\tvpaddq %ymm0, %ymm7, %ymm7")
    emit(st, "\tvpaddq %ymm0, %ymm2, %ymm2")
    emit(st, "\tvpaddq %ymm0, %ymm3, %ymm3")
    emit(st, "\tvpaddq %ymm0, %ymm4, %ymm4")
    emit2(st, "addq", "$16", jm)
    emit2(st, "leaq", "15(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l4u)
    emit(st, "\tvpaddq %ymm2, %ymm7, %ymm7")
    emit(st, "\tvpaddq %ymm3, %ymm7, %ymm7")
    emit(st, "\tvpaddq %ymm4, %ymm7, %ymm7")
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", lfold)
    emit(st, l4 + ":")
    emit(st, "\tvpaddq %ymm0, %ymm7, %ymm7")
    emit2(st, "addq", "$4", jm)
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l4)
    emit(st, lfold + ":")
    emit(st, "\tvextracti128 $1, %ymm7, %xmm1")
    emit(st, "\tvpaddq %xmm1, %xmm7, %xmm7")
    emit(st, "\tvzeroupper")
    emit1(st, "jmp", vexit)
    # ── SSE2 2-lane 循环 + 公共出口 ──
    emit(st, vec + ":")
    emit2(st, "paddq", "%xmm0", "%xmm7")
    emit2(st, "addq", "$2", jm)
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", vec)
    emit(st, vexit + ":")
    emit(st, exit512 + ":")
    emit2(st, "movhlps", "%xmm7", "%xmm1")
    emit2(st, "paddq", "%xmm1", "%xmm7")
    emit2(st, "movq", "%xmm7", "%rax")
    emit2(st, "movq", "%rax", am)
    emit1(st, "jmp", block_label(f.idx, cond_bi))
    emit(st, tail + ":")


def o2_vec_try(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    # -O2 向量化最小子集判据（stage0 backend/vect.cpp vect_func_ok + try_loop 的窄子集）。
    # 命中 → 在块首发向量前奏 + 尾部标签（其后照常发标量体），返回 1；否则零字节、返回 0。
    if ASM_OPT2[0] != 1:
        return 0
    if f.is_gen != 0 or f.is_gen_wrapper != 0:
        return 0
    if m.tags_on == 1 or asm_type_tags() == 1:
        return 0
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf != 0:
        return 0
    ins: list[Inst] = b.insts
    # 体块形状：恰 7 条（stage0 模板 A 的归约体 + while 增量三条 + jump）。
    if len(ins) != 7:
        return 0
    if ins[0].op != "load.slot" or ins[1].op != "bin.add" or ins[2].op != "store.slot":
        return 0
    if ins[3].op != "load.slot" or ins[4].op != "bin.add" or ins[5].op != "store.slot":
        return 0
    if ins[6].op != "jump" or len(ins[1].uses) != 2 or len(ins[4].uses) != 2:
        return 0
    if len(ins[2].uses) != 1 or len(ins[5].uses) != 1:
        return 0
    acc_slot: int = ins[0].sidx
    j_slot: int = ins[3].sidx
    if acc_slot == j_slot:
        return 0
    if acc_slot < 0 or acc_slot >= f.n_named or j_slot < 0 or j_slot >= f.n_named:
        return 0
    if f.slot_ty[acc_slot] != "int" or f.slot_ty[j_slot] != "int":
        return 0
    if ins[1].uses[0] != ins[0].dst or ins[2].uses[0] != ins[1].dst:
        return 0
    if ins[2].sidx != acc_slot:
        return 0
    if ins[4].uses[0] != ins[3].dst or ins[5].uses[0] != ins[4].dst:
        return 0
    if ins[5].sidx != j_slot:
        return 0
    expr_v: int = ins[1].uses[1]
    step_v: int = ins[4].uses[1]
    cond_bi: int = ins[6].tgt
    if cond_bi < 0 or cond_bi >= len(f.blocks) or cond_bi == bi:
        return 0
    cins: list[Inst] = f.blocks[cond_bi].insts
    if len(cins) != 3:
        return 0
    if cins[0].op != "load.slot" or cins[0].sidx != j_slot:
        return 0
    if cins[1].op != "cmp.lt" or len(cins[1].uses) != 2:
        return 0
    if cins[1].uses[0] != cins[0].dst:
        return 0
    if cins[2].op != "branch" or len(cins[2].uses) != 1:
        return 0
    if cins[2].uses[0] != cins[1].dst or cins[2].tgt != bi:
        return 0
    n_v: int = cins[1].uses[1]
    # 不变量 j 增量：唯一 const.int 1 定义。
    sp: list[int] = vec_find_def(f, step_v)
    if len(sp) == 0:
        return 0
    sd: Inst = f.blocks[sp[0]].insts[sp[1]]
    if sd.op != "const.int" or sd.ival != 1:
        return 0
    # 归约表达式：唯一 const.int（imm32 内）或唯一 load.slot（循环内不写的稳定槽）。
    ep: list[int] = vec_find_def(f, expr_v)
    if len(ep) == 0:
        return 0
    ed: Inst = f.blocks[ep[0]].insts[ep[1]]
    inv_kind: int = -1
    inv_val: int = 0
    inv_mop: str = ""
    if ed.op == "const.int":
        if ed.ival < -2147483648 or ed.ival > 2147483647:
            return 0
        inv_kind = 0
        inv_val = ed.ival
    elif ed.op == "load.slot":
        inv_slot: int = ed.sidx
        if inv_slot < 0 or inv_slot >= f.n_named:
            return 0
        if f.slot_ty[inv_slot] != "int":
            return 0
        if vec_block_stores_slot(f, bi, inv_slot) != 0:
            return 0
        if vec_block_stores_slot(f, cond_bi, inv_slot) != 0:
            return 0
        if vec_func_slot_addressed(f, inv_slot) != 0:
            return 0
        inv_kind = 1
        inv_mop = vreg_mop(f, expr_v)
        if len(inv_mop) == 0:
            return 0
    else:
        return 0
    # j 必须是寄存器 home（stage0 j_stack=false 分支；否则发射形态不同，保守跳过）。
    jm: str = slot_mop(f, j_slot)
    if len(jm) == 0 or jm[0] != "%":
        return 0
    am: str = slot_mop(f, acc_slot)
    if len(am) == 0:
        return 0
    if vec_func_slot_addressed(f, j_slot) != 0 or vec_func_slot_addressed(f, acc_slot) != 0:
        return 0
    # n：唯一定义、在循环外、load.slot 来源在循环内不写（stage0 simd_outside/slot_stable）。
    np2: list[int] = vec_find_def(f, n_v)
    if len(np2) == 0:
        return 0
    if np2[0] == bi or np2[0] == cond_bi:
        return 0
    nd: Inst = f.blocks[np2[0]].insts[np2[1]]
    if nd.op == "load.slot":
        if vec_block_stores_slot(f, bi, nd.sidx) != 0:
            return 0
        if vec_block_stores_slot(f, cond_bi, nd.sidx) != 0:
            return 0
    n_op: str = src_mop(f, st, n_v)
    if vec_scratch_unsafe(n_op) != 0:
        return 0
    if vec_func_has_eh(f) != 0:
        return 0
    vec_emit_a(st, f, cond_bi, jm, am, n_op, inv_kind, inv_val, inv_mop)
    return 1
