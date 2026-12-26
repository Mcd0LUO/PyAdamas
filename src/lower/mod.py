# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Class object value model.
def cls_val_used_list(ns: list[Node], cname: str) -> int:
    i: int = 0
    while i < len(ns):
        if cls_val_used(ns[i], cname) == 1:
            return 1
        i += 1
    return 0


def cls_val_used(n: Node, cname: str) -> int:
    # Class name appearing in a value position (value_used / need_class_obj).
    # Skip annotation groups (a class name in a type annotation is not a value) and class base lists.
    if n.kind == "LEAF" and n.head == "Name(" + cname + ")":
        return 1
    if len(n.dec_exprs) > 0 and cls_val_used_list(n.dec_exprs, cname) == 1:
        return 1
    if n.kind == "CLASSDEF":
        return cls_val_used_list(grp(n, "body:"), cname)
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab.startswith("annotation:") or lab.startswith("returns:"):
            i += 1
            continue
        if cls_val_used_list(n.groups[i].kids, cname) == 1:
            return 1
        i += 1
    return cls_val_used_list(n.kids, cname)


def gen_class_decos(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # Class decorators: after the class object is constructed, call decorators bottom-up and write
    # the result back to the class value via the hidden global __pyadamas$classdeco$C.
    cn: str = head_args(n.head)
    ci0: int = cls_find(m.imports, cn)
    if ci0 < 0 or len(m.imports.registry.items[ci0].dec_nodes) == 0:
        return
    dgi: int = gfind(m, "__pyadamas$classdeco$" + cn)
    if dgi < 0:
        unsup("classdeco global missing: " + cn)
    decs: list[Node] = m.imports.registry.items[ci0].dec_nodes
    i: int = len(decs) - 1
    val: int = -1
    while i >= 0:
        dn: Node = decs[i]
        fi: int = -1
        dnm: str = ""
        if is_name_expr(dn):
            dnm = head_args(dn.head)
            fi = fn_find(m, dnm)
        if fi <= 0:
            # from-imported module function as class decorator (`@unique`): evaluate then call with
            # one argument (the class object).
            fr0: PySymbolBinding = pymod_from_row(m.imports, dnm)
            if fr0.kind == 1:
                val = pymod_deco_call(m, f, fr0, dgi)
                i -= 1
                continue
            unsup("class decorator must be a module-level function")
        # Evaluate each decorator expression (loads the function value; the vreg is dead after call.direct).
        gen_expr(m, f, env, dn)
        arg0: int = e_load_global(m, f, dgi, "unknown")
        rty: str = "unknown"
        if fi - 1 < len(m.fn_info) and m.fn_info[fi - 1].abi_return != "":
            rty = m.fn_info[fi - 1].abi_return
        res: int = e_call_direct(m, f, m.fn_expected[fi - 1], rty, [arg0])
        rc_temp_push_unknown(m, f, res)
        store_global_src(m, f, dgi, res, "unknown")
        val = res
        i -= 1
    # Store the decorator chain result in the class global (unknown source uses rc_inc_unknown/
    # rc_dec_unknown; the class global is registered only here, keeping global numbering order).
    rc_inc_unknown(m, f, val)
    cgi: int = gadd(m, "__pyadamas$class$" + cn, "type[" + cn + "]")
    oldv: int = e_load_global(m, f, cgi, "type[" + cn + "]")
    e_store_global_raw(m, f, cgi, val)
    rc_dec_unknown(m, f, oldv)


def class_val_ty(m: IrMod, env: Env, n: Node) -> str:
    # When the expression's static type is a class object value (type[C]), return that text; else "".
    # Names and tuple subscripts (e.g. sys.exc_info()[0]) may yield a known class object.
    if n.head == "Subscript":
        item_ty: str = expr_type(m, env, n)
        if item_ty.startswith("type["):
            return item_ty
    if is_name_expr(n):
        nm: str = head_args(n.head)
        if is_exc_name(nm) and env.find(nm) < 0:
            return "type[" + nm + "]"
        if cls_find(m.imports, nm) >= 0 and (gfind(m, "__pyadamas$class$" + nm) >= 0 or m.imports.registry.items[cls_find(m.imports, nm)].is_exc == 1):
            return "type[" + nm + "]"
        t: str = ""
        vi: int = env.find(nm)
        if vi >= 0:
            t = env.tys[vi]
        else:
            gi: int = gfind(m, nm)
            if gi >= 0:
                t = m.globals_t[gi]
        if t != "":
            t = ty_opt_strip(t)
            if t[0:5] == "type[":
                return t
    return ""


def class_ref_name(m: IrMod, env: Env, n: Node) -> str:
    # User class name for an issubclass target (static class name or class object value); "" = not a user class.
    if is_name_expr(n):
        nm: str = head_args(n.head)
        if cls_find(m.imports, nm) >= 0:
            return nm
    cvt: str = class_val_ty(m, env, n)
    if cvt != "":
        return cvt[5:len(cvt) - 1]
    return ""


def gen_stmt(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # Allocate a statement mark register first; keep the mark and cleanup only if the temp stack grew.
    m.cur_line = n.line
    m.expr_line = n.line
    if f.is_coro == 1:
        gen_stmt_coro_hook(m, f, env, n)
        return
    mark_v: int = fn_alloc(f)
    blk0: int = f.cur
    pos0: int = len(f.blocks[blk0].insts)
    pushes_before: int = f.rc_pushes
    gen_stmt_inner(m, f, env, n)
    if f.rc_pushes == pushes_before:
        return
    r: Rec = rec_mark(mark_v, n.line)
    f.blocks[blk0].insts.insert(pos0, r)
    if fn_term(f):
        # Terminating statement (return/break): cleanup is handled by the return path's fn_mark;
        # the statement mark instruction is still kept.
        return
    rc_cleanup(m, f, mark_v)

def is_empty_list_lit(n: Node) -> bool:
    if n.kind == "SEQ" and n.head == "List" and len(n.kids) == 0:
        return True
    return False

def is_int_const_leaf(n: Node) -> bool:
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return False
    inner: str = const_inner(n.head)
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return False
    if inner in ("True", "False", "None"):
        return False
    if inner.startswith("big ") or len(inner) > 3 and inner.endswith("u64"):
        return False
    if inner.find(".") >= 0 or inner.find("e") >= 0:
        return False
    return True

def is_neg_int_const_leaf(n: Node) -> bool:
    # Negative integer literal (UnaryOp(USub)): when a fixed width is expected, un.neg emits at that
    # width (e.g. `d: i16 = -12345`).
    if n.kind == "BIN" and n.head[0:8] == "UnaryOp(" and len(n.kids) == 1:
        if head_args(n.head) == "-" and is_int_const_leaf(n.kids[0]):
            return True
    return False

def is_big_typed_lit(n: Node) -> bool:
    # Shapes accepted into a Big target: a plain integer literal, or a unary +/- integer literal
    # (the unary node is typed big while the operand stays int). Large u64 literals (e.g. 2**63) under
    # a big annotation are typed literals too (rewritten as const.big).
    if is_int_const_leaf(n):
        return True
    if is_u64_const_leaf(n):
        return True
    if n.kind == "BIN" and n.head[0:8] == "UnaryOp(":
        op: str = head_args(n.head)
        if op in ("-", "+"):
            if len(n.kids) == 1 and is_int_const_leaf(n.kids[0]):
                return True
    return False

def gen_empty_list_want(m: IrMod, f: IrFn, want: str) -> int:
    # Typed literal: an empty list literal is constructed per annotation (list.new{} ; list[T]).
    v: int = e_list_new(m, f, [], want)
    rc_temp_push(m, f, v)
    return v

def boxed_list_literal(n: Node, src: str, dst: str) -> bool:
    # Only fresh literal rows may be constructed in the dynamic representation.
    # Existing list[bool] aliases must still fail the normal storage check.
    if n.head != "List" or src == dst:
        return False
    while src.startswith("list[") and dst.startswith("list["):
        src = src[5:len(src) - 1]
        dst = dst[5:len(dst) - 1]
    return src == IR_BOOL and dst == "unknown"


def gen_list_typed_literal(m: IrMod, f: IrFn, env: Env, n: Node, want: str, strict: int) -> int:
    # Annotated list assignment: a non-empty list literal is constructed with want when the target
    # storage type and literal share the same container kind; elements coerce to want's element type
    # and the container type is want (not the literal's inferred type). E.g. `h: list = [1, 2]` has
    # want=list[unknown] (bare list hole) so int -> unknown passes through; `x: list[float] = [1, 2]`
    # emits a convert for int -> float.
    et: str = want[5:len(want) - 1]
    vals: list[int] = []
    fresh_vals: list[int] = []
    ex_l: str = m.expect
    i: int = 0
    while i < len(n.kids):
        if n.kids[i].kind == "SEQ" and n.kids[i].head in ("List", "Tuple"):
            m.expect = et
        else:
            m.expect = ex_l
        ety: str = expr_type(m, env, n.kids[i])
        if boxed_list_literal(n.kids[i], ety, et):
            ev: int = gen_list_typed_literal(m, f, env, n.kids[i], et, strict)
            ety = et
        else:
            ev = gen_expr(m, f, env, n.kids[i])
        rty: str = et
        if et == "unknown":
            # coerce(x, unknown): float -> unknown boxes via CPYFLOAT (push_temp any_heap =
            # conservative temp + fresh; container construction takes that reference); None/bool use
            # the canonical singleton box; the rest pass through as machine words with the vreg static
            # type staying the element type.
            if ety == IR_FLOAT:
                ev = e_call_rt(m, f, "pa_any_from_f64", "unknown", [ev])
                rc_temp_push_unknown(m, f, ev)
                fresh_add(f, ev)
                # After boxing, the vreg static type is unknown (not float): ownership classification
                # must use the unknown domain to hit fresh_take -> rc_temp_take after container
                # construction. Otherwise the fresh box is neither taken nor retained and both temp
                # stack and container release it (runtime rc double-free).
                rty = "unknown"
            elif ety == IR_NONE or ety == IR_BOOL or (
                    ty_opt_inner(ety) != "" and ty_opt_inner(ety) != IR_NONE
                    and is_num_ty(ty_opt_inner(ety)) == 0):
                ev = coerce(m, f, ev, ety, "unknown")
                rty = "unknown"
            else:
                rty = ety
        else:
            if strict == 1:
                check_list_actual(m, f, env, n.kids[i], ety, et)
                decl_cross_guard(ety, et, "list literal element")
            if bad_elem_ty(m.imports, ety, et) == 1:
                nv: int = promote_container(m, f, ev, ety, et)
                if nv < 0:
                    unsup("list literal element conversion not supported: " + ety + " -> " + et)
                ev = nv
                ety = et
            ev = coerce_receiver(m, f, ev, ety, et)
            if ety == "unknown":
                # retain_elem criterion is the vreg static type after coerce: unknown -> annotated
                # element type (e.g. an Any value into list[Reading]) emits no coerce instruction, so
                # the vreg is still accounted as unknown and retain goes through the registry (pa_rc_inc_unknown).
                rty = "unknown"
        # Ownership class matches retain_elem(v, list_kind(want)): retain is decided by the vreg
        # static type after coerce (heap / unknown / scalar).
        if is_heap(m.imports, rty):
            if fresh_take(f, ev) == 1:
                fresh_vals.append(ev)
            else:
                rc_inc(m, f, ev)
        elif rty == "unknown":
            if fresh_take(f, ev) == 1:
                fresh_vals.append(ev)
            else:
                rc_inc_unknown(m, f, ev)
        vals.append(ev)
        i += 1
    m.expect = ex_l
    v: int = e_list_new(m, f, vals, want)
    rc_temp_push(m, f, v)
    i = 0
    while i < len(fresh_vals):
        rc_temp_take(m, f, fresh_vals[i])
        i += 1
    return v

def target_want_ty(m: IrMod, env: Env, f: IrFn, tg: Node) -> str:
    # Static type of an assignment/annotation target (source of the expected type for empty list literals).
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        # A cell name's storage slot type is list[T]; the assignment target type is still the original T.
        ci_cap: int = closure_index(nm, f.cells)
        if ci_cap >= 0:
            return f.cells[ci_cap].ty
        s: int = fn_slot_find(f, nm)
        if s >= 0:
            return f.slot_ty[s]
        gi: int = gfind(m, nm)
        if gi >= 0:
            return m.globals_t[gi]
        vi: int = env.find(nm)
        if vi >= 0:
            return env.tys[vi]
        return ""
    if is_attribute_expr(tg):
        attr: str = tg.head[11:len(tg.head) - 1]
        mod_wt: str = pymod_node_module(m.imports, tg.kids[0])
        if mod_wt != "":
            ci_wt: int = pymod_const_idx(m.imports, mod_wt, attr)
            if ci_wt >= 0:
                return m.imports.constants[ci_wt].ty
            return ""
        bt: str = expr_type(m, env, tg.kids[0])
        ci: int = cls_find(m.imports, bt)
        if ci < 0:
            return ""
        fi: int = cls_field_find(m.imports.registry.items[ci], attr)
        if fi < 0:
            return ""
        return m.imports.registry.items[ci].field_tys[fi]
    if tg.kind == "BIN" and tg.head == "Subscript":
        # A slice RHS is a sequence; do not pre-construct it from a single element type.
        if len(tg.kids) == 2 and is_slice_node(tg.kids[1]):
            return ""
        bt2: str = expr_type(m, env, tg.kids[0])
        return container_elem_ty(m.imports, bt2)
    return ""

def gen_stmt_inner(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    k: str = n.kind
    # struct declarations are tabled during module prescan; no runtime action at statement position.
    if k == "STRUCTDEF":
        return
    if k == "LABELED":
        h: str = n.head
        if h == "AnnAssign":
            ann: Node = grp(n, "annotation:")[0]
            ty: str = ann_ty(m.imports, ann)
            tgw0: Node = grp(n, "target:")[0]
            if ann.head == "Name(object)" or ann.head == "Name(Any)":
                if is_name_expr(tgw0):
                    dyn_slot: int = fn_slot_find(f, head_args(tgw0.head))
                    if dyn_slot >= 0:
                        f.ann_unknown[dyn_slot] = 1
            vals: list[Node] = maybe_grp(n, "value:")
            if len(vals) > 0 and mod_is_environ_ref(m.imports, vals[0]):
                unsup("os.environ is a process-environment snapshot; copy with dict(os.environ) or write via os.environ[key] = value")
            if not vals:
                # `p: Point` declaration only: allocate a zero-filled payload (uninitialized = zero).
                if struct_find(m.semantic.c_imports, ty) >= 0:
                    zobj: int = builder_def(m, f, ty, rec_number("struct.new", str(struct_size(m.semantic.c_imports, ty))))
                    rc_temp_push(m, f, zobj)
                    gen_assign_to(m, f, env, tgw0, zobj, ty)
                return
            # A bare `x: list = []` annotation has no element type, but typecheck refines the hole
            # from use points (x.append(1) -> list[int]); lowering uses the refined target type.
            # Prefer the target's current type when it is already a concrete list[T].
            if is_empty_list_lit(vals[0]) and ty[0:5] == "list[" and ty[5:len(ty) - 1] == "unknown":
                tgw: Node = grp(n, "target:")[0]
                want1: str = target_want_ty(m, env, f, tgw)
                if want1.startswith("list[") and want1[5:len(want1) - 1] != "unknown":
                    ty = want1
            v: int = -1
            vty0: str = ""
            exp0: str = m.expect
            m.expect = ty
            want_lit: str = ""
            typed_lit: bool = False
            if is_name_expr(tgw0):
                want_lit = target_want_ty(m, env, f, tgw0)
            # Non-empty lists are constructed with the target storage type; fall back to the annotation when no slot type is known.
            if vals[0].kind == "SEQ" and vals[0].head == "List" and len(vals[0].kids) > 0:
                if want_lit[0:5] != "list[":
                    want_lit = ty
                if want_lit[0:5] == "list[":
                    typed_lit = True
            strict_lit: int = 1
            if ann.kind == "LEAF" and ann.head == "Name(list)":
                strict_lit = 0
            if is_empty_list_lit(vals[0]) and ty[0:5] == "list[":
                v = gen_empty_list_want(m, f, ty)
                vty0 = ty
            elif (vals[0].kind == "SEQ" and vals[0].head == "Tuple" and
                    len(vals[0].kids) == 0 and ty_is_tuple_ty(ty) == 1):
                # Empty tuple literal typed literal (target storage type want).
                v = e_tuple_new(m, f, [], ty)
                rc_temp_push(m, f, v)
                vty0 = ty
            elif typed_lit:
                v = gen_list_typed_literal(m, f, env, vals[0], want_lit, strict_lit)
                vty0 = want_lit
            elif dynamic_dict_literal(vals[0], ty):
                if not ty_is_dict_ty(want_lit):
                    want_lit = ty
                v = gen_dict_literal(m, f, env, vals[0], want_lit)
                vty0 = want_lit
            elif is_fixed_wide_ty(ty) and is_int_const_leaf(vals[0]):
                # Typed literal: an integer constant under a fixed-width annotation emits at that width
                # (accept_literal_into; large u64 literals use gen_expr's u64 suffix path).
                v = e_const_int_ty(m, f, int(const_inner(vals[0].head)), ty)
                vty0 = ty
            elif ty == "big" and is_big_typed_lit(vals[0]):
                # Integer literal under a big annotation -> const.big (fold_big_ann form; negative
                # literals are const.big + pa_big_neg).
                v = gen_big_ann_value(m, f, env, vals[0])
                vty0 = "big"
            else:
                if vals[0].kind == "CALL" and vals[0].params == "":
                    vals[0].params = "lazy_ret:" + ty
                v = gen_expr(m, f, env, vals[0])
                vty0 = expr_type(m, env, vals[0])
                # A negative integer literal with an expected fixed width emits a fixed-width un.neg;
                # sync the static type to the target width here (otherwise an identity convert would be emitted).
                if vty0 == IR_INT and is_fixed_wide_ty(ty) and is_neg_int_const_leaf(vals[0]):
                    vty0 = ty
            m.expect = exp0
            if not (ann.kind == "LEAF" and ann.head in ("Name(list)", "Name(dict)")):
                check_list_actual(m, f, env, vals[0], vty0, ty)
            gen_assign_to(m, f, env, grp(n, "target:")[0], v, vty0)
            if vty0.startswith("func("):
                pymod_copy_choices(m, f, grp(n, "target:")[0], vals[0])
            return
        if h == "Assign":
            vals2: list[Node] = grp(n, "value:")
            if len(vals2) > 0 and mod_is_environ_ref(m.imports, vals2[0]):
                unsup("os.environ is a process-environment snapshot; copy with dict(os.environ) or write via os.environ[key] = value")
            v2: int = -1
            vty2: str = ""
            want0: str = ""
            tg_first: Node = Node()
            ntgt: int = 0
            jw: int = 0
            while jw < len(n.groups):
                if n.groups[jw].label == "target:":
                    ntgt += 1
                    tg_first = n.groups[jw].kids[0]
                jw += 1
            if ntgt == 1:
                want0 = target_want_ty(m, env, f, tg_first)
            exp2: str = m.expect
            expt: str = ""
            if ntgt == 1:
                expt = assign_target_ty(m, env, tg_first)
                if expt != "":
                    m.expect = expt
                if want0 == "":
                    want0 = expt
            is_attr_tg: bool = False
            if ntgt == 1 and is_attribute_expr(tg_first):
                is_attr_tg = True
            if is_empty_list_lit(vals2[0]) and want0[0:5] == "list[":
                v2 = gen_empty_list_want(m, f, want0)
                vty2 = want0
            elif is_fixed_wide_ty(want0) and is_int_const_leaf(vals2[0]):
                # Assignment to an existing fixed-width target = typed literal (accept_literal_into).
                v2 = e_const_int_ty(m, f, int(const_inner(vals2[0].head)), want0)
                vty2 = want0
            elif typed_container_want(m, f, env, vals2[0], ntgt, want0):
                if vals2[0].head == "Dict":
                    v2 = gen_dict_literal(m, f, env, vals2[0], want0)
                else:
                    st_l: int = 0
                    if is_name_expr(tg_first) and name_declared_ann(m, f, env, head_args(tg_first.head)):
                        st_l = 1
                    elif is_attribute_expr(tg_first) and len(tg_first.kids) == 1:
                        attr_l: str = tg_first.head[11:len(tg_first.head) - 1]
                        bt_l: str = expr_type(m, env, tg_first.kids[0])
                        ci_l: int = cls_find(m.imports, ty_opt_strip(bt_l))
                        if ci_l >= 0 and cls_field_find(m.imports.registry.items[ci_l], attr_l) >= 0:
                            st_l = 1 if cls_field_annotated(m.imports, ci_l, attr_l) == 1 else 0
                    v2 = gen_list_typed_literal(m, f, env, vals2[0], want0, st_l)
                vty2 = want0
            elif expt == "big" and is_attr_tg and is_big_typed_lit(vals2[0]):
                # For fixed-width/big field targets, an integer literal to an owning field target is emitted directly as const.big.
                v2 = gen_big_value(m, f, env, vals2[0])
                vty2 = "big"
            else:
                v2 = gen_expr(m, f, env, vals2[0])
                vty2 = expr_type(m, env, vals2[0])
            m.expect = exp2
            j: int = 0
            while j < len(n.groups):
                if n.groups[j].label == "target:":
                    gen_assign_to(m, f, env, n.groups[j].kids[0], v2, vty2)
                    if vty2.startswith("func("):
                        pymod_copy_choices(m, f, n.groups[j].kids[0], vals2[0])
                j += 1
            if ntgt == 1:
                note_function_value(m, f, tg_first, vals2[0])
            ft_assign_hook(m, n, vals2[0])
            return
        if h.startswith("AugAssign("):
            gen_augassign(m, f, env, n)
            return
        unsup("statement " + h)
    if k == "IF":
        gen_if(m, f, env, n)
        return
    if k == "WHILE":
        gen_while(m, f, env, n)
        return
    if k == "FOR":
        if n.head == "For async":
            gen_async_for(m, f, env, n)
        else:
            gen_for(m, f, env, n)
        return
    if k == "TRY":
        gen_try(m, f, env, n)
        return
    if k == "WITH":
        gen_with(m, f, env, n)
        return
    if k == "BIN":
        if n.head == "ExprStmt":
            check_decl_list_call(m, f, env, n.kids[0])
            gen_expr(m, f, env, n.kids[0])
            return
        if n.head == "Raise":
            gen_raise(m, f, env, n)
            return
        if n.head == "Assert":
            gen_assert(m, f, env, n)
            return
        if n.head == "Delete":
            gen_delete(m, f, env, n)
            return
        if n.head == "Return":
            if f.is_coro == 1:
                gen_return_coro_hook(m, f, env, n)
                return
            rv2: int = -1
            pending_ret: int = 0
            rty2: str = IR_NONE
            if len(n.kids) > 0:
                if is_empty_list_lit(n.kids[0]) and f.ret[0:5] == "list[":
                    rv2 = gen_empty_list_want(m, f, f.ret)
                    rty2 = f.ret
                elif is_fixed_wide_ty(f.ret) and is_int_const_leaf(n.kids[0]):
                    # Integer literal for a fixed-width return type emits at that width.
                    rv2 = e_const_int_ty(m, f, int(const_inner(n.kids[0].head)), f.ret)
                    rty2 = f.ret
                elif f.ret == "big" and is_big_typed_lit(n.kids[0]):
                    # Literal for a big return type -> const.big (accept_literal_into).
                    rv2 = gen_big_value(m, f, env, n.kids[0])
                    rty2 = "big"
                elif dynamic_dict_literal(n.kids[0], f.ret):
                    rv2 = gen_dict_literal(m, f, env, n.kids[0], f.ret)
                    rty2 = f.ret
                else:
                    rv2 = gen_expr(m, f, env, n.kids[0])
                    rty2 = expr_type(m, env, n.kids[0])
                if f.ret != IR_NONE:
                    # Explicit return annotation boundary: reject cross-domain mismatches (inferred returns/synthetic functions unchanged).
                    fnn: Node = fn_ast_node(m, f)
                    ret_ann: list[Node] = maybe_grp(fnn, "returns:")
                    if len(ret_ann) > 0 and fnn.dc_synth == 0:
                        if lh_ann_explicit_unknown(ret_ann[0]) == 1:
                            if ty_is_dict_ty(rty2) and ty_is_dict_ty(f.ret):
                                check_list_actual(m, f, env, n.kids[0], rty2, f.ret)
                            else:
                                check_dynamic_list_alias(rty2, f.ret)
                        decl_cross_guard(rty2, f.ret, "return statement")
                    # Widen container element domain on return (e.g. -> list[float] returning [1, 2]):
                    # rebuild element by element; never pass an int bit pattern through as a double.
                    rty_src: str = fn_vty(f, rv2)
                    if rty_src == "":
                        rty_src = rty2
                    if bad_elem_ty(m.imports, rty_src, f.ret) == 1:
                        rp2: int = promote_container_pa(m, f, rv2, rty_src, f.ret)
                        if rp2 < 0:
                            rp2 = promote_container(m, f, rv2, rty_src, f.ret)
                        if rp2 < 0:
                            unsup("return element conversion not supported: " + rty_src +
                                  " -> " + f.ret)
                        if rp2 >= 0:
                            rv2 = rp2
                    if f.ret == "unknown" and ty_is_tuple_ty(rty2) == 1:
                        # When a mixed return erases to unknown, tuple float/bool/None elements must be boxed,
                        # otherwise dynamic indexing on the caller reads raw bit patterns (corrupt mixed returns).
                        rv2 = tuple_unknown_box(m, f, rv2, rty2)
                        rty2 = fn_vty(f, rv2)
                    rv2 = coerce_receiver(m, f, rv2, rty2, f.ret)
                # Criterion = vreg static type after coerce.
                rtv2: str = own_ret_ty(f, rv2, rty2)
                # Unknown source emits RcIncUnknown (own_return_value).
                if rtv2 == "unknown":
                    rc_inc_unknown(m, f, rv2)
                elif is_heap(m.imports, rtv2):
                    # own_return_value: fresh values transfer via take (net push unchanged, matching a
                    # direct rc_temp_take), others retain one copy.
                    if fresh_take(f, rv2) == 1:
                        rc_temp_take(m, f, rv2)
                    else:
                        rc_inc(m, f, rv2)
                # A finally/exit can replace this return. Keep its owned value
                # on the temporary stack until cleanup actually falls through.
                if (find_cleanup(f, "finally") >= 0 or find_cleanup(f, "with") >= 0) and find_cleanup(f, "zc") < 0:
                    if is_heap(m.imports, rtv2):
                        rc_temp_push_borrowed(m, f, rv2)
                        pending_ret = 1
                    elif rtv2 == "unknown":
                        rc_temp_push_unknown(m, f, rv2)
                        pending_ret = 2
            emit_cleanup_exits(m, f, env, 0)
            if pending_ret == 1:
                rc_temp_take(m, f, rv2)
            elif pending_ret == 2:
                rc_inc_unknown(m, f, rv2)
            if f.rc_pushes > 0 and f.fn_mark >= 0:
                rc_cleanup(m, f, f.fn_mark)
                f.fn_mark_used = 1
            record_early_site(m, f)
            release_heap_slots(m, f)
            e_return(m, f, rv2)
            return
        unsup("statement " + n.head)
    if k == "LEAF":
        if n.head[0:8] == "CImport ":
            if not mod_is_toplevel_label(m, f.label) or not m.semantic.c_imports.aliases:
                unsup("cimport outside module scope")
            return
        if n.head[0:7] == "Import ":
            # Python modules emit import.module; native aliases are registered at compile time only.
            if pymod_gen_import(m, f, n):
                return
            for native_item in mod_import_items(n.head):
                mod_alias_add(m.imports, native_item.bind, native_item.mod)
            return
        if n.head[0:11] == "ImportFrom(":
            # Dataclass decorators are expanded at compile time; only members still needing runtime binding are handled here.
            if pymod_fromimport(m, f, n, env):
                return
            mod0: str = n.head[11:len(n.head) - 1]
            if mod0 == "":
                unsup("from-import (relative)")
            if not mod_is_native(mod0):
                unsup("from-import " + mod0)
            mod_scan_import_from(m.imports, n)
            labs0: list[str] = n.labels
            if len(labs0) == 1:
                if labs0[0] == "*":
                    unsup("from-import " + mod0 + " *")
            j0: int = 0
            while j0 < len(labs0):
                nm0: str = labs0[j0]
                if mod0 == "c" or natcls_ctor_row(mod0, nm0) != "" or natcls_modfn_row(mod0, nm0) != "":
                    # Native class constructor / native module function: compile-time alias, no IR.
                    pass
                elif mod0 == "random" and rnd_imp_row(nm0) != "":
                    # random rng-first-arg members (getrandbits/randrange): compile-time alias, no IR.
                    pass
                elif coll_is_member(mod0, nm0):
                    pass
                elif mod0 == "json" and (nm0 in ("parse", "stringify")):
                    pass
                elif mod0 == "sys" and nm0 == "argv":
                    argname: str = nm0
                    if j0 < len(n.imp_names):
                        argname = n.imp_names[j0]
                    argidx: int = gfind(m, argname)
                    if argidx < 0 or not mod_is_toplevel_label(m, f.label):
                        unsup("sys.argv local import")
                    store_global(m, f, argidx, e_call_rt(m, f, "pa_sys_argv", "list[str]", []))
                elif mod0 == "os.path" and nm0 == "join":
                    pass
                elif mod0 == "asyncio" and asyncio_imp_ty(nm0) != "":
                    # asyncio member names (run/sleep/gather/Future/...) bind without IR (compile-time native alias).
                    pass
                elif mod0 == "subprocess" and nm0 in ("TimeoutExpired", "CalledProcessError", "SubprocessError"):
                    # subprocess exceptions are same-named builtin exceptions (not in MOD_FUNCS/MOD_CONSTS, so no
                    # global slot); the bare name stays on the builtin exception path, no IR.
                    pass
                elif mod0 == "operator" and op_import_ty(nm0) != "":
                    # operator members (compile-time alias, no IR; call sites specialize by argument).
                    pass
                elif mod0 == "os" and nm0 == "environ":
                    # environ is a dynamic snapshot rebuilt on each access; from-import would freeze it into a
                    # one-shot global dict (later writes change only the snapshot), so fail-closed explicitly.
                    unsup("from-import os member environ（请 import os 后使用 os.environ）")
                elif mod_fn_row(mod0, nm0) == "":
                    if mod_const_row(m.options, mod0, nm0) == "":
                        unsup("from-import " + mod0 + " member " + nm0)
                    if not mod_is_toplevel_label(m, f.label):
                        unsup("from-import " + mod0 + " member " + nm0 +
                              " (函数内常量导入未建模)")
                    gv: int = mod_const_emit(m, f, mod0, nm0)
                    gi0: int = gfind(m, n.imp_names[j0] if j0 < len(n.imp_names) else nm0)
                    if gi0 < 0:
                        unsup("from-import " + mod0 + " member " + nm0)
                    store_global(m, f, gi0, gv)
                elif not mod_is_toplevel_label(m, f.label):
                    # Function-local from-import of a function name: compile-time alias, no IR; accepted.
                    pass
                j0 += 1
            return
        if n.head[0:9] == "Nonlocal ":
            for nv in n.imp_names:
                if closure_index(nv, f.captures) < 0:
                    unsup("nonlocal outside immediate parent " + nv)
            return
        if n.head[0:7] == "Global ":
            # global declarations emit no instruction but keep the statement-level mark register number.
            return
        if n.head == "Pass":
            return
        if n.head == "Break":
            if len(f.loops_end) == 0:
                unsup("break outside loop")
            # break cleans up to loop entry depth, leaves exception regions and runs finally, then jumps to the exit.
            if len(f.loops_ck) > 0:
                emit_cleanup_exits(m, f, env,
                                   f.loops_ck[len(f.loops_ck) - 1])
            e_jump(m, f, f.loops_end[len(f.loops_end) - 1])
            return
        if n.head == "Continue":
            if len(f.loops_cont) == 0:
                unsup("continue outside loop")
            if len(f.loops_ck) > 0:
                emit_cleanup_exits(m, f, env,
                                   f.loops_ck[len(f.loops_ck) - 1])
            e_jump(m, f, f.loops_cont[len(f.loops_cont) - 1])
            return
        unsup("statement leaf " + n.head)
    if k == "FUNCDEF":
        gen_funcdef(m, f, env, n)
        return
    if k == "CLASSDEF":
        gen_classdef(m, f, env, n)
        gen_class_decos(m, f, env, n)
        return
    if k == "MATCH":
        mt_gen_match(m, f, env, n)
        return
    unsup("statement kind " + k)

def gen_funcdef(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    nm: str = head_args(n.head)
    fi: int = fn_find(m, nm)
    if f.idx != 0:
        # Nested defs may reuse names across scopes: key the table entry by name + current compile index.
        fi = fn_find_at(m, nm, len(m.funcs))
    if fi <= 0:
        unsup("function not precomputed: " + nm)
    fidx: int = m.fn_expected[fi - 1]
    if len(m.funcs) != fidx:
        unsup("function index order mismatch: " + nm)
    if f.idx == 0:
        init_defaults(m, f, env, fi, n)
    # Generators and coroutines occupy two function slots; dispatch on the kind flag first.
    if fi - 1 < len(m.fn_gen) and m.fn_gen[fi - 1] == 1:
        gen_funcdef_gen_hook(m, f, env, n, nm, fi, fidx)
        return
    if m.fn_async[fi - 1] == 1:
        gen_funcdef_async_hook(m, f, env, n, nm, fi, fidx)
        return
    fty: str = fn_fty(m, fi)
    if f.idx == 0:
        # Module-level def: bind to the same-named global (func.addr static closure + store_global RC rules).
        if ft_has_lru_decorator(m.imports, n) == 1:
            decor_rebound_add(m, nm)
        if len(m.lower_lanes) > fi and m.lower_lanes[fi] != 0:
            # Walk declarations in source order in every child. A skipped
            # function still occupies its global index and consumes any
            # pending constructor-release sites. No class body is skipped.
            if m.lower_lanes[fi] == 1:
                lower_skip_fn(m, IrFn(fidx, nm, m.fn_info[fi-1].abi_return))
            else:
                packet_state: list[int] = lower_start_packet(m)
                compile_fn(m, n, fi, 0, [], [])
                lower_end_packet(m, packet_state)
            return
        if len(m.packets) > fidx and m.packets[fidx] != "":
            restored: IrFn = IrFn(fidx, nm + "_" + str(fidx), m.fn_info[fi - 1].abi_return)
            lower_restore_body(m, restored)
        else:
            compile_fn(m, n, fi, 0, [], [])
        fv: int = e_func_addr(m, f, fidx, fty)
        gi: int = gfind(m, nm)
        if gi < 0:
            unsup("function global not found: " + nm)
        store_global(m, f, gi, fv)
        if cm_func_has(m, fi) == 1:
            cm_apply(m, f, env, n, nm, gi, -1)
        else:
            ft_apply_decorators(m, f, env, n, nm, fi, fty)
        return
    # Nested def: compile the function and bind a local slot (lower_closure.py).
    if ft_has_lru_decorator(m.imports, n) == 1:
        unsup("nested lru_cache decorator")
    emit_nested_bind(m, f, env, n, fidx, fty)
    if cm_func_has(m, fi) == 1:
        s_cm: int = fn_slot_find(f, nm)
        if s_cm < 0:
            unsup("contextmanager nested bind missing: " + nm)
        cm_apply(m, f, env, n, nm, -1, s_cm)

def compile_fn(m: IrMod, n: Node, fi: int, nested: int, caps: list[ClosureEntry], checked: list[str]) -> None:
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    plan: BodyPlan = m.body_plans[fi]
    f: IrFn = IrFn(fidx, nm + "_" + str(fidx), plan.return_type)
    closure_setup(m, f, n, nested, fi, caps)
    f.checked_cells = checked
    m.funcs.append(f)
    # Construction wrappers may leave pending early-release sites.
    consume_leaks(m, f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    pn: list[str] = plan.pnames
    pt: list[str] = m.fn_info[fi - 1].params
    f.pnames = pn
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = pn[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
        i += 1
    # Vararg slots are held as lists; read expressions use the variadic tuple type.
    i = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "vararg":
            sv: int = fn_slot_find(f, a.name)
            if sv >= 0:
                f.vararg_slots.append(sv)
        i += 1
    # A wrapper capturing a unique decorated callable can bind through
    # its definition, but must still invoke the captured object.
    if nested == 1 and fi <= len(m.fn_info) and m.policy.call_binding:
        parent: int = m.fn_info[fi - 1].parent
        target: int = m.decor_targets.get(parent, -1)
        if target > 0 and factory_result(m, parent) == fi:
            names: list[str] = fn_pnames_of(m, parent)
            if len(names) == 1 and closure_index(names[0], f.captures) >= 0:
                # A preceding decorator may already have changed the ABI.
                captured: str = f.captures[closure_index(names[0], f.captures)].ty
                if captured == fn_fty(m, target):
                    f.value_defs[names[0]] = target
    body: list[Node] = grp(n, "body:")
    env: Env = bind_body_plan(m, f, plan)
    alloc_env_slot(f, nested, m.policy.call_binding)
    # Synthetic functions use the definition line; ordinary functions use their own declaration line.
    m.cur_line = n.line
    f.fn_mark = fn_alloc(f)  # fn_mark (leaves only a dead vreg %0 when no temporaries are produced)
    # Final heap param entry retain/release shape is decided by whether the body writes the param.
    f.ownership.written_params = param_stored_list(m.imports, pn, pt, body)
    emit_param_prolog(m, f)
    emit_dyn_list_param_guards(m, f, pt, [])
    # Create cells after the param prologue and before the body.
    emit_cells(m, f)
    gen_stmts(m, f, env, body)
    if not fn_term(f):
        if f.rc_pushes > 0 and f.fn_mark >= 0:
            rc_cleanup(m, f, f.fn_mark)
            f.fn_mark_used = 1
        record_early_site(m, f)
        release_heap_slots(m, f)
        if is_dyn_ty(f.ret) or ty_union_domain(f.ret) == 1:
            rv_imp: int = e_call_rt(m, f, "pa_dyn_none", "unknown", [])
            e_return(m, f, rv_imp)
        else:
            e_return(m, f, -1)
    if f.fn_mark_used == 1 or (fn_term(f) == 1 and f.rc_pushes > 0):
        # Keep the entry mark when the function body produces temporary references.
        insert_fn_mark(f, n.line)
    guard_locals(m, f)
    py_scope_leave(m.imports)


def for_fix_after_refine(m: IrMod, stmts: list[Node], env: Env) -> None:
    # Module-level empty dict key/value holes are finalized only after refine_empty_globals, while
    # for-target global type degradation already ran on unrefined types during infer_module_globals
    # (typecheck backfills holes before hoisting globals, the reverse order). Rerun for-target
    # registration with the refined iterable type: only concrete conflicting types degrade to unknown;
    # other globals are untouched.
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "FOR":
            tgf: Node = grp(st, "target:")[0]
            itf: Node = grp(st, "iter:")[0]
            ftyf: str = ""
            try:
                ityf: str = expr_type(m, env, itf)
                if ty_is_dict_ty(ityf) or ty_is_set_ty(ityf):
                    ftyf = keyed_elem_ty(m.imports, ityf)
                elif ty_is_list_ty(ityf) == 1:
                    ftyf = m.semantic.types.list_element(ityf)
                elif ty_is_tuple_ty(ityf) == 1:
                    ftyf = tuple_iter_elem_ty(m.imports, ityf)
            except ValueError:
                ftyf = ""
            if ftyf != "":
                for_target_infer_globals(m, env, tgf, ftyf)
            j: int = 0
            while j < len(st.groups):
                for_fix_after_refine(m, st.groups[j].kids, env)
                j += 1
        elif k in ("IF", "WHILE", "TRY", "WITH", "MATCH"):
            j2: int = 0
            while j2 < len(st.groups):
                for_fix_after_refine(m, st.groups[j2].kids, env)
                j2 += 1
        i += 1

#. Workers own a frozen declaration snapshot. Transfer the original
# Rec fields, not a dump/reparse: hidden slot, ownership and vreg facts
# never appear in textual IR. Control separators are checked before use.
def lower_pack_ints(xs: list[int]) -> str:
    values: list[str] = []
    for x in xs:
        values.append(str(x))
    return ",".join(values)

def lower_unpack_ints(text: str) -> list[int]:
    out: list[int] = []
    if text != "":
        for field in text.split(","):
            out.append(int(field))
    return out

# Fixed-width packet record: opcode, destination, prefix, type, source line,
# ordered reads, primary payload, secondary payload. Never ship rendered IR.
def lower_pack_record(fields: list[str], r: Rec) -> None:
    op: str = r.op
    data: IROperands = r.operands
    first: str = ""
    second: str = ""
    if op in ("load.slot", "store.slot", "slot.addr", "gen.set"):
        first = str(data.slot)
    elif op in ("load.global", "store.global", "load.extern", "store.extern", "global.addr"):
        first = str(data.global_id)
    elif op in ("const.str", "const.big"):
        first = str(data.literal)
    elif op in ("jump", "branch"):
        first = str(data.target)
    elif op in ("call.direct", "func.addr", "func.code"):
        first = str(data.function)
    elif op in ("vcall", "vcall.static", "super.vcall"):
        first = str(data.method)
    elif op in ("class.addr", "obj.new"):
        first = str(data.class_id)
    elif op == "import.module":
        first = str(data.module_id)
    elif op == "gen.new":
        first = str(data.frame)
    elif op in ("gen.await", "gen.yield"):
        first = str(data.state)
    elif op in ("const.int", "const.float", "struct.new", "struct.copy"):
        first = data.immediate
    elif op in ("call.rt", "call.extern", "class.extaddr"):
        first = data.symbol
    elif op.startswith("field."):
        first = str(data.offset)
    if op == "branch":
        second = str(data.target2)
    elif op == "super.vcall":
        second = str(data.class_id)
    fields.append(op)
    fields.append(str(r.dst))
    fields.append(str(r.dash))
    fields.append(r.typ)
    fields.append(str(r.line))
    fields.append(lower_pack_ints(r.uses))
    fields.append(first)
    fields.append(second)


def lower_packet_record(fn: IrFn, fields: list[str], pos: int) -> Rec:
    op: str = fields[pos]
    r: Rec = rec_simple(op)
    r.dst = int(fields[pos + 1])
    r.dash = int(fields[pos + 2])
    r.typ = fields[pos + 3]
    r.line = int(fields[pos + 4])
    r.uses = lower_unpack_ints(fields[pos + 5])
    data: IROperands = r.operands
    first: str = fields[pos + 6]
    if op in ("load.slot", "store.slot", "slot.addr", "gen.set"):
        data.slot = int(first)
    elif op in ("load.global", "store.global", "load.extern", "store.extern", "global.addr"):
        data.global_id = int(first)
    elif op in ("const.str", "const.big"):
        data.literal = int(first)
    elif op in ("jump", "branch"):
        data.target = int(first)
    elif op in ("call.direct", "func.addr", "func.code"):
        data.function = int(first)
    elif op in ("vcall", "vcall.static", "super.vcall"):
        data.method = int(first)
    elif op in ("class.addr", "obj.new"):
        data.class_id = int(first)
    elif op == "import.module":
        data.module_id = int(first)
    elif op == "gen.new":
        data.frame = int(first)
    elif op in ("gen.await", "gen.yield"):
        data.state = int(first)
    elif op in ("const.int", "const.float", "struct.new", "struct.copy"):
        data.immediate = first
    elif op in ("call.rt", "call.extern", "class.extaddr"):
        data.symbol = first
    elif op.startswith("field."):
        data.offset = int(first)
    if op == "branch":
        data.target2 = int(fields[pos + 7])
    elif op == "super.vcall":
        data.class_id = int(fields[pos + 7])
    elif op == "const.str" or op == "const.big":
        ids: list[int] = fn.literal_ids if op == "const.str" else fn.big_ids
        if data.literal < 0 or data.literal >= len(ids):
            unsup("invalid packet literal")
        data.literal = ids[data.literal]
    rec_seal(r)
    return r


def lower_pack_body(m: IrMod, fn: IrFn, dyn: int) -> str:
    sep: str = chr(4)
    fields: list[str] = [str(m.cur_line), str(m.expr_line), str(fn.has_handlers),
        lower_pack_ints(fn.params), sep.join(fn.param_ty), sep.join(fn.slot_ty),
        lower_pack_ints(fn.ownership.acquired), lower_pack_ints(fn.ownership.dynamic),
        lower_pack_ints(fn.ownership.written_params), lower_pack_ints(fn.ownership.borrowed),
        lower_pack_ints(fn.ownership.refined), sep.join(fn.vtypes), lower_pack_ints(fn.vnn),
        str(fn.nv), str(len(m.strings)), str(len(m.bigs)), sep.join(m.facts.dyn_box_sites[dyn:])]
    i: int = 0
    while i < len(m.strings):
        if m.strings[i].find(chr(3)) >= 0 or m.strings[i].find(chr(5)) >= 0:
            return ""
        fields.append(str(m.str_bytes[i]) + m.strings[i])
        i += 1
    for dec in m.bigs:
        fields.append(dec)
    header: str = chr(3).join(fields)
    fields.clear()
    weight: int = 0
    eager: bool = False
    for block in fn.blocks:
        weight += len(block.insts)
        if block.name.startswith("for.gen.body") or block.name.startswith("for.iter.fetch"):
            eager = True
        fields.append(block.name)
        fields.append(str(len(block.insts)))
        for r in block.insts:
            if r.op in ("call", "store.global", "global.addr", "func.code"):
                eager = True
            if r.op == "call.rt" and r.operands.symbol.startswith("pa_any_"):
                eager = True
            lower_pack_record(fields, r)
    mode: str = "E" if eager else "L"
    wire: str = header + chr(5) + mode + str(weight) + chr(5) + chr(3).join(fields)
    if wire.find(chr(1)) >= 0 or wire.find(chr(2)) >= 0:
        return ""
    return wire


def lower_restore_body(m: IrMod, fn: IrFn) -> None:
    parts: list[str] = m.packets[fn.idx].split(chr(5))
    if len(parts) != 3 or len(parts[1]) < 2 or parts[1][0] not in ("E", "L"):
        unsup("invalid parallel packet header")
    m.packets[fn.idx] = ""
    m.lowered += 1
    fields: list[str] = parts[0].split(chr(3))
    sep: str = chr(4)
    m.cur_line = int(fields[0])
    m.expr_line = int(fields[1])
    fn.has_handlers = int(fields[2])
    fn.params = lower_unpack_ints(fields[3])
    if fields[4] != "":
        fn.param_ty = fields[4].split(sep)
    if fields[5] != "":
        fn.slot_ty = fields[5].split(sep)
    fn.ownership.acquired = lower_unpack_ints(fields[6])
    fn.ownership.dynamic = lower_unpack_ints(fields[7])
    fn.ownership.written_params = lower_unpack_ints(fields[8])
    fn.ownership.borrowed = lower_unpack_ints(fields[9])
    fn.ownership.refined = lower_unpack_ints(fields[10])
    fn.ownership.check(len(fn.slot_ty), len(fn.params))
    fn.vtypes = fields[11].split(sep)
    fn.vnn = lower_unpack_ints(fields[12])
    fn.nv = int(fields[13])
    if len(fn.vtypes) != fn.nv or len(fn.vnn) != fn.nv or len(fn.params) != len(fn.param_ty):
        unsup("invalid parallel function metadata")
    m.funcs.append(fn)
    m.releases.pending_blocks.clear()
    m.releases.pending_owned.clear()
    strings: list[int] = []
    bigs: list[int] = []
    pos: int = 17
    while len(strings) < int(fields[14]):
        item: str = fields[pos]
        if item[0] == "0":
            strings.append(intern_str(m, item[1:]))
        else:
            strings.append(intern_bytes(m, item[1:]))
        pos += 1
    while len(bigs) < int(fields[15]):
        bigs.append(intern_big(m, fields[pos]))
        pos += 1
    if fields[16] != "":
        for note in fields[16].split(sep):
            m.facts.dyn_box_sites.append(note)
    fn.literal_ids = strings
    fn.big_ids = bigs
    fn.wire_weight = int(parts[1][1:])
    fn.wire = parts[2]
    # Global facts, captures, loop metadata and dump output need eager IR.
    if m.lazy_bodies == 0 or len(m.imports.registry.items) == 0 or parts[1][0] == "E":
        lower_load_blocks(fn)


def lower_load_blocks(fn: IrFn) -> None:
    fn.blocks = lower_packet_blocks(fn)
    fn.wire = ""
    fn.wire_weight = 0


def lower_packet_blocks(fn: IrFn) -> list[BBlk]:
    # Both eager restoration and deferred workers decode into private blocks.
    fields: list[str] = fn.wire.split(chr(3))
    blocks: list[BBlk] = []
    pos: int = 0
    while pos < len(fields):
        if pos + 2 > len(fields):
            unsup("short parallel block header")
        b: BBlk = BBlk(fields[pos])
        count: int = int(fields[pos + 1])
        pos += 2
        if count < 0 or count > (len(fields) - pos) // 8:
            unsup("invalid parallel block size")
        for j in range(count):
            b.insts.append(lower_packet_record(fn, fields, pos))
            pos += 8
        blocks.append(b)
    return blocks


def lower_skip_fn(m: IrMod, stub: IrFn) -> None:
    m.funcs.append(stub)
    m.releases.pending_blocks.clear()
    m.releases.pending_owned.clear()

def lower_start_packet(m: IrMod) -> list[int]:
    m.strings = []
    m.smap = {}
    m.str_bytes = []
    m.bigs = []
    return [len(m.globals_n), len(m.imports.registry.slots), len(m.funcs), len(m.releases.functions), len(m.facts.dyn_box_sites),
            len(m.wrappers), len(m.facts.imports), len(m.fn_names), len(m.fn_defaults),
            len(m.facts.extern_vars), m.dynamic_sites]

def lower_end_packet(m: IrMod, state: list[int]) -> None:
    before: int = state[2]
    if (len(m.funcs) != before + 1 or len(m.globals_n) != state[0] or len(m.imports.registry.slots) != state[1] or
            len(m.wrappers) != state[5] or len(m.facts.imports) != state[6] or
            len(m.fn_names) != state[7] or len(m.fn_defaults) != state[8] or
            len(m.facts.extern_vars) != state[9] or m.dynamic_sites != state[10]):
        unsup("parallel function changed declarations")
    fn: IrFn = m.funcs[before]
    if len(fn.cells) != 0 or fn.env_slot >= 0 or len(m.vt_wrappers) != 0:
        unsup("parallel function requires module wrappers")
    fixup_early_range(m, state[3])
    data: str = lower_pack_body(m, fn, state[4])
    if data == "":
        unsup("invalid parallel IR")
    m.packets[before] = data
