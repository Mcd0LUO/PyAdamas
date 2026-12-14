    # ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
    # 本文件：parser_atom.py —— selfhost/parser.py 第 3/3 段（原行 2308-2969，按原行序纯文本切片，无逻辑改动）。
    # 顺序契约：parser.py → parser_parse.py → parser_atom.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
    # 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
    # ── R43-SPLIT-HEADER 结束 ──
    def parse_atom(self) -> Node:
        # R48 P0：表达式行号元数据。stage0 的 Expr 节点带 token 行号（syntax/
        # expr_atom.cpp：int ln = cur().line 后建节点），lower 的 expr(e) 用它
        # 改写 cur_line。原子节点的行号 = 该原子首个 token 的行（多行 list/多行
        # 括号表达式里元素各按自己所在行标注）。子节点已有行号时不覆盖（括号
        # 表达式保留内部节点的行）。
        ln: int = self.cur().line
        n: Node = self.parse_atom_impl()
        if n.line == 0:
            n.line = ln
        return n

    def parse_atom_impl(self) -> Node:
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
            # labels 标记 float 字面量：dump 的 LEAF 分支不读 labels，ast 输出不变；
            # 但 %.6g 会把 0.0 打成 '0'，自举 typecheck 需要这个标记区分 int/float。
            fnode.labels.append('float')
            # const.float 需要全精度：%.6g 只有 6 位，存一份可回转的 17 位文本。
            fnode.ftext = format(t4.fval, '.17e')
            return fnode
        if k == 'COMPLEX':
            t5: Tok = self.adv()
            return new_node('LEAF', 'Constant(' + format(t5.fval, '.6g') + 'j)')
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

    def at_yield_end(self) -> bool:
        k: str = self.cur().kind
        if k == 'NEWLINE' or k == ')' or k == ']' or k == '}':
            return True
        if k == 'END' or k == ';' or k == 'in' or k == 'DEDENT':
            return True
        return False

    def parse_paren(self) -> Node:
        self.adv()
        if self.at(')'):
            self.adv()
            return new_node('SEQ', 'Tuple')
        if self.looks_like_genexp():
            gen: Node = new_node('SCGE', 'GeneratorExp')
            gen.kids.append(self.parse_namedexpr())
            while self.at('for') or self.at('async'):
                gen.kids.append(self.parse_comp_for())
            self.expect(')')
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
            return t
        self.expect(')')
        return first

    def parse_list_or_comp(self) -> Node:
        self.adv()
        if self.at(']'):
            self.adv()
            return new_node('SEQ', 'List')
        first: Node = self.parse_namedexpr()
        if self.at('for') or (self.at('async') and self.pk(1).kind == 'for'):
            n: Node = new_node('LC', 'ListComp')
            one_group(n, 'elt:', first)
            while self.at('for') or self.at('async'):
                n.kids.append(self.parse_comp_for())
            self.expect(']')
            return n
        n2: Node = new_node('SEQ', 'List')
        n2.kids.append(first)
        while self.eat(','):
            if self.at(']'):
                break
            n2.kids.append(self.parse_namedexpr())
        self.expect(']')
        return n2

    def parse_dict_or_set(self) -> Node:
        self.adv()
        if self.at('}'):
            self.adv()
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
            return dn
        if self.at('for') or self.at('async'):
            sc: Node = new_node('SCGE', 'SetComp')
            sc.kids.append(first)
            while self.at('for') or self.at('async'):
                sc.kids.append(self.parse_comp_for())
            self.expect('}')
            return sc
        sn: Node = new_node('SEQ', 'Set')
        sn.kids.append(first)
        while self.eat(','):
            if self.at('}'):
                break
            sn.kids.append(self.parse_namedexpr())
        self.expect('}')
        return sn

    def parse_comp_for(self) -> Node:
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
        one_group(n, 'iter:', self.parse_or())
        while self.at('if'):
            self.adv()
            one_group(n, 'if:', self.parse_or())
        return n

    def parse_target(self) -> Node:
        if self.at('*'):
            self.adv()
            n: Node = new_node('BIN', 'Starred')
            n.kids.append(self.parse_target())
            return n
        return self.parse_primary()

    def parse_target_list(self) -> Node:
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

    def parse_annotation_expr(self) -> Node:
        return self.maybe_func_arrow(self.parse_namedexpr())

    def maybe_func_arrow(self, e: Node) -> Node:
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

    def parse_fstring_values(self, tok: Tok) -> list[Node]:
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
            if self_doc:
                out.append(new_node('LEAF', 'Constant(' + quote_str(raw) + ')'))
            conv: int = -1
            if self_doc and spec_pos < 0:
                conv = 114
            wrapped: str = '(' + expr_src + ')'
            sub: Parser = Parser(Lexer(wrapped).run())
            ve: Node = sub.parse_fstring_expr()
            fv: Node = new_node('FMT', 'FormattedValue(conv=' + str(conv) + ')')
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
                if spec_pos >= 0 and spec_pos > conv_pos:
                    p = spec_pos
                if p < i and s[p] != ':' and s[p] != '}':
                    raise ValueError('unexpected chars after conversion')
                fv.head = 'FormattedValue(conv=' + str(conv) + ')'
            if spec_pos >= 0 and spec_pos < i:
                spec_src: str = s[spec_pos + 1:i]
                stok: Tok = Tok()
                stok.kind = 'FSTRING'
                stok.text = spec_src
                stok.raw = tok.raw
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

    def parse_fstring_expr(self) -> Node:
        self.skip_newlines()
        e: Node = self.parse_expr_list()
        self.skip_newlines()
        if not self.at('END'):
            raise ValueError('trailing tokens in f-string expression')
        return e

    def parse_subscript_slice(self) -> Node:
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
        return t

    def looks_like_genexp(self) -> bool:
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



# ────────── AST dump（格式与 src/common/ast_dump.cpp 逐字节对齐） ──────────

def dump_node(n: Node, ind: int, out: list[str]) -> None:
    k: str = n.kind
    if k == 'LEAF':
        out.append(pad(ind) + n.head)
        return
    if k == 'SEQ':
        out.append(pad(ind) + n.head)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k == 'BIN':
        out.append(pad(ind) + n.head)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k == 'LABELED' or k == 'CALL':
        out.append(pad(ind) + n.head)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        return
    if k == 'CMP':
        out.append(pad(ind) + n.head)
        dump_node(n.kids[0], ind + 1, out)
        i: int = 1
        while i < len(n.kids):
            out.append(pad(ind + 1) + 'op: ' + n.labels[i - 1])
            dump_node(n.kids[i], ind + 1, out)
            i += 1
        return
    if k == 'LC':
        out.append(pad(ind) + n.head)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k == 'SCGE':
        out.append(pad(ind) + n.head)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k == 'DCMP':
        out.append(pad(ind) + n.head)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k == 'IF' or k == 'WHILE' or k == 'FOR' or k == 'TRY' or k == 'STRUCTDEF' or k == 'FMT':
        out.append(pad(ind) + n.head)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        return
    if k == 'FUNCDEF':
        out.append(pad(ind) + n.head)
        gi: int = 0
        while gi < len(n.groups) and n.groups[gi].label == 'decorator:':
            out.append(pad(ind + 1) + 'decorator:')
            for c in n.groups[gi].kids:
                dump_node(c, ind + 2, out)
            gi += 1
        out.append(pad(ind + 1) + 'params:' + n.params)
        while gi < len(n.groups):
            g: Group = n.groups[gi]
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
            gi += 1
        return
    if k == 'CLASSDEF':
        out.append(pad(ind) + n.head)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        return
    if k == 'WITH':
        out.append(pad(ind) + n.head)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        for g in n.groups:
            for c in g.kids:
                dump_node(c, ind + 2, out)
        return
    if k == 'MATCH':
        out.append(pad(ind) + n.head)
        dump_node(n.kids[0], ind + 1, out)
        i2: int = 0
        while i2 < len(n.groups):
            out.append(pad(ind + 1) + 'case guard=' + n.labels[i2])
            for c in n.groups[i2].kids:
                dump_node(c, ind + 2, out)
            i2 += 1
        return
    if k == 'LAMBDA':
        out.append(pad(ind) + n.head)
        out.append(pad(ind + 1) + 'params:' + n.params)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k == 'COMPREH':
        out.append(pad(ind) + n.head)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        return
    raise ValueError('unknown node kind ' + k)

def encode_out(text: str) -> str:
    pieces: list[str] = []
    for c in text:
        o: int = ord(c)
        if o >= 57472 and o <= 57599:
            pieces.append(chr(o - 57344))
        elif o < 128:
            pieces.append(c)
        else:
            for b in c.encode():
                pieces.append(chr(b))
    return ''.join(pieces)

def parse_source(src: str) -> Node:
    toks: list[Tok] = Lexer(src).run()
    return Parser(toks).parse()

def read_source(path: str) -> str:
    f = open(path, 'r')
    src: str = f.read()
    f.close()
    if len(src) > 0 and ord(src[0]) == 65279:
        src = src[1:]
    if src.find(chr(13)) >= 0:
        pieces: list[str] = []
        i: int = 0
        while i < len(src):
            c: str = src[i]
            if ord(c) == 13:
                pieces.append(chr(10))
                if i + 1 < len(src) and ord(src[i + 1]) == 10:
                    i += 1
            else:
                pieces.append(c)
            i += 1
        src = ''.join(pieces)
    return src

def dump_module(mod: Node) -> None:
    out: list[str] = []
    dump_node(mod, 0, out)
    buf: list[str] = []
    for line in out:
        buf.append(line)
        buf.append(chr(10))
    fo = open('/dev/stdout', 'w', encoding='latin-1')
    fo.write(encode_out(''.join(buf)))
    fo.close()

def run_main() -> int:
    args: list[str] = sys.argv
    if len(args) < 2:
        return 2
    mod: Node = parse_source(read_source(args[1]))
    dump_module(mod)
    return 0

def main() -> int:
    try:
        return run_main()
    except ValueError as e:
        sys.stderr.write(str(e) + chr(10))
        return 2
    except IndexError as e2:
        sys.stderr.write(str(e2) + chr(10))
        return 2

if __name__ == '__main__':
    sys.exit(main())
