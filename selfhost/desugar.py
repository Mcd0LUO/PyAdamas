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
            m: Node = empty_node()
            m.kind = 'ANN'
            out.append(m)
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

