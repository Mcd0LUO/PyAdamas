"""Recursive pretty-printing of data structures, following CPython 3.14 pprint.

Implements pformat, pprint, pp, saferepr and PrettyPrinter with CPython's
parameters: indent (>= 0), width (!= 0), depth (-1 for unlimited, an explicit
sentinel standing in for CPython's None), compact and sort_dicts (default True,
so dict keys are sorted; False keeps insertion order). Empty containers and
objects that fit on one line use the CPython _safe_repr rules (dicts sorted per
sort_dicts, sets sorted, trailing comma for a single-element tuple); everything
else is broken across lines by container type, with the indentation per level,
one column of allowance for the trailing comma, dict keys aligned with their
values, the compact width budget and long strings wrapped at whitespace.
Errors match CPython: indent < 0 raises ValueError("indent must be >= 0"), a
depth <= 0 other than the -1 sentinel raises ValueError("depth must be > 0"),
and width == 0 raises ValueError("width must be != 0").

Known limits of the runtime representation:
- Dispatch relies on the runtime type code behind isinstance/repr, which needs
  PYADAMAS_TYPE_TAGS=1; when it is off the module degrades to probe-based
  dispatch.
- Container elements carry no per-element tag (a container stores 8-byte
  values), so nested bool/None print as the ints 0/1, tuples as lists, sets as
  dicts and bytes as str. Top-level values and elements with a known static
  type are unaffected.
- There is no recursion detection (the runtime has no id()), so a
  self-referential container recurses without bound where CPython prints a
  <Recursion on ...> placeholder.
- Same-type dict keys sort naturally; mixed-type keys compare by type name and
  then by repr, since CPython's _safe_key breaks ties on id and that address
  order is not reproducible.
- Long strings wrap on ASCII whitespace; bytes/bytearray are never wrapped.
- isreadable and isrecursive are not provided (they need recursion detection
  and a readable flag); saferepr is offered as the single-line subset.
"""

_W: int = 80
_IPL: int = 1
_DEPTH: int = 0
_COMPACT: bool = False
_SORT: bool = True


def _spaces(n: int) -> str:
    """Return an indent string of n spaces.

    One str * int allocation instead of per-character concatenation.
    """
    if n <= 0:
        return ""
    return " " * n


def _is_space(c: str) -> bool:
    return (c == " " or c == "\t" or c == "\n" or c == "\x0b"
            or c == "\x0c" or c == "\r")


def _splitlines_keepends(text: str) -> list[str]:
    """ASCII subset of str.splitlines(True), used to wrap long strings."""
    lines: list[str] = []
    n: int = len(text)
    i: int = 0
    start: int = 0
    while i < n:
        c: str = text[i]
        if c == "\r":
            if i + 1 < n and text[i + 1] == "\n":
                i = i + 1
            lines.append(text[start:i + 1])
            i = i + 1
            start = i
        elif (c == "\n" or c == "\x0b" or c == "\x0c" or c == "\x1c"
              or c == "\x1d" or c == "\x1e"):
            lines.append(text[start:i + 1])
            i = i + 1
            start = i
        else:
            i = i + 1
    if start < n:
        lines.append(text[start:])
    return lines


def _type_rank(x: object) -> str:
    """Return str(type(obj)) the way CPython's _safe_key does.

    This is the first sort key for mixed-type dict keys.
    """
    if isinstance(x, bool):
        return "<class 'bool'>"
    if isinstance(x, int):
        return "<class 'int'>"
    if isinstance(x, float):
        return "<class 'float'>"
    if isinstance(x, str):
        return "<class 'str'>"
    if isinstance(x, bytes):
        return "<class 'bytes'>"
    if isinstance(x, list):
        return "<class 'list'>"
    if isinstance(x, tuple):
        return "<class 'tuple'>"
    if isinstance(x, dict):
        return "<class 'dict'>"
    if isinstance(x, set):
        return "<class 'set'>"
    if x is None:
        return "<class 'NoneType'>"
    return "<class 'object'>"


def _safe_lt(a: object, b: object) -> bool:
    """Compare with < when the values are comparable.

    Otherwise order by (type name, repr), like CPython's mixed-type fallback.
    """
    try:
        if a < b:
            return True
        if b < a:
            return False
    except TypeError:
        pass
    ra: str = _type_rank(a)
    rb: str = _type_rank(b)
    if ra != rb:
        return ra < rb
    return repr(a) < repr(b)


def _merge_sort(items: list[object]) -> list[object]:
    """Stable merge sort, avoiding sorted()'s unknown comparison path."""
    n: int = len(items)
    if n <= 1:
        return items
    mid: int = n // 2
    left: list[object] = _merge_sort(items[:mid])
    right: list[object] = _merge_sort(items[mid:])
    out: list[object] = []
    i: int = 0
    j: int = 0
    while i < len(left) and j < len(right):
        if _safe_lt(right[j], left[i]):
            out.append(right[j])
            j = j + 1
        else:
            out.append(left[i])
            i = i + 1
    while i < len(left):
        out.append(left[i])
        i = i + 1
    while j < len(right):
        out.append(right[j])
        j = j + 1
    return out


def _items_of(obj: object) -> list[object]:
    """Return the elements of an unknown container.

    list, tuple and set all support for iteration.
    """
    items: list[object] = []
    for x in obj:
        items.append(x)
    return items


def _pairs_of(obj: object) -> list[object]:
    """Return the (key, value) pairs of an unknown dict in insertion order."""
    return __pa_any_items(obj)


def _sorted_items(items: list[object]) -> list[object]:
    return _merge_sort(items)


def _safe_repr(obj: object, level: int) -> str:
    """Single-line form of CPython's _safe_repr.

    Covers sort_dicts, sorted sets and depth truncation.
    """
    if isinstance(obj, dict):
        pairs: list[object] = _pairs_of(obj)
        if len(pairs) == 0:
            return "{}"
        if _DEPTH > 0 and level >= _DEPTH:
            return "{...}"
        if _SORT and len(pairs) > 1:
            pairs = _sorted_by_key(pairs)
        parts: list[str] = ["{"]
        i: int = 0
        for p in pairs:
            if i > 0:
                parts.append(", ")
            parts.append(_safe_repr(p[0], level + 1))
            parts.append(": ")
            parts.append(_safe_repr(p[1], level + 1))
            i = i + 1
        parts.append("}")
        return "".join(parts)
    if isinstance(obj, list):
        items: list[object] = _items_of(obj)
        if len(items) == 0:
            return "[]"
        if _DEPTH > 0 and level >= _DEPTH:
            return "[...]"
        lparts: list[str] = ["["]
        i = 0
        for x in items:
            if i > 0:
                lparts.append(", ")
            lparts.append(_safe_repr(x, level + 1))
            i = i + 1
        lparts.append("]")
        return "".join(lparts)
    if isinstance(obj, tuple):
        items = _items_of(obj)
        if len(items) == 0:
            return "()"
        if _DEPTH > 0 and level >= _DEPTH:
            return "(...)"
        tparts: list[str] = ["("]
        i = 0
        for x in items:
            if i > 0:
                tparts.append(", ")
            tparts.append(_safe_repr(x, level + 1))
            i = i + 1
        if len(items) == 1:
            tparts.append(",")
        tparts.append(")")
        return "".join(tparts)
    if isinstance(obj, set):
        items = _items_of(obj)
        if len(items) == 0:
            return "set()"
        items = _sorted_items(items)
        sparts: list[str] = ["{"]
        i = 0
        for x in items:
            if i > 0:
                sparts.append(", ")
            sparts.append(_safe_repr(x, level))
            i = i + 1
        sparts.append("}")
        return "".join(sparts)
    return repr(obj)


def _sorted_by_key(pairs: list[object]) -> list[object]:
    """Stable merge sort of key/value pairs by p[0].

    Mixed-type keys fall back to _safe_lt.
    """
    n: int = len(pairs)
    if n <= 1:
        return pairs
    mid: int = n // 2
    left: list[object] = _sorted_by_key(pairs[:mid])
    right: list[object] = _sorted_by_key(pairs[mid:])
    out: list[object] = []
    i: int = 0
    j: int = 0
    while i < len(left) and j < len(right):
        if _safe_lt(right[j][0], left[i][0]):
            out.append(right[j])
            j = j + 1
        else:
            out.append(left[i])
            i = i + 1
    while i < len(left):
        out.append(left[i])
        i = i + 1
    while j < len(right):
        out.append(right[j])
        j = j + 1
    return out


def _format(obj: object, indent: int, allowance: int, level: int) -> str:
    """Use the single-line repr when it fits.

    Otherwise break lines per container type, following the CPython rules.
    """
    rep: str = _safe_repr(obj, level)
    if len(rep) <= _W - indent - allowance:
        return rep
    if isinstance(obj, dict):
        return _dict_text(obj, indent, allowance, level + 1)
    if isinstance(obj, list):
        return _seq_text(obj, "[", "]", indent, allowance + 1, level + 1)
    if isinstance(obj, tuple):
        items: list[object] = _items_of(obj)
        if len(items) == 1:
            return _seq_items_text(items, "(", ",)", indent, allowance + 2, level + 1)
        return _seq_text(obj, "(", ")", indent, allowance + 1, level + 1)
    if isinstance(obj, set):
        return _set_text(obj, indent, allowance + 1, level + 1)
    if isinstance(obj, str):
        return _str_text(obj, indent, allowance, level + 1)
    return rep


def _dict_text(obj: object, indent: int, allowance: int, level: int) -> str:
    """Lay out a dict with one key: value per line.

    Continuation lines are indented by indent + IPL.
    """
    parts: list[str] = ["{"]
    if _IPL > 1:
        parts.append(_spaces(_IPL - 1))
    pairs: list[object] = _pairs_of(obj)
    if len(pairs) > 1 and _SORT:
        pairs = _sorted_by_key(pairs)
    if len(pairs) > 0:
        parts.append(_dict_items_text(pairs, indent, allowance + 1, level))
    parts.append("}")
    return "".join(parts)


def _dict_items_text(pairs: list[object], indent: int, allowance: int,
                     level: int) -> str:
    indent2: int = indent + _IPL
    delimnl: str = ",\n" + _spaces(indent2)
    parts: list[str] = []
    last_index: int = len(pairs) - 1
    i: int = 0
    while i <= last_index:
        p: object = pairs[i]
        last: bool = i == last_index
        krepr: str = _safe_repr(p[0], level)
        parts.append(krepr)
        parts.append(": ")
        parts.append(_format(p[1], indent2 + len(krepr) + 2,
                             allowance if last else 1, level))
        if not last:
            parts.append(delimnl)
        i = i + 1
    return "".join(parts)


def _set_text(obj: object, indent: int, allowance: int, level: int) -> str:
    items: list[object] = _items_of(obj)
    if len(items) == 0:
        return repr(obj)
    items = _sorted_items(items)
    return _seq_items_text(items, "{", "}", indent, allowance, level)


def _seq_text(obj: object, opener: str, closer: str, indent: int,
              allowance: int, level: int) -> str:
    items: list[object] = _items_of(obj)
    return _seq_items_text(items, opener, closer, indent, allowance, level)


def _seq_items_text(items: list[object], opener: str, closer: str, indent: int,
                    allowance: int, level: int) -> str:
    parts: list[str] = [opener]
    if _IPL > 1:
        parts.append(_spaces(_IPL - 1))
    indent2: int = indent + _IPL
    delimnl: str = ",\n" + _spaces(indent2)
    delim: str = ""
    n: int = len(items)
    if n == 0:
        # CPython's _format_items writes (indent_per_level - 1) spaces first,
        # only then notices there are no items, so a dispatched empty container
        # prints as "[" + spaces + "]" (spaces only when indent > 1).
        parts.append(closer)
        return "".join(parts)
    width: int = _W - indent2 + 1
    max_width: int = width
    i: int = 0
    last: bool = False
    while not last:
        ent: object = items[i]
        i = i + 1
        if i >= n:
            last = True
            width = width - allowance
            max_width = max_width - allowance
        if _COMPACT:
            rep: str = _safe_repr(ent, level)
            w: int = len(rep) + 2
            if width < w:
                width = max_width
                if delim != "":
                    delim = delimnl
            if width >= w:
                width = width - w
                parts.append(delim)
                delim = ", "
                parts.append(rep)
                continue
        parts.append(delim)
        delim = delimnl
        parts.append(_format(ent, indent2, allowance if last else 1, level))
    parts.append(closer)
    return "".join(parts)


def _parts(line: str) -> list[str]:
    """Equivalent of CPython re.findall(r'\\S*\\s*', line).

    The result also includes the trailing empty string.
    """
    parts: list[str] = []
    n: int = len(line)
    i: int = 0
    while i < n:
        j: int = i
        while j < n and not _is_space(line[j]):
            j = j + 1
        while j < n and _is_space(line[j]):
            j = j + 1
        parts.append(line[i:j])
        i = j
    parts.append("")
    return parts


def _str_text(s: str, indent: int, allowance: int, level: int) -> str:
    """Wrap a long string (CPython _pprint_str rules)."""
    if not s:
        return repr(s)
    chunks: list[str] = []
    lines: list[str] = _splitlines_keepends(s)
    if level == 1:
        indent = indent + 1
        allowance = allowance + 1
    max_width: int = _W - indent
    max_width1: int = max_width
    rep: str = repr(s)
    i: int = 0
    while i < len(lines):
        line: str = lines[i]
        rep = repr(line)
        if i == len(lines) - 1:
            max_width1 = max_width1 - allowance
        if len(rep) <= max_width1:
            chunks.append(rep)
        else:
            parts: list[str] = _parts(line)
            if len(parts) > 0 and parts[len(parts) - 1] == "":
                parts.pop()
            max_width2: int = max_width
            current: str = ""
            j: int = 0
            while j < len(parts):
                part: str = parts[j]
                candidate: str = current + part
                if j == len(parts) - 1 and i == len(lines) - 1:
                    max_width2 = max_width2 - allowance
                if len(repr(candidate)) > max_width2:
                    if current != "":
                        chunks.append(repr(current))
                    current = part
                else:
                    current = candidate
                j = j + 1
            if current != "":
                chunks.append(repr(current))
        i = i + 1
    if len(chunks) == 1:
        return rep
    sep: str = "\n" + _spaces(indent)
    body: str = sep.join(chunks)
    if level == 1:
        return "(" + body + ")"
    return body


def _setup(indent: int, width: int, depth: int, compact: bool,
           sort_dicts: bool) -> None:
    if indent < 0:
        raise ValueError("indent must be >= 0")
    if depth != -1 and depth <= 0:
        # CPython's depth=None (unlimited) is represented by the -1 sentinel in
        # pa (kept for compatibility with existing call sites); depth=0 still
        # raises as in CPython.
        raise ValueError("depth must be > 0")
    if width == 0:
        raise ValueError("width must be != 0")
    global _W, _IPL, _DEPTH, _COMPACT, _SORT
    _W = width
    _IPL = indent
    _DEPTH = depth
    _COMPACT = compact
    _SORT = sort_dicts


def pformat(obj: object, indent: int = 1, width: int = 80, depth: int = -1,
            compact: bool = False, sort_dicts: bool = True) -> str:
    """Format obj as a string; see the module notes for the parameters."""
    _setup(indent, width, depth, compact, sort_dicts)
    return _format(obj, 0, 0, 0)


def pprint(obj: object, indent: int = 1, width: int = 80, depth: int = -1,
           compact: bool = False, sort_dicts: bool = True) -> None:
    """Write pformat(obj) to standard output, followed by a newline."""
    print(pformat(obj, indent, width, depth, compact, sort_dicts))


def pp(obj: object, indent: int = 1, width: int = 80, depth: int = -1,
       compact: bool = False, sort_dicts: bool = False) -> None:
    """Alias of pprint; defaults to sort_dicts=False like CPython pprint.pp."""
    pprint(obj, indent, width, depth, compact, sort_dicts)


def saferepr(obj: object) -> str:
    """Single-line safe repr (the basic part of CPython pprint.saferepr)."""
    _setup(1, 80, -1, False, True)
    return _safe_repr(obj, 0)


class PrettyPrinter:
    """Subset of CPython PrettyPrinter.

    There is no stream argument: output always goes to stdout.
    """

    indent: int
    width: int
    depth: int
    compact: bool
    sort_dicts: bool

    def __init__(self, indent: int = 1, width: int = 80, depth: int = -1,
                 compact: bool = False, sort_dicts: bool = True) -> None:
        # CPython validates the parameters in the constructor rather than in
        # pformat; reuse _setup so validation and the resulting error types and
        # messages stay identical.
        _setup(indent, width, depth, compact, sort_dicts)
        self.indent = indent
        self.width = width
        self.depth = depth
        self.compact = compact
        self.sort_dicts = sort_dicts

    def pformat(self, obj: object) -> str:
        return pformat(obj, self.indent, self.width, self.depth, self.compact,
                       self.sort_dicts)

    def pprint(self, obj: object) -> None:
        print(self.pformat(obj))
