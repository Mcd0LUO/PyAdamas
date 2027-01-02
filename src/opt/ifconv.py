# Simple-diamond if-conversion for accumulator updates (`acc +/- delta`,
# supporting multiple independent int/u64 slot updates) with an empty else
# branch, followed by single-predecessor tail-block merging.

# Side-effect-free ops allowed inside the then block.
IFC_SAFE_OPS: list[str] = ["const.int", "const.float", "mov", "load.slot",
                           "load.global", "cmp.lt", "cmp.le", "cmp.gt",
                           "cmp.ge", "cmp.eq", "cmp.ne", "un.neg", "un.pos",
                           "un.bitnot", "un.not"]
IFC_SAFE_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                            "bin.or", "bin.xor"]
IFC_MAX_STORES: int = 4
IFC_MAX_INSTS: int = 24


def ifc_is_int64_ty(t: str) -> bool:
    return t == "int" or t == "u64"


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
        if ins.typ == "int" or ins.typ == "bool":
            return True
        if ins.typ == "u64" and len(ins.uses) >= 1:
            sv: int = ins.uses[0]
            if sv >= 0 and sv < len(vt):
                st: str = vt[sv]
                return st == "int" or st == "bool" or st == "u64"
        return False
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
    next_v: int = nv
    vt: list[str] = bce_vreg_tys(f)
    while len(vt) < nv:
        vt.append("")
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
        nt: int = len(T.insts)
        if nt < 2 or nt > IFC_MAX_INSTS:
            ci += 1
            continue
        tl: IRInst = T.insts[nt - 1]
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
        store_idxs: list[int] = []
        written_slots: list[int] = []
        ok: bool = True
        k: int = 0
        while k + 1 < nt:
            ins: IRInst = T.insts[k]
            if ins.op == "store.global":
                ok = False
                break
            if ins.op == "store.slot":
                s_idx: int = ifc_mem_idx(ins)
                w_dup: int = 0
                wi: int = 0
                while wi < len(written_slots):
                    if written_slots[wi] == s_idx:
                        w_dup = 1
                        break
                    wi += 1
                if w_dup == 1:
                    ok = False
                    break
                store_idxs.append(k)
                written_slots.append(s_idx)
                k += 1
                continue
            if not ifc_safe_inst(ins, vt):
                ok = False
                break
            k += 1
        n_st: int = len(store_idxs)
        if not ok or n_st == 0 or n_st > IFC_MAX_STORES:
            ci += 1
            continue
        is_acc_load: list[int] = ir_zero_list(nt)
        is_acc_bin: list[int] = ir_zero_list(nt)
        is_acc_store: list[int] = ir_zero_list(nt)
        st_load_i: list[int] = []
        st_bin_op: list[str] = []
        st_ty: list[str] = []
        st_delta_v: list[int] = []
        st_unit: list[int] = []
        si: int = 0
        while si < n_st:
            spos: int = store_idxs[si]
            st: IRInst = T.insts[spos]
            st_slot: int = written_slots[si]
            if len(st.uses) < 1:
                ok = False
                break
            vd_i: int = ifc_def_index_in_block(T, st.uses[0])
            if vd_i < 0 or vd_i >= spos or is_acc_bin[vd_i] == 1:
                ok = False
                break
            vd: IRInst = T.insts[vd_i]
            if vd.op != "bin.add" and vd.op != "bin.sub":
                ok = False
                break
            if not ifc_is_int64_ty(vd.typ):
                ok = False
                break
            if len(vd.uses) < 2:
                raise ValueError("ifconv: bin without two operands: " + vd.args)
            load_i: int = -1
            load_v: int = -1
            delta_v: int = -1
            side: int = 0
            while side < 2:
                opv: int = vd.uses[side]
                if opv < 0:
                    ok = False
                    break
                oi: int = ifc_def_index_in_block(T, opv)
                if oi >= 0 and oi < vd_i:
                    od: IRInst = T.insts[oi]
                    if od.op == "load.slot" and ifc_mem_idx(od) == st_slot:
                        if load_i >= 0 or is_acc_load[oi] == 1 or od.typ != vd.typ:
                            ok = False
                            break
                        load_i = oi
                        load_v = opv
                        side += 1
                        continue
                if delta_v >= 0:
                    ok = False
                    break
                delta_v = opv
                side += 1
            if not ok or load_i < 0 or delta_v < 0 or delta_v == load_v:
                ok = False
                break
            if vd.op == "bin.sub" and load_v != vd.uses[0]:
                ok = False
                break
            unit_mode: int = 0
            if delta_v < nv and has_c[delta_v] == 1:
                kv: int = vals_c[delta_v]
                if kv == 1:
                    unit_mode = 1 if vd.op == "bin.add" else -1
                elif kv == -1:
                    unit_mode = -1 if vd.op == "bin.add" else 1
            if unit_mode == 0:
                if delta_v >= len(vt) or vt[delta_v] != vd.typ:
                    ok = False
                    break
            is_acc_load[load_i] = 1
            is_acc_bin[vd_i] = 1
            is_acc_store[spos] = 1
            st_load_i.append(load_i)
            st_bin_op.append(vd.op)
            st_ty.append(vd.typ)
            st_delta_v.append(delta_v)
            st_unit.append(unit_mode)
            si += 1
        if not ok:
            ci += 1
            continue
        # Ensure helper instructions do not read any mutated slot or consume acc triples.
        k = 0
        while k + 1 < nt:
            ins = T.insts[k]
            if is_acc_load[k] == 0 and is_acc_bin[k] == 0 and is_acc_store[k] == 0:
                if ins.op == "load.slot":
                    rs: int = ifc_mem_idx(ins)
                    wi = 0
                    while wi < len(written_slots):
                        if written_slots[wi] == rs:
                            ok = False
                            break
                        wi += 1
                    if not ok:
                        break
                ui: int = 0
                while ui < len(ins.uses):
                    uv: int = ins.uses[ui]
                    di: int = ifc_def_index_in_block(T, uv)
                    if di >= 0 and (is_acc_load[di] == 1 or is_acc_bin[di] == 1):
                        ok = False
                        break
                    ui += 1
                if not ok:
                    break
            k += 1
        if not ok:
            ci += 1
            continue
        need_mask: int = 0
        si = 0
        while si < n_st:
            if st_unit[si] == 0:
                need_mask = 1
            si += 1
        C.insts.pop()
        k = 0
        while k + 1 < nt:
            if is_acc_load[k] == 0 and is_acc_bin[k] == 0 and is_acc_store[k] == 0:
                C.insts.append(ir_inst_clone(T.insts[k]))
            k += 1
        mask_i: int = -1
        if need_mask == 1:
            zv: int = next_v
            next_v += 1
            vt.append("int")
            C.insts.append(ir_make("const.int", zv, "int", [], 0, 0))
            mask_i = next_v
            next_v += 1
            vt.append("int")
            C.insts.append(ir_make("bin.sub", mask_i, "int", [zv, cond], -1, 0))
        si = 0
        while si < n_st:
            ty_s: str = st_ty[si]
            load_acc: IRInst = ir_inst_clone(T.insts[st_load_i[si]])
            C.insts.append(load_acc)
            res_v: int = next_v
            next_v += 1
            vt.append(ty_s)
            if st_unit[si] != 0:
                cl_op: str = "bin.add" if st_unit[si] == 1 else "bin.sub"
                C.insts.append(ir_make(cl_op, res_v, ty_s, [load_acc.dst, cond], -1, 0))
            else:
                mv_v: int = res_v
                res_v = next_v
                next_v += 1
                vt.append(ty_s)
                C.insts.append(ir_make("bin.and", mv_v, ty_s, [st_delta_v[si], mask_i], -1, 0))
                C.insts.append(ir_make(st_bin_op[si], res_v, ty_s, [load_acc.dst, mv_v], -1, 0))
            sj: IRInst = ir_inst_clone(T.insts[store_idxs[si]])
            sj.uses = [res_v]
            ir_inst_rebuild(sj)
            C.insts.append(sj)
            si += 1
        C.insts.append(ir_make("jump", -1, "", [], mb, 0))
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
