"""Read-only TOML v1.0.0 parser (subset of CPython 3.14 tomllib).

Provides `loads(s, parse_float=None)`, `load(fp, parse_float=None)`,
`TOMLDecodeError(ValueError)`, and the temporal value types `LocalDate`,
`LocalDateTime` and `LocalTime`.

Semantic boundaries:
- Integers are stored as signed int64; values outside
  [-9223372036854775808, 9223372036854775807] raise TOMLDecodeError.
- PyAdamas `datetime.date` / `datetime.datetime` are untagged native values in
  `dict[str, object]` (printing/comparing them through `object` yields raw
  pointers), and PyAdamas has no `datetime.time` or `tzinfo`. TOML temporals
  therefore return `LocalDate`, `LocalDateTime` (preserving the parsed RFC 3339
  `offset` string, e.g. `""`, `"Z"`, `"-07:00"`) and `LocalTime`. Construct
  `datetime.date(d.year, d.month, d.day)` / `datetime.datetime(...)` at the call
  site when native `datetime` objects are needed (cross-module return types
  cannot carry `datetime.date`/`datetime.datetime`).
- Fractional seconds are truncated to microseconds (6 digits).
"""

import io
from typing import cast


class TOMLDecodeError(ValueError):
    pass


def _pad4(v: int) -> str:
    s = str(v)
    while len(s) < 4:
        s = "0" + s
    return s


def _pad6(v: int) -> str:
    s = str(v)
    while len(s) < 6:
        s = "0" + s
    return s


class LocalDate:
    """TOML local date value usable directly inside dict[str, object]."""
    year: int
    month: int
    day: int

    def __init__(self, year: int, month: int, day: int) -> None:
        self.year = year
        self.month = month
        self.day = day

    def isoformat(self) -> str:
        return _pad4(self.year) + "-" + _pad2(self.month) + "-" + _pad2(self.day)

    def __str__(self) -> str:
        return self.isoformat()

    def __repr__(self) -> str:
        return ("LocalDate(" + str(self.year) + ", " + str(self.month) +
                ", " + str(self.day) + ")")

    def __eq__(self, other: object) -> bool:
        if isinstance(other, LocalDate):
            o: LocalDate = other
            return self.year == o.year and self.month == o.month and self.day == o.day
        return False


class LocalDateTime:
    """TOML local or offset date-time value usable directly inside dict[str, object]."""
    year: int
    month: int
    day: int
    hour: int
    minute: int
    second: int
    microsecond: int
    offset: str

    def __init__(self, year: int, month: int, day: int, hour: int, minute: int,
                 second: int, microsecond: int = 0, offset: str = "") -> None:
        self.year = year
        self.month = month
        self.day = day
        self.hour = hour
        self.minute = minute
        self.second = second
        self.microsecond = microsecond
        self.offset = offset

    def isoformat(self) -> str:
        s = (_pad4(self.year) + "-" + _pad2(self.month) + "-" + _pad2(self.day) +
             "T" + _pad2(self.hour) + ":" + _pad2(self.minute) + ":" + _pad2(self.second))
        if self.microsecond > 0:
            s = s + "." + _pad6(self.microsecond)
        return s + self.offset

    def __str__(self) -> str:
        return self.isoformat()

    def __repr__(self) -> str:
        return "LocalDateTime('" + self.isoformat() + "')"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, LocalDateTime):
            o: LocalDateTime = other
            return (self.year == o.year and self.month == o.month and
                    self.day == o.day and self.hour == o.hour and
                    self.minute == o.minute and self.second == o.second and
                    self.microsecond == o.microsecond and self.offset == o.offset)
        return False


class LocalTime:
    """Naive local time returned for TOML time values (no datetime.time in PyAdamas)."""
    hour: int
    minute: int
    second: int
    microsecond: int

    def __init__(self, hour: int, minute: int, second: int,
                 microsecond: int = 0) -> None:
        if hour < 0 or hour > 23:
            raise ValueError("hour must be in 0..23")
        if minute < 0 or minute > 59:
            raise ValueError("minute must be in 0..59")
        if second < 0 or second > 59:
            raise ValueError("second must be in 0..59")
        if microsecond < 0 or microsecond > 999999:
            raise ValueError("microsecond must be in 0..999999")
        self.hour = hour
        self.minute = minute
        self.second = second
        self.microsecond = microsecond

    def isoformat(self) -> str:
        s = _pad2(self.hour) + ":" + _pad2(self.minute) + ":" + _pad2(self.second)
        if self.microsecond > 0:
            us = str(self.microsecond)
            while len(us) < 6:
                us = "0" + us
            s = s + "." + us
        return s

    def __str__(self) -> str:
        return self.isoformat()

    def __repr__(self) -> str:
        if self.microsecond > 0:
            return ("LocalTime(" + str(self.hour) + ", " + str(self.minute) +
                    ", " + str(self.second) + ", " + str(self.microsecond) + ")")
        return ("LocalTime(" + str(self.hour) + ", " + str(self.minute) +
                ", " + str(self.second) + ")")

    def __eq__(self, other: object) -> bool:
        if isinstance(other, LocalTime):
            o: LocalTime = other
            return (self.hour == o.hour and self.minute == o.minute and
                    self.second == o.second and self.microsecond == o.microsecond)
        return False


def _pad2(v: int) -> str:
    if v < 10:
        return "0" + str(v)
    return str(v)


def _is_digit(c: str) -> bool:
    return c >= "0" and c <= "9"


def _is_hex(c: str) -> bool:
    return ((c >= "0" and c <= "9") or (c >= "a" and c <= "f") or
            (c >= "A" and c <= "F"))


def _is_bare_key_char(c: str) -> bool:
    return ((c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or
            (c >= "0" and c <= "9") or c == "_" or c == "-")


def _is_illegal_ctrl(c: str, allow_nl: bool) -> bool:
    o = ord(c)
    if o == 9:
        return False
    if allow_nl and o == 10:
        return False
    return o <= 31 or o == 127


def _hex_digit_val(c: str) -> int:
    if c >= "0" and c <= "9":
        return ord(c) - 48
    if c >= "a" and c <= "f":
        return ord(c) - 87
    return ord(c) - 55


def _is_leap(year: int) -> bool:
    return (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)


def _days_in_month(year: int, month: int) -> int:
    if month == 2:
        return 29 if _is_leap(year) else 28
    if month == 4 or month == 6 or month == 9 or month == 11:
        return 30
    return 31


_ONE_BIG: big = 1
_I64_MAX_BIG: big = (_ONE_BIG << 63) - 1
_I64_MIN_ABS_BIG: big = _ONE_BIG << 63


class _Parser:
    src: str
    n: int
    pos: int
    parse_float: object
    root: dict[str, object]
    cur: dict[str, object]
    header_tables: set[int]
    dotted_tables: set[int]
    inline_tables: set[int]
    array_tables: set[int]
    static_arrays: set[int]

    def __init__(self, src: str, parse_float: object) -> None:
        self.src = src
        self.n = len(src)
        self.pos = 0
        self.parse_float = parse_float
        self.root = {}
        self.cur = self.root
        self.header_tables = set()
        self.dotted_tables = set()
        self.inline_tables = set()
        self.array_tables = set()
        self.static_arrays = set()

    def _err(self, msg: str) -> None:
        line = 1
        col = 1
        i = 0
        limit = self.pos if self.pos <= self.n else self.n
        while i < limit:
            if self.src[i] == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1
        raise TOMLDecodeError(msg + " (at line " + str(line) + ", column " + str(col) + ")")

    def _peek(self) -> str:
        if self.pos >= self.n:
            return ""
        return self.src[self.pos]

    def _skip_ws(self) -> None:
        while self.pos < self.n:
            c = self.src[self.pos]
            if c == " " or c == "\t":
                self.pos += 1
            else:
                break

    def _skip_comment(self) -> None:
        if self.pos < self.n and self.src[self.pos] == "#":
            self.pos += 1
            while self.pos < self.n:
                c = self.src[self.pos]
                if c == "\n":
                    break
                if _is_illegal_ctrl(c, False):
                    self._err("Invalid control character in comment")
                self.pos += 1

    def _skip_ws_nl_comment(self) -> None:
        while self.pos < self.n:
            c = self.src[self.pos]
            if c == " " or c == "\t" or c == "\n":
                self.pos += 1
            elif c == "#":
                self._skip_comment()
            else:
                break

    def _expect_line_end(self) -> None:
        self._skip_ws()
        self._skip_comment()
        if self.pos >= self.n:
            return
        if self.src[self.pos] == "\n":
            self.pos += 1
            return
        self._err("Expected newline or end of document")

    def _parse_escape(self) -> str:
        if self.pos >= self.n:
            self._err("Unterminated escape sequence")
        c = self.src[self.pos]
        self.pos += 1
        if c == "b":
            return "\b"
        if c == "t":
            return "\t"
        if c == "n":
            return "\n"
        if c == "f":
            return "\f"
        if c == "r":
            return "\r"
        if c == '"':
            return '"'
        if c == "\\":
            return "\\"
        if c == "u" or c == "U":
            cnt = 4 if c == "u" else 8
            if self.pos + cnt > self.n:
                self._err("Incomplete unicode escape")
            code = 0
            k = 0
            while k < cnt:
                h = self.src[self.pos + k]
                if not _is_hex(h):
                    self._err("Invalid hex digit in unicode escape")
                code = (code << 4) | _hex_digit_val(h)
                k += 1
            self.pos += cnt
            if code > 1114111 or (code >= 55296 and code <= 57343):
                self._err("Invalid unicode scalar value")
            return chr(code)
        self._err("Invalid escape sequence '\\" + c + "'")
        return ""

    def _parse_basic_str(self) -> str:
        self.pos += 1  # opening '"'
        parts: list[str] = []
        while self.pos < self.n:
            c = self.src[self.pos]
            if c == '"':
                self.pos += 1
                return "".join(parts)
            if c == "\\":
                self.pos += 1
                parts.append(self._parse_escape())
                continue
            if _is_illegal_ctrl(c, False):
                self._err("Invalid control character in string")
            parts.append(c)
            self.pos += 1
        self._err("Unterminated string")
        return ""

    def _parse_ml_basic_str(self) -> str:
        self.pos += 3  # opening '"""'
        if self.pos < self.n and self.src[self.pos] == "\n":
            self.pos += 1
        parts: list[str] = []
        while self.pos < self.n:
            c = self.src[self.pos]
            if c == '"':
                q = 0
                while self.pos + q < self.n and self.src[self.pos + q] == '"':
                    q += 1
                if q >= 6:
                    self._err("Too many consecutive quotes in multiline basic string")
                if q >= 3:
                    extra = q - 3
                    k = 0
                    while k < extra:
                        parts.append('"')
                        k += 1
                    self.pos += q
                    return "".join(parts)
                k = 0
                while k < q:
                    parts.append('"')
                    k += 1
                self.pos += q
                continue
            if c == "\\":
                self.pos += 1
                # Line-ending backslash trims whitespace and newlines.
                save = self.pos
                saw_nl = False
                while self.pos < self.n:
                    wc = self.src[self.pos]
                    if wc == " " or wc == "\t":
                        self.pos += 1
                    elif wc == "\n":
                        saw_nl = True
                        self.pos += 1
                    else:
                        break
                if saw_nl:
                    continue
                self.pos = save
                parts.append(self._parse_escape())
                continue
            if _is_illegal_ctrl(c, True):
                self._err("Invalid control character in multiline string")
            parts.append(c)
            self.pos += 1
        self._err("Unterminated multiline basic string")
        return ""

    def _parse_literal_str(self) -> str:
        self.pos += 1  # opening "'"
        start = self.pos
        while self.pos < self.n:
            c = self.src[self.pos]
            if c == "'":
                res = self.src[start:self.pos]
                self.pos += 1
                return res
            if _is_illegal_ctrl(c, False):
                self._err("Invalid control character in literal string")
            self.pos += 1
        self._err("Unterminated literal string")
        return ""

    def _parse_ml_literal_str(self) -> str:
        self.pos += 3  # opening "'''"
        if self.pos < self.n and self.src[self.pos] == "\n":
            self.pos += 1
        parts: list[str] = []
        while self.pos < self.n:
            c = self.src[self.pos]
            if c == "'":
                q = 0
                while self.pos + q < self.n and self.src[self.pos + q] == "'":
                    q += 1
                if q >= 6:
                    self._err("Too many consecutive quotes in multiline literal string")
                if q >= 3:
                    extra = q - 3
                    k = 0
                    while k < extra:
                        parts.append("'")
                        k += 1
                    self.pos += q
                    return "".join(parts)
                k = 0
                while k < q:
                    parts.append("'")
                    k += 1
                self.pos += q
                continue
            if _is_illegal_ctrl(c, True):
                self._err("Invalid control character in multiline literal string")
            parts.append(c)
            self.pos += 1
        self._err("Unterminated multiline literal string")
        return ""

    def _parse_key_part(self) -> str:
        self._skip_ws()
        if self.pos >= self.n:
            self._err("Expected key")
        c = self.src[self.pos]
        if c == '"':
            if self.pos + 3 <= self.n and self.src[self.pos:self.pos + 3] == '"""':
                self._err("Multiline strings cannot be used as keys")
            return self._parse_basic_str()
        if c == "'":
            if self.pos + 3 <= self.n and self.src[self.pos:self.pos + 3] == "'''":
                self._err("Multiline strings cannot be used as keys")
            return self._parse_literal_str()
        start = self.pos
        while self.pos < self.n and _is_bare_key_char(self.src[self.pos]):
            self.pos += 1
        if self.pos == start:
            self._err("Invalid key")
        return self.src[start:self.pos]

    def _parse_key_path(self) -> list[str]:
        parts: list[str] = [self._parse_key_part()]
        while True:
            self._skip_ws()
            if self.pos < self.n and self.src[self.pos] == ".":
                self.pos += 1
                parts.append(self._parse_key_part())
            else:
                break
        return parts

    def _parse_time_tail(self) -> tuple[int, int, int, int]:
        if self.pos + 8 > self.n:
            self._err("Invalid time value")
        s = self.src
        p = self.pos
        if (not _is_digit(s[p]) or not _is_digit(s[p + 1]) or s[p + 2] != ":" or
                not _is_digit(s[p + 3]) or not _is_digit(s[p + 4]) or s[p + 5] != ":" or
                not _is_digit(s[p + 6]) or not _is_digit(s[p + 7])):
            self._err("Invalid time format")
        hh = int(s[p:p + 2])
        mm = int(s[p + 3:p + 5])
        ss = int(s[p + 6:p + 8])
        if hh > 23 or mm > 59 or ss > 59:
            self._err("Invalid time component")
        self.pos = p + 8
        usec = 0
        if self.pos < self.n and s[self.pos] == ".":
            self.pos += 1
            fstart = self.pos
            while self.pos < self.n and _is_digit(s[self.pos]):
                self.pos += 1
            if self.pos == fstart:
                self._err("Expected digit after '.' in time")
            frac = s[fstart:self.pos]
            if len(frac) > 6:
                frac = frac[:6]
            while len(frac) < 6:
                frac = frac + "0"
            usec = int(frac)
        return (hh, mm, ss, usec)

    def _parse_offset(self) -> str:
        c = self._peek()
        if c == "Z" or c == "z":
            self.pos += 1
            return "Z"
        if c == "+" or c == "-":
            if self.pos + 6 > self.n:
                self._err("Invalid timezone offset")
            s = self.src
            p = self.pos
            if (not _is_digit(s[p + 1]) or not _is_digit(s[p + 2]) or
                    s[p + 3] != ":" or
                    not _is_digit(s[p + 4]) or not _is_digit(s[p + 5])):
                self._err("Invalid timezone offset format")
            oh = int(s[p + 1:p + 3])
            om = int(s[p + 4:p + 6])
            if oh > 23 or om > 59:
                self._err("Invalid timezone offset range")
            self.pos = p + 6
            return s[p:p + 6]
        return ""

    def _parse_datetime_or_date(self) -> object:
        s = self.src
        p = self.pos
        year = int(s[p:p + 4])
        month = int(s[p + 5:p + 7])
        day = int(s[p + 8:p + 10])
        if year < 1 or year > 9999 or month < 1 or month > 12:
            self._err("Invalid date value")
        if day < 1 or day > _days_in_month(year, month):
            self._err("Day out of range for month")
        self.pos = p + 10
        nxt = self._peek()
        is_sep = False
        if nxt == "T" or nxt == "t":
            is_sep = True
        elif nxt == " " and self.pos + 3 < self.n and _is_digit(s[self.pos + 1]) and _is_digit(s[self.pos + 2]) and s[self.pos + 3] == ":":
            is_sep = True
        if not is_sep:
            return LocalDate(year, month, day)
        self.pos += 1
        hh, mm, ss, usec = self._parse_time_tail()
        offset = ""
        c = self._peek()
        if c == "Z" or c == "z" or c == "+" or c == "-":
            offset = self._parse_offset()
        return LocalDateTime(year, month, day, hh, mm, ss, usec, offset)

    def _check_underscores_num(self, raw: str, is_hex: bool) -> str:
        if len(raw) == 0:
            self._err("Empty number")
        if raw[0] == "_" or raw[len(raw) - 1] == "_":
            self._err("Leading or trailing underscore in number")
        out_parts: list[str] = []
        prev_us = False
        i = 0
        while i < len(raw):
            c = raw[i]
            if c == "_":
                if prev_us:
                    self._err("Consecutive underscores in number")
                prev_us = True
            else:
                ok = _is_hex(c) if is_hex else _is_digit(c)
                if not ok:
                    self._err("Invalid digit in number")
                prev_us = False
                out_parts.append(c)
            i += 1
        return "".join(out_parts)

    def _parse_digits_to_big(self, digits: str, base: int) -> big:
        acc: big = 0
        bb: big = cast_big(base)
        i = 0
        while i < len(digits):
            acc = acc * bb + cast_big(_hex_digit_val(digits[i]))
            i += 1
        return acc

    def _big_to_i64_checked(self, neg: bool, mag: big) -> int:
        if neg:
            if mag > _I64_MIN_ABS_BIG:
                self._err("Integer out of int64 range")
            if mag == _I64_MIN_ABS_BIG:
                return -9223372036854775807 - 1
            return -cast_i64(mag)
        if mag > _I64_MAX_BIG:
            self._err("Integer out of int64 range")
        return cast_i64(mag)

    def _is_val_delim(self, c: str) -> bool:
        return (c == "" or c == " " or c == "\t" or c == "\n" or
                c == "#" or c == "," or c == "]" or c == "}")

    def _parse_number_or_temporal(self) -> object:
        s = self.src
        p = self.pos
        # Date: YYYY-MM-DD
        if (p + 10 <= self.n and _is_digit(s[p]) and _is_digit(s[p + 1]) and
                _is_digit(s[p + 2]) and _is_digit(s[p + 3]) and s[p + 4] == "-" and
                _is_digit(s[p + 5]) and _is_digit(s[p + 6]) and s[p + 7] == "-" and
                _is_digit(s[p + 8]) and _is_digit(s[p + 9])):
            return self._parse_datetime_or_date()
        # Local time: HH:MM:SS
        if (p + 8 <= self.n and _is_digit(s[p]) and _is_digit(s[p + 1]) and
                s[p + 2] == ":" and _is_digit(s[p + 3]) and _is_digit(s[p + 4]) and
                s[p + 5] == ":" and _is_digit(s[p + 6]) and _is_digit(s[p + 7])):
            hh, mm, ss, usec = self._parse_time_tail()
            return LocalTime(hh, mm, ss, usec)

        start = p
        while p < self.n and not self._is_val_delim(s[p]):
            p += 1
        tok = s[start:p]
        self.pos = p
        if len(tok) == 0:
            self._err("Expected value")

        if tok == "true":
            return True
        if tok == "false":
            return False
        if tok == "inf" or tok == "+inf":
            return self._make_float("inf")
        if tok == "-inf":
            return self._make_float("-inf")
        if tok == "nan" or tok == "+nan":
            return self._make_float("nan")
        if tok == "-nan":
            return self._make_float("-nan")

        neg = False
        body = tok
        if tok[0] == "+" or tok[0] == "-":
            neg = tok[0] == "-"
            body = tok[1:]
            if len(body) == 0:
                self._err("Invalid number")

        # Base-prefixed integers (sign forbidden by TOML 1.0).
        if len(body) >= 2 and body[0] == "0":
            pfx = body[1]
            if pfx == "x" or pfx == "o" or pfx == "b":
                if tok[0] == "+" or tok[0] == "-":
                    self._err("Sign not allowed on non-decimal integer")
                rest = body[2:]
                if pfx == "x":
                    digits = self._check_underscores_num(rest, True)
                    return self._big_to_i64_checked(False, self._parse_digits_to_big(digits, 16))
                base = 8 if pfx == "o" else 2
                digits = self._check_underscores_num(rest, False)
                k = 0
                while k < len(digits):
                    dval = ord(digits[k]) - 48
                    if dval >= base:
                        self._err("Invalid digit for base")
                    k += 1
                return self._big_to_i64_checked(False, self._parse_digits_to_big(digits, base))

        has_dot = body.find(".") >= 0
        has_exp = body.find("e") >= 0 or body.find("E") >= 0
        if (not has_dot) and (not has_exp):
            if len(body) > 1 and body[0] == "0":
                self._err("Leading zeros are not allowed in integer")
            digits = self._check_underscores_num(body, False)
            return self._big_to_i64_checked(neg, self._parse_digits_to_big(digits, 10))

        # Float validation: int_part(.frac_part)?([eE][+-]?exp_part)?
        exp_pos = body.find("e")
        if exp_pos < 0:
            exp_pos = body.find("E")
        mant = body if exp_pos < 0 else body[:exp_pos]
        exp_s = "" if exp_pos < 0 else body[exp_pos + 1:]
        dot_pos = mant.find(".")
        if dot_pos >= 0:
            if mant.find(".", dot_pos + 1) >= 0:
                self._err("Multiple decimal points in float")
            ip = mant[:dot_pos]
            fp = mant[dot_pos + 1:]
            if len(ip) > 1 and ip[0] == "0":
                self._err("Leading zeros are not allowed in float")
            ip_c = self._check_underscores_num(ip, False)
            fp_c = self._check_underscores_num(fp, False)
            clean = ("-" if neg else "") + ip_c + "." + fp_c
        else:
            if len(mant) > 1 and mant[0] == "0":
                self._err("Leading zeros are not allowed in float")
            clean = ("-" if neg else "") + self._check_underscores_num(mant, False)
        if exp_pos >= 0:
            if len(exp_s) == 0:
                self._err("Empty exponent in float")
            esgn = ""
            ebody = exp_s
            if exp_s[0] == "+" or exp_s[0] == "-":
                esgn = exp_s[0]
                ebody = exp_s[1:]
            eb_c = self._check_underscores_num(ebody, False)
            clean = clean + "e" + esgn + eb_c
        return self._make_float(clean)

    def _make_float(self, s: str) -> object:
        if self.parse_float is not None:
            fn: object = self.parse_float
            return fn(s)
        return float(s)

    def _parse_array(self) -> list[object]:
        self.pos += 1  # '['
        arr: list[object] = []
        self.static_arrays.add(id(arr))
        self._skip_ws_nl_comment()
        if self._peek() == "]":
            self.pos += 1
            return arr
        while True:
            self._skip_ws_nl_comment()
            val = self._parse_value()
            arr.append(val)
            self._skip_ws_nl_comment()
            c = self._peek()
            if c == ",":
                self.pos += 1
                self._skip_ws_nl_comment()
                if self._peek() == "]":
                    self.pos += 1
                    return arr
            elif c == "]":
                self.pos += 1
                return arr
            else:
                self._err("Expected ',' or ']' in array")
        return arr

    def _assign_dotted(self, tbl: dict[str, object], path: list[str],
                       val: object, local_dotted: set[int]) -> None:
        cur = tbl
        plen = len(path)
        i = 0
        while i < plen - 1:
            k = path[i]
            if k in cur:
                existing = cur[k]
                if not isinstance(existing, dict):
                    self._err("Cannot overwrite non-table key '" + k + "'")
                d: dict[str, object] = existing
                did = id(d)
                if did in self.inline_tables:
                    self._err("Cannot extend inline table '" + k + "'")
                if did in self.header_tables:
                    self._err("Cannot redefine table '" + k + "'")
                if (did not in local_dotted) and (did in self.dotted_tables):
                    self._err("Cannot extend dotted table '" + k + "'")
                cur = d
            else:
                nd: dict[str, object] = {}
                nid = id(nd)
                self.dotted_tables.add(nid)
                local_dotted.add(nid)
                cur[k] = nd
                cur = nd
            i += 1
        leaf = path[plen - 1]
        if leaf in cur:
            self._err("Duplicate key '" + leaf + "'")
        cur[leaf] = val

    def _parse_inline_table(self) -> dict[str, object]:
        self.pos += 1  # '{'
        tbl: dict[str, object] = {}
        local_dotted: set[int] = set()
        self.inline_tables.add(id(tbl))
        self._skip_ws()
        if self._peek() == "}":
            self.pos += 1
            return tbl
        while True:
            self._skip_ws()
            if self._peek() == "\n":
                self._err("Newline not allowed inside inline table")
            path = self._parse_key_path()
            self._skip_ws()
            if self._peek() != "=":
                self._err("Expected '=' in inline table")
            self.pos += 1
            self._skip_ws()
            val = self._parse_value()
            self._assign_dotted(tbl, path, val, local_dotted)
            self._skip_ws()
            c = self._peek()
            if c == ",":
                self.pos += 1
                self._skip_ws()
                if self._peek() == "}":
                    self._err("Trailing comma not allowed in inline table")
            elif c == "}":
                self.pos += 1
                return tbl
            else:
                self._err("Expected ',' or '}' in inline table")
        return tbl

    def _parse_value(self) -> object:
        if self.pos >= self.n:
            self._err("Expected value")
        c = self.src[self.pos]
        if c == '"':
            if self.pos + 3 <= self.n and self.src[self.pos:self.pos + 3] == '"""':
                return self._parse_ml_basic_str()
            return self._parse_basic_str()
        if c == "'":
            if self.pos + 3 <= self.n and self.src[self.pos:self.pos + 3] == "'''":
                return self._parse_ml_literal_str()
            return self._parse_literal_str()
        if c == "[":
            return self._parse_array()
        if c == "{":
            return self._parse_inline_table()
        return self._parse_number_or_temporal()

    def _resolve_header_parent(self, path: list[str]) -> dict[str, object]:
        cur = self.root
        i = 0
        while i < len(path) - 1:
            k = path[i]
            if k in cur:
                existing = cur[k]
                if isinstance(existing, list):
                    arr: list[object] = existing
                    if id(arr) not in self.array_tables or len(arr) == 0:
                        self._err("Cannot index static array '" + k + "'")
                    last_item = arr[len(arr) - 1]
                    cur_d: dict[str, object] = last_item
                    cur = cur_d
                elif isinstance(existing, dict):
                    d: dict[str, object] = existing
                    if id(d) in self.inline_tables:
                        self._err("Cannot extend inline table '" + k + "'")
                    cur = d
                else:
                    self._err("Cannot traverse non-table key '" + k + "'")
            else:
                nd: dict[str, object] = {}
                cur[k] = nd
                cur = nd
            i += 1
        return cur

    def _parse_header(self) -> None:
        self.pos += 1  # '['
        is_arr = False
        if self._peek() == "[":
            is_arr = True
            self.pos += 1
        path = self._parse_key_path()
        self._skip_ws()
        if is_arr:
            if self.pos + 2 > self.n or self.src[self.pos:self.pos + 2] != "]]":
                self._err("Expected ']]'")
            self.pos += 2
        else:
            if self._peek() != "]":
                self._err("Expected ']'")
            self.pos += 1
        self._expect_line_end()

        parent = self._resolve_header_parent(path)
        leaf = path[len(path) - 1]
        if is_arr:
            nt: dict[str, object] = {}
            if leaf in parent:
                existing = parent[leaf]
                if not isinstance(existing, list):
                    self._err("Cannot redefine key '" + leaf + "' as array of tables")
                arr: list[object] = existing
                if id(arr) in self.static_arrays:
                    self._err("Cannot append to static array '" + leaf + "'")
                arr.append(nt)
            else:
                narr: list[object] = [nt]
                self.array_tables.add(id(narr))
                parent[leaf] = narr
            self.cur = nt
        else:
            if leaf in parent:
                existing = parent[leaf]
                if not isinstance(existing, dict):
                    self._err("Cannot redefine key '" + leaf + "' as table")
                d: dict[str, object] = existing
                did = id(d)
                if (did in self.header_tables or did in self.dotted_tables or
                        did in self.inline_tables):
                    self._err("Cannot declare table '" + leaf + "' twice")
                self.header_tables.add(did)
                self.cur = d
            else:
                nt2: dict[str, object] = {}
                self.header_tables.add(id(nt2))
                parent[leaf] = nt2
                self.cur = nt2

    def parse(self) -> dict[str, object]:
        cur_local_dotted: set[int] = set()
        while True:
            self._skip_ws_nl_comment()
            if self.pos >= self.n:
                break
            if self.src[self.pos] == "[":
                self._parse_header()
                cur_local_dotted = set()
            else:
                path = self._parse_key_path()
                self._skip_ws()
                if self._peek() != "=":
                    self._err("Expected '='")
                self.pos += 1
                self._skip_ws()
                val = self._parse_value()
                self._assign_dotted(self.cur, path, val, cur_local_dotted)
                self._expect_line_end()
        return self.root


def _normalize_newlines(s: str) -> str:
    # Reject bare CR not followed by LF.
    if s.find("\r") < 0:
        return s
    parts: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == "\r":
            if i + 1 < n and s[i + 1] == "\n":
                parts.append("\n")
                i += 2
                continue
            raise TOMLDecodeError("Bare carriage return is not allowed")
        parts.append(c)
        i += 1
    return "".join(parts)


def loads(s: str, parse_float: object = None) -> dict[str, object]:
    """Parse a TOML string into a dict[str, object]."""
    norm = _normalize_newlines(s)
    return _Parser(norm, parse_float).parse()


def _read_bin_file(f: file) -> bytes:
    raw: str = f.read()
    return cast(bytes, raw)


def load(fp: object, parse_float: object = None) -> dict[str, object]:
    """Read a binary file object (or io.BytesIO) and parse its UTF-8 TOML content."""
    if isinstance(fp, io.BytesIO):
        bio: io.BytesIO = fp
        data: bytes = bio.read()
    else:
        data = _read_bin_file(fp)
    text: str = data.decode("utf-8", "strict")
    return loads(text, parse_float=parse_float)
