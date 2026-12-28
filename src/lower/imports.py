# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def imp_add_write(ci: Cls, names: list[str], tys: list[str], hint: list[int],
                  seq: list[int], nm: str, ty: str, ctx: str) -> None:
    if cls_field_find(ci, nm) >= 0:
        return
    if cls_method_find(ci, nm) >= 0:
        unsup("assignment to method " + ci.name + "." + nm)
    if ty == IR_NONE:
        ty = "unknown"
    i: int = 0
    while i < len(names):
        if names[i] == nm:
            # Empty list hole ("") with a concrete write takes the concrete type
            # (join list[hole] U list[T] = list[T]); two holes still await use-point backfill.
            if tys[i] == "" and ty != "":
                tys[i] = ty
                return
            # unknown write absorbs (None join / object domain); safe on both sides.
            if ty == "unknown":
                tys[i] = "unknown"
                return
            if tys[i] == "unknown":
                return
            if ty != "" and tys[i] != ty:
                unsup("implicit field " + ctx + " write-site type mismatch: " + tys[i] +
                      " / " + ty)
            return
        i += 1
    names.append(nm)
    tys.append(ty)
    hint.append(1)
    seq.append(len(names) - 1)


def imp_ann_ty(scope_ctx: PyImportContext, n: Node) -> str:
    # Safe decoding of local variable annotations (covers only ann_ty shapes; other forms return ""
    # = unknown, not fail-closed; the local name only needs a known type for implicit field inference).
    h: str = n.head
    if n.kind == "LEAF":
        if h == "Constant(None)":
            return IR_NONE
        if h.startswith("Name("):
            nm: str = head_args(h)
            if nm == "int":
                return IR_INT
            if nm == "bool":
                return IR_BOOL
            if nm == "str":
                return IR_STR
            if nm == "float":
                return IR_FLOAT
            if nm == "bytes":
                return "bytes"
            if nm == "u64":
                return "u64"
            if nm == "big":
                return "big"
            if ty_is_cls(scope_ctx, nm):
                return nm
        return ""
    if n.kind != "BIN" or n.head != "Subscript":
        return ""
    if not is_name_expr(n.kids[0]):
        return ""
    cn: str = head_args(n.kids[0].head)
    if cn == "list":
        et: str = imp_ann_ty(scope_ctx, n.kids[1])
        if et == "" or et == IR_NONE:
            return ""
        return "list[" + et + "]"
    if cn == "dict":
        tk: Node = n.kids[1]
        if tk.kind != "SEQ" or tk.head != "Tuple" or len(tk.kids) != 2:
            return ""
        kt: str = imp_ann_ty(scope_ctx, tk.kids[0])
        vt: str = imp_ann_ty(scope_ctx, tk.kids[1])
        if kt != IR_STR or vt == "" or vt == IR_NONE:
            return ""
        if vt != IR_INT and vt != IR_BOOL and vt != IR_STR and not ty_is_cls(scope_ctx, vt):
            return ""
        return "dict[" + kt + ", " + vt + "]"
    if cn == "tuple":
        tk2: Node = n.kids[1]
        parts: list[Node] = []
        if tk2.kind == "SEQ" and tk2.head == "Tuple":
            parts = tk2.kids
        else:
            parts.append(tk2)
        txt: str = "tuple["
        i: int = 0
        while i < len(parts):
            et2: str = imp_ann_ty(scope_ctx, parts[i])
            if et2 == "" or et2 == IR_NONE:
                return ""
            if i > 0:
                txt += ", "
            txt += et2
            i += 1
        return txt + "]"
    return ""


def imp_scan_stmts(imports_ctx: PyImportContext, stmts: list[Node], ci: Cls, pn: list[str], pt: list[str],
                   ns: list[str], ts: list[str], names: list[str],
                   tys: list[str], hint: list[int], seq: list[int]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                vty: str = ""
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg: Node = st.groups[j].kids[0]
                        at: str = attr_self_name(tg)
                        if at != "" and cls_field_find(ci, at) < 0:
                            # self.x: T already provides layout; reassignment is checked against T in
                            # gen_assign_attr and no longer requires RHS inference by the prescan subset.
                            field_i: int = imp_env_find(names, at)
                            if field_i >= 0 and hint[field_i] == 2:
                                j += 1
                                continue
                            if vty == "":
                                if cls_method_find(ci, at) >= 0:
                                    unsup("assignment to method " + ci.name +
                                          "." + at)
                                vty = imp_rhs_ty(imports_ctx, grp(st, "value:")[0], pn, pt,
                                                 ns, ts, ci, names, tys,
                                                 ci.name + "." + at)
                            imp_add_write(ci, names, tys, hint, seq, at, vty,
                                          ci.name + "." + at)
                    j += 1
                # Only empty lists may defer typing; the empty string from a failed polymorphic local join still rejects.
                rhs: Node = grp(st, "value:")[0]
                vt: str = imp_use_expr_ty(imports_ctx, rhs, pn, pt, ns, ts)
                if rhs.kind == "SEQ" and rhs.head == "List" and len(rhs.kids) == 0:
                    vt = "list[]"
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2: Node = st.groups[j].kids[0]
                        if is_name_expr(tg2):
                            imp_env_set(ns, ts, head_args(tg2.head), vt)
                    j += 1
            elif h == "AnnAssign":
                # Local annotation binding (e.g. UMap.rehash nb: list[int]).
                tg0: Node = grp(st, "target:")[0]
                if is_name_expr(tg0):
                    ag0: list[Node] = maybe_grp(st, "annotation:")
                    ty0: str = ""
                    if len(ag0) == 1:
                        ty0 = imp_ann_ty(imports_ctx, ag0[0])
                    imp_env_set(ns, ts, head_args(tg0.head), ty0)
                at2: str = attr_self_name(grp(st, "target:")[0])
                if at2 != "" and cls_field_find(ci, at2) < 0 and cls_method_find(ci, at2) < 0:
                    ty2: str = ann_ty(imports_ctx, grp(st, "annotation:")[0])
                    if sup_ty(imports_ctx, ty2) == 0:
                        unsup("implicit field " + ci.name + "." + at2 +
                              " annotation " + ty2)
                    imp_add_write(ci, names, tys, hint, seq, at2, ty2,
                                  ci.name + "." + at2)
                    hint[imp_env_find(names, at2)] = 2  # Annotated; distinguishes only during prescan.
            elif h == "AugAssign":
                at3: str = attr_self_name(grp(st, "target:")[0])
                if at3 != "" and cls_field_find(ci, at3) < 0:
                    found3: bool = False
                    for item in names:
                        if item == at3:
                            found3 = True
                    if not found3:
                        unsup("implicit field " + ci.name + "." + at3 +
                              " first write is AugAssign (read-site type not modeled)")
        if k == "FUNCDEF":
            i += 1
            continue
        j2: int = 0
        while j2 < len(st.groups):
            lab: str = st.groups[j2].label
            if lab in ("body:", "orelse:"):
                imp_scan_stmts(imports_ctx, st.groups[j2].kids, ci, pn, pt, ns, ts,
                               names, tys, hint, seq)
            j2 += 1
        i += 1


def imp_mark_ext_target(kids: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(kids):
        t: Node = kids[i]
        if is_attribute_expr(t):
            b: Node = t.kids[0]
            if not (b.kind == "LEAF" and b.head == "Name(self)"):
                out.append(t.head[11:len(t.head) - 1])
        elif t.kind == "SEQ" or (t.kind == "BIN" and t.head == "Tuple"):
            imp_mark_ext_target(t.kids, out)
        i += 1


def imp_collect_ext(stmts: list[Node], out: list[str]) -> None:
    # Module-wide external field writes (receiver is not literal self) -> mark bad, skip inference.
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        imp_mark_ext_target(st.groups[j].kids, out)
                    j += 1
            elif h == "AnnAssign":
                imp_mark_ext_target(grp(st, "target:"), out)
            elif h == "AugAssign":
                imp_mark_ext_target(grp(st, "target:"), out)
        if k in ("FUNCDEF", "CLASSDEF"):
            j2: int = 0
            while j2 < len(st.groups):
                if st.groups[j2].label == "body:":
                    imp_collect_ext(st.groups[j2].kids, out)
                j2 += 1
        elif k in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            j3: int = 0
            while j3 < len(st.groups):
                lab3: str = st.groups[j3].label
                if lab3 in ("", "body:", "orelse:"):
                    imp_collect_ext(st.groups[j3].kids, out)
                j3 += 1
        i += 1


def imp_name_in(ns: list[str], nm: str) -> bool:
    return nm in ns


def imp_sort_names(ns: list[str]) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(ns):
        j: int = 0
        while j < len(out) and out[j] < ns[i]:
            j += 1
        out.append("")
        k: int = len(out) - 1
        while k > j:
            out[k] = out[k - 1]
            k -= 1
        out[j] = ns[i]
        i += 1
    return out


def imp_scan_class(imports_ctx: PyImportContext, ci: Cls, ext: list[str]) -> None:
    # First pass: collect write-site evidence. An empty list initializer is a type hole (ty=""),
    # backfilled from use points by imp_infer_holes, then finalized in imp_layout_class.
    names: list[str] = []
    tys: list[str] = []
    hint: list[int] = []
    seq: list[int] = []
    j: int = 0
    while j < len(ci.method_defs):
        # Per-method local name type table (beyond the param list).
        ns: list[str] = []
        ts: list[str] = []
        imp_scan_stmts(imports_ctx, grp(ci.method_defs[j], "body:"), ci, ci.method_pnames[j],
                       ci.method_ptys[j], ns, ts, names, tys, hint, seq)
        j += 1
    if not names:
        return
    i: int = 0
    while i < len(names):
        if hint[i] == 2:
            hint[i] = 1
        if tys[i] == "":
            hint[i] = 0
        elif imp_ty_ok(imports_ctx, tys[i]) == 0:
            hint[i] = 0
        if imp_name_in(ext, names[i]):
            hint[i] = 0
        i += 1
    ci.imp_names = names
    ci.imp_tys = tys
    ci.imp_hint = hint
    ci.imp_seq = seq


def imp_layout_class(ci: Cls) -> None:
    names: list[str] = ci.imp_names
    if not names:
        return
    tys: list[str] = ci.imp_tys
    hint: list[int] = ci.imp_hint
    seq: list[int] = ci.imp_seq
    # Layout: explicit fields (existing) -> inferable implicit fields (lexicographic) -> non-inferable (first-write order).
    hn: list[str] = []
    i: int = 0
    while i < len(names):
        if hint[i] == 1:
            hn.append(names[i])
        i += 1
    hn = imp_sort_names(hn)
    i = 0
    while i < len(hn):
        k: int = 0
        while names[k] != hn[i]:
            k += 1
        if cls_field_find(ci, names[k]) < 0:
            ci.fields.append(names[k])
            ci.field_tys.append(tys[k])
        i += 1
    i = 0
    while i < len(seq):
        k2: int = seq[i]
        if hint[k2] == 0:
            if cls_field_find(ci, names[k2]) < 0:
                ci.fields.append(names[k2])
                ci.field_tys.append(tys[k2])
        i += 1

# Use-point backfill of implicit-field empty-list type holes.
# Matches typecheck: `self.x = []` starts as list[fresh_hole]; use points (append arg /
# element write) fill the hole in place; this is a single-pass static approximation that scans
# all class methods and module functions for append-arg type evidence; unique evidence -> list[T],
# no evidence or inconsistent (polymorphic) evidence -> fail-closed.
def imp_init_fn_table(imports_ctx: PyImportContext, body: list[Node]) -> None:
    # Field inference runs before full signatures exist. Preserve first binding.
    imports_ctx.declared_returns.clear()
    for st in body:
        if st.kind == "FUNCDEF":
            name: str = head_args(st.head)
            if name not in imports_ctx.declared_returns:
                imports_ctx.declared_returns[name] = imports_ctx.semantic.types.intern(ret_ty(imports_ctx, st))

def imp_cls_index(scope_ctx: PyImportContext, name: str) -> int:
    i: int = 0
    while i < len(scope_ctx.registry.items):
        if scope_ctx.registry.items[i].name == name:
            return i
        i += 1
    return -1


def imp_env_find(ns: list[str], nm: str) -> int:
    for i, item in enumerate(ns):
        if item == nm:
            return i
    return -1

def imp_env_set(ns: list[str], ts: list[str], nm: str, ty: str) -> None:
    # Use-point local name type table: same-type rebinding is kept; different/unknown type -> unknown
    # (conservative: later evidence is ignored, fail-closed).
    i: int = imp_env_find(ns, nm)
    if i < 0:
        ns.append(nm)
        ts.append(ty)
        return
    if ts[i] != ty:
        ts[i] = ""


def imp_use_call_ty(imports_ctx: PyImportContext, n: Node, pn: list[str],
                    pt: list[str], ns: list[str], ts: list[str]) -> str:
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    attr: str = ""
    bty: str = ""
    ci: int = -1
    mi: int = -1
    cnm: str = ""
    if is_attribute_expr(fn0):
        attr = fn0.head[11:len(fn0.head) - 1]
        if is_sys_mod(fn0.kids[0]):
            return ""
        bty = imp_use_expr_ty(imports_ctx, fn0.kids[0], pn, pt, ns, ts)
        if bty == IR_STR:
            if attr == "encode":
                return "bytes"
            return ""
        if bty == "bytes":
            if attr == "decode":
                return IR_STR
            return ""
        ci = imp_cls_index(imports_ctx, bty)
        if ci < 0:
            return ""
        mi = cls_method_find(imports_ctx.registry.items[ci], attr)
        if mi < 0:
            return ""
        return imports_ctx.registry.items[ci].method_rets[mi]
    if not is_name_expr(fn0):
        return ""
    cnm = head_args(fn0.head)
    if imp_cls_index(imports_ctx, cnm) >= 0:
        return cnm
    if cnm == "len" or cnm == "ord" or cnm == "int":
        return IR_INT
    if cnm == "float":
        return IR_FLOAT
    if cnm == "str" or cnm == "chr" or cnm == "repr" or cnm == "format":
        return IR_STR
    if cnm == "open":
        return IR_FILE
    if cnm == "list":
        args0: list[Node] = maybe_grp(n, "args:")
        if len(args0) == 1:
            at0: str = imp_use_expr_ty(imports_ctx, args0[0], pn, pt, ns, ts)
            if at0 == IR_STR:
                return "list[str]"
            if ty_is_list_ty(at0) == 1:
                return at0
        return ""
    type_id: int = imports_ctx.declared_returns.get(cnm, -1)
    if type_id < 0:
        return ""
    return imports_ctx.semantic.types.nodes[type_id].text


def imp_branch_ty(a: str, b: str) -> str:
    # Prescan admits only identical branches and bool/int promotion.
    if a == b:
        return a
    if a in (IR_INT, IR_BOOL) and b in (IR_INT, IR_BOOL):
        return IR_INT
    return ""


def imp_binary_ty(imports_ctx: PyImportContext, op: str, lt: str, rt: str) -> str:
    # Keep the evidence domain narrow; use the normal operator decision inside it.
    if op == "+" and lt == IR_STR and rt == IR_STR:
        return IR_STR
    if is_num_ty(lt) == 1 and is_num_ty(rt) == 1:
        return binary_type(imports_ctx, op, lt, rt)
    return ""


def imp_use_expr_ty(imports_ctx: PyImportContext, n: Node, pn: list[str],
                    pt: list[str], ns: list[str], ts: list[str]) -> str:
    # Minimal static type for use-point scanning (only for append-arg evidence; "" if unknown).
    k: str = n.kind
    h: str = ""
    nm: str = ""
    i: int = 0
    inner: str = ""
    c0: str = ""
    c1: str = ""
    et: str = ""
    ti: str = ""
    op: str = ""
    lt: str = ""
    rt: str = ""
    bt: str = ""
    attr: str = ""
    bt2: str = ""
    op2: str = ""
    ot: str = ""
    t0: str = ""
    t1: str = ""
    t2: str = ""
    fi2: int = -1
    if k == "LEAF":
        h = n.head
        if h[0:5] == "Name(":
            nm = head_args(h)
            if nm == "True" or nm == "False":
                return IR_BOOL
            i = 0
            while i < len(pn):
                if pn[i] == nm:
                    return pt[i] if pt[i] != "" else "unknown"
                i += 1
            i = imp_env_find(ns, nm)
            if i >= 0:
                return ts[i]
            return ""
        if h[0:9] == "Constant(":
            inner = const_inner(h)
            if inner == "True" or inner == "False":
                return IR_BOOL
            if inner == "None":
                return IR_NONE
            if node_has_label(n, "float"):
                return IR_FLOAT
            if node_has_label(n, "complex"):
                return "complex"
            if len(inner) > 0:
                c0 = inner[0]
                if c0 == chr(34) or c0 == chr(39):
                    return IR_STR
            if len(inner) > 1 and inner[0] == "b":
                c1 = inner[1]
                if c1 == chr(34) or c1 == chr(39):
                    return "bytes"
            if inner[0:4] == "big ":
                return "big"
            if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
                return "u64"
            if inner.find(".") >= 0:
                return ""
            return IR_INT
        return ""
    if k == "SEQ" and n.head == "List":
        if len(n.kids) == 0:
            return ""
        et = imp_use_expr_ty(imports_ctx, n.kids[0], pn, pt, ns, ts)
        if et == "":
            return ""
        i = 1
        while i < len(n.kids):
            ti = imp_use_expr_ty(imports_ctx, n.kids[i], pn, pt, ns, ts)
            if ti == et:
                i += 1
                continue
            if (et == IR_INT and ti == IR_BOOL) or (et == IR_BOOL and ti == IR_INT):
                et = IR_INT
            else:
                return ""
            i += 1
        return "list[" + et + "]"
    if k == "SEQ" and n.head == "JoinedStr":
        return IR_STR
    if k == "CMP":
        return IR_BOOL
    if k == "CALL":
        return imp_use_call_ty(imports_ctx, n, pn, pt, ns, ts)
    if k == "BIN":
        h = n.head
        if h[0:6] == "BinOp(":
            op = head_args(h)
            lt = imp_use_expr_ty(imports_ctx, n.kids[0], pn, pt, ns, ts)
            rt = imp_use_expr_ty(imports_ctx, n.kids[1], pn, pt, ns, ts)
            return imp_binary_ty(imports_ctx, op, lt, rt)
        if h == "Subscript":
            bt = imp_use_expr_ty(imports_ctx, n.kids[0], pn, pt, ns, ts)
            return imports_ctx.semantic.types.subscript_result(bt, is_slice_node(n.kids[1]))
        if h[0:11] == "Attribute(.":
            attr = h[11:len(h) - 1]
            if is_sys_mod(n.kids[0]):
                if attr == "argv":
                    return "list[str]"
                if attr == "stdout" or attr == "stderr" or attr == "stdin":
                    return IR_FILE
                return ""
            bt2 = imp_use_expr_ty(imports_ctx, n.kids[0], pn, pt, ns, ts)
            i = imp_cls_index(imports_ctx, bt2)
            if i < 0:
                return ""
            fi2 = cls_field_find(imports_ctx.registry.items[i], attr)
            if fi2 < 0:
                return ""
            return imports_ctx.registry.items[i].field_tys[fi2]
        if h[0:8] == "UnaryOp(":
            op2 = head_args(h)
            if op2 == "not":
                return IR_BOOL
            ot = imp_use_expr_ty(imports_ctx, n.kids[0], pn, pt, ns, ts)
            if op2 == "-":
                if ot == IR_FLOAT:
                    return IR_FLOAT
                if is_num_ty(ot) == 1:
                    return IR_INT
                return ""
            if op2 == "~":
                if is_num_ty(ot) == 1:
                    return IR_INT
                return ""
            return ""
        if h[0:7] == "BoolOp(":
            t0 = imp_use_expr_ty(imports_ctx, n.kids[0], pn, pt, ns, ts)
            if t0 != IR_INT and t0 != IR_BOOL and t0 != IR_STR and t0 != IR_FLOAT:
                return ""
            i = 1
            while i < len(n.kids):
                ti = imp_use_expr_ty(imports_ctx, n.kids[i], pn, pt, ns, ts)
                if ti == t0:
                    i += 1
                    continue
                if (ti == IR_INT or ti == IR_BOOL) and (t0 == IR_INT or t0 == IR_BOOL):
                    t0 = IR_INT
                else:
                    return ""
                i += 1
            return t0
        return ""
    if k == "LABELED" and n.head == "IfExp":
        t1 = imp_use_expr_ty(imports_ctx, grp(n, "body:")[0], pn, pt, ns, ts)
        t2 = imp_use_expr_ty(imports_ctx, grp(n, "orelse:")[0], pn, pt, ns, ts)
        return imp_branch_ty(t1, t2)
    return ""


def imp_body_label(lab: str) -> bool:
    if lab in ("body:", "orelse:", "finally:"):
        return True
    if len(lab) > 7 and lab.startswith("except "):
        return True
    return False


def imp_hole_find(scope_ctx: PyImportContext, bty: str, fname: str, hci: list[int], hfi: list[int]) -> int:
    ci_i: int = imp_cls_index(scope_ctx, bty)
    if ci_i < 0:
        return -1
    j: int = 0
    while j < len(scope_ctx.registry.items[ci_i].imp_names):
        if scope_ctx.registry.items[ci_i].imp_names[j] == fname and scope_ctx.registry.items[ci_i].imp_tys[j] == "":
            for h, item in enumerate(hci):
                if item == ci_i and hfi[h] == j:
                    return h
            return -1
        j += 1
    return -1


def imp_hole_note(cand: list[str], multi: list[int], h: int, ty: str) -> None:
    if ty == "":
        return
    if ty == IR_NONE:
        multi[h] = 1
        return
    if cand[h] == "":
        cand[h] = ty
        return
    if cand[h] != ty:
        multi[h] = 1


def imp_hole_walk(imports_ctx: PyImportContext, n: Node, pn: list[str],
                  pt: list[str], ns: list[str], ts: list[str], hci: list[int],
                  hfi: list[int], cand: list[str], multi: list[int]) -> None:
    k: str = n.kind
    fk: list[Node] = []
    at: str = ""
    recv: Node = Node()
    fnm: str = ""
    bty: str = ""
    hi: int = -1
    args: list[Node] = []
    aty: str = ""
    i: int = 0
    j: int = 0
    if k == "CALL":
        fk = maybe_grp(n, "func:")
        if len(fk) == 1 and is_attribute_expr(fk[0]):
            at = fk[0].head[11:len(fk[0].head) - 1]
            if at == "append":
                recv = fk[0].kids[0]
                if is_attribute_expr(recv):
                    fnm = recv.head[11:len(recv.head) - 1]
                    bty = imp_use_expr_ty(imports_ctx, recv.kids[0], pn, pt, ns, ts)
                    hi = imp_hole_find(imports_ctx, bty, fnm, hci, hfi)
                    if hi >= 0:
                        args = maybe_grp(n, "args:")
                        if len(args) == 1:
                            aty = imp_use_expr_ty(imports_ctx, args[0], pn, pt, ns, ts)
                            imp_hole_note(cand, multi, hi, aty)
    i = 0
    while i < len(n.groups):
        if not imp_body_label(n.groups[i].label):
            j = 0
            while j < len(n.groups[i].kids):
                imp_hole_walk(imports_ctx, n.groups[i].kids[j], pn, pt, ns, ts,
                              hci, hfi, cand, multi)
                j += 1
        i += 1
    i = 0
    while i < len(n.kids):
        imp_hole_walk(imports_ctx, n.kids[i], pn, pt, ns, ts, hci, hfi, cand,
                      multi)
        i += 1


def imp_hole_scan_stmts(imports_ctx: PyImportContext, stmts: list[Node], pn: list[str], pt: list[str],
                        ns: list[str], ts: list[str], hci: list[int],
                        hfi: list[int], cand: list[str],
                        multi: list[int], top: int) -> None:
    # top=1: module top-level statements (uses the global name type table; function/class bodies are scanned separately).
    i: int = 0
    j: int = 0
    j2: int = 0
    st: Node = Node()
    k: str = ""
    h: str = ""
    tg: Node = Node()
    ag: list[Node] = []
    ty0: str = ""
    vals: list[Node] = []
    vty: str = ""
    tg2: Node = Node()
    ig: list[Node] = []
    tty: str = ""
    ity: str = ""
    tgs: list[Node] = []
    while i < len(stmts):
        st = stmts[i]
        k = st.kind
        if top == 1 and (k == "FUNCDEF" or k == "CLASSDEF"):
            i += 1
            continue
        if k == "LABELED":
            h = st.head
            if h == "AnnAssign":
                tg = grp(st, "target:")[0]
                if is_name_expr(tg):
                    ag = maybe_grp(st, "annotation:")
                    ty0 = ""
                    if len(ag) == 1:
                        ty0 = ann_ty(imports_ctx, ag[0])
                    imp_env_set(ns, ts, head_args(tg.head), ty0)
            elif h == "Assign":
                vals = grp(st, "value:")
                vty = imp_use_expr_ty(imports_ctx, vals[0], pn, pt, ns, ts)
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2 = st.groups[j].kids[0]
                        if is_name_expr(tg2):
                            imp_env_set(ns, ts, head_args(tg2.head), vty)
                    j += 1
        elif k == "FOR":
            ig = maybe_grp(st, "iter:")
            tty = ""
            if len(ig) == 1:
                ity = imp_use_expr_ty(imports_ctx, ig[0], pn, pt, ns, ts)
                if ity == IR_STR:
                    tty = IR_STR
                else:
                    tty = container_elem_ty(imports_ctx, ity)
                # Module chain: bytes iteration yields single-byte ints (evidence for hashlib/hmac
                # `for b in data: self.data.append(b)` implicit field hole).
                if ity == "bytes":
                    tty = IR_INT
            tgs = maybe_grp(st, "target:")
            if len(tgs) == 1 and is_name_expr(tgs[0]):
                imp_env_set(ns, ts, head_args(tgs[0].head), tty)
        imp_hole_walk(imports_ctx, st, pn, pt, ns, ts, hci, hfi, cand, multi)
        j2 = 0
        while j2 < len(st.groups):
            if imp_body_label(st.groups[j2].label):
                imp_hole_scan_stmts(imports_ctx, st.groups[j2].kids, pn, pt, ns, ts, hci,
                                    hfi, cand, multi, 0)
            j2 += 1
        i += 1


def imp_hole_scan_all(m: IrMod, body: list[Node], hci: list[int],
                      hfi: list[int], cand: list[str],
                      multi: list[int]) -> None:
    # Use-point scan for implicit field type holes (all class methods + module functions + module top level).
    i: int = 0
    j: int = 0
    ci: Cls = Cls(-1, "")
    ns: list[str] = []
    ts: list[str] = []
    st: Node = Node()
    ns2: list[str] = []
    ts2: list[str] = []
    imp_init_fn_table(m.imports, body)
    i = 0
    while i < len(m.imports.registry.items):
        ci = m.imports.registry.items[i]
        j = 0
        while j < len(ci.method_defs):
            ns = []
            ts = []
            imp_hole_scan_stmts(m.imports, grp(ci.method_defs[j], "body:"),
                                ci.method_pnames[j], ci.method_ptys[j],
                                ns, ts, hci, hfi, cand, multi, 0)
            j += 1
        i += 1
    i = 0
    while i < len(body):
        st = body[i]
        if st.kind == "FUNCDEF":
            ns2 = []
            ts2 = []
            fim: int = fn_find(m, head_args(st.head))
            if fim > 0:
                imp_hole_scan_stmts(m.imports, grp(st, "body:"), abi_param_names(st),
                                    m.fn_info[fim - 1].params, ns2, ts2, hci, hfi,
                                    cand, multi, 0)
        i += 1
    ns3: list[str] = []
    ts3: list[str] = []
    imp_hole_scan_stmts(m.imports, body, [], [], ns3, ts3, hci, hfi, cand, multi, 1)


def imp_infer_holes(m: IrMod, body: list[Node], ext: list[str]) -> None:
    # Backfill empty-list implicit field holes: scan all module use points, fill only on unique monomorphic evidence.
    hci: list[int] = []
    hfi: list[int] = []
    cand: list[str] = []
    multi: list[int] = []
    i: int = 0
    j: int = 0
    h: int = 0
    ci2: Cls = Cls(-1, "")
    j2: int = 0
    nm: str = ""
    ctx: str = ""
    while i < len(m.imports.registry.items):
        j = 0
        while j < len(m.imports.registry.items[i].imp_tys):
            if m.imports.registry.items[i].imp_tys[j] == "":
                hci.append(i)
                hfi.append(j)
                cand.append("")
                multi.append(0)
            j += 1
        i += 1
    if not hci:
        return
    imp_hole_scan_all(m, body, hci, hfi, cand, multi)
    h = 0
    while h < len(hci):
        ci2 = m.imports.registry.items[hci[h]]
        j2 = hfi[h]
        nm = ci2.imp_names[j2]
        ctx = "implicit field " + ci2.name + "." + nm + " = []"
        if multi[h] == 1:
            unsup(ctx + " type hole polymorphism (element types differ at use sites; fail-closed)")
        if cand[h] == "":
            unsup(ctx + " type hole has no use-site evidence (append/element use not modeled; fail-closed)")
        if cand[h] != "unknown" and imp_ty_ok(m.imports, cand[h]) == 0:
            unsup(ctx + " type hole element type unsupported: " + cand[h])
        ci2.imp_tys[j2] = "list[" + cand[h] + "]"
        if imp_name_in(ext, nm):
            ci2.imp_hint[j2] = 0
        else:
            ci2.imp_hint[j2] = 1
        h += 1



def imp_field_hole_ann(n: Node) -> str:
    # Bare container annotation hole shape on class fields: list/dict (incl. capitalized aliases) ->
    # base container name; anything else (parameterized containers, scalars, class names) returns "".
    if is_name_expr(n):
        nm: str = head_args(n.head)
        if nm in ("list", "List"):
            return "list"
        if nm in ("dict", "Dict"):
            return "dict"
        if nm in ("set", "Set"):
            return "set"
    return ""


def imp_field_hole_dirty(n: Node, fname: str) -> bool:
    # Whether an explicitly bare-annotated field is overwritten by a whole non-empty list literal:
    # such write evidence is outside the append scan, so backfilling from append alone could treat
    # a list[int] assignment as list[T] (silent runtime wrong value); keep the original annotation.
    k: str = n.kind
    if k == "LABELED" and (n.head == "Assign" or n.head[0:10] == "AugAssign("):
        j: int = 0
        while j < len(n.groups):
            if n.groups[j].label == "target:":
                tg: Node = n.groups[j].kids[0]
                if attr_self_name(tg) == fname:
                    if n.head != "Assign":
                        return True
                    vg: list[Node] = maybe_grp(n, "value:")
                    if len(vg) != 1:
                        return True
                    v: Node = vg[0]
                    if not (v.kind == "SEQ" and v.head == "List" and len(v.kids) == 0):
                        return True
            j += 1
    if k in ("FUNCDEF", "CLASSDEF"):
        return False
    i: int = 0
    while i < len(n.kids):
        if imp_field_hole_dirty(n.kids[i], fname):
            return True
        i += 1
    j = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            if imp_field_hole_dirty(gk[ii], fname):
                return True
            ii += 1
        j += 1
    return False
# lang_gaps mode (matches the reference lang_gaps decision).

def imp_fill_field_holes(m: IrMod, body: list[Node]) -> None:
    # Element hole backfill for explicitly bare container annotation fields (`items: list`).
    # typecheck treats a bare list annotation as a fresh hole converged by same-class
    # append/insert/extend use points (field read isolation: earlier-defined methods read,
    # later-defined write). Reuse the implicit field hole scanner: temporarily register the field
    # in the imp_* tables (ty=""), scan all module use points, write back to field_tys, then
    # remove the temporary entry (layout already has this explicit field, so do not append again).
    # Missing/polymorphic evidence or a whole-value overwrite keeps list[unknown] without a global
    # compile rejection.
    hint_ci: list[int] = []
    hint_nm: list[str] = []
    hint_fi: list[int] = []
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            ci_i: int = cls_find(m.imports, head_args(st.head))
            if ci_i >= 0:
                bs: list[Node] = grp(st, "body:")
                j: int = 0
                while j < len(bs):
                    b: Node = bs[j]
                    if b.kind == "LABELED" and b.head == "AnnAssign":
                        ag: list[Node] = maybe_grp(b, "annotation:")
                        tg: list[Node] = grp(b, "target:")
                        hole_ok: bool = False
                        if len(ag) == 1 and len(tg) == 1:
                            if imp_field_hole_ann(ag[0]) == "list":
                                if (tg[0].kind == "LEAF" and
                                        tg[0].head[0:5] == "Name("):
                                    hole_ok = True
                        if hole_ok:
                            nm0: str = head_args(tg[0].head)
                            fi0: int = cls_field_find(m.imports.registry.items[ci_i], nm0)
                            if (fi0 >= 0 and
                                    m.imports.registry.items[ci_i].field_tys[fi0] == "list[unknown]"):
                                dirty: bool = False
                                mj: int = 0
                                while mj < len(m.imports.registry.items[ci_i].method_defs):
                                    bst: list[Node] = grp(
                                        m.imports.registry.items[ci_i].method_defs[mj], "body:")
                                    bk: int = 0
                                    while bk < len(bst):
                                        if imp_field_hole_dirty(bst[bk], nm0):
                                            dirty = True
                                        bk += 1
                                    mj += 1
                                if not dirty:
                                    hint_ci.append(ci_i)
                                    hint_nm.append(nm0)
                                    hint_fi.append(fi0)
                                    m.imports.registry.items[ci_i].imp_names.append(nm0)
                                    m.imports.registry.items[ci_i].imp_tys.append("")
                                    m.imports.registry.items[ci_i].imp_hint.append(1)
                                    m.imports.registry.items[ci_i].imp_seq.append(
                                        len(m.imports.registry.items[ci_i].imp_names) - 1)
                    j += 1
        i += 1
    if not hint_ci:
        return
    hci: list[int] = []
    hfi: list[int] = []
    cand: list[str] = []
    multi: list[int] = []
    i = 0
    while i < len(hint_ci):
        ci3: Cls = m.imports.registry.items[hint_ci[i]]
        p: int = 0
        while p < len(ci3.imp_names):
            if ci3.imp_names[p] == hint_nm[i] and ci3.imp_tys[p] == "":
                hci.append(hint_ci[i])
                hfi.append(p)
                cand.append("")
                multi.append(0)
            p += 1
        i += 1
    if not hci:
        return
    imp_hole_scan_all(m, body, hci, hfi, cand, multi)
    i = 0
    while i < len(hint_ci):
        if multi[i] == 0 and cand[i] != "":
            if cand[i] == "unknown" or imp_ty_ok(m.imports, cand[i]) == 1:
                m.imports.registry.items[hint_ci[i]].field_tys[hint_fi[i]] = "list[" + cand[i] + "]"
        i += 1
    # Remove temporary hole entries in reverse order (deletion only shifts later indices).
    i = len(hint_ci) - 1
    while i >= 0:
        ci4: Cls = m.imports.registry.items[hint_ci[i]]
        p2: int = 0
        while p2 < len(ci4.imp_names):
            if ci4.imp_names[p2] == hint_nm[i]:
                ci4.imp_names.pop(p2)
                ci4.imp_tys.pop(p2)
                ci4.imp_hint.pop(p2)
                ci4.imp_seq.pop(p2)
                break
            p2 += 1
        i -= 1


# Criterion: a top-level ClassDef decorator is dataclass-shaped (Name(dataclass) /
# Attribute(.*.dataclass) / a Call of either) in a project file (not a stdlib path). Only the
# decorator criterion is replicated here (no stdlib path exemption). When matched:
# explicit PYADAMAS_LANG_GAPS takes precedence over on-demand mode and forces tags via tt_compute.
LG_FUNC_TY: str = "func(unknown=?, **unknown) -> unknown"
LG_DC_NAME: str = "dataclass"

def tt_env() -> int:
    # PYADAMAS_TYPE_TAGS tri-state: 1 force on / 0 force off / unset -1.
    v = os.getenv("PYADAMAS_TYPE_TAGS")
    if v == None:
        return -1
    # Narrow to str before literal comparison: Optional[str] == literal lowers to str | None
    # cmp.eq pointer comparison, while a static str compares contents.
    v2: str = v
    if v2 == "1":
        return 1
    if v2 == "0":
        return 0
    return -1

def tt_compute(m: IrMod, srcpath: str, program_tags: int) -> int:
    # type_tags priority (single module = p.order single-element rule): lang_gaps forced on >
    # env=1 > env=0 > source on-demand. The on-demand criterion matches type_tags: the source
    # contains isinstance (not AST-based; comments/strings also enable it; a false positive only
    # adds a tag word to unknown values).
    if m.facts.language_gaps == 1 or program_tags == 1:
        return 1
    e: int = tt_env()
    if e >= 0:
        return e
    src: str = read_source(srcpath)
    if src.find("isinstance") >= 0:
        return 1
    return 0

def lg_is_dc_dec(d: Node) -> bool:
    # Decorator expression -> is it dataclass (bare name, dotted member, or a call of either).
    n: Node = d
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) != 1:
            return False
        n = fk[0]
    if is_name_expr(n):
        return head_args(n.head) == LG_DC_NAME
    if is_attribute_expr(n):
        if n.head[11:len(n.head) - 1] == LG_DC_NAME:
            return True
    return False

def lg_module_uses_dataclass(body: list[Node]) -> int:
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        # Traceback extraction requires capture in the entry module, not only
        # the imported module. An explicit PYADAMAS_LANG_GAPS still wins.
        if st.kind == "LEAF" and (st.head == "ImportFrom(traceback)" or st.head == "Import traceback"):
            return 1
        if st.kind == "CLASSDEF":
            j: int = 0
            while j < len(st.dec_exprs):
                if lg_is_dc_dec(st.dec_exprs[j]):
                    return 1
                j += 1
        i += 1
    return 0

def lg_setup(m: IrMod, body: list[Node], srcpath: str, program_tags: int) -> None:
    override = os.getenv("PYADAMAS_LANG_GAPS")
    if override == None:
        m.facts.language_gaps = lg_module_uses_dataclass(body)
    else:
        flag: str = override
        m.facts.language_gaps = 0 if flag == "0" else 1
    m.facts.type_tags = tt_compute(m, srcpath, program_tags)

def lg_func_ty() -> str:
    return LG_FUNC_TY

