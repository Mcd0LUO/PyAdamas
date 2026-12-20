# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：desugar_class.py —— selfhost/desugar.py 第 2/2 段（原行 666-1793，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：desugar.py → desugar_class.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

    def run(self, m: Node) -> None:
        self.collect_defs(m.kids)
        self.allow_map = not body_binds(m.kids, 'map')
        self.allow_filter = not body_binds(m.kids, 'filter')
        self.allow_range = not body_binds(m.kids, 'range')
        self.allow_slice = not body_binds(m.kids, 'slice')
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
        # 跨模块调用点上的 lambda 形参注解：从前端 desugar 阶段就能看到
        # 被导入函数签名时，按导入名把被调函数的 FUNCDEF 记入 defs，使
        # desugar_call 的 Callable/函数类型克隆注解同样生效。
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
                # `from functools import wraps` 只服务 @wraps 装饰器；装饰器已
                # 在脱糖层摘除（元数据无观察效果），导入语句本身自举侧无运行期
                # 绑定——保留会让 lower 报 "from-import functools"。stage0 对
                # 非装饰器位置的 wraps 调用同样报错，因此省略只会把失败点前移。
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
        # 只省略「绑定名全是 functools.wraps 的 from-import」；混入其它成员
        # （lru_cache/partial/...）时整条保留，交给 lower 的 functools 路径。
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
        if node_class(s) != 'Assign':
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
        fd.head = 'FunctionDef(' + name_of(tgt) + ')'
        fd.args_info = lam.args_info
        fd.defaults = lam.defaults
        fd.kw_defaults = lam.kw_defaults
        fd.params = format_params(fd.args_info)
        ret: Node = mk_bin('Return', [lam.kids[0]])
        fd.groups = [mk_group('body:', [ret])]
        return fd

    def decorator_identity(self, d: Node) -> int:
        # @wraps(...) / @functools.wraps(...)：只复制函数元数据（__name__/__doc__），
        # PyAdamas 不建模这部分，stage0 在装饰器链里整层跳过
        # （lower.cpp is_wraps_decorator）。脱糖层做同样处理：摘掉、不生成重绑定。
        if node_class(d) != 'Call':
            return 0
        fs: list[Node] = group_kids(d, 'func:')
        if len(fs) != 1:
            return 0
        f: Node = fs[0]
        if node_class(f) == 'Name':
            return 1 if name_of(f) == 'wraps' else 0
        if node_class(f) == 'Attribute':
            return 1 if attr_of(f) == 'wraps' else 0
        return 0

    def decorator_runtime_only(self, d: Node) -> int:
        # @lru_cache / @lru_cache(maxsize=...)：缓存包装闭包由 lower 合成
        # （stage0 lower.cpp is_lru_cache_decorator），脱糖层不能把它当普通调用
        # 重绑定，也不能静默摘掉——保留 decorator: 组交给 lower 判。
        t: Node = d
        if node_class(d) == 'Call':
            fs: list[Node] = group_kids(d, 'func:')
            if len(fs) != 1:
                return 0
            t = fs[0]
        if node_class(t) == 'Name':
            return 1 if name_of(t) in ['lru_cache', 'contextmanager'] else 0
        if node_class(t) == 'Attribute':
            return 1 if attr_of(t) in ['lru_cache', 'contextmanager'] else 0
        return 0

    def unknown_decorators(self, fd: Node, aliases: list[Node]) -> None:
        # 函数级装饰器统一脱糖成 def 后的重绑定：
        #   @d1 @d2 def f(...)  ->  def f(...); f = d2(f); f = d1(f)
        # 口径 = stage0 lower 的「从下到上依次调用装饰器、每步重绑定同名」。
        # 覆盖未知简单名（此后的旧子集）、属性装饰器（@m.outer）、带参工厂
        # （@make_adder(100)）与已知名字装饰器；@wraps 摘掉（元数据无观察效果）。
        # @lru_cache 保留给 lower 的专用合成路径（见 decorator_runtime_only）。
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
            # 运行期合成装饰器（lru_cache）与普通重绑定混用未建模；保留原组，
            # lower 对未消解的 decorator: 组 fail-closed（不产生静默错值）。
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
                if name_of(d) == 'global_enum':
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
            nm: str = name_of(tgt)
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

    def desugar_arguments(self, n: Node, pre: list[Node]) -> None:
        for d in n.defaults:
            self.desugar_expr(d, pre)
        for d in n.kw_defaults:
            self.desugar_expr(d, pre)

    def desugar_stmt(self, s: Node, pre: list[Node], class_body: bool) -> None:
        c: str = node_class(s)
        if c == 'ExprStmt':
            if not class_body and len(s.kids) > 0:
                self.desugar_expr(s.kids[0], pre)
            return
        if c == 'Assign':
            if not class_body:
                for g in s.groups:
                    if g.label == 'target:':
                        for t in g.kids:
                            self.desugar_expr(t, pre)
                ann: Node = empty_node()
                targets: list[Node] = group_kids(s, 'target:')
                vals: list[Node] = group_kids(s, 'value:')
                if len(targets) == 1 and len(vals) == 1:
                    t0: Node = targets[0]
                    if node_class(t0) == 'Attribute':
                        rn: Node = t0.kids[0]
                        if node_class(rn) == 'Name' and name_of(rn) == self.current_self_name():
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
                    self.desugar_expr(vals[0], pre)
                else:
                    if len(vals) == 1:
                        self.desugar_expr(vals[0], pre)
                    self.pending = []
            return
        if c == 'AugAssign':
            if not class_body:
                tg: list[Node] = group_kids(s, 'target:')
                vv: list[Node] = group_kids(s, 'value:')
                if len(tg) > 0:
                    self.desugar_expr(tg[0], pre)
                if len(vv) > 0:
                    self.desugar_expr(vv[0], pre)
            return
        if c == 'AnnAssign':
            if not class_body:
                vals: list[Node] = group_kids(s, 'value:')
                if len(vals) == 1:
                    ann: Node = first_kid(s, 'annotation:')
                    self.fold_big_ann(s, ann, vals[0])
                    vals = group_kids(s, 'value:')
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
            return
        if c == 'Return':
            if len(s.kids) > 0:
                v: Node = s.kids[0]
                if node_class(v) == 'Lambda' and len(self.fn_stack) > 0:
                    cur: Node = self.fn_stack[len(self.fn_stack) - 1]
                    rets: list[Node] = group_kids(cur, 'returns:')
                    if len(rets) > 0:
                        self.pending = callable_param_clones(rets[0])
                self.desugar_expr(v, pre)
            self.pending = []
            return
        if c == 'If':
            for g in s.groups:
                if g.label == 'branch(test):':
                    if not class_body and len(g.kids) > 0:
                        self.desugar_expr(g.kids[0], pre)
                elif g.label == 'body:' or g.label == 'orelse:':
                    g.kids = self.desugar_body(g.kids, class_body)
            return
        if c == 'While':
            for g in s.groups:
                if g.label == 'cond:':
                    if not class_body and len(g.kids) > 0:
                        self.desugar_expr(g.kids[0], pre)
                elif g.label == 'body:' or g.label == 'orelse:':
                    g.kids = self.desugar_body(g.kids, class_body)
            return
        if c == 'For':
            if not class_body:
                tg: list[Node] = group_kids(s, 'target:')
                it: list[Node] = group_kids(s, 'iter:')
                if len(tg) > 0:
                    self.desugar_expr(tg[0], pre)
                if len(it) > 0:
                    self.desugar_expr(it[0], pre)
            for g in s.groups:
                if g.label == 'body:' or g.label == 'orelse:':
                    g.kids = self.desugar_body(g.kids, class_body)
            return
        if c == 'FunctionDef':
            if not class_body:
                for g in s.groups:
                    if g.label == 'decorator:':
                        for d in g.kids:
                            self.desugar_expr(d, pre)
                self.desugar_arguments(s, pre)
                rets: list[Node] = group_kids(s, 'returns:')
                if len(rets) > 0:
                    self.desugar_expr(rets[0], pre)
            saved: bool = self.allow_range
            self.allow_range = self.allow_range and not body_binds(body_kids(s), 'range')
            self.fn_stack.append(s)
            set_body(s, self.desugar_body(body_kids(s), False))
            self.fn_stack.pop()
            self.allow_range = saved
            return
        if c == 'ClassDef':
            for b in s.kids:
                self.desugar_expr(b, pre)
            for d in s.dec_exprs:
                self.desugar_expr(d, pre)
            fields: dict[str, Node] = {}
            for bs in body_kids(s):
                if node_class(bs) != 'AnnAssign':
                    continue
                tgt: Node = first_kid(bs, 'target:')
                if node_class(tgt) == 'Name':
                    fields[name_of(tgt)] = first_kid(bs, 'annotation:')
            self.class_fields.append(fields)
            set_body(s, self.desugar_body(body_kids(s), True))
            self.class_fields.pop()
            return
        if c == 'Try':
            for g in s.groups:
                if g.label == 'body:' or g.label == 'finally:':
                    g.kids = self.desugar_body(g.kids, class_body)
                elif g.label.startswith('except '):
                    g.kids = self.desugar_body(g.kids, class_body)
            return
        if c == 'With':
            for k in s.kids:
                self.desugar_expr(k, pre)
            set_group_kids(s, '', self.desugar_body(group_kids(s, ''), class_body))
            return
        if c == 'Raise':
            for k in s.kids:
                self.desugar_expr(k, pre)
            return
        if c == 'Assert':
            if len(s.kids) > 0:
                self.desugar_expr(s.kids[0], pre)
            return
        if c == 'Delete':
            for k in s.kids:
                self.desugar_expr(k, pre)
            return
        if c == 'Match':
            if len(s.kids) > 0:
                self.desugar_expr(s.kids[0], pre)
            for g in s.groups:
                g.kids = self.desugar_body(g.kids, class_body)
            return
        return

    def desugar_expr(self, e: Node, pre: list[Node]) -> None:
        c: str = node_class(e)
        if c == 'Lambda':
            self.desugar_lambda(e, e, pre)
            return
        if c == 'Constant' or c == 'Name':
            return
        if c == 'Go':
            self.desugar_expr(e.kids[0], pre)
            return
        if c == 'FormattedValue':
            for g in e.groups:
                for k in g.kids:
                    self.desugar_expr(k, pre)
            return
        if c == 'JoinedStr' or c == 'List' or c == 'Tuple' or c == 'Set':
            for k in e.kids:
                self.desugar_expr(k, pre)
            return
        if c == 'Dict':
            for g in e.groups:
                if g.label == 'key:':
                    for k in g.kids:
                        self.desugar_expr(k, pre)
            for g in e.groups:
                if g.label == 'value:':
                    for k in g.kids:
                        self.desugar_expr(k, pre)
            return
        if c == 'BinOp':
            self.desugar_expr(e.kids[0], pre)
            self.desugar_expr(e.kids[1], pre)
            return
        if c == 'UnaryOp':
            self.desugar_expr(e.kids[0], pre)
            return
        if c == 'BoolOp' or c == 'Compare':
            for k in e.kids:
                self.desugar_expr(k, pre)
            return
        if c == 'Call':
            self.desugar_call(e, pre)
            return
        if c == 'Slice':
            for g in e.groups:
                if len(g.kids) > 0:
                    self.desugar_expr(g.kids[0], pre)
            new_groups: list[Group] = []
            for g in e.groups:
                if len(g.kids) > 0 and is_none_const(g.kids[0]):
                    continue
                new_groups.append(g)
            e.groups = new_groups
            return
        if c == 'Subscript':
            self.desugar_subscript(e, pre)
            return
        if c == 'Attribute':
            self.desugar_expr(e.kids[0], pre)
            return
        if c == 'Comprehension':
            for g in e.groups:
                for k in g.kids:
                    self.desugar_expr(k, pre)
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
            els2: list[Node] = group_kids(e, 'elt:')
            if len(els2) > 0:
                self.desugar_expr(els2[0], pre)
            for g in e.kids:
                self.desugar_expr(g, pre)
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
            if len(e.kids) > 0:
                self.desugar_expr(e.kids[0], pre)
            i2: int = 1
            while i2 < len(e.kids):
                self.desugar_expr(e.kids[i2], pre)
                i2 += 1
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
            key2: Node = first_kid(e, 'key:')
            val2: Node = first_kid(e, 'value:')
            if not is_empty(key2):
                self.desugar_expr(key2, pre)
            if not is_empty(val2):
                self.desugar_expr(val2, pre)
            for g in e.kids:
                self.desugar_expr(g, pre)
            return
        if c == 'IfExp':
            for g in e.groups:
                for k in g.kids:
                    self.desugar_expr(k, pre)
            return
        if c == 'Starred' or c == 'Await' or c == 'YieldFrom':
            if len(e.kids) > 0:
                self.desugar_expr(e.kids[0], pre)
            return
        if c == 'NamedExpr':
            self.desugar_expr(e.kids[0], pre)
            self.desugar_expr(e.kids[1], pre)
            return
        if c == 'Yield':
            if len(e.kids) > 0:
                self.desugar_expr(e.kids[0], pre)
            return
        return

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
        for d in l.defaults:
            self.desugar_expr(d, pre)
        for d in l.kw_defaults:
            self.desugar_expr(d, pre)
        ret: Node = mk_bin('Return', [l.kids[0]])
        # 合成 return 语句的行 = lambda 行（stage0 的语句级 mark/cleanup 行注记）。
        ret.line = l.line
        self.lambda_id += 1
        fname: str = '__pyadamas$lambda_' + str(self.lambda_id)
        fn: Node = Node()
        fn.kind = 'FUNCDEF'
        # 合成函数的源码行 = lambda 表达式行（stage0 lower 的形参序言/mark 行注记
        # 取 def 行；不设则 lower 期沿用上一条语句的行号）。
        fn.line = l.line
        fn.head = 'FunctionDef(' + fname + ')'
        fn.args_info = args_info
        fn.params = format_params(args_info)
        # 合成 FUNCDEF 必须带上 lambda 的默认值（与 class_body_lambda 同口径），
        # 否则函数值调用点无法按定义体补默认实参。必须在 copy_node(slot, ...) 前取。
        fn.defaults = l.defaults
        fn.kw_defaults = l.kw_defaults
        fn.groups = [mk_group('body:', [ret])]
        set_body(fn, self.desugar_body(body_kids(fn), False))
        pre.append(fn)
        copy_node(slot, mk_name(fname))

    def desugar_call(self, e: Node, pre: list[Node]) -> None:
        funcs: list[Node] = group_kids(e, 'func:')
        if len(funcs) != 1:
            return
        func: Node = funcs[0]
        self.desugar_expr(func, pre)
        args: list[Node] = group_kids(e, 'args:')
        # An annotation lookup is only observable for a lambda argument.
        fun_name: str = ""
        if node_class(func) == 'Name':
            fun_name = name_of(func)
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
            if g.label.startswith('keyword'):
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
        if node_class(fn) != 'Name' or name_of(fn) != 'slice':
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
        if node_class(ann) != 'Name' or name_of(ann) != 'big':
            return
        state: FoldState = FoldState()
        fv: FoldVal = fold_int_const(val, state)
        if fv.st == 2:
            if state.dec != '':
                set_one(s, 'value:', leaf('Constant(big ' + state.dec + ')'))
            return
        if fv.st == 1:
            v: big = fv.val
            if v < 0:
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
        fn.groups = [mk_group('body:', body)]
        set_body(fn, self.desugar_body(body_kids(fn), False))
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
        if node_class(fn) != 'Name' or name_of(fn) != 'range':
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
                return name_of(f)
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
        if name_of(head) == 'dataclass':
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
        rec.name = name_of(tgt)
        rec.stmt = bst
        rec.ann = first_kid(bst, 'annotation:')
        rec.val = first_kid(bst, 'value:')
        if has_group(bst, 'value:'):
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
            rec.factory = name_of(fv)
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
