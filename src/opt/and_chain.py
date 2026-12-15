# ── R59 T-OPT：短路 and 链急切求值融合（C++ src/opt/and_chain.cpp 的 pa 移植；槽 #33）──
#
# C++ 原件：src/opt/and_chain.cpp 的 and_chain_function（R32 引入、R33 起默认开，
# PYADAMAS_AND_FUSE；R33 修「新分支真边仍指向已清空测试块」的语义 bug）。
#
# 变换：把 `if a == 0 and b == 0 and c == 0:` 的「比较 → 分支」链（每个比较都数据相关，
# 误预测率极高）改成：链上条件全部急切求值、OR 合并成一个值、只留一个分支：
#   head: ... %or = bin.or %x0, %x1; ... %acc = bin.or %or, %xk;
#         %c = cmp.eq %acc, 0; branch %c, body, else
#   测试块：指令搬进 head（按「搬一块 → 立刻发它的 OR」交错，让 load 紧邻消费的 Bin，
#   后端才能把装载折成内存操作数）；旧 cmp 若单次使用（只服务旧分支）不搬；
#   测试块清空后只留 `jump else`，随后 prune 删掉（无前驱）。
#
# 判据（全部满足才变换；任一条不满足保持原 CFG、产物逐字节不变）：
#   1. 头块以 Branch 结尾，条件 %c0 定义为 cmp.eq (x0, 0)，x0 是 int 类（int/bool）；
#   2. 真边指向的块 T1 是「测试块」：恰好 1 个前驱、除终止符外全部可提前求值、
#      终止符 Branch 条件为 cmp.eq (xi, 0)、假边与头块假边同一个块 F；链长 <= 6；
#   3. 沿真边走到第一个非测试块 = body，body 必须恰好 1 个前驱；
#   4. 被搬动指令的 dst 的全部使用点必须落在「链块自身 ∪ body」里；
#   5. 带异常 handler / 生成器的函数整段不做。
#
# 文本层口径：
#  1) 新 vreg 从 ir_func_vreg_count（C++ fn.vreg_ty.size() 口径；含 lower 交来的幽灵
#     vreg）分配；OR 结果类型 = vals[0] 的静态类型，新 cmp 类型 = 原分支条件类型。
#  2) 仅在同一次 ILV 克隆的整型零比较之间，允许提前执行已由入口守卫证明、
#     且 list_data_ptr 已转换为裸数据地址的读取。文本 IR 不携带证明，仍保守拒绝。
#  3) has_handlers 用 ir_func_has_handlers + eh.* 扫描；is_generator 用 rot_is_generator
#     （canonical 路径生成器 IR 本就不支持）。
#
# 拼接顺序（tools/selfhost_manifest.py opt 组）：opt_lptr.py 之后、opt_pipe.py 之前
# （复用 opt_bce.py 的 bce_vreg_tys、opt_fold.py 的 opt_inst_pure、opt_licm.py 的
#  licm_may_raise；C++ 相对顺序 list_data_ptr -> and_chain 由 PIPE 表保证）。

# 统计：[chains, moved_insts, 0, changed_funcs]（opt_pipe 只消费最后一元素）。

# C++ inst_speculatable 的 op 白名单前缀（ConstInt/ConstFloat/ConstNone/ConstBig/
# ConstStr/FuncAddr/FuncCode/Mov/LoadSlot/Un/Cmp/Bin/Convert；且还要过 pure + 不抛）。
AND_SPEC_LITERAL: list[str] = ["const.int", "const.float", "const.none", "const.big",
                               "const.str", "func.addr", "func.code", "mov", "load.slot"]

# C++ try_match 的链长上限（depth < 6）与 and_chain_function 的轮数上限。
AND_MAX_DEPTH: int = 6
AND_MAX_ROUNDS: int = 64

class AndMatch:
    def __init__(self) -> None:
        self.head: int = -1
        self.body: int = -1
        self.otherwise: int = -1
        self.tests: list[int] = []
        self.values: list[int] = []
        self.cond_ty: str = ""


def and_new_inst(op: str, dst: int, args: str, typ: str, line: int) -> IRInst:
    e: IRInst = IRInst()
    ir_inst_set(e, dst, 0, op, args)
    e.typ = typ
    e.line = line
    return e


# 函数是否含 EH 标记（C++ and_chain 的 EhBegin/EhEnd/EhLandingPad 扫描）。
def and_has_eh(f: IRFunc) -> int:
    return inl_has_eh(f)


# C++ collect_defs：全函数 vreg -> 定义指令（unordered_map 覆盖写 = 遍历序最后一个）。
# 返回 [def_blk, def_pos]（-1 = 无定义）。
def and_collect_defs(f: IRFunc, nv: int) -> list[list[int]]:
    db: list[int] = ir_minus_list(nv)
    dp: list[int] = ir_minus_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            d: int = insts[ii].dst
            if d >= 0 and d < nv:
                db[d] = bi
                dp[d] = ii
            ii += 1
        bi += 1
    return [db, dp]


# C++ build_pred_counts：只数**显式** jump/branch 出边（fallthrough 不计、空块不计）。
def and_build_npred(f: IRFunc) -> list[int]:
    nb: int = len(f.blocks)
    npred: list[int] = ir_zero_list(nb)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        if len(insts) > 0:
            last: IRInst = insts[len(insts) - 1]
            if last.op == "jump":
                t: int = ir_parse_bb(last.args)
                if t >= 0 and t < nb:
                    npred[t] += 1
            elif last.op == "branch":
                tg: list[int] = ir_inst_bb_targets(last)
                if tg[0] >= 0 and tg[0] < nb:
                    npred[tg[0]] += 1
                if tg[1] >= 0 and tg[1] < nb:
                    npred[tg[1]] += 1
        bi += 1
    return npred


# vreg 使用次数（C++ uses map；算 a/b/c/args —— 文本口径 = 全部 uses）。
def and_build_uses(f: IRFunc, nv: int) -> list[int]:
    uses: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            us: list[int] = insts[ii].uses
            q: int = 0
            while q < len(us):
                u: int = us[q]
                if u >= 0 and u < nv:
                    uses[u] += 1
                q += 1
            ii += 1
        bi += 1
    return uses


# 取 vreg 的最后一次定义指令（C++ defs.find；无定义返回空指令）。
def and_def_at(f: IRFunc, db: list[int], dp: list[int], v: int) -> IRInst:
    e: IRInst = IRInst()
    if v < 0 or v >= len(db):
        return e
    b: int = db[v]
    p: int = dp[v]
    if b < 0 or b >= len(f.blocks):
        return e
    if p < 0 or p >= len(f.blocks[b].insts):
        return e
    return f.blocks[b].insts[p]


# v 是否单定义且定义为 const.int 0（C++ eq_zero_value 里的 is_zero lambda）。
def and_is_const_zero(f: IRFunc, v: int, db: list[int], dp: list[int]) -> int:
    d: IRInst = and_def_at(f, db, dp, v)
    if d.op != "const.int":
        return 0
    if ir_parse_int_text(d.args, "and_chain const.int") != 0:
        return 0
    return 1


# cmp.eq (x, 0) 里的 x；不是该形态（或 x 不是 int 类）返回 -1。
# C++：x 的类型非 None/Optional 且 ir_is_int_like（null/int/bool）；文本口径空串 = null。
def and_cond_zero(f: IRFunc, cond: int, db: list[int], dp: list[int],
                  vt: list[str]) -> int:
    c: IRInst = and_def_at(f, db, dp, cond)
    if c.op != "cmp.eq" or len(c.uses) != 2:
        return -1
    x: int = -1
    if and_is_const_zero(f, c.uses[1], db, dp) == 1:
        x = c.uses[0]
    elif and_is_const_zero(f, c.uses[0], db, dp) == 1:
        x = c.uses[1]
    if x < 0 or x >= len(vt):
        return -1
    t: str = vt[x]
    if t == "None":
        return -1
    if ir_find_sub(t, " | ") >= 0:
        return -1
    if t != "" and t != "int" and t != "bool":
        return -1
    return x


# C++ inst_speculatable：白名单 op + inst_is_pure + !opt_may_raise。
# Unchecked alone is insufficient: it may rely on a short-circuit edge.
def and_speculatable(ins: IRInst, vt: list[str], group: int) -> int:
    op: str = ins.op
    if op == "index.get.unchecked":
        if group <= 0 or ins.guarded_index != group or ins.typ != "int" or len(ins.uses) != 2:
            return 0
        base: int = ins.uses[0]
        return 1 if 0 <= base and base < len(vt) and vt[base] == "int" else 0
    ok: int = 0
    if ir_op_in(AND_SPEC_LITERAL, op) == 1:
        ok = 1
    elif op[0:4] == "bin." or op[0:3] == "un." or op[0:4] == "cmp.":
        ok = 1
    elif op == "convert":
        ok = 1
    if ok == 0:
        return 0
    if opt_inst_pure(ins) == 0:
        return 0
    if licm_may_raise(ins, vt) == 1:
        return 0
    return 1


# C++ try_match：成功返回 1 并写 AND_CH/AND_COND_TY。
def and_try_match(chain: AndMatch, f: IRFunc, bi: int, db: list[int], dp: list[int],
                  npred: list[int], vt: list[str]) -> int:
    nb: int = len(f.blocks)
    hb: IRBlock = f.blocks[bi]
    if len(hb.insts) < 2:
        return 0
    t0: IRInst = hb.insts[len(hb.insts) - 1]
    if t0.op != "branch" or len(t0.uses) < 1:
        return 0
    v0: int = and_cond_zero(f, t0.uses[0], db, dp, vt)
    if v0 < 0:
        return 0
    tg: list[int] = ir_inst_bb_targets(t0)
    els: int = tg[1]
    t: int = tg[0]
    if els < 0 or t < 0 or t >= nb or els >= nb or t == els:
        return 0
    # 原分支条件（新 cmp）的类型：C++ 取 cond 定义的 ty，缺则 fn.vreg_ty[cond]。
    src: IRInst = and_def_at(f, db, dp, v0)
    group: int = 0
    if (src.op == "index.get.unchecked" and src.typ == "int" and len(src.uses) == 2 and
            0 <= src.uses[0] and src.uses[0] < len(vt) and vt[src.uses[0]] == "int" and db[v0] == bi):
        group = src.guarded_index
    cd: IRInst = and_def_at(f, db, dp, t0.uses[0])
    cond_ty: str = cd.typ
    if cond_ty == "":
        if t0.uses[0] >= 0 and t0.uses[0] < len(vt):
            cond_ty = vt[t0.uses[0]]
    tests: list[int] = []
    vals: list[int] = [v0]
    seen: list[int] = ir_zero_list(nb)
    seen[bi] = 1
    depth: int = 0
    while depth < AND_MAX_DEPTH:
        if t < 0 or t >= nb:
            return 0
        if seen[t] == 1:
            return 0
        seen[t] = 1
        tb: IRBlock = f.blocks[t]
        if npred[t] != 1:
            break
        if len(tb.insts) < 2:
            break
        term: IRInst = tb.insts[len(tb.insts) - 1]
        if term.op != "branch" or len(term.uses) < 1:
            break
        tg2: list[int] = ir_inst_bb_targets(term)
        if tg2[1] != els:
            break
        cv: int = and_cond_zero(f, term.uses[0], db, dp, vt)
        if cv < 0:
            break
        spec_ok: int = 1
        i: int = 0
        while i + 1 < len(tb.insts):
            if and_speculatable(tb.insts[i], vt, group) == 0:
                spec_ok = 0
                break
            i += 1
        if spec_ok == 0:
            break
        tests.append(t)
        vals.append(cv)
        nt: int = tg2[0]
        if nt < 0 or nt >= nb or nt == els:
            return 0
        t = nt
        depth += 1
    if len(tests) == 0:
        return 0
    body: int = t
    if body == els:
        return 0
    if npred[body] != 1:
        return 0
    chain.head = bi
    chain.body = body
    chain.otherwise = els
    chain.tests = tests
    chain.values = vals
    chain.cond_ty = cond_ty
    return 1


# C++ moved_uses_ok：被搬动 dst 的全部使用点必须落在「链块自身 ∪ body」（否则头块
# 不保证支配使用点）。
def and_moved_uses_ok(chain: AndMatch, f: IRFunc, nv: int) -> int:
    nb: int = len(f.blocks)
    moved: list[int] = ir_zero_list(nv)
    ntest: int = len(chain.tests)
    k: int = 0
    while k < ntest:
        tb: IRBlock = f.blocks[chain.tests[k]]
        i: int = 0
        while i + 1 < len(tb.insts):
            d: int = tb.insts[i].dst
            if d >= 0 and d < nv:
                moved[d] = 1
            i += 1
        k += 1
    allowed: list[int] = ir_zero_list(nb)
    allowed[chain.body] = 1
    k = 0
    while k < ntest:
        allowed[chain.tests[k]] = 1
        k += 1
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            us: list[int] = insts[ii].uses
            q: int = 0
            while q < len(us):
                u: int = us[q]
                if u >= 0 and u < nv and moved[u] == 1 and allowed[bi] == 0:
                    return 0
                q += 1
            ii += 1
        bi += 1
    return 1


# C++ apply_chain：搬测试块指令 + OR 交错 → 单分支。返回 [moved_insts, n_or]。
def and_apply(chain: AndMatch, f: IRFunc, vt: list[str], uses: list[int]) -> list[int]:
    head: int = chain.head
    body: int = chain.body
    els: int = chain.otherwise
    ntest: int = len(chain.tests)
    nv: list[int] = [ir_func_vreg_count(f)]
    # 1) 各测试块：搬可提前求值的指令（旧 cmp 单次使用则不搬），清空后留 jump else。
    moved: list[list[IRInst]] = []
    k: int = 0
    while k < ntest:
        tb: IRBlock = f.blocks[chain.tests[k]]
        tc: int = tb.insts[len(tb.insts) - 1].uses[0]
        one_moved: list[IRInst] = []
        i: int = 0
        while i + 1 < len(tb.insts):
            ins: IRInst = tb.insts[i]
            skip: int = 0
            if ins.dst == tc and ins.op[0:4] == "cmp." and tc >= 0 and tc < len(uses):
                if uses[tc] == 1:
                    skip = 1
            if skip == 0:
                one_moved.append(ir_inst_clone(ins))
            i += 1
        term_line: int = tb.insts[len(tb.insts) - 1].line
        while len(tb.insts) > 0:
            tb.insts.pop()
        tb.insts.append(and_new_inst("jump", -1, "bb" + str(els), "", term_line))
        moved.append(one_moved)
        k += 1
    # 2) 头块：弹出旧 Branch，搬指令 + 交错发 OR。
    hb: IRBlock = f.blocks[head]
    term: IRInst = hb.insts.pop()
    vals0: int = chain.values[0]
    it: str = ""
    if vals0 >= 0 and vals0 < len(vt):
        it = vt[vals0]
    acc: int = vals0
    nmoved: int = 0
    k = 0
    while k < ntest:
        q: int = 0
        while q < len(moved[k]):
            hb.insts.append(moved[k][q])
            nmoved += 1
            q += 1
        nvv: int = nv[0]
        nv[0] = nvv + 1
        hb.insts.append(and_new_inst("bin.or", nvv,
                                     "%" + str(acc) + ", %" + str(chain.values[1 + k]),
                                     it, 0))
        acc = nvv
        k += 1
    # 零常量：复用头块里已有的 const.int 0（含刚搬进来的），否则新建（类型 int）。
    zero: int = -1
    i = 0
    while i < len(hb.insts):
        ins: IRInst = hb.insts[i]
        if ins.op == "const.int" and ins.dst >= 0:
            if ir_parse_int_text(ins.args, "and_chain const.int") == 0:
                zero = ins.dst
                break
        i += 1
    if zero < 0:
        zero = nv[0]
        nv[0] = zero + 1
        hb.insts.append(and_new_inst("const.int", zero, "0", "int", 0))
    cv: int = nv[0]
    nv[0] = cv + 1
    hb.insts.append(and_new_inst("cmp.eq", cv,
                                 "%" + str(acc) + ", %" + str(zero),
                                 chain.cond_ty, 0))
    # R33 修正（必须保留）：合并后的唯一分支真边直接指向 body（不是已清空的测试块）。
    ir_inst_set(term, -1, 0, "branch",
                "%" + str(cv) + ", bb" + str(body) + ", bb" + str(els))
    hb.insts.append(term)
    return [nmoved, ntest]


# C++ prune_blocks：删入口不可达块（只沿最后一条 jump/branch 显式边；空块无后继）。
def and_prune(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    reach: list[int] = ir_zero_list(nb)
    if nb == 0:
        return 0
    reach[0] = 1
    work: list[int] = [0]
    while len(work) > 0:
        bi: int = work.pop()
        insts: list[IRInst] = f.blocks[bi].insts
        if len(insts) == 0:
            continue
        tg: list[int] = ir_inst_bb_targets(insts[len(insts) - 1])
        q: int = 0
        while q < len(tg):
            t: int = tg[q]
            if t >= 0 and t < nb and reach[t] == 0:
                reach[t] = 1
                work.append(t)
            q += 1
    all_reach: int = 1
    bi = 0
    while bi < nb:
        if reach[bi] == 0:
            all_reach = 0
            break
        bi += 1
    if all_reach == 1:
        return 0
    remap: list[int] = ir_minus_list(nb)
    kept: list[IRBlock] = []
    bi = 0
    while bi < nb:
        if reach[bi] == 1:
            remap[bi] = len(kept)
            kept.append(f.blocks[bi])
        bi += 1
    f.blocks = kept
    bi = 0
    while bi < len(f.blocks):
        f.blocks[bi].number = bi
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "jump":
                t = ir_parse_bb(ins.args)
                if t >= 0 and t < nb:
                    ir_inst_set(ins, -1, 0, "jump", "bb" + str(remap[t]))
            elif ins.op == "branch":
                tg = ir_inst_bb_targets(ins)
                if len(tg) == 2 and len(ins.uses) >= 1:
                    nt1: int = tg[0]
                    nt2: int = tg[1]
                    if nt1 >= 0 and nt1 < nb:
                        nt1 = remap[nt1]
                    if nt2 >= 0 and nt2 < nb:
                        nt2 = remap[nt2]
                    ir_inst_set(ins, -1, 0, "branch",
                                "%" + str(ins.uses[0]) + ", bb" + str(nt1) +
                                ", bb" + str(nt2))
            ii += 1
        bi += 1
    return 1


# 单函数（C++ and_chain_function 逐条对应）。返回 [chains, moved, 0, changed]。
def and_function(f: IRFunc) -> list[int]:
    if len(f.blocks) < 3:
        return [0, 0, 0, 0]
    if ir_func_vreg_count(f) == 0:
        return [0, 0, 0, 0]
    if ir_func_has_handlers(f) == 1:
        return [0, 0, 0, 0]
    if rot_is_generator(f) == 1:
        return [0, 0, 0, 0]
    if and_has_eh(f) == 1:
        return [0, 0, 0, 0]
    chains: int = 0
    movedn: int = 0
    changed: int = 0
    chain: AndMatch = AndMatch()
    rnd: int = 0
    while rnd < AND_MAX_ROUNDS:
        nv: int = ir_func_vreg_count(f)
        vt: list[str] = bce_vreg_tys(f)
        defs: list[list[int]] = and_collect_defs(f, nv)
        npred: list[int] = and_build_npred(f)
        uses: list[int] = and_build_uses(f, nv)
        did: int = 0
        bi: int = 0
        while bi < len(f.blocks):
            if and_try_match(chain, f, bi, defs[0], defs[1], npred, vt) == 1:
                if and_moved_uses_ok(chain, f, nv) == 1:
                    r: list[int] = and_apply(chain, f, vt, uses)
                    chains += 1
                    movedn += r[0]
                    did = 1
                    break
            bi += 1
        if did == 0:
            break
        and_prune(f)
        changed = 1
        rnd += 1
    return [chains, movedn, 0, changed]


# 模块级 pass 入口（ir_run_pass 的 "and_chain" dispatch）。
def opt_pass_and_chain(m: IRModule) -> list[int]:
    chains: int = 0
    moved: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = and_function(m.funcs[fi])
        chains += r[0]
        moved += r[1]
        if r[3] == 1:
            changed_funcs += 1
        fi += 1
    m.stats.and_chain[0] += chains
    m.stats.and_chain[1] += moved
    m.stats.and_chain[3] += changed_funcs
    return [chains, moved, 0, changed_funcs]


# 文本级入口（plain Python 参考实现 / 单 pass harness 复用）。
def opt_and_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_and_chain(m)
    return ir_emit_text(m)


def opt_and_report(stats: OptStats) -> str:
    return ("opt=and_chain chains=" + str(stats.and_chain[0]) +
            " moved_insts=" + str(stats.and_chain[1]) +
            " changed_funcs=" + str(stats.and_chain[3]))
