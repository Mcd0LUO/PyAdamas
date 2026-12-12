# ── R59 T-OPT：奇偶分派循环「奇数臂 + 后续偶数步」融合（C++ src/opt/parity_fuse.cpp 移植）──
#
# C++ PASS-ORDER #28（rc_redundant_pairs 之后、rc_unknown_specialize/rc_immortal_elide
# 之前；所有 CFG 变换之后）。C++ R55 加入，PYADAMAS_PARITY_FUSE 默认开（=0 逐字节
# 回退）；pa 无 env 读数接口，按默认开语义固定执行（=0 逃生门未接线，与
# opt_selfun/opt_rotate 的默认开门控同口径记录）。
#
# 变换（逐条对应 C++ parity_fuse_function；不新建块、不改块数，只改块内指令与
# O 的一条 jump 目标）：
#   H: branch cmp.ne(load.slot s, K), B, exit       K 为奇常量
#   B: %x = load.slot s; %m = x mod 2; %e = cmp.eq(%m, 0); branch %e, E, O
#   E: %f = load.slot s; %d = f floordiv 2; store.slot s, %d; jump I
#   O: ... 计算 u ...; store.slot s, u; jump I        （O 只从 B 的奇边进入）
#   I: %c = load.slot t; %c2 = c + 1; store.slot t, %c2; jump H
# 若 u 在「s 为奇数」的局部奇偶格下可证为偶，则删掉 O 的 store.slot s,u（被紧随的
# store 覆盖）与 O 的原 jump，追加：
#   %d2 = u floordiv 2; store.slot s, %d2; %c3 = load.slot t; %c4 = c3 + 2;
#   store.slot t, %c4; jump H
# 语义：u 偶 ⇒ u != K（K 奇）⇒ 跳过 H 的退出检查安全；u 偶 ⇒ 下一轮必走 E ⇒ 跳过
# B 的奇偶检查安全；u//2 == u>>1（偶）且 c+1+1 == c+2（模 2^64）。
#
# §文本层口径（与 ifconv/rotate 同约定）：
#  1) 新 vreg 从 ir_func_vreg_count(f) 起分配（= C++ fn.vreg_ty.size() 的文本口径；
#     含 lower 幽灵 vreg 时 oracle 需按 t 口径截断 vreg_ty 才能逐字节对拍）。
#  2) has_handlers 走 ir_func_has_handlers（lower 进程内交接；plain Python 退回文本
#     启发式 eh.*/setjmp+try 命名）；canonical 语料无生成器（同 ifconv 记录）。
#  3) dom/preds 用 licm_cfg/licm_dom（= C++ loopcfg::build_cfg/compute_dom 逐位等价）；
#     C++ 在入口只算一次 CFG/支配集与常量表，变换后不重算 —— 本实现同样复用入口
#     快照（含「新 const 2 不进 consts 表」的逐位口径）。
#  4) 行号：新指令 .line 取对应源指令（floordiv 取 E 的、+2 取 I 的、jump 取 O 的），
#     const 2 复用「定义块支配 O」的已有常量，找不到才在 O 顶补一条；与 C++ 相同。
#
# 门控：默认进 --opt=pipe（PIPE_PA #28）；单 pass/受控链用 --opt=parity_fuse；
# 默认路径（不加 --opt*）零调用、产物逐字节不变。

# [fused, 0, 0, changed_funcs]（框架 4 元组口径，opt_pipe 只消费最后一元素）。
PAR_STATS: list[int] = [0, 0, 0, 0]

# 奇偶格取值（C++ kEven/kOdd；0 = 未知）。
PAR_EVEN: int = 1
PAR_ODD: int = 2


# C++ def_index_in_block：块内首个 dst == v 的指令下标（-1 = 无）。
def pf_def_index(b: IRBlock, v: int) -> int:
    i: int = 0
    while i < len(b.insts):
        if b.insts[i].dst == v:
            return i
        i += 1
    return -1


# C++ int_ty(TypePtr)：null / 非 TyKind::Int 都算非 int。
def pf_int_ty(t: str) -> int:
    if t == "int":
        return 1
    return 0


# C++ parity_of_const（int64 的 & 1；Python 负数 & 1 与二补码一致）。
def pf_parity_const(v: int) -> int:
    if (v & 1) == 0:
        return PAR_EVEN
    return PAR_ODD


# C++ bin_parity（Add/Sub/Mul/BitAnd/BitOr/BitXor/Mod；b_is_const2 = 除数常量 2）。
def pf_bin_parity(op: str, pa: int, pb: int, b_is_const2: int) -> int:
    if op == "bin.add" or op == "bin.sub":
        if pa == 0 or pb == 0:
            return 0
        if pa == pb:
            return PAR_EVEN
        return PAR_ODD
    if op == "bin.mul":
        if pa == PAR_EVEN or pb == PAR_EVEN:
            return PAR_EVEN
        if pa == PAR_ODD and pb == PAR_ODD:
            return PAR_ODD
        return 0
    if op == "bin.and":
        if pa == PAR_EVEN or pb == PAR_EVEN:
            return PAR_EVEN
        return 0
    if op == "bin.or":
        if pa == PAR_ODD and pb == PAR_ODD:
            return PAR_ODD
        return 0
    if op == "bin.xor":
        if pa == 0 or pb == 0:
            return 0
        if pa == pb:
            return PAR_EVEN
        return PAR_ODD
    if op == "bin.mod":
        if b_is_const2 == 1:
            return pa
        return 0
    return 0


# C++ collect_const_info：dst -> (imm, 定义块)；只收 ConstInt（同 vreg 后者覆盖）。
# 返回 [has, imm, blk]（pa 无 dict；同 vreg 覆盖语义逐位一致）。
def pf_collect_consts(f: IRFunc, nv: int) -> list[list[int]]:
    has: list[int] = ir_zero_list(nv)
    imm: list[int] = ir_zero_list(nv)
    blk: list[int] = ir_minus_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "const.int" and ins.dst >= 0 and ins.dst < nv:
                has[ins.dst] = 1
                imm[ins.dst] = ir_parse_int_text(ins.args, "parity const.int")
                blk[ins.dst] = bi
            ii += 1
        bi += 1
    res: list[list[int]] = [has, imm, blk]
    return res


# C++ pick_dominating_const2：按 vreg 下标升序找「定义块支配 dom_to」的 const 2。
def pf_pick_two(has: list[int], imm: list[int], blk: list[int],
                dom: list[list[int]], dom_to: int, nv: int) -> int:
    v: int = 0
    while v < nv:
        if has[v] == 1 and imm[v] == 2 and blk[v] >= 0:
            if licm_dom_has(dom, dom_to, blk[v]) == 1:
                return v
        v += 1
    return -1


# 新指令构造（canonical render 文本；line=0 = 无 @N；dash=1 = "_ = " 前缀）。
def pf_new_inst(op: str, dst: int, dash: int, args: str, typ: str, line: int) -> IRInst:
    e: IRInst = IRInst()
    ir_inst_set(e, dst, dash, op, args)
    e.typ = typ
    e.line = line
    return e


# C++ Bin 奇偶格的 opar：先查块内局部奇偶格，再查模块常量表。
def pf_opar(par: list[int], par_has: list[int], has: list[int], imm: list[int],
            v: int) -> int:
    if v >= 0 and v < len(par) and par_has[v] == 1:
        return par[v]
    if v >= 0 and v < len(imm) and has[v] == 1:
        return pf_parity_const(imm[v])
    return 0


# 单函数 pass（C++ parity_fuse_function 逐行对应）；返回本函数融合次数。
def pf_function(f: IRFunc) -> int:
    # C++: fn.has_handlers || fn.is_generator -> 整函数跳过。
    if ir_func_has_handlers(f) == 1:
        return 0
    nb: int = len(f.blocks)
    if nb < 6:
        return 0
    nv: int = ir_func_vreg_count(f)
    cv: list[list[int]] = pf_collect_consts(f, nv)
    has: list[int] = cv[0]
    imm: list[int] = cv[1]
    blk: list[int] = cv[2]
    cfg: tuple[list[list[int]], list[list[int]], list[int]] = licm_cfg(f)
    succ: list[list[int]] = cfg[0]
    pred: list[list[int]] = cfg[1]
    reach: list[int] = cfg[2]
    if len(pred) != nb:
        return 0
    dom: list[list[int]] = licm_dom(succ, pred, reach, nb)
    # C++ 的 preds：只数显式 CFG 出边（branch 两目标相同计两次；与 licm_cfg 同）。
    preds: list[int] = ir_zero_list(nb)
    bi: int = 0
    while bi < nb:
        k: int = 0
        while k < len(succ[bi]):
            s: int = succ[bi][k]
            if s >= 0 and s < nb:
                preds[s] += 1
            k += 1
        bi += 1
    nv_cur: int = nv
    changed: int = 0
    bix: int = 1
    while bix < nb:
        B: IRBlock = f.blocks[bix]
        if len(B.insts) < 4:
            bix += 1
            continue
        br: IRInst = B.insts[len(B.insts) - 1]
        if br.op != "branch" or len(br.uses) < 1:
            bix += 1
            continue
        cond: int = br.uses[0]
        cond_i: int = pf_def_index(B, cond)
        if cond_i < 0:
            bix += 1
            continue
        cmp: IRInst = B.insts[cond_i]
        if cmp.op != "cmp.eq" or len(cmp.uses) < 2:
            bix += 1
            continue
        # 条件两侧：一侧是 bin.mod(x,2)，另一侧是 const 0。
        mod_i: int = -1
        zero_ok: int = 0
        side: int = 0
        while side < 2:
            opv: int = cmp.uses[side]
            oi: int = pf_def_index(B, opv)
            if oi >= 0 and B.insts[oi].op == "bin.mod":
                if mod_i >= 0:
                    mod_i = -2
                    break
                mod_i = oi
            else:
                if opv >= 0 and opv < nv and has[opv] == 1 and imm[opv] == 0:
                    zero_ok = 1
            side += 1
        if mod_i < 0 or zero_ok == 0:
            bix += 1
            continue
        mod: IRInst = B.insts[mod_i]
        if pf_int_ty(mod.typ) == 0 or len(mod.uses) < 2:
            bix += 1
            continue
        load_i: int = pf_def_index(B, mod.uses[0])
        if load_i < 0:
            bix += 1
            continue
        ld: IRInst = B.insts[load_i]
        if ld.op != "load.slot" or pf_int_ty(ld.typ) == 0:
            bix += 1
            continue
        slot_s: int = bce_slot_index(ld)
        if slot_s < 0 or slot_s >= len(f.slot_tys):
            bix += 1
            continue
        if pf_int_ty(f.slot_tys[slot_s]) == 0:
            bix += 1
            continue
        mb: int = mod.uses[1]
        if mb < 0 or mb >= nv or has[mb] == 0 or imm[mb] != 2:
            bix += 1
            continue
        tg: list[int] = ir_inst_bb_targets(br)
        if len(tg) != 2:
            bix += 1
            continue
        eix: int = tg[0]
        oix: int = tg[1]
        if eix <= 0 or oix <= 0 or eix >= nb or oix >= nb:
            bix += 1
            continue
        if eix == oix or eix == bix or oix == bix:
            bix += 1
            continue
        if preds[oix] != 1:
            bix += 1
            continue
        if preds[eix] != 1:
            bix += 1
            continue
        # ── E：load.slot s; floordiv(_, 2); store.slot s; jump I（恰 4 条）──
        E: IRBlock = f.blocks[eix]
        if len(E.insts) != 4:
            bix += 1
            continue
        e0: IRInst = E.insts[0]
        e1: IRInst = E.insts[1]
        e2: IRInst = E.insts[2]
        e3: IRInst = E.insts[3]
        if e0.op != "load.slot" or bce_slot_index(e0) != slot_s:
            bix += 1
            continue
        if e1.op != "bin.floordiv" or len(e1.uses) < 2 or e1.uses[0] != e0.dst:
            bix += 1
            continue
        e2c: int = e1.uses[1]
        if e2c < 0 or e2c >= nv or has[e2c] == 0 or imm[e2c] != 2:
            bix += 1
            continue
        if pf_int_ty(e1.typ) == 0:
            bix += 1
            continue
        if e2.op != "store.slot" or bce_slot_index(e2) != slot_s:
            bix += 1
            continue
        if len(e2.uses) < 1 or e2.uses[0] != e1.dst:
            bix += 1
            continue
        if e3.op != "jump":
            bix += 1
            continue
        iix: int = ir_parse_bb(e3.args)
        if iix <= 0 or iix >= nb:
            bix += 1
            continue
        # ── O：以 jump I 结尾；对 s 恰一次 store，值 u 可证为偶 ──
        O: IRBlock = f.blocks[oix]
        if len(O.insts) < 4:
            bix += 1
            continue
        oterm: IRInst = O.insts[len(O.insts) - 1]
        if oterm.op != "jump" or ir_parse_bb(oterm.args) != iix:
            bix += 1
            continue
        par: list[int] = ir_zero_list(nv_cur)
        par_has: list[int] = ir_zero_list(nv_cur)
        store_cnt: int = 0
        store_idx: int = -1
        u: int = -1
        reject: int = 0
        k: int = 0
        while k + 1 < len(O.insts):
            in_: IRInst = O.insts[k]
            if store_idx >= 0 and (in_.op == "load.slot" or in_.op == "store.slot"):
                if bce_slot_index(in_) == slot_s:
                    reject = 1
                    break
            if in_.op == "store.slot" and bce_slot_index(in_) == slot_s:
                store_cnt += 1
                if store_cnt > 1:
                    reject = 1
                    break
                store_idx = k
                if len(in_.uses) > 0:
                    u = in_.uses[0]
                else:
                    u = -1
                k += 1
                continue
            if in_.dst < 0 or in_.dst >= nv_cur:
                k += 1
                continue
            p: int = 0
            if in_.op == "const.int":
                p = pf_parity_const(ir_parse_int_text(in_.args, "parity const.int"))
            elif in_.op == "load.slot":
                if bce_slot_index(in_) == slot_s:
                    p = PAR_ODD
            elif in_.op == "mov":
                if len(in_.uses) > 0:
                    av: int = in_.uses[0]
                    if av >= 0 and av < nv_cur and par_has[av] == 1:
                        p = par[av]
            elif in_.op == "convert":
                if pf_int_ty(in_.typ) == 1 and len(in_.uses) > 0:
                    av2: int = in_.uses[0]
                    if av2 >= 0 and av2 < nv_cur and par_has[av2] == 1:
                        p = par[av2]
            elif in_.op[0:4] == "bin.":
                if len(in_.uses) >= 2:
                    pa_v: int = pf_opar(par, par_has, has, imm, in_.uses[0])
                    pb_v: int = pf_opar(par, par_has, has, imm, in_.uses[1])
                    bc2: int = 0
                    bv: int = in_.uses[1]
                    if bv >= 0 and bv < nv and has[bv] == 1 and imm[bv] == 2:
                        bc2 = 1
                    p = pf_bin_parity(in_.op, pa_v, pb_v, bc2)
            par[in_.dst] = p
            par_has[in_.dst] = 1
            k += 1
        if reject == 1 or store_cnt != 1 or store_idx < 0 or u < 0:
            bix += 1
            continue
        if u >= nv_cur or par_has[u] == 0 or par[u] != PAR_EVEN:
            bix += 1
            continue
        if pf_def_index(O, u) < 0:
            bix += 1
            continue
        # ── I：load.slot t; add(_, 1); store.slot t; jump H（恰 4 条）──
        I: IRBlock = f.blocks[iix]
        if len(I.insts) != 4:
            bix += 1
            continue
        i0: IRInst = I.insts[0]
        i1: IRInst = I.insts[1]
        i2: IRInst = I.insts[2]
        i3: IRInst = I.insts[3]
        if i0.op != "load.slot" or pf_int_ty(i0.typ) == 0:
            bix += 1
            continue
        slot_t: int = bce_slot_index(i0)
        if slot_t < 0 or slot_t >= len(f.slot_tys):
            bix += 1
            continue
        if pf_int_ty(f.slot_tys[slot_t]) == 0:
            bix += 1
            continue
        if slot_t == slot_s:
            bix += 1
            continue
        if i1.op != "bin.add" or pf_int_ty(i1.typ) == 0 or len(i1.uses) < 2:
            bix += 1
            continue
        one_v: int = -1
        if i1.uses[0] == i0.dst:
            one_v = i1.uses[1]
        elif i1.uses[1] == i0.dst:
            one_v = i1.uses[0]
        else:
            bix += 1
            continue
        if one_v < 0 or one_v >= nv or has[one_v] == 0 or imm[one_v] != 1:
            bix += 1
            continue
        if i2.op != "store.slot" or bce_slot_index(i2) != slot_t:
            bix += 1
            continue
        if len(i2.uses) < 1 or i2.uses[0] != i1.dst:
            bix += 1
            continue
        if i3.op != "jump":
            bix += 1
            continue
        hix: int = ir_parse_bb(i3.args)
        if hix <= 0 or hix >= nb:
            bix += 1
            continue
        if hix == bix or hix == oix or hix == eix or hix == iix:
            bix += 1
            continue
        # ── H：branch cmp.ne(load.slot s, K), B, exit；K 为奇常量 ──
        H: IRBlock = f.blocks[hix]
        if len(H.insts) < 3:
            bix += 1
            continue
        hbr: IRInst = H.insts[len(H.insts) - 1]
        if hbr.op != "branch" or len(hbr.uses) < 1:
            bix += 1
            continue
        htg: list[int] = ir_inst_bb_targets(hbr)
        if len(htg) != 2 or htg[0] != bix:
            bix += 1
            continue
        hcond_i: int = pf_def_index(H, hbr.uses[0])
        if hcond_i < 0:
            bix += 1
            continue
        hcmp: IRInst = H.insts[hcond_i]
        if hcmp.op != "cmp.ne" or len(hcmp.uses) < 2:
            bix += 1
            continue
        hload_i: int = -1
        k_v: int = -1
        side = 0
        while side < 2:
            opv2: int = hcmp.uses[side]
            if opv2 < 0:
                side += 1
                continue
            oi2: int = pf_def_index(H, opv2)
            if oi2 >= 0 and H.insts[oi2].op == "load.slot":
                if hload_i >= 0:
                    hload_i = -2
                    break
                hload_i = oi2
            else:
                if opv2 >= 0 and opv2 < nv and has[opv2] == 1:
                    k_v = opv2
            side += 1
        if hload_i < 0 or k_v < 0:
            bix += 1
            continue
        if bce_slot_index(H.insts[hload_i]) != slot_s:
            bix += 1
            continue
        if k_v >= nv or has[k_v] == 0 or (imm[k_v] & 1) == 0:
            bix += 1
            continue
        # ── 变换：O 内删原 store / 原 jump，追加融合指令与 jump H ──
        two: int = pf_pick_two(has, imm, blk, dom, oix, nv)
        add: list[IRInst] = []
        if two < 0:
            cst: IRInst = pf_new_inst("const.int", nv_cur, 0, "2", "int", 0)
            nv_cur += 1
            two = cst.dst
            add.append(cst)
        dv: IRInst = pf_new_inst("bin.floordiv", nv_cur, 0,
                                 "%" + str(u) + ", %" + str(two), "int", e1.line)
        nv_cur += 1
        add.append(dv)
        d_v: int = dv.dst
        st: IRInst = pf_new_inst("store.slot", -1, 0,
                                 "s" + str(slot_s) + ", %" + str(d_v), "", e2.line)
        add.append(st)
        cl: IRInst = pf_new_inst("load.slot", nv_cur, 0, "s" + str(slot_t), "int", i0.line)
        nv_cur += 1
        add.append(cl)
        c_v: int = cl.dst
        ca: IRInst = pf_new_inst("bin.add", nv_cur, 0,
                                 "%" + str(c_v) + ", %" + str(two), "int", i1.line)
        nv_cur += 1
        add.append(ca)
        c2_v: int = ca.dst
        st2: IRInst = pf_new_inst("store.slot", -1, 0,
                                  "s" + str(slot_t) + ", %" + str(c2_v), "", i2.line)
        add.append(st2)
        jm: IRInst = pf_new_inst("jump", -1, 0, "bb" + str(hix), "", oterm.line)
        add.append(jm)
        O.insts.pop(store_idx)
        O.insts.pop()
        ak: int = 0
        while ak < len(add):
            O.insts.append(add[ak])
            ak += 1
        changed += 1
        bix += 1
    return changed


# 模块级 pass 入口（ir_run_pass 的 "parity_fuse" dispatch）。
def opt_pass_parity_fuse(m: IRModule) -> list[int]:
    fused: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = pf_function(m.funcs[fi])
        if n > 0:
            changed_funcs += 1
        fused += n
        fi += 1
    PAR_STATS[0] += fused
    PAR_STATS[3] += changed_funcs
    return [fused, 0, 0, changed_funcs]


# 文本级入口（harness / plain Python 参考实现复用；pa_compiler 走 opt_apply 同一路径）。
def opt_parity_fuse_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_parity_fuse(m)
    return ir_emit_text(m)


# --opt-report 摘要。
def opt_parity_report() -> str:
    return ("opt=parity_fuse fused=" + str(PAR_STATS[0]) + " changed_funcs=" +
            str(PAR_STATS[3]))
