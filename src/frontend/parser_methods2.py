# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def _Parser_mk_unary(self: Parser, op: str, operand: Node, ln: int) -> Node:
    if (op == '-' or op == '+') and operand.kind == 'LEAF':
        h: str = operand.head
        if h.startswith('Constant(big '):
            body: str = h[len('Constant(big '):len(h) - 1]
            if op == '-':
                if len(body) > 0 and body[0] == '-':
                    body = body[1:]
                else:
                    body = '-' + body
            bign: Node = new_node('LEAF', 'Constant(big ' + body + ')')
            bign.line = ln
            return bign
    n: Node = new_node('BIN', 'UnaryOp(' + op + ')')
    # Unary node line number is the operator token's line.
    n.line = ln
    n.kids.append(operand)
    return n


def _Parser_parse_factor(self: Parser) -> Node:
    if self.at('+') or self.at('-') or self.at('~'):
        ln_f: int = self.cur().line
        op: str = self.adv().kind
        return self.mk_unary(op, self.parse_factor(), ln_f)
    return self.parse_power()


def _Parser_parse_power(self: Parser) -> Node:
    base: Node = self.parse_await()
    if self.at('**'):
        ln_p: int = self.cur().line
        self.adv()
        return self.mk_binop('**', base, self.parse_factor(), ln_p)
    return base


def _Parser_parse_await(self: Parser) -> Node:
    if self.at('await'):
        ln_aw: int = self.cur().line
        self.adv()
        n: Node = new_node('BIN', 'Await')
        n.line = ln_aw
        n.kids.append(self.parse_primary())
        return n
    return self.parse_primary()


def _Parser_parse_primary(self: Parser) -> Node:
    e: Node = self.parse_atom()
    while True:
        if self.at('('):
            ln_call: int = self.cur().line
            self.adv()
            call: Node = new_node('CALL', 'Call')
            call.line = ln_call
            call.kids.append(e)
            add_group(call, 'func:', call.kids)
            call.kids = []
            if not self.at(')'):
                if self.looks_like_genexp():
                    gen: Node = new_node('SCGE', 'GeneratorExp')
                    gen.kids.append(self.parse_namedexpr())
                    while self.at('for') or self.at('async'):
                        gen.kids.append(self.parse_comp_for())
                    call.kids.append(gen)
                else:
                    seen_kw: int = 0
                    seen_dstar: int = 0
                    kw_seen: dict[str, int] = {}
                    while True:
                        if self.at('*'):
                            if seen_dstar == 1:
                                raise ValueError('iterable argument unpacking follows keyword argument unpacking')
                            ln_st: int = self.cur().line
                            self.adv()
                            st: Node = new_node('BIN', 'Starred')
                            st.line = ln_st
                            wc0: int = self.walrus_ok
                            self.walrus_ok = 0
                            st.kids.append(self.parse_namedexpr())
                            self.walrus_ok = wc0
                            call.kids.append(st)
                        elif self.at('**'):
                            seen_kw = 1
                            seen_dstar = 1
                            self.adv()
                            wc1: int = self.walrus_ok
                            self.walrus_ok = 0
                            kw: Node = self.parse_namedexpr()
                            self.walrus_ok = wc1
                            g: Group = Group()
                            g.label = 'keyword **:'
                            g.kids = [kw]
                            call.groups.append(g)
                        elif self.at('NAME') and self.pk(1).kind == '=':
                            kn: str = self.adv().text
                            if kn in kw_seen:
                                raise ValueError('keyword argument repeated: ' + kn)
                            kw_seen[kn] = 1
                            seen_kw = 1
                            self.adv()
                            wc2: int = self.walrus_ok
                            self.walrus_ok = 0
                            kv: Node = self.parse_namedexpr()
                            self.walrus_ok = wc2
                            g2: Group = Group()
                            g2.label = 'keyword ' + kn + ':'
                            g2.kids = [kv]
                            call.groups.append(g2)
                        else:
                            if seen_kw == 1:
                                raise ValueError('positional argument follows keyword argument')
                            wc3: int = self.walrus_ok
                            if self.comp_iter > 0:
                                self.walrus_ok = 0
                            else:
                                self.walrus_ok = 1
                            call.kids.append(self.parse_namedexpr())
                            self.walrus_ok = wc3
                        if not self.eat(','):
                            break
                        if self.at(')'):
                            break
            self.expect(')')
            if len(call.kids) > 0:
                ag: Group = Group()
                ag.label = 'args:'
                ag.kids = call.kids
                call.groups.insert(1, ag)
            call.kids = []
            e = self.maybe_func_arrow(call)
        elif self.at('['):
            ln_sub: int = self.cur().line
            self.adv()
            sub: Node = new_node('BIN', 'Subscript')
            sub.line = ln_sub
            sub.kids.append(e)
            sub.kids.append(self.parse_subscript_slice())
            self.expect(']')
            e = sub
        elif self.at('.'):
            ln_attr: int = self.cur().line
            self.adv()
            attr: str = self.expect('NAME').text
            at_node: Node = new_node('BIN', 'Attribute(.' + attr + ')')
            at_node.line = ln_attr
            at_node.kids.append(e)
            e = at_node
        else:
            break
    return e

def _Parser_parse_atom(self: Parser) -> Node:
    # Expression line metadata: record the first token's line on atom nodes
    # without overwriting a child's existing line (parens preserve inner lines),
    # so lowering updates cur_line accurately across multiline constructs.
    ln: int = self.cur().line
    self.nest_depth += 1
    if self.nest_depth > 150:
        raise ValueError('maximum nesting depth exceeded')
    n: Node = self.parse_atom_impl()
    self.nest_depth -= 1
    if n.line == 0:
        n.line = ln
    return n


def _Parser_parse_atom_impl(self: Parser) -> Node:
    k: str = self.cur().kind
    if k == 'INT':
        t: Tok = self.adv()
        return new_node('LEAF', 'Constant(' + str(t.ival) + ')')
    if k == 'INTU64':
        t1: Tok = self.adv()
        return new_node('LEAF', 'Constant(' + t1.text + 'u64)')
    if k == 'INTBIG':
        t2: Tok = self.adv()
        return new_node('LEAF', 'Constant(big ' + t2.text + ')')
    if k == 'BYTES':
        t3: Tok = self.adv()
        merged: str = t3.text
        while self.at('BYTES'):
            merged += self.adv().text
        if self.at('STRING') or self.at('FSTRING'):
            raise ValueError('cannot mix bytes and nonbytes literals')
        return new_node('LEAF', 'Constant(b' + quote_bytes(merged) + ')')
    if k == 'FLOAT':
        t4: Tok = self.adv()
        fnode: Node = new_node('LEAF', 'Constant(' + format(t4.fval, '.6g') + ')')
        # Mark float literals in labels (not dumped) so typecheck distinguishes 0.0 from 0
        # despite %.6g formatting.
        fnode.labels.append('float')
        # Store round-trip 17-digit decimal text for const.float (%.6g has only 6 digits).
        fnode.ftext = format(t4.fval, '.17e')
        return fnode
    if k == 'COMPLEX':
        t5: Tok = self.adv()
        cnode: Node = new_node('LEAF', 'Constant(' + format(t5.fval, '.6g') + 'j)')
        cnode.labels.append('complex')
        cnode.ftext = format(t5.fval, '.17e')
        return cnode
    if k == 'STRING' or k == 'FSTRING' or k == 'TSTRING':
        parts: list[Tok] = []
        while self.at('STRING') or self.at('FSTRING') or self.at('TSTRING'):
            parts.append(self.adv())
        if self.at('BYTES'):
            raise ValueError('cannot mix bytes and nonbytes literals')
        has_f: bool = False
        for p in parts:
            if p.kind == 'FSTRING' or p.kind == 'TSTRING':
                has_f = True
        if not has_f:
            merged2: str = ''
            for p2 in parts:
                merged2 += p2.text
            return new_node('LEAF', 'Constant(' + quote_str(merged2) + ')')
        jn: Node = new_node('SEQ', 'JoinedStr')
        for p3 in parts:
            if p3.kind == 'TSTRING':
                jn.params = 'template'
            if p3.kind == 'STRING':
                if len(p3.text) > 0:
                    jn.kids.append(new_node('LEAF', 'Constant(' + quote_str(p3.text) + ')'))
            else:
                vals: list[Node] = self.parse_fstring_values(p3)
                for v in vals:
                    jn.kids.append(v)
        return jn
    if k == 'True':
        self.adv()
        return new_node('LEAF', 'Constant(True)')
    if k == 'False':
        self.adv()
        return new_node('LEAF', 'Constant(False)')
    if k == 'None':
        self.adv()
        return new_node('LEAF', 'Constant(None)')
    if k == '...':
        self.adv()
        return new_node('LEAF', 'Constant(Ellipsis)')
    if k == 'NAME':
        nm: str = self.adv().text
        if nm == 'go' and self.at('NAME'):
            g: Node = new_node('BIN', 'Go')
            g.kids.append(self.parse_primary())
            return g
        return new_node('LEAF', 'Name(' + nm + ')')
    if k == '(':
        return self.parse_paren()
    if k == '[':
        return self.parse_list_or_comp()
    if k == '{':
        return self.parse_dict_or_set()
    if k == 'lambda':
        return self.parse_lambda()
    if k == 'yield':
        self.adv()
        if self.at('from'):
            self.adv()
            n0: Node = new_node('BIN', 'YieldFrom')
            n0.kids.append(self.parse_namedexpr())
            return n0
        n1: Node = new_node('BIN', 'Yield')
        if not self.at_yield_end():
            n1.kids.append(self.parse_expr_list())
        return n1
    if k == '*':
        self.adv()
        n2: Node = new_node('BIN', 'Starred')
        n2.kids.append(self.parse_namedexpr())
        return n2
    if k == 'not':
        return self.parse_not()
    raise ValueError('unexpected token ' + k)


def _Parser_at_yield_end(self: Parser) -> bool:
    k: str = self.cur().kind
    if k == 'NEWLINE' or k == ')' or k == ']' or k == '}':
        return True
    if k == 'END' or k == ';' or k == 'in' or k == 'DEDENT':
        return True
    return False


def _Parser_parse_paren(self: Parser) -> Node:
    w: int = self.walrus_ok
    if self.comp_iter > 0:
        self.walrus_ok = 0
    else:
        self.walrus_ok = 1
    self.adv()
    if self.at(')'):
        self.adv()
        self.walrus_ok = w
        return new_node('SEQ', 'Tuple')
    if self.looks_like_genexp():
        gen: Node = new_node('SCGE', 'GeneratorExp')
        gen.kids.append(self.parse_namedexpr())
        while self.at('for') or self.at('async'):
            gen.kids.append(self.parse_comp_for())
        self.expect(')')
        self.walrus_ok = w
        return gen
    first: Node = self.parse_namedexpr()
    if self.at(','):
        t: Node = new_node('SEQ', 'Tuple')
        t.kids.append(first)
        while self.eat(','):
            if self.at(')'):
                break
            t.kids.append(self.parse_namedexpr())
        self.expect(')')
        self.walrus_ok = w
        return t
    self.expect(')')
    self.walrus_ok = w
    return first


def _Parser_parse_list_or_comp(self: Parser) -> Node:
    w: int = self.walrus_ok
    if self.comp_iter > 0:
        self.walrus_ok = 0
    else:
        self.walrus_ok = 1
    self.adv()
    if self.at(']'):
        self.adv()
        self.walrus_ok = w
        return new_node('SEQ', 'List')
    first: Node = self.parse_namedexpr()
    if self.at('for') or (self.at('async') and self.pk(1).kind == 'for'):
        n: Node = new_node('LC', 'ListComp')
        one_group(n, 'elt:', first)
        while self.at('for') or self.at('async'):
            n.kids.append(self.parse_comp_for())
        self.expect(']')
        self.walrus_ok = w
        return n
    n2: Node = new_node('SEQ', 'List')
    n2.kids.append(first)
    while self.eat(','):
        if self.at(']'):
            break
        n2.kids.append(self.parse_namedexpr())
    self.expect(']')
    self.walrus_ok = w
    return n2


def _Parser_parse_dict_or_set(self: Parser) -> Node:
    w: int = self.walrus_ok
    if self.comp_iter > 0:
        self.walrus_ok = 0
    else:
        self.walrus_ok = 1
    self.adv()
    if self.at('}'):
        self.adv()
        self.walrus_ok = w
        return new_node('LABELED', 'Dict')
    if self.at('**'):
        n: Node = new_node('LABELED', 'Dict')
        while True:
            if self.at('**'):
                self.adv()
                add_group(n, 'unpack:', [])
                one_group(n, 'value:', self.parse_namedexpr())
            else:
                kk: Node = self.parse_namedexpr()
                self.expect(':')
                one_group(n, 'key:', kk)
                one_group(n, 'value:', self.parse_namedexpr())
            if not self.eat(','):
                break
            if self.at('}'):
                break
        self.expect('}')
        self.walrus_ok = w
        return n
    first: Node = self.parse_namedexpr()
    if self.at(':'):
        self.adv()
        first_val: Node = self.parse_namedexpr()
        if self.at('for') or self.at('async'):
            dc: Node = new_node('DCMP', 'DictComp')
            one_group(dc, 'key:', first)
            one_group(dc, 'value:', first_val)
            while self.at('for') or self.at('async'):
                dc.kids.append(self.parse_comp_for())
            self.expect('}')
            self.walrus_ok = w
            return dc
        dn: Node = new_node('LABELED', 'Dict')
        one_group(dn, 'key:', first)
        one_group(dn, 'value:', first_val)
        while self.eat(','):
            if self.at('}'):
                break
            if self.at('**'):
                self.adv()
                add_group(dn, 'unpack:', [])
                one_group(dn, 'value:', self.parse_namedexpr())
                continue
            k2: Node = self.parse_namedexpr()
            self.expect(':')
            one_group(dn, 'key:', k2)
            one_group(dn, 'value:', self.parse_namedexpr())
        self.expect('}')
        self.walrus_ok = w
        return dn
    if self.at('for') or self.at('async'):
        sc: Node = new_node('SCGE', 'SetComp')
        sc.kids.append(first)
        while self.at('for') or self.at('async'):
            sc.kids.append(self.parse_comp_for())
        self.expect('}')
        self.walrus_ok = w
        return sc
    sn: Node = new_node('SEQ', 'Set')
    sn.kids.append(first)
    while self.eat(','):
        if self.at('}'):
            break
        sn.kids.append(self.parse_namedexpr())
    self.expect('}')
    self.walrus_ok = w
    return sn


def _Parser_parse_comp_for(self: Parser) -> Node:
    n: Node = new_node('COMPREH', 'Comprehension')
    is_async: bool = False
    if self.at('async'):
        self.adv()
        is_async = True
    if is_async:
        n.head = 'Comprehension async'
    self.expect('for')
    one_group(n, 'target:', self.parse_target_list())
    self.expect('in')
    ci: int = self.comp_iter
    self.comp_iter = ci + 1
    itn: Node = self.parse_or()
    self.comp_iter = ci
    one_group(n, 'iter:', itn)
    while self.at('if'):
        self.adv()
        one_group(n, 'if:', self.parse_or())
    return n


def _Parser_parse_target(self: Parser) -> Node:
    if self.at('*'):
        self.adv()
        n: Node = new_node('BIN', 'Starred')
        n.kids.append(self.parse_target())
        return n
    return self.parse_primary()


def _Parser_parse_target_list(self: Parser) -> Node:
    ln_tl: int = self.cur().line
    first: Node = self.parse_target()
    if not self.at(','):
        return first
    t: Node = new_node('SEQ', 'Tuple')
    t.line = ln_tl
    t.kids.append(first)
    while self.eat(','):
        if self.at('in') or self.at(':') or self.at(']') or self.at(')'):
            break
        t.kids.append(self.parse_target())
    return t


def _Parser_parse_annotation_expr(self: Parser) -> Node:
    return self.maybe_func_arrow(self.parse_namedexpr())


def _Parser_maybe_func_arrow(self: Parser, e: Node) -> Node:
    if e.kind != 'CALL' or not self.at('->'):
        return e
    if len(e.groups) < 1 or len(e.groups) > 2:
        return e
    fg: Group = e.groups[0]
    if len(fg.kids) != 1 or fg.kids[0].kind != 'LEAF':
        return e
    fname: str = fg.kids[0].head
    if fname != 'Name(func)' and fname != 'Name(fn)':
        return e
    args_kids: list[Node] = []
    if len(e.groups) == 2:
        if e.groups[1].label != 'args:':
            return e
        args_kids = e.groups[1].kids
    self.adv()
    ret: Node = self.parse_annotation_expr()
    lst: Node = new_node('SEQ', 'List')
    lst.kids = args_kids
    tup: Node = new_node('SEQ', 'Tuple')
    tup.kids.append(lst)
    tup.kids.append(ret)
    base: Node = new_node('LEAF', 'Name(Callable)')
    sub: Node = new_node('BIN', 'Subscript')
    sub.kids.append(base)
    sub.kids.append(tup)
    return sub


def _Parser_fstring_pos(tok: Tok, idx: int) -> tuple[int, int]:
    s: str = tok.text
    ln: int = tok.body_line
    col: int = tok.body_col
    if ln <= 0:
        ln = tok.line
    if col <= 0:
        col = tok.col
    k: int = 0
    while k < idx and k < len(s):
        if ord(s[k]) == 10:
            ln += 1
            col = 1
        else:
            col += 1
        k += 1
    return (ln, col)

def _Parser_fstring_sub_index(expr_src: str, sub_line: int, sub_col: int) -> int:
    idx: int = 0
    if sub_line <= 1:
        idx = sub_col - 2
    else:
        ln: int = 1
        pos: int = 0
        while ln < sub_line and pos < len(expr_src):
            if ord(expr_src[pos]) == 10:
                ln += 1
            pos += 1
        idx = pos + sub_col - 1
    if idx < 0:
        idx = 0
    if idx > len(expr_src) + 1:
        idx = len(expr_src) + 1
    return idx

def _Parser_fstring_map_lines(n: Node, delta: int) -> None:
    if n.line > 0:
        n.line = n.line + delta
    for k in n.kids:
        _Parser_fstring_map_lines(k, delta)
    for g in n.groups:
        for k in g.kids:
            _Parser_fstring_map_lines(k, delta)
    for d in n.dec_exprs:
        _Parser_fstring_map_lines(d, delta)

def _Parser_parse_fstring_values(self: Parser, tok: Tok) -> list[Node]:
    out: list[Node] = []
    s: str = tok.text
    lit: str = ''
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == '{' and i + 1 < len(s) and s[i + 1] == '{':
            lit += '{'
            i += 2
            continue
        if c == '}' and i + 1 < len(s) and s[i + 1] == '}':
            lit += '}'
            i += 2
            continue
        if c == '}':
            raise ValueError('single } in f-string')
        if c != '{':
            if c == chr(92) and not tok.raw:
                if i + 1 < len(s) and (s[i + 1] == '{' or s[i + 1] == '}'):
                    lit += c
                    i += 1
                else:
                    rr: tuple[str, int] = decode_escape(s, i, False)
                    lit += rr[0]
                    i = rr[1]
            else:
                lit += c
                i += 1
            continue
        if len(lit) > 0:
            out.append(new_node('LEAF', 'Constant(' + quote_str(lit) + ')'))
            lit = ''
        i += 1
        expr_start: int = i
        depth: int = 0
        quote: str = ''
        triple_q: bool = False
        conv_pos: int = -1
        spec_pos: int = -1
        while i < len(s):
            ch: str = s[i]
            if len(quote) != 0:
                if ch == chr(92):
                    i += 2
                    if i > len(s):
                        i = len(s)
                    continue
                if ch == quote:
                    if triple_q and i + 2 < len(s) and s[i + 1] == quote and s[i + 2] == quote:
                        quote = ''
                        triple_q = False
                        i += 3
                        continue
                    if not triple_q:
                        quote = ''
                i += 1
                continue
            if ch == dq() or ch == chr(39):
                quote = ch
                triple_q = i + 2 < len(s) and s[i + 1] == ch and s[i + 2] == ch
                if triple_q:
                    i += 3
                else:
                    i += 1
                continue
            if ch == '#' and spec_pos < 0:
                while i < len(s) and ord(s[i]) != 10:
                    i += 1
                continue
            if ch == '(' or ch == '[' or ch == '{':
                depth += 1
                i += 1
                continue
            if ch == ')' or ch == ']':
                depth -= 1
                i += 1
                continue
            if ch == '}':
                if depth == 0:
                    break
                depth -= 1
                i += 1
                continue
            if depth == 0 and spec_pos < 0 and ch == '!' and i + 1 < len(s) and s[i + 1] != '=':
                if conv_pos < 0:
                    conv_pos = i
            if depth == 0 and ch == ':' and spec_pos < 0:
                spec_pos = i
            i += 1
        if i >= len(s):
            raise ValueError('unterminated f-string expression')
        expr_end: int = i
        if conv_pos >= 0 and conv_pos < expr_end:
            expr_end = conv_pos
        if spec_pos >= 0 and spec_pos < expr_end:
            expr_end = spec_pos
        raw: str = s[expr_start:expr_end]
        self_doc: bool = False
        e2: int = len(raw)
        while e2 > 0 and (raw[e2 - 1] == ' ' or ord(raw[e2 - 1]) == 9):
            e2 -= 1
        if e2 > 0 and raw[e2 - 1] == '=':
            prev: str = ''
            if e2 >= 2:
                prev = raw[e2 - 2]
            if prev != '=' and prev != '!' and prev != '<' and prev != '>':
                self_doc = True
        expr_src: str = raw
        if self_doc:
            eqp: int = raw.rfind('=')
            expr_src = raw[:eqp]
        lead: int = -1
        kk: int = 0
        while kk < len(expr_src):
            cc: str = expr_src[kk]
            if cc != ' ' and ord(cc) != 9 and ord(cc) != 10:
                lead = kk
                break
            kk += 1
        if lead < 0:
            raise ValueError('empty expression in f-string')
        expr_src = expr_src[lead:]
        expr_off: int = expr_start + lead
        base_pos: tuple[int, int] = _Parser_fstring_pos(tok, expr_off)
        base_line: int = base_pos[0]
        if self_doc:
            out.append(new_node('LEAF', 'Constant(' + quote_str(raw) + ')'))
        conv: int = -1
        if self_doc and spec_pos < 0:
            conv = 114
        wrapped: str = '(' + expr_src + ')'
        sub: Parser = Parser(Lexer(wrapped).run())
        ve: Node = Node()
        try:
            ve = sub.parse_fstring_expr()
        except ValueError:
            sl: int = sub.err_line
            sc: int = sub.err_col
            sel: int = sub.err_end_line
            sec: int = sub.err_end_col
            if sc == 0:
                spos: int = sub.pos
                if spos >= len(sub.toks):
                    spos = len(sub.toks) - 1
                if spos < 0:
                    spos = 0
                st: Tok = sub.toks[spos]
                sl = st.line
                sc = st.col
                wd: int = len(st.text)
                if st.kind in ('STRING', 'BYTES', 'FSTRING', 'TSTRING'):
                    wd = 1
                if wd < 1:
                    wd = 1
                sel = st.line
                sec = st.col + wd
            si: int = _Parser_fstring_sub_index(expr_src, sl, sc)
            ei: int = _Parser_fstring_sub_index(expr_src, sel, sec)
            p0: tuple[int, int] = _Parser_fstring_pos(tok, expr_off + si)
            p1: tuple[int, int] = _Parser_fstring_pos(tok, expr_off + ei)
            self.err_line = p0[0]
            self.err_col = p0[1]
            self.err_end_line = p1[0]
            self.err_end_col = p1[1]
            raise
        if self.canonical_parse == 0:
            _Parser_fstring_map_lines(ve, base_line - 1)
        fv: Node = new_node('FMT', 'FormattedValue(conv=' + str(conv) + ')')
        if self.canonical_parse == 0:
            if ve.line > 0:
                fv.line = ve.line
            else:
                fv.line = base_line
        if tok.kind == 'TSTRING':
            fv.params = expr_src.strip()
        one_group(fv, 'value:', ve)
        if conv_pos >= 0 and conv_pos < i:
            p: int = conv_pos + 1
            if p < len(s):
                cv: str = s[p]
                if cv == 's':
                    conv = 115
                elif cv == 'r':
                    conv = 114
                elif cv == 'a':
                    conv = 97
                else:
                    raise ValueError('invalid conversion in f-string')
                p += 1
            if p < i and s[p] != ':' and s[p] != '}':
                raise ValueError('unexpected chars after conversion')
            fv.head = 'FormattedValue(conv=' + str(conv) + ')'
        if spec_pos >= 0 and spec_pos < i:
            spec_src: str = s[spec_pos + 1:i]
            stok: Tok = Tok()
            stok.kind = 'FSTRING'
            stok.text = spec_src
            stok.raw = tok.raw
            if self.canonical_parse == 0:
                spos2: tuple[int, int] = _Parser_fstring_pos(tok, spec_pos + 1)
                stok.line = spos2[0]
                stok.body_line = spos2[0]
                stok.body_col = spos2[1]
            spec_vals: list[Node] = self.parse_fstring_values(stok)
            if len(spec_vals) > 0:
                spec_node: Node = new_node('SEQ', 'JoinedStr')
                spec_node.kids = spec_vals
                one_group(fv, 'format_spec:', spec_node)
        out.append(fv)
        i += 1
    if len(lit) > 0:
        out.append(new_node('LEAF', 'Constant(' + quote_str(lit) + ')'))
    return out


def _Parser_parse_fstring_expr(self: Parser) -> Node:
    self.skip_newlines()
    e: Node = self.parse_expr_list()
    self.skip_newlines()
    if not self.at('END'):
        raise ValueError('trailing tokens in f-string expression')
    return e


def _Parser_parse_subscript_slice(self: Parser) -> Node:
    w: int = self.walrus_ok
    if self.comp_iter > 0:
        self.walrus_ok = 0
    else:
        self.walrus_ok = 1
    first: Node = Node()
    has_first: bool = False
    if not self.at(':'):
        first = self.parse_namedexpr()
        has_first = True
    if self.at(':'):
        ln_sl: int = self.cur().line
        self.adv()
        s: Node = new_node('LABELED', 'Slice')
        s.line = ln_sl
        if has_first:
            one_group(s, 'lower:', first)
        if not (self.at(']') or self.at(':') or self.at(',')):
            one_group(s, 'upper:', self.parse_namedexpr())
        if self.eat(':'):
            if not (self.at(']') or self.at(',')):
                one_group(s, 'step:', self.parse_namedexpr())
        first = s
        has_first = True
    if not self.at(','):
        self.walrus_ok = w
        return first
    t: Node = new_node('SEQ', 'Tuple')
    t.line = first.line
    t.kids.append(first)
    while self.eat(','):
        if self.at(']'):
            break
        item: Node = Node()
        has_item: bool = False
        if not self.at(':'):
            item = self.parse_namedexpr()
            has_item = True
        if self.at(':'):
            ln_sl2: int = self.cur().line
            self.adv()
            s2: Node = new_node('LABELED', 'Slice')
            s2.line = ln_sl2
            if has_item:
                one_group(s2, 'lower:', item)
            if not (self.at(']') or self.at(':') or self.at(',')):
                one_group(s2, 'upper:', self.parse_namedexpr())
            if self.eat(':'):
                if not (self.at(']') or self.at(',')):
                    one_group(s2, 'step:', self.parse_namedexpr())
            item = s2
        t.kids.append(item)
    self.walrus_ok = w
    return t


def _Parser_looks_like_genexp(self: Parser) -> bool:
    depth: int = 0
    i: int = self.pos
    while i < len(self.toks):
        k: str = self.toks[i].kind
        if k == '(' or k == '[' or k == '{':
            depth += 1
        elif k == ')' or k == ']' or k == '}':
            if depth == 0:
                return False
            depth -= 1
        elif k == 'for' and depth == 0:
            return True
        elif k == 'END':
            return False
        i += 1
    return False


def dq() -> str:
    return chr(34)

def quote_str(s: str) -> str:
    pieces: list[str] = [dq()]
    for c in s:
        if c == dq():
            pieces.append(chr(92) + dq())
        elif c == chr(92):
            pieces.append(chr(92) + chr(92))
        elif ord(c) == 10:
            pieces.append(chr(92) + 'n')
        elif ord(c) == 9:
            pieces.append(chr(92) + 't')
        else:
            pieces.append(c)
    pieces.append(dq())
    return ''.join(pieces)

def to_latin1_text(c: str) -> str:
    if ord(c) < 128:
        return c
    out: str = ''
    for b in c.encode():
        out += chr(b)
    return out

def quote_bytes(s: str) -> str:
    pieces: list[str] = [dq()]
    for c in s:
        o: int = ord(c)
        if o == 34:
            pieces.append(chr(92) + dq())
        elif o == 92:
            pieces.append(chr(92) + chr(92))
        elif o == 10:
            pieces.append(chr(92) + 'n')
        elif o == 9:
            pieces.append(chr(92) + 't')
        elif o > 255:
            pieces.append(c)
        elif o >= 128:
            pieces.append(chr(57344 + o))
        else:
            pieces.append(c)
    pieces.append(dq())
    return ''.join(pieces)

def _Parser_looks_like_struct_def(self: Parser) -> bool:
    if self.cur().kind != 'NAME' or self.cur().text != 'struct':
        return False
    return self.pk(1).kind == 'NAME' and self.pk(2).kind == ':' and self.pk(3).kind == 'NEWLINE' and self.pk(4).kind == 'INDENT'


def _Parser_parse_structdef(self: Parser, decorators: list[Node]) -> Node:
    self.adv()
    sname: str = self.expect('NAME').text
    self.expect(':')
    self.expect('NEWLINE')
    if not self.at('INDENT'):
        raise ValueError('expected an indented block')
    self.adv()
    self.skip_newlines()
    n: Node = new_node('STRUCTDEF', 'StructDef(' + sname + ')')
    n.dec_exprs = decorators
    n.decorators = decorators
    while not self.at('DEDENT') and not self.at('END'):
        if self.at('def'):
            one_group(n, 'method:', self.parse_funcdef([], False))
            self.skip_newlines()
            continue
        if self.at('@'):
            one_group(n, 'method:', self.parse_decorated())
            self.skip_newlines()
            continue
        if self.at('async') and self.pk(1).kind == 'def':
            self.adv()
            one_group(n, 'method:', self.parse_funcdef([], True))
            self.skip_newlines()
            continue
        fname: str = self.expect('NAME').text
        self.expect(':')
        ftype: Node = self.parse_namedexpr()
        one_group(n, 'field ' + fname + ':', ftype)
        if self.eat('='):
            fdef: Node = self.parse_namedexpr()
            one_group(n, 'default ' + fname + ':', fdef)
        if self.at('NEWLINE') or self.at(';'):
            self.adv()
        self.skip_newlines()
    if self.at('DEDENT'):
        self.adv()
    return n


def _Parser_is_compound_stmt(k: str) -> bool:
    return k == 'IF' or k == 'WHILE' or k == 'FOR' or k == 'FUNCDEF' or k == 'CLASSDEF' or k == 'TRY' or k == 'WITH' or k == 'MATCH' or k == 'STRUCTDEF'

def _Parser_parse_stmt_line(self: Parser, out: list[Node]) -> None:
    s: Node = self.parse_statement()
    out.append(s)
    if _Parser_is_compound_stmt(s.kind):
        return
    while True:
        k: str = self.cur().kind
        if k == ';':
            self.adv()
            if self.at('NEWLINE') or self.at('END') or self.at('DEDENT'):
                break
            if self.at(';'):
                raise ValueError('invalid syntax')
            line0: int = self.cur().line
            s2: Node = self.parse_simple_statement()
            s2.line = line0
            out.append(s2)
            continue
        if k == 'NEWLINE' or k == 'END' or k == 'DEDENT':
            break
        raise ValueError('unexpected token after statement')
    if self.at('NEWLINE'):
        self.adv()
def _Parser_parse_import(self: Parser) -> Node:
    self.adv()
    head: str = 'Import'
    bound: list[str] = []
    while True:
        nm: str = self.parse_dotted_name()
        bname: str = nm
        if self.at('as'):
            self.adv()
            bname = self.expect('NAME').text
            nm = nm + ' as ' + bname
        head += ' ' + nm
        bound.append(bname)
        if not self.eat(','):
            break
    n: Node = new_node('LEAF', head)
    n.imp_names = bound
    return n


def _Parser_parse_cimport(self: Parser) -> Node:
    self.adv()
    head: str = 'CImport'
    while True:
        nm: str = self.parse_dotted_name()
        if self.at('as'):
            self.adv()
            nm = nm + ' as ' + self.expect('NAME').text
        head += ' ' + nm
        if not self.eat(','):
            break
    return new_node('LEAF', head)


def _Parser_parse_dotted_name(self: Parser) -> str:
    nm: str = self.expect('NAME').text
    while self.at('.'):
        self.adv()
        nm += '.' + self.expect('NAME').text
    return nm
