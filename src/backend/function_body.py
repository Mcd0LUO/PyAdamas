# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def def_line(m: Module, fidx: int) -> int:
    if fidx <= 0 or fidx - 1 >= len(m.deflines):
        fail("no source line for function " + str(fidx))
    return m.deflines[fidx - 1]

def fn_name(m: Module, f: Func) -> str:
    # Reconstruct IRFunction debug_name ("<module>" for entry, method name for class methods).
    if m.types.tagged == 1:
        if f.idx == 0:
            return "<module>"
        i0: int = 0
        while i0 < len(m.cls_names):
            pre: str = m.cls_names[i0] + "_"
            if len(f.irname) > len(pre) and f.irname[0:len(pre)] == pre:
                rest: str = f.irname[len(pre):]
                pos9: int = rest.rfind("_")
                if pos9 > 0:
                    return rest[:pos9]
                return rest
            i0 += 1
    if f.idx == 0:
        return m.plan.identity.label
    # Map synthetic lambda names to "<lambda>" before truncating at '$'.
    if find_sub(f.irname, "$lambda_") >= 0:
        return "<lambda>"
    # Truncate IR function names at '$' and strip trailing "_<digits>" instance suffix.
    nm: str = f.irname
    d: int = find_sub(nm, "$")
    if d >= 0:
        nm = nm[:d]
    pos: int = nm.rfind("_")
    if pos > 0 and pos + 1 < len(nm):
        digs: bool = True
        i: int = pos + 1
        while i < len(nm):
            c: str = nm[i]
            if c < "0" or c > "9":
                digs = False
            i += 1
        if digs:
            return nm[:pos]
    return nm

def emit_func_blocks(st: EmitState, m: Module, f: Func, skip0: int) -> int:
    # Peeling consumes the entry before this walk. Only reordered blocks
    # use the loop-body alignment policy from the layout planner.
    order: list[int] = f.layout_order
    reordered: bool = len(order) == len(f.blocks)
    last: int = -1
    st.cold_out = []
    for k in range(len(f.blocks)):
        bi: int = order[k] if reordered else k
        if bi == 0 and skip0 == 1:
            continue
        alignment: int = 0
        if reordered:
            alignment = layout_alignment(f, order, k)
        elif f.loop_header[bi] == 1:
            alignment = 5
        if alignment > 0:
            emit(st, "\t.p2align " + str(alignment))
        emit(st, block_label(f.idx, bi) + ":")
        emit_block(st, m, f, f.blocks[bi], bi)
        last = bi
    return last


def emit_win64_stack_probe(st: EmitState, size: int) -> None:
    # Touch each fresh stack page below rsp before allocating a large Win64 frame;
    # xmm4 is volatile and has no Win64 argument role, preserving ptag's %r11.
    if st.abi.win64 == 0 or size < 4096:
        return
    loop: str = fresh_label(st, "wprobe")
    emit2(st, "movq", "%r11", "%xmm4")
    emit2(st, "leaq", "-" + str(size) + "(%rsp)", "%rax")
    emit2(st, "andq", "$-4096", "%rax")
    emit2(st, "leaq", "-4096(%rsp)", "%r11")
    emit(st, loop + ":")
    emit2(st, "orq", "$0", "(%r11)")
    emit2(st, "leaq", "-4096(%r11)", "%r11")
    emit2(st, "cmpq", "%rax", "%r11")
    emit1(st, "jae", loop)
    emit2(st, "movq", "%xmm4", "%r11")

# Prove that leading parameter container checks hold across self-recursion.
# Splits a checked wrapper entry from an unchecked body called only by self-calls.
def o2_chk_rt_ok(rt: str, cargs: list[int]) -> bool:
    if rt == "pa_dyn_list_arg_check":
        return len(cargs) == 1 and (cargs[0] == 0 or cargs[0] == 3)
    if rt == "pa_dyn_check":
        return len(cargs) == 2 and cargs[0] == 5 and (cargs[1] == 2 or cargs[1] == 3)
    if rt == "pa_dyn_check_dict":
        return len(cargs) == 4 and cargs[0] == 5 and cargs[1] == 2 and cargs[2] == 5 and cargs[3] == 2
    return False


def o2_chk_val_ok(rt: str, cargs: list[int], vty: str) -> bool:
    if rt == "pa_dyn_list_arg_check":
        if cargs[0] == 0:
            return vty == "int" or vty == "bool"
        return vty == "int" or vty == "bool" or vty == "float"
    if rt == "pa_dyn_check":
        if cargs[1] == 2:
            return vty == "int"
        return vty == "float"
    return False


def o2_chk_plan(st: EmitState, m: Module, f: Func, peel0: int) -> list[object]:
    empty: list[object] = [0]
    if (m.plan.opt2 != 1 or m.types.tagged == 1 or f.self_rec != 1 or f.has_env == 1 or
            f.is_gen == 1 or f.is_gen_wrapper == 1 or f.n_tag_words != 0 or
            fn_ptag_words(m, f) != 0 or peel0 != 0 or f.idx < 1 or
            len(f.blocks) == 0 or len(f.params) == 0):
        return empty
    if st.abi.arch != "x86_64":
        return empty
    ptypes: list[str] = []
    slot_to_pi: dict[int, int] = {}
    for pi in range(len(f.params)):
        pty: str = f.params[pi].ty
        if is_fp_ty(pty) == 1:
            return empty
        ptypes.append(pty)
        slot_to_pi[f.params[pi].slot] = pi
    locs: list[list[int]] = classify_args_abi(st.abi, ptypes)
    if len(locs) != len(f.params):
        return empty
    for loc in locs:
        if loc[0] == 1:
            return empty
    for ob in f.blocks:
        if len(ob.insts) == 0:
            continue
        t: Inst = ob.insts[len(ob.insts) - 1]
        if t.op == "jump" and t.tgt == 0:
            return empty
        if t.op == "branch" and (t.tgt == 0 or t.tgt2 == 0):
            return empty
    bb0: list[Inst] = f.blocks[0].insts
    c_map: dict[int, int] = {}
    pv_map: dict[int, int] = {}
    checks: list[list[object]] = []
    chk_drop: dict[int, int] = {}
    chk_end: int = 0
    while chk_end < len(bb0):
        ins: Inst = bb0[chk_end]
        if ins.op == "const.int" and ins.dst >= 0:
            c_map[ins.dst] = ins.ival
            chk_end += 1
            continue
        if ins.op == "load.slot" and ins.dst >= 0 and ins.sidx in slot_to_pi:
            pv_map[ins.dst] = slot_to_pi[ins.sidx]
            chk_end += 1
            continue
        if ins.op == "call.rt" and ins.dst < 0 and len(ins.uses) >= 2 and ins.uses[0] in pv_map:
            cargs: list[int] = []
            ok_args: bool = True
            for ui in range(1, len(ins.uses)):
                uv: int = ins.uses[ui]
                if uv not in c_map:
                    ok_args = False
                    break
                cargs.append(c_map[uv])
            if ok_args and o2_chk_rt_ok(ins.rt, cargs):
                pi0: int = pv_map[ins.uses[0]]
                checks.append([pi0, ins.rt, cargs])
                chk_drop[chk_end] = 1
                chk_end += 1
                continue
        break
    if len(checks) == 0:
        return empty
    # Map checked param index -> list of [rt, cargs] (e.g. list[int] emits both
    # pa_dyn_list_arg_check and pa_dyn_check on the same param).
    chk_by_pi: dict[int, list[list[object]]] = {}
    chk_slot_pi: dict[int, int] = {}
    for ch in checks:
        cpi: int = ch[0]
        if cpi not in chk_by_pi:
            chk_by_pi[cpi] = []
        chk_by_pi[cpi].append([ch[1], ch[2]])
        chk_slot_pi[f.params[cpi].slot] = cpi
    # Build transitive alias sets for each checked param vreg across mov/load.slot.
    alias_pi: dict[int, int] = {}
    for bi in range(len(f.blocks)):
        for ii in range(len(f.blocks[bi].insts)):
            ins = f.blocks[bi].insts[ii]
            if ins.op == "store.slot" and ins.sidx in chk_slot_pi:
                return empty
            if ins.op == "slot.addr" and ins.sidx in chk_slot_pi:
                return empty
            if ins.op == "call.rt" and runtime_entry(ins.rt).protocol == "writeback":
                if dict_tryget_slot(f, bi, ii) in chk_slot_pi:
                    return empty
            if ins.op == "load.slot" and ins.dst >= 0 and ins.sidx in chk_slot_pi:
                alias_pi[ins.dst] = chk_slot_pi[ins.sidx]
    chg: bool = True
    while chg:
        chg = False
        for bi in range(len(f.blocks)):
            for ins in f.blocks[bi].insts:
                if ins.op == "mov" and ins.dst >= 0 and len(ins.uses) == 1 and ins.uses[0] in alias_pi:
                    ap: int = alias_pi[ins.uses[0]]
                    if ins.dst in alias_pi and alias_pi[ins.dst] != ap:
                        return empty
                    if ins.dst not in alias_pi:
                        alias_pi[ins.dst] = ap
                        chg = True
    self_calls: int = 0
    for bi in range(len(f.blocks)):
        for ii in range(len(f.blocks[bi].insts)):
            ins = f.blocks[bi].insts[ii]
            if bi == 0 and ii in chk_drop:
                continue
            has_alias: bool = False
            for uv in ins.uses:
                if uv in alias_pi:
                    has_alias = True
                    break
            if ins.op == "call.direct":
                if ins.func != f.idx or len(ins.uses) != len(f.params):
                    return empty
                self_calls += 1
                for cpi in chk_by_pi:
                    av: int = ins.uses[cpi]
                    if av not in alias_pi or alias_pi[av] != cpi:
                        return empty
                for ai in range(len(ins.uses)):
                    if ai not in chk_by_pi and ins.uses[ai] in alias_pi:
                        return empty
                continue
            if ins.op in ("call", "vcall", "vcall.static", "super.vcall", "call.extern"):
                return empty
            if ins.op == "call.rt":
                rt: str = ins.rt
                if rt in ("pa_rc_inc", "pa_rc_dec", "pa_rc_inc_unknown", "pa_rc_dec_unknown",
                          "pa_rc_temp", "pa_rc_temp_unknown", "pa_rc_temp_take",
                          "pa_rc_mark", "pa_rc_cleanup", "pa_recursion_guard",
                          "pa_list_get", "pa_dict_try_get", "pa_dict_get", "pa_dict_contains"):
                    continue
                if rt == "pa_dict_set" and len(ins.uses) == 3:
                    for ui in range(1, 3):
                        if ins.uses[ui] in alias_pi:
                            return empty
                    if ins.uses[0] in alias_pi:
                        for info in chk_by_pi[alias_pi[ins.uses[0]]]:
                            if str(info[0]) != "pa_dyn_check_dict":
                                return empty
                        if f.vtypes[ins.uses[1]] != "int" or f.vtypes[ins.uses[2]] != "int":
                            return empty
                    continue
                if rt == "pa_list_set" and len(ins.uses) >= 3:
                    for ui in range(1, len(ins.uses)):
                        if ins.uses[ui] in alias_pi:
                            return empty
                    if ins.uses[0] in alias_pi:
                        for info in chk_by_pi[alias_pi[ins.uses[0]]]:
                            if not o2_chk_val_ok(str(info[0]), info[1], f.vtypes[ins.uses[2]]):
                                return empty
                    continue
                return empty
            if not has_alias:
                continue
            if ins.op in ("index.get", "index.get.unchecked", "len", "mov"):
                continue
            if ins.op in ("index.set", "index.set.unchecked") and len(ins.uses) == 3:
                if ins.uses[1] in alias_pi or ins.uses[2] in alias_pi:
                    return empty
                if ins.uses[0] in alias_pi:
                    for info in chk_by_pi[alias_pi[ins.uses[0]]]:
                        if not o2_chk_val_ok(str(info[0]), info[1], f.vtypes[ins.uses[2]]):
                            return empty
                continue
            return empty
    if self_calls == 0:
        return empty
    # Drop dead setup instructions inside [0, chk_end) only if unused elsewhere.
    used_outside: dict[int, int] = {}
    for bi in range(len(f.blocks)):
        for ii in range(len(f.blocks[bi].insts)):
            if bi == 0 and ii in chk_drop:
                continue
            for uv in f.blocks[bi].insts[ii].uses:
                used_outside[uv] = 1
    for ii in range(chk_end):
        if ii not in chk_drop and bb0[ii].dst >= 0 and bb0[ii].dst not in used_outside:
            chk_drop[ii] = 1
    uchk_sym: str = ".Lf" + str(f.idx) + "_uchk"
    return [1, uchk_sym, checks, locs, chk_drop]


def o2_chk_emit_wrapper(st: EmitState, sym: str, chk: list[object]) -> None:
    uchk_sym: str = str(chk[1])
    checks: list[list[object]] = chk[2]
    locs: list[list[int]] = chk[3]
    is_w: int = st.abi.win64
    n_reg: int = st.abi.n_arg_int
    # Win64: 0..31 shadow, 32..39 arg5 slot, 40..71 saved reg args, 72..87 align (88+8=96).
    # SysV: 0..47 saved reg args, 48..55 align (56+8=64).
    frame: int = 88 if is_w == 1 else 56
    save_base: int = 40 if is_w == 1 else 0
    abi_emit_type_func(st, sym)
    emit(st, sym + ":")
    abi_func_start(st, sym)
    emit2(st, "subq", "$" + str(frame), "%rsp")
    abi_func_alloc(st, frame, 8 + frame)
    abi_seh_endprolog(st)
    for ri in range(n_reg):
        emit2(st, "movq", st.abi.arg_int[ri], str(save_base + ri * 8) + "(%rsp)")
    for ch in checks:
        pi: int = ch[0]
        rt: str = str(ch[1])
        cargs: list[int] = ch[2]
        loc: list[int] = locs[pi]
        if loc[2] >= 0:
            src_op: str = str(frame + loc[2] + st.abi.stack_slot) + "(%rsp)"
        else:
            src_op = str(save_base + loc[1] * 8) + "(%rsp)"
        emit2(st, "movq", src_op, st.abi.arg_int[0])
        for ai in range(len(cargs)):
            dst_idx: int = ai + 1
            if dst_idx < n_reg:
                emit2(st, "movq", "$" + str(cargs[ai]), st.abi.arg_int[dst_idx])
            else:
                # Win64 5th argument goes to 32(%rsp) (outside saved reg args at 40..71).
                emit2(st, "movq", "$" + str(cargs[ai]), str(32 + (dst_idx - n_reg) * 8) + "(%rsp)")
        emit_machine_call(st, rt)
    for ri in range(n_reg):
        emit2(st, "movq", str(save_base + ri * 8) + "(%rsp)", st.abi.arg_int[ri])
    emit2(st, "addq", "$" + str(frame), "%rsp")
    emit1(st, "jmp", uchk_sym)
    abi_func_end(st)
    abi_emit_size_func(st, sym)


def emit_func(st: EmitState, m: Module, f: Func) -> None:
    # Finish target allocation, including compact frames, before emitting labels.
    o2_analyze(m, f)
    machine_verify(m, f)
    # Entry peeling plan (-O2).
    peel: list[object] = o2_peel_plan(st, m, f)
    chk: list[object] = o2_chk_plan(st, m, f, peel[0])
    # Block emission layout plan (-O2); keep IR order when bb0 is peeled.
    if peel[0] == 0:
        o2_layout_plan(m, f)
    st.cur_block = -1
    # Scan EH markers and build LSDA plan.
    eh_idx: int = eh_scan_plan(st, f)
    if eh_idx >= 0 or f.is_gen == 1 or f.is_gen_wrapper == 1:
        f.loop_depth = []
    emit(st, "")
    emit(st, "# ---- " + f.irname + " (" + f.ret + ") ----")
    emit(st, "\t.p2align 5")
    emit(st, ".Lf" + str(f.idx) + ":")
    emit(st, ".LdbgStart" + str(f.idx) + ":")
    if m.plan.opt2 == 1:
        # -O2 entry alias label (.LfNe).
        emit(st, ".Lf" + str(f.idx) + "e:")
    sym: str = f_sym(f)
    body_sym: str = sym
    orig_bb0_ops: dict[int, str] = {}
    if chk[0] == 1:
        o2_chk_emit_wrapper(st, sym, chk)
        body_sym = str(chk[1])
        f.self_chk_body = body_sym
        emit(st, "\t.p2align 5")
        emit(st, body_sym + ":")
        abi_func_start(st, body_sym)
        chk_drop: dict[int, int] = chk[4]
        for ii in chk_drop:
            src_ins: Inst = f.machine.blocks[0][ii].source
            orig_bb0_ops[ii] = src_ins.op
            src_ins.op = "chk.skip"
    else:
        abi_emit_type_func(st, sym)
        emit(st, sym + ":")
        abi_func_start(st, sym)
    st.cur_loc = 0
    st.cur_fi = -1
    if eh_idx >= 0:
        # personality/LSDA must sit between .cfi_startproc and .cfi_endproc.
        abi_cfi(st, "\t.cfi_personality 0x9b, DW.ref.pa_personality")
        abi_cfi(st, "\t.cfi_lsda 0x1b, .LLSDA" + asm_number(st, eh_idx, 2))
    if fn_ptag_words(m, f) > 0:
        # Dual-entry ptag ABI gadget after CFI/EH and before frame prologue.
        emit_ptag_entry(st, f)
    if peel[0] == 1:
        # Compare raw arg regs before prologue; return immediately on match.
        o2_peel_entry(st, f, peel)
    cfa: int = 8
    if f.is_gen == 1:
        # Resume prologue: arg0 is heap frame from pa_gen_new; save and use %r15 as frame base.
        emit1(st, "pushq", "%r15")
        abi_func_push(st, "%r15", 16)
        emit2(st, "movq", st.abi.arg_int[0], "%r15")
        emit_win64_stack_probe(st, f.pad)
        if f.pad > 0:
            emit2(st, "subq", "$" + str(f.pad), "%rsp")
            abi_func_alloc(st, f.pad, 16 + f.pad)
        abi_seh_endprolog(st)
        # Clear vreg tag words on each resume entry (generators have no slot tags).
        w0: int = 0
        while w0 < f.n_tag_words:
            emit2(st, "movq", "$0", tag_off_str(f, w0))
            w0 += 1
    else:
        i = 0
        while i < f.n_saved:
            emit1(st, "pushq", f.saved_regs[i])
            cfa += 8
            abi_func_push(st, f.saved_regs[i], cfa)
            i += 1
        emit_win64_stack_probe(st, f.pad)
        if f.pad > 0:
            emit2(st, "subq", "$" + str(f.pad), "%rsp")
            cfa = 8 + 8 * f.n_saved + f.pad
            abi_func_alloc(st, f.pad, cfa)
        if st.abi.win64 == 1 and len(f.saved_xmms) > 0:
            xi: int = 0
            while xi < len(f.saved_xmms):
                xr: str = f.saved_xmms[xi]
                xoff: int = f.xmm_save_off + 16 * xi
                emit2(st, "movdqa", xr, str(xoff) + "(%rsp)")
                emit(st, "\t.seh_savexmm " + xr + ", " + str(xoff))
                xi += 1
        abi_seh_endprolog(st)
        # Clear tag area (UNK=0) after frame allocation and before slot zeroing.
        w: int = 0
        while w < f.n_tag_words:
            emit2(st, "movq", "$0", tag_off_str(f, w))
            w += 1
        is_param: list[int] = zero_list(f.n_named)
        for pp in f.params:
            if pp.slot >= 0 and pp.slot < f.n_named:
                is_param[pp.slot] = 1
        s: int = 0
        need_zero: list[int] = o2_need_zero(m, f)
        while s < f.n_named:
            if is_param[s] == 0:
                if len(need_zero) == 0 or need_zero[s] == 1:
                    loc0: str = slot_mop(f, s)
                    # Zero promoted xmm float slots with xorpd (movq $0 is invalid).
                    if fpslot_is_xmm(loc0):
                        emit2(st, "xorpd", loc0, loc0)
                    else:
                        emit2(st, "movq", "$0", loc0)
            s += 1
        # Clear ptag side channel and load parameter tags.
        emit_ptag_prologue(st, m, f)
        entry: MachineCall = f.machine.entry[0]
        i = 0
        while i < len(f.params):
            p: Param = f.params[i]
            place: MachineArg = entry.args[i]
            if pin_skip_param(f, p):
                i += 1
                continue
            if place.kind == "stack":
                emit2(st, "movq", str(f.bytes + place.incoming_offset) + "(%rsp)", "%rax")
                move_to(st, slot_mop(f, p.slot), "%rax")
            elif place.kind == "fp":
                emit2(st, "movsd", place.phys, slot_mop(f, p.slot))
            else:
                move_to(st, slot_mop(f, p.slot), place.phys)
            i += 1
        if f.has_env == 1:
            # Load closure environment from %r10 into env_slot after param spills and before frame record.
            emit2(st, "movq", "%r10", slot_mop(f, f.env_slot))
        if f.rec_words > 0:
            # Push PyAdamasFrame record: prev/n/temp_start/words/bitmap/CFA/slot addresses.
            ft_op: str = abi_tls(st, "pa_frame_top")
            if st.abi.win64 == 1:
                abi_tls_win_base(st, "%r10", "%r11")
                ft_op = "pa_frame_top@secrel32(%r10)"
            emit2(st, "movq", ft_op, "%rax")
            emit2(st, "movq", "%rax", rec_off(f, RT_FRAME_PREV))
            emit2(st, "movq", "$" + str(f.rec_entries), rec_off(f, RT_FRAME_N))
            if f.scan_words > 0:
                emit2(st, "leaq", str(f.out_bytes + RT_WORD_BYTES * f.n_named) + "(%rsp)", "%rax")
                emit2(st, "movq", "%rax", rec_off(f, RT_FRAME_SCAN_BASE))
            else:
                emit2(st, "movq", "$0", rec_off(f, RT_FRAME_SCAN_BASE))
            emit2(st, "movq", "$" + str(f.scan_words), rec_off(f, RT_FRAME_SCAN_WORDS))
            if len(f.scan_mask) > 0:
                emit2(st, "leaq", ".Lscanmask" + str(f.idx) + "(%rip)", "%rax")
                emit2(st, "movq", "%rax", rec_off(f, RT_FRAME_SCAN_MASK))
            else:
                emit2(st, "movq", "$0", rec_off(f, RT_FRAME_SCAN_MASK))
            ri: int = RT_FRAME_SLOTS
            k2: int = 0
            while k2 < len(f.owned):
                emit2(st, "leaq", slot_mop(f, f.owned[k2]), "%rax")
                if f.owned_unknown[k2] == 1:
                    emit1(st, "orq", "$" + str(RT_FRAME_UNKNOWN) + ", %rax")
                emit2(st, "movq", "%rax", rec_off(f, ri))
                ri += 1
                k2 += 1
            for sc in f.scan:
                emit2(st, "leaq", slot_mop(f, sc), "%rax")
                emit1(st, "orq", "$" + str(RT_FRAME_SCAN_ONLY) + ", %rax")
                emit2(st, "movq", "%rax", rec_off(f, ri))
                ri += 1
            emit2(st, "leaq", str(f.bytes + RT_WORD_BYTES) + "(%rsp)", "%rax")
            emit2(st, "movq", "%rax", rec_off(f, RT_FRAME_CFA))
            emit2(st, "leaq", rec_off(f, RT_FRAME_PREV), "%rax")
            emit2(st, "movq", "%rax", ft_op)
    if m.plan.identity.entry == 0 and f.idx == 0:
        # Imported module init registers its global roots with GC before recursion check.
        asm_emit_gc_add_roots(st, m)
    cold: str = ""
    ok: str = ""
    if f.self_rec == 1:
        cold = fresh_label(st, "gdc")
        ok = fresh_label(st, "gdo")
        emit2(st, "cmpq", "pa_stack_floor(%rip)", "%rsp")
        emit1(st, "jb", cold)
        emit(st, ok + ":")
    else:
        emit2(st, "cmpq", "pa_stack_floor(%rip)", "%rsp")
        emit1(st, "jae", "1f")
        emit_machine_call(st, "pa_recursion_guard")
        emit(st, "\t1:")
    if peel[0] == 1:
        o2_peel_body_entry(st, f, peel)
    # Emit blocks in layout order (IR order when unshuffled).
    peep_start: int = len(st.out)
    last_bi = emit_func_blocks(st, m, f, peel[0])
    if m.plan.opt2 == 1 and f.is_gen == 0:
        o2_peep_rsp_fwd(st.out, peep_start)
    # Emit fallback epilogue if the last block is empty or lacks a terminator.
    last_b: Block = f.blocks[last_bi]
    if len(last_b.insts) == 0 or not block_terminated(last_b):
        emit(st, "\txorl %eax, %eax")
        emit_epilogue(st, f)
    if f.self_rec == 1:
        emit(st, cold + ":")
        emit_machine_call(st, "pa_recursion_guard")
        emit1(st, "jmp", ok)
    if len(st.index_misses) > 0:
        emit_index_misses(st, f)
    if len(st.cold_out) > 0:
        for cold_ln in st.cold_out:
            st.out.append(cold_ln)
        st.cold_out = []
    if peel[0] == 1:
        o2_peel_tail(st, f, peel)
    emit(st, ".LdbgEnd" + str(f.idx) + ":")
    abi_func_end(st)
    abi_emit_size_func(st, body_sym)
    if chk[0] == 1:
        for ii in orig_bb0_ops:
            f.machine.blocks[0][ii].source.op = orig_bb0_ops[ii]
    if len(f.scan_mask) > 0:
        # Conservative scan bitmap for the temp area (static read-only data).
        abi_ro_section_begin(st)
        emit(st, "\t.align " + str(RT_WORD_BYTES))
        emit(st, ".Lscanmask" + str(f.idx) + ":")
        for w in f.scan_mask:
            emit(st, "\t.quad 0x" + hexpad16(w))
        abi_ro_section_end(st)


def peep_is_gpr64(s: str) -> bool:
    return s in ("%rax", "%rbx", "%rcx", "%rdx", "%rsi", "%rdi", "%rbp",
                 "%r8", "%r9", "%r10", "%r11", "%r12", "%r13", "%r14", "%r15")


def peep_is_rsp_slot(s: str) -> bool:
    n: int = len(s)
    if n < 7 or not s.endswith("(%rsp)"):
        return False
    i: int = 0
    end: int = n - 6
    while i < end:
        c: int = ord(s[i])
        if c < 48 or c > 57:
            return False
        i += 1
    return True


def peep_is_imm_or_gpr(s: str) -> bool:
    if peep_is_gpr64(s):
        return True
    if len(s) < 2 or s[0] != "$":
        return False
    i: int = 1
    if s[1] == "-":
        if len(s) < 3:
            return False
        i = 2
    while i < len(s):
        c: int = ord(s[i])
        if c < 48 or c > 57:
            return False
        i += 1
    return True


def peep_find_slot(slots: list[str], s: str) -> int:
    i: int = 0
    while i < len(slots):
        if slots[i] == s:
            return i
        i += 1
    return -1


def peep_drop_reg(slots: list[str], regs: list[str], r: str) -> None:
    i: int = 0
    while i < len(regs):
        if regs[i] == r:
            slots.pop(i)
            regs.pop(i)
        else:
            i += 1


def peep_set_slot(slots: list[str], regs: list[str], s: str, r: str) -> None:
    idx: int = peep_find_slot(slots, s)
    if idx >= 0:
        slots.pop(idx)
        regs.pop(idx)
    if len(slots) >= 8:
        slots.pop(0)
        regs.pop(0)
    slots.append(s)
    regs.append(r)


def peep_find_alias(adst: list[str], r: str) -> int:
    i: int = 0
    while i < len(adst):
        if adst[i] == r:
            return i
        i += 1
    return -1


def peep_drop_alias(adst: list[str], asrc: list[str], r: str) -> None:
    i: int = 0
    while i < len(adst):
        if adst[i] == r or asrc[i] == r:
            adst.pop(i)
            asrc.pop(i)
        else:
            i += 1


def peep_set_alias(adst: list[str], asrc: list[str], dst: str, src: str) -> None:
    orig: str = src
    ai: int = peep_find_alias(adst, src)
    if ai >= 0:
        orig = asrc[ai]
    peep_drop_alias(adst, asrc, dst)
    if orig == dst:
        return
    if len(adst) >= 8:
        adst.pop(0)
        asrc.pop(0)
    adst.append(dst)
    asrc.append(orig)


def o2_peep_rsp_fwd(out: list[str], start: int) -> None:
    # Forward intra-block 64-bit GPR <-> N(%rsp) spills and GPR copy aliases
    # without removing stores, keeping stack memory exact for cold paths and GC.
    slots: list[str] = []
    regs: list[str] = []
    adst: list[str] = []
    asrc: list[str] = []
    kept: list[str] = []
    i: int = start
    end: int = len(out)
    while i < end:
        ln: str = out[i]
        i += 1
        if ln == "" or ln.find("\n") >= 0:
            if ln != "":
                slots.clear()
                regs.clear()
                adst.clear()
                asrc.clear()
            kept.append(ln)
            continue
        if ln.startswith("\t# ") or ln.startswith("\t.loc ") or ln.startswith(".Ldbg"):
            kept.append(ln)
            continue
        if not ln.startswith("\t"):
            slots.clear()
            regs.clear()
            adst.clear()
            asrc.clear()
            kept.append(ln)
            continue
        body: str = ln[1:]
        sp: int = body.find(" ")
        if sp <= 0:
            slots.clear()
            regs.clear()
            adst.clear()
            asrc.clear()
            kept.append(ln)
            continue
        mn: str = body[0:sp]
        rest: str = body[sp + 1:]
        cm: int = rest.find(", ")
        if cm < 0:
            if (mn == "sete" or mn == "setne" or mn == "setl" or mn == "setle" or
                    mn == "setg" or mn == "setge" or mn == "seta" or mn == "setae" or
                    mn == "setb" or mn == "setbe") and rest == "%al":
                peep_drop_reg(slots, regs, "%rax")
                peep_drop_alias(adst, asrc, "%rax")
                kept.append(ln)
                continue
            slots.clear()
            regs.clear()
            adst.clear()
            asrc.clear()
            kept.append(ln)
            continue
        a: str = rest[0:cm]
        b: str = rest[cm + 2:]
        if b.find(",") >= 0:
            slots.clear()
            regs.clear()
            adst.clear()
            asrc.clear()
            kept.append(ln)
            continue
        if mn == "movq":
            if peep_is_gpr64(a) and peep_is_gpr64(b):
                peep_drop_reg(slots, regs, b)
                peep_set_alias(adst, asrc, b, a)
                kept.append(ln)
                continue
            if peep_is_gpr64(a) and peep_is_rsp_slot(b):
                sr: str = a
                ai2: int = peep_find_alias(adst, a)
                if ai2 >= 0:
                    sr = asrc[ai2]
                peep_set_slot(slots, regs, b, sr)
                if sr != a:
                    kept.append("\tmovq " + sr + ", " + b)
                else:
                    kept.append(ln)
                continue
            if peep_is_rsp_slot(a) and peep_is_gpr64(b):
                idx: int = peep_find_slot(slots, a)
                if idx >= 0:
                    src_r: str = regs[idx]
                    if src_r == b:
                        continue
                    peep_drop_reg(slots, regs, b)
                    peep_set_alias(adst, asrc, b, src_r)
                    kept.append("\tmovq " + src_r + ", " + b)
                    continue
                peep_drop_reg(slots, regs, b)
                peep_drop_alias(adst, asrc, b)
                kept.append(ln)
                continue
            if peep_is_gpr64(b) and (peep_is_imm_or_gpr(a) or a.find("(%") >= 0):
                peep_drop_reg(slots, regs, b)
                peep_drop_alias(adst, asrc, b)
                kept.append(ln)
                continue
            slots.clear()
            regs.clear()
            adst.clear()
            asrc.clear()
            kept.append(ln)
            continue
        if mn == "cmpq":
            if peep_is_rsp_slot(b) and peep_is_imm_or_gpr(a):
                idx2: int = peep_find_slot(slots, b)
                if idx2 >= 0:
                    kept.append("\tcmpq " + a + ", " + regs[idx2])
                    continue
                kept.append(ln)
                continue
            if (peep_is_gpr64(b) or b.find("(%") >= 0) and peep_is_imm_or_gpr(a):
                kept.append(ln)
                continue
            slots.clear()
            regs.clear()
            adst.clear()
            asrc.clear()
            kept.append(ln)
            continue
        if mn in ("addq", "subq", "andq", "orq", "xorq", "imulq"):
            if peep_is_gpr64(b):
                if peep_is_rsp_slot(a):
                    idx3: int = peep_find_slot(slots, a)
                    if idx3 >= 0:
                        src_r3: str = regs[idx3]
                        peep_drop_reg(slots, regs, b)
                        peep_drop_alias(adst, asrc, b)
                        kept.append("\t" + mn + " " + src_r3 + ", " + b)
                        continue
                peep_drop_reg(slots, regs, b)
                peep_drop_alias(adst, asrc, b)
                kept.append(ln)
                continue
            slots.clear()
            regs.clear()
            adst.clear()
            asrc.clear()
            kept.append(ln)
            continue
        if mn == "movzbq" and a == "%al" and b == "%rax":
            peep_drop_reg(slots, regs, "%rax")
            peep_drop_alias(adst, asrc, "%rax")
            kept.append(ln)
            continue
        slots.clear()
        regs.clear()
        adst.clear()
        asrc.clear()
        kept.append(ln)
    if len(kept) != end - start:
        while len(out) > start:
            out.pop()
        k2: int = 0
        while k2 < len(kept):
            out.append(kept[k2])
            k2 += 1
    else:
        k: int = 0
        while k < len(kept):
            out[start + k] = kept[k]
            k += 1
