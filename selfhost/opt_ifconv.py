# ── R56 optpipe：简单菱形 if-conversion（C++ src/opt/ifconv.cpp 的 pa 移植）──
#
# 变换（C++ 逐条对应）：then 块 = 累加器「load acc; acc ± k; store acc」（k=±1），else
# 为空时，把菱形压平成：
#   C: ... branch cond, T, M      ──►   C: ... %c = cond(0/1)
#   T: %l = load acc                    %l = load acc
#      %v = %l ± k                       %v = %l ± %c   （新 vreg）
#      store acc, %v                     store acc, %v
#      jump M                            jump M
# 然后做前向尾块合并（C 以 jump M 结尾且 M 单前驱时把 M 并进 C），循环体才变单块。
#
# 安全判据（C++ 注释 1-5 逐条）：then 块指令全部纯/不抛/不读可能非法指针；then 的唯一
# 前驱是 C；acc 读写同一槽/全局且只有一个 store、必须在块尾（终止符前一条）；条件值
# 必须是 bool vreg（0/1 语义）；只有槽累加器（st_global 跳过）；k 必须是 ±1；减法不
# 可交换。函数带 EH 标记时整段跳过（文本口径 = 出现 eh.* op；见 §文本层口径）。
#
# §文本层口径（与 R50 inline 同约定）：
#  1) 新 vreg 从「当前文本最大 vreg + 1」分配（C++ fn.vreg_ty.size() 的文本口径）；
#     C++ 侧含 lower 期幽灵 vreg 时编号会偏大——单 pass oracle 用 't' 模式（vreg_ty 截到
#     文本口径）逐字节对拍；真实 -O2 的幽灵 vreg 差异是 M2 已知缺口（同 inline）。
#  2) fn.has_handlers / is_generator 文本不可见：EH 判据退化为「存在 eh.* op」；
#     canonical 语料上与 oracle 内部 flag 的一致性由 check 工具逐例核对。
#  3) vreg_ty 从每函数 def 的 `; typ` 注解重建（bce_vreg_tys 同口径）；新分配 vreg 记 int。
#  4) C++ build_pred_counts 只数**显式** jump/branch 出边（fallthrough 边不计），这里逐位
#     照搬——不改成通用 CFG pred，否则尾块合并/单前驱判据会与 C++ 不同。
#
# 门控：pa_compiler --opt=ifconv（单 pass，oracle 口径）/ --opt=pipe / --opt-level=2。
# 默认路径（不加 --opt*）零调用、产物逐字节不变。

# [converted, merged, 0, changed_funcs]（框架约定：最后一元素 = changed_funcs）
IFC_STATS: list[int] = [0, 0, 0, 0]

# then 块里允许出现的「确定性安全」指令（C++ ifconv_safe_inst 的 switch 全集）。
# 注意 Un 全族放行（取负只回绕）；Bin 只收非 float 的安全整数算符；Convert 只收
# 目标 int/bool 的不抛转换；常量族只有 ConstInt/ConstFloat（C++ 只列这两个）。
IFC_SAFE_OPS: list[str] = ["const.int", "const.float", "mov", "load.slot",
                           "load.global", "cmp.lt", "cmp.le", "cmp.gt",
                           "cmp.ge", "cmp.eq", "cmp.ne", "un.neg", "un.pos",
                           "un.bitnot", "un.not"]
IFC_SAFE_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                            "bin.or", "bin.xor"]


# then 块单条指令是否安全（C++ ifconv_safe_inst 逐条对应；vt = vreg 类型表）。
def ifc_safe_inst(ins: IRInst, vt: list[str]) -> int:
    if licm_may_raise(ins, vt) == 1:
        return 0
    if ir_op_in(IFC_SAFE_OPS, ins.op) == 1:
        return 1
    if ir_op_in(IFC_SAFE_BINS, ins.op) == 1:
        # C++: in.ty && !ir_is_float(in.ty) && bin_is_safe_int(in.bop)
        if ins.typ == "":
            return 0
        if ins.typ == "float":
            return 0
        return 1
    if ins.op == "convert":
        return 1 if (ins.typ == "int" or ins.typ == "bool") else 0
    return 0


# 函数内所有 const.int：dst -> imm（C++ collect_int_consts 的 pa 面；last-wins）。
def ifc_collect_consts(f: IRFunc, nv: int) -> tuple[list[int], list[int]]:
    has: list[int] = ir_zero_list(nv)
    vals: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "const.int" and ins.dst >= 0 and ins.dst < nv:
                has[ins.dst] = 1
                vals[ins.dst] = ifc_const_value(ins)
            ii += 1
        bi += 1
    return (has, vals)


# const.int 的立即数（args 是十进制文本；可能带负号）。
def ifc_const_value(ins: IRInst) -> int:
    return ir_parse_int_text(ins.args, "ifconv const.int")


# vreg 是否在块内某条指令里被定义；返回首个定义下标或 -1（C++ def_index_in_block）。
def ifc_def_index_in_block(b: IRBlock, v: int) -> int:
    i: int = 0
    while i < len(b.insts):
        if b.insts[i].dst == v:
            return i
        i += 1
    return -1


# 入口一次性预计算每块入边数（C++ build_pred_counts 逐位对应：只数显式 jump/branch
# 出边，Branch 两目标相同计两次）。
def ifc_build_pred_counts(f: IRFunc) -> list[int]:
    nb: int = len(f.blocks)
    preds: list[int] = ir_zero_list(nb)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        if len(insts) > 0:
            t: IRInst = insts[len(insts) - 1]
            if t.op == "jump":
                tg: int = ir_parse_bb(t.args)
                if tg >= 0 and tg < nb:
                    preds[tg] += 1
            elif t.op == "branch":
                tg2: list[int] = ir_inst_bb_targets(t)
                if tg2[0] >= 0 and tg2[0] < nb:
                    preds[tg2[0]] += 1
                if tg2[1] >= 0 and tg2[1] < nb:
                    preds[tg2[1]] += 1
        bi += 1
    return preds


# 槽/全局累加器的「位置 token」（load/store 的 args 第一段：s<idx> / g<idx>）。
def ifc_mem_token(ins: IRInst) -> str:
    toks: list[str] = ir_split_top_commas(ins.args)
    if len(toks) < 1:
        raise ValueError("ifconv: bad store args: " + ins.args)
    return ir_strip(toks[0])


# 槽/全局索引（C++ LoadSlot::idx / LoadGlobal::idx / Store*::idx 的文本面）：
# 取 args 第一段（load 只有一段、store 是 "<token>, %v"），按前缀 s/g 解析。
def ifc_mem_idx(ins: IRInst) -> int:
    tok: str = ifc_mem_token(ins)
    if len(tok) < 2 or (tok[0] != "s" and tok[0] != "g"):
        raise ValueError("ifconv: bad mem args: " + ins.args)
    return int(tok[1:])


# 新指令构造（line=0 -> dump 无 @N；C++ Inst 默认值同口径）。
def ifc_new_inst(op: str, dst: int, args: str, typ: str) -> IRInst:
    e: IRInst = IRInst()
    ir_inst_set(e, dst, 0, op, args)
    e.typ = typ
    e.line = 0
    return e


# 单函数 pass（C++ if_convert_accumulators 逐行对应）；返回 [converted, merged, changed]。
def ifc_function(f: IRFunc) -> list[int]:
    converted: int = 0
    merged_n: int = 0
    # C++: fn.has_handlers || fn.is_generator -> 跳过；文本口径 = 出现 eh.* op。
    bi: int = 0
    while bi < len(f.blocks):
        ii: int = 0
        while ii < len(f.blocks[bi].insts):
            op: str = f.blocks[bi].insts[ii].op
            if op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
                return [0, 0, 0]
            ii += 1
        bi += 1
    nv: int = ir_func_vreg_count(f)
    vt: list[str] = bce_vreg_tys(f)
    cv: tuple[list[int], list[int]] = ifc_collect_consts(f, nv)
    has_c: list[int] = cv[0]
    vals_c: list[int] = cv[1]
    preds: list[int] = ifc_build_pred_counts(f)
    changed: int = 0
    nb: int = len(f.blocks)
    ci: int = 0
    while ci < nb:
        C: IRBlock = f.blocks[ci]
        if len(C.insts) < 1:
            ci += 1
            continue
        term: IRInst = C.insts[len(C.insts) - 1]
        if term.op != "branch":
            ci += 1
            continue
        tg: list[int] = ir_inst_bb_targets(term)
        tb: int = tg[0]
        mb: int = tg[1]
        if tb < 0 or mb < 0 or tb >= nb or mb >= nb:
            ci += 1
            continue
        if tb == mb or tb == ci or mb == ci:
            ci += 1
            continue
        T: IRBlock = f.blocks[tb]
        if len(T.insts) < 2:
            ci += 1
            continue
        tl: IRInst = T.insts[len(T.insts) - 1]
        if tl.op != "jump" or ir_parse_bb(tl.args) != mb:
            ci += 1
            continue
        if preds[tb] != 1:
            ci += 1
            continue
        if len(term.uses) < 1:
            ci += 1
            continue
        cond: int = term.uses[0]
        if cond < 0 or cond >= nv or cond >= len(vt):
            ci += 1
            continue
        if vt[cond] != "bool":
            ci += 1
            continue
        # 扫描 then 块：全部安全纯指令，且恰有一个 store（必须是最后一条非终止）。
        store_i: int = -1
        ok: int = 1
        k: int = 0
        while k + 1 < len(T.insts):
            ins: IRInst = T.insts[k]
            is_store: int = 1 if (ins.op == "store.slot" or ins.op == "store.global") else 0
            if is_store == 1:
                if store_i >= 0:
                    ok = 0
                    break
                store_i = k
                k += 1
                continue
            if ifc_safe_inst(ins, vt) == 0:
                ok = 0
                break
            k += 1
        if ok == 0 or store_i < 0:
            ci += 1
            continue
        if store_i != len(T.insts) - 2:
            ci += 1
            continue
        st: IRInst = T.insts[store_i]
        st_global: int = 1 if st.op == "store.global" else 0
        if st_global == 1:
            ci += 1
            continue
        if len(st.uses) < 1:
            ci += 1
            continue
        st_idx: int = ifc_mem_idx(st)
        vd_i: int = ifc_def_index_in_block(T, st.uses[0])
        if vd_i < 0:
            ci += 1
            continue
        vd: IRInst = T.insts[vd_i]
        if vd.op != "bin.add" and vd.op != "bin.sub":
            ci += 1
            continue
        if vd.typ == "" or vd.typ == "float":
            ci += 1
            continue
        if len(vd.uses) < 2:
            raise ValueError("ifconv: bin without two operands: " + vd.args)
        load_v: int = -1
        kv: int = 0
        have_k: int = 0
        side: int = 0
        while side < 2:
            opv: int = vd.uses[side]
            if opv < 0:
                side += 1
                continue
            oi: int = ifc_def_index_in_block(T, opv)
            if oi >= 0:
                od: IRInst = T.insts[oi]
                if od.op == "load.slot" or od.op == "load.global":
                    if load_v >= 0:
                        ok = 0
                        break
                    same: int = 1 if ((od.op == "load.global") == (st_global == 1)) else 0
                    if same == 0 or ifc_mem_idx(od) != st_idx:
                        ok = 0
                        break
                    if od.typ == "" or od.typ == "float":
                        ok = 0
                        break
                    load_v = opv
                    side += 1
                    continue
            if opv >= nv or has_c[opv] == 0:
                ok = 0
                break
            if have_k == 1:
                ok = 0
                break
            kv = vals_c[opv]
            have_k = 1
            side += 1
        if ok == 0 or load_v < 0 or have_k == 0:
            ci += 1
            continue
        if kv != 1 and kv != -1:
            ci += 1
            continue
        if vd.op == "bin.sub" and load_v != vd.uses[0]:
            ci += 1
            continue
        # 变换：C 去掉 Branch，接上「load acc + (acc ± cond) + store acc + jump merge」。
        load_acc: IRInst = ir_inst_clone(T.insts[ifc_def_index_in_block(T, load_v)])
        plus: int = 1 if ((vd.op == "bin.add") == (kv == 1)) else 0
        cl_op: str = "bin.add" if plus == 1 else "bin.sub"
        cl: IRInst = ifc_new_inst(cl_op, nv + converted, "%" + str(load_acc.dst) +
                                  ", %" + str(cond), "int")
        vt.append("int")  # C++ alloc_vreg 同步扩 vreg_ty（类型 = t_int()）
        sj: IRInst = ir_inst_clone(st)
        ir_inst_set(sj, sj.dst, sj.dash, st.op,
                    ifc_mem_token(st) + ", %" + str(cl.dst))
        jmp: IRInst = ifc_new_inst("jump", -1, "bb" + str(mb), "")
        C.insts.pop()
        C.insts.append(load_acc)
        C.insts.append(cl)
        C.insts.append(sj)
        C.insts.append(jmp)
        while len(T.insts) > 0:
            T.insts.pop()
        preds[tb] -= 1
        preds[mb] -= 1
        converted += 1
        changed = 1
        ci += 1
    # 尾块合并：C 以 jump M 结尾且 M 只有一个前驱 C 时，把 M 的指令接进 C。
    merged: int = 1
    while merged == 1:
        merged = 0
        ci = 0
        while ci < nb:
            C = f.blocks[ci]
            if len(C.insts) < 1:
                ci += 1
                continue
            t: IRInst = C.insts[len(C.insts) - 1]
            if t.op != "jump":
                ci += 1
                continue
            mb2: int = ir_parse_bb(t.args)
            if mb2 < 0 or mb2 >= nb or mb2 == ci:
                ci += 1
                continue
            if mb2 < ci:
                ci += 1
                continue
            M: IRBlock = f.blocks[mb2]
            if len(M.insts) < 1:
                ci += 1
                continue
            if preds[mb2] != 1:
                ci += 1
                continue
            C.insts.pop()
            mi: int = 0
            while mi < len(M.insts):
                C.insts.append(ir_inst_clone(M.insts[mi]))
                mi += 1
            while len(M.insts) > 0:
                M.insts.pop()
            preds[mb2] -= 1
            merged = 1
            merged_n += 1
            changed = 1
            ci += 1
    return [converted, merged_n, changed]


# 模块级 pass 入口（ir_run_pass 的 "ifconv" dispatch；返回 [converted, merged, 0,
# changed_funcs] 与框架 4 元组口径一致）。
def opt_pass_ifconv(m: IRModule) -> list[int]:
    converted: int = 0
    merged: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = ifc_function(m.funcs[fi])
        converted += r[0]
        merged += r[1]
        if r[2] == 1:
            changed_funcs += 1
        fi += 1
    IFC_STATS[0] += converted
    IFC_STATS[1] += merged
    IFC_STATS[3] += changed_funcs
    return [converted, merged, 0, changed_funcs]


# 文本级入口（harness / plain Python 参考实现复用；pa_compiler 走 opt_apply 同一路径）。
def opt_ifconv_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_ifconv(m)
    return ir_emit_text(m)


# 报告（--opt=ifconv / --opt=pipe 时由 opt_report / opt_pipe_report 调用）。
def opt_ifconv_report() -> str:
    return ("opt=ifconv converted=" + str(IFC_STATS[0]) + " merged=" +
            str(IFC_STATS[1]) + " changed_funcs=" + str(IFC_STATS[3]))

