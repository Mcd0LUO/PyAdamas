# 静态小函数内联与函数值直调。先收集全局函数、闭包环境和递归关系，
# 再克隆函数体并重排槽、虚拟寄存器及控制流。没有帧事实时保守处理。

INL_MAX_INST: int = 48
INL_MAX_BLOCKS: int = 12
INL_MAX_SITES: int = 24
INL_MAX_GROWTH: int = 256

# [sites, rewrites, changed_funcs]


def inl_minus_list(n: int) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < n:
        res.append(-1)
        i += 1
    return res

# 静态类型是否为 unknown（空串或 "unknown"）。
def inl_ty_unk(t: str) -> int:
    if t in ("", "unknown"):
        return 1
    return 0

def inl_ty_heap(t: str) -> int:
    return bce_ty_heap(t)

# 克隆 callee 单条指令：uses 全重映射（rsub 优先，其余 vmap）、槽号按 slot_map 重放、
# base>=0 时块目标 +base。dst 在 rsub 里的只读形参 LoadSlot 由调用方跳过。
def inl_clone_inst(src: IRInst, base: int, vmap: list[int], nv: int, rsub: list[int],
                   slot_map: list[int], ns: int, cidx: int) -> IRInst:
    ins: IRInst = ir_inst_clone(src)
    if src.dst >= 0:
        ins.dst = vmap[src.dst]
    mapped: list[int] = []
    k: int = 0
    while k < len(src.uses):
        r: int = src.uses[k]
        if r >= 0 and r < nv:
            if rsub[r] >= 0:
                r = rsub[r]
            else:
                r = vmap[r]
        mapped.append(r)
        k += 1
    ins.uses = mapped
    if src.op == "load.slot" or src.op == "store.slot" or src.op == "slot.addr":
        s0: int = src.operands.slot
        if s0 < 0:
            raise ValueError("opt_inline: bad slot operand: " + src.args)
        if s0 < ns:
            ins.operands.slot = slot_map[s0]
    if base >= 0 and (src.op == "jump" or src.op == "branch"):
        if src.operands.target >= 0:
            ins.operands.target = base + src.operands.target
        if src.op == "branch" and src.operands.target2 >= 0:
            ins.operands.target2 = base + src.operands.target2
    if src.origin < 0:
        ins.origin = cidx
    else:
        ins.origin = src.origin
    ir_inst_rebuild(ins)
    return ins

# 旧块（内联点之后搬走的块 / suffix）的块引用重编号：>= insert_at 的目标 += shift。
def inl_remap_old_targets(ins: IRInst, insert_at: int, shift: int) -> None:
    if ins.op == "jump":
        t: int = ins.operands.target
        if t >= insert_at:
            ir_set_jump(ins, t + shift)
    elif ins.op == "branch":
        first: int = ins.operands.target
        second: int = ins.operands.target2
        changed: bool = False
        if first >= insert_at:
            first += shift
            changed = True
        if second >= insert_at:
            second += shift
            changed = True
        if changed:
            ir_set_branch(ins, ins.uses[0], first, second)

# call 类指令的实参 vreg 表（括号内），以及实参个数。
def inl_call_args(ins: IRInst) -> list[int]:
    if ins.op in ("call", "vcall", "vcall.static", "super.vcall"):
        return ins.uses[1:]
    return ins.uses[:]

# call 指令的「被调值」vreg（`%f(args)` 的 %f；call.direct 没有）。
def inl_call_value(ins: IRInst) -> int:
    if ins.op == "call" and ins.uses:
        return ins.uses[0]
    return -1

# 函数内当前文本 vreg 数（最大 vreg + 1；与 ir_func_vreg_count 同口径）。
def inl_text_nv(f: IRFunc) -> int:
    return ir_func_vreg_count(f)

def inl_func_inst_count(f: IRFunc) -> int:
    n: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        n += len(f.blocks[bi].insts)
        bi += 1
    return n

def inl_has_eh(f: IRFunc) -> int:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        for item in insts:
            op: str = item.op
            if op in ("eh.begin", "eh.end", "eh.landing.pad"):
                return 1
        bi += 1
    return 0

# 合成类构造包装（cpp-final:src/lower/class_lower.cpp 的 __pa_new_*）：C++ can_inline 默认 false。
def inl_label_synthetic(label: str) -> bool:
    if len(label) >= 9 and label.startswith("__pa_new_"):
        return True
    return False

# can_inline 的文本层判据（见头注释 §文本层口径 3）。
# A raw direct call does not perform dynamic result boxing. Inlining a
# tagged word also loses the incoming slot tag when it is copied to a local.
def inl_call_abi_safe(f: IRFunc, ins: IRInst) -> bool:
    if ins.op == "call" and ins.typ != f.ret and (ins.typ == "unknown" or f.ret == "float"):
        return False
    for p in f.params:
        if p.slot >= 0 and p.slot < len(f.slot_tys) and f.slot_tys[p.slot] == "unknown":
            return False
        # Optional[float] 参数可能被调用点的 None/float 常量替换；分支内的
        # 类型窄化块仍保留静态 float 操作，内联后常量类型与槽类型不一致。
        if p.slot >= 0 and p.slot < len(f.slot_tys) and f.slot_tys[p.slot] == "float | None":
            return False
    return True

def inl_can_inline(f: IRFunc) -> bool:
    # C++ simple_closure = closure_meta_.env.empty() && cells.empty()；closure_flag
    # 由 lower 交接（-1 = 未交接，退文本启发式）。capture_* 5 例的父函数有 cells（无 env），
    # 修前被多内联进 __pa_main。
    if f.closure_flag >= 1 or ir_func_has_handlers(f) == 1 or inl_has_eh(f) == 1:
        return False
    if inl_label_synthetic(f.label) or inl_has_gen(f):
        return False
    return True

# suspendable 包装（C++ can_inline=false）与 resume 函数（is_generator）含 gen.*。
def inl_has_gen(f: IRFunc) -> bool:
    bi: int = 0
    while bi < len(f.blocks):
        ii: int = 0
        while ii < len(f.blocks[bi].insts):
            if f.blocks[bi].insts[ii].op[0:4] == "gen.":
                return True
            ii += 1
        bi += 1
    return False

# 函数 vreg -> (op, imm, idx) 定义表（C++ inline.cpp 的 defs unordered_map 文本等价物）：
# 返回 (def_op, def_imm, def_idx)；未定义的 vreg 是 "" / 0 / -1（C++ 查不到 = 跳过）。
def inl_def_tables(f: IRFunc, nv: int) -> tuple[list[str], list[int], list[int]]:
    def_op: list[str] = []
    i: int = 0
    while i < nv:
        def_op.append("")
        i += 1
    def_imm: list[int] = ir_zero_list(nv)
    def_idx: list[int] = inl_minus_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if ins.dst >= 0 and ins.dst < nv:
                def_op[ins.dst] = ins.op
                if ins.op == "func.addr":
                    def_imm[ins.dst] = ins.operands.function
                elif ins.op == "load.global":
                    def_idx[ins.dst] = ins.operands.global_id
                elif ins.op == "call.direct":
                    def_imm[ins.dst] = bce_direct_idx(ins)
            k += 1
        bi += 1
    return (def_op, def_imm, def_idx)

# 静态函数值全局表（C++ collect_static_func_globals 逐条对应）：入口模块里
# 「全局只被 store 一次，且写入值来自 func.addr（同一函数下标）」的 global -> func 下标。
def inl_collect_gfunc(work: InlineWork, m: IRModule) -> list[int]:
    ng: int = len(m.globals)
    out: list[int] = inl_minus_list(ng)
    count: list[int] = ir_zero_list(ng)
    fidx: list[int] = inl_minus_list(ng)
    ok: list[int] = inl_zero_list2(ng)
    fi: int = 0
    while fi < len(m.funcs):
        f: IRFunc = m.funcs[fi]
        nv: int = work.nv[fi]
        tabs: tuple[list[str], list[int], list[int]] = inl_def_tables(f, nv)
        def_op: list[str] = tabs[0]
        def_imm: list[int] = tabs[1]
        bi: int = 0
        while bi < len(f.blocks):
            insts: list[IRInst] = f.blocks[bi].insts
            k: int = 0
            while k < len(insts):
                ins: IRInst = insts[k]
                if ins.op == "store.global":
                    g: int = ins.operands.global_id
                    if g >= 0 and g < ng:
                        count[g] += 1
                        v: int = ins.uses[0] if ins.uses else -1
                        if v < 0 or v >= nv or def_op[v] != "func.addr" or def_imm[v] < 0:
                            ok[g] = 0
                        elif fidx[g] < 0:
                            fidx[g] = def_imm[v]
                        elif fidx[g] != def_imm[v]:
                            ok[g] = 0
                k += 1
            bi += 1
        fi += 1
    i: int = 0
    while i < ng:
        if count[i] == 1 and ok[i] == 1 and fidx[i] >= 0 and fidx[i] < len(m.funcs):
            out[i] = fidx[i]
        i += 1
    return out

def inl_zero_list2(n: int) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < n:
        res.append(1)
        i += 1
    return res

# 收集已解析调用边：直接调用 + 可静态解析的函数值间接调用。
def inl_call_edges(work: InlineWork, m: IRModule, gfunc: list[int]) -> list[list[int]]:
    nf: int = len(m.funcs)
    edges: list[list[int]] = []
    i: int = 0
    while i < nf:
        edges.append([])
        i += 1
    fi: int = 0
    while fi < nf:
        f: IRFunc = m.funcs[fi]
        nv: int = work.nv[fi]
        tabs: tuple[list[str], list[int], list[int]] = inl_def_tables(f, nv)
        def_op: list[str] = tabs[0]
        def_imm: list[int] = tabs[1]
        def_idx: list[int] = tabs[2]
        bi: int = 0
        while bi < len(f.blocks):
            insts: list[IRInst] = f.blocks[bi].insts
            k: int = 0
            while k < len(insts):
                ins: IRInst = insts[k]
                c: int = -1
                if ins.op == "call.direct":
                    c = bce_direct_idx(ins)
                elif ins.op == "call":
                    av: int = inl_call_value(ins)
                    if av >= 0 and av < nv:
                        if def_op[av] == "func.addr":
                            c = def_imm[av]
                        elif def_op[av] == "load.global":
                            gi: int = def_idx[av]
                            if gi >= 0 and gi < len(gfunc):
                                c = gfunc[gi]
                if c >= 0 and c < nf:
                    edges[fi].append(c)
                k += 1
            bi += 1
        fi += 1
    return edges

# 每函数每槽的 owned/unknown 文本反推（头注释 §文本层口径 2）。
# owned：存在 load.slot sN 且其 dst 被 rc_dec/rc_dec_unknown/rc_dec_exit 消费；unknown：槽静态类型为 unknown。
def inl_predict_state(f: IRFunc, nv: int) -> list[list[int]]:
    ns: int = len(f.slot_tys)
    owned: list[int] = ir_zero_list(ns)
    unk: list[int] = ir_zero_list(ns)
    dec_v: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if ins.op == "call.rt":
                nm: str = bce_rt_name(ins)
                if (nm == "pa_rc_dec" or nm == "pa_rc_dec_unknown" or
                        nm == "pa_rc_dec_exit"):
                    args: list[int] = inl_call_args(ins)
                    q: int = 0
                    while q < len(args):
                        if args[q] >= 0 and args[q] < nv:
                            dec_v[args[q]] = 1
                        q += 1
            k += 1
        bi += 1
    bi = 0
    while bi < len(f.blocks):
        insts = f.blocks[bi].insts
        k = 0
        while k < len(insts):
            ins = insts[k]
            if ins.op == "load.slot" and ins.dst >= 0 and ins.dst < nv:
                if dec_v[ins.dst] == 1:
                    s: int = bce_slot_index(ins)
                    if s >= 0 and s < ns:
                        owned[s] = 1
            k += 1
        bi += 1
    s = 0
    while s < ns:
        if inl_ty_unk(f.slot_tys[s]) == 1:
            unk[s] = 1
        s += 1
    res: list[list[int]] = []
    res.append(owned)
    res.append(unk)
    return res

# 前驱/后继（C++ inline.cpp analyze_callee 的 succ 规则逐条对应：空块/非终止
# fallthrough；jump/branch 取目标；return 终止；生成器 op 在 canonical 不可解析）。
def inl_succs(f: IRFunc) -> list[list[int]]:
    nb: int = len(f.blocks)
    succ: list[list[int]] = []
    b: int = 0
    while b < nb:
        succ.append([])
        b += 1
    b = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        if not insts:
            if b + 1 < nb:
                succ[b].append(b + 1)
        else:
            last: IRInst = insts[len(insts) - 1]
            if last.op == "jump":
                succ[b].append(ir_inst_bb_targets(last)[0])
            elif last.op == "branch":
                tg: list[int] = ir_inst_bb_targets(last)
                succ[b].append(tg[0])
                succ[b].append(tg[1])
            elif last.op != "return":
                if b + 1 < nb:
                    succ[b].append(b + 1)
        b += 1
    return succ

# analyze_callee 的文本等价物：返回 (subst, need_zero, uses, n_returns)；subst[s]=p：
# 只读形参槽 s（callee 内从不写）直接用第 p 个实参（-1 = 拷贝槽）；need_zero[s]：存在
# 某路径在赋值前读槽（入口要补清零；借用堆槽要先释放再清零）。
def inl_callee_facts(f: IRFunc, nv: int) -> tuple[list[int], list[int], list[int], int]:
    ns: int = len(f.slot_tys)
    subst: list[int] = inl_minus_list(ns)
    need_zero: list[int] = ir_zero_list(ns)
    uses: list[int] = ir_zero_list(nv)
    written: list[int] = ir_zero_list(ns)
    nret: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if ins.op == "store.slot" or ins.op == "slot.addr":
                s: int = bce_slot_index(ins)
                if s >= 0 and s < ns:
                    written[s] = 1
            if ins.op == "return":
                nret += 1
            q: int = 0
            while q < len(ins.uses):
                u: int = ins.uses[q]
                if u >= 0 and u < nv:
                    uses[u] += 1
                q += 1
            k += 1
        bi += 1
    p: int = 0
    while p < len(f.params):
        s = f.params[p].slot
        if s >= 0 and s < ns and written[s] == 0:
            subst[s] = p
        p += 1
    nb: int = len(f.blocks)
    if nb == 0 or ns == 0:
        return (subst, need_zero, uses, nret)
    succ: list[list[int]] = inl_succs(f)
    entry_assigned: list[int] = ir_zero_list(ns)
    p = 0
    while p < len(f.params):
        s = f.params[p].slot
        if s >= 0 and s < ns:
            entry_assigned[s] = 1
        p += 1
    ins_: list[list[int]] = []
    outs: list[list[int]] = []
    b = 0
    while b < nb:
        row: list[int] = inl_zero_list2(ns)
        ins_.append(row)
        outs.append(inl_zero_list2(ns))
        b += 1
    ins_[0] = inl_copy_ints(entry_assigned)
    outs[0] = inl_copy_ints(entry_assigned)
    changed: bool = True
    while changed:
        changed = False
        b = 0
        while b < nb:
            o: list[int] = inl_copy_ints(ins_[b])
            insts = f.blocks[b].insts
            k = 0
            while k < len(insts):
                ins = insts[k]
                if ins.op == "store.slot":
                    s = bce_slot_index(ins)
                    if s >= 0 and s < ns:
                        o[s] = 1
                k += 1
            outs[b] = o
            q = 0
            while q < len(succ[b]):
                s2: int = succ[b][q]
                if s2 > 0 and s2 < nb:
                    i2: int = 0
                    while i2 < ns:
                        v: int = 0
                        if ins_[s2][i2] == 1 and outs[b][i2] == 1:
                            v = 1
                        if v != ins_[s2][i2]:
                            ins_[s2][i2] = v
                            changed = True
                        i2 += 1
                q += 1
            b += 1
    b = 0
    while b < nb:
        assigned: list[int] = inl_copy_ints(ins_[b])
        insts = f.blocks[b].insts
        k = 0
        while k < len(insts):
            ins = insts[k]
            if ins.op == "slot.addr":
                s = bce_slot_index(ins)
                if s >= 0 and s < ns:
                    need_zero[s] = 1
            elif ins.op == "load.slot":
                s = bce_slot_index(ins)
                if s >= 0 and s < ns and assigned[s] == 0:
                    need_zero[s] = 1
            elif ins.op == "store.slot":
                s = bce_slot_index(ins)
                if s >= 0 and s < ns:
                    assigned[s] = 1
            k += 1
        b += 1
    return (subst, need_zero, uses, nret)

def inl_copy_ints(tab: list[int]) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < len(tab):
        res.append(tab[i])
        i += 1
    return res

# A fresh workspace for one traversal. Recursive expansion reuses the
# mapping algorithm but starts from the current IR, not the inline pass.
class InlineWork:
    def __init__(self) -> None:
        self.owned: list[list[int]] = []
        self.unknown: list[list[int]] = []
        self.nv: list[int] = []
        self.entry: int = -1


def inl_prepare(m: IRModule, seed_frames: int) -> InlineWork:
    work: InlineWork = InlineWork()
    for fi in range(len(m.funcs)):
        f: IRFunc = m.funcs[fi]
        nv: int = inl_text_nv(f)
        work.nv.append(nv)
        predicted: list[list[int]] = inl_predict_state(f, nv)
        if seed_frames == 1:
            f.inlined = InlineFacts()
            inl_unk_fix(f.frame, predicted[1])
        work.owned.append(predicted[0])
        work.unknown.append(predicted[1])
        if work.entry < 0 and f.label == "__pa_main":
            work.entry = fi
    return work


# ── InlCtx：单个调用点内联的上下文 + 分配结果（C++ inline_at 的局部变量面）──
class InlCtx:
    ns: int
    nb: int
    nvcallee: int
    args: list[int]
    dst: int
    cty: str
    subst: list[int]
    need_zero: list[int]
    uses: list[int]
    nret: int
    insert_at: int
    clone_start: int
    cont: int
    direct_ret: int
    slot_map: list[int]
    new_owned: list[int]
    ret_slot: int
    vmap: list[int]
    rsub: list[int]
    zero: int
    entry_insts: list[IRInst]

    def __init__(self, work: InlineWork, f: IRFunc, fi: int, bi: int, ii: int, callee: IRFunc, cidx: int,
                 call: IRInst, facts: tuple[list[int], list[int], list[int], int],
                 nv_callee: int) -> None:
        self.ns = len(callee.slot_tys)
        self.nb = len(callee.blocks)
        # self_unroll：callee=函数快照（vreg 数固定）而调用方 INL_NV[fi] 会随调用点
        # 增长 —— nvcallee 由调用方显式给（C++ inline_at 的 callee vs fn vreg_ty.size()）。
        self.nvcallee = nv_callee
        self.cidx = cidx
        self.args = inl_call_args(call)
        self.dst = call.dst
        self.cty = call.typ
        self.subst = facts[0]
        self.need_zero = facts[1]
        self.uses = facts[2]
        self.nret = facts[3]
        self.insert_at = bi + 1
        self.clone_start = bi + 1
        self.cont = bi + 1 + self.nb
        self.direct_ret = 0
        if self.nret == 1 and self.dst >= 0:
            self.direct_ret = 1
        slot_map: list[int] = inl_minus_list(self.ns)
        new_owned: list[int] = []
        s: int = 0
        while s < self.ns:
            if self.subst[s] >= 0:
                s += 1
                continue
            dst_slot: int = len(f.slot_tys)
            slot_map[s] = dst_slot
            sty: str = callee.slot_tys[s]
            f.slot_tys.append(sty)
            ow: int = work.owned[cidx][s]
            uk: int = work.unknown[cidx][s]
            work.owned[fi].append(ow)
            work.unknown[fi].append(uk)
            f.inlined.owned.append(ow)
            f.inlined.unknown.append(uk)
            if ow == 1 and (inl_ty_heap(sty) == 1 or inl_ty_unk(sty) == 1):
                new_owned.append(dst_slot)
            s += 1
        self.slot_map = slot_map
        self.new_owned = new_owned
        self.ret_slot = -1
        if self.direct_ret == 0 and self.dst >= 0:
            self.ret_slot = len(f.slot_tys)
            f.slot_tys.append(self.cty)
            work.owned[fi].append(0)
            work.unknown[fi].append(0)
            f.inlined.owned.append(0)
            f.inlined.unknown.append(0)
        base: int = work.nv[fi]
        vmap: list[int] = []
        v: int = 0
        while v < self.nvcallee:
            vmap.append(base + v)
            v += 1
        work.nv[fi] = base + self.nvcallee
        for reg in range(self.nvcallee):
            inline_copy_vreg(f.inlined, base + reg, callee.inlined, callee.frame, reg)
        self.vmap = vmap
        rsub: list[int] = inl_minus_list(self.nvcallee)
        bi2: int = 0
        while bi2 < self.nb:
            insts: list[IRInst] = callee.blocks[bi2].insts
            k: int = 0
            while k < len(insts):
                src: IRInst = insts[k]
                if src.op == "load.slot" and src.dst >= 0 and src.dst < self.nvcallee:
                    si: int = bce_slot_index(src)
                    if si >= 0 and si < self.ns:
                        p: int = self.subst[si]
                        if p >= 0 and p < len(self.args):
                            rsub[src.dst] = self.args[p]
                k += 1
            bi2 += 1
        self.rsub = rsub
        want_zero: int = 0
        if self.ret_slot >= 0:
            want_zero = 1
        s = 0
        while s < self.ns and want_zero == 0:
            if self.subst[s] < 0 and self.need_zero[s] == 1:
                want_zero = 1
            s += 1
        zero: int = -1
        if want_zero == 1:
            zero = work.nv[fi]
            work.nv[fi] = zero + 1
        self.zero = zero
        entry: list[IRInst] = []
        if zero >= 0:
            entry.append(ir_make("const.int", zero, "int", [], 0, 0))
        s = 0
        while s < self.ns:
            if self.subst[s] >= 0 or self.need_zero[s] == 0:
                s += 1
                continue
            dst_slot = slot_map[s]
            sty = f.slot_tys[dst_slot]
            ow = work.owned[fi][dst_slot]
            uk = work.unknown[fi][dst_slot]
            unk_ty: int = inl_ty_unk(sty)
            if ow == 1 and (inl_ty_heap(sty) == 1 or unk_ty == 1):
                old: int = work.nv[fi]
                work.nv[fi] = old + 1
                entry.append(ir_make("load.slot", old, sty, [], dst_slot, 0))
                nm: str = "pa_rc_dec"
                if uk == 1 or unk_ty == 1:
                    nm = "pa_rc_dec_unknown"
                entry.append(ir_void_runtime(nm, [old]))
            entry.append(ir_make("store.slot", -1, "", [zero], dst_slot, 0))
            s += 1
        p = 0
        while p < len(callee.params):
            ps: int = callee.params[p].slot
            if ps < 0 or ps >= self.ns or self.subst[ps] >= 0:
                p += 1
                continue
            dst_slot = slot_map[ps]
            if dst_slot < 0:
                p += 1
                continue
            pty: str = f.slot_tys[dst_slot]
            ow = work.owned[fi][dst_slot]
            uk = work.unknown[fi][dst_slot]
            p_unk_ty: int = inl_ty_unk(pty)
            if ow == 1 and (inl_ty_heap(pty) == 1 or p_unk_ty == 1):
                old = work.nv[fi]
                work.nv[fi] = old + 1
                entry.append(ir_make("load.slot", old, pty, [], dst_slot, 0))
                nm = "pa_rc_dec"
                if uk == 1 or p_unk_ty == 1:
                    nm = "pa_rc_dec_unknown"
                entry.append(ir_void_runtime(nm, [old]))
            entry.append(ir_make("store.slot", -1, "", [self.args[p]], dst_slot, 0))
            p += 1
        self.entry_insts = entry

# emit_return：direct_ret 时单返回且有 dst，Mov/ConstNone 直接落 call.dst；
# 唯一使用且上一条纯指令 dst 相同则融合；多返回写 ret_slot。
# void 调用：堆返回值需要 dec。
def inl_emit_return(ctx: InlCtx, out: list[IRInst], src: IRInst) -> None:
    rv: int = -1
    if len(src.uses) > 0:
        rr: int = src.uses[0]
        if rr >= 0 and rr < len(ctx.rsub) and ctx.rsub[rr] >= 0:
            rv = ctx.rsub[rr]
        else:
            rv = ctx.vmap[rr]
    if ctx.direct_ret == 1:
        fused: bool = False
        if rv >= 0 and len(out) > 0:
            u: int = src.uses[0]
            if u >= 0 and u < len(ctx.uses) and ctx.uses[u] == 1:
                last: IRInst = out[len(out) - 1]
                if last.dst == rv and last.typ == ctx.cty and ctx.cty != "":
                    # 纯指令判定复用 opt_fold.opt_inst_pure（含 index.get.unchecked/
                    # field.get/const.str）；窄 IR_PURE_OPS 会漏融合 -> 多一条 mov。
                    if opt_inst_pure(last) == 1:
                        last.dst = ctx.dst
                        ir_inst_rebuild(last)
                        fused = True
        if not fused:
            if rv < 0:
                out.append(ir_make("const.none", ctx.dst, ctx.cty, [], -1, 0))
            else:
                out.append(ir_make("mov", ctx.dst, ctx.cty, [rv], -1, 0))
    elif ctx.ret_slot >= 0:
        val: int = rv
        if val < 0:
            val = ctx.zero
        out.append(ir_make("store.slot", -1, "", [val], ctx.ret_slot, 0))
    elif rv >= 0 and inl_ty_heap(ctx.cty) == 1:
        out.append(ir_void_runtime("pa_rc_dec", [rv]))

# Release owned heap slots at every return, before shutdown starts.
# 堆槽在调用方**每个** Return 前补「按槽释放再清零」；插入点 = 尾部 shutdown 序列的
# 第一个 VtShutdown/GcShutdown/RcShutdown 之前（不能插在 Return 前：shutdown 先清扫堆）。
def inl_release_at_returns(work: InlineWork, f: IRFunc, fi: int, slots: list[int]) -> None:
    if not slots:
        return
    bi: int = 0
    while bi < len(f.blocks):
        b: IRBlock = f.blocks[bi]
        if len(b.insts) == 0 or b.insts[len(b.insts) - 1].op != "return":
            bi += 1
            continue
        extra: list[IRInst] = []
        q: int = 0
        while q < len(slots):
            s: int = slots[q]
            if s >= 0 and s < len(f.slot_tys):
                sty: str = f.slot_tys[s]
                unk_ty: int = inl_ty_unk(sty)
                owned: int = work.owned[fi][s]
                unk: int = work.unknown[fi][s]
                if owned == 1 and (inl_ty_heap(sty) == 1 or unk_ty == 1):
                    ld: int = work.nv[fi]
                    work.nv[fi] = ld + 1
                    ins0: IRInst = ir_make("load.slot", ld, sty, [], s, 0)
                    extra.append(ins0)
                    nm: str = "pa_rc_dec"
                    if unk == 1 or unk_ty == 1:
                        nm = "pa_rc_dec_unknown"
                    extra.append(ir_void_runtime(nm, [ld]))
                    z: int = work.nv[fi]
                    work.nv[fi] = z + 1
                    extra.append(ir_make("const.int", z, "int", [], 0, 0))
                    extra.append(ir_make("store.slot", -1, "", [z], s, 0))
            q += 1
        if not extra:
            bi += 1
            continue
        insts: list[IRInst] = b.insts
        at: int = len(insts) - 1
        i: int = len(insts) - 1
        while i > 0:
            ins: IRInst = insts[i]
            if ins.op == "call.rt":
                nm2: str = bce_rt_name(ins)
                if (nm2 == "pa_vt_shutdown" or nm2 == "pa_gc_shutdown" or
                        nm2 == "pa_rc_shutdown"):
                    at = i
                elif nm2 not in ("pa_rc_dec", "pa_rc_dec_unknown"):
                    break
            i -= 1
        nxt: list[IRInst] = []
        i = 0
        while i < at:
            nxt.append(insts[i])
            i += 1
        i = 0
        while i < len(extra):
            nxt.append(extra[i])
            i += 1
        i = at
        while i < len(insts):
            nxt.append(insts[i])
            i += 1
        b.insts = nxt
        bi += 1

# 旧块块引用重编号（C++ remap_old_block）。
def inl_remap_old_block(b: IRBlock, insert_at: int, shift: int) -> None:
    k: int = 0
    while k < len(b.insts):
        inl_remap_old_targets(b.insts[k], insert_at, shift)
        k += 1

# C++ inline_at 逐条移植：slot_map/vreg 重映射 -> entry 指令 -> 克隆（单块就地 /
# 多块 CFG 手术：克隆块紧挨调用块 + cont 块）-> 调用方 Return 补槽释放。
def inl_at(work: InlineWork, f: IRFunc, fi: int, bi: int, ii: int, callee: IRFunc, cidx: int,
           call: IRInst,
           facts: tuple[list[int], list[int], list[int], int]) -> None:
    inl_at_nv(work, f, fi, bi, ii, callee, cidx, call, facts, work.nv[cidx])

# 显式 nvcallee 版本（self_unroll 自内联；对应 C++ inline_at 的 callee.vreg_ty.size() 面）。
def inl_at_nv(work: InlineWork, f: IRFunc, fi: int, bi: int, ii: int, callee: IRFunc, cidx: int,
              call: IRInst,
              facts: tuple[list[int], list[int], list[int], int],
              nv_callee: int) -> None:
    ctx: InlCtx = InlCtx(work, f, fi, bi, ii, callee, cidx, call, facts, nv_callee)
    one_block: bool = False
    if ctx.nb == 1:
        b0: list[IRInst] = callee.blocks[0].insts
        if len(b0) > 0 and b0[len(b0) - 1].op == "return":
            one_block = True
    if one_block:
        out: list[IRInst] = f.blocks[bi].insts
        suffix: list[IRInst] = []
        j: int = ii + 1
        while j < len(out):
            suffix.append(out[j])
            j += 1
        rem: int = len(out) - ii
        while rem > 0:
            out.pop()
            rem -= 1
        q: int = 0
        while q < len(ctx.entry_insts):
            out.append(ctx.entry_insts[q])
            q += 1
        insts0: list[IRInst] = callee.blocks[0].insts
        q = 0
        while q < len(insts0):
            src: IRInst = insts0[q]
            if src.op == "return":
                inl_emit_return(ctx, out, src)
                break
            if src.op == "load.slot" and src.dst >= 0 and ctx.rsub[src.dst] >= 0:
                q += 1
                continue
            out.append(inl_clone_inst(src, -1, ctx.vmap, ctx.nvcallee,
                                      ctx.rsub, ctx.slot_map, ctx.ns, ctx.cidx))
            q += 1
        q = 0
        while q < len(suffix):
            out.append(suffix[q])
            q += 1
        inl_release_at_returns(work, f, fi, ctx.new_owned)
        return
    nb: int = ctx.nb
    insert_at: int = ctx.insert_at
    shift: int = nb + 1
    out = f.blocks[bi].insts
    suffix: list[IRInst] = []
    j = ii + 1
    while j < len(out):
        suffix.append(out[j])
        j += 1
    rem = len(out) - ii
    while rem > 0:
        out.pop()
        rem -= 1
    fresh: list[IRBlock] = []
    k: int = 0
    while k < insert_at:
        b: IRBlock = f.blocks[k]
        if k != bi:
            inl_remap_old_block(b, insert_at, shift)
        fresh.append(b)
        k += 1
    head: IRBlock = fresh[len(fresh) - 1]
    q = 0
    while q < len(ctx.entry_insts):
        head.insts.append(ctx.entry_insts[q])
        q += 1
    head.insts.append(ir_make("jump", -1, "", [], ctx.clone_start, 0))
    cb: int = 0
    while cb < nb:
        srcb: IRBlock = callee.blocks[cb]
        db: IRBlock = IRBlock(0, "inline." + srcb.name, [])
        q = 0
        while q < len(srcb.insts):
            src = srcb.insts[q]
            if src.op == "return":
                inl_emit_return(ctx, db.insts, src)
                db.insts.append(ir_make("jump", -1, "", [], ctx.cont, 0))
                break
            if src.op == "load.slot" and src.dst >= 0 and ctx.rsub[src.dst] >= 0:
                q += 1
                continue
            db.insts.append(inl_clone_inst(src, ctx.clone_start, ctx.vmap, ctx.nvcallee,
                                           ctx.rsub, ctx.slot_map, ctx.ns, ctx.cidx))
            q += 1
        fresh.append(db)
        cb += 1
    contb: IRBlock = IRBlock(0, "inline.cont", [])
    if ctx.ret_slot >= 0:
        contb.insts.append(ir_make("load.slot", ctx.dst, ctx.cty, [], ctx.ret_slot, 0))
    q = 0
    while q < len(suffix):
        inl_remap_old_targets(suffix[q], insert_at, shift)
        contb.insts.append(suffix[q])
        q += 1
    fresh.append(contb)
    k = insert_at
    while k < len(f.blocks):
        b = f.blocks[k]
        inl_remap_old_block(b, insert_at, shift)
        fresh.append(b)
        k += 1
    ir_replace_blocks(f, fresh)
    inl_release_at_returns(work, f, fi, ctx.new_owned)

# C++ fn.env_slot >= 0（闭包要 %r10 传环境）：closure_flag bit0；-1（未交接）按无 env 退回。
def inl_has_env(f: IRFunc) -> bool:
    if f.closure_flag == 1 or f.closure_flag == 3:
        return True
    return False

# 静态函数值调用 -> call.direct（C++ rewrite_direct_calls 逐条对应）：函数值静态可解析
# （func.addr / 静态函数值 global）、callee 非入口、实参个数一致时改写；
# env_slot>=0（closure_flag bit0 交接；-1 未交接退文本口径 = 允许改写）。
def inl_rewrite_direct_calls(work: InlineWork, m: IRModule, fi: int, gfunc: list[int]) -> int:
    f: IRFunc = m.funcs[fi]
    nv: int = work.nv[fi]
    tabs: tuple[list[str], list[int], list[int]] = inl_def_tables(f, nv)
    def_op: list[str] = tabs[0]
    def_imm: list[int] = tabs[1]
    def_idx: list[int] = tabs[2]
    changed: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if ins.op == "call":
                av: int = inl_call_value(ins)
                c: int = -1
                if av >= 0 and av < nv:
                    if def_op[av] == "func.addr":
                        c = def_imm[av]
                    elif def_op[av] == "load.global":
                        gi: int = def_idx[av]
                        if gi >= 0 and gi < len(gfunc):
                            c = gfunc[gi]
                if c >= 0 and c != work.entry and c < len(m.funcs):
                    callee: IRFunc = m.funcs[c]
                    if inl_call_abi_safe(callee, ins) and not inl_has_env(callee) and len(callee.params) == len(inl_call_args(ins)):
                        new_uses: list[int] = []
                        q2: int = 1
                        while q2 < len(ins.uses):
                            new_uses.append(ins.uses[q2])
                            q2 += 1
                        ins.op = "call.direct"
                        ins.operands.function = c
                        ins.uses = new_uses
                        ir_inst_rebuild(ins)
                        changed += 1
            k += 1
        bi += 1
    return changed
# 恢复帧已在 gen.new 固定大小，不允许内联追加槽（inline.cpp）。
def inl_calls_in_function(work: InlineWork, m: IRModule, fi: int, gfunc: list[int],
                          recursive: list[int]) -> int:
    f: IRFunc = m.funcs[fi]
    if ir_func_is_generator(f):
        return 0
    any_: int = 0
    sites: int = 0
    growth: int = 0
    while sites < INL_MAX_SITES and growth < INL_MAX_GROWTH:
        nv: int = work.nv[fi]
        tabs: tuple[list[str], list[int], list[int]] = inl_def_tables(f, nv)
        def_op: list[str] = tabs[0]
        def_imm: list[int] = tabs[1]
        def_idx: list[int] = tabs[2]
        did: bool = False
        bi: int = 0
        while bi < len(f.blocks) and not did:
            insts: list[IRInst] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                cidx: int = -1
                if ins.op == "call.direct":
                    cidx = bce_direct_idx(ins)
                elif ins.op == "call":
                    av: int = inl_call_value(ins)
                    if av >= 0 and av < nv:
                        if def_op[av] == "func.addr":
                            cidx = def_imm[av]
                        elif def_op[av] == "load.global":
                            gi: int = def_idx[av]
                            if gi >= 0 and gi < len(gfunc):
                                cidx = gfunc[gi]
                if cidx < 0 or cidx == fi or cidx == work.entry or cidx >= len(m.funcs):
                    ii += 1
                    continue
                if recursive[cidx] == 1:
                    ii += 1
                    continue
                callee: IRFunc = m.funcs[cidx]
                if not inl_call_abi_safe(callee, ins) or not inl_can_inline(callee) or len(callee.blocks) == 0:
                    ii += 1
                    continue
                if len(callee.params) != len(inl_call_args(ins)):
                    ii += 1
                    continue
                n: int = inl_func_inst_count(callee)
                if n > INL_MAX_INST or len(callee.blocks) > INL_MAX_BLOCKS:
                    ii += 1
                    continue
                facts: tuple[list[int], list[int], list[int], int] = \
                    inl_callee_facts(callee, work.nv[cidx])
                inl_at(work, f, fi, bi, ii, callee, cidx, ins, facts)
                growth += n + 2
                sites += 1
                any_ = 1
                did = True
                m.stats.inline[0] += 1
                break
            bi += 1
        if not did:
            break
    return any_

# Resolve function values before both sweeps; the second sweep uses the same slot map.
def opt_pass_inline(m: IRModule) -> list[int]:
    # Physical call frames can be observable in a traceback.
    if m.observable_frames == 1:
        return [0, 0, 0]
    work: InlineWork = inl_prepare(m, 1)
    sites0: int = m.stats.inline[0]
    rew0: int = m.stats.inline[1]
    nf: int = len(m.funcs)
    gfunc: list[int] = inl_collect_gfunc(work, m) if work.entry >= 0 else inl_minus_list(len(m.globals))
    edges: list[list[int]] = inl_call_edges(work, m, gfunc)
    manager: AnalysisManager = ir_analysis_manager(m)
    graph: IRCallGraph = manager.resolved_calls(m, edges)
    rec: list[int] = graph.recursive
    chg: list[int] = ir_zero_list(nf)
    # Rewrite indirect calls between the two inline sweeps. Both sweeps
    # must retain the same slot map and high-water marks.
    for sweep in range(2):
        if sweep == 1:
            for ri in range(nf):
                if inl_rewrite_direct_calls(work, m, ri, gfunc) > 0:
                    chg[ri] = 1
        for fi in range(nf):
            if inl_calls_in_function(work, m, fi, gfunc, rec) == 1:
                chg[fi] = 1
            if work.nv[fi] > m.funcs[fi].vreg_size:
                m.funcs[fi].vreg_size = work.nv[fi]
    changed: int = 0
    for flag in chg:
        changed += flag
    m.stats.inline[2] += changed
    return [m.stats.inline[0] - sites0, m.stats.inline[1] - rew0, changed]

# 门控入口（文本 -> 文本）：--opt=inline = 仅内联链（与 C++ 受控链 oracle 'n' 同口径）。
def opt_inline_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_inline(m)
    return ir_emit_text(m)

# 报告（--opt=inline 时由 opt_report 调用）。
def opt_inline_report(stats: OptStats) -> str:
    return ("opt=inline sites=" + str(stats.inline[0]) +
            " rewrites=" + str(stats.inline[1]) +
            " changed_funcs=" + str(stats.inline[2]))
