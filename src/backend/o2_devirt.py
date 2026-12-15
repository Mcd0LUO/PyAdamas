# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_devirt.py —— R62 M4 新增段（虚调用去虚拟化 devirt）。
# 复刻 stage0 backend/vcall_inline.cpp 的 gen_guarded_vcall 在 -O2（INLINE_OPT
# 默认开）下的两类发射形态：
#   ① 叶子整数方法内联（int_leaf：const / 单字段 / 两字段 add·sub·mul）；
#   ② INLINE_OPT P2 守卫直调（monomorphic/dimorphic ≤32 指令 ≤4 块的小方法）。
# 守卫比较 vtable 槽里的**实际实现指针**（与 stage0 同一安全论证：指针相同 ⇒
# 慢路径会调到同一入口 ⇒ 快路径与慢路径逐条等价；闭包外/替换类实例必然失配
# → 回退原 vcall）。慢路径与 -O0 的 gen_vcall 发射逐字节相同。
# ASM_OPT2 == 0（-O0/-O1）时本段零调用，产物逐字节不变。
# 顺序契约：asm_o2.py → asm_o2_devirt.py → asm_emit_alu.py（助手在前，asm_func 调用）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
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


def dv_base_in_mro(m: Module, ci: int, base: int) -> int:
    # stage0：i == base || base ∈ c.mro（单继承链；pa 的 cls_mro 来自 lower
    # 的 CLASSES base_cid，与 stage0 IRClass::mro 同口径）。
    if ci < 0 or ci >= len(m.cls_mro):
        return 0
    mro: list[int] = m.cls_mro[ci]
    j: int = 0
    while j < len(mro):
        if mro[j] == base:
            return 1
        j += 1
    return 0


def dv_has_eh(f: Func) -> int:
    # stage0 IRFunction::eh_regions 非空 ⇔ 函数体带零开销 EH 区域标记。
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "eh.begin" or ins.op == "eh.end" or ins.op == "eh.landing.pad":
                return 1
    return 0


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
    if dv_has_eh(f) == 1:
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
    if len(body) == 0:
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
    if len(f0) == 0:
        return []
    f2: list[int] = dv_field_ok(f, body, 2, nfields)
    if len(f2) == 0:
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
        if i == base or dv_base_in_mro(m, i, base) == 1:
            vt: list[int] = m.cls_vtables[i]
            if slot < len(vt):
                fn: int = vt[slot]
                if fn >= 0 and fn < len(m.funcs):
                    nf: int = 0
                    if i < len(m.cls_nfields):
                        nf = m.cls_nfields[i]
                    leaf: list[int] = dv_int_leaf(m, m.funcs[fn], nf)
                    if len(leaf) > 0:
                        if len(cands) == 4:
                            return [[-1, -1, 0, 0, 0]]
                        cands.append([i, fn, leaf[0], leaf[1], leaf[2]])
        i += 1
    return cands


def dv_direct_func_ok(m: Module, f: Func, nargs: int) -> int:
    # stage0 gen_guarded_vcall_direct 的候选函数判据：非生成器/无 env/无 handler/
    # 无 EH 区域、形参数 == 实参数+1、指令数 <= 32、块数 <= 4。
    if f.is_gen == 1:
        return 0
    if f.has_env == 1:
        return 0
    if dv_handler_flag(m, f) == 1:
        return 0
    if dv_has_eh(f) == 1:
        return 0
    if len(f.params) != nargs + 1:
        return 0
    if len(f.blocks) == 0:
        return 0
    n: int = 0
    for bb in f.blocks:
        n += len(bb.insts)
    if n > 32 or len(f.blocks) > 4:
        return 0
    return 1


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
        present: int = 0
        j = 0
        while j < len(tfn):
            if tfn[j] == fn2:
                present = 1
            j += 1
        if present == 0:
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
        if i == base or dv_base_in_mro(m, i, base) == 1:
            vt: list[int] = m.cls_vtables[i]
            if slot < len(vt):
                fn: int = vt[slot]
                if fn >= 0 and fn < len(m.funcs):
                    if dv_direct_func_ok(m, m.funcs[fn], nargs) == 1:
                        if len(cands) == 2:
                            return 0
                        cands.append(fn)
        i += 1
    if len(cands) == 0:
        return 0
    comment(st, ins.text + " -> guarded direct call")
    self_reg: str = ARG_REGS[0]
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
        present: int = 0
        j: int = 0
        while j < len(tfn):
            if tfn[j] == fn2:
                present = 1
            j += 1
        if present == 0:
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
    # stage0 backend/vcall_inline.cpp gen_guarded_vcall 的入口判据 + 路径选择。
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
    leaf_ok: int = 0
    if len(ins.uses) == 1 and ins.typ == "int":
        leaf_ok = 1
    if leaf_ok == 1:
        cands: list[list[int]] = dv_leaf_candidates(m, base, slot)
        if len(cands) > 0:
            if cands[0][0] < 0:
                return 0
            dv_emit_leaf(st, f, ins, cands, ARG_REGS[0], slot)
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


# A guarded prefix of a list traversal. The slow body must always see the
# current index, accumulator and receiver. Commit all three every iteration.
def dv_try_list_sum(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> int:
    a: list[Inst] = b.insts
    if len(a) != 15 or a[8].op != "vcall" or a[1].op != "index.get.unchecked":
        return 0
    if vec_c_func_gate_ok(m, f) == 0 or a[14].op != "jump":
        return 0
    cond: int = a[14].tgt
    if cond < 0 or cond >= len(f.blocks) or cond == bi:
        return 0
    h: list[Inst] = f.blocks[cond].insts
    if len(h) != 4 or h[0].op != "load.slot" or h[1].op != "len" or h[2].op != "cmp.lt":
        return 0
    if h[3].op != "branch" or h[3].tgt != bi or h[3].tgt2 == bi or len(h[3].uses) != 1 or h[3].uses[0] != h[2].dst:
        return 0
    if len(h[2].uses) != 2 or h[2].uses[0] != h[0].dst or h[2].uses[1] != h[1].dst:
        return 0
    if len(a[1].uses) != 2 or len(h[1].uses) != 1 or h[1].uses[0] != a[1].uses[0] or h[0].typ != "int":
        return 0
    lst: int = a[1].uses[0]
    if lst < 0 or f.def_count[lst] != 1 or f.def_block[lst] == bi or f.def_block[lst] == cond:
        return 0
    ty: str = a[1].typ
    base: int = dv_class_index(m, ty)
    if base < 0 or f.vtypes[lst] != "list[" + ty + "]" or a[1].uses[1] != a[0].dst:
        return 0
    j: int = h[0].sidx
    acc: int = a[6].sidx
    if j < 0 or j >= f.n_named or acc < 0 or acc >= f.n_named or j == acc:
        return 0
    for slot in [j, acc]:
        if f.slot_ty[slot] != "int" or f.pin_entry[slot] != "" or vec_func_slot_addressed(f, slot) != 0:
            return 0
    for i in [0, 6, 11]:
        if a[i].op != "load.slot" or a[i].typ != "int" or (i != 6 and a[i].sidx != j):
            return 0
    for k in [2, 4, 5, 8, 10, 13]:
        if len(a[k].uses) != 1:
            return 0
    if a[2].op != "call.rt" or a[2].rt != "pa_rc_inc" or a[2].uses[0] != a[1].dst:
        return 0
    if a[5].op != "call.rt" or a[5].rt != "pa_rc_dec" or a[5].uses[0] != a[3].dst:
        return 0
    gi: int = a[4].gidx
    if gi < 0 or gi >= len(m.globals) or a[4].op != "store.global" or a[4].uses[0] != a[1].dst:
        return 0
    for r in [3, 7]:
        if a[r].op != "load.global" or a[r].gidx != gi or a[r].typ != ty:
            return 0
    if a[8].uses[0] != a[7].dst or a[8].typ != "int" or a[8].ival < 0:
        return 0
    for p in [9, 12]:
        if a[p].op != "bin.add" or a[p].typ != "int" or len(a[p].uses) != 2:
            return 0
        if a[p+1].op != "store.slot" or a[p+1].uses[0] != a[p].dst:
            return 0
    if a[9].uses[0] != a[6].dst or a[9].uses[1] != a[8].dst or a[10].sidx != acc:
        return 0
    if a[12].uses[0] != a[11].dst or a[12].uses[1] < 0 or f.cdef_val[a[12].uses[1]] != 1 or a[13].sidx != j:
        return 0
    for tmp in a:
        if tmp.dst >= 0 and (f.cross_block[tmp.dst] != 0 or f.def_count[tmp.dst] != 1):
            return 0
    src: str = src_mop(f, st, lst)
    cursor: str = slot_mop(f, j)
    total: str = slot_mop(f, acc)
    for op in [src, cursor, total]:
        if is_gpr_opnd(op) == 0 or vec_scratch_unsafe(op) == 1 or op == "%r10" or op == "%r11":
            return 0
    if src == total or cursor == total or cursor == src:
        return 0
    cands: list[list[int]] = dv_leaf_candidates(m, base, a[8].ival)
    if len(cands) == 0 or cands[0][0] < 0:
        return 0
    slow: str = fresh_label(st, "vsum_slow")
    loop: str = fresh_label(st, "vsum_loop")
    commit: str = fresh_label(st, "vsum_commit")
    dst: str = global_sym(m, gi) + "(%rip)"
    emit2(st, "movq", dst, "%rsi")
    emit2(st, "testq", "%rsi", "%rsi")
    emit1(st, "je", slow)
    emit2(st, "movq", "(" + src + ")", "%rcx")
    emit2(st, "cmpq", "%rcx", cursor)
    emit1(st, "jae", slow)
    emit2(st, "movq", "16(" + src + ")", "%rdx")
    emit(st, loop + ":")
    # All misses precede ownership changes. Never cross finalization, a
    # runtime helper, an unknown override or the immortal sentinel.
    emit2(st, "cmpl", "$0", "pa_gc_phase_fast(%rip)")
    emit1(st, "jne", slow)
    emit2(st, "cmpl", "$1", "-16(%rsi)")
    emit1(st, "jle", slow)
    emit2(st, "movq", "(%rdx," + cursor + ",8)", "%rdi")
    emit2(st, "testq", "%rdi", "%rdi")
    emit1(st, "je", slow)
    emit2(st, "movl", "-16(%rdi)", "%eax")
    emit1(st, "decl", "%eax")
    emit2(st, "cmpl", "$2147483646", "%eax")
    emit1(st, "jae", slow)
    emit2(st, "movq", "(%rdi)", "%r11")
    emit2(st, "movq", str(a[8].ival * 8) + "(%r11)", "%r11")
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
    emit1(st, "jmp", slow)
    emit(st, commit + ":")
    emit1(st, "incl", "-16(%rdi)")
    emit2(st, "movq", "%rdi", dst)
    emit1(st, "decl", "-16(%rsi)")
    emit2(st, "movq", "%rdi", "%rsi")
    emit2(st, "addq", "%rax", total)
    emit1(st, "incq", cursor)
    emit2(st, "cmpq", "%rcx", cursor)
    emit1(st, "jl", loop)
    emit1(st, "jmp", block_label(f.idx, cond))
    emit(st, slow + ":")
    return 1
