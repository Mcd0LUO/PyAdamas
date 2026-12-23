# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2.py —— M4 新增段（global_imm / 跨块 vreg 提升 / 块内临时寄存器 /
# -O2 相邻融合判据）。
# 顺序契约：asm_analysis.py → asm_o2a.py → asm_o2.py → asm_emit_alu.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def slots_needing_zero(f: Func) -> list[int]:
    # stage0 cpp-final:src/backend/impl.cpp slots_needing_zero（opt_level>=2 且非 has_handlers 时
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
        if not insts:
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
    changed: bool = True
    while changed:
        changed = False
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
                    changed = True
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
        if ty_is_heap(f.types, f.slot_ty[s]):
            need[s] = 1
        s += 1
    return need

# ── M4：-O2 指令选择融合（stage0 cpp-final:src/backend/fuse.cpp + gen_block.cpp 的 opt_>=2 门控）──
# 这些融合让「单次使用的生产者结果」留在 %rax / %xmm1，消费者直接从那里读，
# 跳过「结果先落 vreg 栈槽、消费者再读回来」的往返。判据全部只看 IR 结构，
# 与 canonical -O0 契约开关无关（不受 SIMPLIFY_ENV 影响）。



def m4_is_cmp_op(op: str) -> bool:
    if len(op) >= 4 and op.startswith("cmp."):
        return True
    return op == "cmp"


def m4_ty_of(f: Func, v: int) -> str:
    if v < 0 or v >= len(f.vtypes):
        return ""
    return f.vtypes[v]


def m4_unk_tagged(f: Func, v: int) -> bool:
    # stage0 的 tag_.tags_enabled && is_unk_ty(ty_of(v))：unknown 值走 tag 搬运，
    # 跳过 vreg 栈槽写入会漏 tag，保守拒绝。
    if f.n_tag_words > 0 and m4_ty_of(f, v) == "unknown":
        return True
    return False


def m4_is_binop(op: str) -> bool:
    if len(op) > 4 and op.startswith("bin."):
        return True
    return False


# Operations whose result can replace an input GPR. Division-like ops
# have separate constraints for forwarding, scratch registers and floats.
def m4_gpr_binop(op: str) -> int:
    if op in ("bin.add", "bin.sub", "bin.mul"):
        return 1
    if op in ("bin.and", "bin.or", "bin.xor"):
        return 1
    if op in ("bin.shl", "bin.shr"):
        return 1
    return 0


def m4_flow_binop(op: str) -> bool:
    if m4_gpr_binop(op) == 1:
        return True
    if op in ("bin.div", "bin.mod", "bin.floordiv"):
        return True
    return False


def m4_simple_fp_binop(op: str) -> int:
    if op in ("bin.add", "bin.sub", "bin.mul", "bin.div"):
        return 1
    return 0


def fuse_int_bin_temp(f: Func, ins: Inst, nx: Inst) -> bool:
    if f.plan.opt2 == 0:
        return False
    if not m4_is_binop(ins.op) or ins.dst < 0:
        return False
    if not m4_is_binop(nx.op) or nx.dst < 0:
        return False
    if ins.typ == "float" or ins.typ == "":
        return False
    if nx.typ == "float" or nx.typ == "":
        return False
    if len(nx.uses) < 1 or nx.uses[0] != ins.dst:
        return False
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return False
    if m4_unk_tagged(f, ins.dst):
        return False
    return True


def fuse_bin_value_use(f: Func, ins: Inst, nx: Inst) -> bool:
    if f.plan.opt2 == 0:
        return False
    if not m4_is_binop(ins.op) or ins.dst < 0:
        return False
    t: str = ins.typ
    if t not in ("int", "bool"):
        return False
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return False
    if m4_unk_tagged(f, ins.dst):
        return False
    if nx.op == "return":
        if len(nx.uses) > 0 and nx.uses[0] == ins.dst:
            return True
        return False
    if nx.op == "call.direct":
        # 直调 tag 数组先于寄存器实参写入；动态 tag 的内存复制会借用 %rax。
        # 若让算术结果只留在 %rax，会把 tag 当实参（pprint 的 level + 1）。
        for v in nx.uses:
            if vreg_tagged(f, v) == 1:
                return False
        return ins.dst in nx.uses
    if nx.op == "convert" and len(nx.uses) > 0 and nx.uses[0] == ins.dst:
        # 整数 Bin 结果只被紧邻的 str(int) 消费（快/慢路径都先搬实参）。
        return nx.typ == "str"
    return False


def fuse_str_convert_arg(f: Func, ins: Inst, nx: Inst) -> bool:
    if f.plan.opt2 == 0:
        return False
    if ins.op != "convert" or ins.dst < 0:
        return False
    if ins.typ != "str":
        return False
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return False
    if nx.op != "call.rt":
        return False
    k: int = 0
    while k < len(nx.uses):
        if nx.uses[k] == ins.dst:
            return True
        k += 1
    return False


def fuse_call_result_bin(f: Func, b: Block, i: int) -> bool:
    if f.plan.opt2 == 0:
        return False
    ins: Inst = b.insts[i]
    if (ins.op != "call.direct" and ins.op != "index.get") or ins.dst < 0:
        return False
    t: str = ins.typ
    if t not in ("int", "bool"):
        return False
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return False
    if m4_unk_tagged(f, ins.dst):
        return False
    j: int = i + 1
    # Both checked element loads and the slow helper deliver an untagged
    # machine integer in RAX. Only forward to the immediate consumer.
    if ins.op == "index.get":
        if j >= len(b.insts) or f.def_count[ins.dst] != 1 or len(ins.uses) != 2:
            return False
        consumer: Inst = b.insts[j]
        if len(consumer.uses) != 2:
            return False
        if cmp_kind(consumer.op) >= 0 and consumer.uses[0] == ins.dst and can_fuse_branch_f(f, consumer):
            return True
        if consumer.op not in ["bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or", "bin.xor"]:
            return False
    skipped: int = 0
    while j < len(b.insts) and skipped < 2:
        if b.insts[j].op != "const.int":
            break
        j += 1
        skipped += 1
    if j >= len(b.insts):
        return False
    nx: Inst = b.insts[j]
    if not m4_is_binop(nx.op) or nx.dst < 0:
        return False
    nt: str = nx.typ
    if nt not in ("int", "bool"):
        return False
    if len(nx.uses) < 1:
        return False
    if nx.uses[0] == ins.dst:
        return True
    if len(nx.uses) > 1 and nx.uses[1] == ins.dst:
        if nx.op == "bin.add" or nx.op == "bin.mul" or nx.op == "bin.and":
            return True
        if nx.op == "bin.or" or nx.op == "bin.xor":
            return True
    return False


def fuse_bin_cmp_branch(f: Func, ins: Inst, nx: Inst, nx2: Inst) -> bool:
    if f.plan.opt2 == 0:
        return False
    if not m4_is_binop(ins.op) or ins.dst < 0:
        return False
    if ins.typ == "float" or ins.typ == "":
        return False
    if not m4_flow_binop(ins.op):
        return False
    if not m4_is_cmp_op(nx.op) or len(nx.uses) < 1 or nx.uses[0] != ins.dst:
        return False
    if nx2.op != "branch" or len(nx2.uses) < 1 or nx2.uses[0] != nx.dst:
        return False
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return False
    if m4_unk_tagged(f, ins.dst):
        return False
    return True


def fuse_global(m: Module, f: Func, ins: Inst, nx: Inst) -> bool:
    if m.plan.opt2 == 0:
        return False
    if not m4_is_binop(ins.op) or ins.dst < 0:
        return False
    if ins.typ == "float":
        return False
    if not m4_flow_binop(ins.op):
        return False
    if nx.op != "store.global":
        return False
    if len(nx.uses) < 1 or nx.uses[0] != ins.dst:
        return False
    if m.tags_on == 1 and nx.gidx >= 0 and nx.gidx < len(m.globals):
        if ty_is_unknown(m.globals[nx.gidx]):
            return False
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return False
    return True


def fuse_fp_temp(f: Func, ins: Inst, nx: Inst) -> bool:
    if f.plan.opt2 == 0:
        return False
    if not m4_is_binop(ins.op) or ins.typ != "float":
        return False
    if not m4_is_binop(nx.op) or nx.typ != "float":
        return False
    if m4_simple_fp_binop(ins.op) == 0 or m4_simple_fp_binop(nx.op) == 0:
        return False
    if ins.dst < 0:
        return False
    if len(nx.uses) < 1:
        return False
    if nx.uses[0] != ins.dst and (len(nx.uses) < 2 or nx.uses[1] != ins.dst):
        return False
    if f.use_count[ins.dst] != 1 or f.cross_block[ins.dst] != 0:
        return False
    return True


def o2_analyze(m: Module, f: Func) -> None:
    # M4：-O2 后端前置分析（-O0 路径零成本：直返，f.gimm_val 保持空）。
    if m.plan.opt2 == 0:
        return
    gimm: list[int] = []
    v: int = 0
    while v < f.nv:
        gimm.append(BIG)
        v += 1
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if m.plan.opt2 == 1 and f.is_gen == 0 and hf == 0:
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
    if m.plan.opt2 == 1:
        o2_assign_global_vregs(m, f)
        o2_assign_block_temps(m, f)
        if f.self_rec == 1 and f.is_gen == 0 and hf == 0 and m.plan.linear_ra == 1:
            compact_self_frame(m, f)

# ── M4：跨块 vreg 提升（stage0 cpp-final:src/backend/regalloc_temp.cpp assign_global_vreg_regs）──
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
        if not insts:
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
    # stage0 cpp-final:src/backend/regalloc_loop_depth.h block_loop_depth 逐位复刻。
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
        while work:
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
    changed: bool = True
    while changed:
        changed = False
        b = 1
        while b < nb:
            skip: bool = False
            if live[b] == 0 or len(pred[b]) == 0:
                skip = True
            if not skip:
                nd: list[int] = []
                for p in pred[b]:
                    if not nd:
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
                same: bool = True
                k = 0
                while k < nb:
                    if nd[k] != dom[b][k]:
                        same = False
                    k += 1
                if not same:
                    dom[b] = nd
                    changed = True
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
    # stage0 cpp-final:src/backend/regalloc_temp.cpp temp_reg_op_ok（GPR 池安全性白名单）。
    op: str = ins.op
    if op in ("const.int", "const.float", "const.str"):
        return 1
    if op in ("const.none", "const.big"):
        return 1
    if op in ("func.addr", "func.code", "mov"):
        return 1
    if len(op) > 3 and op.startswith("un."):
        return 1
    if m4_is_cmp_op(op) or op == "load.slot" or op == "store.slot":
        return 1
    if op in ("load.global", "store.global"):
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
            if ct in ("", "unknown"):
                return 0
            if ty_is_heap(f.types, ct):
                return 0
        return 1
    if op in ("field.get", "field.set"):
        return 1
    if op in ("slot.addr", "jump", "branch", "return"):
        return 1
    if op == "index.get":
        # 带标签的下标装载可能调用 pa_any_load_tag，不能跨越它分配临时寄存器。
        return 0 if m4_ty_of(f, ins.uses[0]) == "str" or ty_is_unknown(ins.typ) else 1
    if m4_is_binop(op):
        if ins.typ == "str":
            return 0
        if m4_gpr_binop(op) == 1:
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


def m4_is_float_or_unk(f: Func, v: int) -> bool:
    # stage0 regalloc_temp.cpp 跨块 vreg 提升/块内临时寄存器候选排除
    # kind = Float / Unknown / Optional。自举 IR 文本里显式联合/可选类型写成
    # "A | B" / "T | None"（不是 "optional[...]"），必须按同一 TyKind 口径排除，
    # 否则这些 vreg 会抢走寄存器（r60_it_zip_longest 的 %96/%189 = "int | None"）。
    t: str = m4_ty_of(f, v)
    if t in ("float", "unknown"):
        return True
    if m4_is_optional_ty(t):
        return True
    if ty_union_domain(t) == 1:
        return True
    if len(t) >= 8 and t.startswith("optional"):
        return True
    return False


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
                    # Loop-invariant integer limits can feed both loop tests
                    # and address calculations. Prefer them to equally hot
                    # temporaries confined to the loop body.
                    if (f.plan.linear_ra == 1 and d > 0 and f.cross_block[r] == 1 and
                            f.def_count[r] == 1 and f.def_block[r] >= 0 and depth[f.def_block[r]] < d and
                            f.vtypes[r] == "int" and m4_is_cmp_op(ins.op)):
                        weight[r] += w
        b += 1
    # Keep edge-defined values in their common stack home.
    aliased: list[int] = ra2_slot_alias(f)
    cand_v: list[int] = []
    cand_w: list[int] = []
    v = 0
    while v < nv:
        skip: bool = False
        if aliased[v] == 1:
            skip = True
        if f.cross_block[v] == 0 or f.def_count[v] != 1:
            skip = True
        if f.gimm_val[v] != BIG:
            skip = True
        if m4_is_float_or_unk(f, v):
            skip = True
        if f.use_count[v] == 0 or f.def_block[v] < 0:
            skip = True
        if rc_mark[v] == 1:
            skip = True
        if not skip:
            cand_v.append(v)
            cand_w.append(weight[v])
        v += 1
    # 按 (权重降序, vreg 升序) 排序（插入排序；候选数很小）。
    i: int = 1
    while i < len(cand_v):
        j: int = i
        while j > 0:
            a3: int = j - 1
            swap2: bool = False
            if cand_w[j] > cand_w[a3]:
                swap2 = True
            elif cand_w[j] == cand_w[a3] and cand_v[j] < cand_v[a3]:
                swap2 = True
            if swap2:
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
    # M4：形参入口寄存器直通的实参寄存器必须从块内临时池摘掉（stage0
    # regalloc_temp.cpp 的 erase_if）——否则临时值会覆盖形参原值。
    block_pool: list[str] = ["%r8", "%r9"]
    for rg in block_pool:
        keep: bool = True
        for pr in f.pin_entry:
            if pr != "" and pr == rg:
                keep = False
        if keep:
            pool.append(rg)
    nxt: int = f.n_saved
    ci: int = 0
    while ci < len(cand_v) and nxt < MAX_SLOT_REGS:
        f.o2_vreg_reg[cand_v[ci]] = SLOT_REGS[nxt]
        nxt += 1
        ci += 1
    # 无调用函数：块内临时池再给至多 2 个跨块值（stage0 同判据）。
    saved_count: int = ci
    call_free: bool = True
    for bb in f.blocks:
        for ins in bb.insts:
            if m4_temp_reg_op_ok(f, ins) == 0:
                call_free = False
    if call_free and f.plan.abi.win64 == 0:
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
    # Only call-free functions can keep values in caller-saved XMM registers.
    if call_free and f.plan.abi.win64 == 0:
        fp_base: int = len(f.fp_slots)
        if fp_base < len(FP_SLOT_REGS):
            fc_v: list[int] = []
            fc_w: list[int] = []
            v2: int = 0
            while v2 < nv:
                skip2: bool = False
                if f.cross_block[v2] == 0 or f.def_count[v2] != 1 or f.o2_vreg_reg[v2] != "":
                    skip2 = True
                if m4_ty_of(f, v2) != "float":
                    skip2 = True
                if f.use_count[v2] == 0 or f.def_block[v2] < 0:
                    skip2 = True
                if not skip2:
                    fc_v.append(v2)
                    fc_w.append(weight[v2])
                v2 += 1
            i2b: int = 1
            while i2b < len(fc_v):
                j2b: int = i2b
                while j2b > 0:
                    a4: int = j2b - 1
                    sw: bool = False
                    if fc_w[j2b] > fc_w[a4]:
                        sw = True
                    elif fc_w[j2b] == fc_w[a4] and fc_v[j2b] < fc_v[a4]:
                        sw = True
                    if sw:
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
            # Reserve at most three local XMM registers for loop-weighted
            # cross-block values; leave at least two for local expressions.
            if f.plan.linear_ra == 1 and k9 < len(fc_v) and fc_w[k9] >= 10 and ra_pure_scalar(f):
                while k9 < len(fc_v) and f.fp_reserved < 3 and fc_w[k9] >= 10:
                    fv: int = fc_v[k9]
                    if f.def_count[fv] == 1:
                        f.o2_vreg_reg[fv] = "%xmm" + str(3 + f.fp_reserved)
                        f.fp_reserved += 1
                    k9 += 1
    # caller-saved 变量池（stage0 PYADAMAS_RA_CALLER，默认关；门控在 ra_caller_assign 内）。
    ra_caller_assign(f, cand_v, ci)
    if f.plan.linear_ra == 1:
        ra_reuse_saved(f, cand_v, f.n_saved, saved_count)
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
        layout_stack_frame(f)

def m4_fp_temp_op_ok(f: Func, ins: Inst) -> int:
    # stage0 cpp-final:src/backend/ops_cmp.cpp fp_temp_op_ok（xmm3-7 池安全性白名单）。
    op: str = ins.op
    if m4_is_binop(op):
        if ins.typ == "str":
            return 0
        if op in ("bin.mod", "bin.floordiv"):
            return 0 if ins.typ == "float" else 1
        if op == "bin.div":
            return 1
        return m4_gpr_binop(op)
    if len(op) > 3 and op.startswith("un."):
        return 1
    if m4_is_cmp_op(op) or op == "convert":
        return 1
    return m4_temp_reg_op_ok(f, ins)


def m4_gpr_inplace_ok(ins: Inst) -> int:
    return m4_gpr_binop(ins.op)


def m4_fp_inplace_ok(ins: Inst) -> int:
    if ins.typ != "float":
        return 0
    return m4_simple_fp_binop(ins.op)


# Definitions in a block are already in start order. The shared analysis
# supplies absolute last-use positions; cross-block values never enter this
# scan. An expired register is reusable before, not at, the next definition
# unless this instruction can overwrite a dying left operand.
def ra_assign_local(f: Func, x: Inst, pool: list[str], until: list[int], fp: int) -> None:
    v: int = x.dst
    start: int = f.def_pos[v]
    pick: int = -1
    inplace: int = m4_fp_inplace_ok(x) if fp == 1 else m4_gpr_inplace_ok(x)
    if inplace == 1 and len(x.uses) > 0:
        a: int = x.uses[0]
        if a >= 0 and f.last_use[a] == start and f.cross_block[a] == 0:
            reg: str = f.o2_vreg_reg[a]
            if reg != "":
                for j in range(len(pool)):
                    if pool[j] == reg and until[j] <= start:
                        pick = j
                        break
    if pick < 0:
        for j in range(len(pool)):
            if until[j] < start and (pick < 0 or until[j] >= until[pick]):
                pick = j
    if pick >= 0:
        f.o2_vreg_reg[v] = pool[pick]
        until[pick] = f.last_use[v]


def ra_fp_region_op(f: Func, x: Inst) -> bool:
    # Narrow regions inside mixed blocks: in particular do not assume that
    # a checked list access or a conversion from a boxed value is call-free.
    if x.op == "load.slot" or x.op == "store.slot":
        return x.sidx >= 0 and f.slot_ty[x.sidx] == "float"
    if x.op == "const.float":
        return True
    if m4_simple_fp_binop(x.op) == 0 or x.typ != "float":
        return False
    for u in x.uses:
        if u < 0 or f.vtypes[u] != "float":
            return False
    return True


def o2_assign_block_temps(m: Module, f: Func) -> None:
    if f.nv == 0 or f.is_gen == 1:
        return
    if f.idx >= 0 and f.idx < len(m.handler_flags) and m.handler_flags[f.idx] == 1:
        return
    pool: list[str] = f.o2_block_pool
    base_fp: list[str] = ["%xmm3", "%xmm4", "%xmm5"] if f.plan.abi.win64 == 1 else ["%xmm3", "%xmm4", "%xmm5", "%xmm6", "%xmm7"]
    fp_pool: list[str] = []
    fpk: int = 0
    while fpk < len(base_fp):
        taken: bool = False
        fsk: int = 0
        while fsk < len(f.slot_reg):
            if f.slot_reg[fsk] == base_fp[fpk]:
                taken = True
            fsk += 1
        if not taken:
            fp_pool.append(base_fp[fpk])
        fpk += 1
    fp_pool = fp_pool[f.fp_reserved:len(fp_pool)]
    for b in f.blocks:
        safe: bool = True
        fp_safe: bool = True
        has_fp: bool = False
        for ins in b.insts:
            if safe and m4_temp_reg_op_ok(f, ins) == 0:
                safe = False
            if fp_safe and m4_fp_temp_op_ok(f, ins) == 0:
                fp_safe = False
            if ins.typ == "float":
                has_fp = True
        if not safe and (not has_fp or (not fp_safe and f.plan.linear_ra == 0)):
            continue
        ends: list[int] = neg_list(len(pool))
        fp_ends: list[int] = neg_list(len(fp_pool))
        boundary: int = 0
        for i in range(len(b.insts)):
            x: Inst = b.insts[i]
            v: int = x.dst
            if v < 0 or f.cross_block[v] != 0 or f.def_count[v] != 1:
                continue
            if f.last_use[v] <= f.def_pos[v]:
                continue
            if f.vtypes[v] == "float":
                if not fp_safe:
                    if f.plan.linear_ra == 0 or x.typ != "float":
                        continue
                    # A checked read or sqrt may call out, but both paths write
                    # their result after the call. Start, never cross, that edge.
                    if (m4_simple_fp_binop(x.op) == 0 and
                            not (x.op == "index.get" and len(x.uses) > 0 and
                                 m4_ty_of(f, x.uses[0]) == "list[float]") and
                            not (x.op == "call.rt" and x.rt == "pa_math_sqrt")):
                        continue
                    if boundary <= i + 1:
                        boundary = i + 1
                        while boundary < len(b.insts) and ra_fp_region_op(f, b.insts[boundary]):
                            boundary += 1
                    if f.last_use[v] - f.def_pos[v] >= boundary - i:
                        continue
                elif (not m4_is_binop(x.op) and x.op[0:3] != "un." and
                      x.op != "convert" and x.op != "const.float" and x.op != "mov"):
                    continue
                ra_assign_local(f, x, fp_pool, fp_ends, 1)
            elif safe and len(pool) > 0 and not m4_is_float_or_unk(f, v):
                if x.op != "const.int" and x.op != "const.none" and x.op != "load.slot":
                    ra_assign_local(f, x, pool, ends, 0)
    machine_promote(f)


def o2_need_zero(m: Module, f: Func) -> list[int]:
    # 序言清零过滤：-O2 且非 has_handlers 时用 stage0 slots_needing_zero。
    if m.plan.opt2 == 0:
        return []
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf == 1:
        return []
    return slots_needing_zero(f)


def o2_store_fuse_extra(f: Func, ins: Inst, s: int) -> bool:
    # can_fuse 的 O2 部分：非提升槽也允许直接写槽内存；GC/异常展开依赖的槽
    # 与浮点类别不匹配的槽拒绝（cpp-final:src/backend/fuse.cpp can_fuse）。
    if f.plan.opt2 == 0:
        return False
    # M4：生成器函数沿用上一个非生成器函数残留的 gc_scan_slot_
    # （stage0 can_fuse 的 gc_slot_fwd 例外只放行 str IndexLoad，本语料不命中）。
    if f.is_gen == 1:
        k0: int = 0
        while k0 < len(f.gc_scan_slots):
            if f.gc_scan_slots[k0] == s:
                return False
            k0 += 1
    k: int = 0
    while k < len(f.owned):
        if f.owned[k] == s:
            return False
        k += 1
    k = 0
    while k < len(f.scan):
        if f.scan[k] == s:
            return False
        k += 1
    return is_fp_ty(f.vtypes[ins.dst]) == is_fp_ty(f.slot_ty[s])


def o2_imm_only(f: Func, ins: Inst) -> bool:
    # 多次使用的 int32 常量是否已进 global_imm（一条指令都不发）。
    if f.plan.opt2 == 0:
        return False
    if ins.op != "const.int" or ins.dst < 0:
        return False
    if ins.dst < len(f.gimm_val) and f.gimm_val[ins.dst] != BIG:
        return True
    return False


def o2_fuse_plan(st: EmitState, m: Module, f: Func, b: Block, i: int,
                 fused_slot: int) -> int:
    # 返回：0 无 / 1 结果留 %rax / 2 结果留目标 XMM / 3 结果留 %rax 且融合
    # store.global（gidx 存 O2_FUSE_GIDX）。判据见 cpp-final:src/backend/fuse.cpp。
    if m.plan.opt2 == 0 or fused_slot >= 0:
        return 0
    ins: Inst = b.insts[i]
    if (ins.op == "index.get" or ins.op == "index.get.unchecked") and vreg_tagged(f, ins.dst) == 1:
        return 0
    if ins.op == "index.get" and ins.dst >= 0 and f.use_count[ins.dst] == 2 and f.cross_block[ins.dst] == 0:
        if projection_base(f, b.insts, i+1) == ins.dst:
            st.dst_loc = "%rax"
            return 1
    if i + 2 < len(b.insts):
        if fuse_bin_cmp_branch(f, ins, b.insts[i + 1], b.insts[i + 2]):
            st.dst_loc = "%rax"
            return 1
    if i + 1 < len(b.insts):
        if fuse_int_bin_temp(f, ins, b.insts[i + 1]):
            st.dst_loc = "%rax"
            return 1
        if fuse_bin_value_use(f, ins, b.insts[i + 1]):
            st.dst_loc = "%rax"
            return 1
        if fuse_str_convert_arg(f, ins, b.insts[i + 1]):
            st.dst_loc = "%rax"
            return 1
    if fuse_call_result_bin(f, b, i):
        st.dst_loc = "%rax"
        return 1
    if i + 1 < len(b.insts):
        if fuse_global(m, f, ins, b.insts[i + 1]):
            st.dst_loc = "%rax"
            return 3
    if i + 2 < len(b.insts):
        if fuse_fp_temp(f, ins, b.insts[i + 1]):
            if not fuse_fp_temp(f, b.insts[i + 1], b.insts[i + 2]):
                # stage0 gen_block.cpp 的 dst_coalesced 门禁：目标寄存器已与左操作
                # 数合并（块内临时池拷贝合并）时就地算，不借 %xmm1 中转。
                clsd: bool = False
                if ins.dst >= 0 and ins.dst < len(f.o2_vreg_reg) and len(ins.uses) > 0:
                    a0: int = ins.uses[0]
                    if (a0 >= 0 and a0 < len(f.o2_vreg_reg) and f.o2_vreg_reg[ins.dst] != "" and
                            f.o2_vreg_reg[ins.dst] == f.o2_vreg_reg[a0]):
                        clsd = True
                if not clsd:
                    st.dst_loc = fp_chain_dst(st, f, b.insts, i)
                    if st.dst_loc == "":
                        st.dst_loc = "%xmm1"
                    return 2
    return 0


def o2_fuse_after(st: EmitState, m: Module, b: Block, i: int, code: int) -> bool:
    ins: Inst = b.insts[i]
    # 融合结果落位：设置消费者可见的别名；返回 1 表示紧跟的 store.global
    # 已被融合发射（调用方需 i += 2）。
    if code == 1 or code == 3:
        st.alias[ins.dst] = "%rax"
        st.alias_gen[ins.dst] = st.gen
        st.alias_set.append(ins.dst)
    elif code == 2:
        st.alias[ins.dst] = st.dst_loc
        st.alias_gen[ins.dst] = st.gen
        st.alias_set.append(ins.dst)
    if code == 3:
        emit2(st, "movq", "%rax", global_sym(m, b.insts[i + 1].gidx) + "(%rip)")
        return True
    return False

def o2_frame_owned_overrides(f: Func) -> list[int]:
    # M4 RA：-O2 帧记录 owned 清单按 lower 进程内交出的 slot_owned 静态标记
    # 重建（stage0 IRFunction::new_slot 默认「堆即 owned」，只读堆形参/借用槽
    # 置 0；IR dump 不含该 flag）。-O2 优化会把槽的 RC 记账删除，文本启发式
    # （load.slot + rc_dec 相邻对）无法再分辨 owned 与借用槽，故用精确池。
    # 返回 [] = 无覆盖（-O0 契约路径），调用方回退原启发式。内联追加的槽超出
    # 池长时也回退启发式（池只含 lower 期基础槽）。
    out: list[int] = []
    if f.plan.opt2 != 1:
        return out
    ov: list[int] = f.frame.owned
    n: int = len(ov)
    if n > f.n_named:
        n = f.n_named
    i: int = 0
    while i < n:
        out.append(ov[i])
        i += 1
    # M4：内联追加槽的 owned 清单（opt_inline 交接；C++ inline_at 把
    # callee.slot_owned 随槽拷进调用方）。池只覆盖 inline 追加段（含
    # self_unroll 的标量槽），之后的其它 pass 追加槽仍走文本启发式。
    eo: list[int] = f.inlined.owned
    i = 0
    while i < len(eo):
        out.append(eo[i])
        i += 1
    return out

def o2_int_inplace_div(st: EmitState, f: Func, d: str, sa: str, sb: str, bop: int) -> bool:
    # M4 RA：目标位置就是左操作数寄存器时，正 2 的幂除数/取模就地算
    # （stage0 cpp-final:src/backend/ops.cpp gen_bin 的 opt_>=2 && INT_INPLACE_DIV 段）：
    # `n = n // 2` 从 mov/sar/mov 三条变一条 sarq。只接 >1 的正 2 的幂；
    # 上限与 DIVPOW2WIDE 同口径（2^31）。返回 1 = 已发射。
    if f.plan.opt2 != 1 or len(d) == 0 or d[0] != "%" or sa != d:
        return False
    sv: list[int] = imm_parse(sb)
    if sv[0] != 1:
        return False
    cdiv: int = sv[1]
    if cdiv <= 1 or cdiv > 2147483648 or (cdiv & (cdiv - 1)) != 0:
        return False
    if bop == BIN_MOD:
        emit_imm_i(st, "andq", cdiv - 1, d)
    else:
        emit_imm_i(st, "sarq", pow2_log2_i(cdiv), d)
    return True

def o2_commutative_swap(st: EmitState, f: Func, d: str, sa: str, sb: str, bop: int,
                        mn: str) -> bool:
    # M4 RA：右操作数已经在 %rax（紧邻 CallDirect 返回值经 alias 传进来）时，
    # 交换律 Bin 把两个操作数换过来就地算（stage0 cpp-final:src/backend/ops.cpp gen_bin 同段）：
    # `mov 槽,%rax; imul %rax,%rax`（语义错）→ `imul 槽,%rax`，且省一条 mov。
    if f.plan.opt2 != 1 or sb != "%rax" or sa == "%rax":
        return False
    if (bop != BIN_ADD and bop != BIN_MUL and bop != BIN_BITAND and
            bop != BIN_BITOR and bop != BIN_BITXOR):
        return False
    emit2(st, mn, sa, "%rax")
    move_to(st, d, "%rax")
    return True

def gsl_carry(m: Module, f: Func, owned: list[int], scan: list[int]) -> None:
    # M4：复刻 stage0 can_fuse 的 gc_scan_slot_ 跨函数残留语义
    # （cpp-final:src/backend/block.cpp 的生成器分支 assign 空 slot_reg 但**不重置**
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
