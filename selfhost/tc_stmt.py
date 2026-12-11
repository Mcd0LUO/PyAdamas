    # ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
    # 本文件：tc_stmt.py —— selfhost/typecheck.py 第 3/5 段（原行 2242-3409，按原行序纯文本切片，无逻辑改动）。
    # 顺序契约：typecheck.py → tc_decl.py → tc_stmt.py → tc_expr.py → tc_main.py（L4/L5 拼合层模块）（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
    # 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
    # ── R43-SPLIT-HEADER 结束 ──
    def scan_walrus(self, n: Node) -> None:
        if n.kind == 'BIN' and n.head == 'NamedExpr':
            nms: list[str] = []
            if len(n.kids) > 0:
                self.target_names(n.kids[0], nms)
            for nmw in nms:
                self.bind_scope(nmw, t_unknown())
        if n.kind == 'LAMBDA':
            return
        for g in n.groups:
            for kid in g.kids:
                self.scan_walrus(kid)
        for kid2 in n.kids:
            self.scan_walrus(kid2)

    def target_names(self, n: Node, out: list[str]) -> None:
        if n.kind == 'LEAF' and n.head.startswith('Name('):
            out.append(harg(n.head))
            return
        if n.kind == 'SEQ' and (n.head == 'Tuple' or n.head == 'List'):
            for kid in n.kids:
                self.target_names(kid, out)
            return
        if n.kind == 'BIN' and n.head == 'Starred':
            if len(n.kids) > 0:
                self.target_names(n.kids[0], out)
            return
        if n.kind == 'BIN' and n.head == 'NamedExpr':
            if len(n.kids) > 0:
                self.target_names(n.kids[0], out)
            return

    def parse_sig(self, st: Node) -> FuncSig:
        sig: FuncSig = FuncSig()
        sig.name = strip_async_name(harg(st.head))
        sig.line = st.line
        entries: list[str] = []
        parts: list[str] = st.params.split(' ')
        for p in parts:
            if len(p) > 0:
                entries.append(p)
        anns: list[Node] = st.pannot
        kinds: list[str] = st.labels
        di: int = 0
        ki: int = 0
        i: int = 0
        while i < len(entries):
            e: str = entries[i]
            kind: str = ''
            if i < len(kinds):
                kind = kinds[i]
            an: Node = Node()
            if i < len(anns):
                an = anns[i]
            ty: Ty = self.conv_ann(an)
            if e.endswith('/'):
                pn: str = e[:len(e) - 1]
                sig.pos_names.append(pn)
                sig.pos_tys.append(ty)
                flag: int = 0
                if kind == 'posd':
                    sig.pos_defs.append(1)
                    if di < len(st.defaults):
                        if infer_lit_ty(st.defaults[di]).k == 'float':
                            flag = 1
                    di += 1
                else:
                    sig.pos_defs.append(0)
                sig.pos_deff.append(flag)
                sig.posonly += 1
            elif e.startswith('**'):
                sig.has_kwarg = 1
                sig.kwarg_ty = ty
            elif e.startswith('*'):
                sig.has_vararg = 1
                sig.vararg_ty = ty
            elif kind == 'kw' or kind == 'kwd':
                sig.kw_names.append(e)
                sig.kw_tys.append(ty)
                flag2: int = 0
                if kind == 'kwd':
                    sig.kw_defs.append(1)
                    if ki < len(st.kw_defaults):
                        if infer_lit_ty(st.kw_defaults[ki]).k == 'float':
                            flag2 = 1
                    ki += 1
                else:
                    sig.kw_defs.append(0)
                sig.kw_deff.append(flag2)
            else:
                marker: int = e.find(':<annot>')
                pe: str = e
                if marker >= 0:
                    pe = e[:marker]
                sig.pos_names.append(pe)
                sig.pos_tys.append(ty)
                flag3: int = 0
                if kind == 'posd':
                    sig.pos_defs.append(1)
                    if di < len(st.defaults):
                        if infer_lit_ty(st.defaults[di]).k == 'float':
                            flag3 = 1
                    di += 1
                else:
                    sig.pos_defs.append(0)
                sig.pos_deff.append(flag3)
            i += 1
        for g in st.groups:
            if g.label == 'returns:':
                sig.has_ret = 1
                sig.ret = self.conv_ann(g.kids[0])
            if g.label == 'body:':
                for bst in g.kids:
                    if self.has_yield(bst) == 1:
                        if sig.ret.k != 'gen':
                            sig.has_ret = 0
                            sig.ret = t_unknown()
        return sig


    # ────────── 语句 ──────────
    # ────────── R31: match 模式检查 ──────────
    def check_match(self, st: Node) -> None:
        i: int = 0
        while i < len(st.patterns):
            line: int = st.line
            if i < len(st.pat_lines):
                line = st.pat_lines[i]
            pp: Pat = Pat()
            parsed: int = 0
            try:
                ptoks: list[Tok] = pat_tokens(st.patterns[i])
                pp = PatParser(ptoks).parse_pat()
                parsed = 1
            except ValueError:
                if self.err_seen == 1:
                    raise
            if parsed == 1:
                self.check_pat(pp, line)
            i += 1

    def check_pat(self, p: Pat, line: int) -> None:
        k: str = p.kind
        if k == 'or':
            base: list[str] = []
            pat_names(p.kids[0], base)
            base = pat_uniq(base)
            bad: int = 0
            m: int = 1
            while m < len(p.kids):
                cur: list[str] = []
                pat_names(p.kids[m], cur)
                cur = pat_uniq(cur)
                if pat_set_eq(base, cur) == 0:
                    bad = 1
                m += 1
            if bad == 1:
                self.fail(line, 'alternative patterns bind different names')
                return
            for kid in p.kids:
                self.check_pat(kid, line)
            return
        if k == 'map':
            j: int = 0
            while j < len(p.keys):
                c: int = 0
                t: int = 0
                while t < len(p.keys):
                    if p.keys[t] == p.keys[j]:
                        c += 1
                    t += 1
                if c > 1:
                    self.fail(line, 'mapping pattern checks duplicate key')
                    return
                j += 1
            for kid2 in p.kids:
                self.check_pat(kid2, line)
            return
        if k == 'class':
            if p.npos > 0:
                self.check_class_pat(p, line)
            for kid3 in p.kids:
                self.check_pat(kid3, line)
            return
        for kid4 in p.kids:
            self.check_pat(kid4, line)

    def check_class_pat(self, p: Pat, line: int) -> None:
        nm: str = p.name
        if nm.find('.') >= 0:
            return
        ci: ClassInfo = self.find_class(nm)
        if ci.name == '':
            return
        if ci.uncertain == 1 or ci.unknown_base == 1:
            return
        if ci.is_dc == 1:
            return
        if self.class_has_attr(ci, '__match_args__') == 1:
            return
        self.fail(line, q(nm) + ' has no __match_args__ for positional patterns')

    # ────────── R31: 未标注函数单态推断 ──────────

    # ────────── R31: 方法默认值 float 槽与 override 的兼容性 ──────────
    def check_method_default_use(self, m: MethodInfo, msig: FuncSig, arg_tys: list[Ty], nkw: int, line: int) -> None:
        if nkw > 0:
            return
        ssig: FuncSig = msig
        if m.kind == 'inst' or m.kind == 'class':
            ssig = self.strip_self_sig(msig)
        elif m.kind != 'static':
            return
        hit: int = 0
        i: int = len(arg_tys)
        while i < len(ssig.pos_names):
            if i < len(ssig.pos_defs) and i < len(ssig.pos_deff):
                if ssig.pos_defs[i] == 1 and ssig.pos_deff[i] == 1:
                    hit = 1
            i += 1
        k: int = 0
        while k < len(ssig.kw_names):
            if k < len(ssig.kw_defs) and k < len(ssig.kw_deff):
                if ssig.kw_defs[k] == 1 and ssig.kw_deff[k] == 1:
                    hit = 1
            k += 1
        if hit == 0:
            return
        self.check_method_float_defaults(m, line)

    def check_method_float_defaults(self, m: MethodInfo, line: int) -> None:
        owner: str = m.owner
        if owner == '':
            return
        if self.find_class(owner).name == '':
            return
        for c in self.classes:
            if c.name == owner:
                continue
            rel: int = 0
            if self.class_is_sub(c.name, owner) == 1:
                rel = 1
            elif self.class_is_sub(owner, c.name) == 1:
                rel = 1
            if rel == 0:
                continue
            m3: MethodInfo = self.class_method(c, m.name)
            if m3.name == '':
                continue
            if m3.owner == owner:
                continue
            if m3.kind != 'inst' and m3.kind != 'class':
                continue
            if self.sig_slots_diff(m.sig, m3.sig) == 1:
                self.fail(m.sig.line, "default of " + q(owner + '.' + m.name) + " infers float slots incompatible with override " + q(c.name + '.' + m.name) + "; use compatible parameter annotations")

    def class_is_sub(self, child: str, base: str) -> int:
        ci: ClassInfo = self.find_class(child)
        if ci.name == '':
            return 0
        for b in ci.bases:
            if b == base:
                return 1
            if self.class_is_sub(b, base) == 1:
                return 1
        return 0

    def sig_slots_diff(self, a: FuncSig, b: FuncSig) -> int:
        if len(a.pos_tys) != len(b.pos_tys):
            return 1
        if len(a.kw_tys) != len(b.kw_tys):
            return 1
        i: int = 0
        while i < len(a.pos_tys):
            af: int = 0
            if a.pos_tys[i].k == 'float':
                af = 1
            if i < len(a.pos_defs) and i < len(a.pos_deff):
                if a.pos_defs[i] == 1 and a.pos_deff[i] == 1:
                    af = 1
            bf: int = 0
            if b.pos_tys[i].k == 'float':
                bf = 1
            if af != bf:
                return 1
            i += 1
        k: int = 0
        while k < len(a.kw_tys):
            af2: int = 0
            if a.kw_tys[k].k == 'float':
                af2 = 1
            if k < len(a.kw_defs) and k < len(a.kw_deff):
                if a.kw_defs[k] == 1 and a.kw_deff[k] == 1:
                    af2 = 1
            bf2: int = 0
            if b.kw_tys[k].k == 'float':
                bf2 = 1
            if af2 != bf2:
                return 1
            k += 1
        return 0

    def infer_untyped(self, stmts: list[Node]) -> None:
        fns: list[UntypedFn] = []
        for st in stmts:
            if st.kind == 'FUNCDEF':
                uf: UntypedFn = self.infer_collect_fn(st)
                if uf.name != '':
                    fns.append(uf)
        if len(fns) == 0:
            return
        for st2 in stmts:
            self.infer_walk_node(st2, 0, fns)
        self.infer_ret_types(fns)

    def infer_collect_fn(self, st: Node) -> UntypedFn:
        uf: UntypedFn = UntypedFn()
        if st.head.endswith(' async'):
            return uf
        decorated: int = 0
        if len(st.groups) > 0 and st.groups[0].label == 'decorator:':
            decorated = 1
        if decorated == 1:
            return uf
        uf.name = strip_async_name(harg(st.head))
        uf.node = st
        ai: list[ArgRec] = st.args_info
        labels: list[str] = st.labels
        di: int = 0
        ki: int = 0
        i: int = 0
        nfree: int = 0
        while i < len(ai):
            a: ArgRec = ai[i]
            kind: str = ''
            if i < len(labels):
                kind = labels[i]
            ispos: int = 0
            if a.kind == 'posonly' or a.kind == 'arg':
                ispos = 1
            elif a.kind != 'kwonly':
                i += 1
                continue
            p: InferredParam = InferredParam()
            p.name = a.name
            if a.ann.kind != '':
                p.annotated = 1
            else:
                nfree += 1
            if kind == 'posd':
                p.has_default = 1
                if di < len(st.defaults):
                    p.default_ty = infer_lit_ty(st.defaults[di])
                di += 1
            elif kind == 'kwd':
                p.has_default = 1
                if ki < len(st.kw_defaults):
                    p.default_ty = infer_lit_ty(st.kw_defaults[ki])
                ki += 1
            uf.params.append(p)
            i += 1
        if nfree == 0:
            return UntypedFn()
        return uf

    def infer_walk_node(self, n: Node, line: int, fns: list[UntypedFn]) -> None:
        if n.line > 0:
            line = n.line
        if n.kind == 'CALL':
            self.infer_process_call(n, line, fns)
        for kid in n.kids:
            self.infer_walk_node(kid, line, fns)
        for g in n.groups:
            for kid2 in g.kids:
                self.infer_walk_node(kid2, line, fns)

    def infer_process_call(self, n: Node, line: int, fns: list[UntypedFn]) -> None:
        fnode: Node = Node()
        arg_nodes: list[Node] = []
        kw_names: list[str] = []
        kw_nodes: list[Node] = []
        star: int = 0
        for g in n.groups:
            if g.label == 'func:' and len(g.kids) > 0:
                fnode = g.kids[0]
            elif g.label == 'args:':
                for kid in g.kids:
                    arg_nodes.append(kid)
            elif g.label == 'keyword **:':
                star = 1
            elif g.label.startswith('keyword '):
                kw_names.append(g.label[8:len(g.label) - 1])
                if len(g.kids) > 0:
                    kw_nodes.append(g.kids[0])
                else:
                    star = 1
        if fnode.kind != 'LEAF' or not fnode.head.startswith('Name('):
            return
        fn: UntypedFn = infer_find(fns, harg(fnode.head))
        if fn.name == '':
            return
        fname: str = fn.name
        fn.ncalls += 1
        if star == 1:
            # *args / **kwargs 调用点证据不完整：禁止用别的调用点回填返回类型。
            fn.all_calls_typed = 0
            return
        i: int = 0
        while i < len(arg_nodes):
            an: Node = arg_nodes[i]
            if an.kind == 'BIN' and an.head == 'Starred':
                fn.all_calls_typed = 0
                return
            aty: Ty = infer_lit_ty(an)
            if aty.k == 'unknown':
                fn.all_calls_typed = 0
            if i < len(fn.params):
                self.infer_apply(fn.params[i], aty, 0, fname, line)
            i += 1
        j: int = 0
        while j < len(kw_names):
            kty: Ty = infer_lit_ty(kw_nodes[j])
            if kty.k == 'unknown':
                fn.all_calls_typed = 0
            pi: int = infer_param_idx(fn, kw_names[j])
            if pi >= 0:
                self.infer_apply(fn.params[pi], kty, 0, fname, line)
            j += 1
        k: int = len(arg_nodes)
        while k < len(fn.params):
            p: InferredParam = fn.params[k]
            if p.has_default == 1 and str_list_has(kw_names, p.name) == 0:
                self.infer_apply(p, p.default_ty, 1, fname, line)
            k += 1

    def infer_apply(self, p: InferredParam, ev: Ty, is_def: int, fname: str, line: int) -> None:
        if p.annotated == 1:
            return
        kind: str = ''
        if ev.k == 'float':
            kind = 'float'
        elif ev.k == 'int' or ev.k == 'bool' or ev.k == 'str' or ev.k == 'bytes':
            kind = 'other'
        elif ev.k == 'none':
            if is_def == 1:
                kind = 'none_def'
            else:
                kind = 'none_arg'
        else:
            return
        msg: str = 'argument ' + q(p.name) + ' of ' + q(fname) + ' is used with both float and non-float values; annotate the parameter type'
        if kind == 'float':
            if p.state == 'other' or p.state == 'none':
                self.fail(line, msg)
            p.state = 'float'
            return
        if kind == 'other':
            if p.state == 'float':
                self.fail(line, msg)
            if p.state == '' or p.state == 'other':
                if p.state == 'other' and p.other_multi == 0:
                    if p.other_ty.k != ev.k:
                        p.other_multi = 1
                else:
                    p.other_ty = ev
                p.state = 'other'
            return
        if kind == 'none_def':
            if p.state == 'float':
                self.fail(line, msg)
            if p.state == '':
                p.state = 'none'
            return
        # 显式 None 实参：stage0 同样记 omitted_none；已单态成 float 的形参与
        # None 的表示不同（None == +0.0 位模式），按混用报错。
        if p.state == 'float':
            self.fail(line, msg)
        if p.state == '':
            p.state = 'none'

    def infer_param_ty(self, p: InferredParam) -> Ty:
        if p.state == 'float':
            return Ty('float')
        if p.state == 'other' and p.other_multi == 0:
            return p.other_ty
        return t_unknown()

    def infer_ret_types(self, fns: list[UntypedFn]) -> None:
        rounds: int = 0
        while rounds < 3:
            changed: int = 0
            for fn in fns:
                if fn.filled == 1 or fn.ncalls == 0 or fn.all_calls_typed == 0:
                    continue
                sig: FuncSig = self.find_func(fn.name)
                if sig.name == '' or sig.has_ret == 1:
                    continue
                body: list[Node] = []
                for g in fn.node.groups:
                    if g.label == 'body:':
                        body = g.kids
                if len(body) == 0:
                    continue
                if self.has_yield_in(body) == 1:
                    continue
                if self.terminates(body[len(body) - 1]) == 0:
                    continue
                names: list[str] = []
                tys: list[Ty] = []
                for p in fn.params:
                    names.append(p.name)
                    tys.append(self.infer_param_ty(p))
                rt: Ty = self.infer_body_ret(body, names, tys, fns)
                if rt.k != 'unknown' and rt.k != 'none':
                    fn.ret_ty = rt
                    fn.filled = 1
                    sig.has_ret = 1
                    sig.ret = rt
                    changed = 1
            if changed == 0:
                break
            rounds += 1

    def infer_body_ret(self, body: list[Node], names: list[str], tys: list[Ty], fns: list[UntypedFn]) -> Ty:
        rets: list[Node] = []
        for st in body:
            self.infer_collect_rets(st, rets)
        if len(rets) == 0:
            return t_unknown()
        out: Ty = t_unknown()
        first: int = 1
        for r in rets:
            rt: Ty = Ty('none')
            if len(r.kids) > 0:
                k0: Node = r.kids[0]
                if k0.kind == 'SEQ' and k0.head == 'Tuple':
                    items: list[Ty] = []
                    for ik in k0.kids:
                        it2: Ty = self.infer_expr(ik, names, tys, fns)
                        if it2.k == 'unknown':
                            items = []
                            break
                        items.append(it2)
                    if len(items) == 0:
                        return t_unknown()
                    rt = t_tuple(items)
                else:
                    rt = self.infer_expr(k0, names, tys, fns)
            if rt.k == 'unknown':
                return t_unknown()
            if first == 1:
                out = rt
                first = 0
            else:
                out = join_ty(out, rt)
                if out.k == 'unknown':
                    return t_unknown()
        return out

    def infer_collect_rets(self, n: Node, out: list[Node]) -> None:
        k: str = n.kind
        if k == 'FUNCDEF' or k == 'LAMBDA' or k == 'CLASSDEF':
            return
        if k == 'BIN' and n.head == 'Return':
            out.append(n)
            return
        for kid in n.kids:
            self.infer_collect_rets(kid, out)
        for g in n.groups:
            for kid2 in g.kids:
                self.infer_collect_rets(kid2, out)

    def infer_expr(self, n: Node, names: list[str], tys: list[Ty], fns: list[UntypedFn]) -> Ty:
        k: str = n.kind
        if k == 'LEAF':
            h: str = n.head
            if h.startswith('Name('):
                idx: int = str_list_idx(names, harg(h))
                if idx >= 0:
                    return tys[idx]
                return t_unknown()
            if h.startswith('Constant('):
                return infer_lit_ty(n)
            return t_unknown()
        if k == 'SEQ':
            if n.head == 'Tuple':
                items: list[Ty] = []
                for kid in n.kids:
                    it: Ty = self.infer_expr(kid, names, tys, fns)
                    if it.k == 'unknown':
                        return t_unknown()
                    items.append(it)
                return t_tuple(items)
            if n.head == 'List' or n.head == 'Set':
                if len(n.kids) == 0:
                    return t_unknown()
                et: Ty = self.infer_expr(n.kids[0], names, tys, fns)
                if et.k == 'unknown':
                    return t_unknown()
                i: int = 1
                while i < len(n.kids):
                    it2: Ty = self.infer_expr(n.kids[i], names, tys, fns)
                    if it2.k == 'unknown':
                        return t_unknown()
                    et = join_ty(et, it2)
                    if et.k == 'unknown':
                        return t_unknown()
                    i += 1
                if n.head == 'List':
                    return t_list(et)
                return t_set(et)
            return t_unknown()
        if k == 'BIN':
            if n.head.startswith('BinOp('):
                op: str = harg(n.head)
                if len(n.kids) != 2:
                    return t_unknown()
                lt: Ty = self.infer_expr(n.kids[0], names, tys, fns)
                rt2: Ty = self.infer_expr(n.kids[1], names, tys, fns)
                if lt.k == 'unknown' or rt2.k == 'unknown':
                    return t_unknown()
                if is_num_kind(lt.k) == 1 and is_num_kind(rt2.k) == 1:
                    return join_ty(lt, rt2)
                if op == '+' and lt.k == 'str' and rt2.k == 'str':
                    return Ty('str')
                return t_unknown()
            if n.head == 'UnaryOp(-)' or n.head == 'UnaryOp(+)' or n.head == 'UnaryOp(~)':
                if len(n.kids) == 0:
                    return t_unknown()
                ut: Ty = self.infer_expr(n.kids[0], names, tys, fns)
                if is_num_kind(ut.k) == 1:
                    return ut
                return t_unknown()
            return t_unknown()
        if k == 'CALL':
            for g in n.groups:
                if g.label == 'func:' and len(g.kids) > 0:
                    fe: Node = g.kids[0]
                    if fe.kind == 'LEAF' and fe.head.startswith('Name('):
                        cf: UntypedFn = infer_find(fns, harg(fe.head))
                        if cf.name != '' and cf.filled == 1:
                            return cf.ret_ty
            return t_unknown()
        return t_unknown()

    def check_stmts(self, stmts: list[Node]) -> None:
        for st in stmts:
            self.check_stmt(st)

    def check_stmt(self, st: Node) -> None:
        self.cur_line = st.line
        k: str = st.kind
        if k == 'FUNCDEF':
            if self.in_function == 0:
                self.check_funcdef(st)
            return
        if k == 'CLASSDEF':
            self.check_classdef(st)
            return
        if k == 'STRUCTDEF':
            if self.in_function == 1:
                self.fail(st.line, "'struct' is only allowed at module top level")
            return
        if k == 'MATCH':
            self.check_match(st)
            return
        if k == 'IF':
            conds: list[Node] = []
            bodies: list[list[Node]] = []
            orelse: list[Node] = []
            gi: int = 0
            while gi < len(st.groups):
                g: Group = st.groups[gi]
                if g.label.startswith('branch(test):'):
                    cond: Node = Node()
                    if len(g.kids) > 0:
                        cond = g.kids[0]
                        self.lenient_none += 1
                        self.cur_line = st.line
                        self.expr_ty(g.kids[0])
                        self.lenient_none -= 1
                    gi += 1
                    if gi < len(st.groups) and st.groups[gi].label == 'body:':
                        conds.append(cond)
                        bodies.append(st.groups[gi].kids)
                        gi += 1
                else:
                    if g.label == 'orelse:':
                        orelse = g.kids
                    gi += 1
            self.exec_if(st, conds, bodies, orelse)
            return
        if k == 'WHILE':
            cond_w: Node = Node()
            for g2 in st.groups:
                if g2.label == 'cond:':
                    self.cur_line = st.line
                    if len(g2.kids) > 0:
                        cond_w = g2.kids[0]
                        self.lenient_none += 1
                        self.expr_ty(g2.kids[0])
                        self.lenient_none -= 1
                elif g2.label == 'body:':
                    self.loop_depth += 1
                    mark_w: int = len(self.narrow_stack)
                    self.narrow_cond(cond_w, 1)
                    self.check_block(g2.kids)
                    self.restore_narrow(mark_w)
                    self.loop_depth -= 1
                elif g2.label == 'orelse:':
                    self.check_block(g2.kids)
            return
        if k == 'FOR':
            iter_ty: Ty = t_unknown()
            for g3a in st.groups:
                if g3a.label == 'iter:':
                    self.cur_line = st.line
                    if len(g3a.kids) > 0:
                        iter_ty = self.expr_ty(g3a.kids[0])
            et: Ty = self.iter_elem(iter_ty, st.line)
            for g3b in st.groups:
                if g3b.label == 'target:':
                    for kid in g3b.kids:
                        self.bind_target(kid, et)
            for g4 in st.groups:
                if g4.label == 'body:':
                    self.loop_depth += 1
                    self.check_block(g4.kids)
                    self.loop_depth -= 1
                elif g4.label == 'orelse:':
                    self.check_block(g4.kids)
            return
        if k == 'TRY':
            for g5 in st.groups:
                lab: str = g5.label
                if lab.startswith('except ') and lab != 'except :':
                    en: str = lab[7:len(lab) - 1]
                    if len(en) > 0:
                        self.bind_scope(en, Ty('exc'))
                self.check_block(g5.kids)
            for stde in st.elsebody:
                self.check_stmt(stde)
            return
        if k == 'WITH':
            for kidw in st.kids:
                self.expr_ty(kidw)
            for wname in st.labels:
                self.bind_scope(wname, t_unknown())
            self.lenient_undef += 1
            for g6 in st.groups:
                self.check_block(g6.kids)
            self.lenient_undef -= 1
            return
        if k == 'LABELED':
            self.check_labeled_stmt(st)
            return
        if k == 'BIN':
            h: str = st.head
            if h == 'Return':
                self.check_return(st)
                return
            if h == 'Raise':
                for kidr in st.kids:
                    self.expr_ty(kidr)
                return
            if h == 'Assert':
                self.lenient_none += 1
                for kidr2 in st.kids:
                    self.expr_ty(kidr2)
                self.lenient_none -= 1
                return
            if h == 'Delete':
                for kd in st.kids:
                    self.check_delete_target(kd)
                return
            if h == 'ExprStmt':
                if len(st.kids) > 0:
                    self.expr_ty(st.kids[0])
                return
            return
        if k == 'LEAF':
            h2: str = st.head
            if h2.startswith('Nonlocal '):
                rest_nl: str = h2[9:]
                for nn in rest_nl.split(' '):
                    if len(nn) == 0:
                        continue
                    found_nl: int = 0
                    si_nl: int = 1
                    while si_nl < len(self.scopes) - 1:
                        v_nl: Var = self.find_in(self.scopes[si_nl], nn)
                        if v_nl.name != '':
                            found_nl = 1
                            break
                        si_nl += 1
                    if found_nl == 0:
                        self.fail(st.line, "no binding for nonlocal '" + nn + "' found")
                return
            if h2 == 'Break' or h2 == 'Continue':
                if self.loop_depth == 0:
                    self.fail(st.line, "'" + h2.lower() + "' outside loop")
                return
            if h2.startswith('Import ') or h2.startswith('ImportFrom(') or h2.startswith('CImport '):
                if h2.startswith('CImport ') and self.in_function == 1:
                    self.fail(st.line, "cimport is only allowed at module top level")
                self.register_import(st)
                return
            return

    def bind_target(self, n: Node, ty: Ty) -> None:
        if n.kind == 'LEAF' and n.head.startswith('Name('):
            self.bind_scope(harg(n.head), ty)
            return
        if n.kind == 'SEQ' and (n.head == 'Tuple' or n.head == 'List'):
            if ty.k == 'tuple' and len(ty.elems) == len(n.kids):
                i: int = 0
                while i < len(n.kids):
                    self.bind_target(n.kids[i], ty.elems[i])
                    i += 1
                return
            if ty.k == 'list':
                for kid2 in n.kids:
                    self.bind_target(kid2, ty.elems[0])
                return
            for kid3 in n.kids:
                self.bind_target(kid3, t_unknown())
            return
        if n.kind == 'BIN' and n.head == 'Starred':
            if len(n.kids) > 0:
                self.bind_target(n.kids[0], t_unknown())
            return

    def check_labeled_stmt(self, st: Node) -> None:
        h: str = st.head
        if h == 'Assign':
            vty: Ty = t_unknown()
            for g in st.groups:
                if g.label == 'value:':
                    if len(g.kids) > 0:
                        vty = self.expr_ty(g.kids[0])
            for g2 in st.groups:
                if g2.label == 'target:':
                    for kid in g2.kids:
                        self.cur_line = st.line
                        self.check_assign_target(kid, vty)
            return
        if h == 'AnnAssign':
            self.check_annassign(st)
            return
        if h.startswith('AugAssign('):
            self.check_augassign(st)
            return

    def check_annassign(self, st: Node) -> None:
        tgt: Node = Node()
        ann: Node = Node()
        val: Node = Node()
        has_val: int = 0
        for g in st.groups:
            if g.label == 'target:' and len(g.kids) > 0:
                tgt = g.kids[0]
            elif g.label == 'annotation:' and len(g.kids) > 0:
                ann = g.kids[0]
            elif g.label == 'value:' and len(g.kids) > 0:
                val = g.kids[0]
                has_val = 1
        self.cur_line = st.line
        annty: Ty = self.conv_ann(ann)
        vty: Ty = t_unknown()
        if has_val == 1:
            vty = self.expr_ty(val)
            self.check_container_lit(annty, val, st.line)
        if tgt.kind == 'LEAF' and tgt.head.startswith('Name('):
            name: str = harg(tgt.head)
            sc: list[Var] = self.cur_scope()
            v: Var = self.find_in(sc, name)
            if v.name != '' and v.declared == 1:
                if assignable(v.ty, annty) == 0:
                    self.fail(st.line, "cannot assign '" + ty_name(annty) + "' to '" + ty_name(v.ty) + "' variable '" + name + "' (annotated at line " + str(v.decl_line) + ")")
            if has_val == 1:
                if assignable(annty, vty) == 0:
                    self.fail(st.line, "annotated as '" + ty_name(annty) + "' but assigned '" + ty_name(vty) + "'")
            if v.name != '':
                v.ty = annty
                v.decl_ty = annty
                v.declared = 1
                v.decl_line = st.line
                v.deleted = 0
            else:
                nv: Var = Var(name)
                nv.ty = annty
                nv.decl_ty = annty
                nv.declared = 1
                nv.decl_line = st.line
                sc.append(nv)
            return
        self.check_assign_target(tgt, vty)

    def check_container_lit(self, annty: Ty, val: Node, line: int) -> None:
        # 注解为定宽整数元素的容器 + 字面量容器：逐元素做区间检查。
        et: Ty = t_unknown()
        if annty.k == 'list' or annty.k == 'set':
            if len(annty.elems) > 0:
                et = annty.elems[0]
        elif annty.k == 'tuple':
            if len(annty.elems) > 0:
                et = annty.elems[0]
        if et.k == 'unknown' or is_ext_kind(et.k) == 0:
            return
        if val.kind != 'SEQ':
            return
        if val.head != 'List' and val.head != 'Tuple' and val.head != 'Set':
            return
        for kid in val.kids:
            if kid.kind == 'BIN' and kid.head == 'Starred':
                return
            kty: Ty = self.expr_ty(kid)
            if kty.k != 'unknown' and assignable(et, kty) == 0:
                self.fail(line, "literal is out of range for '" + et.k + "'")

    def check_assign_target(self, t: Node, vty: Ty) -> None:
        if t.kind == 'LEAF' and t.head.startswith('Name('):
            self.assign_name(harg(t.head), vty)
            return
        if t.kind == 'SEQ' and (t.head == 'Tuple' or t.head == 'List'):
            if vty.k == 'tuple' and len(vty.elems) == len(t.kids):
                i: int = 0
                while i < len(t.kids):
                    self.check_assign_target(t.kids[i], vty.elems[i])
                    i += 1
                return
            if vty.k == 'list':
                for kid in t.kids:
                    self.check_assign_target(kid, vty.elems[0])
                return
            for kid2 in t.kids:
                self.check_assign_target(kid2, t_unknown())
            return
        if t.kind == 'BIN' and t.head == 'Starred':
            if len(t.kids) > 0:
                self.check_assign_target(t.kids[0], t_unknown())
            return
        if t.kind == 'BIN' and t.head.startswith('Attribute('):
            an: str = harg(t.head)
            if len(an) > 0 and an[0] == '.':
                an = an[1:]
            if len(t.kids) > 0:
                bty: Ty = self.base_ty_quiet(t.kids[0])
                if bty.k == 'cfunc':
                    self.fail(self.cur_line, "cannot assign to cimport attribute '" + an + "'")
                if bty.k == 'cmod':
                    if self.cmod_has_func(bty.clsname, an) == 1:
                        self.fail(self.cur_line, "cannot assign to cimport attribute '" + an + "'")
                if bty.k == 'structtime':
                    self.fail(self.cur_line, "'time.struct_time' object is immutable")
                if bty.k == 'class':
                    ci: ClassInfo = self.find_class(bty.clsname)
                    if ci.name != '':
                        m: MethodInfo = self.class_method(ci, an)
                        if m.name != '' and m.kind != 'prop':
                            self.fail(self.cur_line, "cannot assign to method '" + an + "'")
                        f: FieldInfo = self.class_field(ci, an)
                        if f.name != '':
                            if f.ty.k != 'unknown' and vty.k != 'unknown' and assignable(f.ty, vty) == 0:
                                self.fail(self.cur_line, "field '" + an + "' has type '" + ty_name(f.ty) + "', cannot assign '" + ty_name(vty) + "'")
                        elif ci.uncertain == 0 and ci.unknown_base == 0 and ci.has_getattr == 0 and self.class_has_attr(ci, an) == 0:
                            self.fail(self.cur_line, "'" + ci.name + "' object has no attribute '" + an + "'")
            return
        if t.kind == 'BIN' and t.head == 'Subscript':
            self.subscript_assign(t, vty)
            return
        self.expr_ty(t)

    def assign_name(self, name: str, vty: Ty) -> None:
        sc: list[Var] = self.cur_scope()
        v: Var = self.find_in(sc, name)
        if v.name != '':
            if v.declared == 1:
                chk: Ty = v.ty
                if v.decl_ty.k != 'unknown':
                    chk = v.decl_ty
                if chk.k != 'unknown' and assignable(chk, vty) == 0:
                    self.fail(self.cur_line, "cannot assign '" + ty_name(vty) + "' to '" + ty_name(v.ty) + "' variable '" + name + "' (annotated at line " + str(v.decl_line) + ")")
            else:
                if v.ty.k == 'unknown' and vty.k == 'int' and vty.lit_s != '':
                    self.fail(self.cur_line, "integer literal too large for int64")
                if v.ty.k != 'unknown' and assignable(v.ty, vty) == 0:
                    if (v.ty.k == 'float' or vty.k == 'float') and v.dynamic == 0:
                        self.fail(self.cur_line, "variable '" + name + "' holds '" + ty_name(v.ty) + "', cannot rebind to '" + ty_name(vty) + "' (an unannotated variable cannot switch between int and float: the earlier reads keep the old representation; annotate it, e.g. '" + name + ": " + ty_name(vty) + " = ...')")
                v.ty = vty
            v.deleted = 0
            return
        if vty.k == 'int' and vty.lit_s != '':
            self.fail(self.cur_line, "integer literal too large for int64")
        nv: Var = Var(name)
        nv.ty = vty
        sc.append(nv)

    def subscript_assign(self, t: Node, vty: Ty) -> None:
        bty: Ty = t_unknown()
        if len(t.kids) > 0:
            bty = self.expr_ty(t.kids[0])
        if is_ext_kind(bty.k) == 1:
            return
        if is_duck(bty.k) == 1:
            return
        if bty.k == 'cptr':
            return
        if bty.k == 'buffer':
            return
        if bty.k == 'structtime':
            self.fail(self.cur_line, "'time.struct_time' object is immutable")
            return
        if bty.k == 'list':
            if len(t.kids) > 1:
                if self.is_slice_node(t.kids[1]) == 1:
                    return
            e: Ty = bty.elems[0]
            if e.k == 'none':
                return
            if e.k == 'int' and vty.k == 'float' and e.locked == 0:
                return
            if e.k != 'unknown' and vty.k != 'unknown' and assignable(e, vty) == 0:
                self.fail(self.cur_line, "list element type is '" + ty_name(e) + "', got '" + ty_name(vty) + "'")
            return
        if bty.k == 'dict':
            kty: Ty = t_unknown()
            if len(t.kids) > 1:
                kty = self.expr_ty(t.kids[1])
            if kty.k != 'unknown' and kty.k != 'union':
                if assignable(bty.elems[0], kty) == 0:
                    self.fail(self.cur_line, "dict key type is '" + ty_name(bty.elems[0]) + "', got '" + ty_name(kty) + "'")
            vv: Ty = bty.elems[1]
            if vv.k != 'unknown' and vty.k != 'unknown' and assignable(vv, vty) == 0:
                self.fail(self.cur_line, "dict value type is '" + ty_name(vv) + "', got '" + ty_name(vty) + "'")
            return
        if bty.k == 'str' or bty.k == 'bytes':
            self.fail(self.cur_line, "'" + bty.k + "' object does not support item assignment")
            return
        if bty.k == 'range':
            self.fail(self.cur_line, "'range' object does not support item assignment")
            return
        if bty.k == 'unknown' or bty.k == 'union':
            return
        self.fail(self.cur_line, "'" + ty_name(bty) + "' object does not support item assignment")

    def check_augassign(self, st: Node) -> None:
        op: str = harg(st.head)
        if op.endswith('='):
            op = op[:len(op) - 1]
        tgt: Node = Node()
        vty: Ty = t_unknown()
        for g in st.groups:
            if g.label == 'target:' and len(g.kids) > 0:
                tgt = g.kids[0]
            elif g.label == 'value:' and len(g.kids) > 0:
                vty = self.expr_ty(g.kids[0])
        self.cur_line = st.line
        tty: Ty = self.expr_ty(tgt)
        if tty.k == 'tuple':
            self.fail(st.line, "'" + ty_name(tty) + "' does not support in-place operator here; write it out explicitly (e.g. res = a + b)")
        rty: Ty = self.binop_ty(op, tty, vty, st.line)
        if op == '+' and tty.k == 'list':
            rty = tty
        if tgt.kind == 'BIN' and tgt.head == 'Subscript':
            return
        if tgt.kind == 'LEAF' and tgt.head.startswith('Name('):
            sc: list[Var] = self.cur_scope()
            av: Var = self.find_in(sc, harg(tgt.head))
            if av.name != '' and av.declared == 0:
                av.ty = rty
                av.deleted = 0
                return
        self.check_assign_target(tgt, rty)

    def check_delete_target(self, t: Node) -> None:
        if t.kind == 'LEAF' and t.head.startswith('Name('):
            name: str = harg(t.head)
            si: int = len(self.scopes) - 1
            while si >= 0:
                v: Var = self.find_in(self.scopes[si], name)
                if v.name != '':
                    v.deleted = 1
                    if len(self.block_dels) > 0:
                        self.block_dels[len(self.block_dels) - 1].append(v)
                    return
                si -= 1
            return
        self.expr_ty(t)

    def check_return(self, st: Node) -> None:
        vty: Ty = t_unknown()
        if len(st.kids) > 0:
            if st.kids[0].kind == 'SEQ' and st.kids[0].head == 'Tuple':
                self.expr_ty(st.kids[0])
                vty = self.expr_ty(st.kids[0])
            else:
                vty = self.expr_ty(st.kids[0])
        else:
            vty = Ty('none')
        if self.has_cur_sig == 0:
            return
        sig: FuncSig = self.cur_sig
        if sig.has_ret == 1 and sig.ret.k != 'unknown' and sig.ret.k != 'none':
            if assignable(sig.ret, vty) == 0:
                self.fail(st.line, "function '" + sig.name + "' is declared to return '" + ty_name(sig.ret) + "', got '" + ty_name(vty) + "' (fixed-width needs an explicit cast)")
            # R31：对齐 stage0 的 float 存储检查——返回标注里有裸容器洞时，
            # return 值的嵌套槽位（depth>0）里 float 与非 float 不能互转。
            if ty_has_hole(sig.ret) == 1 and vty.k != 'unknown' and vty.k != 'none':
                if ret_slot_mismatch(sig.ret, vty, 0) == 1:
                    self.fail(st.line, "return of " + q(sig.name) + " has incompatible float storage: declared " + q(ty_name(sig.ret)) + ", got " + q(ty_name(vty)))


    # ────────── 表达式 ──────────
    def literal_ty(self, inner: str, marks: list[str]) -> Ty:
        if len(marks) > 0 and marks[0] == 'float':
            return Ty('float')
        if inner == 'True' or inner == 'False':
            return Ty('bool')
        if inner == 'None':
            return Ty('none')
        if inner == 'Ellipsis':
            return t_unknown()
        if inner.startswith('b' + chr(34)) or inner.startswith('b' + chr(39)):
            return Ty('bytes')
        if inner.startswith(chr(34)) or inner.startswith(chr(39)):
            return Ty('str')
        if inner.startswith('big '):
            # 超出 u64 的十进制字面量：任意精度 big 常量（stage0 is_big）。
            return Ty('big')
        if inner.endswith('u64'):
            # parser 把超出 int64 的字面量 dump 成 ...u64；按十进制数字串保留，
            # 由消费点（big/u64/定宽标注/未消费报错）判定。
            if inner == 'u64':
                return t_unknown()
            digs: str = strip_zeros(inner[:len(inner) - 3])
            if cmp_dec(digs, '18446744073709551615') > 0:
                self.fail(self.cur_line, "integer literal too large for int64")
            it0: Ty = Ty('int')
            it0.is_lit = 1
            it0.lit_s = digs
            return it0
        if inner.endswith('j'):
            return t_unknown()
        if inner.find('.') >= 0 or inner.find('e') >= 0 or inner.find('E') >= 0:
            return Ty('float')
        it: Ty = Ty('int')
        it.is_lit = 1
        ok: int = 0
        val: int = 0
        for cc in inner:
            if cc < '0' or cc > '9':
                ok = 0
                val = 0
                break
            val = val * 10 + ord(cc) - 48
            ok = 1
        if ok == 1 and (len(inner) <= 18 or cmp_dec(inner, '9223372036854775807') <= 0):
            it.lit = val
            it.lit_ok = 1
            return it
        if ok == 1:
            # 大整数字面量：以数字串形式保留，消费者做上下文/区间判定。
            if cmp_dec(inner, '18446744073709551615') > 0:
                self.fail(self.cur_line, "integer literal too large for int64")
            it.lit_s = strip_zeros(inner)
        return it

