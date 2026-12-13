# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2.py —— R61 M4 新增段（global_imm / 跨块 vreg 提升 / 块内临时寄存器 /
# -O2 相邻融合判据）。
# 顺序契约：asm_analysis.py → asm_o2a.py → asm_o2.py → asm_emit_alu.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def slots_needing_zero(f: Func) -> list[int]:
    # stage0 backend/impl.cpp slots_needing_zero（opt_level>=2 且非 has_handlers 时
    # 用来省掉「不可能读到未赋值值」的槽序言清零）。逐位复刻：
    #   * 块级 must 数据流：in = 前驱 out 之交集，out = in ∪ 块内 StoreSlot；
    #     入口块 in 固定 = 形参槽 ∪ env 槽，且回边不写入口块；
    #   * 块内顺序扫描：SlotAddr 取地址 → 保守清零；LoadSlot 遇未赋值 → 清零；
    #     StoreSlot 标记已赋值；
    #   * 堆槽一律清零（RC 释放路径要求初值是安全空指针）。
    need: list[int] = zero_list(f.n_named)
    nb: int = len(f.blocks)
    nsl: int = f.n_named
    if nsl <= 0 or nb == 0:
        return need
    succ: list[list[int]] = []
    b: int = 0
    while b < nb:
        lst: list[int] = []
        insts: list[Inst] = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 < nb:
                lst.append(b + 1)
        else:
            last: Inst = insts[len(insts) - 1]
            if last.op == "jump":
                if last.tgt >= 0 and last.tgt < nb:
                    lst.append(last.tgt)
            elif last.op == "branch":
                if last.tgt >= 0 and last.tgt < nb:
                    lst.append(last.tgt)
                if last.tgt2 >= 0 and last.tgt2 < nb:
                    lst.append(last.tgt2)
            elif last.op == "return":
                pass
            elif last.op == "gen.yield" or last.op == "gen.await" or last.op == "gen.rethrow" or last.op == "gen.done":
                pass
            else:
                if b + 1 < nb:
                    lst.append(b + 1)
        succ.append(lst)
        b += 1
    entry: int = 0
    for pp in f.params:
        if pp.slot >= 0 and pp.slot < nsl:
            entry = entry | (1 << pp.slot)
    if f.env_slot >= 0 and f.env_slot < nsl:
        entry = entry | (1 << f.env_slot)
    allbits: int = (1 << nsl) - 1
    blk_store: list[int] = []
    b = 0
    while b < nb:
        msk: int = 0
        for ins in f.blocks[b].insts:
            if ins.op == "store.slot" and ins.sidx >= 0 and ins.sidx < nsl:
                msk = msk | (1 << ins.sidx)
        blk_store.append(msk)
        b += 1
    bins: list[int] = []
    bouts: list[int] = []
    b = 0
    while b < nb:
        bins.append(allbits)
        bouts.append(allbits)
        b += 1
    bins[0] = entry
    bouts[0] = entry
    changed: int = 1
    while changed == 1:
        changed = 0
        b = 0
        while b < nb:
            o: int = bins[b] | blk_store[b]
            bouts[b] = o
            for s in succ[b]:
                if s == 0 or s < 0 or s >= nb:
                    continue
                want: int = bins[s] & o
                if want != bins[s]:
                    bins[s] = want
                    changed = 1
            b += 1
    b = 0
    while b < nb:
        assigned: int = bins[b]
        for ins in f.blocks[b].insts:
            if ins.op == "slot.addr":
                if ins.sidx >= 0 and ins.sidx < nsl:
                    need[ins.sidx] = 1
            elif ins.op == "load.slot":
                if ins.sidx >= 0 and ins.sidx < nsl:
                    if (assigned & (1 << ins.sidx)) == 0:
                        need[ins.sidx] = 1
            elif ins.op == "store.slot":
                if ins.sidx >= 0 and ins.sidx < nsl:
                    assigned = assigned | (1 << ins.sidx)
        b += 1
    s = 0
    while s < nsl:
        if ty_is_heap(f.slot_ty[s]) == 1:
            need[s] = 1
        s += 1
    return need

# ── R61 M4：-O2 指令选择融合（stage0 backend/fuse.cpp + gen_block.cpp 的 opt_>=2 门控）──
# 这些融合让「单次使用的生产者结果」留在 %rax / %xmm1，消费者直接从那里读，
# 跳过「结果先落 vreg 栈槽、消费者再读回来」的往返。判据全部只看 IR 结构，
# 与 canonical -O0 契约开关无关（不受 SIMPLIFY_ENV 影响）。



def m4_is_cmp_op(op: str) -> int:
    if len(op) >= 4 and op[0:4] == "cmp.":
        return 1
    if op == "cmp":
        return 1
    return 0


def m4_ty_of(f: Func, v: int) -> str:
    if v < 0 or v >= len(f.vtypes):
        return ""
    return f.vtypes[v]


def m4_unk_tagged(f: Func, v: int) -> int:
    # stage0 的 tag_.tags_enabled && is_unk_ty(ty_of(v))：unknown 值走 tag 搬运，
    # 跳过 vreg 栈槽写入会漏 tag，保守拒绝。
    if f.n_tag_words > 0 and m4_ty_of(f, v) == "unknown":
        return 1
    return 0


def m4_is_binop(op: str) -> int:
    if len(op) > 4 and op[0:4] == "bin.":
        return 1
    return 0


def m4_flow_binop(op: str) -> int:
    # can_fuse_bin_cmp_branch / can_fuse_global 放行的 BinKind 子集（pow 除外）。
    if op == "bin.add" or op == "bin.sub" or op == "bin.mul":
        return 1
    if op == "bin.and" or op == "bin.or" or op == "bin.xor":
        return 1
    if op == "bin.shl" or op == "bin.shr":
        return 1
    if op == "bin.div" or op == "bin.mod" or op == "bin.floordiv":
        return 1
    return 0


def m4_simple_fp_binop(op: str) -> int:
    if op == "bin.add" or op == "bin.sub" or op == "bin.mul" or op == "bin.div":
        return 1
    return 0


def fuse_int_bin_temp(f: Func, ins: Inst, nx: Inst) -> int:
    if ASM_OPT2[0] == 0:
        return 0
    if m4_is_binop(ins.op) == 0 or ins.dst < 0:
        return 0
    if m4_is_binop(nx.op) == 0 or nx.dst < 0:
        return 0
    if ins.typ == "float" or ins.typ == "":
        return 0
    if nx.typ == "float" or nx.typ == "":
        return 0
    if len(nx.uses) < 1 or nx.uses[0] != ins.dst:
        return 0
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return 0
    if m4_unk_tagged(f, ins.dst) == 1:
        return 0
    return 1


def fuse_bin_value_use(f: Func, ins: Inst, nx: Inst) -> int:
    if ASM_OPT2[0] == 0:
        return 0
    if m4_is_binop(ins.op) == 0 or ins.dst < 0:
        return 0
    t: str = ins.typ
    if t != "int" and t != "bool":
        return 0
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return 0
    if m4_unk_tagged(f, ins.dst) == 1:
        return 0
    if nx.op == "return":
        if len(nx.uses) > 0 and nx.uses[0] == ins.dst:
            return 1
        return 0
    if nx.op == "call.direct":
        # 直调 tag 数组先于寄存器实参写入；动态 tag 的内存复制会借用 %rax。
        # 若让算术结果只留在 %rax，会把 tag 当实参（pprint 的 level + 1）。
        for v in nx.uses:
            if vreg_tagged(f, v) == 1:
                return 0
        return 1 if ins.dst in nx.uses else 0
    if nx.op == "convert" and len(nx.uses) > 0 and nx.uses[0] == ins.dst:
        # R15：整数 Bin 结果只被紧邻的 str(int) 消费（快/慢路径都先搬实参）。
        if nx.typ == "str":
            return 1
        return 0
    return 0


def fuse_str_convert_arg(f: Func, ins: Inst, nx: Inst) -> int:
    if ASM_OPT2[0] == 0:
        return 0
    if ins.op != "convert" or ins.dst < 0:
        return 0
    if ins.typ != "str":
        return 0
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return 0
    if nx.op != "call.rt":
        return 0
    k: int = 0
    while k < len(nx.uses):
        if nx.uses[k] == ins.dst:
            return 1
        k += 1
    return 0


def fuse_call_result_bin(f: Func, b: Block, i: int) -> int:
    if ASM_OPT2[0] == 0:
        return 0
    ins: Inst = b.insts[i]
    if ins.op != "call.direct" or ins.dst < 0:
        return 0
    t: str = ins.typ
    if t != "int" and t != "bool":
        return 0
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return 0
    if m4_unk_tagged(f, ins.dst) == 1:
        return 0
    j: int = i + 1
    skipped: int = 0
    while j < len(b.insts) and skipped < 2:
        if b.insts[j].op != "const.int":
            break
        j += 1
        skipped += 1
    if j >= len(b.insts):
        return 0
    nx: Inst = b.insts[j]
    if m4_is_binop(nx.op) == 0 or nx.dst < 0:
        return 0
    nt: str = nx.typ
    if nt != "int" and nt != "bool":
        return 0
    if len(nx.uses) < 1:
        return 0
    if nx.uses[0] == ins.dst:
        return 1
    if len(nx.uses) > 1 and nx.uses[1] == ins.dst:
        if nx.op == "bin.add" or nx.op == "bin.mul" or nx.op == "bin.and":
            return 1
        if nx.op == "bin.or" or nx.op == "bin.xor":
            return 1
    return 0


def fuse_bin_cmp_branch(f: Func, ins: Inst, nx: Inst, nx2: Inst) -> int:
    if ASM_OPT2[0] == 0:
        return 0
    if m4_is_binop(ins.op) == 0 or ins.dst < 0:
        return 0
    if ins.typ == "float" or ins.typ == "":
        return 0
    if m4_flow_binop(ins.op) == 0:
        return 0
    if m4_is_cmp_op(nx.op) == 0 or len(nx.uses) < 1 or nx.uses[0] != ins.dst:
        return 0
    if nx2.op != "branch" or len(nx2.uses) < 1 or nx2.uses[0] != nx.dst:
        return 0
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return 0
    if m4_unk_tagged(f, ins.dst) == 1:
        return 0
    return 1


def fuse_global(m: Module, f: Func, ins: Inst, nx: Inst) -> int:
    if ASM_OPT2[0] == 0:
        return 0
    if m4_is_binop(ins.op) == 0 or ins.dst < 0:
        return 0
    if ins.typ == "float":
        return 0
    if m4_flow_binop(ins.op) == 0:
        return 0
    if nx.op != "store.global":
        return 0
    if len(nx.uses) < 1 or nx.uses[0] != ins.dst:
        return 0
    if m.tags_on == 1 and nx.gidx >= 0 and nx.gidx < len(m.globals):
        if ty_is_unknown(m.globals[nx.gidx]) == 1:
            return 0
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return 0
    return 1


def fuse_fp_temp(f: Func, ins: Inst, nx: Inst) -> int:
    if ASM_OPT2[0] == 0:
        return 0
    if m4_is_binop(ins.op) == 0 or ins.typ != "float":
        return 0
    if m4_is_binop(nx.op) == 0 or nx.typ != "float":
        return 0
    if m4_simple_fp_binop(ins.op) == 0 or m4_simple_fp_binop(nx.op) == 0:
        return 0
    if ins.dst < 0:
        return 0
    if len(nx.uses) < 1:
        return 0
    if nx.uses[0] != ins.dst and (len(nx.uses) < 2 or nx.uses[1] != ins.dst):
        return 0
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return 0
    return 1


def o2_analyze(m: Module, f: Func) -> None:
    # R61 M4：-O2 后端前置分析（-O0 路径零成本：直返，f.gimm_val 保持空）。
    if ASM_OPT2[0] == 0:
        return
    gimm: list[int] = []
    v: int = 0
    while v < f.nv:
        gimm.append(BIG)
        v += 1
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if ASM_OPT2[0] == 1 and f.is_gen == 0 and hf == 0:
        for bb in f.blocks:
            for ins in bb.insts:
                if ins.op != "const.int":
                    continue
                if ins.dst < 0 or ins.dst >= f.nv:
                    continue
                if ins.ival < -2147483648 or ins.ival > 2147483647:
                    continue
                # P3：unknown dst 的常量不折叠（折叠会跳过 tag 字写入）。
                if f.n_tag_words > 0 and m4_ty_of(f, ins.dst) == "unknown":
                    continue
                gimm[ins.dst] = ins.ival
    f.gimm_val = gimm
    if ASM_OPT2[0] == 1:
        o2_assign_global_vregs(m, f)
        o2_assign_block_temps(m, f)

# ── R61 M4：跨块 vreg 提升（stage0 backend/regalloc_temp.cpp assign_global_vreg_regs）──
# 与槽提升（-O0 频次路径）同一套 callee-saved 池：槽先占 kSlotRegs()[0..n_saved)，
# 跨块 vreg 从 n_saved 起拿剩下的寄存器；无调用函数再从块内临时池借至多 2 个
# （%r8/%r9）。GC 根由运行期 gc_scan_registers（callee-saved 快照）兜底。


def m4_block_succ(f: Func) -> list[list[int]]:
    nb: int = len(f.blocks)
    succ: list[list[int]] = []
    b: int = 0
    while b < nb:
        lst: list[int] = []
        insts: list[Inst] = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 < nb:
                lst.append(b + 1)
        else:
            last: Inst = insts[len(insts) - 1]
            if last.op == "jump":
                if last.tgt >= 0 and last.tgt < nb:
                    lst.append(last.tgt)
            elif last.op == "branch":
                if last.tgt >= 0 and last.tgt < nb:
                    lst.append(last.tgt)
                if last.tgt2 >= 0 and last.tgt2 < nb:
                    lst.append(last.tgt2)
            elif last.op == "return" or last.op == "gen.yield" or last.op == "gen.await" or last.op == "gen.rethrow" or last.op == "gen.done":
                pass
            else:
                if b + 1 < nb:
                    lst.append(b + 1)
        succ.append(lst)
        b += 1
    return succ


def block_loop_depth(f: Func) -> list[int]:
    # stage0 backend/regalloc_loop_depth.h block_loop_depth 逐位复刻。
    nb: int = len(f.blocks)
    depth: list[int] = zero_list(nb)
    if nb == 0:
        return depth
    succ: list[list[int]] = m4_block_succ(f)
    reach: list[list[int]] = []
    b: int = 0
    while b < nb:
        row: list[int] = zero_list(nb)
        work: list[int] = []
        for s in succ[b]:
            work.append(s)
        while len(work) > 0:
            c: int = work[len(work) - 1]
            work.pop()
            if row[c] == 1:
                continue
            row[c] = 1
            for s in succ[c]:
                if row[s] == 0:
                    work.append(s)
        reach.append(row)
        b += 1
    live: list[int] = zero_list(nb)
    live[0] = 1
    b = 1
    while b < nb:
        live[b] = reach[0][b]
        b += 1
    dom: list[list[int]] = []
    b = 0
    while b < nb:
        row: list[int] = []
        k: int = 0
        while k < nb:
            row.append(1)
            k += 1
        dom.append(row)
        b += 1
    dom[0] = zero_list(nb)
    dom[0][0] = 1
    pred: list[list[int]] = []
    b = 0
    while b < nb:
        pred.append([])
        b += 1
    b = 0
    while b < nb:
        for s in succ[b]:
            pred[s].append(b)
        b += 1
    changed: int = 1
    while changed == 1:
        changed = 0
        b = 1
        while b < nb:
            skip: int = 0
            if live[b] == 0 or len(pred[b]) == 0:
                skip = 1
            if skip == 0:
                nd: list[int] = []
                for p in pred[b]:
                    if len(nd) == 0:
                        k = 0
                        while k < nb:
                            nd.append(dom[p][k])
                            k += 1
                    else:
                        k = 0
                        while k < nb:
                            nd[k] = nd[k] & dom[p][k]
                            k += 1
                nd[b] = 1
                same: int = 1
                k = 0
                while k < nb:
                    if nd[k] != dom[b][k]:
                        same = 0
                    k += 1
                if same == 0:
                    dom[b] = nd
                    changed = 1
            b += 1
    header: list[int] = zero_list(nb)
    u: int = 0
    while u < nb:
        if live[u] == 1:
            for v in succ[u]:
                if live[v] == 1 and dom[u][v] == 1:
                    header[v] = 1
        u += 1
    v = 0
    while v < nb:
        if header[v] == 1:
            b = 0
            while b < nb:
                if live[b] == 1:
                    if b == v or (dom[b][v] == 1 and reach[b][v] == 1):
                        depth[b] += 1
                b += 1
        v += 1
    return depth


def m4_temp_reg_op_ok(f: Func, ins: Inst) -> int:
    # stage0 backend/regalloc_temp.cpp temp_reg_op_ok（GPR 池安全性白名单）。
    op: str = ins.op
    if op == "const.int" or op == "const.float" or op == "const.str":
        return 1
    if op == "const.none" or op == "const.big":
        return 1
    if op == "func.addr" or op == "func.code" or op == "mov":
        return 1
    if len(op) > 3 and op[0:3] == "un.":
        return 1
    if m4_is_cmp_op(op) == 1 or op == "load.slot" or op == "store.slot":
        return 1
    if op == "load.global" or op == "store.global":
        return 1
    if op == "len":
        if len(ins.uses) > 0 and m4_ty_of(f, ins.uses[0]) == "unknown":
            return 0
        return 1
    if op == "index.get.unchecked":
        return 0 if vreg_tagged(f, ins.dst) == 1 else 1
    if op == "index.set.unchecked":
        if ins.ival != 1:
            return 0
        if len(ins.uses) > 2:
            ct: str = m4_ty_of(f, ins.uses[2])
            if ct == "" or ct == "unknown":
                return 0
            if ty_is_heap(ct) == 1:
                return 0
        return 1
    if op == "field.get" or op == "field.set":
        return 1
    if op == "slot.addr" or op == "jump" or op == "branch" or op == "return":
        return 1
    if op == "index.get":
        # 带标签的下标装载可能调用 pa_any_load_tag，不能跨越它分配临时寄存器。
        return 0 if m4_ty_of(f, ins.uses[0]) == "str" or ty_is_unknown(ins.typ) == 1 else 1
    if m4_is_binop(op) == 1:
        if ins.typ == "str":
            return 0
        if op == "bin.add" or op == "bin.sub" or op == "bin.mul":
            return 1
        if op == "bin.and" or op == "bin.or" or op == "bin.xor":
            return 1
        if op == "bin.shl" or op == "bin.shr":
            return 1
        if op == "bin.div":
            if ins.typ == "float":
                return 1
            return 0
        return 0
    if op == "convert":
        if ins.typ == "bool" or ins.typ == "int" or ins.typ == "float":
            return 1
        return 0
    return 0


def m4_is_float_or_unk(f: Func, v: int) -> int:
    # stage0 regalloc_temp.cpp 跨块 vreg 提升/块内临时寄存器候选排除
    # kind = Float / Unknown / Optional。R74：自举 IR 文本里显式联合/可选类型写成
    # "A | B" / "T | None"（不是 "optional[...]"），必须按同一 TyKind 口径排除，
    # 否则这些 vreg 会抢走寄存器（r60_it_zip_longest 的 %96/%189 = "int | None"）。
    t: str = m4_ty_of(f, v)
    if t == "float" or t == "unknown":
        return 1
    if m4_is_optional_ty(t) == 1:
        return 1
    if ty_union_domain(t) == 1:
        return 1
    if len(t) >= 8 and t[0:8] == "optional":
        return 1
    return 0


def o2_assign_global_vregs(m: Module, f: Func) -> None:
    nv: int = f.nv
    if nv == 0:
        return
    if f.is_gen == 1:
        return
    m.handler_flags
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf == 1:
        return
    vreg_reg: list[str] = []
    v: int = 0
    while v < nv:
        vreg_reg.append("")
        v += 1
    f.o2_vreg_reg = vreg_reg
    # RcMark 水位 vreg 必须留在栈槽（跨整个函数存活，寄存器会与槽复用冲突）。
    rc_mark: list[int] = zero_list(nv)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "call.rt" and ins.rt == "pa_rc_mark" and ins.dst >= 0 and ins.dst < nv:
                rc_mark[ins.dst] = 1
    depth: list[int] = block_loop_depth(f)
    weight: list[int] = zero_list(nv)
    b: int = 0
    while b < len(f.blocks):
        d: int = depth[b]
        w: int = 1
        k: int = 0
        while k < d and k < 4:
            w = w * 10
            k += 1
        for ins in f.blocks[b].insts:
            for r in ins.uses:
                if r >= 0 and r < nv:
                    weight[r] += w
        b += 1
    # R74 M4：生产档 RA_SLOTALIAS（只读槽 load 别名，stage0 默认开）。
    aliased: list[int] = ra2_slot_alias(f)
    cand_v: list[int] = []
    cand_w: list[int] = []
    v = 0
    while v < nv:
        skip: int = 0
        if aliased[v] == 1:
            skip = 1
        if f.cross_block[v] == 0:
            skip = 1
        if f.gimm_val[v] != BIG:
            skip = 1
        if m4_is_float_or_unk(f, v) == 1:
            skip = 1
        if f.use_count[v] == 0 or f.def_block[v] < 0:
            skip = 1
        if rc_mark[v] == 1:
            skip = 1
        if skip == 0:
            cand_v.append(v)
            cand_w.append(weight[v])
        v += 1
    # 按 (权重降序, vreg 升序) 排序（插入排序；候选数很小）。
    i: int = 1
    while i < len(cand_v):
        j: int = i
        while j > 0:
            a3: int = j - 1
            swap2: int = 0
            if cand_w[j] > cand_w[a3]:
                swap2 = 1
            elif cand_w[j] == cand_w[a3] and cand_v[j] < cand_v[a3]:
                swap2 = 1
            if swap2 == 1:
                tn: int = cand_w[j]
                cand_w[j] = cand_w[a3]
                cand_w[a3] = tn
                tv: int = cand_v[j]
                cand_v[j] = cand_v[a3]
                cand_v[a3] = tv
                j -= 1
            else:
                j = 0
        i += 1
    pool: list[str] = []
    # R62 M4：形参入口寄存器直通的实参寄存器必须从块内临时池摘掉（stage0
    # regalloc_temp.cpp 的 erase_if）——否则临时值会覆盖形参原值。
    block_pool: list[str] = ["%r8", "%r9"]
    for rg in block_pool:
        keep: int = 1
        for pr in f.pin_entry:
            if pr != "" and pr == rg:
                keep = 0
        if keep == 1:
            pool.append(rg)
    nxt: int = f.n_saved
    ci: int = 0
    while ci < len(cand_v) and nxt < MAX_SLOT_REGS:
        f.o2_vreg_reg[cand_v[ci]] = SLOT_REGS[nxt]
        nxt += 1
        ci += 1
    # 无调用函数：块内临时池再给至多 2 个跨块值（stage0 同判据）。
    call_free: int = 1
    for bb in f.blocks:
        for ins in bb.insts:
            if m4_temp_reg_op_ok(f, ins) == 0:
                call_free = 0
    if call_free == 1:
        used: int = 0
        while ci < len(cand_v) and used < 2 and used < len(pool):
            f.o2_vreg_reg[cand_v[ci]] = pool[used]
            ci += 1
            used += 1
        if used > 0:
            rest: list[str] = []
            k = used
            while k < len(pool):
                rest.append(pool[k])
                k += 1
            pool = rest
    # ── 跨块浮点 vreg 提升（stage0 regalloc_temp.cpp assign_global_vreg_regs：
    # 只在无调用函数里做。xmm8-15 是 caller-saved，有调用就要每点 spill/reload，
    # 实测负收益，故门禁 call_free）。池起点接在已提升的浮点命名槽之后。
    if call_free == 1:
        fp_base: int = len(f.fp_slots)
        if fp_base < len(FP_SLOT_REGS):
            fc_v: list[int] = []
            fc_w: list[int] = []
            v2: int = 0
            while v2 < nv:
                skip2: int = 0
                if f.cross_block[v2] == 0 or f.o2_vreg_reg[v2] != "":
                    skip2 = 1
                if m4_ty_of(f, v2) != "float":
                    skip2 = 1
                if f.use_count[v2] == 0 or f.def_block[v2] < 0:
                    skip2 = 1
                if skip2 == 0:
                    fc_v.append(v2)
                    fc_w.append(weight[v2])
                v2 += 1
            i2b: int = 1
            while i2b < len(fc_v):
                j2b: int = i2b
                while j2b > 0:
                    a4: int = j2b - 1
                    sw: int = 0
                    if fc_w[j2b] > fc_w[a4]:
                        sw = 1
                    elif fc_w[j2b] == fc_w[a4] and fc_v[j2b] < fc_v[a4]:
                        sw = 1
                    if sw == 1:
                        tn2: int = fc_w[j2b]
                        fc_w[j2b] = fc_w[a4]
                        fc_w[a4] = tn2
                        tv2: int = fc_v[j2b]
                        fc_v[j2b] = fc_v[a4]
                        fc_v[a4] = tv2
                        j2b -= 1
                    else:
                        j2b = 0
                i2b += 1
            used_fp: int = 0
            k9: int = 0
            while k9 < len(fc_v) and fp_base + used_fp < len(FP_SLOT_REGS):
                f.o2_vreg_reg[fc_v[k9]] = FP_SLOT_REGS[fp_base + used_fp]
                used_fp += 1
                k9 += 1
    # caller-saved 变量池（stage0 PYADAMAS_RA_CALLER，默认关；门控在 ra_caller_assign 内）。
    ra_caller_assign(f, cand_v, ci)
    f.o2_block_pool = pool
    if nxt != f.n_saved:
        f.n_saved = nxt
        regs: list[str] = []
        k = 0
        while k < nxt:
            regs.append(SLOT_REGS[k])
            k += 1
        f.saved_regs = regs
        # 帧布局随 n_saved 重算（stage0 Frame::layout 同口径）。
        total: int = f.n_named + f.n_vreg_slots + f.n_tag_words + f.rec_words
        fixed: int = 8 * nxt + f.out_bytes
        p: int = 8 * total
        while ((fixed + p) & 15) != 8:
            p += 8
        f.locals = p
        f.pad = f.out_bytes + p
        f.bytes = 8 * nxt + f.pad

def m4_fp_temp_op_ok(f: Func, ins: Inst) -> int:
    # stage0 backend/ops_cmp.cpp fp_temp_op_ok（xmm3-7 池安全性白名单）。
    op: str = ins.op
    if m4_is_binop(op) == 1:
        if ins.typ == "str":
            return 0
        fp: int = 0
        if ins.typ == "float":
            fp = 1
        if op == "bin.add" or op == "bin.sub" or op == "bin.mul":
            return 1
        if op == "bin.and" or op == "bin.or" or op == "bin.xor":
            return 1
        if op == "bin.shl" or op == "bin.shr":
            return 1
        if op == "bin.div":
            return 1
        if op == "bin.mod" or op == "bin.floordiv":
            if fp == 1:
                return 0
            return 1
        return 0
    if len(op) > 3 and op[0:3] == "un.":
        return 1
    if m4_is_cmp_op(op) == 1 or op == "convert":
        return 1
    return m4_temp_reg_op_ok(f, ins)


def m4_gpr_inplace_ok(ins: Inst) -> int:
    if m4_is_binop(ins.op) == 0:
        return 0
    if ins.op == "bin.add" or ins.op == "bin.sub" or ins.op == "bin.mul":
        return 1
    if ins.op == "bin.and" or ins.op == "bin.or" or ins.op == "bin.xor":
        return 1
    if ins.op == "bin.shl" or ins.op == "bin.shr":
        return 1
    return 0


def m4_fp_inplace_ok(ins: Inst) -> int:
    if ins.typ != "float":
        return 0
    if ins.op == "bin.add" or ins.op == "bin.sub" or ins.op == "bin.mul":
        return 1
    if ins.op == "bin.div":
        return 1
    return 0


def m4_alloc_ranges(f: Func, vreg_reg: list[str], def_pos: list[int],
                    def_inst: list[Inst], last_use: list[int],
                    ranges: list[list[int]], pool: list[str], fp_mode: int) -> None:
    # stage0 backend/regalloc_temp.cpp assign_block_temp_regs 的 allocate lambda：
    # 区间按 (start, end) 排序（libstdc++ std::sort 语义，std_sort_ranges 复刻），
    # 线性扫描池；带「拷贝合并」提示（左操作数最后使用就在本指令时沿用其寄存器）。
    nv: int = f.nv
    rs_s: list[int] = []
    rs_e: list[int] = []
    rs_v: list[int] = []
    r: int = 0
    while r < len(ranges):
        rs_v.append(ranges[r][2])
        rs_s.append(ranges[r][0])
        rs_e.append(ranges[r][1])
        r += 1
    order: list[int] = []
    k: int = 0
    while k < len(rs_v):
        order.append(k)
        k += 1
    std_sort_ranges(order, rs_s, rs_e)
    until: list[int] = neg_list(len(pool))
    k = 0
    while k < len(order):
        idx: int = order[k]
        v: int = rs_v[idx]
        start: int = rs_s[idx]
        end: int = rs_e[idx]
        pick: int = -1
        di: Inst = def_inst[v]
        ok_ip: int = 0
        if fp_mode == 0:
            ok_ip = m4_gpr_inplace_ok(di)
        else:
            ok_ip = m4_fp_inplace_ok(di)
        if ok_ip == 1:
            a: int = -1
            if len(di.uses) > 0:
                a = di.uses[0]
            if a >= 0 and a < nv:
                lu: int = last_use[a]
                if lu == start and vreg_reg[a] != "" and f.cross_block[a] == 0:
                    i2: int = 0
                    while i2 < len(pool):
                        if pool[i2] == vreg_reg[a] and until[i2] <= start:
                            pick = i2
                            break
                        i2 += 1
        if pick < 0:
            i2 = 0
            while i2 < len(pool):
                if until[i2] < start:
                    if pick < 0 or until[i2] >= until[pick]:
                        pick = i2
                i2 += 1
        if pick < 0:
            k += 1
            continue
        vreg_reg[v] = pool[pick]
        if end > until[pick]:
            until[pick] = end
        k += 1


def o2_assign_block_temps(m: Module, f: Func) -> None:
    nv: int = f.nv
    if nv == 0 or f.is_gen == 1:
        return
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf == 1:
        return
    vreg_reg: list[str] = f.o2_vreg_reg
    pool: list[str] = f.o2_block_pool
    fp_pool: list[str] = []
    fp_pool.append("%xmm3")
    fp_pool.append("%xmm4")
    fp_pool.append("%xmm5")
    fp_pool.append("%xmm6")
    fp_pool.append("%xmm7")
    bi: int = 0
    while bi < len(f.blocks):
        b: Block = f.blocks[bi]
        safe: int = 1
        fp_safe: int = 1
        for ins in b.insts:
            if m4_temp_reg_op_ok(f, ins) == 0:
                safe = 0
            if m4_fp_temp_op_ok(f, ins) == 0:
                fp_safe = 0
        if safe == 0 and fp_safe == 0:
            bi += 1
            continue
        def_pos: list[int] = neg_list(nv)
        last_use: list[int] = neg_list(nv)
        def_inst: list[Inst] = []
        k: int = 0
        while k < nv:
            def_inst.append(b.insts[0])
            k += 1
        pos: int = 0
        for ins in b.insts:
            for r in ins.uses:
                if r < 0 or r >= nv:
                    continue
                last_use[r] = pos
            if ins.dst >= 0 and ins.dst < nv:
                def_pos[ins.dst] = pos
                def_inst[ins.dst] = ins
            pos += 1
        if safe == 1:
            ranges: list[list[int]] = []
            v: int = 0
            while v < nv:
                skip: int = 0
                if def_pos[v] < 0:
                    skip = 1
                if f.cross_block[v] == 1:
                    skip = 1
                if last_use[v] < 0:
                    skip = 1
                if m4_is_float_or_unk(f, v) == 1:
                    skip = 1
                di2: Inst = def_inst[v]
                if di2.op == "const.int" or di2.op == "const.none":
                    skip = 1
                if di2.op == "load.slot":
                    skip = 1
                if skip == 0:
                    rg: list[int] = []
                    rg.append(def_pos[v])
                    rg.append(last_use[v])
                    rg.append(v)
                    ranges.append(rg)
                v += 1
            if len(pool) > 0 and len(ranges) > 0:
                m4_alloc_ranges(f, vreg_reg, def_pos, def_inst, last_use, ranges, pool, 0)
        if fp_safe == 1:
            fp_ranges: list[list[int]] = []
            v = 0
            while v < nv:
                skip = 0
                if def_pos[v] < 0:
                    skip = 1
                if f.cross_block[v] == 1:
                    skip = 1
                if last_use[v] < 0:
                    skip = 1
                if m4_ty_of(f, v) != "float":
                    skip = 1
                di2 = def_inst[v]
                okop: int = 0
                if m4_is_binop(di2.op) == 1:
                    okop = 1
                if len(di2.op) > 3 and di2.op[0:3] == "un.":
                    okop = 1
                if di2.op == "convert" or di2.op == "const.float" or di2.op == "mov":
                    okop = 1
                if okop == 0:
                    skip = 1
                if skip == 0:
                    rg2: list[int] = []
                    rg2.append(def_pos[v])
                    rg2.append(last_use[v])
                    rg2.append(v)
                    fp_ranges.append(rg2)
                v += 1
            if len(fp_ranges) > 0:
                m4_alloc_ranges(f, vreg_reg, def_pos, def_inst, last_use, fp_ranges, fp_pool, 1)
        bi += 1
    v = 0
    while v < nv:
        if vreg_reg[v] != "":
            f.mop_vreg[v] = vreg_reg[v]
        v += 1

O2_FUSE_GIDX: list[int] = [-1]


def o2_need_zero(m: Module, f: Func) -> list[int]:
    # 序言清零过滤：-O2 且非 has_handlers 时用 stage0 slots_needing_zero。
    if ASM_OPT2[0] == 0:
        return []
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf == 1:
        return []
    return slots_needing_zero(f)


def o2_store_fuse_extra(f: Func, ins: Inst, s: int) -> int:
    # can_fuse 的 O2 部分：非提升槽也允许直接写槽内存；GC/异常展开依赖的槽
    # 与浮点类别不匹配的槽拒绝（backend/fuse.cpp can_fuse）。
    if ASM_OPT2[0] == 0:
        return 0
    # R64 M4：生成器函数沿用上一个非生成器函数残留的 gc_scan_slot_
    # （stage0 can_fuse 的 gc_slot_fwd 例外只放行 str IndexLoad，本语料不命中）。
    if f.is_gen == 1:
        k0: int = 0
        while k0 < len(f.gc_scan_slots):
            if f.gc_scan_slots[k0] == s:
                return 0
            k0 += 1
    k: int = 0
    while k < len(f.owned):
        if f.owned[k] == s:
            return 0
        k += 1
    k = 0
    while k < len(f.scan):
        if f.scan[k] == s:
            return 0
        k += 1
    if is_fp_ty(f.vtypes[ins.dst]) != is_fp_ty(f.slot_ty[s]):
        return 0
    return 1


def o2_imm_only(f: Func, ins: Inst) -> int:
    # 多次使用的 int32 常量是否已进 global_imm（一条指令都不发）。
    if ASM_OPT2[0] == 0:
        return 0
    if ins.op != "const.int" or ins.dst < 0:
        return 0
    if ins.dst < len(f.gimm_val) and f.gimm_val[ins.dst] != BIG:
        return 1
    return 0


def o2_fuse_plan(st: EmitState, m: Module, f: Func, b: Block, i: int,
                 fused_slot: int) -> int:
    # 返回：0 无 / 1 结果留 %rax / 2 结果留 %xmm1 / 3 结果留 %rax 且融合
    # store.global（gidx 存 O2_FUSE_GIDX）。判据见 backend/fuse.cpp。
    if ASM_OPT2[0] == 0 or fused_slot >= 0:
        return 0
    ins: Inst = b.insts[i]
    if (ins.op == "index.get" or ins.op == "index.get.unchecked") and vreg_tagged(f, ins.dst) == 1:
        return 0
    if i + 2 < len(b.insts):
        if fuse_bin_cmp_branch(f, ins, b.insts[i + 1], b.insts[i + 2]) == 1:
            st.dst_loc = "%rax"
            return 1
    if i + 1 < len(b.insts):
        if fuse_int_bin_temp(f, ins, b.insts[i + 1]) == 1:
            st.dst_loc = "%rax"
            return 1
        if fuse_bin_value_use(f, ins, b.insts[i + 1]) == 1:
            st.dst_loc = "%rax"
            return 1
        if fuse_str_convert_arg(f, ins, b.insts[i + 1]) == 1:
            st.dst_loc = "%rax"
            return 1
    if fuse_call_result_bin(f, b, i) == 1:
        st.dst_loc = "%rax"
        return 1
    if i + 1 < len(b.insts):
        if fuse_global(m, f, ins, b.insts[i + 1]) == 1:
            st.dst_loc = "%rax"
            O2_FUSE_GIDX[0] = b.insts[i + 1].gidx
            return 3
    if i + 2 < len(b.insts):
        if fuse_fp_temp(f, ins, b.insts[i + 1]) == 1:
            if fuse_fp_temp(f, b.insts[i + 1], b.insts[i + 2]) == 0:
                # stage0 gen_block.cpp 的 dst_coalesced 门禁：目标寄存器已与左操作
                # 数合并（块内临时池拷贝合并）时就地算，不借 %xmm1 中转。
                clsd: int = 0
                if ins.dst >= 0 and ins.dst < len(f.o2_vreg_reg) and len(ins.uses) > 0:
                    a0: int = ins.uses[0]
                    if (a0 >= 0 and a0 < len(f.o2_vreg_reg) and f.o2_vreg_reg[ins.dst] != "" and
                            f.o2_vreg_reg[ins.dst] == f.o2_vreg_reg[a0]):
                        clsd = 1
                if clsd == 0:
                    st.dst_loc = "%xmm1"
                    return 2
    return 0


def o2_fuse_after(st: EmitState, m: Module, f: Func, ins: Inst, code: int) -> int:
    # 融合结果落位：设置消费者可见的别名；返回 1 表示紧跟的 store.global
    # 已被融合发射（调用方需 i += 2）。
    if code == 1 or code == 3:
        st.alias[ins.dst] = "%rax"
        st.alias_gen[ins.dst] = st.gen
        st.alias_set.append(ins.dst)
    elif code == 2:
        st.alias[ins.dst] = "%xmm1"
        st.alias_gen[ins.dst] = st.gen
        st.alias_set.append(ins.dst)
    if code == 3:
        emit2(st, "movq", "%rax", global_sym(m, O2_FUSE_GIDX[0]) + "(%rip)")
        return 1
    return 0

def o2_frame_owned_overrides(f: Func) -> list[int]:
    # R63 M4 RA：-O2 帧记录 owned 清单按 lower 进程内交出的 slot_owned 静态标记
    # 重建（stage0 IRFunction::new_slot 默认「堆即 owned」，只读堆形参/借用槽
    # 置 0；IR dump 不含该 flag）。-O2 优化会把槽的 RC 记账删除，文本启发式
    # （load.slot + rc_dec 相邻对）无法再分辨 owned 与借用槽，故用精确池。
    # 返回 [] = 无覆盖（-O0 契约路径），调用方回退原启发式。内联追加的槽超出
    # 池长时也回退启发式（池只含 lower 期基础槽）。
    out: list[int] = []
    if ASM_OPT2[0] != 1:
        return out
    ov: list[int] = lower_owned_flags(f.idx)
    n: int = len(ov)
    if n > f.n_named:
        n = f.n_named
    i: int = 0
    while i < n:
        out.append(ov[i])
        i += 1
    # R67 M4：内联追加槽的 owned 清单（opt_inline 交接；C++ inline_at 把
    # callee.slot_owned 随槽拷进调用方）。池只覆盖 inline 追加段（含
    # self_unroll 的标量槽），之后的其它 pass 追加槽仍走文本启发式。
    eo: list[int] = inl_ext_owned(f.idx)
    i = 0
    while i < len(eo):
        out.append(eo[i])
        i += 1
    return out

def o2_int_inplace_div(st: EmitState, d: str, sa: str, sb: str, bop: int) -> int:
    # R63 M4 RA：目标位置就是左操作数寄存器时，正 2 的幂除数/取模就地算
    # （stage0 backend/ops.cpp gen_bin 的 opt_>=2 && INT_INPLACE_DIV 段）：
    # `n = n // 2` 从 mov/sar/mov 三条变一条 sarq。只接 >1 的正 2 的幂；
    # 上限与 DIVPOW2WIDE 同口径（2^31）。返回 1 = 已发射。
    if ASM_OPT2[0] != 1 or len(d) == 0 or d[0] != "%" or sa != d:
        return 0
    sv: list[int] = imm_parse(sb)
    if sv[0] != 1:
        return 0
    cdiv: int = sv[1]
    if cdiv <= 1 or cdiv > 2147483648 or (cdiv & (cdiv - 1)) != 0:
        return 0
    if bop == BIN_MOD:
        emit_imm_i(st, "andq", cdiv - 1, d)
    else:
        emit_imm_i(st, "sarq", pow2_log2_i(cdiv), d)
    return 1

def o2_commutative_swap(st: EmitState, d: str, sa: str, sb: str, bop: int,
                        mn: str) -> int:
    # R63 M4 RA：右操作数已经在 %rax（紧邻 CallDirect 返回值经 alias 传进来）时，
    # 交换律 Bin 把两个操作数换过来就地算（stage0 backend/ops.cpp gen_bin 同段）：
    # `mov 槽,%rax; imul %rax,%rax`（语义错）→ `imul 槽,%rax`，且省一条 mov。
    if ASM_OPT2[0] != 1 or sb != "%rax" or sa == "%rax":
        return 0
    if (bop != BIN_ADD and bop != BIN_MUL and bop != BIN_BITAND and
            bop != BIN_BITOR and bop != BIN_BITXOR):
        return 0
    emit2(st, mn, sa, "%rax")
    move_to(st, d, "%rax")
    return 1

def gsl_carry(m: Module, f: Func, owned: list[int], scan: list[int]) -> None:
    # R64 M4：复刻 stage0 can_fuse 的 gc_scan_slot_ 跨函数残留语义
    # （backend/block.cpp 的生成器分支 assign 空 slot_reg 但**不重置**
    # gc_scan_slot_；非生成器函数该数组最终 = frame_.owned + frame_.scan，
    # 即 owned/scan 并集；生成器沿用上一个非生成器函数的值）。
    if f.is_gen == 1:
        f.gc_scan_slots = m.gc_scan_slots
        return
    gsl: list[int] = []
    gsi: int = 0
    while gsi < len(owned):
        gsl.append(owned[gsi])
        gsi += 1
    gsi = 0
    while gsi < len(scan):
        gsl.append(scan[gsi])
        gsi += 1
    m.gc_scan_slots = gsl
