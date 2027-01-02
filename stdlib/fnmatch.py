"""Shell-style filename matching built on regular expressions.

`*` matches any run of characters (including `/`, unlike glob), `?` matches
one character, `[seq]` is a character class and `[!seq]` negates it. Match
results agree with CPython.

translate() returns a "(?s:...)" group with an end anchor and no start
anchor; the start anchor is prepended by fnmatch/filter at compile time,
because this re engine recognises only ^ and $ as anchors. Feeding
translate() output straight to re.match therefore matches a prefix only; use
fnmatch/fnmatchcase, which anchor both ends. The generated regex text differs
from CPython's, but the match outcomes are identical.
"""

import os
import re

# re.escape's ASCII escape set (CPython 3.7+ and this re.escape agree:
# 9-13, 32, 35 36 38 40-43 45 46 63 91-94 123-126). Calling re.escape per
# character would be one native call per literal character in translate(),
# so a 128-entry table replaces it; non-ASCII still falls back to re.escape
# (neither side escapes it, the fallback only keeps the behavior safe).
_SPECIAL: list[int] = [
    0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    1, 0, 0, 1, 1, 0, 1, 0, 1, 1, 1, 1, 0, 1, 1, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 0,
]


def _escape_char(c: str) -> str:
    """Escape a single character like re.escape(); ASCII uses the table path."""
    o: int = ord(c)
    if o < 128:
        if _SPECIAL[o] != 0:
            return "\\" + c
        return c
    return re.escape(c)


def translate(pat: str) -> str:
    """Translate a shell wildcard pattern into an equivalent regular expression.

    Output is buffered in a list and joined once; appending to a string per
    fragment would build O(n) intermediates for an n-character pattern.
    """
    parts: list[str] = []
    i: int = 0
    n: int = len(pat)
    while i < n:
        c: str = pat[i]
        i += 1
        if c == "*":
            parts.append(".*")
        elif c == "?":
            parts.append(".")
        elif c == "[":
            j: int = i
            if j < n and pat[j] == "!":
                j += 1
            if j < n and pat[j] == "]":
                j += 1
            while j < n and pat[j] != "]":
                j += 1
            if j >= n:
                parts.append("\\[")
            else:
                stuff: str = pat[i:j]
                i = j + 1
                if stuff[:1] == "!":
                    stuff = "^" + stuff[1:]
                elif stuff[:1] == "^":
                    stuff = "\\" + stuff
                # When the class body starts with ']' (e.g. '[]]' / '[!]]' /
                # '[]a]'), CPython keeps the ']' first in the class; this re
                # parser reads a leading empty class as matching nothing.
                # Escaping it to '\]' yields CPython's match set.
                if stuff[:1] == "]":
                    stuff = "\\" + stuff
                elif stuff[:2] == "^]":
                    stuff = "^\\" + stuff[1:]
                parts.append("[" + stuff + "]")
        else:
            parts.append(_escape_char(c))
    return "(?s:" + "".join(parts) + ")\\Z"


_COMPILED_CACHE: dict[str, re.Pattern] = {}


def _compile(pat: str):
    """Compile a pattern with '^' prepended as the start anchor.

    This re engine treats Pattern.match as a synonym for search (no start
    anchoring) and only ^ and $ act as anchors. The '^' is therefore added
    here rather than in translate(), and _fullmatch closes the end explicitly
    with m.end().
    """
    if pat in _COMPILED_CACHE:
        return _COMPILED_CACHE[pat]
    compiled = re.compile("^" + translate(pat))
    if len(_COMPILED_CACHE) < 256:
        _COMPILED_CACHE[pat] = compiled
    return compiled


def _fullmatch(p, name: str) -> bool:
    """Match the whole string: '^' anchors the start, so only the end is checked."""
    m = p.search(name)
    if m is None:
        return False
    return m.end() == len(name)


def _normcase(s: str) -> str:
    """os.path.normcase equivalent: lower-case and '\\' on Windows, identity elsewhere."""
    if os.name == "nt":
        return s.replace("/", "\\").lower()
    return s


def fnmatch(name: str, pat: str) -> bool:
    """Return True if the single filename matches the pattern."""
    return _fullmatch(_compile(_normcase(pat)), _normcase(name))


def fnmatchcase(name: str, pat: str) -> bool:
    """Case-sensitive match with no platform path normalisation."""
    return _fullmatch(_compile(pat), name)


def filter(names: list[str], pat: str) -> list[str]:
    """Return the subset of names that match pat."""
    out: list = []
    p = _compile(_normcase(pat))
    i: int = 0
    n: int = len(names)
    while i < n:
        if _fullmatch(p, _normcase(names[i])):
            out.append(names[i])
        i += 1
    return out
