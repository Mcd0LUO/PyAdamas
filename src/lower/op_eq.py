# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def class_format_slot(imports_ctx: PyImportContext, ty: str) -> int:
    ci: int = cls_find(imports_ctx, ty)
    if ci >= 0:
        cl: Cls = imports_ctx.registry.items[ci]
        mi: int = cls_lk_find(cl, "__format__")
        if mi < 0 or len(cl.lk_ptys[mi]) != 2 or cl.lk_ptys[mi][1] != IR_STR or cl.lk_rets[mi] != IR_STR:
            unsup("__format__ signature for " + ty)
        return cl.lk_slots[mi]
    # Pure Python module classes share the __format__ slot for f-string/format().
    pci: int = pymodcls_by_ty(imports_ctx, ty)
    if pci >= 0:
        row: int = pymodcls_method_row(imports_ctx, pci, "__format__")
        if row < 0:
            return -1
        if imports_ctx.methods[row].kind != 0 or len(imports_ctx.methods[row].signature.params) != 1 or imports_ctx.methods[row].signature.params[0] != IR_STR:
            unsup("__format__ signature for " + ty)
        if imports_ctx.methods[row].signature.ret != IR_STR:
            unsup("__format__ return type for " + ty)
        return imports_ctx.methods[row].slot
    return -1


def fmt_fn_for(ty: str) -> str:
    if ty == IR_INT:
        return "pa_fmt_i64"
    if ty == IR_BOOL:
        return "pa_fmt_bool"
    if ty == IR_STR:
        return "pa_fmt_str"
    if ty == IR_FLOAT:
        return "pa_fmt_f64"
    if ty == "u64":
        # Fixed-width u64 uses unsigned FmtU64.
        return "pa_fmt_u64"
    # 8/16/32-bit fixed-width ints are canonicalized in slots and format as i64;
    # big ints use pa_big_fmt.
    if ty in ("i8", "i16", "i32"):
        return "pa_fmt_i64"
    if ty in ("u8", "u16", "u32"):
        return "pa_fmt_i64"
    if ty == "big":
        return "pa_big_fmt"
    unsup("f-string format of " + ty)
    return ""


def template_member(ty: str, attr: str) -> list[str]:
    if ty == "tstring.template":
        if attr == "strings":
            return ["pa_template_strings", "list[str]"]
        if attr == "interpolations":
            return ["pa_template_interps", "list[tstring.interpolation]"]
        if attr == "values":
            return ["pa_template_values", "list[unknown]"]
    if ty == "tstring.interpolation":
        if attr == "expression":
            return ["pa_interp_expr", IR_STR]
        if attr == "value":
            return ["pa_interp_value", "unknown"]
        if attr == "conversion":
            return ["pa_interp_conv", IR_STR]
        if attr == "format_spec":
            return ["pa_interp_fmt", IR_STR]
    unsup("unsupported template attribute " + attr)
    return []


def template_list(m: IrMod, f: IrFn, items: list[int], ty: str) -> int:
    seq: int = e_call_rt(m, f, "pa_list_new", ty,
                         [e_const_int(m, f, len(items)), e_const_int(m, f, 1)])
    rc_temp_push(m, f, seq)
    for item in items:
        rc_inc(m, f, item)
        e_call_rt_void(m, f, "pa_list_append", [seq, item, e_const_int(m, f, 1)])
    return seq


def gen_template(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    texts: list[int] = []
    holes: list[int] = []
    literal: str = ""
    for part in n.kids:
        if part.kind == "LEAF":
            inner: str = const_inner(part.head)
            literal += decode_str_inner(inner[1:len(inner) - 1])
        elif part.kind == "FMT":
            texts.append(e_const_str(m, f, intern_str(m, literal)))
            literal = ""
            arg: Node = grp(part, "value:")[0]
            aty: str = expr_type(m, env, arg)
            # The interpolation ABI borrows its value. Do not pass temporary
            # heap results or use it to transport a raw floating point register.
            if aty != IR_INT and aty != IR_BOOL and not (aty == IR_STR and arg.kind == "LEAF"):
                unsup("template expression of type " + aty)
            value: int = gen_expr(m, f, env, arg)
            code: str = head_args(part.head)
            number: int = int(code[code.find("=") + 1:])
            conv: str = "" if number < 0 else chr(number)
            fmt: int = e_const_str(m, f, intern_str(m, ""))
            spec: list[Node] = maybe_grp(part, "format_spec:")
            if len(spec) == 1:
                fmt = gen_joined(m, f, env, spec[0])
            cv: int = e_const_str(m, f, intern_str(m, conv))
            text: int = e_const_str(m, f, intern_str(m, part.params))
            hole: int = e_call_rt(m, f, "pa_interp_new", "tstring.interpolation", [value, text, cv, fmt])
            rc_temp_push(m, f, hole)
            holes.append(hole)
        else:
            unsup("template component")
    texts.append(e_const_str(m, f, intern_str(m, literal)))
    raw: int = template_list(m, f, texts, "list[str]")
    args: int = template_list(m, f, holes, "list[tstring.interpolation]")
    result: int = e_call_rt(m, f, "pa_template_new", "tstring.template", [raw, args])
    rc_temp_push(m, f, result)
    return result


def gen_joined(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # f-string lowering seeds an empty string and concatenates pieces. Note:
    # embedded expression line numbers start at 1 in the sub-parser and overwrite
    # cur_line until the next statement resets it.
    return gen_joined_parts(m, f, env, n)


def gen_joined_parts(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    acc: int = e_const_str(m, f, intern_str(m, ""))
    first: bool = True
    i: int = 0
    while i < len(n.kids):
        part: Node = n.kids[i]
        piece: int = -1
        if part.kind == "LEAF" and part.head[0:9] == "Constant(":
            inner: str = const_inner(part.head)
            if len(inner) == 0 or (inner[0] != chr(34) and inner[0] != chr(39)):
                unsup("non-string literal in f-string")
            txt: str = decode_str_inner(inner[1:len(inner) - 1])
            if txt:
                piece = e_const_str(m, f, intern_str(m, txt))
        elif part.kind == "FMT":
            ch: str = head_args(part.head)
            eq: int = ch.find("=")
            if eq < 0:
                unsup("f-string conversion shape")
            conv: int = int(ch[eq + 1:])
            if conv != -1 and conv != 115 and conv != 114 and conv != 97:
                unsup("f-string conversion shape")
            val: Node = grp(part, "value:")[0]
            vty: str = expr_type(m, env, val)
            # When conv == -1, conversion runs after spec so only prefetch the helper name.
            cvt: str = ""
            if conv == -1:
                cvt = fmt_conv_fn(vty)
                # Unknown/union f-string: convert to str first, then apply spec via pa_fmt_str.
                if cvt == "" and ty_union_domain(vty) == 1:
                    cvt = "pa_str_any"
            fn: str = "pa_fmt_str"
            slot: int = -1
            if cvt == "" and conv == -1:
                slot = class_format_slot(m.imports, vty)
                if slot < 0:
                    fn = fmt_fn_for(vty)
            prev: int = m.expr_line
            m.expr_line = 1
            m.cur_line = 1
            rawv: int = gen_expr(m, f, env, val)
            # Explicit !s/!r/!a conversion runs before spec formatting.
            if conv == 115:
                if vty != IR_STR:
                    rawv = convert_to_str(m, f, rawv, vty)
                fn = "pa_fmt_str"
            elif conv == 114 or conv == 97:
                if vty == IR_STR:
                    rawv = e_call_rt(m, f, "pa_repr_str", IR_STR, [rawv])
                    rc_temp_push(m, f, rawv)
                elif cls_find(m.imports, vty) >= 0:
                    unsup("f-string conversion on class " + vty)
                else:
                    rawv = convert_to_str(m, f, rawv, vty)
                fn = "pa_fmt_str"
            # Always emit empty const.str("") seed for spec before recursing into JoinedStr.
            spec: int = e_const_str(m, f, intern_str(m, ""))
            fsv: list[Node] = maybe_grp(part, "format_spec:")
            if fsv:
                spec = gen_joined_parts(m, f, env, fsv[0])
            if cvt != "":
                rawv = e_call_rt(m, f, cvt, IR_STR, [rawv])
                rc_temp_push(m, f, rawv)
            if slot >= 0:
                piece = e_vcall(m, f, slot, IR_STR, [rawv, spec])
            else:
                piece = e_call_rt(m, f, fn, IR_STR, [rawv, spec])
            rc_temp_push(m, f, piece)
            m.expr_line = prev
        else:
            unsup("f-string part")
        if first:
            acc = piece
            first = False
        else:
            acc = e_call_rt(m, f, "pa_str_concat", IR_STR, [acc, piece])
            rc_temp_push_borrowed(m, f, acc)
        i += 1
    return acc
def ty_is_set_ty(t: str) -> bool:
    return container_shape(t, "set", "set[", True)


def dyn_list_param_check_kind(m: IrMod, ty: str) -> int:
    # Entry check for list params of untyped dynamic calls (-1 = skip check).
    if ty_opt_strip(ty) != ty:
        return -1
    if ty == "list":
        return -1
    if ty_is_list_ty(ty) != 1:
        return -1
    inner: str = m.semantic.types.list_element(ty)
    if inner in ("", "unknown", "object", "Any"):
        return -1
    if inner == IR_FLOAT:
        return 4
    if inner == IR_NONE or inner.find(" | ") >= 0:
        return -1
    if own_kind_of(m.imports, inner) == 0:
        return 0
    return 1


def emit_dyn_list_param_guards(m: IrMod, f: IrFn, pt: list[str], defs: list[int]) -> None:
    if not m.policy.dynamic_values or m.policy.canonical_serialization:
        return
    ast: Node = fn_ast_node(m, f)
    i: int = 0
    while i < len(pt):
        want: int = dyn_list_param_check_kind(m, pt[i])
        inner: str = ""
        if ty_is_list_ty(pt[i]) == 1:
            inner = m.semantic.types.list_element(pt[i])
        ann: Node = Node()
        has_pn: int = 0
        if i < len(f.pnames):
            has_pn = 1
            j: int = 0
            while j < len(ast.args_info):
                if ast.args_info[j].name == f.pnames[i]:
                    ann = ast.args_info[j].ann
                    if ann.kind == "" and j < len(ast.pannot):
                        ann = ast.pannot[j]
                    break
                j += 1
        explicit: int = 0
        if has_pn == 1 and param_explicit_ann(ast, f.pnames[i]) == 1:
            explicit = 1
        bare: int = 0
        if ann.kind == "LEAF" and ann.head in ("Name(list)", "Name(dict)"):
            bare = 1
        code: int = 0
        check_kind: int = 0
        if explicit == 1 and bare == 0 and (inner == IR_INT or inner == IR_STR or inner == "bytes"):
            code = tt_type_code(inner)
            if inner == IR_INT:
                check_kind = 5
            else:
                check_kind = 6
        dkk: int = 0
        dkc: int = 0
        dvk: int = 0
        dvc: int = 0
        if explicit == 1 and bare == 0 and ty_is_dict_ty(pt[i]):
            dp: list[str] = ty_split_top(pt[i][5:len(pt[i]) - 1])
            if len(dp) >= 2:
                kk: list[int] = dyn_elem_check_code(m, "unknown", dp[0])
                vk: list[int] = dyn_elem_check_code(m, "unknown", dp[1])
                dkk = kk[0]
                dkc = kk[1]
                dvk = vk[0]
                dvc = vk[1]
        desc: str = ""
        if explicit == 1 and bare == 0:
            if ty_is_list_ty(pt[i]) == 1 and pt[i] != "list" and dyn_target_needs_desc(m, inner):
                desc = dyn_desc_of(m, pt[i])
            elif pt[i].startswith("set[") and numeric_optional(m, m.semantic.types.set_element(pt[i])):
                desc = dyn_desc_of(m, pt[i])
            elif ty_is_dict_ty(pt[i]) and pt[i] != "dict":
                dp0: list[str] = ty_split_top(pt[i][5:len(pt[i]) - 1])
                if len(dp0) >= 2 and (dyn_target_needs_desc(m, dp0[0]) or dyn_target_needs_desc(m, dp0[1])):
                    desc = dyn_desc_of(m, pt[i])
        if want >= 0 or code > 0 or dkk != 0 or dvk != 0 or desc != "":
            pv: int = e_load_slot(m, f, f.params[i], pt[i])
            sb: int = 0
            cb: int = 0
            if i < len(defs) and defs[i] == 1:
                sb = fn_new_block(f, "dyn.def.skip")
                rb: int = fn_new_block(f, "dyn.def.run")
                cb = fn_new_block(f, "dyn.def.cont")
                zc: int = e_cmp(m, f, "eq", e_mov(m, f, pv, IR_INT), e_const_int(m, f, 0))
                e_branch(m, f, zc, sb, rb)
                fn_switch(f, rb)
            if want >= 0:
                if i < len(defs) and defs[i] == 1:
                    want += 16
                e_call_rt_void(m, f, "pa_dyn_list_arg_check", [pv, e_const_int(m, f, want)])
            if code > 0:
                e_call_rt_void(m, f, "pa_dyn_check",
                               [pv, e_const_int(m, f, check_kind), e_const_int(m, f, code)])
            if desc != "":
                e_call_rt_void(m, f, "pa_dyn_check_nested",
                               [pv, e_const_str(m, f, intern_str(m, desc))])
            if dkk != 0 or dvk != 0:
                e_call_rt_void(m, f, "pa_dyn_check_dict",
                               [pv, e_const_int(m, f, dkk), e_const_int(m, f, dkc),
                                e_const_int(m, f, dvk), e_const_int(m, f, dvc)])
            if sb != 0:
                e_jump(m, f, cb)
                fn_switch(f, sb)
                e_jump(m, f, cb)
                fn_switch(f, cb)
        i += 1


def method_default_flags(n: Node, meta: list[int], mkind: int) -> list[int]:
    # Method default flags aligned with method_pnames; omitted args arrive as 0.
    out: list[int] = []
    skip0: int = 0 if mkind == 1 else 1
    k: int = 0
    fi: int = 0
    while k < len(n.args_info):
        a: ArgRec = n.args_info[k]
        if k < skip0:
            out.append(0)
        elif a.kind == "posonly" or a.kind == "arg" or a.kind == "kwonly":
            d: int = 0
            if fi + 4 < len(meta) and fi < meta[0] + meta[1]:
                d = meta[4 + fi]
            out.append(d)
            fi += 1
        else:
            out.append(0)
        k += 1
    return out


def ty_is_seq_ty(t: str) -> int:
    if ty_is_list_ty(t) == 1 or ty_is_tuple_ty(t) == 1:
        return 1
    return 0


def fixed_int_ty(t: str) -> bool:
    # Fixed-width ints (i8..u32) share chain tag 'i' with int.
    if t in ("i8", "i16", "i32", "u8"):
        return True
    if t in ("u16", "u32", "u64"):
        return True
    return False


def chain_key_kind(t: str) -> int:
    # key_kind: 0 int/bool/None/fixed-int, 1 str, 2 float, 4 big, 3 other (word).
    if t == IR_INT or t == IR_BOOL or t == IR_NONE:
        return 0
    if fixed_int_ty(t):
        return 0
    if t == IR_STR:
        return 1
    if t == IR_FLOAT:
        return 2
    if t == "big":
        return 4
    return 3


def tuple_is_variadic(scope_ctx: PyImportContext, t: str) -> bool:
    es: list[str] = scope_ctx.semantic.types.tuple_elements(t)
    if len(es) > 0 and es[len(es) - 1] == "...":
        return True
    return False


def elem_chain(scope_ctx: PyImportContext, t: str) -> str:
    # Element chain tags: i int/bool/None/fixed, s str, f float, b big,
    # l list/tuple, d dict, t set, x unknown/other.
    et: str = "unknown"
    if ty_is_list_ty(t) == 1:
        et = scope_ctx.semantic.types.list_element(t)
    elif ty_is_tuple_ty(t) == 1:
        es: list[str] = scope_ctx.semantic.types.tuple_elements(t)
        if es:
            et = es[0]
        # Heterogeneous fixed-length tuples (>1 elem) degrade element chain to 'x'.
        if len(es) > 1 and not tuple_is_variadic(scope_ctx, t):
            k0: int = chain_key_kind(es[0])
            j: int = 1
            while j < len(es):
                if chain_key_kind(es[j]) != k0:
                    et = "unknown"
                    break
                j += 1
    elif ty_is_dict_ty(t):
        et = scope_ctx.semantic.types.dict_value(t)
    if ty_is_list_ty(et) == 1 or ty_is_tuple_ty(et) == 1:
        return "l" + elem_chain(scope_ctx, et)
    if ty_is_dict_ty(et):
        return "d" + elem_chain(scope_ctx, et)
    if ty_is_set_ty(et):
        return "t" + elem_chain(scope_ctx, et)
    kk: int = chain_key_kind(et)
    if kk == 0:
        return "i"
    if kk == 1:
        return "s"
    if kk == 2:
        return "f"
    if kk == 4:
        return "b"
    return "x"

def chain_all_x(c: str) -> bool:
    if not c:
        return False
    i: int = 0
    while i < len(c):
        if c[i] != "x":
            return False
        i += 1
    return True


def chain_has_x(c: str) -> bool:
    i: int = 0
    while i < len(c):
        if c[i] == "x":
            return True
        i += 1
    return False


def container_eq_chain(scope_ctx: PyImportContext, lt: str, rt: str) -> str:
    # Bytes use the same length + data comparison as strings, but only
    # within their own domain. A raw word comparison would test identity.
    if lt == "list[bytes]" and rt == lt:
        return "s"
    # Merge container element chains: degrade to 'x' if one side is all 'x';
    # return "" on true conflict (caller falls back to generic Cmp).
    lc: str = elem_chain(scope_ctx, lt)
    rc: str = elem_chain(scope_ctx, rt)
    if lc == rc:
        return lc
    if chain_all_x(lc) and chain_all_x(rc):
        return ""
    if chain_all_x(lc) or chain_all_x(rc):
        return "x"
    # Nested unknown element degrades comparison to per-element dynamic dispatch.
    if chain_has_x(lc) or chain_has_x(rc):
        return "x"
    return ""



def cls_assignable_ty(scope_ctx: PyImportContext, pt: str, at: str) -> int:
    # assignable(pt, at): same class or subclass.
    if pt == at:
        return 1
    ci: int = cls_find(scope_ctx, at)
    if ci < 0:
        return 0
    # Multiple-inheritance parents appear in MRO (base_cid only follows primary).
    ms: list[int] = scope_ctx.registry.items[ci].mro
    if ms:
        k0: int = 1
        while k0 < len(ms):
            if scope_ctx.registry.items[ms[k0]].name == pt:
                return 1
            k0 += 1
        return 0
    k: int = scope_ctx.registry.items[ci].base_cid
    while k >= 0:
        if scope_ctx.registry.items[k].name == pt:
            return 1
        k = scope_ctx.registry.items[k].base_cid
    return 0


def dunder_ok(scope_ctx: PyImportContext, ci: Cls, mi: int, aty: str) -> int:
    # Dunder availability: 1 explicit arg (+self), exact bool return, and
    # assignable concrete param type (unknown passes).
    if len(ci.lk_ptys[mi]) != 2:
        return 0
    if ci.lk_rets[mi] != IR_BOOL:
        return 0
    pt: str = ci.lk_ptys[mi][1]
    # Explicit union params accept any class and box via coerce in emit_dunder_vcall.
    if pt != "unknown" and ty_union_domain(pt) == 1:
        return 1
    if cls_find(scope_ctx, pt) < 0:
        return 1
    if aty in ("unknown", ""):
        return 1
    return cls_assignable_ty(scope_ctx, pt, aty)


def emit_dunder_vcall(m: IrMod, f: IrFn, ci: Cls, mi: int, recv: int,
                      other: int, aty: str) -> int:
    # Dunder calls always emit vcall (no static devirtualization).
    av: int = coerce(m, f, other, aty, ci.lk_ptys[mi][1])
    return e_vcall(m, f, ci.lk_slots[mi], ci.lk_rets[mi], [recv, av])


def dunder_eq_step(m: IrMod, f: IrFn, ci: Cls, recv: int, other: int,
                   aty: str, ne: int) -> int:
    # For !=, try __ne__ first then negate __eq__ (-1 = no usable dunder).
    if ne == 1:
        mn: int = cls_lk_find(ci, "__ne__")
        if mn >= 0 and dunder_ok(m.imports, ci, mn, aty) == 1:
            return emit_dunder_vcall(m, f, ci, mn, recv, other, aty)
    me: int = cls_lk_find(ci, "__eq__")
    if me < 0 or dunder_ok(m.imports, ci, me, aty) == 0:
        return -1
    r: int = emit_dunder_vcall(m, f, ci, me, recv, other, aty)
    if ne == 1:
        return e_un_not(m, f, r)
    return r


def pm_dunder_ok(imports_ctx: PyImportContext, row: int, ot: str) -> int:
    # Module-class dunder check: normal method, 1 arg, exact bool ret, assignable.
    if imports_ctx.methods[row].kind != 0:
        return 0
    if len(imports_ctx.methods[row].signature.params) != 1:
        return 0
    if imports_ctx.methods[row].signature.params[0][0:1] == "*":
        return 0
    if imports_ctx.methods[row].signature.ret != IR_BOOL:
        return 0
    return dunder_arg_ok(imports_ctx, imports_ctx.methods[row].signature.params[0], ot)


def emit_pm_dunder1(m: IrMod, f: IrFn, ci: int, row: int, recv: int,
                    other: int, aty: str) -> int:
    # Module-class unary dunder vcall returning bool (no RC registration).
    pt: str = m.imports.methods[row].signature.params[0]
    if pt != "" and pt != "unknown" and pt != aty:
        other = coerce(m, f, other, aty, pt)
    return e_vcall(m, f, m.imports.methods[row].slot, m.imports.methods[row].signature.ret, [recv, other])


def pm_dunder_eq_step(m: IrMod, f: IrFn, ci: int, recv: int, other: int,
                      aty: str, ne: int) -> int:
    # Module-class != tries __ne__ first, then negated __eq__.
    if ne == 1:
        rn: int = pymodcls_method_row(m.imports, ci, "__ne__")
        if rn >= 0 and pm_dunder_ok(m.imports, rn, aty) == 1:
            return emit_pm_dunder1(m, f, ci, rn, recv, other, aty)
    re: int = pymodcls_method_row(m.imports, ci, "__eq__")
    if re < 0 or pm_dunder_ok(m.imports, re, aty) == 0:
        return -1
    rv: int = emit_pm_dunder1(m, f, ci, re, recv, other, aty)
    if ne == 1:
        return e_un_not(m, f, rv)
    return rv


def dunder_eq_side(m: IrMod, f: IrFn, st: str, ot: str, recv: int,
                   other: int, ne: int) -> int:
    # One-sided ==/!= dunder (user or module class); -1 if unavailable.
    ci: int = cls_find(m.imports, st)
    if ci >= 0:
        if m.imports.registry.items[ci].is_exc == 1:
            return -1
        return dunder_eq_step(m, f, m.imports.registry.items[ci], recv, other, ot, ne)
    pci: int = pymodcls_by_ty(m.imports, st)
    if pci >= 0:
        return pm_dunder_eq_step(m, f, pci, recv, other, ot, ne)
    return -1


def gen_dunder_eq_v(m: IrMod, f: IrFn, lt: str, rt: str, va: int, vb: int,
                    ne: int) -> int:
    # Try left side before right side.
    r1: int = dunder_eq_side(m, f, lt, rt, va, vb, ne)
    if r1 >= 0:
        return r1
    return dunder_eq_side(m, f, rt, lt, vb, va, ne)


def gen_dunder_cmp_side(m: IrMod, f: IrFn, env: Env, n: Node, st: str,
                        ot: str, name: str, mirror: int) -> int:
    # Ordering dunder on one side (mirror=0 left forward, 1 right mirrored).
    ci: int = cls_find(m.imports, st)
    if ci >= 0 and m.imports.registry.items[ci].is_exc == 0:
        mi: int = cls_lk_find(m.imports.registry.items[ci], name)
        if mi >= 0 and dunder_ok(m.imports, m.imports.registry.items[ci], mi, ot) == 1:
            va: int = gen_expr(m, f, env, n.kids[0])
            vb: int = gen_expr(m, f, env, n.kids[1])
            if mirror == 1:
                return emit_dunder_vcall(m, f, m.imports.registry.items[ci], mi, vb, va, ot)
            return emit_dunder_vcall(m, f, m.imports.registry.items[ci], mi, va, vb, ot)
        return -1
    pci: int = pymodcls_by_ty(m.imports, st)
    if pci >= 0:
        row: int = pymodcls_method_row(m.imports, pci, name)
        if row >= 0 and pm_dunder_ok(m.imports, row, ot) == 1:
            va2: int = gen_expr(m, f, env, n.kids[0])
            vb2: int = gen_expr(m, f, env, n.kids[1])
            if mirror == 1:
                return emit_pm_dunder1(m, f, pci, row, vb2, va2, ot)
            return emit_pm_dunder1(m, f, pci, row, va2, vb2, ot)
    return -1


def gen_dunder_cmp(m: IrMod, f: IrFn, env: Env, n: Node, kind: str) -> int:
    # Ordering dunders __lt__/__le__/__gt__/__ge__ with right-operand mirror.
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    lci: int = cls_find(m.imports, lt)
    rci: int = cls_find(m.imports, rt)
    if lci < 0 and rci < 0 and pymodcls_by_ty(m.imports, lt) < 0 and pymodcls_by_ty(m.imports, rt) < 0:
        return -1
    fwd: str = "__" + kind + "__"
    rev: str = "__" + reflected_kind(kind) + "__"
    d1: int = gen_dunder_cmp_side(m, f, env, n, lt, rt, fwd, 0)
    if d1 >= 0:
        return d1
    return gen_dunder_cmp_side(m, f, env, n, rt, lt, rev, 1)


def mixed_element_chain(m: IrMod, left: str, right: str) -> str:
    if mixed_int_float(m, left, right) and left != "u64" and right != "u64":
        return "F" if left == IR_FLOAT else "I"
    return ""


def set_compare_operands(m: IrMod, f: IrFn, a: int, b: int, lt: str, rt: str) -> tuple[int, int]:
    # Never promote an integer set to float just to decide a relation.
    left: str = m.semantic.types.set_element(lt)
    right: str = m.semantic.types.set_element(rt)
    if numeric_key_probe(m, left, right) or numeric_key_probe(m, right, left):
        return (a, b)
    joined: str = set_pair_type(m.imports, lt, rt)
    return (set_storage_arg(m, f, a, lt, joined), set_storage_arg(m, f, b, rt, joined))


def gen_container_eq_v(m: IrMod, f: IrFn, lt: str, rt: str, va: int, vb: int,
                      ne: int) -> int:
    # Container ==/!= (-1 = inapplicable, caller falls through).
    ls: int = ty_is_seq_ty(lt)
    rs: int = ty_is_seq_ty(rt)
    if ls == 1 and rs == 1:
        l_list: int = ty_is_list_ty(lt)
        r_list: int = ty_is_list_ty(rt)
        if l_list != r_list:
            # list and tuple are never equal in CPython.
            c0: int = e_const_bool(m, f, 0)
            if ne == 1:
                return e_un_not(m, f, c0)
            return c0
        ch: str = container_eq_chain(m.imports, lt, rt)
        if ch == "" and m.policy.numeric_protocol:
            ch = mixed_element_chain(m, sk_seq_elem_ty(m.imports, lt),
                                     sk_seq_elem_ty(m.imports, rt))
        if ch == "":
            return -1
        cs: int = e_const_str(m, f, intern_str(m, ch))
        rv: int = e_call_rt(m, f, "pa_list_eq", IR_BOOL, [va, vb, cs])
        if ne == 1:
            return e_un_not(m, f, rv)
        return rv
    if ty_is_dict_ty(lt) and ty_is_dict_ty(rt):
        ch2: str = container_eq_chain(m.imports, lt, rt)
        if ch2 == "" and m.policy.numeric_protocol:
            ch2 = mixed_element_chain(m, m.semantic.types.dict_value(lt),
                                      m.semantic.types.dict_value(rt))
        if ch2 == "":
            return -1
        cs2: int = e_const_str(m, f, intern_str(m, ch2))
        rv2: int = e_call_rt(m, f, "pa_dict_eq", IR_BOOL, [va, vb, cs2])
        if ne == 1:
            return e_un_not(m, f, rv2)
        return rv2
    if ty_is_set_ty(lt) and ty_is_set_ty(rt):
        va, vb = set_compare_operands(m, f, va, vb, lt, rt)
        rv3: int = e_call_rt(m, f, "pa_set_eq", IR_BOOL, [va, vb])
        if ne == 1:
            return e_un_not(m, f, rv3)
        return rv3
    if ty_is_range_ty(lt) and ty_is_range_ty(rt):
        rv4: int = e_call_rt(m, f, "pa_range_eq", IR_BOOL, [va, vb])
        if ne == 1:
            return e_un_not(m, f, rv4)
        return rv4
    return -1


def opt_str_ty(t: str) -> int:
    # Optional[str]/Optional[bytes] represented as "T | None".
    if len(t) > 7 and t[len(t) - 7:len(t)] == " | None":
        b: str = t[0:len(t) - 7]
        if b == IR_STR or b == "bytes":
            return 1
    return 0


def gen_str_cross_eq_v(m: IrMod, f: IrFn, lt: str, rt: str, va: int, vb: int,
                       kind: str, ne: int) -> int:
    # str/bytes equality: cross-domain always unequal; Optional[str] vs str
    # uses pa_str_eq_unknown (null/non-str safe).
    l_str: bool = False
    l_bytes: bool = False
    r_str: bool = False
    r_bytes: bool = False
    if lt == IR_STR:
        l_str = True
    if lt == "bytes":
        l_bytes = True
    if rt == IR_STR:
        r_str = True
    if rt == "bytes":
        r_bytes = True
    if (l_str and r_bytes) or (l_bytes and r_str):
        return e_const_bool(m, f, ne)
    l_like: bool = False
    r_like: bool = False
    if l_str or l_bytes:
        l_like = True
    if r_str or r_bytes:
        r_like = True
    l_opt: int = opt_str_ty(lt)
    r_opt: int = opt_str_ty(rt)
    if l_like and r_opt == 1:
        rv: int = e_call_rt(m, f, "pa_str_eq_unknown", IR_BOOL, [vb, va])
        if ne == 1:
            return e_un_not(m, f, rv)
        return rv
    if l_opt == 1 and r_like:
        rv2: int = e_call_rt(m, f, "pa_str_eq_unknown", IR_BOOL, [va, vb])
        if ne == 1:
            return e_un_not(m, f, rv2)
        return rv2
    maybe_l: bool = False
    maybe_r: bool = False
    if lt == "" or lt == "unknown" or l_like or l_opt == 1:
        maybe_l = True
    if rt == "" or rt == "unknown" or r_like or r_opt == 1:
        maybe_r = True
    if (l_like and not maybe_r) or (r_like and not maybe_l):
        return e_const_bool(m, f, ne)
    if l_opt == 1 and r_opt == 1:
        res_slot: int = fn_slot_new(f, IR_BOOL)
        z0: int = e_const_int(m, f, 0)
        a_none_b: int = fn_new_block(f, "optstr.anone")
        a_some_b: int = fn_new_block(f, "optstr.asome")
        eq_b: int = fn_new_block(f, "optstr.eq")
        true_b: int = fn_new_block(f, "optstr.true")
        false_b: int = fn_new_block(f, "optstr.false")
        done_b: int = fn_new_block(f, "optstr.done")
        # Compare against int 0 so backend emits integer cmp instead of gen_cmp_str.
        za: int = e_cmp(m, f, "eq", va, z0)
        e_branch(m, f, za, a_none_b, a_some_b)
        fn_switch(f, a_none_b)
        zb0: int = e_cmp(m, f, "eq", vb, z0)
        e_branch(m, f, zb0, true_b, false_b)
        fn_switch(f, a_some_b)
        zb1: int = e_cmp(m, f, "eq", vb, z0)
        e_branch(m, f, zb1, false_b, eq_b)
        fn_switch(f, true_b)
        e_store_slot(m, f, res_slot, e_const_bool(m, f, 1 - ne))
        e_jump(m, f, done_b)
        fn_switch(f, false_b)
        e_store_slot(m, f, res_slot, e_const_bool(m, f, ne))
        e_jump(m, f, done_b)
        fn_switch(f, eq_b)
        if lt == rt:
            rv3: int = e_call_rt(m, f, "pa_str_eq_unknown", IR_BOOL, [va, vb])
            if ne == 1:
                rv3 = e_un_not(m, f, rv3)
            e_store_slot(m, f, res_slot, rv3)
        else:
            e_store_slot(m, f, res_slot, e_const_bool(m, f, ne))
        e_jump(m, f, done_b)
        fn_switch(f, done_b)
        return e_load_slot(m, f, res_slot, IR_BOOL)
    if l_like and r_like:
        # Same string domain falls through to backend pa_str_eq/pa_bytes_eq.
        return e_cmp(m, f, kind, va, vb)
    return -1


def gen_eq_ne(m: IrMod, f: IrFn, env: Env, n: Node, kind: str) -> int:
    # ==/!= dispatch order: big -> dunder -> container -> str/bytes rules ->
    # unknown -> numeric -> generic Cmp.
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    if m.policy.dynamic_values and boxed_optional(lt):
        lt = "unknown"
    if m.policy.dynamic_values and boxed_optional(rt):
        rt = "unknown"
    ne: int = 0
    if kind == "ne":
        ne = 1
    if lt == "big" or rt == "big":
        return gen_big_compare(m, f, env, n, kind, lt, rt)
    # datetime/timedelta ==/!= must precede operand evaluation because
    # natcls_dt_cmp_gen evaluates its own operands.
    if natcls_dt_ty(lt) == 1 or natcls_dt_ty(rt) == 1 or \
            natcls_td_ty(lt) == 1 or natcls_td_ty(rt) == 1 or \
            lt == "pathlib.Path" or rt == "pathlib.Path":
        dcv3: int = natcls_dt_cmp_gen(m, f, env, n, kind, lt, rt)
        if dcv3 >= 0:
            return dcv3
    va: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    vb: int = gen_expr(m, f, env, n.kids[1])
    if complex_pair(lt, rt):
        ca: int = coerce(m, f, va, lt, "complex")
        cb: int = coerce(m, f, vb, rt, "complex")
        same_z: int = e_call_rt(m, f, "pa_complex_eq", IR_BOOL, [ca, cb])
        if kind == "ne":
            return e_un_not(m, f, same_z)
        return same_z
    dv: int = gen_dunder_eq_v(m, f, lt, rt, va, vb, ne)
    if dv >= 0:
        return dv
    cv: int = gen_container_eq_v(m, f, lt, rt, va, vb, ne)
    if cv >= 0:
        return cv
    sv: int = gen_str_cross_eq_v(m, f, lt, rt, va, vb, kind, ne)
    if sv >= 0:
        return sv
    if lt.startswith("type[") or rt.startswith("type["):
        # Class objects compare by canonical qualname (cross-module wrappers differ by pointer).
        ceq: int = e_call_rt(m, f, "pa_class_eq_any", IR_BOOL, [va, vb])
        return e_cmp(m, f, "eq", ceq, e_const_bool(m, f, 1 - ne))
    if is_dyn_ty(lt) or is_dyn_ty(rt):
        cop: int = any_cmp_code(kind)
        c1: int = e_const_int(m, f, cop)
        va = any_cmp_prep(m, f, va, lt)
        vb = any_cmp_prep(m, f, vb, rt)
        cdl: int = e_const_int(m, f, any_cmp_desc(m.imports, lt))
        cdr: int = e_const_int(m, f, any_cmp_desc(m.imports, rt))
        return e_call_rt(m, f, "pa_any_cmp", IR_BOOL, [c1, va, vb, cdl, cdr])
    sqv: int = struct_eq_ne(m, f, lt, rt, va, vb, ne)
    if sqv >= 0:
        return sqv
    if lt == IR_NONE or rt == IR_NONE:
        # Bare None is distinct from int 0: non-Optional values vs None fold to
        # constant False/True; Optional[int] checks pa_dyn_none() singleton box.
        other: str = rt if lt == IR_NONE else lt
        if m.policy.dynamic_values and ty_opt_inner(other) == IR_INT:
            ov: int = vb if lt == IR_NONE else va
            oi_none: int = e_call_rt(m, f, "pa_any_is_none", IR_BOOL, [ov])
            return e_cmp(m, f, "eq", oi_none, e_const_bool(m, f, 1 - ne))
        if other != IR_NONE and ty_opt_inner(other) == "" and \
                (is_num_ty(other) == 1 or other == IR_FLOAT):
            return e_const_bool(m, f, ne)
    if mixed_int_float(m, lt, rt):
        return integer_float_compare(m, f, kind, va, vb, lt, rt)
    if is_num_ty(lt) == 1 and is_num_ty(rt) == 1:
        cty: str = IR_INT
        if is_fp_ty_l(lt) or is_fp_ty_l(rt):
            cty = IR_FLOAT
        elif is_fixed_wide_ty(lt) or is_fixed_wide_ty(rt):
            cty = int_promote_ty(lt, rt)
        a: int = coerce(m, f, va, lt, cty)
        b: int = coerce(m, f, vb, rt, cty)
        return e_cmp(m, f, kind, a, b)
    # Fallback: backend selects instruction by operand static types.
    return e_cmp(m, f, kind, va, vb)


def percent_desc_char(t: str) -> str:
    # % format descriptor: u u64, i fixed/int, b bool, f float, s str/bytes,
    # n None, B big, x other.
    if t == "u64":
        return "u"
    if t == IR_INT or fixed_int_ty(t):
        return "i"
    if t == IR_BOOL:
        return "b"
    if t == IR_FLOAT:
        return "f"
    if t == IR_STR or t == "bytes":
        return "s"
    if t == IR_NONE:
        return "n"
    if t == "big":
        return "B"
    return "x"


def percent_list_kind(imports_ctx: PyImportContext, vt: str) -> int:
    # List kind: 0 non-heap, 1 heap, 2 mixed/unknown, 4 all-float.
    if vt in ("unknown", ""):
        return 2
    if vt == IR_FLOAT:
        return 4
    if is_heap(imports_ctx, vt) == 1:
        return 1
    return 0


def percent_retain(m: IrMod, f: IrFn, v: int, vt: str, kind: int) -> None:
    # retain_elem: 0 word no-op, heap rc_inc, unknown rc_inc_unknown.
    if kind == 0:
        return
    if is_heap(m.imports, vt) == 1:
        rc_inc(m, f, v)
        return
    if vt in ("unknown", ""):
        rc_inc_unknown(m, f, v)


def gen_percent_format(m: IrMod, f: IrFn, env: Env, n: Node, lt: str) -> int:
    # % formatting: tuple RHS passes directly; single value boxes into list[vt].
    rt: str = expr_type(m, env, n.kids[1])
    # Variadic parameters use a list-backed tuple in the method ABI.
    var_pack: bool = False
    if ty_is_list_ty(rt) == 1 and n.kids[1].head[0:5] == "Name(":
        var_s: int = fn_slot_find(f, head_args(n.kids[1].head))
        for si in f.vararg_slots:
            if si == var_s:
                var_pack = True
    tuple_args: int = ty_is_tuple_ty(rt)
    argtys: list[str] = []
    if var_pack:
        tuple_args = 1
        argtys.append(m.semantic.types.list_element(rt))
    elif tuple_args == 1:
        argtys = m.semantic.types.tuple_elements(rt)
        # Variadic tuple[T, ...] stores the element type once in sub.
        if tuple_is_variadic(m.imports, rt) and len(argtys) > 0:
            argtys = [argtys[0]]
    else:
        argtys.append(rt)
    desc: str = ""
    i: int = 0
    while i < len(argtys):
        desc += percent_desc_char(argtys[i])
        i += 1
    pat: int = gen_expr(m, f, env, n.kids[0])
    args: int = -1
    if tuple_args == 1:
        args = gen_expr(m, f, env, n.kids[1])
    else:
        vt: str = rt
        if vt == "":
            vt = "unknown"
        v: int = gen_expr(m, f, env, n.kids[1])
        kind: int = percent_list_kind(m.imports, vt)
        percent_retain(m, f, v, vt, kind)
        lty: str = "list[" + vt + "]"
        args = e_list_new(m, f, [v], lty)
        rc_temp_push(m, f, args)
    out_ty: str = IR_STR
    ty: str = expr_type(m, env, n)
    if ty == IR_STR or ty == "bytes":
        out_ty = ty
    dvs: int = e_const_str(m, f, intern_str(m, desc))
    bflag: int = 0
    if lt == "bytes":
        bflag = 1
    bv: int = e_const_int(m, f, bflag)
    r: int = e_call_rt(m, f, "pa_percent_format", out_ty, [pat, args, dvs, bv])
    rc_temp_push_borrowed(m, f, r)
    return r


def fmt_fn_for_ty(t: str) -> str:
    if t == IR_BOOL:
        return "pa_fmt_bool"
    if t == IR_INT or fixed_int_ty(t):
        return "pa_fmt_i64"
    if t == IR_FLOAT:
        return "pa_fmt_f64"
    if t == IR_STR:
        return "pa_fmt_str"
    return ""


def gen_str_format(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # str.format requires a literal format string; supports {}, {0}, {name},
    # {{}}, static {:spec}, and {!s}/{!r}. Attribute/subscript fields and
    # non-literal format strings fail closed.
    base: Node = fn0.kids[0]
    if base.kind != "LEAF" or base.head[0:9] != "Constant(":
        unsup("str.format() non-literal format string")
    inner: str = const_inner(base.head)
    if len(inner) == 0 or (inner[0] != chr(34) and inner[0] != chr(39)):
        unsup("str.format() non-str literal")
    pat: str = decode_str_inner(inner[1:len(inner) - 1])
    # Evaluate receiver first so string-pool ordering stays receiver-before-args.
    e_const_str(m, f, intern_str(m, pat))
    # piece = (kind: 0 lit / 1 pos / 2 kw, text/name, index, spec, conv).
    p_field: list[int] = []
    p_text: list[str] = []
    p_idx: list[int] = []
    p_spec: list[str] = []
    p_conv: list[str] = []
    buf: str = ""
    auto_idx: int = 0
    used_auto: bool = False
    used_manual: bool = False
    i: int = 0
    while i < len(pat):
        ch: str = pat[i]
        if ch == "{":
            if i + 1 < len(pat) and pat[i + 1] == "{":
                buf += "{"
                i += 2
                continue
            if len(buf) > 0:
                p_field.append(0)
                p_text.append(buf)
                p_idx.append(-1)
                p_spec.append("")
                p_conv.append("")
                buf = ""
            j: int = i + 1
            num: str = ""
            while j < len(pat) and pat[j] >= "0" and pat[j] <= "9":
                num += pat[j]
                j += 1
            kw_nm: str = ""
            if num == "" and j < len(pat):
                if ((pat[j] >= "a" and pat[j] <= "z") or
                        (pat[j] >= "A" and pat[j] <= "Z") or pat[j] == "_"):
                    while j < len(pat) and ((pat[j] >= "a" and pat[j] <= "z") or
                            (pat[j] >= "A" and pat[j] <= "Z") or
                            (pat[j] >= "0" and pat[j] <= "9") or pat[j] == "_"):
                        kw_nm += pat[j]
                        j += 1
            conv: str = ""
            if j < len(pat) and pat[j] == "!":
                if j + 1 >= len(pat):
                    unsup("str.format() truncated conversion")
                conv = pat[j + 1]
                if conv != "s" and conv != "r":
                    unsup("str.format() conversion")
                j += 2
            spec: str = ""
            if j < len(pat) and pat[j] == ":":
                j += 1
                while j < len(pat) and pat[j] != "}":
                    if pat[j] == "{":
                        unsup("str.format() nested format spec")
                    spec += pat[j]
                    j += 1
            if j < len(pat) and (pat[j] == "." or pat[j] == "["):
                unsup("str.format() attribute/index field")
            if j >= len(pat) or pat[j] != "}":
                unsup("str.format() unmatched brace")
            if kw_nm != "":
                p_field.append(2)
                p_text.append(kw_nm)
                p_idx.append(-1)
            elif num == "":
                if used_manual:
                    unsup("str.format() auto/manual field mix")
                used_auto = True
                p_field.append(1)
                p_text.append("")
                p_idx.append(auto_idx)
                auto_idx += 1
            else:
                if used_auto:
                    unsup("str.format() auto/manual field mix")
                used_manual = True
                idx: int = 0
                k: int = 0
                while k < len(num):
                    idx = idx * 10 + (ord(num[k]) - 48)
                    k += 1
                p_field.append(1)
                p_text.append("")
                p_idx.append(idx)
            p_spec.append(spec)
            p_conv.append(conv)
            i = j + 1
            continue
        if ch == "}":
            if i + 1 < len(pat) and pat[i + 1] == "}":
                buf += "}"
                i += 2
                continue
            unsup("str.format() single closing brace")
        buf += ch
        i += 1
    if len(buf) > 0:
        p_field.append(0)
        p_text.append(buf)
        p_idx.append(-1)
        p_spec.append("")
        p_conv.append("")
    # Evaluate positional args before keyword args in source order.
    args: list[Node] = maybe_grp(n, "args:")
    argt: list[str] = []
    argv: list[int] = []
    ia: int = 0
    while ia < len(args):
        argt.append(expr_type(m, env, args[ia]))
        argv.append(gen_expr(m, f, env, args[ia]))
        ia += 1
    kw_names: list[str] = []
    kw_tys: list[str] = []
    kw_vals: list[int] = []
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            if len(n.groups[ig].kids) != 1:
                unsup("str.format() keyword shape")
            kw_names.append(gl[8:len(gl) - 1])
            kw_tys.append(expr_type(m, env, n.groups[ig].kids[0]))
            kw_vals.append(gen_expr(m, f, env, n.groups[ig].kids[0]))
        ig += 1
    acc: int = e_const_str(m, f, intern_str(m, ""))
    ip: int = 0
    while ip < len(p_field):
        s: int = -1
        if p_field[ip] == 0:
            s = e_const_str(m, f, intern_str(m, p_text[ip]))
        else:
            t: str = ""
            v: int = -1
            if p_field[ip] == 2:
                kwi: int = -1
                for j2, item in enumerate(kw_names):
                    if item == p_text[ip]:
                        kwi = j2
                if kwi < 0:
                    unsup("str.format() keyword field not found: " + p_text[ip])
                t = kw_tys[kwi]
                v = kw_vals[kwi]
            else:
                idx2: int = p_idx[ip]
                if idx2 < 0 or idx2 >= len(argv):
                    unsup("str.format() field index out of range")
                t = argt[idx2]
                v = argv[idx2]
            conv2: str = p_conv[ip]
            eci_f: int = enum_cls_inst_of_ty(m.imports, t)
            if eci_f >= 0:
                # Enum formatting: default is ClassName.member, !r is <ClassName.member: value>.
                if conv2 == "r":
                    rs0: int = enum_repr_of(m, f, m.imports.registry.items[eci_f], v)
                else:
                    rs0 = enum_str_of(m, f, m.imports.registry.items[eci_f], v)
                spec_e: int = e_const_str(m, f, intern_str(m, p_spec[ip]))
                s = e_call_rt(m, f, "pa_fmt_str", IR_STR, [rs0, spec_e])
                rc_temp_push_borrowed(m, f, s)
                nv: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [acc, s])
                rc_temp_push_borrowed(m, f, nv)
                acc = nv
                ip += 1
                continue
            if conv2 == "r":
                # Numeric repr matches str; clear conv to reuse Fmt*. Other types fail closed.
                fnr: str = fmt_fn_for_ty(t)
                if t == IR_STR:
                    rv: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [v])
                    rc_temp_push_borrowed(m, f, rv)
                    spec0: int = e_const_str(m, f, intern_str(m, p_spec[ip]))
                    s = e_call_rt(m, f, "pa_fmt_str", IR_STR, [rv, spec0])
                    rc_temp_push_borrowed(m, f, s)
                elif fnr != "":
                    spec3: int = e_const_str(m, f, intern_str(m, p_spec[ip]))
                    s = e_call_rt(m, f, fnr, IR_STR, [v, spec3])
                    rc_temp_push_borrowed(m, f, s)
                else:
                    unsup("str.format() !r conversion of " + t)
            else:
                fn: str = fmt_fn_for_ty(t)
                if fn != "":
                    spec1: int = e_const_str(m, f, intern_str(m, p_spec[ip]))
                    s = e_call_rt(m, f, fn, IR_STR, [v, spec1])
                    rc_temp_push_borrowed(m, f, s)
                else:
                    # Default path converts to str (push_temp + fresh), pushes temp again,
                    # then formats spec via FmtStr (None->"None", unknown->pa_str_any).
                    cs: int = -1
                    if t == IR_NONE:
                        cs = builder_def(m, f, IR_STR, rec_unary("convert", v))
                        rc_temp_push(m, f, cs)
                    elif t == "unknown" or t == "":
                        cs = e_call_rt(m, f, "pa_str_any", IR_STR, [v])
                        rc_temp_push(m, f, cs)
                    else:
                        unsup("str.format() field of " + t)
                    rc_temp_push_borrowed(m, f, cs)
                    spec2: int = e_const_str(m, f, intern_str(m, p_spec[ip]))
                    s = e_call_rt(m, f, "pa_fmt_str", IR_STR, [cs, spec2])
                    rc_temp_push_borrowed(m, f, s)
        nv: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [acc, s])
        rc_temp_push_borrowed(m, f, nv)
        acc = nv
        ip += 1
    return acc
