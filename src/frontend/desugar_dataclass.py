# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

# Compile-time @dataclass expansion: synthesize __init__/__repr__/__eq__ into the
# class body and rewrite field(default=...)/field(default_factory=...) initializers
# (cloning default literals and moving factories into __init__).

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
    m.lambda_mode = n.lambda_mode
    return m

def dc_attr(base: Node, name: str) -> Node:
    return mk_bin('Attribute(.' + name + ')', [base])

def dc_mk_call(func: Node, args: list[Node]) -> Node:
    n: Node = new_node('CALL', 'Call')
    add_group(n, 'func:', [func])
    if args:
        add_group(n, 'args:', args)
    return n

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
    # Synthetic FUNCDEF must carry full parameter metadata (args_info);
    # otherwise method ABI binding misidentifies it as missing self.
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

def dc_has_method(body: list[Node], name: str) -> int:
    for b in body:
        if b.kind == 'FUNCDEF' and head_args(b.head) == name:
            return 1
    return 0

def dc_callee_name(v: Node) -> str:
    if v.kind != 'CALL':
        return ''
    for g in v.groups:
        if g.label == 'func:' and len(g.kids) > 0:
            f: Node = g.kids[0]
            if f.kind == 'LEAF':
                nm: str = desugar_name_of(f)
                if dc0_has_str(DC0_FROM_FIELD, nm) == 1:
                    return 'field'
                return nm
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

def dc_field_call_ok(v: Node) -> int:
    # Only keyword-only default/default_factory field() forms are modeled;
    # compare/repr/hash/init/kw_only/metadata and positional args fail closed.
    for g in v.groups:
        if g.label == 'args:' and len(g.kids) > 0:
            return 0
        if g.label.startswith('keyword '):
            kn: str = g.label[8:len(g.label) - 1]
            if kn != 'default' and kn != 'default_factory':
                return 0
    return 1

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

def dc_bool_const_node(n: Node) -> int:
    if n.kind == 'LEAF':
        if n.head == 'Constant(True)' or n.head == 'Name(True)':
            return 1
        if n.head == 'Constant(False)' or n.head == 'Name(False)':
            return 0
    return -1

def expand_dc_class(st: Node, cur_fn: str) -> None:
    is_dc: bool = False
    opt_init: int = 1
    opt_repr: int = 1
    opt_eq: int = 1
    for dec in st.decorators:
        if dc_is_dataclass_decorator(dec) == 1:
            is_dc = True
            if dec.kind == 'CALL':
                for g in dec.groups:
                    if g.label == 'args:' and len(g.kids) > 0:
                        raise ValueError('dataclass positional options are not supported')
                    if g.label.startswith('keyword '):
                        kn: str = g.label[8:len(g.label) - 1]
                        if kn != 'init' and kn != 'repr' and kn != 'eq' and kn != 'frozen':
                            raise ValueError('dataclass option ' + kn + ' is not supported')
                        bv: int = -1
                        if len(g.kids) > 0:
                            bv = dc_bool_const_node(g.kids[0])
                        if bv < 0:
                            raise ValueError('dataclass option ' + kn + ' requires a bool constant')
                        if kn == 'init' and bv == 0:
                            opt_init = 0
                        elif kn == 'repr' and bv == 0:
                            opt_repr = 0
                        elif kn == 'eq' and bv == 0:
                            opt_eq = 0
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
    if opt_init == 0:
        has_init = True
    if opt_repr == 0:
        has_repr = True
    if opt_eq == 0:
        has_eq = True
    # field() descriptor: clone default into class initializer, or move factory into __init__.
    for rec in fields:
        if rec.has_val == 0:
            continue
        v: Node = rec.val
        if dc_callee_name(v) != 'field':
            continue
        if dc_field_call_ok(v) == 0:
            raise ValueError("dataclass field " + rec.name + " field() options are not supported")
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
        if dc_has_method(body, '__post_init__') == 1:
            stmts.append(mk_bin('ExprStmt', [dc_mk_call(dc_attr(mk_name('self'), '__post_init__'), [])]))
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
    # dc=1: full desugaring including dataclass expansion (AST dump mode).
    # dc=0: canonical lowering mode, where dataclass semantics are handled by lowering.
    d: Desugarer = Desugarer()
    d.lower_wrappers = dc == 0
    d.srcpath = srcpath
    d.run(m)
    if dc == 1:
        dc0_collect_imports(m)
        # Drop any from-imported field alias shadowed by a local definition/assignment.
        keep_field: list[str] = []
        fi_d: int = 0
        while fi_d < len(DC0_FROM_FIELD):
            fnm_d: str = DC0_FROM_FIELD[fi_d]
            if dc0_shadowed(m, fnm_d) == 0:
                keep_field.append(fnm_d)
            fi_d += 1
        DC0_FROM_FIELD.clear()
        for fnm_d2 in keep_field:
            DC0_FROM_FIELD.append(fnm_d2)
        expand_dc_list(m.kids, '')
        return
    # dc=0 adds only the dataclass subset not modeled directly by lowering (factory/asdict/const defaults).
    dc0_prepare(m)

# Canonical lowering (dc=0) @dataclass subset (lowering accepts bare @dataclass + literal defaults):
# - @dataclass(frozen=True) -> bare @dataclass (frozen is not statically enforced)
# - constant defaults (unary/binary/shift/pow) -> exact Constant literals
# - field(default=X) -> class initializer X; field() -> no initializer
# - field(default_factory=f) -> drop initializer and synthesize __init__ using a module sentinel
#   so explicit None is still treated as None
# - asdict(x)/dataclasses.asdict(x) -> vars(x), then drop unused dataclasses imports
DC0_MOD_ALIASES: list[str] = []
DC0_FROM_ASDICT: list[str] = []
DC0_FROM_FIELD: list[str] = []

class Dc0Field:
    # Local DcFieldRec record so this segment stays independent of desugar_class.py
    # (module export contract requires parameter types to be visible in this segment).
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
    for item in xs:
        if item == s:
            return 1
    return 0

def dc0_call(func: Node, args: list[Node]) -> Node:
    # Use kind=CALL for synthesized vars()/factory/sentinel calls; lowering allows
    # kind=LABELED only for genexp/builtin lowering forms.
    n: Node = new_node('CALL', 'Call')
    add_group(n, 'func:', [func])
    if args:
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
    DC0_MOD_ALIASES.clear()
    DC0_FROM_ASDICT.clear()
    DC0_FROM_FIELD.clear()

def dc0_import_aliases(head: str) -> None:
    # head = "Import dataclasses[ as alias][...]"; record only local dataclasses bindings.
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
                local: str = lb
                if i < len(st.imp_names) and st.imp_names[i] != '':
                    local = st.imp_names[i]
                if lb == 'asdict':
                    DC0_FROM_ASDICT.append(local)
                elif lb == 'field':
                    DC0_FROM_FIELD.append(local)
                i += 1
        elif h.startswith('Import '):
            dc0_import_aliases(h)

def dc0_scan_names(n: Node, out: list[str]) -> None:
    # Collect bare Name references (import labels/imp_names do not count).
    if n.kind == 'LEAF':
        # Only these two imports can be elided below. Do not build a
        # quadratic unique-name list for every identifier in the module.
        if n.head.startswith('Name('):
            nm0: str = desugar_name_of(n)
            if dc0_has_str(DC0_FROM_FIELD, nm0) == 1 or dc0_has_str(DC0_FROM_ASDICT, nm0) == 1:
                if dc0_has_str(out, nm0) == 0:
                    out.append(nm0)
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
        if b.kind == 'LEAF' and desugar_name_of(b) == alias:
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
    # Skip rewriting if the name is also bound by a non-import statement.
    body: list[Node] = []
    for st in m.kids:
        c: str = node_class(st)
        if c in ('Import', 'ImportFrom'):
            continue
        body.append(st)
    if body_binds(body, nm):
        return 1
    return 0

def dc0_attr_ok(f: Node) -> int:
    # Match bare asdict or <dataclasses_alias>.asdict.
    if f.kind == 'LEAF':
        return dc0_has_str(DC0_FROM_ASDICT, desugar_name_of(f))
    if f.kind == 'BIN' and attr_of(f) == 'asdict':
        b: Node = f.kids[0]
        if b.kind == 'LEAF' and dc0_has_str(DC0_MOD_ALIASES, desugar_name_of(b)) == 1:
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
    if h.kind == 'LEAF' and desugar_name_of(h) == 'dataclass':
        return h
    if h.kind == 'BIN' and attr_of(h) == 'dataclass':
        b: Node = h.kids[0]
        if b.kind == 'LEAF' and dc0_has_str(DC0_MOD_ALIASES, desugar_name_of(b)) == 1:
            return h
    return Node()

def dc0_dec_call_ok(d: Node) -> int:
    # Accept only zero positional args and the frozen keyword arg.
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
    rv: FoldVal = fold_int_const(v)
    if rv.st == 1:
        return leaf('Constant(' + str(rv.val) + ')')
    if rv.st == 2:
        return leaf('Constant(big ' + rv.dec + ')')
    fv: FoldVal = fold_as_float(v)
    if fv.st == 3:
        fn: Node = leaf('Constant(' + format(fv.fval, '.6g') + ')')
        fn.labels.append('float')
        fn.ftext = format(fv.fval, '.17e')
        return fn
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
            if b.kind == 'LABELED' and b.head == 'AnnAssign' and desugar_has_group(b, 'value:'):
                return 1
    return 0

def dc0_ann_base(ann: Node) -> str:
    if ann.kind == 'LEAF':
        return desugar_name_of(ann)
    if ann.kind == 'BIN' and ann.head[0:9] == 'Subscript':
        b: Node = ann.kids[0]
        if b.kind == 'LEAF':
            return desugar_name_of(b)
    return ''

def dc0_fstr(value: Node) -> Node:
    fv: Node = new_node('FMT', 'FormattedValue(conv=-1)')
    one_group(fv, 'value:', value)
    js: Node = new_node('SEQ', 'JoinedStr')
    js.kids = [fv]
    return js

def dc0_repr_node(cname: str, recs: list[Dc0Field], line: int) -> Node:
    # Lowering repr synthesis does not handle set/frozenset (only list/dict/bytes);
    # route sets through pa_repr_set since set str and repr are identical.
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
    first: bool = True
    for rec in recs:
        if not first:
            acc = mk_bin('BinOp(+)', [acc, dc_str_const(', ')])
        first = False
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
    has_init: bool = False
    has_repr: bool = False
    has_set: bool = False
    seen_def: bool = False
    for b in body:
        if b.kind == 'FUNCDEF':
            if func_name(b) == '__init__':
                has_init = True
            elif func_name(b) == '__repr__':
                has_repr = True
            continue
        if b.kind != 'LABELED' or b.head != 'AnnAssign':
            continue
        tgt: Node = first_kid(b, 'target:')
        if tgt.kind != 'LEAF' or not tgt.head.startswith('Name('):
            continue
        rec: Dc0Field = Dc0Field()
        rec.name = desugar_name_of(tgt)
        rec.stmt = b
        rec.ann = first_kid(b, 'annotation:')
        rec.val = first_kid(b, 'value:')
        ab0: str = dc0_ann_base(rec.ann)
        if ab0 == 'set':
            has_set = True
        if desugar_has_group(b, 'value:'):
            rec.has_val = 1
        if rec.has_val == 1:
            v: Node = rec.val
            if dc_callee_name(v) == 'field':
                if field_ok == 0 or dc_field_call_ok(v) == 0:
                    return
                dv: Node = dc_kw_value(v, 'default')
                fv: Node = dc_kw_value(v, 'default_factory')
                if not is_empty(fv) and is_empty(dv):
                    if fv.kind == 'LEAF' and fv.head.startswith('Name('):
                        rec.kind = 'factory'
                        rec.factory = desugar_name_of(fv)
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
            seen_def = True
        elif seen_def:
            return
        recs.append(rec)
    need_factory: bool = False
    for rec in recs:
        if rec.kind == 'factory':
            need_factory = True
    if need_factory and has_init:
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
    if not need_factory:
        if has_set and not has_repr:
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
    if dc_has_method(body, '__post_init__') == 1:
        stmts.append(mk_bin('ExprStmt', [dc_mk_call(dc_attr(mk_name('self'), '__post_init__'), [])]))
    add_group(fn, 'body:', stmts)
    body.append(fn)
    if has_set and not has_repr:
        body.append(dc0_repr_node(class_name(st), recs, st.line))

def dc0_prepare(m: Node) -> None:
    """Expand dataclass definitions and rewrite ``asdict`` calls in AST module ``m``.

    Mutates ``m`` in place when dataclass markers are present and unshadowed.
    Does not lower IR or touch RC.
    """
    dc0_collect_imports(m)
    if len(DC0_FROM_ASDICT) == 0 and len(DC0_MOD_ALIASES) == 0 and dc0_module_needs(m) == 0:
        return
    asdict_ok: bool = True
    ai: int = 0
    while ai < len(DC0_FROM_ASDICT):
        if dc0_shadowed(m, DC0_FROM_ASDICT[ai]) == 1:
            asdict_ok = False
        ai += 1
    field_ok: int = 1
    fi: int = 0
    while fi < len(DC0_FROM_FIELD):
        if dc0_shadowed(m, DC0_FROM_FIELD[fi]) == 1:
            field_ok = 0
        fi += 1
    if asdict_ok and (len(DC0_FROM_ASDICT) > 0 or len(DC0_MOD_ALIASES) > 0):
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
            ni: list[str] = []
            changed: bool = False
            ii: int = 0
            while ii < len(st.labels):
                lb: str = st.labels[ii]
                local: str = lb
                if ii < len(st.imp_names) and st.imp_names[ii] != '':
                    local = st.imp_names[ii]
                drop: int = 0
                if lb == 'asdict' and dc0_has_str(used, local) == 0:
                    drop = 1
                if lb == 'field' and dc0_has_str(used, local) == 0:
                    drop = 1
                if drop == 1:
                    changed = True
                else:
                    nl.append(lb)
                    ni.append(local)
                ii += 1
            if changed:
                if len(nl) == 0:
                    continue
                st.labels = nl
                st.imp_names = ni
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
