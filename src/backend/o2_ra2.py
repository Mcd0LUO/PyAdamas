# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_ra2.py —— R74 M4 新增段：-O2 生产 RA（命名槽线性扫描）。
# stage0 src/backend/regalloc_scan.cpp assign_slot_regs_linear + regalloc.cpp
# build_slot_liveness + regalloc_report.cpp linear_scan_pool 逐位复刻（整型池
# kSlotRegs 6 个 + 浮点池 kFpSlotRegs 8 个，两套池各自独立扫描）。
# 门控：ASM_OPT2（--opt-level=2）+ ra2_linear_on()（PYADAMAS_NO_RA 未设置 = stage0
# 生产默认档；=1 时走旧频次路径，与契约 env / -O0 逐字节不变）。-O0 路径零调用。
# 顺序契约：asm_o2_ra.py → asm_o2_ra2.py（asm_analysis.analyze_func 槽提升分支与
# asm_o2_fpslot.o2_fpslot_analyze 运行时调用）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# 浮点常驻池（与 asm_o2_fpslot.FP_SLOT_REGS 同值；本段独立声明避免拼接顺序依赖）。
RA2_FP_REGS: list[str] = ["%xmm8", "%xmm9", "%xmm10", "%xmm11",
                         "%xmm12", "%xmm13", "%xmm14", "%xmm15"]
def m4_is_optional_ty(t: str) -> int:
    # 顶层 Optional：自举 IR 文本写成 "T | None"（lower 的规范形态是 None 在尾）。
    # 不能直接用 ty_strip_optional：它做子串查找，会把容器里的嵌套
    # Optional（list[tuple[int | None, ...]]）误判成顶层 Optional。
    # 被 asm_o2.m4_is_float_or_unk 调用（跨块 vreg / 块内临时候选排除）。
    if len(t) < 7:
        return 0
    if t[len(t) - 7:] != " | None":
        return 0
    return 1


# 位置编码：块号 << 20 | 块内指令下标（stage0 regalloc_report.cpp kBlockStride）。
RA2_BLK_STRIDE: int = 1048576
# PYADAMAS_NO_RA 懒读一次（-O0 路径不触发）。
RA2_ENV_READ: list[int] = [0]
RA2_LINEAR_ON: list[int] = [0]


def ra2_linear_on() -> int:
    # stage0 regalloc_scan.cpp：static const bool ra_off = getenv("PYADAMAS_NO_RA") != nullptr;
    # 默认（未设置）走线性扫描；显式设置（含空串）回退频次路径。
    if RA2_ENV_READ[0] == 1:
        return RA2_LINEAR_ON[0]
    RA2_ENV_READ[0] = 1
    if os.getenv("PYADAMAS_NO_RA") == None:
        RA2_LINEAR_ON[0] = 1
    return RA2_LINEAR_ON[0]


def ra2_addr_taken(f: Func) -> list[int]:
    # stage0 build_slot_liveness：取过地址的槽不参与提升。
    ns: int = f.n_named
    at: list[int] = zero_list(ns)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "slot.addr" and ins.sidx >= 0 and ins.sidx < ns:
                at[ins.sidx] = 1
    return at


def ra2_hazard(f: Func, m: Module) -> list[int]:
    # stage0 build_slot_liveness 的 handler hazard：保护区内 store + 函数内任意 load。
    ns: int = f.n_named
    hz: list[int] = zero_list(ns)
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf == 0:
        return hz
    nb: int = len(f.blocks)
    in_handler: list[int] = zero_list(nb)
    opened: int = 0
    b: int = 0
    while b < nb:
        for ins in f.blocks[b].insts:
            if ins.op == "call.rt" and ins.rt == "pa_handler_push":
                opened += 1
            elif ins.op == "call.rt" and (ins.rt == "pa_handler_leave" or ins.rt == "pa_handler_discard"):
                if opened > 0:
                    opened -= 1
        if opened > 0:
            in_handler[b] = 1
        b += 1
    s: int = 0
    while s < ns:
        wrote: int = 0
        readv: int = 0
        b = 0
        while b < nb:
            for ins in f.blocks[b].insts:
                if ins.op == "store.slot":
                    if ins.sidx == s and in_handler[b] == 1:
                        wrote = 1
                elif ins.op == "load.slot":
                    if ins.sidx == s:
                        readv = 1
            b += 1
        if wrote == 1 and readv == 1:
            hz[s] = 1
        s += 1
    return hz


def ra2_runtime_write(f: Func) -> list[int]:
    # stage0 build_slot_liveness：DictTryGet 由运行时直写栈槽（不是 StoreSlot），
    # 提升后寄存器副本不会跟着更新 → 一律留在内存。
    ns: int = f.n_named
    w: list[int] = zero_list(ns)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[Inst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: Inst = insts[ii]
            if ins.op == "call.rt" and ins.rt == "pa_dict_try_get":
                s0: int = dict_tryget_slot(f, bi, ii)
                if s0 >= 0 and s0 < ns:
                    w[s0] = 1
            ii += 1
        bi += 1
    return w


def ra2_freq_skip_runtime_write(f: Func, hz: list[int]) -> None:
    # R75 dict：-O2 频次路径（契约 env PYADAMAS_NO_RA=1）同样不能提升运行时
    # 直写槽（DictTryGet 的值出口由 pa_dict_try_get 直接写栈槽，提升后的寄存器
    # 副本不会跟着更新 → 命中分支读回旧值）。生产档线性扫描（ra2_cand_slots）
    # 一直排除这类槽；频次路径此前照抄 stage0 的同源缺口。只改 -O2 契约口径，
    # -O0 canonical 逐字节不变（hz 在这里是「不提升」标记，仅频次路径消费）。
    if ASM_OPT2[0] != 1 or f.is_gen == 1:
        return
    w: list[int] = ra2_runtime_write(f)
    s: int = 0
    while s < len(w):
        if w[s] == 1:
            hz[s] = 1
        s += 1


def ra2_cand_slots(f: Func, at: list[int], hz: list[int], want_fp: int) -> list[int]:
    # stage0 build_slot_liveness 候选集：非堆、非 unknown（含显式联合域）、非形参直通、
    # 非取地址、非 handler hazard、非运行时直写；整型池 / 浮点池分开（want_fp 选择）。
    ns: int = f.n_named
    dw: list[int] = ra2_runtime_write(f)
    cands: list[int] = []
    s: int = 0
    while s < ns:
        t: str = f.slot_ty[s]
        cls: int = ty_class(f.types, t)
        skip: int = 0
        if cls == 1 or cls == 2 or cls == -1:
            skip = 1
        if f.pin_entry[s] != "":
            skip = 1
        if at[s] == 1 or hz[s] == 1 or dw[s] == 1:
            skip = 1
        fp: int = 0
        if is_fp_ty(t) == 1:
            fp = 1
        if fp != want_fp:
            skip = 1
        if skip == 0:
            cands.append(s)
        s += 1
    return cands


def ra2_liveness(f: Func, cands: list[int]) -> list[list[list[int]]]:
    # stage0 build_slot_liveness 第 2-4 步：块级 use/def 位图 + 不动点。
    # 返回 [live_in, live_out]，元素是 [块][字] 的位图。
    nb: int = len(f.blocks)
    ns: int = f.n_named
    nc: int = len(cands)
    words: int = (nc + 63) // 64
    cin: list[int] = neg_list(ns)
    i: int = 0
    while i < nc:
        cin[cands[i]] = i
        i += 1
    succ: list[list[int]] = m4_block_succ(f)
    use_b: list[list[int]] = []
    def_b: list[list[int]] = []
    b: int = 0
    while b < nb:
        ub: list[int] = zero_list(words)
        db: list[int] = zero_list(words)
        for ins in f.blocks[b].insts:
            if ins.sidx < 0 or ins.sidx >= ns:
                continue
            ci: int = cin[ins.sidx]
            if ci < 0:
                continue
            w: int = ci >> 6
            bit: int = 1 << (ci & 63)
            if ins.op == "load.slot":
                if (db[w] & bit) == 0:
                    ub[w] = ub[w] | bit
            elif ins.op == "store.slot":
                db[w] = db[w] | bit
        use_b.append(ub)
        def_b.append(db)
        b += 1
    live_in: list[list[int]] = []
    live_out: list[list[int]] = []
    b = 0
    while b < nb:
        live_in.append(zero_list(words))
        live_out.append(zero_list(words))
        b += 1
    chg: int = 1
    rounds: int = 0
    while chg == 1 and rounds < 4096:
        chg = 0
        rounds += 1
        b = nb - 1
        while b >= 0:
            ob: list[int] = zero_list(words)
            for sb in succ[b]:
                w: int = 0
                while w < words:
                    ob[w] = ob[w] | live_in[sb][w]
                    w += 1
            inn: list[int] = zero_list(words)
            w = 0
            while w < words:
                inn[w] = use_b[b][w] | (ob[w] & (0 - 1 - def_b[b][w]))
                w += 1
            same: int = 1
            w = 0
            while w < words:
                if ob[w] != live_out[b][w]:
                    same = 0
                if inn[w] != live_in[b][w]:
                    same = 0
                w += 1
            if same == 0:
                live_out[b] = ob
                live_in[b] = inn
                chg = 1
            b -= 1
    return [live_in, live_out]


def ra2_pos_first(nc: int) -> list[int]:
    lst: list[int] = []
    i: int = 0
    while i < nc:
        lst.append(BIG)
        i += 1
    return lst


def ra2_scan(f: Func, cands: list[int], regs: list[str], live: list[list[list[int]]]) -> list[str]:
    # stage0 linear_scan_pool：区间 = 块内 load/store 精确位置 + live-in/out 覆盖整块；
    # 按 (起点, 候选下标) 排序后线性扫描；寄存器耗尽时溢出「当前终点最远」的区间。
    ns: int = f.n_named
    nb: int = len(f.blocks)
    nc: int = len(cands)
    nreg: int = len(regs)
    first: list[int] = ra2_pos_first(nc)
    last: list[int] = neg_list(nc)
    cin: list[int] = neg_list(ns)
    i: int = 0
    while i < nc:
        cin[cands[i]] = i
        i += 1
    live_in: list[list[int]] = live[0]
    live_out: list[list[int]] = live[1]
    b: int = 0
    while b < nb:
        blk_lo: int = b * RA2_BLK_STRIDE
        blk_hi: int = blk_lo + len(f.blocks[b].insts)
        pos: int = blk_lo
        for ins in f.blocks[b].insts:
            if ins.sidx >= 0 and ins.sidx < ns:
                ci: int = cin[ins.sidx]
                if ci >= 0 and (ins.op == "load.slot" or ins.op == "store.slot"):
                    if pos < first[ci]:
                        first[ci] = pos
                    if pos > last[ci]:
                        last[ci] = pos
            pos += 1
        ci = 0
        while ci < nc:
            w: int = ci >> 6
            bit: int = 1 << (ci & 63)
            if (live_in[b][w] & bit) != 0 or (live_out[b][w] & bit) != 0:
                if blk_lo < first[ci]:
                    first[ci] = blk_lo
                if blk_hi > last[ci]:
                    last[ci] = blk_hi
            ci += 1
        b += 1
    # 活区间按 (起点升序, 候选下标升序) 插入排序（std::sort 同判据）。
    lbeg: list[int] = []
    lend: list[int] = []
    lci: list[int] = []
    i = 0
    while i < nc:
        if last[i] >= 0:
            lbeg.append(first[i])
            lend.append(last[i])
            lci.append(i)
        i += 1
    nl: int = len(lbeg)
    i = 1
    while i < nl:
        j: int = i
        while j > 0:
            a3: int = j - 1
            sw: int = 0
            if lbeg[j] < lbeg[a3]:
                sw = 1
            elif lbeg[j] == lbeg[a3] and lci[j] < lci[a3]:
                sw = 1
            if sw == 1:
                tb: int = lbeg[j]
                lbeg[j] = lbeg[a3]
                lbeg[a3] = tb
                te: int = lend[j]
                lend[j] = lend[a3]
                lend[a3] = te
                tc: int = lci[j]
                lci[j] = lci[a3]
                lci[a3] = tc
                j -= 1
            else:
                j = 0
        i += 1
    out: list[str] = []
    s: int = 0
    while s < ns:
        out.append("")
        s += 1
    if nl == 0:
        return out
    end_of: list[int] = neg_list(nc)
    i = 0
    while i < nl:
        end_of[lci[i]] = lend[i]
        i += 1
    owner: list[int] = neg_list(nreg)
    active: list[int] = []
    i = 0
    while i < nl:
        ci = lci[i]
        beg: int = lbeg[i]
        # 回收区间终点 < 当前起点的活跃项（同一条指令位置不回收：stage0 判据 end < beg）。
        w2: int = 0
        while w2 < len(active):
            a: int = active[w2]
            if end_of[a] < beg:
                r: int = 0
                while r < nreg:
                    if owner[r] == a:
                        owner[r] = -1
                    r += 1
                active.pop(w2)
            else:
                w2 += 1
        free_r: int = -1
        r = 0
        while r < nreg:
            if owner[r] < 0:
                free_r = r
                r = nreg
            else:
                r += 1
        if free_r >= 0:
            owner[free_r] = ci
            out[cands[ci]] = regs[free_r]
            active.append(ci)
            i += 1
            continue
        # 寄存器耗尽：找当前终点最远的活跃区间（并列取更早进入 active 的）。
        worst: int = 0
        w2 = 1
        while w2 < len(active):
            if end_of[active[w2]] > end_of[active[worst]]:
                worst = w2
            w2 += 1
        if end_of[active[worst]] > end_of[ci]:
            freed: int = -1
            r = 0
            while r < nreg:
                if owner[r] == active[worst]:
                    freed = r
                    r = nreg
                else:
                    r += 1
            if freed >= 0:
                out[cands[active[worst]]] = ""
                owner[freed] = ci
                out[cands[ci]] = regs[freed]
                active[worst] = ci
        i += 1
    return out


def ra2_int_slots(m: Module, f: Func, at: list[int], hz: list[int]) -> list[str]:
    # assign_slot_regs_linear 的整型池部分（槽编号 <-> 寄存器，空 = 落栈）。
    cands: list[int] = ra2_cand_slots(f, at, hz, 0)
    live: list[list[list[int]]] = ra2_liveness(f, cands)
    return ra2_scan(f, cands, SLOT_REGS, live)


def ra2_n_saved(slot_reg: list[str]) -> int:
    # stage0：n_saved_regs_ = 用到的最高寄存器下标 + 1（中间空洞也按前缀 push）。
    n_used: int = 0
    r: int = 0
    while r < MAX_SLOT_REGS:
        any_s: int = 0
        s: int = 0
        while s < len(slot_reg):
            if slot_reg[s] == SLOT_REGS[r]:
                any_s = 1
            s += 1
        if any_s == 1:
            n_used = r + 1
        r += 1
    return n_used


def ra2_fp_slots(m: Module, f: Func, at: list[int], hz: list[int]) -> list[int]:
    # assign_slot_regs 的浮点池线性扫描：返回按槽号升序的提升槽，并写 f.slot_reg。
    cands: list[int] = ra2_cand_slots(f, at, hz, 1)
    live: list[list[list[int]]] = ra2_liveness(f, cands)
    out: list[str] = ra2_scan(f, cands, RA2_FP_REGS, live)
    slots: list[int] = []
    s: int = 0
    while s < f.n_named:
        if out[s] != "":
            f.slot_reg[s] = out[s]
            slots.append(s)
        s += 1
    return slots


def ra2_fp_regidx(f: Func, slots: list[int]) -> list[int]:
    # 提升槽在 FP_SLOT_REGS 里的下标（fpslot 的 fpidx/掩码按 fp_slots 顺序编号）。
    idx: list[int] = []
    j: int = 0
    while j < len(slots):
        s: int = slots[j]
        rg: str = f.slot_reg[s]
        r: int = 0
        while r < len(RA2_FP_REGS):
            if RA2_FP_REGS[r] == rg:
                idx.append(r)
                r = len(RA2_FP_REGS)
            else:
                r += 1
        j += 1
    return idx


def ra2_slotalias_on() -> int:
    # stage0 ra_slot_alias_on：PYADAMAS_RA_SLOTALIAS=0 关，其余（含未设）开。
    # 契约档（NO_RA=1）按 M4 参考口径（RA_SLOTALIAS=0）一并关掉，保证契约产物逐字节不变。
    if ra2_linear_on() == 0:
        return 0
    v = os.getenv("PYADAMAS_RA_SLOTALIAS")
    if v != None:
        if v == "0":
            return 0
    return 1


def ra2_slot_alias(f: Func) -> list[int]:
    # stage0 backend/ra_opt.cpp ra_opt_readonly_alias（PYADAMAS_RA_SLOTALIAS，默认开）：
    # vreg 是「整函数驻留 GPR、函数内从未被写、且该寄存器不被别的槽复用」的槽的
    # 单定义 LoadSlot → 值恒等于槽寄存器，直接别名（不占新寄存器、不改 n_saved）。
    # 返回按 vreg 的已别名标记；被别名者从跨块候选池剔除（stage0 erase_if）。
    nv: int = f.nv
    ns: int = f.n_named
    aliased: list[int] = zero_list(nv)
    if nv == 0 or ns == 0:
        return aliased
    if ra2_slotalias_on() == 0:
        return aliased
    # 1) 槽是否被写过（StoreSlot/SlotAddr/带槽号的 CallRt）+ 运行时直写槽。
    sw: list[int] = ra2_runtime_write(f)
    def_cnt: list[int] = zero_list(nv)
    def_op: list[str] = []
    def_idx: list[int] = neg_list(nv)
    v: int = 0
    while v < nv:
        def_op.append("")
        v += 1
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.sidx >= 0 and ins.sidx < ns:
                if ins.op == "store.slot" or ins.op == "slot.addr" or ins.op == "call.rt":
                    sw[ins.sidx] = 1
            if ins.dst >= 0 and ins.dst < nv:
                if def_cnt[ins.dst] == 0:
                    def_op[ins.dst] = ins.op
                    def_idx[ins.dst] = ins.sidx
                def_cnt[ins.dst] += 1
    # 2) 寄存器必须全函数单射（线性扫描会让不重叠区间的槽复用同一寄存器）。
    reg_users: list[int] = zero_list(MAX_SLOT_REGS)
    s: int = 0
    while s < ns:
        r: int = 0
        while r < MAX_SLOT_REGS:
            if f.slot_reg[s] != "" and f.slot_reg[s] == SLOT_REGS[r]:
                reg_users[r] += 1
            r += 1
        s += 1
    # 3) 别名判定（类型白名单 int/bool：stage0 ra_opt_int_ty 同口径）。
    v = 0
    while v < nv:
        skip: int = 0
        if f.o2_vreg_reg[v] != "":
            skip = 1
        if f.use_count[v] == 0:
            skip = 1
        if def_cnt[v] != 1 or def_op[v] != "load.slot":
            skip = 1
        s2: int = def_idx[v]
        if s2 < 0 or s2 >= ns:
            skip = 1
        if skip == 0:
            if sw[s2] == 1 or f.slot_reg[s2] == "":
                skip = 1
        if skip == 0:
            excl: int = 0
            r = 0
            while r < MAX_SLOT_REGS:
                if f.slot_reg[s2] == SLOT_REGS[r] and reg_users[r] == 1:
                    excl = 1
                r += 1
            if excl == 0:
                skip = 1
        if skip == 0:
            ts: str = f.slot_ty[s2]
            tv: str = m4_ty_of(f, v)
            if ty_class(f.types, ts) != 0 or is_fp_ty(ts) == 1:
                skip = 1
            if ts == "" or ts == "None":
                skip = 1
            if ty_class(f.types, tv) != 0 or is_fp_ty(tv) == 1:
                skip = 1
        if skip == 0:
            aliased[v] = 1
            f.o2_vreg_reg[v] = f.slot_reg[s2]
        v += 1
    return aliased
