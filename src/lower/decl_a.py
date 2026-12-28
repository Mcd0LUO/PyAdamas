# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def fill_bare_list_holes(m: IrMod, body: list[Node]) -> None:
    fns: list[Node] = []
    bare_p: list[list[int]] = []
    bare_r: list[int] = []
    anymark: bool = False
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "FUNCDEF":
            fns.append(st)
            fi: int = fn_find(m, head_args(st.head))
            while len(bare_p) < fi:
                bare_p.append([])
                bare_r.append(0)
            if fi > 0:
                pos: int = 0
                ai: int = 0
                while ai < len(st.args_info):
                    a: ArgRec = st.args_info[ai]
                    if a.kind == "posonly" or a.kind == "arg":
                        while len(bare_p[fi - 1]) <= pos:
                            bare_p[fi - 1].append(0)
                        if hole_is_bare_list(a.ann):
                            bare_p[fi - 1][pos] = 1
                            anymark = True
                        pos += 1
                    ai += 1
                rg: list[Node] = maybe_grp(st, "returns:")
                if len(rg) > 0 and hole_is_bare_list(rg[0]):
                    bare_r[fi - 1] = 1
                    anymark = True
                # Nested holes in return annotations (dict[str, list] / set /
                # tuple[int, list]) also go through ret_hole_fill at the end of this
                # section; otherwise anymark==0 exits early and the hole stays unknown.
                if len(rg) > 0 and hole_ann_has(rg[0]):
                    anymark = True
        i += 1
    if not anymark:
        return
    gty: Env = Env()
    i = 0
    while i < len(body):
        st = body[i]
        if st.kind == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and is_name_expr(tg[0]):
                at: str = hole_ann_safe(m.imports, grp(st, "annotation:")[0])
                if at != "":
                    gty.set(head_args(tg[0].head), at)
        elif st.kind == "LABELED" and st.head == "Assign":
            # Module-level simple assignment narrow types are also call-site
            # evidence for bare list param holes (e.g. cols = [0] * N).
            tg2: list[Node] = maybe_grp(st, "target:")
            vg2: list[Node] = maybe_grp(st, "value:")
            if (len(tg2) == 1 and len(vg2) == 1 and tg2[0].kind == "LEAF" and
                    tg2[0].head[0:5] == "Name("):
                nm2: str = head_args(tg2[0].head)
                if gty.find(nm2) < 0:
                    vt2: str = inf_ty_safe(m, gty, vg2[0])
                    if vt2 != "":
                        gty.set(nm2, vt2)
        i += 1
    rnd: int = 0
    while rnd < 2:
        cfi: list[int] = []
        cpos: list[int] = []
        cty: list[str] = []
        i = 0
        while i < len(body):
            hole_walk_calls_coll(m, gty, body[i], cfi, cpos, cty)
            i += 1
        # Call-site evidence inside function bodies (local arg types from narrow
        # inference, e.g. place only called in count). Skip functions with uncertain evidence.
        i = 0
        while i < len(fns):
            stf: Node = fns[i]
            fif: int = fn_find(m, head_args(stf.head))
            if fif > 0:
                py_scope_enter(m.imports, abi_param_names(stf), grp(stf, "body:"))
                try:
                    envf: Env = Env()
                    pnf: list[str] = abi_param_names(stf)
                    ptf: list[str] = m.fn_info[fif - 1].params
                    kf: int = 0
                    while kf < len(pnf) and kf < len(ptf):
                        envf.set(pnf[kf], ptf[kf])
                        kf += 1
                    bf: list[Node] = grp(stf, "body:")
                    inf_collect_locals(m, envf, bf)
                    refine_empty_locals(m, envf, bf, [])
                    kf = 0
                    while kf < len(bf):
                        hole_walk_calls_coll(m, envf, bf[kf], cfi, cpos, cty)
                        kf += 1
                except ValueError:
                    pass
                py_scope_leave(m.imports)
            i += 1
        i = 0
        while i < len(cfi):
            fi = cfi[i]
            pos = cpos[i]
            t: str = cty[i]
            if (fi < len(bare_p) and pos < len(bare_p[fi]) and bare_p[fi][pos] == 1 and
                    t != "" and t != "list[unknown]"):
                # Single-type convergence: known call-site evidence for this hole must
                # agree on list[T]; uncertain call sites (function-local args) do not veto,
                # and "" does not poison.
                agree: bool = True
                if ty_is_list_ty(t) == 0:
                    agree = False
                for j, item in enumerate(cfi):
                    if item == fi and cpos[j] == pos:
                        if cty[j] != "" and cty[j] != "list[unknown]" and cty[j] != t:
                            agree = False
                if agree and m.fn_info[fi].params[pos] == "list[unknown]":
                    m.fn_info[fi].params = hole_list_replace(m.fn_info[fi].params, pos, t)
            i += 1
        ret_hole_fill(m, fns, bare_r)
        rnd += 1


def _check_func_stream(m: IrMod, n: Node) -> None:
    # Structure check at precompute time (defaults/async/decorators) stays;
    # param/return type support checks move to infer_validate (missing annotations
    # wait for inference fill). Default values are supplied at call sites (bind_args
    # default_of); only the default shape must be emittable (literal or module global).
    if n.head.find(" async") >= 0:
        async_body_ok(m, n)
    if len(n.dec_exprs) > 0 and ft_decorators_ok(m.imports, n) == 0:
        unsup("decorator")
    # Decorators are stripped during desugar only for rewriteable shapes; decorators
    # still on the function (known decorators / non-value expressions) must not be
    # silently ignored -- check the decorator: groups too.
    # @contextmanager: exactly one contextlib.contextmanager decorator (bare from-import
    # or module attribute) is called and rebound by lower at the def site; other
    # decorators still fail closed (unknown decorators are rewritten in desugar).
    gi_d: int = 0
    ndec: int = 0
    cm_ok: bool = True
    while gi_d < len(n.groups):
        if n.groups[gi_d].label[0:10] == "decorator:":
            dk: int = 0
            while dk < len(n.groups[gi_d].kids):
                ndec += 1
                if cm_dec_expr(m.imports, n.groups[gi_d].kids[dk]) == 0:
                    cm_ok = False
                dk += 1
        gi_d += 1
    if ndec > 0 and (ndec != 1 or not cm_ok) and ft_decorators_ok(m.imports, n) == 0:
        unsup("decorator")


def _check_func_body(m: IrMod, n: Node) -> None:
    # Legacy entry: structure + already-annotated type checks (missing annotations are skipped, left to infer_validate).
    _check_func_stream(m, n)
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            t: str = inf_ann_safe(m.imports, a.ann)
            if t != "" and sup_ty(m.imports, t) == 0:
                unsup("non-int parameter type " + t)
        i += 1
    r: str = inf_ret_or_empty(m.imports, n)
    if r != "" and sup_ty(m.imports, r) == 0:
        unsup("non-int return type " + r)


def ty_is_cls(scope_ctx: PyImportContext, t: str) -> bool:
    return t in scope_ctx.registry.declared


def cls_node_used(n: Node, cname: str) -> int:
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(" + cname + ")":
            return 1
        # Generic subscript construction `C[int](...)` (constructs after type param erasure).
        if len(fk) == 1 and fk[0].kind == "BIN" and fk[0].head == "Subscript":
            if (len(fk[0].kids) > 0 and fk[0].kids[0].kind == "LEAF" and
                    fk[0].kids[0].head == "Name(" + cname + ")"):
                return 1
    if is_attribute_expr(n):
        # Class name as an attribute receiver (`C.x` reads a class attr) also counts
        # as a class use (need_class_obj builds a class object singleton for it).
        if len(n.kids) == 1 and n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(" + cname + ")":
            return 1
    if n.kind == "BIN" and n.head == "Raise" and len(n.kids) >= 1:
        # Bare class name in raise (`raise MyError` / `raise MyError from None`) also
        # counts as a class use (otherwise a plain exception class would be wrongly
        # rejected as "never constructed").
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(" + cname + ")":
            return 1
    i: int = 0
    while i < len(n.groups):
        if cls_node_used_list(n.groups[i].kids, cname) == 1:
            return 1
        i += 1
    return cls_node_used_list(n.kids, cname)


def cls_node_used_list(ns: list[Node], cname: str) -> int:
    i: int = 0
    while i < len(ns):
        if cls_node_used(ns[i], cname) == 1:
            return 1
        i += 1
    return 0


def cls_used_as_base(ns: list[Node], cname: str) -> bool:
    # Appearing as another class's base counts as a use form (class object/methods
    # lowered even if never constructed). Only scans module-level class bases.
    i: int = 0
    while i < len(ns):
        st: Node = ns[i]
        if st.kind == "CLASSDEF":
            k: int = 0
            while k < len(st.kids):
                b: Node = st.kids[k]
                if b.kind == "LEAF" and b.head == "Name(" + cname + ")":
                    return True
                k += 1
        i += 1
    return False


def cls_ann_ty(imports_ctx: PyImportContext, n: Node, ctx: str) -> str:
    # Missing annotation is "" (method params are filled during inference, infer_validate as fallback).
    if n.kind == "":
        return ""
    t: str = ann_ty(imports_ctx, n)
    # object/Any annotations -> unknown-domain field (field_heap=2, released
    # conservatively via the registry; value side handled by lower's unknown path).
    if t == "unknown":
        return t
    if sup_ty(imports_ctx, t) == 0:
        # Keep the "annotation " error text prefix (same bucket as ann_ty) while
        # separating the fail-closed boundary where the annotation shape decoded but
        # the downstream type face is unmodeled.
        unsup("annotation class member type " + t + " (" + ctx + ")")
    return t


# Implicit fields (self.x = v in __init__/method bodies, no class-body annotation).
# Semantics (add_implicit_field + typing):
#   * write sites = self.x = v in methods of the declaring class (any method, in decl order);
#   * unannotated field type comes from write-site value types; when hints resolve,
#     fields are pre-created in name order before method bodies (apply_field_hints),
#     otherwise appended in first-write order;
#   * an external write (o.x = v) abandons typing for that field -> first-write order.
# Only provable shapes are modeled, the rest fail closed: differing write-site types /
# uninferable value types / empty list literals (holes need use-site fill) / None init.


def attr_self_name(tg: Node) -> str:
    # Assignment target self.<name> -> name; anything else (local/global/subscript/attr) -> "".
    if not is_attribute_expr(tg):
        return ""
    if len(tg.kids) != 1:
        return ""
    b: Node = tg.kids[0]
    if b.kind == "LEAF" and b.head == "Name(self)":
        return tg.head[11:len(tg.head) - 1]
    return ""


# Class attributes / field defaults / class-body eval namespace.
# Unannotated class-body assignments are class attributes stored in hidden global
# __pa_cattr_<Cls>_<name> (methods/instances read the same copy); annotated ones are
# fields whose class-body value is stored in __pyadamas$cbv$<Cls>$<field> for the
# constructor to read. Only the declaring class's own copy without derived overrides
# is modeled: derived overrides (runtime class-id dispatch class_attr_load_dyn) and
# COW writes of inherited attrs fail closed.
def cls_lit_ty(n: Node) -> str:
    # Type text of a constant literal; "" for non-literals (caller fails closed).
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return ""
    inner: str = const_inner(n.head)
    if inner == "None":
        return IR_NONE
    if inner in ("True", "False"):
        return IR_BOOL
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return IR_STR
    if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
        return "bytes"
    if node_has_label(n, "float"):
        return IR_FLOAT
    if node_has_label(n, "complex"):
        return ""
    if inner.startswith("big "):
        return "big"
    if len(inner) > 3 and inner.endswith("u64"):
        return "u64"
    if inner.find(".") >= 0 or inner.find("e") >= 0:
        return ""
    return IR_INT


def cls_cattr_decl(ci: Cls, name: str) -> int:
    # Index of a class attribute declared by this class; -1 if not declared here (may be inherited).
    i: int = 0
    while i < len(ci.class_attrs):
        if ci.class_attrs[i] == name:
            return i
        i += 1
    return -1


def cls_cattr_owner(scope_ctx: PyImportContext, ci: Cls, name: str) -> int:
    # Class index declaring the attribute along the base chain; -1 if none in the chain.
    k: int = ci.cid
    while k >= 0:
        if cls_cattr_decl(scope_ctx.registry.items[k], name) >= 0:
            return k
        k = scope_ctx.registry.items[k].base_cid
    return -1


def cls_cattr_ty(scope_ctx: PyImportContext, ci: Cls, name: str) -> str:
    oi: int = cls_cattr_owner(scope_ctx, ci, name)
    if oi < 0:
        return ""
    return scope_ctx.registry.items[oi].class_attr_tys[cls_cattr_decl(scope_ctx.registry.items[oi], name)]


def cls_cattr_global(m: IrMod, owner: Cls, name: str) -> int:
    di: int = cls_cattr_decl(owner, name)
    if di < 0:
        unsup("class attribute not declared: " + owner.name + "." + name)
    gi: int = owner.class_attr_gis[di]
    if gi < 0:
        gi = gadd(m, "__pa_cattr_" + owner.name + "_" + name,
                  owner.class_attr_tys[di])
        owner.class_attr_gis[di] = gi
    return gi
# Recursive filling of return-annotation holes.
# hole_expr_ty only knows Name / homogeneous list literals / sorted / direct calls;
# nested holes in return annotations (dict[str, list], tuple[int, list], set) were
# never filled, so functions returned list[unknown] and call sites read list[float]
# as unknown (float elements printed as ints). Align the annotation tree with the
# return expression's static type text layer by layer: fill only when the annotation
# has bare container holes and all returns converge to one concrete type without
# unknown; otherwise fail closed and keep the hole (explicit Any unknown is saturated,
# not a hole).
def hole_ctr_base(nm: str) -> str:
    # Bare container name -> container base name; "" for non-containers (Any/int/class/alias).
    if nm in ("list", "List"):
        return "list"
    if nm in ("dict", "Dict"):
        return "dict"
    if nm in ("set", "Set"):
        return "set"
    if nm in ("tuple", "Tuple"):
        return "tuple"
    return ""


def hole_ann_has(n: Node) -> bool:
    # Whether the annotation tree has a bare container hole: list/dict/set/tuple with
    # no args (including nested args). Subscript checks args only -- the base of
    # list[int] is not a hole.
    if n.kind == "BIN" and n.head == "Subscript":
        i: int = 1
        while i < len(n.kids):
            if hole_ann_has(n.kids[i]):
                return True
            i += 1
        return False
    if is_name_expr(n):
        return hole_ctr_base(head_args(n.head)) != ""
    i = 0
    while i < len(n.kids):
        if hole_ann_has(n.kids[i]):
            return True
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            if hole_ann_has(gk[ii]):
                return True
            ii += 1
        j += 1
    return False


def hole_ty_split(ty: str) -> list[str]:
    lb: int = ty.find("[")
    if lb <= 0 or ty[len(ty) - 1] != "]":
        return []
    parts: list[str] = ty_split_top(ty[lb + 1:len(ty) - 1])
    parts.insert(0, ty[0:lb])
    return parts


def hole_fill_ann(m: IrMod, env: Env, ann: Node, inf: str) -> str:
    # Fill holes in ann with the concrete return expression type inf; "" when unprovable (fail closed).
    if is_name_expr(ann):
        nm: str = head_args(ann.head)
        if nm == "Any":
            return "unknown"
        base: str = hole_ctr_base(nm)
        if base == "":
            return hole_ann_safe(m.imports, ann)
        sp: list[str] = hole_ty_split(inf)
        if len(sp) < 2 or sp[0] != base or inf.find("unknown") >= 0:
            return ""
        return inf
    if ann.kind == "BIN" and ann.head == "Subscript" and len(ann.kids) == 2:
        b0: Node = ann.kids[0]
        arg: Node = ann.kids[1]
        if not is_name_expr(b0):
            return ""
        base: str = hole_ctr_base(head_args(b0.head))
        sp: list[str] = hole_ty_split(inf)
        if base == "" or len(sp) < 2 or sp[0] != base or inf.find("unknown") >= 0:
            return ""
        if base == "dict":
            if len(sp) != 3 or arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 2:
                return ""
            k: str = hole_fill_ann(m, env, arg.kids[0], sp[1])
            v: str = hole_fill_ann(m, env, arg.kids[1], sp[2])
            if k == "" or v == "":
                return ""
            return "dict[" + k + ", " + v + "]"
        if base == "list" or base == "set":
            if len(sp) != 2:
                return ""
            e: str = hole_fill_ann(m, env, arg, sp[1])
            if e == "":
                return ""
            return base + "[" + e + "]"
        if base == "tuple":
            if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != len(sp) - 1:
                return ""
            txt: str = "tuple["
            i: int = 0
            while i < len(arg.kids):
                if i > 0:
                    txt += ", "
                e2: str = hole_fill_ann(m, env, arg.kids[i], sp[i + 1])
                if e2 == "":
                    return ""
                txt += e2
                i += 1
            return txt + "]"
        return ""
    return ""


def hole_expr_ty_deep(m: IrMod, env: Env, e: Node) -> str:
    # Full static type of a return expression (evidence side of fill_holes); "" for unmodeled shapes.
    try:
        return expr_type(m, env, e)
    except ValueError:
        return ""


def hole_common_return(m: IrMod, env: Env, body: list[Node], deep: int) -> str:
    rets: list[str] = []
    hole_scan_returns(m, env, body, rets, deep)
    if not rets:
        return ""
    for t in rets:
        if t != rets[0]:
            return ""
    return rets[0]


def ret_hole_fill(m: IrMod, fns: list[Node], bare_r: list[int]) -> None:
    # Return-annotation hole filling entry:
    # 1) bare list return holes use narrow evidence (hole_expr_ty, same IR bytes);
    # 2) nested holes (dict[str, list] etc.) or narrow evidence failure align with
    #    the full static type of return expressions; all returns must converge to
    #    one concrete type, else leave untouched (fail closed).
    i: int = 0
    while i < len(fns):
        st: Node = fns[i]
        fi: int = fn_find(m, head_args(st.head))
        rg: list[Node] = maybe_grp(st, "returns:")
        deep: bool = False
        if len(rg) == 1 and hole_ann_has(rg[0]):
            deep = True
        if fi > 0 and (bare_r[fi - 1] == 1 or deep):
            env: Env = Env()
            pn: list[str] = abi_param_names(st)
            pt: list[str] = m.fn_info[fi - 1].params
            ai: int = 0
            while ai < len(pn) and ai < len(pt):
                env.set(pn[ai], pt[ai])
                ai += 1
            bstmts: list[Node] = grp(st, "body:")
            hole_infer_locals(m, env, bstmts)
            refine_empty_locals(m, env, bstmts, [])
            if bare_r[fi - 1] == 1:
                t0: str = hole_common_return(m, env, bstmts, 0)
                if ty_is_list_ty(t0) == 1:
                    m.fn_info[fi - 1].abi_return = t0
            if deep and m.fn_info[fi - 1].abi_return.find("unknown") >= 0:
                t1: str = hole_common_return(m, env, bstmts, 1)
                if t1 != "" and t1.find("unknown") < 0:
                    f2: str = hole_fill_ann(m, env, rg[0], t1)
                    if f2 != "":
                        m.fn_info[fi - 1].abi_return = f2
        i += 1


def cls_cattr_dyn_ok(scope_ctx: PyImportContext, ci: Cls, name: str) -> bool:
    # Only classes with a declared slot participate in attribute dispatch.
    return cls_cattr_owner(scope_ctx, ci, name) >= 0


def cls_cattr_overrides(scope_ctx: PyImportContext, ci: Cls, name: str) -> list[int]:
    # Candidate classes for runtime class-id dispatch: local classes whose MRO
    # contains ci and that resolve the attribute (class_attr_load_dyn overrides,
    # sorted by class name).
    out: list[int] = []
    i: int = 0
    while i < len(scope_ctx.registry.items):
        k: Cls = scope_ctx.registry.items[i]
        if k.cid != ci.cid and cls_cattr_dyn_ok(scope_ctx, k, name):
            if mi_mro_has(k.mro, ci.cid) == 1:
                out.append(i)
        i += 1
    # Insertion sort by class name: explicit order for stable IR.
    a: int = 1
    while a < len(out):
        b: int = a
        while b > 0 and scope_ctx.registry.items[out[b]].name < scope_ctx.registry.items[out[b - 1]].name:
            t: int = out[b]
            out[b] = out[b - 1]
            out[b - 1] = t
            b -= 1
        a += 1
    return out


def cls_cattr_storage(m: IrMod, ci: Cls, name: str) -> list[int]:
    # Class attribute storage resolution: [slot, flag, parent_slot].
    # Declaring class has no flag; a COW-written subclass uses its own slot + flag
    # (read picks by flag); otherwise walk up the base chain to the nearest COW ancestor.
    oi: int = cls_cattr_owner(m.imports, ci, name)
    if oi < 0:
        return [-1, -1, -1]
    if ci.cid == oi:
        return [cls_cattr_global(m, m.imports.registry.items[oi], name), -1, -1]
    if cls_cattr_decl(ci, name) >= 0:
        return [cls_cattr_global(m, ci, name), -1, -1]
    if ci.cowed.get(name, 0) == 1:
        ty: str = cls_cattr_ty(m.imports, ci, name)
        own_gi: int = gadd(m, "__pa_cattr_" + ci.name + "_" + name, ty)
        flag_gi: int = gadd(m, "__pa_cattr_own_" + ci.name + "_" + name, IR_INT)
        parent_gi: int = cls_cattr_global(m, m.imports.registry.items[oi], name)
        return [own_gi, flag_gi, parent_gi]
    q: int = ci.base_cid
    while q >= 0 and q != oi:
        if m.imports.registry.items[q].cowed.get(name, 0) == 1:
            return cls_cattr_storage(m, m.imports.registry.items[q], name)
        q = m.imports.registry.items[q].base_cid
    return [cls_cattr_global(m, m.imports.registry.items[oi], name), -1, -1]


def cls_cattr_load(m: IrMod, f: IrFn, ci: Cls, name: str) -> int:
    # Class attribute read (static receiver): classes with a COW flag pick their own
    # or parent copy by the flag.
    st: list[int] = cls_cattr_storage(m, ci, name)
    if st[0] < 0:
        unsup("class attribute not declared: " + ci.name + "." + name)
    ty: str = cls_cattr_ty(m.imports, ci, name)
    if ty == "":
        # Non-literal class attribute values are typed at class-body eval time: a
        # method body referencing it before then has no type -> fail closed.
        unsup("class attribute type not inferred: " + ci.name + "." + name)
    if st[1] < 0:
        return e_load_global(m, f, st[0], ty)
    tmp: int = fn_slot_new(f, ty)
    f.ownership.borrow(tmp)
    own: int = fn_new_block(f, "cattr.own")
    parent: int = fn_new_block(f, "cattr.parent")
    end: int = fn_new_block(f, "cattr.end")
    fv: int = e_load_global(m, f, st[1], IR_INT)
    e_branch(m, f, fv, own, parent)
    fn_switch(f, own)
    e_store_slot(m, f, tmp, e_load_global(m, f, st[0], ty))
    e_jump(m, f, end)
    fn_switch(f, parent)
    e_store_slot(m, f, tmp, e_load_global(m, f, st[2], ty))
    e_jump(m, f, end)
    fn_switch(f, end)
    return e_load_slot(m, f, tmp, ty)


def cls_cattr_load_dyn(m: IrMod, f: IrFn, ci: Cls, name: str, obj: int) -> int:
    # Instance reads a class attribute: static type may be a base while the value is
    # a subclass -> dispatch on runtime class id (class_attr_load_dyn; degrades to a
    # static read when no derived override exists).
    ov: list[int] = cls_cattr_overrides(m.imports, ci, name)
    if not ov:
        return cls_cattr_load(m, f, ci, name)
    ty: str = cls_cattr_ty(m.imports, ci, name)
    tmp: int = fn_slot_new(f, ty)
    f.ownership.borrow(tmp)
    end: int = fn_new_block(f, "cattr.dyn.end")
    cid: int = e_call_rt(m, f, "pa_obj_class_id", IR_INT, [obj])
    i: int = 0
    while i < len(ov):
        k: Cls = m.imports.registry.items[ov[i]]
        hit: int = fn_new_block(f, "cattr.dyn.hit")
        nxt: int = fn_new_block(f, "cattr.dyn.next")
        eq: int = e_cmp(m, f, "eq", cid, e_const_int(m, f, k.cid))
        e_branch(m, f, eq, hit, nxt)
        fn_switch(f, hit)
        e_store_slot(m, f, tmp, cls_cattr_load(m, f, k, name))
        e_jump(m, f, end)
        fn_switch(f, nxt)
        i += 1
    e_store_slot(m, f, tmp, cls_cattr_load(m, f, ci, name))
    e_jump(m, f, end)
    fn_switch(f, end)
    return e_load_slot(m, f, tmp, ty)


def cls_cattr_load_dyn_cls(m: IrMod, f: IrFn, ci: Cls, name: str, clsv: int) -> int:
    # Class object value (@classmethod cls) reads a class attribute: cls is a runtime
    # class object, pick the actual class copy by pointer identity (equivalent to
    # subclass-specialized copies; inherited calls pass the receiver class object).
    ov: list[int] = cls_cattr_overrides(m.imports, ci, name)
    if not ov:
        return cls_cattr_load(m, f, ci, name)
    ty: str = cls_cattr_ty(m.imports, ci, name)
    tmp: int = fn_slot_new(f, ty)
    f.ownership.borrow(tmp)
    end: int = fn_new_block(f, "cattr.cls.end")
    a0: int = e_mov(m, f, clsv, IR_INT)
    i: int = 0
    while i < len(ov):
        k: Cls = m.imports.registry.items[ov[i]]
        hit: int = fn_new_block(f, "cattr.cls.hit")
        nxt: int = fn_new_block(f, "cattr.cls.next")
        a1: int = e_mov(m, f, class_obj_ref(m, f, k.name), IR_INT)
        eq: int = e_cmp(m, f, "eq", a0, a1)
        e_branch(m, f, eq, hit, nxt)
        fn_switch(f, hit)
        e_store_slot(m, f, tmp, cls_cattr_load(m, f, k, name))
        e_jump(m, f, end)
        fn_switch(f, nxt)
        i += 1
    e_store_slot(m, f, tmp, cls_cattr_load(m, f, ci, name))
    e_jump(m, f, end)
    fn_switch(f, end)
    return e_load_slot(m, f, tmp, ty)


def cattr_mark_target(scope_ctx: PyImportContext, n: Node) -> None:
    # Class attribute write target (`Cls.attr = v` / `Cls.attr += v`, including tuple
    # unpack targets): mark non-declaring classes as COW write sites.
    if is_attribute_expr(n):
        attr: str = n.head[11:len(n.head) - 1]
        b: Node = n.kids[0]
        if is_name_expr(b):
            ci: int = cls_find(scope_ctx, head_args(b.head))
            if ci >= 0 and cls_cattr_decl(scope_ctx.registry.items[ci], attr) < 0:
                if cls_cattr_owner(scope_ctx, scope_ctx.registry.items[ci], attr) >= 0:
                    scope_ctx.registry.items[ci].cowed[attr] = 1
    elif n.kind == "SEQ" or (n.kind == "BIN" and n.head == "Tuple"):
        i: int = 0
        while i < len(n.kids):
            cattr_mark_target(scope_ctx, n.kids[i])
            i += 1


def cattr_mark_walk(scope_ctx: PyImportContext, n: Node) -> None:
    if n.kind == "LABELED":
        if n.head == "Assign" or n.head[0:10] == "AugAssign(":
            j: int = 0
            while j < len(n.groups):
                if n.groups[j].label == "target:":
                    cattr_mark_target(scope_ctx, n.groups[j].kids[0])
                j += 1
    i: int = 0
    while i < len(n.kids):
        cattr_mark_walk(scope_ctx, n.kids[i])
        i += 1
    j = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            cattr_mark_walk(scope_ctx, gk[ii])
            ii += 1
        j += 1


def cattr_mark_module(scope_ctx: PyImportContext, body: list[Node]) -> None:
    # Class attribute COW pre-scan: writes outside the class (including function
    # bodies) are finalized before method bodies are lowered.
    i: int = 0
    while i < len(body):
        cattr_mark_walk(scope_ctx, body[i])
        i += 1


def cls_cattr_store_dyn_cls(m: IrMod, f: IrFn, ci: Cls, name: str, v: int,
                            vty: str, clsv: int) -> None:
    # Class object value (cls) writes a class attribute: pick the actual class copy
    # by class object identity (inherited calls may pass a subclass; equivalent to
    # subclass-specialized copies + COW storage).
    ov: list[int] = cls_cattr_overrides(m.imports, ci, name)
    if not ov:
        cls_cattr_store(m, f, ci, name, v, vty)
        return
    end: int = fn_new_block(f, "cattr.clsstore.end")
    a0: int = e_mov(m, f, clsv, IR_INT)
    i: int = 0
    while i < len(ov):
        k: Cls = m.imports.registry.items[ov[i]]
        hit: int = fn_new_block(f, "cattr.clsstore.hit")
        nxt: int = fn_new_block(f, "cattr.clsstore.next")
        a1: int = e_mov(m, f, class_obj_ref(m, f, k.name), IR_INT)
        eq: int = e_cmp(m, f, "eq", a0, a1)
        e_branch(m, f, eq, hit, nxt)
        fn_switch(f, hit)
        cls_cattr_store(m, f, k, name, v, vty)
        e_jump(m, f, end)
        fn_switch(f, nxt)
        i += 1
    cls_cattr_store(m, f, ci, name, v, vty)
    e_jump(m, f, end)
    fn_switch(f, end)


def cls_cattr_store(m: IrMod, f: IrFn, ci: Cls, name: str, v: int, vty: str) -> None:
    # COW write of an inherited attribute (subclass/any class first written outside
    # the class creates its own copy + __pa_cattr_own_<Cls>_<name> flag; same as
    # class_attr_store).
    di: int = cls_cattr_decl(ci, name)
    ty: str = cls_cattr_ty(m.imports, ci, name)
    if di >= 0 and ci.class_attr_tys[di] == "":
        # First (class-body) evaluation: the static value type is the class attribute type.
        ci.class_attr_tys[di] = vty
        ty = vty
    if ty == "":
        unsup("class attribute assignment to inherited " + ci.name + "." + name)
    v = coerce(m, f, v, vty, ty)
    st: list[int] = cls_cattr_storage(m, ci, name)
    if st[0] < 0:
        unsup("class attribute assignment to inherited " + ci.name + "." + name)
    store_global(m, f, st[0], v)
    if st[1] >= 0:
        store_global(m, f, st[1], e_const_int(m, f, 1))


def cb_reset(m: IrMod) -> None:
    while len(m.cb_names) > 0:
        m.cb_names.pop()
    while len(m.cb_vals) > 0:
        m.cb_vals.pop()
    while len(m.cb_tys) > 0:
        m.cb_tys.pop()
    while len(m.cb_attr_names) > 0:
        m.cb_attr_names.pop()
    while len(m.cb_attr_gis) > 0:
        m.cb_attr_gis.pop()
    while len(m.cb_attr_tys) > 0:
        m.cb_attr_tys.pop()


def cb_val_find(m: IrMod, name: str) -> int:
    i: int = 0
    while i < len(m.cb_names):
        if m.cb_names[i] == name:
            return i
        i += 1
    return -1


def cb_attr_find(m: IrMod, name: str) -> int:
    i: int = 0
    while i < len(m.cb_attr_names):
        if m.cb_attr_names[i] == name:
            return i
        i += 1
    return -1


def cb_note_val(m: IrMod, name: str, v: int, ty: str) -> None:
    i: int = cb_val_find(m, name)
    if i >= 0:
        m.cb_vals[i] = v
        m.cb_tys[i] = ty
        return
    m.cb_names.append(name)
    m.cb_vals.append(v)
    m.cb_tys.append(ty)


def cb_note_attr(m: IrMod, name: str, gi: int, ty: str) -> None:
    i: int = cb_attr_find(m, name)
    if i >= 0:
        m.cb_attr_gis[i] = gi
        m.cb_attr_tys[i] = ty
        return
    m.cb_attr_names.append(name)
    m.cb_attr_gis.append(gi)
    m.cb_attr_tys.append(ty)
def imp_ty_ok(scope_ctx: PyImportContext, ty: str) -> int:
    # Mirror subset of hint_type_supported: scalars/containers/local classes can be typed across rounds.
    if ty == IR_INT or ty == IR_BOOL or ty == IR_STR or ty == IR_FLOAT:
        return 1
    if ty in ("bytes", "u64", "big", "complex"):
        return 1
    if ty_is_cls(scope_ctx, ty):
        return 1
    if ty_is_list_ty(ty) == 1:
        return imp_ty_ok(scope_ctx, scope_ctx.semantic.types.list_element(ty))
    if ty_is_dict_ty(ty):
        ps: list[str] = ty_split_top(ty[5:len(ty) - 1])
        if len(ps) == 2:
            if imp_ty_ok(scope_ctx, ps[0]) == 1 and imp_ty_ok(scope_ctx, ps[1]) == 1:
                return 1
        return 0
    if ty_is_tuple_ty(ty) == 1:
        es: list[str] = scope_ctx.semantic.types.tuple_elements(ty)
        i: int = 0
        while i < len(es):
            if imp_ty_ok(scope_ctx, es[i]) == 0:
                return 0
            i += 1
        return 1
    return 0


def imp_rhs_ty(scope_ctx: PyImportContext, n: Node, pn: list[str], pt: list[str], ns: list[str],
               ts: list[str], ci: Cls, cn: list[str], cty: list[str],
               ctx: str) -> str:
    # Static type of an implicit field initializer (minimal inference: constants/params/
    # locals/unary/seen self fields/class construction/list literals).
    k: str = n.kind
    ext: str = imp_rhs_ext_ty(scope_ctx, n, pn, pt, ns, ts, ci, cn, cty, ctx)
    if ext != "":
        return ext
    if k == "LEAF":
        h: str = n.head
        if h.startswith("Name("):
            nm: str = head_args(h)
            if nm in ("True", "False"):
                return IR_BOOL
            i: int = 0
            while i < len(pn):
                if pn[i] == nm:
                    if pt[i] == IR_NONE:
                        return "unknown"
                    if pt[i] == "":
                        # Unannotated params have no type evidence at prescan time
                        # (inference runs after prescan). Typing them also falls to
                        # unknown (value side retained/released by the registry);
                        # lay out as unknown instead of rejecting the whole class.
                        return "unknown"
                    return pt[i]
                i += 1
            i = imp_env_find(ns, nm)
            if i >= 0:
                if ts[i] == "" or ts[i] == IR_NONE:
                    unsup("implicit field " + ctx + " initializer local " + nm)
                return "" if ts[i] == "list[]" else ts[i]
            unsup("implicit field " + ctx + " initializer name " + nm +
                  " (not a parameter or local; inference not modeled)")
        if h.startswith("Constant("):
            inner: str = const_inner(h)
            if inner in ("True", "False"):
                return IR_BOOL
            if inner == "None":
                return "unknown"
            if node_has_label(n, "float"):
                return IR_FLOAT
            if node_has_label(n, "complex"):
                return "complex"
            if inner:
                c0: str = inner[0]
                if c0 == chr(34) or c0 == chr(39):
                    return IR_STR
            if len(inner) > 1 and inner[0] == "b":
                c1: str = inner[1]
                if c1 == chr(34) or c1 == chr(39):
                    return "bytes"
            if inner.startswith("big "):
                return "big"
            if len(inner) > 3 and inner.endswith("u64"):
                return "u64"
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                return ""
            return IR_INT
        unsup("implicit field " + ctx + " initializer leaf " + h)
    if k == "SEQ" and n.head == "List":
        if len(n.kids) == 0:
            # Empty list initializer = element type hole, "" means pending fill;
            # fill list[T] when use-site (append arg) evidence is unique, else fail closed.
            return ""
        et: str = imp_rhs_ty(scope_ctx, n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        i2: int = 1
        while i2 < len(n.kids):
            if imp_rhs_ty(scope_ctx, n.kids[i2], pn, pt, ns, ts, ci, cn, cty, ctx) != et:
                unsup("implicit field " + ctx + " list elements differ in type")
            i2 += 1
        return "list[" + et + "]"
    if k == "SEQ" and n.head == "JoinedStr":
        return IR_STR
    if k == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1:
            if is_name_expr(fk[0]):
                cnm: str = head_args(fk[0].head)
                if ty_is_cls(scope_ctx, cnm):
                    return cnm
                # Builtin primitive returning unknown used as implicit field initializer
                # (e.g. weakref self._t = _weakref_new(obj) -> field type unknown).
                if intrin_ret_ty(cnm) == "unknown":
                    return "unknown"
        unsup("implicit field " + ctx + " initializer call (not a class construction; not modeled)")
    if k == "BIN" and n.head[0:11] == "Attribute(.":
        at: str = attr_self_name(n)
        if at != "":
            fi: int = cls_field_find(ci, at)
            if fi >= 0:
                return ci.field_tys[fi]
            for i3, item in enumerate(cn):
                if item == at:
                    return cty[i3]
            # Implicit field shadowed by a class attribute: initializer type = class attribute type.
            if cls_cattr_owner(scope_ctx, ci, at) >= 0:
                return cls_cattr_ty(scope_ctx, ci, at)
        # Field layout is finalized after the scan. Earlier classes may
        # already have stable implicit field evidence but no offset yet.
        if at == "" and is_name_expr(n.kids[0]):
            obj_ty: str = imp_rhs_ty(scope_ctx, n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
            owner: int = cls_find(scope_ctx, obj_ty)
            if owner >= 0:
                field: str = n.head[11:len(n.head) - 1]
                pos: int = cls_field_find(scope_ctx.registry.items[owner], field)
                if pos >= 0:
                    return scope_ctx.registry.items[owner].field_tys[pos]
                pos = idx_in_list(field, scope_ctx.registry.items[owner].imp_names)
                if pos >= 0 and scope_ctx.registry.items[owner].imp_tys[pos] != "":
                    return scope_ctx.registry.items[owner].imp_tys[pos]
        unsup("implicit field " + ctx + " initializer attribute (not a known self field)")
    if k == "BIN" and n.head[0:8] == "UnaryOp(":
        # Unary expressions (e.g. UMap.before = -1); typed from the operand:
        # not->bool; ~ keeps wide widths, bool->int; +/- bool->int, float/u64/big kept.
        uop: str = head_args(n.head)
        ut: str = imp_rhs_ty(scope_ctx, n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        if uop == "not":
            return IR_BOOL
        if uop in ("-", "+"):
            if ut == IR_BOOL:
                return IR_INT
            if ut == IR_INT or ut == IR_FLOAT or ut == "u64" or ut == "big":
                return ut
            unsup("implicit field " + ctx + " initializer unary " + uop +
                  " on " + ut)
        if uop == "~":
            if ut == IR_BOOL:
                return IR_INT
            if ut == IR_INT or ut == "u64" or ut == "big":
                return ut
            unsup("implicit field " + ctx + " initializer unary ~ on " + ut)
        unsup("implicit field " + ctx + " initializer unary op " + uop)
    if k == "BIN" and n.head[0:6] == "BinOp(":
        op: str = head_args(n.head)
        lt: str = imp_rhs_ty(scope_ctx, n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        rt: str = imp_rhs_ty(scope_ctx, n.kids[1], pn, pt, ns, ts, ci, cn, cty, ctx)
        result: str = imp_binary_ty(scope_ctx, op, lt, rt)
        if result != "":
            return result
        # object/unknown-domain binary ops yield unknown (unknown operand types do not
        # narrow; dispatched by tag at runtime). Field write sites record unknown
        # (imp_add_write unknown absorption), never guess a concrete type.
        if lt == "unknown" or rt == "unknown":
            return "unknown"
        unsup("implicit field " + ctx + " initializer binop " + op)
    unsup("implicit field " + ctx + " initializer kind " + k + " " + n.head)
    return ""
