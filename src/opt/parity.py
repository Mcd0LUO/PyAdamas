# Fuse odd-arm stores with the immediately following even step in parity loops.
# When the odd arm proves its stored value u is even, skips header exit and
# parity checks by emitting u // 2 and counter += 2 before jumping to the header.

PAR_EVEN: int = 1
PAR_ODD: int = 2


def pf_def_index(b: IRBlock, v: int) -> int:
    i: int = 0
    while i < len(b.insts):
        if b.insts[i].dst == v:
            return i
        i += 1
    return -1


def pf_int_ty(t: str) -> bool:
    return t == "int"


def pf_parity_const(v: int) -> int:
    if (v & 1) == 0:
        return PAR_EVEN
    return PAR_ODD


def pf_bin_parity(op: str, pa: int, pb: int, b_is_const2: int) -> int:
    if op in ("bin.add", "bin.sub"):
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
                imm[ins.dst] = ir_parse_int_text(ins.operands.immediate, "parity const.int")
                blk[ins.dst] = bi
            ii += 1
        bi += 1
    res: list[list[int]] = [has, imm, blk]
    return res


def pf_pick_two(has: list[int], imm: list[int], blk: list[int],
                dom: list[list[int]], dom_to: int, nv: int) -> int:
    v: int = 0
    while v < nv:
        if has[v] == 1 and imm[v] == 2 and blk[v] >= 0:
            if ir_dominates(dom, blk[v], dom_to):
                return v
        v += 1
    return -1




def pf_opar(par: list[int], par_has: list[int], has: list[int], imm: list[int],
            v: int) -> int:
    if v >= 0 and v < len(par) and par_has[v] == 1:
        return par[v]
    if v >= 0 and v < len(imm) and has[v] == 1:
        return pf_parity_const(imm[v])
    return 0


def pf_function(f: IRFunc, analyses: FunctionAnalyses) -> int:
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
    flow: FlowFacts = analyses.normal()
    succ: list[list[int]] = flow.succ
    pred: list[list[int]] = flow.pred
    dom: list[list[int]] = flow.dominators()
    # Count explicit CFG edges only (identical branch targets count twice).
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
        mod_i: int = -1
        zero_ok: bool = False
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
                    zero_ok = True
            side += 1
        if mod_i < 0 or not zero_ok:
            bix += 1
            continue
        mod: IRInst = B.insts[mod_i]
        if not pf_int_ty(mod.typ) or len(mod.uses) < 2:
            bix += 1
            continue
        load_i: int = pf_def_index(B, mod.uses[0])
        if load_i < 0:
            bix += 1
            continue
        ld: IRInst = B.insts[load_i]
        if ld.op != "load.slot" or not pf_int_ty(ld.typ):
            bix += 1
            continue
        slot_s: int = bce_slot_index(ld)
        if slot_s < 0 or slot_s >= len(f.slot_tys):
            bix += 1
            continue
        if not pf_int_ty(f.slot_tys[slot_s]):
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
        if not pf_int_ty(e1.typ):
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
        iix: int = ir_inst_bb_targets(e3)[0]
        if iix <= 0 or iix >= nb:
            bix += 1
            continue
        O: IRBlock = f.blocks[oix]
        if len(O.insts) < 4:
            bix += 1
            continue
        oterm: IRInst = O.insts[len(O.insts) - 1]
        if oterm.op != "jump" or ir_inst_bb_targets(oterm)[0] != iix:
            bix += 1
            continue
        par: list[int] = ir_zero_list(nv_cur)
        par_has: list[int] = ir_zero_list(nv_cur)
        store_cnt: int = 0
        store_idx: int = -1
        u: int = -1
        reject: bool = False
        k: int = 0
        while k + 1 < len(O.insts):
            in_: IRInst = O.insts[k]
            if store_idx >= 0 and (in_.op == "load.slot" or in_.op == "store.slot"):
                if bce_slot_index(in_) == slot_s:
                    reject = True
                    break
            if in_.op == "store.slot" and bce_slot_index(in_) == slot_s:
                store_cnt += 1
                if store_cnt > 1:
                    reject = True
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
                p = pf_parity_const(ir_parse_int_text(in_.operands.immediate, "parity const.int"))
            elif in_.op == "load.slot":
                if bce_slot_index(in_) == slot_s:
                    p = PAR_ODD
            elif in_.op == "mov":
                if len(in_.uses) > 0:
                    av: int = in_.uses[0]
                    if av >= 0 and av < nv_cur and par_has[av] == 1:
                        p = par[av]
            elif in_.op == "convert":
                if pf_int_ty(in_.typ) and len(in_.uses) > 0:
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
        if reject or store_cnt != 1 or store_idx < 0 or u < 0:
            bix += 1
            continue
        if u >= nv_cur or par_has[u] == 0 or par[u] != PAR_EVEN:
            bix += 1
            continue
        if pf_def_index(O, u) < 0:
            bix += 1
            continue
        I: IRBlock = f.blocks[iix]
        if len(I.insts) != 4:
            bix += 1
            continue
        i0: IRInst = I.insts[0]
        i1: IRInst = I.insts[1]
        i2: IRInst = I.insts[2]
        i3: IRInst = I.insts[3]
        if i0.op != "load.slot" or not pf_int_ty(i0.typ):
            bix += 1
            continue
        slot_t: int = bce_slot_index(i0)
        if slot_t < 0 or slot_t >= len(f.slot_tys):
            bix += 1
            continue
        if not pf_int_ty(f.slot_tys[slot_t]):
            bix += 1
            continue
        if slot_t == slot_s:
            bix += 1
            continue
        if i1.op != "bin.add" or not pf_int_ty(i1.typ) or len(i1.uses) < 2:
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
        hix: int = ir_inst_bb_targets(i3)[0]
        if hix <= 0 or hix >= nb:
            bix += 1
            continue
        if hix == bix or hix == oix or hix == eix or hix == iix:
            bix += 1
            continue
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
        two: int = pf_pick_two(has, imm, blk, dom, oix, nv)
        add: list[IRInst] = []
        if two < 0:
            cst: IRInst = ir_make("const.int", nv_cur, "int", [], 2, 0)
            nv_cur += 1
            two = cst.dst
            add.append(cst)
        dv: IRInst = ir_make("bin.floordiv", nv_cur, "int", [u, two], -1, e1.line)
        nv_cur += 1
        add.append(dv)
        d_v: int = dv.dst
        st: IRInst = ir_make("store.slot", -1, "", [d_v], slot_s, e2.line)
        add.append(st)
        cl: IRInst = ir_make("load.slot", nv_cur, "int", [], slot_t, i0.line)
        nv_cur += 1
        add.append(cl)
        c_v: int = cl.dst
        ca: IRInst = ir_make("bin.add", nv_cur, "int", [c_v, two], -1, i1.line)
        nv_cur += 1
        add.append(ca)
        c2_v: int = ca.dst
        st2: IRInst = ir_make("store.slot", -1, "", [c2_v], slot_t, i2.line)
        add.append(st2)
        jm: IRInst = ir_make("jump", -1, "", [], hix, oterm.line)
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


def opt_pass_parity_fuse(m: IRModule) -> list[int]:
    """Fuse adjacent parity/modulo branch patterns across functions in ``m``.

    Mutates ``m`` in place and updates ``m.stats.parity``. Returns
    ``[fused, 0, 0, changed_funcs]``. Does not introduce RC operations.
    """
    fused: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = pf_function(m.funcs[fi], ir_function_analyses(m, fi))
        if n > 0:
            changed_funcs += 1
        fused += n
        fi += 1
    m.stats.parity[0] += fused
    m.stats.parity[3] += changed_funcs
    return [fused, 0, 0, changed_funcs]


def opt_parity_fuse_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_parity_fuse(m)
    return ir_emit_text(m)


def opt_parity_report(stats: OptStats) -> str:
    return ("opt=parity_fuse fused=" + str(stats.parity[0]) + " changed_funcs=" +
            str(stats.parity[3]))
