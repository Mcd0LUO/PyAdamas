# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# AST desugaring pass (in-place rewrite of bare Node/Group AST from parser.py):
#
# - lambda -> synthetic nested function __pyadamas$lambda_N + Name reference
# - genexp -> synthetic generator function __pyadamas$gen_N + call (range fast path)
# - list/set/dict comprehensions with lambdas -> constructor + genexp
# - map/filter -> list comprehension; subscript slice(...) -> Slice; drop None bounds
# - class-body `f = lambda self, ...` -> method definition
# - unknown simple-name decorators -> `f = deco(f)` (bottom-up)
# - @global_enum members lifted to module-level aliases
# - `x: big = <const int expr>` folded to Constant(big ...)
# - lambda parameter annotations inferred from Callable/return/class-field annotations
#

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
    if args:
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
    dst.ftext = src.ftext
    dst.lambda_mode = src.lambda_mode

def desugar_name_of(n: Node) -> str:
    h: str = n.head
    if h.startswith('Name('):
        return h[5:len(h) - 1]
    return ''

def attr_of(n: Node) -> str:
    h: str = n.head
    if h.startswith('Attribute(.') and h.endswith(')'):
        return h[11:len(h) - 1]
    return ''

def node_head_argument(n: Node) -> str:
    h: str = n.head
    a: int = h.find('(')
    b: int = h.find(')')
    if a >= 0 and b > a:
        return h[a + 1:b]
    return ''

def op_of(n: Node) -> str:
    return node_head_argument(n)

def group_index(n: Node, label: str) -> int:
    for index, group in enumerate(n.groups):
        if group.label == label:
            return index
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

def desugar_has_group(n: Node, label: str) -> bool:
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
    return node_head_argument(n)

def class_name(n: Node) -> str:
    return node_head_argument(n)

def is_none_const(n: Node) -> bool:
    return n.kind == 'LEAF' and n.head == 'Constant(None)'

def clone_ok(n: Node) -> bool:
    return node_class(n) in ('Name', 'Attribute', 'Subscript', 'List', 'Tuple', 'Constant')

def callable_param_clones(ann: Node) -> list[Node]:
    out: list[Node] = []
    if node_class(ann) != 'Subscript':
        return out
    if len(ann.kids) != 2:
        return out
    base: Node = ann.kids[0]
    if node_class(base) != 'Name':
        return out
    bn: str = desugar_name_of(base)
    if bn not in ('Callable', 'callable'):
        return out
    tup: Node = ann.kids[1]
    if node_class(tup) != 'Tuple' or len(tup.kids) != 2:
        return out
    pl: Node = tup.kids[0]
    if node_class(pl) != 'List':
        return out
    for x in pl.kids:
        if clone_ok(x):
            # Keep actual Callable parameter types as read-only annotations without empty ANN placeholders.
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
    b: str = desugar_name_of(base)
    seq: bool = False
    if b in ('list', 'List', 'set', 'Set'):
        seq = True
    if b in ('frozenset', 'FrozenSet', 'tuple', 'Tuple'):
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
    neg: bool = False
    if len(s) > 0 and (s[0] == '-' or s[0] == '+'):
        neg = s[0] == '-'
        s = s[1:len(s)]
    v: big = 0
    for c in s:
        v = v * 10 + (ord(c) - 48)
    if neg:
        return 0 - v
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

class FoldVal:
    st: int
    val: big
    dec: str
    fval: float
    def __init__(self) -> None:
        self.st = 0
        self.val = 0
        self.dec = ''
        self.fval = 0.0

    def exact(self) -> big:
        if self.st == 2:
            return dec_to_big(self.dec)
        return self.val

def fit_result(v: big) -> FoldVal:
    rv: FoldVal = FoldVal()
    if v > I128_MAX or v < I128_MIN:
        rv.st = 2
        rv.dec = str(v)
        return rv
    rv.st = 1
    rv.val = v
    return rv

def fold_int_const(e: Node) -> FoldVal:
    res: FoldVal = FoldVal()
    c: str = node_class(e)
    if c == 'Constant':
        h: str = e.head
        body: str = h[9:len(h) - 1]
        if body.startswith('big '):
            body = body[4:len(body)]
        if body.endswith('u64'):
            body = body[:len(body) - 3]
        i: int = 0
        while i < len(e.labels):
            if e.labels[i] == 'float':
                return res
            i = i + 1
        neg: bool = False
        if len(body) > 0 and body[0] == '-':
            neg = True
            body = body[1:len(body)]
        if len(body) == 0:
            return res
        for ch in body:
            if ch < '0' or ch > '9':
                return res
        v: big = dec_to_big(body)
        if neg:
            v = 0 - v
        return fit_result(v)
    if c == 'UnaryOp':
        op: str = op_of(e)
        sub: FoldVal = fold_int_const(e.kids[0])
        if sub.st == 0:
            return res
        v: big = sub.exact()
        if op == '-':
            return fit_result(0 - v)
        if op == '+':
            return fit_result(v)
        if op == '~':
            return fit_result((0 - v) - 1)
        return res
    if c != 'BinOp':
        return res
    op2: str = op_of(e)
    lv: FoldVal = fold_int_const(e.kids[0])
    rv: FoldVal = fold_int_const(e.kids[1])
    if lv.st == 0 or rv.st == 0:
        return res
    v1: big = lv.exact()
    v2: big = rv.exact()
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
        return fit_result(big_pow(v1, v2))
    if op2 == '<<':
        if v2 < 0 or v2 > 4096:
            return res
        return fit_result(v1 * big_pow2(v2))
    if op2 == '>>':
        if v2 < 0:
            return res
        if v2 > 4096:
            if v1 < 0:
                return fit_result(0 - 1)
            return fit_result(0)
        p2: big = big_pow2(v2)
        return fit_result(v1 // p2)
    if op2 == '&':
        return fit_result(v1 & v2)
    if op2 == '|':
        return fit_result(v1 | v2)
    if op2 == '^':
        return fit_result(v1 ^ v2)
    return res
def fold_as_float(e: Node) -> FoldVal:
    res: FoldVal = FoldVal()
    iv: FoldVal = fold_int_const(e)
    if iv.st == 1:
        res.st = 3
        res.fval = float(iv.val)
        return res
    c: str = node_class(e)
    if c == 'Constant':
        is_f: bool = False
        i: int = 0
        while i < len(e.labels):
            if e.labels[i] == 'float':
                is_f = True
            i = i + 1
        if not is_f or e.ftext == '':
            return res
        res.st = 3
        res.fval = float(e.ftext)
        return res
    if c == 'UnaryOp':
        sub: FoldVal = fold_as_float(e.kids[0])
        if sub.st != 3:
            return res
        op: str = op_of(e)
        if op == '-':
            res.st = 3
            res.fval = 0.0 - sub.fval
            return res
        if op == '+':
            res.st = 3
            res.fval = sub.fval
            return res
        return res
    if c != 'BinOp':
        return res
    lv: FoldVal = fold_as_float(e.kids[0])
    if lv.st != 3:
        return res
    rv: FoldVal = fold_as_float(e.kids[1])
    if rv.st != 3:
        return res
    op2: str = op_of(e)
    a: float = lv.fval
    b: float = rv.fval
    if op2 == '+':
        res.st = 3
        res.fval = a + b
    elif op2 == '-':
        res.st = 3
        res.fval = a - b
    elif op2 == '*':
        res.st = 3
        res.fval = a * b
    elif op2 == '/':
        if b == 0.0:
            return FoldVal()
        res.st = 3
        res.fval = a / b
    elif op2 == '//':
        if b == 0.0:
            return FoldVal()
        res.st = 3
        res.fval = a // b
    elif op2 == '%':
        if b == 0.0:
            return FoldVal()
        res.st = 3
        res.fval = a % b
    else:
        return FoldVal()
    if res.fval != res.fval or res.fval - res.fval != 0.0:
        return FoldVal()
    return res

def first_kid(n: Node, label: str) -> Node:
    ks: list[Node] = group_kids(n, label)
    if not ks:
        return empty_node()
    return ks[0]

def generators_of(e: Node) -> list[Node]:
    c: str = node_class(e)
    if c == 'ListComp':
        return e.kids
    if c in ('SetComp', 'GeneratorExp'):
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
    if c == 'GeneratorExp':
        return True
    if c in ('Constant', 'Name'):
        return False
    if c in ('ListComp', 'SetComp', 'DictComp'):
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
    for f in node_roles(c):
        if f.role == 'nested' or f.role == 'name' or f.role == 'import' or f.role == 'pattern' or f.role == 'type' or f.role == 'body' or f.role == 'class_body' or f.role == 'except':
            continue
        if field_has_lambda(e, f):
            return True
    return False

def target_names(e: Node, out: dict[str, int]) -> None:
    c: str = node_class(e)
    if c == 'Name':
        out[desugar_name_of(e)] = 1
        return
    if c in ('Tuple', 'List'):
        for x in e.kids:
            target_names(x, out)
        return
    if c == 'Starred':
        if len(e.kids) > 0:
            target_names(e.kids[0], out)
        return

def target_binds(e: Node, n: str) -> bool:
    out: dict[str, int] = {}
    target_names(e, out)
    return n in out

def args_bind(args_info: list[ArgRec], n: str) -> bool:
    for a in args_info:
        if a.name == n:
            return True
    return False

# Shared node field-role table for desugar traversal and binding scans.
# Roles separate unconditional expressions, branch conditions, lazy failure
# messages, handler expressions, statement bodies and nested scopes so a new
# AST field is declared once instead of in each walker.
class FieldRole:
    kind: str
    label: str
    prefix: int
    role: str
    start: int
    stop: int
    in_class: int
    def __init__(self, kind: str, label: str, prefix: int, role: str, start: int, in_class: int) -> None:
        self.kind = kind
        self.label = label
        self.prefix = prefix
        self.role = role
        self.stop = -1
        self.start = start
        self.in_class = in_class

def fr_kids(role: str, start: int, in_class: int) -> FieldRole:
    return FieldRole('kids', '', 0, role, start, in_class)

def fr_first(role: str, count: int) -> FieldRole:
    f: FieldRole = fr_kids(role, 0, 1)
    f.stop = count
    return f

def role_end(n: Node, f: FieldRole) -> int:
    if f.stop >= 0 and f.stop < len(n.kids):
        return f.stop
    return len(n.kids)

def fr_group(label: str, role: str, in_class: int) -> FieldRole:
    return FieldRole('group', label, 0, role, 0, in_class)

def fr_prefix(prefix: str, role: str, in_class: int) -> FieldRole:
    return FieldRole('group', prefix, 1, role, 0, in_class)

def fr_all_groups(role: str, in_class: int) -> FieldRole:
    return FieldRole('groups', '', 0, role, 0, in_class)

def fr_field(kind: str, role: str, in_class: int) -> FieldRole:
    return FieldRole(kind, '', 0, role, 0, in_class)

EMPTY_ROLES: list[FieldRole] = []

NODE_ROLES: dict[str, list[FieldRole]] = {
    'Constant': EMPTY_ROLES,
    'Name': EMPTY_ROLES,
    'Go': [fr_kids('expr', 0, 1)],
    'FormattedValue': [fr_all_groups('expr', 1)],
    'JoinedStr': [fr_kids('expr', 0, 1)],
    'List': [fr_kids('expr', 0, 1)],
    'Tuple': [fr_kids('expr', 0, 1)],
    'Set': [fr_kids('expr', 0, 1)],
    'Dict': [fr_group('key:', 'expr', 1), fr_group('value:', 'expr', 1)],
    'BinOp': [fr_kids('expr', 0, 1)],
    'UnaryOp': [fr_kids('expr', 0, 1)],
    'BoolOp': [fr_first('expr', 1), fr_kids('branch', 1, 1)],
    'Compare': [fr_first('expr', 2), fr_kids('branch', 2, 1)],
    'Call': [fr_group('func:', 'func', 1), fr_group('args:', 'args', 1), fr_prefix('keyword', 'keyword', 1)],
    'Slice': [fr_all_groups('expr', 1)],
    'Subscript': [fr_kids('expr', 0, 1)],
    'Attribute': [fr_kids('expr', 0, 1)],
    'Comprehension': [fr_all_groups('expr', 1)],
    'ListComp': [fr_group('elt:', 'expr', 1), fr_kids('expr', 0, 1)],
    'SetComp': [fr_kids('expr', 0, 1)],
    'GeneratorExp': [fr_kids('expr', 0, 1)],
    'DictComp': [fr_group('key:', 'expr', 1), fr_group('value:', 'expr', 1), fr_kids('expr', 0, 1)],
    'IfExp': [fr_group('test:', 'expr', 1), fr_group('body:', 'branch', 1), fr_group('orelse:', 'branch', 1)],
    'Starred': [fr_kids('expr', 0, 1)],
    'Await': [fr_kids('expr', 0, 1)],
    'YieldFrom': [fr_kids('expr', 0, 1)],
    'Yield': [fr_kids('expr', 0, 1)],
    'NamedExpr': [fr_first('target', 1), fr_kids('expr', 1, 1)],
    'Lambda': [fr_kids('nested', 0, 1), fr_field('defaults', 'default', 1), fr_field('kw_defaults', 'default', 1)],
    'ExprStmt': [fr_kids('expr', 0, 0)],
    'Assign': [fr_group('target:', 'target', 0), fr_group('value:', 'expr', 0)],
    'AugAssign': [fr_group('target:', 'target', 0), fr_group('value:', 'expr', 0)],
    'AnnAssign': [fr_group('target:', 'target', 0), fr_group('annotation:', 'type', 0), fr_group('value:', 'expr', 0)],
    'Return': [fr_kids('expr', 0, 1)],
    'If': [fr_group('branch(test):', 'branch', 0), fr_group('body:', 'body', 1), fr_group('orelse:', 'body', 1)],
    'While': [fr_group('cond:', 'branch', 0), fr_group('body:', 'body', 1), fr_group('orelse:', 'body', 1)],
    'For': [fr_group('target:', 'target', 0), fr_group('iter:', 'expr', 0), fr_group('body:', 'body', 1), fr_group('orelse:', 'body', 1)],
    'FunctionDef': [fr_field('func_name', 'name', 1), fr_group('decorator:', 'decorator', 0),
                    fr_field('defaults', 'default', 0), fr_field('kw_defaults', 'default', 0),
                    fr_group('returns:', 'expr', 0), fr_field('args_ann', 'type', 0),
                    fr_group('body:', 'nested', 1)],
    'ClassDef': [fr_field('class_name', 'name', 1), fr_kids('base', 0, 1),
                 fr_field('dec_exprs', 'decorator', 1), fr_field('kw_defaults', 'base', 1),
                 fr_group('body:', 'class_body', 1)],
    'Try': [fr_group('body:', 'body', 1), fr_prefix('except ', 'except', 1),
            fr_group('finally:', 'body', 1), fr_field('elsebody', 'body', 1),
            fr_field('exc_types', 'handler', 1)],
    'With': [fr_kids('expr', 0, 1), fr_group('', 'body', 1), fr_field('labels', 'name', 1)],
    'Raise': [fr_kids('expr', 0, 1)],
    'Assert': [fr_kids('expr', 0, 1), fr_group('msg:', 'lazy', 1)],
    'Delete': [fr_kids('target', 0, 1)],
    'Match': [fr_first('expr', 1), fr_kids('branch', 1, 1),
              fr_field('patterns', 'pattern', 1), fr_all_groups('body', 1)],
    'Import': [fr_field('imp_names', 'import', 1)],
    'ImportFrom': [fr_field('imp_names', 'import', 1)],
    'CImport': [fr_field('imp_names', 'import', 1)],
    'Global': [fr_field('imp_names', 'import', 1)],
    'Nonlocal': [fr_field('imp_names', 'import', 1)],
}

def node_roles(c: str) -> list[FieldRole]:
    if c in NODE_ROLES:
        return NODE_ROLES[c]
    return EMPTY_ROLES

def role_matches(f: FieldRole, label: str) -> bool:
    if f.prefix == 1:
        return label.startswith(f.label)
    return label == f.label

def group_role(c: str, label: str) -> str:
    for f in node_roles(c):
        if f.kind == 'group' or f.kind == 'groups':
            if f.kind == 'groups' or role_matches(f, label):
                return f.role
    return ''

def role_nodes(n: Node, f: FieldRole) -> list[Node]:
    # Borrow complete fields; only split ranges and repeated groups need a list.
    if f.kind == 'kids':
        if f.start == 0 and f.stop < 0:
            return n.kids
        return n.kids[f.start:role_end(n, f)]
    if f.kind == 'defaults':
        return n.defaults
    if f.kind == 'kw_defaults':
        return n.kw_defaults
    if f.kind == 'dec_exprs':
        return n.dec_exprs
    if f.kind == 'elsebody':
        return n.elsebody
    if f.kind == 'exc_types':
        return n.exc_types
    out: list[Node] = []
    if f.kind == 'args_ann':
        for a in n.args_info:
            out.append(a.ann)
    elif f.kind == 'group' or f.kind == 'groups':
        for g in n.groups:
            if f.kind == 'groups' or role_matches(f, g.label):
                for k in g.kids:
                    out.append(k)
    return out

def role_group_kids(n: Node, c: str, role: str) -> list[Node]:
    for f in node_roles(c):
        if f.role == role and f.kind == 'group':
            return role_nodes(n, f)
    return []

def field_has_lambda(n: Node, f: FieldRole) -> bool:
    for k in role_nodes(n, f):
        if has_lambda(k):
            return True
    return False

def collect_role_binds(n: Node, f: FieldRole, out: dict[str, int]) -> None:
    role: str = f.role
    if role == 'name':
        if f.kind == 'func_name':
            out[func_name(n)] = 1
        elif f.kind == 'class_name':
            out[class_name(n)] = 1
        elif f.kind == 'labels':
            for nm in n.labels:
                out[nm] = 1
        return
    if role == 'import':
        for x in n.imp_names:
            out[x] = 1
        return
    if role == 'pattern':
        for p in n.patterns:
            pattern_binds(p, out)
        return
    if role == 'nested' or role == 'class_body':
        return
    if role == 'body' or role == 'except':
        if f.kind == 'group':
            for g in n.groups:
                if role_matches(f, g.label):
                    if role == 'except':
                        hname: str = g.label[7:]
                        if hname.endswith(':'):
                            hname = hname[:len(hname) - 1]
                        if hname != '':
                            out[hname] = 1
                    collect_stmts_binds(g.kids, out)
        elif f.kind == 'groups':
            for g in n.groups:
                collect_stmts_binds(g.kids, out)
        elif f.kind == 'elsebody':
            collect_stmts_binds(n.elsebody, out)
        return
    for k in role_nodes(n, f):
        if role == 'target':
            target_names(k, out)
        else:
            collect_expr_binds(k, out)

def collect_expr_binds(e: Node, out: dict[str, int]) -> None:
    if len(e.kids) == 0 and len(e.groups) == 0:
        return
    c: str = node_class(e)
    roles: list[FieldRole] = node_roles(c)
    if len(roles) == 0:
        for x in e.kids:
            collect_expr_binds(x, out)
        for g in e.groups:
            for x in g.kids:
                collect_expr_binds(x, out)
        return
    for f in roles:
        collect_role_binds(e, f, out)

def expr_binds(e: Node, n: str) -> bool:
    out: dict[str, int] = {}
    collect_expr_binds(e, out)
    return n in out

def pattern_binds(p: str, out: dict[str, int]) -> None:
    # Match captures are stored as raw pattern token text; record every identifier conservatively.
    word: str = ''
    for ch in p:
        if (ch >= 'a' and ch <= 'z') or (ch >= 'A' and ch <= 'Z') or (ch >= '0' and ch <= '9') or ch == '_':
            word += ch
        else:
            if len(word) > 0:
                out[word] = 1
                word = ''
    if len(word) > 0:
        out[word] = 1

def collect_stmt_binds(s: Node, out: dict[str, int]) -> None:
    c: str = node_class(s)
    roles: list[FieldRole] = node_roles(c)
    if len(roles) == 0:
        for k in s.kids:
            collect_expr_binds(k, out)
        return
    for f in roles:
        collect_role_binds(s, f, out)

def collect_stmts_binds(body: list[Node], out: dict[str, int]) -> None:
    for s in body:
        collect_stmt_binds(s, out)

def body_binds(body: list[Node], n: str) -> bool:
    out: dict[str, int] = {}
    collect_stmts_binds(body, out)
    return n in out

def collect_scope_binds(body: list[Node], args_info: list[ArgRec], out: dict[str, int]) -> None:
    for a in args_info:
        out[a.name] = 1
    collect_stmts_binds(body, out)

def scope_binds(body: list[Node], args_info: list[ArgRec], n: str) -> bool:
    out: dict[str, int] = {}
    collect_scope_binds(body, args_info, out)
    return n in out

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
