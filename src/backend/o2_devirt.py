# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_devirt.py —— M4 新增段（虚调用去虚拟化 devirt）。
# 复刻 stage0 cpp-final:src/backend/vcall_inline.cpp 的 gen_guarded_vcall 在 -O2（INLINE_OPT
# 默认开）下的两类发射形态：
#   ① 叶子整数方法内联（int_leaf：const / 单字段 / 两字段 add·sub·mul）；
#   ② INLINE_OPT P2 守卫直调（monomorphic/dimorphic ≤32 指令 ≤4 块的小方法）。
# 守卫比较 vtable 槽里的**实际实现指针**（与 stage0 同一安全论证：指针相同 ⇒
# 慢路径会调到同一入口 ⇒ 快路径与慢路径逐条等价；闭包外/替换类实例必然失配
# → 回退原 vcall）。慢路径与 -O0 的 gen_vcall 发射逐字节相同。
# ASM_OPT2 == 0（-O0/-O1）时本段零调用，产物逐字节不变。
# 顺序契约：asm_o2.py → asm_o2_devirt.py → asm_emit_alu.py（助手在前，asm_func 调用）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# 叶子整数形态码（stage0 vcall_inline.cpp IntLeaf::Kind 同序）。
DV_LEAF_CONST: int = 0
DV_LEAF_FIELD: int = 1
DV_LEAF_ADD: int = 2
DV_LEAF_SUB: int = 3
DV_LEAF_MUL: int = 4


def dv_class_index(m: Module, name: str) -> int:
    # stage0 gen_guarded_vcall 的「按类名在 m_->classes 里找唯一下标」。
    i: int = 0
    while i < len(m.cls_names):
        if m.cls_names[i] == name:
            return i
        i += 1
    return -1


def dv_base_in_mro(m: Module, ci: int, base: int) -> bool:
    # stage0：i == base || base ∈ c.mro（单继承链；pa 的 cls_mro 来自 lower
    # 的 CLASSES base_cid，与 stage0 IRClass::mro 同口径）。
    if ci < 0 or ci >= len(m.cls_mro):
        return False
    mro: list[int] = m.cls_mro[ci]
    return base in mro


def dv_has_eh(f: Func) -> bool:
    # stage0 IRFunction::eh_regions 非空 ⇔ 函数体带零开销 EH 区域标记。
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "eh.begin" or ins.op == "eh.end" or ins.op == "eh.landing.pad":
                return True
    return False


def dv_handler_flag(m: Module, f: Func) -> int:
    # stage0 IRFunction::has_handlers（老 setjmp 异常路径）。
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        return m.handler_flags[f.idx]
    return 0


def dv_field_ok(f: Func, body: list[Inst], i: int, nfields: int) -> list[int]:
    # stage0 int_leaf 的 field lambda：LoadSlot(self) 紧跟 FieldLoad(int, off)。
    # 返回 [] 或 [self_dst, off, load_dst]。判据：off >= 8、8 对齐、off/8 <= n_fields
    # （offset 0 是 vtable，字段下标从 1 起）。
    if i + 1 >= len(body):
        return []
    sl: Inst = body[i]
    if sl.op != "load.slot":
        return []
    if sl.dst < 0:
        return []
    if sl.sidx != f.params[0].slot:
        return []
    ld: Inst = body[i + 1]
    if ld.op != "field.get":
        return []
    if len(ld.uses) < 1 or ld.uses[0] != sl.dst:
        return []
    if ld.dst < 0:
        return []
    if ld.typ != "int":
        return []
    off: int = ld.ival
    if off < 8 or off % 8 != 0:
        return []
    if off // 8 > nfields:
        return []
    return [sl.dst, off, ld.dst]


def dv_int_leaf(m: Module, f: Func, nfields: int) -> list[int]:
    # stage0 vcall_inline.cpp int_leaf：返回 [] 或 [kind, a, b]。
    # 只匹配整块、不跳过任何指令（RC/动态取属性/写入/调用都会拒绝）。
    if f.is_gen == 1:
        return []
    if f.has_env == 1:
        return []
    if dv_handler_flag(m, f) == 1:
        return []
    if dv_has_eh(f):
        return []
    if len(f.params) != 1:
        return []
    if dv_class_index(m, f.params[0].ty) < 0:
        return []
    if f.ret != "int":
        return []
    if len(f.blocks) != 1:
        return []
    body: list[Inst] = f.blocks[0].insts
    if not body:
        return []
    last: Inst = body[len(body) - 1]
    if last.op != "return":
        return []
    result: int = -1
    if len(last.uses) > 0:
        result = last.uses[0]
    if len(body) == 2 and body[0].op == "const.int" and body[0].typ == "int":
        if result >= 0 and result == body[0].dst:
            return [DV_LEAF_CONST, body[0].ival, 0]
        return []
    if len(body) == 3:
        fl: list[int] = dv_field_ok(f, body, 0, nfields)
        if len(fl) > 0 and result == body[1].dst:
            return [DV_LEAF_FIELD, fl[1], 0]
        return []
    if len(body) != 6:
        return []
    f0: list[int] = dv_field_ok(f, body, 0, nfields)
    if not f0:
        return []
    f2: list[int] = dv_field_ok(f, body, 2, nfields)
    if not f2:
        return []
    bn: Inst = body[4]
    if bn.op != "bin.add" and bn.op != "bin.sub" and bn.op != "bin.mul":
        return []
    if bn.typ != "int":
        return []
    if result < 0 or result != bn.dst:
        return []
    if body[1].dst == body[2].dst or body[1].dst == body[3].dst:
        return []
    if len(bn.uses) < 2 or bn.uses[0] != body[1].dst or bn.uses[1] != body[3].dst:
        return []
    if bn.op == "bin.add":
        return [DV_LEAF_ADD, body[1].ival, body[3].ival]
    if bn.op == "bin.sub":
        return [DV_LEAF_SUB, body[1].ival, body[3].ival]
    return [DV_LEAF_MUL, body[1].ival, body[3].ival]


def dv_leaf_candidates(m: Module, base: int, slot: int) -> list[list[int]]:
    # 按 stage0 的类序收集叶子候选；第 5 个候选出现即整点放弃（返回第一项为
    # -1 的哨兵表）。每项 = [cls, fn, kind, a, b]（delta 恒 0：MI thunk 未建模）。
    cands: list[list[int]] = []
    i: int = 0
    while i < len(m.cls_vtables):
        if i == base or dv_base_in_mro(m, i, base):
            vt: list[int] = m.cls_vtables[i]
            if slot < len(vt):
                fn: int = vt[slot]
                if fn >= 0 and fn < len(m.funcs):
                    nf: int = 0
                    if i < len(m.cls_nfields):
                        nf = m.cls_nfields[i]
                    leaf: list[int] = dv_int_leaf(m, m.funcs[fn], nf)
                    if leaf:
                        if len(cands) == 4:
                            return [[-1, -1, 0, 0, 0]]
                        cands.append([i, fn, leaf[0], leaf[1], leaf[2]])
        i += 1
    return cands


def dv_direct_func_ok(m: Module, f: Func, nargs: int) -> bool:
    # stage0 gen_guarded_vcall_direct 的候选函数判据：非生成器/无 env/无 handler/
    # 无 EH 区域、形参数 == 实参数+1、指令数 <= 32、块数 <= 4。
    if f.is_gen == 1:
        return False
    if f.has_env == 1:
        return False
    if dv_handler_flag(m, f) == 1:
        return False
    if dv_has_eh(f):
        return False
    if len(f.params) != nargs + 1:
        return False
    if len(f.blocks) == 0:
        return False
    n: int = 0
    for bb in f.blocks:
        n += len(bb.insts)
    if n > 32 or len(f.blocks) > 4:
        return False
    return True


def dv_emit_leaf(st: EmitState, f: Func, ins: Inst, cands: list[list[int]],
                 self_reg: str, slot: int) -> None:
    # stage0 gen_guarded_vcall 叶子路径的发射段（守卫按「覆盖类数降序、同数按
    # 首现序」稳定排序；同一实现指针只比较一次）。
    move_to(st, self_reg, src_mop(f, st, ins.uses[0]))
    emit(st, "\tmovq (" + self_reg + "), %r11")
    emit(st, "\tmovq " + str(slot * 8) + "(%r11), %r11")
    done: str = fresh_label(st, "vleafdone")
    gfn: list[int] = []
    gcov: list[int] = []
    k: int = 0
    while k < len(cands):
        fn: int = cands[k][1]
        p: int = -1
        j: int = 0
        while j < len(gfn):
            if gfn[j] == fn:
                p = j
            j += 1
        if p < 0:
            gfn.append(fn)
            gcov.append(-1)
        else:
            gcov[p] -= 1
        k += 1
    order: list[int] = []
    k = 0
    while k < len(gfn):
        order.append(k)
        k += 1
    a: int = 1
    while a < len(order):
        b: int = a
        while b > 0:
            if gcov[order[b]] < gcov[order[b - 1]]:
                t: int = order[b]
                order[b] = order[b - 1]
                order[b - 1] = t
                b -= 1
            else:
                b = 0
        a += 1
    tfn: list[int] = []
    tlab: list[str] = []
    tused: list[int] = []
    k = 0
    while k < len(order):
        fn2: int = gfn[order[k]]
        present: bool = False
        j = 0
        while j < len(tfn):
            if tfn[j] == fn2:
                present = True
            j += 1
        if not present:
            lab: str = fresh_label(st, "vleafhit")
            tfn.append(fn2)
            tlab.append(lab)
            tused.append(0)
            emit2(st, "leaq", entry_ref(f.plan, fn2) + "(%rip)", "%r10")
            emit1(st, "cmpq", "%r10, %r11")
            emit1(st, "je", lab)
        k += 1
    gen_vcall(st, f, ins, 0, -1)
    emit1(st, "jmp", done)
    k = 0
    while k < len(cands):
        c: list[int] = cands[k]
        hit: int = -1
        j = 0
        while j < len(tfn):
            if tfn[j] == c[1] and tused[j] == 0:
                hit = j
            j += 1
        if hit >= 0:
            tused[hit] = 1
            emit(st, tlab[hit] + ":")
            if ins.dst < 0 or ins.dst >= len(f.use_count) or f.use_count[ins.dst] == 0:
                pass
            else:
                dv_leaf_value(st, c, self_reg)
                move_to(st, dst_mop(f, st, ins.dst), "%rax")
            emit1(st, "jmp", done)
        k += 1
    emit(st, done + ":")


def dv_emit_direct(st: EmitState, m: Module, f: Func, ins: Inst, base: int,
                   slot: int) -> int:
    # stage0 gen_guarded_vcall_direct：≤2 候选的守卫直调；第 3 个候选出现即
    # 整点放弃（多态热点）。返回 1 = 已发射，0 = 回退原 vcall。
    nargs: int = len(ins.uses) - 1
    if nargs > 2:
        return 0
    cands: list[int] = []
    i: int = 0
    while i < len(m.cls_vtables):
        if i == base or dv_base_in_mro(m, i, base):
            vt: list[int] = m.cls_vtables[i]
            if slot < len(vt):
                fn: int = vt[slot]
                if fn >= 0 and fn < len(m.funcs):
                    if dv_direct_func_ok(m, m.funcs[fn], nargs):
                        if len(cands) == 2:
                            return 0
                        cands.append(fn)
        i += 1
    if not cands:
        return 0
    comment(st, ins.text + " -> guarded direct call")
    self_reg: str = st.abi.arg_int[0]
    move_to(st, self_reg, src_mop(f, st, ins.uses[0]))
    emit(st, "\tmovq (" + self_reg + "), %r11")
    emit(st, "\tmovq " + str(slot * 8) + "(%r11), %r11")
    done: str = fresh_label(st, "vdcallend")
    tfn: list[int] = []
    tlab: list[str] = []
    tused: list[int] = []
    k: int = 0
    while k < len(cands):
        fn2: int = cands[k]
        present: bool = False
        j: int = 0
        while j < len(tfn):
            if tfn[j] == fn2:
                present = True
            j += 1
        if not present:
            lab: str = fresh_label(st, "vdcallhit")
            tfn.append(fn2)
            tlab.append(lab)
            tused.append(0)
            emit2(st, "leaq", entry_ref(m.plan, fn2) + "(%rip)", "%r10")
            emit1(st, "cmpq", "%r10, %r11")
            emit1(st, "je", lab)
        k += 1
    gen_vcall(st, f, ins, 0, -1)
    emit1(st, "jmp", done)
    k = 0
    while k < len(cands):
        hit: int = -1
        j = 0
        while j < len(tfn):
            if tfn[j] == cands[k] and tused[j] == 0:
                hit = j
            j += 1
        if hit >= 0:
            tused[hit] = 1
            emit(st, tlab[hit] + ":")
            gen_vcall(st, f, ins, 0, cands[k])
            emit1(st, "jmp", done)
        k += 1
    emit(st, done + ":")
    return 1


def o2_try_guarded_vcall(st: EmitState, m: Module, f: Func, ins: Inst) -> int:
    # stage0 cpp-final:src/backend/vcall_inline.cpp gen_guarded_vcall 的入口判据 + 路径选择。
    # 返回 1 = 已整条发射（含慢路径），0 = 调用方发原 gen_vcall。
    if m.plan.opt2 == 0:
        return 0
    if ins.ival < 0:
        return 0
    if len(ins.uses) < 1:
        return 0
    a: int = ins.uses[0]
    if a < 0 or a >= len(f.vtypes):
        return 0
    base: int = dv_class_index(m, f.vtypes[a])
    if base < 0:
        return 0
    slot: int = ins.ival
    leaf_ok: bool = False
    if len(ins.uses) == 1 and ins.typ == "int":
        leaf_ok = True
    if leaf_ok:
        cands: list[list[int]] = dv_leaf_candidates(m, base, slot)
        if cands:
            if cands[0][0] < 0:
                return 0
            dv_emit_leaf(st, f, ins, cands, st.abi.arg_int[0], slot)
            return 1
    # 无叶子候选：INLINE_OPT P2 守卫直调（-O2 下 inline_opt 恒开）。
    return dv_emit_direct(st, m, f, ins, base, slot)


def dv_leaf_value(st: EmitState, c: list[int], self_reg: str) -> None:
    kind: int = c[2]
    if kind == DV_LEAF_CONST:
        emit2(st, "movq", "$" + str(c[3]), "%rax")
    else:
        emit2(st, "movq", str(c[3]) + "(" + self_reg + ")", "%rax")
        if kind != DV_LEAF_FIELD:
            mn: str = "addq"
            if kind == DV_LEAF_SUB:
                mn = "subq"
            elif kind == DV_LEAF_MUL:
                mn = "imulq"
            emit2(st, mn, str(c[4]) + "(" + self_reg + ")", "%rax")


# A fold is a unit-stride backedge with two independent scalar updates.
# Each planner still has to account for every instruction before combine.
@dataclass
class FoldPlan:
    cond: int
    cursor: int
    acc: int
    combine: int
    bound: int


def fold_slot_ok(f: Func, slot: int, ty: str) -> int:
    if slot < 0 or slot >= f.n_named or f.slot_ty[slot] != ty:
        return 0
    if f.pin_entry[slot] != "" or vec_func_slot_addressed(f, slot):
        return 0
    return 1 - vec_scratch_unsafe(slot_mop(f, slot))


def fold_external(f: Func, bi: int, p: FoldPlan, v: int, ty: str) -> bool:
    if v < 0 or v >= f.nv or f.vtypes[v] != ty or f.def_count[v] != 1:
        return False
    return f.def_block[v] != bi and f.def_block[v] != p.cond


# Exact-effect loops over unboxed words. Always re-enter the real header
# to reconstruct comparison live-outs. No writes before the final guard.
def word_loop_local(f: Func, rows: list[Inst]) -> bool:
    for x in rows:
        if x.dst >= 0 and (f.def_count[x.dst] != 1 or f.cross_block[x.dst] != 0):
            return False
    return True


def word_loop(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> bool:
    if st.abi.win64 == 1:
        return False
    a: list[Inst] = b.insts
    n: int = len(a)
    if n not in [6, 10] or a[n-1].op != "jump" or a[0].op != "load.slot" or a[0].typ != "int":
        return False
    if (n == 6 and a[1].op != "index.set") or (n == 10 and a[1].op != "index.get"):
        return False
    cond: int = a[n-1].tgt
    h: list[int] = count_header(f, cond)
    if len(h) == 0 or h[2] != bi or h[3] == bi or cond == bi or h[0] != a[0].sidx:
        return False
    if not vec_c_func_gate_ok(m, f) or fold_slot_ok(f, h[0], "int") == 0:
        return False
    if not word_loop_local(f, a) or not word_loop_local(f, f.blocks[cond].insts):
        return False
    j: int = h[0]
    if len(a[1].uses) != (3 if n == 6 else 2) or a[1].uses[1] != a[0].dst:
        return False
    if a[n-4].op != "load.slot" or a[n-4].sidx != j or a[n-4].typ != "int":
        return False
    if a[n-3].op != "bin.add" or a[n-3].typ != "int" or a[n-2].op != "store.slot" or a[n-2].sidx != j:
        return False
    if len(a[n-2].uses) != 1 or a[n-2].uses[0] != a[n-3].dst:
        return False
    step: int = other_operand(a[n-3], a[n-4].dst)
    cursor: str = slot_mop(f, j)
    acc: str = ""
    value: int = -1
    if n == 6:
        value = a[1].uses[2]
    else:
        if a[1].typ != "int" or a[2].op != "cmp.eq" or a[3].op != "load.slot" or a[3].typ != "int":
            return False
        if a[4].op != "bin.add" or a[4].typ != "int" or other_operand(a[4], a[3].dst) != a[2].dst:
            return False
        if a[5].op != "store.slot" or a[5].sidx != a[3].sidx or len(a[5].uses) != 1 or a[5].uses[0] != a[4].dst:
            return False
        if fold_slot_ok(f, a[3].sidx, "int") == 0 or step < 0 or f.cdef_val[step] != 1:
            return False
        acc = slot_mop(f, a[3].sidx)
        if acc == cursor or f.fp_reserved != 0:
            return False
        value = other_operand(a[2], a[1].dst)
    args: list[str] = []
    plan: FoldPlan = FoldPlan(cond, j, -1, -1, h[1])
    for u in [a[1].uses[0], h[1], step, value]:
        if not fold_external(f, bi, plan, u, "list[int]" if len(args) == 0 else "int"):
            return False
        src: str = src_mop(f, st, u)
        if vec_scratch_unsafe(src) == 1 or src == cursor or src == acc or src == "":
            return False
        args.append(src)
    slow: str = fresh_label(st, "word_fallback")
    emit2(st, "movq", cursor, "%rsi")
    emit2(st, "movq", args[1], "%rcx")
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "jge", slow)
    emit2(st, "testq", "%rsi", "%rsi")
    emit1(st, "js", slow)
    emit2(st, "movq", args[0], "%rdi")
    emit2(st, "testq", "%rdi", "%rdi")
    emit1(st, "jz", slow)
    emit2(st, "cmpq", "%rcx", "(%rdi)")
    emit1(st, "jl", slow)
    emit2(st, "cmpq", "$0", "24(%rdi)")
    emit1(st, "jne", slow)
    emit2(st, "movq", "16(%rdi)", "%rdi")
    emit2(st, "movq", args[3], "%rdx")
    if n == 6:
        # (bound-1) + stride bounds the inclusive final cursor update.
        emit2(st, "movq", args[2], "%rax")
        emit2(st, "testq", "%rax", "%rax")
        emit1(st, "jle", slow)
        emit1(st, "decq", "%rcx")
        emit2(st, "addq", "%rax", "%rcx")
        emit1(st, "jo", slow)
        emit2(st, "subq", "%rax", "%rcx")
        fill: str = fresh_label(st, "stride_fill")
        emit(st, fill + ":")
        emit2(st, "movq", "%rdx", "(%rdi,%rsi,8)")
        emit2(st, "addq", "%rax", "%rsi")
        emit2(st, "cmpq", "%rcx", "%rsi")
        emit1(st, "jle", fill)
    else:
        emit_word_matches(st, acc)
    emit2(st, "movq", "%rsi", cursor)
    emit1(st, "jmp", block_label(f.idx, cond))
    emit(st, slow + ":")
    return True


def emit_word_matches(st: EmitState, acc: str) -> None:
    tail: str = fresh_label(st, "match_tail")
    loop: str = fresh_label(st, "match_four")
    done: str = fresh_label(st, "match_done")
    emit2(st, "movq", "%rcx", "%rax")
    emit2(st, "subq", "%rsi", "%rax")
    emit2(st, "cmpq", "$16", "%rax")
    emit1(st, "jb", tail)
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", tail)
    emit(st, "\tvmovq %rdx, %xmm0")
    emit(st, "\tvpbroadcastq %xmm0, %ymm0")
    emit(st, "\tvpxor %ymm1, %ymm1, %ymm1")
    emit(st, loop + ":")
    emit(st, "\tvpcmpeqq (%rdi,%rsi,8), %ymm0, %ymm2")
    emit(st, "\tvpsubq %ymm2, %ymm1, %ymm1")
    emit2(st, "addq", "$4", "%rsi")
    emit2(st, "subq", "$4", "%rax")
    emit2(st, "cmpq", "$4", "%rax")
    emit1(st, "jae", loop)
    emit(st, "\tvextracti128 $1, %ymm1, %xmm2")
    emit(st, "\tvpaddq %xmm1, %xmm2, %xmm1")
    emit(st, "\tvpsrldq $8, %xmm1, %xmm2")
    emit(st, "\tvpaddq %xmm2, %xmm1, %xmm1")
    emit(st, "\tvmovq %xmm1, %rax")
    emit(st, "\tvzeroupper")
    emit2(st, "addq", "%rax", acc)
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "je", done)
    emit(st, tail + ":")
    emit2(st, "xorl", "%eax", "%eax")
    emit2(st, "cmpq", "%rdx", "(%rdi,%rsi,8)")
    emit1(st, "sete", "%al")
    emit2(st, "addq", "%rax", acc)
    emit1(st, "incq", "%rsi")
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "jl", tail)
    emit(st, done + ":")


# The endpoints of an inward swap remain in the first checked interval.
# Match all effects, including the temporary (it may be observed on exit).
def word_load(x: Inst, slot: int, ty: str) -> bool:
    return x.op == "load.slot" and x.sidx == slot and x.typ == ty and x.dst >= 0


def word_store(x: Inst, slot: int, value: int) -> bool:
    return x.op == "store.slot" and x.sidx == slot and len(x.uses) == 1 and x.uses[0] == value


def word_access(a: list[Inst], k: int, s: int, i: int, value: int) -> bool:
    if not word_load(a[k-2], s, "list[int]") or not word_load(a[k-1], i, "int"):
        return False
    x: Inst = a[k]
    if len(x.uses) < 2 or x.uses[0] != a[k-2].dst or x.uses[1] != a[k-1].dst:
        return False
    if value < 0:
        return x.op == "index.get" and len(x.uses) == 2 and x.typ == "int" and x.dst >= 0
    return x.op == "index.set" and len(x.uses) == 3 and x.uses[2] == value


def word_reverse(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> bool:
    if st.abi.win64 == 1:
        return False
    a: list[Inst] = b.insts
    if len(a) != 21 or a[2].op != "index.get" or a[20].op != "jump":
        return False
    cond: int = a[20].tgt
    if cond < 0 or cond >= len(f.blocks) or cond == bi:
        return False
    h: list[Inst] = f.blocks[cond].insts
    if len(h) != 4 or h[2].op != "cmp.lt" or len(h[2].uses) != 2 or h[3].op != "branch":
        return False
    if h[3].tgt != bi or h[3].tgt2 == bi or len(h[3].uses) != 1 or h[3].uses[0] != h[2].dst:
        return False
    left: int = h[0].sidx
    right: int = h[1].sidx
    obj: int = a[0].sidx
    temp: int = a[3].sidx
    if not word_load(h[0], left, "int") or not word_load(h[1], right, "int"):
        return False
    if h[2].uses[0] != h[0].dst or h[2].uses[1] != h[1].dst:
        return False
    if not word_access(a, 2, obj, left, -1) or not word_store(a[3], temp, a[2].dst):
        return False
    if not word_access(a, 6, obj, right, -1) or not word_access(a, 9, obj, left, a[6].dst):
        return False
    if not word_load(a[10], temp, "int") or not word_access(a, 13, obj, right, a[10].dst):
        return False
    if not vec_c_func_gate_ok(m, f) or not word_loop_local(f, h) or not word_loop_local(f, a):
        return False
    for k in [14, 17]:
        slot: int = left if k == 14 else right
        more: Inst = a[k+1]
        name: str = "bin.add" if k == 14 else "bin.sub"
        if not word_load(a[k], slot, "int") or more.op != name or more.typ != "int" or len(more.uses) != 2:
            return False
        one: int = more.uses[1]
        if more.uses[0] != a[k].dst or one < 0 or f.def_count[one] != 1 or f.cdef_val[one] != 1:
            return False
        if not word_store(a[k+2], slot, more.dst):
            return False
    homes: list[str] = []
    for s in [obj, left, right, temp]:
        if fold_slot_ok(f, s, "list[int]" if len(homes) == 0 else "int") == 0 or slot_mop(f, s) in homes:
            return False
        homes.append(slot_mop(f, s))
    slow: str = fresh_label(st, "swap_checked")
    loop: str = fresh_label(st, "swap_words")
    emit2(st, "movq", homes[1], "%rsi")
    emit2(st, "movq", homes[2], "%rcx")
    emit2(st, "testq", "%rsi", "%rsi")
    emit1(st, "js", slow)
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "jge", slow)
    emit2(st, "movq", homes[0], "%rdi")
    emit2(st, "testq", "%rdi", "%rdi")
    emit1(st, "jz", slow)
    emit2(st, "cmpq", "(%rdi)", "%rcx")
    emit1(st, "jge", slow)
    emit2(st, "cmpq", "$0", "24(%rdi)")
    emit1(st, "jne", slow)
    emit2(st, "movq", "16(%rdi)", "%rdi")
    emit(st, loop + ":")
    emit2(st, "movq", "(%rdi,%rsi,8)", "%rax")
    emit2(st, "movq", "(%rdi,%rcx,8)", "%rdx")
    emit2(st, "movq", "%rdx", "(%rdi,%rsi,8)")
    emit2(st, "movq", "%rax", "(%rdi,%rcx,8)")
    emit1(st, "incq", "%rsi")
    emit1(st, "decq", "%rcx")
    emit2(st, "cmpq", "%rcx", "%rsi")
    emit1(st, "jl", loop)
    emit2(st, "movq", "%rax", homes[3])
    emit2(st, "movq", "%rsi", homes[1])
    emit2(st, "movq", "%rcx", homes[2])
    emit1(st, "jmp", block_label(f.idx, cond))
    emit(st, slow + ":")
    return True


def fold_try(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    a: list[Inst] = b.insts
    n: int = len(a)
    if n < 6 or a[n-1].op != "jump" or a[n-2].op != "store.slot" or len(a[n-2].uses) != 1:
        return 0
    cond: int = a[n-1].tgt
    if cond < 0 or cond >= len(f.blocks) or cond == bi:
        return 0
    h: list[Inst] = f.blocks[cond].insts
    size: int = len(h)
    if (size != 3 and size != 4) or h[0].op != "load.slot" or h[0].typ != "int":
        return 0
    test: Inst = h[size-2]
    br: Inst = h[size-1]
    if test.op != "cmp.lt" or len(test.uses) != 2 or test.uses[0] != h[0].dst:
        return 0
    if br.op != "branch" or br.tgt != bi or br.tgt2 == bi or len(br.uses) != 1 or br.uses[0] != test.dst:
        return 0
    bound: int = test.uses[1]
    # Re-enter the real header on exit. A multi-definition or live-out
    # header temporary cannot be replaced by a private loop comparison.
    for hval in h:
        if hval.dst >= 0 and (f.def_count[hval.dst] != 1 or f.cross_block[hval.dst] != 0):
            return 0
    if size == 4:
        if h[1].op != "len" or len(h[1].uses) != 1 or h[1].dst != bound:
            return 0
        bound = h[1].uses[0]
    j: int = h[0].sidx
    if j != a[n-2].sidx or not vec_c_func_gate_ok(m, f):
        return 0
    # The increment can be shared with an expression (e.g. division by i+1).
    step: int = a[n-2].uses[0]
    inc: int = -1
    store: int = -1
    for k in range(n-2):
        x: Inst = a[k]
        if x.dst >= 0 and (f.def_count[x.dst] != 1 or f.cross_block[x.dst] != 0):
            return 0
        if x.op == "store.slot":
            store = k
        if x.dst == step:
            inc = k
    if inc < 1 or store < 1 or step < 0 or a[inc].op != "bin.add" or a[inc].typ != "int":
        return 0
    prev: Inst = a[inc-1]
    if prev.op != "load.slot" or prev.sidx != j or prev.typ != "int":
        return 0
    one: int = other_operand(a[inc], prev.dst)
    if one < 0 or f.cdef_val[one] != 1 or f.def_count[one] != 1:
        return 0
    if len(a[store].uses) != 1 or a[store].uses[0] != a[store-1].dst or a[store-1].dst < 0:
        return 0
    acc: int = a[store].sidx
    ty: str = a[store-1].typ
    if (size == 3 and ty != "float") or (size == 4 and ty != "int"):
        return 0
    # Only the integer list fold may skip empty cleanup calls between the
    # accumulator store and the cursor update. Float reductions keep the
    # original two store positions unchanged.
    if store == n-3:
        pass
    elif inc == n-3 and store < inc-1:
        k: int = store + 1
        while k < inc-1:
            x: Inst = a[k]
            if x.op != "call.rt" or x.rt != "pa_rc_cleanup" or len(x.uses) != 1:
                return 0
            k += 1
        if ty != "int" and store != n-5:
            return 0
    else:
        return 0
    if j == acc or fold_slot_ok(f, j, "int") == 0 or fold_slot_ok(f, acc, ty) == 0:
        return 0
    if slot_mop(f, j) == slot_mop(f, acc):
        return 0
    plan: FoldPlan = FoldPlan(cond, j, acc, store-1, bound)
    if ty == "float":
        return try_ordered_reduction(st, f, b, bi, plan)
    return dv_try_list_fold(st, m, f, b, bi, plan)


# Vectorize independent terms of an already validated ordered fold. Only
# the integer expression uses narrower lanes: every intermediate is bounded
# by interval arithmetic under the emitted cursor and invariant guards.
def pack_weighted_sum(st: EmitState, f: Func, b: Block, bi: int, p: FoldPlan,
                      loc: list[str], scalar: str, done: str) -> None:
    if st.abi.win64 == 1:
        return
    rows: list[Inst] = b.insts
    n: int = p.combine
    if n < 6 or f.fp_reserved != 0 or rows[n].uses[1] != rows[n-1].dst:
        return
    mul: Inst = rows[n-1]
    load: Inst = rows[n-2]
    step: Inst = rows[n-3]
    if (mul.op != "bin.mul" or load.op != "index.get" or step.op != "load.slot" or
            step.sidx != p.cursor or load.uses[1] != step.dst or mul.uses[1] != load.dst):
        return
    cut: int = n - 4
    arg: int = mul.uses[0]
    if rows[cut].op == "mov" and rows[cut].dst == arg:
        arg = rows[cut].uses[0]
        cut -= 1
    div: Inst = rows[cut]
    cv: Inst = rows[cut-1]
    if (div.op != "bin.div" or div.dst != arg or cv.op != "convert" or
            div.uses[1] != cv.dst or not fold_external(f, bi, p, div.uses[0], "float")):
        return
    if mul.typ != "float" or div.typ != "float" or cv.typ != "float":
        return
    # The scalar planner has already checked the physical operand and
    # lifetimes of each SSA value. Reuse its two scratch assignments.
    numerator: str = loc[div.uses[0]]
    if not is_mem(numerator) and not fpslot_is_xmm(numerator):
        return
    lanes: list[str] = [""] * f.nv
    lower: list[int] = zero_list(f.nv)
    upper: list[int] = zero_list(f.nv)
    code: list[str] = []
    ext: list[str] = []
    for i in range(cut-1):
        x: Inst = rows[i]
        v: int = x.dst
        if x.op == "load.slot":
            if x.sidx == p.acc:
                continue
            if x.sidx != p.cursor:
                return
            lanes[v] = "%xmm3"
            upper[v] = 16383
            continue
        if x.typ != "int" or x.op not in ["bin.add", "bin.mul", "bin.floordiv"]:
            return
        a: int = x.uses[0]
        c: int = x.uses[1]
        for u in x.uses:
            if lanes[u] != "" or (x.op == "bin.floordiv" and u == c):
                continue
            if not fold_external(f, bi, p, u, "int"):
                return
            source: str = loc[u]
            if source.startswith("$"):
                value: int = f.cdef_val[u]
                if value < 0 or value > 2147483647:
                    return
                lower[u] = value
                upper[u] = value
            else:
                upper[u] = 16383
            if source not in ext:
                if len(ext) == 3:
                    return
                ext.append(source)
            for k in range(len(ext)):
                if ext[k] == source:
                    lanes[u] = "%xmm" + str(4+k)
        out: str = "%xmm1" if loc[v] == "%rax" else "%xmm2"
        op: str = "vpaddd"
        rhs: str = lanes[c]
        if x.op == "bin.add":
            lower[v] = lower[a] + lower[c]
            upper[v] = upper[a] + upper[c]
        elif x.op == "bin.mul":
            op = "vpmulld"
            lower[v] = lower[a] * lower[c]
            upper[v] = upper[a] * upper[c]
        else:
            shift: int = vec_c_pow2_shift(f, c)
            if shift < 1 or shift > 30 or lanes[a] == "":
                return
            op = "vpsrld"
            rhs = "$" + str(shift)
            lower[v] = lower[a] >> shift
            upper[v] = upper[a] >> shift
        if upper[v] > 2147483647:
            return
        lanes[v] = out
        code.append("\t" + op + " " + rhs + ", " + lanes[a] + ", " + out)
    den: int = cv.uses[0]
    if lower[den] <= 0 or lanes[den] == "":
        return
    emit2(st, "cmpq", "$16384", "%rcx")
    emit1(st, "ja", scalar)
    emit2(st, "movq", "%rcx", "%rax")
    emit2(st, "subq", "%rsi", "%rax")
    emit2(st, "cmpq", "$16", "%rax")
    emit1(st, "jb", scalar)
    emit2(st, "cmpl", "$0", "pa_cpu_avx2(%rip)")
    emit1(st, "je", scalar)
    for j in range(len(ext)):
        emit2(st, "movq", ext[j], "%rax")
        if ext[j][0:1] != "$":
            emit2(st, "cmpq", "$16383", "%rax")
            emit1(st, "ja", scalar)
        reg: str = "%xmm" + str(4+j)
        emit2(st, "vmovd", "%eax", reg)
        emit2(st, "vpbroadcastd", reg, reg)
    ix: str = fresh_label(st, "pack_offsets")
    loop: str = fresh_label(st, "pack_terms")
    emit(st, "\t.pushsection .rodata")
    emit(st, "\t.p2align 4")
    emit(st, ix + ":")
    emit(st, "\t.long 0, 1, 2, 3")
    emit(st, "\t.popsection")
    emit2(st, "vbroadcastsd", numerator, "%ymm7")
    emit(st, loop + ":")
    emit(st, "\tvmovd %esi, %xmm3")
    emit(st, "\tvpbroadcastd %xmm3, %xmm3")
    emit(st, "\tvpaddd " + ix + "(%rip), %xmm3, %xmm3")
    for line in code:
        emit(st, line)
    emit2(st, "vcvtdq2pd", lanes[den], "%ymm1")
    emit(st, "\tvdivpd %ymm1, %ymm7, %ymm1")
    emit(st, "\tvmulpd (%rdi,%rsi,8), %ymm1, %ymm1")
    # Four separate scalar additions in source order; never horizontal sum.
    combine: str = "vaddsd" if rows[n].op == "bin.add" else "vsubsd"
    emit(st, "\tvextractf128 $1, %ymm1, %xmm2")
    for r in ["%xmm1", "%xmm2"]:
        emit(st, "\t" + combine + " " + r + ", %xmm0, %xmm0")
        emit(st, "\tvunpckhpd " + r + ", " + r + ", " + r)
        emit(st, "\t" + combine + " " + r + ", %xmm0, %xmm0")
    emit2(st, "addq", "$4", "%rsi")
    emit2(st, "movq", "%rcx", "%rax")
    emit2(st, "subq", "%rsi", "%rax")
    emit2(st, "cmpq", "$4", "%rax")
    emit1(st, "jae", loop)
    emit(st, "\tvzeroupper")
    emit2(st, "testq", "%rax", "%rax")
    emit1(st, "jz", done)


# Match an ownership transaction, not a particular method, class or workload.
# No release or dispatch may fail a guard after the first observable write.
def dv_try_list_fold(st: EmitState, m: Module, f: Func, b: Block, bi: int, p: FoldPlan) -> int:
    if st.abi.win64 == 1:
        return 0
    a: list[Inst] = b.insts
    n: int = len(a)
    if n < 6 or a[n-1].op != "jump" or a[n-2].op != "store.slot" or len(a[n-2].uses) != 1:
        return 0
    if a[n-2].sidx != p.cursor:
        return 0
    lead: int = 0
    outer_mark: int = -1
    if a[0].op == "call.rt" and a[0].rt == "pa_rc_cleanup" and len(a[0].uses) == 1:
        lead = 1
        outer_mark = a[0].uses[0]
    base: int = lead
    if base + 5 >= n:
        return 0
    if a[base].op != "load.slot" or a[base].sidx != p.cursor or a[base].typ != "int":
        return 0
    row: Inst = a[base+1]
    if row.op != "index.get.unchecked" or len(row.uses) != 2 or row.uses[0] != p.bound or row.uses[1] != a[base].dst:
        return 0
    base_class: int = dv_class_index(m, row.typ)
    if base_class < 0 or not fold_external(f, bi, p, p.bound, "list[" + row.typ + "]"):
        return 0
    for k in [base+2, base+4, base+5]:
        if len(a[k].uses) != 1 or a[k].dst >= 0:
            return 0
    if a[base+2].op != "call.rt" or a[base+2].rt != "pa_rc_inc" or a[base+2].uses[0] != row.dst:
        return 0
    if a[base+5].op != "call.rt" or a[base+5].rt != "pa_rc_dec" or a[base+5].uses[0] != a[base+3].dst:
        return 0
    if a[base+3].typ != row.typ or a[base+4].uses[0] != row.dst:
        return 0
    dst: str = ""
    if a[base+3].op == "load.global" and a[base+4].op == "store.global":
        gi: int = a[base+4].gidx
        if gi < 0 or gi >= len(m.globals) or a[base+3].gidx != gi:
            return 0
        dst = global_sym(m, gi) + "(%rip)"
    elif a[base+3].op == "load.slot" and a[base+4].op == "store.slot":
        slot: int = a[base+4].sidx
        if slot != a[base+3].sidx or fold_slot_ok(f, slot, row.typ) == 0:
            return 0
        dst = slot_mop(f, slot)
    else:
        return 0
    if p.combine < base + 6 or p.combine + 1 >= n:
        return 0
    store_idx: int = p.combine + 1
    if a[store_idx].op != "store.slot" or a[store_idx].sidx != p.acc or len(a[store_idx].uses) != 1:
        return 0
    tail_marks: list[int] = []
    if store_idx == n - 3:
        pass
    elif store_idx < n - 3:
        k = store_idx + 1
        while k < n - 2 and a[k].op == "call.rt" and a[k].rt == "pa_rc_cleanup" and len(a[k].uses) == 1:
            tail_marks.append(a[k].uses[0])
            k += 1
        if k != n - 4:
            return 0
        if a[k].op != "load.slot" or a[k].sidx != p.cursor or a[k].typ != "int":
            return 0
        if a[k+1].op != "bin.add" or a[k+1].typ != "int" or len(a[k+1].uses) != 2:
            return 0
        if a[k+2].op != "store.slot" or a[k+2].sidx != p.cursor or len(a[k+2].uses) != 1:
            return 0
        if a[k+2].uses[0] != a[k+1].dst:
            return 0
    else:
        return 0
    k = base + 6
    inner_mark: int = -1
    if k < p.combine and a[k].op == "call.rt" and a[k].rt == "pa_rc_mark" and a[k].dst >= 0:
        inner_mark = a[k].dst
        if a[k].typ != "int":
            return 0
        k += 1
    # Track the two sources through either evaluation order. Only the proven
    # leaf is side-effect free. An unrecognised target resumes before retain.
    old: int = -1
    obj: int = -1
    value: int = -1
    method: int = -1
    pre_inc: int = -1
    pre_temp: int = -1
    post_take: int = -1
    post_dec: int = -1
    while k < p.combine:
        x: Inst = a[k]
        if x.dst >= 0:
            if x.op == "load.slot" and x.sidx == p.acc and x.typ == "int" and old < 0:
                old = x.dst
            elif x.op == a[base+3].op and x.typ == row.typ and obj < 0:
                if (x.op == "load.slot" and x.sidx != a[base+3].sidx) or (x.op == "load.global" and x.gidx != a[base+3].gidx):
                    return 0
                obj = x.dst
            elif x.op == "vcall" and len(x.uses) == 1 and x.uses[0] == obj and obj >= 0 and value < 0:
                if x.typ != "int" or x.ival < 0:
                    return 0
                method = x.ival
                value = x.dst
            else:
                return 0
        else:
            if (x.op == "call.rt" and x.rt == "pa_rc_inc" and len(x.uses) == 1 and
                    x.uses[0] == obj and obj >= 0 and value < 0 and pre_inc < 0 and pre_temp < 0):
                pre_inc = k
            elif (x.op == "call.rt" and x.rt == "pa_rc_temp" and len(x.uses) == 1 and
                    x.uses[0] == obj and obj >= 0 and value < 0 and pre_inc >= 0 and pre_temp < 0):
                pre_temp = k
            elif (x.op == "call.rt" and x.rt == "pa_rc_temp_take" and len(x.uses) == 1 and
                    x.uses[0] == obj and obj >= 0 and value >= 0 and pre_temp >= 0 and
                    post_take < 0 and post_dec < 0):
                post_take = k
            elif (x.op == "call.rt" and x.rt == "pa_rc_dec" and len(x.uses) == 1 and
                    x.uses[0] == obj and obj >= 0 and value >= 0 and post_take >= 0 and post_dec < 0):
                post_dec = k
            else:
                return 0
        k += 1
    if pre_inc >= 0 or pre_temp >= 0 or post_take >= 0 or post_dec >= 0:
        if not (pre_inc >= 0 and pre_temp >= 0 and post_take >= 0 and post_dec >= 0):
            return 0
    if inner_mark >= 0:
        if lead == 0 or f.def_count[inner_mark] != 1 or f.cross_block[inner_mark] != 0 or f.use_count[inner_mark] != 1:
            return 0
    combine: Inst = a[p.combine]
    if value < 0 or old < 0 or other_operand(combine, old) != value:
        return 0
    if combine.op == "bin.sub":
        if combine.uses[0] != old:
            return 0
    elif combine.op not in ["bin.add", "bin.mul", "bin.and", "bin.or", "bin.xor"]:
        return 0
    src: str = src_mop(f, st, p.bound)
    cursor: str = slot_mop(f, p.cursor)
    total: str = slot_mop(f, p.acc)
    for operand in [src, cursor, total]:
        if not is_gpr_opnd(operand) or vec_scratch_unsafe(operand) == 1 or operand in ["%r10", "%r11", dst]:
            return 0
    if dst in ["%r10", "%r11"] or src == total or cursor == src:
        return 0
    if lead:
        pos: list[int] = vec_find_def(f, outer_mark)
        if len(pos) != 2 or pos[0] == bi:
            return 0
        mark_inst: Inst = f.blocks[pos[0]].insts[pos[1]]
        if (mark_inst.op != "call.rt" or mark_inst.rt != "pa_rc_mark" or
                mark_inst.dst != outer_mark or mark_inst.typ != "int"):
            return 0
        if outer_mark not in tail_marks:
            return 0
        if inner_mark >= 0 and inner_mark not in tail_marks:
            return 0
        for tm in tail_marks:
            if tm != outer_mark and tm != inner_mark:
                return 0
        mark_op: str = src_mop(f, st, outer_mark)
        for reg in ["%rax", "%rcx", "%rdx", "%rsi", "%rdi", "%r10", "%r11",
                    src, cursor, total, dst]:
            if reg != "" and reg in mark_op:
                return 0
    elif tail_marks:
        return 0
    cands: list[list[int]] = dv_leaf_candidates(m, base_class, method)
    if len(cands) == 0 or cands[0][0] < 0:
        return 0
    slow: str = fresh_label(st, "vsum_slow")
    loop: str = fresh_label(st, "vsum_loop")
    commit: str = fresh_label(st, "vsum_commit")
    if lead:
        mark_op = src_mop(f, st, outer_mark)
        emit2(st, "movq", abi_tls(st, "temp_len"), "%r10")
        emit2(st, "cmpq", mark_op, "%r10")
        emit1(st, "jne", slow)
        emit2(st, "cmpl", "$0", "pa_rc_slow_mode(%rip)")
        emit1(st, "jne", slow)
    emit2(st, "movq", dst, "%rsi")
    emit2(st, "testq", "%rsi", "%rsi")
    emit1(st, "je", slow)
    emit2(st, "movq", "(" + src + ")", "%rcx")
    emit2(st, "cmpq", "%rcx", cursor)
    emit1(st, "jae", slow)
    emit2(st, "movq", str(RT_LIST_DATA_OFFSET) + "(" + src + ")", "%rdx")
    # The iterated list owns its elements throughout this call-free run.
    # Keep the old binding until the last successful leaf: intermediate
    # retains and releases cancel, even with duplicate identities.
    if lead == 0:
        emit2(st, "cmpl", "$0", "pa_rc_slow_mode(%rip)")
        emit1(st, "jne", slow)
    emit2(st, "cmpl", "$1", rc_count_operand("%rsi"))
    emit1(st, "jle", slow)
    publish: str = fresh_label(st, "vsum_publish")
    check_end: str = fresh_label(st, "vsum_check_end")
    emit(st, loop + ":")
    emit2(st, "movq", "(%rdx," + cursor + ",8)", "%rdi")
    emit2(st, "testq", "%rdi", "%rdi")
    emit1(st, "je", publish)
    emit2(st, "movl", rc_count_operand("%rdi"), "%eax")
    emit1(st, "decl", "%eax")
    emit2(st, "cmpl", "$2147483646", "%eax")
    emit1(st, "jae", publish)
    emit2(st, "movq", "(%rdi)", "%r11")
    emit2(st, "movq", str(method * 8) + "(%r11)", "%r11")
    seen: list[int] = []
    for c in cands:
        if c[1] not in seen:
            seen.append(c[1])
            miss: str = fresh_label(st, "vsum_next")
            emit2(st, "leaq", entry_ref(f.plan, c[1]) + "(%rip)", "%r10")
            emit2(st, "cmpq", "%r10", "%r11")
            emit1(st, "jne", miss)
            dv_leaf_value(st, c, "%rdi")
            emit1(st, "jmp", commit)
            emit(st, miss + ":")
    emit1(st, "jmp", publish)
    emit(st, commit + ":")
    emit2(st, "movq", "%rdi", "%rsi")
    emit2(st, bin_mnem(combine.ival), "%rax", total)
    emit1(st, "incq", cursor)
    emit2(st, "cmpq", "%rcx", cursor)
    emit1(st, "jl", loop)
    emit(st, publish + ":")
    emit2(st, "movq", dst, "%rdi")
    emit2(st, "cmpq", "%rdi", "%rsi")
    emit1(st, "je", check_end)
    emit1(st, "incl", rc_count_operand("%rsi"))
    emit2(st, "movq", "%rsi", dst)
    emit1(st, "decl", rc_count_operand("%rdi"))
    emit(st, check_end + ":")
    emit2(st, "cmpq", "%rcx", cursor)
    emit1(st, "jge", block_label(f.idx, p.cond))
    emit(st, slow + ":")
    return 1
