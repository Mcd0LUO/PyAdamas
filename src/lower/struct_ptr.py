# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

# Expression lowering (returns a vreg).
# scalar/ptr: C pointer type text and dereference (same as PtrLoad/PtrStore).
def ty_ptr_inner(ty: str) -> str:
    # `ptr[T]` / `ptr[T] | None` / bare `ptr` -> T; "" for non-pointers.
    t: str = ty
    oi: str = ty_opt_inner(t)
    if oi != "":
        t = oi
    if t == "ptr":
        return IR_INT
    if len(t) > 5 and t[0:4] == "ptr[" and t[len(t) - 1:len(t)] == "]":
        return t[4:len(t) - 1]
    return ""

def ty_ptr_ty(elem: str) -> str:
    return "ptr[" + elem + "]"

def ty_ptr_opt_ty(elem: str) -> str:
    return ty_ptr_ty(elem) + " | None"

def ptr_none_guard(m: IrMod, f: IrFn, base: int) -> int:
    # guard_not_none: null check before Optional pointer deref; NULL raises AttributeError.
    ok: int = fn_new_block(f, "nn.ok")
    bad: int = fn_new_block(f, "nn.bad")
    e_branch(m, f, base, ok, bad)
    fn_switch(f, bad)
    cls: int = e_const_str(m, f, intern_str(m, "AttributeError"))
    msg: int = e_const_str(m, f, intern_str(m, "NoneType object has no pointer to dereference"))
    e_call_rt_void(m, f, "pa_raise", [cls, msg])
    end_unreachable(f)
    fn_switch(f, ok)
    return base

def ptr_elem_norm(nm: str) -> str:
    if nm in ("int8", "i8", "char"):
        return "i8"
    if nm in ("uint8", "u8", "uchar"):
        return "u8"
    if nm in ("int16", "i16", "short"):
        return "i16"
    if nm in ("uint16", "u16", "ushort"):
        return "u16"
    if nm in ("int32", "i32"):
        return "i32"
    if nm in ("uint32", "u32"):
        return "u32"
    if nm in ("float32", "f32"):
        return "f32"
    if nm in ("int64", "i64", "int"):
        return IR_INT
    if nm in ("float64", "f64", "double", "float"):
        return IR_FLOAT
    if nm in ("uint64", "u64"):
        return "u64"
    if nm == "bool":
        return IR_BOOL
    if nm == "ptr":
        return "ptr"
    return ""

def ptr_idx_ty(ty: str) -> bool:
    return ty in (IR_INT, "u64", "i32", "u32", "i16", "u16", "i8", "u8", IR_BOOL)

def ptr_arith_ty(op: str, lt: str, rt: str) -> str:
    if op == "+" or op == "-":
        if ty_ptr_inner(lt) != "" and ptr_idx_ty(rt):
            return ty_opt_strip(lt)
    if op == "+" and ptr_idx_ty(lt) and ty_ptr_inner(rt) != "":
        return ty_opt_strip(rt)
    if op == "-" and ty_ptr_inner(lt) != "" and ty_ptr_inner(rt) != "":
        return IR_INT
    return ""

def ptr_elem_size(m: IrMod, elem: str) -> int:
    ss: int = struct_size(m.semantic.c_imports, elem)
    if ss >= 0:
        return ss
    norm: str = ptr_elem_norm(elem)
    if norm != "":
        return ty_elem_size(norm)
    return ty_elem_size(elem)

def ptr_addr_container_off(ty: str) -> int:
    if ty == "list[int]" or ty == "list[float]":
        return 16
    if ty in ("buffer[int]", "buffer[i32]", "buffer[float]", "buffer[f32]"):
        return 8
    if ty == "bytes" or ty == IR_STR:
        return 24
    return -1

def ptr_addr_container_ty(ty: str) -> str:
    if ty == "list[int]" or ty == "buffer[int]":
        return "ptr[int]"
    if ty == "buffer[i32]":
        return "ptr[i32]"
    if ty == "list[float]" or ty == "buffer[float]":
        return "ptr[float]"
    if ty == "buffer[f32]":
        return "ptr[f32]"
    if ty == "bytes" or ty == IR_STR:
        return "ptr[u8]"
    return ""

def ptr_arith_gen(m: IrMod, f: IrFn, env: Env, n: Node, op: str, lt: str, rt: str) -> int:
    rty: str = ptr_arith_ty(op, lt, rt)
    if rty == "":
        return -1
    a: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b: int = gen_expr(m, f, env, n.kids[1])
    if op == "-" and ty_ptr_inner(lt) != "" and ty_ptr_inner(rt) != "":
        sl: int = ptr_elem_size(m, ty_ptr_inner(lt))
        sr: int = ptr_elem_size(m, ty_ptr_inner(rt))
        if sl != sr:
            unsup("pointer subtraction element size mismatch")
        if ty_opt_inner(lt) != "":
            a = ptr_none_guard(m, f, a)
        if ty_opt_inner(rt) != "":
            b = ptr_none_guard(m, f, b)
        diff: int = e_bin_ty(m, f, "sub", IR_INT, a, b)
        if sl <= 1:
            return diff
        return e_bin_ty(m, f, "floordiv", IR_INT, diff, e_const_int(m, f, sl))
    pv: int = a
    iv: int = b
    pty: str = lt
    ity: str = rt
    if op == "+" and ty_ptr_inner(lt) == "" and ty_ptr_inner(rt) != "":
        pv = b
        iv = a
        pty = rt
        ity = lt
    if ty_opt_inner(pty) != "":
        pv = ptr_none_guard(m, f, pv)
    iv = coerce(m, f, iv, ity, IR_INT)
    scale: int = ptr_elem_size(m, ty_ptr_inner(pty))
    off: int = iv
    if scale != 1:
        off = e_bin_ty(m, f, "mul", IR_INT, iv, e_const_int(m, f, scale))
    bop: str = "add" if op == "+" else "sub"
    res: int = e_bin_ty(m, f, bop, IR_INT, pv, off)
    return e_mov(m, f, res, rty)

def ptr_cast_src_ok(st: str) -> bool:
    if st == IR_NONE or ty_ptr_inner(st) != "" or ptr_idx_ty(st):
        return True
    oi: str = ty_opt_inner(st)
    if oi != "" and (oi == IR_INT or ty_ptr_inner(oi) != ""):
        return True
    return False

def ptr_unwrap_none(m: IrMod, f: IrFn, v: int, st: str) -> int:
    if st == IR_NONE:
        return e_const_int(m, f, 0) if m.policy.dynamic_values else v
    if m.policy.dynamic_values:
        oi: str = ty_opt_inner(st)
        if oi == IR_INT or oi == "ptr" or oi.startswith("ptr["):
            return e_call_rt(m, f, "pa_dyn_to_optional", IR_INT, [v])
    return v

def ptr_scalar_addr_ty(ty: str) -> bool:
    return ty in (IR_INT, IR_FLOAT, IR_BOOL, "u64", "i32", "u32", "i16", "u16", "i8", "u8")

def ptr_augassign_gen(m: IrMod, f: IrFn, env: Env, tg: Node, val: Node,
                      tty: str, vty: str, op: str) -> bool:
    if ty_ptr_inner(tty) == "":
        return False
    if op != "+=" and op != "-=":
        unsup("augassign on ptr: " + op)
    if not ptr_idx_ty(vty):
        unsup("pointer augassign rhs " + vty)
    cur: int = aug_read(m, f, env, tg)
    iv: int = gen_expr(m, f, env, val)
    if ty_opt_inner(tty) != "":
        cur = ptr_none_guard(m, f, cur)
    iv = coerce(m, f, iv, vty, IR_INT)
    scale: int = ptr_elem_size(m, ty_ptr_inner(tty))
    off: int = iv
    if scale != 1:
        off = e_bin_ty(m, f, "mul", IR_INT, iv, e_const_int(m, f, scale))
    bop: str = "add" if op == "+=" else "sub"
    res: int = e_bin_ty(m, f, bop, IR_INT, cur, off)
    pv: int = e_mov(m, f, res, ty_opt_strip(tty))
    gen_assign_to(m, f, env, tg, pv, tty)
    return True

def struct_scalar_kind(nm: str) -> str:
    norm: str = ptr_elem_norm(nm)
    if norm == IR_INT:
        return "i"
    if norm == "u64":
        return "W"
    if norm == IR_FLOAT:
        return "f"
    if norm == "f32":
        return "F"
    if norm == "i32":
        return "d"
    if norm == "u32":
        return "u"
    if norm == "i16":
        return "h"
    if norm == "u16":
        return "H"
    if norm == "i8":
        return "x"
    if norm == "u8":
        return "X"
    if norm == IR_BOOL:
        return "B"
    if norm == "ptr":
        return "b"
    return ""

def struct_c_attr(table: CDeclarations, n: Node) -> str:
    if is_attribute_expr(n) and len(n.kids) == 1 and is_name_expr(n.kids[0]):
        if head_args(n.kids[0].head) in table.aliases:
            anm: str = n.head[11:len(n.head) - 1]
            if struct_find(table, anm) >= 0:
                return anm
    return ""

def struct_c_opaque_attr(table: CDeclarations, n: Node) -> str:
    if is_attribute_expr(n) and len(n.kids) == 1 and is_name_expr(n.kids[0]):
        if head_args(n.kids[0].head) in table.aliases:
            anm: str = n.head[11:len(n.head) - 1]
            if anm in table.opaque_structs and struct_find(table, anm) < 0:
                return anm
    return ""

def struct_field_meta3(table: CDeclarations, n: Node, known: list[str]) -> list[str]:
    if is_name_expr(n):
        nm: str = head_args(n.head)
        sk: str = struct_scalar_kind(nm)
        if sk != "":
            norm: str = ptr_elem_norm(nm)
            ft: str = IR_FLOAT if norm == "f32" else norm
            return [ft, sk, norm]
        if struct_find(table, nm) >= 0:
            return [nm, "T" + nm, nm]
        return ["", "", ""]
    ca: str = struct_c_attr(table, n)
    if ca != "":
        return [ca, "T" + ca, ca]
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        base: Node = n.kids[0]
        arg: Node = n.kids[1]
        if is_name_expr(base) and head_args(base.head) == "ptr":
            if is_name_expr(arg):
                anm: str = head_args(arg.head)
                pn: str = ptr_elem_norm(anm)
                if pn != "":
                    return ["ptr[" + pn + "]", "b", "ptr[" + pn + "]"]
                if struct_find(table, anm) >= 0 or (anm in known):
                    return ["ptr[" + anm + "]", "b", "ptr[" + anm + "]"]
            pca: str = struct_c_attr(table, arg)
            if pca != "":
                return ["ptr[" + pca + "]", "b", "ptr[" + pca + "]"]
            oca: str = struct_c_opaque_attr(table, arg)
            if oca != "":
                return ["ptr[" + oca + "]", "b", "ptr[" + oca + "]"]
            ameta: list[str] = struct_field_meta3(table, arg, known)
            if ameta[0].startswith("ptr["):
                return ["ptr[" + ameta[0] + "]", "b", "ptr[" + ameta[0] + "]"]
            return ["", "", ""]
        if arg.kind == "LEAF" and arg.head.startswith("Constant("):
            cnt_s: str = const_inner(arg.head)
            if cnt_s != "":
                digits: bool = True
                ci: int = 0
                while ci < len(cnt_s):
                    if cnt_s[ci] < "0" or cnt_s[ci] > "9":
                        digits = False
                    ci += 1
                if digits and int(cnt_s) > 0:
                    em: list[str] = struct_field_meta3(table, base, known)
                    if em[1] != "" and not em[1].startswith("A"):
                        return ["ptr[" + em[2] + "]", "A" + str(int(cnt_s)) + "_" + em[1], "ptr[" + em[2] + "]"]
    return ["", "", ""]

def struct_field_meta(table: CDeclarations, n: Node, known: list[str]) -> list[str]:
    meta3: list[str] = struct_field_meta3(table, n, known)
    return [meta3[0], meta3[1]]

def struct_decorators_flags(st: Node) -> list[int]:
    unionf: int = 0
    packedf: int = 0
    for dn in st.decorators:
        if dn.kind == "LEAF" and dn.head == "Name(union)":
            unionf = 1
        elif dn.kind == "LEAF" and dn.head == "Name(packed)":
            packedf = 1
        else:
            unsup("unsupported struct decorator")
    return [unionf, packedf]

def struct_collect_defaults(st: Node, nm: str, fnames: list[str], fkinds: list[str],
                            unionf: int, out: dict[str, Node]) -> None:
    def_map: dict[str, Node] = {}
    for g_n in st.groups:
        lab: str = g_n.label
        if lab.startswith("default ") and lab[len(lab) - 1:len(lab)] == ":":
            if len(g_n.kids) != 1:
                unsup("invalid default for struct field in " + nm)
            dfn: str = lab[8:len(lab) - 1]
            def_map[dfn] = g_n.kids[0]
    saw_default: bool = False
    i: int = 0
    while i < len(fnames):
        fnm: str = fnames[i]
        fk: str = fkinds[i]
        has_def: bool = fnm in def_map
        if has_def and fk.startswith("A"):
            unsup("default value not supported for array field: " + fnm)
        if not fk.startswith("A") and unionf == 0:
            if has_def:
                saw_default = True
            elif saw_default:
                unsup("non-default field follows default field: " + fnm)
        if has_def:
            out[nm + "." + fnm] = def_map[fnm]
        i += 1

def struct_field_addr_ty(fld: CField) -> str:
    k: str = fld.kind
    if k == "i":
        return "ptr[int]"
    if k == "W":
        return "ptr[u64]"
    if k == "f":
        return "ptr[float]"
    if k == "F":
        return "ptr[f32]"
    if k == "d":
        return "ptr[i32]"
    if k == "u":
        return "ptr[u32]"
    if k == "h":
        return "ptr[i16]"
    if k == "H":
        return "ptr[u16]"
    if k == "x":
        return "ptr[i8]"
    if k == "X":
        return "ptr[u8]"
    if k == "B":
        return "ptr[bool]"
    if k == "b":
        if fld.ty.startswith("ptr[") or fld.ty == "ptr":
            return "ptr[" + fld.ty + "]"
        return "ptr[int]"
    if k.startswith("T"):
        return "ptr[" + k[1:] + "]"
    if k.startswith("A"):
        return fld.ty
    return ""

def struct_field_addr_target(m: IrMod, env: Env, n: Node) -> str:
    if not is_attribute_expr(n) or len(n.kids) != 1:
        return ""
    recv: Node = n.kids[0]
    if is_name_expr(recv):
        rnm: str = head_args(recv.head)
        if rnm in m.semantic.c_imports.aliases or cls_find(m.imports, rnm) >= 0:
            return ""
    if pymod_node_module(m.imports, recv) != "":
        return ""
    rbt: str = expr_type(m, env, recv)
    rsb: str = struct_base_ty(m.semantic.c_imports, rbt)
    if rsb == "":
        return ""
    fld: CField = struct_field(m.semantic.c_imports, rsb, n.head[11:len(n.head) - 1])
    return struct_field_addr_ty(fld)

def struct_kw_map(table: CDeclarations, nm: str, n: Node, npos: int, nf: int) -> dict[int, Node]:
    if npos > nf:
        unsup("struct '" + nm + "' takes at most " + str(nf) + " positional arguments")
    kw: dict[int, Node] = {}
    for grp_n in n.groups:
        lab: str = grp_n.label
        if lab == "func:" or lab == "args:":
            continue
        if not lab.startswith("keyword ") or lab == "keyword **:" or len(grp_n.kids) != 1:
            unsup("struct constructor keyword argument")
        kn: str = lab[8:len(lab) - 1]
        fi: int = struct_field_idx(table, nm, kn)
        if fi < 0:
            unsup("struct '" + nm + "' has no field '" + kn + "'")
        if fi < npos or fi in kw:
            unsup("struct '" + nm + "' got multiple values for field '" + kn + "'")
        kw[fi] = grp_n.kids[0]
    return kw

def struct_reject_nested(stmts: list[Node]) -> None:
    for st in stmts:
        if st.kind == "STRUCTDEF":
            unsup("struct definition must be at module scope: " + head_args(st.head))
        for g2 in st.groups:
            struct_reject_nested(g2.kids)
        struct_reject_nested(st.kids)
        struct_reject_nested(st.elsebody)

def struct_hoist_methods_walk(table: CDeclarations, smap: dict[str, str], stmts: list[Node],
                              out_fns: list[Node], nested: int) -> None:
    for st in stmts:
        if st.kind == "STRUCTDEF":
            if nested != 0:
                continue
            nm: str = head_args(st.head)
            if struct_find(table, nm) < 0:
                continue
            fnames: list[str] = []
            for g_n in st.groups:
                if g_n.label.startswith("field ") and g_n.label[len(g_n.label) - 1] == ":":
                    fnames.append(g_n.label[6:len(g_n.label) - 1])
            for g_m in st.groups:
                if g_m.label != "method:":
                    continue
                if len(g_m.kids) != 1 or g_m.kids[0].kind != "FUNCDEF":
                    unsup("invalid method inside struct " + nm)
                mn: Node = g_m.kids[0]
                if mn.head.find(" async") >= 0:
                    unsup("async method not supported in struct " + nm)
                for dg in mn.groups:
                    if dg.label == "decorator:":
                        unsup("decorated method not supported in struct " + nm)
                mname: str = head_args(mn.head)
                if mname in fnames:
                    unsup("struct '" + nm + "' method '" + mname + "' conflicts with field")
                mkey: str = nm + "." + mname
                if mkey in smap:
                    unsup("duplicate method '" + mname + "' in struct '" + nm + "'")
                mangled: str = "__pa_sm$" + nm + "$" + mname
                struct_reject_nested(grp(mn, "body:"))
                mn.head = "FunctionDef(" + mangled + ")"
                smap[mkey] = mangled
                out_fns.append(mn)
        else:
            sub_nested: int = nested
            if st.kind == "FUNCDEF" or st.kind == "ASYNCFUNCDEF" or st.kind == "CLASSDEF":
                sub_nested = 1
            for g2 in st.groups:
                struct_hoist_methods_walk(table, smap, g2.kids, out_fns, sub_nested)
            struct_hoist_methods_walk(table, smap, st.kids, out_fns, sub_nested)
            struct_hoist_methods_walk(table, smap, st.elsebody, out_fns, sub_nested)

def struct_hoist_methods(table: CDeclarations, smap: dict[str, str], body: list[Node]) -> None:
    out_fns: list[Node] = []
    struct_hoist_methods_walk(table, smap, body, out_fns, 0)
    for fn_n in out_fns:
        body.append(fn_n)

def struct_method_resolve(m: IrMod, env: Env, fn0: Node) -> list[str]:
    if len(m.imports.struct_methods) == 0 or not is_attribute_expr(fn0) or len(fn0.kids) != 1:
        return ["", ""]
    attr: str = method_attr_name(fn0)
    recv: Node = fn0.kids[0]
    table: CDeclarations = m.semantic.c_imports
    if is_name_expr(recv):
        snm: str = head_args(recv.head)
        mkey0: str = snm + "." + attr
        if (mkey0 in m.imports.struct_methods and struct_find(table, snm) >= 0 and
                env.find(snm) < 0 and gfind(m, snm) < 0):
            return [m.imports.struct_methods[mkey0], "0"]
        if snm in table.aliases or cls_find(m.imports, snm) >= 0:
            return ["", ""]
    if pymod_node_module(m.imports, recv) != "":
        return ["", ""]
    full_bt: str = expr_type(m, env, recv)
    raw_bt: str = ty_opt_strip(full_bt)
    sb: str = struct_base_ty(table, raw_bt)
    if sb == "":
        return ["", ""]
    mkey1: str = sb + "." + attr
    if mkey1 not in m.imports.struct_methods or struct_field_idx(table, sb, attr) >= 0:
        return ["", ""]
    mangled: str = m.imports.struct_methods[mkey1]
    fi: int = fn_find(m, mangled)
    if fi <= 0:
        return ["", ""]
    if ty_opt_inner(full_bt) != "":
        unsup("struct method call on optional receiver requires non-None value")
    ps: list[str] = m.fn_info[fi - 1].params
    if len(ps) == 0:
        unsup("static struct method '" + mkey1 + "' takes no receiver")
    if ps[0] != raw_bt:
        unsup("struct method '" + mkey1 + "' expects first argument '" + ps[0] + "', got '" + raw_bt + "'")
    return [mangled, "1"]

def struct_method_ret_ty(m: IrMod, env: Env, fn0: Node) -> str:
    res: list[str] = struct_method_resolve(m, env, fn0)
    if res[0] == "":
        return ""
    fi: int = fn_find(m, res[0])
    if fi <= 0:
        return ""
    return m.fn_info[fi - 1].abi_return

def struct_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, res: list[str]) -> int:
    mangled: str = res[0]
    fi: int = fn_find(m, mangled)
    if fi <= 0:
        unsup("unknown struct method " + mangled)
    sfn: Node = new_node("LEAF", "Name(" + mangled + ")")
    sn: Node = new_node("CALL", n.head)
    one_group(sn, "func:", sfn)
    sargs: list[Node] = []
    if res[1] == "1":
        sargs.append(fn0.kids[0])
    for a in maybe_grp(n, "args:"):
        sargs.append(a)
    add_group(sn, "args:", sargs)
    for g_n in n.groups:
        if g_n.label != "func:" and g_n.label != "args:":
            add_group(sn, g_n.label, g_n.kids)
    return gen_call_bind(m, f, env, sn, sfn, fi, mangled, 0)

def struct_elem_ir_ty(ek: str) -> str:
    if ek == "i":
        return IR_INT
    if ek == "W":
        return "u64"
    if ek == "f":
        return IR_FLOAT
    if ek == "F":
        return "f32"
    if ek == "d":
        return "i32"
    if ek == "u":
        return "u32"
    if ek == "h":
        return "i16"
    if ek == "H":
        return "u16"
    if ek == "x":
        return "i8"
    if ek == "X":
        return "u8"
    if ek == "B":
        return IR_BOOL
    if ek == "b":
        return "ptr"
    return ""

def struct_layout_eq_fail(m: IrMod, f: IrFn, va: int, vb: int, layout: CLayout, fail_blk: int) -> None:
    if layout.union == 1:
        unsup("equality comparison not supported for union struct '" + layout.name + "'")
    for fld in layout.fields:
        fk: str = fld.kind
        if fk.startswith("T"):
            ssi: int = struct_find(m.semantic.c_imports, fk[1:])
            if ssi < 0:
                unsup("unknown nested struct " + fk[1:])
            fa: int = builder_def(m, f, fk[1:], rec_field("field.addr", va, fld.offset, -1))
            fb: int = builder_def(m, f, fk[1:], rec_field("field.addr", vb, fld.offset, -1))
            struct_layout_eq_fail(m, f, fa, fb, m.semantic.c_imports.layouts[ssi], fail_blk)
        elif fk.startswith("A"):
            pf: int = fk.find("_")
            cnt: int = int(fk[1:pf])
            ek: str = fk[pf + 1:]
            arr_a: int = builder_def(m, f, fld.ty, rec_field("field.addr", va, fld.offset, -1))
            arr_b: int = builder_def(m, f, fld.ty, rec_field("field.addr", vb, fld.offset, -1))
            idx_s: int = fn_slot_new(f, IR_INT)
            e_store_slot(m, f, idx_s, e_const_int(m, f, 0))
            hdr_b: int = fn_new_block(f, "seq.ah")
            body_b: int = fn_new_block(f, "seq.ab")
            inc_b: int = fn_new_block(f, "seq.ai")
            cont_b: int = fn_new_block(f, "seq.ac")
            e_jump(m, f, hdr_b)
            fn_switch(f, hdr_b)
            iv: int = e_load_slot(m, f, idx_s, IR_INT)
            e_branch(m, f, e_cmp(m, f, "lt", iv, e_const_int(m, f, cnt)), body_b, cont_b)
            fn_switch(f, body_b)
            if ek.startswith("T"):
                esi: int = struct_find(m.semantic.c_imports, ek[1:])
                if esi < 0:
                    unsup("unknown nested struct " + ek[1:])
                elayout: CLayout = m.semantic.c_imports.layouts[esi]
                off_e: int = e_bin_ty(m, f, "mul", IR_INT, iv, e_const_int(m, f, elayout.size))
                ea_p: int = e_bin_ty(m, f, "add", IR_INT, arr_a, off_e)
                eb_p: int = e_bin_ty(m, f, "add", IR_INT, arr_b, off_e)
                struct_layout_eq_fail(m, f, ea_p, eb_p, elayout, fail_blk)
                e_jump(m, f, inc_b)
            else:
                et: str = struct_elem_ir_ty(ek)
                ea: int = ptr_elem_load(m, f, arr_a, iv, et)
                eb: int = ptr_elem_load(m, f, arr_b, iv, et)
                e_branch(m, f, e_cmp(m, f, "eq", ea, eb), inc_b, fail_blk)
            fn_switch(f, inc_b)
            e_store_slot(m, f, idx_s, e_bin_ty(m, f, "add", IR_INT, e_load_slot(m, f, idx_s, IR_INT), e_const_int(m, f, 1)))
            e_jump(m, f, hdr_b)
            fn_switch(f, cont_b)
        else:
            ea_s: int = e_struct_field_get(m, f, va, fld.offset, fld.size, fld.ty, fk)
            eb_s: int = e_struct_field_get(m, f, vb, fld.offset, fld.size, fld.ty, fk)
            nxt_b: int = fn_new_block(f, "seq.next")
            e_branch(m, f, e_cmp(m, f, "eq", ea_s, eb_s), nxt_b, fail_blk)
            fn_switch(f, nxt_b)

def struct_eq_ne(m: IrMod, f: IrFn, lt: str, rt: str, va: int, vb: int, ne: int) -> int:
    table: CDeclarations = m.semantic.c_imports
    sl: int = struct_find(table, lt)
    sr: int = struct_find(table, rt)
    if sl < 0 and sr < 0:
        return -1
    if sl != sr:
        return e_const_bool(m, f, ne)
    layout: CLayout = table.layouts[sl]
    if layout.union == 1:
        unsup("equality comparison not supported for union struct '" + lt + "'")
    res_s: int = fn_slot_new(f, IR_BOOL)
    e_store_slot(m, f, res_s, e_const_bool(m, f, ne))
    done_b: int = fn_new_block(f, "seq.done")
    struct_layout_eq_fail(m, f, va, vb, layout, done_b)
    e_store_slot(m, f, res_s, e_const_bool(m, f, 1 - ne))
    e_jump(m, f, done_b)
    fn_switch(f, done_b)
    return e_load_slot(m, f, res_s, IR_BOOL)

def struct_collect_names(stmts: list[Node], out: list[str]) -> None:
    for st in stmts:
        if st.kind == "STRUCTDEF":
            nm: str = head_args(st.head)
            if nm in out:
                unsup("duplicate struct definition " + nm)
            out.append(nm)
        elif st.kind == "FUNCDEF" or st.kind == "ASYNCFUNCDEF" or st.kind == "CLASSDEF":
            continue
        else:
            for grp_n in st.groups:
                struct_collect_names(grp_n.kids, out)
            struct_collect_names(st.kids, out)
            struct_collect_names(st.elsebody, out)

def struct_copy_bytes(m: IrMod, f: IrFn, dst: int, src: int, nbytes: int) -> None:
    # Snapshot all chunks before storing so overlapping copies and unions stay exact.
    qoffs: list[int] = []
    qvals: list[int] = []
    boffs: list[int] = []
    bvals: list[int] = []
    off: int = 0
    while off + 8 <= nbytes:
        iv: int = e_const_int(m, f, off // 8)
        qoffs.append(iv)
        qvals.append(ptr_elem_load(m, f, src, iv, IR_INT))
        off += 8
    while off < nbytes:
        iv1: int = e_const_int(m, f, off)
        boffs.append(iv1)
        bvals.append(ptr_elem_load(m, f, src, iv1, "u8"))
        off += 1
    i: int = 0
    while i < len(qoffs):
        ptr_elem_store(m, f, dst, qoffs[i], qvals[i], IR_INT)
        i += 1
    i = 0
    while i < len(boffs):
        ptr_elem_store(m, f, dst, boffs[i], bvals[i], "u8")
        i += 1

def struct_copy_into(m: IrMod, f: IrFn, dst: int, src: int, layout: CLayout) -> None:
    struct_copy_bytes(m, f, dst, src, layout.size)

def ptr_elem_load(m: IrMod, f: IrFn, base: int, idx: int, elem: str) -> int:
    if elem in ("f32", "float32"):
        return builder_def(m, f, IR_FLOAT, rec_index("ptr.load4f", base, idx, -1))
    norm: str = ptr_elem_norm(elem)
    if norm != "":
        elem = norm
    return builder_def(m, f, elem, rec_index("ptr.load", base, idx, -1))

def ptr_elem_store(m: IrMod, f: IrFn, base: int, idx: int, v: int, elem: str) -> None:
    norm: str = ptr_elem_norm(elem)
    if norm != "":
        elem = norm
    sz: int = ty_elem_size(elem)
    op: str = "ptr.store"
    if elem in ("f32", "float32"):
        op = "ptr.store4f"
    elif sz == 1:
        op = "ptr.store1"
    elif sz == 2:
        op = "ptr.store2"
    elif sz == 4:
        op = "ptr.store4"
    builder_emit(m, f, rec_index(op, base, idx, v))

def round_signed_input(n: Node, ty: str) -> bool:
    if ty == IR_INT or ty == IR_BOOL:
        return True
    if ty == "u64" and n.head == "UnaryOp(-)" and is_u64_const_leaf(n.kids[0]):
        if big_norm_dec(const_inner(n.kids[0].head)) == "9223372036854775808":
            return True
    return False


class NumericCallPlan:
    # The runtime operation may need a wider representation than the result.
    def __init__(self, args: list[Node], types: list[str], action: str, result: str) -> None:
        self.args: list[Node] = args
        self.types: list[str] = types
        self.action: str = action
        self.result: str = result
        self.unary: UnaryTarget = NO_UNARY_TARGET


def numeric_call_plan(m: IrMod, env: Env, n: Node, name: str) -> NumericCallPlan:
    args: list[Node] = maybe_grp(n, "args:")
    if name == "pow":
        if len(args) != 2 and len(args) != 3:
            unsup("pow argument count")
        types: list[str] = []
        for arg in args:
            types.append(expr_type(m, env, arg))
        if "big" in types:
            return NumericCallPlan(args, types, "big", "big")
        if len(args) == 3:
            return NumericCallPlan(args, types, "widen_after_eval", IR_INT)
        return NumericCallPlan(args, types, "scalar", IR_FLOAT if IR_FLOAT in types else IR_INT)
    if name == "round":
        if len(args) == 0 or len(args) > 2:
            unsup("round argument count")
        # Query ndigits only after emitting the first argument.
        ty: str = expr_type(m, env, args[0])
        if ty == "big":
            return NumericCallPlan(args, [ty], "big", "big")
        if round_signed_input(args[0], ty):
            return NumericCallPlan(args, [ty], "signed", IR_INT)
        if ty == IR_FLOAT:
            return NumericCallPlan(args, [ty], "float", IR_INT if len(args) == 1 else IR_FLOAT)
        return NumericCallPlan(args, [ty], "reject", "")
    if len(args) != 1:
        unsup("abs argument count")
    return abs_call_plan(m.imports, args, expr_type(m, env, args[0]), False)


def abs_call_plan(imports: PyImportContext, args: list[Node], operand: str,
                  operator_form: bool) -> NumericCallPlan:
    # operator.abs retains its own query fallback and narrower integer contract.
    fallback: str = operand if operator_form else IR_INT
    if operand == "complex":
        return NumericCallPlan(args, [operand], "complex", IR_FLOAT)
    method: UnaryTarget = unary_target(imports, "__abs__", operand)
    if method.result != "" or method.error != "":
        plan: NumericCallPlan = NumericCallPlan(args, [operand], "method", method.result)
        plan.unary = method
        if plan.result == "":
            plan.result = fallback
        return plan
    if operand == IR_FLOAT or operand == "big":
        return NumericCallPlan(args, [operand], operand, operand)
    if operand == IR_INT or operand == IR_BOOL or (not operator_form and operand != "u64" and is_fixed_wide_ty(operand)):
        return NumericCallPlan(args, [operand], "signed", fallback)
    # Preserve the early query result; the emitter diagnoses after evaluation.
    return NumericCallPlan(args, [operand], "reject", fallback)


def emit_abs_plan(m: IrMod, f: IrFn, env: Env, absolute: NumericCallPlan, label: str) -> int:
    operand: Node = absolute.args[0]
    if absolute.action == "method":
        return emit_unary_target(m, f, env, operand, absolute.unary)
    av5: int = gen_expr(m, f, env, operand)
    if absolute.action == "complex":
        return e_call_rt(m, f, "pa_complex_abs", IR_FLOAT, [av5])
    if absolute.action == "big":
        r5b: int = e_call_rt(m, f, "pa_big_abs", "big", [av5])
        rc_temp_push(m, f, r5b)
        return r5b
    if absolute.action == IR_FLOAT:
        return e_call_rt(m, f, "pa_math_fabs", IR_FLOAT, [av5])
    if absolute.action == "reject":
        unsup(label + " on " + absolute.types[0])
    return e_call_rt(m, f, "pa_abs_i64", IR_INT, [av5])


def is_u64_const_leaf(n: Node) -> bool:
    # typecheck rewrites big u64 literals in big contexts to CK::Big
    # (unsigned decimal value; the bit pattern as i64 would be negative).
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return False
    inner: str = const_inner(n.head)
    if len(inner) > 3 and inner.endswith("u64"):
        return True
    return False
def gen_big_ann_value(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # AnnAssign big annotation uses syntax-level desugaring (fold_big_ann):
    #   * int literal -> Constant(big <positive decimal>);
    #   * negative literal -> UnaryOp(- Constant(big <abs>)) (then pa_big_neg);
    #   * unary plus literal -> Constant(big <positive decimal>).
    if is_int_const_leaf(n):
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if is_u64_const_leaf(n):
        # Big u64 literal under a big annotation is rewritten to CK::Big as an unsigned value.
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if n.kind == 'BIN' and n.head[0:8] == 'UnaryOp(' and len(n.kids) == 1 and is_int_const_leaf(n.kids[0]):
        op: str = head_args(n.head)
        lit: str = const_inner(n.kids[0].head)
        if op == '-':
            vb: int = e_const_big(m, f, big_norm_dec(lit))
            rb: int = e_call_rt(m, f, 'pa_big_neg', 'big', [vb])
            rc_temp_push(m, f, rb)
            return rb
        if op == '+':
            return e_const_big(m, f, big_norm_dec(lit))
    return gen_expr(m, f, env, n)
def gen_big_value(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Direct value of a typed literal targeting Big:
    #   * plain int literal -> const.big #decimal (ct->Big branch of lower_constant);
    #   * unary +/- int literal: only the unary node is typed, the operand stays int
    #     -> const.int then widen via pa_big_from_i64, negate via pa_big_neg;
    #   * other expressions -> normal gen_expr (caller coerces as needed).
    if is_int_const_leaf(n):
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if is_u64_const_leaf(n):
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if n.kind == 'BIN' and n.head[0:8] == 'UnaryOp(':
        op: str = head_args(n.head)
        if (op in ('-', '+')) and len(n.kids) == 1 and is_int_const_leaf(n.kids[0]):
            v: int = e_const_int(m, f, int(const_inner(n.kids[0].head)))
            bv: int = big_from_i64(m, f, v)
            if op == '-':
                r: int = e_call_rt(m, f, 'pa_big_neg', 'big', [bv])
                rc_temp_push(m, f, r)
                return r
            return bv
    return gen_expr(m, f, env, n)
