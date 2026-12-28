# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def is_const_int_node(n: Node) -> int:
    # Narrow subset of as_const: int/bool literals (including unary minus), no float/u64/big.
    if n.kind == "LEAF" and n.head[0:9] == "Constant(":
        if node_has_label(n, "float") or node_has_label(n, "complex"):
            return 0
        inner: str = const_inner(n.head)
        if not inner:
            return 0
        if inner[0] == chr(34) or inner[0] == chr(39):
            return 0
        if inner.find(".") >= 0 or inner.find("big") >= 0 or inner.find("u64") >= 0:
            return 0
        if inner.find("e") >= 0:
            return 0
        return 1
    if n.kind == "BIN" and n.head == "UnaryOp(-)":
        return is_const_int_node(n.kids[0])
    return 0
def async_genexpr_def(n: Node) -> bool:
    # Accept only the internal definition produced by desugar_genexpr, not arbitrary nested coroutines.
    if n.kind == "FUNCDEF" and n.head.find(" async") >= 0:
        if head_args(n.head)[0:15] == "__pyadamas$gen_":
            return True
    return False


def refine_async_genexpr(m: IrMod, i: int) -> None:
    n: Node = m.fn_nodes[i]
    pn: list[str] = abi_param_names(n)
    env: Env = Env()
    j: int = 0
    while j < len(pn):
        t: str = m.fn_info[i].params[j]
        if t == "":
            return
        env.set(pn[j], t)
        j += 1
    y: str = agen_yield_ty(m, env, grp(n, "body:"))
    if y not in ("", "unknown"):
        m.fn_info[i].abi_return = "asyncgen[" + y + "]"
        m.semantic.refine_call(i, m.fn_info[i].abi_return)


def bind_async_genexpr(m: IrMod, f: IrFn, n: Node, nm: str, fi: int, fidx: int) -> None:
    if not async_genexpr_def(n) or not ty_is_asyncgen(m.fn_info[fi - 1].abi_return):
        unsup("nested async function")
    if asyncgen_inner(m.fn_info[fi - 1].abi_return) == "unknown":
        unsup("unresolved async generator expression element")
    # The first-level iterable is evaluated by the outer scope and passed as a param.
    # Other outer locals need closure capture, which is unsupported and rejected
    # rather than silently reading a same-named global.
    body: list[Node] = grp(n, "body:")
    refs: list[str] = []
    cap_stmt_names_list(body, refs)
    bound: list[str] = abi_param_names(n)
    hoist_collect(body, bound)
    i: int = 0
    while i < len(refs):
        nm0: str = refs[i]
        if idx_in_list(nm0, bound) < 0:
            if fn_slot_find(f, nm0) >= 0 or closure_index(nm0, f.cells) >= 0 or closure_index(nm0, f.captures) >= 0:
                unsup("async generator expression captures " + nm0)
        i += 1
    compile_asyncgen_fn(m, n, fi)
    bind_nested_func(m, f, nm, fidx + 1, fn_fty(m, fi), [], [])


def agen_join(a: str, b: str) -> str:
    # Join async generator element types: unknown when no common type
    # (frame slot is ref-domain, runtime values carry their own tag).
    if a == "":
        return b
    if b == "":
        return a
    if a == b:
        return a
    if a == "unknown" or b == "unknown":
        return "unknown"
    if is_num_ty(a) == 1 and is_num_ty(b) == 1:
        if a == IR_FLOAT or b == IR_FLOAT:
            return IR_FLOAT
        return IR_INT
    return "unknown"


def coro_param_env(m: IrMod, n: Node, env: Env) -> None:
    # Local env during coroutine/async-generator inference: posonly/arg/kwonly/vararg/kwarg params use their ABI slot types.
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg" or a.kind == "kwonly":
            t: str = ann_ty(m.imports, a.ann)
            if t == "":
                t = "unknown"
            env.set(a.name, t)
        elif a.kind == "vararg":
            t: str = ann_ty(m.imports, a.ann)
            if t == "":
                t = "unknown"
            env.set(a.name, "list[" + t + "]")
        elif a.kind == "kwarg":
            t: str = ann_ty(m.imports, a.ann)
            if t == "":
                t = "unknown"
            env.set(a.name, "dict[str, " + t + "]")
        i += 1

def agen_infer_y(m: IrMod, n: Node, body: list[Node]) -> str:
    # Async generator element type Y = join of static types of all yield values in the
    # body. Build the local env from param annotations + infer_stmts (same inference as
    # lowering: await/call/loop vars), then type each yield; any failure returns ""
    # (caller falls back to unknown).
    env: Env = Env()
    coro_param_env(m, n, env)
    return agen_yield_ty(m, env, body)


def agen_yield_ty(m: IrMod, env: Env, body: list[Node]) -> str:
    py_scope_enter(m.imports, env.names, body)
    result: str = agen_yield_ty_scoped(m, env, body)
    py_scope_leave(m.imports)
    return result


def agen_yield_ty_scoped(m: IrMod, env: Env, body: list[Node]) -> str:
    i: int = 0
    try:
        infer_stmts(m, env, body)
    except ValueError:
        return ""
    ys: list[Node] = []
    gen_yields_collect(body, ys)
    acc: str = ""
    i = 0
    while i < len(ys):
        t: str = IR_NONE
        if len(ys[i].kids) > 0:
            try:
                t = expr_type(m, env, ys[i].kids[0])
            except ValueError:
                return ""
        if t == "":
            t = "unknown"
        acc = yield_join(m, acc, t) if m.policy.dynamic_values else agen_join(acc, t)
        i += 1
    return acc


def agen_detect(m: IrMod, n: Node, top: int, rtx: str) -> list[str]:
    # yield in an async def body -> async generator: return type asyncgen[Y].
    # Use T when the annotation is already asyncgen[T]; else infer from yield values;
    # fall back to unknown (runtime values carry their own tag).
    body: list[Node] = grp(n, "body:")
    if cov_has_yield_block(body) == 0:
        return []
    y: str = asyncgen_inner(rtx)
    if y == "" and not async_genexpr_def(n):
        y = agen_infer_y(m, n, body)
    if y == "":
        y = "unknown"
    return ["asyncgen[" + y + "]", "0"]

def asyncgen_inner(t: str) -> str:
    # "asyncgen[T]" -> "T" ("" for non async generators). "asyncgen[" has length 9.
    if t.startswith("asyncgen[") and t[len(t) - 1:len(t)] == "]":
        return t[9:len(t) - 1]
    return ""


def ty_is_asyncgen(t: str) -> bool:
    # Async generator type predicate (type-side tag for gen_kind==3 / frame_kind==2).
    if t == "asyncgen" or t.startswith("asyncgen["):
        return True
    return False

def async_ret_fill(r: str) -> str:
    # Bare container return annotations are holes: degrade to unknown elements
    # (runtime values carry their own tag).
    if r == "list":
        return "list[unknown]"
    if r == "dict":
        return "dict[unknown, unknown]"
    if r == "set":
        return "set[unknown]"
    if r == "tuple":
        return "tuple[unknown]"
    return r


def async_has_value_return(n: Node) -> bool:
    # Whether the statement subtree has a value return (not `return None`; nested def/class/lambda excluded).
    if n.kind == "BIN" and n.head == "Return":
        if len(n.kids) == 0:
            return False
        e: Node = n.kids[0]
        if e.kind == "LEAF" and e.head == "Constant(None)":
            return False
        return True
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA":
        return False
    i: int = 0
    while i < len(n.kids):
        if async_has_value_return(n.kids[i]):
            return True
        i += 1
    j: int = 0
    while j < len(n.groups):
        k: int = 0
        while k < len(n.groups[j].kids):
            if async_has_value_return(n.groups[j].kids[k]):
                return True
            k += 1
        j += 1
    return False


def async_ret_missing_none(body: list[Node]) -> bool:
    # async def without a return annotation: None when the body has no value return.
    i: int = 0
    while i < len(body):
        if async_has_value_return(body[i]):
            return False
        i += 1
    return True


def asyncio_run_vreg_ty(cty: str) -> str:
    # Result type on the IR value side: float is returned by the runtime as a machine
    # word (double bit pattern), so the vreg can only be unknown. Static expression
    # type reports float; print call sites pass double accordingly (bit pattern is
    # the true value).
    t: str = asyncio_run_ret_ty(cty)
    if t == IR_FLOAT:
        return "unknown"
    return t


def async_returns_collect(stmts: list[Node], out: list[Node]) -> None:
    # Collect expressions of value returns (nested def/class/lambda are other scopes, not descended).
    i: int = 0
    while i < len(stmts):
        async_returns_collect_node(stmts[i], out)
        i += 1


def async_returns_collect_node(n: Node, out: list[Node]) -> None:
    if n.kind == "BIN" and n.head == "Return":
        if len(n.kids) > 0:
            out.append(n.kids[0])
        return
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA":
        return
    i: int = 0
    while i < len(n.kids):
        async_returns_collect_node(n.kids[i], out)
        i += 1
    j: int = 0
    while j < len(n.groups):
        async_returns_collect(n.groups[j].kids, out)
        j += 1


def async_infer_ret(m: IrMod, n: Node, body: list[Node]) -> str:
    py_scope_enter(m.imports, abi_param_names(n), body)
    result: str = async_infer_ret_scoped(m, n, body)
    py_scope_leave(m.imports)
    return result


def async_infer_ret_scoped(m: IrMod, n: Node, body: list[Node]) -> str:
    # Return type of an unannotated / bare-container-annotated async def = join of
    # value-return expressions. Return "" when it cannot be inferred (caller fails closed).
    env: Env = Env()
    coro_param_env(m, n, env)
    try:
        infer_stmts(m, env, body)
    except ValueError:
        return ""
    rs: list[Node] = []
    async_returns_collect(body, rs)
    acc: str = ""
    i = 0
    while i < len(rs):
        try:
            t = expr_type(m, env, rs[i])
        except ValueError:
            return ""
        if t == "":
            return ""
        acc = agen_join(acc, t)
        i += 1
    return acc


def async_retype_rets(m: IrMod) -> None:
    # Return-annotation hole filling (ret_hole_fill) rewrites the ABI return type from
    # the inner type and does not know coroutine/asyncgen shells; restore the shell
    # from fn_async + whether the body yields (idempotent).
    fi: int = 0
    while fi < len(m.fn_info):
        if fi < len(m.fn_async) and m.fn_async[fi] == 1 and m.fn_gen[fi] == 0:
            r: str = m.fn_info[fi].abi_return
            if not ty_is_asyncgen(r) and not ty_is_coroutine(r):
                body: list[Node] = grp(m.fn_nodes[fi], "body:")
                if cov_has_yield_block(body) == 1:
                    m.fn_info[fi].abi_return = "asyncgen[" + async_ret_fill(r) + "]"
                else:
                    m.fn_info[fi].abi_return = "coroutine[" + async_ret_fill(r) + "]"
                m.semantic.refine_call(fi, m.fn_info[fi].abi_return)
        fi += 1
