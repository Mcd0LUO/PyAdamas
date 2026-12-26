"""Glob-style path expansion for this stdlib subset.

glob / iglob / escape support `*`, `?` and the character classes
`[abc]`/`[a-z]`/`[!abc]`; with recursive=True, `**` matches zero or more
directory levels. Results come back sorted as a list (iglob returns a list too,
there is no lazy iterator).

Limits: the hidden-file rule matches CPython (a pattern segment not starting
with `.` matches no dot-name, while include_hidden=True includes hidden
entries); no case folding is applied, Unicode is matched byte-wise, and there
are no root_dir/dir_fd parameters.
"""

import os
from os.path import exists, isdir, join


def _has_magic(pat: str) -> bool:
    i = 0
    n = len(pat)
    while i < n:
        c = pat[i]
        if c == "*" or c == "?" or c == "[":
            return True
        i += 1
    return False


def _in_class(c: str, pat: str, begin: int, end: int) -> bool:
    """Return True if c falls inside the class pat[begin:end] (end is the index of ])."""
    i = begin
    while i < end:
        if i + 2 < end and pat[i + 1] == "-":
            if pat[i] <= c and c <= pat[i + 2]:
                return True
            i += 3
        else:
            if pat[i] == c:
                return True
            i += 1
    return False


def _match(name: str, pat: str) -> bool:
    """Match a single path segment (equivalent to fnmatch.fnmatchcase).

    len(name) / len(pat) are hoisted out of the loop: recomputing them on every
    backtracking branch cost four length queries per character on a pattern that
    does not match.
    """
    ni = 0
    pi = 0
    star = -1
    mark = 0
    nn = len(name)
    pn = len(pat)
    while ni < nn:
        if pi < pn and (pat[pi] == name[ni] or pat[pi] == "?"):
            pi += 1
            ni += 1
        elif pi < pn and pat[pi] == "*":
            star = pi
            mark = ni
            pi += 1
        elif pi < pn and pat[pi] == "[":
            # Same rule as CPython fnmatch: only '!' negates and '^' is a literal;
            # a leading ']' ('[]]' / '[!]]') is a literal too, not the closing one.
            close = pi + 1
            if close < pn and pat[close] == "!":
                close += 1
            if close < pn and pat[close] == "]":
                close += 1
            while close < pn and pat[close] != "]":
                close += 1
            if close >= pn:
                # Unclosed '[': treat it as a literal character
                if name[ni] == "[":
                    pi += 1
                    ni += 1
                elif star >= 0:
                    pi = star + 1
                    mark += 1
                    ni = mark
                else:
                    return False
            else:
                negate = pat[pi + 1] == "!"
                start = pi + 1
                if negate:
                    start += 1
                hit = _in_class(name[ni], pat, start, close)
                if hit != negate:
                    ni += 1
                    pi = close + 1
                elif star >= 0:
                    pi = star + 1
                    mark += 1
                    ni = mark
                else:
                    return False
        elif star >= 0:
            pi = star + 1
            mark += 1
            ni = mark
        else:
            return False
    while pi < pn and pat[pi] == "*":
        pi += 1
    return pi == pn


def _is_sep(c: str) -> bool:
    return c == "/" or (os.name == "nt" and c == "\\")


def _split(pattern: str) -> list[str]:
    norm = pattern.replace("\\", "/") if os.name == "nt" else pattern
    raw = norm.split("/")
    parts: list[str] = []
    for p in raw:
        if len(p) > 0:
            parts.append(p)
    return parts


def _add_all(base: str, out: list[str], include_hidden: bool = False) -> None:
    """** recursion: every file and directory under base, deeper levels included.

    As in CPython, '**' neither matches nor descends into names starting with
    '.' unless the pattern segment itself starts with '.'.
    """
    if not isdir(base):
        return
    names = sorted(os.listdir(base))
    for name in names:
        if len(name) > 0 and name[0] == "." and not include_hidden:
            continue
        sub = join(base, name)
        out.append(sub)
        if isdir(sub):
            _add_all(sub, out, include_hidden)


def _collect(base: str, parts: list[str], idx: int, recursive: bool,
             out: list[str], include_hidden: bool = False) -> None:
    part = parts[idx]
    last = idx + 1 >= len(parts)
    if recursive and part == "**":
        if last:
            # CPython yields the directory prefix for '**' itself: no '.' at the
            # top level, and a trailing '/' is kept when there is a prefix (e.g.
            # 'a/**' contains 'a/').
            if base != ".":
                if base.endswith("/"):
                    out.append(base)
                else:
                    out.append(base + "/")
            _add_all(base, out, include_hidden)
            return
        _collect(base, parts, idx + 1, recursive, out, include_hidden)
        if not isdir(base):
            return
        names = sorted(os.listdir(base))
        for name in names:
            if len(name) > 0 and name[0] == "." and not include_hidden:
                continue
            sub = join(base, name)
            if isdir(sub):
                _collect(sub, parts, idx, recursive, out, include_hidden)
        return
    if _has_magic(part):
        if not isdir(base):
            return
        names = sorted(os.listdir(base))
        allow_hidden = include_hidden or (len(part) > 0 and part[0] == ".")
        for name in names:
            if len(name) > 0 and name[0] == "." and not allow_hidden:
                continue
            if _match(name, part):
                full = join(base, name)
                if last:
                    out.append(full)
                elif isdir(full):
                    _collect(full, parts, idx + 1, recursive, out,
                             include_hidden)
        return
    full = join(base, part)
    if last:
        if exists(full):
            out.append(full)
    elif isdir(full):
        _collect(full, parts, idx + 1, recursive, out, include_hidden)


def glob(pattern: str, recursive: bool = False,
         include_hidden: bool = False) -> list[str]:
    """Expand a wildcard pattern and return the matching paths as a sorted list."""
    if not pattern:
        return []
    # A trailing '/' (or '\' on Windows) means "directories only" in CPython, and
    # the trailing separator is preserved in the results.
    if len(pattern) > 1 and _is_sep(pattern[len(pattern) - 1]):
        sep = pattern[len(pattern) - 1]
        stripped = pattern[:-1]
        if len(stripped) > 0 and _is_sep(stripped[len(stripped) - 1]):
            if isdir(pattern):
                return [pattern]
            return []
        dirs: list[str] = []
        for p in glob(stripped, recursive, include_hidden):
            if isdir(p):
                if len(p) > 0 and _is_sep(p[len(p) - 1]):
                    dirs.append(p)
                else:
                    dirs.append(p + sep)
        return sorted(dirs)
    drive = ""
    rest = pattern
    if os.name == "nt" and len(pattern) >= 2 and pattern[1] == ":":
        drive = pattern[:2]
        rest = pattern[2:]
    absolute = len(rest) > 0 and _is_sep(rest[0])
    parts = _split(rest)
    if len(parts) == 0:
        if drive != "":
            return [drive + (rest[0] if absolute else "")]
        if absolute:
            return [rest[0]]
        return []
    if drive != "":
        base = (drive + rest[0]) if absolute else drive
    elif absolute:
        base = rest[0]
    else:
        base = "."
    out: list[str] = []
    _collect(base, parts, 0, recursive, out, include_hidden)
    result = sorted(out)
    if absolute or drive != "":
        return result
    cleaned: list[str] = []
    for p in result:
        if p.startswith("./") or (os.name == "nt" and p.startswith(".\\")):
            cleaned.append(p[2:])
        else:
            cleaned.append(p)
    return cleaned


def iglob(pattern: str, recursive: bool = False,
          include_hidden: bool = False) -> list[str]:
    """No lazy iterators exist here: same as glob, returning a list."""
    return glob(pattern, recursive, include_hidden)


def escape(pathname: str) -> str:
    """Escape * ? [ into character classes so they match literally.

    The output is buffered in a list and joined once (per-character
    `out = out + c` is quadratic).
    """
    out: list[str] = []
    i = 0
    n = len(pathname)
    while i < n:
        c = pathname[i]
        if c == "*" or c == "?" or c == "[":
            out.append("[" + c + "]")
        else:
            out.append(c)
        i += 1
    return "".join(out)
