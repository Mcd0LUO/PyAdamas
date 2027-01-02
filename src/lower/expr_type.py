# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def expr_type(m: IrMod, env: Env, n: Node) -> str:
    k: str = n.kind
    if k == "AUG_VALUE":
        return n.head
    if k == "LABELED" and n.head == "Call" and desugar_call_ok(n):
        k = "CALL"  # Synthetic genexpr calls share CALL shape.
    if k == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm in ("True", "False"):
                return IR_BOOL
            # Class-body evaluation namespace precedes locals and globals.
            cbi: int = cb_val_find(m, nm)
            if cbi >= 0:
                return m.cb_tys[cbi]
            cst: str = comp_slot_ty_find(m, nm)
            if cst != "":
                return cst
            # Class names in value position have type type[C] unless shadowed by a local
            # with a different type.
            if cls_find(m.imports, nm) >= 0:
                vi0: int = env.find(nm)
                if vi0 < 0 or env.tys[vi0] == nm:
                    return "type[" + nm + "]"
            vi: int = env.find(nm)
            if vi >= 0:
                return env.tys[vi]
            cai: int = cb_attr_find(m, nm)
            if cai >= 0:
                return m.cb_attr_tys[cai]
            gi: int = gfind(m, nm)
            if gi >= 0:
                return m.globals_t[gi]
            if cabi_is_alias(m, nm):
                # cimport aliases are receiver-only modules (type cmod; rejected in value position).
                return "cmod"
            return unresolved_name_ty(m, env, nm)
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner in ("True", "False"):
                return IR_BOOL
            if inner == "None":
                return IR_NONE
            if node_has_label(n, "float"):
                return IR_FLOAT
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                return IR_STR
            if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
                return "bytes"
            if inner.startswith("big "):
                return "big"
            if len(inner) > 3 and inner.endswith("u64"):
                return "u64"
            if node_has_label(n, "complex"):
                return "complex"
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                unsup("float constant")
            return IR_INT
        unsup("expr leaf " + h)
    if k == "BIN":
        h = n.head
        if h == "Go":
            return "vthread"
        if h == "NamedExpr":
            return expr_type(m, env, n.kids[1])
        if h == "Await":
            return await_result_ty(expr_type(m, env, n.kids[0]))
        # yield expression send value is always typed unknown in this subset.
        if h == "Yield" or h == "YieldFrom":
            return "unknown"
        if h[0:6] == "BinOp(":
            op: str = head_args(h)
            lt: str = expr_type(m, env, n.kids[0])
            rt: str = expr_type(m, env, n.kids[1])
            return binary_type(m.imports, op, lt, rt)
        if h == "Subscript":
            if is_name_expr(n.kids[0]):
                bn_al: str = head_args(n.kids[0].head)
                if bn_al in ("list", "dict", "tuple", "set") and env.find(bn_al) < 0 and gfind(m, bn_al) < 0:
                    return IR_STR
            if (len(n.kids) >= 1 and n.kids[0].kind == "SEQ" and
                    n.kids[0].head == "List" and len(n.kids[0].kids) == 0 and
                    not is_slice_node(n.kids[1])):
                # Empty list literals start as list[unknown].
                return "unknown"
            bt: str = ty_opt_strip(expr_type(m, env, n.kids[0]))
            if bt == "unknown": return "unknown"
            if is_slice_node(n.kids[1]):
                # Instance slicing delegates to __getitem__ and uses its return type.
                if ty_is_cls(m.imports, bt) or pymodcls_is_ty(m.imports, bt):
                    if iter_m_total(m.imports, bt, "__getitem__", 1):
                        rt_s: str = iter_m_ret(m.imports, bt, "__getitem__")
                        if rt_s != "":
                            return rt_s
                    lci_s: int = cls_find(m.imports, bt)
                    if lci_s >= 0 and lk_dunder_total(m.imports.registry.items[lci_s], "__getitem__", 1):
                        rt_s = lk_ret_of(m.imports.registry.items[lci_s], "__getitem__")
                        if rt_s != "":
                            return rt_s
                sliced: str = m.semantic.types.subscript_result(bt, True)
                if sliced != "":
                    return sliced
                if bt == IR_STRUCT_TIME:
                    return "tuple[int, ...]"
                return nonlist_slice_ty(m.imports, bt)
            # time.struct_time is represented as a 9-int list.
            if bt == IR_STRUCT_TIME:
                return IR_INT
            if bt in ("buffer[float]", "buffer[f32]"):
                return IR_FLOAT
            if bt in ("buffer[int]", "buffer[i32]"):
                return IR_INT
            pe0: str = ty_ptr_inner(bt)
            if pe0 != "":
                # ptr[Struct] subscripts return a pointer to element i; f32 normalizes to float.
                if struct_find(m.semantic.c_imports, pe0) >= 0:
                    return "ptr[" + pe0 + "]"
                if pe0 in ("f32", "float32"):
                    return IR_FLOAT
                return pe0
            if ty_is_range_ty(bt) or bt == "bytes":
                return IR_INT
            if bt == "collections.deque":
                return "unknown"
            if bt == IR_STR:
                it0: str = expr_type(m, env, n.kids[1])
                if it0 != IR_INT and it0 != IR_BOOL and not (m.policy.dynamic_values and it0 == "unknown"):
                    unsup("str index type " + it0)
                return m.semantic.types.subscript_result(bt, False)
            if ty_is_tuple_ty(bt) == 1:
                idxn: Node = n.kids[1]
                if idxn.kind != "LEAF" or not idxn.head.startswith("Constant("):
                    return m.semantic.types.tuple_variadic_element(bt)
                iv: int = int(const_inner(idxn.head))
                if iv < 0:
                    return m.semantic.types.tuple_variadic_element(bt)
                return m.semantic.types.tuple_element(bt, iv)
            if ty_is_cls(m.imports, bt) or pymodcls_is_ty(m.imports, bt):
                if iter_m_total(m.imports, bt, "__getitem__", 1):
                    rt0: str = iter_m_ret(m.imports, bt, "__getitem__")
                    if rt0 == "":
                        unsup("subscript base type " + bt)
                    return rt0
                lci0: int = cls_find(m.imports, bt)
                if lci0 >= 0 and lk_dunder_total(m.imports.registry.items[lci0], "__getitem__", 1):
                    rt0 = lk_ret_of(m.imports.registry.items[lci0], "__getitem__")
                    if rt0 == "":
                        unsup("subscript base type " + bt)
                    return rt0
                unsup("subscript base type " + bt)
            if m.semantic.types.dict_key(bt) != "":
                return m.semantic.types.subscript_result(bt, False)
            it: str = expr_type(m, env, n.kids[1])
            # bool is an int subtype for indexing.
            if (it != IR_INT and it != IR_BOOL and not is_fixed_wide_ty(it) and
                    not (m.policy.dynamic_values and it == "unknown")):
                if n.line > 0:
                    m.cur_line = n.line
                unsup("subscript index type " + it)
            et: str = container_elem_ty_unk(m.imports, bt)
            if et == "":
                unsup("subscript base type " + bt)
            return et
        if h[0:11] == "Attribute(.":
            attr: str = h[11:len(h) - 1]
            ci_c: int = cabi_member(m, n, env, 0)
            if ci_c >= 0:
                return cabi_member_ty(m.semantic.c_imports.rows[ci_c])
            if attr == "__name__" and class_val_ty(m, env, n.kids[0]) != "":
                return IR_STR
            mv: PyMemberRef = mod_resolve_attr(m.imports, n)
            if mv.kind == 1:
                if mod_const_row(m.options, mv.mod, mv.member) == "":
                    unsup("import " + mv.mod + " member " +
                          mv.member + " must be called (function value not modeled)")
                return mod_const_ty(m.options, mv.mod, mv.member)
            if mv.kind == 2:
                unsup("import " + mv.mod + " member " + mv.member +
                      " (module member table not modeled)")
            pv: PyMemberRef = pymod_attr_resolve(m.imports, n)
            if pv.kind == 1:
                return pymod_member_ty_text(m.imports, pv.mod, pv.member)
            if pv.kind == 2:
                return pymod_member_ty_text(m.imports, pv.mod, pv.member)
            if pv.kind == 3:
                unsup("import " + pv.mod + " member " + pv.member +
                      " (module member table not modeled)")
            if pv.kind == 4:
                pci4v: int = pymodcls_of_attr(m.imports, pv.mod, pv.member)
                if pci4v >= 0:
                    return "type[" + m.imports.layouts[pci4v].ty + "]"
                return "type[" + pymodcls_type(pv.mod, pv.member) + "]"
            if is_sys_mod(n.kids[0]):
                if attr == "argv":
                    return "list[str]"
                if attr == "executable":
                    return IR_STR
                if attr in ("flags", "float_info"):
                    return "sys." + attr
                if attr == "version_info":
                    return "tuple[int, int, int, str, int]"
                if attr in ("stdout", "stderr", "stdin"):
                    return IR_FILE
                unsup("sys." + attr)
            if is_os_mod(n.kids[0]) and attr == "environ":
                return "dict[str, str]"
            if is_time_mod(n.kids[0]):
                unsup("time." + attr)
            # Resolve class-name receiver C.x without evaluating C as an instance.
            rc0: Node = n.kids[0]
            if is_name_expr(rc0):
                cn0: str = head_args(rc0.head)
                cci0: int = cls_find(m.imports, cn0)
                if cci0 >= 0:
                    mi0x: int = cls_lk_find(m.imports.registry.items[cci0], attr)
                    if mi0x >= 0 and m.imports.registry.items[cci0].lk_kinds[mi0x] == 1:
                        own0: Cls = m.imports.registry.items[m.imports.registry.items[cci0].lk_owner[mi0x]]
                        j0x: int = m.imports.registry.items[cci0].lk_own[mi0x]
                        return ty_func(method_bound_ptys(own0, j0x,
                                       m.imports.registry.items[cci0].lk_ptys[mi0x], 0),
                                       m.imports.registry.items[cci0].lk_rets[mi0x])
                    if mi0x >= 0 and m.imports.registry.items[cci0].lk_kinds[mi0x] == 2:
                        return classmethod_value_ty(m.imports, m.imports.registry.items[cci0], mi0x)
                    if cls_cattr_owner(m.imports, m.imports.registry.items[cci0], attr) < 0:
                        unsup("attribute ." + attr + " is not a field")
                    return cls_cattr_ty(m.imports, m.imports.registry.items[cci0], attr)
            bt2: str = ty_opt_strip(expr_type(m, env, n.kids[0]))
            sb2: str = struct_base_ty(m.semantic.c_imports, bt2)
            if sb2 != "":
                return struct_field_ty(m.semantic.c_imports, sb2, attr)
            if bt2 in ("tstring.template", "tstring.interpolation"):
                return template_member(bt2, attr)[1]
            if bt2 == "complex" and (attr in ("real", "imag")):
                return IR_FLOAT
            if bt2 == "posix.uname_result":
                if uname_field_idx(attr) < 0:
                    unsup("posix.uname_result has no attribute " + attr)
                return IR_STR
            if bt2 in ("sys.flags", "sys.float_info"):
                return sys_record_ty(bt2, attr)
            if bt2 == IR_STRUCT_TIME:
                if struct_time_field_idx(attr) < 0:
                    unsup("'time.struct_time' object has no attribute '" + attr + "'")
                return IR_INT
            if bt2 == IR_STAT_RESULT:
                if stat_result_field_idx(attr) < 0:
                    unsup("'os.stat_result' object has no attribute '" + attr + "'")
                return IR_INT
            if bt2 == "slice":
                if attr in ("start", "stop", "step"):
                    return "int | None" if m.policy.dynamic_values else IR_INT
                unsup("slice attribute ." + attr)
            if ty_is_range_ty(bt2):
                return range_attr_ty(attr)
            nat_attr: str = natcls_attr_ty(bt2, attr)
            if nat_attr != "":
                return nat_attr
            if is_exc_value_ty(m.imports, bt2):
                if attr == "args":
                    return "tuple[str, ...]"
                if attr in ("__cause__", "__context__"):
                    return IR_EXC_OPT
                if attr == "__suppress_context__":
                    return IR_BOOL
                unsup("exception attribute ." + attr)
            if bt2 == "type":
                if attr == "__name__":
                    return IR_STR
                unsup("type attribute ." + attr)
            if bt2 == IR_FILE:
                if attr == "closed":
                    return IR_BOOL
                if (attr == "name" or attr == "mode" or attr == "encoding" or
                        attr == "errors"):
                    return IR_STR
                unsup("file attribute ." + attr)
            if ty_union_domain(bt2) == 1:
                return "unknown"
            bb1: str = builtin_bound_fty(m.imports, bt2, attr)
            if bb1 != "":
                return bb1
            ci2: int = cls_find(m.imports, bt2)
            if ci2 < 0:
                if bt2.startswith("type["):
                    cci2: int = cls_find(m.imports, bt2[5:len(bt2) - 1])
                    if cci2 >= 0 and cls_cattr_owner(m.imports, m.imports.registry.items[cci2], attr) >= 0:
                        return cls_cattr_ty(m.imports, m.imports.registry.items[cci2], attr)
                    pci2c: int = pymodcls_by_ty(m.imports, bt2[5:len(bt2) - 1])
                    if pci2c >= 0:
                        cat: str = pymodcls_cattr_ty(m.imports, pci2c, attr)
                        if cat != "":
                            return cat
                # Property getters dispatch via vcall; annotated fields use object layout.
                pci2: int = pymodcls_by_ty(m.imports, bt2)
                if pci2 >= 0:
                    return pymodcls_attr_ty(m.imports, pci2, attr)
                unsup("attribute on " + bt2)
            if cls_lk_find(m.imports.registry.items[ci2], "__getattribute__") >= 0:
                override: str = cls_lk_ret(m.imports.registry.items[ci2], "__getattribute__")
                return override if override != "" else "unknown"
            fi2: int = cls_field_find(m.imports.registry.items[ci2], attr)
            if fi2 < 0:
                pg2: int = prop_getter_idx(m.imports.registry.items[ci2], attr)
                if pg2 >= 0:
                    po2: int = m.imports.registry.items[ci2].prop_getter_owners.get(attr, ci2)
                    return m.imports.registry.items[po2].method_rets[pg2]
                if cls_cattr_owner(m.imports, m.imports.registry.items[ci2], attr) >= 0:
                    return cls_cattr_ty(m.imports, m.imports.registry.items[ci2], attr)
                if cls_lk_find(m.imports.registry.items[ci2], attr) >= 0:
                    return bound_value_type(m.imports, m.imports.registry.items[ci2], attr)
                hook: str = cls_lk_ret(m.imports.registry.items[ci2], "__getattr__")
                return hook if hook != "" else "unknown"
            return m.imports.registry.items[ci2].field_tys[fi2]
        if h[0:8] == "UnaryOp(":
            op = head_args(h)
            ot: str = expr_type(m, env, n.kids[0])
            if is_num_ty(ot) == 0:
                ur: str = dunder_unary_ret(m.imports, dunder_unary_name(op), ot)
                if ur != "":
                    return ur
            if op == "+":
                if ot == IR_BOOL:
                    return IR_INT
                return ot
            if op == "-":
                if ot == "u64" and is_u64_const_leaf(n.kids[0]):
                    if round_signed_input(n, ot):
                        return IR_INT
                    return "big"
                if natcls_td_ty(ot) == 1:
                    return "timedelta"
                if ot == "complex":
                    return ot
                if ot == "big":
                    return "big"
                if ot == IR_FLOAT:
                    return IR_FLOAT
                if is_fixed_wide_ty(ot):
                    return ot
                # Unary minus on unknown dispatches int vs boxed float at runtime.
                if ot == "unknown":
                    return "unknown"
                if ot != IR_INT and ot != IR_BOOL:
                    unsup("unary - on non-int")
                return IR_INT
            if op == "not":
                return IR_BOOL
            if op == "~":
                if ot == "big":
                    return "big"
                if is_fixed_wide_ty(ot):
                    return ot
                if ot == "unknown":
                    return ot
                if ot != IR_INT and ot != IR_BOOL:
                    unsup("unary ~ on non-int")
                return IR_INT
            unsup("unary op " + op)
        if h[0:7] == "BoolOp(":
            # BoolOp joins operand types: big with another domain or mixed float/int yields
            # unknown; other pairs join normally.
            t0: str = expr_type(m, env, n.kids[0])
            joined: str = t0
            has_big: bool = False
            has_other: bool = False
            has_float: bool = False
            has_int: bool = False
            if t0 == "big":
                has_big = True
            else:
                has_other = True
            if t0 == IR_FLOAT:
                has_float = True
            if t0 == IR_INT or t0 == IR_BOOL:
                has_int = True
            i: int = 1
            while i < len(n.kids):
                ti: str = expr_type(m, env, n.kids[i])
                if ti == "big":
                    has_big = True
                else:
                    has_other = True
                if ti == IR_FLOAT:
                    has_float = True
                if ti == IR_INT or ti == IR_BOOL:
                    has_int = True
                joined = boolop_join_ty(m.imports, joined, ti)
                i += 1
            if has_big and has_other:
                return "unknown"
            if has_float and has_int:
                return "unknown"
            return joined
        unsup("expr bin " + h)
    if k == "CMP":
        if len(n.labels) < 1 or len(n.kids) != len(n.labels) + 1:
            unsup("malformed comparison")
        return IR_BOOL
    if k == "CALL":
        fk: list[Node] = grp(n, "func:")
        if len(fk) != 1:
            unsup("call func shape")
        fn0: Node = fk[0]
        if is_name_expr(fn0):
            cbn0: str = head_args(fn0.head)
            if cbn0 == "sizeof" and struct_builtin_free(m, env, cbn0):
                return IR_INT
            if cbn0 == "offsetof" and struct_builtin_free(m, env, cbn0):
                return IR_INT
            if cbn0 == "addr" and struct_builtin_free(m, env, cbn0):
                argsa: list[Node] = maybe_grp(n, "args:")
                if len(argsa) != 1:
                    return "unknown"
                af_t: str = struct_field_addr_target(m, env, argsa[0])
                if af_t != "":
                    return af_t
                ta: str = expr_type(m, env, argsa[0])
                ct_a: str = ptr_addr_container_ty(ta)
                if ct_a != "":
                    return ct_a
                sba: str = struct_base_ty(m.semantic.c_imports, ta)
                if sba != "":
                    return "ptr[" + sba + "]"
                if ptr_scalar_addr_ty(ta) and is_name_expr(argsa[0]):
                    return "ptr[" + ta + "]"
                return ta
            if cbn0 == "cast" and struct_builtin_free(m, env, cbn0):
                cpt0: str = cast_ptr_result_ty(m, env, n)
                if cpt0 != "":
                    return cpt0
            if struct_find(m.semantic.c_imports, cbn0) >= 0:
                return cbn0
        if is_attribute_expr(fn0):
            sattr0: str = c_struct_attr_name(m, fn0)
            if sattr0 != "" and struct_find(m.semantic.c_imports, sattr0) >= 0:
                return sattr0
            sm_ret: str = struct_method_ret_ty(m, env, fn0)
            if sm_ret != "":
                return sm_ret
            attr0: str = method_attr_name(fn0)
            pcc0: int = pymodcls_expr_class(m.imports, fn0.kids[0])
            if pcc0 >= 0:
                prow0: int = pymodcls_method_owner(m.imports, pcc0, attr0)
                if prow0 < 0:
                    unsup("module class " + m.imports.layouts[pcc0].name + " has no method " + attr0)
                if m.imports.methods[prow0].signature.ret == "":
                    unsup("module class " + m.imports.layouts[pcc0].name + "." + attr0 +
                          " return type not annotated (inference not modeled)")
                if m.imports.methods[prow0].kind == 1 or m.imports.methods[prow0].kind == 2:
                    return m.imports.methods[prow0].signature.ret
                unsup("module class " + m.imports.layouts[pcc0].name + "." + attr0 +
                      " instance method on class receiver not modeled")
            cf_c: int = cabi_member(m, fn0, env, 1)
            if cf_c >= 0:
                return cabi_ret_ty(m.semantic.c_imports.rows[cf_c])
            # Special-case itertools.chain.from_iterable before resolving intermediate attribute.
            if it_is_fromiter(m.imports, fn0):
                return it_fromiter_ret(m, env, n)
            if is_super_receiver(fn0.kids[0]):
                rt0: str = super_method_ret_ty_cls(m, env.receiver_type,
                                                   fn0.head[11:len(fn0.head) - 1])
                if rt0 == "":
                    unsup("super() method return type not modeled")
                return rt0
            asyrt: str = asyncio_attr_ret(m, env, n)
            if asyrt != "":
                return asyrt
            nck2: str = natcls_callee_ret(m, env, n, fn0)
            if nck2 != "":
                return nck2

            tcall: str = type_attr_call_ty(m, env, fn0, n)
            if tcall != "":
                return tcall
            member_target: MemberCallTarget = resolve_call_member(m.imports, fn0)
            if member_target.error != "":
                unsup(member_target.error)
            mv: PyMemberRef = member_target.ref
            if member_target.native:
                if mv.mod == "json":
                    return json_ret(m, env, n, mv.member)
                rty: str = mod_fn_ret_ty(mv.mod, mv.member)
                if rty == "":
                    if mv.mod == "os.path" and mv.member == "join":
                        return IR_STR
                    srty: str = mod_special_ret_ty(m, env, n, mv.mod, mv.member)
                    if srty != "": return srty
                    unsup("import " + mv.mod + " member " +
                          mv.member + " is not callable")
                return rty
            if mv.kind == 1:
                ret_copy: str = pymod_ret_ty_text(m.imports, mv.mod, mv.member)
                return pymod_special_result(m, env, n, mv.mod, mv.member, ret_copy)
            if mv.kind == 4:
                pci4: int = pymodcls_of_attr(m.imports, mv.mod, mv.member)
                if pci4 >= 0:
                    return m.imports.layouts[pci4].ty
                return pymodcls_type(mv.mod, mv.member)
            if mv.kind == 5:
                if mv.mod == "functools":
                    return ft_call_ret(m, env, n, mv.member)
                return it_call_ret(m, env, n, mv.member)
            attr0: str = method_attr_name(fn0)
            if is_sys_mod(fn0.kids[0]):
                if attr0 == "exit":
                    return IR_NONE
                unsup("sys." + attr0 + "()")
            if is_time_mod(fn0.kids[0]):
                if attr0 == "perf_counter":
                    return IR_FLOAT
                unsup("time." + attr0 + "()")
            bty0: str = ty_opt_strip(expr_type(m, env, fn0.kids[0]))
            if bty0 == "dylib":
                return lazy_result(m, env, n)
            if bty0 == "complex" and attr0 == "conjugate":
                return "complex"
            if bty0[0:5] == "chan[":
                if attr0 == "send":
                    return IR_NONE
                if attr0 == "recv":
                    return bty0[5:len(bty0) - 1]
                unsup("channel method " + attr0)
            if bty0[0:5] == "type[" and len(bty0) > 6 and bty0[len(bty0) - 1] == "]":
                bty0 = bty0[5:len(bty0) - 1]
            if bty0 == IR_FILE:
                if attr0 == "write":
                    return IR_INT
                if attr0 in ("read", "readline"):
                    return IR_STR
                if attr0 == "readlines":
                    return "list[str]"
                if attr0 in ("close", "flush"):
                    return IR_NONE
                # Keep file method return types aligned with gen_file_misc.
                if (attr0 == "tell" or attr0 == "fileno" or attr0 == "seek" or
                        attr0 == "truncate"):
                    return IR_INT
                if (attr0 == "isatty" or attr0 == "readable" or attr0 == "writable" or
                        attr0 == "seekable"):
                    return IR_BOOL
                if attr0 == "writelines":
                    return IR_NONE
                unsup("file method ." + attr0)
            codec_kind: int = codec_method_kind(bty0, attr0)
            if codec_kind >= 0:
                codec_shape: CodecPlan = codec_plan(n, codec_kind)
                return codec_shape.result
            if bty0 == "bytes":
                return bytes_method_ret_ty(attr0)
            if m.semantic.types.dict_key(bty0) != "" and attr0 == "get":
                return dict_get_ty(m, env, n, bty0)
            if attr0 == "pop" and ty_is_dict_ty(bty0):
                if dict_mixed_default(m, env, maybe_grp(n, "args:"), m.semantic.types.dict_value(bty0)):
                    return "unknown"
            if ty_is_set_ty(bty0) and (attr0 == "union" or attr0 == "intersection" or
                    attr0 == "difference" or attr0 == "symmetric_difference"):
                sd1: list[Node] = maybe_grp(n, "args:")
                if len(sd1) != 1:
                    unsup("set method " + attr0 + " argument count")
                return set_expr_join_ty(m.imports, bty0, expr_type(m, env, sd1[0]))
            ci0: int = cls_find(m.imports, bty0)
            if ci0 >= 0:
                mi0: int = cls_lk_find(m.imports.registry.items[ci0], attr0)
                if mi0 < 0:
                    hook_ty: str = callable_member_sig(m.imports.registry.items[ci0], attr0)
                    if hook_ty != "":
                        return indirect_ret_type(hook_ty)
                    unsup("class method ." + attr0)
                return m.imports.registry.items[ci0].lk_rets[mi0]
            pci0: int = pymodcls_by_ty(m.imports, bty0)
            if pci0 >= 0:
                prt: str = pymodcls_method_ret(m.imports, pci0, attr0)
                if prt == "":
                    unsup("module class " + bty0 + "." + attr0 +
                          " return type not annotated (inference not modeled)")
                return prt
            nret_m: str = natcls_meth_ret_ty_call(m, env, n, bty0, attr0)
            if nret_m != "":
                return nret_m
            if generator_elem_ty(bty0) != "":
                if attr0 == "close" and m.policy.generator_protocol:
                    return "unknown"
                return gen_method_ret_ty2(attr0, bty0)
            return method_ret_ty(m, env, attr0, bty0)
        if fn0.kind == "BIN" and fn0.head == "Subscript" and len(fn0.kids) == 2:
            if is_name_expr(fn0.kids[0]):
                gcn0: str = head_args(fn0.kids[0].head)
                if cls_find(m.imports, gcn0) >= 0:
                    return gcn0
        if is_name_expr(fn0):
            cnm: str = head_args(fn0.head)
            ctor: ConstructorTarget = constructor_target(m.imports, cnm, class_val_ty(m, env, fn0))
            if ctor.kind != "":
                return ctor.result
            native_call: PyMemberRef = mod_resolve_call_name(m.imports, cnm)
            if native_call.kind == 1:
                nrt: str = mod_res_call_ret(m, env, n, native_call.mod, native_call.member)
                if nrt == "":
                    if native_call.mod == "os.path" and native_call.member == "join":
                        return IR_STR
                    unsup("import " + native_call.mod + " member " +
                          native_call.member + " is not callable")
                return nrt
            nimp: str = natcls_imp_call_ty(m, env, n, cnm)
            if nimp != "":
                return nimp
            itr0: str = it_imp_call_ret(m, env, n, cnm)
            if itr0 != "":
                return itr0
            ftr0: str = ft_imp_call_ret(m, env, n, cnm)
            if ftr0 != "":
                return ftr0
            frt_i: PySymbolBinding = pymod_from_row(m.imports, cnm)
            if frt_i.kind > 0:
                frt: str = pymod_from_ret(m.imports, frt_i)
                if frt == "":
                    unsup("from-import " + cnm + " is not callable")
                return frt
            resolved_fi: int = resolve_call_name(m.semantic, env, cnm)
            if resolved_fi >= 0:
                return shadowed_call_ret_ty(m, env, n, fn0, cnm, resolved_fi)
            if cnm == "issubclass":
                return IR_BOOL
            if cnm == "range" and value_func_ty(m, env, cnm) == "":
                return range_call_ty(m, env, n)
            if cnm == "type":
                # type(x) returns 'type'; lowering dispatches runtime exc name vs const type name.
                tb0: list[Node] = maybe_grp(n, "args:")
                if len(tb0) != 1:
                    unsup("type argument count")
                return "type"
            if cnm == "slice":
                tb1: list[Node] = maybe_grp(n, "args:")
                if len(tb1) < 1 or len(tb1) > 3:
                    unsup("slice argument count")
                return "slice"
            if cnm in ("make_chan", "join", "sleep"):
                if env.find(cnm) < 0 and gfind(m, cnm) < 0 and fn_find(m, cnm) <= 0:
                    if cnm == "make_chan":
                        return vt_chan_ty(n)
                    return IR_NONE
            if cnm == "print":
                return IR_NONE
            if cnm == "complex":
                return "complex"
            if cnm == "buffer":
                return "buffer[float]"
            if cnm == "buffer_f32":
                return "buffer[f32]"
            if cnm == "buffer_i32":
                return "buffer[i32]"
            if cnm in ("len", "len_bytes"):
                return IR_INT
            if cnm == "int":
                ib0: list[Node] = maybe_grp(n, "args:")
                if len(ib0) == 1 and expr_type(m, env, ib0[0]) == "big":
                    return "big"
                return IR_INT
            if cnm == "float":
                return IR_FLOAT
            if cnm == "bool":
                return IR_BOOL
            if cnm == "cast_u64":
                return "u64"
            # cast_i64 is the signed counterpart of cast_u64; IR type is always int.
            if cnm == "cast_i64":
                return IR_INT
            if cnm == "bytes":
                constructor_plan: CodecPlan = codec_plan(n, 2)
                return constructor_plan.result
            if cnm in ("pow", "abs", "round"):
                numeric: NumericCallPlan = numeric_call_plan(m, env, n, cnm)
                if numeric.result == "":
                    unsup("round on non-float")
                return numeric.result
            if cnm == "str":
                return IR_STR
            if cnm == "sum":
                return sum_builtin_ret_ty(m, env, n)
            if cnm == "sorted":
                sd0: list[Node] = maybe_grp(n, "args:")
                if len(sd0) != 1:
                    unsup("sorted argument count")
                std0: str = sorted_input_ty(m, env, sd0[0])
                if std0 == "unknown":
                    return "list[unknown]"
                if std0 == "bytes" or ty_is_range_ty(std0):
                    return "list[int]"
                if std0 == IR_STR:
                    return "list[str]"
                gsd0: str = generator_elem_ty(std0)
                if gsd0 != "":
                    return "list[" + gsd0 + "]"
                if ty_is_list_ty(std0) == 0:
                    return sk_sort_seq_ret(m.imports, std0)
                if sorted_kind_ty(m.imports, std0) < 0:
                    unsup("sorted on " + std0)
                return std0
            if cnm == "repr":
                return IR_STR
            if cnm == "format":
                return IR_STR
            if cnm == "ord":
                return IR_INT
            if cnm == "chr":
                return IR_STR
            if cnm == "open":
                return IR_FILE
            if cnm == "list":
                lb0: list[Node] = maybe_grp(n, "args:")
                if not lb0:
                    return "list[unknown]"
                if len(lb0) != 1:
                    unsup("list argument count")
                lt0: str = expr_type(m, env, lb0[0])
                if ty_is_tuple_ty(lt0) == 1:
                    return "list[" + tuple_iter_elem_ty(m.imports, lt0) + "]"
                if lt0 == IR_STR:
                    return "list[str]"
                if ty_is_list_ty(lt0) == 1:
                    return lt0
                if ty_is_range_ty(lt0):
                    return "list[int]"
                if lt0 == "bytes":
                    return "list[int]"
                if ty_is_set_ty(lt0): return set_to_list_ty(m.imports, lt0)
                if lt0 == "unknown":
                    return "list[unknown]"
                if lt0 == "collections.deque":
                # list(deque) is typed list[unknown] even though the IR vreg uses list[int].
                    return "list[unknown]"
                uct0: str = user_iter_list_ty(m.imports, lt0)
                if uct0 != "":
                    return uct0
                # Classic __iter__/__next__ is typed separately from the shared generator branch.
                cct0: str = classic_iter_elem_ty(m.imports, lt0)
                if cct0 != "":
                    return cct0
                if generator_elem_ty(lt0) != "": return "list[" + generator_elem_ty(lt0) + "]"
                eci_t: int = enum_cls_of_ty(m.imports, lt0)
                if eci_t >= 0:
                    return "list[" + m.imports.registry.items[eci_t].name + "]"
                eci_tm: int = pymodcls_enum_of_class_ty(m.imports, lt0)
                if eci_tm >= 0:
                    return "list[" + m.imports.layouts[eci_tm].ty + "]"
                unsup("list(" + lt0 + ")")
            if cnm == "dict":
                return builtin_dict_ty(m, env, n)
            if cnm in ("isinstance", "callable"):
                return IR_BOOL
            if cnm == "dir":
                return "list[str]"
            if cnm == "divmod":
                return builtin_divmod_ty(m, env, n)
            if cnm == "reversed":
                rev_args: list[Node] = maybe_grp(n, "args:")
                if len(rev_args) == 1:
                    rev_t: str = expr_type(m, env, rev_args[0])
                    if iter_m_total(m.imports, rev_t, "__reversed__", 0):
                        return iter_m_ret(m.imports, rev_t, "__reversed__")
            if cnm in ("anext", "aiter"):
                async_args: list[Node] = maybe_grp(n, "args:")
                if cnm == "anext" and len(async_args) == 2 and ty_is_asyncgen(expr_type(m, env, async_args[0])):
                    return mk_coro_ty("unknown")
                if len(async_args) == 1:
                    async_ty: str = expr_type(m, env, async_args[0])
                    if ty_is_asyncgen(async_ty):
                        return async_ty if cnm == "aiter" else aiter_meth_ty(async_ty, "__anext__")
            if cnm == "iter":
                ai: list[Node] = maybe_grp(n, "args:")
                if len(ai) != 1:
                    unsup("iter argument count")
                it0: str = expr_type(m, env, ai[0])
                if ty_is_generator_ty(it0) == 1:
                    return it0
                if m.policy.iterator_protocol and builtin_iter_kind(it0) >= 0:
                    return builtin_iter_type(m.imports, it0)
                if ty_is_cls(m.imports, it0) or pymodcls_is_ty(m.imports, it0):
                    if not iter_m_total(m.imports, it0, "__iter__", 0):
                        unsup("iter() of " + it0)
                    return iter_m_ret(m.imports, it0, "__iter__")
                if (it0 == IR_STR or ty_is_list_ty(it0) == 1 or
                        ty_is_tuple_ty(it0) == 1 or ty_is_dict_ty(it0) or
                        it0 == "bytes" or it0 == "unknown"):
                    return it0
                unsup("iter() of " + it0)
            if cnm == "next":
                ai2: list[Node] = maybe_grp(n, "args:")
                if len(ai2) < 1 or len(ai2) > 2:
                    unsup("next argument count")
                it1: str = expr_type(m, env, ai2[0])
                if generator_elem_ty(it1) != "":
                    return next_result_type(m, env, ai2, generator_elem_ty(it1))
                if len(ai2) != 1:
                    return custom_next_type(m, env, ai2, it1)
                if ty_is_cls(m.imports, it1) or pymodcls_is_ty(m.imports, it1):
                    if not iter_m_total(m.imports, it1, "__next__", 0):
                        unsup("next() on " + it1)
                    # next() expression type is unknown even when __next__ vcall returns int.
                    return "unknown"
                unsup("next() on " + it1)
            # Direct calls to generator functions use the first-phase return snapshot.
            fi_g: int = fn_find(m, cnm)
            if (fi_g > 0 and m.fn_gen[fi_g - 1] == 1 and env.find(cnm) < 0 and
                    cm_func_has(m, fi_g) == 0):
                return m.semantic.call_type(fi_g - 1)
            vfty: str = value_func_ty(m, env, cnm)
            if vfty != "":
                # An empty result is an inference hole, not a non-callable value.
                result_id: int = m.semantic.types.resolve(vfty).result
                if result_id < 0:
                    unsup("call of non-function value " + cnm)
                return m.semantic.types.nodes[result_id].text
            fi: int = fn_find(m, cnm)
            if env.find(cnm) >= 0 or gfind(m, cnm) >= 0:
                pci_c: int = pymodcls_by_ty(m.imports, expr_type(m, env, fn0))
                if pci_c >= 0:
                    row_c: int = pymodcls_method_row(m.imports, pci_c, "__call__")
                    if row_c >= 0:
                        if m.imports.methods[row_c].signature.ret != "":
                            return m.imports.methods[row_c].signature.ret
            if fi > 0:
                return m.semantic.call_type(fi - 1)
            if name_val_ty(m, env, cnm) == "unknown":
                return "unknown"
            if is_exc_name(cnm):
                return cnm
            return builtin_misc_ty(m, env, n, cnm)
        if fn0.kind == "CALL":
            bty_cc0: str = ty_opt_strip(expr_type(m, env, fn0))
            cci_cc: int = cls_find(m.imports, bty_cc0)
            if cci_cc >= 0:
                mi_cc: int = cls_lk_find(m.imports.registry.items[cci_cc], "__call__")
                if mi_cc < 0:
                    unsup("'" + bty_cc0 + "' object is not callable")
                return m.imports.registry.items[cci_cc].lk_rets[mi_cc]
        itc: str = chained_call_type(m, env, fn0)
        if itc != "":
            return indirect_ret_type(itc)
        if expr_type(m, env, fn0) == "unknown":
            return "unknown"
        return indirect_call_ty(m, env, n, fn0)
    if k == "SEQ" and n.head == "List":
        # Match gen_expr: untyped [] must not supply int evidence to outer containers.
        if len(n.kids) == 0:
            if m.expect[0:5] == "list[":
                return m.expect
            return "list[unknown]"
        return "list[" + list_elem_ty(m, env, n) + "]"
    if k == "SEQ" and n.head == "Tuple":
        if len(n.kids) == 0:
            # Empty tuple literals have type tuple[]; annotated targets use typed-literal lowering.
            return "tuple[]"
        txt: str = "tuple["
        i5: int = 0
        while i5 < len(n.kids):
            if i5 > 0:
                txt += ", "
            txt += expr_type(m, env, n.kids[i5])
            i5 += 1
        return txt + "]"
    if k == "SEQ" and n.head == "JoinedStr":
        if n.params == "template":
            return "tstring.template"
        return IR_STR
    if k == "SEQ" and n.head == "Set":
        return set_literal_ty(m, env, n)
    if k == "LABELED" and n.head == "IfExp":
        return ifexp_ty(m, env, n)
    if k == "LABELED" and n.head == "Dict":
        return dict_literal_ty(m, env, n)
    if k == "LC" or k == "SCGE" or k == "DCMP":
        return comp_expr_ty(m, env, n)
    unsup("expression kind " + k)
    return ""
