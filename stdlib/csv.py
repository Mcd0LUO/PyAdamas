"""CSV reading and writing: reader / writer and the dict variants.

reader(f) reads the whole input and returns list[list[str]]; writer(f) is a class
with writerow / writerows. DictReader is a **function** returning
list[dict[str, str]] (so both for loops and list() work; there is no .fieldnames
attribute and no restkey). DictWriter is a class and needs explicit fieldnames.

Parameters: delimiter / quotechar / quoting (MINIMAL/ALL/NONNUMERIC/NONE) /
lineterminator / escapechar / doublequote / skipinitialspace; reader and
DictReader also accept a list/tuple of str as line input (one item per line).
DictWriter supports restval / extrasaction (raise/ignore). DictWriterText is the
in-memory variant.

Semantic boundaries:
- reader returns an eager list (CPython returns an iterator), and
  QUOTE_NONNUMERIC does not convert fields to numbers on read (they stay str).
- DictReader supports fieldnames= and restval= (default ""; CPython defaults to
  None, which pa container values cannot express without type tags); restkey is
  not implemented.
- Quoting follows the CPython 3.14 escapechar/doublequote/quoting rules;
  QUOTE_NONE without an escapechar raises csv.Error (as in CPython).
- The input must provide read(); pass io.StringIO or a list for plain text.
"""
from typing import Any

QUOTE_MINIMAL = 0
QUOTE_ALL = 1
QUOTE_NONNUMERIC = 2
QUOTE_NONE = 3


class Error(ValueError):
    pass


def _line_text(line: object) -> str:
    if isinstance(line, str):
        return line
    return str(line)


def _input_text(f: object) -> str:
    if isinstance(f, list):
        lines: list[str] = []
        for line in f:
            s: str = _line_text(line)
            lines.append(s)
            if len(s) > 0 and (s[len(s) - 1] == "\n" or s[len(s) - 1] == "\r"):
                continue
            lines.append("\n")
        return "".join(lines)
    if isinstance(f, tuple):
        lines2: list[str] = []
        for line in f:
            s2: str = _line_text(line)
            lines2.append(s2)
            if len(s2) > 0 and (s2[len(s2) - 1] == "\n" or s2[len(s2) - 1] == "\r"):
                continue
            lines2.append("\n")
        return "".join(lines2)
    return _read_file(f)


def _read_file(f: file) -> str:
    text: str = f.read()
    return text


def _parse(text: str, delimiter: str, quotechar: str,
           quoting: int = 0, escapechar: str = "",
           doublequote: bool = True,
           skipinitialspace: bool = False) -> list[list[str]]:
    rows: list[list[str]] = []
    row: list[str] = []
    buf: list[str] = []
    i: int = 0
    n: int = len(text)
    field_started: bool = False
    quoted: bool = False
    while i < n:
        c: str = text[i]
        if len(escapechar) > 0 and c == escapechar:
            field_started = True
            if i + 1 < n:
                buf.append(text[i + 1])
                i += 2
            else:
                buf.append(c)
                i += 1
            continue
        if quoted:
            if quoting != QUOTE_NONE and c == quotechar:
                if doublequote and i + 1 < n and text[i + 1] == quotechar:
                    buf.append(quotechar)
                    i += 2
                    continue
                quoted = False
                i += 1
                continue
            buf.append(c)
            i += 1
            continue
        if quoting != QUOTE_NONE and c == quotechar and not field_started:
            quoted = True
            field_started = True
            i += 1
            continue
        if skipinitialspace and not field_started and c == " ":
            i += 1
            continue
        if c == delimiter:
            row.append("".join(buf))
            buf = []
            field_started = False
            i += 1
            continue
        if c == "\n" or c == "\r":
            if field_started or len(buf) > 0 or len(row) > 0:
                row.append("".join(buf))
            rows.append(row)
            row = []
            buf = []
            field_started = False
            i += 1
            if c == "\r" and i < n and text[i] == "\n":
                i += 1
            continue
        buf.append(c)
        field_started = True
        i += 1
    if quoted:
        raise Error("unexpected end of data")
    if field_started or len(buf) > 0 or len(row) > 0:
        row.append("".join(buf))
        rows.append(row)
    return rows


def reader(f: object, delimiter: str = ",", quotechar: str = '"',
           quoting: int = 0, escapechar: str = "",
           doublequote: bool = True,
           skipinitialspace: bool = False,
           lineterminator: str = "\r\n",
           strict: bool = False) -> list[list[str]]:
    """Parse a file or a list of lines into a list of rows (eager; accepts a file or list/tuple[str])."""
    if len(delimiter) != 1:
        raise Error("delimiter must be a 1-character string")
    if len(quotechar) != 1:
        raise Error("quotechar must be a 1-character string")
    text: str = _input_text(f)
    return _parse(text, delimiter, quotechar, quoting, escapechar, doublequote,
                  skipinitialspace)


def _field_text(v: object) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return str(v)
    if v is None:
        return ""
    return str(v)


def _is_numeric(v: object) -> bool:
    return isinstance(v, int) or isinstance(v, float)


def _contains_char(s: str, chars: str) -> bool:
    i: int = 0
    while i < len(chars):
        if chars[i] in s:
            return True
        i += 1
    return False


def _quote_field(field: str, is_num: bool, delimiter: str, quotechar: str,
                 quoting: int, escapechar: str, doublequote: bool,
                 lineterminator: str) -> str:
    if quoting == QUOTE_NONE:
        out: list[str] = []
        i: int = 0
        while i < len(field):
            c: str = field[i]
            special: bool = c == delimiter or c == quotechar or c == escapechar \
                or c == lineterminator or c == "\r" or c == "\n" \
                or (len(lineterminator) > 0 and _contains_char(c, lineterminator))
            if special:
                if len(escapechar) == 0:
                    raise Error("need to escape, but no escapechar set")
                out.append(escapechar)
            out.append(c)
            i += 1
        return "".join(out)
    need: bool = False
    if quoting == QUOTE_ALL:
        need = True
    elif quoting == QUOTE_NONNUMERIC and not is_num:
        need = True
    else:
        if delimiter in field:
            need = True
        elif "\r" in field or "\n" in field:
            need = True
        elif len(lineterminator) > 0 and _contains_char(field, lineterminator):
            need = True
        elif quotechar in field and (doublequote or len(escapechar) == 0):
            need = True
    body: str = field
    if len(escapechar) > 0:
        body = body.replace(escapechar, escapechar + escapechar)
    if not need:
        if not doublequote and quotechar in body and len(escapechar) > 0:
            body = body.replace(quotechar, escapechar + quotechar)
        return body
    if doublequote:
        body = body.replace(quotechar, quotechar + quotechar)
    else:
        if quotechar in body:
            if len(escapechar) == 0:
                raise Error("need to escape, but no escapechar set")
            body = body.replace(quotechar, escapechar + quotechar)
    return quotechar + body + quotechar


def _format_row(values: list[object], delimiter: str, quotechar: str,
                quoting: int, escapechar: str, doublequote: bool,
                lineterminator: str) -> str:
    parts: list[str] = []
    i: int = 0
    while i < len(values):
        v: object = values[i]
        parts.append(_quote_field(_field_text(v), _is_numeric(v), delimiter,
                                  quotechar, quoting, escapechar, doublequote,
                                  lineterminator))
        i += 1
    return delimiter.join(parts) + lineterminator


class writer:
    def __init__(self, f: file, delimiter: str = ",", quotechar: str = '"',
                 quoting: int = 0,
                 lineterminator: str = "\r\n",
                 escapechar: str = "", doublequote: bool = True,
                 skipinitialspace: bool = False,
                 strict: bool = False) -> None:
        if len(delimiter) != 1:
            raise Error("delimiter must be a 1-character string")
        if len(quotechar) != 1:
            raise Error("quotechar must be a 1-character string")
        self.f = f
        self.delimiter = delimiter
        self.quotechar = quotechar
        self.quoting = quoting
        self.lineterminator = lineterminator
        self.escapechar = escapechar
        self.doublequote = doublequote
        self.skipinitialspace = skipinitialspace
        self.strict = strict

    def writerow(self, row: list[object]) -> None:
        vals: list[object] = []
        i: int = 0
        while i < len(row):
            vals.append(row[i])
            i += 1
        line: str = _format_row(vals, self.delimiter, self.quotechar,
                                self.quoting, self.escapechar,
                                self.doublequote, self.lineterminator)
        self.f.write(line)

    def writerows(self, rows: list[list[object]]) -> None:
        i: int = 0
        while i < len(rows):
            self.writerow(rows[i])
            i += 1


class DictWriter:
    """Write dicts as rows using fieldnames; missing fields use restval, extra fields follow extrasaction."""

    fieldnames: list[str]
    restval: str
    extrasaction: str
    _w: writer

    def __init__(self, f: file, fieldnames: list[str], delimiter: str = ",",
                 quotechar: str = '"', quoting: int = 0,
                 lineterminator: str = "\r\n", restval: str = "",
                 extrasaction: str = "raise", escapechar: str = "",
                 doublequote: bool = True, skipinitialspace: bool = False,
                 strict: bool = False) -> None:
        if extrasaction != "raise" and extrasaction != "ignore":
            raise ValueError("extrasaction (" + extrasaction + ") must be 'raise' or 'ignore'")
        self.fieldnames = fieldnames
        self.restval = restval
        self.extrasaction = extrasaction
        self._w = writer(f, delimiter, quotechar, quoting, lineterminator,
                         escapechar, doublequote, skipinitialspace, strict)

    def writeheader(self) -> None:
        vals: list[object] = []
        i: int = 0
        while i < len(self.fieldnames):
            vals.append(self.fieldnames[i])
            i += 1
        self._w.writerow(vals)

    def writerow(self, row: dict[str, str]) -> None:
        if self.extrasaction == "raise":
            extras: list[str] = []
            for k in row:
                if k not in self.fieldnames:
                    extras.append(k)
            if len(extras) > 0:
                raise ValueError("dict contains fields not in fieldnames: "
                                 + ", ".join(extras))
        vals: list[object] = []
        for k in self.fieldnames:
            if k in row:
                vals.append(row[k])
            else:
                vals.append(self.restval)
        self._w.writerow(vals)

    def writerows(self, rows: list[dict[str, str]]) -> None:
        for row in rows:
            self.writerow(row)


def DictReader(f: unknown, delimiter: str = ",",
               quotechar: str = '"',
               fieldnames: object = None, restval: str = "",
               quoting: int = 0, escapechar: str = "",
               doublequote: bool = True,
               skipinitialspace: bool = False) -> list[dict[str, str]]:
    """Return list[dict[str, str]] using the first row as the header (eager).

    f accepts a file object, plain str text or a list/tuple of str. When
    fieldnames is given it is used as the header and every data row is mapped;
    missing columns are filled with restval.
    """
    if isinstance(f, str):
        table = _parse(f, delimiter, quotechar, quoting, escapechar,
                       doublequote, skipinitialspace)
    else:
        table = reader(f, delimiter, quotechar, quoting, escapechar,
                       doublequote, skipinitialspace)
    rows: list[dict[str, str]] = []
    if len(table) == 0:
        return rows
    header: list[str] = []
    start: int = 1
    nrow: int = len(table)
    if fieldnames is None:
        while start - 1 < nrow and len(table[start - 1]) == 0:
            start += 1
        if start - 1 >= nrow:
            return rows
        header = table[start - 1]
    else:
        fn: list[str] = fieldnames
        header = fn
        start = 0
    i = start
    nh: int = len(header)
    while i < nrow:
        src = table[i]
        if len(src) == 0:
            i += 1
            continue
        d: dict[str, str] = {}
        j = 0
        while j < nh:
            key = header[j]
            if j < len(src):
                d[key] = src[j]
            else:
                d[key] = restval
            j += 1
        rows.append(d)
        i += 1
    return rows


class DictWriterText:
    """In-memory DictWriter: takes fieldnames and returns the joined text via getvalue().

    It coexists with DictWriter(f, fieldnames) and does not change that API.
    writeheader / writerow / writerows behave as in DictWriter; getvalue()
    returns everything written so far (the line terminator defaults to CPython
    csv's "\\r\\n"). Rows accumulate in a list[str] created in __init__ (a list
    default argument does not compile under pa).
    """

    fieldnames: list[str]
    delimiter: str
    quotechar: str
    quoting: int
    lineterminator: str
    escapechar: str
    doublequote: bool
    restval: str
    extrasaction: str
    _rows: list[str]

    def __init__(self, fieldnames: list[str], delimiter: str = ",",
                 quotechar: str = '"', quoting: int = 0,
                 lineterminator: str = "\r\n", restval: str = "",
                 extrasaction: str = "raise", escapechar: str = "",
                 doublequote: bool = True) -> None:
        if len(delimiter) != 1:
            raise Error("delimiter must be a 1-character string")
        if len(quotechar) != 1:
            raise Error("quotechar must be a 1-character string")
        if extrasaction != "raise" and extrasaction != "ignore":
            raise ValueError("extrasaction (" + extrasaction + ") must be 'raise' or 'ignore'")
        self.fieldnames = fieldnames
        self.delimiter = delimiter
        self.quotechar = quotechar
        self.quoting = quoting
        self.lineterminator = lineterminator
        self.escapechar = escapechar
        self.doublequote = doublequote
        self.restval = restval
        self.extrasaction = extrasaction
        self._rows = []

    def _format(self, vals: list[str]) -> str:
        objs: list[object] = []
        i: int = 0
        while i < len(vals):
            objs.append(vals[i])
            i += 1
        return _format_row(objs, self.delimiter, self.quotechar, self.quoting,
                           self.escapechar, self.doublequote,
                           self.lineterminator)

    def writeheader(self) -> None:
        self._rows.append(self._format(self.fieldnames))

    def writerow(self, row: dict[str, str]) -> None:
        if self.extrasaction == "raise":
            extras: list[str] = []
            for k in row:
                if k not in self.fieldnames:
                    extras.append(k)
            if len(extras) > 0:
                raise ValueError("dict contains fields not in fieldnames: "
                                 + ", ".join(extras))
        vals: list[str] = []
        for k in self.fieldnames:
            if k in row:
                vals.append(row[k])
            else:
                vals.append(self.restval)
        self._rows.append(self._format(vals))

    def writerows(self, rows: list[dict[str, str]]) -> None:
        for row in rows:
            self.writerow(row)

    def getvalue(self) -> str:
        return "".join(self._rows)
