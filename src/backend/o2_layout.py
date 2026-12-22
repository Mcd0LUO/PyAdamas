# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_o2_layout.py —— M4 布局轨新增段（-O2 基本块发射顺序重排）。
# stage0 cpp-final:src/backend/layout.cpp compute_block_layout_plan 的逐位复刻：CFG/支配/
# 自然循环深度 → 静态频率（分支概率 × 循环深度）→ IR 序先验的 fall-through 候选
# 排序 → Kuhn 最大权二分匹配 → 破环 → 链拼接 → 入口最前/不可达块追尾 + 对齐提示
# （hot_loop_body 16B / backedge_src；64B hot_loop_header 与 tail/guard-chain 对齐
# 在 canonical 语料 0 例，pa 侧不实现，见报告负结论）。
# 顺序契约：asm_o2.py → asm_o2_layout.py → asm_emit_alu.py（emit_func 在运行时调用）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# stage0 cpp-final:src/backend/layout.cpp kMaxLayoutBlocks：超大函数不跑 O(n^2) 分析，保持 IR 序。
LAYOUT_MAX_BLOCKS: int = 400


class LayCfg:
    def __init__(self) -> None:
        self.n: int = 0
        # 位集字数（32 位字；n<=400 时最多 13 字，避开 64 位字位移的符号/溢出边界）。
        self.words: int = 0
        self.succ: list[list[int]] = []
        self.pred: list[list[int]] = []
        self.live: list[int] = []
        self.dom: list[list[int]] = []
        self.depth: list[int] = []
        self.pgo_used: int = 0


def lay_block_implicit(f: Func, u: int, n: int) -> bool:
    # stage0 layout.cpp 的 implicit fall-through：空块的隐式后继是 u+1；
    # 非空块看终止指令（is_terminator 的否定）。
    blk: Block = f.blocks[u]
    if len(blk.insts) == 0:
        return u + 1 < n
    if block_terminated(blk):
        return False
    return True


def lay_build_succ(f: Func, g: LayCfg) -> None:
    # stage0 layout.cpp build_succ：只收 in-range 且非自环的显式边；非终止指令
    # 的块补 u+1 隐式边。
    n: int = len(f.blocks)
    g.n = n
    g.words = (n + 31) >> 5
    g.succ = []
    g.pred = []
    b: int = 0
    while b < n:
        g.succ.append([])
        g.pred.append([])
        b += 1
    b = 0
    while b < n:
        blk: Block = f.blocks[b]
        if len(blk.insts) == 0:
            if b + 1 < n:
                g.succ[b].append(b + 1)
        else:
            last: Inst = blk.insts[len(blk.insts) - 1]
            if last.op == "jump":
                if last.tgt >= 0 and last.tgt < n and last.tgt != b:
                    g.succ[b].append(last.tgt)
            elif last.op == "branch":
                if last.tgt >= 0 and last.tgt < n and last.tgt != b:
                    g.succ[b].append(last.tgt)
                if last.tgt2 >= 0 and last.tgt2 < n and last.tgt2 != b:
                    g.succ[b].append(last.tgt2)
            elif not block_terminated(blk):
                if b + 1 < n:
                    g.succ[b].append(b + 1)
        b += 1
    u: int = 0
    while u < n:
        for v in g.succ[u]:
            g.pred[v].append(u)
        u += 1
    # 入口可达性：不可达块（守卫第二入口副本）不参与布局/支配/循环深度。
    g.live = zero_list(n)
    if n > 0:
        work: list[int] = [0]
        g.live[0] = 1
        while work:
            x: int = work[len(work) - 1]
            work.pop()
            for v in g.succ[x]:
                if g.live[v] == 0:
                    g.live[v] = 1
                    work.append(v)


def lay_dom_test(g: LayCfg, a: int, b: int) -> int:
    # a ∈ dom(b)
    return (g.dom[b][a >> 5] >> (a & 31)) & 1


def lay_compute_doms(g: LayCfg) -> None:
    # 迭代支配集合（不动点；与 stage0 的位集实现同语义）。
    n: int = g.n
    words: int = g.words
    dom: list[list[int]] = []
    v: int = 0
    while v < n:
        row: list[int] = []
        w: int = 0
        while w < words:
            row.append(0xFFFFFFFF)
            w += 1
        dom.append(row)
        v += 1
    # 入口 dom = {0}
    dom[0] = zero_list(words)
    dom[0][0] = 1
    mask: int = 0
    if n % 32 != 0:
        mask = (1 << (n % 32)) - 1
    changed: bool = True
    rounds: int = 0
    while changed and rounds < n + 4:
        rounds += 1
        changed = False
        v = 1
        while v < n:
            ps: list[int] = g.pred[v]
            nd: list[int] = []
            if not ps:
                nd = zero_list(words)
            else:
                w = 0
                while w < words:
                    nd.append(dom[ps[0]][w])
                    w += 1
                pi: int = 1
                while pi < len(ps):
                    p: int = ps[pi]
                    w = 0
                    while w < words:
                        nd[w] = nd[w] & dom[p][w]
                        w += 1
                    pi += 1
            # v ∈ dom(v)
            nd[v >> 5] = nd[v >> 5] | (1 << (v & 31))
            if mask != 0:
                nd[words - 1] = nd[words - 1] & mask
            same: bool = True
            w = 0
            while w < words:
                if nd[w] != dom[v][w]:
                    same = False
                w += 1
            if not same:
                w = 0
                while w < words:
                    dom[v][w] = nd[w]
                    w += 1
                changed = True
            v += 1
    g.dom = dom


def lay_compute_loop_depth(g: LayCfg) -> None:
    # 自然循环深度：回边 u→v（v 支配 u）的循环体 = {v} ∪「不经过 v 可达 u 的前驱」。
    n: int = g.n
    depth: list[int] = zero_list(n)
    inloop: list[int] = zero_list(n)
    u: int = 0
    while u < n:
        for v in g.succ[u]:
            if v >= u:
                continue
            if lay_dom_test(g, v, u) == 0:
                continue
            x: int = 0
            while x < n:
                inloop[x] = 0
                x += 1
            stack: list[int] = [u]
            inloop[v] = 1
            inloop[u] = 1
            while stack:
                x = stack[len(stack) - 1]
                stack.pop()
                for p in g.pred[x]:
                    if p == v:
                        continue
                    if inloop[p] == 1:
                        continue
                    inloop[p] = 1
                    stack.append(p)
            x = 0
            while x < n:
                if inloop[x] == 1:
                    depth[x] += 1
                x += 1
        u += 1
    g.depth = depth


def lay_branch_probs(m: Module, f: Func, g: LayCfg, pt: list[float], pt2: list[float]) -> int:
    # 分支概率启发式（目标 = 真分支，target2 = 假分支）：回边 0.9；进入更深循环
    # 0.85；离开循环 0.15；其余 0.6。
    n: int = g.n
    pt.clear()
    pt2.clear()
    u: int = 0
    while u < n:
        pt.append(1.0)
        pt2.append(1.0)
        u += 1
    u = 0
    while u < n:
        blk: Block = f.blocks[u]
        if len(blk.insts) > 0:
            last: Inst = blk.insts[len(blk.insts) - 1]
            if last.op == "branch":
                t: int = last.tgt
                t2: int = last.tgt2
                dt: int = 0
                if t >= 0 and t < n:
                    dt = g.depth[t]
                d2: int = 0
                if t2 >= 0 and t2 < n:
                    d2 = g.depth[t2]
                tb: bool = False
                if t >= 0 and t < u:
                    tb = True
                t2b: bool = False
                if t2 >= 0 and t2 < u:
                    t2b = True
                if tb and not t2b:
                    pt[u] = 0.9
                    pt2[u] = 0.1
                elif t2b and not tb:
                    pt[u] = 0.1
                    pt2[u] = 0.9
                elif dt > d2:
                    pt[u] = 0.85
                    pt2[u] = 0.15
                elif d2 > dt:
                    pt[u] = 0.15
                    pt2[u] = 0.85
                else:
                    pt[u] = 0.6
                    pt2[u] = 0.4
        u += 1
    return pgo_apply_branch_probs(m, f, g, pt, pt2)


def lay_path_probs(m: Module, f: Func, g: LayCfg) -> list[float]:
    # 从入口沿前向边 BFS 传播路径概率；前向树覆盖不到的块用前驱概率最大值补齐。
    n: int = g.n
    pt: list[float] = []
    pt2: list[float] = []
    used: int = lay_branch_probs(m, f, g, pt, pt2)
    if used > 0:
        m.plan.pgo_used_branches += used
    prob: list[float] = []
    u: int = 0
    while u < n:
        prob.append(0.0)
        u += 1
    seen: list[int] = zero_list(n)
    prob[0] = 1.0
    seen[0] = 1
    q: list[int] = [0]
    qi: int = 0
    while qi < len(q):
        u = q[qi]
        qi += 1
        ss: list[int] = g.succ[u]
        blk: Block = f.blocks[u]
        br: bool = False
        if len(blk.insts) > 0:
            if blk.insts[len(blk.insts) - 1].op == "branch":
                br = True
        k: int = 0
        while k < len(ss):
            v: int = ss[k]
            if v <= u:
                k += 1
                continue
            p: float = 1.0
            if br and len(ss) == 2:
                if k == 0:
                    p = pt[u]
                else:
                    p = pt2[u]
            if seen[v] == 1:
                k += 1
                continue
            seen[v] = 1
            prob[v] = prob[u] * p
            q.append(v)
            k += 1
    rnd: int = 0
    while rnd < n:
        rnd += 1
        changed: bool = False
        u = 0
        while u < n:
            if seen[u] == 0:
                best: float = 0.0
                for x in g.pred[u]:
                    if seen[x] == 0:
                        continue
                    ss = g.succ[x]
                    xb: Block = f.blocks[x]
                    xbr: bool = False
                    if len(xb.insts) > 0:
                        if xb.insts[len(xb.insts) - 1].op == "branch":
                            xbr = True
                    p = 1.0
                    if xbr and len(ss) == 2:
                        if ss[0] == u:
                            p = pt[x]
                        elif ss[1] == u:
                            p = pt2[x]
                    cand: float = prob[x] * p
                    if cand > best:
                        best = cand
                if best > 0.0:
                    prob[u] = best
                    seen[u] = 1
                    changed = True
            u += 1
        if not changed:
            break
    u = 0
    while u < n:
        if seen[u] == 0:
            prob[u] = 1.0
        u += 1
    return prob


def lay_freq(g: LayCfg, prob: list[float]) -> list[int]:
    # 静态频率：循环深度主导（100^min(depth,3)），分支概率微调（×p×100，截断）。
    n: int = g.n
    freq: list[int] = zero_list(n)
    b: int = 0
    while b < n:
        d: int = g.depth[b]
        if d > 3:
            d = 3
        base: int = 1
        k: int = 0
        while k < d:
            base = base * 100
            k += 1
        p: float = prob[b]
        if p <= 0.0:
            p = 1.0
        if p > 1.0:
            p = 1.0
        fv: int = int(base * p * 100.0)
        if fv < 1:
            fv = 1
        freq[b] = fv
        b += 1
    return freq


def lay_is_call_op(op: str) -> bool:
    # stage0 IrOp 的调用族（layout.cpp hot_loop_body 的 body_has_call 判据）。
    if op in ("call", "call.rt", "call.extern"):
        return True
    if op == "call.direct":
        return True
    if op in ("vcall", "vcall.static", "super.vcall"):
        return True
    return False


def lay_align_hints(f: Func, g: LayCfg, freq: list[int], backedge: list[int],
                    hot_body: list[int]) -> None:
    # stage0 layout.cpp 的两段对齐提示：backedge_src（align_hotloop 段）与
    # hot_loop_body（align_loopbody 段，最热顶层自然循环的循环头 → .p2align 4）。
    n: int = g.n
    u: int = 0
    while u < n:
        if g.live[u] == 1:
            blk: Block = f.blocks[u]
            if len(blk.insts) > 0:
                t: Inst = blk.insts[len(blk.insts) - 1]
                nt: int = 0
                if t.op == "jump":
                    nt = 1
                elif t.op == "branch":
                    nt = 2
                k: int = 0
                while k < nt:
                    v: int = t.tgt
                    if k == 1:
                        v = t.tgt2
                    if v >= 0 and v < n and v != u and g.live[v] == 1:
                        if lay_dom_test(g, v, u) == 1:
                            backedge[u] = 1
                    k += 1
        u += 1
    # 最热顶层自然循环（depth == 1）的循环头，且循环体 >=6 块 / >=30 指令 / 含调用。
    best_freq: int = -1
    best_block: int = -1
    seen_body: list[int] = zero_list(n)
    u = 0
    while u < n:
        if g.live[u] == 1:
            blk = f.blocks[u]
            if len(blk.insts) > 0:
                t = blk.insts[len(blk.insts) - 1]
                nt = 0
                if t.op == "jump":
                    nt = 1
                elif t.op == "branch":
                    nt = 2
                k = 0
                while k < nt:
                    v = t.tgt
                    if k == 1:
                        v = t.tgt2
                    if v >= 0 and v < n and v != u and g.live[v] == 1:
                        if lay_dom_test(g, v, u) == 1 and g.depth[v] == 1:
                            if seen_body[v] == 0:
                                seen_body[v] = 1
                                in_body: list[int] = zero_list(n)
                                work: list[int] = [u]
                                in_body[u] = 1
                                while work:
                                    x: int = work[len(work) - 1]
                                    work.pop()
                                    for p in g.pred[x]:
                                        if p == v:
                                            continue
                                        if p < 0 or p >= n:
                                            continue
                                        if g.live[p] == 0 or in_body[p] == 1:
                                            continue
                                        in_body[p] = 1
                                        work.append(p)
                                body_blocks: int = 0
                                body_insts: int = 0
                                body_has_call: bool = False
                                b2: int = 0
                                while b2 < n:
                                    if in_body[b2] == 1:
                                        body_blocks += 1
                                        for in2 in f.blocks[b2].insts:
                                            body_insts += 1
                                            if not body_has_call and lay_is_call_op(in2.op):
                                                body_has_call = True
                                    b2 += 1
                                if body_has_call and body_blocks >= 6 and body_insts >= 30:
                                    fh: int = freq[v]
                                    if best_block < 0 or fh > best_freq or (fh == best_freq and v < best_block):
                                        best_freq = fh
                                        best_block = v
                    k += 1
        u += 1
    if best_block >= 0:
        hot_body[best_block] = 1


def lay_pref_less(av: int, ap: float, bv: int, bp: float, freq: list[int], u: int, pgo: int) -> bool:
    # stage0 layout.cpp pref 排序：IR 序先验（源块 u 的 IR 下一块优先）→ 频率降序
    # → 分支概率降序 → 块号升序。
    if pgo > 0:
        fa0: int = freq[av]
        fb0: int = freq[bv]
        if fa0 != fb0:
            return fa0 > fb0
        if ap != bp:
            return ap > bp
    air: int = 0
    if av == u + 1:
        air = 1
    bir: int = 0
    if bv == u + 1:
        bir = 1
    if air != bir:
        return air == 1
    fa: int = freq[av]
    fb: int = freq[bv]
    if fa != fb:
        return fa > fb
    if ap != bp:
        return ap > bp
    return av < bv


def lay_sort_pref(vs: list[int], ps: list[float], freq: list[int], u: int, pgo: int) -> None:
    # 候选边排序（稳定插入排序；比较器是 stage0 std::sort 的同一全序）。
    i: int = 1
    while i < len(vs):
        v: int = vs[i]
        p: float = ps[i]
        j: int = i - 1
        while j >= 0 and lay_pref_less(v, p, vs[j], ps[j], freq, u, pgo):
            vs[j + 1] = vs[j]
            ps[j + 1] = ps[j]
            j -= 1
        vs[j + 1] = v
        ps[j + 1] = p
        i += 1


def lay_sort_sources(src: list[int], freq: list[int]) -> None:
    # 源块按频率降序、块号升序（全序）。
    i: int = 1
    while i < len(src):
        v: int = src[i]
        j: int = i - 1
        while j >= 0:
            bv: int = src[j]
            if freq[v] > freq[bv] or (freq[v] == freq[bv] and v < bv):
                src[j + 1] = bv
                j -= 1
            else:
                break
        src[j + 1] = v
        i += 1


def lay_sort_cyc(cyc: list[int], freq: list[int]) -> None:
    # 环上源块按频率升序（stage0 用不稳定的 freq< 比较器；环很小，插入排序
    # 与 libstdc++ 小区间插入排序同序）。
    i: int = 1
    while i < len(cyc):
        v: int = cyc[i]
        j: int = i - 1
        while j >= 0 and freq[cyc[j]] > freq[v]:
            cyc[j + 1] = cyc[j]
            j -= 1
        cyc[j + 1] = v
        i += 1


def lay_sort_rest(rest: list[int], chains: list[list[int]], freq: list[int]) -> None:
    # 其余链按「链上最大频率降序、最小块号升序」拼接（全序）。
    i: int = 1
    while i < len(rest):
        v: int = rest[i]
        fv: int = 0
        mv: int = 0
        if len(chains[v]) > 0:
            mv = chains[v][0]
        for x in chains[v]:
            if freq[x] > fv:
                fv = freq[x]
            if x < mv:
                mv = x
        j: int = i - 1
        while j >= 0:
            bv: int = rest[j]
            fb: int = 0
            mb: int = 0
            if len(chains[bv]) > 0:
                mb = chains[bv][0]
            for x in chains[bv]:
                if freq[x] > fb:
                    fb = freq[x]
                if x < mb:
                    mb = x
            if fv > fb or (fv == fb and mv < mb):
                rest[j + 1] = bv
                j -= 1
            else:
                break
        rest[j + 1] = v
        i += 1


def lay_try_aug(pref: list[list[int]], n: int, match: list[int], indeg: list[int],
                u: int, vis: list[int]) -> int:
    # Kuhn 增广：按源块频率降序逐个找目标，能找到就换掉更冷的源块。
    for v in pref[u]:
        if v == 0 or v < 0 or v >= n:
            continue
        if vis[v] == 1:
            continue
        vis[v] = 1
        if indeg[v] == -1:
            match[u] = v
            indeg[v] = u
            return 1
        p: int = indeg[v]
        old: int = match[u]
        match[u] = -1
        if lay_try_aug(pref, n, match, indeg, p, vis) == 1:
            match[u] = v
            indeg[v] = u
            return 1
        match[u] = old
    return 0


def lay_raw_loop_header(f: Func) -> list[int]:
    # stage0 cpp-final:src/backend/block.cpp 的廉价循环头数组（ALIGN_COND 过滤前）：回边目标 t <= bi。
    n: int = len(f.blocks)
    lh: list[int] = zero_list(n)
    b: int = 0
    while b < n:
        insts: list[Inst] = f.blocks[b].insts
        if insts:
            term: Inst = insts[len(insts) - 1]
            if term.op == "jump":
                if term.tgt >= 0 and term.tgt <= b and term.tgt < n:
                    lh[term.tgt] = 1
            elif term.op == "branch":
                if term.tgt >= 0 and term.tgt <= b and term.tgt < n:
                    lh[term.tgt] = 1
                if term.tgt2 >= 0 and term.tgt2 <= b and term.tgt2 < n:
                    lh[term.tgt2] = 1
        b += 1
    return lh


def lay_prev_falls(f: Func, pb: int, bi: int) -> int:
    # stage0 cpp-final:src/backend/block.cpp：发射顺序上一块是否顺序落入本块（对齐填充落在
    # 执行路径上的判据）。
    pblk: Block = f.blocks[pb]
    if len(pblk.insts) == 0:
        return 1
    pt: Inst = pblk.insts[len(pblk.insts) - 1]
    if pt.op == "jump":
        if pt.tgt == bi:
            return 1
        return 0
    if pt.op == "branch":
        if pt.tgt == bi or pt.tgt2 == bi:
            return 1
        return 0
    if block_terminated(pblk):
        return 0
    return 1


def o2_layout_plan(m: Module, f: Func) -> None:
    # -O2 的块发射顺序计划（stage0 cpp-final:src/backend/layout.cpp compute_block_layout_plan +
    # block.cpp 的 emit_order 组装）。bail 时 layout_order 空 = 按 IR 序发射，
    # layout_next = 恒等（b→b+1）。
    n: int = len(f.blocks)
    ident: list[int] = neg_list(n)
    i: int = 0
    while i + 1 < n:
        ident[i] = i + 1
        i += 1
    f.layout_next = ident
    f.layout_order = []
    f.layout_hot_body = []
    f.loop_depth = []
    f.layout_backedge = []
    f.layout_raw_lh = []
    if m.plan.opt2 != 1:
        return
    if n < 3 or n > LAYOUT_MAX_BLOCKS:
        return
    hf: int = 0
    if f.idx >= 0 and f.idx < len(m.handler_flags):
        hf = m.handler_flags[f.idx]
    # 有异常处理区的函数不重排（LSDA call-site 区间是连续地址范围）。
    if hf != 0:
        return
    lastb: Block = f.blocks[n - 1]
    # 末尾块无终止指令时函数靠「最后发射块」兜底尾声；重排会把它挪中间 → 不重排。
    if len(lastb.insts) == 0 or not block_terminated(lastb):
        return
    g: LayCfg = LayCfg()
    lay_build_succ(f, g)
    # 摘掉不可达块的边（支配/循环深度/匹配只看可达块）。
    dead: list[int] = zero_list(n)
    u: int = 0
    while u < n:
        if g.live[u] == 0:
            dead[u] = 1
        u += 1
    u = 0
    while u < n:
        es: list[int] = g.succ[u]
        if dead[u] == 1:
            g.succ[u] = []
        else:
            ns: list[int] = []
            for v in es:
                if dead[v] == 0:
                    ns.append(v)
            g.succ[u] = ns
        u += 1
    v: int = 0
    while v < n:
        ps0: list[int] = g.pred[v]
        ns2: list[int] = []
        for x in ps0:
            if dead[x] == 0:
                ns2.append(x)
        g.pred[v] = ns2
        v += 1
    lay_compute_doms(g)
    lay_compute_loop_depth(g)
    f.loop_depth = g.depth
    prob: list[float] = lay_path_probs(m, f, g)
    freq: list[int] = lay_freq(g, prob)
    pt: list[float] = []
    pt2: list[float] = []
    lay_branch_probs(m, f, g, pt, pt2)
    backedge: list[int] = zero_list(n)
    hot_body: list[int] = zero_list(n)
    lay_align_hints(f, g, freq, backedge, hot_body)
    # 目标块的后继优先序（pref）。
    pref: list[list[int]] = []
    u = 0
    while u < n:
        ss: list[int] = g.succ[u]
        blk: Block = f.blocks[u]
        br: bool = False
        if len(blk.insts) > 0:
            if blk.insts[len(blk.insts) - 1].op == "branch":
                br = True
        cand_v: list[int] = []
        cand_p: list[float] = []
        k: int = 0
        while k < len(ss):
            p: float = 1.0
            if br and len(ss) == 2:
                if k == 0:
                    p = pt[u]
                else:
                    p = pt2[u]
            cand_v.append(ss[k])
            cand_p.append(p)
            k += 1
        lay_sort_pref(cand_v, cand_p, freq, u, g.pgo_used)
        pref.append(cand_v)
        u += 1
    match: list[int] = neg_list(n)
    indeg: list[int] = neg_list(n)
    # 隐式 fall-through 是硬约束：必须紧邻 b+1（冲突 → 回退 IR 序）。
    u = 0
    while u < n:
        if lay_block_implicit(f, u, n):
            ss = g.succ[u]
            if len(ss) > 0:
                v = ss[0]
                if v == 0 or indeg[v] != -1:
                    return
                match[u] = v
                indeg[v] = u
        u += 1
    sources: list[int] = []
    u = 0
    while u < n:
        blk = f.blocks[u]
        if len(blk.insts) > 0:
            op: str = blk.insts[len(blk.insts) - 1].op
            if (op in ("jump", "branch")) and match[u] == -1 and len(g.succ[u]) > 0:
                sources.append(u)
        u += 1
    lay_sort_sources(sources, freq)
    for u in sources:
        vis: list[int] = zero_list(n)
        lay_try_aug(pref, n, match, indeg, u, vis)
    # 破环：匹配可能形成环；优先把环上源块改配到空闲目标，否则断开最冷源块。
    it: int = 0
    while it < 10:
        it += 1
        color: list[int] = zero_list(n)
        idx: list[int] = neg_list(n)
        cycles: list[list[int]] = []
        s: int = 0
        while s < n:
            if color[s] == 0:
                path: list[int] = []
                x: int = s
                while x != -1 and color[x] == 0 and idx[x] == -1:
                    idx[x] = len(path)
                    path.append(x)
                    x = match[x]
                if x != -1 and idx[x] != -1 and color[x] == 0:
                    cyc0: list[int] = []
                    k = idx[x]
                    while k < len(path):
                        cyc0.append(path[k])
                        k += 1
                    cycles.append(cyc0)
                for y in path:
                    color[y] = 1
                for y in path:
                    idx[y] = -1
            s += 1
        if not cycles:
            break
        changed2: bool = False
        for cyc in cycles:
            lay_sort_cyc(cyc, freq)
            done: bool = False
            for u in cyc:
                for v in pref[u]:
                    if v == match[u] or v == 0 or v < 0 or v >= n:
                        continue
                    if indeg[v] != -1:
                        continue
                    cyc_new: bool = False
                    hit: list[int] = zero_list(n)
                    x = v
                    while x != -1 and hit[x] == 0:
                        if x == u:
                            cyc_new = True
                            break
                        hit[x] = 1
                        x = match[x]
                    if cyc_new:
                        continue
                    old: int = match[u]
                    match[u] = v
                    indeg[v] = u
                    if old >= 0:
                        indeg[old] = -1
                    done = True
                    changed2 = True
                    break
                if done:
                    break
            if not done:
                mi: int = 0
                k = 1
                while k < len(cyc):
                    if freq[cyc[k]] < freq[cyc[mi]]:
                        mi = k
                    k += 1
                u = cyc[mi]
                old = match[u]
                match[u] = -1
                if old >= 0:
                    indeg[old] = -1
                changed2 = True
        if not changed2:
            break
    # 匹配 = fall-through 边集合 → 拼成链。
    has_pred: list[int] = zero_list(n)
    u = 0
    while u < n:
        if match[u] >= 0:
            has_pred[match[u]] = 1
        u += 1
    chains: list[list[int]] = []
    h: int = 0
    while h < n:
        if has_pred[h] == 0:
            chain: list[int] = []
            x = h
            while x != -1:
                chain.append(x)
                x = match[x]
            chains.append(chain)
        h += 1
    covered: int = 0
    for c in chains:
        covered += len(c)
    if covered != n:
        return
    # 入口链最前；其余链按「链上最大频率降序、最小块号升序」。
    order: list[int] = []
    used: list[int] = zero_list(len(chains))
    ci: int = 0
    while ci < len(chains):
        if len(chains[ci]) > 0 and chains[ci][0] == 0:
            for x in chains[ci]:
                order.append(x)
            used[ci] = 1
            break
        ci += 1
    if len(order) == 0:
        return
    rest: list[int] = []
    ci = 0
    while ci < len(chains):
        if used[ci] == 0:
            rest.append(ci)
        ci += 1
    lay_sort_rest(rest, chains, freq)
    for ci in rest:
        for x in chains[ci]:
            order.append(x)
    # 不可达块统一追加到末尾（IR 顺序）。
    lo: list[int] = []
    for b in order:
        if g.live[b] == 1:
            lo.append(b)
    b = 0
    while b < n:
        if g.live[b] == 0:
            lo.append(b)
        b += 1
    order = lo
    # 最终自检：完整排列、入口最前、隐式 fall-through 相邻。
    if len(order) != n:
        return
    pos: list[int] = neg_list(n)
    i = 0
    while i < n:
        b = order[i]
        if b < 0 or b >= n or pos[b] != -1:
            return
        pos[b] = i
        i += 1
    if pos[0] != 0:
        return
    u = 0
    while u < n:
        if lay_block_implicit(f, u, n) and u + 1 < n:
            if pos[u] + 1 != pos[u + 1]:
                return
        u += 1
    identity: bool = True
    i = 0
    while i < n:
        if order[i] != i:
            identity = False
            break
        i += 1
    if identity:
        return
    f.layout_order = order
    f.layout_hot_body = hot_body
    f.layout_backedge = backedge
    f.layout_raw_lh = lay_raw_loop_header(f)
    nxt: list[int] = neg_list(n)
    i = 0
    while i + 1 < n:
        nxt[order[i]] = order[i + 1]
        i += 1
    f.layout_next = nxt


def lay_emit_func_blocks(st: EmitState, m: Module, f: Func, skip0: int) -> int:
    # 发射全部块并返回最后发射块号（stage0 cpp-final:src/backend/block.cpp 的 emit_order 循环）。
    # 重排时：对齐链 .p2align 4（hot_loop_body）优先于 .p2align 5（ALIGN_COND 过滤前
    # 的廉价循环头，且上一发射块顺序落入时不对齐）。未重排走 IR 序 + 过滤后的循环头。
    # skip0 = 1：ENTRY_PEEL 剥离入口块，bb0 的标签/指令不再发射（stage0 同口径）。
    order: list[int] = f.layout_order
    if len(order) != len(f.blocks):
        bi: int = 0
        for b in f.blocks:
            if bi != b.blk:
                fail("non-contiguous block labels in " + f.irname)
            if skip0 == 1 and bi == 0:
                bi += 1
                continue
            if f.loop_header[bi] == 1:
                emit(st, "\t.p2align 5")
            emit(st, block_label(f.idx, bi) + ":")
            emit_block(st, m, f, b, bi)
            bi += 1
        return len(f.blocks) - 1
    k: int = 0
    while k < len(order):
        bi = order[k]
        prev_falls: int = 0
        if k > 0:
            prev_falls = lay_prev_falls(f, order[k - 1], bi)
        body_align: bool = False
        if f.layout_hot_body[bi] == 1:
            body_align = True
            if prev_falls == 1:
                if f.layout_backedge[order[k - 1]] == 1:
                    body_align = False
        if body_align:
            emit(st, "\t.p2align 4")
        elif f.layout_raw_lh[bi] == 1 and prev_falls == 0:
            emit(st, "\t.p2align 5")
        emit(st, block_label(f.idx, bi) + ":")
        emit_block(st, m, f, f.blocks[bi], bi)
        k += 1
    return order[len(order) - 1]
