# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_analysis.py —— selfhost/asm_analysis.py 第 2/2 段（原行 234-1239，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：asm_sort.py → asm_analysis.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def analyze_func(m: Module, f: Func) -> None:
    attach_dbg_origins(m, f)
    # R57 T-COV async：resume 函数的 gen 帧元数据已由 apply_gen_meta 填好；这里只按普通函数分析（vreg/帧布局/循环头），槽提升与帧记录在后面跳过。
    # R51：P3 shadow tag 门控（模块级，首次调用时算一次）。
    # R80：生成器/async 的 P3 建模（stage0 backend/block.cpp）：
    #   * resume 的命名槽在 %r15 堆帧里，**不分配 slot tag**（装载得 UNK，
    #     回退探针；只有 vreg 在常规帧分配 tag 字）；
    #   * tag 区在每个 resume 入口（g.entry）清零（asm_func.emit_func 序言）；
    #   * gen.sent 的 send 边界无 tag 来源 → 写 UNK（asm_data.gen_gen_sent）；
    #   * ptag 直调 ABI / unknown 返回 %rdx tag 对生成器恒关（asm_sort 已
    #     `is_gen` 门控，与 stage0 tag.cpp 同口径）。
    tags_on(m)
    nv: int = 0
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.dst > nv - 1:
                nv = ins.dst + 1
            for u in ins.uses:
                if u > nv - 1:
                    nv = u + 1
    f.nv = nv
    # R37 G12：const.str vreg 表（backend/regalloc.cpp vreg_const_str_ 的 -O0 子集）
    ctxt: list[str] = []
    clen: list[int] = []
    i0: int = 0
    while i0 < nv:
        ctxt.append("")
        clen.append(-1)
        i0 += 1
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "const.str" and ins.dst >= 0 and ins.dst < nv:
                lit: str = m.strings[ins.sidx]
                if ins.typ != "bytes":
                    ctxt[ins.dst] = lit
                    clen[ins.dst] = len(u_utf8(lit))
    f.cstr_txt = ctxt
    f.cstr_len = clen
    vt: list[str] = []
    use_count: list[int] = zero_list(nv)
    def_pos: list[int] = neg_list(nv)
    def_count: list[int] = zero_list(nv)
    def_block: list[int] = neg_list(nv)
    first_use: list[int] = big_list(nv)
    last_use: list[int] = neg_list(nv)
    vtypes: list[str] = []
    i: int = 0
    while i < nv:
        vt.append("")
        i += 1
    has_data: int = 0
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.dst >= 0:
                vt[ins.dst] = ins.typ
                if ins.op == "field.get" and ins.ival == 16 and ins.typ == "int":
                    has_data = 1
    f.vtypes = vt
    # --opt=pipe 也能产生裸指针，不能用发射档位猜测是否跑过 list_data_ptr。
    if has_data == 1:
        f.raw_base = anal_raw_bases(f)
    # R70 M4：非负打标（-O0 文本重算；-O2 由 asm_nn 用 lower/inline 交接池覆盖）。
    nn: list[int] = asm_nn_text(f, nv)
    nb: int = len(f.blocks)
    block_start: list[int] = zero_list(nb)
    # R60 T-SPEED：块级活跃性用 32 位字位图（每字 32 个 vreg）——不动点与
    # live interval 由 O(nb*nv) 元素运算降到 O(nb*nv/32)；逐位语义与原实现等价。
    nw: int = (nv + 31) >> 5
    blk_use: list[list[int]] = []
    blk_def: list[list[int]] = []
    b: int = 0
    while b < nb:
        blk_use.append(zero_list(nw))
        blk_def.append(zero_list(nw))
        b += 1
    pos: int = 0
    b = 0
    while b < nb:
        block_start[b] = pos
        db: list[int] = blk_def[b]
        ub: list[int] = blk_use[b]
        for ins in f.blocks[b].insts:
            for u in ins.uses:
                use_count[u] += 1
                if pos < first_use[u]:
                    first_use[u] = pos
                last_use[u] = pos
                uw: int = u >> 5
                um: int = 1 << (u & 31)
                if (db[uw] & um) == 0:
                    ub[uw] = ub[uw] | um
            if ins.dst >= 0:
                def_pos[ins.dst] = pos
                def_block[ins.dst] = b
                def_count[ins.dst] += 1
                dw: int = ins.dst >> 5
                db[dw] = db[dw] | (1 << (ins.dst & 31))
            pos += 1
        b += 1
    total_pos: int = pos
    f.use_count = use_count
    f.def_count = def_count
    f.def_pos = def_pos
    f.def_block = def_block
    # R48 P0：整函数唯一的 const.int 定义值（stage0 vreg_def_inst：dup 则不可用）。
    cdef: list[int] = neg_list(nv)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "const.int" and ins.dst >= 0 and ins.dst < nv and def_count[ins.dst] == 1:
                cdef[ins.dst] = ins.ival
    f.cdef_val = cdef
    # R66/R70 M4：for-range 非负窗口位 + -O2 lower/inline nn 交接池消费（asm_nn）。
    asm_nn_window(f, nn)
    f.nn = nn
    f.first_use = first_use
    f.last_use = last_use
    cross_block: list[int] = zero_list(nv)
    b = 0
    while b < nb:
        for ins in f.blocks[b].insts:
            for u in ins.uses:
                if def_pos[u] >= 0 and def_block[u] != b:
                    cross_block[u] = 1
        b += 1
    f.cross_block = cross_block
    # 后继边
    succ: list[list[int]] = []
    b = 0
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
            elif (last.op == "return" or last.op == "gen.yield" or
                  last.op == "gen.await" or last.op == "gen.rethrow" or
                  last.op == "gen.done"):
                # stage0 regalloc.cpp succ：Return/GenYield/GenAwait/GenRethrow/
                # GenDone 是终结指令（无 fallthrough 后继），其余指令落下一块。
                pass
            else:
                if b + 1 < nb:
                    lst.append(b + 1)
        succ.append(lst)
        b += 1
    # 块级活跃性不动点（位图；逐块原地更新，未变化的块不重写）
    live_in: list[list[int]] = []
    live_out: list[list[int]] = []
    b = 0
    while b < nb:
        live_in.append(zero_list(nw))
        live_out.append(zero_list(nw))
        b += 1
    chg: int = 1
    guard: int = 0
    outw: list[int] = zero_list(nw)
    innw: list[int] = zero_list(nw)
    while chg == 1 and guard < 4000:
        guard += 1
        chg = 0
        b = nb - 1
        while b >= 0:
            w: int = 0
            while w < nw:
                outw[w] = 0
                w += 1
            for sc in succ[b]:
                sl: list[int] = live_in[sc]
                w = 0
                while w < nw:
                    outw[w] = outw[w] | sl[w]
                    w += 1
            same: int = 1
            ub2: list[int] = blk_use[b]
            db2: list[int] = blk_def[b]
            lin: list[int] = live_in[b]
            lout: list[int] = live_out[b]
            w = 0
            while w < nw:
                iw: int = ub2[w] | (outw[w] & (FULL32 ^ db2[w]))
                innw[w] = iw
                if outw[w] != lout[w] or iw != lin[w]:
                    same = 0
                w += 1
            if same == 0:
                w = 0
                while w < nw:
                    lin[w] = innw[w]
                    lout[w] = outw[w]
                    w += 1
                chg = 1
            b -= 1
    # 精确 live interval（位图按位扫；mark_live_bits 与逐 vreg 扫描同值）
    live_first: list[int] = big_list(nv)
    live_last: list[int] = neg_list(nv)
    b = 0
    while b < nb:
        curw: list[int] = word_copy(live_out[b])
        insts2: list[Inst] = f.blocks[b].insts
        bstart: int = block_start[b]
        blen: int = len(insts2)
        mark_live_bits(curw, live_first, live_last, bstart + blen - 1)
        k: int = blen - 1
        while k >= 0:
            ins: Inst = insts2[k]
            p: int = bstart + k
            if ins.dst >= 0:
                curw[ins.dst >> 5] = curw[ins.dst >> 5] & (FULL32 ^ (1 << (ins.dst & 31)))
            for u in ins.uses:
                curw[u >> 5] = curw[u >> 5] | (1 << (u & 31))
                if p < live_first[u]:
                    live_first[u] = p
                if p > live_last[u]:
                    live_last[u] = p
            k -= 1
        mark_live_bits(curw, live_first, live_last, bstart)
        b += 1
    # 线性扫描分配 vreg 栈槽
    # RcMark 水位 vreg（dst 是 call.rt pa_rc_mark）独占全函数区间：backend
    # regalloc.cpp 的 collect_rc_marks + assign_vreg_slots 同口径。
    rc_marks: list[int] = zero_list(nv)
    for bb in f.blocks:
        for ins0 in bb.insts:
            if ins0.op == "call.rt" and ins0.rt == "pa_rc_mark" and ins0.dst >= 0 and ins0.dst < nv:
                rc_marks[ins0.dst] = 1
    rs_v: list[int] = []
    rs_s: list[int] = []
    rs_e: list[int] = []
    dead: list[int] = []
    v: int = 0
    while v < nv:
        if def_pos[v] < 0 and first_use[v] == BIG:
            dead.append(v)
            v += 1
            continue
        # rc_mark 水位 / 多次定义 / 跨块浮点 vreg 独占全函数区间
        #（src/backend/regalloc.cpp assign_vreg_slots 同口径；后两项的独占会
        # 推高后续槽号，是逐字节契约的一部分）。
        if (rc_marks[v] == 1 or def_count[v] > 1 or
                (cross_block[v] == 1 and v < len(f.vtypes) and f.vtypes[v] == "float")):
            rs_v.append(v)
            rs_s.append(0)
            rs_e.append(total_pos + 1)
            v += 1
            continue
        start: int = 0
        if live_first[v] == BIG:
            if def_pos[v] >= 0:
                start = def_pos[v]
        else:
            start = live_first[v]
        end: int = start
        if live_last[v] >= 0:
            end = live_last[v]
        if def_pos[v] >= 0 and def_pos[v] < start:
            start = def_pos[v]
        if last_use[v] > end:
            end = last_use[v]
        rs_v.append(v)
        rs_s.append(start)
        rs_e.append(end)
        v += 1
    # 按 (start, end) 排序 —— 必须复刻 libstdc++ std::sort（相等键顺序影响
    # 槽位号，逐字节契约绑定）。
    order: list[int] = []
    i2: int = 0
    while i2 < len(rs_v):
        order.append(i2)
        i2 += 1
    std_sort_ranges(order, rs_s, rs_e)
    rs_v2: list[int] = []
    rs_s2: list[int] = []
    rs_e2: list[int] = []
    i2 = 0
    while i2 < len(order):
        k2: int = order[i2]
        rs_v2.append(rs_v[k2])
        rs_s2.append(rs_s[k2])
        rs_e2.append(rs_e[k2])
        i2 += 1
    rs_v = rs_v2
    rs_s = rs_s2
    rs_e = rs_e2
    slots: list[int] = zero_list(nv)
    nslots: int = 0
    act_end: list[int] = []
    act_slot: list[int] = []
    free: list[int] = []
    r: int = 0
    while r < len(rs_v):
        start2: int = rs_s[r]
        while 1 == 1:
            mi: int = -1
            me: int = BIG
            ms: int = 0
            j2: int = 0
            while j2 < len(act_end):
                better: int = 0
                if act_end[j2] < me:
                    better = 1
                elif act_end[j2] == me and act_slot[j2] < ms:
                    better = 1
                if better == 1:
                    me = act_end[j2]
                    ms = act_slot[j2]
                    mi = j2
                j2 += 1
            if mi < 0 or me >= start2:
                break
            free.append(ms)
            act_end.pop(mi)
            act_slot.pop(mi)
        s: int = 0
        if len(free) > 0:
            s = free[len(free) - 1]
            free.pop()
        else:
            s = nslots
            nslots += 1
        slots[rs_v[r]] = s
        act_end.append(rs_e[r])
        act_slot.append(s)
        r += 1
    if len(dead) > 0:
        sent: int = nslots
        nslots += 1
        for dv in dead:
            slots[dv] = sent
    f.vreg_slot = slots
    f.n_vreg_slots = nslots
    # R51 P3：平行 tag 字分配（stage0 backend/block.cpp emit_function）。
    # 顺序：先 unknown 命名槽（非生成器），再 unknown vreg；每个专属一字。
    f.slot_tag = neg_list(f.n_named)
    f.vreg_tag = neg_list(nv)
    f.n_tag_words = 0
    # R80：生成器不分配命名槽 tag（stage0 block.cpp：`if (!gen_)` 才给槽）。
    if m.tags_on == 1:
        s = 0
        while s < f.n_named and f.is_gen == 0:
            if ty_is_unknown(f.slot_ty[s]) == 1:
                f.slot_tag[s] = f.n_tag_words
                f.n_tag_words += 1
            s += 1
        v = 0
        while v < nv:
            if ty_is_unknown(f.vtypes[v]) == 1:
                f.vreg_tag[v] = f.n_tag_words
                f.n_tag_words += 1
            v += 1
    # 循环头（回边目标）与 PYADAMAS_ALIGN_COND 过滤
    loop_header: list[int] = zero_list(nb)
    b = 0
    while b < nb:
        insts3: list[Inst] = f.blocks[b].insts
        if len(insts3) > 0:
            term: Inst = insts3[len(insts3) - 1]
            if term.op == "jump":
                if term.tgt >= 0 and term.tgt <= b and term.tgt < nb:
                    loop_header[term.tgt] = 1
            elif term.op == "branch":
                if term.tgt >= 0 and term.tgt <= b and term.tgt < nb:
                    loop_header[term.tgt] = 1
                if term.tgt2 >= 0 and term.tgt2 <= b and term.tgt2 < nb:
                    loop_header[term.tgt2] = 1
        b += 1
    b = 1
    while b < nb:
        if loop_header[b] == 1:
            blk: Block = f.blocks[b]
            keep: int = 0
            if len(blk.insts) > 0 and blk.insts[len(blk.insts) - 1].op == "branch":
                keep = 1
            if keep == 0:
                prev: Block = f.blocks[b - 1]
                if len(prev.insts) == 0:
                    loop_header[b] = 0
                else:
                    pt: Inst = prev.insts[len(prev.insts) - 1]
                    if pt.op == "branch" and (pt.tgt == b or pt.tgt2 == b):
                        loop_header[b] = 0
        b += 1
    f.loop_header = loop_header
    # 自递归（序言冷守卫）
    self_rec: int = 0
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "call.direct" and ins.func == f.idx:
                self_rec = 1
    f.self_rec = self_rec
    # R62 M4：-O2 形参入口 ABI 寄存器直通判定（stage0 backend/param_pin.cpp）。
    # 必须在命名槽提升之前：直通槽不参与提升（值一直在实参寄存器里）。
    # -O0 零调用（o2_pin_analyze 内部 ASM_OPT2 门控，pin_entry 恒空）。
    o2_pin_analyze(m, f)
    # 命名槽提升（-O0 / PYADAMAS_NO_RA=1 口径：按读写次数取最热的 N 个）
    slot_reg: list[str] = []
    i = 0
    while i < f.n_named:
        slot_reg.append("")
        i += 1
    # 取过地址的槽不参与命名槽提升（stage0 assign_slot_regs：SlotAddr 的槽
    # score 不计 —— 寄存器副本不会跟着地址写更新）。str 迭代游标槽即此类。
    addr_taken: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "slot.addr" and ins.sidx >= 0 and ins.sidx < f.n_named:
                addr_taken[ins.sidx] = 1
    score: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "load.slot" or ins.op == "store.slot":
                if ins.sidx >= 0 and ins.sidx < f.n_named:
                    if addr_taken[ins.sidx] == 0:
                        score[ins.sidx] += 1
    # R50 legacy setjmp：handler-hazard 槽不参与命名槽提升。stage0
    # backend/regalloc_scan.cpp：把每个 HandlerPush..HandlerLeave 覆盖的**块**
    # 标成 in_handler；槽在保护区内被 store、且函数内被 load → hazard（longjmp
    # 会把 callee-saved 寄存器回滚到 setjmp 时刻，寄存器副本会悄悄回退）。
    # 只对 has_handlers 函数生效（IR dump 不含该标志，canonical 由 lower 传入；
    # for 迭代协议这类直接 HandlerPush 的函数 stage0 不置 has_handlers）。
    hz: list[int] = zero_list(f.n_named)
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    if hf == 1:
        in_handler: list[int] = zero_list(len(f.blocks))
        opened: int = 0
        b = 0
        while b < len(f.blocks):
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
        s = 0
        while s < f.n_named:
            wrote: int = 0
            readv: int = 0
            b = 0
            while b < len(f.blocks):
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
    k: int = 0
    # R74 M4 生产档 RA：PYADAMAS_NO_RA 未设置（stage0 默认）时走线性扫描
    # （assign_slot_regs_linear 整型池）；设置 =1（契约 env / -O0 口径）保留频次路径。
    if ASM_OPT2[0] == 1 and f.is_gen == 0 and ra2_linear_on() == 1:
        slot_reg = ra2_int_slots(m, f, addr_taken, hz)
        k = ra2_n_saved(slot_reg)
    else:
        hot_s: list[int] = []
        hot_n: list[int] = []
        ra2_freq_skip_runtime_write(f, hz)
        i = 0
        while i < f.n_named:
            if score[i] > 0:
                if hz[i] == 1:
                    i += 1
                    continue
                # R62 M4：形参入口寄存器直通的槽不参与提升（stage0 regalloc_scan 同口径；
                # 提升只会多付 push/pop，且实参寄存器里的原值才是 load 的真相）。
                if f.pin_entry[i] != "":
                    i += 1
                    continue
                t: str = f.slot_ty[i]
                # stage0（PYADAMAS_NO_RA=1 的按频次分配）：非堆、非浮点的标量槽
                # 全部进候选（int/bool/u64/i64/...）。
                # R52 cover1：unknown 槽在 NO_RA=1 的按频次路径下 stage0 **会**提升
                # （build_slot_liveness 的 unknown 排除只属于线性扫描；频次路径只排除
                # 堆槽/取地址槽/handler hazard/浮点值槽）。提升后的 unknown 槽由
                # gc_scan_registers 兜底登记。
                if ty_is_heap(t) == 0 and is_fp_ty(t) == 0 and t != "":
                    hot_s.append(i)
                    hot_n.append(score[i])
            i += 1
        # 按 (score 降序, slot 升序) 插入排序
        i = 1
        while i < len(hot_s):
            j = i
            while j > 0:
                a3: int = j - 1
                swap2: int = 0
                if hot_n[j] > hot_n[a3]:
                    swap2 = 1
                elif hot_n[j] == hot_n[a3] and hot_s[j] < hot_s[a3]:
                    swap2 = 1
                if swap2 == 1:
                    tn: int = hot_n[j]
                    hot_n[j] = hot_n[a3]
                    hot_n[a3] = tn
                    tsv: int = hot_s[j]
                    hot_s[j] = hot_s[a3]
                    hot_s[a3] = tsv
                    j -= 1
                else:
                    j = 0
            i += 1
        k = len(hot_s)
        if k > MAX_SLOT_REGS:
            k = MAX_SLOT_REGS
        i = 0
        while i < k:
            slot_reg[hot_s[i]] = SLOT_REGS[i]
            i += 1
    f.slot_reg = slot_reg
    f.n_saved = k
    if f.is_gen == 1:
        abel_gen_slots(f)
    else:
        i = 0
        while i < f.n_saved:
            f.saved_regs.append(SLOT_REGS[i])
            i += 1
    # R63 M4：-O2 浮点命名槽提升（stage0 assign_slot_regs 的 hot_fp 频次路径）
    # + 调用点 spill/reload 的逐指令掩码。必须在 build_mop_cache 之前。
    # -O0 零调用（o2_fpslot_analyze 内部 ASM_OPT2 门控，fp_slots 恒空）。
    o2_fpslot_analyze(m, f)
    # 出参区 + 帧布局（frame.h 的 Frame::layout）
    worst: int = 16
    for bb in f.blocks:
        for ins in bb.insts:
            need: int = 0
            if ins.op == "call.rt" or ins.op == "call.extern":
                need = 8 * (len(ins.uses) + 2)
            if ins.op == "call.direct":
                # R59 m4-parity：P2 直调点 tag 数组紧跟栈实参之后（stage0
                # outgoing_bytes 的 CallDirect 分支 + 8*ptag_words）。
                need = 8 * (len(ins.uses) + 2) + 8 * call_ptag_words_direct(m, ins)
            if ins.op == "call":
                # R46：函数值间接调用（调用点 uses[0]=callee，其余是实参）；
                # stage0 outgoing_bytes 的 Call 分支 = 8 * (args + 2)。
                need = 8 * (len(ins.uses) - 1 + 2)
                # 间接调用标签数组紧跟超出六个通用寄存器的栈实参。
                if m.type_tags == 1 and len(ins.uses) > 9:
                    need = 8 * (2 * (len(ins.uses) - 1) - 6)
            if ins.op == "vcall" or ins.op == "super.vcall":
                # R48：vcall 的 uses[0] 是接收者（stage0 IrOp::VCall 把 self 放在
                # a，args 只含显式实参）→ outgoing_bytes = 8 * (args + 2)。
                # 模块类方法调用点常带默认实参，出参区必须按 stage0 口径算。
                need = 8 * (len(ins.uses) - 1 + 2)
            if need > worst:
                worst = need
    out_bytes: int = (worst + 15) & (0 - 16)
    f.out_bytes = out_bytes
    # ── 帧记录推导（backend/block.cpp build_frame_scan_info + owned/scan）──
    # IR dump 只有槽/vreg 的静态类型，没有 slot_owned/slot_unknown/scan_mask。
    # 推导口径（与 stage0 -O0 lowering 的可见子集一致）：
    #   * 堆槽（str/list/...）：非形参且在函数内被 store → owned（异常展开按
    #     地址 dec）；形参默认借用（除非被 store，此时 owned）。
    #   * unknown 槽：被 store → owned+owned_unknown；否则进 scan 清单。
    #   * vreg 临时区：类型可能是堆指针的 vreg（unknown/BoundMethod/StructPtr）
    #     所在槽需要保守扫描；收窄不到一半才发位图。
    param_slot: list[int] = zero_list(f.n_named)
    for pp in f.params:
        if pp.slot >= 0 and pp.slot < f.n_named:
            param_slot[pp.slot] = 1
    has_store: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.op == "store.slot" and ins.sidx >= 0 and ins.sidx < f.n_named:
                has_store[ins.sidx] = 1
    # borrow 槽（stage0 lower new_borrow_slot：BoolOp 的判真/结果槽）也是「堆类型 +
    # 有 store」，但**不是 owned**：IR 里唯一可观测差别是 owned 堆槽在每个出口都有
    # 释放序列 `%v = load.slot sN` 紧跟 `_ = call.rt pa_rc_dec(%v)`，borrow 槽没有。
    released: list[int] = zero_list(f.n_named)
    # R75 realign-exc：堆槽出口释放用 pa_rc_dec_unknown 时 stage0 的
    # slot_unknown 历史位为 1（帧记录 owned_unknown → orq $1：展开时按
    # 注册表释放）。IR 文本里唯一可观测信号就是这个释放调用的选择。
    released_unknown: list[int] = zero_list(f.n_named)
    for bb in f.blocks:
        insl: list[Inst] = bb.insts
        jr: int = 0
        while jr + 1 < len(insl):
            a0: Inst = insl[jr]
            a1: Inst = insl[jr + 1]
            # R62 T-COV B18：unknown 槽的出口释放走 pa_rc_dec_unknown（堆槽是
            # pa_rc_dec）——两者都要认，否则 unknown owned 槽会被误判成 scan。
            if (a0.op == "load.slot" and a1.op == "call.rt" and
                    (a1.rt == "pa_rc_dec" or a1.rt == "pa_rc_dec_unknown")):
                if a0.sidx >= 0 and a0.sidx < f.n_named and len(a1.uses) > 0:
                    if a1.uses[0] == a0.dst:
                        released[a0.sidx] = 1
                        if a1.rt == "pa_rc_dec_unknown":
                            released_unknown[a0.sidx] = 1
            jr += 1
    owned: list[int] = []
    owned_unknown: list[int] = []
    scan: list[int] = []
    # R63 M4 RA：-O2 用 lower 交出的精确 slot_owned 池重建基础槽的 owned 清单
    # （见 asm_o2.o2_frame_owned_overrides；-O0 返回空 → 走原文本启发式，契约不变）。
    base_owned: list[int] = o2_frame_owned_overrides(f)
    # R68 M4：slot_unknown 池（帧记录 scan 清单）与基础槽位清单的 stage0 口径
    # 重建（args: owned, owned_unknown, scan 三个按槽号索引的位表）。
    base_unk: list[int] = o2_frame_unknown_overrides(f)
    n_base: int = len(base_owned)
    bfe: list[list[int]] = o2_base_frame_entries(f, base_owned, base_unk)
    s: int = 0
    while s < f.n_named:
        t: str = f.slot_ty[s]
        cls: int = ty_class(t)
        if cls < 0:
            fail("unknown slot type in frame-record derivation: " + t)
        if f.slot_reg[s] != "":
            pass
        elif s < n_base:
            if bfe[0][s] == 1:
                owned.append(s)
                owned_unknown.append(bfe[1][s])
            elif bfe[2][s] == 1:
                scan.append(s)
        elif cls == 1:
            if ((param_slot[s] == 0 or has_store[s] == 1) and released[s] == 1):
                owned.append(s)
                owned_unknown.append(released_unknown[s])
        elif cls == 2:
            if has_store[s] == 1 and released[s] == 1:
                owned.append(s)
                owned_unknown.append(1)
            else:
                # 借用 unknown 槽（BoolOp/IfExp 的 new_borrow_slot）只进扫描清单：
                # stage0 slot_owned=false → frame_.scan（orq $2），异常展开不释放。
                scan.append(s)
        s += 1
    nwords: int = f.n_vreg_slots
    scan_words: int = 0
    scan_mask: list[int] = []
    if nwords > 0:
        mask: list[int] = zero_list((nwords + 63) // 64)
        nbits: int = 0
        v: int = 0
        while v < f.nv:
            if ty_maybe_pointer(f.vtypes[v]) == 1:
                slot: int = f.vreg_slot[v]
                if slot >= 0 and slot < nwords:
                    idx: int = slot >> 6
                    bit: int = 1 << (slot & 63)
                    if (mask[idx] & bit) == 0:
                        mask[idx] = mask[idx] | bit
                        nbits += 1
            v += 1
        # R68 M4：-O2 补 lower/inline 交出的幽灵与追加 vreg 的 maybe-pointer 位
        #（IR 文本不可见；-O0 零调用、scan_mask 契约不变）。
        nbits = o2_scan_mask_mp(f, mask, nbits)
        if nbits > 0:
            scan_words = nwords
            if nbits * 2 <= nwords:
                scan_mask = mask
    f.owned = owned
    f.owned_unknown = owned_unknown
    f.scan = scan
    f.scan_words = scan_words
    f.scan_mask = scan_mask
    rec_entries: int = len(owned) + len(scan)
    rec_words: int = 0
    if rec_entries != 0 or scan_words != 0:
        rec_words = 6 + rec_entries
    f.rec_entries = rec_entries
    f.rec_words = rec_words
    gsl_carry(m, f, owned, scan)
    if f.is_gen == 1:
        abel_gen_frame_reset(f)
        rec_words = 0
    if f.is_gen_wrapper == 1:
        # R60：创建包装没有 owned 槽（stage0 cw->slot_owned 为空）→ 不登记
        # GC 帧记录/扫描（槽本身仍按普通栈槽布局）。
        abel_gen_frame_reset(f)
        rec_words = 0
    total: int = f.n_named + f.n_vreg_slots + f.n_tag_words + rec_words
    fixed: int = 8 * f.n_saved + out_bytes
    p: int = 8 * total
    while ((fixed + p) & 15) != 8:
        p += 8
    f.locals = p
    f.pad = out_bytes + p
    f.bytes = 8 * f.n_saved + f.pad
    build_mop_cache(f)

def slot_mop(f: Func, s: int) -> str:
    if s < 0 or s >= f.n_named:
        fail("slot index out of range: " + str(s))
    return f.mop_slot[s]

def vreg_mop(f: Func, v: int) -> str:
    if v < 0 or v >= f.nv:
        fail("vreg index out of range: " + str(v))
    return f.mop_vreg[v]

def src_mop(f: Func, st: EmitState, v: int) -> str:
    if v < 0:
        return "$0"
    if st.cv_gen[v] == st.gen:
        return st.cv_str[v]
    if st.alias_gen[v] == st.gen:
        return st.alias[v]
    if v >= f.nv:
        fail("vreg index out of range: " + str(v))
    # R61 M4：stage0 -O2 的 global_imm_ —— 整函数范围的 int32 常量直接当立即数
    # 使用（backend/regalloc_temp.cpp build_operand_caches 的 global_imm_）。
    if v < len(f.gimm_val) and f.gimm_val[v] != BIG:
        return "$" + str(f.gimm_val[v])
    return f.mop_vreg[v]

def dst_mop(f: Func, st: EmitState, v: int) -> str:
    if st.dst_loc != "":
        return st.dst_loc
    if v < 0:
        return "%rax"
    return vreg_mop(f, v)

def is_mem(opnd: str) -> int:
    if opnd == "":
        return 0
    c: str = opnd[0]
    if c == "%" or c == "$":
        return 0
    return 1

def emit(st: EmitState, s: str) -> None:
    st.out.append(s)

def emit2(st: EmitState, mn: str, a: str, b: str) -> None:
    st.out.append("\t" + mn + " " + a + ", " + b)

def emit1(st: EmitState, mn: str, a: str) -> None:
    st.out.append("\t" + mn + " " + a)

def move_to(st: EmitState, dst: str, src: str) -> None:
    if dst == src:
        return
    # 常量物化和 StoreSlot 都可写提升后的浮点槽；x86 没有立即数到 xmm 的 movq。
    if (is_mem(dst) == 1 and is_mem(src) == 1) or (len(src) > 0 and src[0] == "$" and fpslot_is_xmm(dst) == 1):
        emit2(st, "movq", src, "%rax")
        emit2(st, "movq", "%rax", dst)
        return
    emit2(st, "movq", src, dst)

def comment(st: EmitState, s: str) -> None:
    emit(st, "\t# " + s)

def set_loc(st: EmitState, f: Func, line: int, origin: int) -> None:
    # stage0 backend/ops.cpp set_loc 同口径：来源 fi 取 origin（<0 = 本函数），
    # 去重键 = (line, fi)；表项 fi 也写 origin（内联体归因到被内联函数）。
    if line <= 0:
        return
    fi: int = f.idx
    if origin >= 0:
        fi = origin
    if line == st.cur_loc and fi == st.cur_fi:
        return
    st.cur_loc = line
    st.cur_fi = fi
    lab: str = ".Ldbg" + str(st.dbgseq[0])
    st.dbgseq[0] += 1
    emit(st, lab + ":")
    emit(st, "\t.loc 1 " + str(line))
    st.rec_fn.append(f.idx)
    st.rec_origin.append(fi)
    st.rec_label.append(lab)
    st.rec_line.append(line)

def emit_dbg_line(st: EmitState, fnidx: int, line: int) -> None:
    lab: str = ".Ldbg" + str(st.dbgseq[0])
    st.dbgseq[0] += 1
    emit(st, lab + ":")
    emit(st, "\t.loc 1 " + str(line))
    st.rec_fn.append(fnidx)
    st.rec_label.append(lab)
    st.rec_line.append(line)

def single_use_in_block(f: Func, v: int) -> int:
    if v < 0 or v >= f.nv:
        return 0
    if f.use_count[v] == 1 and f.cross_block[v] == 0:
        return 1
    return 0

def f_sym(f: Func) -> str:
    # R57 T-COV async：resume 的 IR 名含 '$'（stage0 符号只允许 [A-Za-z0-9_.]），
    # stage0 codegen 的 sanitize 把它替换成 '_'（pyadamas_fn_1f_1_resume）。
    nm: str = ""
    i: int = 0
    while i < len(f.irname):
        c: str = f.irname[i]
        if c == "$":
            nm += "_"
        else:
            nm += c
        i += 1
    return "pyadamas_fn_" + str(f.idx) + nm

def block_label(fi: int, bi: int) -> str:
    return ".Lf" + str(fi) + "_b" + str(bi)

def extern_global_name(nm: str) -> int:
    # 跨模块 extern 全局（stage0 IRGlobal.external）在 selfhost IR 文本里的两种
    # debug 名：纯 Python 模块成员 `mod.member`（R46）；模块类 ctor 符号
    # `pyadamas$<enc(mod)>$v$0$n$<Cls>`（R48，stage0 extern_global 的 debug 名
    # 就是符号本身）。这些全局的存储/GC 根属于对方模块。
    if len(nm) >= 9 and nm[0:9] == "pyadamas$":
        return 1
    if nm.find(".") >= 0:
        return 1
    return 0

def global_sym(m: Module, idx: int) -> str:
    nm: str = m.globals[idx]
    # 类 ctor 包装的隐藏全局按 module_class_new_symbol 命名为 $n$<class>。
    if len(nm) > 15 and nm[0:15] == "__pyadamas$new$":
        return mod_sym() + "$n$" + nm[15:]
    # R48：模块类 ctor extern 全局的 debug 名就是完整符号（原样使用）。
    if len(nm) >= 9 and nm[0:9] == "pyadamas$":
        return nm
    # R46：跨模块 extern 全局（debug 名 mod.member，来自纯 Python 模块接口）
    # 的符号 = pyadamas$<mangle(mod)>$v$0$g$<member>（ir/module_symbols.cpp 口径）。
    dot: int = nm.rfind(".")
    if dot >= 0:
        return "pyadamas$" + mangle_component(nm[0:dot]) + "$v$0$g$" + nm[dot + 1:]
    return mod_sym() + "$g$" + nm

def mangle_component(s: str) -> str:
    # ir/module_symbols.cpp mangle_component 的复刻（单射编码；符号名口径）。
    if s == "":
        return "_0"
    out: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        o: int = ord(c)
        alnum: int = 0
        if o >= 48 and o <= 57:
            alnum = 1
        if o >= 65 and o <= 90:
            alnum = 1
        if o >= 97 and o <= 122:
            alnum = 1
        if alnum == 1:
            out += c
        elif c == "_":
            out += "_1"
        elif c == ".":
            out += "_2"
        elif c == "-":
            out += "_3"
        elif c == "@":
            out += "_5"
        else:
            out += "_4"
            out += "0123456789abcdef"[o >> 4]
            out += "0123456789abcdef"[o & 15]
        i += 1
    return out

def module_prefix(mod: str) -> str:
    # pyadamas$<enc(module)>$v$<enc(version)>；version 默认 "0"
    #（PYADAMAS_MODULE_VERSION 未设时 stage0 module_version() == "0"）。
    return "pyadamas$" + mangle_component(mod) + "$v$0"

def is_fp_ty(t: str) -> int:
    if t == "float":
        return 1
    return 0

def f64_bits(txt: str) -> int:
    # IR 的 const.float 文本是 stage0 to_chars 的最短往返十进制；这里还原
    # IEEE-754 位模式（-O0 用 movabsq 立即数装 xmm）。子正规/Inf/NaN 常量
    # 本子集 fail-closed。
    # R47 B04：const.float 的 inf/-inf/nan 文本（stage0 直接 movabsq 位模式）。
    if txt == "nan":
        return 0x7ff8000000000000
    if txt == "inf":
        return 0x7ff0000000000000
    if txt == "-inf":
        return -0x10000000000000
    v: float = float(txt)
    sign: int = 0
    x: float = v
    if x < 0.0:
        sign = 1
        x = 0.0 - x
    if x == 0.0:
        if v < 0.0 or 1.0 / v < 0.0:
            sign = 1
        hi0: int = sign << 31
        return hi0 * 4294967296
    e: int = 0
    while x >= 2.0:
        x = x / 2.0
        e += 1
    while x < 1.0:
        x = x * 2.0
        e -= 1
    expf: int = e + 1023
    if expf <= 0:
        # 子正规数：尾数 = value * 2^1074（52 位以内整数），指数位为 0。
        # 归一化循环已把 x 推到 [1,2)，value = x * 2^e，故 x*2^(e+1074) 即尾数。
        km: int = e + 1074
        r: float = x
        while km > 0:
            r = r * 2.0
            km -= 1
        mant_s: int = int(r)
        hi_s: int = (sign << 31) | (mant_s >> 32)
        lo_s: int = mant_s & 4294967295
        return hi_s * 4294967296 + lo_s
    if expf >= 2047:
        fail("float inf/nan constant unsupported: " + txt)
    mant: int = int((x - 1.0) * 4503599627370496.0)
    hi: int = (sign << 31) | (expf << 20) | (mant >> 32)
    lo: int = mant & 4294967295
    return hi * 4294967296 + lo

def is_gpr_opnd(opnd: str) -> int:
    # 通用寄存器操作数（%rbx/%r12/...，不是 %xmmN）。
    if len(opnd) < 2 or opnd[0] != "%":
        return 0
    if len(opnd) > 4 and opnd[0:4] == "%xmm":
        return 0
    return 1


def move_fp(st: EmitState, dst: str, src: str) -> None:
    # backend/impl.cpp move_fp：mem→mem 必须经 %xmm0；xmm↔xmm 用 movapd。
    # R73 修（canonical 质量债）：命名槽提升把 **unknown 槽**放到通用寄存器后，
    # 浮点值经 move_fp 落该槽（dst/src 是 GPR）时 movsd 非法（gas: operand type
    # mismatch）。GPR 侧只当「位模式容器」用：movq 原样搬（不改变位，语义同
    # 内存槽的 movsd 往返）。
    if dst == src:
        return
    dre: int = len(dst) > 4 and dst[0:4] == "%xmm"
    sre: int = len(src) > 4 and src[0:4] == "%xmm"
    if is_gpr_opnd(dst) == 1 or is_gpr_opnd(src) == 1:
        emit2(st, "movq", src, dst)
        return
    if dre == 0 and sre == 0:
        emit2(st, "movsd", src, "%xmm0")
        emit2(st, "movsd", "%xmm0", dst)
        return
    if dre == 1 and sre == 1:
        emit2(st, "movapd", src, dst)
    else:
        emit2(st, "movsd", src, dst)

def classify_args(types: list[str]) -> list[list[int]]:
    # SysV：整型/浮点各自计数（kMaxIntArgs=6 / kMaxFpArgs=8），其余走栈。
    # 返回 [is_fp, reg, stack_off]（stack_off=-1 表示走寄存器）。
    res: list[list[int]] = []
    gi: int = 0
    fi: int = 0
    sp: int = 0
    i: int = 0
    while i < len(types):
        fp: int = is_fp_ty(types[i])
        if fp == 1 and fi < 8:
            res.append([1, fi, -1])
            fi += 1
        elif fp == 0 and gi < 6:
            res.append([0, gi, -1])
            gi += 1
        else:
            res.append([fp, -1, sp * 8])
            sp += 1
        i += 1
    return res

def is_str_ty(f: Func, v: int) -> int:
    t: str = f.vtypes[v]
    if t == "str" or t == "bytes":
        return 1
    return 0

# G15：异常值在 IR 里是堆类型（类型名 = 异常类名；except 绑定槽是 Exception）。
EXC_TYPE_NAMES: list[str] = ["Exception", "ValueError", "TypeError", "KeyError", "IndexError", "RuntimeError",
                             "ZeroDivisionError", "StopIteration", "AttributeError", "NameError", "AssertionError",
                             "OverflowError", "LookupError", "ArithmeticError", "NotImplementedError", "OSError",
                             "FileNotFoundError", "UnicodeError", "SystemExit", "KeyboardInterrupt",
                             "BaseException", "MemoryError", "RecursionError", "SyntaxError", "ImportError",
                             "ModuleNotFoundError", "EnvironmentError", "ConnectionError", "EOFError",
                             "UnicodeDecodeError", "UnicodeEncodeError", "TimeoutError", "FileExistsError",
                             "PermissionError", "IsADirectoryError", "NotADirectoryError", "StopAsyncIteration",
                             "GeneratorExit", "CancelledError", "UnboundLocalError", "IOError", "QueueEmpty",
                             "QueueFull", "Warning", "DeprecationWarning", "UserWarning", "RuntimeWarning",
                             "FutureWarning", "PendingDeprecationWarning", "ResourceWarning", "SyntaxWarning",
                             "BytesWarning", "ImportWarning", "UnicodeWarning", "EncodingWarning", "ExceptionGroup",
                             "BaseExceptionGroup", "BrokenPipeError", "ReferenceError", "BufferError",
                             "IndentationError", "TabError", "SystemError", "FloatingPointError", "BlockingIOError",
                             "ChildProcessError", "ConnectionAbortedError", "ConnectionRefusedError",
                             "ConnectionResetError", "InterruptedError", "ProcessLookupError",
                             "UnicodeTranslateError", "WindowsError", "SubprocessError", "TimeoutExpired",
                             "CalledProcessError"]

def is_exc_ty(t: str) -> int:
    i: int = 0
    while i < len(EXC_TYPE_NAMES):
        if EXC_TYPE_NAMES[i] == t:
            return 1
        i += 1
    return 0

# ── 静态类型分类（帧记录/容器元素种类用；与 common/type.h 的 traits 对齐）──
def ty_strip_optional(t: str) -> str:
    bar: int = find_sub(t, " | None")
    if bar >= 0:
        return t[:bar]
    return t

def ty_split_top_l(inner: str) -> list[str]:
    out: list[str] = []
    cur: str = ""
    depth: int = 0
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        if c == "," and depth == 0:
            out.append(strip_ws(cur))
            cur = ""
        else:
            cur += c
        i += 1
    out.append(strip_ws(cur))
    return out

def tuple_owner_kind(ty: str) -> int:
    # lower 的 list_kind(tuple[...])：0 全非堆 / 1 全堆 / 2 混合(含 unknown) /
    # 3 空(未定) / 4 全 float。IR dump 不带 imm，asm 侧按类型重建。
    if ty == "tuple":
        return 3
    if len(ty) < 7 or ty[0:6] != "tuple[" or ty[len(ty) - 1] != "]":
        fail("bad tuple type: " + ty)
    es: list[str] = ty_split_top_l(ty[6:len(ty) - 1])
    if len(es) == 1 and es[0] == "":
        return 3
    # R60 cov-set：变长 tuple[T, ...] 的 stage0 sub 只有 [T]（list_kind 按它判）。
    if len(es) == 2 and es[1] == "...":
        es = [es[0]]
    nh: int = 0
    nn: int = 0
    n3: int = 0
    i: int = 0
    while i < len(es):
        e: str = ty_strip_optional(es[i])
        if e == "" or e == "unknown":
            n3 += 1
        elif ty_is_heap(e) == 1:
            nh += 1
        else:
            nn += 1
        i += 1
    if n3 == len(es):
        return 3
    # R57 T-COV：stage0 Lowerer::list_kind 只给 TyKind::List 打 4（全 float）；
    # Tuple 保持 0/1（float 元素非堆 → one()=0），否则 tuple[float, float] 的
    # pa_list_new/append 元素 kind 会多发 4（asm 不逐字节）。
    if nh == len(es):
        return 1
    if nn == len(es):
        return 0
    return 2

def ty_is_heap(t: str) -> int:
    t2: str = ty_strip_optional(t)
    if t2 == "vthread" or t2[0:5] == "chan[":
        return 1
    if t2 == "str" or t2 == "bytes" or t2 == "func" or t2 == "big" or t2 == "complex":
        return 1
    # R38 G8：file 是 RC 堆对象（runtime PYADAMAS_RC_OBJ_FILE）；槽释放/帧记录
    # 的 owned 推导与 str 同口径。R38 G15：异常对象（exc）同为 RC 堆对象。
    if t2 == "file" or is_exc_ty(t2) == 1:
        return 1
    if t2[0:5] == "type[":
        return 1
    if t2[0:5] == "func(":
        return 1
    if t2 == "list" or t2[0:5] == "list[":
        return 1
    if t2 == "tuple" or t2[0:6] == "tuple[":
        return 1
    if t2 == "dict" or t2[0:5] == "dict[":
        return 1
    if t2 == "set" or t2[0:4] == "set[":
        return 1
    if t2 == "range" or t2[0:6] == "range[":
        return 1
    if t2 == "generator" or t2[0:10] == "generator[":
        return 1
    if t2 == "asyncgen" or t2[0:9] == "asyncgen[":
        return 1
    if t2 == "coroutine" or t2[0:10] == "coroutine[":
        return 1
    if t2 == "future" or t2 == "task" or t2[0:5] == "chan[":
        return 1
    # R59 B07：future[T]/task[T] 与 asyncio 原语（Event/Lock/Queue[...]/
    # Semaphore/Timeout/TaskGroup，stage0 类型文本前缀 asyncio.）都是 RC 堆指针。
    if t2[0:7] == "future[" or t2[0:5] == "task[":
        return 1
    if t2[0:8] == "asyncio.":
        return 1
    i: int = 0
    while i < len(CLASS_TYPE_NAMES):
        if t2 == CLASS_TYPE_NAMES[i]:
            return 1
        i += 1
    # R57 T-COV B04：原生模块类（datetime/timedelta/pathlib.Path/re.Pattern/
    # re.Match/collections.deque）是 RC 堆对象（stage0 ty_kind_traits.heap）。
    if natcls_is_ty(t2) == 1:
        return 1
    return 0

def ty_class(t: str) -> int:
    # 0 = 非堆标量；1 = 堆；2 = unknown；-1 = 无法分类（fail-closed）。
    # R63 B02：Optional[T]（"T | None"）按内层 T 分类（机器字表示同 T；
    # stage0 traits 对 Optional 的 heap 判定 = 内层 heap）。
    t = ty_strip_optional(t)
    if t == "" or t == "int" or t == "bool" or t == "float" or t == "None":
        return 0
    if t == "i8" or t == "i16" or t == "i32" or t == "u8" or t == "u16" or t == "u32" or t == "u64":
        return 0
    if t == "unknown":
        return 2
    # R69 B02：显式联合类型（stage0 TyKind::Unknown + 成员表）与 unknown 同帧
    # 分类（机器字 = unknown 的 8 字节值，scan/owned 口径一致）。
    if ty_union_domain(t) == 1:
        return 2
    if ty_is_heap(t) == 1:
        return 1
    return -1

def ty_maybe_pointer(t: str) -> int:
    # backend/block.cpp build_frame_scan_info 的 maybe_pointer：未知类型的机器
    # 表示可能是借来的堆指针，只有保守扫描能兜住。
    if t == "":
        return 0
    t2: str = ty_strip_optional(t)
    if t2 == "unknown":
        return 1
    # R69 B02：显式联合类型与 unknown 同 maybe-pointer 口径。
    if ty_union_domain(t2) == 1:
        return 1
    if t2[0:4] == "ptr[" or t2 == "ptr":
        return 1
    if t2[0:7] == "method ":
        return 1
    return 0

def is_heap_truth_ty(t: str) -> int:
    # backend/call.cpp gen_branch 的堆真值分支（TyKind::Str/List/Tuple/Dict/Set
    # 按 +0 的 len 判真）。bytes/float 不在内：仍走指针/浮点路径。
    # R61 T-COV B04：Optional[T]（"T | None"）的 TyKind 是 Optional 而非 T，
    # stage0 的真值判据按**原始类型**匹配 → Optional 走普通指针非零测试
    #（非空即真，与 CPython 对空串的语义不同，但这是 stage0 的既定口径）。
    t2: str = t
    if t2 == "str":
        return 1
    if t2 == "list" or t2[0:5] == "list[":
        return 1
    if t2 == "tuple" or t2[0:6] == "tuple[":
        return 1
    if t2 == "dict" or t2[0:5] == "dict[":
        return 1
    if t2 == "set" or t2[0:4] == "set[":
        return 1
    return 0

def idx_store_val_kind(ty: str) -> int:
    # R61 T-COV B15：pa_list_set 第 4 实参 = 新值静态写入种类（stage0
    # backend/index.cpp idx_store_heap_kind 同口径：0/1/2/4；此前误用容器元素种类）。
    if ty == IR_FLOAT:
        return 4
    if ty == "" or ty == "unknown":
