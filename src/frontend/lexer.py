# PyAdamas lexer.
# Emits canonical `pyadamas tokens <file>` output.
# Handles INDENT/DEDENT, implicit line joining, raw/f-strings, and numeric literals.
# continuation, f-string brace tracking, escape decoding, byte columns).

import sys


def utf8_len(c: str) -> int:
    o: int = ord(c)
    if o < 128:
        return 1
    if o < 2048:
        return 2
    if o < 65536:
        return 3
    return 4


def utf8_char(cp: int) -> str:
    # Native utf-8 encoding allows surrogates (3-byte WTF-8); chr() accepts only scalar
    # values, so decode via surrogateescape to preserve raw bytes.
    if cp < 128:
        return chr(cp)
    vals: list[int] = []
    if cp < 2048:
        vals = [192 + cp // 64, 128 + cp % 64]
    elif cp < 65536:
        vals = [224 + cp // 4096, 128 + (cp // 64) % 64, 128 + cp % 64]
    else:
        vals = [240 + cp // 262144, 128 + (cp // 4096) % 64, 128 + (cp // 64) % 64, 128 + cp % 64]
    bv: bytes = bytes(vals)
    try:
        cast_big(0)
    except NameError:
        return bv.decode("utf-8", "surrogateescape")
    # Runtime str stores raw bytes; pass through object slots to preserve UTF-8/WTF-8 bytes.
    u: object = bv
    return u


def zeros(n: int) -> str:
    parts: list[str] = []
    i: int = 0
    while i < n:
        parts.append("0")
        i += 1
    return "".join(parts)


def find_char(s: str, ch: str, start: int) -> int:
    n: int = len(s)
    i: int = start
    while i < n:
        if s[i] == ch:
            return i
        i += 1
    return -1


def parse_signed_int(s: str) -> int:
    n: int = len(s)
    i: int = 0
    neg: bool = False
    if n > 0 and s[0] == "-":
        neg = True
        i = 1
    elif n > 0 and s[0] == "+":
        i = 1
    v: int = 0
    while i < n:
        v = v * 10 + (ord(s[i]) - 48)
        i += 1
    if neg:
        return 0 - v
    return v


def fmt_float_value(v: float) -> str:
    # Format shortest float representation (fixed vs scientific, shorter wins).
    # tie -> fixed). pa's f-string float matches CPython repr, so take that
    # and rebuild in to_chars style.
    if v != v:
        return "nan"
    if v > 1.7976931348623157e308:
        return "inf"
    if v < -1.7976931348623157e308:
        return "-inf"
    if v == 0.0:
        return "0"
    neg: bool = False
    x: float = v
    if x < 0.0:
        neg = True
        x = 0.0 - x
    r: str = f"{x}"
    epos: int = find_char(r, "e", 0)
    mant: str = r
    e: int = 0
    if epos >= 0:
        mant = r[0:epos]
        e = parse_signed_int(r[epos + 1:])
    dot: int = find_char(mant, ".", 0)
    digits: str = mant
    intlen: int = len(mant)
    if dot >= 0:
        digits = mant[0:dot] + mant[dot + 1:]
        intlen = dot
    dlen: int = len(digits)
    lz: int = 0
    while lz < dlen and digits[lz] == "0":
        lz += 1
    if lz == dlen:
        return "0"
    x10: int = intlen - 1 - lz + e
    ds: str = digits[lz:]
    end: int = len(ds)
    while end > 0 and ds[end - 1] == "0":
        end -= 1
    ds = ds[0:end]
    dsl: int = len(ds)
    fixed: str = ""
    if x10 >= dsl - 1:
        fixed = ds + zeros(x10 - dsl + 1)
    elif x10 >= 0:
        fixed = ds[0:x10 + 1] + "." + ds[x10 + 1:]
    else:
        fixed = "0." + zeros(-x10 - 1) + ds
    ms: str = ds[0]
    if dsl > 1:
        ms = ds[0] + "." + ds[1:]
    ax: int = x10
    if ax < 0:
        ax = -ax
    axs: str = f"{ax}"
    if len(axs) < 2:
        axs = "0" + axs
    esign: str = "+"
    if x10 < 0:
        esign = "-"
    sci: str = ms + "e" + esign + axs
    body: str = fixed
    if len(sci) < len(fixed):
        body = sci
    if neg:
        return "-" + body
    return body


def read_source(path: str) -> str:
    f = open(path, "r", encoding="utf-8", newline="")
    src: str = f.read()
    f.close()
    if len(src) > 0 and ord(src[0]) == 65279:
        src = src[1:]
    if "\r" in src:
        parts: list[str] = []
        i: int = 0
        n: int = len(src)
        while i < n:
            c: str = src[i]
            if c == "\r":
                parts.append("\n")
                if i + 1 < n and src[i + 1] == "\n":
                    i += 2
                else:
                    i += 1
                continue
            parts.append(c)
            i += 1
        return "".join(parts)
    return src


class Lexer:
    src: str
    n: int
    pos: int
    pos_bytes: int
    line: int
    line_begin_bytes: int
    line_start: bool
    paren_depth: int
    tok_line: int
    tok_col: int
    indents: list[int]
    out: list[str]
    last_kind: str
    ntok: int
    is_bytes: bool
    esc_val: int
    esc_ok: bool
    kw: dict[str, str]
    two_ops: dict[str, str]
    three_ops: dict[str, str]
    one_ops: dict[str, str]

    def __init__(self, src: str) -> None:
        self.src = src
        self.n = len(src)
        self.pos = 0
        self.pos_bytes = 0
        self.line = 1
        self.line_begin_bytes = 0
        self.line_start = True
        self.paren_depth = 0
        self.tok_line = 1
        self.tok_col = 1
        self.indents = [0]
        self.out = []
        self.last_kind = ""
        self.ntok = 0
        self.is_bytes = False
        self.esc_val = 0
        self.esc_ok = False
        self.kw = {}
        self.kw["False"] = "False"
        self.kw["None"] = "None"
        self.kw["True"] = "True"
        self.kw["and"] = "and"
        self.kw["as"] = "as"
        self.kw["assert"] = "assert"
        self.kw["async"] = "async"
        self.kw["await"] = "await"
        self.kw["break"] = "break"
        self.kw["cimport"] = "cimport"
        self.kw["class"] = "class"
        self.kw["continue"] = "continue"
        self.kw["def"] = "def"
        self.kw["del"] = "del"
        self.kw["elif"] = "elif"
        self.kw["else"] = "else"
        self.kw["except"] = "except"
        self.kw["finally"] = "finally"
        self.kw["for"] = "for"
        self.kw["from"] = "from"
        self.kw["global"] = "global"
        self.kw["if"] = "if"
        self.kw["import"] = "import"
        self.kw["in"] = "in"
        self.kw["is"] = "is"
        self.kw["lambda"] = "lambda"
        self.kw["nonlocal"] = "nonlocal"
        self.kw["not"] = "not"
        self.kw["or"] = "or"
        self.kw["pass"] = "pass"
        self.kw["raise"] = "raise"
        self.kw["return"] = "return"
        self.kw["try"] = "try"
        self.kw["while"] = "while"
        self.kw["with"] = "with"
        self.kw["yield"] = "yield"
        self.three_ops = {}
        self.three_ops["**="] = "**="
        self.three_ops["//="] = "//="
        self.three_ops["<<="] = "<<="
        self.three_ops[">>="] = ">>="
        self.three_ops["..."] = "..."
        self.two_ops = {}
        self.two_ops["+="] = "+="
        self.two_ops["-="] = "-="
        self.two_ops["->"] = "->"
        self.two_ops["**"] = "**"
        self.two_ops["*="] = "*="
        self.two_ops["//"] = "//"
        self.two_ops["/="] = "/="
        self.two_ops["%="] = "%="
        self.two_ops["@="] = "@="
        self.two_ops["&="] = "&="
        self.two_ops["|="] = "|="
        self.two_ops["^="] = "^="
        self.two_ops["=="] = "=="
        self.two_ops["!="] = "!="
        self.two_ops["<="] = "<="
        self.two_ops["<<"] = "<<"
        self.two_ops[">="] = ">="
        self.two_ops[">>"] = ">>"
        self.two_ops[":="] = ":="
        self.one_ops = {}
        self.one_ops["+"] = "+"
        self.one_ops["-"] = "-"
        self.one_ops["*"] = "*"
        self.one_ops["/"] = "/"
        self.one_ops["%"] = "%"
        self.one_ops["@"] = "@"
        self.one_ops["&"] = "&"
        self.one_ops["|"] = "|"
        self.one_ops["^"] = "^"
        self.one_ops["~"] = "~"
        self.one_ops["="] = "="
        self.one_ops["<"] = "<"
        self.one_ops[">"] = ">"
        self.one_ops["("] = "("
        self.one_ops[")"] = ")"
        self.one_ops["["] = "["
        self.one_ops["]"] = "]"
        self.one_ops["{"] = "{"
        self.one_ops["}"] = "}"
        self.one_ops[","] = ","
        self.one_ops[":"] = ":"
        self.one_ops[";"] = ";"
        self.one_ops["."] = "."

    def at_end(self) -> bool:
        return self.pos >= self.n

    def peek(self) -> str:
        if self.pos < self.n:
            return self.src[self.pos]
        return chr(0)

    def peek_at(self, off: int) -> str:
        if self.pos + off < self.n:
            return self.src[self.pos + off]
        return chr(0)

    def advance(self) -> str:
        c: str = self.src[self.pos]
        self.pos += 1
        self.pos_bytes += utf8_len(c)
        return c

    def col(self) -> int:
        return self.pos_bytes - self.line_begin_bytes + 1

    def emit(self, name: str, detail: str, ln: int, cl: int) -> None:
        # Output stops at the first NUL byte to match printf %s dumping.
        nz: int = find_char(detail, chr(0), 0)
        if nz >= 0:
            detail = detail[0:nz]
        self.out.append(f"{ln:4d}:{cl:<3d} {name:<12s}" + detail + "\n")
        self.last_kind = name
        self.ntok += 1

    def emit_cur(self, name: str, detail: str) -> None:
        self.emit(name, detail, self.tok_line, self.tok_col)

    def emit_logical_newline(self) -> None:
        if self.ntok == 0:
            return
        if self.last_kind == "NEWLINE" or self.last_kind == "INDENT" or self.last_kind == "DEDENT":
            return
        self.emit("NEWLINE", "", self.line, self.col())

    def is_digit_ch(self, c: str) -> bool:
        o: int = ord(c)
        return o >= 48 and o <= 57

    def is_quote_ch(self, c: str) -> bool:
        return c == "\"" or c == "'"

    def is_ident_start(self, c: str) -> bool:
        o: int = ord(c)
        if o >= 97 and o <= 122:
            return True
        if o >= 65 and o <= 90:
            return True
        if o == 95:
            return True
        return o >= 128

    def is_ident_char(self, c: str) -> bool:
        if self.is_ident_start(c):
            return True
        return self.is_digit_ch(c)

    def is_string_prefix_char(self, c: str) -> bool:
        if c == "r" or c == "R" or c == "b" or c == "B":
            return True
        if c == "f" or c == "F" or c == "u" or c == "U":
            return True
        return c == "t" or c == "T"

    def is_ascii_alnum(self, c: str) -> bool:
        o: int = ord(c)
        if o >= 48 and o <= 57:
            return True
        if o >= 97 and o <= 122:
            return True
        return o >= 65 and o <= 90

    def digit_value(self, c: str) -> int:
        o: int = ord(c)
        if o >= 48 and o <= 57:
            return o - 48
        if o >= 97 and o <= 102:
            return o - 97 + 10
        if o >= 65 and o <= 70:
            return o - 65 + 10
        return -1

    def is_base_digit(self, c: str, base: int) -> bool:
        dv: int = self.digit_value(c)
        return dv >= 0 and dv < base

    def valid_underscores(self, text: str, base: int) -> bool:
        n: int = len(text)
        i: int = 0
        while i < n:
            if text[i] != "_":
                i += 1
                continue
            if i == 0 or i + 1 >= n:
                return False
            prev: str = text[i - 1]
            nxt: str = text[i + 1]
            if not self.is_base_digit(nxt, base):
                return False
            if self.is_base_digit(prev, base):
                i += 1
                continue
            if base != 10 and i == 2 and text[0] == "0":
                if prev == "x" or prev == "X" or prev == "o" or prev == "O" or prev == "b" or prev == "B":
                    i += 1
                    continue
            return False
        return True

    def handle_line_start(self) -> bool:
        width: int = 0
        start_pos: int = self.pos
        start_bytes: int = self.pos_bytes
        while not self.at_end():
            c: str = self.peek()
            if c != " " and c != "\t" and c != "\f":
                break
            if c == "\t":
                width = (width // 8 + 1) * 8
            elif c == "\f":
                width = 0
            else:
                width += 1
            self.advance()
        self.line_start = False
        if self.at_end():
            self.pos = start_pos
            self.pos_bytes = start_bytes
            return False
        c2: str = self.peek()
        if c2 == "\n" or c2 == "#":
            return True
        last: int = self.indents[len(self.indents) - 1]
        if width > last:
            self.indents.append(width)
            self.emit("INDENT", "", self.line, 1)
            self.tok_col = self.col()
            return True
        while width < self.indents[len(self.indents) - 1]:
            self.indents = self.indents[0:len(self.indents) - 1]
            self.emit("DEDENT", "", self.line, 1)
            if len(self.indents) == 0:
                self.indents = [0]
                break
        if width != self.indents[len(self.indents) - 1]:
            raise ValueError("unindent does not match any outer indentation level")
        self.tok_col = self.col()
        return True

    def finish(self) -> None:
        if self.ntok > 0:
            if self.last_kind != "NEWLINE" and self.last_kind != "INDENT" and self.last_kind != "DEDENT":
                self.emit("NEWLINE", "", self.line, self.col())
        while len(self.indents) > 1:
            self.indents = self.indents[0:len(self.indents) - 1]
            self.emit("DEDENT", "", self.line, 1)
        self.emit("END", "", self.line, 1)

    def run(self) -> None:
        while not self.at_end():
            if self.line_start:
                if self.paren_depth == 0:
                    if not self.handle_line_start():
                        break
                else:
                    self.line_start = False
            self.skip_hspace()
            if self.at_end():
                break
            c: str = self.peek()
            if c == "\n":
                self.advance()
                if self.paren_depth == 0:
                    self.emit_logical_newline()
                self.line += 1
                self.line_begin_bytes = self.pos_bytes
                self.line_start = True
                continue
            if c == "#":
                while not self.at_end() and self.peek() != "\n":
                    self.advance()
                continue
            self.scan_token()
        self.finish()

    def skip_hspace(self) -> None:
        while not self.at_end():
            c: str = self.peek()
            if c != " " and c != "\t" and c != "\r" and c != "\f":
                return
            self.advance()

    def scan_token(self) -> None:
        self.tok_col = self.col()
        self.tok_line = self.line
        c: str = self.peek()
        if self.is_ident_start(c):
            plen: int = 0
            while plen < 2 and self.is_string_prefix_char(self.peek_at(plen)):
                plen += 1
            if plen > 0 and self.is_quote_ch(self.peek_at(plen)):
                prefix: str = self.src[self.pos:self.pos + plen]
                k: int = 0
                while k < plen:
                    self.advance()
                    k += 1
                self.scan_string(prefix)
                return
            self.scan_name()
            return
        if self.is_quote_ch(c):
            self.scan_string("")
            return
        if self.is_digit_ch(c) or (c == "." and self.is_digit_ch(self.peek_at(1))):
            self.scan_number()
            return
        if c == "\\":
            self.advance()
            if self.peek() == "\r":
                self.advance()
            if self.peek() == "\n":
                self.advance()
                self.line += 1
                self.line_begin_bytes = self.pos_bytes
                self.line_start = False
                return
            raise ValueError("unexpected character after line continuation")
        three: str = ""
        if self.pos + 3 <= self.n:
            three = self.src[self.pos:self.pos + 3]
        if three in self.three_ops:
            self.advance()
            self.advance()
            self.advance()
            self.emit_cur(three, "")
            return
        two: str = ""
        if self.pos + 2 <= self.n:
            two = self.src[self.pos:self.pos + 2]
        if two in self.two_ops:
            self.advance()
            self.advance()
            self.emit_cur(two, "")
            return
        if c in self.one_ops:
            self.advance()
            if c == "(" or c == "[" or c == "{":
                self.paren_depth += 1
            elif c == ")" or c == "]" or c == "}":
                if self.paren_depth > 0:
                    self.paren_depth -= 1
            self.emit_cur(self.one_ops[c], "")
            return
        raise ValueError("invalid character in source")

    def scan_name(self) -> None:
        start: int = self.pos
        while not self.at_end() and self.is_ident_char(self.peek()):
            self.advance()
        name: str = self.src[start:self.pos]
        if name in self.kw:
            self.emit_cur(self.kw[name], "")
            return
        self.emit_cur("NAME", "  \"" + name + "\"")

    def scan_number(self) -> None:
        start: int = self.pos
        c1: str = self.peek_at(1)
        if self.peek() == "0" and (c1 == "x" or c1 == "X" or c1 == "o" or c1 == "O" or c1 == "b" or c1 == "B"):
            base: int = 2
            if c1 == "x" or c1 == "X":
                base = 16
            elif c1 == "o" or c1 == "O":
                base = 8
            self.advance()
            self.advance()
            mag: u64 = cast_u64(0)
            maxu: u64 = 18446744073709551615
            base64: u64 = cast_u64(base)
            need_big: bool = False
            any_digit: bool = False
            while not self.at_end():
                d: str = self.peek()
                if d == "_":
                    self.advance()
                    continue
                dv: int = self.digit_value(d)
                if dv < 0 or dv >= base:
                    break
                if not need_big:
                    dv64: u64 = cast_u64(dv)
                    if mag > (maxu - dv64) // base64:
                        need_big = True
                    else:
                        mag = mag * base64 + dv64
                any_digit = True
                self.advance()
            text: str = self.src[start:self.pos]
            if not any_digit:
                raise ValueError("invalid number literal")
            if not self.valid_underscores(text, base):
                raise ValueError("invalid underscore in number literal")
            if self.is_ascii_alnum(self.peek()):
                raise ValueError("invalid digit in base literal")
            ival: int = 0
            if not need_big:
                ival = cast_i64(mag)
            self.emit_cur("INT", f"  value={ival}")
            return
        while not self.at_end() and (self.is_digit_ch(self.peek()) or self.peek() == "_"):
            self.advance()
        is_float: bool = False
        if self.peek() == ".":
            is_float = True
            self.advance()
            while not self.at_end() and (self.is_digit_ch(self.peek()) or self.peek() == "_"):
                self.advance()
        if self.peek() == "e" or self.peek() == "E":
            is_float = True
            self.advance()
            if self.peek() == "+" or self.peek() == "-":
                self.advance()
            if not self.is_digit_ch(self.peek()):
                raise ValueError("invalid exponent in number literal")
            while not self.at_end() and (self.is_digit_ch(self.peek()) or self.peek() == "_"):
                self.advance()
        is_complex: bool = False
        if self.peek() == "j" or self.peek() == "J":
            is_complex = True
            self.advance()
        text2: str = self.src[start:self.pos]
        if not self.valid_underscores(text2, 10):
            raise ValueError("invalid underscore in number literal")
        clean: str = ""
        i2: int = 0
        while i2 < len(text2):
            if text2[i2] != "_":
                clean = clean + text2[i2]
            i2 += 1
        if is_complex:
            self.emit_cur("COMPLEX", "")
            return
        if is_float:
            fv: float = float(clean)
            self.emit_cur("FLOAT", "  value=" + fmt_float_value(fv))
            return
        mag2: u64 = cast_u64(0)
        maxu2: u64 = 18446744073709551615
        ten: u64 = cast_u64(10)
        overflow: bool = False
        i3: int = 0
        while i3 < len(clean):
            dv2: int = ord(clean[i3]) - 48
            dv264: u64 = cast_u64(dv2)
            if overflow or mag2 > (maxu2 - dv264) // ten:
                overflow = True
            else:
                mag2 = mag2 * ten + dv264
            i3 += 1
        ival2: int = 0
        if not overflow:
            ival2 = cast_i64(mag2)
        self.emit_cur("INT", f"  value={ival2}")

    def at_triple_end(self, quote: str, triple: bool) -> bool:
        if not triple:
            return self.peek() == quote
        return self.peek() == quote and self.peek_at(1) == quote and self.peek_at(2) == quote

    def consume_quote(self, triple: bool) -> None:
        self.advance()
        if triple:
            self.advance()
            self.advance()

    def scan_string(self, prefix: str) -> None:
        is_raw: bool = False
        is_f: bool = False
        is_bytes: bool = False
        is_t: bool = False
        for ch in prefix:
            lo: str = ch.lower()
            if lo == "r":
                is_raw = True
            elif lo == "f":
                is_f = True
            elif lo == "b":
                is_bytes = True
            elif lo == "t":
                is_t = True
        quote: str = self.advance()
        triple: bool = self.peek() == quote and self.peek_at(1) == quote
        if triple:
            self.advance()
            self.advance()
        self.is_bytes = is_bytes
        kind: str = "STRING"
        body: str = ""
        plain: bool = False
        if is_t:
            body = self.read_fstring_body(quote, triple)
            kind = "TSTRING"
        elif is_f:
            body = self.read_fstring_body(quote, triple)
            kind = "FSTRING"
            plain = True
        elif is_raw:
            body = self.read_raw_body(quote, triple)
            if is_bytes:
                kind = "BYTES"
            else:
                plain = True
        else:
            body = self.read_escaped_body(quote, triple)
            if is_bytes:
                kind = "BYTES"
            else:
                plain = True
        if plain:
            self.emit_cur(kind, "  \"" + body + "\"")
        else:
            self.emit_cur(kind, "")

    def read_raw_body(self, quote: str, triple: bool) -> str:
        out: list[str] = []
        while not self.at_end():
            if self.at_triple_end(quote, triple):
                self.consume_quote(triple)
                return "".join(out)
            c: str = self.advance()
            if c == "\\" and not self.at_end():
                out.append(c)
                nn: str = self.advance()
                if nn == "\n":
                    self.line += 1
                    self.line_begin_bytes = self.pos_bytes
                out.append(nn)
                continue
            if c == "\n":
                if not triple:
                    raise ValueError("EOL while scanning string literal")
                self.line += 1
                self.line_begin_bytes = self.pos_bytes
            out.append(c)
        raise ValueError("unterminated string literal")

    def read_escaped_body(self, quote: str, triple: bool) -> str:
        raw: list[str] = []
        while not self.at_end():
            if self.at_triple_end(quote, triple):
                self.consume_quote(triple)
                return self.decode_escapes("".join(raw))
            c: str = self.advance()
            if c == "\n":
                if not triple:
                    raise ValueError("EOL while scanning string literal")
                self.line += 1
                self.line_begin_bytes = self.pos_bytes
                raw.append("\n")
                continue
            if c == "\\":
                raw.append(c)
                if not self.at_end():
                    nn: str = self.advance()
                    raw.append(nn)
                    if nn == "\n":
                        self.line += 1
                        self.line_begin_bytes = self.pos_bytes
                continue
            raw.append(c)
        raise ValueError("unterminated string literal")

    def read_fstring_body(self, quote: str, triple: bool) -> str:
        out: list[str] = []
        brace_depth: int = 0
        inner_q: str = ""
        inner_triple: bool = False
        while not self.at_end():
            if inner_q == "" and brace_depth == 0 and self.at_triple_end(quote, triple):
                self.consume_quote(triple)
                return "".join(out)
            c: str = self.advance()
            if inner_q != "":
                out.append(c)
                if c == "\\" and not self.at_end():
                    out.append(self.advance())
                    continue
                if c == "\n":
                    self.line += 1
                    self.line_begin_bytes = self.pos_bytes
                if inner_triple:
                    if c == inner_q and self.peek() == inner_q and self.peek_at(1) == inner_q:
                        out.append(self.advance())
                        out.append(self.advance())
                        inner_q = ""
                        inner_triple = False
                elif c == inner_q:
                    inner_q = ""
                continue
            if brace_depth > 0 and (c == "'" or c == "\""):
                inner_q = c
                inner_triple = self.peek() == c and self.peek_at(1) == c
                out.append(c)
                if inner_triple:
                    out.append(self.advance())
                    out.append(self.advance())
                continue
            if c == "\\" and self.peek() == "N" and self.peek_at(1) == "{":
                out.append(c)
                out.append(self.advance())
                out.append(self.advance())
                while not self.at_end() and self.peek() != "}":
                    out.append(self.advance())
                if not self.at_end():
                    out.append(self.advance())
                continue
            if c == "\\" and not self.at_end():
                out.append(c)
                nn: str = self.peek()
                if nn != quote and nn != "\\" and nn != "\n":
                    continue
                self.advance()
                if nn == "\n":
                    self.line += 1
                    self.line_begin_bytes = self.pos_bytes
                out.append(nn)
                continue
            if c == "{":
                if brace_depth == 0 and self.peek() == "{":
                    out.append(c)
                    out.append(self.advance())
                    continue
                brace_depth += 1
                out.append(c)
                continue
            if c == "}":
                if brace_depth == 0 and self.peek() == "}":
                    out.append(c)
                    out.append(self.advance())
                    continue
                if brace_depth > 0:
                    brace_depth -= 1
                out.append(c)
                continue
            if c == "\n":
                if not triple:
                    raise ValueError("EOL while scanning f-string")
                self.line += 1
                self.line_begin_bytes = self.pos_bytes
            out.append(c)
        raise ValueError("unterminated f-string literal")

    def read_hex(self, raw: str, p0: int, k: int) -> int:
        n: int = len(raw)
        if p0 + k > n:
            self.esc_ok = False
            return p0
        v: int = 0
        j: int = 0
        while j < k:
            h: str = raw[p0 + j]
            o: int = ord(h)
            d: int = -1
            if o >= 48 and o <= 57:
                d = o - 48
            elif o >= 97 and o <= 102:
                d = o - 97 + 10
            elif o >= 65 and o <= 70:
                d = o - 65 + 10
            if d < 0:
                self.esc_ok = False
                return p0
            v = v * 16 + d
            j += 1
        self.esc_val = v
        self.esc_ok = True
        return p0 + k

    def decode_escapes(self, raw: str) -> str:
        out: list[str] = []
        i: int = 0
        n: int = len(raw)
        while i < n:
            c: str = raw[i]
            if c != "\\":
                out.append(c)
                i += 1
                continue
            p1: int = i + 1
            if p1 >= n:
                out.append("\\")
                i = p1
                continue
            e: str = raw[p1]
            p1 += 1
            if e == "\n":
                i = p1
                continue
            if e == "\\" or e == "'" or e == "\"":
                out.append(e)
                i = p1
                continue
            if e == "a":
                out.append(chr(7))
                i = p1
                continue
            if e == "b":
                out.append(chr(8))
                i = p1
                continue
            if e == "f":
                out.append(chr(12))
                i = p1
                continue
            if e == "n":
                out.append("\n")
                i = p1
                continue
            if e == "r":
                out.append("\r")
                i = p1
                continue
            if e == "t":
                out.append("\t")
                i = p1
                continue
            if e == "v":
                out.append(chr(11))
                i = p1
                continue
            if e == "x":
                p2: int = self.read_hex(raw, p1, 2)
                if not self.esc_ok:
                    raise ValueError("invalid escape sequence in string literal")
                out.append(utf8_char(self.esc_val))
                i = p2
                continue
            if e == "u":
                if self.is_bytes:
                    raise ValueError("invalid escape sequence in string literal")
                p3: int = self.read_hex(raw, p1, 4)
                if not self.esc_ok:
                    raise ValueError("invalid escape sequence in string literal")
                out.append(utf8_char(self.esc_val))
                i = p3
                continue
            if e == "U":
                if self.is_bytes:
                    raise ValueError("invalid escape sequence in string literal")
                p4: int = self.read_hex(raw, p1, 8)
                if not self.esc_ok or self.esc_val > 1114111:
                    raise ValueError("invalid escape sequence in string literal")
                out.append(utf8_char(self.esc_val))
                i = p4
                continue
            if e == "N":
                if self.is_bytes:
                    raise ValueError("invalid escape sequence in string literal")
                if p1 < n and raw[p1] == "{":
                    close: int = find_char(raw, "}", p1)
                    if close < 0:
                        raise ValueError("invalid escape sequence in string literal")
                    out.append(raw[i:close + 1])
                    i = close + 1
                    continue
                out.append("\\")
                out.append("N")
                i = p1
                continue
            o: int = ord(e)
            if o >= 48 and o <= 55:
                v: int = o - 48
                k: int = 0
                while k < 2 and p1 < n:
                    d2: int = ord(raw[p1]) - 48
                    if d2 < 0 or d2 > 7:
                        break
                    v = v * 8 + d2
                    p1 += 1
                    k += 1
                if self.is_bytes and v > 255:
                    raise ValueError("invalid escape sequence in string literal")
                out.append(utf8_char(v))
                i = p1
                continue
            out.append("\\")
            out.append(e)
            i = p1
        return "".join(out)


def main() -> None:
    """Tokenize the source file passed on ``sys.argv[1]`` and write tokens to stdout."""
    if len(sys.argv) < 2:
        return
    path: str = sys.argv[1]
    src: str = read_source(path)
    lexer: Lexer = Lexer(src)
    lexer.run()
    sys.stdout.write("".join(lexer.out))


main()
