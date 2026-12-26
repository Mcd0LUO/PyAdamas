# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：desugar_dataclass.py —— dataclass 展开与脱糖收尾。
# 顺序契约：desugar.py → desugar_class.py → desugar_dataclass.py
# ── R43-SPLIT-HEADER 结束 ──

# ─────────────────────────────────────────────────────────────────────────
# dataclass 编译期展开：与 stage0 cpp-final:src/typecheck/dataclass.cpp 对齐，
# 在 dump 前把 @dataclass 的单类合成 __init__/__repr__/__eq__ 注入类体，
# 并把 field(default=...)/field(default_factory=...) 的类体初值按 stage0
# 口径改写（default 克隆字面量、factory 删掉初值改到 __init__ 分支）。
# ─────────────────────────────────────────────────────────────────────────

class DcFieldRec:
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

def dc_clone(n: Node) -> Node:
    m: Node = Node()
    m.kind = n.kind
    m.head = n.head
    m.params = n.params
    m.labels = []
    for lab in n.labels:
        m.labels.append(lab)
    m.kids = []
    for kid in n.kids:
        m.kids.append(dc_clone(kid))
    m.groups = []
    for g in n.groups:
        ng: Group = Group()
        ng.label = g.label
        ng.kids = []
        for kk in g.kids:
            ng.kids.append(dc_clone(kk))
        m.groups.append(ng)
    m.args_info = n.args_info
    m.defaults = []
    for d in n.defaults:
        m.defaults.append(dc_clone(d))
    m.kw_defaults = []
    for d2 in n.kw_defaults:
        m.kw_defaults.append(dc_clone(d2))
    m.line = n.line
    m.ftext = n.ftext
    return m

def dc_attr(base: Node, name: str) -> Node:
    return mk_bin('Attribute(.' + name + ')', [base])

def dc_compare(left: Node, op: str, right: Node) -> Node:
    n: Node = mk_group_node('CMP', 'Compare')
    n.kids = [left, right]
    n.labels = [op]
    return n

def dc_boolop(kids: list[Node]) -> Node:
    return mk_bin('BoolOp(and)', kids)

def dc_str_const(s: str) -> Node:
    return leaf('Constant(' + quote_str(s) + ')')

def dc_ifstmt(cond: Node, body: list[Node], orelse: list[Node]) -> Node:
    n: Node = mk_group_node('IF', 'If')
    n.groups.append(mk_group('branch(test):', [cond]))
    n.groups.append(mk_group('body:', body))
    if orelse:
        n.groups.append(mk_group('orelse:', orelse))
    return n

def dc_return(value: Node) -> Node:
    n: Node = mk_group_node('BIN', 'Return')
    n.kids = [value]
    return n

def dc_args_info(params: str) -> list[ArgRec]:
    # 修复：合成 FUNCDEF 必须带完整形参结构（stage0 parser 的 ArgRec 面），
    # 否则 lower 的方法 ABI 绑定（abi_param_names 读 args_info）会误判「无 self」。
    out: list[ArgRec] = []
    i: int = 0
    toks: list[str] = params.split()
    while i < len(toks):
        t: str = toks[i]
        i += 1
        if t in ('/', '*'):
            continue
        kind: str = 'arg'
        nm: str = t
        while len(nm) > 0 and nm.find(':') >= 0:
            nm = nm[:nm.find(':')]
        if nm[0:2] == '**':
            kind = 'kwarg'
            nm = nm[2:]
        elif nm[0:1] == '*':
            kind = 'vararg'
            nm = nm[1:]
        if len(nm) == 0:
            continue
        a: ArgRec = ArgRec()
        a.name = nm
        a.kind = kind
        out.append(a)
    return out


def dc_funcdef(name: str, params: str, ret: Node, body: list[Node], defaults: list[Node], anns: list[Node]) -> Node:
    n: Node = mk_group_node('FUNCDEF', 'FunctionDef(' + name + ')')
    n.params = params
    n.args_info = dc_args_info(params)
    n.pannot = anns
    n.defaults = defaults
    n.groups.append(mk_group('returns:', [ret]))
    n.groups.append(mk_group('body:', body))
    return n

def dc_annassign(target: Node, ann: Node, val: Node, has_val: int) -> Node:
    n: Node = mk_labeled('AnnAssign')
    n.groups.append(mk_group('target:', [target]))
    n.groups.append(mk_group('annotation:', [ann]))
    if has_val == 1:
        n.groups.append(mk_group('value:', [val]))
    return n

def dc_callee_name(v: Node) -> str:
    if v.kind != 'CALL':
        return ''
    for g in v.groups:
        if g.label == 'func:' and len(g.kids) > 0:
            f: Node = g.kids[0]
            if f.kind == 'LEAF':
                return desugar_name_of(f)
            if f.kind == 'BIN' and attr_of(f) == 'field':
                return 'field'
    return ''

def dc_kw_value(v: Node, key: str) -> Node:
    for g in v.groups:
        if not g.label.startswith('keyword '):
            continue
        kn: str = g.label[8:len(g.label) - 1]
        if kn == key and len(g.kids) > 0:
            return g.kids[0]
    return Node()

def dc_is_dataclass_decorator(dec: Node) -> int:
    head: Node = dec
    if dec.kind == 'CALL':
        for g in dec.groups:
            if g.label == 'func:' and len(g.kids) > 0:
                head = g.kids[0]
    if head.kind == 'LEAF':
        if desugar_name_of(head) == 'dataclass':
            return 1
        return 0
    if head.kind == 'BIN':
        if attr_of(head) == 'dataclass':
            return 1
    return 0

def dc_factory_value(factory: str) -> Node:
    if factory == 'list':
        return mk_seq('List', [])
    if factory == 'dict':
        return mk_labeled('Dict')
    if factory == 'set':
        return mk_call(mk_name('set'), [])
    if factory == 'str':
        return dc_str_const('')
    if factory == 'bytes':
        return leaf('Constant(b' + quote_bytes('') + ')')
    return mk_call(mk_name(factory), [])

def dc_clear_value(stmt: Node) -> None:
    out: list[Group] = []
    for g in stmt.groups:
        if g.label == 'value:':
            continue
        out.append(g)
    stmt.groups = out

def dc_set_value(stmt: Node, val: Node) -> None:
    i: int = group_index(stmt, 'value:')
    if i < 0:
        stmt.groups.append(mk_group('value:', [val]))
        return
    stmt.groups[i].kids = [val]

def expand_dc_class(st: Node, cur_fn: str) -> None:
    is_dc: bool = False
    for dec in st.decorators:
        if dc_is_dataclass_decorator(dec) == 1:
            is_dc = True
    if not is_dc:
        return
    cname: str = class_name(st)
    body: list[Node] = body_kids(st)
    fields: list[DcFieldRec] = []
    has_init: bool = False
    has_repr: bool = False
    has_eq: bool = False
    for bst in body:
        if bst.kind == 'FUNCDEF':
            fnm: str = func_name(bst)
            if fnm == '__init__':
                has_init = True
            elif fnm == '__repr__':
                has_repr = True
            elif fnm == '__eq__':
                has_eq = True
            continue
        if bst.kind != 'LABELED' or bst.head != 'AnnAssign':
            continue
        tgt: Node = first_kid(bst, 'target:')
        if tgt.kind != 'LEAF' or not tgt.head.startswith('Name('):
            continue
        rec: DcFieldRec = DcFieldRec()
        rec.name = desugar_name_of(tgt)
        rec.stmt = bst
        rec.ann = first_kid(bst, 'annotation:')
        rec.val = first_kid(bst, 'value:')
        if desugar_has_group(bst, 'value:'):
            rec.has_val = 1
        fields.append(rec)
    # field() 描述符：default 克隆字面量到类体初值；factory 清初值改 __init__。
    for rec in fields:
        if rec.has_val == 0:
            continue
        v: Node = rec.val
        if dc_callee_name(v) != 'field':
            continue
        dv: Node = dc_kw_value(v, 'default')
        fv: Node = dc_kw_value(v, 'default_factory')
        if not is_empty(fv):
            rec.kind = 'factory'
            rec.factory = desugar_name_of(fv)
            rec.has_val = 0
            dc_clear_value(rec.stmt)
        elif not is_empty(dv):
            rec.kind = 'lit'
            cp: Node = dc_clone(dv)
            rec.val = cp
            dc_set_value(rec.stmt, dc_clone(dv))
    # __init__
    if not has_init:
        params: str = ' self'
        dflts: list[Node] = []
        anns: list[Node] = [Node()]
        for rec in fields:
            params += ' ' + rec.name + ':<annot>'
            anns.append(dc_clone(rec.ann))
            if rec.kind == 'factory':
                dflts.append(leaf('Constant(None)'))
            elif rec.has_val == 1:
                dflts.append(dc_clone(rec.val))
        stmts: list[Node] = []
        for rec2 in fields:
            if rec2.kind == 'factory':
                cond: Node = dc_compare(mk_name(rec2.name), 'is', leaf('Constant(None)'))
                as1: Node = mk_assign(dc_attr(mk_name('self'), rec2.name), dc_factory_value(rec2.factory))
                as2: Node = mk_assign(dc_attr(mk_name('self'), rec2.name), mk_name(rec2.name))
                stmts.append(dc_ifstmt(cond, [as1], [as2]))
            else:
                stmts.append(mk_assign(dc_attr(mk_name('self'), rec2.name), mk_name(rec2.name)))
        if not stmts:
            stmts.append(leaf('Pass'))
        body.append(dc_funcdef('__init__', params, mk_name('None'), stmts, dflts, anns))
    # __repr__
    if not has_repr:
        qual: str = cname
        if cur_fn != '':
            qual = cur_fn + '.<locals>.' + cname
        acc: Node = dc_str_const(qual + '(')
        first: bool = True
        for rec3 in fields:
            if not first:
                acc = mk_bin('BinOp(+)', [acc, dc_str_const(', ')])
            first = False
            acc = mk_bin('BinOp(+)', [acc, dc_str_const(rec3.name + '=')])
            rc: Node = mk_call(mk_name('repr'), [dc_attr(mk_name('self'), rec3.name)])
            acc = mk_bin('BinOp(+)', [acc, rc])
        acc = mk_bin('BinOp(+)', [acc, dc_str_const(')')])
        body.append(dc_funcdef('__repr__', ' self', mk_name('str'), [dc_return(acc)], [], []))
    # __eq__
    if not has_eq:
        guard: Node = mk_call(mk_name('isinstance'), [mk_name('other'), mk_name(cname)])
        bind: Node = dc_annassign(mk_name('__pa_dc_o'), mk_name(cname), mk_name('other'), 1)
        cond_ret: Node = Node()
        if not fields:
            cond_ret = dc_return(leaf('Constant(True)'))
        else:
            cmps: list[Node] = []
            for rec4 in fields:
                cmps.append(dc_compare(dc_attr(mk_name('self'), rec4.name), '==', dc_attr(mk_name('__pa_dc_o'), rec4.name)))
            cond_ret = dc_return(dc_boolop(cmps))
        iff: Node = dc_ifstmt(guard, [bind, cond_ret], [dc_return(leaf('Constant(False)'))])
        body.append(dc_funcdef('__eq__', ' self other', mk_name('bool'), [iff], [], []))

def expand_dc_list(stmts: list[Node], cur_fn: str) -> None:
    for st in stmts:
        expand_dc_stmt(st, cur_fn)

def expand_dc_stmt(st: Node, cur_fn: str) -> None:
    if st.kind == 'CLASSDEF':
        expand_dc_class(st, cur_fn)
        return
    if st.kind == 'FUNCDEF':
        nm: str = func_name(st)
        for g in st.groups:
            if g.label == 'body:':
                expand_dc_list(g.kids, nm)
        return
    for g2 in st.groups:
        expand_dc_list(g2.kids, cur_fn)

def desugar_module(m: Node, dc: int = 1, srcpath: str = "") -> None:
    # dc=1：完整脱糖（AST 对拍口径，含 dataclass 展开，与 stage0 dump 前一致）。
    # dc=0：canonical lower 口径 —— dataclass 由 lower 的类语义直接消费，
    # 合成 __init__/__repr__/__eq__ 的 FUNCDEF 不是 lower 的输入形态（集成）。
    d: Desugarer = Desugarer()
    d.lower_wrappers = dc == 0
    d.srcpath = srcpath
    d.run(m)
    if dc == 1:
        expand_dc_list(m.kids, '')
        return
    # dc=0 只补 lower 不建模的 dataclass 可行子集（factory/asdict/常量默认值）。
    dc0_prepare(m)
