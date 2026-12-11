# selfhost/parser.py —— pyadamas 前端自举第二步：pa 写的 Python 子集解析器
#
# 输入：CPython 风格源码文本；输出：与 stage0 ast dump 逐字节一致（子集）。
# 接口（便于后续与 lexer-pa 合并）：
#   Tok kind: NAME/INT/FLOAT/COMPLEX/STRING/BYTES/FSTRING/TSTRING/NEWLINE/
#   INDENT/DEDENT/END；关键字直接用关键字文本作 kind；运算符用其文本。
# 本文件不含 lambda/genexp 脱糖与 dataclass 展开（C++ 在 typecheck 前做）。

import sys

const_NL: int = 10

class Tok:
    kind: str
    text: str
    line: int
    col: int
    ival: int
    fval: float
    raw: bool
    def __init__(self) -> None:
        self.kind = ''
        self.text = ''
        self.line = 0
        self.col = 0
        self.ival = 0
        self.fval = 0.0
        self.raw = False

class Group:
    label: str
    kids: list[Node]
    def __init__(self) -> None:
        self.label = ''
        self.kids = []

class Node:
    kind: str
    head: str
    params: str
    labels: list[str]
    kids: list[Node]
    groups: list[Group]
    args_info: list[ArgRec]
    defaults: list[Node]
    kw_defaults: list[Node]
    dec_exprs: list[Node]
    imp_names: list[str]
    line: int
    pannot: list[Node]
    elsebody: list[Node]
    decorators: list[Node]
    patterns: list[str]
    pat_lines: list[int]
    # R39：if/elif 每个分支的关键字行号（elif 在 stage0 AST 里是嵌套 If 的
    # lineno；自举 AST 把多分支存在同一节点，canonical lower 需要它复刻 @行号）。
    # dump_node 不读，ast 输出仍逐字节一致。
    branch_lines: list[int]
    def __init__(self) -> None:
        self.kind = ''
        self.head = ''
        self.params = ''
        self.labels = []
        self.kids = []
        self.groups = []
        self.args_info = []
        self.defaults = []
        self.kw_defaults = []
        self.dec_exprs = []
        self.imp_names = []
        # R29 typecheck：语句物理行 / 形参注解 / try-else 体 / class 装饰器；
        # dump_node 不读这些字段，ast 输出仍逐字节一致。
        self.line = 0
        self.pannot = []
        self.elsebody = []
        self.decorators = []
        # R31 typecheck：match case 的原始模式 token 文本（空格连接，typecheck 侧
        # 重新 lex 后做模式语义检查）。dump_node 不读，ast 输出仍逐字节一致。
        self.patterns = []
        self.pat_lines = []
        self.branch_lines = []
        # R36：float 字面量的全精度十进制文本（17 位有效数字，可精确回转）。
        # dump_node 不读，ast 输出不变；canonical lower 需要它生成 const.float。
        self.ftext = ''
        # R38 G15：try 的每个 except 子句的异常类型表达式（Name / Tuple）。
        # dump_node 不读（stage0 ast dump 也不显示 except 类型），ast 输出不变；
        # canonical lower 需要它生成 pa_exc_matches 的类型名。
        self.exc_types = []

class ArgRec:
    name: str
    kind: str
    ann: Node
    def __init__(self) -> None:
        self.name = ''
        self.kind = ''
        self.ann = Node()

def make_arg(name: str, kind: str) -> ArgRec:
    a: ArgRec = ArgRec()
    a.name = name
    a.kind = kind
    return a

def format_params(args_info: list[ArgRec]) -> str:
    s: str = ''
    for a in args_info:
        if a.kind == 'posonly':
            s += ' ' + a.name + '/'
        elif a.kind == 'arg':
            s += ' ' + a.name
            if a.ann.kind != '':
                s += ':<annot>'
        elif a.kind == 'vararg':
            s += ' *' + a.name
        elif a.kind == 'kwonly':
            s += ' ' + a.name
        elif a.kind == 'kwarg':
            s += ' **' + a.name
    return s

def format_lambda_params(args_info: list[ArgRec]) -> str:
    s: str = ''
    for a in args_info:
        if a.kind == 'arg':
            s += ' ' + a.name
    return s

def new_node(kind: str, head: str) -> Node:
    n: Node = Node()
    n.kind = kind
    n.head = head
    return n

def add_group(n: Node, label: str, kids: list[Node]) -> None:
    g: Group = Group()
    g.label = label
    g.kids = kids
    n.groups.append(g)

def one_group(n: Node, label: str, kid: Node) -> None:
    ks: list[Node] = [kid]
    add_group(n, label, ks)

def pad(n: int) -> str:
    out: str = ''
    i: int = 0
    while i < n:
        out += '  '
        i += 1
    return out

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

def hexval(c: str) -> int:
    if len(c) != 1:
        return -1
    if c >= '0' and c <= '9':
        return ord(c) - 48
    if c >= 'a' and c <= 'f':
        return ord(c) - 87
    if c >= 'A' and c <= 'F':
        return ord(c) - 55
    return -1

def utf8_char(cp: int) -> str:
    if cp < 0:
        return ''
    if cp < 128:
        return chr(cp)
    if cp < 2048:
        bs: list[int] = [192 + cp // 64, 128 + cp % 64]
        return bytes(bs).decode()
    if cp < 65536:
        bs2: list[int] = [224 + cp // 4096, 128 + (cp // 64) % 64, 128 + cp % 64]
        return bytes(bs2).decode()
    if cp <= 1114111:
        bs3: list[int] = [240 + cp // 262144, 128 + (cp // 4096) % 64, 128 + (cp // 64) % 64, 128 + cp % 64]
        return bytes(bs3).decode()
    return ''

# 解码从 i（指向反斜杠）开始的一个转义；返回 (文本, 下一个下标)。
def decode_escape(raw: str, i: int, is_bytes: bool) -> tuple[str, int]:
    n: int = len(raw)
    p: int = i + 1
    if p >= n:
        return (chr(92), p)
    e: str = raw[p]
    p += 1
    if ord(e) == 10:
        return ('', p)
    if e == chr(92):
        return (e, p)
    if e == chr(39):
        return (e, p)
    if e == dq():
        return (e, p)
    if e == 'a':
        return (chr(7), p)
    if e == 'b':
        return (chr(8), p)
    if e == 'f':
        return (chr(12), p)
    if e == 'n':
        return (chr(10), p)
    if e == 'r':
        return (chr(13), p)
    if e == 't':
        return (chr(9), p)
    if e == 'v':
        return (chr(11), p)
    if e == 'x' or e == 'u' or e == 'U':
        want: int = 2
        if e == 'u':
            want = 4
        elif e == 'U':
            want = 8
        if p + want > n:
            raise ValueError('invalid escape sequence')
        v: int = 0
        k: int = 0
        while k < want:
            hv: int = hexval(raw[p + k])
            if hv < 0:
                raise ValueError('invalid escape sequence')
            v = v * 16 + hv
            k += 1
        if is_bytes:
            if e != 'x':
                raise ValueError('invalid escape in bytes')
            return (chr(v), p + want)
        if e == 'U' and v > 1114111:
            raise ValueError('invalid escape sequence')
        return (utf8_char(v), p + want)
    if e == 'N':
        if is_bytes:
            raise ValueError('invalid escape in bytes')
        if p < n and raw[p] == '{':
            close: int = raw.find('}', p)
            if close < 0:
                raise ValueError('invalid N escape')
            return (raw[i:close + 1], close + 1)
        return (chr(92) + 'N', p)
    if e >= '0' and e <= '7':
        v2: int = ord(e) - 48
        k2: int = 0
        while k2 < 2 and p < n and raw[p] >= '0' and raw[p] <= '7':
            v2 = v2 * 8 + ord(raw[p]) - 48
            p += 1
            k2 += 1
        if is_bytes:
            return (chr(v2), p)
        return (utf8_char(v2), p)
    return (chr(92) + e, p)

def decode_escapes(raw: str, is_bytes: bool) -> str:
    pieces: list[str] = []
    i: int = 0
    n: int = len(raw)
    use_chars: bool = len_bytes(raw) != len(raw)
    chars: list[str] = []
    if use_chars:
        chars = list(raw)
    while i < n:
        c: str = raw[i]
        if use_chars:
            c = chars[i]
        if c == chr(92):
            r: tuple[str, int] = decode_escape(raw, i, is_bytes)
            pieces.append(r[0])
            i = r[1]
        else:
            pieces.append(c)
            i += 1
    return ''.join(pieces)

class Lexer:
    src: str
    pos: int
    line: int
    line_begin: int
    line_start: bool
    paren: int
    indents: list[int]
    toks: list[Tok]
    tok_line: int
    tok_col: int
    is_bytes_: bool
    chars: list[str]
    use_chars: bool
    n: int
    def __init__(self, src: str) -> None:
        self.src = src
        self.chars = []
        self.use_chars = False
        self.n = len(src)
        if len_bytes(src) != len(src):
            self.chars = list(src)
            self.use_chars = True
        self.pos = 0
        self.line = 1
        self.line_begin = 0
        self.line_start = True
        self.paren = 0
        self.indents = [0]
        self.toks = []
        self.tok_line = 1
        self.tok_col = 1
        self.is_bytes_ = False

    def at_end(self) -> bool:
        return self.pos >= self.n

    def peek(self, off: int) -> str:
        i: int = self.pos + off
        if i < 0 or i >= self.n:
            return ''
        if self.use_chars:
            return self.chars[i]
        return self.src[i]

    def adv(self) -> str:
        if self.use_chars:
            c0: str = self.chars[self.pos]
            self.pos += 1
            return c0
        c: str = self.src[self.pos]
        self.pos += 1
        return c

    def sub(self, a: int, b: int) -> str:
        if self.use_chars:
            return ''.join(self.chars[a:b])
        return self.src[a:b]

    def col(self) -> int:
        return self.pos - self.line_begin + 1

    def emit(self, kind: str, text: str) -> None:
        t: Tok = Tok()
        t.kind = kind
        t.text = text
        t.line = self.tok_line
        t.col = self.tok_col
        self.toks.append(t)

    def emit_ln(self, kind: str) -> None:
        t: Tok = Tok()
        t.kind = kind
        t.line = self.line
        t.col = self.col()
        self.toks.append(t)

    def emit_logical_newline(self) -> None:
        if len(self.toks) == 0:
            return
        last: str = self.toks[len(self.toks) - 1].kind
        if last == 'NEWLINE' or last == 'INDENT' or last == 'DEDENT':
            return
        self.emit_ln('NEWLINE')

    def skip_hspace(self) -> None:
        while not self.at_end():
            c: str = self.peek(0)
            if c == ' ' or ord(c) == 9 or ord(c) == 13 or ord(c) == 12:
                self.adv()
            else:
                return

    def handle_line_start(self) -> bool:
        width: int = 0
        start_pos: int = self.pos
        while not self.at_end():
            c: str = self.peek(0)
            if ord(c) == 9:
                width = (width // 8 + 1) * 8
            elif ord(c) == 12:
                width = 0
            elif c == ' ':
                width += 1
            else:
                break
            self.adv()
        self.line_start = False
        if self.at_end():
            self.pos = start_pos
            return False
        c2: str = self.peek(0)
        if ord(c2) == 10 or c2 == '#':
            return True
        if width > self.indents[len(self.indents) - 1]:
            self.indents.append(width)
            self.emit_ln('INDENT')
            self.tok_col = self.col()
            return True
        while width < self.indents[len(self.indents) - 1]:
            self.indents.pop()
            self.emit_ln('DEDENT')
            if len(self.indents) == 0:
                self.indents.append(0)
                break
        if width != self.indents[len(self.indents) - 1]:
            raise ValueError('bad indentation')
        self.tok_col = self.col()
        return True

    def finish(self) -> None:
        if len(self.toks) > 0:
            last: str = self.toks[len(self.toks) - 1].kind
            if last != 'NEWLINE' and last != 'INDENT' and last != 'DEDENT':
                self.emit_ln('NEWLINE')
        while len(self.indents) > 1:
            self.indents.pop()
            self.emit_ln('DEDENT')
        self.emit_ln('END')

    def is_ident_start(self, c: str) -> bool:
        if len(c) != 1:
            return False
        if c >= 'a' and c <= 'z':
            return True
        if c >= 'A' and c <= 'Z':
            return True
        if c == '_':
            return True
        return ord(c) >= 128

    def is_ident_char(self, c: str) -> bool:
        if len(c) != 1:
            return False
        if c >= '0' and c <= '9':
            return True
        return self.is_ident_start(c)

    def is_digit(self, c: str) -> bool:
        return len(c) == 1 and c >= '0' and c <= '9'

    def is_quote(self, c: str) -> bool:
        return len(c) == 1 and (ord(c) == 34 or ord(c) == 39)

    def is_prefix_char(self, c: str) -> bool:
        if len(c) != 1:
            return False
        lc: str = c.lower()
        return lc == 'r' or lc == 'b' or lc == 'f' or lc == 'u' or lc == 't'

    def is_kw(self, name: str) -> bool:
        if name == 'False' or name == 'None' or name == 'True':
            return True
        if name == 'and' or name == 'as' or name == 'assert' or name == 'async':
            return True
        if name == 'await' or name == 'break' or name == 'cimport' or name == 'class':
            return True
        if name == 'continue' or name == 'def' or name == 'del' or name == 'elif':
            return True
        if name == 'else' or name == 'except' or name == 'finally' or name == 'for':
            return True
        if name == 'from' or name == 'global' or name == 'if' or name == 'import':
            return True
        if name == 'in' or name == 'is' or name == 'lambda' or name == 'nonlocal':
            return True
        if name == 'not' or name == 'or' or name == 'pass' or name == 'raise':
            return True
        if name == 'return' or name == 'try' or name == 'while' or name == 'with':
            return True
        if name == 'yield':
            return True
        return False

    def scan_name(self) -> None:
        start: int = self.pos
        while not self.at_end() and self.is_ident_char(self.peek(0)):
            self.adv()
        name: str = self.sub(start, self.pos)
        if self.is_kw(name):
            self.emit(name, name)
        else:
            self.emit('NAME', name)
    def scan_number(self) -> None:
        start: int = self.pos
        c0: str = self.peek(0)
        if c0 == '0' and len(self.peek(1)) == 1:
            b1: str = self.peek(1).lower()
            if b1 == 'x' or b1 == 'o' or b1 == 'b':
                base: int = 2
                if b1 == 'x':
                    base = 16
                elif b1 == 'o':
                    base = 8
                self.pos += 2
                clean: str = ''
                anyd: bool = False
                while not self.at_end():
                    d: str = self.peek(0)
                    if d == '_':
                        self.adv()
                        continue
                    dv: int = -1
                    if base == 16:
                        dv = hexval(d)
                    elif base == 8:
                        if d >= '0' and d <= '7':
                            dv = ord(d) - 48
                    else:
                        if d == '0' or d == '1':
                            dv = ord(d) - 48
                    if dv < 0 or dv >= base:
                        break
                    clean += d
                    anyd = True
                    self.adv()
                if not anyd:
                    raise ValueError('invalid number literal')
                t: Tok = Tok()
                t.line = self.tok_line
                t.col = self.tok_col
                if len(clean) <= 15:
                    t.kind = 'INT'
                    t.text = clean
                    val0: int = 0
                    for dg0 in clean:
                        dv0: int = hexval(dg0)
                        if base == 8:
                            dv0 = ord(dg0) - 48
                        elif base == 2:
                            dv0 = ord(dg0) - 48
                        val0 = val0 * base + dv0
                    t.ival = val0
                    self.toks.append(t)
                    return
                dex: list[int] = [0]
                for dg in clean:
                    dvv: int = hexval(dg)
                    if dvv < 0:
                        dvv = ord(dg) - 48
                    carry: int = dvv
                    kk3: int = len(dex) - 1
                    while kk3 >= 0:
                        cur2: int = dex[kk3] * base + carry
                        dex[kk3] = cur2 % 10
                        carry = cur2 // 10
                        kk3 -= 1
                    while carry > 0:
                        dex.insert(0, carry % 10)
                        carry = carry // 10
                decstr: str = ''
                for dd in dex:
                    decstr += chr(48 + dd)
                lead2: int = 0
                while lead2 + 1 < len(decstr) and decstr[lead2] == '0':
                    lead2 += 1
                decstr = decstr[lead2:]
                if len(decstr) < 19 or (len(decstr) == 19 and decstr <= '9223372036854775807'):
                    t.kind = 'INT'
                    t.ival = int(decstr)
                    t.text = decstr
                elif len(decstr) < 20 or (len(decstr) == 20 and decstr <= '18446744073709551615'):
                    t.kind = 'INTU64'
                    t.text = decstr
                else:
                    t.kind = 'INTBIG'
                    t.text = decstr
                self.toks.append(t)
                return
        is_float: bool = False
        while not self.at_end():
            c: str = self.peek(0)
            if self.is_digit(c) or c == '_':
                self.adv()
            else:
                break
        if self.peek(0) == '.':
            is_float = True
            self.adv()
            while not self.at_end():
                c = self.peek(0)
                if self.is_digit(c) or c == '_':
                    self.adv()
                else:
                    break
        e: str = self.peek(0)
        if e == 'e' or e == 'E':
            is_float = True
            self.adv()
            sg: str = self.peek(0)
            if sg == '+' or sg == '-':
                self.adv()
            if not self.is_digit(self.peek(0)):
                raise ValueError('invalid exponent in number literal')
            while not self.at_end():
                c = self.peek(0)
                if self.is_digit(c) or c == '_':
                    self.adv()
                else:
                    break
        is_complex: bool = False
        j: str = self.peek(0)
        if j == 'j' or j == 'J':
            is_complex = True
            self.adv()
        text: str = self.sub(start, self.pos)
        clean2: str = ''
        for ch in text:
            if ch != '_':
                clean2 += ch
        t2: Tok = Tok()
        t2.text = text
        t2.line = self.tok_line
        t2.col = self.tok_col
        if is_complex:
            t2.kind = 'COMPLEX'
            t2.fval = float(clean2[:len(clean2) - 1])
        elif is_float:
            t2.kind = 'FLOAT'
            t2.fval = float(clean2)
        else:
            k: int = 0
            while k < len(clean2) and clean2[k] == '0':
                k += 1
            digits: str = clean2[k:]
            if len(digits) > 20:
                t2.kind = 'INTBIG'
                t2.text = clean2
            elif len(digits) == 20:
                if digits > '18446744073709551615':
                    t2.kind = 'INTBIG'
                    t2.text = clean2
                else:
                    t2.kind = 'INTU64'
                    t2.text = digits
            elif len(digits) == 19 and digits > '9223372036854775807':
                t2.kind = 'INTU64'
                t2.text = digits
            else:
                t2.kind = 'INT'
                t2.ival = int(clean2)
        self.toks.append(t2)

    def at_triple_end(self, quote: str, triple: bool) -> bool:
        if not triple:
            return self.peek(0) == quote
        return self.peek(0) == quote and self.peek(1) == quote and self.peek(2) == quote

    def consume_quote(self, triple: bool) -> None:
        self.adv()
        if triple:
            self.adv()
            self.adv()

    def read_raw_body(self, quote: str, triple: bool) -> str:
        out: list[str] = []
        while not self.at_end():
            if self.at_triple_end(quote, triple):
                self.consume_quote(triple)
                return ''.join(out)
            c: str = self.adv()
            if c == chr(92) and not self.at_end():
                out.append(c)
                n: str = self.adv()
                if ord(n) == 10:
                    self.line += 1
                    self.line_begin = self.pos
                out.append(n)
                continue
            if ord(c) == 10:
                if not triple:
                    raise ValueError('EOL in string literal')
                self.line += 1
                self.line_begin = self.pos
            if self.is_bytes_:
                out.append(to_latin1_text(c))
            else:
                out.append(c)
        raise ValueError('unterminated string literal')

    def read_escaped_body(self, quote: str, triple: bool) -> str:
        raw: list[str] = []
        while not self.at_end():
            if self.at_triple_end(quote, triple):
                self.consume_quote(triple)
                return decode_escapes(''.join(raw), self.is_bytes_)
            c: str = self.adv()
            if ord(c) == 10:
                if not triple:
                    raise ValueError('EOL in string literal')
                self.line += 1
                self.line_begin = self.pos
                raw.append(chr(10))
                continue
            if c == chr(92):
                raw.append(c)
                if not self.at_end():
                    n: str = self.adv()
                    raw.append(n)
                    if ord(n) == 10:
                        self.line += 1
                        self.line_begin = self.pos
                continue
            if self.is_bytes_:
                raw.append(to_latin1_text(c))
            else:
                raw.append(c)
        raise ValueError('unterminated string literal')

    def read_fstring_body(self, quote: str, triple: bool) -> str:
        out: list[str] = []
        brace: int = 0
        inner_q: str = ''
        inner_triple: bool = False
        while not self.at_end():
            if len(inner_q) == 0 and brace == 0 and self.at_triple_end(quote, triple):
                self.consume_quote(triple)
                return ''.join(out)
            c: str = self.adv()
            if len(inner_q) != 0:
                out.append(c)
                if c == chr(92) and not self.at_end():
                    out.append(self.adv())
                    continue
                if ord(c) == 10:
                    self.line += 1
                    self.line_begin = self.pos
                if inner_triple:
                    if c == inner_q and self.peek(0) == inner_q and self.peek(1) == inner_q:
                        out.append(self.adv())
                        out.append(self.adv())
                        inner_q = ''
                        inner_triple = False
                elif c == inner_q:
                    inner_q = ''
                continue
            if brace > 0 and (ord(c) == 39 or ord(c) == 34):
                inner_q = c
                inner_triple = self.peek(0) == c and self.peek(1) == c
                out.append(c)
                if inner_triple:
                    out.append(self.adv())
                    out.append(self.adv())
                continue
            if c == chr(92) and self.peek(0) == 'N' and self.peek(1) == '{':
                out.append(c)
                out.append(self.adv())
                out.append(self.adv())
                while not self.at_end() and self.peek(0) != '}':
                    out.append(self.adv())
                if not self.at_end():
                    out.append(self.adv())
                continue
            if c == chr(92) and not self.at_end():
                out.append(c)
                n2: str = self.peek(0)
                if n2 != quote and n2 != chr(92) and ord(n2) != 10:
                    continue
                self.adv()
                if ord(n2) == 10:
                    self.line += 1
                    self.line_begin = self.pos
                out.append(n2)
                continue
            if c == '{':
                if brace == 0 and self.peek(0) == '{':
                    out.append(c)
                    out.append(self.adv())
                    continue
                brace += 1
                out.append(c)
                continue
            if c == '}':
                if brace == 0 and self.peek(0) == '}':
                    out.append(c)
                    out.append(self.adv())
                    continue
                if brace > 0:
                    brace -= 1
                out.append(c)
                continue
            if ord(c) == 10:
                if not triple:
                    raise ValueError('EOL in f-string')
                self.line += 1
                self.line_begin = self.pos
            out.append(c)
        raise ValueError('unterminated f-string literal')

    def scan_string(self, prefix: str) -> None:
        is_raw: bool = False
        is_f: bool = False
        is_bytes: bool = False
        is_t: bool = False
        for ch in prefix:
            lc: str = ch.lower()
            if lc == 'r':
                is_raw = True
            elif lc == 'f':
                is_f = True
            elif lc == 'b':
                is_bytes = True
            elif lc == 't':
                is_t = True
        quote: str = self.adv()
        triple: bool = self.peek(0) == quote and self.peek(1) == quote
        if triple:
            self.adv()
            self.adv()
        self.is_bytes_ = is_bytes
        body: str = ''
        kind: str = 'STRING'
        if is_t:
            body = self.read_fstring_body(quote, triple)
            kind = 'TSTRING'
        elif is_f:
            body = self.read_fstring_body(quote, triple)
            kind = 'FSTRING'
        elif is_raw:
            body = self.read_raw_body(quote, triple)
            if is_bytes:
                kind = 'BYTES'
        else:
            body = self.read_escaped_body(quote, triple)
            if is_bytes:
                kind = 'BYTES'
        t: Tok = Tok()
        t.kind = kind
        t.text = body
        t.raw = is_raw
        t.line = self.tok_line
        t.col = self.tok_col
        self.toks.append(t)

    def emit_op2(self, first: str, second: str) -> None:
        self.emit(first + second, first + second)

    def scan_token(self) -> None:
        self.tok_col = self.col()
        self.tok_line = self.line
        c: str = self.peek(0)
        if self.is_ident_start(c):
            n: int = 0
            while n < 2 and self.is_prefix_char(self.peek(n)):
                n += 1
            if n > 0 and self.is_quote(self.peek(n)):
                prefix: str = self.sub(self.pos, self.pos + n)
                self.pos += n
                self.scan_string(prefix)
                return
            self.scan_name()
            return
        if self.is_quote(c):
            self.scan_string('')
            return
        if self.is_digit(c) or (c == '.' and self.is_digit(self.peek(1))):
            self.scan_number()
            return
        if c == '+':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit('+=', '+=')
            else:
                self.emit('+', '+')
            return
        if c == '-':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit('-=', '-=')
            elif self.peek(0) == '>':
                self.adv()
                self.emit('->', '->')
            else:
                self.emit('-', '-')
            return
        if c == '*':
            self.adv()
            if self.peek(0) == '*':
                self.adv()
                if self.peek(0) == '=':
                    self.adv()
                    self.emit('**=', '**=')
                else:
                    self.emit('**', '**')
            elif self.peek(0) == '=':
                self.adv()
                self.emit('*=', '*=')
            else:
                self.emit('*', '*')
            return
        if c == '/':
            self.adv()
            if self.peek(0) == '/':
                self.adv()
                if self.peek(0) == '=':
                    self.adv()
                    self.emit('//=', '//=')
                else:
                    self.emit('//', '//')
            elif self.peek(0) == '=':
                self.adv()
                self.emit('/=', '/=')
            else:
                self.emit('/', '/')
            return
        if c == '%':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit('%=', '%=')
            else:
                self.emit('%', '%')
            return
        if c == '@':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit('@=', '@=')
            else:
                self.emit('@', '@')
            return
        if c == '&':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit('&=', '&=')
            else:
                self.emit('&', '&')
            return
        if c == '|':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit('|=', '|=')
            else:
                self.emit('|', '|')
            return
        if c == '^':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit('^=', '^=')
            else:
                self.emit('^', '^')
            return
        if c == '~':
            self.adv()
            self.emit('~', '~')
            return
        if c == '=':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit('==', '==')
            else:
                self.emit('=', '=')
            return
        if c == '!':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit('!=', '!=')
            else:
                raise ValueError('invalid syntax: expected !=')
            return
        if c == '<':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit('<=', '<=')
            elif self.peek(0) == '<':
                self.adv()
                if self.peek(0) == '=':
                    self.adv()
                    self.emit('<<=', '<<=')
                else:
                    self.emit('<<', '<<')
            else:
                self.emit('<', '<')
            return
        if c == '>':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit('>=', '>=')
            elif self.peek(0) == '>':
                self.adv()
                if self.peek(0) == '=':
                    self.adv()
                    self.emit('>>=', '>>=')
                else:
                    self.emit('>>', '>>')
            else:
                self.emit('>', '>')
            return
        if c == '(':
            self.adv()
            self.paren += 1
            self.emit('(', '(')
            return
        if c == ')':
            self.adv()
            if self.paren > 0:
                self.paren -= 1
            self.emit(')', ')')
            return
        if c == '[':
            self.adv()
            self.paren += 1
            self.emit('[', '[')
            return
        if c == ']':
            self.adv()
            if self.paren > 0:
                self.paren -= 1
            self.emit(']', ']')
            return
        if c == '{':
            self.adv()
            self.paren += 1
            self.emit('{', '{')
            return
        if c == '}':
            self.adv()
            if self.paren > 0:
                self.paren -= 1
            self.emit('}', '}')
            return
        if c == ',':
            self.adv()
            self.emit(',', ',')
            return
        if c == ':':
            self.adv()
            if self.peek(0) == '=':
                self.adv()
                self.emit(':=', ':=')
            else:
                self.emit(':', ':')
            return
        if c == ';':
            self.adv()
            self.emit(';', ';')
            return
        if c == '.':
            self.adv()
            if self.peek(0) == '.' and self.peek(1) == '.':
                self.adv()
                self.adv()
                self.emit('...', '...')
            else:
                self.emit('.', '.')
            return
        if c == chr(92):
            self.adv()
            if ord(self.peek(0)) == 13:
                self.adv()
            if ord(self.peek(0)) == 10:
                self.adv()
                self.line += 1
                self.line_begin = self.pos
                self.line_start = False
            else:
                raise ValueError('unexpected character after line continuation')
            return
        raise ValueError('invalid character')

    def run(self) -> list[Tok]:
        while not self.at_end():
            if self.line_start:
                if self.paren == 0:
                    if not self.handle_line_start():
                        break
                else:
                    self.line_start = False
            self.skip_hspace()
            if self.at_end():
                break
            c: str = self.peek(0)
            if ord(c) == 10:
                self.adv()
                if self.paren == 0:
                    self.emit_logical_newline()
                self.line += 1
                self.line_begin = self.pos
                self.line_start = True
                continue
            if c == '#':
                while not self.at_end() and ord(self.peek(0)) != 10:
                    self.adv()
                continue
            self.scan_token()
        self.finish()
        return self.toks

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
        # R31：解析失败时记下当前 token 行（typecheck 的 parse-error 行号用；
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
        n.branch_lines.append(self.cur().line)
        self.adv()
        while True:
            cond: Node = self.parse_namedexpr()
            self.expect(':')
            body: list[Node] = self.parse_suite()
            one_group(n, 'branch(test):', cond)
            add_group(n, 'body:', body)
            if self.at('elif'):
                n.branch_lines.append(self.cur().line)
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
                while self.at(','):
                    self.adv()
                    self.parse_namedexpr()
                if self.at('as'):
                    self.adv()
                    ename = self.expect('NAME').text
            self.expect(':')
            n.exc_types.append(etype)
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
        # 与 R28 版本参数串逐字节一致的参数结构；额外保留完整结构（脱糖要用：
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
        if self.eat('('):
            if not self.at(')'):
                while True:
                    if self.at('**'):
                        self.adv()
                        self.parse_namedexpr()
                    elif self.at('NAME') and self.pk(1).kind == '=':
                        self.adv()
                        self.adv()
                        self.parse_namedexpr()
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
                pat_toks.append(self.cur().text)
                self.adv()
            n.patterns.append(' '.join(pat_toks))
            n.pat_lines.append(case_line)
            guard: str = 'no'
            if self.at('if'):
                self.adv()
                self.parse_namedexpr()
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
                self.parse_namedexpr()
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
        if k == '+=' or k == '-=' or k == '*=' or k == '/=' or k == '//=':
            return k
        if k == '%=' or k == '@=' or k == '&=' or k == '|=' or k == '^=':
            return k
        if k == '<<=' or k == '>>=' or k == '**=':
            return k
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
                if self.at('as'):
                    self.adv()
                    nm_imp = self.expect('NAME').text
                names.append(nm_imp)
                bound.append(nm_imp)
                if not self.eat(','):
                    break
            self.expect(')')
        else:
            while True:
                nm_imp2: str = self.expect('NAME').text
                if self.at('as'):
                    self.adv()
                    nm_imp2 = self.expect('NAME').text
                names.append(nm_imp2)
                bound.append(nm_imp2)
                if not self.eat(','):
                    break
        n_imp: Node = new_node('LEAF', 'ImportFrom(' + module + ')')
        n_imp.imp_names = bound
        n_imp.labels = names
        return n_imp

    # ────────── 表达式 ──────────
    def parse_expr_list(self) -> Node:
        first: Node = self.parse_namedexpr()
        if not self.at(','):
            return first
        t: Node = new_node('SEQ', 'Tuple')
        t.kids.append(first)
        while self.eat(','):
            if self.at_expr_end():
                break
            t.kids.append(self.parse_namedexpr())
        return t

    def parse_namedexpr(self) -> Node:
        if self.cur().kind == 'NAME' and self.pk(1).kind == ':=':
            n: Node = new_node('BIN', 'NamedExpr')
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
        self.adv()
        n: Node = new_node('LABELED', 'IfExp')
        test: Node = self.parse_or()
        self.expect('else')
        orelse: Node = self.parse_ifexp()
        one_group(n, 'test:', test)
        one_group(n, 'body:', body)
        one_group(n, 'orelse:', orelse)
        return n

    def parse_lambda(self) -> Node:
        self.adv()
        n: Node = new_node('LAMBDA', 'Lambda')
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
        n: Node = new_node('BIN', 'BoolOp(or)')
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
        n: Node = new_node('BIN', 'BoolOp(and)')
        n.kids.append(first)
        cnt_a: int = 0
        while self.eat('and'):
            cnt_a += 1
            self.chain_guard(cnt_a)
            n.kids.append(self.parse_not())
        return n

    def parse_not(self) -> Node:
        if self.at('not'):
            self.adv()
            n: Node = new_node('BIN', 'UnaryOp(not)')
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
            if k == '<' or k == '<=' or k == '>' or k == '>=':
                op = k
                self.adv()
            elif k == '==' or k == '!=':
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
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_bitxor())
        return lhs

    def parse_bitxor(self) -> Node:
        lhs: Node = self.parse_bitand()
        cnt_x: int = 0
        while self.at('^'):
            cnt_x += 1
            self.chain_guard(cnt_x)
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_bitand())
        return lhs

    def parse_bitand(self) -> Node:
        lhs: Node = self.parse_shift()
        cnt_an: int = 0
        while self.at('&'):
            cnt_an += 1
            self.chain_guard(cnt_an)
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_shift())
        return lhs

    def parse_shift(self) -> Node:
        lhs: Node = self.parse_arith()
        cnt_s: int = 0
        while self.at('<<') or self.at('>>'):
            cnt_s += 1
            self.chain_guard(cnt_s)
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_arith())
        return lhs

    def parse_arith(self) -> Node:
        lhs: Node = self.parse_term()
        cnt_ar: int = 0
        while self.at('+') or self.at('-') or self.at('@'):
            cnt_ar += 1
            self.chain_guard(cnt_ar)
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_term())
        return lhs

    def parse_term(self) -> Node:
        lhs: Node = self.parse_factor()
        cnt_t: int = 0
        while self.at('*') or self.at('/') or self.at('//') or self.at('%'):
            cnt_t += 1
            self.chain_guard(cnt_t)
            op: str = self.adv().kind
            lhs = self.mk_binop(op, lhs, self.parse_factor())
        return lhs

    def mk_binop(self, op: str, l: Node, r: Node) -> Node:
        n: Node = new_node('BIN', 'BinOp(' + op + ')')
        n.kids.append(l)
        n.kids.append(r)
        return n

    def chain_guard(self, cnt: int) -> None:
        # stage0 typecheck 对左深链（1+1+...）有 800 层上限（见 typecheck/expr.cpp）；
        # 自举 parser 在左结合链构造时按同一上限报同一句诊断，避免递归下降 typecheck
        # 在超深链上爆栈后只剩 traceback（对拍口径：首个 error 行号必须可对齐）。
        if cnt > 800:
            raise ValueError('expression nested too deeply')

    def mk_unary(self, op: str, operand: Node) -> Node:
        if (op == '-' or op == '+') and operand.kind == 'LEAF':
            h: str = operand.head
            if h.startswith('Constant(big '):
                body: str = h[len('Constant(big '):len(h) - 1]
                if op == '-':
                    if len(body) > 0 and body[0] == '-':
                        body = body[1:]
                    else:
                        body = '-' + body
                return new_node('LEAF', 'Constant(big ' + body + ')')
        n: Node = new_node('BIN', 'UnaryOp(' + op + ')')
        n.kids.append(operand)
        return n

    def parse_factor(self) -> Node:
        if self.at('+') or self.at('-') or self.at('~'):
            op: str = self.adv().kind
            return self.mk_unary(op, self.parse_factor())
        return self.parse_power()

    def parse_power(self) -> Node:
        base: Node = self.parse_await()
        if self.at('**'):
            self.adv()
            return self.mk_binop('**', base, self.parse_factor())
        return base

    def parse_await(self) -> Node:
        if self.at('await'):
            self.adv()
            n: Node = new_node('BIN', 'Await')
            n.kids.append(self.parse_primary())
            return n
        return self.parse_primary()

    def parse_primary(self) -> Node:
        e: Node = self.parse_atom()
        while True:
            if self.at('('):
                self.adv()
                call: Node = new_node('CALL', 'Call')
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
                                self.adv()
                                st: Node = new_node('BIN', 'Starred')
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
                self.adv()
                sub: Node = new_node('BIN', 'Subscript')
                sub.kids.append(e)
                sub.kids.append(self.parse_subscript_slice())
                self.expect(']')
                e = sub
            elif self.at('.'):
                self.adv()
                attr: str = self.expect('NAME').text
                at_node: Node = new_node('BIN', 'Attribute(.' + attr + ')')
                at_node.kids.append(e)
                e = at_node
            else:
                break
        return e

    def parse_subscript_slice(self) -> Node:
        first: Node = Node()
        has_first: bool = False
        if not self.at(':'):
            first = self.parse_namedexpr()
            has_first = True
        if self.at(':'):
            self.adv()
            s: Node = new_node('LABELED', 'Slice')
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
                self.adv()
                s2: Node = new_node('LABELED', 'Slice')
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

    def parse_atom(self) -> Node:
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
        first: Node = self.parse_target()
        if not self.at(','):
            return first
        t: Node = new_node('SEQ', 'Tuple')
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
