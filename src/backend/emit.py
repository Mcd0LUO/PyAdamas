# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def gen_cmp_branch(st: EmitState, f: Func, ins: Inst, br: Inst) -> None:
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    # Require both operands to be string/bytes(-or-None) so comparisons against
    # integer 0 (e.g. null checks after inlining Optional[str]) use integer cmp.
    if aty in ("str", "bytes", "str | None", "bytes | None"):
        bty: str = f.vtypes[ins.uses[1]] if len(ins.uses) > 1 and ins.uses[1] < len(f.vtypes) else ""
        if bty in ("str", "bytes", "str | None", "bytes | None"):
            if ins.ival == 4 or ins.ival == 5:
                gen_cmp_branch_str(st, f, ins, br)
            else:
                gen_cmp_branch_strorder(st, f, ins, br)
            return
    if is_fp_ty(aty) == 1:
        gen_cmp_branch_fp(st, f, ins, br)
        return
    comment(st, ins.text + " -> " + br.text)
    cmp_compare(st, f, ins)
    # -O2 fallthrough branch elision.
    is_u64: int = 0
    if aty == "u64":
        is_u64 = 1
    o2_emit_cmp_branch_int(st, f, br, is_u64, ins.ival)
def gen_branch(st: EmitState, f: Func, ins: Inst) -> None:
    sa: str = src_mop(f, st, ins.uses[0])
    aty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if is_fp_ty(aty) == 1:
        # Float branch truthiness: 0.0 is false, NaN is true.
        emit2(st, "movsd", sa, "%xmm0")
        emit1(st, "xorpd", "%xmm1, %xmm1")
        emit2(st, "ucomisd", "%xmm1", "%xmm0")
        o2_emit_fp_truth_branch(st, f, ins.tgt, ins.tgt2)
        return
    if is_heap_truth_ty(f, aty):
        # Heap sequence and mapping truth tests read length at +0.
        emit2(st, "movq", sa, "%rax")
        emit2(st, "cmpq", "$0", "(%rax)")
        emit_nonzero_branch(st, f, ins)
        return
    if len(sa) > 0 and sa[0] == "$":
        v: int = int(sa[1:])
        tgt: int = ins.tgt
        if v == 0:
            tgt = ins.tgt2
        if not next_block_is(st, f, tgt):
            emit1(st, "jmp", block_label(f.idx, tgt))
        return
    emit2(st, "cmpq", "$0", sa)
    emit_nonzero_branch(st, f, ins)


def emit_nonzero_branch(st: EmitState, f: Func, ins: Inst) -> None:
    if next_block_is(st, f, ins.tgt2):
        emit1(st, "jne", block_label(f.idx, ins.tgt))
    elif next_block_is(st, f, ins.tgt):
        emit1(st, "je", block_label(f.idx, ins.tgt2))
    else:
        emit1(st, "jne", block_label(f.idx, ins.tgt))
        emit1(st, "jmp", block_label(f.idx, ins.tgt2))

def gen_jump(st: EmitState, f: Func, ins: Inst) -> None:
    if next_block_is(st, f, ins.tgt):
        # Omit jmp when target is the next emitted block.
        return
    emit1(st, "jmp", block_label(f.idx, ins.tgt))

def gen_setjmp(st: EmitState, f: Func, ins: Inst) -> None:
    # setjmp path (TYPE_TAGS=0):
    #   movq <h>, %rdi ; call _setjmp ; movslq %eax, %rax ; movq %rax, <dst>
    # jmp_buf is the first field of the handler record; longjmp returns non-zero in %rax.
    # Use _setjmp instead of setjmp to avoid saving the signal mask on every call.
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit_machine_call(st, st.abi.setjmp_sym)
    emit1(st, "movslq", "%eax, %rax")
    emit2(st, "movq", "%rax", dst_mop(f, st, ins.dst))

def is_noreturn_rtname(nm: str) -> bool:
    return runtime_entry(nm).noreturn

def block_terminated(b: Block) -> bool:
    if len(b.insts) == 0:
        return False
    last: Inst = b.insts[len(b.insts) - 1]
    if last.op == "jump" or last.op == "branch" or last.op == "return":
        return True
    # gen.await/gen.rethrow/gen.done/gen.yield are terminators for resume functions.
    if last.op == "gen.await" or last.op == "gen.rethrow" or last.op == "gen.done":
        return True
    if last.op == "gen.yield":
        return True
    if last.op == "call.rt" and is_noreturn_rtname(last.rt):
        return True
    return False

def emit_epilogue(st: EmitState, f: Func) -> None:
    abi_cfi(st, "\t.cfi_remember_state")
    if f.rec_words > 0:
        # Pop frame record before tearing down stack (%rcx is free here).
        emit2(st, "movq", rec_off(f, 0), "%rcx")
        if st.abi.win64 == 1:
            abi_tls_win_base(st, "%r10", "%r11")
            emit2(st, "movq", "%rcx", "pa_frame_top@secrel32(%r10)")
        else:
            emit1(st, "movq", "%rcx, " + abi_tls(st, "pa_frame_top"))
    cfa: int = f.pad + 8 * f.n_saved + 8
    if st.abi.win64 == 1 and len(f.saved_xmms) > 0:
        xi: int = len(f.saved_xmms) - 1
        while xi >= 0:
            xoff: int = f.xmm_save_off + 16 * xi
            emit2(st, "movdqa", str(xoff) + "(%rsp)", f.saved_xmms[xi])
            xi -= 1
    if f.pad > 0:
        emit2(st, "addq", "$" + str(f.pad), "%rsp")
        cfa -= f.pad
        abi_cfi(st, "\t.cfi_def_cfa_offset " + str(cfa))
    i: int = f.n_saved - 1
    while i >= 0:
        rg: str = st.abi.slot_regs[i]
        if i < len(f.saved_regs):
            rg = f.saved_regs[i]
        emit1(st, "popq", rg)
        abi_cfi(st, "\t.cfi_restore " + rg)
        cfa -= 8
        abi_cfi(st, "\t.cfi_def_cfa_offset " + str(cfa))
        i -= 1
    emit(st, "\tret")
    abi_cfi(st, "\t.cfi_restore_state")


def gen_return(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if len(ins.uses) > 0 and ins.uses[0] >= 0:
        rty: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
        s: str = src_mop(f, st, ins.uses[0])
        if is_fp_ty(rty) == 1:
            emit2(st, "movsd", s, "%xmm0")
        elif is_fp_ty(f.ret) == 1:
            # Float return from an unknown vreg moves raw bits into %xmm0.
            emit2(st, "movq", s, "%xmm0")
        elif s != "%rax":
            emit2(st, "movq", s, "%rax")
    else:
        emit1(st, "xorl", "%eax, %eax")
    # Carry unknown return tag in %rdx when tags are enabled (no-op for generators).
    emit_ret_tag(st, m, f, ins)
    emit_epilogue(st, f)


def gen_call_direct(st: EmitState, m: Module, f: Func, ins: Inst, call: MachineCall) -> None:
    # Stack arguments precede the tag channel and register moves.
    i: int = 0
    while i < len(call.args):
        off: int = call.args[i].offset
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[i])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        i += 1
    # Write tag array before loading register arguments.
    base: int = emit_ptag_array_direct(st, m, f, ins, call.legacy())
    i = 0
    while i < len(ins.uses):
        place: MachineArg = call.args[i]
        if place.reg >= 0:
            s: str = src_mop(f, st, ins.uses[i])
            if place.kind == "fp":
                move_fp(st, place.phys, s)
            elif s != place.phys:
                emit2(st, "movq", s, place.phys)
        i += 1
    if m.plan.opt2 == 0:
        # -O2 omits xorl %eax before direct calls.
        emit1(st, "xorl", "%eax, %eax")
    emit_call_direct_abi(st, m, f, ins, base)
    if ins.dst >= 0:
        # Skip writeback when the destination vreg is unused (e.g. discarded top-level calls).
        if f.use_count[ins.dst] > 0:
            dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
            d: str = dst_mop(f, st, ins.dst)
            if is_fp_ty(dty) == 1:
                move_fp(st, d, "%xmm0")
            elif d != "%rax":
                emit2(st, "movq", "%rax", d)
            emit_call_dst_tag_direct(st, m, f, ins, dty)

def is_print_rt(name: str) -> bool:
    return runtime_entry(name).protocol == "print"

# Keep the assembler-facing name, but derive membership from the ABI.
GENERIC_RTS: dict[str, int] = RUNTIME_ABI.generic

def module_has_unknown_vreg(m: Module) -> int:
    # Keep live heap index when any unknown vreg or global (including function-typed
    # extern globals with unknown params) exists.
    gi: int = 0
    while gi < len(m.global_tys):
        if m.global_tys[gi].find("unknown") >= 0:
            return 1
        gi += 1
    for f in m.funcs:
        # Keep live heap index if unknown appears anywhere in return/param/slot types
        # (including inside container element types).
        if f.ret.find("unknown") >= 0:
            return 1
        pi0: int = 0
        while pi0 < len(f.params):
            if f.params[pi0].ty.find("unknown") >= 0:
                return 1
            pi0 += 1
        si0: int = 0
        while si0 < len(f.slot_ty):
            if f.slot_ty[si0].find("unknown") >= 0:
                return 1
            si0 += 1
        for t in f.vtypes:
            if vreg_unknown_index_need(t):
                return 1
    # Runtime entries that consult the live heap index (mixed dict probes, unknown repr/RC).
    regs: list[str] = ["pa_dict_keys", "pa_dict_values", "pa_dict_items",
                       "pa_print_any", "pa_print_any_repr", "pa_repr_any",
                       "pa_rc_temp_unknown",
                       # Keep in sync with the full registry_rtfn allowlist (including Optional/unknown ops and reflection).
                       "pa_str_eq_unknown", "pa_complex_eq_unknown",
                       "pa_isinstance", "pa_isinstance_class", "pa_is_seq",
                       "pa_is_dict", "pa_is_slice", "pa_any_type_name", "pa_is_str", "pa_is_complex",
                       "pa_any_from_f64", "pa_any_to_f64",
                       "pa_any_to_i64", "pa_any_index_i64", "pa_any_arith", "pa_any_cmp",
                       "pa_any_neg", "pa_any_big_binary", "pa_any_invert",
                       "pa_any_is_float", "pa_any_iter_list",
                       "pa_any_arith_t", "pa_any_cmp_t", "pa_any_neg_t",
                       "pa_any_is_float_t", "pa_any_to_f64_t", "pa_any_to_i64_t",
                       "pa_any_load_tag", "pa_any_type_is", "pa_any_dict_items",
                       "pa_json_parse", "pa_json_op",
                       # Class/type-introspection runtime calls requiring the live heap index (plain exceptions excluded).
                       "pa_class_new", "pa_class_name", "pa_class_name_any",
                       "pa_class_eq_any",
                       "pa_class_repr", "pa_is_named_class",
                       "pa_exc_type_name", "pa_is_exc",
                       # Optional/unknown truthiness probes also require the live heap index.
                       "pa_truth_unknown"]
    for f in m.funcs:
        for bb in f.blocks:
            for ins in bb.insts:
                if ins.op == "call.rt":
                    for item in regs:
                        if ins.rt == item:
                            return 1
    return 0

def module_has_big(m: Module) -> int:
    # Presence of big anywhere (globals/slots/params/returns/vregs/const.big) keeps live heap index.
    i: int = 0
    while i < len(m.global_tys):
        if m.global_tys[i] == "big":
            return 1
        i += 1
    f: Func = Func(0, "", "", [], [], [], m.plan)
    fi: int = 0
    while fi < len(m.funcs):
        f = m.funcs[fi]
        if f.ret == "big":
            return 1
        pi: int = 0
        while pi < len(f.params):
            if f.params[pi].ty == "big":
                return 1
            pi += 1
        si: int = 0
        while si < len(f.slot_ty):
            if f.slot_ty[si] == "big":
                return 1
            si += 1
        vi: int = 0
        while vi < len(f.vtypes):
            if f.vtypes[vi] == "big":
                return 1
            vi += 1
        bi: int = 0
        while bi < len(f.blocks):
            ii: int = 0
            while ii < len(f.blocks[bi].insts):
                if f.blocks[bi].insts[ii].op == "const.big":
                    return 1
                ii += 1
            bi += 1
        fi += 1
    return 0

def rt_tls(sym: str) -> str:
    return "%fs:" + sym + "@tpoff"

def emit_rc_temp(st: EmitState, f: Func, v: int) -> None:
    # Inline fast path for RcTemp.
    slow: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, v), abi_arg_i(st, 0))
    emit(st, "\ttestq " + abi_arg_i(st, 0) + ", " + abi_arg_i(st, 0))
    emit(st, "\tje .Ltmpdone_" + asm_number(st, done, 0))
    emit2(st, "movl", rc_count_operand(abi_arg_i(st, 0)), "%eax")
    emit(st, "\tcmpl $0x80000000, %eax")
    emit(st, "\tje .Ltmpdone_" + asm_number(st, done, 0))
    emit(st, "\tcmpl $0, pa_rc_stats_on_fast(%rip)")
    emit(st, "\tjne .Ltmpslow_" + asm_number(st, slow, 0))
    emit(st, "\tcmpl $0, pa_diag_rc_on(%rip)")
    emit(st, "\tjg .Ltmpslow_" + asm_number(st, slow, 0))
    t_len: str = abi_tls(st, "temp_len")
    t_cap: str = abi_tls(st, "temp_cap")
    t_stk: str = abi_tls(st, "temp_stack")
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r10", "%r11")
        t_len = "temp_len@secrel32(%r10)"
        t_cap = "temp_cap@secrel32(%r10)"
        t_stk = "temp_stack@secrel32(%r10)"
    emit2(st, "movq", t_len, "%rax")
    emit2(st, "cmpq", t_cap, "%rax")
    emit(st, "\tjge .Ltmpslow_" + asm_number(st, slow, 0))
    emit2(st, "movq", t_stk, "%r11")
    emit(st, "\tmovq " + abi_arg_i(st, 0) + ", (%r11,%rax,8)")
    emit1(st, "incq", t_len)
    tmp_done: str = ".Ltmpdone_" + asm_number(st, done, 0)
    so: list[str] = cold_begin(st, tmp_done)
    emit(st, ".Ltmpslow_" + asm_number(st, slow, 0) + ":")
    emit_machine_call(st, "pa_rc_temp")
    cold_end(st, so, tmp_done)

def emit_rc_temp_take(st: EmitState, f: Func, v: int) -> None:
    # Inline fast path for RcTempTake (top hit, rescan, spill).
    slow: int = st.lc[0]
    st.lc[0] += 1
    scan_l: int = st.lc[0]
    st.lc[0] += 1
    loop_l: int = st.lc[0]
    st.lc[0] += 1
    found: int = st.lc[0]
    st.lc[0] += 1
    done: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, v), abi_arg_i(st, 0))
    emit(st, "\ttestq " + abi_arg_i(st, 0) + ", " + abi_arg_i(st, 0))
    emit(st, "\tje .Ltkdone_" + asm_number(st, done, 0))
    emit2(st, "movl", rc_count_operand(abi_arg_i(st, 0)), "%eax")
    emit(st, "\tcmpl $0x80000000, %eax")
    emit(st, "\tje .Ltkdone_" + asm_number(st, done, 0))
    emit(st, "\tcmpl $0, pa_rc_stats_on_fast(%rip)")
    emit(st, "\tjne .Ltkslow_" + asm_number(st, slow, 0))
    t_len: str = abi_tls(st, "temp_len")
    t_stk: str = abi_tls(st, "temp_stack")
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r10", "%r11")
        t_len = "temp_len@secrel32(%r10)"
        t_stk = "temp_stack@secrel32(%r10)"
    emit2(st, "movq", t_len, "%rax")
    emit(st, "\ttestq %rax, %rax")
    emit(st, "\tjle .Ltkdone_" + asm_number(st, done, 0))
    emit2(st, "movq", t_stk, "%r11")
    emit(st, "\tcmpq " + abi_arg_i(st, 0) + ", -8(%r11,%rax,8)")
    emit(st, "\tjne .Ltkscan_" + asm_number(st, scan_l, 0))
    emit1(st, "decq", t_len)
    emit(st, "\tjmp .Ltkdone_" + asm_number(st, done, 0))
    emit(st, ".Ltkscan_" + asm_number(st, scan_l, 0) + ":")
    emit(st, "\tsubq $2, %rax")
    emit(st, ".Ltkloop_" + asm_number(st, loop_l, 0) + ":")
    emit(st, "\ttestq %rax, %rax")
    emit(st, "\tjl .Ltkdone_" + asm_number(st, done, 0))
    emit(st, "\tcmpq " + abi_arg_i(st, 0) + ", (%r11,%rax,8)")
    emit(st, "\tje .Ltkfound_" + asm_number(st, found, 0))
    emit(st, "\tdecq %rax")
    emit(st, "\tjmp .Ltkloop_" + asm_number(st, loop_l, 0))
    emit(st, ".Ltkfound_" + asm_number(st, found, 0) + ":")
    emit2(st, "movq", t_len, "%rdx")
    emit(st, "\tdecq %rdx")
    emit1(st, "movq", "%rdx, " + t_len)
    emit(st, "\tmovq (%r11,%rdx,8), %rdx")
    emit(st, "\tmovq %rdx, (%r11,%rax,8)")
    emit(st, "\tjmp .Ltkdone_" + asm_number(st, done, 0))
    emit(st, ".Ltkslow_" + asm_number(st, slow, 0) + ":")
    emit_machine_call(st, "pa_rc_temp_take")
    emit(st, ".Ltkdone_" + asm_number(st, done, 0) + ":")

def emit_rc_mark(st: EmitState, f: Func, ins: Inst) -> None:
    # RcMark loads the current temp_len watermark.
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r10", "%r11")
        emit2(st, "movq", "temp_len@secrel32(%r10)", "%rax")
    else:
        emit2(st, "movq", abi_tls(st, "temp_len"), "%rax")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        d: str = dst_mop(f, st, ins.dst)
        if d != "%rax":
            emit2(st, "movq", "%rax", d)

def emit_rc_cleanup(st: EmitState, f: Func, ins: Inst) -> None:
    # Inline only the unchanged-watermark fast return.
    skip: int = st.lc[0]
    st.lc[0] += 1
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), abi_arg_i(st, 0))
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r10", "%r11")
        emit2(st, "cmpq", "temp_len@secrel32(%r10)", abi_arg_i(st, 0))
    else:
        emit2(st, "cmpq", abi_tls(st, "temp_len"), abi_arg_i(st, 0))
    emit(st, "\tje .Lcln_" + asm_number(st, skip, 0))
    emit_machine_call(st, "pa_rc_cleanup")
    emit(st, ".Lcln_" + asm_number(st, skip, 0) + ":")

def any_tag_arg(f: Func, rt: str, v: int) -> str:
    # AnyBigBinary uses tag -1 for u64 operands and 1 for other fixed-width ints.
    if rt == "pa_any_big_binary":
        t: str = f.vtypes[v] if v >= 0 and v < len(f.vtypes) else ""
        if t == "u64":
            return "$-1"
        if is_fixed_ty_a(t) == 1:
            return "$1"
    return tag_src(f, v)

def gen_any_tagged(st: EmitState, f: Func, ins: Inst) -> None:
    # Tagged dynamic ops (type_tags=0, SysV): returns PaAnyPair {rax=payload, rdx=tag} (AnyCmp returns bool).
    #   AnyArith/AnyCmp/AnyBigBinary: (op, a, tag_a, b, tag_b[, reuse])
    #   AnyNeg/AnyInvert:             (a, tag_a[, reuse])
    # Unary ops (AnyIsFloat/AnyToF64/AnyToI64): (a, tag_a).
    rt: str = ins.rt
    first: int = st.abi.win64 if abi_pair_result(rt) else 0
    if rt in ("pa_any_arith", "pa_any_cmp", "pa_any_big_binary"):
        abi_emit_int_arg(st, first, src_mop(f, st, ins.uses[0]))
        abi_emit_int_arg(st, first + 1, src_mop(f, st, ins.uses[1]))
        abi_emit_int_arg(st, first + 2, any_tag_arg(f, rt, ins.uses[1]))
        abi_emit_int_arg(st, first + 3, src_mop(f, st, ins.uses[2]))
        abi_emit_int_arg(st, first + 4, any_tag_arg(f, rt, ins.uses[2]))
        if rt == "pa_any_arith":
            abi_emit_int_arg(st, first + 5, "$" + str(any_reuse_arg(st, f, ins)))
        if rt == "pa_any_cmp":
            emit_machine_call(st, "pa_any_cmp_t")
        else:
            abi_call_pair(st, rt + "_t")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            d: str = dst_mop(f, st, ins.dst)
            if rt == "pa_any_cmp":
                emit2(st, "movq", "%rax", d)
            else:
                abi_emit_ret_pair(st, d, tag_mem(f, ins.dst) if vreg_tagged(f, ins.dst) == 1 else "")
        return
    if rt in ("pa_any_neg", "pa_any_invert"):
        abi_emit_int_arg(st, first, src_mop(f, st, ins.uses[0]))
        abi_emit_int_arg(st, first + 1, tag_src(f, ins.uses[0]))
        if rt == "pa_any_neg":
            abi_emit_int_arg(st, first + 2, "$" + str(any_reuse_arg(st, f, ins)))
        abi_call_pair(st, rt + "_t")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            abi_emit_ret_pair(st, dst_mop(f, st, ins.dst), tag_mem(f, ins.dst) if vreg_tagged(f, ins.dst) == 1 else "")
        return
    abi_emit_int_arg(st, 0, src_mop(f, st, ins.uses[0]))
    abi_emit_int_arg(st, 1, tag_src(f, ins.uses[0]))
    callee2: str = "pa_any_is_float_t"
    if rt == "pa_any_to_f64":
        callee2 = "pa_any_to_f64_t"
    elif rt == "pa_any_to_i64":
        callee2 = "pa_any_to_i64_t"
    emit_machine_call(st, callee2)
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        d3: str = dst_mop(f, st, ins.dst)
        if rt == "pa_any_to_f64":
            move_fp(st, d3, "%xmm0")
        else:
            emit2(st, "movq", "%rax", d3)

def emit_call_dst_tag(st: EmitState, f: Func, ins: Inst) -> None:
    # Store tag for unknown call dst (AnyFromF64->FBOX(3), StrAny->STR(4), else UNK).
    if ins.dst < 0 or ins.dst >= f.nv:
        return
    if f.use_count[ins.dst] == 0:
        return
    if vreg_tagged(f, ins.dst) == 0:
        return
    t: int = 0
    if ins.rt == "pa_any_from_f64":
        t = 3
    elif ins.rt == "pa_str_any":
        t = 4
    emit_tag_imm(st, f, ins.dst, t)

def gen_rc_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    if ins.rt == "pa_rc_inc":
        emit_inc(st, f, ins.uses[0])
        return True
    if ins.rt == "pa_rc_dec":
        emit_dec(st, f, ins.uses[0])
        return True
    if ins.rt == "pa_rc_dec_exit":
        # Exit-time global root release (not hot; ordinary 1-pointer call).
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
        emit_machine_call(st, "pa_rc_dec_exit")
        return True
    if ins.rt == "pa_rc_temp":
        emit_rc_temp(st, f, ins.uses[0])
        return True
    if ins.rt == "pa_rc_temp_take":
        emit_rc_temp_take(st, f, ins.uses[0])
        return True
    if ins.rt == "pa_rc_mark":
        emit_rc_mark(st, f, ins)
        return True
    if (ins.rt == "pa_rc_inc_unknown" or ins.rt == "pa_rc_dec_unknown" or
            ins.rt == "pa_rc_temp_unknown"):
        # Tag-based RC inline: tag==0 falls back to probe; tags 3..5/>=8 call pa_rc_*; non-heap skips.
        if vreg_tagged(f, ins.uses[0]) == 1:
            gen_rc_unknown_tagged(st, f, ins)
            return True
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
        emit_machine_call(st, ins.rt)
        return True
    if ins.rt == "pa_rc_cleanup":
        emit_rc_cleanup(st, f, ins)
        return True
    if ins.rt == "pa_vt_shutdown" or ins.rt == "pa_gc_shutdown" or ins.rt == "pa_rc_shutdown":
        emit_machine_call(st, ins.rt)
        return True
    return False

def emit_rt_rax_result(st: EmitState, f: Func, ins: Inst) -> None:
    dst: str = dst_mop(f, st, ins.dst)
    if dst != "%rax":
        emit2(st, "movq", "%rax", dst)


def gen_fp_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    match ins.rt:
        case "pa_any_from_f64":
            # Single double arg in %xmm0, returns i64 (or boxed float pointer) in %rax.
            emit_fp_arg(st, src_mop(f, st, ins.uses[0]), "%xmm0")
            emit_machine_call(st, ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
                emit_call_dst_tag(st, f, ins)
        case "pa_print_f64":
            # PrintF64 takes a single float arg in %xmm0.
            emit_fp_arg(st, src_mop(f, st, ins.uses[0]), "%xmm0")
            emit_machine_call(st, ins.rt)
        case "pa_fmt_f64":
            abi_emit_arg(st, 0, 1, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 0, 0, src_mop(f, st, ins.uses[1]))
            emit_machine_call(st, ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
        case "pa_sys_float_info_f":
            emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
            emit_machine_call(st, ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        case "pa_math_fabs":
            # Single double arg in %xmm0, returns double in %xmm0.
            emit_fp_arg(st, src_mop(f, st, ins.uses[0]), "%xmm0")
            emit_machine_call(st, ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        case _:
            return False
    return True

def gen_special_abi_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    if (ins.rt == "pa_float_is_integer" or ins.rt == "pa_float_hex" or
            ins.rt == "pa_float_as_integer_ratio" or ins.rt == "pa_hash_f64"):
        # Single double arg in %xmm0, returns non-float (bool/str*/tuple*/i64) in %rax.
        emit_fp_arg(st, src_mop(f, st, ins.uses[0]), "%xmm0")
        emit_machine_call(st, ins.rt)
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            df1: str = dst_mop(f, st, ins.dst)
            if df1 != "%rax":
                emit2(st, "movq", "%rax", df1)
        return True
    match ins.rt:
        case "pa_round_f64":
            abi_emit_arg(st, 0, 1, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 0, 0, src_mop(f, st, ins.uses[1]))
            emit_machine_call(st, ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        case "pa_eh_land":
            emit2(st, "movq", "%rax", st.abi.arg_int[0])
            emit_machine_call(st, ins.rt)
        case "pa_list_sum_f64" | "pa_range_sum_f64":
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 1, 0, src_mop(f, st, ins.uses[1]))
            emit_machine_call(st, ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        case "pa_list_contains_f64":
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 1, 0, src_mop(f, st, ins.uses[1]))
            emit_machine_call(st, ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
        case "pa_chan_send_f":
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 1, 0, src_mop(f, st, ins.uses[1]))
            emit_machine_call(st, ins.rt)
        case "pa_big_from_f64":
            emit_fp_arg(st, src_mop(f, st, ins.uses[0]), "%xmm0")
            emit_machine_call(st, ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
        case "pa_buffer_set_f64":
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 0, 1, src_mop(f, st, ins.uses[1]))
            abi_emit_arg(st, 2, 1, 0, src_mop(f, st, ins.uses[2]))
            emit_machine_call(st, ins.rt)
        case "pa_complex_new":
            emit_fp_arg(st, src_mop(f, st, ins.uses[0]), "%xmm0")
            emit_fp_arg(st, src_mop(f, st, ins.uses[1]), "%xmm1")
            emit_machine_call(st, ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
        case "pa_big_cmp_f64" | "pa_num_cmp_i64_f64":
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 1, 0, src_mop(f, st, ins.uses[1]))
            emit_machine_call(st, ins.rt)
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
        case "pa_asyncio_sleep":
            # Double arg in %xmm0, returns coroutine pointer in %rax.
            emit_fp_arg(st, src_mop(f, st, ins.uses[0]), "%xmm0")
            emit_machine_call(st, "pa_asyncio_sleep")
            if ins.dst >= 0 and f.use_count[ins.dst] > 0:
                emit_rt_rax_result(st, f, ins)
                emit_call_dst_tag(st, f, ins)
        case _:
            return False
    return True

def gen_sqrt_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    # Inline math.sqrt fast path: sqrtsd when non-negative, else runtime call (preserve label order).
    if ins.rt == "pa_math_sqrt" and len(ins.uses) > 0:
        dty0: str = ""
        if ins.dst >= 0 and ins.dst < len(f.vtypes):
            dty0 = f.vtypes[ins.dst]
        if is_fp_ty(dty0) == 1:
            x0: str = src_mop(f, st, ins.uses[0])
            if x0.startswith("$"):
                fail("sqrt immediate arg")
            if sqrt_nonnegative(f, st, ins.uses[0]):
                move_fp(st, "%xmm0", x0)
                emit2(st, "sqrtsd", "%xmm0", "%xmm0")
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
                return True
            if is_mem(x0):
                emit2(st, "movsd", x0, "%xmm0")
            else:
                emit2(st, "movapd", x0, "%xmm0")
            emit2(st, "xorpd", "%xmm1", "%xmm1")
            emit2(st, "comisd", "%xmm0", "%xmm1")
            cold0: int = st.lc[0]
            st.lc[0] += 1
            done0: int = st.lc[0]
            st.lc[0] += 1
            emit1(st, "ja", ".Lsqrtneg_" + asm_number(st, cold0, 0))
            emit2(st, "sqrtsd", "%xmm0", "%xmm0")
            emit1(st, "jmp", ".Lsqrtdone_" + asm_number(st, done0, 0))
            emit(st, ".Lsqrtneg_" + asm_number(st, cold0, 0) + ":")
            emit_machine_call(st, "pa_math_sqrt")
            emit(st, ".Lsqrtdone_" + asm_number(st, done0, 0) + ":")
            dd0: str = dst_mop(f, st, ins.dst)
            move_fp(st, dd0, "%xmm0")
            return True
    return False

def gen_generic_rt(st: EmitState, f: Func, ins: Inst) -> None:
    callee: str = ins.rt
    # dict[str, scalar] fast entries use _str variants.
    if (ins.rt == "pa_dict_get" or ins.rt == "pa_dict_set" or
            ins.rt == "pa_dict_contains" or ins.rt == "pa_dict_get_or" or
            ins.rt == "pa_dict_get_opt" or ins.rt == "pa_dict_bump") and len(ins.uses) > 0:
        aty0: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
        if strdict_fast_shape(aty0):
            if ins.rt == "pa_dict_get":
                callee = "pa_dict_get_str"
            elif ins.rt == "pa_dict_set":
                callee = "pa_dict_set_str"
            elif ins.rt == "pa_dict_get_or" or ins.rt == "pa_dict_bump":
                callee = "pa_dict_bump_str" if ins.rt == "pa_dict_bump" else "pa_dict_get_or_str"
            elif ins.rt == "pa_dict_get_opt":
                callee = "pa_dict_get_opt_str"
            else:
                callee = "pa_dict_contains_str"
    # Never drop queue element kind or regex flags from the native call.
    nuse: int = rt_use_count(ins)
    abi_emit_generic_rt_args(st, f, ins, nuse)
    if f.plan.opt2 == 1 and callee == "pa_dict_bump_str" and indexed_str_key(st, f, ins):
        emit_str_bump(st)
    else:
        emit_machine_call(st, callee)
    if ins.dst >= 0:
        if f.use_count[ins.dst] > 0:
            d: str = dst_mop(f, st, ins.dst)
            dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
            # raw_ret entries (e.g. dict getters) return bits in %rax; move to %xmm0 for float dst.
            if rt_raw_ret(ins.rt):
                if is_fp_ty(dty) == 1:
                    emit2(st, "movq", "%rax", "%xmm0")
                    move_fp(st, d, "%xmm0")
                elif d != "%rax":
                    emit2(st, "movq", "%rax", d)
            elif is_fp_ty(dty) == 1:
                move_fp(st, d, "%xmm0")
            elif d != "%rax":
                emit2(st, "movq", "%rax", d)
            emit_call_dst_tag(st, f, ins)

def gen_native_rt(st: EmitState, f: Func, ins: Inst) -> None:
    # Native module calls (SysV): doubles in %xmm0.., others in %rdi..; return in %xmm0/%rax.
    ntypes: list[str] = []
    ni: int = 0
    while ni < len(ins.uses):
        ntypes.append(f.vtypes[ins.uses[ni]] if ins.uses[ni] < len(f.vtypes) else "")
        ni += 1
    nlocs: list[list[int]] = classify_args_abi(st.abi, ntypes)
    abi_emit_native_args(st, f, ins, nlocs)
    emit_machine_call(st, ins.rt)
    if ins.dst >= 0:
        if f.use_count[ins.dst] > 0:
            nd: str = dst_mop(f, st, ins.dst)
            ndty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
            if is_fp_ty(ndty) == 1:
                move_fp(st, nd, "%xmm0")
            elif nd != "%rax":
                emit2(st, "movq", "%rax", nd)
            emit_call_dst_tag(st, f, ins)

def gen_buffer_rt_slot(f: Func, st: EmitState, v: int) -> int:
    # Return the named slot if v is loaded from a named slot inside the current block
    # with no intervening store/addr to that slot.
    if st.cur_block < 0 or st.cur_block >= len(f.blocks):
        return -1
    bi_insts: list[Inst] = f.blocks[st.cur_block].insts
    k: int = st.cur_pos - 1
    while k >= 0:
        x: Inst = bi_insts[k]
        if x.dst == v:
            if x.op == "load.slot" and x.sidx >= 0 and x.sidx < f.n_named:
                s: int = x.sidx
                j: int = k + 1
                while j < st.cur_pos:
                    y: Inst = bi_insts[j]
                    if (y.op == "store.slot" or y.op == "slot.addr") and y.sidx == s:
                        return -1
                    j += 1
                return s
            return -1
        k -= 1
    return -1


def gen_buffer_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    # Inline -O2 fast path for PaBuffer (magic +0, data +8, len +16, elem_kind +24).
    # Falls back to runtime for null/bad magic, negative/OOB index, or other elem_kind.
    if f.plan.opt2 != 1:
        return False
    rt: str = ins.rt
    if rt in ("pa_buffer_get_f64_u", "pa_buffer_set_f64_u",
              "pa_buffer_get_i64_u", "pa_buffer_set_i64_u"):
        is_set_u: int = 1 if (rt == "pa_buffer_set_f64_u" or rt == "pa_buffer_set_i64_u") else 0
        is_int_u: int = 1 if (rt == "pa_buffer_get_i64_u" or rt == "pa_buffer_set_i64_u") else 0
        if len(ins.uses) != (5 if is_set_u == 1 else 4):
            return False
        idx_op_u: str = src_mop(f, st, ins.uses[1])
        ireg_u: str = idx_op_u if (idx_op_u.startswith("%") and idx_op_u != "%r10") else st.abi.arg_int[1]
        if ireg_u != idx_op_u:
            abi_emit_arg(st, 1, 0, 1, idx_op_u)
        data_op_u: str = src_mop(f, st, ins.uses[3 if is_set_u == 1 else 2])
        dreg_u: str = data_op_u if data_op_u.startswith("%") else "%r10"
        if dreg_u != data_op_u:
            emit2(st, "movq", data_op_u, "%r10")
        if rt == "pa_buffer_get_f64_u":
            emit2(st, "movsd", "(" + dreg_u + "," + ireg_u + ",8)", "%xmm0")
        elif rt == "pa_buffer_set_f64_u":
            vop_fu: str = src_mop(f, st, ins.uses[2])
            if not vop_fu.startswith("%xmm"):
                move_fp(st, "%xmm0", vop_fu)
                vop_fu = "%xmm0"
            emit2(st, "movsd", vop_fu, "(" + dreg_u + "," + ireg_u + ",8)")
        elif rt == "pa_buffer_get_i64_u":
            emit2(st, "movslq", "(" + dreg_u + "," + ireg_u + ",4)", "%rax")
        else:
            vop_iu: str = src_mop(f, st, ins.uses[2])
            if vop_iu.startswith("$") and -2147483648 <= int(vop_iu[1:]) <= 2147483647:
                emit2(st, "movl", vop_iu, "(" + dreg_u + "," + ireg_u + ",4)")
            else:
                if vop_iu.startswith("$"):
                    emit1(st, "movabsq", "$" + hex64(int(vop_iu[1:])) + ", %rax")
                else:
                    move_to(st, "%rax", vop_iu)
                emit2(st, "movl", "%eax", "(" + dreg_u + "," + ireg_u + ",4)")
        if is_set_u == 0 and ins.dst >= 0 and f.use_count[ins.dst] > 0:
            if is_int_u == 1:
                emit_rt_rax_result(st, f, ins)
            else:
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        return True
    if rt in ("pa_buffer_get_f64_h", "pa_buffer_set_f64_h",
              "pa_buffer_get_i64_h", "pa_buffer_set_i64_h"):
        is_set_h: int = 1 if (rt == "pa_buffer_set_f64_h" or rt == "pa_buffer_set_i64_h") else 0
        is_int_h: int = 1 if (rt == "pa_buffer_get_i64_h" or rt == "pa_buffer_set_i64_h") else 0
        if len(ins.uses) != (5 if is_set_h == 1 else 4):
            return False
        base_rt: str = rt[:len(rt) - 2]
        a1_h: str = st.abi.arg_int[1]
        abi_emit_arg(st, 1, 0, 1, src_mop(f, st, ins.uses[1]))
        len_op: str = src_mop(f, st, ins.uses[4 if is_set_h == 1 else 3])
        data_op: str = src_mop(f, st, ins.uses[3 if is_set_h == 1 else 2])
        slow_h: str = fresh_label(st, "bufslow")
        done_h: str = fresh_label(st, "bufdone")
        emit2(st, "cmpq", len_op, a1_h)
        emit1(st, "jae", slow_h)
        if data_op.startswith("%"):
            dreg: str = data_op
        else:
            emit2(st, "movq", data_op, "%r10")
            dreg = "%r10"
        if rt == "pa_buffer_get_f64_h":
            emit2(st, "movsd", "(" + dreg + "," + a1_h + ",8)", "%xmm0")
        elif rt == "pa_buffer_set_f64_h":
            move_fp(st, "%xmm0", src_mop(f, st, ins.uses[2]))
            emit2(st, "movsd", "%xmm0", "(" + dreg + "," + a1_h + ",8)")
        elif rt == "pa_buffer_get_i64_h":
            emit2(st, "movslq", "(" + dreg + "," + a1_h + ",4)", "%rax")
        else:
            vop_h: str = src_mop(f, st, ins.uses[2])
            if vop_h.startswith("$"):
                vi_h: int = int(vop_h[1:])
                if vi_h >= -2147483648 and vi_h <= 2147483647:
                    emit2(st, "movl", vop_h, "(" + dreg + "," + a1_h + ",4)")
                else:
                    emit1(st, "movabsq", "$" + hex64(vi_h) + ", %rax")
                    emit2(st, "movl", "%eax", "(" + dreg + "," + a1_h + ",4)")
            else:
                move_to(st, "%rax", vop_h)
                emit2(st, "movl", "%eax", "(" + dreg + "," + a1_h + ",4)")
        if not st.in_step:
            saved_out_h: list[str] = st.out
            saved_rax_h: int = st.rax_store_end
            saved_cmt_h: int = st.comment_end
            st.out = st.cold_out
            emit(st, slow_h + ":")
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 0, 1, src_mop(f, st, ins.uses[1]))
            if is_set_h == 1:
                if is_int_h == 1:
                    abi_emit_arg(st, 2, 0, 2, src_mop(f, st, ins.uses[2]))
                else:
                    abi_emit_arg(st, 2, 1, 0, src_mop(f, st, ins.uses[2]))
            emit_machine_call(st, base_rt)
            emit1(st, "jmp", done_h)
            st.out = saved_out_h
            st.rax_store_end = saved_rax_h
            st.comment_end = saved_cmt_h
            emit(st, done_h + ":")
        else:
            emit1(st, "jmp", done_h)
            emit(st, slow_h + ":")
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 0, 1, src_mop(f, st, ins.uses[1]))
            if is_set_h == 1:
                if is_int_h == 1:
                    abi_emit_arg(st, 2, 0, 2, src_mop(f, st, ins.uses[2]))
                else:
                    abi_emit_arg(st, 2, 1, 0, src_mop(f, st, ins.uses[2]))
            emit_machine_call(st, base_rt)
            emit(st, done_h + ":")
        if is_set_h == 0 and ins.dst >= 0 and f.use_count[ins.dst] > 0:
            if is_int_h == 1:
                emit_rt_rax_result(st, f, ins)
            else:
                move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        return True
    if rt not in ("pa_buffer_get_f64", "pa_buffer_set_f64",
                  "pa_buffer_get_i64", "pa_buffer_set_i64"):
        return False
    is_set: int = 1 if (rt == "pa_buffer_set_f64" or rt == "pa_buffer_set_i64") else 0
    is_int: int = 1 if (rt == "pa_buffer_get_i64" or rt == "pa_buffer_set_i64") else 0
    if len(ins.uses) != (3 if is_set == 1 else 2):
        return False
    a0: str = st.abi.arg_int[0]
    a1: str = st.abi.arg_int[1]
    abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
    abi_emit_arg(st, 1, 0, 1, src_mop(f, st, ins.uses[1]))
    if is_set == 1:
        if is_int == 1:
            abi_emit_arg(st, 2, 0, 2, src_mop(f, st, ins.uses[2]))
        else:
            abi_emit_arg(st, 2, 1, 0, src_mop(f, st, ins.uses[2]))
    slow: str = fresh_label(st, "bufslow")
    done: str = fresh_label(st, "bufdone")
    want_kind: str = "$1" if is_int == 1 else "$0"
    bslot: int = gen_buffer_rt_slot(f, st, ins.uses[0])
    bkey: int = bslot * 4 + is_int if bslot >= 0 else -1
    hdr_ok: int = 0
    if bkey >= 0:
        for bk in st.buf_ok:
            if bk == bkey:
                hdr_ok = 1
                break
    if hdr_ok == 0:
        emit2(st, "testq", a0, a0)
        emit1(st, "je", slow)
        emit1(st, "movabsq", "$0x4255464600000001, %rax")
        emit2(st, "cmpq", "%rax", "(" + a0 + ")")
        emit1(st, "jne", slow)
    emit2(st, "cmpq", "16(" + a0 + ")", a1)
    emit1(st, "jae", slow)
    if hdr_ok == 0:
        emit2(st, "cmpq", want_kind, "24(" + a0 + ")")
        emit1(st, "jne", slow)
        # Do not cache bkey in st.buf_ok: the slow path handles non-default
        # elem_kind values (e.g. f32) and returns normally to done.
    emit2(st, "movq", "8(" + a0 + ")", "%r10")
    if rt == "pa_buffer_get_f64":
        emit2(st, "movsd", "(%r10," + a1 + ",8)", "%xmm0")
    elif rt == "pa_buffer_set_f64":
        fp_arg: str = "%xmm2" if st.abi.win64 == 1 else "%xmm0"
        emit2(st, "movsd", fp_arg, "(%r10," + a1 + ",8)")
    elif rt == "pa_buffer_get_i64":
        emit2(st, "movslq", "(%r10," + a1 + ",4)", "%rax")
    else:
        i32_arg: str = "%r8d" if st.abi.win64 == 1 else "%edx"
        emit2(st, "movl", i32_arg, "(%r10," + a1 + ",4)")
    if not st.in_step:
        saved_out_b: list[str] = st.out
        saved_rax_b: int = st.rax_store_end
        saved_cmt_b: int = st.comment_end
        st.out = st.cold_out
        emit(st, slow + ":")
        emit_machine_call(st, rt)
        emit1(st, "jmp", done)
        st.out = saved_out_b
        st.rax_store_end = saved_rax_b
        st.comment_end = saved_cmt_b
        emit(st, done + ":")
    else:
        emit1(st, "jmp", done)
        emit(st, slow + ":")
        emit_machine_call(st, rt)
        emit(st, done + ":")
    if is_set == 0 and ins.dst >= 0 and f.use_count[ins.dst] > 0:
        if is_int == 1:
            emit_rt_rax_result(st, f, ins)
        else:
            move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
    return True


def gen_bytes_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    # Inline -O2 fast path for pa_bytes_at (PaStr layout: len +8, data +24).
    # Falls back to runtime for null pointer, negative index, or out-of-range.
    if f.plan.opt2 != 1:
        return False
    if ins.rt == "pa_bytes_at_h" and len(ins.uses) == 4:
        a1_b: str = st.abi.arg_int[1]
        abi_emit_arg(st, 1, 0, 1, src_mop(f, st, ins.uses[1]))
        len_b: str = src_mop(f, st, ins.uses[3])
        data_b: str = src_mop(f, st, ins.uses[2])
        slow_b: str = fresh_label(st, "bytesslow")
        done_b: str = fresh_label(st, "bytesdone")
        emit2(st, "cmpq", len_b, a1_b)
        emit1(st, "jae", slow_b)
        if data_b.startswith("%"):
            dreg_b: str = data_b
        else:
            emit2(st, "movq", data_b, "%r10")
            dreg_b = "%r10"
        emit2(st, "movzbq", "(" + dreg_b + "," + a1_b + ")", "%rax")
        if not st.in_step:
            saved_out_bh: list[str] = st.out
            saved_rax_bh: int = st.rax_store_end
            saved_cmt_bh: int = st.comment_end
            st.out = st.cold_out
            emit(st, slow_b + ":")
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 0, 1, src_mop(f, st, ins.uses[1]))
            emit_machine_call(st, "pa_bytes_at")
            emit1(st, "jmp", done_b)
            st.out = saved_out_bh
            st.rax_store_end = saved_rax_bh
            st.comment_end = saved_cmt_bh
            emit(st, done_b + ":")
        else:
            emit1(st, "jmp", done_b)
            emit(st, slow_b + ":")
            abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
            abi_emit_arg(st, 1, 0, 1, src_mop(f, st, ins.uses[1]))
            emit_machine_call(st, "pa_bytes_at")
            emit(st, done_b + ":")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            emit_rt_rax_result(st, f, ins)
        return True
    if ins.rt != "pa_bytes_at" or len(ins.uses) != 2:
        return False
    a0: str = st.abi.arg_int[0]
    a1: str = st.abi.arg_int[1]
    abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
    abi_emit_arg(st, 1, 0, 1, src_mop(f, st, ins.uses[1]))
    slow: str = fresh_label(st, "bytesslow")
    done: str = fresh_label(st, "bytesdone")
    bslot: int = gen_buffer_rt_slot(f, st, ins.uses[0])
    bkey: int = bslot * 4 + 2 if bslot >= 0 else -1
    hdr_ok: int = 0
    if bkey >= 0:
        for bk in st.buf_ok:
            if bk == bkey:
                hdr_ok = 1
                break
    if hdr_ok == 0:
        emit2(st, "testq", a0, a0)
        emit1(st, "je", slow)
        if bkey >= 0:
            st.buf_ok.append(bkey)
    emit2(st, "cmpq", "8(" + a0 + ")", a1)
    emit1(st, "jae", slow)
    emit2(st, "movq", "24(" + a0 + ")", "%r10")
    emit2(st, "movzbq", "(%r10," + a1 + ")", "%rax")
    if not st.in_step:
        saved_out_bs: list[str] = st.out
        saved_rax_bs: int = st.rax_store_end
        saved_cmt_bs: int = st.comment_end
        st.out = st.cold_out
        emit(st, slow + ":")
        emit_machine_call(st, "pa_bytes_at")
        emit1(st, "jmp", done)
        st.out = saved_out_bs
        st.rax_store_end = saved_rax_bs
        st.comment_end = saved_cmt_bs
        emit(st, done + ":")
    else:
        emit1(st, "jmp", done)
        emit(st, slow + ":")
        emit_machine_call(st, "pa_bytes_at")
        emit(st, done + ":")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        emit_rt_rax_result(st, f, ins)
    return True


def gen_str_encode_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    # Inline -O2 fast path for ASCII str.encode() (s->pub == s->len):
    # retain s in place without calling pa_str_encode.
    if f.plan.opt2 != 1 or ins.rt != "pa_str_encode" or len(ins.uses) != 1:
        return False
    a0: str = st.abi.arg_int[0]
    abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
    slow: str = fresh_label(st, "encslow")
    ret_l: str = fresh_label(st, "encret")
    done: str = fresh_label(st, "encdone")
    emit2(st, "testq", a0, a0)
    emit1(st, "je", slow)
    emit2(st, "movq", "(" + a0 + ")", "%rax")
    emit2(st, "cmpq", "8(" + a0 + ")", "%rax")
    emit1(st, "jne", slow)
    emit2(st, "movl", "-16(" + a0 + ")", "%eax")
    emit2(st, "cmpl", "$0x80000000", "%eax")
    emit1(st, "je", ret_l)
    emit2(st, "cmpl", "$0", "pa_rc_stats_on_fast(%rip)")
    emit1(st, "jne", slow)
    emit2(st, "cmpl", "$0", "pa_rc_atomic_enabled(%rip)")
    emit1(st, "jne", slow)
    emit2(st, "testl", "%eax", "%eax")
    emit1(st, "jle", slow)
    emit2(st, "addl", "$1", "%eax")
    emit2(st, "movl", "%eax", "-16(" + a0 + ")")
    emit(st, ret_l + ":")
    emit2(st, "movq", a0, "%rax")
    so_e: list[str] = cold_begin(st, done)
    emit(st, slow + ":")
    emit_machine_call(st, "pa_str_encode")
    cold_end(st, so_e, done)
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        emit_rt_rax_result(st, f, ins)
    return True


def gen_call_rt(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if tag_rt_call(st, f, ins):
        return
    if ins.rt == "pa_dict_try_get":
        gen_dict_tryget(st, m, f, ins)
        return
    if gen_rc_rt(st, f, ins):
        return
    if gen_buffer_rt(st, f, ins):
        return
    if gen_bytes_rt(st, f, ins):
        return
    if gen_str_encode_rt(st, f, ins):
        return
    if gen_fp_rt(st, f, ins):
        return
    if gen_special_abi_rt(st, f, ins):
        return
    # asyncio float marshaling helpers live in gen_async_special_rt.
    if gen_async_special_rt(st, f, ins):
        return
    if gen_sqrt_rt(st, f, ins):
        return
    # Unknown dynamic ops dispatch to tagged variants (returns %rax/%rdx).
    if m.tags_on == 1:
        if (ins.rt == "pa_any_arith" or ins.rt == "pa_any_cmp" or
                ins.rt == "pa_any_neg" or ins.rt == "pa_any_big_binary" or
                ins.rt == "pa_any_invert"):
            gen_any_tagged(st, f, ins)
            return
        if (len(ins.uses) == 1 and vreg_tagged(f, ins.uses[0]) == 1 and
                (ins.rt == "pa_any_is_float" or ins.rt == "pa_any_to_f64" or
                 ins.rt == "pa_any_to_i64")):
            gen_any_tagged(st, f, ins)
            return
    if gen_dyn_from_optional_tagged(st, m, f, ins):
        return
    if is_print_rt(ins.rt) or rt_is_generic(ins.rt):
        gen_generic_rt(st, f, ins)
        return
    if is_native_mod_rt(ins.rt):
        gen_native_rt(st, f, ins)
        return
    fail("unsupported call.rt: " + ins.rt)

# dict[str, scalar] and set[str] fast runtime entries (same arg marshaling).
def strdict_fast_shape(ty: str) -> bool:
    # set[str] uses the _str fast entry.
    if ty == "set[str]":
        return True
    if not ty.startswith("dict["):
        return False
    cpos: int = ty.find(",")
    if cpos < 0:
        return False
    kt: str = ty[5:cpos]
    vt: str = ty[cpos + 2:len(ty) - 1]
    if kt != "str" and kt != "bytes":
        return False
    if vt in ("int", "float", "bool"):
        return True
    return False

def rt_is_generic(name: str) -> bool:
    return name in GENERIC_RTS

# Native module runtime symbol prefix: pa_<module>_<member> ('.' replaced by '_').
NATIVE_RT_PREFIXES: list[str] = ["pa_math_", "pa_os_", "pa_time_", "pa_random_",
                                 "pa_net_", "pa_sys_", "pa_re_", "pa_deque_", "pa_collections_",
                                 "pa_dict_from_", "pa_dict_set_default_", "pa_itertools_",
                                 "pa_functools_"]

def is_native_mod_rt(name: str) -> bool:
    i: int = 0
    while i < len(NATIVE_RT_PREFIXES):
        p: str = NATIVE_RT_PREFIXES[i]
        if len(name) >= len(p) and name[0:len(p)] == p:
            # Symbols with dedicated lowering paths are intercepted above (sqrt/fabs/etc.).
            if name == "pa_math_sqrt":
                return False
            return name != "pa_math_fabs"
        i += 1
    return False

def gen_list_new(st: EmitState, f: Func, ins: Inst) -> None:
    # List construction (-O0): pa_list_new(n, kind) plus per-element append.
    # pa_list_append(list, elem, heap_kind).
    kind: int = container_elem_kind(f.types, ins.typ)
    # Recover unset MakeList imm=3: 1 if all elements share a heap type, else 2.
    if kind == 3 and len(ins.uses) > 0:
        kind = make_list_kind(f, ins)
    d: str = dst_mop(f, st, ins.dst)
    emit2(st, "movq", "$" + str(text_reserve_hint(f, st, ins)), st.abi.arg_int[0])
    emit2(st, "movq", "$" + str(kind), st.abi.arg_int[1])
    emit_machine_call(st, "pa_list_new")
    emit2(st, "movq", "%rax", d)
    i: int = 0
    while i < len(ins.uses):
        hk: int = kind
        if kind != 0 and kind != 1:
            hk = 2
            vt: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
            if vt == "float":
                hk = 4
            elif vt != "":
                et: int = ty_class(f.types, vt)
                if et == 1:
                    hk = 1
                elif et == 0:
                    hk = 0
        emit2(st, "movq", d, st.abi.arg_int[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[i]), st.abi.arg_int[1])
        emit2(st, "movq", "$" + str(hk), st.abi.arg_int[2])
        emit_machine_call(st, "pa_list_append")
        i += 1
