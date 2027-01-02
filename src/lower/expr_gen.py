# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def gen_expr(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # One normal exit for nested expected-type and synthetic source context.
    # cur_line is the emitted instruction cursor, not the expression fallback.
    # A lowering error discards this module; do not install a handler per node.
    expected: str = m.expect
    fallback_line: int = m.expr_line
    value: int = gen_expr_inner(m, f, env, n)
    m.expect = expected
    m.expr_line = fallback_line
    return value


def gen_expr_inner(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Update cur_line when the AST node carries a source line; synthetic nodes
    # with line 0 inherit the enclosing statement line.
    if n.line > 0:
        m.cur_line = n.line
    elif m.expr_line > 0:
        m.cur_line = m.expr_line
    k: str = n.kind
    if k == "AUG_VALUE":
        return int(n.params)
    if k == "LABELED" and n.head == "Call":
        if not desugar_call_ok(n):
            unsup("decorator application (desugar-synthesized call)")
        k = "CALL"  # Generator-expression synthetic call lowers like a normal CALL.
    if k == "LC" or k == "SCGE" or k == "DCMP":
        return gen_comp(m, f, env, n)
    if k == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if n.lambda_mode == 2:
                return emit_lambda_value(m, f, env, nm)
            if nm == "True":

                return e_const_bool(m, f, 1)
            if nm == "False":
                return e_const_bool(m, f, 0)
            # Class-body namespace: reuse vreg already computed in the class body
            # and add a reference for heap values.
            cbi2: int = cb_val_find(m, nm)
            if cbi2 >= 0:
                vcb: int = m.cb_vals[cbi2]
                if is_heap(m.imports, m.cb_tys[cbi2]) == 1:
                    rc_inc(m, f, vcb)
                return vcb
            csv: int = comp_slot_find(m, nm)
            if csv >= 0:
                return e_load_slot(m, f, csv, f.slot_ty[csv])
            # Nested def referencing itself resolves to func.addr, not a slot/global.
            if nm == f.self_name:
                if f.env_slot >= 0:
                    return e_load_slot(m, f, f.env_slot, f.self_fty)
                return e_func_addr(m, f, f.self_idx, f.self_fty)
            capv: int = capture_read(m, f, nm)
            if capv >= 0:
                return optional_read(m, f, env, nm, capv, fn_vty(f, capv))
            s: int = fn_slot_find(f, nm)
            if s >= 0:
                st_ld: str = f.slot_ty[s]
                va_hit: bool = False
                va_i: int = 0
                while va_i < len(f.vararg_slots):
                    if f.vararg_slots[va_i] == s:
                        va_hit = True
                    va_i += 1
                if va_hit and st_ld.startswith("list["):
                    # *args load.slot has expression type tuple[T, ...] while the slot
                    # itself stores list[T].
                    return local_read(m, f, s, "tuple[" + st_ld[5:len(st_ld) - 1] + ", ...]")
                return optional_read(m, f, env, nm, local_read(m, f, s, st_ld), st_ld)
            cai2: int = cb_attr_find(m, nm)
            if cai2 >= 0:
                return e_load_global(m, f, m.cb_attr_gis[cai2], m.cb_attr_tys[cai2])
            if cls_find(m.imports, nm) >= 0:
                cgi2: int = gfind(m, "__pyadamas$class$" + nm)
                if cgi2 < 0:
                    ci2: int = cls_find(m.imports, nm)
                    if ci2 >= 0 and m.imports.registry.items[ci2].is_exc == 1:
                        # Flat custom exception class (no instance layout): value is the runtime
                        # singleton looked up by qualified name.
                        ecv2: int = e_const_str(m, f, intern_str(m, m.imports.registry.items[ci2].qual))
                        eco2: int = e_call_rt(m, f, "pa_exc_class_obj",
                                              "type[" + nm + "]", [ecv2])
                        rc_temp_push(m, f, eco2)
                        return eco2
                    unsup("class value not modeled: " + nm)
                return e_load_global(m, f, cgi2, "type[" + nm + "]")
            nv0: int = natcls_value_gen(m, f, nm)
            if nv0 >= 0:
                return nv0
            gi: int = gfind(m, nm)
            if gi >= 0:
                return optional_read(m, f, env, nm, e_load_global(m, f, gi, m.globals_t[gi]), m.globals_t[gi])
            if cabi_is_alias(m, nm):
                unsup("cimport alias as value " + nm)
            return gen_unresolved_name(m, f, nm)
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "True":
                return e_const_bool(m, f, 1)
            if inner == "False":
                return e_const_bool(m, f, 0)
            if inner == "None":
                return e_const_none(m, f)
            if node_has_label(n, "float"):
                if n.ftext == "":
                    unsup("float literal missing exact payload")
                return e_const_float(m, f, float(n.ftext))
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                txt: str = decode_str_inner(inner[1:len(inner) - 1])
                return e_const_str(m, f, intern_str(m, txt))
            if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
                # Intern bytes literals as raw bytes (including non-ASCII bytes).
                return e_const_str_ty(m, f, intern_bytes(m, bytes_inner_raw(inner[2:len(inner) - 1])), "bytes")
            if inner.startswith("big "):
                # Integer literal exceeding u64 range.
                return e_const_big(m, f, big_norm_dec(inner[4:len(inner)]))
            if len(inner) > 3 and inner.endswith("u64"):
                return e_const_int_ty(m, f, parse_u64_text(inner[0:len(inner) - 3]), "u64")
            if node_has_label(n, "complex"):
                if n.ftext == "":
                    unsup("complex literal missing exact payload")
                imag: int = e_const_float(m, f, float(n.ftext))
                zv: int = e_call_rt(m, f, "pa_complex_new", "complex",
                                    [e_const_float(m, f, 0.0), imag])
                rc_temp_push(m, f, zv)
                return zv
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                unsup("float constant")
            return e_const_int(m, f, int(inner))
        unsup("expr leaf " + h)
    if k == "BIN":
        h = n.head
        if h == "Go":
            return vt_go(m, f, env, n)
        if h == "Await":
            return gen_await(m, f, env, n)
        # Walrus (name := value): evaluate value, store into target name
        # (allocating a local slot if unbound), and yield value.
        if h == "NamedExpr":
            return gen_namedexpr(m, f, env, n)
        if h == "Yield" or h == "YieldFrom":
            return gen_yield_dispatch(m, f, env, n)
        if h[0:6] == "BinOp(":
            return gen_binop(m, f, env, n)
        if h == "Subscript":
            if is_name_expr(n.kids[0]):
                bn_av: str = head_args(n.kids[0].head)
                if bn_av in ("list", "dict", "tuple", "set") and builtin_name_free(m, f, bn_av):
                    ta_txt: str = bn_av + "[" + type_alias_text(n.kids[1]) + "]"
                    return e_const_str(m, f, intern_str(m, ta_txt))
            bt: str = ty_opt_strip(expr_type(m, env, n.kids[0]))
            if (len(n.kids) >= 1 and n.kids[0].kind == "SEQ" and
                    n.kids[0].head == "List" and len(n.kids[0].kids) == 0 and
                    not is_slice_node(n.kids[1])):
                # Empty list literal subscript: list[unknown] -> borrowed unknown value.
                eb0: int = e_list_new(m, f, [], "list[unknown]")
                rc_temp_push(m, f, eb0)
                ei0: str = expr_type(m, env, n.kids[1])
                ix0: int = gen_expr(m, f, env, n.kids[1])
                ix0 = coerce(m, f, ix0, ei0, IR_INT)
                return e_index_get(m, f, eb0, ix0, "unknown")
            if is_slice_node(n.kids[1]):
                if ty_is_cls(m.imports, bt) or pymodcls_is_ty(m.imports, bt):
                    return gen_class_getitem(m, f, env, n, bt)
                base0: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
                sl0: Node = n.kids[1]
                start0: int = slice_bound(m, f, env, sl0, "lower:")
                stop0: int = slice_bound(m, f, env, sl0, "upper:")
                step0: int = slice_bound(m, f, env, sl0, "step:")
                if bt != IR_STR and ty_is_list_ty(bt) == 1:
                    # List slice returns a new list; push_temp only (not marked fresh).
                    lv0: int = e_call_rt(m, f, "pa_list_slice", bt,
                                         [base0, start0, stop0, step0])
                    rc_temp_push_borrowed(m, f, lv0)
                    return lv0
                if bt == "bytes":
                    # Bytes slice returns a new bytes object.
                    bv0: int = e_call_rt(m, f, "pa_bytes_slice", "bytes",
                                         [base0, start0, stop0, step0])
                    rc_temp_push_borrowed(m, f, bv0)
                    return bv0
                if ty_is_tuple_ty(bt) == 1:
                    # Tuple slice reuses pa_list_slice and produces variadic tuple[E, ...].
                    tts0: str = tuple_slice_ty(m.imports, bt)
                    tv0: int = e_call_rt(m, f, "pa_list_slice", tts0,
                                         [base0, start0, stop0, step0])
                    rc_temp_push_borrowed(m, f, tv0)
                    return tv0
                if bt == IR_STRUCT_TIME:
                    # struct_time slices as a 9-int list, yielding tuple[int, ...].
                    stv0: int = e_call_rt(m, f, "pa_list_slice", "tuple[int, ...]",
                                          [base0, start0, stop0, step0])
                    rc_temp_push_borrowed(m, f, stv0)
                    return stv0
                if bt != IR_STR:
                    unsup("slice of " + bt)
                v0: int = e_call_rt(m, f, "pa_str_slice", IR_STR,
                                    [base0, start0, stop0, step0])
                # StrSlice only calls push_temp (not fresh); slot stores must retain.
                rc_temp_push_borrowed(m, f, v0)
                return v0
            if ty_is_range_ty(bt):
                rbase: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
                rity: str = expr_type(m, env, n.kids[1])
                ridx: int = gen_expr(m, f, env, n.kids[1])
                ridx = coerce_index_i64(m, f, ridx, rity)
                return e_call_rt(m, f, "pa_range_get", IR_INT, [rbase, ridx])
            if ty_is_cls(m.imports, bt) or pymodcls_is_ty(m.imports, bt):
                # Instance subscript calls __getitem__ virtually with coerced argument.
                return gen_class_getitem(m, f, env, n, bt)
            if m.semantic.types.dict_key(bt) != "":
                # dict[k] borrows from the container (no push_temp); stores/returns
                # must rc_inc to take ownership.
                ktyd: str = m.semantic.types.dict_key(bt)
                base_d: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
                itd: str = expr_type(m, env, n.kids[1])
                idx_d: int = gen_expr(m, f, env, n.kids[1])
                if numeric_key_probe(m, ktyd, itd):
                    idx_d = coerce(m, f, idx_d, itd, "unknown")
                    return e_call_rt(m, f, "pa_dict_get_numeric", m.semantic.types.dict_value(bt), [base_d, idx_d])
                idx_d = coerce_receiver(m, f, idx_d, itd, ktyd)
                return e_call_rt(m, f, "pa_dict_get", m.semantic.types.dict_value(bt), [base_d, idx_d])
            if bt == "unknown":
                # Unknown-base subscript dispatches via pa_any_index by header kind
                # and returns an owned reference (push_temp_unknown).
                ob: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
                oit: str = expr_type(m, env, n.kids[1])
                oix: int = gen_expr(m, f, env, n.kids[1])
                if oit == IR_INT or oit == IR_BOOL or is_fixed_wide_ty(oit):
                    oix = coerce(m, f, oix, oit, IR_INT)
                elif m.policy.numeric_protocol and oit == IR_FLOAT:
                    oix = coerce(m, f, oix, oit, "unknown")
                ov: int = e_call_rt(m, f, "pa_any_index", "unknown", [ob, oix])
                rc_temp_push_unknown(m, f, ov)
                return ov
            base: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
            it5: str = expr_type(m, env, n.kids[1])
            idx: int = gen_expr(m, f, env, n.kids[1])
            idx = coerce_index_i64(m, f, idx, it5)
            if bt in ("buffer[float]", "buffer[f32]"):
                return e_call_rt(m, f, "pa_buffer_get_f64", IR_FLOAT, [base, idx])
            if bt in ("buffer[int]", "buffer[i32]"):
                return e_call_rt(m, f, "pa_buffer_get_i64", IR_INT, [base, idx])
            if bt == "bytes":
                # Bytes subscript returns the int byte value.
                return e_call_rt(m, f, "pa_bytes_at", IR_INT, [base, idx])
            if bt == IR_STR:
                # String subscript allocates a new string (push_temp + fresh).
                v1: int = e_index_get(m, f, base, idx, IR_STR)
                rc_temp_push(m, f, v1)
                return v1
            if ty_is_tuple_ty(bt) == 1:
                # Omit bounds check only for fixed-length tuples with known in-range index.
                idxn2: Node = n.kids[1]
                iv2: int = -1
                if idxn2.kind == "LEAF" and idxn2.head.startswith("Constant("):
                    iv2 = int(const_inner(idxn2.head))
                if iv2 < 0:
                    return tuple_dynamic_get(m, f, base, idx, bt)
                item_ty: str = m.semantic.types.tuple_element(bt, iv2)
                if m.semantic.types.tuple_unchecked(bt, iv2):
                    return e_index_get_unchecked(m, f, base, idx, item_ty)
                return e_index_get(m, f, base, idx, item_ty)
            # deque subscript returns a borrowed reference (no push_temp).
            if bt == "collections.deque":
                return e_call_rt(m, f, "pa_deque_get", IR_INT, [base, idx])
            # struct_time uses list subscript rules (negative wrap, IndexError).
            if bt == IR_STRUCT_TIME:
                return e_index_get(m, f, base, idx, IR_INT)
            pe: str = ty_ptr_inner(bt)
            if pe != "":
                # Pointer dereference p[i]: null-check only Optional pointers; ptr[Struct] yields &p[i].
                raw_bt: str = expr_type(m, env, n.kids[0])
                if ty_opt_inner(raw_bt) != "":
                    base = ptr_none_guard(m, f, base)
                idx = coerce(m, f, idx, it5, IR_INT)
                ssz: int = struct_size(m.semantic.c_imports, pe)
                if ssz >= 0:
                    soff: int = idx
                    if ssz != 1:
                        soff = e_bin_ty(m, f, "mul", IR_INT, idx, e_const_int(m, f, ssz))
                    saddr: int = e_bin_ty(m, f, "add", IR_INT, base, soff)
                    return e_mov(m, f, saddr, "ptr[" + pe + "]")
                return ptr_elem_load(m, f, base, idx, pe)
            et: str = container_elem_ty_unk(m.imports, bt)
            if et == "":
                unsup("subscript base type " + bt)
            return e_index_get(m, f, base, idx, et)
        if h[0:11] == "Attribute(.":
            attr: str = h[11:len(h) - 1]
            ci_c: int = cabi_member(m, n, env, 0)
            if ci_c >= 0:
                entry: CDeclaration = m.semantic.c_imports.rows[ci_c]
                if entry.signature == "#V":
                    return cabi_load_extern(m, f, entry.value)
                return cabi_const_emit(m, f, entry.value)
            mv: PyMemberRef = mod_resolve_attr(m.imports, n)
            if mv.kind == 1:
                if mod_const_row(m.options, mv.mod, mv.member) == "":
                    unsup("import " + mv.mod + " member " +
                          mv.member + " must be called (function value not modeled)")
                return mod_const_emit(m, f, mv.mod, mv.member)
            if mv.kind == 2:
                unsup("import " + mv.mod + " member " + mv.member +
                      " (module member table not modeled)")
            pv3: PyMemberRef = pymod_attr_resolve(m.imports, n)
            if pv3.kind == 1:
                # Module function used as a value: load its extern global func(...) slot.
                return pymod_fn_value(m, f, n.kids[0], pv3.mod, pv3.member)
            if pv3.kind == 2:
                return pymod_gen_const(m, f, n.kids[0], pv3.mod, pv3.member)
            if pv3.kind == 3:
                unsup("import " + pv3.mod + " member " + pv3.member +
                      " (module member table not modeled)")
            if pv3.kind == 4:
                ci3m: int = pymodcls_of_attr(m.imports, pv3.mod, pv3.member)
                return pymodcls_class_object(m, f, ci3m)
            if is_sys_mod(n.kids[0]):
                if attr == "argv":
                    # Borrowed global argv list (do not push onto temp stack).
                    return e_call_rt(m, f, "pa_sys_argv", "list[str]", [])
                if attr == "executable":
                    # Runtime-owned value; borrowed, do not push onto temp stack.
                    return e_call_rt(m, f, "pa_sys_executable", IR_STR, [])
                if attr in ("flags", "float_info"):
                    return e_const_int(m, f, 0)
                if attr == "version_info":
                    # Keep compile-time version snapshot aligned with the sys interface decl.
                    v3: int = e_const_int(m, f, 3)
                    v14: int = e_const_int(m, f, 14)
                    v4: int = e_const_int(m, f, 4)
                    vfin: int = e_const_str(m, f, intern_str(m, "final"))
                    v0: int = e_const_int(m, f, 0)
                    vi: int = e_tuple_new(m, f, [v3, v14, v4, vfin, v0],
                                          "tuple[int, int, int, str, int]")
                    rc_temp_push(m, f, vi)
                    return vi
                if attr in ("stdout", "stderr", "stdin"):
                    which: int = 1
                    if attr == "stderr":
                        which = 2
                    if attr == "stdin":
                        which = 0
                    wv: int = e_const_int(m, f, which)
                    return e_call_rt(m, f, "pa_sys_stream", IR_FILE, [wv])
                unsup("sys." + attr)
            # os.environ produces a fresh read-only snapshot; push onto temp stack.
            if is_os_mod(n.kids[0]) and attr == "environ":
                envv: int = e_call_rt(m, f, "pa_os_environ", "dict[str, str]", [])
                rc_temp_push(m, f, envv)
                return envv
            if is_time_mod(n.kids[0]):
                unsup("time." + attr)
            # Class-name receiver (C.x) is dispatched at lowering time (not a value).
            # Class object value (type[C]).__name__ -> pa_class_name_any.
            if attr == "__name__" and class_val_ty(m, env, n.kids[0]) != "":
                rvg0: int = gen_expr(m, f, env, n.kids[0])
                svg0: int = e_call_rt(m, f, "pa_class_name_any", IR_STR, [rvg0])
                rc_temp_push_borrowed(m, f, svg0)
                return svg0
            pci_rc: int = pymodcls_expr_class(m.imports, n.kids[0])
            if pci_rc >= 0:
                cat2: str = pymodcls_cattr_ty(m.imports, pci_rc, attr)
                if cat2 != "":
                    return pymodcls_cattr_load(m, f, pci_rc, attr)
            rc3: Node = n.kids[0]
            if is_name_expr(rc3):
                cn3: str = head_args(rc3.head)
                cci3: int = cls_find(m.imports, cn3)
                if cci3 >= 0:
                    # @staticmethod on class receiver returns an unbound function value.
                    mi3x: int = cls_lk_find(m.imports.registry.items[cci3], attr)
                    # @classmethod on class receiver binds the static class object.
                    if mi3x >= 0 and m.imports.registry.items[cci3].lk_kinds[mi3x] == 2:
                        return classmethod_value(m, f, env, rc3, m.imports.registry.items[cci3],
                                                 attr, 0)
                    if mi3x >= 0 and m.imports.registry.items[cci3].lk_kinds[mi3x] == 1:
                        own3: Cls = m.imports.registry.items[m.imports.registry.items[cci3].lk_owner[mi3x]]
                        j3x: int = m.imports.registry.items[cci3].lk_own[mi3x]
                        ft3: str = ty_func(m.imports.registry.items[cci3].lk_ptys[mi3x],
                                           m.imports.registry.items[cci3].lk_rets[mi3x])
                        return e_func_addr(m, f, own3.method_fidx[j3x], ft3)
                    if cls_cattr_owner(m.imports, m.imports.registry.items[cci3], attr) < 0:
                        unsup("attribute ." + attr + " is not a field")
                    return cls_cattr_load(m, f, m.imports.registry.items[cci3], attr)
            # type[C] attribute read: dispatch overrides by runtime class object
            # identity because @classmethod receives the actual call-site class.
            cvt7: str = class_val_ty(m, env, n.kids[0])
            if cvt7 != "":
                cci7: int = cls_find(m.imports, cvt7[5:len(cvt7) - 1])
                if cci7 >= 0:
                    if cls_cattr_owner(m.imports, m.imports.registry.items[cci7], attr) >= 0:
                        clsv7: int = gen_expr(m, f, env, n.kids[0])
                        return cls_cattr_load_dyn_cls(m, f, m.imports.registry.items[cci7], attr,
                                                      clsv7)
                    if cls_lk_find(m.imports.registry.items[cci7], attr) >= 0:
                        unsup("class object method attribute " + attr)
                unsup("attribute on " + cvt7)
            bt3: str = ty_opt_strip(expr_type(m, env, n.kids[0]))
            # struct/ptr[struct] field read at compile-time offset (bool is 1-byte
            # zero-extended; int/float are 8-byte machine words).
            sb3: str = struct_base_ty(m.semantic.c_imports, bt3)
            if sb3 != "":
                read_field: CField = struct_field(m.semantic.c_imports, sb3, attr)
                base_s: int = gen_expr(m, f, env, n.kids[0])
                sfv: int = e_struct_field_get(m, f, base_s, read_field.offset, read_field.size,
                                              read_field.ty, read_field.kind)
                if m.policy.dynamic_values and read_field.kind == "b" and read_field.ty == "int | None":
                    return e_call_rt(m, f, "pa_dyn_from_optional", "int | None", [sfv])
                return sfv
            if bt3 in ("tstring.template", "tstring.interpolation"):
                tm: list[str] = template_member(bt3, attr)
                tv: int = gen_expr(m, f, env, n.kids[0])
                tr: int = e_call_rt(m, f, tm[0], tm[1], [tv])
                if tm[1] != "unknown":
                    rc_temp_push(m, f, tr)
                return tr
            if bt3 == "complex" and (attr in ("real", "imag")):
                argz: int = gen_expr(m, f, env, n.kids[0])
                return e_call_rt(m, f, "pa_complex_" + attr, IR_FLOAT, [argz])
            if bt3 == "slice":
                sidx: int = -1
                if attr == "start":
                    sidx = 0
                elif attr == "stop":
                    sidx = 1
                elif attr == "step":
                    sidx = 2
                if sidx < 0:
                    unsup("slice attribute ." + attr)
                sv0: int = gen_expr(m, f, env, n.kids[0])
                sty: str = "int | None" if m.policy.dynamic_values else IR_INT
                return e_call_rt(m, f, "pa_slice_field", sty, [sv0, e_const_int(m, f, sidx)])
            # os.uname() field read: evaluate receiver for side effects, then fetch
            # the field from the global uname table as a fresh string (push_temp).
            if bt3 == "posix.uname_result":
                ufi: int = uname_field_idx(attr)
                if ufi < 0:
                    unsup("posix.uname_result has no attribute " + attr)
                gen_expr(m, f, env, n.kids[0])
                uidx: int = e_const_int(m, f, ufi)
                uv2: int = e_call_rt(m, f, "pa_os_uname_field", IR_STR, [uidx])
                rc_temp_push(m, f, uv2)
                return uv2
            # struct_time stores 9 ints; tm_* fields index by declaration order.
            if bt3 in ("sys.flags", "sys.float_info"):
                gen_expr(m, f, env, n.kids[0])
                return sys_record_get(m, f, bt3, attr)
            if bt3 == IR_STRUCT_TIME:
                tfi: int = struct_time_field_idx(attr)
                if tfi < 0:
                    unsup("'time.struct_time' object has no attribute '" + attr + "'")
                trec: int = gen_expr(m, f, env, n.kids[0])
                tidx: int = e_const_int(m, f, tfi)
                return e_index_get(m, f, trec, tidx, IR_INT)
            # stat_result stores 10 ints; st_* fields index by declaration order.
            if bt3 == IR_STAT_RESULT:
                sfi: int = stat_result_field_idx(attr)
                if sfi < 0:
                    unsup("'os.stat_result' object has no attribute '" + attr + "'")
                srec: int = gen_expr(m, f, env, n.kids[0])
                sidx: int = e_const_int(m, f, sfi)
                return e_index_get(m, f, srec, sidx, IR_INT)
            if ty_is_range_ty(bt3):
                rv3: int = gen_expr(m, f, env, n.kids[0])
                rfn3: str = "pa_range_first"
                if attr == "stop":
                    rfn3 = "pa_range_stop"
                elif attr == "step":
                    rfn3 = "pa_range_step"
                return e_call_rt(m, f, rfn3, IR_INT, [rv3])
            if is_exc_value_ty(m.imports, bt3):
                if attr == "args":
                    # ExcValueArgs returns a borrowed tuple (do not push onto temp stack).
                    rva: int = gen_expr(m, f, env, n.kids[0])
                    return e_call_rt(m, f, "pa_exc_value_args", "tuple[str, ...]", [rva])
                if attr in ("__cause__", "__context__", "__suppress_context__"):
                    rvc: int = gen_expr(m, f, env, n.kids[0])
                    if attr == "__context__":
                        return e_call_rt(m, f, "pa_exc_value_context", IR_EXC_OPT, [rvc])
                    if attr == "__suppress_context__":
                        return e_call_rt(m, f, "pa_exc_value_suppressed", IR_BOOL, [rvc])
                    return e_call_rt(m, f, "pa_exc_value_cause", IR_EXC_OPT, [rvc])
                unsup("exception attribute ." + attr)
            # type(e).__name__ retypes the TypeObj result as str.
            if bt3 == "type":
                if attr != "__name__":
                    unsup("type attribute ." + attr)
                rvt: int = gen_expr(m, f, env, n.kids[0])
                return e_mov(m, f, rvt, IR_STR)
            nci3: int = natcls_by_ty(natcls_strip_opt(bt3))
            if nci3 >= 0:
                return natcls_attr_gen(m, f, env, n, nci3, attr)
            # File object attribute read returns a borrowed str.
            if bt3 == IR_FILE:
                fv0: int = gen_expr(m, f, env, n.kids[0])
                if attr == "closed":
                    return e_call_rt(m, f, "pa_file_closed", IR_BOOL, [fv0])
                fsym: str = ""
                if attr == "name":
                    fsym = "pa_file_name"
                elif attr == "mode":
                    fsym = "pa_file_mode"
                elif attr == "encoding":
                    fsym = "pa_file_encoding"
                elif attr == "errors":
                    fsym = "pa_file_errors"
                else:
                    unsup("file attribute ." + attr)
                fs: int = e_call_rt(m, f, fsym, IR_STR, [fv0])
                rc_temp_push_borrowed(m, f, fs)
                return fs
            # Dynamic attr read: evaluate receiver, lookup constant name, push as unknown.
            if ty_union_domain(bt3) == 1:
                return gen_dynattr_unknown_get(m, f, env, n, attr)
            # Bound builtin container/str method: single-capture closure + forwarder.
            bb2: str = builtin_bound_fty(m.imports, bt3, attr)
            if bb2 != "":
                return bbm_value(m, f, env, n.kids[0], bt3, attr)
            ci3: int = cls_find(m.imports, bt3)
            if ci3 < 0:
                pci3: int = pymodcls_by_ty(m.imports, bt3)
                if pci3 >= 0:
                    if pymodcls_hook_row(m.imports, pci3, "__getattribute__") >= 0:
                        return pymodcls_hook_get(m, f, env, n, pci3, "__getattribute__")
                    prow: int = pymodcls_method_row(m.imports, pci3, attr)
                    if prow >= 0 and m.imports.methods[prow].kind == 3:
                        return pymodcls_prop_get(m, f, env, n, pci3, attr)
                    if pymodcls_field_ty(m.imports, pci3, attr) != "":
                        return pymodcls_field_get(m, f, env, n, pci3, attr)
                    if pymodcls_cattr_ty(m.imports, pci3, attr) != "":
                        gen_expr(m, f, env, n.kids[0])
                        return pymodcls_cattr_load(m, f, pci3, attr)
                    if pymodcls_hook_row(m.imports, pci3, "__getattr__") >= 0:
                        return pymodcls_hook_get(m, f, env, n, pci3, "__getattr__")
                    if m.imports.layouts[pci3].dynamic == 1:
                        # Dynamic-attr class: missing static field falls back to runtime dict (unknown).
                        return pymodcls_dyn_get(m, f, env, n, attr)
                    return pymodcls_field_get(m, f, env, n, pci3, attr)
                unsup("attribute on " + bt3)
            if cls_lk_find(m.imports.registry.items[ci3], "__getattribute__") >= 0:
                return gen_dynattr_class_get(m, f, env, n, ci3, attr)
            fi3: int = cls_field_find(m.imports.registry.items[ci3], attr)
            if fi3 < 0:
                if prop_getter_idx(m.imports.registry.items[ci3], attr) >= 0:
                    return call_prop_getter(m, f, env, n.kids[0], m.imports.registry.items[ci3], attr)
                # Instance reading a class attribute dispatches by runtime class id
                # (supports overrides and copy-on-write class attrs).
                if cls_cattr_owner(m.imports, m.imports.registry.items[ci3], attr) >= 0:
                    rcv3: int = gen_expr(m, f, env, n.kids[0])
                    return cls_cattr_load_dyn(m, f, m.imports.registry.items[ci3], attr, rcv3)
                if cls_lk_find(m.imports.registry.items[ci3], attr) >= 0:
                    return bound_method_value(m, f, env, n.kids[0], ci3, attr)
                hook_val: int = gen_dynattr_class_get(m, f, env, n, ci3, attr)
                if hook_val >= 0:
                    return hook_val
                return gen_attr_dyn_get(m, f, env, n, ci3, attr)
            base3: int = gen_expr(m, f, env, n.kids[0])
            ft: str = m.imports.registry.items[ci3].field_tys[fi3]
            value: int = e_field_get(m, f, base3, 8 * (1 + fi3), ft)
            # A scalar field is independent of its temporary receiver. Its
            # destructor runs before the enclosing expression consumes it.
            if m.policy.owned_temporaries and is_num_ty(ft) == 1 and own_kind_of(m.imports, ft) == 0:
                if fresh_take(f, base3) == 1:
                    rc_temp_take(m, f, base3)
                    rc_dec(m, f, base3)
            return value
        if h[0:8] == "UnaryOp(":
            op: str = head_args(h)
            ud: int = gen_dunder_unary(m, f, env, n, op)
            if ud >= 0:
                return ud
            if op == "+":
                # Unary +: result type follows typecheck (bool -> int); big is identity.
                otp: str = expr_type(m, env, n.kids[0])
                if otp == "big":
                    return gen_expr(m, f, env, n.kids[0])
                vp: int = gen_expr(m, f, env, n.kids[0])
                typ: str = expr_type(m, env, n)
                return builder_def(m, f, typ, rec_unary("un.pos", vp))
            if op == "-":
                ot0: str = expr_type(m, env, n.kids[0])
                if ot0 == "u64" and is_u64_const_leaf(n.kids[0]):
                    if round_signed_input(n, ot0):
                        return e_const_int(m, f, INT64_MIN_V)
                    vbu: int = e_const_big(m, f, big_norm_dec(const_inner(n.kids[0].head)))
                    rbu: int = e_call_rt(m, f, "pa_big_neg", "big", [vbu])
                    rc_temp_push(m, f, rbu)
                    return rbu
                if natcls_td_ty(ot0) == 1:
                    vt0: int = gen_expr(m, f, env, n.kids[0])
                    rt0: int = e_call_rt(m, f, "pa_timedelta_neg", "timedelta", [vt0])
                    rc_temp_push(m, f, rt0)
                    return rt0
                if ot0 == "complex":
                    vn: int = gen_expr(m, f, env, n.kids[0])
                    zn: int = e_call_rt(m, f, "pa_complex_neg", "complex", [vn])
                    rc_temp_push(m, f, zn)
                    return zn
                if ot0 == "big":
                    vb: int = gen_expr(m, f, env, n.kids[0])
                    rb: int = e_call_rt(m, f, "pa_big_neg", "big", [vb])
                    rc_temp_push(m, f, rb)
                    return rb
                v: int = gen_expr(m, f, env, n.kids[0])
                if ot0 == "unknown":
                    # Dynamic negation dispatches by runtime tag and pushes unknown.
                    ru: int = e_call_rt(m, f, "pa_any_neg", "unknown",
                                        [v, e_const_int(m, f, any_desc_of(m.imports, ot0))])
                    rc_temp_push_unknown(m, f, ru)
                    return ru
                if ot0 == IR_FLOAT:
                    return e_un_neg(m, f, v, IR_FLOAT)
                # Fixed-width -/~ preserves operand width, or uses expected width for
                # negated integer literals under an annotation or assignment target.
                uty: str = expr_type(m, env, n)
                if uty == IR_INT and ot0 == IR_INT and is_fixed_wide_ty(m.expect):
                    uty = m.expect
                return e_un_neg(m, f, v, uty)
            if op == "~":
                ot2: str = expr_type(m, env, n.kids[0])
                if ot2 == "big":
                    v2b: int = gen_expr(m, f, env, n.kids[0])
                    r2b: int = e_call_rt(m, f, "pa_big_not", "big", [v2b])
                    rc_temp_push(m, f, r2b)
                    return r2b
                v2: int = gen_expr(m, f, env, n.kids[0])
                if ot2 != IR_INT and ot2 != IR_BOOL and not is_fixed_wide_ty(ot2):
                    unsup("unary ~ on non-int")
                uty2: str = expr_type(m, env, n)
                if uty2 == IR_INT and ot2 == IR_INT and is_fixed_wide_ty(m.expect):
                    uty2 = m.expect
                return e_un_bitnot(m, f, v2, uty2)
            if op == "not":
                ot3: str = expr_type(m, env, n.kids[0])
                v3: int = gen_expr(m, f, env, n.kids[0])
                if ot3 == "big":
                    # Big truthiness lowers via pa_big_truth followed by un.not.
                    return e_un_not(m, f, truth_val(m, f, env, v3, ot3))
                # Optional truthiness lowers via pa_truth_unknown.
                if len(ot3) > 7 and ot3[len(ot3) - 7:len(ot3)] == " | None":
                    return e_un_not(m, f, truth_val(m, f, env, v3, ot3))
                # Unknown truthiness lowers via pa_truth_unknown followed by un.not.
                if ot3 in ("unknown", ""):
                    return e_un_not(m, f, truth_val(m, f, env, v3, ot3))
                if cls_find(m.imports, ot3) >= 0:
                    return e_un_not(m, f, class_bool_value(m, f, v3, ot3))
                if (ot3 != IR_INT and ot3 != IR_BOOL and ot3 != IR_FLOAT and ot3 != IR_STR and
                        ot3 != "bytes" and ty_is_list_ty(ot3) == 0 and
                        not ty_is_dict_ty(ot3) and not ty_is_set_ty(ot3) and
                        ty_is_tuple_ty(ot3) == 0):
                    unsup("unary not on " + ot3)
                return e_un_not(m, f, v3)
            unsup("unary op " + op)
        if h[0:7] == "BoolOp(":
            return gen_boolop(m, f, env, n)
        unsup("expr bin " + h)
    if k == "CMP":
        return gen_compare(m, f, env, n)
    if k == "CALL":
        # Lower as builtin exception constructor only when unshadowed.
        fk_e: list[Node] = grp(n, "func:")
        if len(fk_e) == 1 and is_name_expr(fk_e[0]):
            cn_e: str = head_args(fk_e[0].head)
            if (is_exc_name(cn_e) and fn_slot_find(f, cn_e) < 0 and
                    gfind(m, cn_e) < 0):
                return gen_exc_value(m, f, env, n, cn_e)
        return gen_call(m, f, env, n)
    if k == "SEQ" and n.head == "List":
        et: str = list_elem_ty(m, env, n)
        if len(n.kids) == 0:
            # Empty list literals stay list[unknown] unless m.expect specifies list[...].
            et = "unknown"
            if len(m.expect) > 5 and m.expect[0:5] == "list[" and m.expect[len(m.expect) - 1] == "]":
                et = m.expect[5:len(m.expect) - 1]
        elif len(m.expect) > 5 and m.expect[0:5] == "list[" and m.expect[len(m.expect) - 1] == "]":
            # Construct non-empty lists at target type only when element type includes
            # Optional (avoids boxing None before storing into list[int | None]);
            # numeric widening (list[int] -> list[float]) stays in promote logic.
            ew_l: str = m.expect[5:len(m.expect) - 1]
            if ew_l.find(" | None") >= 0:
                et = ew_l
        hs_l: bool = False
        ih: int = 0
        while ih < len(n.kids):
            if n.kids[ih].kind == "BIN" and n.kids[ih].head == "Starred":
                hs_l = True
            ih += 1
        if hs_l:
            return gen_star_list_lit(m, f, env, n, "list[" + et + "]")
        vals: list[int] = []
        fresh_vals: list[int] = []
        ex_l: str = m.expect
        i4: int = 0
        while i4 < len(n.kids):
            # Propagate element type et (not outer list[...]) to nested list literals;
            # leave non-list children with caller m.expect so comprehensions are unaffected.
            if n.kids[i4].kind == "SEQ" and n.kids[i4].head in ("List", "Tuple"):
                m.expect = et
            else:
                m.expect = ex_l
            ety4: str = expr_type(m, env, n.kids[i4])
            ev: int = gen_expr(m, f, env, n.kids[i4])
            if et == "unknown" and ety4 == IR_FLOAT:
                # Box float to unknown onto the temp stack (fresh; container takes ownership).
                ev = e_call_rt(m, f, "pa_any_from_f64", "unknown", [ev])
                rc_temp_push_unknown(m, f, ev)
                fresh_add(f, ev)
            else:
                ev = coerce(m, f, ev, ety4, et)
            if et == "unknown":
                # Mixed literal becomes list[unknown] (kind 2). Take fresh elements after
                # construction; retain non-fresh elements by static type (heap rc_inc,
                # unknown rc_inc_unknown, scalar no-op).
                if fresh_take(f, ev) == 1:
                    fresh_vals.append(ev)
                elif is_heap(m.imports, ety4):
                    rc_inc(m, f, ev)
                elif ety4 == "unknown":
                    rc_inc_unknown(m, f, ev)
            elif is_heap(m.imports, et):
                # Take fresh elements via rc_temp_take without shifting rc_pushes so the
                # statement watermark remains intact.
                if fresh_take(f, ev) == 1:
                    fresh_vals.append(ev)
                else:
                    rc_inc(m, f, ev)
            vals.append(ev)
            i4 += 1
        m.expect = ex_l
        v: int = e_list_new(m, f, vals, "list[" + et + "]")
        rc_temp_push(m, f, v)
        i4 = 0
        while i4 < len(fresh_vals):
            rc_temp_take(m, f, fresh_vals[i4])
            i4 += 1
        return v
    if k == "SEQ" and n.head == "Tuple":
        if len(n.kids) == 0:
            tt_e: str = expr_type(m, env, n)
            tv_e: int = e_tuple_new(m, f, [], tt_e)
            rc_temp_push(m, f, tv_e)
            return tv_e
        tt: str = expr_type(m, env, n)
        ets3: list[str] = m.semantic.types.tuple_elements(tt)
        # Container ownership kind: 0 all-scalar, 1 all-heap, 2 unknown/mixed,
        # 3 empty hole (treated as 2 when non-empty). When kind != 0, non-fresh
        # unknown elements must also be retained (rc_inc_unknown) to avoid
        # double-freeing borrowed boxed values during container destruction.
        tk: int = tuple_elem_kind(m.imports, ets3)
        if tk == 3:
            tk = 2
        tvals: list[int] = []
        tfresh: list[int] = []
        i6: int = 0
        while i6 < len(n.kids):
            ety6: str = expr_type(m, env, n.kids[i6])
            ev6: int = gen_expr(m, f, env, n.kids[i6])
            ev6 = coerce(m, f, ev6, ety6, ets3[i6])
            if tk != 0:
                if fresh_take(f, ev6) == 1:
                    tfresh.append(ev6)
                elif is_heap(m.imports, ets3[i6]) == 1:
                    rc_inc(m, f, ev6)
                elif ets3[i6] == "unknown" or ty_union_domain(ets3[i6]) == 1:
                    rc_inc_unknown(m, f, ev6)
            tvals.append(ev6)
            i6 += 1
        tv: int = e_tuple_new(m, f, tvals, tt)
        rc_temp_push(m, f, tv)
        i6 = 0
        while i6 < len(tfresh):
            rc_temp_take(m, f, tfresh[i6])
            i6 += 1
        return tv
    if k == "SEQ" and n.head == "JoinedStr":
        if n.params == "template":
            return gen_template(m, f, env, n)
        return gen_joined(m, f, env, n)
    if k == "SEQ" and n.head == "Set":
        return gen_set_literal(m, f, env, n)
    if k == "LABELED" and n.head == "IfExp":
        return gen_ifexp(m, f, env, n)
    if k == "LABELED" and n.head == "Dict":
        return gen_dict_literal(m, f, env, n, "")
    unsup("expression kind " + k)
    return 0
