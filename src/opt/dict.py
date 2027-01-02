# Dict fusion passes:
#   - dict_bump: fuse contiguous d[k] = d.get(k, def) + delta into pa_dict_bump.
#   - dict_tryget: fuse contains+get into pa_dict_try_get with a borrowed value
#     slot, then fuse try_get diamonds into pa_dict_bump.
# Text IR omits DictTryGet's writeback slot, so diamond fusion recovers it from
# the unique load.slot in the then arm and verifies no other access exists.

DH_RT_GET_OR: str = "pa_dict_get_or"
DH_RT_DICT_SET: str = "pa_dict_set"
DH_RT_RC_INC: str = "pa_rc_inc"
DH_RT_RC_INC_UNKNOWN: str = "pa_rc_inc_unknown"
DH_RT_CONTAINS: str = "pa_dict_contains"
DH_RT_DICT_GET: str = "pa_dict_get"
DH_RT_TRY_GET: str = "pa_dict_try_get"
DH_RT_BUMP: str = "pa_dict_bump"

DH_ARM_STRAIGHT_OPS: list[str] = ["load.slot", "load.global", "const.int",
                                  "const.float", "const.str", "const.none", "mov"]

DH_PURE_OPS: list[str] = ["load.slot", "load.global", "const.int", "const.float",
                          "const.str", "const.none", "mov", "convert", "len"]

DH_INT64_MAX: int = 9223372036854775807


def dh_rt_name(ins: IRInst) -> str:
    return ins.operands.symbol




def dh_mem_slot(ins: IRInst) -> int:
    return ins.operands.slot


def dh_global_idx(ins: IRInst) -> int:
    return ins.operands.global_id




# Wrap to signed 64-bit (split 2^64 to avoid overflowing i64 literals).
def dh_wrap_i64(v: int) -> int:
    if v > DH_INT64_MAX:
        return v - DH_INT64_MAX - DH_INT64_MAX - 2
    if v < -DH_INT64_MAX - 1:
        return v + DH_INT64_MAX + DH_INT64_MAX + 2
    return v


def dh_slot_of(f: IRFunc, v: int) -> int:
    if v < 0:
        return -1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            if insts[ii].dst == v and insts[ii].op == "load.slot":
                return dh_mem_slot(insts[ii])
            ii += 1
        bi += 1
    return -1


def dh_global_of(f: IRFunc, v: int) -> int:
    if v < 0:
        return -1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            if insts[ii].dst == v and insts[ii].op == "load.global":
                return dh_global_idx(insts[ii])
            ii += 1
        bi += 1
    return -1


def dh_same_slot_only(f: IRFunc, x: int, y: int) -> bool:
    if x == y:
        return True
    a: int = dh_slot_of(f, x)
    c: int = dh_slot_of(f, y)
    if a >= 0 and a == c:
        return True
    return False


def dh_same_slot(f: IRFunc, x: int, y: int) -> bool:
    if x == y:
        return True
    a: int = dh_slot_of(f, x)
    c: int = dh_slot_of(f, y)
    if a >= 0 and a == c:
        return True
    ga: int = dh_global_of(f, x)
    gc: int = dh_global_of(f, y)
    if ga >= 0 and ga == gc:
        return True
    return False


def dh_int_or_unknown(t: str) -> bool:
    if t == "":
        return True
    if t in ("int", "bool", "unknown"):
        return True
    return ir_find_sub(t, " | ") >= 0


def dh_pure_op(ins: IRInst) -> bool:
    op: str = ins.op
    if ir_op_in(DH_PURE_OPS, op) == 1:
        return True
    if len(op) >= 4 and op.startswith("bin."):
        return True
    if len(op) >= 3 and op.startswith("un."):
        return True
    if len(op) >= 4 and op.startswith("cmp."):
        return True
    return False


# Explicit jump/branch edges only; branch to the same target counts twice.
def dh_pred_counts(f: IRFunc) -> list[int]:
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
                k: int = 0
                while k < len(tg2):
                    if tg2[k] >= 0 and tg2[k] < nb:
                        preds[tg2[k]] += 1
                    k += 1
        bi += 1
    return preds


def dh_used_outside_block(f: IRFunc, v: int, bi: int) -> bool:
    if v < 0:
        return False
    bj: int = 0
    while bj < len(f.blocks):
        if bj != bi:
            insts: list[IRInst] = f.blocks[bj].insts
            ii: int = 0
            while ii < len(insts):
                k: int = 0
                while k < len(insts[ii].uses):
                    if insts[ii].uses[k] == v:
                        return True
                    k += 1
                ii += 1
        bj += 1
    return False


def dh_vreg_tys(f: IRFunc, nv: int) -> list[str]:
    vt: list[str] = []
    i: int = 0
    while i < nv:
        vt.append("")
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                vt[ins.dst] = ins.typ
            ii += 1
        bi += 1
    return vt


# True iff v is only defined/used at instruction indices in pos within block bi.
def dh_pos_in(pos: list[int], p: int) -> int:
    for item in pos:
        if item == p:
            return 1
    return 0


def dh_only_used_by(f: IRFunc, v: int, bi: int, pos: list[int]) -> bool:
    if v < 0:
        return True
    bj: int = 0
    while bj < len(f.blocks):
        insts: list[IRInst] = f.blocks[bj].insts
        ii: int = 0
        while ii < len(insts):
            ok: int = 0
            if bj == bi:
                ok = dh_pos_in(pos, ii)
            if ok == 0:
                if insts[ii].dst == v:
                    return False
                k: int = 0
                while k < len(insts[ii].uses):
                    if insts[ii].uses[k] == v:
                        return False
                    k += 1
            ii += 1
        bj += 1
    return True


def dh_dict_val_is_int(t: str) -> bool:
    if len(t) < 7 or not t.startswith("dict["):
        return False
    if t[len(t) - 1] != "]":
        return False
    parts: list[str] = ir_split_top_commas(t[5:len(t) - 1])
    if len(parts) != 2:
        return False
    return parts[1] == "int"


def dh_bump_const_map(f: IRFunc) -> tuple[list[int], list[int]]:
    nv: int = ir_func_vreg_count(f)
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
                vals[ins.dst] = ir_parse_int_text(ins.operands.immediate, "opt_dict const.int")
            ii += 1
        bi += 1
    return (has, vals)


def dh_bump_function(f: IRFunc, allow_any_global: bool) -> int:
    changed: int = 0
    has_c: list[int] = []
    vals_c: list[int] = []
    vt: list[str] = []
    bi: int = 0
    while bi < len(f.blocks):
        ins: list[IRInst] = f.blocks[bi].insts
        i: int = 0
        while i + 5 < len(ins):
            get: IRInst = ins[i]
            if not (get.op == "call.rt" and dh_rt_name(get) == DH_RT_GET_OR and len(get.uses) == 3):
                i += 1
                continue
            add: IRInst = ins[i + 1]
            is_any_add: bool = False
            delta_v: int = -1
            if add.op == "bin.add" and len(add.uses) == 2 and add.uses[0] == get.dst and dh_int_or_unknown(add.typ):
                delta_v = add.uses[1]
            elif (add.op == "call.rt" and dh_rt_name(add) == "pa_any_arith" and
                  len(add.uses) == 5 and add.uses[1] == get.dst):
                if len(has_c) == 0:
                    cm: tuple[list[int], list[int]] = dh_bump_const_map(f)
                    has_c = cm[0]
                    vals_c = cm[1]
                    vt = dh_vreg_tys(f, len(has_c))
                opv: int = add.uses[0]
                da_v: int = add.uses[3]
                db_v: int = add.uses[4]
                def_v: int = get.uses[2]
                dv: int = add.uses[2]
                if (opv >= 0 and opv < len(has_c) and has_c[opv] == 1 and vals_c[opv] == 0 and
                        da_v >= 0 and da_v < len(has_c) and has_c[da_v] == 1 and vals_c[da_v] == 120 and
                        db_v >= 0 and db_v < len(has_c) and has_c[db_v] == 1 and vals_c[db_v] == 105 and
                        def_v >= 0 and def_v < len(vt) and vt[def_v] == "int" and
                        dv >= 0 and dv < len(vt) and vt[dv] == "int"):
                    is_any_add = True
                    delta_v = dv
                else:
                    i += 1
                    continue
            else:
                i += 1
                continue
            cur: int = i + 2
            temp_i: int = -1
            if (is_any_add and cur < len(ins) and ins[cur].op == "call.rt" and
                    dh_rt_name(ins[cur]) == "pa_rc_temp_unknown" and
                    len(ins[cur].uses) == 1 and ins[cur].uses[0] == add.dst):
                temp_i = cur
                cur += 1
            if cur + 3 >= len(ins):
                i += 1
                continue
            ld1: IRInst = ins[cur]
            ld2: IRInst = ins[cur + 1]
            inck: IRInst = ins[cur + 2]
            incv_i: int = -1
            set_i: int = cur + 3
            if cur + 4 < len(ins):
                cand: IRInst = ins[cur + 3]
                if (cand.op == "call.rt" and len(cand.uses) == 1 and
                        (dh_rt_name(cand) == DH_RT_RC_INC_UNKNOWN or
                         dh_rt_name(cand) == DH_RT_RC_INC) and
                        cand.uses[0] == add.dst):
                    incv_i = cur + 3
                    set_i = cur + 4
            if set_i >= len(ins):
                i += 1
                continue
            set_ins: IRInst = ins[set_i]
            match: bool = True
            if ld1.op != "load.slot" and ld1.op != "load.global":
                match = False
            if ld2.op != "load.slot" and ld2.op != "load.global":
                match = False
            if is_any_add and not allow_any_global and (ld1.op == "load.global" or ld2.op == "load.global"):
                match = False
            if match:
                if not (inck.op == "call.rt" and dh_rt_name(inck) == DH_RT_RC_INC and
                        len(inck.uses) == 1):
                    match = False
            if match:
                if not (set_ins.op == "call.rt" and dh_rt_name(set_ins) == DH_RT_DICT_SET and
                        len(set_ins.uses) == 3 and set_ins.uses[2] == add.dst):
                    match = False
            if match:
                same_fn: bool = dh_same_slot(f, get.uses[0], set_ins.uses[0]) if is_any_add else dh_same_slot_only(f, get.uses[0], set_ins.uses[0])
                if not same_fn:
                    match = False
            if match:
                same_k: bool = dh_same_slot(f, get.uses[1], set_ins.uses[1]) if is_any_add else dh_same_slot_only(f, get.uses[1], set_ins.uses[1])
                if not same_k:
                    match = False
            if match:
                same_inc: bool = dh_same_slot(f, inck.uses[0], set_ins.uses[1]) if is_any_add else dh_same_slot_only(f, inck.uses[0], set_ins.uses[1])
                if not same_inc:
                    match = False
            if match:
                if not dh_same_slot(f, ld1.dst, set_ins.uses[0]) or not dh_same_slot(f, ld2.dst, set_ins.uses[1]):
                    match = False
            if not match:
                i += 1
                continue
            allowed: list[int] = [i, i + 1, cur, cur + 1, cur + 2, set_i]
            if temp_i >= 0:
                allowed.append(temp_i)
            if incv_i >= 0:
                allowed.append(incv_i)
            if not dh_only_used_by(f, get.dst, bi, allowed):
                i += 1
                continue
            if not dh_only_used_by(f, add.dst, bi, allowed):
                i += 1
                continue
            # Keep ld1/ld2 because pa_dict_bump consumes their dst vregs.
            bump: IRInst = ir_void_runtime(DH_RT_BUMP, [ld1.dst, ld2.dst, get.uses[2], delta_v])
            ins[i] = ld1
            ins[i + 1] = ld2
            ins[i + 2] = bump
            erase_end: int = set_i + 1
            popn: int = erase_end - (i + 3)
            k: int = 0
            while k < popn:
                ins.pop(i + 3)
                k += 1
            changed += 1
            i += 3
        bi += 1
    return changed


def dh_tryget_function(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    types: list[str] = []
    preds: list[int] = dh_pred_counts(f)
    changed: int = 0
    bi: int = 0
    while bi < nb:
        ins: list[IRInst] = f.blocks[bi].insts
        if len(ins) < 2:
            bi += 1
            continue
        br: IRInst = ins[len(ins) - 1]
        if br.op != "branch":
            bi += 1
            continue
        tg: list[int] = ir_inst_bb_targets(br)
        T: int = tg[0]
        if T < 0 or T >= nb or T == bi or T == tg[1]:
            bi += 1
            continue
        if preds[T] != 1:
            bi += 1
            continue
        if len(br.uses) < 1:
            bi += 1
            continue
        cond: int = br.uses[0]
        ci: int = -1
        i: int = len(ins) - 2
        while i >= 0:
            x: IRInst = ins[i]
            if (x.dst == cond and x.op == "call.rt" and
                    dh_rt_name(x) == DH_RT_CONTAINS and len(x.uses) == 2):
                ci = i
                break
            i -= 1
        if ci < 0:
            bi += 1
            continue
        # Only pure ops may lie between contains and branch so the dict cannot mutate.
        tail_pure: bool = True
        k: int = ci + 1
        while k + 1 < len(ins):
            if not dh_pure_op(ins[k]):
                tail_pure = False
                break
            k += 1
        if not tail_pure:
            bi += 1
            continue
        tins: list[IRInst] = f.blocks[T].insts
        gi: int = -1
        k = 0
        while k < len(tins):
            if (tins[k].op == "call.rt" and dh_rt_name(tins[k]) == DH_RT_DICT_GET and
                    len(tins[k].uses) == 2):
                gi = k
                break
            if not dh_pure_op(tins[k]):
                break
            k += 1
        if gi < 0:
            bi += 1
            continue
        # Only build the type index for functions with a fusion candidate.
        if len(types) == 0:
            types = dh_vreg_tys(f, ir_func_vreg_count(f))
        base: int = tins[gi].uses[0]
        if base < 0 or base >= len(types) or types[base] == "unknown" or types[base] == "":
            bi += 1
            continue
        cont: IRInst = ins[ci]
        getx: IRInst = tins[gi]
        if not dh_same_slot(f, cont.uses[0], getx.uses[0]):
            bi += 1
            continue
        if not dh_same_slot(f, cont.uses[1], getx.uses[1]):
            bi += 1
            continue
        # Borrowed value slot; empty type becomes "unknown".
        slot_ty: str = getx.typ
        if slot_ty == "":
            slot_ty = "unknown"
        s: int = len(f.slot_tys)
        f.slot_tys.append(slot_ty)
        cont.operands.symbol = DH_RT_TRY_GET
        cont.uses = cont.uses[:2]
        ir_inst_rebuild(cont)
        cont.rw_slot = s
        ir_reset_inst(getx, "load.slot", getx.dst)
        getx.operands.slot = s
        ir_inst_rebuild(getx)
        changed += 1
        bi += 1
    return changed


# Returns [ok, set_pos, const_val, slot]; slot is only populated for the then arm.
def dh_parse_arm(f: IRFunc, arm: list[IRInst], vt: list[str], has: list[int],
                 vals: list[int], is_then: int) -> list[int]:
    n: int = len(arm)
    if n < 2:
        return [0, 0, 0, -1]
    set_ins: IRInst = arm[n - 2]
    if not (set_ins.op == "call.rt" and dh_rt_name(set_ins) == DH_RT_DICT_SET and
            len(set_ins.uses) == 3):
        return [0, 0, 0, -1]
    v: int = set_ins.uses[2]
    # Value must be statically int (bump hit path uses i64 addition).
    if v < 0 or v >= len(vt):
        return [0, 0, 0, -1]
    if vt[v] != "int":
        return [0, 0, 0, -1]
    old_pos: int = -1
    add_v: int = -1
    i: int = 0
    while i < n - 2:
        inx: IRInst = arm[i]
        if inx.op == "call.rt" and dh_rt_name(inx) == DH_RT_RC_INC and len(inx.uses) == 1:
            # Allow only RcInc on a value defined earlier in this arm.
            a: int = inx.uses[0]
            key_ok: bool = False
            j: int = 0
            while j < i:
                if arm[j].dst == a:
                    key_ok = True
                    break
                j += 1
            if not key_ok:
                return [0, 0, 0, -1]
            i += 1
            continue
        op: str = inx.op
        is_bin: bool = False
        if len(op) >= 4 and op.startswith("bin."):
            is_bin = True
        if is_bin:
            if is_then == 0 or inx.dst != v:
                return [0, 0, 0, -1]
        elif ir_op_in(DH_ARM_STRAIGHT_OPS, op) == 0:
            return [0, 0, 0, -1]
        if is_then == 1 and is_bin and inx.dst == v:
            if add_v != -1:
                return [0, 0, 0, -1]
            add_v = inx.dst
        i += 1
    if is_then == 0:
        if has[v] == 0:
            return [0, 0, 0, -1]
        return [1, n - 2, vals[v], -1]
    if add_v == -1:
        return [0, 0, 0, -1]
    ai: int = -1
    i = 0
    while i + 2 < n:
        if arm[i].dst == add_v:
            ai = i
            break
        i += 1
    if ai < 0:
        return [0, 0, 0, -1]
    add: IRInst = arm[ai]
    if add.op != "bin.add":
        return [0, 0, 0, -1]
    if add.typ != "int":
        return [0, 0, 0, -1]
    if len(add.uses) != 2:
        return [0, 0, 0, -1]
    old_v: int = -1
    cst_v: int = -1
    old_pos = -1
    side: int = 0
    while side < 2:
        opv: int = add.uses[side]
        di: int = -1
        j: int = 0
        while j < n - 2:
            if arm[j].dst == opv:
                di = j
                break
            j += 1
        if di >= 0 and arm[di].op == "load.slot":
            if old_v != -1:
                return [0, 0, 0, -1]
            old_v = opv
            old_pos = di
        else:
            if cst_v != -1:
                return [0, 0, 0, -1]
            cst_v = opv
        side += 1
    if old_v < 0 or cst_v < 0:
        return [0, 0, 0, -1]
    if cst_v >= len(has):
        return [0, 0, 0, -1]
    if has[cst_v] == 0:
        return [0, 0, 0, -1]
    # Recover borrowed slot S and require it to be loaded exactly once in the arm.
    s: int = dh_mem_slot(arm[old_pos])
    if s < 0:
        return [0, 0, 0, -1]
    cnt: int = 0
    j = 0
    while j < n - 2:
        if arm[j].op == "load.slot" and dh_mem_slot(arm[j]) == s:
            cnt += 1
        j += 1
    if cnt != 1:
        return [0, 0, 0, -1]
    return [1, n - 2, vals[cst_v], s]


def dh_count_function(f: IRFunc) -> int:
    if ir_func_has_handlers(f) == 1:
        return 0
    nb: int = len(f.blocks)
    if nb < 4:
        return 0
    preds: list[int] = dh_pred_counts(f)
    nv: int = ir_func_vreg_count(f)
    vt: list[str] = dh_vreg_tys(f, nv)
    has: list[int] = ir_zero_list(nv)
    vals: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "const.int" and ins.dst >= 0 and ins.dst < nv:
                has[ins.dst] = 1
                vals[ins.dst] = ir_parse_int_text(ins.operands.immediate, "opt_dict const.int")
            ii += 1
        bi += 1
    changed: int = 0
    ci: int = 0
    while ci < nb:
        C: IRBlock = f.blocks[ci]
        cn: int = len(C.insts)
        if cn < 3:
            ci += 1
            continue
        br: IRInst = C.insts[cn - 1]
        if br.op != "branch":
            ci += 1
            continue
        tg: list[int] = ir_inst_bb_targets(br)
        T: int = tg[0]
        F: int = tg[1]
        if T < 0 or F < 0 or T >= nb or F >= nb:
            ci += 1
            continue
        if T == F or T == ci or F == ci:
            ci += 1
            continue
        if preds[T] != 1 or preds[F] != 1:
            ci += 1
            continue
        call: IRInst = C.insts[cn - 2]
        if not (call.op == "call.rt" and dh_rt_name(call) == DH_RT_TRY_GET and
                len(call.uses) == 2 and len(br.uses) >= 1 and call.dst == br.uses[0]):
            ci += 1
            continue
        a0: int = call.uses[0]
        a1: int = call.uses[1]
        if a0 < 0 or a0 >= len(vt):
            ci += 1
            continue
        if not dh_dict_val_is_int(vt[a0]):
            ci += 1
            continue
        # Primitive keys only (str/bytes/int/bool) to avoid user dunder side effects.
        if a1 < 0 or a1 >= len(vt):
            ci += 1
            continue
        kty: str = vt[a1]
        if kty not in ("str", "bytes", "int", "bool"):
            ci += 1
            continue
        cond: int = call.dst
        if dh_used_outside_block(f, cond, ci):
            ci += 1
            continue
        TB: IRBlock = f.blocks[T]
        FB: IRBlock = f.blocks[F]
        if len(TB.insts) < 2 or len(FB.insts) < 2:
            ci += 1
            continue
        tterm: IRInst = TB.insts[len(TB.insts) - 1]
        fterm: IRInst = FB.insts[len(FB.insts) - 1]
        if tterm.op != "jump" or fterm.op != "jump":
            ci += 1
            continue
        tM: int = ir_inst_bb_targets(tterm)[0]
        fM: int = ir_inst_bb_targets(fterm)[0]
        if tM != fM:
            ci += 1
            continue
        M: int = tM
        if M < 0 or M >= nb or M == ci or M == T or M == F:
            ci += 1
            continue
        ta: list[int] = dh_parse_arm(f, TB.insts, vt, has, vals, 1)
        fa: list[int] = dh_parse_arm(f, FB.insts, vt, has, vals, 0)
        if ta[0] == 0 or fa[0] == 0:
            ci += 1
            continue
        s: int = ta[3]
        # Borrowed slot S must not be accessed outside the then arm.
        slot_ok: bool = True
        bj: int = 0
        while bj < nb and slot_ok:
            insts2: list[IRInst] = f.blocks[bj].insts
            ii = 0
            while ii < len(insts2):
                op2: str = insts2[ii].op
                if op2 in ("load.slot", "store.slot"):
                    if dh_mem_slot(insts2[ii]) == s:
                        in_t: bool = False
                        if bj == T:
                            in_t = True
                        if not in_t or op2 != "load.slot":
                            slot_ok = False
                            break
                ii += 1
            bj += 1
        if not slot_ok:
            ci += 1
            continue
        # RcInc in either arm may only retain the key (bump borrows the key).
        rc_ok: bool = True
        pas: int = 0
        while pas < 2 and rc_ok:
            arm: list[IRInst] = TB.insts
            if pas == 1:
                arm = FB.insts
            ii = 0
            while ii + 1 < len(arm):
                x2: IRInst = arm[ii]
                if x2.op == "call.rt" and dh_rt_name(x2) == DH_RT_RC_INC and len(x2.uses) == 1:
                    if not dh_same_slot(f, x2.uses[0], a1):
                        rc_ok = False
                        break
                ii += 1
            pas += 1
        if not rc_ok:
            ci += 1
            continue
        tset: IRInst = TB.insts[ta[1]]
        fset: IRInst = FB.insts[fa[1]]
        if not dh_same_slot(f, tset.uses[0], a0):
            ci += 1
            continue
        if not dh_same_slot(f, tset.uses[1], a1):
            ci += 1
            continue
        if not dh_same_slot(f, fset.uses[0], a0):
            ci += 1
            continue
        if not dh_same_slot(f, fset.uses[1], a1):
            ci += 1
            continue
        # Definitions in either arm must not escape (both blocks are emptied).
        defs_ok: bool = True
        pas = 0
        while pas < 2 and defs_ok:
            arm = TB.insts
            arm_bi: int = T
            if pas == 1:
                arm = FB.insts
                arm_bi = F
            ii = 0
            while ii + 1 < len(arm):
                dv: int = arm[ii].dst
                if dv != -1 and dh_used_outside_block(f, dv, arm_bi):
                    defs_ok = False
                    break
                ii += 1
            pas += 1
        if not defs_ok:
            ci += 1
            continue
        # pre = default - delta (mod 2^64), so miss inserts pre + delta == default.
        pre: int = dh_wrap_i64(fa[2] - ta[2])
        vpre: int = nv
        cpre: IRInst = ir_make("const.int", vpre, "int", [], pre, 0)
        vdel: int = nv + 1
        cdel: IRInst = ir_make("const.int", vdel, "int", [], ta[2], 0)
        bump: IRInst = ir_void_runtime(DH_RT_BUMP, [a0, a1, vpre, vdel])
        jmp: IRInst = ir_make("jump", -1, "", [], M, 0)
        C.insts.pop()
        C.insts.pop()
        C.insts.append(cpre)
        C.insts.append(cdel)
        C.insts.append(bump)
        C.insts.append(jmp)
        while len(TB.insts) > 0:
            TB.insts.pop()
        while len(FB.insts) > 0:
            FB.insts.pop()
        preds[T] -= 1
        preds[F] -= 1
        preds[M] -= 1
        changed += 1
        nv += 2
        vt.append("int")
        vt.append("int")
        ci += 1
    return changed


# Fuse pa_bytes_slice(buf, lo, hi, 1|None) feeding only pa_dict_bump(dict[bytes, int], tok, pre, delta)
# into pa_dict_bump_bytes_range so hits allocate and copy nothing.
def dh_is_slice_step_one(has: list[int], vals: list[int], v: int) -> bool:
    if v < 0 or v >= len(has) or has[v] == 0:
        return False
    return vals[v] == 1 or vals[v] == (-9223372036854775807 - 1)


def dh_is_rc_temp_op(ins: IRInst) -> bool:
    if ins.op != "call.rt" or len(ins.uses) != 1:
        return False
    nm: str = dh_rt_name(ins)
    return nm in ("pa_rc_temp", "pa_rc_temp_take", "pa_rc_inc", "pa_rc_dec")


def dh_slice_range_bump_function(f: IRFunc) -> int:
    if ir_func_has_handlers(f) == 1:
        return 0
    nb: int = len(f.blocks)
    nv: int = ir_func_vreg_count(f)
    vt: list[str] = dh_vreg_tys(f, nv)
    cm: tuple[list[int], list[int]] = dh_bump_const_map(f)
    has: list[int] = cm[0]
    vals: list[int] = cm[1]
    ns: int = len(f.slot_tys)
    addr_taken: list[int] = ir_zero_list(ns)
    bi: int = 0
    while bi < nb:
        for ins in f.blocks[bi].insts:
            if ins.op == "slot.addr":
                s0: int = dh_mem_slot(ins)
                if s0 >= 0 and s0 < ns:
                    addr_taken[s0] = 1
        bi += 1
    changed: int = 0
    bi = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        k: int = 0
        while k < len(insts):
            bump: IRInst = insts[k]
            if not (bump.op == "call.rt" and dh_rt_name(bump) == DH_RT_BUMP and len(bump.uses) == 4):
                k += 1
                continue
            d_v: int = bump.uses[0]
            k_v: int = bump.uses[1]
            if d_v < 0 or d_v >= len(vt) or vt[d_v] != "dict[bytes, int]":
                k += 1
                continue
            # Case A: k_v is directly the dst of pa_bytes_slice in this block.
            sl_i: int = -1
            p: int = k - 1
            while p >= 0:
                if insts[p].dst == k_v and insts[p].op == "call.rt" and dh_rt_name(insts[p]) == "pa_bytes_slice" and len(insts[p].uses) == 4:
                    sl_i = p
                    break
                p -= 1
            if sl_i >= 0:
                sl: IRInst = insts[sl_i]
                if not dh_is_slice_step_one(has, vals, sl.uses[3]):
                    k += 1
                    continue
                ok_a: bool = True
                drop_a: list[int] = [sl_i]
                mid: int = sl_i + 1
                while mid < k:
                    mi: IRInst = insts[mid]
                    if mi.op == "store.slot" or mi.op == "store.global" or mi.op == "slot.addr":
                        ok_a = False
                        break
                    if mi.op.startswith("call") and not (dh_is_rc_temp_op(mi) or (mi.op == "call.rt" and dh_rt_name(mi) in ("pa_rc_mark", "pa_rc_cleanup"))):
                        ok_a = False
                        break
                    if dh_is_rc_temp_op(mi) and mi.uses[0] == k_v:
                        drop_a.append(mid)
                    mid += 1
                if ok_a and dh_only_used_by(f, k_v, bi, drop_a + [k]):
                    buf_v: int = sl.uses[0]
                    lo_v: int = sl.uses[1]
                    hi_v: int = sl.uses[2]
                    pre_v: int = bump.uses[2]
                    del_v: int = bump.uses[3]
                    insts[k] = ir_void_runtime("pa_dict_bump_bytes_range", [d_v, buf_v, lo_v, hi_v, pre_v, del_v])
                    dmask: list[int] = ir_zero_list(len(insts))
                    for di in drop_a:
                        dmask[di] = 1
                    nin: list[IRInst] = []
                    ii: int = 0
                    while ii < len(insts):
                        if dmask[ii] == 0:
                            nin.append(insts[ii])
                        ii += 1
                    f.blocks[bi].insts = nin
                    insts = nin
                    changed += 1
                    k = 0
                    continue
            # Case B: k_v is loaded from a local slot s_tok fed solely by one pa_bytes_slice in this block.
            ld_i: int = -1
            p = k - 1
            while p >= 0:
                if insts[p].dst == k_v:
                    if insts[p].op == "load.slot":
                        ld_i = p
                    break
                p -= 1
            if ld_i < 0:
                k += 1
                continue
            s_tok: int = dh_mem_slot(insts[ld_i])
            if s_tok < 0 or s_tok >= ns or addr_taken[s_tok] != 0:
                k += 1
                continue
            # Scan block backwards for the store into s_tok and the pa_bytes_slice producing it.
            st_i: int = -1
            p = ld_i - 1
            while p >= 0:
                if insts[p].op == "store.slot" and dh_mem_slot(insts[p]) == s_tok and len(insts[p].uses) == 1:
                    st_i = p
                    break
                p -= 1
            if st_i < 0:
                k += 1
                continue
            tok_v: int = insts[st_i].uses[0]
            sl_i = -1
            p = st_i - 1
            while p >= 0:
                if insts[p].dst == tok_v and insts[p].op == "call.rt" and dh_rt_name(insts[p]) == "pa_bytes_slice" and len(insts[p].uses) == 4:
                    sl_i = p
                    break
                p -= 1
            if sl_i < 0 or not dh_is_slice_step_one(has, vals, insts[sl_i].uses[3]):
                k += 1
                continue
            # Between sl_i and k only s_tok bookkeeping, loads, consts, and RC ops are allowed.
            ok_b: bool = True
            drop_b: list[int] = [sl_i, st_i, ld_i]
            tok_uses: list[int] = [sl_i, st_i]
            mid = sl_i + 1
            while mid < k:
                mi = insts[mid]
                if mid != st_i and mid != ld_i:
                    if mi.op == "store.slot" or mi.op == "store.global" or mi.op == "slot.addr":
                        ok_b = False
                        break
                    if mi.op == "load.slot" and dh_mem_slot(mi) == s_tok:
                        # Allow only the old-value load consumed immediately by pa_rc_dec.
                        if mid + 1 < k and insts[mid + 1].op == "call.rt" and dh_rt_name(insts[mid + 1]) == "pa_rc_dec" and len(insts[mid + 1].uses) == 1 and insts[mid + 1].uses[0] == mi.dst and dh_only_used_by(f, mi.dst, bi, [mid, mid + 1]):
                            drop_b.append(mid)
                            drop_b.append(mid + 1)
                        elif mid + 2 < k and insts[mid + 2].op == "call.rt" and dh_rt_name(insts[mid + 2]) == "pa_rc_dec" and len(insts[mid + 2].uses) == 1 and insts[mid + 2].uses[0] == mi.dst and dh_only_used_by(f, mi.dst, bi, [mid, mid + 2]):
                            drop_b.append(mid)
                            drop_b.append(mid + 2)
                        else:
                            ok_b = False
                            break
                    elif dh_is_rc_temp_op(mi) and mi.uses[0] == tok_v:
                        drop_b.append(mid)
                        tok_uses.append(mid)
                    elif mi.op.startswith("call") and not (mi.op == "call.rt" and dh_rt_name(mi) in ("pa_rc_mark", "pa_rc_cleanup", "pa_rc_dec")):
                        ok_b = False
                        break
                mid += 1
            if not ok_b:
                k += 1
                continue
            if not dh_only_used_by(f, tok_v, bi, tok_uses):
                k += 1
                continue
            if not dh_only_used_by(f, k_v, bi, [ld_i, k]):
                k += 1
                continue
            # Ensure s_tok has no other non-zero stores and no non-pa_rc_dec loads in the function.
            s_ok: bool = True
            bj: int = 0
            while bj < nb and s_ok:
                bi2: list[IRInst] = f.blocks[bj].insts
                j: int = 0
                while j < len(bi2):
                    x: IRInst = bi2[j]
                    if bj == bi and dh_pos_in(drop_b, j) == 1:
                        j += 1
                        continue
                    if x.op == "store.slot" and dh_mem_slot(x) == s_tok:
                        if len(x.uses) != 1 or x.uses[0] < 0 or x.uses[0] >= len(has) or has[x.uses[0]] == 0 or vals[x.uses[0]] != 0:
                            s_ok = False
                            break
                    elif x.op == "load.slot" and dh_mem_slot(x) == s_tok:
                        if not (j + 1 < len(bi2) and bi2[j + 1].op == "call.rt" and dh_rt_name(bi2[j + 1]) == "pa_rc_dec" and len(bi2[j + 1].uses) == 1 and bi2[j + 1].uses[0] == x.dst and dh_only_used_by(f, x.dst, bj, [j, j + 1])):
                            s_ok = False
                            break
                    j += 1
                bj += 1
            if not s_ok:
                k += 1
                continue
            sl2: IRInst = insts[sl_i]
            insts[k] = ir_void_runtime("pa_dict_bump_bytes_range", [d_v, sl2.uses[0], sl2.uses[1], sl2.uses[2], bump.uses[2], bump.uses[3]])
            dmask = ir_zero_list(len(insts))
            for di in drop_b:
                dmask[di] = 1
            nin = []
            ii = 0
            while ii < len(insts):
                if dmask[ii] == 0:
                    nin.append(insts[ii])
                ii += 1
            f.blocks[bi].insts = nin
            insts = nin
            changed += 1
            k = 0
            continue
        bi += 1
    return changed


# Returns [tryget_n, count_n].
def dh_tryget_and_count(f: IRFunc) -> list[int]:
    n1: int = dh_tryget_function(f)
    n2: int = dh_count_function(f)
    n3: int = dh_slice_range_bump_function(f)
    return [n1, n2 + n3]


def opt_pass_dict_bump(m: IRModule) -> list[int]:
    """Fuse dict lookup-and-increment sequences into direct bump calls.

    Mutates ``m`` in place and updates ``m.stats.dict_bump``. Returns
    ``[transformed, 0, 0, changed_funcs]``; preserves existing RC semantics.
    """
    allow_any_global: bool = True
    for fn in m.funcs:
        if fn.label.find("__add__") >= 0 or fn.label.find("__radd__") >= 0:
            allow_any_global = False
            break
    transformed: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = dh_bump_function(m.funcs[fi], allow_any_global)
        if n > 0:
            changed_funcs += 1
        transformed += n
        fi += 1
    m.stats.dict_bump[0] += transformed
    m.stats.dict_bump[3] += changed_funcs
    return [transformed, 0, 0, changed_funcs]


def opt_pass_dict_tryget(m: IRModule) -> list[int]:
    """Fuse dict membership-plus-lookup sequences into try-get operations.

    Mutates ``m`` in place and updates ``m.stats.dict_tryget``. Returns
    ``[tryget_n, count_n, 0, changed_funcs]``; preserves existing RC semantics.
    """
    tryget_n: int = 0
    count_n: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = dh_tryget_and_count(m.funcs[fi])
        tryget_n += r[0]
        count_n += r[1]
        if r[0] + r[1] > 0:
            changed_funcs += 1
        fi += 1
    m.stats.dict_tryget[0] += tryget_n
    m.stats.dict_tryget[1] += count_n
    m.stats.dict_tryget[3] += changed_funcs
    return [tryget_n, count_n, 0, changed_funcs]


def opt_dict_bump_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_dict_bump(m)
    return ir_emit_text(m)


def opt_dict_tryget_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_dict_tryget(m)
    return ir_emit_text(m)


def opt_dict_bump_report(stats: OptStats) -> str:
    return ("opt=dict_bump fused=" + str(stats.dict_bump[0]) + " changed_funcs=" +
            str(stats.dict_bump[3]))


def opt_dict_tryget_report(stats: OptStats) -> str:
    return ("opt=dict_tryget tryget=" + str(stats.dict_tryget[0]) + " count=" +
            str(stats.dict_tryget[1]) + " changed_funcs=" + str(stats.dict_tryget[3]))
