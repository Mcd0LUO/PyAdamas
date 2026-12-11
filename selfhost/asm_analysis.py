# ── R39-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_analysis.py —— R39 从 selfhost/asm.py 拆出的第 2/4 段（按原文件行序切分，无逻辑改动）。
# 顺序契约：asm_parse.py → asm_analysis.py → asm_emit.py → asm.py（各 harness 用显式文件列表 cat，禁止 glob 排序）。
# 职责：分析：libstdc++ std::sort 逐位复刻、热点/帧分析 analyze_func、类型分类与 RC 辅助。
# 注意：本文件不是独立程序；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R39-SPLIT-HEADER 结束 ──
# ── 分析 ─────────────────────────────────────────────────────
# libstdc++ std::sort 的精确复刻（ranges 的排序用；相等键的相对顺序由
# introsort 的划分决定，逐字节契约要求一致，不能用稳定插入排序）。
SORT_THRESHOLD: int = 16


def srt_cmp(s: list[int], e: list[int], a: int, b: int) -> int:
    if s[a] != s[b]:
        if s[a] < s[b]:
            return 1
        return 0
    if e[a] < e[b]:
        return 1
    return 0


def srt_swap(idx: list[int], i: int, j: int) -> None:
    t: int = idx[i]
    idx[i] = idx[j]
    idx[j] = t


def srt_unguarded_linear_insert(idx: list[int], s: list[int], e: list[int], last: int) -> None:
    value: int = idx[last]
    nxt: int = last - 1
    while srt_cmp(s, e, value, idx[nxt]) == 1:
        idx[last] = idx[nxt]
        last = nxt
        nxt -= 1
    idx[last] = value


def srt_insertion_sort(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    if first == last:
        return
    i: int = first + 1
    while i != last:
        if srt_cmp(s, e, idx[i], idx[first]) == 1:
            value: int = idx[i]
            j: int = i
            while j > first:
                idx[j] = idx[j - 1]
                j -= 1
            idx[first] = value
        else:
            srt_unguarded_linear_insert(idx, s, e, i)
        i += 1


def srt_unguarded_insertion_sort(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    i: int = first
    while i != last:
        srt_unguarded_linear_insert(idx, s, e, i)
        i += 1


def srt_final_insertion_sort(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    if last - first > SORT_THRESHOLD:
        srt_insertion_sort(idx, s, e, first, first + SORT_THRESHOLD)
        srt_unguarded_insertion_sort(idx, s, e, first + SORT_THRESHOLD, last)
    else:
        srt_insertion_sort(idx, s, e, first, last)


def srt_move_median_to_first(idx: list[int], s: list[int], e: list[int], result: int, a: int, b: int, c: int) -> None:
    if srt_cmp(s, e, idx[a], idx[b]) == 1:
        if srt_cmp(s, e, idx[b], idx[c]) == 1:
            srt_swap(idx, result, b)
        elif srt_cmp(s, e, idx[a], idx[c]) == 1:
            srt_swap(idx, result, c)
        else:
            srt_swap(idx, result, a)
    elif srt_cmp(s, e, idx[a], idx[c]) == 1:
        srt_swap(idx, result, a)
    elif srt_cmp(s, e, idx[b], idx[c]) == 1:
        srt_swap(idx, result, c)
    else:
        srt_swap(idx, result, b)


def srt_unguarded_partition(idx: list[int], s: list[int], e: list[int], first: int, last: int, pivot: int) -> int:
    while 1 == 1:
        while srt_cmp(s, e, idx[first], idx[pivot]) == 1:
            first += 1
        last -= 1
        while srt_cmp(s, e, idx[pivot], idx[last]) == 1:
            last -= 1
        if not (first < last):
            return first
        srt_swap(idx, first, last)
        first += 1
    return first


def srt_unguarded_partition_pivot(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> int:
    mid: int = first + (last - first) // 2
    srt_move_median_to_first(idx, s, e, first, first + 1, mid, last - 1)
    return srt_unguarded_partition(idx, s, e, first + 1, last, first)


# libstdc++ __introsort_loop 的深度预算耗尽时不是报错，而是回落
# __partial_sort（= __make_heap + __sort_heap）。L0 lexer 的 vreg 活区间
# （实测 n=349；大量 (0,total+1) 与近有序 start 混排）就会触发该回落，
# 所以必须逐条复刻 heap 序列，否则无法复现 stage0 的槽位号（逐字节契约）。
def srt_push_heap(idx: list[int], s: list[int], e: list[int], first: int, hole: int,
                  top: int, value: int) -> None:
    parent: int = (hole - 1) // 2
    while hole > top and srt_cmp(s, e, idx[first + parent], value) == 1:
        idx[first + hole] = idx[first + parent]
        hole = parent
        parent = (hole - 1) // 2
    idx[first + hole] = value


def srt_adjust_heap(idx: list[int], s: list[int], e: list[int], first: int, hole: int,
                    ln: int, value: int) -> None:
    top: int = hole
    second: int = hole
    while second < (ln - 1) // 2:
        second = 2 * (second + 1)
        if srt_cmp(s, e, idx[first + second], idx[first + second - 1]) == 1:
            second -= 1
        idx[first + hole] = idx[first + second]
        hole = second
    if ln % 2 == 0 and second == (ln - 2) // 2:
        second = 2 * (second + 1)
        idx[first + hole] = idx[first + second - 1]
        hole = second - 1
    srt_push_heap(idx, s, e, first, hole, top, value)


def srt_make_heap(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    ln: int = last - first
    if ln < 2:
        return
    parent: int = (ln - 2) // 2
    while 1 == 1:
        value: int = idx[first + parent]
        srt_adjust_heap(idx, s, e, first, parent, ln, value)
        if parent == 0:
            return
        parent -= 1


def srt_pop_heap(idx: list[int], s: list[int], e: list[int], first: int, last: int,
                 result: int) -> None:
    value: int = idx[result]
    idx[result] = idx[first]
    srt_adjust_heap(idx, s, e, first, 0, last - first, value)


def srt_sort_heap(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    while last - first > 1:
        last -= 1
        srt_pop_heap(idx, s, e, first, last, last)


def srt_partial_sort(idx: list[int], s: list[int], e: list[int], first: int, middle: int,
                     last: int) -> None:
    srt_make_heap(idx, s, e, first, middle)
    i: int = middle
    while i < last:
        if srt_cmp(s, e, idx[i], idx[first]) == 1:
            srt_pop_heap(idx, s, e, first, middle, i)
        i += 1
    srt_sort_heap(idx, s, e, first, middle)


def srt_introsort_loop(idx: list[int], s: list[int], e: list[int], first: int, last: int, depth: int) -> None:
    while last - first > SORT_THRESHOLD:
        if depth == 0:
            srt_partial_sort(idx, s, e, first, last, last)
            return
        depth -= 1
        cut: int = srt_unguarded_partition_pivot(idx, s, e, first, last)
        srt_introsort_loop(idx, s, e, cut, last, depth)
        last = cut


def std_sort_ranges(idx: list[int], s: list[int], e: list[int]) -> None:
    n: int = len(idx)
    if n < 2:
        return
    lg: int = 0
    x: int = n
    while x > 1:
        lg += 1
        x = x >> 1
    srt_introsort_loop(idx, s, e, 0, n, 2 * lg)
    srt_final_insertion_sort(idx, s, e, 0, n)
def zero_list(n: int) -> list[int]:
    r: list[int] = []
    i: int = 0
    while i < n:
        r.append(0)
        i += 1
    return r


def neg_list(n: int) -> list[int]:
    r: list[int] = []
    i: int = 0
    while i < n:
        r.append(-1)
        i += 1
    return r


def big_list(n: int) -> list[int]:
    r: list[int] = []
    i: int = 0
    while i < n:
        r.append(BIG)
        i += 1
    return r


def fresh_label(st: EmitState, tag: str) -> str:
    n: int = st.lc[0]
    st.lc[0] += 1
    return ".L" + tag + "_" + str(n)


def inst_uses(ins: Inst) -> list[int]:
    return ins.uses


def analyze_func(m: Module, f: Func) -> None:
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
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.dst >= 0:
                vt[ins.dst] = ins.typ
    f.vtypes = vt
    # 非负打标（复刻 stage0 lower 在 -O0 的 nonneg_of 子集，见 src/lower/idiom.cpp）：
    # 常数除数走 mulhi 快路径的判据就是它。add/mul/sub 不在内（i64 加法会回绕）；
    # load.slot 在 -O0 恒 0（nonneg_slots 只在 opt>=1 的 for-range 上打标）。
    nn: list[int] = zero_list(nv)
    for bb in f.blocks:
        for ins in bb.insts:
            if ins.dst < 0 or ins.dst >= nv:
                continue
            if ins.op == "const.int":
                if ins.ival >= 0:
                    nn[ins.dst] = 1
            elif ins.op == "bin.mod":
                if len(ins.uses) > 1 and nn[ins.uses[1]] == 1:
                    nn[ins.dst] = 1
            elif ins.op == "bin.and":
                if len(ins.uses) > 1 and (nn[ins.uses[0]] == 1 or nn[ins.uses[1]] == 1):
                    nn[ins.dst] = 1
            elif ins.op == "bin.shr":
                if len(ins.uses) > 0 and nn[ins.uses[0]] == 1:
                    nn[ins.dst] = 1
    f.nn = nn
    nb: int = len(f.blocks)
    block_start: list[int] = zero_list(nb)
    blk_use: list[list[int]] = []
    blk_def: list[list[int]] = []
    b: int = 0
    while b < nb:
        blk_use.append(zero_list(nv))
        blk_def.append(zero_list(nv))
        b += 1
    pos: int = 0
    b = 0
    while b < nb:
        block_start[b] = pos
        for ins in f.blocks[b].insts:
            for u in ins.uses:
                use_count[u] += 1
                if pos < first_use[u]:
                    first_use[u] = pos
                last_use[u] = pos
                if blk_def[b][u] == 0:
                    blk_use[b][u] = 1
            if ins.dst >= 0:
                def_pos[ins.dst] = pos
                def_block[ins.dst] = b
                def_count[ins.dst] += 1
                blk_def[b][ins.dst] = 1
            pos += 1
        b += 1
    total_pos: int = pos
    f.use_count = use_count
    f.def_count = def_count
    f.def_pos = def_pos
    f.def_block = def_block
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
            elif last.op == "return":
                pass
            else:
                if b + 1 < nb:
                    lst.append(b + 1)
        succ.append(lst)
        b += 1
    # 块级活跃性不动点
    live_in: list[list[int]] = []
    live_out: list[list[int]] = []
    b = 0
    while b < nb:
        live_in.append(zero_list(nv))
        live_out.append(zero_list(nv))
        b += 1
    chg: int = 1
    guard: int = 0
    while chg == 1 and guard < 4000:
        guard += 1
        chg = 0
        b = nb - 1
        while b >= 0:
            out: list[int] = zero_list(nv)
            for sc in succ[b]:
                w: int = 0
                while w < nv:
                    out[w] = out[w] | live_in[sc][w]
                    w += 1
            inn: list[int] = zero_list(nv)
            w = 0
            while w < nv:
                inn[w] = blk_use[b][w] | (out[w] & (1 - blk_def[b][w]) & 1)
                w += 1
            same: int = 1
            w = 0
            while w < nv:
                if out[w] != live_out[b][w] or inn[w] != live_in[b][w]:
                    same = 0
                w += 1
            if same == 0:
                live_out[b] = out
                live_in[b] = inn
                chg = 1
            b -= 1
    # 精确 live interval
    live_first: list[int] = big_list(nv)
    live_last: list[int] = neg_list(nv)
    b = 0
    while b < nb:
        cur: list[int] = []
        w = 0
        while w < nv:
            cur.append(live_out[b][w])
            w += 1
        insts2: list[Inst] = f.blocks[b].insts
        bstart: int = block_start[b]
        blen: int = len(insts2)
        w = 0
        while w < nv:
            if cur[w] == 1:
                p2: int = bstart + blen - 1
                if p2 < live_first[w]:
                    live_first[w] = p2
                if p2 > live_last[w]:
                    live_last[w] = p2
            w += 1
        k: int = blen - 1
        while k >= 0:
            ins: Inst = insts2[k]
            p: int = bstart + k
            if ins.dst >= 0:
                cur[ins.dst] = 0
            for u in ins.uses:
                cur[u] = 1
                if p < live_first[u]:
                    live_first[u] = p
                if p > live_last[u]:
                    live_last[u] = p
            k -= 1
        w = 0
        while w < nv:
            if cur[w] == 1:
                if bstart < live_first[w]:
                    live_first[w] = bstart
                if bstart > live_last[w]:
                    live_last[w] = bstart
            w += 1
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
        if rc_marks[v] == 1:
            rs_v.append(v)
            rs_s.append(0)
            rs_e.append(total_pos + 1)
            v += 1
            continue
        if def_count[v] > 1:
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
    hot_s: list[int] = []
    hot_n: list[int] = []
    i = 0
    while i < f.n_named:
        if score[i] > 0:
            t: str = f.slot_ty[i]
            # stage0（PYADAMAS_NO_RA=1 的按频次分配）：非堆、非浮点的标量槽
            # 全部进候选（int/bool/u64/i64/...）。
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
    k: int = len(hot_s)
    if k > MAX_SLOT_REGS:
        k = MAX_SLOT_REGS
    i = 0
    while i < k:
        slot_reg[hot_s[i]] = SLOT_REGS[i]
        i += 1
    f.slot_reg = slot_reg
    f.n_saved = k
    # 出参区 + 帧布局（frame.h 的 Frame::layout）
    worst: int = 16
    for bb in f.blocks:
        for ins in bb.insts:
            need: int = 0
            if ins.op == "call.rt" or ins.op == "call.direct":
                need = 8 * (len(ins.uses) + 2)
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
    for bb in f.blocks:
        insl: list[Inst] = bb.insts
        jr: int = 0
        while jr + 1 < len(insl):
            a0: Inst = insl[jr]
            a1: Inst = insl[jr + 1]
            if a0.op == "load.slot" and a1.op == "call.rt" and a1.rt == "pa_rc_dec":
                if a0.sidx >= 0 and a0.sidx < f.n_named and len(a1.uses) > 0:
                    if a1.uses[0] == a0.dst:
                        released[a0.sidx] = 1
            jr += 1
    owned: list[int] = []
    owned_unknown: list[int] = []
    scan: list[int] = []
    s: int = 0
    while s < f.n_named:
        t: str = f.slot_ty[s]
        cls: int = ty_class(t)
        if cls < 0:
            fail("unknown slot type in frame-record derivation: " + t)
        if cls == 1:
            if (f.slot_reg[s] == "" and (param_slot[s] == 0 or has_store[s] == 1)
                    and released[s] == 1):
                owned.append(s)
                owned_unknown.append(0)
        elif cls == 2:
            if f.slot_reg[s] != "":
                pass
            elif has_store[s] == 1:
                owned.append(s)
                owned_unknown.append(1)
            else:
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
    total: int = f.n_named + f.n_vreg_slots + rec_words
    fixed: int = 8 * f.n_saved + out_bytes
    p: int = 8 * total
    while ((fixed + p) & 15) != 8:
        p += 8
    f.locals = p
    f.pad = out_bytes + p
    f.bytes = 8 * f.n_saved + f.pad


def slot_mop(f: Func, s: int) -> str:
    if s < 0 or s >= f.n_named:
        fail("slot index out of range: " + str(s))
    r: str = f.slot_reg[s]
    if r != "":
        return r
    return str(f.out_bytes + 8 * s) + "(%rsp)"


def vreg_mop(f: Func, v: int) -> str:
    if v < 0 or v >= f.nv:
        fail("vreg index out of range: " + str(v))
    return str(f.out_bytes + 8 * (f.n_named + f.vreg_slot[v])) + "(%rsp)"


def src_mop(f: Func, st: EmitState, v: int) -> str:
    if v < 0:
        return "$0"
    if st.cv_has[v] == 1:
        return "$" + str(st.cv_val[v])
    a: str = st.alias[v]
    if a != "":
        return a
    return vreg_mop(f, v)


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
    if is_mem(dst) == 1 and is_mem(src) == 1:
        emit2(st, "movq", src, "%rax")
        emit2(st, "movq", "%rax", dst)
        return
    emit2(st, "movq", src, dst)


def comment(st: EmitState, s: str) -> None:
    emit(st, "\t# " + s)


def set_loc(st: EmitState, f: Func, line: int) -> None:
    if line <= 0 or line == st.cur_loc:
        return
    st.cur_loc = line
    lab: str = ".Ldbg" + str(st.dbgseq[0])
    st.dbgseq[0] += 1
    emit(st, lab + ":")
    emit(st, "\t.loc 1 " + str(line))
    st.rec_fn.append(f.idx)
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
    return "pyadamas_fn_" + str(f.idx) + f.irname


def block_label(fi: int, bi: int) -> str:
    return ".Lf" + str(fi) + "_b" + str(bi)


def global_sym(m: Module, idx: int) -> str:
    nm: str = m.globals[idx]
    # 类 ctor 包装的隐藏全局按 module_class_new_symbol 命名为 $n$<class>。
    if len(nm) > 15 and nm[0:15] == "__pyadamas$new$":
        return ENTRY_SYM + "$n$" + nm[15:]
    return ENTRY_SYM + "$g$" + nm


def is_fp_ty(t: str) -> int:
    if t == "float":
        return 1
    return 0


def f64_bits(txt: str) -> int:
    # IR 的 const.float 文本是 stage0 to_chars 的最短往返十进制；这里还原
    # IEEE-754 位模式（-O0 用 movabsq 立即数装 xmm）。子正规/Inf/NaN 常量
    # 本子集 fail-closed。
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


def move_fp(st: EmitState, dst: str, src: str) -> None:
    # backend/impl.cpp move_fp：mem→mem 必须经 %xmm0；xmm↔xmm 用 movapd。
    if dst == src:
        return
    dre: int = len(dst) > 4 and dst[0:4] == "%xmm"
    sre: int = len(src) > 4 and src[0:4] == "%xmm"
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
EXC_TYPE_NAMES: list[str] = ["Exception", "ValueError", "TypeError", "KeyError",
                             "IndexError", "RuntimeError", "ZeroDivisionError",
                             "StopIteration", "AttributeError", "NameError",
                             "AssertionError", "OverflowError", "LookupError",
                             "ArithmeticError", "NotImplementedError", "OSError",
                             "FileNotFoundError", "UnicodeError", "SystemExit",
                             "KeyboardInterrupt"]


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
    if len(ty) <= 7 or ty[0:6] != "tuple[" or ty[len(ty) - 1] != "]":
        fail("bad tuple type: " + ty)
    es: list[str] = ty_split_top_l(ty[6:len(ty) - 1])
    if len(es) == 1 and es[0] == "":
        return 3
    nh: int = 0
    nn: int = 0
    nf: int = 0
    i: int = 0
    while i < len(es):
        e: str = ty_strip_optional(es[i])
        if e == "" or e == "unknown":
            return 2
        if e == "float":
            nf += 1
        elif ty_is_heap(e) == 1:
            nh += 1
        else:
            nn += 1
        i += 1
    if nf == len(es):
        return 4
    if nh == len(es):
        return 1
    if nn == len(es):
        return 0
    return 2


def ty_is_heap(t: str) -> int:
    t2: str = ty_strip_optional(t)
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
    if t2 == "coroutine" or t2[0:10] == "coroutine[":
        return 1
    if t2 == "future" or t2 == "task" or t2[0:5] == "chan[":
        return 1
    i: int = 0
    while i < len(CLASS_TYPE_NAMES):
        if t2 == CLASS_TYPE_NAMES[i]:
            return 1
        i += 1
    return 0


def ty_class(t: str) -> int:
    # 0 = 非堆标量；1 = 堆；2 = unknown；-1 = 无法分类（fail-closed）。
    if t == "" or t == "int" or t == "bool" or t == "float" or t == "None":
        return 0
    if t == "i8" or t == "i16" or t == "i32" or t == "u8" or t == "u16" or t == "u32" or t == "u64":
        return 0
    if t == "unknown":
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
    if t2[0:4] == "ptr[" or t2 == "ptr":
        return 1
    if t2[0:7] == "method ":
        return 1
    return 0


def is_heap_truth_ty(t: str) -> int:
    # backend/call.cpp gen_branch 的堆真值分支（TyKind::Str/List/Tuple/Dict/Set
    # 按 +0 的 len 判真）。bytes/float 不在内：仍走指针/浮点路径。
    t2: str = ty_strip_optional(t)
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


def container_elem_kind(ty: str) -> int:
    # lower 的 list_kind：0 非堆 / 1 堆 / 2 mixed/unknown / 4 全 float。
    t: str = ty
    if t[0:5] == "list[":
        inner: str = t[5:len(t) - 1]
        if inner == "float":
            return 4
        if inner == "unknown":
            return 2
        if ty_is_heap(inner) == 1:
            return 1
        if ty_class(inner) == 0:
            return 0
        return 2
    if t == "list":
        return 2
    if t[0:5] == "dict[":
        return 2
    return 2


def rec_off(f: Func, i: int) -> str:
    words: int = f.rec_words
    return str(f.pad - 8 * (words - i)) + "(%rsp)"


def emit_inc(st: EmitState, f: Func, v: int) -> None:
    nonpos: int = st.lc[0]
    st.lc[0] += 1
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    check: int = is_str_ty(f, v)
    emit2(st, "movq", src_mop(f, st, v), "%rdi")
    emit1(st, "testq", "%rdi, %rdi")
    emit1(st, "je", ".Lincslow_" + str(slow))
    emit2(st, "movl", "-16(%rdi)", "%eax")
    emit2(st, "cmpl", "$0x80000000", "%eax")
    emit1(st, "je", ".Lincdone_" + str(done))
    emit1(st, "testl", "%eax, %eax")
    if check == 1:
        emit1(st, "jle", ".Lincslow_" + str(slow))
        emit2(st, "addl", "$1", "%eax")
        emit2(st, "movl", "%eax", "-16(%rdi)")
        emit1(st, "jmp", ".Lincdone_" + str(done))
    else:
        emit1(st, "jle", ".Lincnonpos_" + str(nonpos))
        emit2(st, "addl", "$1", "%eax")
        emit2(st, "movl", "%eax", "-16(%rdi)")
        emit1(st, "jmp", ".Lincdone_" + str(done))
        emit(st, ".Lincnonpos_" + str(nonpos) + ":")
        emit1(st, "jmp", ".Lincslow_" + str(slow))
    emit(st, ".Lincslow_" + str(slow) + ":")
    emit1(st, "call", "pa_rc_inc_slow")
    emit(st, ".Lincdone_" + str(done) + ":")


def emit_dec(st: EmitState, f: Func, v: int) -> None:
    decle1: int = st.lc[0]
    st.lc[0] += 1
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    check: int = is_str_ty(f, v)
    emit2(st, "movq", src_mop(f, st, v), "%rdi")
    emit1(st, "testq", "%rdi, %rdi")
    emit1(st, "je", ".Ldecslow_" + str(slow))
    emit2(st, "cmpl", "$0", "pa_gc_phase_fast(%rip)")
    emit1(st, "jne", ".Ldecslow_" + str(slow))
    emit2(st, "movl", "-16(%rdi)", "%eax")
    if check == 1:
        emit2(st, "cmpl", "$0x80000000", "%eax")
        emit1(st, "je", ".Ldecdone_" + str(done))
        emit2(st, "cmpl", "$1", "%eax")
        emit1(st, "jle", ".Ldecslow_" + str(slow))
        emit2(st, "subl", "$1", "%eax")
        emit2(st, "movl", "%eax", "-16(%rdi)")
        emit1(st, "jmp", ".Ldecdone_" + str(done))
    else:
        emit2(st, "subl", "$1", "%eax")
        emit1(st, "jle", ".Ldecle1_" + str(decle1))
        emit2(st, "movl", "%eax", "-16(%rdi)")
        emit1(st, "jmp", ".Ldecdone_" + str(done))
        emit(st, ".Ldecle1_" + str(decle1) + ":")
        emit(st, "jo .Ldecdone_" + str(done))
    emit(st, ".Ldecslow_" + str(slow) + ":")
    emit1(st, "call", "pa_rc_dec_slow")
    emit(st, ".Ldecdone_" + str(done) + ":")

