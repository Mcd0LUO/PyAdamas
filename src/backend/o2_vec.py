# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def vec_find_def(f: Func, v: int) -> list[int]:
    # Unique vreg definition [block, inst_idx]; [] if missing or non-unique.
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


def vec_block_stores_slot(f: Func, bi: int, slot: int) -> bool:
    # True if the block contains a store.slot to the given named slot.
    insts: list[Inst] = f.blocks[bi].insts
    for item in insts:
        if item.op == "store.slot" and item.sidx == slot:
            return True
    return False


def vec_func_slot_addressed(f: Func, slot: int) -> bool:
    # True if the function takes the address of the slot (cached per final block graph).
    if not f.slot_addressed_ready:
        for blk in f.blocks:
            for item in blk.insts:
                if item.op == "slot.addr":
                    f.slot_addressed.add(item.sidx)
        f.slot_addressed_ready = True
    return slot in f.slot_addressed


def vec_func_has_eh(f: Func) -> int:
    # Skip functions containing zero-cost EH regions.
    if f.vec_eh >= 0:
        return f.vec_eh
    b: int = 0
    while b < len(f.blocks):
        insts: list[Inst] = f.blocks[b].insts
        i: int = 0
        while i < len(insts):
            op: str = insts[i].op
            if op in ("eh.begin", "eh.end", "eh.landing.pad"):
                f.vec_eh = 1
                return 1
            i += 1
        b += 1
    f.vec_eh = 0
    return 0


def vec_scratch_unsafe(o: str) -> int:
    # Reject if n resides in a loop scratch register (%rax/%rcx/%rdx/%rsi/%rdi, xmm0-7).
    if len(o) == 0 or o[0] != "%":
        return 0
    if o in ("%rax", "%rcx", "%rdx", "%rsi", "%rdi"):
        return 1
    i: int = 0
    while i < 8:
        if o == "%xmm" + str(i):
            return 1
        i += 1
    return 0


def vec_emit_a(st: EmitState, f: Func, cond_bi: int, jm: str, am: str, n_op: str,
               inv_kind: int, inv_val: int, inv_mop: str) -> None:
    # Template A emission; preserve fresh_label order (tail/vec/4e/8/exit512/exit/4/4u/fold).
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
    # Setup: broadcast invariant and load int acc into low lane.
    if inv_kind == 0:
        emit2(st, "movq", "$" + str(inv_val), "%rax")
        emit2(st, "movq", "%rax", "%xmm0")
    else:
        emit2(st, "movq", inv_mop, "%xmm0")
    emit2(st, "movlhps", "%xmm0", "%xmm0")
    emit2(st, "movq", am, "%xmm7")
    # AVX-512 8-lane (runtime pa_cpu_avx512 dispatch; fallback to 4e).
    emit(st, "\t# VECT AVX512 8-lane: int map/reduction, runtime dispatch pa_cpu_avx512")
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
    # AVX2 4-lane (unroll4 reduction; fallback to SSE2 2-lane).
    emit(st, l4e + ":")
    emit(st, "\t# VECT AVX2 4-lane: int map/reduction, runtime dispatch pa_cpu_avx2")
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
    # SSE2 2-lane loop and shared exit.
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


# Template C: induction variable materialization + power-of-two shift division + int reduction.
# While body has 9 insts; cond has 3 insts (load j / cmp.lt j, n / branch).
#   load.slot(acc) / load.slot(j) / bin.floordiv(j, 2^m) / bin.add(acc, div) /
#   store.slot(acc) / load.slot(j) / bin.add(j,1) / store.slot(j) / jump(cond),
# No AVX-512 path when j is materialized; dispatch AVX2 directly and fall back to SSE2.

def vec_c_func_gate_ok_core(m: Module, f: Func) -> bool:
    # Same function-level gating as template A.
    if f.is_gen != 0 or f.is_gen_wrapper != 0:
        return False
    if m.tags_on == 1 or m.types.tagged == 1:
        return False
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf != 0:
        return False
    return vec_func_has_eh(f) == 0


def vec_c_func_gate_ok(m: Module, f: Func) -> bool:
    if m.plan.abi.win64 == 1:
        return False
    return vec_c_func_gate_ok_core(m, f)


def vec_c_pow2_shift(f: Func, v: int) -> int:
    # Narrow power-of-two divisor check: unique const.int 2^m (1 < 2^m <= 2^62) -> m.
    p: list[int] = vec_find_def(f, v)
    if not p:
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


def o2_vec_try_c(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> bool:
    # Return 1 if vector prologue and tail label were emitted, else 0.
    if not vec_c_func_gate_ok(m, f):
        return False
    ins: list[Inst] = b.insts
    if len(ins) != 9:
        return False
    if ins[0].op != "load.slot" or ins[1].op != "load.slot":
        return False
    if ins[2].op != "bin.floordiv" or ins[3].op != "bin.add":
        return False
    if ins[4].op != "store.slot" or ins[5].op != "load.slot":
        return False
    if ins[6].op != "bin.add" or ins[7].op != "store.slot" or ins[8].op != "jump":
        return False
    if len(ins[2].uses) != 2 or len(ins[3].uses) != 2 or len(ins[6].uses) != 2:
        return False
    if len(ins[4].uses) != 1 or len(ins[7].uses) != 1:
        return False
    acc_slot: int = ins[0].sidx
    j_slot: int = ins[1].sidx
    if acc_slot == j_slot:
        return False
    if ins[5].sidx != j_slot or ins[7].sidx != j_slot:
        return False
    if acc_slot < 0 or acc_slot >= f.n_named or j_slot < 0 or j_slot >= f.n_named:
        return False
    if f.slot_ty[acc_slot] != "int" or f.slot_ty[j_slot] != "int":
        return False
    # Division: dividend loads j; divisor is unique const.int 2^m (m >= 1).
    if ins[2].uses[0] != ins[1].dst:
        return False
    sh: int = vec_c_pow2_shift(f, ins[2].uses[1])
    if sh < 1:
        return False
    # Reduction: acc += div (acc on either side).
    if ins[3].uses[0] == ins[0].dst:
        if ins[3].uses[1] != ins[2].dst:
            return False
    elif ins[3].uses[1] == ins[0].dst:
        if ins[3].uses[0] != ins[2].dst:
            return False
    else:
        return False
    if ins[4].uses[0] != ins[3].dst or ins[4].sidx != acc_slot:
        return False
    # While loop j increment: load j / add 1 / store j.
    if ins[6].uses[0] != ins[5].dst or ins[7].uses[0] != ins[6].dst:
        return False
    sp: list[int] = vec_find_def(f, ins[6].uses[1])
    if not sp:
        return False
    if f.blocks[sp[0]].insts[sp[1]].op != "const.int":
        return False
    if f.blocks[sp[0]].insts[sp[1]].ival != 1:
        return False
    cond_bi: int = ins[8].tgt
    if cond_bi < 0 or cond_bi >= len(f.blocks) or cond_bi == bi:
        return False
    cins: list[Inst] = f.blocks[cond_bi].insts
    if len(cins) != 3:
        return False
    if cins[0].op != "load.slot" or cins[0].sidx != j_slot:
        return False
    if cins[1].op != "cmp.lt" or len(cins[1].uses) != 2:
        return False
    if cins[1].uses[0] != cins[0].dst:
        return False
    if cins[2].op != "branch" or len(cins[2].uses) != 1:
        return False
    if cins[2].uses[0] != cins[1].dst or cins[2].tgt != bi:
        return False
    # Require j to have a register home.
    jm: str = slot_mop(f, j_slot)
    if len(jm) == 0 or jm[0] != "%" or jm == "%rax":
        return False
    am: str = slot_mop(f, acc_slot)
    if not am:
        return False
    if vec_func_slot_addressed(f, j_slot):
        return False
    if vec_func_slot_addressed(f, acc_slot):
        return False
    # n must have a unique def outside the loop; load.slot source must not be written inside.
    n_v: int = cins[1].uses[1]
    np2: list[int] = vec_find_def(f, n_v)
    if not np2:
        return False
    if np2[0] == bi or np2[0] == cond_bi:
        return False
    nd: Inst = f.blocks[np2[0]].insts[np2[1]]
    if nd.op == "load.slot":
        if vec_block_stores_slot(f, bi, nd.sidx):
            return False
        if vec_block_stores_slot(f, cond_bi, nd.sidx):
            return False
    n_op: str = src_mop(f, st, n_v)
    if vec_scratch_unsafe(n_op) != 0:
        return False
    vec_c_emit(st, f, cond_bi, jm, am, n_op, sh)
    return True


def vec_c_emit(st: EmitState, f: Func, cond_bi: int, jm: str, am: str, n_op: str,
               sh: int) -> None:
    # Template C emission; preserve fresh_label order (tail/vec/4e/exit/4).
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
    # AVX2 4-lane (no AVX-512 segment when induction var j is materialized).
    emit(st, "\t# VECT AVX2 4-lane: int map/reduction, runtime dispatch pa_cpu_avx2")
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
    # SSE2 2-lane: materialize jvec, sign-adjusted arithmetic shift right, paddq, horizontal sum.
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

# Template B: in-place list map (kind/len/affine/alias guards + int multiply).
# While body has 9 insts; cond has 3 insts. Two distinct list keys require an alias guard.
#   load.slot(j) / index.get(A[j]) / bin.mul(load, inv) / load.slot(j) /
#   index.set(B[j] = mul) / load.slot(j) / bin.add(j,1) / store.slot(j) / jump(cond),
#   SEQ1=xmm0 / SEQ2=xmm1 (has_int_mul), inv=xmm2 (take()), Load/Mul dst=xmm3,

def vec_key_less(a: int, b: int) -> bool:
    # Byte-order comparison for list keys ("v" + decimal vreg).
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
            return True
        if cb < ca:
            return False
        i += 1
    return len(sa) < len(sb)


def vec_b_global_src(f: Func, v: int, bi: int, cond_bi: int) -> str:
    # Return register home for cross-block load.global, else "".
    if v < 0 or v >= f.nv:
        return ""
    p: list[int] = vec_find_def(f, v)
    if not p:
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


def o2_vec_try_b(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> bool:
    # Return 1 if vector prologue and tail label were emitted, else 0.
    if not vec_c_func_gate_ok(m, f):
        return False
    ins: list[Inst] = b.insts
    if len(ins) != 9:
        return False
    if ins[0].op != "load.slot" or ins[1].op != "index.get":
        return False
    if ins[2].op != "bin.mul" or ins[3].op != "load.slot":
        return False
    if ins[4].op != "index.set" or ins[5].op != "load.slot":
        return False
    if ins[6].op != "bin.add" or ins[7].op != "store.slot" or ins[8].op != "jump":
        return False
    if len(ins[1].uses) != 2 or len(ins[2].uses) != 2:
        return False
    if len(ins[4].uses) != 3 or len(ins[6].uses) != 2 or len(ins[7].uses) != 1:
        return False
    j_slot: int = ins[0].sidx
    if j_slot < 0 or j_slot >= f.n_named:
        return False
    if ins[3].sidx != j_slot or ins[5].sidx != j_slot or ins[7].sidx != j_slot:
        return False
    if f.slot_ty[j_slot] != "int":
        return False
    # Load: index.get A[j] with j as index.
    if ins[1].uses[1] != ins[0].dst:
        return False
    list_a: int = ins[1].uses[0]
    # Multiply: loaded value by loop invariant.
    inv_v: int = -1
    if ins[2].uses[0] == ins[1].dst:
        inv_v = ins[2].uses[1]
    elif ins[2].uses[1] == ins[1].dst:
        inv_v = ins[2].uses[0]
    else:
        return False
    # Store: index.set B[j] = mul (distinct list keys).
    list_b: int = ins[4].uses[0]
    if ins[4].uses[1] != ins[3].dst or ins[4].uses[2] != ins[2].dst:
        return False
    if list_a == list_b:
        return False
    # j increment (3 insts).
    if ins[6].uses[0] != ins[5].dst or ins[7].uses[0] != ins[6].dst:
        return False
    sp: list[int] = vec_find_def(f, ins[6].uses[1])
    if not sp:
        return False
    if f.blocks[sp[0]].insts[sp[1]].op != "const.int":
        return False
    if f.blocks[sp[0]].insts[sp[1]].ival != 1:
        return False
    cond_bi: int = ins[8].tgt
    if cond_bi < 0 or cond_bi >= len(f.blocks) or cond_bi == bi:
        return False
    cins: list[Inst] = f.blocks[cond_bi].insts
    if len(cins) != 3:
        return False
    if cins[0].op != "load.slot" or cins[0].sidx != j_slot:
        return False
    if cins[1].op != "cmp.lt" or len(cins[1].uses) != 2:
        return False
    if cins[1].uses[0] != cins[0].dst:
        return False
    if cins[2].op != "branch" or len(cins[2].uses) != 1:
        return False
    if cins[2].uses[0] != cins[1].dst or cins[2].tgt != bi:
        return False
    # Require j to have a register home.
    jm: str = slot_mop(f, j_slot)
    if len(jm) == 0 or jm[0] != "%" or jm == "%rax":
        return False
    if vec_func_slot_addressed(f, j_slot):
        return False
    # Require int element type.
    if list_a < 0 or list_a >= len(f.vtypes) or list_b < 0 or list_b >= len(f.vtypes):
        return False
    if f.vtypes[list_a] != "list[int]" or f.vtypes[list_b] != "list[int]":
        return False
    src_a: str = vec_b_global_src(f, list_a, bi, cond_bi)
    if not src_a:
        return False
    src_b: str = vec_b_global_src(f, list_b, bi, cond_bi)
    if not src_b:
        return False
    # Invariant: unique const.int defined outside the loop.
    ip: list[int] = vec_find_def(f, inv_v)
    if not ip:
        return False
    idf: Inst = f.blocks[ip[0]].insts[ip[1]]
    if idf.op != "const.int":
        return False
    # n defined outside loop; load.slot source unmodified inside.
    n_v: int = cins[1].uses[1]
    np2: list[int] = vec_find_def(f, n_v)
    if not np2:
        return False
    if np2[0] == bi or np2[0] == cond_bi:
        return False
    nd: Inst = f.blocks[np2[0]].insts[np2[1]]
    if nd.op == "load.slot":
        if vec_block_stores_slot(f, bi, nd.sidx):
            return False
        if vec_block_stores_slot(f, cond_bi, nd.sidx):
            return False
    n_op: str = src_mop(f, st, n_v)
    if vec_scratch_unsafe(n_op) != 0:
        return False
    # Lists ordered by byte order of keys; bases ordered by first access (read list first).
    s0: str = src_a
    s1: str = src_b
    ka: int = list_a
    kb: int = list_b
    if vec_key_less(kb, ka):
        s0 = src_b
        s1 = src_a
    vec_b_emit(st, f, cond_bi, jm, n_op, s0, s1, src_a, src_b, idf.ival)
    return True


def vec_b_emit(st: EmitState, f: Func, cond_bi: int, jm: str, n_op: str,
               s0: str, s1: str, sa: str, sb: str, inv_val: int) -> None:
    # s0/s1: sorted list operands (kind/alias guards); sa/sb: read/write lists (base/affine guards).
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
    # Verify elem_kind == 0 (non-heap 8-byte elements) on entry.
    emit2(st, "movq", s0, "%rax")
    emit2(st, "cmpq", "$0", "24(%rax)")
    emit1(st, "jne", tail)
    emit2(st, "movq", s1, "%rax")
    emit2(st, "cmpq", "$0", "24(%rax)")
    emit1(st, "jne", tail)
    # Bounds guard: 0 <= coef*(n-1)+off < len (coef=1, off=0).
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
    # Keep data pointers resident in %rdi (read) and %rdx (write).
    emit2(st, "movq", sa, "%rax")
    emit2(st, "movq", "16(%rax)", "%rdi")
    emit2(st, "movq", sb, "%rax")
    emit2(st, "movq", "16(%rax)", "%rdx")
    # Alias guard: fall back to scalar if both list objects match.
    emit2(st, "movq", s0, "%rax")
    emit2(st, "cmpq", s1, "%rax")
    emit1(st, "je", tail)
    # Broadcast invariant integer.
    emit2(st, "movq", "$" + im, "%rax")
    emit2(st, "movq", "%rax", "%xmm2")
    emit2(st, "movlhps", "%xmm2", "%xmm2")
    # AVX-512 8-lane (runtime pa_cpu_avx512 dispatch; fallback to 4e).
    emit(st, "\t# VECT AVX512 8-lane: int map/reduction, runtime dispatch pa_cpu_avx512")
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
    # AVX2 4-lane (fallback to SSE2 2-lane).
    emit(st, a4e + ":")
    emit(st, "\t# VECT AVX2 4-lane: int map/reduction, runtime dispatch pa_cpu_avx2")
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
    # SSE2 2-lane loop and shared exit.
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

# Template D: enumerate sequence (jvec + list load + int multiply + int reduction).
# While body has 14 insts; cond has 3 insts; t1/t2 are single-write loop-local temporaries.
#   load.slot j / index.get A[j] / store.slot(t1=j) / store.slot(t2=val) /
#   load.slot acc / load.slot t1 / load.slot t2 / bin.mul(t1,t2) /
#   bin.add(acc,mul) / store.slot(acc) / load.slot j / bin.add(j,1) /
#   store.slot(j) / jump(cond).
# No AVX-512 segment when j is materialized (4e label index is still consumed).
#   SEQ1=xmm0 / SEQ2=xmm1 / IACC=xmm7 (take(kXmm7)) / HSCR=xmm2 (take()) /

def vec_d_slot_scan(f: Func, slot: int, bi: int, cond_bi: int) -> list[int]:
    # [stores_in_loop, loads_in_loop, loads_outside_loop, store_pos, first_load_pos]
    out: list[int] = [0, 0, 0, -1, -1]
    b: int = 0
    while b < len(f.blocks):
        insts: list[Inst] = f.blocks[b].insts
        inloop: bool = False
        if b == bi or b == cond_bi:
            inloop = True
        i: int = 0
        while i < len(insts):
            in_: Inst = insts[i]
            if in_.op == "store.slot" and in_.sidx == slot:
                if inloop:
                    out[0] += 1
                    if b == bi:
                        out[3] = i
            if in_.op == "load.slot" and in_.sidx == slot:
                if inloop:
                    out[1] += 1
                    if out[4] < 0:
                        out[4] = i
                else:
                    out[2] += 1
            i += 1
        b += 1
    return out


def vec_d_prov_load(st: EmitState, lobj: str, lkind: int, prov: list[str]) -> str:
    # Cache one memory operand in %r10; register operands reload via %rax.
    if lkind == 0:
        if len(prov[0]) != 0:
            return prov[0]
        emit2(st, "movq", lobj, "%r10")
        prov[0] = "%r10"
        return "%r10"
    emit2(st, "movq", lobj, "%rax")
    return "%rax"


def o2_vec_try_d(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> bool:
    # Return 1 if vector prologue and tail label were emitted, else 0.
    if not vec_c_func_gate_ok(m, f):
        return False
    ins: list[Inst] = b.insts
    if len(ins) != 14:
        return False
    if ins[0].op != "load.slot" or ins[1].op != "index.get":
        return False
    if ins[2].op != "store.slot" or ins[3].op != "store.slot":
        return False
    if ins[4].op != "load.slot" or ins[5].op != "load.slot" or ins[6].op != "load.slot":
        return False
    if ins[7].op != "bin.mul" or ins[8].op != "bin.add":
        return False
    if ins[9].op != "store.slot" or ins[10].op != "load.slot":
        return False
    if ins[11].op != "bin.add" or ins[12].op != "store.slot" or ins[13].op != "jump":
        return False
    if len(ins[1].uses) != 2 or len(ins[7].uses) != 2 or len(ins[8].uses) != 2:
        return False
    if len(ins[11].uses) != 2:
        return False
    if len(ins[2].uses) != 1 or len(ins[3].uses) != 1 or len(ins[9].uses) != 1:
        return False
    if len(ins[12].uses) != 1:
        return False
    j_slot: int = ins[0].sidx
    t1: int = ins[2].sidx
    t2: int = ins[3].sidx
    acc_slot: int = ins[4].sidx
    if j_slot < 0 or t1 < 0 or t2 < 0 or acc_slot < 0:
        return False
    if j_slot >= f.n_named or t1 >= f.n_named or t2 >= f.n_named or acc_slot >= f.n_named:
        return False
    if j_slot == t1 or j_slot == t2 or t1 == t2:
        return False
    if acc_slot == j_slot or acc_slot == t1 or acc_slot == t2:
        return False
    # index.get A[j] indexed by first j load; match store.slot value chain.
    if ins[1].uses[1] != ins[0].dst:
        return False
    if ins[2].uses[0] != ins[0].dst:
        return False
    if ins[3].uses[0] != ins[1].dst:
        return False
    if ins[5].sidx != t1 or ins[6].sidx != t2:
        return False
    if ins[9].sidx != acc_slot or ins[10].sidx != j_slot or ins[12].sidx != j_slot:
        return False
    # mul = t1 * t2; acc += mul.
    if ins[7].uses[0] != ins[5].dst or ins[7].uses[1] != ins[6].dst:
        return False
    if ins[8].uses[0] != ins[4].dst or ins[8].uses[1] != ins[7].dst:
        return False
    if ins[9].uses[0] != ins[8].dst:
        return False
    # While loop j increment: load j / add 1 / store j.
    if ins[11].uses[0] != ins[10].dst:
        return False
    sp: list[int] = vec_find_def(f, ins[11].uses[1])
    if not sp:
        return False
    if f.blocks[sp[0]].insts[sp[1]].op != "const.int":
        return False
    if f.blocks[sp[0]].insts[sp[1]].ival != 1:
        return False
    # Require all slots to be int.
    if f.slot_ty[j_slot] != "int" or f.slot_ty[acc_slot] != "int":
        return False
    if f.slot_ty[t1] != "int" or f.slot_ty[t2] != "int":
        return False
    cond_bi: int = ins[13].tgt
    if cond_bi < 0 or cond_bi >= len(f.blocks) or cond_bi == bi:
        return False
    cins: list[Inst] = f.blocks[cond_bi].insts
    if len(cins) != 3:
        return False
    if cins[0].op != "load.slot" or cins[0].sidx != j_slot:
        return False
    if cins[1].op != "cmp.lt" or len(cins[1].uses) != 2:
        return False
    if cins[1].uses[0] != cins[0].dst:
        return False
    if cins[2].op != "branch" or len(cins[2].uses) != 1:
        return False
    if cins[2].uses[0] != cins[1].dst or cins[2].tgt != bi:
        return False
    # Require j and acc to have register homes.
    jm: str = slot_mop(f, j_slot)
    if len(jm) == 0 or jm[0] != "%" or jm == "%rax":
        return False
    am: str = slot_mop(f, acc_slot)
    if len(am) == 0 or am[0] != "%":
        return False
    if vec_func_slot_addressed(f, j_slot):
        return False
    if vec_func_slot_addressed(f, acc_slot):
        return False
    if vec_func_slot_addressed(f, t1) or vec_func_slot_addressed(f, t2):
        return False
    # Slot usage constraints (single write in loop, read after write, dead outside).
    sc: list[int] = vec_d_slot_scan(f, j_slot, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 12:
        return False
    sc = vec_d_slot_scan(f, t1, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 2 or sc[1] != 1 or sc[4] != 5 or sc[2] != 0:
        return False
    sc = vec_d_slot_scan(f, t2, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 3 or sc[1] != 1 or sc[4] != 6 or sc[2] != 0:
        return False
    sc = vec_d_slot_scan(f, acc_slot, bi, cond_bi)
    if sc[0] != 1 or sc[3] != 9 or sc[1] != 1 or sc[4] != 4:
        return False
    # Iterable must be list[int] defined outside the loop in a non-scratch home.
    list_a: int = ins[1].uses[0]
    if list_a < 0 or list_a >= len(f.vtypes):
        return False
    if f.vtypes[list_a] != "list[int]":
        return False
    lp: list[int] = vec_find_def(f, list_a)
    if not lp:
        return False
    if lp[0] == bi or lp[0] == cond_bi:
        return False
    lobj: str = src_mop(f, st, list_a)
    if not lobj:
        return False
    lkind: int = 1
    if is_mem(lobj):
        lkind = 0
    if vec_scratch_unsafe(lobj) != 0:
        return False
    # n defined outside loop; load.slot source unmodified inside.
    n_v: int = cins[1].uses[1]
    np2: list[int] = vec_find_def(f, n_v)
    if not np2:
        return False
    if np2[0] == bi or np2[0] == cond_bi:
        return False
    nd: Inst = f.blocks[np2[0]].insts[np2[1]]
    if nd.op == "load.slot":
        if vec_block_stores_slot(f, bi, nd.sidx):
            return False
        if vec_block_stores_slot(f, cond_bi, nd.sidx):
            return False
    n_op: str = src_mop(f, st, n_v)
    if vec_scratch_unsafe(n_op) != 0:
        return False
    vec_d_emit(st, f, cond_bi, jm, am, n_op, lobj, lkind)
    return True


def vec_d_emit(st: EmitState, f: Func, cond_bi: int, jm: str, am: str, n_op: str,
               lobj: str, lkind: int) -> None:
    # Template D emission; preserve fresh_label order (tail/vec/4e/exit/4).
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
    # Verify elem_kind == 0 (non-heap 8-byte elements).
    orr: str = vec_d_prov_load(st, lobj, lkind, prov)
    emit2(st, "cmpq", "$0", "24(" + orr + ")")
    emit1(st, "jne", tail)
    # Bounds guard: 0 <= coef*(n-1)+off < len (coef=1, off=0).
    emit2(st, "movq", n_op, "%rcx")
    emit2(st, "addq", "$-1", "%rcx")
    emit(st, "jo " + tail)
    orr = vec_d_prov_load(st, lobj, lkind, prov)
    emit2(st, "movq", "0(" + orr + ")", "%rdx")
    emit2(st, "cmpq", "%rcx", "%rdx")
    emit1(st, "jle", tail)
    # Keep data pointer resident in %rdi.
    orr = vec_d_prov_load(st, lobj, lkind, prov)
    emit2(st, "movq", "16(" + orr + ")", "%rdi")
    # Load current reduction acc into low lane (zero high lane).
    emit2(st, "movq", am, "%xmm7")
    # AVX2 4-lane (no AVX-512 segment when j is materialized).
    emit(st, "\t# VECT AVX2 4-lane: int map/reduction, runtime dispatch pa_cpu_avx2")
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
    # SSE2 2-lane: jvec + full i64 multiply + paddq reduction + horizontal sum.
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
