"""Shell-like lexical splitting (posix subset).

Implements split(s, comments=False, posix=True) / quote(s) / join(parts):
- split(s): whitespace separates words; inside single quotes every character
  (including the backslash) is literal; inside double quotes a backslash only
  escapes a double quote or another backslash; outside quotes a backslash escapes
  the next character. An unterminated quote raises
  ValueError("No closing quotation") and a trailing backslash raises
  ValueError("No escaped character"). Comment and separator raw strings are
  treated as ordinary characters (the posix comment character is off by default).
- quote(s): CPython shlex.quote's byte-level rule (the safe set
  [A-Za-z0-9_@%+=:,./-] is returned unquoted; anything else is wrapped in single
  quotes with an embedded single quote written as '"'"').
- join(parts): " ".join(quote(p) for p in parts), so split(join(parts)) == parts
  round-trips.

Only str input is supported, and there is no shlex class / punctuation_chars.
posix=False keeps quotes and backslashes literally (as in CPython) and
comments=True recognizes an inline # comment.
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
    """Quote a single word for the shell using CPython shlex.quote's rules.

    Output accumulates in a list[str] joined once; appending character by
    character was a quadratic curve with a fresh allocation per byte.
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
            # Same bytes as CPython's '"'"' idiom: close the quote, emit an
            # escaped quote, reopen.
            parts.append("'" + chr(34) + "'" + chr(34) + "'")
        else:
            parts.append(c)
        i += 1
    parts.append("'")
    return "".join(parts)


def join(parts: list[str]) -> str:
    """Join words into a shell command line that split() can restore.

    Output accumulates in a list[str] joined once (repeated string concatenation
    is quadratic).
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
    """Split a string with posix shell lexical rules and return the word list.

    With comments=True an unquoted '#' (including mid-word) starts a comment that
    runs to the end of the line; with posix=False quotes and backslashes are kept
    literally (no expansion or escaping, only whitespace splitting).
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
