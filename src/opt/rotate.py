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

# Decode terminators once per immutable CFG. A successful rotation inserts
# a latch and renumbers targets; the caller discards this entire index.
def rot_index(f: IRFunc, nb: int) -> tuple[list[int], list[int], list[list[int]]]:
    one: list[int] = ir_minus_list(nb)
    two: list[int] = ir_minus_list(nb)
    pred: list[list[int]] = []
    for block in f.blocks:
        pred.append([])
    b: int = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        if len(insts) == 0:
            # Empty blocks supply an outside predecessor but stop rot_reach.
            if b + 1 < nb:
                pred[b + 1].append(b)
        else:
            last: IRInst = insts[len(insts) - 1]
            if last.op == "jump":
                one[b] = ir_parse_bb(last.args)
            elif last.op == "branch":
                tg: list[int] = ir_inst_bb_targets(last)
                one[b] = tg[0]
                two[b] = tg[1]
            elif rot_no_fall(last.op) == 0:
                one[b] = b + 1
            if one[b] >= 0 and one[b] < nb:
                pred[one[b]].append(b)
            if two[b] >= 0 and two[b] < nb and two[b] != one[b]:
                pred[two[b]].append(b)
        b += 1
    return (one, two, pred)


def rot_visit(reach: list[int], stack: list[int], t: int, nb: int) -> None:
    if t >= 0 and t < nb and reach[t] == 0:
        reach[t] = 1
        stack.append(t)

def rot_reach(one: list[int], two: list[int], h: int, nb: int) -> list[int]:
    reach: list[int] = ir_zero_list(nb)
    reach[h] = 1
    stack: list[int] = [h]
    while len(stack) > 0:
        b: int = stack.pop()
        rot_visit(reach, stack, one[b], nb)
        rot_visit(reach, stack, two[b], nb)
    return reach


def rot_backedge(f: IRFunc, h: int, incoming: list[int], reach: list[int], relaxed: int) -> int:
    latch: int = -1
    outside: int = 0
    for b in incoming:
        if reach[b] == 0:
            outside = 1
        elif b != h:
            insts: list[IRInst] = f.blocks[b].insts
            if len(insts) > 0 and insts[len(insts)-1].op == "jump":
                if latch >= 0:
                    return -1
                latch = b
            elif relaxed == 1:
                return -1
    if outside == 0:
        return -1
    # Preserve the relaxed policy: a reachable jump immediately before
    # the header counts as another entry even if it targets another block.
    if relaxed == 1 and reach[h-1] == 1:
        prev: list[IRInst] = f.blocks[h-1].insts
        if len(prev) > 0 and prev[len(prev)-1].op == "jump":
            return -1
    return latch


def rot_external_use(f: IRFunc, h: int, hi: list[IRInst], nb: int) -> int:
    # Test all local definitions against a single walk of external uses.
    defs: dict[int, int] = {}
    k: int = 0
    while k + 1 < len(hi):
        dv: int = hi[k].dst
        if dv >= 0:
            defs[dv] = 1
        k += 1
    b: int = 0
    while b < nb:
        if b != h:
            for inst in f.blocks[b].insts:
                for use in inst.uses:
                    if use in defs:
                        return 1
        b += 1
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
    (one, two, pred) = rot_index(f, nb)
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
        # A loop must have distinct outside and backedge predecessors.
        if len(pred[ho]) < 2:
            continue
        has_jump: int = 0
        for src in pred[ho]:
            tail: list[IRInst] = f.blocks[src].insts
            if len(tail) > 0 and tail[len(tail)-1].op == "jump":
                has_jump = 1
                break
        if has_jump == 0:
            continue
        reach: list[int] = rot_reach(one, two, ho, nb)
        B: int = rot_backedge(f, ho, pred[ho], reach, relaxed)
        if B < 0:
            continue
        if relaxed == 0:
            # 旧形状：头块两个后继里必须有一个就是回边块 B（单块循环体 while）。
            E: int = -1
            if one[ho] == B:
                E = two[ho]
            elif two[ho] == B:
                E = one[ho]
            else:
                continue
            if E == ho or E == B:
                continue
        else:
            # 通用形状：后继不能是头块自己；循环体内除唯一回边外不能再有其它边进头块。
            if one[ho] == ho or two[ho] == ho:
                continue
        # 头块 cmp 之前定义的 vreg 不能在别的块被使用。
        if rot_external_use(f, ho, hi, nb) == 1:
            continue
        rot_apply_latch(f, ho, B, hi, nb)
        return 1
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
    if len(f.blocks) < 2:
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
