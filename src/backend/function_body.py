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

def emit_func(st: EmitState, m: Module, f: Func) -> None:
    # Finish target allocation, including compact frames, before emitting labels.
    o2_analyze(m, f)
    machine_verify(m, f)
    # Entry peeling plan (-O2).
    peel: list[object] = o2_peel_plan(st, m, f)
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
    last_bi = emit_func_blocks(st, m, f, peel[0])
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
    if peel[0] == 1:
        o2_peel_tail(st, f, peel)
    emit(st, ".LdbgEnd" + str(f.idx) + ":")
    abi_func_end(st)
    abi_emit_size_func(st, sym)
    if len(f.scan_mask) > 0:
        # Conservative scan bitmap for the temp area (static read-only data).
        abi_ro_section_begin(st)
        emit(st, "\t.align " + str(RT_WORD_BYTES))
        emit(st, ".Lscanmask" + str(f.idx) + ":")
        for w in f.scan_mask:
            emit(st, "\t.quad 0x" + hexpad16(w))
        abi_ro_section_end(st)
