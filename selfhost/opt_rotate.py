# ── R57c T-OPT：循环旋转（C++ src/opt/loop_rotate.cpp 移植；PASS-ORDER 槽 #18/#26）──
#
# 移植来源：src/opt/loop_rotate.cpp 的 rotate_one_loop / rotate_loops_impl。C++ 两个调度点：
#   #18 rotate_loops_function          旧形状 = 头块 branch 的两个目标里必须有一个是回边块 B
#                                      （单块循环体 while）；BCE/ILV 之前。
#   #26 rotate_loops_relaxed_function  通用形状 = 头块后继不必是回边块（for 的 cond→body、
#                                      continue 多块循环体），PYADAMAS_LOOP_ROTATE 默认开；
#                                      BCE/ILV 之后（旋转改回边位置，BCE 按回边识别循环）。
#
# 变换（对每个可旋转循环）：头块条件 clone 成 latch 块插在回边块 B 之后；体块→头块的无条件
# jmp 改成体块→latch（相邻块 fall-through，省一条 jmp），latch 末尾 cmp+branch 保持「条件求值
# 次数不变（k+1 次）」。块号 >= B+1 的块整体后移一格，所有 jump/branch 目标同步 +1。
#
# 文本口径（R57 基础设施）：
#   * fn.vreg_ty.size()（clone 新 vreg 编号起点）由 ir_func_vreg_count 提供（含 lower 幽灵 vreg）；
#   * fn.has_handlers 由 ir_func_has_handlers（ir_optmeta.py：lower 交接 flag / 文本启发式）；
#   * fn.is_generator：canonical 语料无生成器，文本口径取「函数内有 gen.yield/gen.await」
#     （lower/gen_suspend.cpp 置位点）；只影响有生成器的函数（C++ 同判据直接跳过）。
#
# 统计：[rotated_loops, 0, 0, changed_funcs]（opt_pipe 只消费最后一元素 = changed_funcs）。
ROT_STATS: list[int] = [0, 0]

# C++ loop_rotate.cpp 里非贯穿终止指令集合（Reach / other_entry / cfg_has_cycle 共用）。
ROT_NO_FALL: list[str] = ["return", "gen.yield", "gen.await", "gen.rethrow", "gen.done"]


def rot_is_cmp(ins: IRInst) -> int:
    o: str = ins.op
    if o == "cmp.lt" or o == "cmp.le" or o == "cmp.gt":
        return 1
    if o == "cmp.ge" or o == "cmp.eq" or o == "cmp.ne":
        return 1
    return 0


def rot_no_fall(op: str) -> int:
    i: int = 0
    while i < len(ROT_NO_FALL):
        if ROT_NO_FALL[i] == op:
            return 1
        i += 1
    return 0


# fn.is_generator 的文本口径（C++ lower/gen_suspend.cpp 在 yield/await 处置位）。
def rot_is_generator(f: IRFunc) -> int:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            if op == "gen.yield" or op == "gen.await":
                return 1
            ii += 1
        bi += 1
    return 0


# C++ cfg_has_cycle：Kahn 拓扑判环（空块/非终止符块顺序贯穿到下一块的口径）。
def rot_cfg_has_cycle(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    if nb < 2:
        return 0
    indeg: list[int] = ir_zero_list(nb)
    succ1: list[int] = ir_minus_list(nb)
    succ2: list[int] = ir_minus_list(nb)
    b: int = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 < nb:
                rot_note_succ(succ1, succ2, indeg, nb, b, b + 1)
            b += 1
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "jump":
            rot_note_succ(succ1, succ2, indeg, nb, b, ir_parse_bb(last.args))
        elif last.op == "branch":
            tg: list[int] = ir_inst_bb_targets(last)
            rot_note_succ(succ1, succ2, indeg, nb, b, tg[0])
            rot_note_succ(succ1, succ2, indeg, nb, b, tg[1])
        elif rot_no_fall(last.op) == 0:
            if b + 1 < nb:
                rot_note_succ(succ1, succ2, indeg, nb, b, b + 1)
        b += 1
    work: list[int] = []
    b = 0
    while b < nb:
        if indeg[b] == 0:
            work.append(b)
        b += 1
    seen: int = 0
    while len(work) > 0:
        b = work[len(work) - 1]
        work.pop()
        seen += 1
        k: int = 0
        while k < 2:
            s: int = succ1[b]
            if k == 1:
                s = succ2[b]
            k += 1
            if s < 0:
                continue
            indeg[s] -= 1
            if indeg[s] == 0:
                work.append(s)
    if seen < nb:
        return 1
    return 0


def rot_note_succ(succ1: list[int], succ2: list[int], indeg: list[int], nb: int,
                  src: int, tgt: int) -> None:
    if tgt < 0 or tgt >= nb:
        return
    if succ1[src] < 0:
        succ1[src] = tgt
    else:
        succ2[src] = tgt
    indeg[tgt] += 1


def rot_visit(reach: list[int], stack: list[int], t: int, nb: int) -> None:
    if t >= 0 and t < nb and reach[t] == 0:
        reach[t] = 1
        stack.append(t)


# 从 h 可达的块（C++ rotate_one_loop 的 DFS；空块在其中不产生边）。
def rot_reach(f: IRFunc, h: int, nb: int) -> list[int]:
    reach: list[int] = ir_zero_list(nb)
    reach[h] = 1
    stack: list[int] = [h]
    while len(stack) > 0:
        b: int = stack[len(stack) - 1]
        stack.pop()
        if b < 0 or b >= nb:
            continue
        insts: list[IRInst] = f.blocks[b].insts
        if len(insts) == 0:
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "jump":
            rot_visit(reach, stack, ir_parse_bb(last.args), nb)
        elif last.op == "branch":
            tg: list[int] = ir_inst_bb_targets(last)
            rot_visit(reach, stack, tg[0], nb)
            rot_visit(reach, stack, tg[1], nb)
        elif rot_no_fall(last.op) == 0:
            rot_visit(reach, stack, b + 1, nb)
    return reach


# 头块必须有循环外的前驱（真正的入口边）；否则它只是上一轮旋转加出来的 latch。
def rot_has_outside_pred(f: IRFunc, h: int, reach: list[int], nb: int) -> int:
    b: int = 0
    while b < nb:
        if reach[b] == 1:
            b += 1
            continue
        insts: list[IRInst] = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 == h:
                return 1
            b += 1
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "jump":
            if ir_parse_bb(last.args) == h:
                return 1
        elif last.op == "branch":
            tg: list[int] = ir_inst_bb_targets(last)
            if tg[0] == h or tg[1] == h:
                return 1
        elif rot_no_fall(last.op) == 0:
            if b + 1 == h:
                return 1
        b += 1
    return 0


# 唯一回边：返回 B（循环体内唯一以 jump 头块结尾的块）；-1 = 没有，-2 = 多条。
def rot_find_backedge(f: IRFunc, h: int, reach: list[int], nb: int) -> int:
    B: int = -1
    b: int = 0
    while b < nb:
        if b != h and reach[b] == 1:
            insts: list[IRInst] = f.blocks[b].insts
            if len(insts) > 0:
                last: IRInst = insts[len(insts) - 1]
                if last.op == "jump" and ir_parse_bb(last.args) == h:
                    if B >= 0:
                        return -2
                    B = b
        b += 1
    return B


# 头块里 cmp 之前定义的 vreg 不能在别的块被使用（clone 版只在入口执行一次）。
def rot_external_use(f: IRFunc, h: int, hi: list[IRInst], nb: int) -> int:
    k: int = 0
    while k + 1 < len(hi):
        dv: int = hi[k].dst
        if dv >= 0:
            b: int = 0
            while b < nb:
                if b != h:
                    insts: list[IRInst] = f.blocks[b].insts
                    ii: int = 0
                    while ii < len(insts):
                        ud: list[int] = insts[ii].uses
                        j: int = 0
                        while j < len(ud):
                            if ud[j] == dv:
                                return 1
                            j += 1
                        ii += 1
                b += 1
        k += 1
    return 0


# 文本里 %<digits> 按 vreg 重映射表改写（-1 = 不映射，保持原号）。
def rot_map_vregs(a: str, sub: list[int]) -> str:
    out: str = ""
    i: int = 0
    while i < len(a):
        c: str = a[i]
        if c == "%":
            j: int = ir_digits_end(a, i + 1)
            if j == i + 1:
                raise ValueError("opt_rotate: '%' without vreg digits: " + a)
            v: int = int(a[i + 1:j])
            if v >= 0 and v < len(sub) and sub[v] >= 0:
                v = sub[v]
            out += "%" + str(v)
            i = j
        else:
            out += c
            i += 1
    return out


# 克隆单条指令（C++ rotate 的 clone：操作数 vreg 换新、dst 换新、块目标暂原样）。
def rot_clone_inst(src: IRInst, sub: list[int], dst: int) -> IRInst:
    ins: IRInst = IRInst()
    ins.op = src.op
    ins.dst = dst
    ins.dash = src.dash
    ins.typ = src.typ
    ins.line = src.line
    ins.origin = src.origin
    ins.args = rot_map_vregs(src.args, sub)
    ins.uses = ir_vregs_in(ins.args)
    return ins


# 块号整体后移：>= at 的目标 +1（C++ rotate_one_loop 的 bump）。
def rot_bump_inst(ins: IRInst, at: int) -> None:
    if ins.op == "jump":
        t: int = ir_parse_bb(ins.args)
        if t >= at:
            ir_inst_set(ins, ins.dst, ins.dash, "jump", "bb" + str(t + 1))
    elif ins.op == "branch":
        toks: list[str] = ir_split_top_commas(ins.args)
        if len(toks) != 3:
            raise ValueError("opt_rotate: bad branch args: " + ins.args)
        t1: int = ir_parse_bb(toks[1])
        t2: int = ir_parse_bb(toks[2])
        if t1 >= at:
            t1 += 1
        if t2 >= at:
            t2 += 1
        ir_inst_set(ins, ins.dst, ins.dash, "branch",
                    toks[0] + ", bb" + str(t1) + ", bb" + str(t2))


# C++ rotate_one_loop：找到一个可旋转循环就变换并返回 1（一次只转一个循环）。
def rot_one_loop(f: IRFunc, relaxed: int) -> int:
    nb: int = len(f.blocks)
    h: int = 1
    while h < nb:
        ho: int = h
        hi: list[IRInst] = f.blocks[h].insts
        h += 1
        if len(hi) < 2:
            continue
        br: IRInst = hi[len(hi) - 1]
        if br.op != "branch":
            continue
        if len(br.uses) == 0:
            continue
        cond: int = br.uses[0]
        cmp: IRInst = hi[len(hi) - 2]
        if rot_is_cmp(cmp) == 0:
            continue
        if cmp.dst != cond:
            continue
        # 从头块可达的块才算循环体；前置块也有「jump 头块」，那是入口边。
        reach: list[int] = rot_reach(f, ho, nb)
        if rot_has_outside_pred(f, ho, reach, nb) == 0:
            continue
        B: int = rot_find_backedge(f, ho, reach, nb)
        if B < 0:
            continue
        tg: list[int] = ir_inst_bb_targets(br)
        if relaxed == 0:
            # 旧形状：头块两个后继里必须有一个就是回边块 B（单块循环体 while）。
            E: int = -1
            if tg[0] == B:
                E = tg[1]
            elif tg[1] == B:
                E = tg[0]
            else:
                continue
            if E == ho or E == B:
                continue
        else:
            # 通用形状：后继不能是头块自己；循环体内除唯一回边外不能再有其它边进头块。
            if tg[0] == ho or tg[1] == ho:
                continue
            if rot_other_entry(f, ho, reach, nb) == 1:
                continue
        # 头块 cmp 之前定义的 vreg 不能在别的块被使用。
        if rot_external_use(f, ho, hi, nb) == 1:
            continue
        rot_apply_latch(f, ho, B, hi, nb)
        return 1
    return 0


# 通用形状的「其它入口边」判据（C++ other_entry：continue 直接跳头块/顺序贯穿都算）。
def rot_other_entry(f: IRFunc, h: int, reach: list[int], nb: int) -> int:
    b: int = 0
    while b < nb:
        if b == h or reach[b] == 0:
            b += 1
            continue
        insts: list[IRInst] = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 == h:
                return 1
            b += 1
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "branch":
            tg: list[int] = ir_inst_bb_targets(last)
            if tg[0] == h or tg[1] == h:
                return 1
        elif rot_no_fall(last.op) == 0:
            if b + 1 == h:
                return 1
        b += 1
    return 0


# 克隆头块成 latch 插到 B+1，并把所有 >= B+1 的块目标 +1（C++ 变换主体）。
def rot_apply_latch(f: IRFunc, h: int, B: int, hi: list[IRInst], nb: int) -> None:
    base: int = ir_func_vreg_count(f)
    sub: list[int] = ir_minus_list(base)
    latch: list[IRInst] = []
    newv: int = base
    k: int = 0
    while k < len(hi):
        src: IRInst = hi[k]
        dst: int = -1
        if src.dst >= 0:
            dst = newv
            newv += 1
            sub[src.dst] = dst
        latch.append(rot_clone_inst(src, sub, dst))
        k += 1
    # 插入位置 B+1：所有 >= B+1 的块整体后移一格（先 bump 现有块，再 bump latch 克隆）。
    b: int = 0
    while b < len(f.blocks):
        insts: list[IRInst] = f.blocks[b].insts
        if len(insts) > 0:
            rot_bump_inst(insts[len(insts) - 1], B + 1)
        b += 1
    k = 0
    while k < len(latch):
        if latch[k].op == "jump" or latch[k].op == "branch":
            rot_bump_inst(latch[k], B + 1)
        k += 1
    # 回边块 B 的 jump 改成跳到 latch（相邻块 → 后端省略无条件跳转）。
    bj: IRInst = f.blocks[B].insts[len(f.blocks[B].insts) - 1]
    ir_inst_set(bj, bj.dst, bj.dash, "jump", "bb" + str(B + 1))
    # 插块 + 重编号（pa 的块号 = 列表下标口径；emit 按列表下标发射）。
    nbs: list[IRBlock] = []
    b = 0
    while b < len(f.blocks):
        if b == B + 1:
            nbs.append(IRBlock(B + 1, "rot.latch", latch))
        nbs.append(f.blocks[b])
        b += 1
    if B + 1 == len(f.blocks):
        nbs.append(IRBlock(B + 1, "rot.latch", latch))
    f.blocks = nbs
    b = 0
    while b < len(f.blocks):
        f.blocks[b].number = b
        b += 1


# C++ rotate_loops_impl：函数级门禁 + 最多 24 轮（每轮转一个循环）。
def rot_function(f: IRFunc, relaxed: int) -> int:
    if ir_func_has_handlers(f) == 1:
        return 0
    if rot_is_generator(f) == 1:
        return 0
    if rot_cfg_has_cycle(f) == 0:
        return 0
    any: int = 0
    i: int = 0
    while i < 24:
        if rot_one_loop(f, relaxed) == 1:
            any = 1
        else:
            break
        i += 1
    return any


def rot_run(m: IRModule, relaxed: int) -> list[int]:
    rotated: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = rot_function(m.funcs[fi], relaxed)
        if n > 0:
            changed_funcs += 1
        rotated += n
        fi += 1
    ROT_STATS[0] += rotated
    ROT_STATS[1] += changed_funcs
    return [rotated, 0, 0, changed_funcs]


# ── pass 入口（ir_run_pass dispatch）────────────────────────────────
# #18 旧形状（BCE/ILV 之前）；#26 通用形状（BCE/ILV 之后；C++ 默认开）。
def opt_pass_rotate_old(m: IRModule) -> list[int]:
    return rot_run(m, 0)


def opt_pass_rotate_relaxed(m: IRModule) -> list[int]:
    return rot_run(m, 1)


# 文本级入口（harness / plain Python 参考实现复用）。
def opt_rotate_old_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_rotate_old(m)
    return ir_emit_text(m)


def opt_rotate_relaxed_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_rotate_relaxed(m)
    return ir_emit_text(m)


def opt_rotate_report() -> str:
    return ("opt=rotate_loops rotated=" + str(ROT_STATS[0]) +
            " changed_funcs=" + str(ROT_STATS[1]))
