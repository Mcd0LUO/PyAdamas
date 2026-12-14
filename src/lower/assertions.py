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
        # R69 B02：walrus 参与 is/is not None 判断时窄化被赋名的变量
        # （stage0 narrow_name_of 的 NamedExpr 分支）。
        a2: Node = a
        b2: Node = b
        if (a2.kind == "BIN" and a2.head == "NamedExpr" and len(a2.kids) > 0 and
                a2.kids[0].kind == "LEAF" and a2.kids[0].head[0:5] == "Name("):
            nm = head_args(a2.kids[0].head)
            other = b2
        elif (b2.kind == "BIN" and b2.head == "NamedExpr" and len(b2.kids) > 0 and
                b2.kids[0].kind == "LEAF" and b2.kids[0].head[0:5] == "Name("):
            nm = head_args(b2.kids[0].head)
            other = a2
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
    if cond.head == "UnaryOp(not)":
        out.append(cur)
        out.append(oi)
        return out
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

# ── R69 B02：联合类型（stage0 TyKind::Unknown + 成员表）签名面/值域助手 ──────
# stage0 表示法：kind == Unknown、sub = 成员表；type_name 文本 "A | B"（空格
# 口径），运行期机器字 = unknown 的 8 字节值，RC/分派与 unknown 同口径。
# 本段放在 lower_assert.py（lower_ir.py 行限已满；函数运行时解析，拼接顺序无碍）。


def ty_union_split(t: str) -> list[str]:
    # R69 B02：顶层 " | " 切分（尊重 [] () {} 嵌套，与 ann_split_bar 同口径）。
    out: list[str] = []
    if t.find(" | ") < 0:
        out.append(t)
        return out
    first: int = 0
    depth: int = 0
    i: int = 0
    n: int = len(t)
    while i < n:
        c: str = t[i]
        if c == "[" or c == "(" or c == "{":
            depth += 1
        elif c == "]" or c == ")" or c == "}":
            depth -= 1
        if c == " " and depth == 0 and i + 2 < n and t[i + 1] == "|" and t[i + 2] == " ":
            out.append(t[first:i])
            i += 3
            first = i
            continue
        i += 1
    out.append(t[first:])
    return out


def ty_union_domain(t: str) -> int:
    # 是否落在 unknown 值域（显式联合 = stage0 Unknown+成员表；"X | None" 是
    # Optional，有独立分派，不算）。
    if t == "unknown":
        return 1
    if t.find(" | ") < 0 or t.find(" | None") >= 0:
        return 0
    if len(ty_union_split(t)) > 1:
        return 1
    return 0


def ann_optional_of(t: str) -> str:
    # stage0 mk_optional 的文本形态（已是 Optional/None 则保持）。
    if t == IR_NONE or ty_opt_inner(t) != "":
        return t
    return t + " | None"

def ann_union_join(l: str, r: str) -> str:
    # stage0 parse_annotation 的联合构造口径（typecheck/annotation.cpp VBAR +
    # join.h）：None 侧构 Optional；Optional 剥壳后 join 再包回；数值塔 join
    # （仅双方都是数值时：int|float→float、int|big→big、整型族→int、复数吸收
    # 数值）；同文本折叠；合不了的保留联合（去重、声明序、"A | B" 空格口径）。
    if l == r:
        return l
    # R74 p0-c：`X | None` 是 Optional 构造，不能被数值塔的 big/complex 吸收
    # （`big | None` 曾被折成 big → 全局声明类型变 big，Optional 打印分支/目标侧
    # 剥壳全部失效；optional_numeric_convert 的 tgt-complex 同族）。
    if l == IR_NONE:
        return ann_optional_of(r)
    if r == IR_NONE:
        return ann_optional_of(l)
    lo: str = ty_opt_inner(l)
    ro: str = ty_opt_inner(r)
    if lo != "" or ro != "":
        l2: str = lo if lo != "" else l
        r2: str = ro if ro != "" else r
        return ann_optional_of(ann_union_join(l2, r2))
    # 数值塔 join 只在双方都是数值域时成立（big/complex 不再吸收 str/容器/联合）。
    ln: int = is_num_ty(l)
    rn: int = is_num_ty(r)
    if l == "complex" or r == "complex":
        # complex 吸收所有数值塔成员（含 big；stage0 join.h 的 Complex 分支）。
        if ln == 1 or rn == 1 or l == "big" or r == "big":
            return "complex"
    elif l == "big" or r == "big":
        if ln == 1 or rn == 1:
            return "big"
    elif ln == 1 and rn == 1:
        if l == "float" or r == "float":
            return "float"
        return "int"
    lm: list[str] = ty_union_split(l)
    rm: list[str] = ty_union_split(r)
    out: list[str] = []
    i: int = 0
    while i < len(lm):
        if lm[i] not in out:
            out.append(lm[i])
        i += 1
    j: int = 0
    while j < len(rm):
        if rm[j] not in out:
            out.append(rm[j])
        j += 1
    if len(out) == 1:
        return out[0]
    txt: str = out[0]
    k: int = 1
    while k < len(out):
        txt += " | " + out[k]
        k += 1
    return txt


def ann_text_join(txt: str) -> str:
    # 前向引用字符串注解文本：名字 / 顶层 | 联合（stage0 实测 "Q | float"），
    # 联合成员按 ann_union_join 折叠。
    parts: list[str] = ann_split_bar(txt)
    if len(parts) == 0:
        return ""
    first: str = ann_name_ty(parts[0])
    if first == "":
        return ""
    if len(parts) == 1:
        return first
    out: str = first
    i: int = 1
    while i < len(parts):
        t: str = ann_name_ty(parts[i])
        if t == "":
            return ""
        out = ann_union_join(out, t)
        i += 1
    return out


def ann_union_list_join(outer: list[Node]) -> str:
    # Union[A, B, ...] 成员表按 stage0 join 口径折叠。
    if len(outer) == 0:
        return ""
    out: str = ann_ty(outer[0])
    i: int = 1
    while i < len(outer):
        out = ann_union_join(out, ann_ty(outer[i]))
        i += 1
    return out


def sup_ty_union_ok(t: str) -> int:
    # 签名面联合类型：成员逐个走 sup_ty 支持面（机器字 = unknown 8 字节值；
    # 值面分派由 unknown 域路径处理）。"X | None" 是 Optional，不在此列。
    if t.find(" | None") >= 0:
        return 0
    us: list[str] = ty_union_split(t)
    if len(us) <= 1:
        return 0
    i: int = 0
    while i < len(us):
        if sup_ty(us[i]) == 0:
            return 0
        i += 1
    return 1


def cls_sub_of(ci: int, want: int) -> int:
    # ci 是否 want 的子类（含自身；MRO 由 lower_inherit.cls_mro_build 构建）。
    if ci < 0 or want < 0:
        return 0
    m: list[int] = CLASSES[ci].mro
    i: int = 0
    while i < len(m):
        if m[i] == want:
            return 1
        i += 1
    return 0


def narrow_isinstance(m: IrMod, env: Env, cond: Node) -> list[str]:
    # R69 B02：isinstance 条件的流敏感窄化（stage0 typecheck/narrow.cpp 的
    # narrow_isinstance 子集）：返回 [name, then_ty, else_ty]；不适用返回空表。
    # 内置目标按 TyKind 成员匹配（int/bool/定宽→int 等）；类目标真值分支窄化到
    # 目标类、假值分支剔除「目标类及其子类」成员；unknown 接收者只在真值分支
    # 窄化到类目标。判不准（无命中/剔空）不做窄化。
    neg: int = 0
    c: Node = cond
    if c.kind == "BIN" and c.head == "UnaryOp(not)" and len(c.kids) == 1:
        neg = 1
        c = c.kids[0]
    if c.kind != "CALL":
        return []
    fk: list[Node] = maybe_grp(c, "func:")
    if len(fk) != 1 or fk[0].kind != "LEAF" or fk[0].head != "Name(isinstance)":
        return []
    args: list[Node] = maybe_grp(c, "args:")
    if len(args) != 2:
        return []
    a0: Node = args[0]
    tn: Node = args[1]
    if a0.kind != "LEAF" or a0.head[0:5] != "Name(":
        return []
    if tn.kind != "LEAF" or tn.head[0:5] != "Name(":
        return []
    nm: str = head_args(a0.head)
    tag: str = head_args(tn.head)
    if nm == "isinstance":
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
    if cur == "":
        return []
    want: int = cls_find(tag)
    mem: list[str] = ty_union_split(cur)
    if cur == "unknown":
        # stage0：unknown 接收者在真值分支可安全收窄到类目标；内置目标不动。
        if want < 0:
            return []
        out: list[str] = []
        out.append(nm)
        out.append(tag)
        out.append(cur)
        if neg == 1:
            out[1] = cur
            out[2] = tag
        return out
    keep: list[str] = []
    drop: list[str] = []
    compat: int = 0
    i: int = 0
    while i < len(mem):
        mt: str = mem[i]
        hit: int = 0
        exact: int = 0
        ci: int = -1
        if want >= 0:
            if ty_is_cls(mt) == 1:
                ci = cls_find(mt)
                if ci >= 0 and (mt == tag or cls_sub_of(ci, want) == 1):
                    exact = 1
                if ci >= 0 and (exact == 1 or cls_sub_of(want, ci) == 1):
                    hit = 1
        elif tag == "object":
            hit = 1
        elif tag == "int":
            if mt == IR_INT or mt == IR_BOOL or mt == "big" or is_fixed_wide_ty(mt) == 1:
                hit = 1
        elif mt == tag:
            hit = 1
        elif tag == "list" and ty_is_list_ty(mt) == 1:
            hit = 1
        elif tag == "dict" and ty_is_dict_ty(mt) == 1:
            hit = 1
        elif tag == "tuple" and ty_is_tuple_ty(mt) == 1:
            hit = 1
        elif tag == "set" and ty_is_set_ty(mt) == 1:
            hit = 1
        elif tag == "range" and ty_is_range_ty(mt) == 1:
            hit = 1
        if hit == 1:
            compat = 1
            keep.append(mt)
        if want >= 0:
            # 假值分支保留：非「目标类及其子类」成员（stage0 exactly 判据）。
            if exact == 0:
                drop.append(mt)
        elif hit == 0:
            drop.append(mt)
        i += 1
    then_ty: str = ""
    else_ty: str = ""
    if want >= 0:
        if compat == 0:
            return []
        then_ty = tag
        if len(drop) == 0 or len(drop) == len(mem):
            return []
        else_ty = drop[0]
        j: int = 1
        while j < len(drop):
            else_ty = ann_union_join(else_ty, drop[j])
            j += 1
    else:
        if compat == 0:
            return []
        then_ty = keep[0]
        j = 1
        while j < len(keep):
            then_ty = ann_union_join(then_ty, keep[j])
            j += 1
        # 假值分支：去掉命中成员（stage0：剔除后为空则不动）。
        else_ty = ""
        j = 0
        while j < len(mem):
            if mem[j] not in keep:
                if else_ty == "":
                    else_ty = mem[j]
                else:
                    else_ty = ann_union_join(else_ty, mem[j])
            j += 1
        if else_ty == "":
            return []
    out2: list[str] = []
    out2.append(nm)
    if neg == 1:
        out2.append(else_ty)
        out2.append(then_ty)
    else:
        out2.append(then_ty)
        out2.append(else_ty)
    return out2



def gen_namedexpr(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # R69 B02：walrus (name := value)：先求值 value（stage0 语义），再按普通
    # 赋值目标写名字；未提升的新绑定补局部槽（hoist_collect 只收集语句级目标）。
    # 返回值 = value 的 vreg（表达式结果）。
    tg: Node = n.kids[0]
    vty: str = expr_type(m, env, n.kids[1])
    v: int = gen_expr(m, f, env, n.kids[1])
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("NamedExpr target")
    nm: str = head_args(tg.head)
    if env.find(nm) < 0:
        env.set(nm, vty)
    if (fn_slot_find(f, nm) < 0 and gfind(m, nm) < 0 and
            idx_in_list(nm, f.caps) < 0 and idx_in_list(nm, f.cell_names) < 0):
        alloc_local_slot(env, f, nm)
    gen_assign_to(m, f, env, tg, v, vty)
    return v
