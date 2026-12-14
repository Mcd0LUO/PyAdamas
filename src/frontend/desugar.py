# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：desugar.py —— selfhost/desugar.py 第 1/2 段（原行 1-665，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：desugar.py → desugar_class.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# selfhost/desugar.py —— pa 写的 AST 脱糖遍（对应 src/syntax/desugar*.cpp）
#
# 输入：selfhost/parser.py 的通用 Node/Group 裸 AST（原地改写）。
# 输出：与 stage0 在 dump 前做的语法层改写一致：
#   * lambda → 合成嵌套函数 __pyadamas$lambda_N + Name 引用
#   * 生成器表达式 → 合成生成器函数 __pyadamas$gen_N + 一次调用（range 快路径）
#   * 含 lambda 的 list/set/dict 推导式 → list()/set()/dict() + 生成器表达式
#   * map/filter → 列表推导式；下标里的 slice(...) → Slice；切片端点 None 删除
#   * 类体 `f = lambda self, ...` → 方法定义
#   * 未知简单名字装饰器 → `f = deco(f)`（自下而上）
#   * @global_enum 类成员提升为模块级别名
#   * `x: big = <全常量整数表达式>` 按精确值折成 Constant(big ...)
#   * lambda 形参按 Callable/函数返回/类字段标注做语法层标注推断
#
# 不做的（typecheck 期改写，见 docs/arch/71-r29-desugar.md）：
#   dataclass 展开、big 上下文里 int 字面量升格、装饰器应用后的函数类型等。

from parser import Node, Group, ArgRec, new_node, add_group, one_group, format_params, quote_str, quote_bytes

I128_MAX: big = 170141183460469231731687303715884105727
I128_MIN: big = 0 - 170141183460469231731687303715884105728

def node_class(n: Node) -> str:
    h: str = n.head
    p: int = h.find('(')
    if p >= 0:
        return h[:p]
    s: int = h.find(' ')
    if s >= 0:
        return h[:s]
    return h

def empty_node() -> Node:
    return Node()

def is_empty(n: Node) -> bool:
    return n.kind == ''

def leaf(head: str) -> Node:
    n: Node = Node()
    n.kind = 'LEAF'
    n.head = head
    return n

def mk_name(s: str) -> Node:
    return leaf('Name(' + s + ')')

def mk_int_const(v: int) -> Node:
    return leaf('Constant(' + str(v) + ')')

def mk_group_node(kind: str, head: str) -> Node:
    n: Node = Node()
    n.kind = kind
    n.head = head
    return n

def mk_bin(head: str, kids: list[Node]) -> Node:
    n: Node = Node()
    n.kind = 'BIN'
    n.head = head
    n.kids = kids
    return n

def mk_seq(head: str, kids: list[Node]) -> Node:
    n: Node = Node()
    n.kind = 'SEQ'
    n.head = head
    n.kids = kids
    return n

def mk_labeled(head: str) -> Node:
    n: Node = Node()
    n.kind = 'LABELED'
    n.head = head
    return n

def mk_group(label: str, kids: list[Node]) -> Group:
    g: Group = Group()
    g.label = label
    g.kids = kids
    return g

def mk_call(func: Node, args: list[Node]) -> Node:
    n: Node = mk_labeled('Call')
    n.groups.append(mk_group('func:', [func]))
    if len(args) > 0:
        n.groups.append(mk_group('args:', args))
    return n

def mk_assign(target: Node, value: Node) -> Node:
    n: Node = mk_labeled('Assign')
    n.groups.append(mk_group('target:', [target]))
    n.groups.append(mk_group('value:', [value]))
    return n

def copy_node(dst: Node, src: Node) -> None:
    dst.kind = src.kind
    dst.head = src.head
    dst.params = src.params
    dst.labels = src.labels
    dst.kids = src.kids
    dst.groups = src.groups
    dst.args_info = src.args_info
    dst.defaults = src.defaults
    dst.kw_defaults = src.kw_defaults

def name_of(n: Node) -> str:
    h: str = n.head
    if h.startswith('Name('):
        return h[5:len(h) - 1]
    return ''

def attr_of(n: Node) -> str:
    h: str = n.head
    if h.startswith('Attribute(.') and h.endswith(')'):
        return h[11:len(h) - 1]
    return ''

def op_of(n: Node) -> str:
    h: str = n.head
    a: int = h.find('(')
    b: int = h.find(')')
    if a >= 0 and b > a:
        return h[a + 1:b]
    return ''

def group_index(n: Node, label: str) -> int:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            return i
        i += 1
    return -1

def group_kids(n: Node, label: str) -> list[Node]:
    i: int = group_index(n, label)
    if i < 0:
        return []
    return n.groups[i].kids

def set_group_kids(n: Node, label: str, kids: list[Node]) -> None:
    i: int = group_index(n, label)
    if i >= 0:
        n.groups[i].kids = kids

def set_one(n: Node, label: str, kid: Node) -> None:
    i: int = group_index(n, label)
    if i >= 0:
        n.groups[i].kids = [kid]

def has_group(n: Node, label: str) -> bool:
    return group_index(n, label) >= 0

def group_starts(n: Node, prefix: str) -> bool:
    for g in n.groups:
        if g.label.startswith(prefix):
            return True
    return False

def body_kids(n: Node) -> list[Node]:
    return group_kids(n, 'body:')

def set_body(n: Node, kids: list[Node]) -> None:
    set_group_kids(n, 'body:', kids)

def func_name(n: Node) -> str:
    h: str = n.head
    a: int = h.find('(')
    b: int = h.find(')')
    if a >= 0 and b > a:
        return h[a + 1:b]
    return ''

def class_name(n: Node) -> str:
    return func_name(n)

def is_none_const(n: Node) -> bool:
    return n.kind == 'LEAF' and n.head == 'Constant(None)'

def clone_ok(n: Node) -> bool:
    c: str = node_class(n)
    if c == 'Name' or c == 'Attribute' or c == 'Subscript':
        return True
    if c == 'List' or c == 'Tuple' or c == 'Constant':
        return True
    return False

def callable_param_clones(ann: Node) -> list[Node]:
    out: list[Node] = []
    if node_class(ann) != 'Subscript':
        return out
    if len(ann.kids) != 2:
        return out
    base: Node = ann.kids[0]
    if node_class(base) != 'Name':
        return out
    bn: str = name_of(base)
    if bn != 'Callable' and bn != 'callable':
        return out
    tup: Node = ann.kids[1]
    if node_class(tup) != 'Tuple' or len(tup.kids) != 2:
        return out
    pl: Node = tup.kids[0]
    if node_class(pl) != 'List':
        return out
    for x in pl.kids:
        if clone_ok(x):
            # 保留 Callable 的实际参数类型。仅作只读注解，不用空 ANN 占位。
            out.append(x)
        else:
            out.append(empty_node())
    return out

def container_elem_annotation(ann: Node) -> Node:
    if node_class(ann) != 'Subscript':
        return empty_node()
    if len(ann.kids) != 2:
        return empty_node()
    base: Node = ann.kids[0]
    if node_class(base) != 'Name':
        return empty_node()
    b: str = name_of(base)
    seq: bool = False
    if b == 'list' or b == 'List' or b == 'set' or b == 'Set':
        seq = True
    if b == 'frozenset' or b == 'FrozenSet' or b == 'tuple' or b == 'Tuple':
        seq = True
    if not seq:
        return empty_node()
    sl: Node = ann.kids[1]
    if node_class(sl) == 'Tuple':
        if len(sl.kids) == 0:
            return empty_node()
        return sl.kids[0]
    return sl

def dec_to_big(s: str) -> big:
    v: big = 0
    for c in s:
        v = v * 10 + (ord(c) - 48)
    return v

def big_pow2(r: big) -> big:
    p: big = 1
    i: big = 0
    while i < r:
        p = p * 2
        i = i + 1
    return p

def big_pow(l: big, e: big) -> big:
    acc: big = 1
    i: big = 0
    while i < e:
        acc = acc * l
        i = i + 1
    return acc

class FoldState:
    dec: str
    def __init__(self) -> None:
        self.dec = ''

class FoldVal:
    st: int
    val: big
    def __init__(self) -> None:
        self.st = 0
        self.val = 0

def fit_result(v: big) -> FoldVal:
    rv: FoldVal = FoldVal()
    if v > I128_MAX or v < I128_MIN:
        rv.st = 2
        return rv
    rv.st = 1
    rv.val = v
    return rv

def fold_int_const(e: Node, state: FoldState) -> FoldVal:
    res: FoldVal = FoldVal()
    c: str = node_class(e)
    if c == 'Constant':
        h: str = e.head
        body: str = h[9:len(h) - 1]
        if body.endswith('u64'):
            body = body[:len(body) - 3]
        is_int: bool = len(body) > 0
        for ch in body:
            if ch < '0' or ch > '9':
                is_int = False
        if not is_int:
            return res
        res.st = 1
        res.val = dec_to_big(body)
        return res
    if c == 'UnaryOp':
        op: str = op_of(e)
        sub: FoldVal = fold_int_const(e.kids[0], state)
        if sub.st != 1:
            res.st = sub.st
            return res
        v: big = sub.val
        if op == '-':
            if v == I128_MIN:
                res.st = 1
                res.val = v
                return res
            res.st = 1
            res.val = 0 - v
            return res
        if op == '+':
            res.st = 1
            res.val = v
            return res
        return res
    if c != 'BinOp':
        return res
    op2: str = op_of(e)
    lv: FoldVal = fold_int_const(e.kids[0], state)
    rv: FoldVal = fold_int_const(e.kids[1], state)
    if lv.st == 0 or rv.st == 0:
        return res
    if lv.st == 2 or rv.st == 2:
        res.st = 2
        return res
    v1: big = lv.val
    v2: big = rv.val
    if op2 == '+':
        return fit_result(v1 + v2)
    if op2 == '-':
        return fit_result(v1 - v2)
    if op2 == '*':
        return fit_result(v1 * v2)
    if op2 == '//':
        if v2 == 0:
            return res
        return fit_result(v1 // v2)
    if op2 == '%':
        if v2 == 0:
            return res
        return fit_result(v1 % v2)
    if op2 == '**':
        if v2 < 0 or v2 > 4096:
            return res
        exact: big = big_pow(v1, v2)
        fv: FoldVal = fit_result(exact)
        if fv.st == 1:
            return fv
        if v1 >= 0:
            state.dec = str(exact)
        res.st = 2
        return res
    if op2 == '<<':
        if v2 < 0:
            res.st = 2
            return res
        exact2: big = v1 * big_pow2(v2)
        fv2: FoldVal = fit_result(exact2)
        if fv2.st == 1:
            return fv2
        if v1 < 0:
            res.st = 2
            return res
        state.dec = str(exact2)
        res.st = 2
        return res
    if op2 == '>>':
        if v2 < 0 or v2 > 127:
            res.st = 2
            return res
        p2: big = big_pow2(v2)
        return fit_result(v1 // p2)
    if op2 == '&':
        return fit_result(v1 & v2)
    if op2 == '|':
        return fit_result(v1 | v2)
    if op2 == '^':
        return fit_result(v1 ^ v2)
    return res
def first_kid(n: Node, label: str) -> Node:
    ks: list[Node] = group_kids(n, label)
    if len(ks) == 0:
        return empty_node()
    return ks[0]

def generators_of(e: Node) -> list[Node]:
    c: str = node_class(e)
    if c == 'ListComp':
        return e.kids
    if c == 'SetComp' or c == 'GeneratorExp':
        return e.kids[1:]
    if c == 'DictComp':
        return e.kids
    return []

def comp_elt(e: Node) -> Node:
    c: str = node_class(e)
    if c == 'ListComp':
        return first_kid(e, 'elt:')
    if len(e.kids) == 0:
        return empty_node()
    return e.kids[0]

def any_async_gen(e: Node) -> bool:
    for g in generators_of(e):
        if g.head == 'Comprehension async':
            return True
    return False

def has_lambda(e: Node) -> bool:
    c: str = node_class(e)
    if c == 'Lambda':
        return True
    if c == 'Constant' or c == 'Name':
        return False
    if c == 'Go':
        return has_lambda(e.kids[0])
    if c == 'FormattedValue':
        for g in e.groups:
            for k in g.kids:
                if has_lambda(k):
                    return True
        return False
    if c == 'JoinedStr' or c == 'List' or c == 'Tuple' or c == 'Set':
        for k in e.kids:
            if has_lambda(k):
                return True
        return False
    if c == 'Dict':
        for g in e.groups:
            for k in g.kids:
                if has_lambda(k):
                    return True
        return False
    if c == 'BinOp':
        return has_lambda(e.kids[0]) or has_lambda(e.kids[1])
    if c == 'UnaryOp':
        return has_lambda(e.kids[0])
    if c == 'BoolOp' or c == 'Compare':
        for k in e.kids:
            if has_lambda(k):
                return True
        return False
    if c == 'Call':
        for g in e.groups:
            for k in g.kids:
                if has_lambda(k):
                    return True
        return False
    if c == 'Attribute':
        return has_lambda(e.kids[0])
    if c == 'Subscript':
        return has_lambda(e.kids[0]) or has_lambda(e.kids[1])
    if c == 'Slice':
        for g in e.groups:
            for k in g.kids:
                if has_lambda(k):
                    return True
        return False
    if c == 'IfExp':
        for g in e.groups:
            for k in g.kids:
                if has_lambda(k):
                    return True
        return False
    if c == 'Starred' or c == 'Await' or c == 'Yield' or c == 'YieldFrom':
        if len(e.kids) == 0:
            return False
        return has_lambda(e.kids[0])
    if c == 'NamedExpr':
        if len(e.kids) < 2:
            return False
        return has_lambda(e.kids[1])
    if c == 'GeneratorExp':
        return True
    if c == 'ListComp' or c == 'SetComp' or c == 'DictComp':
        if c == 'DictComp':
            for g in e.groups:
                for k in g.kids:
                    if has_lambda(k):
                        return True
        else:
            if has_lambda(comp_elt(e)):
                return True
        for g in generators_of(e):
            it: Node = first_kid(g, 'iter:')
            if not is_empty(it) and has_lambda(it):
                return True
            for ig in g.groups:
                if ig.label == 'if:':
                    for k in ig.kids:
                        if has_lambda(k):
                            return True
        return False
    return False

def target_binds(e: Node, n: str) -> bool:
    c: str = node_class(e)
    if c == 'Name':
        return name_of(e) == n
    if c == 'Tuple' or c == 'List':
        for x in e.kids:
            if target_binds(x, n):
                return True
        return False
    if c == 'Starred':
        return target_binds(e.kids[0], n)
    return False

def args_bind(args_info: list[ArgRec], n: str) -> bool:
    for a in args_info:
        if a.name == n:
            return True
    return False

def expr_binds(e: Node, n: str) -> bool:
    if len(e.kids) == 0 and len(e.groups) == 0:
        return False
    c: str = node_class(e)
    if c == 'NamedExpr':
        tgt: Node = e.kids[0]
        if node_class(tgt) == 'Name' and name_of(tgt) == n:
            return True
        return expr_binds(e.kids[1], n)
    if c == 'Call':
        for g in e.groups:
            for x in g.kids:
                if expr_binds(x, n):
                    return True
        return False
    if c == 'BinOp':
        return expr_binds(e.kids[0], n) or expr_binds(e.kids[1], n)
    if c == 'UnaryOp':
        return expr_binds(e.kids[0], n)
    if c == 'BoolOp' or c == 'Compare':
        for x in e.kids:
            if expr_binds(x, n):
                return True
        return False
    if c == 'Subscript':
        return expr_binds(e.kids[0], n) or expr_binds(e.kids[1], n)
    if c == 'Attribute':
        return expr_binds(e.kids[0], n)
    if c == 'IfExp':
        for g in e.groups:
            for x in g.kids:
                if expr_binds(x, n):
                    return True
        return False
    if c == 'Lambda':
        return expr_binds(e.kids[0], n)
    if c == 'Starred':
        return expr_binds(e.kids[0], n)
    return False

def body_binds(body: list[Node], n: str) -> bool:
    for s in body:
        if stmt_binds(s, n):
            return True
    return False

def stmt_binds(s: Node, n: str) -> bool:
    c: str = node_class(s)
    if c == 'Assign':
        for g in s.groups:
            if g.label == 'target:':
                for t in g.kids:
                    if target_binds(t, n):
                        return True
        for g in s.groups:
            if g.label == 'value:':
                for v in g.kids:
                    if expr_binds(v, n):
                        return True
        return False
    if c == 'AnnAssign':
        return target_binds(first_kid(s, 'target:'), n)
    if c == 'AugAssign':
        return target_binds(first_kid(s, 'target:'), n)
    if c == 'For':
        if target_binds(first_kid(s, 'target:'), n):
            return True
        return body_binds(body_kids(s), n) or body_binds(group_kids(s, 'orelse:'), n)
    if c == 'While':
        if expr_binds(first_kid(s, 'cond:'), n):
            return True
        return body_binds(body_kids(s), n) or body_binds(group_kids(s, 'orelse:'), n)
    if c == 'If':
        for g in s.groups:
            if g.label == 'body:' or g.label == 'orelse:':
                if body_binds(g.kids, n):
                    return True
        return False
    if c == 'With':
        if body_binds(group_kids(s, ''), n):
            return True
        return False
    if c == 'Try':
        if body_binds(body_kids(s), n):
            return True
        for g in s.groups:
            if g.label.startswith('except '):
                hname: str = g.label[7:]
                if hname.endswith(':'):
                    hname = hname[:len(hname) - 1]
                if hname == n:
                    return True
                if body_binds(g.kids, n):
                    return True
            elif g.label == 'finally:':
                if body_binds(g.kids, n):
                    return True
        return False
    if c == 'FunctionDef':
        if func_name(s) == n:
            return True
        if args_bind(s.args_info, n):
            return True
        return body_binds(body_kids(s), n)
    if c == 'ClassDef':
        if class_name(s) == n:
            return True
        return body_binds(body_kids(s), n)
    if c == 'Import' or c == 'ImportFrom' or c == 'Global' or c == 'Nonlocal':
        for x in s.imp_names:
            if x == n:
                return True
        return False
    if c == 'Match':
        if len(s.kids) > 0 and expr_binds(s.kids[0], n):
            return True
        for g in s.groups:
            if body_binds(g.kids, n):
                return True
        return False
    if c == 'Delete':
        for t in s.kids:
            if target_binds(t, n):
                return True
        return False
    if c == 'ExprStmt':
        if len(s.kids) == 0:
            return False
        return expr_binds(s.kids[0], n)
    if c == 'Return':
        if len(s.kids) == 0:
            return False
        return expr_binds(s.kids[0], n)
    return False

class RangeInfo:
    ok: bool
    start: Node
    stop: Node
    step_val: int
    step_expr: Node
    dyn_step: bool
    def __init__(self) -> None:
        self.ok = False
        self.start = empty_node()
        self.stop = empty_node()
        self.step_val = 1
        self.step_expr = empty_node()
        self.dyn_step = False

# ─────────────────────────────────────────────────────────────────────────
# R86：canonical lower 口径（dc=0）的 @dataclass 可行子集（lower 只认裸
# @dataclass + 字面量默认值）。本段只在 dc=0 跑，dc=1 的 AST 对拍口径不变。
#   * @dataclass(frozen=True) → 裸 @dataclass（frozen 不做静态强制，语义不变）
#   * 全常量默认值（一元/二元/移位/幂）→ Constant 精确字面量（类定义时机不变）
#   * field(default=X) → 类体初值 X；field() → 无初值
#   * field(default_factory=f) → 删类体初值并合成 __init__（每实例重新求值；
#     形参默认用模块级唯一哨兵，显式传 None 仍按 None 处理）
#   * asdict(x)/dataclasses.asdict(x) → vars(x)（浅层字段字典，与 stage0 的
#     vars() 降级同口径），随后按剩余引用清理 dataclasses 导入
# ─────────────────────────────────────────────────────────────────────────
DC0_MOD_ALIASES: list[str] = []
DC0_FROM_ASDICT: list[str] = []
DC0_FROM_FIELD: list[str] = []

class Dc0Field:
    # dc=0 dataclass 字段记录（本段自带类型：desugar.py 不能引用后段 desugar_class.py
    # 里定义的 DcFieldRec —— 模块构建的导出契约要求形参类型在本段可见）。
    name: str
    stmt: Node
    ann: Node
    val: Node
    has_val: int
    kind: str
    factory: str
    def __init__(self) -> None:
        self.name = ''
        self.stmt = Node()
        self.ann = Node()
        self.val = Node()
        self.has_val = 0
        self.kind = ''
        self.factory = ''

def dc0_has_str(xs: list[str], s: str) -> int:
    i: int = 0
    while i < len(xs):
        if xs[i] == s:
            return 1
        i += 1
    return 0

def dc0_call(func: Node, args: list[Node]) -> Node:
    # parser 的调用形态（kind=CALL）：lower 只对生成器表达式/内建合成放行
    # kind=LABELED 的 Call，这里合成的 vars()/工厂/哨兵调用必须是真 CALL。
    n: Node = new_node('CALL', 'Call')
    add_group(n, 'func:', [func])
    if len(args) > 0:
        add_group(n, 'args:', args)
    return n

def dc0_factory_value(factory: str) -> Node:
    if factory == 'list':
        return mk_seq('List', [])
    if factory == 'dict':
        return mk_labeled('Dict')
    if factory == 'set':
        return dc0_call(mk_name('set'), [])
    if factory == 'str':
        return dc_str_const('')
    if factory == 'bytes':
        return leaf('Constant(b' + quote_bytes('') + ')')
    return dc0_call(mk_name(factory), [])

def dc0_reset_lists() -> None:
    while len(DC0_MOD_ALIASES) > 0:
        DC0_MOD_ALIASES.pop()
    while len(DC0_FROM_ASDICT) > 0:
        DC0_FROM_ASDICT.pop()
    while len(DC0_FROM_FIELD) > 0:
        DC0_FROM_FIELD.pop()

def dc0_import_aliases(head: str) -> None:
    # head = "Import dataclasses[ as alias][其他模块...]"；只记 dataclasses 的本地名。
    toks: list[str] = head.split(' ')
    i: int = 1
    while i < len(toks):
        nm: str = toks[i]
        i += 1
        if i < len(toks) and toks[i] == 'as':
            al: str = toks[i + 1]
            i += 2
            if nm == 'dataclasses' and dc0_has_str(DC0_MOD_ALIASES, al) == 0:
                DC0_MOD_ALIASES.append(al)
        elif nm == 'dataclasses' and dc0_has_str(DC0_MOD_ALIASES, nm) == 0:
            DC0_MOD_ALIASES.append(nm)

def dc0_collect_imports(m: Node) -> None:
    dc0_reset_lists()
    for st in m.kids:
        if st.kind != 'LEAF':
            continue
        h: str = st.head
        if h == 'ImportFrom(dataclasses)':
            i: int = 0
            while i < len(st.labels):
                lb: str = st.labels[i]
                if lb == 'asdict':
                    DC0_FROM_ASDICT.append(lb)
                elif lb == 'field':
                    DC0_FROM_FIELD.append(lb)
                i += 1
        elif h[0:7] == 'Import ':
            dc0_import_aliases(h)

def dc0_scan_names(n: Node, out: list[str]) -> None:
    # 收集裸名引用（导入语句的 labels/imp_names 不算 Name 引用）。
    if n.kind == 'LEAF':
        # Only these two imports can be elided below. Do not build a
        # quadratic unique-name list for every identifier in the module.
        if n.head == "Name(field)" or n.head == "Name(asdict)":
            nm: str = name_of(n)
            if dc0_has_str(out, nm) == 0:
                out.append(nm)
        return
    for k in n.kids:
        dc0_scan_names(k, out)
    for g in n.groups:
        for k2 in g.kids:
            dc0_scan_names(k2, out)
    for d in n.dec_exprs:
        dc0_scan_names(d, out)

def dc0_attr_base_used(n: Node, alias: str) -> int:
    if n.kind == 'BIN' and attr_of(n) != '':
        b: Node = n.kids[0]
        if b.kind == 'LEAF' and name_of(b) == alias:
            return 1
    for k in n.kids:
        if dc0_attr_base_used(k, alias) == 1:
            return 1
    for g in n.groups:
        for k2 in g.kids:
            if dc0_attr_base_used(k2, alias) == 1:
                return 1
    for d in n.dec_exprs:
        if dc0_attr_base_used(d, alias) == 1:
            return 1
    return 0

def dc0_shadowed(m: Node, nm: str) -> int:
    # 名字在非导入语句里另有绑定（同 stage0 的 is_bound_here 保守口径）→ 不改写。
    body: list[Node] = []
    for st in m.kids:
        c: str = node_class(st)
        if c == 'Import' or c == 'ImportFrom':
            continue
        body.append(st)
    if body_binds(body, nm):
        return 1
    return 0

def dc0_attr_ok(f: Node) -> int:
    # 裸 asdict 或 dataclasses 别名.asdict。
    if f.kind == 'LEAF':
        return dc0_has_str(DC0_FROM_ASDICT, name_of(f))
    if f.kind == 'BIN' and attr_of(f) == 'asdict':
        b: Node = f.kids[0]
        if b.kind == 'LEAF' and dc0_has_str(DC0_MOD_ALIASES, name_of(b)) == 1:
            return 1
    return 0

def dc0_rewrite_calls(n: Node) -> None:
    if node_class(n) == 'Call' and dc0_attr_ok(first_kid(n, 'func:')) == 1:
        args: list[Node] = group_kids(n, 'args:')
        ln: int = n.line
        if len(args) != 1 or len(n.groups) != 2:
            return
        nv: Node = dc0_call(mk_name('__pyadamas$asdict'), args)
        copy_node(n, nv)
        n.line = ln
        return
    for k in n.kids:
        dc0_rewrite_calls(k)
    for g in n.groups:
        for k2 in g.kids:
            dc0_rewrite_calls(k2)
    for d in n.dec_exprs:
        dc0_rewrite_calls(d)

def dc0_dec_head(d: Node) -> Node:
    h: Node = d
    if d.kind == 'CALL':
        h = first_kid(d, 'func:')
    if h.kind == 'LEAF' and name_of(h) == 'dataclass':
        return h
    if h.kind == 'BIN' and attr_of(h) == 'dataclass':
        b: Node = h.kids[0]
        if b.kind == 'LEAF' and dc0_has_str(DC0_MOD_ALIASES, name_of(b)) == 1:
            return h
    return Node()

def dc0_dec_call_ok(d: Node) -> int:
    # 只接受无位置参数、关键字仅 frozen 的调用（frozen 无静态强制）。
    for g in d.groups:
        if g.label == 'args:' and len(g.kids) > 0:
            return 0
        if g.label.startswith('keyword '):
            kn: str = g.label[8:len(g.label) - 1]
            if kn != 'frozen':
                return 0
    return 1

def dc0_fold_const(v: Node) -> Node:
    if v.kind == 'LEAF' and v.head[0:9] == 'Constant(':
        return dc_clone(v)
    fs: FoldState = FoldState()
    rv: FoldVal = fold_int_const(v, fs)
    if rv.st == 1:
        return leaf('Constant(' + str(rv.val) + ')')
    if rv.st == 2 and fs.dec != '':
        return leaf('Constant(big ' + fs.dec + ')')
    return Node()

def dc0_module_needs(m: Node) -> int:
    for st in m.kids:
        if st.kind != 'CLASSDEF':
            continue
        if len(st.dec_exprs) != 1:
            continue
        dn: Node = st.dec_exprs[0]
        if dc0_dec_head(dn).kind == '':
            continue
        if dn.kind == 'CALL':
            return 1
        for b in body_kids(st):
            if b.kind == 'LABELED' and b.head == 'AnnAssign' and has_group(b, 'value:'):
                return 1
    return 0

def dc0_ann_base(ann: Node) -> str:
    if ann.kind == 'LEAF':
        return name_of(ann)
    if ann.kind == 'BIN' and ann.head[0:9] == 'Subscript':
        b: Node = ann.kids[0]
        if b.kind == 'LEAF':
            return name_of(b)
    return ''

def dc0_fstr(value: Node) -> Node:
    fv: Node = new_node('FMT', 'FormattedValue(conv=-1)')
    one_group(fv, 'value:', value)
    js: Node = new_node('SEQ', 'JoinedStr')
    js.kids = [fv]
    return js

def dc0_repr_node(cname: str, recs: list[Dc0Field], line: int) -> Node:
    # lower 的 repr 合成不支持 set/frozenset（lower_call_c 的 lang_gaps 分支只
    # 覆盖 list/dict/bytes）；set 的 str 与 repr 逐字节相同，这里改走 f-string
    # 的 pa_repr_set 路径，其余字段仍用 repr()（节点形态与 lower 合成一致）。
    fn: Node = new_node('FUNCDEF', 'FunctionDef(__repr__)')
    fn.line = line
    sa: ArgRec = ArgRec()
    sa.name = 'self'
    sa.kind = 'arg'
    fn.args_info.append(sa)
    fn.pannot.append(empty_node())
    fn.params = format_params(fn.args_info)
    one_group(fn, 'returns:', mk_name('str'))
    acc: Node = dc_str_const(cname + '(')
    first: int = 1
    for rec in recs:
        if first == 0:
            acc = mk_bin('BinOp(+)', [acc, dc_str_const(', ')])
        first = 0
        acc = mk_bin('BinOp(+)', [acc, dc_str_const(rec.name + '=')])
        av: Node = dc_attr(mk_name('self'), rec.name)
        ab: str = dc0_ann_base(rec.ann)
        if ab == 'set':
            acc = mk_bin('BinOp(+)', [acc, dc0_fstr(av)])
        else:
            acc = mk_bin('BinOp(+)', [acc, dc0_call(mk_name('repr'), [av])])
    acc = mk_bin('BinOp(+)', [acc, dc_str_const(')')])
    add_group(fn, 'body:', [dc_return(acc)])
    return fn

def dc0_expand_class(st: Node, field_ok: int) -> None:
    if len(st.kids) > 0:
        return
    if len(st.dec_exprs) != 1:
        return
    dn: Node = st.dec_exprs[0]
    head: Node = dc0_dec_head(dn)
    if head.kind == '':
        return
    if dn.kind == 'CALL' and dc0_dec_call_ok(dn) == 0:
        return
    body: list[Node] = body_kids(st)
    recs: list[Dc0Field] = []
    has_init: int = 0
    has_repr: int = 0
    has_set: int = 0
    seen_def: int = 0
    for b in body:
        if b.kind == 'FUNCDEF':
            if func_name(b) == '__init__':
                has_init = 1
            elif func_name(b) == '__repr__':
                has_repr = 1
            continue
        if b.kind != 'LABELED' or b.head != 'AnnAssign':
            continue
        tgt: Node = first_kid(b, 'target:')
        if tgt.kind != 'LEAF' or not tgt.head.startswith('Name('):
            continue
        rec: Dc0Field = Dc0Field()
        rec.name = name_of(tgt)
        rec.stmt = b
        rec.ann = first_kid(b, 'annotation:')
        rec.val = first_kid(b, 'value:')
        ab0: str = dc0_ann_base(rec.ann)
        if ab0 == 'set':
            has_set = 1
        if has_group(b, 'value:'):
            rec.has_val = 1
        if rec.has_val == 1:
            v: Node = rec.val
            if dc_callee_name(v) == 'field':
                if field_ok == 0:
                    return
                dv: Node = dc_kw_value(v, 'default')
                fv: Node = dc_kw_value(v, 'default_factory')
                if not is_empty(fv) and is_empty(dv):
                    if fv.kind == 'LEAF' and fv.head.startswith('Name('):
                        rec.kind = 'factory'
                        rec.factory = name_of(fv)
                    else:
                        return
                elif not is_empty(dv) and is_empty(fv):
                    f2: Node = dc0_fold_const(dv)
                    if is_empty(f2):
                        return
                    rec.kind = 'lit'
                    rec.val = f2
                elif is_empty(dv) and is_empty(fv):
                    rec.kind = 'nodefault'
                else:
                    return
            else:
                f3: Node = dc0_fold_const(v)
                if is_empty(f3):
                    return
                rec.kind = 'lit'
                rec.val = f3
        if rec.kind == 'factory' or rec.kind == 'lit':
            seen_def = 1
        elif seen_def == 1:
            return
        recs.append(rec)
    need_factory: int = 0
    for rec in recs:
        if rec.kind == 'factory':
            need_factory = 1
    if need_factory == 1 and has_init == 1:
        return
    if dn.kind == 'CALL' or head.kind == 'BIN':
        hm: Node = head
        if head.kind == 'BIN':
            hm = mk_name('dataclass')
        st.dec_exprs = [hm]
        st.decorators = st.dec_exprs
    for rec2 in recs:
        if rec2.kind == 'lit':
            dc_set_value(rec2.stmt, dc_clone(rec2.val))
        elif rec2.kind == 'nodefault' or rec2.kind == 'factory':
            dc_clear_value(rec2.stmt)
    if need_factory == 0:
        if has_set == 1 and has_repr == 0:
            body.append(dc0_repr_node(class_name(st), recs, st.line))
        return
    fn: Node = new_node('FUNCDEF', 'FunctionDef(__init__)')
    fn.line = st.line
    sa: ArgRec = ArgRec()
    sa.name = 'self'
    sa.kind = 'arg'
    fn.args_info.append(sa)
    fn.pannot.append(empty_node())
    for rec3 in recs:
        a: ArgRec = ArgRec()
        a.name = rec3.name
        a.kind = 'arg'
        a.ann = dc_clone(rec3.ann)
        fn.args_info.append(a)
        fn.pannot.append(dc_clone(rec3.ann))
        if rec3.kind == 'factory':
            fn.defaults.append(leaf('Constant(None)'))
        elif rec3.kind == 'lit':
            fn.defaults.append(dc_clone(rec3.val))
    fn.params = format_params(fn.args_info)
    one_group(fn, 'returns:', leaf('Constant(None)'))
    stmts: list[Node] = []
    for rec4 in recs:
        if rec4.kind == 'factory':
            cond: Node = dc_compare(mk_name(rec4.name), 'is', leaf('Constant(None)'))
            as1: Node = mk_assign(dc_attr(mk_name('self'), rec4.name), dc0_factory_value(rec4.factory))
            as2: Node = mk_assign(dc_attr(mk_name('self'), rec4.name), mk_name(rec4.name))
            stmts.append(dc_ifstmt(cond, [as1], [as2]))
        else:
            stmts.append(mk_assign(dc_attr(mk_name('self'), rec4.name), mk_name(rec4.name)))
    add_group(fn, 'body:', stmts)
    body.append(fn)
    if has_set == 1 and has_repr == 0:
        body.append(dc0_repr_node(class_name(st), recs, st.line))

def dc0_prepare(m: Node) -> None:
    dc0_collect_imports(m)
    if len(DC0_FROM_ASDICT) == 0 and len(DC0_MOD_ALIASES) == 0 and dc0_module_needs(m) == 0:
        return
    asdict_ok: int = 1
    if len(DC0_FROM_ASDICT) > 0 and dc0_shadowed(m, 'asdict') == 1:
        asdict_ok = 0
    field_ok: int = 1
    if dc0_shadowed(m, 'field') == 1:
        field_ok = 0
    if asdict_ok == 1 and (len(DC0_FROM_ASDICT) > 0 or len(DC0_MOD_ALIASES) > 0):
        dc0_rewrite_calls(m)
    for st in m.kids:
        if st.kind == 'CLASSDEF':
            dc0_expand_class(st, field_ok)
    used: list[str] = []
    dc0_scan_names(m, used)
    out: list[Node] = []
    for st in m.kids:
        if st.kind != 'LEAF':
            out.append(st)
            continue
        h: str = st.head
        if h == 'ImportFrom(dataclasses)':
            nl: list[str] = []
            changed: int = 0
            for lb in st.labels:
                if lb == 'asdict' and dc0_has_str(used, 'asdict') == 0:
                    changed = 1
                    continue
                if lb == 'field' and dc0_has_str(used, 'field') == 0:
                    changed = 1
                    continue
                nl.append(lb)
            if changed == 1:
                if len(nl) == 0:
                    continue
                st.labels = nl
                st.imp_names = nl
            out.append(st)
            continue
        if h == 'Import dataclasses' or h.startswith('Import dataclasses as '):
            al: str = 'dataclasses'
            if len(st.imp_names) > 0:
                al = st.imp_names[0]
            if dc0_attr_base_used(m, al) == 0:
                continue
            out.append(st)
            continue
        out.append(st)
    m.kids = out
class Desugarer:
    lambda_id: int
    gen_id: int
    map_arg_id: int
    defs: dict[str, Node]
    pending: list[Node]
    fn_stack: list[Node]
    class_fields: list[dict[str, Node]]
    allow_map: bool
    allow_filter: bool
    allow_range: bool
    allow_slice: bool
    known: dict[str, int]
    lower_wrappers: bool

    def __init__(self) -> None:
        self.lambda_id = 0
        self.gen_id = 0
        self.map_arg_id = 0
        self.defs = {}
        self.pending = []
        self.fn_stack = []
        self.class_fields = []
        self.allow_map = True
        self.allow_filter = True
        self.allow_range = True
        self.allow_slice = True
        self.known = {}
        self.lower_wrappers = False
        names: list[str] = [
            'staticmethod', 'classmethod', 'property', 'setter',
            'getter', 'deleter', 'dataclass', 'abstractmethod',
            'override', 'final', 'global_enum', 'global_str',
            'member', 'unique', 'wraps', 'lru_cache',
            'cache', 'contextmanager', 'cached_property',
            'total_ordering', 'no_type_check', 'flag', 'nonmember',
            'overload', 'runtime_checkable', 'singledispatch',
            'singledispatchmethod', 'dataclass_transform', 'deprecated',
            'type_check_only', 'sealed', 'coroutine', 'enum',
        ]
        for nm in names:
            self.known[nm] = 1

    def plain_decorators(self, kids: list[Node]) -> bool:
        # The public AST expands only unrecognized bare-name decorators.
        for d in kids:
            if node_class(d) != 'Name' or name_of(d) == '' or name_of(d) in self.known:
                return False
        return True
