"""String constants, Template substitution and capwords().

The module constants (ascii_letters, digits, hexdigits, punctuation,
printable, ...) are byte-identical to CPython. Template supports $identifier,
${identifier} and the $$ escape; an invalid placeholder raises ValueError
carrying CPython's "Invalid placeholder in string: line N, col M"
coordinates. capwords(s, sep=None) normalises whitespace, capitalises every
word and joins them with one space or with sep; sep="" raises
ValueError("empty separator") like CPython.

Limitations of this pure-source subset:
- Template only supports the default delimiter "$" and the default ASCII
  identifier pattern with IGNORECASE, and braceidpattern=None; subclasses that
  change delimiter/idpattern/flags have no effect. Class-scope constants are
  not modelled, so Template.delimiter/idpattern/pattern do not exist.
- substitute/safe_substitute accept a mapping and/or keyword arguments
  (keywords win) and convert the looked-up value with str(). Values that are
  float or container objects are still limited by the 8-byte dynamic slot
  tagging, so pass str (or int) values for CPython-identical output.
- get_identifiers() returns identifiers de-duplicated in first-use order.
- Formatter and the format-spec grammar are not implemented.
"""

ascii_lowercase = "abcdefghijklmnopqrstuvwxyz"
ascii_uppercase = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
ascii_letters = ascii_lowercase + ascii_uppercase
digits = "0123456789"
hexdigits = digits + "abcdef" + "ABCDEF"
octdigits = "01234567"
punctuation = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
whitespace = " \t\n\r\x0b\x0c"
printable = digits + ascii_letters + punctuation + whitespace


def _is_id_start(c: str) -> bool:
    """First character of a Template identifier ((?a:[_a-z]) plus IGNORECASE)."""
    return ((c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or c == "_")


def _is_id_char(c: str) -> bool:
    """Following character of a Template identifier ((?a:[_a-z0-9]) plus IGNORECASE)."""
    return _is_id_start(c) or (c >= "0" and c <= "9")


def _splitlines_keepends(text: str) -> list[str]:
    """ASCII subset of str.splitlines(True), used for ValueError coordinates."""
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


def _invalid(template: str, pos: int) -> None:
    """Raise ValueError with CPython Template._invalid's wording (pos is the offset after the placeholder)."""
    lines: list[str] = _splitlines_keepends(template[:pos])
    lineno: int = 1
    colno: int = 1
    if lines:
        before: str = ""
        i: int = 0
        while i < len(lines) - 1:
            before = before + lines[i]
            i = i + 1
        colno = pos - len(before)
        lineno = len(lines)
    raise ValueError("Invalid placeholder in string: line " + str(lineno)
                     + ", col " + str(colno))


def _merge_mapping_kws(mapping: object, kws: dict[str, object]) -> object:
    cnt: int = 0
    for k in kws:
        cnt += 1
    if cnt == 0:
        return mapping
    merged: dict[str, object] = {}
    if mapping is not None:
        for p in __pa_any_items(mapping):
            merged[str(p[0])] = p[1]
    for k in kws:
        merged[k] = kws[k]
    return merged


class Template:
    """String template with $ substitution (subset of CPython string.Template)."""

    template: str

    def __init__(self, template: str) -> None:
        self.template = template

    def _invalid_at(self, pos: int) -> None:
        _invalid(self.template, pos)

    def substitute(self, mapping: object = None, **kws: object) -> str:
        """Replace every placeholder; a missing key raises KeyError(name), an invalid placeholder ValueError.

        The mapping may be omitted in favour of keyword arguments; when both
        are given, the keyword arguments win.
        """
        merged: object = _merge_mapping_kws(mapping, kws)
        return _substitute(self, merged, True)

    def safe_substitute(self, mapping: object = None, **kws: object) -> str:
        """Like substitute(), but missing keys and invalid placeholders are kept verbatim."""
        merged: object = _merge_mapping_kws(mapping, kws)
        return _substitute(self, merged, False)

    def is_valid(self) -> bool:
        """Return True if the template holds no invalid placeholder."""
        text: str = self.template
        n: int = len(text)
        i: int = 0
        while i < n:
            if text[i] != "$":
                i = i + 1
                continue
            if i + 1 < n and text[i + 1] == "$":
                i = i + 2
                continue
            stop: int = _placeholder_end(text, i)
            if stop < 0:
                return False
            i = stop
        return True

    def get_identifiers(self) -> list[str]:
        """Identifiers referenced by the template, de-duplicated in first-use order."""
        text: str = self.template
        n: int = len(text)
        i: int = 0
        ids: list[str] = []
        while i < n:
            if text[i] != "$":
                i = i + 1
                continue
            if i + 1 < n and text[i + 1] == "$":
                i = i + 2
                continue
            stop: int = _placeholder_end(text, i)
            if stop < 0:
                i = i + 1
                continue
            name: str = _placeholder_name(text, i)
            if name != "" and name not in ids:
                ids.append(name)
            i = stop
        return ids


def _placeholder_name(text: str, i: int) -> str:
    """Return the identifier name when text[i] == "$" starts a valid placeholder, else ""."""
    n: int = len(text)
    j: int = i + 1
    if j < n and text[j] == "{":
        k: int = j + 1
        start: int = k
        if k < n and _is_id_start(text[k]):
            k = k + 1
            while k < n and _is_id_char(text[k]):
                k = k + 1
            if k < n and text[k] == "}":
                return text[start:k]
        return ""
    start = j
    if j < n and _is_id_start(text[j]):
        k = j + 1
        while k < n and _is_id_char(text[k]):
            k = k + 1
        return text[start:k]
    return ""


def _placeholder_end(text: str, i: int) -> int:
    """End offset of the valid placeholder at text[i] == "$"; -1 if invalid ($$ returns i+2)."""
    n: int = len(text)
    if i + 1 < n and text[i + 1] == "$":
        return i + 2
    j: int = i + 1
    if j < n and text[j] == "{":
        k: int = j + 1
        if k < n and _is_id_start(text[k]):
            k = k + 1
            while k < n and _is_id_char(text[k]):
                k = k + 1
            if k < n and text[k] == "}":
                return k + 1
        return -1
    if j < n and _is_id_start(text[j]):
        k = j + 1
        while k < n and _is_id_char(text[k]):
            k = k + 1
        return k
    return -1


def _substitute(tpl: Template, mapping: object, strict: bool) -> str:
    text: str = tpl.template
    n: int = len(text)
    # Character list plus a single join, avoiding the O(n^2) copying of out = out + c.
    parts: list[str] = []
    i: int = 0
    # Fetch the mapping items once instead of rebuilding them per placeholder.
    pairs: list[object] = []
    if mapping is not None:
        pairs = __pa_any_items(mapping)
    while i < n:
        c: str = text[i]
        if c != "$":
            parts.append(c)
            i = i + 1
            continue
        if i + 1 < n and text[i + 1] == "$":
            parts.append("$")
            i = i + 2
            continue
        name: str = _placeholder_name(text, i)
        if name == "":
            if strict:
                tpl._invalid_at(i + 1)
            parts.append("$")
            i = i + 1
            continue
        stop: int = _placeholder_end(text, i)
        value: object = None
        found: bool = False
        if mapping is not None:
            for p in pairs:
                if p[0] == name:
                    value = p[1]
                    found = True
                    break
        if found:
            parts.append(str(value))
            i = stop
            continue
        if strict:
            raise KeyError(name)
        parts.append(text[i:stop])
        i = stop
    return "".join(parts)


def capwords(s: str, sep: str = None) -> str:
    """Split on whitespace (or sep), capitalise every word and join with one space (or sep)."""
    words: list[str] = []
    joiner: str = " "
    if sep is None:
        words = s.split()
    else:
        words = s.split(sep)
        joiner = sep
    out: str = ""
    first: bool = True
    for w in words:
        if not first:
            out = out + joiner
        out = out + w.capitalize()
        first = False
    return out
