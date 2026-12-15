# ── R59 M2 #17：循环内不变量检查型下标版本化（C++ src/opt/loop.cpp 移植）──
#
# 移植来源：C++ `src/opt/loop.cpp` 的 `version_bounds_loop` / `version_bounds_function`
# （opt/opt.cpp PASS 槽 #17，**默认开、无条件执行**，位于 ifconv#2 之后、rotate_loops#1
# 之前）：循环里 base 与 idx 都是循环不变量、且循环内没有调用/没有下标写的
# `index.get`，在循环入口检一次 0 <= idx < len(base)；通过则走一份「预取元素 +
# unchecked 下标」的克隆循环体，不通过走原检查循环（越界照常在第一次执行的迭代里抛）。
#
# C++ 语义（逐条对应，差异只允许出现在语言层：pa 无 unordered_set/引用/range-for，
# 用定长 list 原地改）：
#   ① 循环体内出现 Call/CallExtern/CallDirect/VCall/VCallStatic/SuperVCall 或非纯标量
#      call.rt、或任何检查型 index.set ⇒ 整循环放弃；
#   ② base、idx 必须「单定义（或无定义）+ 定义块不在循环体内 + 定义块支配头块」；
#      base 静态类型 List/Tuple，idx 静态类型 Bool/Int/Float；候选 index.get 的 dst
#      不在循环外使用；
#   ③ 至少一个循环外前驱（守卫插在这些边上）；
#   ④ 新块**追加到块表尾部**（guard=nb、fast_entry=nb+1、克隆体=nb+2 起，块号不改写），
#      克隆体 vreg 全部重映射、块目标按 block_map 重定向；
#   ⑤ 每个候选：先分配 elem vreg（fast_entry 的预取结果）→ 再按 body 块序给所有
#      非候选 def 分配克隆 vreg（vmap）→ 再按候选序发 len/const/ge/lt/hit(/both)；
#      **分配顺序必须与 C++ 完全一致**（vreg 号会出现在 IR 文本里，M2 逐字节）。
#   ⑥ 函数级驱动：最多 8 轮，每轮重建 CFG/支配/自然循环体，按块号升序尝试未试过的
#      循环头，成功一次就重来（done 集合跨轮保留，失败的头也不再重试）。
#
# 与 C++ 的已知文本口径差（对 M2 IR 逐字节无影响，asm 级 parity 另议）：
#   * C++ 在本 pass 末尾把原循环体块标 Block::cold（回退冷路径，影响 regalloc 权重
#     /布局）；IR dump 不打印 cold，canonical IR 文本也没有该字段 ⇒ pa 侧不建模。
#     后续 #24/#25 的 cold 跳过判据因此无法复现；但 #17 只版本化「体内无调用」的
#     循环，#24（ILV）要求体内有 shape_inert 直接调用 ⇒ 不可能命中 #17 的循环；
#     #25 的 dual_iv/shift 变体（检查 hb.cold）pa 尚未移植 ⇒ 当前无实际影响。
#   * fn.has_handlers / fn.is_generator 用 ir_func_has_handlers / rot_is_generator 的
#     文本口径（与 opt_rotate/opt_rc 同源；lower 交接存在时 has_handlers 用真实值）。
#   * vreg 编号起点 = ir_func_vreg_count(f)（max(文本最大号+1, lower 交接的
#     vreg_ty.size())）；若前面某 pass 留下**尾部幽灵 vreg**，pa 会少算（pa 全线
#     已知口径，非本 pass 特有）。
#
# 拼接顺序（tools/selfhost_manifest.py 的 opt 组）：依赖 opt_bce.py 的
# bce_dom/bce_vreg_tys/bce_ty_list_or_tuple/bce_rt_name/BCE_RT_PURE（同一张 C++
# 语义表，BCE 已移植）与 opt_ilv.py 的 ilv_inst/ilv_remap_text；实际调用发生在
# 整模块加载后，故组内位置只需在 opt_pipe.py 之前（当前放 opt_rotate.py 之后，
# 与 C++ 槽序 #17 < #18 一致）。注册 = ir_model.IR_PASS_ORDER 的 "vbounds" +
# ir_run_pass 分派 + opt_pipe.PIPE_PA 槽 #17。
#
# 待 oracle 验证（本文件只做静态自检，未跑 canonical/M2）：
#   1) M2（pa --opt=pipe vs stage0 ir -O2）逐字节在「#17 命中」用例上的增量；
#   2) 嵌套循环多轮版本化（clone 体里的内层循环在后续轮再次版本化）的块号/vreg
#      编号是否与 C++ 逐字节；
#   3) 候选 idx 为 float/bool 的稀有形态（C++ 的 numeric_ty 含 Float/Bool，守卫
#      cmp 的 int 零/len 与 float idx 混型，需确认后端口径一致）。

# 统计：[loops, checks, changed_funcs]（pa 无 global 语句，靠 list 原地改；与
# opt_bce/opt_ilv 的 STATS 同约定）。opt_pass_vbounds 每调用一次累加一次。

# 循环体内出现即整循环放弃的调用指令（C++ 的 Call/CallExtern/CallDirect/VCall/
# VCallStatic/SuperVCall；canonical IR 只发射前三类对等形态，其余为防御性保留）。
VB_CALL_OPS: list[str] = ["call", "call.direct", "vcall", "vcall.static", "call.extern",
                          "vcall.static", "super.vcall"]

# 终止指令（C++ loopcfg::is_terminator 逐条对应：jump/branch/return + gen.*）。
# **不含 noreturn CallRt** —— 与 opt_bce.bce_terminator 的差别是刻意的：本 pass 的
# CFG/「循环外前驱」判据必须与 C++ loopcfg::build_cfg 逐字节同口径。
VB_TERMINATORS: list[str] = ["jump", "branch", "return", "gen.yield",
                             "gen.await", "gen.rethrow", "gen.done"]


def vb_terminator(op: str) -> int:
    return ir_op_in(VB_TERMINATORS, op)


def vb_int_in(tab: list[int], v: int) -> int:
    i: int = 0
    while i < len(tab):
        if tab[i] == v:
            return 1
        i += 1
    return 0


# idx 静态数值类型（C++ numeric_ty：TyKind::Bool | Int | Float，**不含**定宽整数）。
def vb_numeric_ty(t: str) -> int:
    if t == "int" or t == "bool" or t == "float":
        return 1
    return 0


# 新 vreg 的类型注解：C++ alloc_v(t) 对空 TypePtr 用 t_unknown()（type_name = "unknown"）。
def vb_ty_or_unknown(t: str) -> str:
    if t == "":
        return "unknown"
    return t


# vreg 分配器（C++ alloc_v 的 pa 面：只需要编号；类型由新指令的注解携带）。
class VbEmit:
    nv_cur: int

    def __init__(self, nv: int) -> None:
        self.nv_cur = nv

    def alloc(self) -> int:
        v: int = self.nv_cur
        self.nv_cur = v + 1
        return v


# CFG（C++ loopcfg::build_cfg 逐条对应；空块 = fallthrough；jump/branch 用目标；
# 终止块无后继；其余非终止指令 fallthrough）。返回 (succ, pred, reach)。
def vb_cfg(f: IRFunc) -> tuple[list[list[int]], list[list[int]], list[int]]:
    nb: int = len(f.blocks)
    succ: list[list[int]] = []
    pred: list[list[int]] = []
    b: int = 0
    while b < nb:
        succ.append([])
        pred.append([])
        b += 1
    b = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 < nb:
                succ[b].append(b + 1)
        else:
            last: IRInst = insts[len(insts) - 1]
            tg: list[int] = ir_inst_bb_targets(last)
            k: int = 0
            while k < len(tg):
                if tg[k] >= 0 and tg[k] < nb:
                    succ[b].append(tg[k])
                k += 1
            if len(tg) == 0 and vb_terminator(last.op) == 0 and b + 1 < nb:
                succ[b].append(b + 1)
        b += 1
    b = 0
    while b < nb:
        k: int = 0
        while k < len(succ[b]):
            pred[succ[b][k]].append(b)
            k += 1
        b += 1
    reach: list[int] = ir_zero_list(nb)
    if nb > 0:
        reach[0] = 1
        work: list[int] = [0]
        while len(work) > 0:
            x: int = work.pop()
            k = 0
            while k < len(succ[x]):
                t: int = succ[x][k]
                if reach[t] == 0:
                    reach[t] = 1
                    work.append(t)
                k += 1
    return (succ, pred, reach)


# 循环体安全性（C++ version_bounds_loop 的调用/存储扫描）：体内出现用户调用/间接
# 调用/非纯标量 call.rt/检查型 index.set ⇒ 整循环放弃（保守方向 = 少改）。
# 纯标量 rt 白名单直接复用 opt_bce.BCE_RT_PURE（与 C++ rtfn_is_pure_scalar 同一张表）。
def vb_body_safe(f: IRFunc, body_sorted: list[int]) -> int:
    i: int = 0
    while i < len(body_sorted):
        insts: list[IRInst] = f.blocks[body_sorted[i]].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            op: str = ins.op
            if ir_op_in(VB_CALL_OPS, op) == 1:
                return 0
            if op == "call.rt":
                if ir_op_in(BCE_RT_PURE, bce_rt_name(ins)) == 0:
                    return 0
            elif op == "index.set":
                # C++ 只拒绝检查型 IndexStore；unchecked 版本在 #17 视角不存在
                # （本 pass 在 ILV/BCE 之前，clone 里只产生 index.get.unchecked）。
                return 0
            k += 1
        i += 1
    return 1


# 循环不变量（C++ invariant lambda）：无定义 = 形参类值 ⇒ 不变量；多定义拒绝；
# 定义块必须在循环外且支配头块 h。dom[blk][d] = 1 ⇔ d 支配 blk（bce_dom 口径）。
def vb_invariant(r: int, nv: int, multi: list[int], def_block: list[int],
                 in_loop: list[int], dom: list[list[int]], h: int) -> int:
    if r < 0:
        return 0
    if r < nv and multi[r] == 1:
        return 0
    db: int = -1
    if r < nv:
        db = def_block[r]
    if db < 0:
        return 1
    if in_loop[db] == 1:
        return 0
    return dom[h][db]


# 单循环版本化（C++ version_bounds_loop 逐条移植）。返回 [ok, n_cands]。
# ok=0 时未改动函数（fail-closed）。
def vb_loop(f: IRFunc, h: int, in_loop: list[int],
            dom: list[list[int]]) -> list[int]:
    fail: list[int] = [0, 0]
    nb: int = len(f.blocks)
    body_sorted: list[int] = []
    b: int = 0
    while b < nb:
        if in_loop[b] == 1:
            body_sorted.append(b)
        b += 1
    # ① 体内调用/下标写门禁。
    if vb_body_safe(f, body_sorted) == 0:
        return fail
    # ② 定义/多定义/循环外使用（C++ 定长数组；pa 的 vreg 号覆盖范围内不会 grow）。
    nv: int = ir_func_vreg_count(f)
    def_block: list[int] = ir_minus_list(nv)
    multi: list[int] = ir_zero_list(nv)
    used_out: list[int] = ir_zero_list(nv)
    b = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        k: int = 0
        while k < len(insts):
            ins: IRInst = insts[k]
            if in_loop[b] == 0:
                u: int = 0
                while u < len(ins.uses):
                    r: int = ins.uses[u]
                    if r >= 0 and r < nv:
                        used_out[r] = 1
                    u += 1
            if ins.dst >= 0 and ins.dst < nv:
                if def_block[ins.dst] < 0:
                    def_block[ins.dst] = b
                else:
                    multi[ins.dst] = 1
            k += 1
        b += 1
    # ③ 候选：循环体内 index.get，base/idx 不变量、dst 不在循环外使用、类型合法。
    vt: list[str] = bce_vreg_tys(f)
    c_dst: list[int] = []
    c_base: list[int] = []
    c_idx: list[int] = []
    c_ty: list[str] = []
    b = 0
    while b < len(body_sorted):
        insts = f.blocks[body_sorted[b]].insts
        k = 0
        while k < len(insts):
            ins = insts[k]
            if ins.op == "index.get" and ins.dst >= 0:
                ok: int = 1
                if ins.dst < nv and used_out[ins.dst] == 1:
                    ok = 0
                base: int = -1
                idx: int = -1
                if ok == 1 and len(ins.uses) >= 2:
                    base = ins.uses[0]
                    idx = ins.uses[1]
                    if vb_invariant(base, nv, multi, def_block, in_loop, dom, h) == 0:
                        ok = 0
                    elif vb_invariant(idx, nv, multi, def_block, in_loop, dom, h) == 0:
                        ok = 0
                else:
                    ok = 0
                if ok == 1:
                    bt: str = ""
                    it: str = ""
                    if base >= 0 and base < nv:
                        bt = vt[base]
                    if idx >= 0 and idx < nv:
                        it = vt[idx]
                    if bce_ty_list_or_tuple(bt) == 0:
                        ok = 0
                    elif vb_numeric_ty(it) == 0:
                        ok = 0
                if ok == 1:
                    c_dst.append(ins.dst)
                    c_base.append(base)
                    c_idx.append(idx)
                    c_ty.append(ins.typ)
            k += 1
        b += 1
    if len(c_dst) == 0:
        return fail
    # ④ 循环外前驱（守卫插在这些边上；没有就没法保证「进入循环必过守卫」）。
    outside: list[int] = []
    b = 0
    while b < nb:
        if in_loop[b] == 0:
            insts = f.blocks[b].insts
            to_h: int = 0
            if len(insts) > 0:
                last: IRInst = insts[len(insts) - 1]
                tg: list[int] = ir_inst_bb_targets(last)
                if last.op == "jump":
                    if len(tg) >= 1 and tg[0] == h:
                        to_h = 1
                elif last.op == "branch":
                    if len(tg) >= 1 and tg[0] == h:
                        to_h = 1
                    if len(tg) >= 2 and tg[1] == h:
                        to_h = 1
                elif vb_terminator(last.op) == 0 and b + 1 == h:
                    to_h = 1
            elif b + 1 == h:
                to_h = 1
            if to_h == 1:
                outside.append(b)
        b += 1
    if len(outside) == 0:
        return fail
    # ⑤ 新块编号：追加到块表尾部，原块号不变（C++ push_back 口径）。
    guard_idx: int = nb
    entry_idx: int = nb + 1
    clone_base: int = nb + 2
    block_map: list[int] = ir_minus_list(nb)
    k = 0
    while k < len(body_sorted):
        block_map[body_sorted[k]] = clone_base + k
        k += 1
    # ⑥ 分配：先 elem（每候选一个），再 vmap（body 块序、逐指令），再守卫。
    em: VbEmit = VbEmit(nv)
    elems: list[int] = []
    redirect: list[int] = ir_minus_list(nv)
    i: int = 0
    while i < len(c_dst):
        e: int = em.alloc()
        elems.append(e)
        redirect[c_dst[i]] = e
        i += 1
    # 长度 = 此刻 C++ fn.vreg_ty.size() = nv + 候选数（vmap 之后不扩）。
    vmap: list[int] = ir_minus_list(em.nv_cur)
    nvmap: int = len(vmap)
    # C++ remap_v 先查 redirect（候选 dst -> 预取 elem）再查 vmap；候选 dst 不会进
    # vmap（vmap 分配循环跳过 cand_dsts），所以把 redirect 并进 vmap 即可等价。
    i = 0
    while i < len(c_dst):
        if c_dst[i] >= 0 and c_dst[i] < nvmap:
            vmap[c_dst[i]] = elems[i]
        i += 1
    b = 0
    while b < len(body_sorted):
        insts = f.blocks[body_sorted[b]].insts
        k = 0
        while k < len(insts):
            ins = insts[k]
            if ins.dst >= 0 and ins.dst < nvmap:
                if vb_int_in(c_dst, ins.dst) == 0:
                    vmap[ins.dst] = em.alloc()
            k += 1
        b += 1
    # ⑦ 守卫块：逐候选 len / const 0 / ge / lt / hit（多候选再 and 进 ok）。
    guard: list[IRInst] = []
    okv: int = -1
    i = 0
    while i < len(c_dst):
        ln: int = em.alloc()
        guard.append(ilv_inst("len", ln, "%" + str(c_base[i]), "int"))
        zero: int = em.alloc()
        guard.append(ilv_inst("const.int", zero, "0", "int"))
        ge: int = em.alloc()
        guard.append(ilv_inst("cmp.ge", ge,
                              "%" + str(c_idx[i]) + ", %" + str(zero), "bool"))
        lt: int = em.alloc()
        guard.append(ilv_inst("cmp.lt", lt,
                              "%" + str(c_idx[i]) + ", %" + str(ln), "bool"))
        hit: int = em.alloc()
        guard.append(ilv_inst("bin.and", hit,
                              "%" + str(ge) + ", %" + str(lt), "int"))
        if okv < 0:
            okv = hit
        else:
            both: int = em.alloc()
            guard.append(ilv_inst("bin.and", both,
                                  "%" + str(okv) + ", %" + str(hit), "int"))
            okv = both
        i += 1
    guard.append(ilv_inst("branch", -1,
                          "%" + str(okv) + ", bb" + str(entry_idx) +
                          ", bb" + str(h), ""))
    # ⑧ fast_entry：预取所有候选元素，再进克隆循环头。
    entry: list[IRInst] = []
    i = 0
    while i < len(c_dst):
        entry.append(ilv_inst("index.get.unchecked", elems[i],
                              "%" + str(c_base[i]) + "[%" + str(c_idx[i]) + "]",
                              vb_ty_or_unknown(c_ty[i])))
        i += 1
    entry.append(ilv_inst("jump", -1, "bb" + str(block_map[h]), ""))
    # ⑨ 克隆循环体：候选 index.get 整条删除（值由预取 elem 提供），其余纯复制 +
    #    vreg 重映射（redirect 优先、vmap 其次）+ 块目标 block_map 重定向；
    #    typ/dash/line 原样保留（C++ Inst 拷贝语义，dump 的 @line 要逐字节相同）。
    clones: list[IRBlock] = []
    b = 0
    while b < len(body_sorted):
        bb: int = body_sorted[b]
        src_insts: list[IRInst] = f.blocks[bb].insts
        cinsts: list[IRInst] = []
        k = 0
        while k < len(src_insts):
            src: IRInst = src_insts[k]
            if src.op == "index.get" and src.dst >= 0:
                if vb_int_in(c_dst, src.dst) == 1:
                    k += 1
                    continue
            op: str = src.op
            args: str = ilv_remap_text(src.args, vmap, nvmap)
            if op == "jump":
                tg: list[int] = ir_inst_bb_targets(src)
                t: int = -1
                if len(tg) >= 1:
                    t = tg[0]
                    if t >= 0 and t < nb and block_map[t] >= 0:
                        t = block_map[t]
                args = "bb" + str(t)
            elif op == "branch":
                cond: int = -1
                if len(src.uses) >= 1:
                    cond = src.uses[0]
                    if cond >= 0 and cond < nvmap and vmap[cond] >= 0:
                        cond = vmap[cond]
                tg = ir_inst_bb_targets(src)
                t1: int = -1
                t2: int = -1
                if len(tg) >= 2:
                    t1 = tg[0]
                    t2 = tg[1]
                    if t1 >= 0 and t1 < nb and block_map[t1] >= 0:
                        t1 = block_map[t1]
                    if t2 >= 0 and t2 < nb and block_map[t2] >= 0:
                        t2 = block_map[t2]
                args = "%" + str(cond) + ", bb" + str(t1) + ", bb" + str(t2)
            ndst: int = src.dst
            if ndst >= 0 and ndst < nvmap and vmap[ndst] >= 0:
                ndst = vmap[ndst]
            out: IRInst = ilv_inst(op, ndst, args, src.typ)
            out.dash = src.dash
            out.line = src.line
            cinsts.append(out)
            k += 1
        clones.append(IRBlock(0, "ver." + f.blocks[bb].name, cinsts))
        b += 1
    # ⑩ 循环外前驱改指守卫块（块还没插入，前驱仍是原块号）。
    i = 0
    while i < len(outside):
        b = outside[i]
        insts = f.blocks[b].insts
        redirected: int = 0
        if len(insts) > 0:
            last = insts[len(insts) - 1]
            if last.op == "jump":
                tg = ir_inst_bb_targets(last)
                if len(tg) >= 1 and tg[0] == h:
                    last.args = "bb" + str(guard_idx)
                    ir_inst_refresh(last)
                    redirected = 1
            elif last.op == "branch":
                tg = ir_inst_bb_targets(last)
                if len(tg) >= 2 and len(last.uses) >= 1:
                    t1: int = tg[0]
                    t2: int = tg[1]
                    if t1 == h:
                        t1 = guard_idx
                        redirected = 1
                    if t2 == h:
                        t2 = guard_idx
                        redirected = 1
                    if redirected == 1:
                        last.args = ("%" + str(last.uses[0]) + ", bb" +
                                     str(t1) + ", bb" + str(t2))
                        ir_inst_refresh(last)
        if redirected == 0:
            term: int = 0
            if len(insts) > 0:
                term = vb_terminator(insts[len(insts) - 1].op)
            if term == 0 and b + 1 == h:
                insts.append(ilv_inst("jump", -1, "bb" + str(guard_idx), ""))
        i += 1
    # ⑪ 追加块：guard -> fast_entry -> body 块序的克隆体（C++ push_back 顺序）。
    f.blocks.append(IRBlock(0, "ver.guard", guard))
    f.blocks.append(IRBlock(0, "ver.entry", entry))
    i = 0
    while i < len(clones):
        f.blocks.append(clones[i])
        i += 1
    return [1, len(c_dst)]


# 单函数驱动（C++ version_bounds_function 逐条对应）：最多 8 轮；每轮重建 CFG/支配/
# 自然循环体，按块号升序尝试 done 之外的循环头，成功一次就重来。
# 返回 [changed, loops, cands]。
def vb_function(f: IRFunc) -> list[int]:
    none: list[int] = [0, 0, 0]
    if ir_func_has_handlers(f) == 1:
        return none
    if rot_is_generator(f) == 1:
        return none
    any_changed: int = 0
    loops: int = 0
    cands: int = 0
    done: list[int] = []
    rnd: int = 0
    while rnd < 8:
        nb: int = len(f.blocks)
        if nb < 2:
            break
        cfg: tuple[list[list[int]], list[list[int]], list[int]] = vb_cfg(f)
        succ: list[list[int]] = cfg[0]
        pred: list[list[int]] = cfg[1]
        reach: list[int] = cfg[2]
        dom: list[list[int]] = bce_dom(pred, reach, nb)
        bodies: list[list[int]] = []
        b: int = 0
        while b < nb:
            bodies.append([])
            b += 1
        found: int = 0
        n: int = 0
        while n < nb:
            if reach[n] == 1:
                k: int = 0
                while k < len(succ[n]):
                    hh: int = succ[n][k]
                    if hh >= 0 and hh < nb and dom[n][hh] == 1:
                        body: list[int] = bodies[hh]
                        if len(body) == 0:
                            body = ir_zero_list(nb)
                            body[hh] = 1
                            bodies[hh] = body
                        work: list[int] = [n]
                        while len(work) > 0:
                            x: int = work.pop()
                            if x != hh and body[x] == 0:
                                body[x] = 1
                                pi: int = 0
                                while pi < len(pred[x]):
                                    work.append(pred[x][pi])
                                    pi += 1
                        found = 1
                    k += 1
            n += 1
        if found == 0:
            break
        changed: int = 0
        h: int = 0
        while h < nb and changed == 0:
            if len(bodies[h]) > 0 and vb_int_in(done, h) == 0:
                done.append(h)
                r: list[int] = vb_loop(f, h, bodies[h], dom)
                if r[0] == 1:
                    changed = 1
                    any_changed = 1
                    loops += 1
                    cands += r[1]
            h += 1
        if changed == 0:
            break
        rnd += 1
    return [any_changed, loops, cands]


# 模块级 pass 入口（ir_run_pass 的 "vbounds" dispatch）。返回 [loops, checks,
# changed_funcs]（opt_pipe 只消费最后一元素）。
def opt_pass_vbounds(m: IRModule) -> list[int]:
    loops: int = 0
    cands: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = vb_function(m.funcs[fi])
        if r[0] == 1:
            changed_funcs += 1
        loops += r[1]
        cands += r[2]
        fi += 1
    m.stats.vbounds[0] += loops
    m.stats.vbounds[1] += cands
    m.stats.vbounds[2] += changed_funcs
    res: list[int] = [loops, cands, changed_funcs]
    return res


# 文本级入口（harness / plain Python 参考实现复用；pa_compiler 走 opt_apply/pipe 同一路径）。
def opt_vbounds_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_vbounds(m)
    return ir_emit_text(m)


# 报告（--opt-report / 管线报告用）。
def opt_vbounds_report(stats: OptStats) -> str:
    return ("opt=vbounds loops=" + str(stats.vbounds[0]) + " checks=" +
            str(stats.vbounds[1]) + " changed_funcs=" + str(stats.vbounds[2]))
