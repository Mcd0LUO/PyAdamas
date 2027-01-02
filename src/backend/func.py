# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def gen_tuple_new(st: EmitState, f: Func, ins: Inst) -> None:
    # MakeTuple (-O0): 1..4 ints use inline pool (imm==0) or pa_list_new_filled (imm==1);
    # otherwise pa_list_new + per-element append.
    n: int = len(ins.uses)
    d: str = dst_mop(f, st, ins.dst)
    kind: int = tuple_owner_kind(f.types, ins.typ)
    # Empty tuple owner kind is 3; non-empty fallback is mixed kind 2.
    if kind == 3 and n != 0:
        kind = 2
    all_word: bool = True
    i: int = 0
    while i < n:
        vt: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
        if is_fp_ty(vt) == 1 or vt == "":
            all_word = False
        i += 1
    if kind == 0 and n >= 1 and n <= 4 and all_word:
        gen_tuple_new_inline(st, f, ins, d, n)
        return
    if kind == 1 and n >= 1 and n <= 4 and all_word:
        abi_emit_int_arg(st, 0, "$" + str(n))
        abi_emit_int_arg(st, 1, "$1")
        ai: int = 0
        while ai < 4:
            abi_emit_int_arg(st, 2 + ai, src_mop(f, st, ins.uses[ai]) if ai < n else "$0")
            ai += 1
        emit_machine_call(st, "pa_list_new_filled")
        emit2(st, "movq", "%rax", d)
        return
    emit2(st, "movq", "$" + str(n), st.abi.arg_int[0])
    emit2(st, "movq", "$" + str(kind), st.abi.arg_int[1])
    emit_machine_call(st, "pa_list_new")
    emit2(st, "movq", "%rax", d)
    i = 0
    while i < n:
        hk: int = kind
        if kind != 0 and kind != 1:
            hk = 2
            vt2: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
            if vt2 == "float":
                hk = 4
            elif vt2 != "":
                et2: int = ty_class(f.types, vt2)
                if et2 == 1:
                    hk = 1
                elif et2 == 0:
                    hk = 0
        emit2(st, "movq", d, st.abi.arg_int[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[i]), st.abi.arg_int[1])
        emit2(st, "movq", "$" + str(hk), st.abi.arg_int[2])
        emit_machine_call(st, "pa_list_append")
        i += 1

def gen_tuple_new_inline(st: EmitState, f: Func, ins: Inst, d: str, n: int) -> None:
    if st.abi.win64 == 1:
        abi_emit_tuple_inline_win64(st, f, ins, d, n)
        return
    # Inline pool fast path for imm==0 tuples; preserve label order (slow/full/finish/done).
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
        emit2(st, "movq", src_mop(f, st, ins.uses[ai]), ARG_REGS[2 + ai])
        ai += 1
    emit1(st, "cmpl", "$0, gc_need_check(%rip)")
    emit1(st, "jne", slow)
    emit1(st, "cmpl", "$0, pa_diag_rc_on(%rip)")
    emit1(st, "jne", slow)
    emit1(st, "movq", "%fs:pa_tuple_itup_pool@tpoff, %rax")
    emit1(st, "testq", "%rax, %rax")
    emit(st, "jz " + full)  # unindented jz matches canonical emission
    emit1(st, "movq", "(%rax), %r10")
    emit1(st, "movq", "%r10, %fs:pa_tuple_itup_pool@tpoff")
    emit1(st, "decl", "%fs:pa_tuple_itup_pool_count@tpoff")
    emit1(st, "movl", "$1, 16(%rax)")
    emit2(st, "movq", "$" + str(n), "32(%rax)")
    ai = 0
    while ai < n:
        emit2(st, "movq", ARG_REGS[2 + ai], str(80 + 8 * ai) + "(%rax)")
        ai += 1
    emit1(st, "jmp", finish)
    emit(st, full + ":")
    emit1(st, "movq", "%fs:pa_list_inline_pool@tpoff, %rax")
    emit1(st, "testq", "%rax, %rax")
    emit(st, "jz " + slow)
    emit1(st, "movq", "(%rax), %r10")
    emit1(st, "movq", "%r10, %fs:pa_list_inline_pool@tpoff")
    emit1(st, "decl", "%fs:pa_list_inline_pool_count@tpoff")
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
        emit2(st, "movq", ARG_REGS[2 + ai], str(80 + 8 * ai) + "(%rax)")
        ai += 1
    emit(st, finish + ":")
    if st.unknown_index_on == 1:
        emit2(st, "movq", "%rax", "%rdi")
        emit_machine_call(st, "pa_tuple_inline_finish")
    else:
        emit1(st, "leaq", "32(%rax), %rax")
    emit1(st, "jmp", done)
    emit(st, slow + ":")
    emit2(st, "movq", "$" + str(n), ARG_REGS[0])
    emit2(st, "movq", "$0", ARG_REGS[1])
    ai = n
    while ai < 4:
        emit2(st, "movq", "$0", ARG_REGS[2 + ai])
        ai += 1
    emit_machine_call(st, "pa_tuple_new_filled")
    emit(st, done + ":")
    emit2(st, "movq", "%rax", d)

def gen_index_unchecked(st: EmitState, f: Func, ins: Inst) -> None:
    # Unchecked list load (bounds already proven): +0 len / +16 data.
    d: str = dst_mop(f, st, ins.dst)
    if f.plan.opt2 == 1 and vreg_tagged(f, ins.dst) == 0 and ins.typ == "int":
        direct: str = direct_index_addr(st, f, ins)
        if direct != "":
            move_to(st, d, direct)
            return
    addr: str = unchecked_address(st, f, ins)
    if is_fp_ty(ins.typ) == 1:
        emit1(st, "movsd", addr + ", %xmm0")
        move_fp(st, d, "%xmm0")
        return
    emit2(st, "movq", addr, "%rax")
    move_to(st, d, "%rax")
    if f.plan.opt2 == 1 and vreg_tagged(f, ins.dst) == 1:
        # Raw data pointer lacks kind and bitmap header; probe by value.
        base: int = ins.uses[0]
        raw: int = f.raw_base[base] if base >= 0 and base < len(f.raw_base) else 0
        o2i_index_load_tag(st, f, ins, 0 if raw == 1 else 1)

def gen_index_get(st: EmitState, f: Func, ins: Inst) -> None:
    # Checked list load (-O0): pa_list_get(base, idx).
    # str subscript calls pa_str_char_at(base, idx).
    base_ty: str = f.vtypes[ins.uses[0]]
    if base_ty == "bytes":
        fail("bytes subscript out of subset: " + ins.text)
    if base_ty == "str":
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
        emit2(st, "movq", src_mop(f, st, ins.uses[1]), st.abi.arg_int[1])
        emit_machine_call(st, "pa_str_char_at")
        d0: str = dst_mop(f, st, ins.dst)
        if d0 != "%rax":
            emit2(st, "movq", "%rax", d0)
        return
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), st.abi.arg_int[1])
    emit_machine_call(st, "pa_list_get")
    d: str = dst_mop(f, st, ins.dst)
    if d != "%rax":
        emit2(st, "movq", "%rax", d)
def gen_index_set(st: EmitState, f: Func, ins: Inst) -> None:
    # Checked list store (-O0): pa_list_set.
    hk: int = idx_store_val_kind(f.types, f.vtypes[ins.uses[2]])
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), st.abi.arg_int[1])
    emit2(st, "movq", src_mop(f, st, ins.uses[2]), st.abi.arg_int[2])
    emit2(st, "movq", "$" + str(hk), st.abi.arg_int[3])
    emit_machine_call(st, "pa_list_set")

# Guarded unchecked store for ILV clones: caller proves 0 <= idx < len, elem_kind==0,
# and non-heap scalar value (no bounds/kind check, no barrier, no RC).
def gen_index_set_unchecked(st: EmitState, f: Func, ins: Inst) -> None:
    addr: str = ""
    if f.plan.opt2 == 1 and f.vtypes[ins.uses[2]] == "int":
        addr = direct_index_addr(st, f, ins)
    if addr == "":
        addr = unchecked_address(st, f, ins)
    vop: str = src_mop(f, st, ins.uses[2])
    if is_fp_ty(f.vtypes[ins.uses[2]]) == 1:
        move_fp(st, "%xmm0", vop)
        emit1(st, "movsd", "%xmm0, " + addr)
        return
    # Large immediates (>32 bits) require movabsq; others stage through %rax.
    if vop != "" and vop[0] == "$":
        vi: int = int(vop[1:])
        if vi < -2147483648 or vi > 2147483647:
            emit1(st, "movabsq", "$" + hex64(vi) + ", %rax")
        elif f.plan.opt2 == 1 and f.vtypes[ins.uses[2]] == "int":
            emit2(st, "movq", vop, addr)
            return
        else:
            emit2(st, "movq", vop, "%rax")
    else:
        move_to(st, "%rax", vop)
    emit2(st, "movq", "%rax", addr)

def gen_len(st: EmitState, f: Func, ins: Inst) -> None:
    # Len on known container: load length at (%rax).
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", "(%rax)", "%rax")
    d: str = dst_mop(f, st, ins.dst)
    if d != "%rax":
        emit2(st, "movq", "%rax", d)
# Class instruction emission.
def gen_obj_new(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    nf: int = m.cls_nfields[ins.ival]
    if m.cls_dict_off[ins.ival] != 0:
        nf += 1
    emit2(st, "movq", "$" + str(8 * (nf + 1)), st.abi.arg_int[0])
    leaf_cls: int = 1
    if ins.ival >= 0 and ins.ival < len(m.cls_field_heap):
        for fh in m.cls_field_heap[ins.ival]:
            if fh != 0:
                leaf_cls = 0
                break
    else:
        leaf_cls = 0
    if leaf_cls == 1:
        emit_machine_call(st, "pa_obj_new_leaf")
    else:
        emit1(st, "xorl", st.abi.arg_int32[1] + ", " + st.abi.arg_int32[1])
        emit1(st, "xorl", st.abi.arg_int32[2] + ", " + st.abi.arg_int32[2])
        emit_machine_call(st, "pa_obj_new")
    emit2(st, "leaq", ".Lvt" + str(ins.ival) + "(%rip)", "%rcx")
    emit2(st, "movq", "%rcx", "(%rax)")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_field_get(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    if ins.op == "field.get1s":
        emit2(st, "movsbq", str(ins.ival) + "(%rax)", "%rax")
    elif ins.op == "field.get2s":
        emit2(st, "movswq", str(ins.ival) + "(%rax)", "%rax")
    elif ins.op == "field.get1":
        emit2(st, "movzbl", str(ins.ival) + "(%rax)", "%eax")
    elif ins.op == "field.get2":
        emit2(st, "movzwl", str(ins.ival) + "(%rax)", "%eax")
    elif ins.op == "field.get4":
        emit2(st, "movslq", str(ins.ival) + "(%rax)", "%rax")
    elif ins.op == "field.get4u":
        emit2(st, "movl", str(ins.ival) + "(%rax)", "%eax")
    elif ins.op == "field.get4f":
        # C float field: load 4 bytes and promote to double.
        emit2(st, "movss", str(ins.ival) + "(%rax)", "%xmm0")
        emit1(st, "cvtss2sd", "%xmm0, %xmm0")
        move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        return
    else:
        # Fixed-width field: sign/zero-extend to dst width.
        if ins.typ == "i8":
            emit2(st, "movsbq", str(ins.ival) + "(%rax)", "%rax")
        elif ins.typ == "u8":
            emit2(st, "movzbl", str(ins.ival) + "(%rax)", "%eax")
        elif ins.typ == "i16":
            emit2(st, "movswq", str(ins.ival) + "(%rax)", "%rax")
        elif ins.typ == "u16":
            emit2(st, "movzwl", str(ins.ival) + "(%rax)", "%eax")
        elif ins.typ == "i32":
            emit2(st, "movslq", str(ins.ival) + "(%rax)", "%rax")
        elif ins.typ == "u32":
            emit2(st, "movl", str(ins.ival) + "(%rax)", "%eax")
        else:
            emit2(st, "movq", str(ins.ival) + "(%rax)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_field_set(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    if ins.op == "field.set4f":
        # C float field: narrow double to float and store 4 bytes.
        move_fp(st, "%xmm0", src_mop(f, st, ins.uses[1]))
        emit1(st, "cvtsd2ss", "%xmm0, %xmm0")
        emit2(st, "movss", "%xmm0", str(ins.ival) + "(%rax)")
        return
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rcx")
    if ins.op == "field.set1":
        emit2(st, "movb", "%cl", str(ins.ival) + "(%rax)")
    elif ins.op == "field.set2":
        emit2(st, "movw", "%cx", str(ins.ival) + "(%rax)")
    elif ins.op == "field.set4":
        emit2(st, "movl", "%ecx", str(ins.ival) + "(%rax)")
    else:
        emit2(st, "movq", "%rcx", str(ins.ival) + "(%rax)")

def gen_field_addr(st: EmitState, f: Func, ins: Inst) -> None:
    # Inline nested struct or fixed-array field returns payload address.
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "leaq", str(ins.ival) + "(%rax)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_struct_new(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # struct.new N -> pa_struct_new(N) returning payload pointer.
    emit2(st, "movq", "$" + str(ins.ival), st.abi.arg_int[0])
    emit_machine_call(st, "pa_struct_new")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_struct_copy(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # struct.copy %a, N -> pa_struct_copy(%a, N).
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "movq", "$" + str(ins.ival), st.abi.arg_int[1])
    emit_machine_call(st, "pa_struct_copy")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_class_addr(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "leaq", ".Lvt" + str(ins.ival) + "(%rip)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_class_extaddr(st: EmitState, f: Func, ins: Inst) -> None:
    # Load imported class vtable address for class object construction.
    emit2(st, "leaq", ins.rt + "(%rip)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_vcall(st: EmitState, f: Func, ins: Inst, keep_int_result: int, direct_fn: int) -> None:
    # Virtual call: load self into arg0 once, vtable via %r11.
    # direct_fn >= 0 emits guarded direct call; keep_int_result == 1 keeps result in %rax.
    types: list[str] = []
    types.append("unknown")
    k: int = 1
    while k < len(ins.uses):
        u: int = ins.uses[k]
        if u >= 0 and u < len(f.vtypes):
            types.append(f.vtypes[u])
        else:
            types.append("")
        k += 1
    locs: list[list[int]] = classify_args_abi(st.abi, types)
    k = 1
    while k < len(ins.uses):
        off: int = locs[k][2]
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[k])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        k += 1
    move_to(st, st.abi.arg_int[0], src_mop(f, st, ins.uses[0]))
    emit2(st, "movq", "(" + st.abi.arg_int[0] + ")", "%r11")
    k = 1
    while k < len(ins.uses):
        fp: int = locs[k][0]
        reg: int = locs[k][1]
        if reg >= 0:
            s3: str = src_mop(f, st, ins.uses[k])
            if fp == 1:
                move_fp(st, "%xmm" + str(reg), s3)
            else:
                emit2(st, "movq", s3, st.abi.arg_int[reg])
        k += 1
    emit1(st, "xorl", "%r10d, %r10d")
    # Clear ptag side channel on virtual and raw-address calls when type_tags is enabled.
    if f.types.tagged == 1:
        abi_ptag_clear_r10(st)
    if f.plan.opt2 == 0:
        # -O2 omits xorl %eax before virtual calls.
        emit1(st, "xorl", "%eax, %eax")
    emit_machine_call(st, entry_ref(f.plan, direct_fn) if direct_fn >= 0 else "*" + str(ins.ival * 8) + "(%r11)")
    if keep_int_result == 0 and ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            move_fp(st, d, "%xmm0")
        elif d != "%rax":
            emit2(st, "movq", "%rax", d)

def super_slot_name(m: Module, cid: int, slot: int) -> str:
    # Map slot -> method name for pa_super_lookup by scanning all module classes
    # (a subclass calling super().m() need not declare m itself; imported bases use module table).
    if cid >= 0 and cid < len(m.layouts):
        sn: list[str] = m.layouts[cid].slot_names
        if slot >= 0 and slot < len(sn):
            nm0: str = sn[slot]
            if len(nm0) > 0 and nm0[0] != chr(1):
                return nm0
    i: int = 0
    while i < len(m.ns_names):
        names: list[str] = m.ns_names[i]
        slots: list[int] = m.ns_slots[i]
        for k, item in enumerate(slots):
            if item == slot:
                return names[k]
        i += 1
    fail("super.vcall: no class owns slot " + str(slot) + " (class c" + str(cid) + ")")
    return ""

def module_str_index(m: Module, s: str) -> int:
    # .LstrK pool index for interned qualified/method name.
    i: int = 0
    while i < len(m.strings):
        if m.strings[i] == s:
            return i
        i += 1
    fail("super.vcall: string not in pool: " + s)
    return -1

def gen_super_vcall(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # Super virtual call: pa_super_lookup(self, owner_qualname, slot, name), then indirect call.
    # uses[0] is lookup self; uses[1:] are call arguments (starting with self).
    cid: int = ins.ival
    slot: int = ins.sidx
    if cid < 0 or cid >= len(m.cls_quals):
        fail("super.vcall: class index out of range: " + str(cid))
    if len(ins.uses) < 2:
        fail("super.vcall: missing receiver")
    qual: str = m.cls_quals[cid]
    name: str = super_slot_name(m, cid, slot)
    qi: int = module_str_index(m, qual)
    ni: int = module_str_index(m, name)
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), st.abi.arg_int[0])
    emit2(st, "leaq", ".Lstr" + str(qi) + "(%rip)", st.abi.arg_int[1])
    emit2(st, "movq", "$" + str(slot), st.abi.arg_int[2])
    emit2(st, "leaq", ".Lstr" + str(ni) + "(%rip)", st.abi.arg_int[3])
    # pa_super_lookup clobbers caller-saved xmm8-15 on SysV and xmm4 on Win64; skip callee-saved XMMs.
    k: int = 0
    while k < len(f.fp_slots):
        if f.slot_reg[f.fp_slots[k]] not in f.saved_xmms:
            emit2(st, "movsd", f.slot_reg[f.fp_slots[k]], fpslot_smem(f, f.fp_slots[k]))
        k += 1
    emit_machine_call(st, "pa_super_lookup")
    emit2(st, "movq", "%rax", "%r11")
    k = 0
    while k < len(f.fp_slots):
        if f.slot_reg[f.fp_slots[k]] not in f.saved_xmms:
            emit2(st, "movsd", fpslot_smem(f, f.fp_slots[k]), f.slot_reg[f.fp_slots[k]])
        k += 1
    # Call args are uses[1:]; types[0] reserves lookup self, so uses[k] (k>=2) matches locs[k-1].
    types: list[str] = []
    types.append("unknown")
    k = 2
    while k < len(ins.uses):
        u: int = ins.uses[k]
        if u >= 0 and u < len(f.vtypes):
            types.append(f.vtypes[u])
        else:
            types.append("")
        k += 1
    locs: list[list[int]] = classify_args_abi(st.abi, types)
    k = 2
    while k < len(ins.uses):
        off: int = locs[k - 1][2]
        if off >= 0:
            s2: str = src_mop(f, st, ins.uses[k])
            if s2 != "%r10":
                emit2(st, "movq", s2, "%r10")
            emit2(st, "movq", "%r10", str(off) + "(%rsp)")
        k += 1
    move_to(st, st.abi.arg_int[0], src_mop(f, st, ins.uses[1]))
    k = 2
    while k < len(ins.uses):
        fp: int = locs[k - 1][0]
        reg: int = locs[k - 1][1]
        if reg >= 0:
            s3: str = src_mop(f, st, ins.uses[k])
            if fp == 1:
                move_fp(st, "%xmm" + str(reg), s3)
            else:
                emit2(st, "movq", s3, st.abi.arg_int[reg])
        k += 1
    emit1(st, "xorl", "%r10d, %r10d")
    if m.types.tagged == 1:
        abi_ptag_clear_r10(st)
    if m.plan.opt2 == 0:
        # -O2 omits xorl %eax before indirect calls.
        emit1(st, "xorl", "%eax, %eax")
    emit_machine_call(st, "*%r11")
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = f.vtypes[ins.dst] if ins.dst < len(f.vtypes) else ""
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            move_fp(st, d, "%xmm0")
        elif d != "%rax":
            emit2(st, "movq", "%rax", d)

def gen_func_code(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # FuncCode: dst = &funcs[imm].
    # Heap closure slot +0 holds the shim (except generators/coroutines, which use the entry directly).
    t: int = ins.tgt
    if t < 0 or t >= len(m.funcs):
        fail("func.code target out of range: f" + str(t))
    # All non-generator/non-coroutine functions use a shim for the unified calling ABI.
    sym: str = ".Lshim" + str(t)
    if m.plan.opt2 == 1 and m.funcs[t].is_gen == 1:
        # Generators/coroutines jump directly to the resume entry (.LfNe alias at -O2).
        sym = entry_ref(m.plan, t)
    emit2(st, "leaq", sym + "(%rip)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_import_module(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # ImportModule:
    #   leaq <prefix>$ready(%rip), %rdi
    #   leaq <prefix>$init(%rip), %rsi
    #   call pa_import_module
    # Module name pool is injected in-process (not present in IR dumps).
    if ins.ival < 0 or ins.ival >= len(m.imports):
        fail("import.module: imports pool missing (canonical path must pass it)")
    pre: str = module_prefix(m.imports[ins.ival])
    emit2(st, "leaq", pre + "$ready(%rip)", st.abi.arg_int[0])
    emit2(st, "leaq", pre + "$init(%rip)", st.abi.arg_int[1])
    emit_machine_call(st, "pa_import_module")

def gen_call_indirect(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # Unified indirect call ABI: callee in %r11, args in integer arg regs (floats via %xmm15),
    # closure env in %r10, call *(%r11); uses[0] is callee, uses[1:] are args.
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%r11")
    i: int = 0
    while i + 1 < len(ins.uses):
        u: int = ins.uses[i + 1]
        uty: str = ""
        if u >= 0 and u < len(f.vtypes):
            uty = f.vtypes[u]
        if i >= st.abi.n_arg_int:
            # Overflow args go to out_base + (i - n_arg_int) * 8 via %r10 scratch.
            emit2(st, "movq", src_mop(f, st, u), "%r10")
            emit2(st, "movq", "%r10", str(st.abi.shadow_space + (i - st.abi.n_arg_int) * 8) + "(%rsp)")
        elif is_fp_ty(uty) == 1:
            xscr: str = "%xmm5" if st.abi.win64 == 1 else "%xmm15"
            emit2(st, "movq", src_mop(f, st, u), xscr)
            emit2(st, "movq", xscr, st.abi.arg_int[i])
        else:
            emit2(st, "movq", src_mop(f, st, u), st.abi.arg_int[i])
        i += 1
    # Pass ptag array for type_tags indirect calls.
    rtag: int = 0
    if m.types.tagged == 1:
        rtag = emit_indirect_ptag(st, f, ins)
    # For unknown results, signal shim to box float returns via pa_dyn_boxret.
    unk_ret: bool = False
    if ins.dst >= 0 and ins.dst < len(f.vtypes) and f.vtypes[ins.dst] == "unknown":
        unk_ret = True
        abi_dyn_flag_store(st, "pa_dyn_boxret", "$1", "%r10", "%rax")
    # Only internal forwarding closures receive boxed args; target shim consumes TLS and clears on return.
    boxed: bool = False
    if f.irname[0:14] == "__pa$dynbound_" or dyn_boxed_call(m, f.idx, ins.dst):
        boxed = True
        abi_dyn_flag_store(st, "pa_dyn_argbox", "$1", "%r10", "%rax")
    emit2(st, "movq", "%r11", "%r10")
    if m.plan.opt2 == 0:
        # -O2 omits xorl %eax before closure indirect calls.
        emit1(st, "xorl", "%eax, %eax")
    emit_machine_call(st, "*(%r11)")
    if unk_ret:
        abi_dyn_flag_store(st, "pa_dyn_boxret", "$0", "%r10", "%r11")
    if boxed:
        abi_dyn_flag_store(st, "pa_dyn_argbox", "$0", "%r10", "%r11")
    if m.types.tagged == 1:
        emit_ptag_call_post(st)
    if ins.dst >= 0 and f.use_count[ins.dst] > 0:
        dty: str = ""
        if ins.dst < len(f.vtypes):
            dty = f.vtypes[ins.dst]
        d: str = dst_mop(f, st, ins.dst)
        if is_fp_ty(dty) == 1:
            emit2(st, "movq", "%rax", "%xmm0")
            move_fp(st, d, "%xmm0")
        else:
            move_to(st, d, "%rax")
            # Unknown return tag arrives in callee %rdx when shim does not touch it.
            if rtag == 1 and dty == "unknown" and vreg_tagged(f, ins.dst) == 1:
                emit2(st, "movq", "%rdx", tag_mem(f, ins.dst))

def gen_inst(st: EmitState, m: Module, f: Func, mi: MachineInst) -> None:
    ins: Inst = mi.source
    opcode: str = mi.opcode
    if opcode == "imm":
        gen_const(st, f, ins, mi.mnemonic)
    elif opcode == "import.module":
        gen_import_module(st, m, f, ins)
    elif opcode == "call":
        gen_call_indirect(st, m, f, ins)
    elif opcode == "const.float":
        gen_const_float(st, f, ins)
    elif opcode == "convert":
        gen_convert_f(st, f, ins)
    elif opcode == "const.str":
        lit: str = m.strings[ins.sidx]
        dst_ty: str = f.vtypes[ins.dst] if ins.dst >= 0 and ins.dst < f.nv else ""
        u8: list[int] = u_utf8(lit)
        if len(u8) == 1 and (u8[0] & 0x80) == 0 and dst_ty != "bytes":
            emit2(st, "movq", "pa_char_tab+" + str((u8[0] & 0xFF) * 8) + "(%rip)", "%rax")
        else:
            emit2(st, "leaq", ".Lstr" + str(ins.sidx) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
        emit_tag_imm(st, f, ins.dst, 4)
    elif opcode == "const.big":
        gen_const_big(st, m, f, ins)
    elif opcode == "load.global":
        emit2(st, "movq", global_sym(m, ins.gidx) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
        if vreg_tagged(f, ins.dst) == 1:
            if global_tag_eligible(m, ins.gidx):
                emit2(st, "movq", global_tag_sym(m, ins.gidx) + "(%rip)", "%rax")
                move_to(st, tag_mem(f, ins.dst), "%rax")
            else:
                emit_tag_imm(st, f, ins.dst, 0)
    elif opcode == "store.global":
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", global_sym(m, ins.gidx) + "(%rip)")
        if m.tags_on == 1 and global_tag_eligible(m, ins.gidx):
            ts: str = tag_src(f, ins.uses[0])
            if ts.startswith("$"):
                emit(st, "movq " + ts + ", " + global_tag_sym(m, ins.gidx) + "(%rip)")
            else:
                emit2(st, "movq", ts, "%rax")
                emit(st, "movq %rax, " + global_tag_sym(m, ins.gidx) + "(%rip)")
    elif opcode == "load.extern":
        gen_load_extern(st, m, f, ins)
    elif opcode == "store.extern":
        gen_store_extern(st, m, f, ins)
    elif opcode == "func.addr":
        emit2(st, "leaq", ".Lclos" + str(ins.tgt) + "(%rip)", "%rax")
        move_to(st, dst_mop(f, st, ins.dst), "%rax")
    elif opcode == "func.code":
        gen_func_code(st, m, f, ins)
    elif opcode == "load.slot":
        gen_load_slot(st, m, f, ins)
    elif opcode == "setjmp":
        gen_setjmp(st, f, ins)
    elif opcode == "store.slot":
        gen_store_slot(st, m, f, ins)
    elif opcode == "copy":
        move_to(st, dst_mop(f, st, ins.dst), src_mop(f, st, ins.uses[0]))
        if vreg_tagged(f, ins.dst) == 1:
            move_to(st, tag_mem(f, ins.dst), tag_src(f, ins.uses[0]))
    elif opcode == "slot.addr":
        gen_slot_addr(st, f, ins)
    elif opcode == "alu":
        gen_bin(st, f, ins, mi.mnemonic)
    elif opcode == "unary":
        gen_un(st, f, ins)
    elif opcode == "compare":
        gen_cmp(st, f, ins)
    elif opcode == "branch":
        gen_branch(st, f, ins)
    elif opcode == "jump":
        gen_jump(st, f, ins)
    elif opcode == "return":
        gen_return(st, m, f, ins)
    elif opcode == "call.direct":
        gen_call_direct(st, m, f, ins, mi.call[0])
    elif opcode == "obj.new":
        gen_obj_new(st, m, f, ins)
    elif opcode == "struct.new":
        gen_struct_new(st, m, f, ins)
    elif opcode == "struct.copy":
        gen_struct_copy(st, m, f, ins)
    elif (opcode == "field.get" or opcode == "field.get1" or opcode == "field.get1s" or
          opcode == "field.get2" or opcode == "field.get2s" or
          opcode == "field.get4" or opcode == "field.get4u" or
          opcode == "field.get4f"):
        gen_field_get(st, f, ins)
    elif (opcode == "field.set" or opcode == "field.set1" or opcode == "field.set2" or
          opcode == "field.set4" or opcode == "field.set4f"):
        gen_field_set(st, f, ins)
    elif opcode == "field.addr":
        gen_field_addr(st, f, ins)
    elif opcode == "ptr.load" or opcode == "ptr.load4f":
        gen_ptr_load(st, f, ins)
    elif (opcode == "ptr.store" or opcode == "ptr.store1" or opcode == "ptr.store2" or
          opcode == "ptr.store4" or opcode == "ptr.store4f"):
        gen_ptr_store(st, f, ins)
    elif opcode == "class.addr":
        gen_class_addr(st, f, ins)
    elif opcode == "class.extaddr":
        gen_class_extaddr(st, f, ins)
    elif opcode == "vcall.static":
        gen_vcall_static(st, f, ins)
    elif opcode == "vcall":
        if o2_try_guarded_vcall(st, m, f, ins) == 0:
            gen_vcall(st, f, ins, 0, -1)
    elif opcode == "super.vcall":
        gen_super_vcall(st, m, f, ins)
    elif opcode == "call.rt":
        if m.plan.opt2 == 1 and ins.rt == "pa_list_append" and len(ins.uses) == 3:
            gen_append_o2(st, f, ins)
        else:
            gen_call_rt(st, m, f, ins)
    elif opcode == "call.extern":
        gen_call_extern(st, m, f, ins)
    elif opcode == "list.new":
        gen_list_new(st, f, ins)
    elif opcode == "tuple.new":
        gen_tuple_new(st, f, ins)
    elif opcode == "index.get":
        gen_index_get_dispatch(st, f, ins)
    elif opcode == "index.get.unchecked":
        gen_index_unchecked(st, f, ins)
    elif opcode == "index.set":
        gen_index_set_dispatch(st, f, ins)
    elif opcode == "index.set.unchecked":
        gen_index_set_unchecked(st, f, ins)
    elif opcode == "len":
        gen_len(st, f, ins)
    elif opcode == "gen.new":
        gen_gen_new(st, m, f, ins)
    elif opcode == "gen.set":
        gen_gen_set(st, m, f, ins)
    elif opcode == "gen.state":
        gen_gen_frame_field(st, m, f, ins, 0)
    elif opcode == "gen.closing":
        gen_gen_frame_field(st, m, f, ins, 40)
    elif opcode == "gen.exc":
        gen_gen_frame_field(st, m, f, ins, 64)
    elif opcode == "gen.take.exc":
        gen_gen_take_exc(st, m, f, ins)
    elif opcode == "gen.sent":
        gen_gen_sent(st, m, f, ins)
        if vreg_tagged(f, ins.dst) == 1:
            emit_tag_imm(st, f, ins.dst, 0)
    elif opcode == "gen.await":
        gen_gen_suspend(st, m, f, ins, 1)
    elif opcode == "gen.yield":
        gen_gen_suspend(st, m, f, ins, 0)
    elif opcode == "gen.rethrow":
        gen_gen_rethrow(st, m, f, ins)
    elif opcode == "gen.done":
        gen_gen_done(st, m, f, ins)
    elif opcode == "eh.begin":
        if st.ehb_seq[0] < len(st.ehb):
            emit(st, st.ehb[st.ehb_seq[0]] + ":")
            st.ehb_seq[0] += 1
        emit_machine_call(st, "pa_eh_enter")
    elif opcode == "eh.end":
        emit_machine_call(st, "pa_eh_leave")
        if st.ehe_seq[0] < len(st.ehe):
            emit(st, st.ehe[st.ehe_seq[0]] + ":")
            st.ehe_seq[0] += 1
    elif opcode == "eh.landing.pad":
        if st.ehlp_seq[0] < len(st.ehlp):
            emit(st, st.ehlp[st.ehlp_seq[0]] + ":")
            st.ehlp_seq[0] += 1
    else:
        fail("unsupported IR op: " + ins.text)

def can_fuse_store(f: Func, ins: Inst, nx: Inst) -> bool:
    if ins.dst < 0:
        return False
    if ins.op == "store.slot" or ins.op == "store.global":
        return False
    if nx.op != "store.slot":
        return False
    if len(nx.uses) < 1 or nx.uses[0] != ins.dst:
        return False
    # Do not fuse unknown results or slots (would skip StoreSlot tag copy).
    if f.n_tag_words > 0 and ins.dst < len(f.vtypes) and ty_is_unknown(f.vtypes[ins.dst]):
        return False
    if slot_tagged(f, nx.sidx):
        return False
    s: int = nx.sidx
    if s < 0 or s >= f.n_named:
        return False
    # Do not fuse when value and target slot register classes differ (e.g. int 0 into xmm slot);
    # store_slot_checked must stage through %rax instead of emitting movq $imm, %xmmN.
    if s < len(f.slot_ty) and ins.dst < len(f.vtypes):
        if is_fp_ty(f.vtypes[ins.dst]) != is_fp_ty(f.slot_ty[s]):
            return False
    # -O0 fuses only into promoted register slots; -O2 also fuses into memory slots unless GC/unwind reads them.
    if f.slot_reg[s] == "":
        if not o2_store_fuse_extra(f, ins, s):
            return False
    if f.use_count[ins.dst] != 1:
        return False
    return f.cross_block[ins.dst] == 0

def invalidate_slot(st: EmitState, f: Func, slot: int) -> None:
    # Scan only aliases generated in this block (alias_set).
    r: str = f.slot_reg[slot]
    if r == "":
        return
    j: int = 0
    while j < len(st.alias_set):
        v: int = st.alias_set[j]
        if st.alias_gen[v] == st.gen and st.alias[v] == r:
            st.alias_gen[v] = -1
        j += 1

def slot_write_clobbers(f: Func, slot: int, target: int) -> bool:
    # A StoreSlot to target clobbers an alias of slot when it is the same
    # named slot, or another slot promoted to the same physical register.
    # Distinct stack slots have distinct addresses and never alias each other.
    if slot == target:
        return True
    if slot < 0 or target < 0:
        return False
    if slot >= len(f.slot_reg) or target >= len(f.slot_reg):
        return False
    rs: str = f.slot_reg[slot]
    if rs == "":
        return False
    rt: str = f.slot_reg[target]
    return rt != "" and rt == rs

def slot_alias_ok(st: EmitState, f: Func, ins: Inst) -> bool:
    # Generation-cached per-block first-use table (single-use promoted-slot alias only).
    bl: list[Inst] = st.cur_insts
    if st.fu_built_gen != st.gen:
        kk0: int = 0
        while kk0 < len(bl):
            for u in bl[kk0].uses:
                if u >= 0:
                    while len(st.fu_gen) <= u:
                        st.fu_gen.append(-1)
                        st.fu_pos.append(BIG)
                    if st.fu_gen[u] != st.gen:
                        st.fu_gen[u] = st.gen
                        st.fu_pos[u] = kk0
            kk0 += 1
        st.fu_built_gen = st.gen
    us: int = BIG
    if ins.dst >= 0 and ins.dst < len(st.fu_gen) and st.fu_gen[ins.dst] == st.gen:
        us = st.fu_pos[ins.dst]
    if us <= st.cur_pos or us >= len(bl):
        return False
    addressed: int = -1
    kk: int = st.cur_pos + 1
    while kk < us:
        iu: Inst = bl[kk]
        opk: str = iu.op
        if opk == "store.slot" and slot_write_clobbers(f, ins.sidx, iu.sidx):
            return False
        # Memory-aliased stack slots cannot defer loads past indirect writes or calls.
        if (opk.startswith("ptr.store") or opk.startswith("field.set") or
                opk in ("call", "call.direct", "call.rt", "call.extern",
                        "vcall", "vcall.static", "super.vcall",
                        "gen.yield", "gen.await", "setjmp")):
            if addressed < 0:
                addressed = 1 if vec_func_slot_addressed(f, ins.sidx) else 0
            if addressed == 1:
                return False
        kk += 1
    return True

def begin_emission_step(st: EmitState, f: Func, bi: int, pos: int, ins: Inst) -> None:
    if st.in_step:
        st.steps[len(st.steps) - 1].stop = pos
    st.steps.append(EmissionStep(f.idx, bi, pos, ins))
    st.in_step = True


def emit_block(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> None:
    st.rax_store_end = -1
    st.cur_pos = -1
    st.comment_end = -1
    if f.fp_slots:
        st.fp_owner.append(f)
    emit_block_rows(st, m, f, b, bi)
    if st.in_step:
        st.steps[len(st.steps) - 1].stop = len(b.insts)
        st.in_step = False
    if f.fp_slots:
        st.fp_owner.pop()


def emit_block_rows(st: EmitState, m: Module, f: Func, b: Block, bi: int) -> None:
    pgo_emit_block_probe(st, m, f, bi)
    nv: int = f.nv
    # Invalidate block-local state lazily with a generation counter (gen + 1).
    st.gen += 1
    st.buf_ok = []
    # A versioned block already has a fast path. Leave its fallback intact.
    versioned: int = 0
    if m.plan.opt2 == 1:
        versioned = o2_vec_try(st, m, f, b, bi)
        if versioned == 0:
            versioned = o2_buf_axpy_try(st, m, f, b, bi)
        if versioned == 0:
            versioned = o2_buf_i32_fill_try(st, m, f, b, bi)
        if versioned == 0:
            versioned = o2_fp_sqrt_div_sum_try(st, m, f, b, bi)
        if versioned == 0:
            versioned = o2_escape4_try(st, m, f, b, bi)
        if st.vect_dbg != 0:
            if versioned != 0:
                st.vect_hits += 1
            elif bi < len(f.loop_depth) and f.loop_depth[bi] > 0:
                if st.abi.win64 == 1:
                    st.vect_gated += 1
                else:
                    st.vect_scalar += 1
    st.outline_reads = 1 if versioned == 0 and bi < len(f.loop_depth) and f.loop_depth[bi] > 0 else 0
    st.cur_insts = b.insts
    st.alias_set = []
    while len(st.alias) < nv:
        st.alias.append("")
        st.alias_gen.append(-1)
        st.cv_gen.append(-1)
        st.cv_str.append("")
    st.cur_block = bi
    window_end: int = -1
    window_done: str = ""
    i: int = 0
    while i < len(b.insts):
        selected: MachineInst = f.machine.blocks[bi][i]
        ins: Inst = selected.source
        if ins.op == "chk.skip":
            i += 1
            continue
        st.dst_loc = ""
        st.cur_pos = i
        if st.trace_steps:
            begin_emission_step(st, f, bi, i, ins)
        if i == window_end:
            emit(st, window_done + ":")
        if (i >= window_end and m.plan.opt2 == 1 and ins.op == "load.slot" and
                ins.typ == "list[float]" and i + 8 < len(b.insts)):
            window_done = ".Lfp_window_" + str(f.idx) + "_" + str(bi) + "_" + str(i)
            window_end = fp_try_window(st, m, f, b, i, window_done)
        # 1) Fuse cmp + branch (single-use condition).
        if m.plan.opt2 == 1 and ((ins.op == "index.get.unchecked" and direct_index_branch(st, f, b.insts, i)) or
                                 (ins.op == "bin.mod" and odd_divisible(st, f, b.insts, i)) or
                                 ((ins.op == "bin.mod" or ins.op == "bin.and") and
                                  int_test_branch(st, f, b.insts, i))):
            i += 3
            continue
        if i + 1 < len(b.insts):
            nx: Inst = b.insts[i + 1]
            if cmp_kind(ins.op) >= 0 and nx.op == "branch":
                if len(nx.uses) > 0 and nx.uses[0] == ins.dst and single_use_in_block(f, ins.dst):
                    if can_fuse_branch_f(f, ins):
                        gen_cmp_branch(st, f, ins, nx)
                        i += 2
                        continue
        # int mul const + add const -> LEA (default SysV/Win64 O2/O3).
        if m.plan.opt2 == 1 and ins.op == "bin.mul":
            if int_affine_lea(st, m, f, b, i) == 2:
                i += 2
                continue
        # 2) Fuse producer -> store.slot (-O0 requires register slot).
        fused_slot: int = -1
        if i + 1 < len(b.insts):
            nx2: Inst = b.insts[i + 1]
            if can_fuse_store(f, ins, nx2):
                fused_slot = nx2.sidx
                st.dst_loc = slot_mop(f, fused_slot)
        # 3) Defer constant immediates to consumers.
        if fused_slot < 0 and (ins.op == "const.int" or ins.op == "const.none") and ins.dst >= 0:
            # Do not fold constants into unknown dst (would skip tag write).
            if (f.n_tag_words > 0 and ins.dst < len(f.vtypes) and
                    ty_is_unknown(f.vtypes[ins.dst])):
                pass
            elif single_use_in_block(f, ins.dst):
                v2: int = ins.ival
                if v2 >= -2147483648 and v2 <= 2147483647:
                    st.cv_str[ins.dst] = "$" + str(v2)
                    st.cv_gen[ins.dst] = st.gen
                    i += 1
                    continue
            elif o2_imm_only(f, ins):
                # Function-wide constants emit no instruction; consumers read immediates from src_mop.
                i += 1
                continue
        # 4) -O2 single-use producer results stay in %rax / %xmm1 for adjacent consumers.
        fuse_code: int = o2_fuse_plan(st, m, f, b, i, fused_slot)
        if fuse_code == 0 and o2_fuse_reads(st, f, b, i) == 1:
            i += 2
            continue
        set_loc(st, f, ins.line, ins.origin)
        comment(st, ins.text)
        gen_inst(st, m, f, selected)
        if ins.op == "store.slot" or ins.op == "slot.addr":
            if st.buf_ok:
                nb_ok: list[int] = []
                for bk in st.buf_ok:
                    if (bk >> 2) != ins.sidx:
                        nb_ok.append(bk)
                st.buf_ok = nb_ok
        elif ins.op.startswith("call") or ins.op == "vcall" or ins.op == "vcall.static" or ins.op == "super.vcall":
            if not (ins.op == "call.rt" and ins.rt in ("pa_buffer_get_f64", "pa_buffer_set_f64", "pa_buffer_get_i64", "pa_buffer_set_i64", "pa_buffer_get_f64_h", "pa_buffer_set_f64_h", "pa_buffer_get_i64_h", "pa_buffer_set_i64_h", "pa_buffer_get_f64_u", "pa_buffer_set_f64_u", "pa_buffer_get_i64_u", "pa_buffer_set_i64_u", "pa_bytes_at", "pa_bytes_at_h", "pa_math_sqrt")):
                if st.buf_ok:
                    st.buf_ok = []
        if o2_fuse_after(st, m, b, i, fuse_code):
            if b.insts[i + 1].op == "store.slot" and st.buf_ok:
                fs2: int = b.insts[i + 1].sidx
                nb_ok2: list[int] = []
                for bk2 in st.buf_ok:
                    if (bk2 >> 2) != fs2:
                        nb_ok2.append(bk2)
                st.buf_ok = nb_ok2
            i += 2
            continue
        if fused_slot >= 0:
            invalidate_slot(st, f, fused_slot)
            if st.buf_ok:
                nb_ok3: list[int] = []
                for bk3 in st.buf_ok:
                    if (bk3 >> 2) != fused_slot:
                        nb_ok3.append(bk3)
                st.buf_ok = nb_ok3
            i += 2
        else:
            i += 1
    if window_end == len(b.insts):
        emit(st, window_done + ":")
