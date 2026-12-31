# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def abi_is_win64(st: EmitState) -> int:
    return st.abi.win64


def abi_shadow(st: EmitState) -> int:
    return st.abi.shadow_space


def abi_arg_i(st: EmitState, idx: int) -> str:
    return st.abi.arg_int[idx]


def abi_tls(st: EmitState, sym: str) -> str:
    return abi_tls_for(st.abi, sym)


def abi_reg32(reg: str) -> str:
    if reg == "%rax":
        return "%eax"
    if reg == "%rcx":
        return "%ecx"
    if reg == "%rdx":
        return "%edx"
    if reg == "%r10":
        return "%r10d"
    if reg == "%r11":
        return "%r11d"
    return reg


def abi_tls_win_base(st: EmitState, base: str, idx: str) -> None:
    # PE-COFF x64 TLS block lookup: idx = _tls_index; base = gs:[0x58][idx].
    emit(st, "\tmovl _tls_index(%rip), " + abi_reg32(idx))
    emit(st, "\tmovq %gs:88, " + base)
    emit(st, "\tmovq (" + base + "," + idx + ",8), " + base)


def abi_ptag_clear_r10(st: EmitState) -> None:
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r10", "%rax")
        emit2(st, "movq", "$0", "pa_ptag_in@secrel32(%r10)")
        emit2(st, "movq", "$0", "pa_ptag_len@secrel32(%r10)")
        emit1(st, "xorl", "%r10d, %r10d")
    else:
        emit2(st, "movq", "$0", abi_tls(st, "pa_ptag_in"))
        emit2(st, "movq", "$0", abi_tls(st, "pa_ptag_len"))


def abi_dyn_flag_store(st: EmitState, sym: str, val: str, base: str, idx: str) -> None:
    if st.abi.win64 == 1:
        abi_tls_win_base(st, base, idx)
        emit2(st, "movq", val, sym + "@secrel32(" + base + ")")
    else:
        emit2(st, "movq", val, abi_tls(st, sym))


def abi_ptag_load_entry(st: EmitState) -> None:
    if st.abi.win64 == 1:
        emit1(st, "pushq", "%r10")
        abi_tls_win_base(st, "%r10", "%rax")
        emit2(st, "movq", "pa_ptag_in@secrel32(%r10)", "%r11")
        emit2(st, "movq", "$0", "pa_ptag_in@secrel32(%r10)")
        emit2(st, "movq", "pa_ptag_len@secrel32(%r10)", "%rax")
        emit2(st, "movq", "$0", "pa_ptag_len@secrel32(%r10)")
        emit1(st, "popq", "%r10")
    else:
        pt_in: str = abi_tls_for(st.abi, "pa_ptag_in")
        pt_len: str = abi_tls_for(st.abi, "pa_ptag_len")
        emit2(st, "movq", pt_in, "%r11")
        emit2(st, "movq", "$0", pt_in)
        emit2(st, "movq", pt_len, "%rax")
        emit2(st, "movq", "$0", pt_len)


def abi_ptag_set_pre(st: EmitState, ptw: int, base: int) -> None:
    pt_in: str = abi_tls_for(st.abi, "pa_ptag_in")
    pt_len: str = abi_tls_for(st.abi, "pa_ptag_len")
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r11", "%rax")
        pt_in = "pa_ptag_in@secrel32(%r11)"
        pt_len = "pa_ptag_len@secrel32(%r11)"
    if ptw == 0:
        emit2(st, "movq", "$0", pt_in)
        emit2(st, "movq", "$0", pt_len)
        return
    emit2(st, "leaq", str(base) + "(%rsp)", "%r10")
    emit2(st, "movq", "%r10", pt_in)
    emit2(st, "movq", "$" + str(ptw), pt_len)


def abi_ptag_clear_post(st: EmitState) -> None:
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r10", "%r11")
        emit2(st, "movq", "$0", "pa_ptag_in@secrel32(%r10)")
        emit2(st, "movq", "$0", "pa_ptag_len@secrel32(%r10)")
    else:
        emit2(st, "movq", "$0", abi_tls_for(st.abi, "pa_ptag_in"))
        emit2(st, "movq", "$0", abi_tls_for(st.abi, "pa_ptag_len"))


def abi_ptag_clear_r11_safe(st: EmitState) -> None:
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r11", "%rax")
        emit2(st, "movq", "$0", "pa_ptag_in@secrel32(%r11)")
        emit2(st, "movq", "$0", "pa_ptag_len@secrel32(%r11)")
    else:
        emit2(st, "movq", "$0", abi_tls_for(st.abi, "pa_ptag_in"))
        emit2(st, "movq", "$0", abi_tls_for(st.abi, "pa_ptag_len"))


def abi_ptag_store_indirect(st: EmitState, ptw: int, kb: int) -> None:
    emit2(st, "leaq", str(kb) + "(%rsp)", "%r10")
    if st.abi.win64 == 1:
        emit1(st, "pushq", "%r11")
        abi_tls_win_base(st, "%r11", "%rax")
        emit2(st, "movq", "%r10", "pa_ptag_in@secrel32(%r11)")
        emit2(st, "movq", "$" + str(ptw), "pa_ptag_len@secrel32(%r11)")
        emit1(st, "popq", "%r11")
    else:
        emit2(st, "movq", "%r10", abi_tls_for(st.abi, "pa_ptag_in"))
        emit2(st, "movq", "$" + str(ptw), abi_tls_for(st.abi, "pa_ptag_len"))


def abi_ptag_clear_preserve_r11(st: EmitState) -> None:
    if st.abi.win64 == 1:
        emit1(st, "pushq", "%r11")
        abi_tls_win_base(st, "%r11", "%rax")
        emit2(st, "movq", "$0", "pa_ptag_in@secrel32(%r11)")
        emit2(st, "movq", "$0", "pa_ptag_len@secrel32(%r11)")
        emit1(st, "popq", "%r11")
    else:
        emit2(st, "movq", "$0", abi_tls_for(st.abi, "pa_ptag_in"))
        emit2(st, "movq", "$0", abi_tls_for(st.abi, "pa_ptag_len"))


def abi_cfi(st: EmitState, line: str) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, line)


def abi_func_start(st: EmitState, sym: str) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_startproc")
    elif st.abi.win64 == 1:
        emit(st, "\t.seh_proc " + sym)


def abi_func_push(st: EmitState, reg: str, cfa: int) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
        emit(st, "\t.cfi_offset " + reg + ", -" + str(cfa))
    elif st.abi.win64 == 1:
        emit(st, "\t.seh_pushreg " + reg)


def abi_func_alloc(st: EmitState, sz: int, cfa: int) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
    elif st.abi.win64 == 1 and sz > 0:
        emit(st, "\t.seh_stackalloc " + str(sz))


def abi_seh_endprolog(st: EmitState) -> None:
    if st.abi.win64 == 1:
        emit(st, "\t.seh_endprologue")


def abi_func_end(st: EmitState) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_endproc")
    elif st.abi.win64 == 1:
        # Keep return address of a trailing noreturn call strictly inside [Begin, End).
        emit(st, "\tnop")
        emit(st, "\t.seh_endproc")


def abi_emit_hidden(st: EmitState, sym: str) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.hidden " + sym)


def abi_emit_type_func(st: EmitState, sym: str) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.type " + sym + ", @function")


def abi_emit_size_func(st: EmitState, sym: str) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.size " + sym + ", .-" + sym)


def abi_emit_gnu_stack(st: EmitState) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.section .note.GNU-stack,\"\",@progbits")


def abi_section_relro(st: EmitState) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.section .data.rel.ro,\"aw\",@progbits")
    else:
        emit(st, "\t.section .rdata,\"dr\"")


def abi_section_rodata(st: EmitState) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.section .rodata")
    else:
        emit(st, "\t.section .rdata,\"dr\"")


def abi_ro_section_begin(st: EmitState) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.pushsection .rodata")
    else:
        emit(st, "\t.section .rdata,\"dr\"")


def abi_ro_section_end(st: EmitState) -> None:
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.popsection")
    else:
        emit(st, "\t.text")


def abi_emit_int_arg(st: EmitState, pos: int, src: str) -> None:
    if pos < st.abi.n_arg_int:
        rg: str = st.abi.arg_int[pos]
        if src != rg:
            emit2(st, "movq", src, rg)
        return
    off: int = st.abi.shadow_space + 8 * (pos - st.abi.n_arg_int)
    mo: str = str(off) + "(%rsp)"
    if is_gpr_opnd(src):
        emit2(st, "movq", src, mo)
        return
    if src != "%r10":
        emit2(st, "movq", src, "%r10")
    emit2(st, "movq", "%r10", mo)


def abi_emit_arg(st: EmitState, pos: int, is_fp: int, cls_idx: int, src: str) -> None:
    if st.abi.positional == 1:
        if pos < st.abi.n_arg_int:
            if is_fp == 1:
                emit_fp_arg(st, src, "%xmm" + str(pos))
            else:
                abi_emit_int_arg(st, pos, src)
            return
        off: int = st.abi.shadow_space + 8 * (pos - st.abi.n_arg_int)
        mo: str = str(off) + "(%rsp)"
        if is_fp == 1:
            emit_fp_arg(st, src, mo)
        else:
            abi_emit_int_arg(st, pos, src)
        return
    if is_fp == 1:
        emit_fp_arg(st, src, "%xmm" + str(cls_idx))
        return
    abi_emit_int_arg(st, cls_idx, src)


# MS x64: 32 bytes of shadow space, at most three stack arguments after
# the hidden pointer, then a 16-byte aligned caller-owned PaAnyPair.
WIN_PAIR_OFFSET: int = 64


def abi_pair_result(rt: str) -> bool:
    return runtime_entry(rt).protocol == "tagged"


def abi_call_pair(st: EmitState, callee: str) -> None:
    if st.abi.win64 == 1:
        emit2(st, "leaq", str(WIN_PAIR_OFFSET) + "(%rsp)", "%rcx")
    emit_machine_call(st, callee)


def abi_emit_ret_pair(st: EmitState, dst: str, tag_dst: str) -> None:
    if st.abi.win64 == 1:
        emit2(st, "movq", str(WIN_PAIR_OFFSET) + "(%rsp)", "%rax")
        if tag_dst != "":
            emit2(st, "movq", str(WIN_PAIR_OFFSET + 8) + "(%rsp)", "%rdx")
    if dst not in ("", "%rax"):
        emit2(st, "movq", "%rax", dst)
    if tag_dst != "":
        emit2(st, "movq", "%rdx", tag_dst)


def abi_emit_dynw_win64(m: Module, st: EmitState, i: int, k: int, fl: int) -> None:
    # MS x64 wrapper for dynamically invoked methods with float args or float ret.
    # Allocates 32B shadow space at [0..31](%rsp) below local save slots.
    emit(st, ".Ldynw" + str(i) + "_" + str(k) + ":")
    emit(st, "\tpushq %rbp")
    emit(st, "\tmovq %rsp, %rbp")
    emit(st, "\tsubq $160, %rsp")
    a0: str = st.abi.arg_int[0]
    emit(st, "\tmovq " + a0 + ", -8(%rbp)")
    vt2: list[int] = m.cls_vtables[i]
    slot2: int = m.ns_slots[i][k]
    f2: Func = m.funcs[vt2[slot2]]
    aks: list[int] = []
    first: int = 0 if ((fl >> 6) & 3) == 1 else 1
    ai2: int = first
    while ai2 < len(f2.params):
        aks.append(1 if is_fp_ty(f2.params[ai2].ty) == 1 else 0)
        ai2 += 1
    j: int = 0
    while j < len(aks):
        pos: int = j + 1
        if pos < st.abi.n_arg_int:
            emit(st, "\tmovq " + st.abi.arg_int[pos] + ", -" + str(16 + 8 * j) + "(%rbp)")
        else:
            in_off: int = 16 + st.abi.shadow_space + 8 * (pos - st.abi.n_arg_int)
            emit(st, "\tmovq " + str(in_off) + "(%rbp), %rax")
            emit(st, "\tmovq %rax, -" + str(16 + 8 * j) + "(%rbp)")
        j += 1
    fi: int = 0
    j = 0
    while j < len(aks):
        if aks[j] == 1:
            emit(st, "\tmovq -" + str(16 + 8 * j) + "(%rbp), " + a0)
            emit_machine_call(st, "pa_any_to_f64")
            emit(st, "\tmovsd %xmm0, -" + str(72 + 8 * fi) + "(%rbp)")
            fi += 1
        j += 1
    fi = 0
    j = 0
    while j < len(aks):
        pos2: int = j + first
        if aks[j] == 1:
            if pos2 < st.abi.n_arg_fp:
                emit(st, "\tmovsd -" + str(72 + 8 * fi) + "(%rbp), %xmm" + str(pos2))
            else:
                out_off: int = st.abi.shadow_space + 8 * (pos2 - st.abi.n_arg_int)
                emit(st, "\tmovq -" + str(72 + 8 * fi) + "(%rbp), %rax")
                emit(st, "\tmovq %rax, " + str(out_off) + "(%rsp)")
            fi += 1
        else:
            if pos2 < st.abi.n_arg_int:
                emit(st, "\tmovq -" + str(16 + 8 * j) + "(%rbp), " + st.abi.arg_int[pos2])
            else:
                out_off2: int = st.abi.shadow_space + 8 * (pos2 - st.abi.n_arg_int)
                emit(st, "\tmovq -" + str(16 + 8 * j) + "(%rbp), %rax")
                emit(st, "\tmovq %rax, " + str(out_off2) + "(%rsp)")
        j += 1
    if first == 1:
        emit(st, "\tmovq -8(%rbp), " + a0)
    emit(st, "\tmovq -8(%rbp), %rax")
    emit(st, "\tmovq (%rax), %rax")
    emit_machine_call(st, "*" + str(8 * m.ns_slots[i][k]) + "(%rax)")
    if (fl & 2) != 0:
        emit_machine_call(st, "pa_any_from_f64")
    elif (fl & 8192) != 0:
        emit(st, "\tmovq %rax, " + a0)
        emit_machine_call(st, "pa_dyn_bool")
    emit(st, "\tleave")
    emit(st, "\tret")


def abi_ext_place_win64(abi: TargetABI, sig: str) -> list[list[int]]:
    toks: list[str] = ext_sig_tokens(sig)
    if not toks:
        return []
    ret_struct: int = 0
    ret_size: int = 0
    if toks[0][0:1] == "A":
        rv: list[int] = ext_struct_tok(toks[0])
        if len(rv) != 2 or rv[0] <= 0:
            return []
        ret_struct = 1
        ret_size = rv[0]
    hidden: int = 1 if (ret_struct == 1 and not abi_win64_byval_size(ret_size)) else 0
    pos: int = 1 if hidden == 1 else 0
    sp_slots: int = 0
    fp_used: int = 0
    head: list[int] = [ret_struct, ret_size, 0, hidden, 0, 0, 0]
    plan: list[list[int]] = [head]
    ai: int = 1
    while ai < len(toks):
        tok: str = toks[ai]
        if tok.startswith("A"):
            sv: list[int] = ext_struct_tok(tok)
            if len(sv) != 2 or sv[0] <= 0:
                return []
            size: int = sv[0]
            if abi_win64_byval_size(size):
                # MS x64: 1/2/4/8-byte structs pass as an integer of that width.
                if pos < abi.n_arg_int:
                    plan.append([1, size, 0, -1, 1, 0, pos])
                else:
                    plan.append([1, size, 0, abi.shadow_space + sp_slots * 8, 1, 0, -1])
                    sp_slots += 1
            else:
                # Other sizes pass a pointer to a caller-allocated copy (rec[0]==2;
                # rec[4] is patched to the tail copy offset after stack slots are counted).
                chunks: int = (size + 7) // 8
                if pos < abi.n_arg_int:
                    plan.append([2, size, pos, -1, 0, chunks])
                else:
                    plan.append([2, size, -1, abi.shadow_space + sp_slots * 8, 0, chunks])
                    sp_slots += 1
        else:
            fp: int = 1 if (tok in ("f", "F")) else 0
            if pos < abi.n_arg_int:
                plan.append([0, fp, pos, -1])
                if fp == 1:
                    fp_used += 1
            else:
                plan.append([0, fp, -1, abi.shadow_space + sp_slots * 8])
                sp_slots += 1
        pos += 1
        ai += 1
    head[4] = (abi.shadow_space // 8) + sp_slots
    head[6] = fp_used
    ret_tail: int = 8 if hidden == 1 else (32 if ret_struct == 1 else 0)
    copy_off: int = head[4] * 8 + ret_tail
    i: int = 1
    while i < len(plan):
        rec: list[int] = plan[i]
        if rec[0] == 2:
            rec[4] = copy_off
            copy_off += ((rec[1] + 7) // 8) * 8
        i += 1
    head[5] = copy_off - head[4] * 8
    return plan


def abi_emit_callback_win64(st: EmitState, i: int, ch: str) -> None:
    n: int = ext_cb_count(ch)
    ret: str = ch[3]
    nreg: int = st.abi.n_arg_int
    nstack: int = n - nreg if n > nreg else 0
    stack_area: int = st.abi.shadow_space + 8 * nstack
    call_sub: int = stack_area + ((8 - (stack_area % 16)) & 15)
    emit(st, "\t.align 8")
    emit(st, ".Lcbtramp" + str(i) + ":")
    emit(st, "\tmovq .Lcbslot" + str(i) + "(%rip), %r10")
    emit(st, "\tsubq $" + str(call_sub) + ", %rsp")
    ci: int = 0
    while ci < n and ci < nreg:
        c: str = ch[4 + ci]
        r64: str = st.abi.arg_int[ci]
        r32: str = st.abi.arg_int32[ci]
        r16: str = st.abi.arg_int16[ci]
        r8: str = st.abi.arg_int8[ci]
        if c == "f":
            emit(st, "\tmovq %xmm" + str(ci) + ", " + r64)
        elif c == "d":
            emit(st, "\tmovslq " + r32 + ", " + r64)
        elif c == "u":
            emit(st, "\tmovl " + r32 + ", " + r32)
        elif c in ("B", "X"):
            emit(st, "\tmovzbl " + r8 + ", " + r32)
        elif c == "x":
            emit(st, "\tmovsbq " + r8 + ", " + r64)
        elif c == "h":
            emit(st, "\tmovswq " + r16 + ", " + r64)
        elif c == "H":
            emit(st, "\tmovzwq " + r16 + ", " + r64)
        ci += 1
    p: int = nreg
    while p < n:
        c2: str = ch[4 + p]
        in_off: int = call_sub + 8 + st.abi.shadow_space + (p - nreg) * 8
        out_off: int = st.abi.shadow_space + (p - nreg) * 8
        emit(st, "\tmovq " + str(in_off) + "(%rsp), %rax")
        if c2 == "d":
            emit(st, "\tmovslq %eax, %rax")
        elif c2 == "u":
            emit(st, "\tmovl %eax, %eax")
        elif c2 in ("B", "X"):
            emit(st, "\tmovzbl %al, %eax")
        elif c2 == "x":
            emit(st, "\tmovsbq %al, %rax")
        elif c2 == "h":
            emit(st, "\tmovswq %ax, %rax")
        elif c2 == "H":
            emit(st, "\tmovzwq %ax, %rax")
        emit(st, "\tmovq %rax, " + str(out_off) + "(%rsp)")
        p += 1
    emit(st, "\txorl %eax, %eax")
    emit_machine_call(st, "*(%r10)")
    emit(st, "\taddq $" + str(call_sub) + ", %rsp")
    if ret == "f":
        emit(st, "\tmovq %rax, %xmm0")
    emit(st, "\tret")


def abi_emit_generic_rt_args(st: EmitState, f: Func, ins: Inst, nuse: int) -> None:
    if st.abi.win64 == 0:
        i: int = 0
        while i < nuse:
            emit2(st, "movq", src_mop(f, st, ins.uses[i]), st.abi.arg_int[i])
            i += 1
        return
    i2: int = nuse - 1
    while i2 >= 0:
        if i2 >= st.abi.n_arg_int:
            abi_emit_int_arg(st, i2, src_mop(f, st, ins.uses[i2]))
        i2 -= 1
    i2 = 0
    while i2 < nuse and i2 < st.abi.n_arg_int:
        s: str = src_mop(f, st, ins.uses[i2])
        if s != st.abi.arg_int[i2]:
            emit2(st, "movq", s, st.abi.arg_int[i2])
        i2 += 1


def abi_emit_native_args(st: EmitState, f: Func, ins: Inst, nlocs: list[list[int]]) -> None:
    ni: int = 0
    while ni < len(ins.uses):
        noff: int = nlocs[ni][2]
        if noff >= 0:
            if st.abi.win64 == 0:
                fail("native call stack arg out of subset: " + ins.rt)
            ns_st: str = src_mop(f, st, ins.uses[ni])
            if nlocs[ni][0] == 1:
                move_fp(st, "%xmm0", ns_st)
                emit2(st, "movsd", "%xmm0", str(noff) + "(%rsp)")
            else:
                if ns_st != "%r10":
                    emit2(st, "movq", ns_st, "%r10")
                emit2(st, "movq", "%r10", str(noff) + "(%rsp)")
        ni += 1
    ni = 0
    while ni < len(ins.uses):
        nfp: int = nlocs[ni][0]
        nreg: int = nlocs[ni][1]
        if nreg >= 0:
            ns: str = src_mop(f, st, ins.uses[ni])
            if nfp == 1:
                emit2(st, "movsd", ns, "%xmm" + str(nreg))
            elif ns != st.abi.arg_int[nreg]:
                emit2(st, "movq", ns, st.abi.arg_int[nreg])
        ni += 1


def abi_emit_tuple_inline_win64(st: EmitState, f: Func, ins: Inst, d: str, n: int) -> None:
    slow: str = ".Ltupslow_" + asm_number(st, st.lc[0], 0)
    st.lc[0] += 1
    full: str = ".Ltupfull_" + asm_number(st, st.lc[0], 0)
    st.lc[0] += 1
    finish: str = ".Ltupfinish_" + asm_number(st, st.lc[0], 0)
    st.lc[0] += 1
    done: str = ".Ltupdone_" + asm_number(st, st.lc[0], 0)
    st.lc[0] += 1
    ai: int = 0
    while ai < n:
        abi_emit_int_arg(st, 2 + ai, src_mop(f, st, ins.uses[ai]))
        ai += 1
    t_itup: str = abi_tls(st, "pa_tuple_itup_pool")
    t_itup_c: str = abi_tls(st, "pa_tuple_itup_pool_count")
    t_lpool: str = abi_tls(st, "pa_list_inline_pool")
    t_lpool_c: str = abi_tls(st, "pa_list_inline_pool_count")
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r11", "%rax")
        t_itup = "pa_tuple_itup_pool@secrel32(%r11)"
        t_itup_c = "pa_tuple_itup_pool_count@secrel32(%r11)"
        t_lpool = "pa_list_inline_pool@secrel32(%r11)"
        t_lpool_c = "pa_list_inline_pool_count@secrel32(%r11)"
    emit1(st, "cmpl", "$0, gc_need_check(%rip)")
    emit1(st, "jne", slow)
    emit1(st, "cmpl", "$0, pa_diag_rc_on(%rip)")
    emit1(st, "jne", slow)
    emit1(st, "movq", t_itup + ", %rax")
    emit1(st, "testq", "%rax, %rax")
    emit(st, "jz " + full)
    emit1(st, "movq", "(%rax), %r10")
    emit1(st, "movq", "%r10, " + t_itup)
    emit1(st, "decl", t_itup_c)
    emit1(st, "movl", "$1, 16(%rax)")
    emit2(st, "movq", "$" + str(n), "32(%rax)")
    ai = 0
    while ai < n:
        if 2 + ai < st.abi.n_arg_int:
            emit2(st, "movq", st.abi.arg_int[2 + ai], str(80 + 8 * ai) + "(%rax)")
        else:
            emit2(st, "movq", str(st.abi.shadow_space + 8 * (2 + ai - st.abi.n_arg_int)) + "(%rsp)", "%r10")
            emit2(st, "movq", "%r10", str(80 + 8 * ai) + "(%rax)")
        ai += 1
    emit1(st, "jmp", finish)
    emit(st, full + ":")
    emit1(st, "movq", t_lpool + ", %rax")
    emit1(st, "testq", "%rax, %rax")
    emit(st, "jz " + slow)
    emit1(st, "movq", "(%rax), %r10")
    emit1(st, "movq", "%r10, " + t_lpool)
    emit1(st, "decl", t_lpool_c)
    emit1(st, "movq", "$0, (%rax)")
    emit1(st, "movq", "$0, 8(%rax)")
    emit1(st, "movl", "$1, 16(%rax)")
    emit1(st, "movl", "$112, 20(%rax)")
    emit1(st, "movb", "$1, 24(%rax)")
    emit1(st, "movb", "$66, 25(%rax)")
    emit2(st, "movq", "$" + str(n), "32(%rax)")
    emit1(st, "movq", "$8, 40(%rax)")
    emit1(st, "leaq", "80(%rax), %r10")
    emit1(st, "movq", "%r10, 48(%rax)")
    emit1(st, "movq", "$0, 56(%rax)")
    emit1(st, "movq", "$0, 64(%rax)")
    emit1(st, "movq", "$0, 72(%rax)")
    ai = 0
    while ai < n:
        if 2 + ai < st.abi.n_arg_int:
            emit2(st, "movq", st.abi.arg_int[2 + ai], str(80 + 8 * ai) + "(%rax)")
        else:
            emit2(st, "movq", str(st.abi.shadow_space + 8 * (2 + ai - st.abi.n_arg_int)) + "(%rsp)", "%r10")
            emit2(st, "movq", "%r10", str(80 + 8 * ai) + "(%rax)")
        ai += 1
    emit(st, finish + ":")
    if st.unknown_index_on == 1:
        emit2(st, "movq", "%rax", st.abi.arg_int[0])
        emit_machine_call(st, "pa_tuple_inline_finish")
    else:
        emit1(st, "leaq", "32(%rax), %rax")
    emit1(st, "jmp", done)
    emit(st, slow + ":")
    abi_emit_int_arg(st, 0, "$" + str(n))
    abi_emit_int_arg(st, 1, "$0")
    ai = n
    while ai < 4:
        abi_emit_int_arg(st, 2 + ai, "$0")
        ai += 1
    emit_machine_call(st, "pa_tuple_new_filled")
    emit(st, done + ":")
    emit2(st, "movq", "%rax", d)
