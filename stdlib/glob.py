"""glob 模块的 pyadamas 子集（纯 pyadamas 源码，随编译器分发）。

覆盖 glob / iglob / escape：支持 `*`、`?`、字符类 `[abc]`/`[a-z]`/`[!abc]`，
`glob(..., recursive=True)` 时 `**` 递归匹配 0 层或多层目录。结果是排序后的
list（iglob 也返回 list，没有惰性迭代器）。

语义边界：隐藏文件规则与 CPython 一致（通配符不以 . 开头时不匹配 . 开头
的名字；include_hidden=True 时纳入隐藏项）；不做大小写折叠；Unicode 按
字节匹配；没有 root_dir/dir_fd 参数。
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
    """c 是否落在 pat[begin:end] 描述的字符类里（end 是 ] 的下标）。"""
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
    """单段通配匹配（等价于 fnmatch.fnmatchcase）。

    len(name) / len(pat) 在循环外取一次：原先每轮回溯分支都重新调 len，
    一个不匹配的模式会在每个字符上做 4 次长度查询。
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
            # 与 CPython fnmatch 同口径：只有 '!' 是取反，'^' 是字面字符；
            # 类首的 ']'（'[]]' / '[!]]'）是字面字符，不是闭合符。
            close = pi + 1
            if close < pn and pat[close] == "!":
                close += 1
            if close < pn and pat[close] == "]":
                close += 1
            while close < pn and pat[close] != "]":
                close += 1
            if close >= pn:
                # 未闭合的 [：退化成字面字符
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
    """** 递归：base 下所有文件与目录（含更深层，跳过隐藏项）。

    与 CPython 一致：'**' 默认不匹配也不进入以 '.' 开头的名字（显式
    以 '.' 开头的模式段才会匹配隐藏项）。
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
            # CPython 对 '**' 自身产出「目录前缀」：顶层不产出 '.'，
            # 有目录前缀时保留尾随 '/'（如 'a/**' 含 'a/'）。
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
    """展开通配模式，返回排序后的路径 list。"""
    if not pattern:
        return []
    # 尾随 '/'（或 Windows 下 '\'）在 CPython 里表示「只匹配目录」，结果保留尾随分隔符。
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
    """pyadamas 里没有惰性迭代器：与 glob 相同，返回 list。"""
    return glob(pattern, recursive, include_hidden)


def escape(pathname: str) -> str:
    """把 * ? [ 转义成字符类，让它们按字面匹配。

    缓冲用 list[str] + join（逐字符 `out = out + c` 是二次曲线）。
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
