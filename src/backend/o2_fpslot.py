# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_fpslot.py —— M4 新增段：-O2 浮点命名槽提升到 xmm8-15。
# stage0 cpp-final:src/backend/regalloc_scan.cpp assign_slot_regs 的 hot_fp 频次路径 +
# cpp-final:src/backend/regalloc.cpp 的 fp_promoted_slots / slot_fpidx / build_fp_liveness /
# spill_fp_slots / reload_fp_slots 逐位复刻，外加 cpp-final:src/backend/gen_block.cpp 的
# 逐指令 live-after 掩码（含「别名 load 的 use 点也算一次读」修正）。
# 门控：仅 ASM_OPT2（--opt-level=2）路径调用；-O0 路径零调用（fp_slots 恒空）。
# 顺序契约：asm_o2_pin.py → asm_o2_fpslot.py → asm_emit_alu.py（analyze_func / emit_block 运行时调用）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


# stage0 cpp-final:src/common/target_abi.cpp kFpPool（只用 SysV 段；Win64 池相同）。
FP_SLOT_REGS: list[str] = ["%xmm8", "%xmm9", "%xmm10", "%xmm11",
                           "%xmm12", "%xmm13", "%xmm14", "%xmm15"]
# Win64 只有 xmm0-5 是 volatile，且 xmm0-3 是浮点实参寄存器；槽提升只用
# xmm4/xmm5，无需在序言保存非易失 XMM（也不碰 pa_win_setjmp 的假设）。
WIN64_FP_SLOT_REGS: list[str] = ["%xmm4"]


def fpslot_win64_pool(f: Func) -> list[str]:
    # Win64 只有 volatile xmm3-5 可给块内浮点临时/提升槽共用。先只拿
    # xmm4 提升 1 个最热浮点槽，保留 xmm3/xmm5 给块内临时池（nbody 这类
    # 浮点表达式密集的热循环更依赖临时寄存器）。
    return ["%xmm4"]


def fpslot_is_xmm(s: str) -> bool:
    if len(s) > 4 and s.startswith("%xmm"):
        return True
    return False


def fpslot_smem(f: Func, s: int) -> str:
    # 槽的栈副本（提升槽也在帧里；spill/reload 用这个地址而不是 slot_mop）。
    return str(f.out_bytes + 8 * s) + "(%rsp)"


def o2_fpslot_analyze(m: Module, f: Func) -> None:
    # -O2 浮点命名槽提升 + 调用点 spill/reload 掩码；-O0 零成本（直接返回）。
    f.fp_slots = []
    f.fp_masks = []
    if m.plan.opt2 != 1:
        return
    if f.is_gen == 1:
        return
    if m.plan.abi.win64 == 1:
        hf0: int = 0
        if f.idx >= 0 and f.idx < len(m.handler_flags):
            hf0 = m.handler_flags[f.idx]
        if hf0 == 1:
            return
    ns: int = f.n_named
    if ns == 0:
        return
    slot_pool: list[str] = FP_SLOT_REGS
    if m.plan.abi.win64 == 1:
        slot_pool = fpslot_win64_pool(f)
    # ── 1. 候选打分（与整型槽频次路径同口径：load/store 各计一次；取地址槽不计）──
    addr_taken: list[int] = zero_list(ns)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "slot.addr" and ins.sidx >= 0 and ins.sidx < ns:
                addr_taken[ins.sidx] = 1
    score: list[int] = zero_list(ns)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "load.slot" or ins.op == "store.slot":
                if ins.sidx >= 0 and ins.sidx < ns:
                    if addr_taken[ins.sidx] == 0:
                        score[ins.sidx] += 1
    # ── 2. handler-hazard 槽不提升（longjmp 会回滚寄存器；同整型路径）──
    hz: list[int] = zero_list(ns)
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    nb: int = len(f.blocks)
    if hf == 1:
        in_handler: list[int] = zero_list(nb)
        opened: int = 0
        b: int = 0
        while b < nb:
            for ins in f.blocks[b].insts:
                if ins.op == "call.rt" and ins.rt == "pa_handler_push":
                    opened += 1
                elif ins.op == "call.rt" and (ins.rt == "pa_handler_leave" or
                                               ins.rt == "pa_handler_discard"):
                    if opened > 0:
                        opened -= 1
            if opened > 0:
                in_handler[b] = 1
            b += 1
        s0: int = 0
        while s0 < ns:
            wrote: bool = False
            readv: bool = False
            b = 0
            while b < nb:
                for ins in f.blocks[b].insts:
                    if ins.op == "store.slot":
                        if ins.sidx == s0 and in_handler[b] == 1:
                            wrote = True
                    elif ins.op == "load.slot":
                        if ins.sidx == s0:
                            readv = True
                b += 1
            if wrote and readv:
                hz[s0] = 1
            s0 += 1
    # ── 3. 候选选择：生产档（PYADAMAS_NO_RA 未设置）走线性扫描（stage0
    # assign_slot_regs 的浮点池 linear_scan_pool；两套池独立扫描），否则保留
    # hot_fp 频次路径（PYADAMAS_NO_RA=1 契约 env 口径，逐字节不变）。──
    hot_s: list[int] = []
    hot_r: list[int] = []
    lin: bool = False
    if f.is_gen == 0 and f.plan.linear_ra == 1:
        lin = True
    if lin:
        hot_s = ra2_fp_slots(m, f, addr_taken, hz, slot_pool)
        hot_r = ra2_fp_regidx(f, hot_s, slot_pool)
    else:
        hot_n: list[int] = []
        s: int = 0
        while s < ns:
            if score[s] > 0 and hz[s] == 0 and addr_taken[s] == 0:
                # 形参入口寄存器直通的槽不参与提升（同整型路径）。
                if f.pin_entry[s] == "":
                    if is_fp_ty(f.slot_ty[s]) == 1:
                        hot_s.append(s)
                        hot_n.append(score[s])
            s += 1
        i: int = 1
        while i < len(hot_s):
            j: int = i
            while j > 0:
                a3: int = j - 1
                swap2: bool = False
                if hot_n[j] > hot_n[a3]:
                    swap2 = True
                elif hot_n[j] == hot_n[a3] and hot_s[j] < hot_s[a3]:
                    swap2 = True
                if swap2:
                    tn: int = hot_n[j]
                    hot_n[j] = hot_n[a3]
                    hot_n[a3] = tn
                    tv: int = hot_s[j]
                    hot_s[j] = hot_s[a3]
                    hot_s[a3] = tv
                    j -= 1
                else:
                    j = 0
            i += 1
    # 线性扫描路径（生产档）：stage0 assign_slot_regs 把**所有**拿到寄存器的
    # 浮点槽都放进 fp_promoted_slots（按槽号升序），数量可以超过 xmm8-15 的
    # 个数——不同活跃区间的槽复用同一寄存器，掩码位按槽计而不是按寄存器计。
    # 以前这里无条件截断到 8，槽号靠后的提升槽（如内联展开出来的累加器）
    # 没有掩码位，调用点不 spill → 被调用者踩掉（236_fp_spill_call 的 tight
    # 在 __main 里内联后复现）。频次路径（契约档）仍只提升前 8 个。
    kf: int = len(hot_s)
    if not lin and kf > len(slot_pool):
        kf = len(slot_pool)
    # 活跃掩码只有一个 64 位字；超出可表示范围的槽必须回到栈上，
    # 不能给它们分配寄存器却遗漏调用点保护，或让位号回绕。
    while kf > 64:
        kf -= 1
        f.slot_reg[hot_s[kf]] = ""
    if kf == 0:
        return
    fpidx: list[int] = neg_list(ns)
    j = 0
    while j < kf:
        f.fp_slots.append(hot_s[j])
        regi: int = j
        if lin:
            regi = hot_r[j]
        f.slot_reg[hot_s[j]] = slot_pool[regi]
        fpidx[hot_s[j]] = j
        j += 1
    # ── 4. 块级活跃性（stage0 build_fp_liveness；只在提升槽上算位）──
    use_b: list[int] = zero_list(nb)
    def_b: list[int] = zero_list(nb)
    b = 0
    while b < nb:
        defined: int = 0
        used: int = 0
        for ins in f.blocks[b].insts:
            if ins.sidx >= 0 and ins.sidx < ns:
                fi: int = fpidx[ins.sidx]
                if fi >= 0:
                    if ins.op == "load.slot":
                        if (defined & (1 << fi)) == 0:
                            used = used | (1 << fi)
                    elif ins.op == "store.slot":
                        defined = defined | (1 << fi)
        use_b[b] = used
        def_b[b] = defined
        b += 1
    succ: list[list[int]] = []
    b = 0
    while b < nb:
        sl: list[int] = []
        insts: list[Inst] = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 < nb:
                sl.append(b + 1)
        else:
            last: Inst = insts[len(insts) - 1]
            if last.op == "jump":
                if last.tgt >= 0 and last.tgt < nb:
                    sl.append(last.tgt)
            elif last.op == "branch":
                if last.tgt >= 0 and last.tgt < nb:
                    sl.append(last.tgt)
                if last.tgt2 >= 0 and last.tgt2 < nb:
                    sl.append(last.tgt2)
            elif last.op == "return" or last.op == "gen.yield" or last.op == "gen.await":
                pass
            elif last.op == "gen.rethrow" or last.op == "gen.done":
                pass
            else:
                if b + 1 < nb:
                    sl.append(b + 1)
        succ.append(sl)
        b += 1
    live_in: list[int] = zero_list(nb)
    live_out: list[int] = zero_list(nb)
    chg: bool = True
    rounds: int = 0
    while chg and rounds < 4096:
        chg = False
        b = nb - 1
        while b >= 0:
            o: int = 0
            for sb in succ[b]:
                o = o | live_in[sb]
            inn: int = use_b[b] | (o & (0 - 1 - def_b[b]))
            if o != live_out[b] or inn != live_in[b]:
                live_out[b] = o
                live_in[b] = inn
                chg = True
            b -= 1
        rounds += 1
    # ── 5. 逐指令 live-after 掩码（stage0 gen_block.cpp fp_after）──
    # 别名 load：单次使用、块内、读后无赋值时 gen_load_slot 不发指令，vreg
    # 直接别名到槽寄存器 → 该值在寄存器里活到 vreg 的使用点，把使用点前、
    # 最近一次 store 之后整段置位。
    f.fp_masks = []
    b = 0
    while b < nb:
        insts = f.blocks[b].insts
        n: int = len(insts)
        firstpos: list[int] = big_list(f.nv)
        k: int = 0
        while k < n:
            x: Inst = insts[k]
            for v in x.uses:
                if v >= 0 and v < f.nv and firstpos[v] == BIG:
                    firstpos[v] = k
            k += 1
        alias_use: list[int] = zero_list(n)
        k = 0
        while k < n:
            x = insts[k]
            if x.op == "load.slot" and x.dst >= 0 and x.dst < f.nv:
                fi = -1
                if x.sidx >= 0 and x.sidx < ns:
                    fi = fpidx[x.sidx]
                if fi >= 0 and f.use_count[x.dst] == 1 and f.cross_block[x.dst] == 0:
                    us: int = firstpos[x.dst]
                    if us > k and us < n:
                        clob: bool = False
                        q: int = k + 1
                        while q < us:
                            y: Inst = insts[q]
                            if y.op == "store.slot" and slot_write_clobbers(f, x.sidx, y.sidx):
                                clob = True
                                q = us
                            q += 1
                        if not clob:
                            alias_use[us] = alias_use[us] | (1 << fi)
            k += 1
        masks: list[int] = zero_list(n)
        cur: int = live_out[b]
        k = n - 1
        while k >= 0:
            masks[k] = cur
            cur = cur | alias_use[k]
            x = insts[k]
            if x.sidx >= 0 and x.sidx < ns:
                fi = fpidx[x.sidx]
                if fi >= 0:
                    if x.op == "store.slot":
                        cur = cur & (0 - 1 - (1 << fi))
                    elif x.op == "load.slot":
                        cur = cur | (1 << fi)
            k -= 1
        f.fp_masks.append(masks)
        b += 1


def fpslot_call_line(s: str) -> bool:
    # 一行是否是真正的 call 指令（列 0 或 tab 缩进；注释以 "#" 开头不算）。
    if not s:
        return False
    if s.startswith("\t"):
        if len(s) > 6 and s[1:6] == "call ":
            return True
        if len(s) > 7 and s[1:7] == "callq ":
            return True
        return False
    if len(s) > 5 and s.startswith("call "):
        return True
    return False


def fpslot_patch_calls(st: EmitState, f: Func, bi: int, i: int, start: int) -> None:
    # 在指令 i 发射出的 call 行前插 spill、后插 reload（stage0 call.cpp 各调用点
    # 的 spill_fp_slots()/reload_fp_slots() 位置：实参装填之后、call 之前）。
    # -O0 / 无提升 / 掩码为 0 时一条不发（字节不变）。
    if len(f.fp_slots) == 0:
        return
    if bi < 0 or bi >= len(f.fp_masks):
        return
    if i < 0 or i >= len(f.fp_masks[bi]):
        return
    mask: int = f.fp_masks[bi][i]
    if mask == 0:
        return
    # M4：stage0 call.cpp gen_index_load 的 list/tuple 慢路径 `call pa_list_get`
    # 不在 IR 级 spill 点（该分支不发 spill_fp_slots）→ 内联展开出的这条 call
    # 也不能插 spill/reload。str 下标慢路径（inline_containers.cpp）有 spill，保留。
    if fpslot_patch_skip(f, bi, i):
        return
    calls: list[int] = []
    p: int = start
    while p < len(st.out):
        if fpslot_call_line(st.out[p]):
            calls.append(p)
        p += 1
    if not calls:
        return
    spill: list[str] = []
    rel: list[str] = []
    j: int = 0
    while j < len(f.fp_slots):
        if (mask & (1 << j)) != 0:
            s: int = f.fp_slots[j]
            mem: str = fpslot_smem(f, s)
            spill.append("\tmovsd " + f.slot_reg[s] + ", " + mem)
            rel.append("\tmovsd " + mem + ", " + f.slot_reg[s])
        j += 1
    # 从后往前插，前面 call 的行号不受影响。
    q: int = len(calls) - 1
    while q >= 0:
        p = calls[q]
        j = 0
        p2: int = p
        while j < len(spill):
            st.out.insert(p2, spill[j])
            p2 += 1
            j += 1
        j = 0
        p2 = p + len(spill) + 1
        while j < len(rel):
            st.out.insert(p2, rel[j])
            p2 += 1
            j += 1
        q -= 1


def fpslot_patch_skip(f: Func, bi: int, i: int) -> bool:
    if f.plan.abi.win64 == 1:
        # Win64 的提升槽只有 volatile xmm4/5；index.get 慢路径的 pa_list_get
        # 调用必须同样保护跨调用存活的提升槽。
        return False
    b: Block = f.blocks[bi]
    if i < 0 or i >= len(b.insts):
        return False
    ins: Inst = b.insts[i]
    if ins.op != "index.get" or vreg_tagged(f, ins.dst) == 1:
        return False
    if len(ins.uses) > 0 and ins.uses[0] >= 0 and ins.uses[0] < len(f.vtypes):
        if f.vtypes[ins.uses[0]] == "str":
            return False
    return True
