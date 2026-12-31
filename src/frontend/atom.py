# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def _Parser___init__(self: Parser, toks: list[Tok]) -> None:
    self.toks = toks
    self.pos = 0
    self.pending_annots = []
    self.pending_kinds = []
    # Current token line recorded on parse failure for typecheck diagnostics.
    self.err_line = 0
    self.err_col = 0
    self.err_end_line = 0
    self.err_end_col = 0
    self.walrus_ok = 1
    self.comp_iter = 0
    self.nest_depth = 0
    self.canonical_parse = 0


def _Parser_cur(self: Parser) -> Tok:
    return self.toks[self.pos]


def _Parser_pk(self: Parser, n: int) -> Tok:
    i: int = self.pos + n
    if i >= len(self.toks):
        i = len(self.toks) - 1
    return self.toks[i]


def _Parser_at(self: Parser, kind: str) -> bool:
    return self.toks[self.pos].kind == kind


def _Parser_at_any(self: Parser, a: str, b: str) -> bool:
    k: str = self.toks[self.pos].kind
    return k == a or k == b


def _Parser_adv(self: Parser) -> Tok:
    t: Tok = self.toks[self.pos]
    self.pos += 1
    return t


def _Parser_eat(self: Parser, kind: str) -> bool:
    if self.toks[self.pos].kind == kind:
        self.pos += 1
        return True
    return False


def _Parser_expect(self: Parser, kind: str) -> Tok:
    if self.toks[self.pos].kind != kind:
        raise ValueError('expected ' + kind + ' got ' + self.toks[self.pos].kind)
    return self.adv()


def _Parser_skip_newlines(self: Parser) -> None:
    while self.at('NEWLINE'):
        self.adv()



def _Parser_at_stmt_end(self: Parser) -> bool:
    return self.at('NEWLINE') or self.at(';') or self.at('END') or self.at('DEDENT')


def _Parser_at_expr_end(self: Parser) -> bool:
    k: str = self.cur().kind
    if k == 'NEWLINE' or k == 'END' or k == '=' or k == ')' or k == ']' or k == '}':
        return True
    if k == ':' or k == ';' or k == 'in' or k == 'DEDENT' or k == ',':
        return True
    return False


def _Parser_parse(self: Parser) -> Node:
    mod: Node = new_node('SEQ', 'Module')
    self.skip_newlines()
    while not self.at('END'):
        try:
            self.parse_stmt_line(mod.kids)
        except ValueError:
            if self.err_line == 0:
                self.err_line = self.cur().line
            raise
        self.skip_newlines()
    return mod


def _Parser_parse_statement(self: Parser) -> Node:
    line0: int = self.cur().line
    self.nest_depth += 1
    if self.nest_depth > 200:
        raise ValueError('maximum nesting depth exceeded')
    n: Node = self.parse_statement_body()
    self.nest_depth -= 1
    if n.line == 0:
        n.line = line0
    return n


def _Parser_parse_statement_body(self: Parser) -> Node:
    k: str = self.cur().kind
    if k == 'INDENT' or k == 'DEDENT':
        raise ValueError('unexpected indent')
    if k == 'NAME' and self.cur().text == 'match' and self.looks_like_match_stmt():
        return self.parse_match()
    if k == 'if':
        return self.parse_if()
    if k == 'while':
        return self.parse_while()
    if k == 'for':
        return self.parse_for(False)
    if k == 'def':
        return self.parse_funcdef([], False)
    if k == 'class':
        return self.parse_classdef([])
    if k == 'try':
        return self.parse_try()
    if k == 'with':
        return self.parse_with(False)
    if k == '@':
        return self.parse_decorated()
    if k == 'async':
        self.adv()
        if self.at('def'):
            return self.parse_funcdef([], True)
        if self.at('for'):
            return self.parse_for(True)
        if self.at('with'):
            return self.parse_with(True)
        raise ValueError('expected def/for/with after async')
    return self.parse_simple_statement()


def _Parser_parse_decorated(self: Parser) -> Node:
    decorators: list[Node] = []
    while self.at('@'):
        self.adv()
        decorators.append(self.parse_namedexpr())
        self.expect('NEWLINE')
    self.skip_newlines()
    is_async: bool = False
    if self.at('async'):
        self.adv()
        is_async = True
    if self.at('def'):
        # Decorated statements report diagnostics on the def/class line, not the '@' line.
        dl0: int = self.cur().line
        dn: Node = self.parse_funcdef(decorators, is_async)
        dn.line = dl0
        return dn
    if self.at('class'):
        dl1: int = self.cur().line
        dcn: Node = self.parse_classdef(decorators)
        dcn.line = dl1
        return dcn
    raise ValueError('expected def/class after decorator')


def _Parser_parse_suite(self: Parser) -> list[Node]:
    body: list[Node] = []
    if self.at('NEWLINE'):
        self.adv()
        if not self.at('INDENT'):
            raise ValueError('expected an indented block')
        self.adv()
        self.skip_newlines()
        while not self.at('DEDENT') and not self.at('END'):
            self.parse_stmt_line(body)
            self.skip_newlines()
        if self.at('DEDENT'):
            self.adv()
        else:
            raise ValueError('unexpected end of file')
    else:
        while True:
            line0: int = self.cur().line
            ns: Node = self.parse_simple_statement()
            ns.line = line0
            body.append(ns)
            if self.eat(';'):
                if self.at(';'):
                    raise ValueError('invalid syntax')
                if self.at('NEWLINE') or self.at('END'):
                    break
                continue
            break
        if not (self.at('NEWLINE') or self.at('END') or self.at('DEDENT')):
            raise ValueError('unexpected token after statement')
        self.eat('NEWLINE')
    if len(body) == 0:
        raise ValueError('empty block')
    return body


def _Parser_parse_if(self: Parser) -> Node:
    n: Node = new_node('IF', 'If')
    n.branch_lines = push_int(n.branch_lines, self.cur().line)
    self.adv()
    while True:
        cond: Node = self.parse_namedexpr()
        self.expect(':')
        body: list[Node] = self.parse_suite()
        one_group(n, 'branch(test):', cond)
        add_group(n, 'body:', body)
        if self.at('elif'):
            n.branch_lines = push_int(n.branch_lines, self.cur().line)
            self.adv()
            continue
        if self.at('else'):
            self.adv()
            self.expect(':')
            add_group(n, 'orelse:', self.parse_suite())
        break
    return n


def _Parser_parse_while(self: Parser) -> Node:
    self.adv()
    n: Node = new_node('WHILE', 'While')
    one_group(n, 'cond:', self.parse_namedexpr())
    self.expect(':')
    add_group(n, 'body:', self.parse_suite())
    if self.at('else'):
        self.adv()
        self.expect(':')
        add_group(n, 'orelse:', self.parse_suite())
    return n


def _Parser_parse_for(self: Parser, is_async: bool) -> Node:
    self.adv()
    head: str = 'For'
    if is_async:
        head = 'For async'
    n: Node = new_node('FOR', head)
    one_group(n, 'target:', self.parse_target_list())
    self.expect('in')
    wf: int = self.walrus_ok
    self.walrus_ok = 0
    one_group(n, 'iter:', self.parse_expr_list())
    self.walrus_ok = wf
    self.expect(':')
    add_group(n, 'body:', self.parse_suite())
    if self.at('else'):
        self.adv()
        self.expect(':')
        add_group(n, 'orelse:', self.parse_suite())
    return n


def _Parser_parse_try(self: Parser) -> Node:
    self.adv()
    n: Node = new_node('TRY', 'Try')
    self.expect(':')
    add_group(n, 'body:', self.parse_suite())
    has_except: int = 0
    while self.at('except'):
        has_except = 1
        self.adv()
        ename: str = ''
        etype: Node = Node()
        if not self.at(':'):
            etype = self.parse_namedexpr()
            # PEP 758 (3.14): `except A, B:` without `as` omits parens and lowers as a TupleExpr;
            # `except A, B as e:` remains invalid syntax.
            if self.at(',') and not self.at('as'):
                et: Node = new_node('SEQ', 'Tuple')
                et.kids.append(etype)
                while self.at(','):
                    self.adv()
                    et.kids.append(self.parse_namedexpr())
                if self.at('as'):
                    raise ValueError("'except A, B as e' is not valid Python; "
                                     "write 'except (A, B) as e'")
                etype = et
            elif self.at('as'):
                self.adv()
                ename = self.expect('NAME').text
        self.expect(':')
        n.exc_types = push_node(n.exc_types, etype)
        add_group(n, 'except ' + ename + ':', self.parse_suite())
    if self.at('else'):
        if has_except == 0:
            raise ValueError("'try' with 'else' requires 'except'")
        self.adv()
        self.expect(':')
        n.elsebody = self.parse_suite()
    has_finally: int = 0
    if self.at('finally'):
        has_finally = 1
        self.adv()
        self.expect(':')
        add_group(n, 'finally:', self.parse_suite())
    if has_except == 0 and has_finally == 0:
        raise ValueError("'try' requires 'except' or 'finally'")
    return n


def _Parser_parse_with(self: Parser, is_async: bool) -> Node:
    self.adv()
    head: str = 'With'
    if is_async:
        head = 'With async'
    n: Node = new_node('WITH', head)
    paren_items: bool = self.at('(') and self.paren_with_items()
    if paren_items:
        self.adv()
    as_targets: list[str] = []
    while True:
        ww: int = self.walrus_ok
        self.walrus_ok = 0
        n.kids.append(self.parse_namedexpr())
        self.walrus_ok = ww
        if self.at('as'):
            self.adv()
            wt: Node = self.parse_target()
            if wt.kind == 'LEAF' and wt.head.startswith('Name('):
                as_targets.append(wt.head[5:len(wt.head) - 1])
            else:
                # Lowering only supports a single name target; keep a sentinel
                # so it fails closed instead of silently skipping the assignment.
                as_targets.append('__pa_invalid_with_target__')
        if not self.eat(','):
            break
        if paren_items and self.at(')'):
            break
    if paren_items:
        self.expect(')')
    self.expect(':')
    add_group(n, '', self.parse_suite())
    n.labels = as_targets
    return n


def _Parser_collect_target_heads(self: Parser, n: Node, out: list[str]) -> None:
    if n.kind == 'LEAF' and n.head.startswith('Name('):
        out.append(n.head[5:len(n.head) - 1])
        return
    if n.kind == 'SEQ' and (n.head == 'Tuple' or n.head == 'List'):
        for kid in n.kids:
            self.collect_target_heads(kid, out)


def _Parser_paren_with_items(self: Parser) -> bool:
    depth: int = 0
    has_as: bool = False
    has_comma: bool = False
    i: int = self.pos
    while i < len(self.toks):
        k: str = self.toks[i].kind
        if k == '(' or k == '[' or k == '{':
            depth += 1
        elif k == ')' or k == ']' or k == '}':
            depth -= 1
            if depth == 0:
                if not has_as and not has_comma:
                    return False
                return i + 1 < len(self.toks) and self.toks[i + 1].kind == ':'
        elif k == ',' and depth == 1:
            has_comma = True
        elif k == 'as' and depth == 1:
            has_as = True
        elif k == 'NEWLINE' or k == 'END':
            return False
        i += 1
    return False


def _Parser_skip_type_params(self: Parser) -> None:
    if not self.at('['):
        return
    depth: int = 0
    while True:
        if self.at('['):
            depth += 1
        elif self.at(']'):
            depth -= 1
        elif self.at('NEWLINE') or self.at('END'):
            raise ValueError('unterminated type parameter list')
        self.adv()
        if depth == 0:
            break


def _Parser_parse_funcdef(self: Parser, decorators: list[Node], is_async: bool) -> Node:
    self.adv()
    fname: str = self.expect('NAME').text
    self.skip_type_params()
    self.expect('(')
    pinfo: tuple[list[ArgRec], list[Node], list[Node]] = self.parse_arguments()
    anns: list[Node] = self.pending_annots
    self.pending_annots = []
    kinds: list[str] = self.pending_kinds
    self.pending_kinds = []
    self.expect(')')
    returns: Node = Node()
    has_ret: bool = False
    if self.eat('->'):
        returns = self.parse_annotation_expr()
        has_ret = True
    self.expect(':')
    body: list[Node] = self.parse_suite()
    head: str = 'FunctionDef(' + fname + ')'
    if is_async:
        head = head + ' async'
    n: Node = new_node('FUNCDEF', head)
    n.args_info = pinfo[0]
    n.defaults = pinfo[1]
    n.kw_defaults = pinfo[2]
    n.params = format_params(n.args_info)
    n.pannot = anns
    for kd in kinds:
        n.labels.append(kd)
    for d in decorators:
        one_group(n, 'decorator:', d)
    if has_ret:
        one_group(n, 'returns:', returns)
    add_group(n, 'body:', body)
    return n


def _Parser_parse_arguments(self: Parser) -> tuple[list[ArgRec], list[Node], list[Node]]:
    # Keep full parameter structure alongside the formatted string:
    # desugaring needs posonly/vararg/kwonly and annotations for lambda inference.
    args_info: list[ArgRec] = []
    defaults: list[Node] = []
    kw_defaults: list[Node] = []
    kwonly: bool = False
    seen_slash: int = 0
    seen_star: int = 0
    seen_bare_star: int = 0
    bare_star_ok: int = 0
    seen_default_pos: int = 0
    names: dict[str, int] = {}
    self.pending_annots = []
    self.pending_kinds = []
    if self.at(')'):
        return (args_info, defaults, kw_defaults)
    while True:
        if self.at('*'):
            if seen_star == 1:
                raise ValueError('* may appear only once in parameter list')
            self.adv()
            if self.at(',') or self.at(')'):
                kwonly = True
                seen_star = 1
                seen_bare_star = 1
                bare_star_ok = 0
            else:
                an: str = self.expect('NAME').text
                if an in names:
                    raise ValueError("duplicate argument '" + an + "' in function definition")
                names[an] = 1
                av: ArgRec = make_arg(an, 'vararg')
                if self.eat(':'):
                    av.ann = self.parse_annotation_expr()
                args_info.append(av)
                self.pending_annots.append(av.ann)
                self.pending_kinds.append('var')
                kwonly = True
                seen_star = 1
        elif self.at('**'):
            if seen_bare_star == 1 and bare_star_ok == 0:
                raise ValueError('named arguments must follow bare *')
            self.adv()
            an2: str = self.expect('NAME').text
            if an2 in names:
                raise ValueError("duplicate argument '" + an2 + "' in function definition")
            names[an2] = 1
            ak: ArgRec = make_arg(an2, 'kwarg')
            if self.eat(':'):
                ak.ann = self.parse_annotation_expr()
            args_info.append(ak)
            self.pending_annots.append(ak.ann)
            self.pending_kinds.append('arg')
            self.eat(',')
            break
        elif self.at('/'):
            if seen_slash == 1:
                raise ValueError('/ may appear only once in parameter list')
            if kwonly == 1 or seen_star == 1:
                raise ValueError('/ must be before * parameters')
            if len(args_info) == 0:
                raise ValueError('at least one argument must precede /')
            self.adv()
            for ap in args_info:
                if ap.kind == 'arg':
                    ap.kind = 'posonly'
            seen_slash = 1
        else:
            aname: str = self.expect('NAME').text
            if aname in names:
                raise ValueError("duplicate argument '" + aname + "' in function definition")
            names[aname] = 1
            akind: str = 'arg'
            if kwonly:
                akind = 'kwonly'
            aa: ArgRec = make_arg(aname, akind)
            an_node: Node = Node()
            if self.eat(':'):
                aa.ann = self.parse_annotation_expr()
                an_node = aa.ann
            self.pending_annots.append(an_node)
            has_def: int = 0
            if self.eat('='):
                w0: int = self.walrus_ok
                self.walrus_ok = 0
                dv: Node = self.parse_namedexpr()
                self.walrus_ok = w0
                has_def = 1
                if kwonly:
                    kw_defaults.append(dv)
                else:
                    defaults.append(dv)
            args_info.append(aa)
            if kwonly:
                bare_star_ok = 1
                if has_def == 1:
                    self.pending_kinds.append('kwd')
                else:
                    self.pending_kinds.append('kw')
            else:
                if has_def == 1:
                    seen_default_pos = 1
                    self.pending_kinds.append('posd')
                else:
                    if seen_default_pos == 1:
                        raise ValueError('parameter without a default follows parameter with a default')
                    self.pending_kinds.append('pos')
        if not self.eat(','):
            break
        if self.at(')'):
            break
    if seen_bare_star == 1 and bare_star_ok == 0:
        raise ValueError('named arguments must follow bare *')
    return (args_info, defaults, kw_defaults)


def _Parser_parse_classdef(self: Parser, decorators: list[Node]) -> Node:
    self.adv()
    cname: str = self.expect('NAME').text
    self.skip_type_params()
    bases: list[Node] = []
    kw_nodes: list[Node] = []
    if self.eat('('):
        if not self.at(')'):
            while True:
                if self.at('**'):
                    self.adv()
                    kw_nodes.append(self.parse_namedexpr())
                elif self.at('NAME') and self.pk(1).kind == '=':
                    self.adv()
                    self.adv()
                    kw_nodes.append(self.parse_namedexpr())
                else:
                    bases.append(self.parse_namedexpr())
                if not self.eat(','):
                    break
                if self.at(')'):
                    break
        self.expect(')')
    self.expect(':')
    body: list[Node] = self.parse_suite()
    n: Node = new_node('CLASSDEF', 'ClassDef(' + cname + ')')
    n.kids = bases
    n.dec_exprs = decorators
    n.decorators = decorators
    if len(kw_nodes) > 0:
        n.kw_defaults = kw_nodes
    add_group(n, 'body:', body)
    return n


def _Parser_parse_structdef(self: Parser) -> Node:
    self.adv()
    sname: str = self.expect('NAME').text
    self.expect(':')
    self.expect('NEWLINE')
    if not self.at('INDENT'):
        raise ValueError('expected an indented block')
    self.adv()
    self.skip_newlines()
    n: Node = new_node('STRUCTDEF', 'StructDef(' + sname + ')')
    while not self.at('DEDENT') and not self.at('END'):
        fname: str = self.expect('NAME').text
        self.expect(':')
        ftype: Node = self.parse_namedexpr()
        one_group(n, 'field ' + fname + ':', ftype)
        if self.at('NEWLINE') or self.at(';'):
            self.adv()
        self.skip_newlines()
    if self.at('DEDENT'):
        self.adv()
    return n


def _Parser_looks_like_match_stmt(self: Parser) -> bool:
    depth: int = 0
    i: int = self.pos + 1
    while i < len(self.toks):
        k: str = self.toks[i].kind
        if k == '(' or k == '[' or k == '{':
            depth += 1
        elif k == ')' or k == ']' or k == '}':
            if depth == 0:
                return False
            depth -= 1
        elif k == 'NEWLINE' or k == 'END' or k == ';':
            return False
        elif k == ':' and depth == 0:
            j: int = i + 1
            if j >= len(self.toks) or self.toks[j].kind != 'NEWLINE':
                return False
            j += 1
            if j >= len(self.toks) or self.toks[j].kind != 'INDENT':
                return False
            j += 1
            return j < len(self.toks) and self.toks[j].kind == 'NAME' and self.toks[j].text == 'case'
        i += 1
    return False


def _Parser_parse_match(self: Parser) -> Node:
    self.adv()
    n: Node = new_node('MATCH', 'Match')
    n.kids.append(self.parse_expr_list())
    self.expect(':')
    if not self.at('NEWLINE'):
        raise ValueError('expected newline after match')
    self.adv()
    if not self.at('INDENT'):
        raise ValueError('expected indented case block')
    self.adv()
    self.skip_newlines()
    while self.at('NAME') and self.cur().text == 'case':
        case_line: int = self.cur().line
        self.adv()
        depth2: int = 0
        pat_toks: list[str] = []
        while True:
            kk: str = self.cur().kind
            if depth2 == 0 and (kk == ':' or kk == 'if'):
                break
            if kk == '(' or kk == '[' or kk == '{':
                depth2 += 1
            elif kk == ')' or kk == ']' or kk == '}':
                depth2 -= 1
            elif kk == 'NEWLINE' or kk == 'END':
                raise ValueError('unterminated case pattern')
            pat_toks.append(pat_tok_text(self.cur()))
            self.adv()
        n.patterns = push_str(n.patterns, ' '.join(pat_toks))
        n.pat_lines = push_int(n.pat_lines, case_line)
        guard: str = 'no'
        if self.at('if'):
            self.adv()
            n.kids.append(self.parse_namedexpr())
            guard = 'yes'
        self.expect(':')
        n.labels.append(guard)
        add_group(n, '', self.parse_suite())
        self.skip_newlines()
    if self.at('DEDENT'):
        self.adv()
    else:
        raise ValueError('expected dedent after match')
    return n


def _Parser_looks_like_struct_def(self: Parser) -> bool:
    if self.cur().kind != 'NAME' or self.cur().text != 'struct':
        return False
    return self.pk(1).kind == 'NAME' and self.pk(2).kind == ':' and self.pk(3).kind == 'NEWLINE' and self.pk(4).kind == 'INDENT'


def _Parser_parse_simple_statement(self: Parser) -> Node:
    k: str = self.cur().kind
    if k == 'return':
        self.adv()
        n0: Node = new_node('BIN', 'Return')
        if not self.at_stmt_end():
            w0: int = self.walrus_ok
            self.walrus_ok = 0
            n0.kids.append(self.parse_expr_list())
            self.walrus_ok = w0
        return n0
    if k == 'break':
        self.adv()
        return new_node('LEAF', 'Break')
    if k == 'continue':
        self.adv()
        return new_node('LEAF', 'Continue')
    if k == 'pass':
        self.adv()
        return new_node('LEAF', 'Pass')
    if k == 'raise':
        self.adv()
        n1: Node = new_node('BIN', 'Raise')
        if not self.at_stmt_end():
            w1: int = self.walrus_ok
            self.walrus_ok = 0
            n1.kids.append(self.parse_namedexpr())
            if self.at('from'):
                self.adv()
                n1.kids.append(self.parse_namedexpr())
            self.walrus_ok = w1
        return n1
    if k == 'assert':
        self.adv()
        n2: Node = new_node('BIN', 'Assert')
        w2: int = self.walrus_ok
        self.walrus_ok = 0
        n2.kids.append(self.parse_namedexpr())
        if self.eat(','):
            # Store assert message in group (AST dump prints only test; lowering evaluates msg to str).
            one_group(n2, 'msg:', self.parse_namedexpr())
        self.walrus_ok = w2
        return n2
    if k == 'global' or k == 'nonlocal':
        self.adv()
        head: str = 'Global'
        if k == 'nonlocal':
            head = 'Nonlocal'
        gnames: list[str] = []
        while True:
            gnm: str = self.expect('NAME').text
            head += ' ' + gnm
            gnames.append(gnm)
            if not self.eat(','):
                break
        gn: Node = new_node('LEAF', head)
        gn.imp_names = gnames
        return gn
    if k == 'del':
        self.adv()
        n3: Node = new_node('BIN', 'Delete')
        while True:
            n3.kids.append(self.parse_target())
            if not self.eat(','):
                break
        return n3
    if k == 'import':
        return self.parse_import()
    if k == 'cimport':
        return self.parse_cimport()
    if k == 'from':
        return self.parse_import_from()
    if k == 'NAME' and self.cur().text == 'struct' and self.looks_like_struct_def():
        return self.parse_structdef()
    w3: int = self.walrus_ok
    self.walrus_ok = 0
    first: Node = self.parse_expr_list()
    self.walrus_ok = w3
    if self.at('='):
        targets: list[Node] = [first]
        value: Node = Node()
        while self.eat('='):
            w4: int = self.walrus_ok
            self.walrus_ok = 0
            rhs: Node = self.parse_expr_list()
            self.walrus_ok = w4
            if self.at('='):
                targets.append(rhs)
            else:
                value = rhs
                break
        n4: Node = new_node('LABELED', 'Assign')
        for t in targets:
            one_group(n4, 'target:', t)
        one_group(n4, 'value:', value)
        return n4
    aug: str = self.aug_kind(self.cur().kind)
    if aug != '':
        self.adv()
        n5: Node = new_node('LABELED', 'AugAssign(' + aug + ')')
        one_group(n5, 'target:', first)
        w5: int = self.walrus_ok
        self.walrus_ok = 0
        one_group(n5, 'value:', self.parse_expr_list())
        self.walrus_ok = w5
        return n5
    if self.at(':'):
        self.adv()
        n6: Node = new_node('LABELED', 'AnnAssign')
        one_group(n6, 'target:', first)
        one_group(n6, 'annotation:', self.parse_annotation_expr())
        if self.eat('='):
            w6: int = self.walrus_ok
            self.walrus_ok = 0
            one_group(n6, 'value:', self.parse_expr_list())
            self.walrus_ok = w6
        return n6
    n7: Node = new_node('BIN', 'ExprStmt')
    n7.kids.append(first)
    return n7


def _Parser_aug_kind(self: Parser, k: str) -> str:
    match k:
        case '+=' | '-=' | '*=' | '/=' | '//=' | '%=' | '@=':
            return k
        case '&=' | '|=' | '^=' | '<<=' | '>>=' | '**=':
            return k
        case _:
            return ''




def _Parser_parse_import_from(self: Parser) -> Node:
    self.adv()
    module: str = ''
    bound: list[str] = []
    while self.at('.') or self.at('...'):
        if self.at('...'):
            module += '...'
        else:
            module += '.'
        self.adv()
    if self.at('NAME'):
        module = self.parse_dotted_name()
    self.expect('import')
    names: list[str] = []
    if self.at('*'):
        self.adv()
        names.append('*')
    elif self.at('('):
        self.adv()
        while not self.at(')'):
            nm_imp: str = self.expect('NAME').text
            names.append(nm_imp)
            if self.at('as'):
                self.adv()
                nm_imp = self.expect('NAME').text
            bound.append(nm_imp)
            if not self.eat(','):
                break
        self.expect(')')
    else:
        while True:
            nm_imp2: str = self.expect('NAME').text
            names.append(nm_imp2)
            if self.at('as'):
                self.adv()
                nm_imp2 = self.expect('NAME').text
            bound.append(nm_imp2)
            if not self.eat(','):
                break
    n_imp: Node = new_node('LEAF', 'ImportFrom(' + module + ')')
    n_imp.imp_names = bound
    n_imp.labels = names
    return n_imp


def _Parser_parse_expr_list(self: Parser) -> Node:
    ln0: int = self.cur().line
    first: Node = self.parse_namedexpr()
    if not self.at(','):
        return first
    t: Node = new_node('SEQ', 'Tuple')
    t.line = ln0
    t.kids.append(first)
    while self.eat(','):
        if self.at_expr_end():
            break
        t.kids.append(self.parse_namedexpr())
    return t


def _Parser_parse_namedexpr(self: Parser) -> Node:
    if self.cur().kind == 'NAME' and self.pk(1).kind == ':=':
        if self.walrus_ok == 0:
            if self.comp_iter > 0:
                raise ValueError('assignment expression cannot be used in a comprehension iterable expression')
            raise ValueError('assignment expression not allowed in this context')
        n: Node = new_node('BIN', 'NamedExpr')
        n.line = self.cur().line
        n.kids.append(new_node('LEAF', 'Name(' + self.adv().text + ')'))
        self.adv()
        n.kids.append(self.parse_namedexpr())
        return n
    return self.parse_lambda_or_ifexp()


def _Parser_parse_lambda_or_ifexp(self: Parser) -> Node:
    if self.at('lambda'):
        return self.parse_lambda()
    return self.parse_ifexp()


def _Parser_parse_ifexp(self: Parser) -> Node:
    body: Node = self.parse_or()
    if not self.at('if'):
        return body
    ln_if: int = self.cur().line
    self.adv()
    n: Node = new_node('LABELED', 'IfExp')
    n.line = ln_if
    test: Node = self.parse_or()
    self.expect('else')
    orelse: Node = self.parse_ifexp()
    one_group(n, 'test:', test)
    one_group(n, 'body:', body)
    one_group(n, 'orelse:', orelse)
    return n


def _Parser_parse_lambda(self: Parser) -> Node:
    ln_lam: int = self.cur().line
    self.adv()
    n: Node = new_node('LAMBDA', 'Lambda')
    n.line = ln_lam
    if not self.at(':'):
        linfo: tuple[list[ArgRec], list[Node], list[Node]] = self.parse_lambda_params()
        n.args_info = linfo[0]
        n.defaults = linfo[1]
        n.kw_defaults = linfo[2]
        n.params = format_lambda_params(n.args_info)
    self.expect(':')
    wl: int = self.walrus_ok
    self.walrus_ok = 0
    n.kids.append(self.parse_namedexpr())
    self.walrus_ok = wl
    return n


def _Parser_parse_lambda_params(self: Parser) -> tuple[list[ArgRec], list[Node], list[Node]]:
    args_info: list[ArgRec] = []
    defaults: list[Node] = []
    kw_defaults: list[Node] = []
    kwonly: bool = False
    seen_slash: int = 0
    seen_star: int = 0
    seen_bare_star: int = 0
    bare_star_ok: int = 0
    seen_default_pos: int = 0
    names: dict[str, int] = {}
    while True:
        if self.at('*'):
            if seen_star == 1:
                raise ValueError('* may appear only once in parameter list')
            self.adv()
            if self.at(','):
                kwonly = True
                seen_star = 1
                seen_bare_star = 1
                bare_star_ok = 0
            else:
                an0: str = self.expect('NAME').text
                if an0 in names:
                    raise ValueError("duplicate argument '" + an0 + "' in lambda")
                names[an0] = 1
                av: ArgRec = make_arg(an0, 'vararg')
                args_info.append(av)
                kwonly = True
                seen_star = 1
        elif self.at('**'):
            if seen_bare_star == 1 and bare_star_ok == 0:
                raise ValueError('named arguments must follow bare *')
            self.adv()
            an1: str = self.expect('NAME').text
            if an1 in names:
                raise ValueError("duplicate argument '" + an1 + "' in lambda")
            names[an1] = 1
            ak: ArgRec = make_arg(an1, 'kwarg')
            args_info.append(ak)
            self.eat(',')
            break
        elif self.at('/'):
            if seen_slash == 1:
                raise ValueError('/ may appear only once in parameter list')
            if kwonly == 1 or seen_star == 1:
                raise ValueError('/ must be before * parameters')
            if len(args_info) == 0:
                raise ValueError('at least one argument must precede /')
            self.adv()
            for ap in args_info:
                if ap.kind == 'arg':
                    ap.kind = 'posonly'
            seen_slash = 1
        else:
            an: str = self.expect('NAME').text
            if an in names:
                raise ValueError("duplicate argument '" + an + "' in lambda")
            names[an] = 1
            akind: str = 'arg'
            if kwonly:
                akind = 'kwonly'
            aa: ArgRec = make_arg(an, akind)
            has_def: int = 0
            if self.eat('='):
                w1: int = self.walrus_ok
                self.walrus_ok = 0
                dv: Node = self.parse_namedexpr()
                self.walrus_ok = w1
                has_def = 1
                if kwonly:
                    kw_defaults.append(dv)
                else:
                    defaults.append(dv)
            args_info.append(aa)
            if kwonly:
                bare_star_ok = 1
            else:
                if has_def == 1:
                    seen_default_pos = 1
                elif seen_default_pos == 1:
                    raise ValueError('parameter without a default follows parameter with a default')
        if not self.eat(','):
            break
        if self.at(':'):
            break
    if seen_bare_star == 1 and bare_star_ok == 0:
        raise ValueError('named arguments must follow bare *')
    return (args_info, defaults, kw_defaults)


def _Parser_parse_or(self: Parser) -> Node:
    first: Node = self.parse_and()
    if not self.at('or'):
        return first
    ln_or: int = self.cur().line
    n: Node = new_node('BIN', 'BoolOp(or)')
    n.line = ln_or
    n.kids.append(first)
    cnt: int = 0
    while self.eat('or'):
        cnt += 1
        self.chain_guard(cnt)
        n.kids.append(self.parse_and())
    return n


def _Parser_parse_and(self: Parser) -> Node:
    first: Node = self.parse_not()
    if not self.at('and'):
        return first
    ln_and: int = self.cur().line
    n: Node = new_node('BIN', 'BoolOp(and)')
    n.line = ln_and
    n.kids.append(first)
    cnt_a: int = 0
    while self.eat('and'):
        cnt_a += 1
        self.chain_guard(cnt_a)
        n.kids.append(self.parse_not())
    return n


def _Parser_parse_not(self: Parser) -> Node:
    if self.at('not'):
        ln_not: int = self.cur().line
        self.adv()
        n: Node = new_node('BIN', 'UnaryOp(not)')
        n.line = ln_not
        n.kids.append(self.parse_not())
        return n
    return self.parse_comparison()


def _Parser_parse_comparison(self: Parser) -> Node:
    left: Node = self.parse_bitor()
    ops: list[str] = []
    comps: list[Node] = []
    cnt_c: int = 0
    while True:
        k: str = self.cur().kind
        op: str = ''
        if relation_token(k) >= 0:
            op = k
            self.adv()
        elif k == 'in':
            op = 'in'
            self.adv()
        elif k == 'not' and self.pk(1).kind == 'in':
            op = 'not in'
            self.adv()
            self.adv()
        elif k == 'is':
            self.adv()
            if self.at('not'):
                self.adv()
                op = 'is not'
            else:
                op = 'is'
        else:
            break
        ops.append(op)
        cnt_c += 1
        self.chain_guard(cnt_c)
        comps.append(self.parse_bitor())
    if len(ops) == 0:
        return left
    n: Node = new_node('CMP', 'Compare')
    n.line = left.line
    n.kids.append(left)
    for c in comps:
        n.kids.append(c)
    n.labels = ops
    return n


def _Parser_parse_bitor(self: Parser) -> Node:
    lhs: Node = self.parse_bitxor()
    cnt_b: int = 0
    while self.at('|'):
        cnt_b += 1
        self.chain_guard(cnt_b)
        ln_b: int = self.cur().line
        op: str = self.adv().kind
        lhs = self.mk_binop(op, lhs, self.parse_bitxor(), ln_b)
    return lhs


def _Parser_parse_bitxor(self: Parser) -> Node:
    lhs: Node = self.parse_bitand()
    cnt_x: int = 0
    while self.at('^'):
        cnt_x += 1
        self.chain_guard(cnt_x)
        ln_x: int = self.cur().line
        op: str = self.adv().kind
        lhs = self.mk_binop(op, lhs, self.parse_bitand(), ln_x)
    return lhs


def _Parser_parse_bitand(self: Parser) -> Node:
    lhs: Node = self.parse_shift()
    cnt_an: int = 0
    while self.at('&'):
        cnt_an += 1
        self.chain_guard(cnt_an)
        ln_an: int = self.cur().line
        op: str = self.adv().kind
        lhs = self.mk_binop(op, lhs, self.parse_shift(), ln_an)
    return lhs


def _Parser_parse_shift(self: Parser) -> Node:
    lhs: Node = self.parse_arith()
    cnt_s: int = 0
    while self.at('<<') or self.at('>>'):
        cnt_s += 1
        self.chain_guard(cnt_s)
        ln_s: int = self.cur().line
        op: str = self.adv().kind
        lhs = self.mk_binop(op, lhs, self.parse_arith(), ln_s)
    return lhs


def _Parser_parse_arith(self: Parser) -> Node:
    lhs: Node = self.parse_term()
    cnt_ar: int = 0
    while self.at('+') or self.at('-') or self.at('@'):
        cnt_ar += 1
        self.chain_guard(cnt_ar)
        ln_ar: int = self.cur().line
        op: str = self.adv().kind
        lhs = self.mk_binop(op, lhs, self.parse_term(), ln_ar)
    return lhs


def _Parser_parse_term(self: Parser) -> Node:
    lhs: Node = self.parse_factor()
    cnt_t: int = 0
    while self.at('*') or self.at('/') or self.at('//') or self.at('%'):
        cnt_t += 1
        self.chain_guard(cnt_t)
        ln_t: int = self.cur().line
        op: str = self.adv().kind
        lhs = self.mk_binop(op, lhs, self.parse_factor(), ln_t)
    return lhs


def _Parser_mk_binop(self: Parser, op: str, l: Node, r: Node, ln: int) -> Node:
    n: Node = new_node('BIN', 'BinOp(' + op + ')')
    # BinOp source line is the operator token's line.
    n.line = ln
    n.kids.append(l)
    n.kids.append(r)
    return n


def _Parser_chain_guard(self: Parser, cnt: int) -> None:
    # Enforce the 800-level left-associative chain limit during parsing so deep chains
    # emit the same diagnostic instead of overflowing recursive typecheck.
    if cnt > 800:
        raise ValueError('expression nested too deeply')
