# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：parser_parse.py —— selfhost/parser.py 第 2/3 段（原行 1139-2307，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：parser.py → parser_parse.py → parser_atom.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def pat_tok_text(t: Tok) -> str:
    # 模式需要区分字符串与同名捕获；词法器给出的 text 已无引号。
    if t.kind == "STRING":
        return quote_str(t.text)
    if t.kind == "BYTES":
        return "b" + quote_bytes(t.text)
    if t.kind == "FSTRING" or t.kind == "TSTRING":
        return t.kind[0].lower() + quote_str(t.text)
    return t.text


class Parser:
    toks: list[Tok]
    pos: int
    pending_annots: list[Node]
    pending_kinds: list[str]
    err_line: int
    def __init__(self, toks: list[Tok]) -> None:
        self.toks = toks
        self.pos = 0
        self.pending_annots = []
        self.pending_kinds = []
        # 解析失败时记下当前 token 行（typecheck 的 parse-error 行号用；
        # dump/ast 输出不读）。
        self.err_line = 0

    def cur(self) -> Tok:
        return self.toks[self.pos]

    def pk(self, n: int) -> Tok:
        i: int = self.pos + n
        if i >= len(self.toks):
            i = len(self.toks) - 1
        return self.toks[i]

    def at(self, kind: str) -> bool:
        return self.toks[self.pos].kind == kind

    def at_any(self, a: str, b: str) -> bool:
        k: str = self.toks[self.pos].kind
        return k == a or k == b

    def adv(self) -> Tok:
        t: Tok = self.toks[self.pos]
        self.pos += 1
        return t

    def eat(self, kind: str) -> bool:
        if self.toks[self.pos].kind == kind:
            self.pos += 1
            return True
        return False

    def expect(self, kind: str) -> Tok:
        if self.toks[self.pos].kind != kind:
            raise ValueError('expected ' + kind + ' got ' + self.toks[self.pos].kind)
        return self.adv()

    def skip_newlines(self) -> None:
        while self.at('NEWLINE') or self.at(';'):
            self.adv()

    def at_stmt_end(self) -> bool:
        return self.at('NEWLINE') or self.at(';') or self.at('END') or self.at('DEDENT')

    def at_expr_end(self) -> bool:
        k: str = self.cur().kind
        if k == 'NEWLINE' or k == 'END' or k == '=' or k == ')' or k == ']' or k == '}':
            return True
        if k == ':' or k == ';' or k == 'in' or k == 'DEDENT' or k == ',':
            return True
        return False

    # ────────── 语句 ──────────
    def parse(self) -> Node:
        mod: Node = new_node('SEQ', 'Module')
        self.skip_newlines()
        while not self.at('END'):
            try:
                mod.kids.append(self.parse_statement())
            except ValueError:
                if self.err_line == 0:
                    self.err_line = self.cur().line
                raise
            self.skip_newlines()
        return mod

    def parse_statement(self) -> Node:
        line0: int = self.cur().line
        n: Node = self.parse_statement_body()
        if n.line == 0:
            n.line = line0
        return n

    def parse_statement_body(self) -> Node:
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

    def parse_decorated(self) -> Node:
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
            # 带装饰器的语句，stage0 诊断行用的是 def/class 所在行（不是 @ 行）。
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

    def parse_suite(self) -> list[Node]:
        body: list[Node] = []
        if self.at('NEWLINE'):
            self.adv()
            if not self.at('INDENT'):
                raise ValueError('expected an indented block')
            self.adv()
            self.skip_newlines()
            while not self.at('DEDENT') and not self.at('END'):
                body.append(self.parse_statement())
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

    def parse_if(self) -> Node:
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

    def parse_while(self) -> Node:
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

    def parse_for(self, is_async: bool) -> Node:
        self.adv()
        head: str = 'For'
        if is_async:
            head = 'For async'
        n: Node = new_node('FOR', head)
        one_group(n, 'target:', self.parse_target_list())
        self.expect('in')
        one_group(n, 'iter:', self.parse_expr_list())
        self.expect(':')
        add_group(n, 'body:', self.parse_suite())
        if self.at('else'):
            self.adv()
            self.expect(':')
            add_group(n, 'orelse:', self.parse_suite())
        return n

    def parse_try(self) -> Node:
        self.adv()
        n: Node = new_node('TRY', 'Try')
        self.expect(':')
        add_group(n, 'body:', self.parse_suite())
        while self.at('except'):
            self.adv()
            ename: str = ''
            etype: Node = Node()
            if not self.at(':'):
                etype = self.parse_namedexpr()
                # PEP 758（3.14）：`except A, B:` 不带 as 时可省括号，按
                # TupleExpr 交给 lower（stage0 cpp-final:src/syntax/stmt.cpp 同口径）：
                # `except A, B as e:` 仍是 Python 2 写法，必须报错。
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
            self.adv()
            self.expect(':')
            n.elsebody = self.parse_suite()
        if self.at('finally'):
            self.adv()
            self.expect(':')
            add_group(n, 'finally:', self.parse_suite())
        return n

    def parse_with(self, is_async: bool) -> Node:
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
            n.kids.append(self.parse_namedexpr())
            if self.at('as'):
                self.adv()
                wt: Node = self.parse_target()
                self.collect_target_heads(wt, as_targets)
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

    def collect_target_heads(self, n: Node, out: list[str]) -> None:
        if n.kind == 'LEAF' and n.head.startswith('Name('):
            out.append(n.head[5:len(n.head) - 1])
            return
        if n.kind == 'SEQ' and (n.head == 'Tuple' or n.head == 'List'):
            for kid in n.kids:
                self.collect_target_heads(kid, out)

    def paren_with_items(self) -> bool:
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

    def skip_type_params(self) -> None:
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

    def parse_funcdef(self, decorators: list[Node], is_async: bool) -> Node:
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

    def parse_arguments(self) -> tuple[list[ArgRec], list[Node], list[Node]]:
        # 与版本参数串逐字节一致的参数结构；额外保留完整结构（脱糖要用：
        # lambda 合成函数需要 posonly/vararg/kwonly，注解用于 lambda 形参推断）。
        args_info: list[ArgRec] = []
        defaults: list[Node] = []
        kw_defaults: list[Node] = []
        kwonly: bool = False
        self.pending_annots = []
        self.pending_kinds = []
        if self.at(')'):
            return (args_info, defaults, kw_defaults)
        while True:
            if self.at('*'):
                self.adv()
                if self.at(',') or self.at(')'):
                    kwonly = True
                else:
                    av: ArgRec = make_arg(self.expect('NAME').text, 'vararg')
                    if self.eat(':'):
                        av.ann = self.parse_annotation_expr()
                    args_info.append(av)
                    self.pending_annots.append(av.ann)
                    self.pending_kinds.append('var')
                    kwonly = True
            elif self.at('**'):
                self.adv()
                ak: ArgRec = make_arg(self.expect('NAME').text, 'kwarg')
                if self.eat(':'):
                    ak.ann = self.parse_annotation_expr()
                args_info.append(ak)
                self.pending_annots.append(ak.ann)
                self.pending_kinds.append('arg')
                self.eat(',')
                break
            elif self.at('/'):
                self.adv()
                for ap in args_info:
                    if ap.kind == 'arg':
                        ap.kind = 'posonly'
            else:
                aname: str = self.expect('NAME').text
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
                    dv: Node = self.parse_namedexpr()
                    has_def = 1
                    if kwonly:
                        kw_defaults.append(dv)
                    else:
                        defaults.append(dv)
                args_info.append(aa)
                if kwonly:
                    if has_def == 1:
                        self.pending_kinds.append('kwd')
                    else:
                        self.pending_kinds.append('kw')
                else:
                    if has_def == 1:
                        self.pending_kinds.append('posd')
                    else:
                        self.pending_kinds.append('pos')
            if not self.eat(','):
                break
            if self.at(')'):
                break
        return (args_info, defaults, kw_defaults)

    def parse_classdef(self, decorators: list[Node]) -> Node:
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

    def parse_structdef(self) -> Node:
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

    def looks_like_match_stmt(self) -> bool:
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

    def parse_match(self) -> Node:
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

    def looks_like_struct_def(self) -> bool:
        if self.cur().kind != 'NAME' or self.cur().text != 'struct':
            return False
        return self.pk(1).kind == 'NAME' and self.pk(2).kind == ':' and self.pk(3).kind == 'NEWLINE' and self.pk(4).kind == 'INDENT'

    def parse_simple_statement(self) -> Node:
        k: str = self.cur().kind
        if k == 'return':
            self.adv()
            n0: Node = new_node('BIN', 'Return')
            if not self.at_stmt_end():
                n0.kids.append(self.parse_expr_list())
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
                n1.kids.append(self.parse_namedexpr())
                if self.at('from'):
                    self.adv()
                    n1.kids.append(self.parse_namedexpr())
            return n1
        if k == 'assert':
            self.adv()
            n2: Node = new_node('BIN', 'Assert')
            n2.kids.append(self.parse_namedexpr())
            if self.eat(','):
                # B02：msg 存 group（AST dump 只打 test，与 stage0 ast_dump 同形；
                # 降级期 stage0 lower_assert 会求值 msg 并转 str）。
                one_group(n2, 'msg:', self.parse_namedexpr())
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
        first: Node = self.parse_expr_list()
        if self.at('='):
            targets: list[Node] = [first]
            value: Node = Node()
            while self.eat('='):
                rhs: Node = self.parse_expr_list()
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
            one_group(n5, 'value:', self.parse_expr_list())
            return n5
        if self.at(':'):
            self.adv()
            n6: Node = new_node('LABELED', 'AnnAssign')
            one_group(n6, 'target:', first)
            one_group(n6, 'annotation:', self.parse_annotation_expr())
            if self.eat('='):
                one_group(n6, 'value:', self.parse_expr_list())
            return n6
        n7: Node = new_node('BIN', 'ExprStmt')
        n7.kids.append(first)
        return n7

    def aug_kind(self, k: str) -> str:
        match k:
            case '+=' | '-=' | '*=' | '/=' | '//=' | '%=' | '@=':
                return k
            case '&=' | '|=' | '^=' | '<<=' | '>>=' | '**=':
                return k
            case _:
                return ''

    def parse_import(self) -> Node:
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

    def parse_cimport(self) -> Node:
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

    def parse_dotted_name(self) -> str:
        nm: str = self.expect('NAME').text
        while self.at('.'):
            self.adv()
            nm += '.' + self.expect('NAME').text
        return nm

    def parse_import_from(self) -> Node:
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

    # ────────── 表达式 ──────────
    def parse_expr_list(self) -> Node:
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

    def parse_namedexpr(self) -> Node:
        if self.cur().kind == 'NAME' and self.pk(1).kind == ':=':
            n: Node = new_node('BIN', 'NamedExpr')
            n.line = self.cur().line
            n.kids.append(new_node('LEAF', 'Name(' + self.adv().text + ')'))
            self.adv()
            n.kids.append(self.parse_namedexpr())
            return n
        return self.parse_lambda_or_ifexp()

    def parse_lambda_or_ifexp(self) -> Node:
        if self.at('lambda'):
            return self.parse_lambda()
        return self.parse_ifexp()

    def parse_ifexp(self) -> Node:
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

    def parse_lambda(self) -> Node:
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
        n.kids.append(self.parse_namedexpr())
        return n

    def parse_lambda_params(self) -> tuple[list[ArgRec], list[Node], list[Node]]:
        args_info: list[ArgRec] = []
        defaults: list[Node] = []
        kw_defaults: list[Node] = []
        kwonly: bool = False
        while True:
            if self.at('*'):
                self.adv()
                if self.at(','):
                    kwonly = True
                else:
                    av: ArgRec = make_arg(self.expect('NAME').text, 'vararg')
                    args_info.append(av)
                    kwonly = True
            elif self.at('**'):
                self.adv()
                ak: ArgRec = make_arg(self.expect('NAME').text, 'kwarg')
                args_info.append(ak)
                self.eat(',')
                break
            elif self.at('/'):
                self.adv()
                for ap in args_info:
                    if ap.kind == 'arg':
                        ap.kind = 'posonly'
            else:
                an: str = self.expect('NAME').text
                akind: str = 'arg'
                if kwonly:
                    akind = 'kwonly'
                aa: ArgRec = make_arg(an, akind)
                if self.eat('='):
                    dv: Node = self.parse_namedexpr()
                    if kwonly:
                        kw_defaults.append(dv)
                    else:
                        defaults.append(dv)
                args_info.append(aa)
            if not self.eat(','):
                break
            if self.at(':'):
                break
        return (args_info, defaults, kw_defaults)

    def parse_or(self) -> Node:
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

    def parse_and(self) -> Node:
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

    def parse_not(self) -> Node:
        if self.at('not'):
            ln_not: int = self.cur().line
            self.adv()
            n: Node = new_node('BIN', 'UnaryOp(not)')
            n.line = ln_not
            n.kids.append(self.parse_not())
            return n
        return self.parse_comparison()

    def parse_comparison(self) -> Node:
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

    def parse_bitor(self) -> Node:
        lhs: Node = self.parse_bitxor()
        cnt_b: int = 0
        while self.at('|'):
            cnt_b += 1
            self.chain_guard(cnt_b)
            ln_b: int = self.cur().line
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_bitxor(), ln_b)
        return lhs

    def parse_bitxor(self) -> Node:
        lhs: Node = self.parse_bitand()
        cnt_x: int = 0
        while self.at('^'):
            cnt_x += 1
            self.chain_guard(cnt_x)
            ln_x: int = self.cur().line
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_bitand(), ln_x)
        return lhs

    def parse_bitand(self) -> Node:
        lhs: Node = self.parse_shift()
        cnt_an: int = 0
        while self.at('&'):
            cnt_an += 1
            self.chain_guard(cnt_an)
            ln_an: int = self.cur().line
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_shift(), ln_an)
        return lhs

    def parse_shift(self) -> Node:
        lhs: Node = self.parse_arith()
        cnt_s: int = 0
        while self.at('<<') or self.at('>>'):
            cnt_s += 1
            self.chain_guard(cnt_s)
            ln_s: int = self.cur().line
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_arith(), ln_s)
        return lhs

    def parse_arith(self) -> Node:
        lhs: Node = self.parse_term()
        cnt_ar: int = 0
        while self.at('+') or self.at('-') or self.at('@'):
            cnt_ar += 1
            self.chain_guard(cnt_ar)
            ln_ar: int = self.cur().line
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_term(), ln_ar)
        return lhs

    def parse_term(self) -> Node:
        lhs: Node = self.parse_factor()
        cnt_t: int = 0
        while self.at('*') or self.at('/') or self.at('//') or self.at('%'):
            cnt_t += 1
            self.chain_guard(cnt_t)
            ln_t: int = self.cur().line
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_factor(), ln_t)
        return lhs

    def mk_binop(self, op: str, l: Node, r: Node, ln: int) -> Node:
        n: Node = new_node('BIN', 'BinOp(' + op + ')')
        # stage0 cpp-final:src/syntax/expr.cpp：BinOp 的行号 = 运算符 token 的行。
        n.line = ln
        n.kids.append(l)
        n.kids.append(r)
        return n

    def chain_guard(self, cnt: int) -> None:
        # stage0 typecheck 对左深链（1+1+...）有 800 层上限（见 cpp-final:src/typecheck/expr.cpp）；
        # 自举 parser 在左结合链构造时按同一上限报同一句诊断，避免递归下降 typecheck
        # 在超深链上爆栈后只剩 traceback（对拍口径：首个 error 行号必须可对齐）。
        if cnt > 800:
            raise ValueError('expression nested too deeply')

    def mk_unary(self, op: str, operand: Node, ln: int) -> Node:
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
        # stage0 cpp-final:src/syntax/expr.cpp：一元节点的行号 = 运算符 token 的行。
        n.line = ln
        n.kids.append(operand)
        return n

    def parse_factor(self) -> Node:
        if self.at('+') or self.at('-') or self.at('~'):
            ln_f: int = self.cur().line
            op: str = self.adv().kind
            return self.mk_unary(op, self.parse_factor(), ln_f)
        return self.parse_power()

    def parse_power(self) -> Node:
        base: Node = self.parse_await()
        if self.at('**'):
            ln_p: int = self.cur().line
            self.adv()
            return self.mk_binop('**', base, self.parse_factor(), ln_p)
        return base

    def parse_await(self) -> Node:
        if self.at('await'):
            ln_aw: int = self.cur().line
            self.adv()
            n: Node = new_node('BIN', 'Await')
            n.line = ln_aw
            n.kids.append(self.parse_primary())
            return n
        return self.parse_primary()

    def parse_primary(self) -> Node:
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
                        while True:
                            if self.at('*'):
                                ln_st: int = self.cur().line
                                self.adv()
                                st: Node = new_node('BIN', 'Starred')
                                st.line = ln_st
                                st.kids.append(self.parse_namedexpr())
                                call.kids.append(st)
                            elif self.at('**'):
                                self.adv()
                                kw: Node = self.parse_namedexpr()
                                g: Group = Group()
                                g.label = 'keyword **:'
                                g.kids = [kw]
                                call.groups.append(g)
                            elif self.at('NAME') and self.pk(1).kind == '=':
                                kn: str = self.adv().text
                                self.adv()
                                kv: Node = self.parse_namedexpr()
                                g2: Group = Group()
                                g2.label = 'keyword ' + kn + ':'
                                g2.kids = [kv]
                                call.groups.append(g2)
                            else:
                                call.kids.append(self.parse_namedexpr())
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
