# ── R59 T-OPT：同帧 raise 直接跳 landing pad 第二条入口（C++ src/opt/exc_direct.cpp 移植）──
#
# C++ PASS-ORDER #6（inline#2 之后、licm 之前；必须早于 LICM/ifconv —— 它用块布局
# 下标区间判保护区，依赖 fn.blocks 顺序 = 布局顺序）。C++ 侧是**门控默认关**
# （PYADAMAS_EXC_DIRECT，默认关；门控开时 lower 另建 try.dispatch / try.land.direct
# 与约定槽），pa 无 env 读数接口，因此本 pass 只复刻「pass 本身」：
#   * 输入 IR 里存在 lower 造的直跳结构（land.direct 第二条入口 + 约定槽）时，把
#     保护区内的 pa_raise / pa_[eh_]raise_value_from(cause=const 0) / pa_raise_instance
#     改写成 pa_eh_raise_prep* + jump land.direct；
#   * 输入 IR 里没有该结构（= C++ 门控关的默认产物，也是 pa lower 目前唯一的产物）
#     时整函数 no-op —— 与 C++ 门控关语义一致，默认 -O2 产物逐字节不变。
# 这不是「静默跳过」：结构签名（land 块 3 条 + dispatch 链头 + 无前驱的 land.direct
# 块）是硬判据；签名成立但槽/入口块推不出来时 raise ValueError（fail-closed）。
#
# 判据/改写逐条对应 C++ exc_direct_function：
#   保护区 = 布局下标 [begin, end)（.LEHB/.LEHE 同口径）；只认块尾的 3 类抛出形态；
#   排除嵌套 setjmp（pa_handler_push/leave/discard 布局区间）、嵌套零开销保护区
#   （取最内层）、非 direct_ok 保护区（无第二入口结构）、真实 cause 链
#   （cause 只认 const.int 0 单一定义）。改写 = call 前插 slot.addr，call 改成
#   prep 三参，块尾追加 jump land.direct。
#
# §文本层口径：
#  1) C++ 用 fn.eh_regions（begin/end/lp/direct_ok/direct_slot/direct_block 元信息，
#     IR dump 不可见）；pa 按块布局推断：eh.begin/eh.end/eh.landing.pad 栈式配对
#     得 region 区间，再按下列签名识别「直跳结构」：
#       land 块恰 3 条：eh.landing.pad / call.rt pa_eh_land / jump D
#       D 块头：call.rt pa_eh_leave / load.slot sM / call.rt pa_rc_cleanup(%M)
#       land.direct 块：无前驱、恰「load.slot sK + jump D」（未经 fold DCE）或
#                       恰「jump D」（fold DCE 删了死 load），且 sK = sM + 1
#                       （C++ lower 里 exc_slot 紧接 mark_slot 分配，类型 unknown）。
#  2) has_handlers 走 ir_func_has_handlers（lower 进程内交接；plain Python 退回
#     eh.* 文本启发式）做快速短路；有 eh.* 的函数才继续推断。
#  3) 新 vreg 从 ir_func_vreg_count(f) 起分配（= C++ fn.vreg_ty.size() 文本口径；
#     oracle 需按 t 口径截断 vreg_ty 才能逐字节对拍）。slot.addr 新指令的 Inst::ty
#     在 C++ 里为 null（dump 无 " ; typ" 注记），本实现 typ=""。
#  4) 枚举/迭代顺序与 C++ 一致（regions 按布局逆序压栈 = eh_regions 的 inner→outer 序，
#     块集合互斥所以顺序无副作用）。
#
# 门控：默认进 --opt=pipe（PIPE_PA #6；C++ 默认门控关 ⇒ 在 gate-off IR 上恒 no-op，
# 与 stage0 -O2 默认产物逐字节对齐）；单 pass/受控链用 --opt=exc_direct（只对带直跳
# 结构的输入有效，例如 C++ 门控开 lower 的 IR）。

# [rewritten, 0, 0, changed_funcs]

# 运行时符号（ir/rtfn_names.h；canonical IR 的 call.rt 实参里是符号名）。
XC_RT_HANDLER_PUSH: str = "pa_handler_push"
XC_RT_HANDLER_LEAVE: str = "pa_handler_leave"
XC_RT_HANDLER_DISCARD: str = "pa_handler_discard"
XC_RT_EH_LAND: str = "pa_eh_land"
XC_RT_EH_LEAVE: str = "pa_eh_leave"
XC_RT_RC_CLEANUP: str = "pa_rc_cleanup"
XC_RT_RAISE: str = "pa_raise"
XC_RT_EH_RAISE: str = "pa_eh_raise"
XC_RT_RAISE_VALUE_FROM: str = "pa_raise_value_from"
XC_RT_EH_RAISE_VALUE_FROM: str = "pa_eh_raise_value_from"
XC_RT_RAISE_INSTANCE: str = "pa_raise_instance"
XC_RT_PREP: str = "pa_eh_raise_prep"
XC_RT_PREP_VALUE: str = "pa_eh_raise_prep_value"
XC_RT_PREP_INSTANCE: str = "pa_eh_raise_prep_instance"


# 块内首个 dst == v 的指令下标（C++ def_index_in_block 同口径）。
def xc_def_index(b: IRBlock, v: int) -> int:
    i: int = 0
    while i < len(b.insts):
        if b.insts[i].dst == v:
            return i
        i += 1
    return -1


# 保护区推断：eh.begin 压栈 / eh.end 回填 / eh.landing.pad 弹栈；返回 [[begin,end,land]]。
# 布局顺序 = C++ lower 的块创建顺序（body_end/land 在 body 之后），栈式配对与嵌套一致。
def xc_infer_regions(f: IRFunc) -> list[list[int]]:
    regs: list[list[int]] = []
    stack: list[int] = []
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        if len(insts) > 0:
            op: str = insts[0].op
            if op == "eh.begin":
                regs.append([bi, -1, -1])
                stack.append(len(regs) - 1)
            elif op == "eh.end":
                if len(stack) > 0:
                    regs[stack[len(stack) - 1]][1] = bi
            elif op == "eh.landing.pad":
                if len(stack) > 0:
                    ri: int = stack.pop()
                    regs[ri][2] = bi
        bi += 1
    out: list[list[int]] = []
    ri: int = 0
    while ri < len(regs):
        if regs[ri][1] >= 0 and regs[ri][2] >= 0 and regs[ri][0] < regs[ri][1]:
            out.append(regs[ri])
        ri += 1
    return out


# dispatch 链头签名（C++ 门控开 lower 的 try.dispatch）：
#   call.rt pa_eh_leave() / %m = load.slot sM / call.rt pa_rc_cleanup(%m)
def xc_chain_ok(f: IRFunc, d: int) -> int:
    if d < 0 or d >= len(f.blocks):
        return 0
    insts: list[IRInst] = f.blocks[d].insts
    if len(insts) < 3:
        return 0
    c0: IRInst = insts[0]
    if c0.op != "call.rt" or bce_rt_name(c0) != XC_RT_EH_LEAVE:
        return 0
    if len(c0.uses) != 0:
        return 0
    if insts[1].op != "load.slot":
        return 0
    c2: IRInst = insts[2]
    if c2.op != "call.rt" or bce_rt_name(c2) != XC_RT_RC_CLEANUP:
        return 0
    if len(c2.uses) != 1 or c2.uses[0] != insts[1].dst:
        return 0
    return 1


# 约定槽推断（fold DCE 已删掉死 load 的形态）：exc_slot = mark_slot + 1，类型 unknown，
# 且 pass 前无任何引用（直跳结构建立后第一条引用由本 pass 的 slot.addr 产生）。
def xc_refs_of_slot(f: IRFunc, slot: int) -> int:
    n: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if (ins.op == "load.slot" or ins.op == "store.slot" or
                    ins.op == "slot.addr"):
                if bce_slot_index(ins) == slot:
                    n += 1
            ii += 1
        bi += 1
    return n


def xc_chain_slot(f: IRFunc, mark_slot: int) -> int:
    slot: int = mark_slot + 1
    if slot < 0 or slot >= len(f.slot_tys):
        return -1
    if f.slot_tys[slot] != "unknown":
        return -1
    if xc_refs_of_slot(f, slot) != 0:
        return -1
    return slot


# 识别一个保护区的直跳结构；返回 [direct, slot]（-1 = 无第二条入口 = C++ direct_ok=0）。
# 签名成立但入口块/槽不可解析时 raise ValueError（fail-closed，绝不静默跳过半结构）。
def xc_detect_direct(f: IRFunc, land_i: int, pred: list[list[int]]) -> list[int]:
    nb: int = len(f.blocks)
    land: IRBlock = f.blocks[land_i]
    if len(land.insts) != 3:
        return [-1, -1]
    if land.insts[0].op != "eh.landing.pad":
        return [-1, -1]
    l1: IRInst = land.insts[1]
    if l1.op != "call.rt" or bce_rt_name(l1) != XC_RT_EH_LAND or len(l1.uses) != 0:
        return [-1, -1]
    l2: IRInst = land.insts[2]
    if l2.op != "jump":
        return [-1, -1]
    d: int = ir_parse_bb(l2.args)
    if d <= land_i or d >= nb:
        return [-1, -1]
    if xc_chain_ok(f, d) == 0:
        return [-1, -1]
    mark_slot: int = bce_slot_index(f.blocks[d].insts[1])
    cand: int = -1
    cand_slot: int = -1
    cand_n: int = 0
    bi: int = 0
    while bi < nb:
        if bi > land_i and len(pred[bi]) == 0:
            blk: IRBlock = f.blocks[bi]
            cur: int = -1
            cur_slot: int = -1
            if len(blk.insts) == 2:
                if (blk.insts[0].op == "load.slot" and blk.insts[1].op == "jump" and
                        ir_parse_bb(blk.insts[1].args) == d):
                    cur = bi
                    cur_slot = bce_slot_index(blk.insts[0])
            elif len(blk.insts) == 1:
                if blk.insts[0].op == "jump" and ir_parse_bb(blk.insts[0].args) == d:
                    cur = bi
                    cur_slot = -2
            if cur >= 0:
                cand_n += 1
                cand = cur
                cand_slot = cur_slot
        bi += 1
    if cand_n == 0:
        raise ValueError("opt_exc: land.direct entry missing in " + f.label)
    if cand_n > 1:
        raise ValueError("opt_exc: ambiguous land.direct entries in " + f.label)
    if cand_slot == -2:
        cand_slot = xc_chain_slot(f, mark_slot)
    if cand_slot < 0 or cand_slot >= len(f.slot_tys):
        raise ValueError("opt_exc: cannot infer direct slot in " + f.label)
    if f.slot_tys[cand_slot] != "unknown":
        raise ValueError("opt_exc: direct slot type is not unknown in " + f.label)
    res: list[int] = [cand, cand_slot]
    return res


# setjmp 保护区（HandlerPush/HandlerLeave/HandlerDiscard 按布局栈式配对；闭区间）。
def xc_sj_ranges(f: IRFunc) -> list[list[int]]:
    out: list[list[int]] = []
    openb: list[int] = []
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "call.rt":
                nm: str = bce_rt_name(ins)
                if nm == XC_RT_HANDLER_PUSH:
                    openb.append(bi)
                elif (nm == XC_RT_HANDLER_LEAVE or nm == XC_RT_HANDLER_DISCARD):
                    if len(openb) > 0:
                        r: list[int] = [openb.pop(), bi]
                        out.append(r)
            ii += 1
        bi += 1
    return out


def xc_in_ranges(rs: list[list[int]], bi: int) -> int:
    i: int = 0
    while i < len(rs):
        if bi >= rs[i][0] and bi <= rs[i][1]:
            return 1
        i += 1
    return 0


# C++ zero_def：cause 只接受「唯一 const.int 0 定义」。0 未定义 / 1 = 只有 const 0 /
# 2 = 还有别的定义（map 默认 0；同 vreg 重复定义按 C++ 的 if 语义）。
def xc_zero_defs(f: IRFunc, nv: int) -> list[int]:
    z: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                if ins.op == "const.int" and ir_parse_int_text(
                        ins.args, "exc const.int") == 0:
                    if z[ins.dst] != 2:
                        z[ins.dst] = 1
                else:
                    z[ins.dst] = 2
            ii += 1
        bi += 1
    return z


# 新指令构造（canonical render 文本；line=0 = 无 @N；dash=1 = "_ = " 前缀）。
def xc_new_inst(op: str, dst: int, dash: int, args: str, typ: str, line: int) -> IRInst:
    e: IRInst = IRInst()
    ir_inst_set(e, dst, dash, op, args)
    e.typ = typ
    e.line = line
    return e


# call.rt 实参重排（原两个 vreg + 新 slot.addr 的 vreg）。
def xc_call_args3(ins: IRInst, sv: int) -> str:
    s: str = ""
    i: int = 0
    while i < len(ins.uses):
        if i > 0:
            s += ", "
        s += "%" + str(ins.uses[i])
        i += 1
    s += ", %" + str(sv)
    return s


# 单函数 pass（C++ exc_direct_function 逐行对应）；返回重写条数。
def xc_function(f: IRFunc) -> int:
    if ir_func_has_handlers(f) == 0:
        return 0
    regions: list[list[int]] = xc_infer_regions(f)
    if len(regions) == 0:
        return 0
    nb: int = len(f.blocks)
    cfg: tuple[list[list[int]], list[list[int]], list[int]] = licm_cfg(f)
    pred: list[list[int]] = cfg[1]
    # 直跳结构（= C++ eh_regions 的 direct_ok/direct_block/direct_slot 文本推断）。
    dirs: list[int] = []
    slots: list[int] = []
    ri: int = 0
    while ri < len(regions):
        dr: list[int] = xc_detect_direct(f, regions[ri][2], pred)
        dirs.append(dr[0])
        slots.append(dr[1])
        ri += 1
    sj: list[list[int]] = xc_sj_ranges(f)
    nv0: int = ir_func_vreg_count(f)
    zero: list[int] = xc_zero_defs(f, nv0)
    nv_cur: int = nv0
    changed: int = 0
    ri = 0
    while ri < len(regions):
        direct: int = dirs[ri]
        slot: int = slots[ri]
        if direct < 0:
            ri += 1
            continue
        r_begin: int = regions[ri][0]
        r_end: int = regions[ri][1]
        bi: int = r_begin
        while bi < r_end:
            # 嵌套：更内层的保护区（含不可直跳的）先跑，不能跳外层。
            inner: int = 0
            oi: int = 0
            while oi < len(regions):
                if regions[oi][0] > r_begin:
                    if bi >= regions[oi][0] and bi <= regions[oi][1]:
                        inner = 1
                oi += 1
            if inner == 0 and xc_in_ranges(sj, bi) == 0:
                insts: list[IRInst] = f.blocks[bi].insts
                if len(insts) > 0:
                    call: IRInst = insts[len(insts) - 1]
                    prep: str = ""
                    if call.op == "call.rt" and len(call.uses) == 2 and call.dst < 0:
                        fnm: str = bce_rt_name(call)
                        if (fnm == XC_RT_RAISE_VALUE_FROM or
                                fnm == XC_RT_EH_RAISE_VALUE_FROM):
                            cause: int = call.uses[1]
                            zero_ok: int = 0
                            if cause >= 0 and cause < nv0 and zero[cause] == 1:
                                zero_ok = 1
                            if zero_ok == 1:
                                prep = XC_RT_PREP_VALUE
                        elif fnm == XC_RT_RAISE_INSTANCE:
                            prep = XC_RT_PREP_INSTANCE
                        elif fnm == XC_RT_RAISE or fnm == XC_RT_EH_RAISE:
                            prep = XC_RT_PREP
                    if prep != "":
                        sv: int = nv_cur
                        nv_cur += 1
                        sa: IRInst = xc_new_inst("slot.addr", sv, 0,
                                                 "s" + str(slot), "", 0)
                        insts.insert(len(insts) - 1, sa)
                        pc: IRInst = insts[len(insts) - 1]
                        ir_inst_set(pc, pc.dst, pc.dash, "call.rt",
                                    prep + "(" + xc_call_args3(pc, sv) + ")")
                        jm: IRInst = xc_new_inst("jump", -1, 0,
                                                 "bb" + str(direct), "", 0)
                        insts.append(jm)
                        changed += 1
            bi += 1
        ri += 1
    return changed


# 模块级 pass 入口（ir_run_pass 的 "exc_direct" dispatch）。
def opt_pass_exc_direct(m: IRModule) -> list[int]:
    rewritten: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = xc_function(m.funcs[fi])
        if n > 0:
            changed_funcs += 1
        rewritten += n
        fi += 1
    m.stats.exception[0] += rewritten
    m.stats.exception[3] += changed_funcs
    return [rewritten, 0, 0, changed_funcs]


# 文本级入口（harness / plain Python 参考实现复用；pa_compiler 走 opt_apply 同一路径）。
def opt_exc_direct_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_exc_direct(m)
    return ir_emit_text(m)


# --opt-report 摘要。
def opt_exc_report(stats: OptStats) -> str:
    return ("opt=exc_direct rewritten=" + str(stats.exception[0]) + " changed_funcs=" +
            str(stats.exception[3]))
