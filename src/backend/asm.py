# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def gen_load_extern(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # Load C global variable by declared width from symbol address.
    if ins.gidx < 0 or ins.gidx >= len(m.extern_vars):
        fail("bad load.extern: " + ins.text)
    r: list[str] = ext_var_split(m.extern_vars[ins.gidx])
    sym: str = r[0]
    kind: str = r[1]
    if sym == "" or EXT_IDENT_CHARS.find(sym[0]) < 0:
        fail("bad load.extern symbol: " + ins.text)
    d: str = dst_mop(f, st, ins.dst)
    if kind.startswith("A"):
        # T[N] extern array decays to its symbol address.
        emit2(st, "leaq", sym + "(%rip)", "%rax")
        move_to(st, d, "%rax")
        return
    if kind == "f":
        emit2(st, "movsd", sym + "(%rip)", "%xmm0")
        move_fp(st, d, "%xmm0")
        return
    if kind == "F":
        emit2(st, "movss", sym + "(%rip)", "%xmm0")
        emit1(st, "cvtss2sd", "%xmm0, %xmm0")
        move_fp(st, d, "%xmm0")
        return
    if kind == "d":
        emit1(st, "movslq", sym + "(%rip), %rax")
    elif kind == "u":
        emit1(st, "movl", sym + "(%rip), %eax")
    elif kind == "x":
        emit1(st, "movsbq", sym + "(%rip), %rax")
    elif kind == "X":
        emit1(st, "movzbq", sym + "(%rip), %rax")
    elif kind == "h":
        emit1(st, "movswq", sym + "(%rip), %rax")
    elif kind == "H":
        emit1(st, "movzwq", sym + "(%rip), %rax")
    elif kind == "B":
        emit1(st, "movzbl", sym + "(%rip), %eax")
    elif kind in ("s", "S"):
        emit2(st, "movq", sym + "(%rip)", st.abi.arg_int[0])
        emit_machine_call(st, "pa_str_from_cstr" if kind == "s" else "pa_str_from_cstr_opt")
        move_to(st, d, "%rax")
        return
    else:
        emit1(st, "movq", sym + "(%rip), %rax")
    move_to(st, d, "%rax")


def gen_store_extern(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # Store C global variable by declared width.
    if ins.gidx < 0 or ins.gidx >= len(m.extern_vars):
        fail("bad store.extern: " + ins.text)
    r: list[str] = ext_var_split(m.extern_vars[ins.gidx])
    sym: str = r[0]
    kind: str = r[1]
    if sym == "" or EXT_IDENT_CHARS.find(sym[0]) < 0:
        fail("bad store.extern symbol: " + ins.text)
    src: str = src_mop(f, st, ins.uses[0])
    if kind == "f":
        move_fp(st, "%xmm0", src)
        emit2(st, "movsd", "%xmm0", sym + "(%rip)")
        return
    if kind == "F":
        move_fp(st, "%xmm0", src)
        emit1(st, "cvtsd2ss", "%xmm0, %xmm0")
        emit2(st, "movss", "%xmm0", sym + "(%rip)")
        return
    emit2(st, "movq", src, "%rax")
    if kind in ("d", "u"):
        emit2(st, "movl", "%eax", sym + "(%rip)")
    elif kind in ("x", "X", "B"):
        emit2(st, "movb", "%al", sym + "(%rip)")
    elif kind in ("h", "H"):
        emit2(st, "movw", "%ax", sym + "(%rip)")
    else:
        emit2(st, "movq", "%rax", sym + "(%rip)")


# C pointer load/store emission.
def gen_ptr_load(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%r11")
    lw: int = 4 if ins.op == "ptr.load4f" else ty_elem_size(ins.typ)
    emit(st, "\tleaq (%rax,%r11," + str(lw) + "), %rax")
    if ins.op == "ptr.load4f":
        emit1(st, "movss", "(%rax), %xmm0")
        emit1(st, "cvtss2sd", "%xmm0, %xmm0")
        move_fp(st, dst_mop(f, st, ins.dst), "%xmm0")
        return
    t: str = ins.typ
    if t == "i8":
        emit1(st, "movsbq", "(%rax), %rax")
    elif t in ("u8", "bool"):
        emit1(st, "movzbl", "(%rax), %eax")
    elif t == "i16":
        emit1(st, "movswq", "(%rax), %rax")
    elif t == "u16":
        emit1(st, "movzwl", "(%rax), %eax")
    elif t == "i32":
        emit1(st, "movslq", "(%rax), %rax")
    elif t == "u32":
        emit1(st, "movl", "(%rax), %eax")
    else:
        emit1(st, "movq", "(%rax), %rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_ptr_store(st: EmitState, f: Func, ins: Inst) -> None:
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%r11")
    w: int = 8
    if ins.op == "ptr.store1":
        w = 1
    elif ins.op == "ptr.store2":
        w = 2
    elif ins.op == "ptr.store4":
        w = 4
    elif ins.op == "ptr.store4f":
        w = 4
    emit(st, "\tleaq (%rax,%r11," + str(w) + "), %rax")
    if ins.op == "ptr.store4f":
        move_fp(st, "%xmm0", src_mop(f, st, ins.uses[2]))
        emit1(st, "cvtsd2ss", "%xmm0, %xmm0")
        emit1(st, "movss", "%xmm0, (%rax)")
        return
    emit2(st, "movq", src_mop(f, st, ins.uses[2]), "%rcx")
    if w == 1:
        emit1(st, "movb", "%cl, (%rax)")
    elif w == 2:
        emit1(st, "movw", "%cx, (%rax)")
    elif w == 4:
        emit1(st, "movl", "%ecx, (%rax)")
    else:
        emit1(st, "movq", "%rcx, (%rax)")

# Generator/async resume frame analysis (slots live on %r15 heap frame).
def abel_gen_slots(f: Func) -> None:
    # Only callee-saved register pushed for resume is %r15 (frame base).
    i: int = 0
    while i < f.n_named:
        f.slot_reg[i] = ""
        i += 1
    f.n_saved = 1
    f.saved_regs = ["%r15"]

def abel_gen_frame_reset(f: Func) -> None:
    # Resume frames do not push PyAdamasFrame (ownership is tracked by gcrel).
    f.owned = []
    f.owned_unknown = []
    f.scan = []
    f.scan_words = 0
    f.scan_mask = []
    f.rec_entries = 0
    f.rec_words = 0


def rt_use_count(ins: Inst) -> int:
    runtime_check_call(ins.rt, len(ins.uses))
    return len(ins.uses)

def make_list_kind(f: Func, ins: Inst) -> int:
    # Recover list kind when MakeList imm is unset (3): 1 only if all elements
    # share a heap type, otherwise 2.
    if len(ins.uses) == 0:
        return 3
    vt0: str = f.vtypes[ins.uses[0]] if ins.uses[0] < len(f.vtypes) else ""
    if ty_class(f.types, vt0) != 1:
        return 2
    i: int = 1
    while i < len(ins.uses):
        vt1: str = f.vtypes[ins.uses[i]] if ins.uses[i] < len(f.vtypes) else ""
        if vt1 != vt0:
            return 2
        i += 1
    return 1

def gen_async_special_rt(st: EmitState, f: Func, ins: Inst) -> bool:
    # Return 1 if emitted, 0 if not handled by this branch.
    if ins.rt == "pa_timeout_new":
        # Double timeout in %xmm0; Timeout pointer in %rax.
        emit2(st, "movsd", src_mop(f, st, ins.uses[0]), "%xmm0")
        emit_machine_call(st, "pa_timeout_new")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            dto: str = dst_mop(f, st, ins.dst)
            if dto != "%rax":
                emit2(st, "movq", "%rax", dto)
        return True
    if ins.rt == "pa_asyncio_wait_for":
        # Awaitable pointer in arg0, double timeout in xmm0/xmm1; coroutine pointer in %rax.
        abi_emit_arg(st, 0, 0, 0, src_mop(f, st, ins.uses[0]))
        abi_emit_arg(st, 1, 1, 0, src_mop(f, st, ins.uses[1]))
        emit_machine_call(st, "pa_asyncio_wait_for")
        if ins.dst >= 0 and f.use_count[ins.dst] > 0:
            dwf: str = dst_mop(f, st, ins.dst)
            if dwf != "%rax":
                emit2(st, "movq", "%rax", dwf)
        return True
    return False

def rt_raw_ret(rt: str) -> bool:
    # Polymorphic results carry floating point bits in a general register.
    return runtime_entry(rt).protocol == "raw"

def build_class_meta(m: Module, src: Src) -> None:
    if len(m.cls_names) != len(src.cls_names):
        fail("class count mismatch: IR=" + str(len(m.cls_names)) + " src=" +
             str(len(src.cls_names)))
    i: int = 0
    while i < len(m.cls_names):
        cname: str = m.cls_names[i]
        if src.cls_names[i] != cname:
            fail("class order mismatch: " + cname + " vs " + src.cls_names[i])
        fields: list[str] = src.cls_fields[i]
        methods: list[str] = src.cls_methods[i]
        pre_n: int = 0
        if i < len(m.layouts):
            pre_n = m.layouts[i].pre_field_n
        dynamic: int = 0
        dict_off: int = 0
        if i < len(m.layouts):
            dynamic = m.layouts[i].dyn_meta
            if m.layouts[i].needs_dict == 1:
                dict_off = 8 * (1 + m.cls_nfields[i])
        m.cls_dict_off.append(dict_off)
        if len(fields) + pre_n != m.cls_nfields[i]:
            fail("class field count mismatch: " + cname)
        vt: list[int] = m.cls_vtables[i]
        meth_of_slot: list[str] = []
        k: int = 0
        while k < len(vt):
            meth_of_slot.append("")
            k += 1
        nfilled: int = 0
        k = 0
        while k < len(vt):
            if vt[k] >= 0:
                if vt[k] >= len(m.funcs):
                    fail("vtable entry out of range: " + cname)
                nfilled += 1
                mn0: str = ir_method_name_opt(m.funcs[vt[k]].irname, cname)
                if mn0 != "":
                    meth_of_slot[k] = mn0
            k += 1
        own_filled: int = 0
        k = 0
        while k < len(vt):
            if meth_of_slot[k] != "":
                own_filled += 1
            k += 1
        # Inherited vtable slots point to ancestor implementations (named table lists own methods).
        k = 0
        while k < len(vt):
            if vt[k] >= 0 and meth_of_slot[k] == "":
                if not ir_name_owned_by_ancestor(m, m.funcs[vt[k]].irname, i):
                    fail("vtable inherited slot not owned by an ancestor: " + cname)
            k += 1
        if own_filled != len(methods) or nfilled < own_filled:
            fail("class " + cname + " vtable/method count mismatch (inheritance not modeled)")
        # Multiple-inheritance MRO order (computed by lowering).
        mro: list[int] = [i]
        if i < len(m.layouts) and len(m.layouts[i].mro) > 1:
            kb2: int = 1
            while kb2 < len(m.layouts[i].mro):
                mro.append(m.layouts[i].mro[kb2])
                kb2 += 1
        else:
            kb: int = -1
            if i < len(m.layouts):
                kb = m.layouts[i].base_cid
            while kb >= 0:
                mro.append(kb)
                kb = m.layouts[kb].base_cid
        asm_append_ext_mro(m, mro, i)
        m.cls_mro.append(mro)
        own: list[int] = []
        ns_names: list[str] = []
        ns_slots: list[int] = []
        ns_min: list[int] = []
        ns_max: list[int] = []
        ns_flags: list[int] = []
        mi: int = 0
        while mi < len(methods):
            mn: str = methods[mi]
            slot: int = -1
            if i < len(m.layouts) and mi < len(m.layouts[i].method_slots):
                slot = m.layouts[i].method_slots[mi]
                if slot < 0 or slot >= len(vt):
                    slot = -1
            if slot < 0:
                k = 0
                while k < len(vt):
                    if meth_of_slot[k] == mn:
                        slot = k
                    k += 1
            if slot < 0:
                fail("method not in vtable: " + cname + "." + mn)
            f: Func = m.funcs[vt[slot]]
            # @staticmethod omits implicit self, so its ABI param count equals fn.params.
            sig_s: list[int] = []
            if i < len(m.layouts) and mi < len(m.layouts[i].method_meta):
                sig_s = m.layouts[i].method_meta[mi]
            is_static_m: int = 0
            if len(sig_s) >= 4 and len(f.params) == sig_s[0] + sig_s[1] + sig_s[2] + sig_s[3]:
                is_static_m = 1
            if len(f.params) < 1 and is_static_m == 0:
                fail("method without self param: " + cname + "." + mn)
            mkind: int = 0
            has_mkind: bool = i < len(m.layouts) and mi < len(m.layouts[i].method_kinds)
            if has_mkind:
                mkind = m.layouts[i].method_kinds[mi]
            meta_name: str = mn
            if mkind == 4:
                meta_name = "@set:" + mn
            elif mkind == 5:
                meta_name = "@del:" + mn
            own.append(slot)
            ns_names.append(meta_name)
            ns_slots.append(slot)
            ns_min.append(len(f.params) - (1 - is_static_m))
            ns_max.append(len(f.params) - (1 - is_static_m))
            # Dynamic call flags: bit0 float param, bit1 float return, bit5 >5 params (not dynamically callable).
            # Float params/returns require dyn wrapper boxing/unboxing.
            fl: int = is_static_m << 6  # bit 6: wrapper drops the receiver
            ai: int = 0 if is_static_m == 1 else 1
            while ai < len(f.params):
                if is_fp_ty(f.params[ai].ty) == 1:
                    fl = fl | 1
                ai += 1
            if is_fp_ty(f.ret) == 1:
                fl = fl | 2
            if len(f.params) - (1 - is_static_m) > 5:
                fl = fl | 32
            # Imported class method tables also record defaults and varargs metadata.
            if dynamic == 1 or (m.plan.identity.entry == 0 and i < len(m.layouts)):
                sig: list[int] = dyn_named_method(m, i, mn, f, fl, mi)
                ns_min[mi] = sig[0]
                ns_max[mi] = sig[1]
                fl = sig[2] if dynamic == 1 else sig[2] & 255
            if has_mkind:
                dk: int = 0
                if mkind == 1:
                    dk = 1
                elif mkind == 2:
                    dk = 2
                elif mkind == 3 or mkind == 4 or mkind == 5:
                    dk = 3
                fl = (fl & ~(3 << 6)) | (dk << 6)
            if has_mkind and f.ret == "bool":
                fl = fl | 8192
            ns_flags.append(fl)
            mi += 1
        # own_slots is sorted alphabetically by method name; named_slots preserves declaration order.
        srt: list[int] = []
        mi = 0
        while mi < len(methods):
            srt.append(mi)
            mi += 1
        a: int = 1
        while a < len(srt):
            b: int = a
            while b > 0 and methods[srt[b]] < methods[srt[b - 1]]:
                t: int = srt[b]
                srt[b] = srt[b - 1]
                srt[b - 1] = t
                b -= 1
            a += 1
        own_sorted: list[int] = []
        mi = 0
        while mi < len(srt):
            own_sorted.append(own[srt[mi]])
            mi += 1
        m.cls_own.append(own_sorted)
        # Dunder slot table mapping method names to vtable slot indices.
        dun: list[int] = [-1, -1, -1, -1, -1, -1]
        dn_names: list[str] = ["__eq__", "__lt__", "__hash__", "__del__", "__str__", "__repr__"]
        di: int = 0
        while di < 6:
            k = 0
            while k < len(meth_of_slot):
                if meth_of_slot[k] == dn_names[di]:
                    dun[di] = k
                k += 1
            di += 1
        m.cls_dun.append(dun)
        if dun[3] >= 0:
            m.has_del_class = 1
        m.ns_names.append(ns_names)
        m.ns_slots.append(ns_slots)
        m.ns_min.append(ns_min)
        m.ns_max.append(ns_max)
        m.ns_flags.append(ns_flags)
        nf_names: list[str] = []
        nf_offs: list[int] = []
        fi3: int = 0
        while fi3 < len(fields):
            nf_names.append(fields[fi3])
            off: int = 8 * (1 + pre_n + fi3)
            if dynamic == 1:
                off = dyn_field_entry(off, src.cls_field_tys[i][fi3])
            nf_offs.append(off)
            fi3 += 1
        m.nf_names.append(nf_names)
        m.nf_offs.append(nf_offs)
        qual: str = m.plan.identity.runtime_name + "." + cname
        m.cls_quals.append(qual)
        m.cls_ids.append(fnv1a64_str(qual))
        tys: list[str] = src.cls_field_tys[i]
        if len(tys) != len(fields):
            fail("class field annotation count mismatch: " + cname)
        # Reflection records only own fields; dtor and GC traverse the full object including inherited prefixes.
        if pre_n > 0:
            tys = m.layouts[i].field_tys
            if len(tys) != m.cls_nfields[i]:
                fail("inherited field count mismatch: " + cname)
        heapv: list[int] = []
        fi4: int = 0
        while fi4 < len(tys):
            heapv.append(field_heap_of(m, tys[fi4]))
            fi4 += 1
        m.cls_field_heap.append(heapv)
        hd: int = 1 if dict_off != 0 else 0
        for item in heapv:
            if item != 0:
                hd = 1
        m.cls_has_dtor.append(hd)
        if len(ns_names) > 0 or len(nf_names) > 0:
            m.cls_named.append(1)
            m.has_named_classes = 1
        else:
            m.cls_named.append(0)
        i += 1
def emit_class_meta(m: Module, st: EmitState) -> None:
    # Redefined names export only the last entry; local reflection/vtable labels remain stable.
    last: dict[str, int] = {}
    i: int = 0
    while i < len(m.cls_names):
        last[m.cls_names[i]] = i
        i += 1
    i = 0
    while i < len(m.cls_names):
        emit_class_ext_meta(m, st, i)
        emit(st, "\t.align 8")
        # Preceding 2 words before .Lvtmeta (vt - 12, vt - 11): GC pointer bitmap.
        # Keeps (vt - 10)[0..9] ABI completely unchanged.
        nf_bm: int = len(m.cls_field_heap[i])
        dict_w: int = m.cls_dict_off[i] // 8 if m.cls_dict_off[i] > 0 else 0
        max_w: int = nf_bm
        if dict_w > max_w:
            max_w = dict_w
        if max_w < 63:
            mask_bm: int = 0
            fh_bm: list[int] = m.cls_field_heap[i]
            fi_bm: int = 0
            while fi_bm < nf_bm:
                if fh_bm[fi_bm] != 0:
                    mask_bm = mask_bm | (1 << (fi_bm + 1))
                fi_bm += 1
            if dict_w > 0:
                mask_bm = mask_bm | (1 << dict_w)
            emit(st, "\t.quad 0x5041424d30303031")
            emit(st, "\t.quad " + str(mask_bm))
        else:
            emit(st, "\t.quad 0")
            emit(st, "\t.quad 0")
        emit(st, ".Lvtmeta" + str(i) + ":")
        emit(st, q(".Lvtmro" + str(i)))
        emit(st, q(str(i)))
        emit(st, q(".Lvt" + str(i)))
        emit(st, q(".Lvtown" + str(i)))
        emit(st, q(".Lcname" + str(i)))
        emit(st, q(str(m.cls_dict_off[i])))
        emit(st, q(".Lvtdun" + str(i)))
        emit(st, q(str(m.cls_ids[i])))
        # Metadata words 9/10 hold the class dtor/gcrel pointers (0 when there are no heap fields).
        if m.cls_has_dtor[i] == 1:
            emit(st, q(".Ldtor" + str(i)))
            emit(st, q(".Lgcrel" + str(i)))
        else:
            emit(st, "\t.quad 0")
            emit(st, "\t.quad 0")
        export: bool = m.plan.identity.entry == 0 and last[m.cls_names[i]] == i
        asm_export_class_syms(m, st, i, export)
        emit(st, ".Lvtmro" + str(i) + ":")
        mro: list[int] = m.cls_mro[i]
        emit(st, q(str(len(mro))))
        k: int = 0
        while k < len(mro):
            if mro[k] >= 0:
                emit(st, q(".Lvtmeta" + str(mro[k])))
            else:
                emit(st, q(".Lvtmetaext" + str(i) + "_" + str(-mro[k] - 1)))
            k += 1
        emit(st, ".Lvtown" + str(i) + ":")
        if export:
            emit_export_label(st, m.plan.prefix + "$os$" + m.cls_names[i])
        own: list[int] = m.cls_own[i]
        emit(st, q(str(len(own))))
        k = 0
        while k < len(own):
            emit(st, q(str(own[k])))
            k += 1
        emit(st, ".Lvtdun" + str(i) + ":")
        duns: list[int] = m.cls_dun[i]
        k = 0
        while k < 6:
            emit(st, q(str(duns[k])))
            k += 1
        emit(st, ".Lcname" + str(i) + ":")
        emit(st, "\t.asciz \"" + asm_escape(m.cls_quals[i]) + "\"")
        ns: list[str] = m.ns_names[i]
        if ns:
            k = 0
            while k < len(ns):
                emit(st, "\t.Lvtnm" + str(i) + "_" + str(k) + ": .asciz \"" +
                     asm_escape(ns[k]) + "\"")
                k += 1
            emit(st, "\t.align 8")
            emit(st, ".Lvtnames" + str(i) + ":")
            emit(st, q(str(len(ns))))
            k = 0
            while k < len(ns):
                emit(st, q(".Lvtnm" + str(i) + "_" + str(k)))
                emit(st, q(str(m.ns_slots[i][k])))
                nmf: int = m.ns_flags[i][k]
                emit(st, q(str(nmf)))
                emit(st, q(str(m.ns_min[i][k])))
                emit(st, q(str(m.ns_max[i][k])))
                if ((nmf & 67) != 0 or (nmf & 8192) != 0) and (nmf & 32) == 0:
                    emit(st, q(".Ldynw" + str(i) + "_" + str(k)))
                else:
                    emit(st, "\t.quad 0")
                k += 1
        nf: list[str] = m.nf_names[i]
        if nf:
            k = 0
            while k < len(nf):
                emit(st, "\t.Lvtfnm" + str(i) + "_" + str(k) + ": .asciz \"" +
                     asm_escape(nf[k]) + "\"")
                k += 1
            emit(st, "\t.align 8")
            emit(st, ".Lvtfields" + str(i) + ":")
            emit(st, q(str(len(nf))))
            k = 0
            while k < len(nf):
                emit(st, q(".Lvtfnm" + str(i) + "_" + str(k)))
                emit(st, q(str(m.nf_offs[i][k])))
                k += 1
        i += 1
    if m.has_named_classes == 1:
        emit(st, "\t.align 8")
        emit(st, ".Lvtnamesreg:")
        nn: int = 0
        i = 0
        while i < len(m.cls_named):
            nn += m.cls_named[i]
            i += 1
        emit(st, q(str(nn)))
        i = 0
        while i < len(m.cls_named):
            if m.cls_named[i] == 1:
                emit(st, q(str(m.cls_ids[i])))
                if len(m.ns_names[i]) == 0:
                    emit(st, "\t.quad 0")
                else:
                    emit(st, q(".Lvtnames" + str(i)))
                if len(m.nf_names[i]) == 0:
                    emit(st, "\t.quad 0")
                else:
                    emit(st, q(".Lvtfields" + str(i)))
            i += 1
def emit_class_dynwrappers(m: Module, st: EmitState) -> None:
    # Dynamic entry wrapper: unboxes args via pa_any_to_f64, calls the real vtable slot,
    # and boxes the return value to match the unified dynamic call ABI.
    i: int = 0
    while i < len(m.cls_names):
        k: int = 0
        while k < len(m.ns_names[i]):
            fl: int = m.ns_flags[i][k]
            if ((fl & 67) != 0 or (fl & 8192) != 0) and (fl & 32) == 0:
                if st.abi.win64 == 1:
                    abi_emit_dynw_win64(m, st, i, k, fl)
                    k += 1
                    continue
                emit(st, ".Ldynw" + str(i) + "_" + str(k) + ":")
                emit(st, "\t.cfi_startproc")
                emit(st, "\tpushq %rbp")
                emit(st, "\t.cfi_def_cfa_offset 16")
                emit(st, "\t.cfi_offset %rbp, -16")
                emit(st, "\tmovq %rsp, %rbp")
                emit(st, "\t.cfi_def_cfa_register %rbp")
                emit(st, "\tsubq $96, %rsp")
                emit(st, "\tmovq %rdi, -8(%rbp)")
                vt2: list[int] = m.cls_vtables[i]
                slot2: int = m.ns_slots[i][k]
                f2: Func = m.funcs[vt2[slot2]]
                aks: list[int] = []
                first: int = 0 if ((fl >> 6) & 3) == 1 else 1
                ai2: int = first
                while ai2 < len(f2.params):
                    if is_fp_ty(f2.params[ai2].ty) == 1:
                        aks.append(1)
                    else:
                        aks.append(0)
                    ai2 += 1
                j: int = 0
                while j < len(aks) and j < 5:
                    emit(st, "\tmovq " + ARG_REGS[j + 1] + ", -" +
                         str(16 + 8 * j) + "(%rbp)")
                    j += 1
                fi: int = 0
                j = 0
                while j < len(aks) and j < 5:
                    if aks[j] == 1:
                        emit(st, "\tmovq -" + str(16 + 8 * j) + "(%rbp), %rdi")
                        emit_machine_call(st, "pa_any_to_f64")
                        emit(st, "\tmovsd %xmm0, -" + str(56 + 8 * fi) + "(%rbp)")
                        fi += 1
                    j += 1
                ii: int = first
                j = 0
                while j < len(aks) and j < 5:
                    if aks[j] != 1:
                        emit(st, "\tmovq -" + str(16 + 8 * j) + "(%rbp), " +
                             ARG_REGS[ii])
                        ii += 1
                    j += 1
                if first == 1:
                    emit(st, "\tmovq -8(%rbp), %rdi")
                fi = 0
                j = 0
                while j < len(aks) and j < 5:
                    if aks[j] == 1:
                        emit(st, "\tmovsd -" + str(56 + 8 * fi) + "(%rbp), %xmm" +
                             str(fi))
                        fi += 1
                    j += 1
                if first == 0:
                    emit(st, "\tmovq -8(%rbp), %rax")
                    emit(st, "\tmovq (%rax), %rax")
                else:
                    emit(st, "\tmovq (%rdi), %rax")
                emit_machine_call(st, "*" + str(8 * m.ns_slots[i][k]) + "(%rax)")
                if (fl & 2) != 0:
                    emit_machine_call(st, "pa_any_from_f64")
                elif (fl & 8192) != 0:
                    emit(st, "\tmovq %rax, %rdi")
                    emit_machine_call(st, "pa_dyn_bool")
                emit(st, "\tleave")
                emit(st, "\t.cfi_def_cfa %rsp, 8")
                emit(st, "\tret")
                emit(st, "\t.cfi_endproc")
            k += 1
        i += 1

def emit_class_dtors(m: Module, st: EmitState) -> None:
    # Emit destructor and GC release functions for classes with heap fields.
    a0: str = st.abi.arg_int[0]
    sh: int = st.abi.shadow_space
    i: int = 0
    while i < len(m.cls_names):
        if m.cls_has_dtor[i] == 0:
            i += 1
            continue
        fh: list[int] = m.cls_field_heap[i]
        emit(st, "")
        emit(st, "# ---- dtor class " + m.cls_names[i] + " ----")
        emit(st, "\t.align 8")
        emit(st, ".Ldtor" + str(i) + ":")
        abi_cfi(st, "\t.cfi_startproc")
        emit(st, "\tpushq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 16")
        abi_cfi(st, "\t.cfi_offset %rbx, -16")
        emit(st, "\tmovq " + a0 + ", %rbx")
        if sh > 0:
            emit(st, "\tsubq $" + str(sh) + ", %rsp")
        f: int = 0
        while f < len(fh):
            if fh[f] != 0:
                emit(st, "\tmovq " + str(8 * (f + 1)) + "(%rbx), " + a0)
                if fh[f] == 2:
                    emit_machine_call(st, "pa_rc_dec_unknown")
                else:
                    emit_machine_call(st, "pa_rc_dec")
            f += 1
        emit_dict_release(m, st, i, "pa_rc_dec")
        if sh > 0:
            emit(st, "\taddq $" + str(sh) + ", %rsp")
        emit(st, "\tpopq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 8")
        abi_cfi(st, "\t.cfi_restore %rbx")
        emit(st, "\tret")
        abi_cfi(st, "\t.cfi_endproc")
        emit(st, "")
        emit(st, "# ---- gc release class " + m.cls_names[i] + " ----")
        emit(st, "\t.align 8")
        emit(st, ".Lgcrel" + str(i) + ":")
        abi_cfi(st, "\t.cfi_startproc")
        emit(st, "\tpushq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 16")
        abi_cfi(st, "\t.cfi_offset %rbx, -16")
        emit(st, "\tmovq " + a0 + ", %rbx")
        if sh > 0:
            emit(st, "\tsubq $" + str(sh) + ", %rsp")
        f = 0
        while f < len(fh):
            if fh[f] != 0:
                emit(st, "\tmovq " + str(8 * (f + 1)) + "(%rbx), " + a0)
                if fh[f] == 2:
                    emit_machine_call(st, "pa_rc_dec_unknown")
                else:
                    emit_machine_call(st, "pa_gc_unref_child")
            f += 1
        emit_dict_release(m, st, i, "pa_gc_unref_child")
        if sh > 0:
            emit(st, "\taddq $" + str(sh) + ", %rsp")
        emit(st, "\tpopq %rbx")
        abi_cfi(st, "\t.cfi_def_cfa_offset 8")
        abi_cfi(st, "\t.cfi_restore %rbx")
        emit(st, "\tret")
        abi_cfi(st, "\t.cfi_endproc")
        i += 1


def shim_any_fp(f: Func) -> bool:
    # True when closure return or any parameter is float.
    if is_fp_ty(f.ret) == 1:
        return True
    i: int = 0
    while i < len(f.params):
        if is_fp_ty(f.params[i].ty) == 1:
            return True
        i += 1
    return False


def emit_closure_shim(st: EmitState, f: Func, fi: int) -> None:
    # Closure shim: tail-jump when signature has no floats; otherwise repack args/return between ABIs.
    a0: str = st.abi.arg_int[0]
    sh: int = st.abi.shadow_space
    t_retf64: str = abi_tls(st, "pa_dyn_ret_f64")
    t_argbox: str = abi_tls(st, "pa_dyn_argbox")
    t_boxret: str = abi_tls(st, "pa_dyn_boxret")
    emit(st, "\t.Lshim" + str(fi) + ":")
    abi_func_start(st, ".Lshim" + str(fi))
    if not shim_any_fp(f):
        abi_seh_endprolog(st)
        if st.abi.win64 == 1:
            abi_tls_win_base(st, "%r11", "%rax")
            t_retf64 = "pa_dyn_ret_f64@secrel32(%r11)"
        emit(st, "\tmovq " + t_retf64 + ", %rax")
        emit(st, "\tmovq $0, " + t_retf64)
        emit(st, "\ttestq %rax, %rax")
        emit(st, "\tjne .Lshimfastf64" + str(fi))
        emit(st, "\tjmp " + entry_ref(f.plan, fi))
        if st.abi.win64 == 1:
            emit(st, "\t.seh_endproc")
        emit(st, "\t.Lshimfastf64" + str(fi) + ":")
        if st.abi.win64 == 1:
            emit(st, "\t.seh_proc .Lshimfastf64" + str(fi))
        fast_pad: int = 8 + sh
        emit(st, "\tsubq $" + str(fast_pad) + ", %rsp")
        abi_func_alloc(st, fast_pad, 8 + fast_pad)
        abi_seh_endprolog(st)
        emit_machine_call(st, entry_ref(f.plan, fi))
        emit(st, "\tmovq %rax, " + a0)
        emit_machine_call(st, "pa_any_to_f64")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\taddq $" + str(fast_pad) + ", %rsp")
        abi_cfi(st, "\t.cfi_def_cfa_offset 8")
        # The seed closes CFI before ret only on the fast canonical shim.
        if not f.plan.policy.modern_frames and st.abi.gnu_cfi == 1:
            abi_func_end(st)
            emit(st, "\tret")
        else:
            emit(st, "\tret")
            abi_func_end(st)
        return
    n: int = len(f.params)
    ptypes: list[str] = []
    ip: int = 0
    while ip < n:
        ptypes.append(f.params[ip].ty)
        ip += 1
    locs: list[list[int]] = classify_args_abi(st.abi, ptypes)
    nstack: int = 0
    i1: int = 0
    while i1 < n:
        if locs[i1][2] >= 0:
            nstack += 1
        i1 += 1
    spill: int = 8 * n
    stack_bytes: int = sh + 8 * nstack
    tmp: int = ((spill + stack_bytes + 15) // 16) * 16
    while ((8 - tmp + spill) % 16) != 0:
        tmp += 8
    tmp += 32
    fpad: int = (16 - ((8 - tmp) % 16)) % 16
    spad: int = sh + fpad
    emit(st, "\tsubq $" + str(tmp) + ", %rsp")
    abi_func_alloc(st, tmp, 8 + tmp)
    abi_seh_endprolog(st)
    emit2(st, "movq", "%r10", str(tmp - 24) + "(%rsp)")
    if st.abi.win64 == 1:
        abi_tls_win_base(st, "%r11", "%rax")
        t_argbox = "pa_dyn_argbox@secrel32(%r11)"
        t_boxret = "pa_dyn_boxret@secrel32(%r11)"
        t_retf64 = "pa_dyn_ret_f64@secrel32(%r11)"
    emit2(st, "movq", t_argbox, "%rax")
    emit2(st, "movq", "%rax", str(tmp - 16) + "(%rsp)")
    emit(st, "\tmovq $0, " + t_argbox)
    emit2(st, "movq", t_boxret, "%rax")
    emit2(st, "movq", "%rax", str(tmp - 8) + "(%rsp)")
    emit(st, "\tmovq $0, " + t_boxret)
    emit2(st, "movq", t_retf64, "%rax")
    emit2(st, "movq", "%rax", str(tmp - 32) + "(%rsp)")
    emit(st, "\tmovq $0, " + t_retf64)
    i2: int = 0
    while i2 < n:
        if i2 < st.abi.n_arg_int:
            emit2(st, "movq", st.abi.arg_int[i2], str(8 * i2) + "(%rsp)")
        else:
            emit2(st, "movq", str(tmp + 8 + sh + 8 * (i2 - st.abi.n_arg_int)) + "(%rsp)", "%rax")
            emit2(st, "movq", "%rax", str(8 * i2) + "(%rsp)")
        i2 += 1
    any_fp_arg: bool = False
    i3: int = 0
    while i3 < n:
        if locs[i3][0] == 1:
            any_fp_arg = True
        i3 += 1
    if any_fp_arg:
        emit(st, "\tmovq " + str(tmp - 16) + "(%rsp), %rax")
        emit(st, "\ttestq %rax, %rax")
        emit(st, "\tje .Lshimskip" + str(fi))
        if spad > 0:
            emit(st, "\tsubq $" + str(spad) + ", %rsp")
        i4: int = 0
        while i4 < n:
            if locs[i4][0] == 1:
                emit(st, "\tmovq " + str(spad + 8 * i4) + "(%rsp), " + a0)
                emit_machine_call(st, "pa_dyn_unbox_f64")
                emit(st, "\tmovsd %xmm0, " + str(spad + 8 * i4) + "(%rsp)")
            i4 += 1
        if spad > 0:
            emit(st, "\taddq $" + str(spad) + ", %rsp")
        emit(st, "\t.Lshimskip" + str(fi) + ":")
    emit(st, "\tmovq " + str(tmp - 24) + "(%rsp), %r10")
    i5: int = 0
    while i5 < n:
        fp: int = locs[i5][0]
        reg: int = locs[i5][1]
        off: int = locs[i5][2]
        if off >= 0:
            emit(st, "\tmovq " + str(8 * i5) + "(%rsp), %rax")
            emit(st, "\tmovq %rax, " + str(spill + off) + "(%rsp)")
        elif fp == 1:
            emit(st, "\tmovsd " + str(8 * i5) + "(%rsp), %xmm" + str(reg))
        else:
            emit(st, "\tmovq " + str(8 * i5) + "(%rsp), " + st.abi.arg_int[reg])
        i5 += 1
    if spill > 0:
        emit(st, "\taddq $" + str(spill) + ", %rsp")
        abi_cfi(st, "\t.cfi_def_cfa_offset " + str(8 + tmp - spill))
    emit_machine_call(st, entry_ref(f.plan, fi))
    if spill > 0:
        emit(st, "\tsubq $" + str(spill) + ", %rsp")
        abi_cfi(st, "\t.cfi_def_cfa_offset " + str(8 + tmp))
    if is_fp_ty(f.ret) == 1:
        emit(st, "\tmovq " + str(tmp - 8) + "(%rsp), %r10")
        emit(st, "\ttestq %r10, %r10")
        emit(st, "\tje .Lshimraw" + str(fi))
        if spad > 0:
            emit(st, "\tsubq $" + str(spad) + ", %rsp")
        emit_machine_call(st, "pa_any_from_f64")
        if spad > 0:
            emit(st, "\taddq $" + str(spad) + ", %rsp")
        emit(st, "\tjmp .Lshimdone" + str(fi))
        emit(st, "\t.Lshimraw" + str(fi) + ":")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\t.Lshimdone" + str(fi) + ":")
    else:
        emit(st, "\tmovq " + str(tmp - 32) + "(%rsp), %r10")
        emit(st, "\ttestq %r10, %r10")
        emit(st, "\tje .Lshimrawret" + str(fi))
        emit(st, "\tmovq %rax, " + a0)
        if spad > 0:
            emit(st, "\tsubq $" + str(spad) + ", %rsp")
        emit_machine_call(st, "pa_any_to_f64")
        if spad > 0:
            emit(st, "\taddq $" + str(spad) + ", %rsp")
        emit(st, "\tmovq %xmm0, %rax")
        emit(st, "\t.Lshimrawret" + str(fi) + ":")
    emit(st, "\taddq $" + str(tmp) + ", %rsp")
    abi_cfi(st, "\t.cfi_def_cfa_offset 8")
    emit(st, "\tret")
    abi_func_end(st)


def eh_scan_plan(st: EmitState, f: Func) -> int:
    # Scan EH markers and partition into disjoint half-open intervals assigned to the innermost region.
    # Returns -1 if the function has no EH markers.
    st.ehb = []
    st.ehe = []
    st.ehlp = []
    eh_marks: list[str] = []
    st.ehb_seq[0] = 0
    st.ehe_seq[0] = 0
    st.ehlp_seq[0] = 0
    for b in f.blocks:
        for ins in b.insts:
            if ins.op == "eh.begin":
                st.ehb.append(fresh_label(st, "ehB"))
                eh_marks.append("0" + st.ehb[len(st.ehb) - 1])
            elif ins.op == "eh.end":
                st.ehe.append(fresh_label(st, "ehE"))
                eh_marks.append("1" + st.ehe[len(st.ehe) - 1])
            elif ins.op == "eh.landing.pad":
                st.ehlp.append(fresh_label(st, "ehLP"))
                eh_marks.append("2" + st.ehlp[len(st.ehlp) - 1])
    if len(st.ehb) == 0:
        return -1
    if len(st.ehe) != len(st.ehb) or len(st.ehlp) != len(st.ehb):
        fail("zero-cost EH: begin/end/landing-pad marker count mismatch")
    eh_idx: int = len(st.eh_plan_func)
    st.eh_plan_func.append(f_sym(f))
    eh_plan_split(st, eh_marks)
    return eh_idx


def eh_plan_split(st: EmitState, marks: list[str]) -> None:
    # Pair begin/end EH marks and landing pads in physical order, then split into innermost intervals.
    reg_lp: list[str] = []
    open: list[int] = []
    ended: list[int] = []
    ended_head: int = 0
    i: int = 0
    while i < len(marks):
        tok: str = marks[i]
        lb: str = tok[1:]
        if tok[0:1] == "0":
            reg_lp.append("")
            open.append(len(reg_lp) - 1)
        elif tok[0:1] == "1":
            if len(open) == 0:
                fail("zero-cost EH: eh.end without eh.begin")
            ended.append(open[len(open) - 1])
            open.pop()
        else:
            if ended_head >= len(ended):
                fail("zero-cost EH: landing pad before eh.end")
            reg_lp[ended[ended_head]] = lb
            ended_head += 1
        i += 1
    if len(open) != 0:
        fail("zero-cost EH: eh.begin without eh.end")
    if ended_head != len(ended):
        fail("zero-cost EH: eh.end without landing pad")
    # Pass 2: split intervals by position (balance already verified in pass 1).
    out_b: list[str] = []
    out_e: list[str] = []
    out_l: list[str] = []
    open = []
    seg: str = ""
    nreg: int = 0
    i = 0
    while i < len(marks):
        tok = marks[i]
        lb = tok[1:]
        if tok[0:1] == "0":
            if len(open) > 0:
                out_b.append(seg)
                out_e.append(lb)
                out_l.append(reg_lp[open[len(open) - 1]])
            open.append(nreg)
            nreg += 1
            seg = lb
        elif tok[0:1] == "1":
            out_b.append(seg)
            out_e.append(lb)
            out_l.append(reg_lp[open[len(open) - 1]])
            open.pop()
            seg = lb
        i += 1
    st.eh_plan_beg.append(out_b)
    st.eh_plan_end.append(out_e)
    st.eh_plan_lp.append(out_l)


def emit_eh_rows(st: EmitState) -> None:
    # Emit .gcc_except_table and per-TU DW.ref slot (catch-all: ttype=0x9b, null TType, filter=1).
    n: int = 0
    while n < len(st.eh_plan_func):
        fsym: str = st.eh_plan_func[n]
        nstr: str = asm_number(st, n, 2)
        emit(st, "")
        # The pinned serialization includes the original exception-table text.
        if st.canonical_serialization:
            emit(st, "# ---- LSDA " + nstr + "：catch-all 形态（ttype=0x9b + TType null 项 + filter=1） ----")
        else:
            emit(st, "# ---- LSDA " + nstr + ": catch-all form (ttype=0x9b + TType null entry + filter=1) ----")
        emit(st, "\t.section .gcc_except_table,\"a\",@progbits")
        emit(st, "\t.align 4")
        emit(st, ".LLSDA" + nstr + ":")
        emit(st, "\t.byte 0xff")
        emit(st, "\t.byte 0x9b")
        emit(st, "\t.uleb128 .LLSDATT" + nstr + "-.LLSDATTD" + nstr)
        emit(st, ".LLSDATTD" + nstr + ":")
        emit(st, "\t.byte 0x1")
        emit(st, "\t.uleb128 .LLSDACSE" + nstr + "-.LLSDACSB" + nstr)
        emit(st, ".LLSDACSB" + nstr + ":")
        k: int = 0
        beg: list[str] = st.eh_plan_beg[n]
        end: list[str] = st.eh_plan_end[n]
        lp: list[str] = st.eh_plan_lp[n]
        while k < len(beg):
            emit(st, "\t.uleb128 " + beg[k] + "-" + fsym)
            emit(st, "\t.uleb128 " + end[k] + "-" + beg[k])
            emit(st, "\t.uleb128 " + lp[k] + "-" + fsym)
            # Action field is a 1-based byte offset into the action table; each (filter=1, next=0)
            # entry is 2 bytes, so entry k is at offset 2k+1.
            emit(st, "\t.uleb128 " + str(2 * k + 1))
            k += 1
        emit(st, ".LLSDACSE" + nstr + ":")
        k = 0
        while k < len(beg):
            emit(st, "\t.byte 0x01")
            emit(st, "\t.byte 0x00")
            k += 1
        emit(st, "\t.align 4")
        emit(st, "\t.long 0")
        emit(st, ".LLSDATT" + nstr + ":")
        n += 1

def emit_eh_tables(st: EmitState) -> None:
    if st.abi.gnu_cfi == 0:
        return
    emit_eh_rows(st)
    for rows in st.parallel_eh:
        emit(st, rows)
    if len(st.eh_plan_func) > 0 or len(st.parallel_eh) > 0:
        emit(st, "")
        if st.canonical_serialization:
            emit(st, "# ---- personality 间接指针槽（0x9b 要求；每个 TU 只发一次）----")
        else:
            emit(st, "# ---- personality indirect pointer slot (0x9b requirement; emitted once per TU)----")
        emit(st, "\t.section .data.rel.local,\"aw\",@progbits")
        emit(st, "\t.align 8")
        emit(st, "DW.ref.pa_personality:")
        emit(st, "\t.quad pa_personality")

def big_limbs(dec: str) -> list[int]:
    # Convert decimal string (optional '-') to little-endian base-2^32 limbs [nd, limb0, ...].
    # nd is signed limb count (matches PyAdamasBig.nd); limb*10 + carry fits safely in i64.
    t: str = dec
    neg: bool = False
    if len(t) > 0 and t[0] == "-":
        neg = True
        t = t[1:]
    elif len(t) > 0 and t[0] == "+":
        t = t[1:]
    limbs: list[int] = []
    i: int = 0
    while i < len(t):
        c: str = t[i]
        if c == "_":
            i += 1
            continue
        digit: int = ord(c) - 48
        if digit < 0 or digit > 9:
            fail("bad big literal decimal: " + dec)
        carry: int = digit
        k: int = 0
        while k < len(limbs):
            cur: int = limbs[k] * 10 + carry
            limbs[k] = cur & 0xFFFFFFFF
            carry = cur >> 32
            k += 1
        while carry > 0:
            limbs.append(carry & 0xFFFFFFFF)
            carry = carry >> 32
        i += 1
    while len(limbs) > 0 and limbs[len(limbs) - 1] == 0:
        limbs.pop()
    out: list[int] = []
    if neg:
        out.append(0 - len(limbs))
    else:
        out.append(len(limbs))
    k = 0
    while k < len(limbs):
        out.append(limbs[k])
        k += 1
    return out
