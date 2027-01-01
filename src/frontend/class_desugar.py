# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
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
    lex_map: bool
    lex_filter: bool
    lex_range: bool
    lex_slice: bool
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
        self.lex_map = True
        self.lex_filter = True
        self.lex_range = True
        self.lex_slice = True
        self.known = {}
        self.lower_wrappers = False
        self.srcpath = ""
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
            if node_class(d) != 'Name' or desugar_name_of(d) == '' or desugar_name_of(d) in self.known:
                return False
        return True

    def save_flags(self) -> list[bool]:
        return [self.allow_map, self.allow_filter, self.allow_range, self.allow_slice,
                self.lex_map, self.lex_filter, self.lex_range, self.lex_slice]

    def restore_flags(self, saved: list[bool]) -> None:
        self.allow_map = saved[0]
        self.allow_filter = saved[1]
        self.allow_range = saved[2]
        self.allow_slice = saved[3]
        self.lex_map = saved[4]
        self.lex_filter = saved[5]
        self.lex_range = saved[6]
        self.lex_slice = saved[7]

    def enter_lex_binds(self, binds: dict[str, int]) -> list[bool]:
        saved: list[bool] = self.save_flags()
        self.lex_map = self.lex_map and not ('map' in binds)
        self.lex_filter = self.lex_filter and not ('filter' in binds)
        self.lex_range = self.lex_range and not ('range' in binds)
        self.lex_slice = self.lex_slice and not ('slice' in binds)
        self.allow_map = self.lex_map
        self.allow_filter = self.lex_filter
        self.allow_range = self.lex_range
        self.allow_slice = self.lex_slice
        return saved

    def enter_class_binds(self, binds: dict[str, int]) -> list[bool]:
        saved: list[bool] = self.save_flags()
        self.allow_map = self.lex_map and not ('map' in binds)
        self.allow_filter = self.lex_filter and not ('filter' in binds)
        self.allow_range = self.lex_range and not ('range' in binds)
        self.allow_slice = self.lex_slice and not ('slice' in binds)
        return saved

    def run(self, m: Node) -> None:
        self.collect_defs(m.kids)
        binds: dict[str, int] = {}
        collect_stmts_binds(m.kids, binds)
        self.allow_map = not ('map' in binds)
        self.allow_filter = not ('filter' in binds)
        self.allow_range = not ('range' in binds)
        self.allow_slice = not ('slice' in binds)
        self.lex_map = self.allow_map
        self.lex_filter = self.allow_filter
        self.lex_range = self.allow_range
        self.lex_slice = self.allow_slice
        m.kids = self.desugar_body(m.kids, False)

    def collect_defs(self, body: list[Node]) -> None:
        for s in body:
            c: str = node_class(s)
            if c == 'FunctionDef':
                self.defs[func_name(s)] = s
                self.collect_defs(body_kids(s))
            elif c == 'ClassDef':
                self.collect_defs(body_kids(s))
            elif c == 'ImportFrom':
                self.collect_import_defs(s)

    def collect_import_defs(self, s: Node) -> None:
        # Register imported function FUNCDEFs in defs so cross-module call sites
        # can clone Callable/function-type annotations onto lambda parameters.
        if self.srcpath == "":
            return
        raw: str = s.head[11:len(s.head) - 1]
        if raw == "" or raw[0:1] == ".":
            return
        spath: str = pymod_local_source(self.srcpath, raw)
        if spath == "":
            return
        src: str = read_source(spath)
        mod: Node = parse_source(src)
        defs: dict[str, Node] = {}
        i: int = 0
        while i < len(mod.kids):
            st: Node = mod.kids[i]
            if node_class(st) == 'FunctionDef':
                defs[func_name(st)] = st
            i += 1
        j: int = 0
        while j < len(s.labels):
            mem: str = s.labels[j]
            bind: str = mem
            if j < len(s.imp_names):
                bind = s.imp_names[j]
            if mem in defs and bind not in self.defs:
                self.defs[bind] = defs[mem]
            j += 1

    def desugar_body(self, body: list[Node], class_body: bool) -> list[Node]:
        out: list[Node] = []
        for s0 in body:
            s: Node = s0
            if self.lower_wrappers and not class_body and self.stmt_import_elide(s) == 1:
                # `from functools import wraps` only supports @wraps, which desugaring strips
                # (metadata has no observable effect) and has no runtime binding; keeping it would
                # fail lowering with "from-import functools".
                continue
            if class_body:
                s = self.class_body_lambda(s)
            pre: list[Node] = []
            self.desugar_stmt(s, pre, class_body)
            for d in pre:
                out.append(d)
            aliases: list[Node] = []
            cls: str = node_class(s)
            if not class_body and cls == 'FunctionDef':
                self.unknown_decorators(s, aliases)
            if cls == 'ClassDef':
                self.global_enum_aliases(s, aliases)
            out.append(s)
            for a in aliases:
                out.append(a)
        return out

    def stmt_import_elide(self, s: Node) -> int:
        # Omit only from-imports whose bound names are all functools.wraps;
        # preserve imports that mix in other names (e.g. lru_cache, partial).
        if s.kind != 'LEAF' or s.head != 'ImportFrom(functools)':
            return 0
        if len(s.labels) == 0 or len(s.imp_names) != len(s.labels):
            return 0
        i: int = 0
        while i < len(s.labels):
            if s.labels[i] != 'wraps' or s.imp_names[i] != 'wraps':
                return 0
            i += 1
        return 1

    def class_body_lambda(self, s: Node) -> Node:
        if node_class(s) != 'Assign' and node_class(s) != 'AnnAssign':
            return s
        targets: list[Node] = group_kids(s, 'target:')
        vals: list[Node] = group_kids(s, 'value:')
        if len(targets) != 1 or len(vals) != 1:
            return s
        tgt: Node = targets[0]
        lam: Node = vals[0]
        if node_class(tgt) != 'Name' or node_class(lam) != 'Lambda':
            return s
        npos: int = 0
        for a in lam.args_info:
            if a.kind == 'posonly' or a.kind == 'arg':
                npos += 1
        if npos == 0:
            return s
        fd: Node = Node()
        fd.kind = 'FUNCDEF'
        fd.head = 'FunctionDef(' + desugar_name_of(tgt) + ')'
        fd.args_info = lam.args_info
        fd.defaults = lam.defaults
        fd.kw_defaults = lam.kw_defaults
        fd.params = format_params(fd.args_info)
        ret: Node = mk_bin('Return', [lam.kids[0]])
        fd.groups = [mk_group('body:', [ret])]
        return fd

    def decorator_identity(self, d: Node) -> int:
        # @wraps(...) / @functools.wraps(...) only copies function metadata (__name__/__doc__),
        # which is not modeled; drop it without emitting a rebinding.
        if node_class(d) != 'Call':
            return 0
        fs: list[Node] = group_kids(d, 'func:')
        if len(fs) != 1:
            return 0
        f: Node = fs[0]
        if node_class(f) == 'Name':
            return 1 if desugar_name_of(f) == 'wraps' else 0
        if node_class(f) == 'Attribute':
            return 1 if attr_of(f) == 'wraps' else 0
        return 0

    def decorator_runtime_only(self, d: Node) -> int:
        # @lru_cache / @lru_cache(maxsize=...) is synthesized by lowering as a cache wrapper;
        # keep the decorator: group for lowering instead of rebinding or dropping it.
        t: Node = d
        if node_class(d) == 'Call':
            fs: list[Node] = group_kids(d, 'func:')
            if len(fs) != 1:
                return 0
            t = fs[0]
        if node_class(t) == 'Name':
            return 1 if desugar_name_of(t) in ['lru_cache', 'contextmanager'] else 0
        if node_class(t) == 'Attribute':
            return 1 if attr_of(t) in ['lru_cache', 'contextmanager'] else 0
        return 0

    def unknown_decorators(self, fd: Node, aliases: list[Node]) -> None:
        # Desugar function decorators into post-def rebindings from bottom to top.
        #   @d1 @d2 def f(...)  ->  def f(...); f = d2(f); f = d1(f)
        # Covers simple names, attribute decorators, parameterized factories, and known decorators;
        # @wraps is dropped, and @lru_cache stays in decorator: for lowering.
        kids: list[Node] = []
        ndec: int = 0
        gi: int = 0
        keep: int = 0
        while gi < len(fd.groups) and fd.groups[gi].label == 'decorator:':
            for k in fd.groups[gi].kids:
                kids.append(k)
                ndec += 1
                if self.decorator_runtime_only(k) == 1:
                    keep = 1
            gi += 1
        if ndec == 0:
            return
        if keep == 1 or (not self.lower_wrappers and not self.plain_decorators(kids)):
            # Mixing @lru_cache with ordinary rebinding decorators is unsupported;
            # keep the group so lowering fails closed instead of miscompiling.
            return
        new_groups: list[Group] = []
        for g in fd.groups:
            if g.label != 'decorator:':
                new_groups.append(g)
        fd.groups = new_groups
        fname: str = func_name(fd)
        i: int = len(kids) - 1
        while i >= 0:
            d2: Node = kids[i]
            if self.decorator_identity(d2) == 1:
                i -= 1
                continue
            call: Node = mk_call(d2, [mk_name(fname)])
            aliases.append(mk_assign(mk_name(fname), call))
            i -= 1

    def global_enum_aliases(self, c: Node, aliases: list[Node]) -> None:
        ge: bool = False
        for d in c.dec_exprs:
            dc: str = node_class(d)
            if dc == 'Name':
                if desugar_name_of(d) == 'global_enum':
                    ge = True
            elif dc == 'Attribute':
                if attr_of(d) == 'global_enum':
                    ge = True
        if not ge:
            return
        cname: str = class_name(c)
        for bs in body_kids(c):
            if node_class(bs) != 'Assign':
                continue
            targets: list[Node] = group_kids(bs, 'target:')
            if len(targets) != 1:
                continue
            tgt: Node = targets[0]
            if node_class(tgt) != 'Name':
                continue
            nm: str = desugar_name_of(tgt)
            if nm.startswith('__'):
                continue
            rhs: Node = mk_bin('Attribute(.' + nm + ')', [mk_name(cname)])
            aliases.append(mk_assign(mk_name(nm), rhs))

    def current_self_name(self) -> str:
        if len(self.fn_stack) == 0:
            return ''
        fd: Node = self.fn_stack[len(self.fn_stack) - 1]
        for a in fd.args_info:
            if a.kind == 'posonly' or a.kind == 'arg':
                return a.name
        return ''

    def current_class_field_ann(self, field: str) -> Node:
        if len(self.class_fields) == 0:
            return empty_node()
        f: dict[str, Node] = self.class_fields[len(self.class_fields) - 1]
        if field in f:
            return f[field]
        return empty_node()

    def callee_param_annotation(self, fd: Node, i: int) -> Node:
        idx: int = 0
        for a in fd.args_info:
            if a.kind == 'posonly' or a.kind == 'arg':
                if idx == i:
                    return a.ann
                idx += 1
        return empty_node()

    def role_exprs(self, n: Node, f: FieldRole, pre: list[Node]) -> None:
        # Rewrite in place: branch and lazy values stay on their original edges.
        for k in role_nodes(n, f):
            self.desugar_expr(k, pre)

    def role_bodies(self, n: Node, f: FieldRole, class_body: bool) -> None:
        if f.kind == 'group':
            for g in n.groups:
                if role_matches(f, g.label):
                    g.kids = self.desugar_body(g.kids, class_body)
        elif f.kind == 'groups':
            for g in n.groups:
                g.kids = self.desugar_body(g.kids, class_body)
        elif f.kind == 'elsebody' and len(n.elsebody) > 0:
            n.elsebody = self.desugar_body(n.elsebody, class_body)

    def desugar_assign(self, s: Node, pre: list[Node], class_body: bool) -> None:
        if class_body:
            for cv in role_group_kids(s, 'Assign', 'expr'):
                check_class_comp_walrus(cv)
            return
        targets: list[Node] = role_group_kids(s, 'Assign', 'target')
        for t in targets:
            self.desugar_expr(t, pre)
        vals: list[Node] = role_group_kids(s, 'Assign', 'expr')
        ann: Node = empty_node()
        if len(targets) == 1 and len(vals) == 1:
            t0: Node = targets[0]
            if node_class(t0) == 'Attribute':
                rn: Node = t0.kids[0]
                if node_class(rn) == 'Name' and desugar_name_of(rn) == self.current_self_name():
                    ann = self.current_class_field_ann(attr_of(t0))
        if len(vals) == 1 and not is_empty(ann) and node_class(vals[0]) == 'Lambda':
            self.pending = callable_param_clones(ann)
            self.desugar_expr(vals[0], pre)
            self.pending = []
        elif len(vals) == 1 and not is_empty(ann) and (node_class(vals[0]) == 'List' or node_class(vals[0]) == 'Tuple'):
            inner: Node = container_elem_annotation(ann)
            for el in vals[0].kids:
                if not is_empty(inner) and node_class(el) == 'Lambda':
                    self.pending = callable_param_clones(inner)
                self.desugar_expr(el, pre)
                self.pending = []
        else:
            if len(vals) == 1:
                self.desugar_expr(vals[0], pre)
            self.pending = []

    def desugar_ann_assign(self, s: Node, pre: list[Node], class_body: bool) -> None:
        if class_body:
            for cv2 in role_group_kids(s, 'AnnAssign', 'expr'):
                check_class_comp_walrus(cv2)
            return
        targets: list[Node] = role_group_kids(s, 'AnnAssign', 'target')
        for t in targets:
            self.desugar_expr(t, pre)
        vals: list[Node] = role_group_kids(s, 'AnnAssign', 'expr')
        if len(vals) == 1:
            anns: list[Node] = role_group_kids(s, 'AnnAssign', 'type')
            ann: Node = empty_node()
            if len(anns) > 0:
                ann = anns[0]
            self.fold_big_ann(s, ann, vals[0])
            vals = role_group_kids(s, 'AnnAssign', 'expr')
            v: Node = vals[0]
            if node_class(v) == 'Lambda':
                self.pending = callable_param_clones(ann)
                self.desugar_expr(v, pre)
                self.pending = []
            elif node_class(v) == 'List' or node_class(v) == 'Tuple':
                inner: Node = container_elem_annotation(ann)
                for el in v.kids:
                    if not is_empty(inner) and node_class(el) == 'Lambda':
                        self.pending = callable_param_clones(inner)
                    self.desugar_expr(el, pre)
                    self.pending = []
            else:
                self.desugar_expr(v, pre)

    def desugar_funcdef(self, s: Node, pre: list[Node], class_body: bool) -> None:
        for f in node_roles('FunctionDef'):
            if f.role == 'decorator' or f.role == 'default' or f.role == 'expr':
                if not class_body:
                    self.role_exprs(s, f, pre)
            elif f.role == 'nested':
                binds: dict[str, int] = {}
                collect_scope_binds(body_kids(s), s.args_info, binds)
                saved: list[bool] = self.enter_lex_binds(binds)
                self.fn_stack.append(s)
                set_body(s, self.desugar_body(body_kids(s), False))
                self.fn_stack.pop()
                self.restore_flags(saved)

    def desugar_classdef(self, s: Node, pre: list[Node], class_body: bool) -> None:
        fields: dict[str, Node] = {}
        for bs in body_kids(s):
            if node_class(bs) != 'AnnAssign':
                continue
            tgt: Node = first_kid(bs, 'target:')
            if node_class(tgt) == 'Name':
                fields[desugar_name_of(tgt)] = first_kid(bs, 'annotation:')
        for f in node_roles('ClassDef'):
            if f.role == 'base' or f.role == 'decorator':
                self.role_exprs(s, f, pre)
            elif f.role == 'class_body':
                binds: dict[str, int] = {}
                collect_stmts_binds(body_kids(s), binds)
                saved_c: list[bool] = self.enter_class_binds(binds)
                self.class_fields.append(fields)
                set_body(s, self.desugar_body(body_kids(s), True))
                self.class_fields.pop()
                self.restore_flags(saved_c)

    def desugar_stmt_fields(self, s: Node, c: str, pre: list[Node], class_body: bool) -> None:
        for f in node_roles(c):
            if class_body and f.in_class == 0:
                continue
            if f.role == 'body' or f.role == 'except':
                self.role_bodies(s, f, class_body)
            elif f.role == 'nested' or f.role == 'class_body':
                continue
            elif f.role == 'name' or f.role == 'type' or f.role == 'import' or f.role == 'pattern':
                continue
            else:
                self.role_exprs(s, f, pre)

    def desugar_stmt(self, s: Node, pre: list[Node], class_body: bool) -> None:
        c: str = node_class(s)
        if c == 'Assign':
            self.desugar_assign(s, pre, class_body)
            return
        if c == 'AnnAssign':
            self.desugar_ann_assign(s, pre, class_body)
            return
        if c == 'Return':
            if len(s.kids) > 0:
                v: Node = s.kids[0]
                if node_class(v) == 'Lambda' and len(self.fn_stack) > 0:
                    cur: Node = self.fn_stack[len(self.fn_stack) - 1]
                    rets: list[Node] = role_group_kids(cur, 'FunctionDef', 'expr')
                    if len(rets) > 0:
                        self.pending = callable_param_clones(rets[0])
                self.desugar_expr(v, pre)
            self.pending = []
            return
        if c == 'If':
            for g in s.groups:
                role: str = group_role('If', g.label)
                if role == 'branch':
                    if not class_body and len(g.kids) > 0:
                        self.desugar_expr(g.kids[0], pre)
                elif role == 'body':
                    g.kids = self.desugar_body(g.kids, class_body)
            return
        if c == 'FunctionDef':
            self.desugar_funcdef(s, pre, class_body)
            return
        if c == 'ClassDef':
            self.desugar_classdef(s, pre, class_body)
            return
        self.desugar_stmt_fields(s, c, pre, class_body)

    def desugar_expr_fields(self, e: Node, c: str, pre: list[Node]) -> None:
        for f in node_roles(c):
            if f.role == 'nested' or f.role == 'name' or f.role == 'type' or f.role == 'import' or f.role == 'pattern' or f.role == 'body' or f.role == 'class_body' or f.role == 'except':
                continue
            self.role_exprs(e, f, pre)

    def desugar_slice(self, e: Node, pre: list[Node]) -> None:
        for f in node_roles('Slice'):
            self.role_exprs(e, f, pre)
        new_groups: list[Group] = []
        for g in e.groups:
            if len(g.kids) > 0 and is_none_const(g.kids[0]):
                continue
            new_groups.append(g)
        e.groups = new_groups

    def desugar_expr(self, e: Node, pre: list[Node]) -> None:
        c: str = node_class(e)
        if c == 'Lambda':
            self.desugar_lambda(e, e, pre)
            return
        if c == 'Constant' or c == 'Name':
            return
        if c == 'Call':
            self.desugar_call(e, pre)
            return
        if c == 'Slice':
            self.desugar_slice(e, pre)
            return
        if c == 'Subscript':
            self.desugar_subscript(e, pre)
            return
        if c == 'ListComp':
            if has_lambda(e) and not any_async_gen(e):
                els: list[Node] = group_kids(e, 'elt:')
                gen: Node = mk_group_node('SCGE', 'GeneratorExp')
                if len(els) > 0:
                    gen.kids.append(els[0])
                for g in e.kids:
                    gen.kids.append(g)
                call: Node = mk_call(mk_name('list'), [gen])
                copy_node(e, call)
                self.desugar_expr(e, pre)
                return
            self.desugar_expr_fields(e, c, pre)
            return
        if c == 'SetComp':
            if has_lambda(e) and not any_async_gen(e):
                gen: Node = mk_group_node('SCGE', 'GeneratorExp')
                for k in e.kids:
                    gen.kids.append(k)
                call: Node = mk_call(mk_name('set'), [gen])
                copy_node(e, call)
                self.desugar_expr(e, pre)
                return
            self.desugar_expr_fields(e, c, pre)
            return
        if c == 'GeneratorExp':
            self.desugar_genexpr(e, e, pre)
            return
        if c == 'DictComp':
            if has_lambda(e) and not any_async_gen(e):
                key: Node = first_kid(e, 'key:')
                val: Node = first_kid(e, 'value:')
                tup: Node = mk_seq('Tuple', [key, val])
                gen: Node = mk_group_node('SCGE', 'GeneratorExp')
                gen.kids = [tup]
                for g in e.kids:
                    gen.kids.append(g)
                call: Node = mk_call(mk_name('dict'), [gen])
                copy_node(e, call)
                self.desugar_expr(e, pre)
                return
            self.desugar_expr_fields(e, c, pre)
            return
        self.desugar_expr_fields(e, c, pre)

    def desugar_lambda(self, l: Node, slot: Node, pre: list[Node]) -> None:
        args_info: list[ArgRec] = l.args_info
        if len(self.pending) > 0:
            k: int = 0
            for a in args_info:
                if a.kind == 'posonly' or a.kind == 'arg':
                    if k < len(self.pending):
                        a.ann = self.pending[k]
                        k += 1
            self.pending = []
        for f in node_roles('Lambda'):
            if f.role == 'default':
                self.role_exprs(l, f, pre)
        ret: Node = mk_bin('Return', [l.kids[0]])
        # Synthetic return line matches the lambda line for mark/cleanup metadata.
        ret.line = l.line
        self.lambda_id += 1
        fname: str = '__pyadamas$lambda_' + str(self.lambda_id)
        fn: Node = Node()
        fn.kind = 'FUNCDEF'
        # Synthetic function line matches the lambda line so parameter prologue marks
        # do not inherit the previous statement's line.
        fn.line = l.line
        fn.head = 'FunctionDef(' + fname + ')'
        fn.args_info = args_info
        fn.params = format_params(args_info)
        # Copy lambda defaults onto the synthetic FUNCDEF before copy_node(slot, ...)
        # so indirect calls can fill default arguments.
        fn.defaults = l.defaults
        fn.kw_defaults = l.kw_defaults
        fn.groups = [mk_group('body:', [ret])]
        lbinds: dict[str, int] = {}
        for a in args_info:
            lbinds[a.name] = 1
        if len(l.kids) > 0:
            collect_expr_binds(l.kids[0], lbinds)
        lsaved: list[bool] = self.enter_lex_binds(lbinds)
        set_body(fn, self.desugar_body(body_kids(fn), False))
        self.restore_flags(lsaved)
        fn.lambda_mode = 1
        pre.append(fn)
        copy_node(slot, mk_name(fname))
        slot.lambda_mode = 2

    def desugar_call(self, e: Node, pre: list[Node]) -> None:
        funcs: list[Node] = role_group_kids(e, 'Call', 'func')
        if len(funcs) != 1:
            return
        func: Node = funcs[0]
        self.desugar_expr(func, pre)
        args: list[Node] = role_group_kids(e, 'Call', 'args')
        # An annotation lookup is only observable for a lambda argument.
        fun_name: str = ""
        if node_class(func) == 'Name':
            fun_name = desugar_name_of(func)
        i: int = 0
        while i < len(args):
            arg: Node = args[i]
            if arg.kind == "LAMBDA" and fun_name in self.defs:
                ann: Node = self.callee_param_annotation(self.defs[fun_name], i)
                if not is_empty(ann):
                    self.pending = callable_param_clones(ann)
            self.desugar_expr(arg, pre)
            self.pending = []
            i += 1
        has_kw: bool = False
        for g in e.groups:
            if group_role('Call', g.label) == 'keyword':
                has_kw = True
                for k in g.kids:
                    self.desugar_expr(k, pre)
        if has_kw or len(args) != 2:
            return
        is_map: bool = False
        is_filter: bool = False
        if fun_name != "":
            is_map = self.allow_map and fun_name == 'map'
            is_filter = self.allow_filter and fun_name == 'filter'
        if not is_map and not is_filter:
            return
        a0: Node = args[0]
        a1: Node = args[1]
        if node_class(a0) == 'Starred' or node_class(a1) == 'Starred':
            return
        func_none: bool = False
        if is_filter and is_none_const(a0):
            func_none = True
        if not func_none and node_class(a0) != 'Name':
            return
        self.map_arg_id += 1
        tmp: str = '__pyadamas$map_arg_' + str(self.map_arg_id)
        gen: Node = mk_group_node('COMPREH', 'Comprehension')
        gen.groups.append(mk_group('target:', [mk_name(tmp)]))
        gen.groups.append(mk_group('iter:', [a1]))
        lc: Node = mk_group_node('LC', 'ListComp')
        if is_map:
            lc.groups.append(mk_group('elt:', [mk_call(a0, [mk_name(tmp)])]))
        else:
            lc.groups.append(mk_group('elt:', [mk_name(tmp)]))
            if func_none:
                gen.groups.append(mk_group('if:', [mk_name(tmp)]))
            else:
                gen.groups.append(mk_group('if:', [mk_call(a0, [mk_name(tmp)])]))
        lc.kids = [gen]
        copy_node(e, lc)

    def desugar_subscript(self, e: Node, pre: list[Node]) -> None:
        self.desugar_expr(e.kids[0], pre)
        self.desugar_expr(e.kids[1], pre)
        if not self.allow_slice:
            return
        sl: Node = e.kids[1]
        if node_class(sl) != 'Call':
            return
        funcs: list[Node] = group_kids(sl, 'func:')
        if len(funcs) != 1:
            return
        fn: Node = funcs[0]
        if node_class(fn) != 'Name' or desugar_name_of(fn) != 'slice':
            return
        for g in sl.groups:
            if g.label.startswith('keyword'):
                return
        args: list[Node] = group_kids(sl, 'args:')
        if len(args) < 1 or len(args) > 3:
            return
        for a in args:
            if node_class(a) == 'Starred':
                return
        ns: Node = mk_labeled('Slice')
        if len(args) == 1:
            if not is_none_const(args[0]):
                ns.groups.append(mk_group('upper:', [args[0]]))
        else:
            if not is_none_const(args[0]):
                ns.groups.append(mk_group('lower:', [args[0]]))
            if not is_none_const(args[1]):
                ns.groups.append(mk_group('upper:', [args[1]]))
            if len(args) == 3:
                if not is_none_const(args[2]):
                    ns.groups.append(mk_group('step:', [args[2]]))
        e.kids[1] = ns

    def fold_big_ann(self, s: Node, ann: Node, val: Node) -> None:
        if node_class(ann) != 'Name' or desugar_name_of(ann) != 'big':
            return
        fv: FoldVal = fold_int_const(val)
        if fv.st == 2:
            set_one(s, 'value:', leaf('Constant(big ' + fv.dec + ')'))
            return
        if fv.st == 1:
            v: big = fv.val
            if v < 0:
                # A negative big literal is already a canonical leaf; keep it so
                # canonical asm matches the pinned seed instead of adding a call.
                if node_class(val) == 'Constant' and val.head.startswith('Constant(big -'):
                    return
                pos: big = 0 - v
                cst: Node = leaf('Constant(big ' + str(pos) + ')')
                set_one(s, 'value:', mk_bin('UnaryOp(-)', [cst]))
            else:
                set_one(s, 'value:', leaf('Constant(big ' + str(v) + ')'))

    def range_iter(self, sname: str, ename: str, tname: str, ri: RangeInfo) -> Node:
        args: list[Node] = [mk_name(sname), mk_name(ename)]
        if ri.dyn_step:
            args.append(mk_name(tname))
        else:
            args.append(mk_int_const(ri.step_val))
        return mk_call(mk_name('range'), args)

    def desugar_genexpr(self, g: Node, slot: Node, pre: list[Node]) -> None:
        gens: list[Node] = generators_of(g)
        if len(gens) == 0:
            return
        elt: Node = comp_elt(g)
        any_async: bool = False
        for gp in gens:
            if gp.head == 'Comprehension async':
                any_async = True
        self.gen_id += 1
        gid: int = self.gen_id
        itname: str = '__pyadamas$it_' + str(gid)
        sname: str = '__pyadamas$rs_' + str(gid)
        ename: str = '__pyadamas$re_' + str(gid)
        tname: str = '__pyadamas$rt_' + str(gid)
        first: Node = gens[0]
        first_iter: Node = first_kid(first, 'iter:')
        is_range: bool = False
        ri: RangeInfo = RangeInfo()
        if self.allow_range:
            ri = self.parse_range(first_iter)
            if ri.ok:
                is_range = True
        if is_range:
            self.desugar_expr(ri.start, pre)
            self.desugar_expr(ri.stop, pre)
            if ri.dyn_step:
                self.desugar_expr(ri.step_expr, pre)
        else:
            self.desugar_expr(first_iter, pre)
        y: Node = mk_bin('Yield', [elt])
        es: Node = mk_bin('ExprStmt', [y])
        body: list[Node] = [es]
        i: int = len(gens) - 1
        while i >= 0:
            comp: Node = gens[i]
            ifs: list[Node] = []
            for ig in comp.groups:
                if ig.label == 'if:':
                    for k in ig.kids:
                        ifs.append(k)
            k2: int = len(ifs) - 1
            while k2 >= 0:
                iff: Node = Node()
                iff.kind = 'IF'
                iff.head = 'If'
                iff.groups = [mk_group('branch(test):', [ifs[k2]]), mk_group('body:', body)]
                body = [iff]
                k2 -= 1
            tgt: Node = first_kid(comp, 'target:')
            ih: str = 'For'
            if comp.head == 'Comprehension async':
                ih = 'For async'
            fr: Node = Node()
            fr.kind = 'FOR'
            fr.head = ih
            itarg: Node = empty_node()
            if i == 0 and is_range:
                itarg = self.range_iter(sname, ename, tname, ri)
            elif i == 0:
                itarg = mk_name(itname)
            else:
                itarg = first_kid(comp, 'iter:')
            fr.groups = [mk_group('target:', [tgt]), mk_group('iter:', [itarg]), mk_group('body:', body)]
            body = [fr]
            i -= 1
        fn: Node = Node()
        fn.kind = 'FUNCDEF'
        fname: str = '__pyadamas$gen_' + str(gid)
        fh: str = 'FunctionDef(' + fname + ')'
        if any_async:
            fh = fh + ' async'
        fn.head = fh
        if is_range:
            a1: ArgRec = ArgRec()
            a1.name = sname
            a1.kind = 'arg'
            a2: ArgRec = ArgRec()
            a2.name = ename
            a2.kind = 'arg'
            fn.args_info = [a1, a2]
            if ri.dyn_step:
                a3: ArgRec = ArgRec()
                a3.name = tname
                a3.kind = 'arg'
                fn.args_info.append(a3)
        else:
            a4: ArgRec = ArgRec()
            a4.name = itname
            a4.kind = 'arg'
            fn.args_info = [a4]
        fn.params = format_params(fn.args_info)
        wt: list[str] = []
        gen_namedexpr_targets(elt, wt)
        for gp in gens:
            for ig in gp.groups:
                if ig.label == 'if:':
                    for kk in ig.kids:
                        gen_namedexpr_targets(kk, wt)
        decls: list[Node] = []
        if len(wt) > 0:
            in_fn: int = 0
            cur_fn: Node = Node()
            if len(self.fn_stack) > 0:
                in_fn = 1
                cur_fn = self.fn_stack[len(self.fn_stack) - 1]
            iw: int = 0
            while iw < len(wt):
                wn: str = wt[iw]
                if in_fn == 1 and gen_fn_has_global(body_kids(cur_fn), wn) == 0:
                    dn: Node = leaf('Nonlocal ' + wn)
                    dn.imp_names = [wn]
                    decls.append(dn)
                    if args_bind(cur_fn.args_info, wn) == 0:
                        pre.append(mk_unknown_ann(wn))
                else:
                    dg: Node = leaf('Global ' + wn)
                    dg.imp_names = [wn]
                    decls.append(dg)
                    if len(self.class_fields) == 0:
                        pre.append(mk_unknown_ann(wn))
                iw += 1
            body = decls + body
        fn.groups = [mk_group('body:', body)]
        gbinds: dict[str, int] = {}
        for a in fn.args_info:
            gbinds[a.name] = 1
        for gp in gens:
            target_names(first_kid(gp, 'target:'), gbinds)
        gsaved: list[bool] = self.enter_lex_binds(gbinds)
        set_body(fn, self.desugar_body(body_kids(fn), False))
        self.restore_flags(gsaved)
        call_args: list[Node] = []
        if is_range:
            call_args.append(ri.start)
            call_args.append(ri.stop)
            if ri.dyn_step:
                call_args.append(ri.step_expr)
        else:
            call_args.append(first_iter)
        call: Node = mk_call(mk_name(fname), call_args)
        copy_node(slot, call)
        pre.append(fn)

    def parse_range(self, e: Node) -> RangeInfo:
        ri: RangeInfo = RangeInfo()
        if node_class(e) != 'Call':
            return ri
        funcs: list[Node] = group_kids(e, 'func:')
        if len(funcs) != 1:
            return ri
        fn: Node = funcs[0]
        if node_class(fn) != 'Name' or desugar_name_of(fn) != 'range':
            return ri
        for g in e.groups:
            if g.label.startswith('keyword'):
                return ri
        args: list[Node] = group_kids(e, 'args:')
        if len(args) == 0 or len(args) > 3:
            return ri
        for a in args:
            if node_class(a) == 'Starred':
                return ri
        ri.step_val = 1
        if len(args) == 3:
            cv: Node = args[2]
            if node_class(cv) == 'Constant':
                body: str = cv.head[9:len(cv.head) - 1]
                if body == 'True':
                    ri.step_val = 1
                elif body == 'False':
                    return ri
                else:
                    is_int: bool = len(body) > 0
                    for ch in body:
                        if ch < '0' or ch > '9':
                            is_int = False
                    if not is_int:
                        ri.step_val = 0
                        ri.step_expr = cv
                        ri.dyn_step = True
                    else:
                        iv: int = 0
                        for ch2 in body:
                            iv = iv * 10 + (ord(ch2) - 48)
                        if iv == 0:
                            return ri
                        ri.step_val = iv
            else:
                ri.step_val = 0
                ri.step_expr = args[2]
                ri.dyn_step = True
        if len(args) == 1:
            ri.start = mk_int_const(0)
            ri.stop = args[0]
        else:
            ri.start = args[0]
            ri.stop = args[1]
        ri.ok = True
        return ri

def mk_unknown_ann(nm: str) -> Node:
    s: Node = mk_labeled('AnnAssign')
    s.groups.append(mk_group('target:', [mk_name(nm)]))
    s.groups.append(mk_group('annotation:', [mk_name('object')]))
    return s

def check_class_comp_walrus(n: Node) -> None:
    c: str = node_class(n)
    if c == 'ListComp' or c == 'SetComp' or c == 'DictComp' or c == 'GeneratorExp':
        wt: list[str] = []
        gen_namedexpr_targets(n, wt)
        if len(wt) > 0:
            raise ValueError('assignment expression within a comprehension cannot be used in a class body')
    for k in n.kids:
        check_class_comp_walrus(k)
    for g in n.groups:
        for gk in g.kids:
            check_class_comp_walrus(gk)


def gen_namedexpr_targets(n: Node, out: list[str]) -> None:
    if n.kind == 'LEAF':
        return
    c: str = node_class(n)
    if c == 'Lambda' or c == 'GeneratorExp':
        return
    if n.kind == 'BIN' and n.head == 'NamedExpr':
        if len(n.kids) > 0 and node_class(n.kids[0]) == 'Name':
            nm: str = desugar_name_of(n.kids[0])
            if nm != '':
                found: int = 0
                for x in out:
                    if x == nm:
                        found = 1
                if found == 0:
                    out.append(nm)
        if len(n.kids) > 1:
            gen_namedexpr_targets(n.kids[1], out)
        return
    for k in n.kids:
        gen_namedexpr_targets(k, out)
    for g in n.groups:
        for k2 in g.kids:
            gen_namedexpr_targets(k2, out)

def gen_node_has_global(n: Node, nm: str) -> int:
    if n.kind == 'LEAF':
        if n.head.startswith('Global '):
            for x in n.imp_names:
                if x == nm:
                    return 1
        return 0
    c: str = node_class(n)
    if c == 'FunctionDef' or c == 'ClassDef' or c == 'Lambda':
        return 0
    for k in n.kids:
        if gen_node_has_global(k, nm) == 1:
            return 1
    for g in n.groups:
        for k2 in g.kids:
            if gen_node_has_global(k2, nm) == 1:
                return 1
    return 0

def gen_fn_has_global(stmts: list[Node], nm: str) -> int:
    for s in stmts:
        if gen_node_has_global(s, nm) == 1:
            return 1
    return 0
