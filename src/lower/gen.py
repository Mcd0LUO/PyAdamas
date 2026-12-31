# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def gen_frame_slot_ok(imports_ctx: PyImportContext, t: str) -> bool:
    # Generator resume frame holds scalar and heap slots; completion/close releases
    # heap slots (unknown slots release only definitely owned references).
    if async_scalar_ty(t):
        return True
    if t == "unknown":
        return True
    return is_heap(imports_ctx, t) == 1


def gen_params_ok(imports_ctx: PyImportContext, n: Node) -> bool:
    # Unannotated params are filled after precompute; slot checks catch unresolved ones.
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "vararg" or a.kind == "kwarg":
            i += 1
            continue
        if a.kind != "posonly" and a.kind != "arg" and a.kind != "kwonly":
            return False
        t: str = hole_ann_safe(imports_ctx, a.ann)
        if t != "" and not async_scalar_ty(t) and is_heap(imports_ctx, t) == 0 and t != "unknown":
            return False
        i += 1
    return True


def gen_is_num_ty(t: str) -> bool:
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT:
        return True
    return False


def gen_join_elem(a: str, b: str) -> str:
    # Narrow type join for generator yield inference: numeric tower promotes to float;
    # mixing u64, str, or None with other types returns '' (unmodeled).
    if a == "":
        return b
    if b == "":
        return a
    if a == b:
        return a
    if a == "unknown" or b == "unknown":
        return "unknown"
    if gen_is_num_ty(a) and gen_is_num_ty(b):
        if a == IR_FLOAT or b == IR_FLOAT:
            return IR_FLOAT
        return IR_INT
    return ""


def gen_value_ty(scope_ctx: PyImportContext, env: Env, e: Node) -> str:
    # Narrow syntax typer used when annotation is not Generator[...]; returns '' if unmodeled.
    if e.kind == "LEAF":
        h: str = e.head
        if h.startswith("Name("):
            nm: str = head_args(h)
            vi: int = env.find(nm)
            if vi >= 0:
                return env.tys[vi]
            return ""
        if h.startswith("Constant("):
            inner: str = const_inner(h)
            if inner in ("True", "False"):
                return IR_BOOL
            if inner == "None":
                return IR_NONE
            if node_has_label(e, "float"):
                return IR_FLOAT
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                return IR_STR
            if len(inner) > 1 and inner[0] == "b":
                return ""
            if inner.startswith("big "):
                return ""
            if len(inner) > 3 and inner.endswith("u64"):
                return "u64"
            return IR_INT
        return ""
    # Recognize both parser CALL/Call and desugared LABELED/Call.
    if e.kind == "CALL" or node_class(e) == "Call":
        fk0: list[Node] = maybe_grp(e, "func:")
        if len(fk0) == 1 and is_name_expr(fk0[0]):
            bn: str = head_args(fk0[0].head)
            if bn in ("len", "int"):
                return IR_INT
            if bn == "str":
                return IR_STR
            if bn == "float":
                return IR_FLOAT
            if bn == "bool":
                return IR_BOOL
            if bn == "abs":
                args0: list[Node] = maybe_grp(e, "args:")
                if len(args0) == 1:
                    return gen_value_ty(scope_ctx, env, args0[0])
            # Handle desugared container constructors and registered generator function values.
            args1: list[Node] = maybe_grp(e, "args:")
            if len(args1) == 1 and (bn == "list" or bn == "set" or bn == "dict" or
                                    bn == "tuple"):
                at1: str = gen_value_ty(scope_ctx, env, args1[0])
                if at1.startswith("generator[") and at1[len(at1) - 1:len(at1)] == "]":
                    in1: str = at1[10:len(at1) - 1]
                    if bn == "list":
                        return "list[" + in1 + "]"
                    if bn == "set":
                        return "set[" + in1 + "]"
                    if bn == "dict" and ty_is_tuple_ty(in1) == 1:
                        es1: list[str] = scope_ctx.semantic.types.tuple_elements(in1)
                        if len(es1) == 2:
                            return "dict[" + es1[0] + ", " + es1[1] + "]"
                return ""
            vi0: int = env.find(bn)
            if vi0 >= 0:
                parts0: list[str] = ty_func_parts(env.tys[vi0])
                if parts0:
                    return parts0[len(parts0) - 1]
        return ""
    if e.kind == "SEQ" and (e.head == "Tuple" or e.head == "List" or e.head == "Set"):
        parts: list[str] = []
        i2: int = 0
        while i2 < len(e.kids):
            t4: str = gen_value_ty(scope_ctx, env, e.kids[i2])
            if t4 == "":
                return ""
            parts.append(t4)
            i2 += 1
        if e.head == "Tuple":
            nm4: str = "tuple"
        elif e.head == "List":
            nm4 = "list"
        else:
            nm4 = "set"
        s4: str = nm4 + "["
        i2 = 0
        while i2 < len(parts):
            if i2 > 0:
                s4 += ", "
            s4 += parts[i2]
            i2 += 1
        return s4 + "]"
    if e.kind != "BIN":
        return ""
    h2: str = e.head
    if h2 == "Compare":
        return IR_BOOL
    if h2.startswith("UnaryOp("):
        op2: str = head_args(h2)
        t2: str = gen_value_ty(scope_ctx, env, e.kids[0])
        if t2 == "":
            return ""
        if op2 == "not":
            return IR_BOOL
        if op2 in ("-", "~"):
            if t2 == IR_FLOAT and op2 == "-":
                return IR_FLOAT
            if gen_is_num_ty(t2):
                return IR_INT
        return ""
    if h2.startswith("BinOp("):
        op: str = head_args(h2)
        ta: str = gen_value_ty(scope_ctx, env, e.kids[0])
        tb: str = gen_value_ty(scope_ctx, env, e.kids[1])
        if ta == "" or tb == "":
            return ""
        if op == "+" and ta == IR_STR and tb == IR_STR:
            return IR_STR
        if op not in ("+", "-", "*", "//", "%", "**"):
            return ""
        if gen_is_num_ty(ta) and gen_is_num_ty(tb):
            if ta == IR_FLOAT or tb == IR_FLOAT:
                return IR_FLOAT
            return IR_INT
        return ""
    if h2.startswith("BoolOp("):
        out: str = ""
        i: int = 0
        while i < len(e.kids):
            t3: str = gen_value_ty(scope_ctx, env, e.kids[i])
            if t3 != IR_INT and t3 != IR_BOOL:
                return ""
            if out == "":
                out = t3
            else:
                out = gen_join_elem(out, t3)
                if out == "":
                    return ""
            i += 1
        return out
    if h2 == "IfExp":
        body: list[Node] = maybe_grp(e, "body:")
        orelse: list[Node] = maybe_grp(e, "orelse:")
        if len(body) != 1 or len(orelse) != 1:
            return ""
        tb2: str = gen_value_ty(scope_ctx, env, body[0])
        te2: str = gen_value_ty(scope_ctx, env, orelse[0])
        if tb2 == "" or te2 == "":
            return ""
        return gen_join_elem(tb2, te2)
    return ""




def synth_def_fty(imports_ctx: PyImportContext, n: Node) -> str:
    # Format unregistered synthetic inner defs (lambda/genexpr) with unknown return
    # for static function-value dispatch only, not as a call result type.
    ps: list[str] = abi_param_types(imports_ctx, n, head_args(n.head))
    i: int = 0
    while i < len(ps):
        if ps[i] == "":
            ps[i] = "unknown"
        i += 1
    meta: list[int] = abi_param_meta(n)
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    pdefs: list[int] = meta[4:len(meta)]
    s: str = "func("
    first: bool = True
    i = 0
    while i < npos:
        if not first:
            s += ", "
        s += ps[i]
        if i < len(pdefs) and pdefs[i] == 1:
            s += "=?"
        first = False
        i += 1
    if nkw > 0:
        if not first:
            s += ", "
        s += "*"
        first = False
        i = 0
        while i < nkw:
            s += ", " + ps[npos + i]
            if npos + i < len(pdefs) and pdefs[npos + i] == 1:
                s += "=?"
            i += 1
    if hv == 1:
        if not first:
            s += ", "
        s += "*" + imports_ctx.semantic.types.list_element(ps[npos + nkw])
        first = False
    if hk == 1:
        if not first:
            s += ", "
        s += "**"
        din: str = dict_inner_ty(ps[npos + nkw + hv])
        p: int = din.find(", ")
        if p >= 0:
            s += din[p + 2:len(din)]
        else:
            s += "unknown"
    s += ") -> unknown"
    return s


def gen_ann_collect(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # Track first-binding local types inside generator bodies for Y inference.
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and is_name_expr(tg[0]):
                t: str = hole_ann_safe(m.imports, grp(st, "annotation:")[0])
                if t != "":
                    env.set(head_args(tg[0].head), t)
                else:
                    vals: list[Node] = maybe_grp(st, "value:")
                    if len(vals) == 1:
                        t2: str = gen_value_ty(m.imports, env, vals[0])
                        if t2 != "":
                            env.set(head_args(tg[0].head), t2)
        elif k == "LABELED" and st.head == "Assign":
            tg2: list[Node] = maybe_grp(st, "target:")
            vals2: list[Node] = maybe_grp(st, "value:")
            if len(tg2) == 1 and len(vals2) == 1 and is_name_expr(tg2[0]):
                nm2: str = head_args(tg2[0].head)
                if env.find(nm2) < 0:
                    t3: str = gen_value_ty(m.imports, env, vals2[0])
                    if vals2[0].kind == "BIN" and vals2[0].head == "Yield":
                        t3 = "unknown"
                    if t3 != "":
                        env.set(nm2, t3)
        elif k == "FUNCDEF":
            # Register nested defs/lambdas in Y inference env so yield expressions keep their types.
            nmf: str = head_args(st.head)
            if env.find(nmf) < 0:
                ffi: int = inf_fn_find_node(m, st)
                if ffi > 0:
                    pfi: list[str] = m.fn_info[ffi - 1].params
                    okfi: bool = True
                    for item in pfi:
                        if item == "":
                            okfi = False
                    if okfi:
                        env.set(nmf, inf_fn_fty(m, ffi, m.fn_info[ffi - 1].abi_return))
                else:
                    env.set(nmf, synth_def_fty(m.imports, st))
        elif k == "IF":
            j: int = 0
            while j < len(st.groups):
                if st.groups[j].label != "branch(test):":
                    gen_ann_collect(m, env, st.groups[j].kids)
                j += 1
        elif k == "WHILE":
            gen_ann_collect(m, env, grp(st, "body:"))
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                gen_ann_collect(m, env, og)
        elif k == "FOR":
            tgf: list[Node] = maybe_grp(st, "target:")
            itf: list[Node] = maybe_grp(st, "iter:")
            if len(tgf) == 1 and len(itf) == 1 and is_name_expr(tgf[0]):
                ety: str = gen_iter_elem_ty(m, env, itf[0])
                if ety != "":
                    env.set(head_args(tgf[0].head), ety)
            gen_ann_collect(m, env, grp(st, "body:"))
            og2: list[Node] = maybe_grp(st, "orelse:")
            if og2:
                gen_ann_collect(m, env, og2)
        i += 1


def gen_yields_collect(stmts: list[Node], out: list[Node]) -> None:
    # Collect yield nodes without descending into nested scopes (def/class/lambda/comp).
    i: int = 0
    while i < len(stmts):
        gen_yield_nodes(stmts[i], out)
        i += 1


def gen_yield_nodes(n: Node, out: list[Node]) -> None:
    if n.kind == "BIN" and (n.head == "Yield" or n.head == "YieldFrom"):
        out.append(n)
    if (n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA" or
            n.kind == "LC" or n.kind == "DCMP" or n.kind == "SCGE"):
        return
    i: int = 0
    while i < len(n.kids):
        gen_yield_nodes(n.kids[i], out)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            gen_yield_nodes(gk[ii], out)
            ii += 1
        j += 1


def gen_infer_elem_ty(m: IrMod, n: Node, body: list[Node]) -> str:
    # Join inferred yield value types when annotation is not Generator[...].
    env: Env = Env()
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg" or a.kind == "kwonly":
            t: str = hole_ann_safe(m.imports, a.ann)
            if t == "":
                t = "unknown"
            env.set(a.name, t)
        elif a.kind == "vararg":
            t = hole_ann_safe(m.imports, a.ann)
            if t == "":
                t = "unknown"
            env.set(a.name, "list[" + t + "]")
        elif a.kind == "kwarg":
            t = hole_ann_safe(m.imports, a.ann)
            if t == "":
                t = "unknown"
            env.set(a.name, "dict[str, " + t + "]")
        i += 1
    return gen_infer_elem_ty_env(m, env, body)




def gen_expr_ok(e: Node) -> int:
    # Expressions in generators share general lowering; await and nested scopes requiring
    # separate function slots are rejected.
    if gen_node_has_await(e):
        return 0
    if e.kind == "LAMBDA" or e.kind == "LC" or e.kind == "SCGE" or e.kind == "DCMP":
        return 0
    return 1


def gen_expr_has_yield(e: Node) -> int:
    # Detect yield/yield from without entering nested def/class/comprehension scopes.
    return cov_has_yield_node(e)


def gen_node_has_await(n: Node) -> bool:
    # Reject await explicitly in synchronous generators to avoid emitting gen.await.
    if n.kind == "BIN" and n.head == "Await":
        return True
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA":
        return False
    i: int = 0
    while i < len(n.kids):
        if gen_node_has_await(n.kids[i]):
            return True
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            if gen_node_has_await(gk[ii]):
                return True
            ii += 1
        j += 1
    return False


def gen_try_has_susp(n: Node) -> bool:
    # Detect yield/await inside try without entering nested scopes.
    if n.kind == "BIN" and (n.head == "Yield" or n.head == "YieldFrom" or n.head == "Await"):
        return True
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA":
        return False
    i: int = 0
    while i < len(n.kids):
        if gen_try_has_susp(n.kids[i]):
            return True
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            if gen_try_has_susp(gk[ii]):
                return True
            ii += 1
        j += 1
    return False


def gen_block_ok(stmts: list[Node]) -> bool:
    i: int = 0
    while i < len(stmts):
        if gen_stmt_ok(stmts[i]) == 0:
            return False
        if stmts[i].kind == "BIN" and stmts[i].head == "Return":
            # Statements after return in the same block are rejected as dead code.
            if i + 1 != len(stmts):
                return False
        i += 1
    return True


def gen_stmt_ok(st: Node) -> int:
    # Statement whitelist for generator bodies; unlisted shapes fail closed at yield.
    k: str = st.kind
    # Nested def/class are separate scopes (never suspend) and are allowed here.
    if k in ("FUNCDEF", "CLASSDEF"):
        return 1
    if k == "LEAF":
        if st.head == "Pass" or st.head == "Break" or st.head == "Continue":
            return 1
        # Generator-expression walrus promotion injects scope declarations.
        if st.head[0:9] == "Nonlocal " or st.head[0:7] == "Global ":
            return 1
        return 0
    if k == "LABELED":
        h: str = st.head
        if h == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) != 1:
                return 0
            if not is_name_expr(tg[0]):
                return 0
            vals: list[Node] = maybe_grp(st, "value:")
            if not vals:
                return 1
            return gen_expr_ok(vals[0])
        if h == "Assign":
            ntgt: int = 0
            j: int = 0
            while j < len(st.groups):
                if st.groups[j].label == "target:":
                    ntgt += 1
                    if not is_name_expr(st.groups[j].kids[0]):
                        return 0
                j += 1
            if ntgt != 1:
                return 0
            vals2: list[Node] = maybe_grp(st, "value:")
            if len(vals2) != 1:
                return 0
            if vals2[0].kind == "BIN" and vals2[0].head == "Yield":
                y: Node = vals2[0]
                if len(y.kids) > 0:
                    if gen_expr_has_yield(y.kids[0]) == 1:
                        return 0
                    if gen_node_has_await(y.kids[0]):
                        return 0
                return 1
            return gen_expr_ok(vals2[0])
        if h.startswith("AugAssign("):
            ntgt2: int = 0
            j2: int = 0
            while j2 < len(st.groups):
                if st.groups[j2].label == "target:":
                    ntgt2 += 1
                    if not is_name_expr(st.groups[j2].kids[0]):
                        return 0
                j2 += 1
            if ntgt2 != 1:
                return 0
            vals3: list[Node] = maybe_grp(st, "value:")
            if len(vals3) != 1:
                return 0
            return gen_expr_ok(vals3[0])
        return 0
    if k == "BIN":
        h2: str = st.head
        if h2 == "ExprStmt":
            v: Node = st.kids[0]
            if v.kind == "BIN" and v.head == "Yield":
                # Yield value may not contain a nested yield.
                if len(v.kids) > 0:
                    if gen_expr_has_yield(v.kids[0]) == 1:
                        return 0
                    if gen_node_has_await(v.kids[0]):
                        return 0
                return 1
            if v.kind == "BIN" and v.head == "YieldFrom":
                # yield from source may not contain yield or await.
                if len(v.kids) < 1:
                    return 0
                return gen_yfrom_src_ok(v.kids[0])
            return gen_expr_ok(v)
        if h2 in ("Raise", "Assert"):
            return 1
        if h2 == "Delete":
            return 1
        if h2 == "Return":
            if len(st.kids) == 0:
                return 1
            return gen_expr_ok(st.kids[0])
        return 0
    if k == "IF":
        j2: int = 0
        while j2 < len(st.groups):
            g: Group = st.groups[j2]
            if g.label == "branch(test):":
                if gen_expr_ok(g.kids[0]) == 0:
                    return 0
            else:
                if not gen_block_ok(g.kids):
                    return 0
            j2 += 1
        return 1
    if k == "WHILE":
        conds: list[Node] = maybe_grp(st, "cond:")
        if len(conds) != 1 or gen_expr_ok(conds[0]) == 0:
            return 0
        if not gen_block_ok(grp(st, "body:")):
            return 0
        og: list[Node] = maybe_grp(st, "orelse:")
        if len(og) > 0 and not gen_block_ok(og):
            return 0
        return 1
    if k == "TRY":
        # Cross-suspend handlers and finally cleanups are snapshotted and replayed on close.
        i3: int = 0
        while i3 < len(st.groups):
            if not gen_block_ok(st.groups[i3].kids):
                return 0
            i3 += 1
        return 1
    if k == "FOR":
        tgs: list[Node] = maybe_grp(st, "target:")
        its: list[Node] = maybe_grp(st, "iter:")
        if len(tgs) != 1 or len(its) != 1:
            return 0
        if not is_name_expr(tgs[0]):
            return 0
        if gen_for_src_ok(its[0]) == 0:
            return 0
        if not gen_block_ok(grp(st, "body:")):
            return 0
        og2: list[Node] = maybe_grp(st, "orelse:")
        if len(og2) > 0 and not gen_block_ok(og2):
            return 0
        return 1
    if k == "WITH":
        # with __exit__ is replayed on close from the cleanup snapshot.
        if st.head != "With":
            return 0
        i4: int = 0
        while i4 < len(st.kids):
            if gen_expr_ok(st.kids[i4]) == 0:
                return 0
            i4 += 1
        if not gen_block_ok(grp(st, "")):
            return 0
        return 1
    return 0






def gen_detect(m: IrMod, n: Node, top: int, rtx: str) -> list[str]:
    # Precompute generator detection returns [generator[Y], pending] or [] (must not raise).
    # pending=1 reserves the slot until gen_finalize_y runs after parameter inference.
    if not gen_params_ok(m.imports, n):
        return []
    body: list[Node] = grp(n, "body:")
    if cov_has_yield_block(body) == 0:
        return []
    y: str = gen_decl_elem_ty(m.imports, rtx)
    pending: int = 0
    if y == "":
        # Recompute element type in gen_finalize_y once parameter annotations are filled.
        y = gen_infer_elem_ty(m, n, body)
        if y == "":
            return []
        pending = 1
    if not gen_block_ok(body):
        return []
    return ["generator[" + y + "]", str(pending)]




def gen_yield_dispatch(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if n.head == "YieldFrom":
        return gen_yield_from(m, f, env, n)
    return gen_yield_expr(m, f, env, n)


def gen_yield_expr(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # yield hands value ownership to out, detaches exc context, clears temp stack,
    # emits gen.yield, and receives sent unknown word at resume entry.
    if f.is_coro != 1:
        unsup("expr bin Yield outside generator")
    if f.replaying_close:
        # Yielding while replaying finally during close raises RuntimeError.
        e_raise_runtime(m, f, "generator ignored GeneratorExit")
        e_end_unreachable(m, f)
        return e_const_none(m, f)
    v: int = -1
    vt: str = IR_NONE
    if len(n.kids) > 0:
        v = gen_expr(m, f, env, n.kids[0])
        vt = expr_type(m, env, n.kids[0])
    else:
        v = e_const_none(m, f)
        vt = IR_NONE
    return emit_yield_v(m, f, v, vt)






def gen_for_generator(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node,
                      ity: str) -> None:
    # Retain one reference for the loop; leave fresh take for store_slot/move_fresh
    # so temp stack push/pop balance stays accurate.
    m.cur_line = n.line
    seq: int = gen_expr(m, f, env, iter_n)
    if is_heap(m.imports, ity) == 1 and not fresh_has(f, seq):
        rc_inc(m, f, seq)
        e_call_rt_void(m, f, "pa_rc_temp", [seq])
        f.rc_pushes += 1
    gen_for_gen(m, f, env, n, tg, seq, ity)






def compile_gen_fn(m: IrMod, n: Node, fi: int) -> None:
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    gty: str = m.fn_info[fi - 1].abi_return
    if gen_decl_elem_ty(m.imports, gty) == "":
        gen_unsup("generator element type " + gty)
    compile_gen_pair(m, nm + "_" + str(fidx), fidx, gty, grp(n, "body:"),
                     abi_param_names(n), m.fn_info[fi - 1].params, [], [], m.body_plans[fi])








def gen_funcdef_gen_hook(m: IrMod, f: IrFn, env: Env, n: Node, nm: str,
                         fi: int, fidx: int) -> None:
    if f.idx != 0:
        # Nested generators store closure env in a generator frame slot.
        if f.is_method == 1:
            gen_unsup("nested generator function in method")
        child: ChildCaps = next_child_caps(f)
        caps: list[ClosureEntry] = child.entries
        if len(caps) > 0 and f.env_slot >= 0:
            gen_unsup("nested generator inside closure function")
        refs: list[str] = []
        cap_stmt_names_list(grp(n, "body:"), refs)
        if idx_in_list(nm, refs) >= 0:
            gen_unsup("nested generator self-reference")
        gty2: str = m.fn_info[fi - 1].abi_return
        if gen_decl_elem_ty(m.imports, gty2) == "":
            gen_unsup("generator element type " + gty2)
        compile_gen_pair(m, nm + "_" + str(fidx), fidx, gty2, grp(n, "body:"),
                         abi_param_names(n), m.fn_info[fi - 1].params, caps, checked_captures(f, caps), m.body_plans[fi])
        suspend_defaults(m, f, env, fi, nm, fidx + 1, caps)
        if cm_func_has(m, fi) == 1:
            s_cm: int = fn_slot_find(f, nm)
            if s_cm < 0:
                gen_unsup("contextmanager nested bind missing")
            cm_apply(m, f, env, n, nm, -1, s_cm)
        return
    compile_gen_fn(m, n, fi)
    gfty: str = fn_fty(m, fi)
    gfv: int = e_func_addr(m, f, fidx + 1, gfty)
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("function global not found: " + nm)
    store_global(m, f, gi, gfv)
    if cm_func_has(m, fi) == 1:
        cm_apply(m, f, env, n, nm, gi, -1)


# Cross-suspend vreg spilling: resume rebuilds the C stack frame, so continuation
# live-ins whose definition dominates the suspend point are saved to heap frame
# slots before cleanup and restored on resume. Slots are allocated after body
# lowering in deterministic order. Dominance filter avoids reusing non-SSA vregs.


def spill_slot_index(vs: list[int], sls: list[int], v: int) -> int:
    for i, item in enumerate(vs):
        if item == v:
            return sls[i]
    return -1


def spill_uses(f: IrFn, uses: list[list[int]], defs: list[list[int]]) -> None:
    # A value read before being written in the same block is a live-in use.
    for block in f.blocks:
        used: list[int] = [0] * f.nv
        defined: list[int] = [0] * f.nv
        for inst in block.insts:
            for value in inst.uses:
                if value < f.nv and not defined[value]:
                    used[value] = 1
            if inst.dst >= 0 and inst.dst < f.nv:
                defined[inst.dst] = 1
        uses.append(used)
        defs.append(defined)


def spill_successors(f: IrFn) -> list[list[int]]:
    successors: list[list[int]] = []
    for index, block in enumerate(f.blocks):
        edges: list[int] = []
        successors.append(edges)
        if not block.insts:
            if index + 1 < len(f.blocks):
                edges.append(index + 1)
            continue
        last: Rec = block.insts[-1]
        if last.op in ("jump", "branch"):
            if last.operands.target >= 0:
                edges.append(last.operands.target)
            if last.op == "branch" and last.operands.target2 >= 0:
                edges.append(last.operands.target2)
        elif last.op in ("gen.yield", "gen.await"):
            state: int = last.operands.state
            for pos, candidate in enumerate(f.gen_states):
                if candidate == state:
                    edges.append(f.gen_cont[pos])
        elif last.op not in ("return", "gen.rethrow", "gen.done") and index + 1 < len(f.blocks):
            edges.append(index + 1)
    return successors


def spill_dominators(successors: list[list[int]]) -> list[list[int]]:
    count: int = len(successors)
    predecessors: list[list[int]] = []
    dom: list[list[int]] = []
    for index in range(count):
        incoming: list[int] = []
        predecessors.append(incoming)
        row: list[int] = [1] * count
        if index == 0:
            row = [0] * count
            row[0] = 1
        dom.append(row)
    for source, targets in enumerate(successors):
        for target in targets:
            if target >= 0 and target < count:
                predecessors[target].append(source)

    changed: bool = True
    while changed:
        changed = False
        for block in range(1, count):
            common: list[int] = [1] * count
            for parent in predecessors[block]:
                for candidate in range(count):
                    if not dom[parent][candidate]:
                        common[candidate] = 0
            common[block] = 1
            if common != dom[block]:
                dom[block] = common
                changed = True
    return dom


def spill_liveness(f: IrFn, successors: list[list[int]]) -> list[list[int]]:
    uses: list[list[int]] = []
    defs: list[list[int]] = []
    spill_uses(f, uses, defs)
    live_in: list[list[int]] = []
    for block in f.blocks:
        live_in.append([0] * f.nv)
    # IN = USE union (union of succ IN minus DEF); track only changes to IN.
    changed: bool = True
    while changed:
        changed = False
        for index in range(len(f.blocks) - 1, -1, -1):
            incoming: list[int] = uses[index].copy()
            for target in successors[index]:
                for value in range(f.nv):
                    if live_in[target][value] and not defs[index][value]:
                        incoming[value] = 1
            if incoming != live_in[index]:
                live_in[index] = incoming
                changed = True
    return live_in


def spill_has_definition(f: IrFn, dominators: list[int], value: int) -> bool:
    for index, dominates in enumerate(dominators):
        if dominates:
            for inst in f.blocks[index].insts:
                if inst.dst == value:
                    return True
    return False


def spill_rewrite(imports_ctx: PyImportContext, f: IrFn, b: int, c: int, insts: list[Rec], live: list[int],
                  spill_vs: list[int], spill_sl: list[int]) -> None:
    # Allocate restore frame slots before inserting save code ahead of cleanup.
    post: list[Rec] = []
    for v2 in live:
        ty: str = f.vtypes[v2]
        # Normalize untyped vregs to unknown so frame-slot validation accepts them.
        if ty == "":
            ty = "unknown"
        slot: int = spill_slot_index(spill_vs, spill_sl, v2)
        if slot < 0:
            slot = fn_slot_new(f, ty)
            spill_vs.append(v2)
            spill_sl.append(slot)
        ld: Rec = rec_storage("load.slot", slot, -1)
        ld.dst = v2
        ld.typ = ty
        rec_seal(ld)
        post.append(ld)
        if is_heap(imports_ctx, ty) == 1:
            temp: Rec = rec_call("call.rt", "pa_rc_temp", [v2])
            temp.dash = 1
            rec_seal(temp)
            post.append(temp)
            z: int = fn_alloc(f)
            f.vtypes[z] = IR_INT
            zero: Rec = rec_number("const.int", "0")
            zero.dst = z
            zero.typ = IR_INT
            rec_seal(zero)
            post.append(zero)
            store: Rec = rec_storage("store.slot", slot, z)
            rec_seal(store)
            post.append(store)
        elif ty == "unknown":
            temp_unk: Rec = rec_call("call.rt", "pa_rc_temp_unknown", [v2])
            temp_unk.dash = 1
            rec_seal(temp_unk)
            post.append(temp_unk)
    if post:
        old: list[Rec] = f.blocks[c].insts
        merged: list[Rec] = []
        k5: int = 0
        while k5 < len(post):
            merged.append(post[k5])
            k5 += 1
        k5 = 0
        while k5 < len(old):
            merged.append(old[k5])
            k5 += 1
        f.blocks[c].insts = merged
    cleanup_pos: int = -1
    i2: int = len(insts) - 2
    while i2 >= 0:
        r2: Rec = insts[i2]
        if r2.op == "call.rt" and r2.operands.symbol == "pa_rc_cleanup":
            cleanup_pos = i2
            break
        i2 -= 1
    at: int = cleanup_pos
    if at < 0:
        at = len(insts) - 1
    pre: list[Rec] = []
    for v3 in live:
        ty2: str = f.vtypes[v3]
        if ty2 == "":
            ty2 = "unknown"
        slot2: int = spill_slot_index(spill_vs, spill_sl, v3)
        if is_heap(imports_ctx, ty2) == 1:
            inc: Rec = rec_call("call.rt", "pa_rc_inc", [v3])
            inc.dash = 1
            rec_seal(inc)
            pre.append(inc)
        elif ty2 == "unknown":
            inc_unk: Rec = rec_call("call.rt", "pa_rc_inc_unknown", [v3])
            inc_unk.dash = 1
            rec_seal(inc_unk)
            pre.append(inc_unk)
        store: Rec = rec_storage("store.slot", slot2, v3)
        rec_seal(store)
        pre.append(store)
    merged2: list[Rec] = []
    k6: int = 0
    while k6 < at:
        merged2.append(insts[k6])
        k6 += 1
    k6 = 0
    while k6 < len(pre):
        merged2.append(pre[k6])
        k6 += 1
    while at < len(insts):
        merged2.append(insts[at])
        at += 1
    f.blocks[b].insts = merged2


def spill_across_suspends(m: IrMod, f: IrFn) -> None:
    if not f.blocks or not f.nv or not f.gen_states:
        return
    successors: list[list[int]] = spill_successors(f)
    dom: list[list[int]] = spill_dominators(successors)
    live_in: list[list[int]] = spill_liveness(f, successors)
    spill_vs: list[int] = []
    spill_sl: list[int] = []
    for b, block in enumerate(f.blocks):
        insts: list[Rec] = block.insts
        if not insts or insts[-1].op not in ("gen.yield", "gen.await"):
            continue
        if not successors[b]:
            continue
        c: int = successors[b][-1]
        if c < 0 or c >= len(f.blocks):
            continue
        # Rewriting emits new temporaries; iterate only over the original analyzed vregs.
        live: list[int] = []
        for value, needed in enumerate(live_in[c]):
            if needed and spill_has_definition(f, dom[b], value):
                live.append(value)
        if live:
            spill_rewrite(m.imports, f, b, c, insts, live, spill_vs, spill_sl)
