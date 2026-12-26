# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：parser.py —— 词法与 AST 基础类型、Parser 前置定义。
# 顺序契约：parser.py → parser_parse.py → parser_atom.py → parser_methods2.py → parser_main.py
# ── R43-SPLIT-HEADER 结束 ──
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
    # if/elif 每个分支的关键字行号（elif 在 stage0 AST 里是嵌套 If 的
    # lineno；自举 AST 把多分支存在同一节点，canonical lower 需要它复刻 @行号）。
    # dump_node 不读，ast 输出仍逐字节一致。
    branch_lines: list[int]
    # exc_types 原为隐式字段（只在 __init__ 里赋值）。哨兵初值需要它是
    # 已声明字段（隐式字段的类型推断只认字面量/形参/局部名，不认模块级全局名）。
    exc_types: list[Node]
    def __init__(self) -> None:
        self.kind = ''
        self.head = ''
        self.params = ''
        self.labels = []
        self.kids = []
        self.groups = []
        self.args_info = []
        self.defaults = []
        # T-SPEED：只在「整体赋值」路径出现的四个列表字段（kw_defaults/
        # dec_exprs/imp_names/elsebody/decorators，全 selfhost 无 .append）共享
        # 同一个空列表哨兵：省掉每个 AST 节点的 5 次空列表分配（L5 自编译
        # 一次 ~60 万节点 → ~300 万次分配）。读取侧只用 len/迭代/下标，语义
        # 与各自新建空列表逐位相同；任何整表赋值都会替换掉哨兵。
        self.kw_defaults = EMPTY_NODE_L
        self.dec_exprs = EMPTY_NODE_L
        self.imp_names = EMPTY_STR_L
        # typecheck：语句物理行 / 形参注解 / try-else 体 / class 装饰器；
        # dump_node 不读这些字段，ast 输出仍逐字节一致。
        self.line = 0
        self.pannot = []
        self.elsebody = EMPTY_NODE_L
        self.decorators = EMPTY_NODE_L
        # typecheck：match case 的原始模式 token 文本（空格连接，typecheck 侧
        # 重新 lex 后做模式语义检查）。dump_node 不读，ast 输出仍逐字节一致。
        self.patterns = EMPTY_STR_L
        self.pat_lines = EMPTY_INT_L
        self.branch_lines = EMPTY_INT_L
        # float 字面量的全精度十进制文本（17 位有效数字，可精确回转）。
        # dump_node 不读，ast 输出不变；canonical lower 需要它生成 const.float。
        self.ftext = ''
        # G15：try 的每个 except 子句的异常类型表达式（Name / Tuple）。
        # dump_node 不读（stage0 ast dump 也不显示 except 类型），ast 输出不变；
        # canonical lower 需要它生成 pa_exc_matches 的类型名。
        self.exc_types = EMPTY_NODE_L
        # m4-parity：dataclass 合成方法标记（prescan 用：合成的 __eq__ 第二
        # 形参在 stage0 typecheck 里是 unknown 域）。dump_node 不读，ast 不变。
        self.dc_synth = 0

class ArgRec:
    name: str
    kind: str
    ann: Node
    def __init__(self) -> None:
        self.name = ''
        self.kind = ''
        self.ann = Node()

# T-SPEED：Node 的只整体赋值的列表字段共享的只读空列表哨兵。
# 必须在任何 Node() 调用之前初始化（模块顶层顺序在类定义之后、函数调用之前）。
EMPTY_NODE_L: list[Node] = []
EMPTY_STR_L: list[str] = []
EMPTY_INT_L: list[int] = []

# T-SPEED：写时复制（COW）追加。带哨兵的字段用 push_* 追加：第一次
# 追加时换成真正的单元素列表，之后原地 append。**不要**在这些字段上直接
# 调 .append（会写穿到所有节点共享的哨兵）。
def push_node(lst: list[Node], v: Node) -> list[Node]:
    if lst is EMPTY_NODE_L:
        return [v]
    lst.append(v)
    return lst

def push_str(lst: list[str], v: str) -> list[str]:
    if lst is EMPTY_STR_L:
        return [v]
    lst.append(v)
    return lst

def push_int(lst: list[int], v: int) -> list[int]:
    if lst is EMPTY_INT_L:
        return [v]
    lst.append(v)
    return lst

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
    if e in ('x', 'u', 'U'):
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
def pat_tok_text(t: Tok) -> str:
    # 模式需要区分字符串与同名捕获；词法器给出的 text 已无引号。
    if t.kind == "STRING":
        return quote_str(t.text)
    if t.kind == "BYTES":
        return "b" + quote_bytes(t.text)
    if t.kind == "FSTRING" or t.kind == "TSTRING":
        return t.kind[0].lower() + quote_str(t.text)
    return t.text


