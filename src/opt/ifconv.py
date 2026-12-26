# Simple-diamond if-conversion for accumulator updates (`acc +/- 1`) with an
# empty else branch, followed by single-predecessor tail-block merging.

# Side-effect-free ops allowed inside the then block.
IFC_SAFE_OPS: list[str] = ["const.int", "const.float", "mov", "load.slot",
                           "load.global", "cmp.lt", "cmp.le", "cmp.gt",
                           "cmp.ge", "cmp.eq", "cmp.ne", "un.neg", "un.pos",
                           "un.bitnot", "un.not"]
IFC_SAFE_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                            "bin.or", "bin.xor"]


def ifc_safe_inst(ins: IRInst, vt: list[str]) -> bool:
    if licm_may_raise(ins, vt):
        return False
    if ir_op_in(IFC_SAFE_OPS, ins.op) == 1:
        return True
    if ir_op_in(IFC_SAFE_BINS, ins.op) == 1:
        if ins.typ == "":
            return False
        return ins.typ != "float"
    if ins.op == "convert":
        return (ins.typ == "int" or ins.typ == "bool")
    return False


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


def ifc_const_value(ins: IRInst) -> int:
    return ir_parse_int_text(ins.operands.immediate, "ifconv const.int")


def ifc_def_index_in_block(b: IRBlock, v: int) -> int:
    i: int = 0
    while i < len(b.insts):
        if b.insts[i].dst == v:
            return i
        i += 1
    return -1


# Count explicit jump/branch edges only (fallthrough excluded).
def ifc_build_pred_counts(f: IRFunc) -> list[int]:
    nb: int = len(f.blocks)
    preds: list[int] = ir_zero_list(nb)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        if insts:
            t: IRInst = insts[len(insts) - 1]
            if t.op == "jump":
                tg: int = ir_inst_bb_targets(t)[0]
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


def ifc_mem_idx(ins: IRInst) -> int:
    if ins.op in ("load.slot", "store.slot"):
        return ins.operands.slot
    return ins.operands.global_id




def ifc_function(f: IRFunc) -> list[int]:
    converted: int = 0
    merged_n: int = 0
    if ir_func_has_handlers(f) == 1:
        return [0, 0, 0]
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
        if tl.op != "jump" or ir_inst_bb_targets(tl)[0] != mb:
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
        store_i: int = -1
        ok: bool = True
        k: int = 0
        while k + 1 < len(T.insts):
            ins: IRInst = T.insts[k]
            is_store: int = 1 if (ins.op == "store.slot" or ins.op == "store.global") else 0
            if is_store == 1:
                if store_i >= 0:
                    ok = False
                    break
                store_i = k
                k += 1
                continue
            if not ifc_safe_inst(ins, vt):
                ok = False
                break
            k += 1
        if not ok or store_i < 0:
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
        have_k: bool = False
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
                        ok = False
                        break
                    same: int = 1 if ((od.op == "load.global") == (st_global == 1)) else 0
                    if same == 0 or ifc_mem_idx(od) != st_idx:
                        ok = False
                        break
                    if od.typ == "" or od.typ == "float":
                        ok = False
                        break
                    load_v = opv
                    side += 1
                    continue
            if opv >= nv or has_c[opv] == 0:
                ok = False
                break
            if have_k:
                ok = False
                break
            kv = vals_c[opv]
            have_k = True
            side += 1
        if not ok or load_v < 0 or not have_k:
            ci += 1
            continue
        if kv != 1 and kv != -1:
            ci += 1
            continue
        if vd.op == "bin.sub" and load_v != vd.uses[0]:
            ci += 1
            continue
        load_acc: IRInst = ir_inst_clone(T.insts[ifc_def_index_in_block(T, load_v)])
        plus: int = 1 if ((vd.op == "bin.add") == (kv == 1)) else 0
        cl_op: str = "bin.add" if plus == 1 else "bin.sub"
        cl: IRInst = ir_make(cl_op, nv + converted, "int", [load_acc.dst, cond], -1, 0)
        vt.append("int")
        sj: IRInst = ir_inst_clone(st)
        sj.uses = [cl.dst]
        ir_inst_rebuild(sj)
        jmp: IRInst = ir_make("jump", -1, "", [], mb, 0)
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
    # Merge single-predecessor fall-through tail blocks.
    merged: bool = True
    while merged:
        merged = False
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
            mb2: int = ir_inst_bb_targets(t)[0]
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
            merged = True
            merged_n += 1
            changed = 1
            ci += 1
    return [converted, merged_n, changed]


def opt_pass_ifconv(m: IRModule) -> list[int]:
    """If-convert eligible conditional accumulator updates into branchless form.

    Mutates ``m`` in place and updates ``m.stats.ifconv``. Returns
    ``[converted, merged, 0, changed_funcs]``. Does not introduce RC operations.
    """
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
    m.stats.ifconv[0] += converted
    m.stats.ifconv[1] += merged
    m.stats.ifconv[3] += changed_funcs
    return [converted, merged, 0, changed_funcs]


def opt_ifconv_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_ifconv(m)
    return ir_emit_text(m)


def opt_ifconv_report(stats: OptStats) -> str:
    return ("opt=ifconv converted=" + str(stats.ifconv[0]) + " merged=" +
            str(stats.ifconv[1]) + " changed_funcs=" + str(stats.ifconv[3]))
