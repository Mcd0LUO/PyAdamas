"""shlex —— 简单词法切分（posix 模式子集，纯 pyadamas 源码）。

实现 split(s, comments=False, posix=True) / quote(s) / join(parts)：
- split(s)：空白分隔；单引号内所有字符（含反斜杠）按字面；双引号内
  反斜杠只对双引号和反斜杠自身转义；引号外的反斜杠转义下一个字符；未闭合引号
  抛 ValueError("No closing quotation")；反斜杠结尾抛
  ValueError("No escaped character")。注释/分隔符 raw 字符串按普通字符
  处理（posix 模式注释符默认关闭）。
- quote(s)：CPython shlex.quote 的字节级规则（安全字符集
  [A-Za-z0-9_@%+=:,./-] 不引用；其余用单引号包住，内部单引号写成
  '"'"'）。
- join(parts)：" ".join(quote(p) for p in parts)；round-trip 满足
  split(join(parts)) == parts。

只支持 str 输入，没有 shlex 类 / punctuation_chars；posix=False 保留引号
与反斜杠字面（与 CPython 同），comments=True 识别行内 # 注释。
"""


def _is_safe(c: str) -> bool:
    if c >= "a" and c <= "z":
        return True
    if c >= "A" and c <= "Z":
        return True
    if c >= "0" and c <= "9":
        return True
    return (c == "_" or c == "@" or c == "%" or c == "+" or c == "=" or
            c == ":" or c == "," or c == "." or c == "/" or c == "-")


def quote(s: str) -> str:
    """按 CPython shlex.quote 的规则给单个词加 shell 引号。

    缓冲用 list[str] + join：原先逐字符 `out = out + s[i]` 是 O(n) 次分配
    的二次曲线（n=100k 时约 0.19s）。
    """
    if s == "":
        return "''"
    n: int = len(s)
    safe: bool = True
    i: int = 0
    while i < n:
        if not _is_safe(s[i]):
            safe = False
            break
        i += 1
    if safe:
        return s
    parts: list[str] = ["'"]
    i = 0
    while i < n:
        c: str = s[i]
        if c == "'":
            # CPython 的写法是 '"'"，即 单引号-双引号-单引号-双引号-单引号。
            parts.append("'" + chr(34) + "'" + chr(34) + "'")
        else:
            parts.append(c)
        i += 1
    parts.append("'")
    return "".join(parts)


def join(parts: list[str]) -> str:
    """把词列表拼成可用 split 还原的 shell 命令行字符串。

    缓冲用 list[str] + join（逐次 `out = out + ...` 是二次曲线）。
    """
    out: list[str] = []
    i: int = 0
    n: int = len(parts)
    while i < n:
        if i > 0:
            out.append(" ")
        out.append(quote(parts[i]))
        i += 1
    return "".join(out)


def split(s: str, comments: bool = False, posix: bool = True) -> list[str]:
    """按 posix shell 词法切分字符串，返回词列表。

    comments=True 时引号外的 '#'（含词中）起到行尾注释；posix=False 保留
    引号与反斜杠字面（此时不展开引号/转义，只按空白分词）。
    """
    words: list[str] = []
    buf: list[str] = []
    started: bool = False
    i: int = 0
    n: int = len(s)
    while i < n:
        c = s[i]
        if c == " " or c == "\t" or c == "\n" or c == "\r":
            if started:
                words.append("".join(buf))
                buf = []
                started = False
            i += 1
            continue
        if comments and c == "#":
            if started:
                words.append("".join(buf))
                buf = []
                started = False
            i += 1
            while i < n and s[i] != "\n":
                i += 1
            continue
        if c == "'" or c == '"':
            q = c
            started = True
            if not posix:
                buf.append(q)
            i += 1
            closed: bool = False
            while i < n:
                ch = s[i]
                if ch == q:
                    closed = True
                    if not posix:
                        buf.append(q)
                    i += 1
                    break
                if posix and q == '"' and ch == "\\":
                    if i + 1 < n and (s[i + 1] == '"' or s[i + 1] == "\\"):
                        buf.append(s[i + 1])
                        i += 2
                        continue
                    buf.append("\\")
                    i += 1
                    continue
                buf.append(ch)
                i += 1
            if not closed:
                raise ValueError("No closing quotation")
            continue
        if c == "\\" and posix:
            started = True
            if i + 1 >= n:
                raise ValueError("No escaped character")
            buf.append(s[i + 1])
            i += 2
            continue
        buf.append(c)
        started = True
        i += 1
    if started:
        words.append("".join(buf))
    return words
