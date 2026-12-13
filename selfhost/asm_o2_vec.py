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


# ── 模板 C（R73 M4）：归纳变量物化 + 2 的幂除法移位 + int 归约 ──
# stage0 形态：while 形状体块恰 9 条
#   load.slot(acc) / load.slot(j) / bin.floordiv(j, 2^m) / bin.add(acc, div) /
#   store.slot(acc) / load.slot(j) / bin.add(j,1) / store.slot(j) / jump(cond)，
# cond 块恰 3 条 load.slot(j) / cmp.lt(j,n) / branch(body,end)。
# 发射 = 模板 A 的前奏/出口 + 本模板的循环体（jvec 物化 [j,j+1] / 符号修正
# 算术右移合成）。寄存器分配按 stage0 规划器顺序确定性推出：
#   SEQ1=xmm0（has_intdiv 首占）、IACC=xmm7（take(kXmm7)）、HSCR=xmm1（take()）、
#   JVEC=xmm2（vect_alloc_temps 在首个算术使用点 take()）、div dst=xmm3。
# 无 AVX512 段（stage0 的 8-lane 发射器遇到 has_j 直接零字节拒绝），
# 故 AVX2 段直接以 pa_cpu_avx2 派发、不足 4 个元素跳 SSE2 入口。

def vec_c_func_gate_ok(m: Module, f: Func) -> int:
    # 模板 A 同一套函数级门控（-O2 判定在 o2_vec_try 入口）。
    if f.is_gen != 0 or f.is_gen_wrapper != 0:
        return 0
    if m.tags_on == 1 or asm_type_tags() == 1:
        return 0
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf != 0:
        return 0
    if vec_func_has_eh(f) != 0:
        return 0
    return 1


def vec_c_pow2_shift(f: Func, v: int) -> int:
    # vect_div_pow2 的窄口径：唯一定义是 const.int 2^m（1 < 2^m <= 2^62）→ m。
    # 唯一态（不做 Mov 链）比 stage0 更严：可发射集是 stage0 的子集。
    p: list[int] = vec_find_def(f, v)
    if len(p) == 0:
        return -1
    d: Inst = f.blocks[p[0]].insts[p[1]]
    if d.op != "const.int":
        return -1
    val: int = d.ival
    if val < 2:
        return -1
    sh: int = 0
    x: int = val
    while x > 1:
        if (x & 1) != 0:
            return -1
        x = x >> 1
        sh += 1
    if sh > 62:
        return -1
    return sh


def o2_vec_try_c(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    # 返回 1 = 已发射向量前奏 + tail 标签（其后照常发标量体）；0 = 零字节。
    if vec_c_func_gate_ok(m, f) == 0:
        return 0
    ins: list[Inst] = b.insts
    if len(ins) != 9:
        return 0
    if ins[0].op != "load.slot" or ins[1].op != "load.slot":
        return 0
    if ins[2].op != "bin.floordiv" or ins[3].op != "bin.add":
        return 0
    if ins[4].op != "store.slot" or ins[5].op != "load.slot":
        return 0
    if ins[6].op != "bin.add" or ins[7].op != "store.slot" or ins[8].op != "jump":
        return 0
    if len(ins[2].uses) != 2 or len(ins[3].uses) != 2 or len(ins[6].uses) != 2:
        return 0
    if len(ins[4].uses) != 1 or len(ins[7].uses) != 1:
        return 0
    acc_slot: int = ins[0].sidx
    j_slot: int = ins[1].sidx
    if acc_slot == j_slot:
        return 0
    if ins[5].sidx != j_slot or ins[7].sidx != j_slot:
        return 0
    if acc_slot < 0 or acc_slot >= f.n_named or j_slot < 0 or j_slot >= f.n_named:
        return 0
    if f.slot_ty[acc_slot] != "int" or f.slot_ty[j_slot] != "int":
        return 0
    # 除法：被除数必须是 j 装载；除数必须是唯一 const.int 2^m（m>=1）。
    if ins[2].uses[0] != ins[1].dst:
        return 0
    sh: int = vec_c_pow2_shift(f, ins[2].uses[1])
    if sh < 1:
        return 0
    # 归约：acc += div（acc 在任一侧）。
    if ins[3].uses[0] == ins[0].dst:
        if ins[3].uses[1] != ins[2].dst:
            return 0
    elif ins[3].uses[1] == ins[0].dst:
        if ins[3].uses[0] != ins[2].dst:
            return 0
    else:
        return 0
    if ins[4].uses[0] != ins[3].dst or ins[4].sidx != acc_slot:
        return 0
    # while 形状的 j 增量三条：load j / add 1 / store j。
    if ins[6].uses[0] != ins[5].dst or ins[7].uses[0] != ins[6].dst:
        return 0
    sp: list[int] = vec_find_def(f, ins[6].uses[1])
    if len(sp) == 0:
        return 0
    if f.blocks[sp[0]].insts[sp[1]].op != "const.int":
        return 0
    if f.blocks[sp[0]].insts[sp[1]].ival != 1:
        return 0
    cond_bi: int = ins[8].tgt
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
    # j 必须是寄存器 home（j_stack 形态的发射序列不同，保守跳过）。
    jm: str = slot_mop(f, j_slot)
    if len(jm) == 0 or jm[0] != "%" or jm == "%rax":
        return 0
    am: str = slot_mop(f, acc_slot)
    if len(am) == 0:
        return 0
    if vec_func_slot_addressed(f, j_slot) != 0:
        return 0
    if vec_func_slot_addressed(f, acc_slot) != 0:
        return 0
    # n：唯一定义且在循环外（cond/body），load.slot 来源在循环内不写。
    n_v: int = cins[1].uses[1]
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
    vec_c_emit(st, f, cond_bi, jm, am, n_op, sh)
    return 1


def vec_c_emit(st: EmitState, f: Func, cond_bi: int, jm: str, am: str, n_op: str,
               sh: int) -> None:
    # stage0 try_loop 模板 C 的逐字节复刻（发射段）。标签分配序 = stage0：
    # tail / vec / 4e（AVX512 尝试用，零字节时只消耗编号）/ exit / 4。
    tail: str = fresh_label(st, "vecttail")
    vec: str = fresh_label(st, "vectvec")
    a4e: str = fresh_label(st, "vect4e")
    vexit: str = fresh_label(st, "vectexit")
    l4: str = fresh_label(st, "vect4")
    emit(st, "\t# VECT generic loop (PYADAMAS_VECT): SSE2 2-lane map/reduction")
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", tail)
    emit2(st, "testq", jm, jm)
    emit1(st, "js", tail)
    emit2(st, "movq", am, "%xmm7")
    # AVX2 4-lane（无 AVX512 段：has_j → stage0 8-lane 发射器零字节拒绝）。
    emit(st, "\t# VECT AVX2 4-lane: int map/reduction, 运行时派发 pa_cpu_avx2")
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", vec)
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", vec)
    emit(st, "\tvpxor %xmm1, %xmm1, %xmm1")
    emit(st, "\tvinserti128 $1, %xmm1, %ymm7, %ymm7")
    emit(st, l4 + ":")
    emit2(st, "leaq", "0(" + jm + ")", "%rax")
    emit(st, "\tvmovq %rax, %xmm2")
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit(st, "\tvpinsrq $1, %rax, %xmm2, %xmm2")
    emit2(st, "leaq", "2(" + jm + ")", "%rax")
    emit(st, "\tvmovq %rax, %xmm0")
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit(st, "\tvpinsrq $1, %rax, %xmm0, %xmm0")
    emit(st, "\tvinserti128 $1, %xmm0, %ymm2, %ymm2")
    emit(st, "\tvpsrad $31, %ymm2, %ymm0")
    emit(st, "\tvpshufd $245, %ymm0, %ymm0")
    emit(st, "\tvpsllq $" + str(64 - sh) + ", %ymm0, %ymm0")
    emit(st, "\tvpsrlq $" + str(sh) + ", %ymm2, %ymm3")
    emit(st, "\tvpor %ymm0, %ymm3, %ymm3")
    emit(st, "\tvpaddq %ymm3, %ymm7, %ymm7")
    emit2(st, "addq", "$4", jm)
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l4)
    emit(st, "\tvextracti128 $1, %ymm7, %xmm1")
    emit(st, "\tvpaddq %xmm1, %xmm7, %xmm7")
    emit(st, "\tvzeroupper")
    emit1(st, "jmp", vexit)
    # SSE2 2-lane：jvec 物化 + 符号修正右移 + paddq，公共出口水平求和。
    emit(st, vec + ":")
    emit2(st, "leaq", "0(" + jm + ")", "%rax")
    emit2(st, "movq", "%rax", "%xmm2")
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "movq", "%rax", "%xmm0")
    emit2(st, "movlhps", "%xmm0", "%xmm2")
    emit2(st, "movapd", "%xmm2", "%xmm3")
    emit2(st, "movapd", "%xmm3", "%xmm0")
    emit2(st, "psrad", "$31", "%xmm0")
    emit(st, "\tpshufd $245, %xmm0, %xmm0")
    emit2(st, "psllq", "$" + str(64 - sh), "%xmm0")
    emit2(st, "psrlq", "$" + str(sh), "%xmm3")
    emit2(st, "por", "%xmm0", "%xmm3")
    emit2(st, "paddq", "%xmm3", "%xmm7")
    emit2(st, "addq", "$2", jm)
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", vec)
    emit(st, vexit + ":")
    emit2(st, "movhlps", "%xmm7", "%xmm1")
    emit2(st, "paddq", "%xmm1", "%xmm7")
    emit2(st, "movq", "%xmm7", "%rax")
    emit2(st, "movq", "%rax", am)
    emit1(st, "jmp", block_label(f.idx, cond_bi))
    emit(st, tail + ":")

# ── 模板 B（R73 M4）：list 原地 map（kind/len/affine/别名守卫 + int 乘）──
# stage0 形态：while 形状体块恰 9 条
#   load.slot(j) / index.get(A[j]) / bin.mul(load, inv) / load.slot(j) /
#   index.set(B[j] = mul) / load.slot(j) / bin.add(j,1) / store.slot(j) / jump(cond)，
# cond 块恰 3 条 load.slot(j) / cmp.lt(j,n) / branch(body,end)。
# 两个 list 键都来自跨块 load.global（读一份、写一份 → 两个键 → 运行期别名
# 守卫）。发射逐字节复刻 stage0：kind 守卫 ×2、affine 守卫 ×2（coef=1/off=0/
# 无 inv → movq n,%rcx / addq $-1 / jo / movq obj,%rax / movq len / cmpq / jle）、
# 基址常驻 %rdi/%rdx、别名守卫、不变量广播 %xmm2、AVX512 8-lane / AVX2 4-lane /
# SSE2 2-lane 三段 int 乘重建。寄存器按 stage0 规划器确定性推出：
#   SEQ1=xmm0 / SEQ2=xmm1（has_int_mul）、inv=xmm2（take()）、Load/Mul dst=xmm3、
#   基址 gpr_pool[0..1]=%rdi/%rdx；无归约 → 无 IACC/HSCR/AVX2 unroll。

def vec_key_less(a: int, b: int) -> int:
    # stage0 用 std::map<std::string> 按字节序排 list 键（"v" + vreg 十进制）；
    # 本函数逐字符复刻该顺序（pa 子集没有字符串比较算符）。
    sa: str = "v" + str(a)
    sb: str = "v" + str(b)
    n: int = len(sa)
    if len(sb) < n:
        n = len(sb)
    i: int = 0
    while i < n:
        ca: int = ord(sa[i])
        cb: int = ord(sb[i])
        if ca < cb:
            return 1
        if cb < ca:
            return 0
        i += 1
    if len(sa) < len(sb):
        return 1
    return 0


def vec_b_global_src(f: Func, v: int, bi: int, cond_bi: int) -> str:
    # 跨块 load.global 且 home 是寄存器 → 返回该寄存器操作数；否则空串（拒）。
    if v < 0 or v >= f.nv:
        return ""
    p: list[int] = vec_find_def(f, v)
    if len(p) == 0:
        return ""
    if p[0] == bi or p[0] == cond_bi:
        return ""
    d: Inst = f.blocks[p[0]].insts[p[1]]
    if d.op != "load.global":
        return ""
    mo: str = vreg_mop(f, v)
    if len(mo) == 0 or mo[0] != "%" or mo == "%rax":
        return ""
    return mo


def o2_vec_try_b(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    # 返回 1 = 已发射向量前奏 + tail 标签；0 = 零字节。
    if vec_c_func_gate_ok(m, f) == 0:
        return 0
    ins: list[Inst] = b.insts
    if len(ins) != 9:
        return 0
    if ins[0].op != "load.slot" or ins[1].op != "index.get":
        return 0
    if ins[2].op != "bin.mul" or ins[3].op != "load.slot":
        return 0
    if ins[4].op != "index.set" or ins[5].op != "load.slot":
        return 0
    if ins[6].op != "bin.add" or ins[7].op != "store.slot" or ins[8].op != "jump":
        return 0
    if len(ins[1].uses) != 2 or len(ins[2].uses) != 2:
        return 0
    if len(ins[4].uses) != 3 or len(ins[6].uses) != 2 or len(ins[7].uses) != 1:
        return 0
    j_slot: int = ins[0].sidx
    if j_slot < 0 or j_slot >= f.n_named:
        return 0
    if ins[3].sidx != j_slot or ins[5].sidx != j_slot or ins[7].sidx != j_slot:
        return 0
    if f.slot_ty[j_slot] != "int":
        return 0
    # 装载：index.get A[j]，下标必须是 j 装载。
    if ins[1].uses[1] != ins[0].dst:
        return 0
    list_a: int = ins[1].uses[0]
    # 乘：mul 的一侧是装载值、另一侧是不变量。
    inv_v: int = -1
    if ins[2].uses[0] == ins[1].dst:
        inv_v = ins[2].uses[1]
    elif ins[2].uses[1] == ins[1].dst:
        inv_v = ins[2].uses[0]
    else:
        return 0
    # 写出：index.set B[j] = mul。两个 list 键必须不同（同键是原地累加形态）。
    list_b: int = ins[4].uses[0]
    if ins[4].uses[1] != ins[3].dst or ins[4].uses[2] != ins[2].dst:
        return 0
    if list_a == list_b:
        return 0
    # j 增量三条。
    if ins[6].uses[0] != ins[5].dst or ins[7].uses[0] != ins[6].dst:
        return 0
    sp: list[int] = vec_find_def(f, ins[6].uses[1])
    if len(sp) == 0:
        return 0
    if f.blocks[sp[0]].insts[sp[1]].op != "const.int":
        return 0
    if f.blocks[sp[0]].insts[sp[1]].ival != 1:
        return 0
    cond_bi: int = ins[8].tgt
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
    # j 必须是寄存器 home（j_stack 形态的发射序列不同，保守跳过）。
    jm: str = slot_mop(f, j_slot)
    if len(jm) == 0 or jm[0] != "%" or jm == "%rax":
        return 0
    if vec_func_slot_addressed(f, j_slot) != 0:
        return 0
    # list 元素类型必须是 int。
    if list_a < 0 or list_a >= len(f.vtypes) or list_b < 0 or list_b >= len(f.vtypes):
        return 0
    if f.vtypes[list_a] != "list[int]" or f.vtypes[list_b] != "list[int]":
        return 0
    src_a: str = vec_b_global_src(f, list_a, bi, cond_bi)
    if len(src_a) == 0:
        return 0
    src_b: str = vec_b_global_src(f, list_b, bi, cond_bi)
    if len(src_b) == 0:
        return 0
    # 不变量：唯一 const.int 定义（循环外），值进广播。
    ip: list[int] = vec_find_def(f, inv_v)
    if len(ip) == 0:
        return 0
    idf: Inst = f.blocks[ip[0]].insts[ip[1]]
    if idf.op != "const.int":
        return 0
    # n：唯一定义且在循环外（cond/body），load.slot 来源在循环内不写。
    n_v: int = cins[1].uses[1]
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
    # list 键顺序 = std::map 字节序；基址顺序 = 首次访问顺序（读 list 在前）。
    s0: str = src_a
    s1: str = src_b
    ka: int = list_a
    kb: int = list_b
    if vec_key_less(kb, ka) == 1:
        s0 = src_b
        s1 = src_a
    vec_b_emit(st, f, cond_bi, jm, n_op, s0, s1, src_a, src_b, idf.ival)
    return 1


def vec_b_emit(st: EmitState, f: Func, cond_bi: int, jm: str, n_op: str,
               s0: str, s1: str, sa: str, sb: str, inv_val: int) -> None:
    # s0/s1 = 排序后的 list 对象源操作数（kind 守卫/别名守卫用）；
    # sa/sb = 读 list / 写 list 的源操作数（基址与 affine 守卫按访问序）。
    tail: str = fresh_label(st, "vecttail")
    vec: str = fresh_label(st, "vectvec")
    a4e: str = fresh_label(st, "vect4e")
    l8: str = fresh_label(st, "vect8")
    exit512: str = fresh_label(st, "vectexit512")
    vexit: str = fresh_label(st, "vectexit")
    l4: str = fresh_label(st, "vect4")
    im: str = str(inv_val)
    emit(st, "\t# VECT generic loop (PYADAMAS_VECT): SSE2 2-lane map/reduction")
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", tail)
    emit2(st, "testq", jm, jm)
    emit1(st, "js", tail)
    # 每 list：elem kind 必须在入口证成「非堆 8 字节元素」（kind==0）。
    emit2(st, "movq", s0, "%rax")
    emit2(st, "cmpq", "$0", "24(%rax)")
    emit1(st, "jne", tail)
    emit2(st, "movq", s1, "%rax")
    emit2(st, "cmpq", "$0", "24(%rax)")
    emit1(st, "jne", tail)
    # 每基址：0 <= coef*(n-1)+off < len（coef=1/off=0/无 inv 形态）。
    emit2(st, "movq", n_op, "%rcx")
    emit2(st, "addq", "$-1", "%rcx")
    emit(st, "jo " + tail)
    emit2(st, "movq", sa, "%rax")
    emit2(st, "movq", "0(%rax)", "%rdx")
    emit2(st, "cmpq", "%rcx", "%rdx")
    emit1(st, "jle", tail)
    emit2(st, "movq", n_op, "%rcx")
    emit2(st, "addq", "$-1", "%rcx")
    emit(st, "jo " + tail)
    emit2(st, "movq", sb, "%rax")
    emit2(st, "movq", "0(%rax)", "%rdx")
    emit2(st, "cmpq", "%rcx", "%rdx")
    emit1(st, "jle", tail)
    # 基址常驻寄存器：data 指针（gpr_pool[0]=%rdi 读、[1]=%rdx 写）。
    emit2(st, "movq", sa, "%rax")
    emit2(st, "movq", "16(%rax)", "%rdi")
    emit2(st, "movq", sb, "%rax")
    emit2(st, "movq", "16(%rax)", "%rdx")
    # 别名守卫：两 list 对象相等 → 无法静态证明偏移安全 → 标量。
    emit2(st, "movq", s0, "%rax")
    emit2(st, "cmpq", s1, "%rax")
    emit1(st, "je", tail)
    # setup：不变量广播（int 走 movq + movlhps）。
    emit2(st, "movq", "$" + im, "%rax")
    emit2(st, "movq", "%rax", "%xmm2")
    emit2(st, "movlhps", "%xmm2", "%xmm2")
    # ── AVX-512 8-lane（运行时派发 pa_cpu_avx512；失败/无 AVX512 → 4e 入口）──
    emit(st, "\t# VECT AVX512 8-lane: int map/reduction, 运行时派发 pa_cpu_avx512")
    emit2(st, "cmpl", "$0", "pa_cpu_avx512(%rip)")
    emit1(st, "je", a4e)
    emit2(st, "leaq", "7(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", a4e)
    emit2(st, "vpbroadcastq", "%xmm2", "%zmm2")
    emit(st, l8 + ":")
    emit2(st, "vmovupd", "0(%rdi," + jm + ",8)", "%zmm3")
    emit(st, "\tvmovdqa64 %zmm2, %zmm0")
    emit(st, "\tvpsrlq $32, %zmm0, %zmm0")
    emit(st, "\tvpmuludq %zmm3, %zmm0, %zmm0")
    emit(st, "\tvmovdqa64 %zmm3, %zmm1")
    emit(st, "\tvpsrlq $32, %zmm1, %zmm1")
    emit(st, "\tvpmuludq %zmm2, %zmm1, %zmm1")
    emit(st, "\tvpaddq %zmm1, %zmm0, %zmm0")
    emit(st, "\tvpsllq $32, %zmm0, %zmm0")
    emit(st, "\tvpmuludq %zmm2, %zmm3, %zmm3")
    emit(st, "\tvpaddq %zmm0, %zmm3, %zmm3")
    emit(st, "\tvmovupd %zmm3, 0(%rdx," + jm + ",8)")
    emit2(st, "addq", "$8", jm)
    emit2(st, "leaq", "7(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l8)
    emit(st, "\tvzeroupper")
    emit1(st, "jmp", exit512)
    # ── AVX2 4-lane（无 AVX2 → SSE2 2-lane 入口）──
    emit(st, a4e + ":")
    emit(st, "\t# VECT AVX2 4-lane: int map/reduction, 运行时派发 pa_cpu_avx2")
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", vec)
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", vec)
    emit2(st, "vpbroadcastq", "%xmm2", "%ymm2")
    emit(st, l4 + ":")
    emit2(st, "vmovupd", "0(%rdi," + jm + ",8)", "%ymm3")
    emit(st, "\tvmovdqa %ymm2, %ymm0")
    emit(st, "\tvpsrlq $32, %ymm0, %ymm0")
    emit(st, "\tvpmuludq %ymm3, %ymm0, %ymm0")
    emit(st, "\tvmovdqa %ymm3, %ymm1")
    emit(st, "\tvpsrlq $32, %ymm1, %ymm1")
    emit(st, "\tvpmuludq %ymm2, %ymm1, %ymm1")
    emit(st, "\tvpaddq %ymm1, %ymm0, %ymm0")
    emit(st, "\tvpsllq $32, %ymm0, %ymm0")
    emit(st, "\tvpmuludq %ymm2, %ymm3, %ymm3")
    emit(st, "\tvpaddq %ymm0, %ymm3, %ymm3")
    emit(st, "\tvmovupd %ymm3, 0(%rdx," + jm + ",8)")
    emit2(st, "addq", "$4", jm)
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l4)
    emit(st, "\tvzeroupper")
    emit1(st, "jmp", vexit)
    # ── SSE2 2-lane 循环 + 公共出口 ──
    emit(st, vec + ":")
    emit2(st, "movupd", "0(%rdi," + jm + ",8)", "%xmm3")
    emit2(st, "movapd", "%xmm2", "%xmm0")
    emit2(st, "psrlq", "$32", "%xmm0")
    emit2(st, "pmuludq", "%xmm3", "%xmm0")
    emit2(st, "movapd", "%xmm3", "%xmm1")
    emit2(st, "psrlq", "$32", "%xmm1")
    emit2(st, "pmuludq", "%xmm2", "%xmm1")
    emit2(st, "paddq", "%xmm1", "%xmm0")
    emit2(st, "psllq", "$32", "%xmm0")
    emit2(st, "pmuludq", "%xmm2", "%xmm3")
    emit2(st, "paddq", "%xmm0", "%xmm3")
    emit2(st, "movupd", "%xmm3", "0(%rdx," + jm + ",8)")
    emit2(st, "addq", "$2", jm)
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", vec)
    emit(st, vexit + ":")
    emit(st, exit512 + ":")
    emit1(st, "jmp", block_label(f.idx, cond_bi))
    emit(st, tail + ":")

# ── 模板 D（R74 M4）：enumerate 序列（jvec + list 装载 + int 乘 + int 归约）──
# stage0 形态：while 形状体块恰 14 条
#   load.slot j / index.get A[j] / store.slot(t1=j) / store.slot(t2=val) /
#   load.slot acc / load.slot t1 / load.slot t2 / bin.mul(t1,t2) /
#   bin.add(acc,mul) / store.slot(acc) / load.slot j / bin.add(j,1) /
#   store.slot(j) / jump(cond)。
# cond 块恰 3 条 load.slot(j) / cmp.lt(j,n) / branch(body,end)。t1 是 j 的
# 副本槽（jalias）、t2 是 j 内取值副本槽（temp），两者都单写、读在写后、
# 循环外无读（保守口径，stage0 的死值放宽不建模）。发射逐字节复刻 stage0
# 模板：入口 j+1/n 与 kind/affine/base 守卫（VGuardProv 缓存 %r10）、
# acc 前值装载、AVX2 4-lane（jvec 拼装 + 全 i64 乘重建 + paddq 归约）、
# SSE2 2-lane 同形、出口水平求和写回。无 AVX-512 段（has_j 零字节拒绝，
# 但 4e 标签基号照消耗）。寄存器按 stage0 规划器顺序确定性推出：
#   SEQ1=xmm0 / SEQ2=xmm1 / IACC=xmm7（take(kXmm7)）/ HSCR=xmm2（take()）/
#   Load dst=xmm3（体块首个 Load）/ JVEC=xmm4（首个 j 算术使用点、先于 dst）/
#   Mul dst=xmm5；基址 gpr_pool[0]=%rdi。

def vec_d_slot_scan(f: Func, slot: int, bi: int, cond_bi: int) -> list[int]:
    # [循环内 store 数, 循环内 load 数, 循环外 load 数, 循环内 store 位置,
    #  首个循环内 load 位置]
    out: list[int] = [0, 0, 0, -1, -1]
    b: int = 0
    while b < len(f.blocks):
        insts: list[Inst] = f.blocks[b].insts
        inloop: int = 0
        if b == bi or b == cond_bi:
            inloop = 1
        i: int = 0
        while i < len(insts):
            in_: Inst = insts[i]
            if in_.op == "store.slot" and in_.sidx == slot:
                if inloop == 1:
                    out[0] += 1
                    if b == bi:
                        out[3] = i
            if in_.op == "load.slot" and in_.sidx == slot:
                if inloop == 1:
                    out[1] += 1
                    if out[4] < 0:
                        out[4] = i
                else:
                    out[2] += 1
            i += 1
        b += 1
    return out


def vec_d_prov_load(st: EmitState, lobj: str, lkind: int, prov: list[str]) -> str:
    # stage0 VGuardProv.prov_load：内存操作数只装一次（%r10，cap 内复用）；
    # 寄存器操作数不缓存（每次 movq 到 %rax 直接当操作数用）。
    if lkind == 0:
        if len(prov[0]) != 0:
            return prov[0]
        emit2(st, "movq", lobj, "%r10")
        prov[0] = "%r10"
        return "%r10"
    emit2(st, "movq", lobj, "%rax")
    return "%rax"


def o2_vec_try_d(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    # 返回 1 = 已发射向量前奏 + tail 标签；0 = 零字节。
    if vec_c_func_gate_ok(m, f) == 0:
        return 0
    ins: list[Inst] = b.insts
    if len(ins) != 14:
        return 0
    if ins[0].op != "load.slot" or ins[1].op != "index.get":
        return 0
    if ins[2].op != "store.slot" or ins[3].op != "store.slot":
        return 0
    if ins[4].op != "load.slot" or ins[5].op != "load.slot" or ins[6].op != "load.slot":
        return 0
    if ins[7].op != "bin.mul" or ins[8].op != "bin.add":
        return 0
    if ins[9].op != "store.slot" or ins[10].op != "load.slot":
        return 0
    if ins[11].op != "bin.add" or ins[12].op != "store.slot" or ins[13].op != "jump":
        return 0
    if len(ins[1].uses) != 2 or len(ins[7].uses) != 2 or len(ins[8].uses) != 2:
        return 0
    if len(ins[11].uses) != 2:
        return 0
    if len(ins[2].uses) != 1 or len(ins[3].uses) != 1 or len(ins[9].uses) != 1:
        return 0
    if len(ins[12].uses) != 1:
        return 0
    j_slot: int = ins[0].sidx
    t1: int = ins[2].sidx
    t2: int = ins[3].sidx
    acc_slot: int = ins[4].sidx
    if j_slot < 0 or t1 < 0 or t2 < 0 or acc_slot < 0:
        return 0
    if j_slot >= f.n_named or t1 >= f.n_named or t2 >= f.n_named or acc_slot >= f.n_named:
        return 0
    if j_slot == t1 or j_slot == t2 or t1 == t2:
        return 0
    if acc_slot == j_slot or acc_slot == t1 or acc_slot == t2:
        return 0
    # index.get A[j]：下标必须是本块首条 j 装载；store.slot 的值链对位。
    if ins[1].uses[1] != ins[0].dst:
        return 0
    if ins[2].uses[0] != ins[0].dst:
        return 0
    if ins[3].uses[0] != ins[1].dst:
        return 0
    if ins[5].sidx != t1 or ins[6].sidx != t2:
        return 0
    if ins[9].sidx != acc_slot or ins[10].sidx != j_slot or ins[12].sidx != j_slot:
        return 0
    # 乘：t1 装载 × t2 装载；归约加：acc 装载 + 乘；acc 存：归约加的值。
    if ins[7].uses[0] != ins[5].dst or ins[7].uses[1] != ins[6].dst:
        return 0
    if ins[8].uses[0] != ins[4].dst or ins[8].uses[1] != ins[7].dst:
        return 0
    if ins[9].uses[0] != ins[8].dst:
        return 0
    # while 形状的 j 增量三条：load j / add 1 / store j。
    if ins[11].uses[0] != ins[10].dst:
        return 0
    sp: list[int] = vec_find_def(f, ins[11].uses[1])
    if len(sp) == 0:
        return 0
    if f.blocks[sp[0]].insts[sp[1]].op != "const.int":
        return 0
    if f.blocks[sp[0]].insts[sp[1]].ival != 1:
        return 0
    # 槽类型：全 int。
    if f.slot_ty[j_slot] != "int" or f.slot_ty[acc_slot] != "int":
        return 0
    if f.slot_ty[t1] != "int" or f.slot_ty[t2] != "int":
        return 0
    cond_bi: int = ins[13].tgt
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
    # j/acc 必须是寄存器 home（j_stack 形态与内存 acc 的发射序列不同，保守跳过）。
    jm: str = slot_mop(f, j_slot)
    if len(jm) == 0 or jm[0] != "%" or jm == "%rax":
        return 0
    am: str = slot_mop(f, acc_slot)
    if len(am) == 0 or am[0] != "%":
        return 0
    if vec_func_slot_addressed(f, j_slot) != 0:
        return 0
    if vec_func_slot_addressed(f, acc_slot) != 0:
        return 0
    if vec_func_slot_addressed(f, t1) != 0 or vec_func_slot_addressed(f, t2) != 0:
        return 0
    # 槽使用面（循环内单写/读在写后/循环外无读）。
    sc: list[int] = vec_d_slot_scan(f, j_slot, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 12:
        return 0
    sc = vec_d_slot_scan(f, t1, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 2 or sc[1] != 1 or sc[4] != 5 or sc[2] != 0:
        return 0
    sc = vec_d_slot_scan(f, t2, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 3 or sc[1] != 1 or sc[4] != 6 or sc[2] != 0:
        return 0
    sc = vec_d_slot_scan(f, acc_slot, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 9 or sc[1] != 1 or sc[4] != 4:
        return 0
    # 迭代序列：list[int]、唯一确定义在循环外、入口可读 home 非 scratch。
    list_a: int = ins[1].uses[0]
    if list_a < 0 or list_a >= len(f.vtypes):
        return 0
    if f.vtypes[list_a] != "list[int]":
        return 0
    lp: list[int] = vec_find_def(f, list_a)
    if len(lp) == 0:
        return 0
    if lp[0] == bi or lp[0] == cond_bi:
        return 0
    lobj: str = src_mop(f, st, list_a)
    if len(lobj) == 0:
        return 0
    lkind: int = 1
    if is_mem(lobj) == 1:
        lkind = 0
    if vec_scratch_unsafe(lobj) != 0:
        return 0
    # n：唯一定义且在循环外（cond/body），load.slot 来源在循环内不写。
    n_v: int = cins[1].uses[1]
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
    vec_d_emit(st, f, cond_bi, jm, am, n_op, lobj, lkind)
    return 1


def vec_d_emit(st: EmitState, f: Func, cond_bi: int, jm: str, am: str, n_op: str,
               lobj: str, lkind: int) -> None:
    # stage0 try_loop 模板 D 的逐字节复刻。标签分配序 = stage0：
    # tail / vec / 4e（AVX512 尝试用，零字节时只消耗编号）/ exit / 4。
    tail: str = fresh_label(st, "vecttail")
    vec: str = fresh_label(st, "vectvec")
    a4e: str = fresh_label(st, "vect4e")
    vexit: str = fresh_label(st, "vectexit")
    l4: str = fresh_label(st, "vect4")
    prov: list[str] = [""]
    emit(st, "\t# VECT generic loop (PYADAMAS_VECT): SSE2 2-lane map/reduction")
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", tail)
    emit2(st, "testq", jm, jm)
    emit1(st, "js", tail)
    # 每 list：kind 必须在入口证成「非堆 8 字节元素」（kind==0）。
    orr: str = vec_d_prov_load(st, lobj, lkind, prov)
    emit2(st, "cmpq", "$0", "24(" + orr + ")")
    emit1(st, "jne", tail)
    # 0 <= coef*(n-1)+off < len（coef=1/off=0/无 inv 形态）。
    emit2(st, "movq", n_op, "%rcx")
    emit2(st, "addq", "$-1", "%rcx")
    emit(st, "jo " + tail)
    orr = vec_d_prov_load(st, lobj, lkind, prov)
    emit2(st, "movq", "0(" + orr + ")", "%rdx")
    emit2(st, "cmpq", "%rcx", "%rdx")
    emit1(st, "jle", tail)
    # 基址常驻 %rdi（data 指针）。
    orr = vec_d_prov_load(st, lobj, lkind, prov)
    emit2(st, "movq", "16(" + orr + ")", "%rdi")
    # 归约 acc：低 lane 装载槽的当前值（高 lane 清 0）。
    emit2(st, "movq", am, "%xmm7")
    # ── AVX2 4-lane（无 AVX512 段：has_j → stage0 8-lane 发射器零字节拒绝）──
    emit(st, "\t# VECT AVX2 4-lane: int map/reduction, 运行时派发 pa_cpu_avx2")
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", vec)
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", vec)
    emit(st, "\tvpxor %xmm2, %xmm2, %xmm2")
    emit(st, "\tvinserti128 $1, %xmm2, %ymm7, %ymm7")
    emit(st, l4 + ":")
    emit2(st, "vmovupd", "0(%rdi," + jm + ",8)", "%ymm3")
    emit2(st, "leaq", "0(" + jm + ")", "%rax")
    emit(st, "\tvmovq %rax, %xmm4")
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit(st, "\tvpinsrq $1, %rax, %xmm4, %xmm4")
    emit2(st, "leaq", "2(" + jm + ")", "%rax")
    emit(st, "\tvmovq %rax, %xmm0")
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit(st, "\tvpinsrq $1, %rax, %xmm0, %xmm0")
    emit(st, "\tvinserti128 $1, %xmm0, %ymm4, %ymm4")
    emit(st, "\tvmovdqa %ymm3, %ymm0")
    emit(st, "\tvpsrlq $32, %ymm0, %ymm0")
    emit(st, "\tvpmuludq %ymm4, %ymm0, %ymm0")
    emit(st, "\tvmovdqa %ymm4, %ymm1")
    emit(st, "\tvpsrlq $32, %ymm1, %ymm1")
    emit(st, "\tvpmuludq %ymm3, %ymm1, %ymm1")
    emit(st, "\tvpaddq %ymm1, %ymm0, %ymm0")
    emit(st, "\tvpsllq $32, %ymm0, %ymm0")
    emit(st, "\tvpmuludq %ymm3, %ymm4, %ymm5")
    emit(st, "\tvpaddq %ymm0, %ymm5, %ymm5")
    emit(st, "\tvpaddq %ymm5, %ymm7, %ymm7")
    emit2(st, "addq", "$4", jm)
    emit2(st, "leaq", "3(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l4)
    emit(st, "\tvextracti128 $1, %ymm7, %xmm2")
    emit(st, "\tvpaddq %xmm2, %xmm7, %xmm7")
    emit(st, "\tvzeroupper")
    emit1(st, "jmp", vexit)
    # ── SSE2 2-lane：jvec 物化 + 全 i64 乘重建 + paddq 归约，公共出口水平求和 ──
    emit(st, vec + ":")
    emit2(st, "movupd", "0(%rdi," + jm + ",8)", "%xmm3")
    emit2(st, "leaq", "0(" + jm + ")", "%rax")
    emit2(st, "movq", "%rax", "%xmm4")
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "movq", "%rax", "%xmm0")
    emit2(st, "movlhps", "%xmm0", "%xmm4")
    emit2(st, "movapd", "%xmm4", "%xmm5")
    emit2(st, "movapd", "%xmm3", "%xmm0")
    emit2(st, "psrlq", "$32", "%xmm0")
    emit2(st, "pmuludq", "%xmm5", "%xmm0")
    emit2(st, "movapd", "%xmm5", "%xmm1")
    emit2(st, "psrlq", "$32", "%xmm1")
    emit2(st, "pmuludq", "%xmm3", "%xmm1")
    emit2(st, "paddq", "%xmm1", "%xmm0")
    emit2(st, "psllq", "$32", "%xmm0")
    emit2(st, "pmuludq", "%xmm3", "%xmm5")
    emit2(st, "paddq", "%xmm0", "%xmm5")
    emit2(st, "paddq", "%xmm5", "%xmm7")
    emit2(st, "addq", "$2", jm)
    emit2(st, "leaq", "1(" + jm + ")", "%rax")
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", vec)
    emit(st, vexit + ":")
    emit2(st, "movhlps", "%xmm7", "%xmm2")
    emit2(st, "paddq", "%xmm2", "%xmm7")
    emit2(st, "movq", "%xmm7", "%rax")
    emit2(st, "movq", "%rax", am)
    emit1(st, "jmp", block_label(f.idx, cond_bi))
    emit(st, tail + ":")


def o2_vec_try(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    # -O2 向量化最小子集判据（stage0 backend/vect.cpp vect_func_ok + try_loop 的窄子集）。
    # 命中 → 在块首发向量前奏 + 尾部标签（其后照常发标量体），返回 1；否则零字节、返回 0。
    if ASM_OPT2[0] != 1:
        return 0
    if o2_vec_try_c(st, m, f, b, bi) == 1:  # R73 M4：模板 C（jvec + 2^m 除法归约）
        return 1
    if o2_vec_try_b(st, m, f, b, bi) == 1:  # R73 M4：模板 B（list 原地 map）
        return 1
    if o2_vec_try_d(st, m, f, b, bi) == 1:  # R74 M4：模板 D（enumerate 序列归约）
        return 1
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
