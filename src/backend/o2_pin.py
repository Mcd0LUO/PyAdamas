# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_pin.py —— M4 新增段：形参入口 ABI 寄存器直通（param pin）。
# stage0 cpp-final:src/backend/param_pin.cpp compute_param_entry_regs 的逐位复刻：把「全部读取都
# 在任何破坏实参寄存器的指令之前」的 int/bool 形参留在入口 ABI 寄存器里（序言不落实参、
# 槽不参与提升、load.slot 别名到实参寄存器；实参寄存器从块内临时池摘掉）。
# 门控：仅 ASM_OPT2（--opt-level=2）路径调用；-O0 路径零调用（pin_entry 置空）。
# 顺序契约：asm_o2_layout.py → asm_o2_pin.py → asm_emit_alu.py（analyze_func 运行时调用）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def pin_scalar_ty(f: Func, v: int) -> bool:
    # stage0 param_pin.cpp scalar lambda：类型缺失视为标量；int/bool/float 是标量，
    # 其余（unknown/堆类型/定宽整型）都不是。
    t: str = ""
    if v >= 0 and v < len(f.vtypes):
        t = f.vtypes[v]
    if t == "" or t == "int" or t == "bool" or t == "float":
        return True
    return False


def pin_clobbers_arg_regs(ins: Inst, f: Func) -> bool:
    # stage0 param_pin.cpp clobbers_arg_regs：这条指令是否可能破坏整型 ABI 实参
    # 寄存器（自己写实参寄存器，或内部会发调用）。白名单之外一律保守当破坏点。
    op: str = ins.op
    if op in ("const.int", "const.float", "const.none", "const.str"):
        return False
    if op in ("load.slot", "load.global", "mov"):
        return False
    if op in ("class.addr", "field.get"):
        return False
    if op in ("branch", "jump", "return"):
        return False
    if len(op) > 4 and op.startswith("bin."):
        # 字符串/复数运算走运行时；除零/取模/幂可能抛；移位量必须进 %cl。
        if ins.typ == "str" or ins.typ == "complex":
            return True
        if op in ("bin.shl", "bin.shr"):
            return True
        if op in ("bin.div", "bin.mod", "bin.floordiv", "bin.pow"):
            return True
        return False
    if len(op) > 3 and op.startswith("un."):
        # `not x` 在 x 是 unknown 时发 pa_truth_unknown（会写 %rdi）。
        if op == "un.not":
            if len(ins.uses) > 0:
                at: str = ""
                if ins.uses[0] >= 0 and ins.uses[0] < len(f.vtypes):
                    at = f.vtypes[ins.uses[0]]
                if at == "" or at == "unknown":
                    return True
                return False
            return True
        if ins.typ == "int" or ins.typ == "bool" or ins.typ == "float":
            return False
        return True
    if len(op) > 4 and op.startswith("cmp."):
        if len(ins.uses) >= 2 and pin_scalar_ty(f, ins.uses[0]) and pin_scalar_ty(f, ins.uses[1]):
            return False
        return True
    if op == "field.set":
        # 非浮点字段写借 ABI 的 scratch_field（SysV = %rcx = 第 4 个整型实参寄存器）。
        return True
    return True


def pin_preds(f: Func) -> list[list[int]]:
    # stage0 param_pin.cpp 的前驱表（与 layout 的 build_succ 不同：default 分支把
    # 非终止指令（含不返回运行时调用）都补 b+1 边）。
    nb: int = len(f.blocks)
    preds: list[list[int]] = []
    b: int = 0
    while b < nb:
        preds.append([])
        b += 1
    b = 0
    while b < nb:
        insts: list[Inst] = f.blocks[b].insts
        if not insts:
            if b + 1 < nb:
                preds[b + 1].append(b)
        else:
            last: Inst = insts[len(insts) - 1]
            if last.op == "jump":
                if last.tgt >= 0 and last.tgt < nb:
                    preds[last.tgt].append(b)
            elif last.op == "branch":
                if last.tgt >= 0 and last.tgt < nb:
                    preds[last.tgt].append(b)
                if last.tgt2 >= 0 and last.tgt2 < nb:
                    preds[last.tgt2].append(b)
            elif (last.op == "return" or last.op == "gen.yield" or last.op == "gen.await"
                  or last.op == "gen.rethrow" or last.op == "gen.done"):
                pass
            else:
                if b + 1 < nb:
                    preds[b + 1].append(b)
        b += 1
    return preds


def pin_has_eh_regions(f: Func) -> bool:
    # stage0 的 f.eh_regions（零开销 EH 保护区）：canonical IR 侧只有 eh.* 标记。
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "eh.begin" or ins.op == "eh.end" or ins.op == "eh.landing.pad":
                return True
    return False


def o2_pin_analyze(m: Module, f: Func) -> None:
    # -O2 形参入口寄存器直通判定；-O0/不满足门控时 pin_entry 为空（零调用）。
    ns: int = f.n_named
    pin: list[str] = []
    i: int = 0
    while i < ns:
        pin.append("")
        i += 1
    f.pin_entry = pin
    if m.plan.opt2 != 1:
        return
    if f.is_gen == 1:
        return
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf != 0:
        return
    if m.tags_on == 1:
        return
    if pin_has_eh_regions(f):
        return
    nb: int = len(f.blocks)
    if ns == 0 or nb == 0 or len(f.params) == 0:
        return
    nv: int = f.nv
    # ── 1. 每块第一个「可能破坏实参寄存器」的指令位置 ──
    has_clob: list[int] = zero_list(nb)
    first_clob: list[int] = neg_list(nb)
    b: int = 0
    while b < nb:
        pos: int = 0
        for ins in f.blocks[b].insts:
            if pin_clobbers_arg_regs(ins, f):
                has_clob[b] = 1
                first_clob[b] = pos
                break
            pos += 1
        b += 1
    # ── 2. 入口到各块「沿途没有破坏点」的必须性分析（AND over preds）──
    preds: list[list[int]] = pin_preds(f)
    inn: list[int] = zero_list(nb)
    out: list[int] = zero_list(nb)
    if nb > 0:
        inn[0] = 1
    changed: bool = True
    guard: int = 0
    while changed and guard < 2000:
        guard += 1
        changed = False
        b = 0
        while b < nb:
            nin: int = 0
            if b == 0:
                nin = 1
            elif len(preds[b]) == 0:
                nin = 0
            else:
                nin = 1
                for q in preds[b]:
                    if out[q] == 0:
                        nin = 0
                        break
            nout: int = nin
            if has_clob[b] == 1:
                nout = 0
            if nin != inn[b] or nout != out[b]:
                inn[b] = nin
                out[b] = nout
                changed = True
            b += 1
    # ── 3. 只读性：写过的槽 / 取过地址的槽一律出局 ──
    # （stage0 还把运行时直写的 DictTryGet 值出口槽标 written；那是 opt pass 新建的
    # 值槽，不可能与形参槽重合，pa 侧省略该条。）
    written: list[int] = zero_list(ns)
    for bb in f.blocks:
        for x in bb.insts:
            if x.op == "store.slot" or x.op == "slot.addr":
                if x.sidx >= 0 and x.sidx < ns:
                    written[x.sidx] = 1
    # ── 4. 逐形参判定 ──
    ptypes: list[str] = []
    for p in f.params:
        ptypes.append(p.ty)
    locs: list[list[int]] = classify_args_abi(f.plan.abi, ptypes)
    pi: int = 0
    while pi < len(f.params) and pi < len(locs):
        p: Param = f.params[pi]
        l: list[int] = locs[pi]
        s: int = p.slot
        ok: bool = True
        if s < 0 or s >= ns:
            ok = False
        if ok and l[0] == 1:
            ok = False
        if ok and l[2] >= 0:
            ok = False
        if ok and l[1] < 0:
            ok = False
        if ok and p.ty != "int" and p.ty != "bool":
            ok = False
        if ok and written[s] == 1:
            ok = False
        # 收集该槽的全部 load：rec = [块, 块内第一个破坏点, dst vreg, ok]。
        recs: list[list[int]] = []
        if ok:
            b = 0
            while b < nb and ok:
                first: int = first_clob[b]
                pos = 0
                for x in f.blocks[b].insts:
                    if x.op == "load.slot" and x.sidx == s:
                        if inn[b] == 0:
                            ok = False
                            break
                        if first >= 0 and pos >= first:
                            ok = False
                            break
                        d: int = x.dst
                        if d < 0 or d >= nv or f.def_count[d] != 1:
                            ok = False
                            break
                        rec: list[int] = []
                        rec.append(b)
                        rec.append(first)
                        rec.append(d)
                        rec.append(1)
                        recs.append(rec)
                    pos += 1
                b += 1
        if ok and len(recs) == 0:
            ok = False
        # 每个 load 的 dst vreg 的全部使用必须同块、且在块内第一个破坏点之前。
        if ok:
            b = 0
            while b < nb and ok:
                pos = 0
                for x in f.blocks[b].insts:
                    for u in x.uses:
                        ri: int = 0
                        while ri < len(recs):
                            if recs[ri][2] == u and recs[ri][3] == 1:
                                lim: int = recs[ri][1]
                                if recs[ri][0] != b or (lim >= 0 and pos >= lim):
                                    recs[ri][3] = 0
                            ri += 1
                    pos += 1
                b += 1
            for rec in recs:
                if rec[3] == 0:
                    ok = False
        if ok:
            pin[s] = f.plan.abi.arg_int[l[1]]
        pi += 1


def pin_skip_param(f: Func, p: Param) -> bool:
    # 形参入口寄存器直通的槽不落实参（值一直在入口实参寄存器里）。
    if p.slot >= 0 and p.slot < len(f.pin_entry):
        if f.pin_entry[p.slot] != "":
            return True
    return False


def pin_load_slot(st: EmitState, f: Func, ins: Inst) -> bool:
    # stage0 cpp-final:src/backend/ops.cpp gen_load_slot 的分支：单次使用别名到入口实参
    # 寄存器（value 已在寄存器里，整条 load 消失），否则搬一次真 mov。
    # 返回 1 = 已处理（调用方直接 return）。
    if ins.sidx < 0 or ins.sidx >= len(f.pin_entry):
        return False
    er: str = f.pin_entry[ins.sidx]
    if er == "":
        return False
    if (st.dst_loc == "" and ins.dst >= 0 and f.use_count[ins.dst] == 1
            and f.cross_block[ins.dst] == 0):
        st.alias[ins.dst] = er
        st.alias_gen[ins.dst] = st.gen
        st.alias_set.append(ins.dst)
        return True
    move_to(st, dst_mop(f, st, ins.dst), er)
    return True
