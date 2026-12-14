# ── R60 P0：跳转线程化（C++ src/opt/intloop.cpp:90 thread_jump_blocks 的 pa 移植）──
#
# 移植来源：`src/opt/intloop.cpp` 的 `thread_jump_blocks`（PASS-ORDER 槽 #23，
# LOOP_OPT&1 门控；**C++ -O2 默认开**：src/main.cpp 的 prog.loop_opt = 3（bit0+bit1），
# R59 文档「3 个 loop_opt 门控槽默认关」对 #23 是误判，见 docs/arch/133 §5）。
#
# **语义**（纯 CFG 等价变换，不改块数/不改 vreg，只改出边目标）：
#   只含一条 `jump T` 的中转块 B 无副作用，进入 B 必然立即到 T。把**多指令块**
#   出边直接指向链尾 T，执行路径少一条中转 jmp（nqueens 的 continue 路径
#   bb4→bb7(if.end: jump bb5)→bb5 因此少一跳）。
#
# **逐条保留的 C++ 判据/纪律**：
#   1) il_has_eh：has_handlers / is_generator / eh_regions 非空的函数整函数跳过
#      （pa 文本口径 = ir_func_has_handlers + is_generator + eh.* 标记扫描）；
#   2) has_straight_line_loop：函数里存在「Branch 头块 → 单块直线循环体（body 尾
#      Jump 回 header）」形态时整函数跳过 —— 那是通用向量化器的候选，线程化会
#      破坏向量化（C++ 实测 matmul 内层 10.1M → 54.8M 指令）；
#   3) 单 jump 块**原样冻结**（哪怕不可达）：块号是 regalloc 线性扫描的区间坐标、
#      codegen 又拿回边 jump 当循环头对齐代理，冻结保布局/对齐；
#   4) fallthrough 进中转块的边不受影响（中转块保留，语义不变）；
#   5) 沿单 jump 链走到最终目标；遇环返回原目标（保守不线程化）。
#
# **文本 IR 口径**：`jump bbN` / `branch %c, bbN, bbM`；块号 = f.blocks 下标
# （canonical IR 的 bb 号即数组下标，parse 已校验）；目标改写用 ir_inst_set 的
# canonical render，其余指令逐字节不变。
#
# 统计：[threaded_edges, skipped_funcs, changed_funcs]；opt_pass_thread_jump_blocks
# 每调用一次累加一次（与 opt_fold/opt_cse 的 STATS 同约定）。
#
# 门控：默认路径（不加 --opt）零调用、产物逐字节不变；--opt=thread_jump_blocks
# 单 pass、--opt=pipe 槽 #23 均走 opt_pass_thread_jump_blocks。
JUMP_STATS: list[int] = [0, 0, 0]


# C++ il_has_eh 的文本面：has_handlers / is_generator / eh_regions 非空。
# ir_func_has_handlers 已含 is_generator；eh.* 标记单独扫（zero-cost 保护区在
# C++ 里可能 has_handlers=0 而 eh_regions 非空，真实 handler_flag 交接时同理）。
def jump_has_eh(f: IRFunc) -> int:
    if ir_func_has_handlers(f) == 1:
        return 1
    if ir_func_is_generator(f) == 1:
        return 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            if op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
                return 1
            ii += 1
        bi += 1
    return 0


# C++ has_straight_line_loop：Branch 头块的两条出边之一若是「单块直线循环体」
# （body 尾 Jump 回头块、且 body 内除尾 Jump 外无终止指令）→ 整函数跳过线程化。
def jump_has_straight_line_loop(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    h: int = 0
    while h < nb:
        hb: list[IRInst] = f.blocks[h].insts
        if len(hb) == 0 or hb[len(hb) - 1].op != "branch":
            h += 1
            continue
        tg: list[int] = ir_inst_bb_targets(hb[len(hb) - 1])
        ci: int = 0
        while ci < len(tg):
            b: int = tg[ci]
            if b >= 0 and b < nb and b != h:
                bi: list[IRInst] = f.blocks[b].insts
                if (len(bi) > 0 and bi[len(bi) - 1].op == "jump" and
                        ir_parse_bb(bi[len(bi) - 1].args) == h):
                    straight: int = 1
                    k: int = 0
                    while k + 1 < len(bi):
                        if ir_op_in(IR_TERMINATORS, bi[k].op) == 1:
                            straight = 0
                            break
                        k += 1
                    if straight == 1:
                        return 1
            ci += 1
        h += 1
    return 0


# 块 b 是「单条 jump T」的纯中转块时返回 T，否则 -1（C++ single_jump）。
def jump_single_target(f: IRFunc, b: int) -> int:
    nb: int = len(f.blocks)
    if b < 0 or b >= nb:
        return -1
    insts: list[IRInst] = f.blocks[b].insts
    if len(insts) != 1 or insts[0].op != "jump":
        return -1
    t: int = ir_parse_bb(insts[0].args)
    if t < 0 or t >= nb or t == b:
        return -1
    return t


# 沿单 jump 链走到最终目标；遇环（nxt == 原目标 t）返回 t（保守不线程化）。
# 步数上限 nb（C++ 同口径；不经过 t 的环走满 nb 步后也返回 t）。
def jump_final_target(f: IRFunc, t: int) -> int:
    nb: int = len(f.blocks)
    cur: int = t
    steps: int = 0
    while steps < nb:
        nxt: int = jump_single_target(f, cur)
        if nxt < 0:
            return cur
        if nxt == t:
            return t
        cur = nxt
        steps += 1
    return t


# 单函数（C++ thread_jump_blocks 逐条对应）。返回 [edges, changed, skipped]。
def jump_thread_function(f: IRFunc) -> list[int]:
    if len(f.blocks) < 2:
        return [0, 0, 0]
    if jump_has_eh(f) == 1:
        return [0, 0, 1]
    if jump_has_straight_line_loop(f) == 1:
        return [0, 0, 1]
    nb: int = len(f.blocks)
    edges: int = 0
    changed: int = 0
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        if len(insts) == 0:
            bi += 1
            continue
        # 单 jump 块原样冻结（C++：块号/布局/对齐代理）。
        if len(insts) == 1 and insts[0].op == "jump":
            bi += 1
            continue
        last: IRInst = insts[len(insts) - 1]
        if last.op == "jump":
            t: int = ir_parse_bb(last.args)
            if jump_single_target(f, t) >= 0:
                nt: int = jump_final_target(f, t)
                if nt != t:
                    ir_inst_set(last, -1, 0, "jump", "bb" + str(nt))
                    edges += 1
                    changed = 1
        elif last.op == "branch":
            tg: list[int] = ir_inst_bb_targets(last)
            nt1: int = tg[0]
            nt2: int = tg[1]
            did: int = 0
            if jump_single_target(f, tg[0]) >= 0:
                x1: int = jump_final_target(f, tg[0])
                if x1 != tg[0]:
                    nt1 = x1
                    did = 1
                    edges += 1
            if jump_single_target(f, tg[1]) >= 0:
                x2: int = jump_final_target(f, tg[1])
                if x2 != tg[1]:
                    nt2 = x2
                    did = 1
                    edges += 1
            if did == 1:
                cond: int = last.uses[0]
                ir_inst_set(last, -1, 0, "branch",
                            "%" + str(cond) + ", bb" + str(nt1) +
                            ", bb" + str(nt2))
                changed = 1
        bi += 1
    return [edges, changed, 0]


# 模块级 pass 入口（ir_run_pass 的 "thread_jump_blocks" dispatch）。
def opt_pass_thread_jump_blocks(m: IRModule) -> list[int]:
    edges: int = 0
    skipped: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = jump_thread_function(m.funcs[fi])
        edges += r[0]
        if r[2] == 1:
            skipped += 1
        if r[1] == 1:
            changed_funcs += 1
        fi += 1
    JUMP_STATS[0] += edges
    JUMP_STATS[1] += skipped
    JUMP_STATS[2] += changed_funcs
    return [edges, 0, 0, changed_funcs]


# 文本级入口（plain Python 参考实现 / 单 pass harness 复用）。
def opt_jump_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_thread_jump_blocks(m)
    return ir_emit_text(m)


def opt_jump_report() -> str:
    return ("opt=thread_jump_blocks threaded_edges=" + str(JUMP_STATS[0]) +
            " skipped_funcs=" + str(JUMP_STATS[1]) +
            " changed_funcs=" + str(JUMP_STATS[2]))
