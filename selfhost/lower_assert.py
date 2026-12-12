# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_assert.py —— R63 B02 新增段：assert 语句降级（stage0
# src/lower/exc.cpp 的 Lowerer::lower_assert 逐指令复刻；测试表达式判真后分
# assert.ok/assert.fail 两块，fail 块发 AssertionError + msg 的 pa_raise）。
# 顺序契约：lower_raise.py → lower_assert.py → lower_stmt2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def narrow_optional_cmp(m: IrMod, env: Env, cond: Node) -> list[str]:
    # R63 B02：`x is None` / `x is not None` 对 Optional[T] 变量的流敏感窄化
    #（stage0 typecheck 的窄化：then/else 各给一个类型）——只改 expr 静态类型
    # 判据；IR 槽/全局 vreg 类型仍按声明（stage0 同口径）。
    if cond.kind != "CMP" or len(cond.labels) != 1 or len(cond.kids) != 2:
        return []
    op: str = cond.labels[0]
    if op != "is" and op != "is not":
        return []
    a: Node = cond.kids[0]
    b: Node = cond.kids[1]
    nm: str = ""
    other: Node = Node()
    if a.kind == "LEAF" and a.head[0:5] == "Name(":
        nm = head_args(a.head)
        other = b
    elif b.kind == "LEAF" and b.head[0:5] == "Name(":
        nm = head_args(b.head)
        other = a
    else:
        return []
    if other.kind != "LEAF" or other.head != "Constant(None)":
        return []
    cur: str = ""
    vi: int = env.find(nm)
    if vi >= 0:
        cur = env.tys[vi]
    else:
        gi: int = gfind(m, nm)
        if gi < 0:
            return []
        cur = m.globals_t[gi]
    oi: str = ty_opt_inner(cur)
    if oi == "":
        return []
    out: list[str] = []
    out.append(nm)
    if op == "is":
        out.append(IR_NONE)
        out.append(oi)
    else:
        out.append(oi)
        out.append(IR_NONE)
    return out

def narrow_optional_truth(m: IrMod, env: Env, cond: Node) -> list[str]:
    # R63 B02：`if x:`（Optional 真值）的 then 侧窄化到内层类型（stage0 的
    # 真值窄化：then 里 x 一定非 None；else 侧保持 Optional——None 与内层假值
    # 不可区分）。
    nm: str = ""
    if cond.kind == "LEAF" and cond.head[0:5] == "Name(":
        nm = head_args(cond.head)
    elif cond.kind == "BIN" and cond.head == "UnaryOp(not)" and len(cond.kids) == 1:
        kid: Node = cond.kids[0]
        if kid.kind == "LEAF" and kid.head[0:5] == "Name(":
            nm = head_args(kid.head)
    if nm == "":
        return []
    cur: str = ""
    vi: int = env.find(nm)
    if vi >= 0:
        cur = env.tys[vi]
    else:
        gi: int = gfind(m, nm)
        if gi < 0:
            return []
        cur = m.globals_t[gi]
    oi: str = ty_opt_inner(cur)
    if oi == "":
        return []
    out: list[str] = []
    out.append(nm)
    out.append(oi)
    out.append(cur)
    return out

def infer_assert_narrow_glob(m: IrMod, cond: Node, env: Env) -> None:
    # R63 B02：模块级 `assert x is not None` 把全局 x 的类型窄化成 Optional 内层
    #（stage0 的全局表类型 = 检查收尾时符号的窄化类型；locals 槽类型不受影响）。
    if cond.kind != "CMP" or len(cond.labels) != 1 or len(cond.kids) != 2:
        return
    op: str = cond.labels[0]
    if op != "is" and op != "is not":
        return
    a: Node = cond.kids[0]
    b: Node = cond.kids[1]
    nm: str = ""
    other: Node = Node()
    if a.kind == "LEAF" and a.head[0:5] == "Name(":
        nm = head_args(a.head)
        other = b
    elif b.kind == "LEAF" and b.head[0:5] == "Name(":
        nm = head_args(b.head)
        other = a
    else:
        return
    if other.kind != "LEAF" or other.head != "Constant(None)":
        return
    gi: int = gfind(m, nm)
    if gi < 0:
        return
    cur: str = m.globals_t[gi]
    if ty_opt_inner(cur) == "":
        return
    # 注意：只改全局**声明**类型；不改进 gen 的 env（stage0 的表达式静态类型在
    # assert 处仍是 Optional，`is None` 不折叠；load.global 的 vreg 类型用声明类型）。
    if op == "is not":
        m.globals_t[gi] = ty_opt_strip(cur)
        return
    m.globals_t[gi] = IR_NONE


# ── R63 B02：typing 模块成员的合成接口表（stage0 的 typing.py 纯 Python 模块
# 接口提取口径；只登记 corpus 实际用到的名字，其余仍 fail-closed）──
TYPING_SEEDED: list[int] = []
TYPING_ALIASES: list[str] = [
    "Any", "Dict", "Iterable", "List", "Optional", "Tuple", "Union",
    "Callable", "Set", "FrozenSet", "Iterator", "Sequence", "Mapping",
    "Generator", "Deque", "Type", "Text", "Pattern", "Match", "IO",
    "TextIO", "BinaryIO", "MutableSequence", "MutableMapping", "Collection",
    "Container", "Reversible", "AsyncGenerator", "AsyncIterable",
    "AsyncIterator", "Awaitable", "Coroutine", "Counter", "DefaultDict",
    "OrderedDict", "ChainMap", "KeysView", "ItemsView", "ValuesView",
]

def typing_seed() -> None:
    # stage0 对 typing.py 的模块接口：注解别名（`List = _SpecialForm()`）是
    # 编译期别名（from-import 无初始化 IR；全局槽类型文本 = 别名本身），
    # cast 是 func(unknown, unknown) -> unknown，TYPE_CHECKING 是 bool 常量。
    if len(TYPING_SEEDED) > 0:
        return
    TYPING_SEEDED.append(1)
    i: int = 0
    while i < len(TYPING_ALIASES):
        nm: str = TYPING_ALIASES[i]
        pymod_from_add(nm, "typing", nm, 3, nm)
        i += 1
    pymod_add_fn("typing", "cast", ["unknown", "unknown"], ["", ""],
                 ["typ", "val"], "unknown")
    pymod_from_add("cast", "typing", "cast", 1,
                   "func(unknown, unknown) -> unknown")
    pymod_add_const("typing", "TYPE_CHECKING", "bool")
    pymod_from_add("TYPE_CHECKING", "typing", "TYPE_CHECKING", 2, "bool")


def typing_alias_heap(t: str) -> int:
    # typing 注解别名的类型文本（stage0 全局槽类型 = 别名本身；堆值口径）。
    i: int = 0
    while i < len(TYPING_ALIASES):
        if TYPING_ALIASES[i] == t:
            return 1
        i += 1
    return 0

def gen_assert(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # stage0 lower_assert：expr(test) → truth_bool → branch(ok, fail)；fail 块
    # 发 msg（缺省 "assertion failed"）与 "AssertionError" 后 call.rt pa_raise，
    # Raise 是 noreturn（不发 jump，end_unreachable 造死块），成功路径 switch ok。
    test: Node = n.kids[0]
    c: int = gen_expr(m, f, env, test)
    c = truth_val(m, f, env, c, expr_type(m, env, test))
    ok: int = fn_new_block(f, "assert.ok")
    bad: int = fn_new_block(f, "assert.fail")
    e_branch(m, f, c, ok, bad)
    fn_switch(f, bad)
    mg: list[Node] = maybe_grp(n, "msg:")
    mv: int = -1
    if len(mg) > 0:
        mt: str = expr_type(m, env, mg[0])
        mv = gen_expr(m, f, env, mg[0])
        if mt != IR_STR:
            # stage0 convert_to(..., t_str()) 的通用分支（pa_str_any/__str__），
            # 未建模：fail-closed 而不是发错指令。
            unsup("assert msg type " + mt)
    else:
        mv = e_const_str(m, f, intern_str(m, "assertion failed"))
    cls: int = e_const_str(m, f, intern_str(m, "AssertionError"))
    e_call_rt_void(m, f, "pa_raise", [cls, mv])
    end_unreachable(f)
    fn_switch(f, ok)
