# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_coro.py ——新增段：异步生成器（async def + yield）的返回类型判定
# 与元素类型推断（stage0 compile_suspendable_function frame_kind=2 的 lower 侧入口：
# 返回 asyncgen[Y]，Y = body 里各 yield 值静态类型的 join；注解已是 asyncgen[T] 时直接用 T）。
# 顺序契约：lower_for_cls.py → lower_coro.py → lower_with.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def is_const_int_node(n: Node) -> int:
    # stage0 as_const 的窄子集：int/bool 字面量（含一元负号），无浮点/u64/big。
    if n.kind == "LEAF" and n.head[0:9] == "Constant(":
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
    # 仅接收 desugar_genexpr 生成的内部定义，不开放任意嵌套协程。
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
    # 首层迭代源由外层创建时求值，作为参数传入。其他外层局部需要闭包，
    # 尚不支持时拒编，不能静默读取同名全局。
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
    # 异步生成器元素类型的 join（stage0 typecheck 的 yield 值类型 join 窄面）：
    # 合不出时取 unknown（frame 槽按引用域，运行期值自带类型）。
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
    # 协程/异步生成器推断期局部环境：普通/仅关键字/vararg/kwarg 形参按 ABI 槽类型入环境。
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
    # 异步生成器元素类型 Y = body 里各 yield 值静态类型的 join。先用形参注解 +
    # infer_stmts 建局部类型环境（await/调用/循环变量与降级期同一份推断），
    # 再逐个 yield 值定型；任何一步失败返回 ""（调用方退回 unknown）。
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
    # async def 体内有 yield → 异步生成器：返回类型 asyncgen[Y]（stage0 的
    # info->ret = mk_async_generator(Y)）。注解已是 asyncgen[T] 时直接用 T；
    # 否则按 yield 值域推；推不出取 unknown（值面运行期自带类型）。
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
    # "asyncgen[T]" -> "T"（非异步生成器返回 ""）。asyncgen[ 长度 9。
    if t.startswith("asyncgen[") and t[len(t) - 1:len(t)] == "]":
        return t[9:len(t) - 1]
    return ""


def ty_is_asyncgen(t: str) -> bool:
    # 异步生成器类型判定（gen_kind==3 / frame_kind==2 的类型侧标记）。
    if t == "asyncgen" or t.startswith("asyncgen["):
        return True
    return False

def async_ret_fill(r: str) -> str:
    # 裸容器返回注解在 stage0 里是「洞」：按元素未知降级（值面运行期自带类型）。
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
    # 语句子树里是否有带值 return（`return None` 不算；嵌套 def/class/lambda 不算）。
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
    # 无返回注解的 async def：body 里没有带值 return 时 stage0 推断为 None。
    i: int = 0
    while i < len(body):
        if async_has_value_return(body[i]):
            return False
        i += 1
    return True


def asyncio_run_vreg_ty(cty: str) -> str:
    # IR 值面的结果类型：float 由运行期按机器字（double 位模式）返回，vreg 只能标
    # unknown（stage0 call_asyncio.cpp 同口径）；静态表达式类型报 float，print 的
    # 调用点据此按 double 传参（位模式即真值）。
    t: str = asyncio_run_ret_ty(cty)
    if t == IR_FLOAT:
        return "unknown"
    return t


def async_returns_collect(stmts: list[Node], out: list[Node]) -> None:
    # 收集带值 return 的表达式（嵌套 def/class/lambda 属于别的作用域，不下探）。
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
    # 未注解/裸容器注解的 async def 返回值类型 = 各带值 return 表达式的 join
    # （stage0 infer_returns 的窄面）。推不出返回 ""（调用方 fail-closed）。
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
    # 返回注解洞填充（ret_hole_fill）按内层类型重写 ABI 返回类型，不认识协程/异步
    # 生成器的外壳；这里按 fn_async 标记 + body 是否有 yield 补回外壳（幂等）。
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
