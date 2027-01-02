# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def nested_def_fty(m: IrMod, st: Node) -> str:
    # Key nested def inferred types by (name, line) since inference precedes compilation.
    nm: str = head_args(st.head)
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_names[i] == nm and m.fn_info[i].line == st.line:
            return fn_fty(m, i + 1)
        i += 1
    unsup("nested function not precomputed: " + nm)
    return ""


def ir_int_at(s: str, i: int) -> int:
    v: int = 0
    while i < len(s):
        c: str = s[i]
        if c < "0" or c > "9":
            break
        v = v * 10 + (ord(c) - 48)
        i += 1
    return v


def ir_blk_term(b: BBlk) -> int:
    if len(b.insts) == 0:
        return 0
    last: Rec = b.insts[len(b.insts) - 1]
    if last.op == "jump" or last.op == "branch" or last.op == "return":
        return 1
    if last.op == "call.rt" and is_noreturn_rt(last):
        return 1
    return 0


def ir_remap_bb(r: Rec, to_new: list[int]) -> None:
    rec_sync(r)
    first: int = r.operands.target
    if first < 0 or first >= len(to_new):
        unsup("invalid block target")
    r.operands.target = to_new[first]
    if r.op == "branch":
        second: int = r.operands.target2
        if second < 0 or second >= len(to_new) or len(r.uses) != 1:
            unsup("invalid branch operands")
        r.operands.target2 = to_new[second]
    rec_seal(r)


def ir_relocate_early_fin(f: IrFn) -> None:
    # Keep empty stub to preserve shard top-level symbol order.
    return


def raise_cause_v(m: IrMod, f: IrFn, env: Env, c: Node) -> int:
    # Evaluate cause expression first; explicit None emits sentinel 1 (0 = omitted).
    cty: str = expr_type(m, env, c)
    v: int = gen_expr(m, f, env, c)
    if cty == IR_NONE:
        return e_const_int(m, f, 1)
    if cty.startswith("type[") and flat_exception_type(m.imports, cty[5:len(cty) - 1]):
        obj: int = e_call_rt(m, f, "pa_exc_class_value_new", IR_EXC, [v, e_const_int(m, f, 0)])
        rc_temp_push(m, f, obj)
        return obj
    if cty == IR_EXC_OPT or cty == "unknown" or cty == "":
        return e_call_rt(m, f, "pa_exc_explicit_cause", IR_INT, [v])
    if not is_exc_value_ty(m.imports, cty):
        unsup("raise from requires an exception or None")
    return v



def gen_raise(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # Lower raise via rich instance, flat value, or registered name (exc before cause).
    kids: list[Node] = n.kids
    if not kids:
        # Bare raise re-raises current runtime exception.
        nm: str = "pa_reraise"
        if f.zc_depth > 0:
            nm = "pa_eh_reraise"
        e_call_rt_void(m, f, nm, [])
        return
    exc: Node = kids[0]
    has_cause: int = 0
    cause: Node = Node()
    if len(kids) > 1:
        has_cause = 1
        cause = kids[1]
    # Preserve line number of the exception expression node.
    m.cur_line = exc.line
    m.expr_line = exc.line
    ty: str = expr_type(m, env, exc)
    # Rich exceptions (with fields/methods) construct and throw an instance.
    cix: int = cls_find(m.imports, ty)
    module_ci: int = pymodcls_by_ty(m.imports, ty)
    if ((cix >= 0 and m.imports.registry.items[cix].is_exc == 1 and m.imports.registry.items[cix].rich == 1) or
            (module_ci >= 0 and m.imports.layouts[module_ci].is_exc == 1 and m.imports.layouts[module_ci].rich == 1)):
        inst: int = gen_expr(m, f, env, exc)
        if has_cause == 1:
            unsup("raise rich exception from cause")
        key: str = exc_local_key(m, ty)
        if cix < 0:
            key = m.imports.layouts[module_ci].key
        nv0: int = e_const_str(m, f, intern_str(m, key))
        e_call_rt_void(m, f, "pa_raise_instance", [inst, nv0])
        return
    # Flat exception instances throw by value; bare class names/ctors throw by registered name.
    if ty.startswith("type[") and exc.kind == "LEAF":
        bare_name: str = ty[5:len(ty) - 1]
        bare_ci: int = cls_find(m.imports, bare_name)
        if is_exc_name(bare_name) or (bare_ci >= 0 and m.imports.registry.items[bare_ci].is_exc == 1 and m.imports.registry.items[bare_ci].rich == 0):
            cls_obj: int = gen_expr(m, f, env, exc)
            empty_msg: int = e_const_int(m, f, 0)
            obj0: int = e_call_rt(m, f, "pa_exc_class_value_new", bare_name, [cls_obj, empty_msg])
            rc_temp_push(m, f, obj0)
            cause0: int = e_const_int(m, f, 0)
            if has_cause == 1:
                cause0 = raise_cause_v(m, f, env, cause)
            e_call_rt_void(m, f, raise_rt_name(f), [obj0, cause0])
            return
    flat_val: bool = False
    if ty == IR_EXC or is_exc_name(ty):
        flat_val = True
    else:
        ciy: int = cls_find(m.imports, ty)
        if ciy >= 0 and m.imports.registry.items[ciy].is_exc == 1 and m.imports.registry.items[ciy].rich == 0:
            ctor: Node = exc
            if exc.kind == "CALL":
                fkc: list[Node] = maybe_grp(exc, "func:")
                if len(fkc) == 1:
                    ctor = fkc[0]
            cname_v: list[str] = [""]
            named: int = 0
            if is_name_expr(ctor):
                named = exc_type_name_self(m, f, head_args(ctor.head), cname_v)
            elif is_attribute_expr(ctor):
                if pymodcls_exc_of_node(m, ctor) != "":
                    named = 1
            if named == 0:
                flat_val = True
    if flat_val:
        gen_raise_ctor(m, f, env, exc, has_cause, cause)
        return
    gen_raise_exc_mod(m, f, env, exc, has_cause, cause)


def store_exc_slot(m: IrMod, f: IrFn, s: int, v: int, ty: str) -> None:
    # Heap slot store: retain new, load old, store new, dec old.
    retain_elem(m, f, v)
    old: int = e_load_slot(m, f, s, ty)
    e_store_slot(m, f, s, v)
    rc_dec(m, f, old)
# Narrow inference for unannotated params/returns before setup_globals.
# Unproven types stay "" so infer_validate fails closed; unused method params become unknown.

def inf_ann_safe(imports_ctx: PyImportContext, n: Node) -> str:
    if n.kind == "":
        return ""
    return ann_ty(imports_ctx, n)
