# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_vec3.py —— P30 SIMD 续段：连续 list[int] 求和/异或归约。
# 形态：while 旋转后体块恰 10 条（acc load / list load / j load / index.get /
# bin.add|bin.xor / acc store / j load / j+1 / j store / jump cond），cond 块恰 3 条
# （j load / cmp.lt / branch）。仅 x86_64 SysV、O2/O3 opt2、无 EH/生成器/标记/
# Win64；运行时按 pa_cpu_avx512/pa_cpu_avx2 派发 AVX-512 8-lane / AVX2 4-lane /
# SSE2 2-lane，失败（边界/负起点/溢出/kind/类型/别名/liveout）跳回原标量体。
# 顺序契约：asm_o2_vec2.py → asm_o2_vec3.py → asm_o2_layout.py。
# 本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译。
# ── R43-SPLIT-HEADER 结束 ──


def vec_g_shape(f: Func, b: Block, bi: int) -> list[int]:
    # [cond_bi, j_slot, acc_slot, list_slot, n_v, xor_op, list_vreg] 或 []。
    # list_slot>=0 为体内 load.slot 形态；list_vreg>=0 为循环外列表值形态。
    ins: list[Inst] = b.insts
    if len(ins) != 10 and len(ins) != 9:
        return []
    core: list[Inst] = []
    list_slot: int = -1
    list_vreg: int = -1
    mode: int = 0
    if len(ins) == 10:
        if ins[1].op != "load.slot":
            return []
        core.append(ins[0])
        core.append(ins[2])
        core.append(ins[3])
        core.append(ins[4])
        core.append(ins[5])
        core.append(ins[6])
        core.append(ins[7])
        core.append(ins[8])
        core.append(ins[9])
        list_slot = ins[1].sidx
    else:
        mode = 1
        i: int = 0
        while i < len(ins):
            core.append(ins[i])
            i += 1
    if (core[0].op != "load.slot" or core[1].op != "load.slot" or
            core[2].op not in ("index.get", "index.get.unchecked") or
            core[3].op not in ("bin.add", "bin.xor") or
            core[4].op != "store.slot" or core[5].op != "load.slot" or
            core[6].op != "bin.add" or core[7].op != "store.slot" or
            core[8].op != "jump"):
        return []
    if (len(core[2].uses) != 2 or len(core[3].uses) != 2 or len(core[6].uses) != 2 or
            len(core[4].uses) != 1 or len(core[7].uses) != 1 or len(core[8].uses) != 0):
        return []
    if (len(core[0].uses) != 0 or len(core[1].uses) != 0 or len(core[5].uses) != 0):
        return []
    if mode == 0 and len(ins[1].uses) != 0:
        return []
    acc_slot: int = core[0].sidx
    j_slot: int = core[1].sidx
    if (acc_slot < 0 or j_slot < 0 or acc_slot >= f.n_named or j_slot >= f.n_named):
        return []
    if acc_slot == j_slot:
        return []
    if mode == 0:
        if list_slot < 0 or list_slot >= f.n_named:
            return []
        if list_slot == acc_slot or list_slot == j_slot:
            return []
    if core[4].sidx != acc_slot or core[5].sidx != j_slot or core[7].sidx != j_slot:
        return []
    if mode == 0:
        list_vreg = ins[1].dst
        if list_vreg < 0:
            return []
    else:
        list_vreg = core[2].uses[0]
        if list_vreg < 0:
            return []
    if core[2].uses[0] != list_vreg or core[2].uses[1] != core[1].dst:
        return []
    a: int = core[3].uses[0]
    v: int = core[3].uses[1]
    if not ((a == core[0].dst and v == core[2].dst) or
            (a == core[2].dst and v == core[0].dst)):
        return []
    if core[4].uses[0] != core[3].dst:
        return []
    jv: int = core[5].dst
    a = core[6].uses[0]
    v = core[6].uses[1]
    step_v: int = -1
    if a == jv:
        step_v = v
    elif v == jv:
        step_v = a
    else:
        return []
    if core[7].uses[0] != core[6].dst:
        return []
    cond_bi: int = core[8].tgt
    if cond_bi < 0 or cond_bi >= len(f.blocks) or cond_bi == bi:
        return []
    cins: list[Inst] = f.blocks[cond_bi].insts
    if len(cins) != 3:
        return []
    if cins[0].op != "load.slot" or cins[0].sidx != j_slot:
        return []
    if cins[0].typ != "int" or cins[1].typ != "bool":
        return []
    if (cins[1].op != "cmp.lt" or len(cins[1].uses) != 2 or
            cins[1].uses[0] != cins[0].dst):
        return []
    if (cins[2].op != "branch" or len(cins[2].uses) != 1 or
            cins[2].uses[0] != cins[1].dst):
        return []
    if (cins[2].tgt != bi or cins[2].tgt2 < 0 or
            cins[2].tgt2 >= len(f.blocks) or cins[2].tgt2 == bi or
            cins[2].tgt2 == cond_bi):
        return []
    if (f.slot_ty[j_slot] != "int" or f.slot_ty[acc_slot] != "int"):
        return []
    if mode == 0 and f.slot_ty[list_slot] != "list[int]":
        return []
    if (core[0].typ != "int" or core[1].typ != "int" or
            core[2].typ != "int" or core[3].typ != "int" or
            core[5].typ != "int" or core[6].typ != "int"):
        return []
    if mode == 0 and ins[1].typ != "list[int]":
        return []
    if list_vreg >= len(f.vtypes) or f.vtypes[list_vreg] != "list[int]":
        return []
    if (core[0].dst < 0 or core[1].dst < 0 or core[2].dst < 0 or
            core[3].dst < 0 or core[5].dst < 0 or core[6].dst < 0):
        return []
    if (core[0].dst >= len(f.vtypes) or core[1].dst >= len(f.vtypes) or
            core[2].dst >= len(f.vtypes) or core[3].dst >= len(f.vtypes) or
            core[5].dst >= len(f.vtypes) or core[6].dst >= len(f.vtypes)):
        return []
    if (f.vtypes[core[0].dst] != "int" or f.vtypes[core[1].dst] != "int" or
            f.vtypes[core[2].dst] != "int" or f.vtypes[core[3].dst] != "int" or
            f.vtypes[core[5].dst] != "int" or f.vtypes[core[6].dst] != "int"):
        return []
    if step_v < 0 or step_v >= len(f.vtypes) or f.vtypes[step_v] != "int":
        return []
    i = 0
    while i < len(ins):
        d: int = ins[i].dst
        if d >= 0 and d < len(f.use_count) and f.use_count[d] != 0:
            if d >= f.nv or single_use_in_block(f, d) == False:
                return []
        i += 1
    i = 0
    while i < len(cins):
        d = cins[i].dst
        if d >= 0 and d < len(f.use_count) and f.use_count[d] != 0:
            if d >= f.nv or single_use_in_block(f, d) == False:
                return []
        i += 1
    sc: list[int] = vec_d_slot_scan(f, j_slot, bi, cond_bi)
    if sc[0] != 1 or sc[3] != (8 if mode == 0 else 7) or sc[1] != 3:
        return []
    sc = vec_d_slot_scan(f, acc_slot, bi, cond_bi)
    if sc[0] != 1 or sc[3] != (5 if mode == 0 else 4) or sc[1] != 1 or sc[4] != 0:
        return []
    if mode == 0:
        sc = vec_d_slot_scan(f, list_slot, bi, cond_bi)
        if sc[0] != 0 or sc[1] != 1 or sc[4] != 1:
            return []
        if vec_func_slot_addressed(f, list_slot):
            return []
    if (vec_func_slot_addressed(f, j_slot) or
            vec_func_slot_addressed(f, acc_slot)):
        return []
    if mode == 1:
        lp: list[int] = vec_find_def(f, list_vreg)
        if len(lp) != 2 or lp[0] == bi or lp[0] == cond_bi:
            return []
        ld: Inst = f.blocks[lp[0]].insts[lp[1]]
        if ld.op == "load.slot":
            if ld.sidx < 0 or ld.sidx >= f.n_named or f.slot_ty[ld.sidx] != "list[int]":
                return []
            if vec_func_slot_addressed(f, ld.sidx):
                return []
            if (vec_block_stores_slot(f, bi, ld.sidx) or
                    vec_block_stores_slot(f, cond_bi, ld.sidx)):
                return []
    n_v: int = cins[1].uses[1]
    if n_v < 0 or n_v >= len(f.vtypes) or f.vtypes[n_v] != "int":
        return []
    np: list[int] = vec_find_def(f, n_v)
    if len(np) != 2 or np[0] == bi or np[0] == cond_bi:
        return []
    nd: Inst = f.blocks[np[0]].insts[np[1]]
    if nd.op not in ("const.int", "len", "load.slot"):
        return []
    if nd.op == "const.int" and (nd.ival < -2147483648 or nd.ival > 2147483647):
        return []
    if nd.op == "load.slot":
        if nd.sidx < 0 or nd.sidx >= f.n_named or f.slot_ty[nd.sidx] != "int":
            return []
        if vec_func_slot_addressed(f, nd.sidx):
            return []
        if (vec_block_stores_slot(f, bi, nd.sidx) or
                vec_block_stores_slot(f, cond_bi, nd.sidx)):
            return []
    sp: list[int] = vec_find_def(f, step_v)
    if len(sp) != 2 or sp[0] == bi or sp[0] == cond_bi:
        return []
    sd: Inst = f.blocks[sp[0]].insts[sp[1]]
    if sd.op != "const.int" or sd.ival != 1:
        return []
    return [cond_bi, j_slot, acc_slot, list_slot, n_v,
            1 if core[3].op == "bin.xor" else 0, list_vreg]


def vec_g_emit(st: EmitState, f: Func, cond_bi: int, jm: str, am: str, n_op: str,
               lm: str, xor_op: int) -> None:
    tail: str = fresh_label(st, "vecttail")
    vec: str = fresh_label(st, "vectvec")
    a4e: str = fresh_label(st, "vect4e")
    l8: str = fresh_label(st, "vect8")
    exit512: str = fresh_label(st, "vectexit512")
    exit256: str = fresh_label(st, "vectexit256")
    vexit: str = fresh_label(st, "vectexit")
    l4: str = fresh_label(st, "vect4")
    emit(st, "\t# VECT generic loop (PYADAMAS_VECT): SSE2 2-lane map/reduction")
    emit2(st, "movq", jm, "%rax")
    emit2(st, "addq", "$1", "%rax")
    emit(st, "jo " + tail)
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", tail)
    emit2(st, "testq", jm, jm)
    emit1(st, "js", tail)
    emit2(st, "movq", lm, "%rdx")
    emit2(st, "testq", "%rdx", "%rdx")
    emit1(st, "jz", tail)
    emit2(st, "cmpq", "$0", "24(%rdx)")
    emit1(st, "jne", tail)
    emit2(st, "movq", n_op, "%rcx")
    emit2(st, "addq", "$-1", "%rcx")
    emit(st, "jo " + tail)
    emit2(st, "movq", "0(%rdx)", "%rax")
    emit2(st, "cmpq", "%rcx", "%rax")
    emit1(st, "jle", tail)
    emit2(st, "movq", "16(%rdx)", "%rdi")
    emit2(st, "movq", am, "%xmm7")
    # AVX-512 8-lane
    emit(st, "\t# VECT AVX512 8-lane: int list reduction, 运行时派发 pa_cpu_avx512")
    emit2(st, "cmpl", "$0", "pa_cpu_avx512(%rip)")
    emit1(st, "je", a4e)
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", a4e)
    emit2(st, "movq", jm, "%rax")
    emit2(st, "addq", "$7", "%rax")
    emit(st, "jo " + tail)
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", a4e)
    emit(st, "\tvpxor %ymm2, %ymm2, %ymm2")
    emit(st, "\tvinserti128 $1, %xmm2, %ymm7, %ymm7")
    emit(st, "\tvinserti64x4 $1, %ymm2, %zmm7, %zmm7")
    emit(st, l8 + ":")
    emit2(st, "vmovupd", "0(%rdi," + jm + ",8)", "%zmm3")
    if xor_op == 1:
        emit(st, "\tvpxorq %zmm3, %zmm7, %zmm7")
    else:
        emit(st, "\tvpaddq %zmm3, %zmm7, %zmm7")
    emit2(st, "addq", "$8", jm)
    emit2(st, "movq", jm, "%rax")
    emit2(st, "addq", "$7", "%rax")
    emit(st, "jo " + exit512)
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l8)
    emit(st, exit512 + ":")
    emit(st, "\tvextracti64x4 $1, %zmm7, %ymm2")
    if xor_op == 1:
        emit(st, "\tvpxor %ymm2, %ymm7, %ymm7")
    else:
        emit(st, "\tvpaddq %ymm2, %ymm7, %ymm7")
    emit(st, "\tvextracti128 $1, %ymm7, %xmm2")
    if xor_op == 1:
        emit(st, "\tvpxor %xmm2, %xmm7, %xmm7")
    else:
        emit(st, "\tvpaddq %xmm2, %xmm7, %xmm7")
    emit(st, "\tvzeroupper")
    emit1(st, "jmp", vexit)
    # AVX2 4-lane
    emit(st, a4e + ":")
    emit(st, "\t# VECT AVX2 4-lane: int list reduction, 运行时派发 pa_cpu_avx2")
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", vec)
    emit2(st, "movq", jm, "%rax")
    emit2(st, "addq", "$3", "%rax")
    emit(st, "jo " + tail)
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jge", vec)
    emit(st, "\tvpxor %xmm2, %xmm2, %xmm2")
    emit(st, "\tvinserti128 $1, %xmm2, %ymm7, %ymm7")
    emit(st, l4 + ":")
    emit2(st, "vmovupd", "0(%rdi," + jm + ",8)", "%ymm3")
    if xor_op == 1:
        emit(st, "\tvpxor %ymm3, %ymm7, %ymm7")
    else:
        emit(st, "\tvpaddq %ymm3, %ymm7, %ymm7")
    emit2(st, "addq", "$4", jm)
    emit2(st, "movq", jm, "%rax")
    emit2(st, "addq", "$3", "%rax")
    emit(st, "jo " + exit256)
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", l4)
    emit(st, exit256 + ":")
    emit(st, "\tvextracti128 $1, %ymm7, %xmm2")
    if xor_op == 1:
        emit(st, "\tvpxor %xmm2, %xmm7, %xmm7")
    else:
        emit(st, "\tvpaddq %xmm2, %xmm7, %xmm7")
    emit(st, "\tvzeroupper")
    emit1(st, "jmp", vexit)
    # SSE2 2-lane
    emit(st, vec + ":")
    emit2(st, "movupd", "0(%rdi," + jm + ",8)", "%xmm3")
    if xor_op == 1:
        emit2(st, "pxor", "%xmm3", "%xmm7")
    else:
        emit2(st, "paddq", "%xmm3", "%xmm7")
    emit2(st, "addq", "$2", jm)
    emit2(st, "movq", jm, "%rax")
    emit2(st, "addq", "$1", "%rax")
    emit(st, "jo " + vexit)
    emit2(st, "cmpq", n_op, "%rax")
    emit1(st, "jl", vec)
    emit(st, vexit + ":")
    emit2(st, "movhlps", "%xmm7", "%xmm2")
    if xor_op == 1:
        emit2(st, "pxor", "%xmm2", "%xmm7")
    else:
        emit2(st, "paddq", "%xmm2", "%xmm7")
    emit2(st, "movq", "%xmm7", "%rax")
    emit2(st, "movq", "%rax", am)
    emit1(st, "jmp", block_label(f.idx, cond_bi))
    emit(st, tail + ":")


def vec_g_mop_unsafe(op: str, jm: str, am: str) -> int:
    if len(op) == 0:
        return 1
    if op[0] == "$":
        return 0
    if op[0] == "%":
        if op.startswith("%xmm") or op.startswith("%ymm") or op.startswith("%zmm"):
            return 1
        if vec_scratch_unsafe(op) != 0:
            return 1
        if op == "%rsp":
            return 1
        if op == jm or op == am:
            return 1
        return 0
    if (op.find("%rax") >= 0 or op.find("%rcx") >= 0 or op.find("%rdx") >= 0 or
            op.find("%rdi") >= 0 or op.find("%rsi") >= 0):
        return 1
    if len(jm) != 0 and op.find(jm) >= 0:
        return 1
    if len(am) != 0 and op.find(am) >= 0:
        return 1
    return 0


def o2_vec_try_g(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> bool:
    if m.plan.target != "x86_64-sysv":
        return False
    if m.plan.opt2 != 1 or m.plan.abi.win64 != 0 or st.abi.win64 != 0:
        return False
    if m.plan.linear_ra != 1:
        return False
    if not vec_c_func_gate_ok(m, f):
        return False
    if f.fp_reserved != 0:
        return False
    sh: list[int] = vec_g_shape(f, b, bi)
    if len(sh) == 0:
        return False
    vi: int = 0
    while vi < len(f.o2_vreg_reg):
        rg: str = f.o2_vreg_reg[vi]
        if (rg == "%rax" or rg == "%rcx" or rg == "%rdx" or rg == "%rdi" or
                rg == "%xmm2" or rg == "%xmm3" or rg == "%xmm7"):
            return False
        vi += 1
    pi: int = 0
    while pi < len(f.pin_entry):
        if f.pin_entry[pi] != "":
            return False
        pi += 1
    cond_bi: int = sh[0]
    j_slot: int = sh[1]
    acc_slot: int = sh[2]
    list_slot: int = sh[3]
    n_v: int = sh[4]
    xor_op: int = sh[5]
    list_vreg: int = sh[6]
    jm: str = slot_mop(f, j_slot)
    am: str = slot_mop(f, acc_slot)
    if list_slot >= 0:
        lm = slot_mop(f, list_slot)
    else:
        lm = src_mop(f, st, list_vreg)
    if len(jm) == 0 or jm[0] != "%" or len(am) == 0 or am[0] != "%":
        return False
    if (vec_scratch_unsafe(jm) != 0 or vec_scratch_unsafe(am) != 0 or
            jm == "%rsp" or am == "%rsp" or jm == "%rip" or am == "%rip" or jm == am):
        return False
    if (jm.startswith("%xmm") or jm.startswith("%ymm") or jm.startswith("%zmm") or
            am.startswith("%xmm") or am.startswith("%ymm") or am.startswith("%zmm")):
        return False
    if len(lm) == 0 or lm[0] == "$":
        return False
    if vec_g_mop_unsafe(lm, jm, am) != 0:
        return False
    n_op: str = src_mop(f, st, n_v)
    if len(n_op) == 0 or vec_g_mop_unsafe(n_op, jm, am) != 0:
        return False
    if n_op[0] == "%" and lm[0] == "%" and n_op == lm:
        return False
    if lm[0] == "%" and n_op[0] != "%" and n_op[0] != "$" and n_op.find(lm) >= 0:
        return False
    vec_g_emit(st, f, cond_bi, jm, am, n_op, lm, xor_op)
    return True
