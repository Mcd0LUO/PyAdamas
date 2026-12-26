"""Paragraph wrapping and indentation, matching CPython textwrap semantics.

Implements the public surface of CPython 3.14 textwrap: TextWrapper (with the
wrap/fill hooks _munge_whitespace, _split, _wrap_chunks, _handle_long_word and
_fix_sentence_endings) plus wrap, fill, shorten, dedent and indent. It accepts
the same parameters (width, initial_indent, subsequent_indent, expand_tabs,
tabsize, replace_whitespace, fix_sentence_endings, break_long_words,
drop_whitespace, break_on_hyphens, max_lines, placeholder) and raises the same
errors: width <= 0 raises ValueError("invalid width ..."), and a placeholder
that does not fit under max_lines raises ValueError("placeholder too large for
max width").

Known limits of the pyadamas representation:
- Word characters are ASCII only ([A-Za-z0-9_]); CPython's \\w is Unicode for
  str, so output is byte-identical for ASCII text but break points may differ
  for non-ASCII words and hyphens.
- max_lines = -1 means unlimited (an explicit sentinel standing in for
  CPython's None, kept for compatibility with existing call sites). All other
  max_lines values, including 0, keep CPython semantics.
- indent() recognizes only ASCII line breaks (\\n \\r \\r\\n \\v \\f
  \\x1c-\\x1e); U+0085/U+2028/U+2029 have no line-separator meaning in pa
  strings.
"""

# CPython's _whitespace (US-ASCII blanks, no Unicode spaces).
_WHITESPACE = " \t\n\x0b\x0c\r"


def _is_space(c: str) -> bool:
    return (c == " " or c == "\t" or c == "\n" or c == "\x0b"
            or c == "\x0c" or c == "\r")


def _is_letter(c: str) -> bool:
    """Return True for an ASCII letter or underscore.

    This is CPython wordsep_re's letter, the ASCII form of [^\\d\\W].
    """
    return (c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or c == "_"


def _is_word(c: str) -> bool:
    """Return True for an ASCII word character [A-Za-z0-9_]."""
    return _is_letter(c) or (c >= "0" and c <= "9")


def _is_wp(c: str) -> bool:
    """Return True for CPython wordsep_re's word_punct.

    That is word characters plus ! " ' & . , ?
    """
    if _is_word(c):
        return True
    return (c == "!" or c == '"' or c == "'" or c == "&" or c == "."
            or c == "," or c == "?")


def _emdash_at(text: str, i: int) -> bool:
    """Report whether a word-internal em-dash starts at text[i].

    An em-dash is two or more '-' followed by a word character.
    """
    n: int = len(text)
    if i >= n or text[i] != "-":
        return False
    j: int = i
    while j < n and text[j] == "-":
        j = j + 1
    if j - i < 2 or j >= n:
        return False
    return _is_word(text[j])


def _hyph_behind(text: str, j: int) -> bool:
    """Match the (?<=lt{2}-) | (?<=lt-lt-) lookbehind of the hyphen at j."""
    if j >= 2 and _is_letter(text[j - 2]) and _is_letter(text[j - 1]):
        return True
    if (j >= 3 and _is_letter(text[j - 3]) and text[j - 2] == "-"
            and _is_letter(text[j - 1])):
        return True
    return False


def _hyph_ahead(text: str, k: int) -> bool:
    """Report whether the text after a hyphen matches (?=lt -? lt).

    k points at the first character after the hyphen.
    """
    n: int = len(text)
    if k >= n or not _is_letter(text[k]):
        return False
    if k + 1 >= n:
        return False
    if _is_letter(text[k + 1]):
        return True
    if text[k + 1] == "-" and k + 2 < n and _is_letter(text[k + 2]):
        return True
    return False


def _split_hyph(text: str) -> list[str]:
    """Split for break_on_hyphens=True, as an equivalent CPython 3.14 scan.

    Each chunk is either a whitespace run or a word run; a hyphen break keeps
    the hyphen at the end of the preceding chunk, and an em-dash (two or more
    '-' between words) forms a chunk of its own.
    """
    # Hot path: _is_space runs once or twice per line and takes 12% of the
    # profile, so the comparisons are inlined to save the call and its chain of
    # string literal comparisons.
    chunks: list[str] = []
    n: int = len(text)
    i: int = 0
    while i < n:
        c: str = text[i]
        if (c == " " or c == "\t" or c == "\n" or c == "\x0b"
                or c == "\x0c" or c == "\r"):
            j: int = i + 1
            while j < n:
                d: str = text[j]
                if not (d == " " or d == "\t" or d == "\n" or d == "\x0b"
                        or d == "\x0c" or d == "\r"):
                    break
                j = j + 1
            chunks.append(text[i:j])
            i = j
            continue
        # Try the whitespace, em-dash and word branches in CPython's order.
        if c == "-" and i > 0 and _is_wp(text[i - 1]) and _emdash_at(text, i):
            j = i
            while j < n and text[j] == "-":
                j = j + 1
            chunks.append(text[i:j])
            i = j
            continue
        j = i + 1
        end: int = n
        while j < n:
            ch: str = text[j]
            if ch == "-" and _hyph_behind(text, j) and _hyph_ahead(text, j + 1):
                end = j + 1
                break
            if (ch == " " or ch == "\t" or ch == "\n" or ch == "\x0b"
                    or ch == "\x0c" or ch == "\r"):
                end = j
                break
            if ch == "-" and _is_wp(text[j - 1]) and _emdash_at(text, j):
                end = j
                break
            j = j + 1
        chunks.append(text[i:end])
        i = end
    return chunks


def _split_simple(text: str) -> list[str]:
    """Split for break_on_hyphens=False: whitespace runs and word runs only."""
    chunks: list[str] = []
    n: int = len(text)
    i: int = 0
    while i < n:
        j: int = i + 1
        first: str = text[i]
        if (first == " " or first == "\t" or first == "\n"
                or first == "\x0b" or first == "\x0c" or first == "\r"):
            while j < n:
                d: str = text[j]
                if not (d == " " or d == "\t" or d == "\n" or d == "\x0b"
                        or d == "\x0c" or d == "\r"):
                    break
                j = j + 1
        else:
            while j < n:
                d = text[j]
                if (d == " " or d == "\t" or d == "\n" or d == "\x0b"
                        or d == "\x0c" or d == "\r"):
                    break
                j = j + 1
        chunks.append(text[i:j])
        i = j
    return chunks


def _expand_tabs(text: str, tabsize: int) -> str:
    """ASCII version of str.expandtabs: pad each tab to the next tabsize stop.

    tabsize <= 0 drops tabs (as in CPython); \\n and \\r reset the column and
    every other character, \\v and \\f included, advances it by one.
    """
    # Building out = out + c per character allocates O(n) intermediate strings
    # (memmove/str_alloc take nearly 20% of the profile); a character list plus
    # one join cuts allocations to O(chunks).
    out: list[str] = []
    col: int = 0
    n: int = len(text)
    i: int = 0
    while i < n:
        c: str = text[i]
        if c == "\t":
            if tabsize > 0:
                k: int = tabsize - (col % tabsize)
                j: int = 0
                while j < k:
                    out.append(" ")
                    j = j + 1
                col = col + k
        elif c in ("\n", "\r"):
            out.append(c)
            col = 0
        else:
            out.append(c)
            col = col + 1
        i = i + 1
    return "".join(out)


def _replace_ws(text: str) -> str:
    """Replace \\t \\n \\v \\f \\r with single spaces.

    Same table as CPython's unicode_whitespace_trans.
    """
    # As in _expand_tabs: buffer in a list instead of concatenating per char.
    out: list[str] = []
    n: int = len(text)
    i: int = 0
    while i < n:
        c: str = text[i]
        if (c == "\t" or c == "\n" or c == "\x0b" or c == "\x0c"
                or c == "\r"):
            out.append(" ")
        else:
            out.append(c)
        i = i + 1
    return "".join(out)


def _total_len(items: list[str]) -> int:
    total: int = 0
    for s in items:
        total = total + len(s)
    return total


def _has_non_hyphen(s: str) -> bool:
    for c in s:
        if c != "-":
            return True
    return False


def _sentence_end(chunk: str) -> bool:
    """Equivalent of CPython sentence_end_re.

    Matches [a-z][.!?][\"']? anchored at the end of the chunk.
    """
    n: int = len(chunk)
    if n >= 1 and (chunk[n - 1] == '"' or chunk[n - 1] == "'"):
        n = n - 1
    if n < 2:
        return False
    c: str = chunk[n - 1]
    if c not in (".", "!", "?"):
        return False
    p: str = chunk[n - 2]
    return p >= "a" and p <= "z"


def _splitlines_keepends(text: str) -> list[str]:
    """ASCII subset of str.splitlines(True).

    The line breaks recognized are listed in the module notes.
    """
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


class TextWrapper:
    """Wrapping engine with CPython's TextWrapper parameters and semantics."""

    width: int
    initial_indent: str
    subsequent_indent: str
    expand_tabs: bool
    replace_whitespace: bool
    fix_sentence_endings: bool
    break_long_words: bool
    drop_whitespace: bool
    break_on_hyphens: bool
    tabsize: int
    max_lines: int
    placeholder: str

    def __init__(self, width: int = 70, initial_indent: str = "",
                 subsequent_indent: str = "", expand_tabs: bool = True,
                 replace_whitespace: bool = True,
                 fix_sentence_endings: bool = False,
                 break_long_words: bool = True, drop_whitespace: bool = True,
                 break_on_hyphens: bool = True, tabsize: int = 8,
                 max_lines: int = -1, placeholder: str = " [...]") -> None:
        self.width = width
        self.initial_indent = initial_indent
        self.subsequent_indent = subsequent_indent
        self.expand_tabs = expand_tabs
        self.replace_whitespace = replace_whitespace
        self.fix_sentence_endings = fix_sentence_endings
        self.break_long_words = break_long_words
        self.drop_whitespace = drop_whitespace
        self.break_on_hyphens = break_on_hyphens
        self.tabsize = tabsize
        self.max_lines = max_lines
        self.placeholder = placeholder

    def _munge_whitespace(self, text: str) -> str:
        """Expand tabs, then replace the remaining ASCII blanks with spaces."""
        if self.expand_tabs:
            text = _expand_tabs(text, self.tabsize)
        if self.replace_whitespace:
            text = _replace_ws(text)
        return text

    def _split(self, text: str) -> list[str]:
        if self.break_on_hyphens:
            return _split_hyph(text)
        return _split_simple(text)

    def _fix_sentence_endings(self, chunks: list[str]) -> None:
        i: int = 0
        while i < len(chunks) - 1:
            if chunks[i + 1] == " " and _sentence_end(chunks[i]):
                chunks[i + 1] = "  "
                i = i + 2
            else:
                i = i + 1

    def _handle_long_word(self, rev: list[str], cur_line: list[str],
                          cur_len: int, width: int) -> None:
        if width < 1:
            space_left: int = 1
        else:
            space_left = width - cur_len
        if self.break_long_words and space_left > 0:
            end: int = space_left
            chunk: str = rev[len(rev) - 1]
            if self.break_on_hyphens and len(chunk) > space_left:
                hyphen: int = chunk.rfind("-", 0, space_left)
                if hyphen > 0 and _has_non_hyphen(chunk[:hyphen]):
                    end = hyphen + 1
            cur_line.append(chunk[:end])
            rev[len(rev) - 1] = chunk[end:]
        elif len(cur_line) == 0:
            cur_line.append(rev.pop())

    def _wrap_chunks(self, chunks: list[str]) -> list[str]:
        lines: list[str] = []
        if self.width <= 0:
            raise ValueError("invalid width " + repr(self.width)
                             + " (must be > 0)")
        if self.max_lines != -1:
            if self.max_lines > 1:
                indent: str = self.subsequent_indent
            else:
                indent = self.initial_indent
            if len(indent) + len(self.placeholder.lstrip()) > self.width:
                raise ValueError("placeholder too large for max width")
        rev: list[str] = []
        i: int = len(chunks) - 1
        while i >= 0:
            rev.append(chunks[i])
            i = i - 1
        while len(rev) > 0:
            remaining: int = _total_len(rev)
            cur_line: list[str] = []
            cur_len: int = 0
            if len(lines) > 0:
                indent = self.subsequent_indent
            else:
                indent = self.initial_indent
            width: int = self.width - len(indent)
            if (self.drop_whitespace and rev[len(rev) - 1].strip() == ""
                    and len(lines) > 0):
                rev.pop()
            while len(rev) > 0:
                l: int = len(rev[len(rev) - 1])
                if cur_len + l <= width:
                    cur_line.append(rev.pop())
                    cur_len = cur_len + l
                else:
                    break
            if len(rev) > 0 and len(rev[len(rev) - 1]) > width:
                self._handle_long_word(rev, cur_line, cur_len, width)
                cur_len = _total_len(cur_line)
            if (self.drop_whitespace and len(cur_line) > 0
                    and cur_line[len(cur_line) - 1].strip() == ""):
                cur_len = cur_len - len(cur_line[len(cur_line) - 1])
                cur_line.pop()
            if len(cur_line) > 0:
                if (self.max_lines == -1
                        or len(lines) + 1 < self.max_lines
                        or ((len(rev) == 0
                             or (self.drop_whitespace and len(rev) == 1
                                 and rev[0].strip() == ""))
                            and cur_len <= width)):
                    lines.append(indent + "".join(cur_line))
                else:
                    placed: bool = False
                    while len(cur_line) > 0:
                        if (cur_line[len(cur_line) - 1].strip() != ""
                                and cur_len + len(self.placeholder) <= width):
                            cur_line.append(self.placeholder)
                            lines.append(indent + "".join(cur_line))
                            placed = True
                            break
                        cur_len = cur_len - len(cur_line[len(cur_line) - 1])
                        cur_line.pop()
                    if not placed:
                        if len(lines) > 0:
                            prev_line: str = lines[len(lines) - 1].rstrip()
                            if (len(prev_line) + len(self.placeholder)
                                    <= self.width):
                                lines[len(lines) - 1] = (prev_line
                                                         + self.placeholder)
                                placed = True
                        if not placed:
                            lines.append(indent + self.placeholder.lstrip())
                    break
            elif _total_len(rev) == remaining:
                # CPython 3.14 loops forever when the indent is wider than the
                # width and the text starts with whitespace (the tail of rev
                # turns into an empty chunk and never advances). Stop when no
                # progress is made and return the lines produced so far; see
                # the module notes.
                break
        return lines

    def _split_chunks(self, text: str) -> list[str]:
        return self._split(self._munge_whitespace(text))

    def wrap(self, text: str) -> list[str]:
        chunks: list[str] = self._split_chunks(text)
        if self.fix_sentence_endings:
            self._fix_sentence_endings(chunks)
        return self._wrap_chunks(chunks)

    def fill(self, text: str) -> str:
        return "\n".join(self.wrap(text))


def wrap(text: str, width: int = 70, initial_indent: str = "",
         subsequent_indent: str = "", expand_tabs: bool = True,
         replace_whitespace: bool = True, fix_sentence_endings: bool = False,
         break_long_words: bool = True, drop_whitespace: bool = True,
         break_on_hyphens: bool = True, tabsize: int = 8,
         max_lines: int = -1, placeholder: str = " [...]") -> list[str]:
    """Wrap text and return the list of lines.

    See TextWrapper for the parameters.
    """
    w = TextWrapper(width, initial_indent, subsequent_indent, expand_tabs,
                    replace_whitespace, fix_sentence_endings,
                    break_long_words, drop_whitespace, break_on_hyphens,
                    tabsize, max_lines, placeholder)
    return w.wrap(text)


def fill(text: str, width: int = 70, initial_indent: str = "",
         subsequent_indent: str = "", expand_tabs: bool = True,
         replace_whitespace: bool = True, fix_sentence_endings: bool = False,
         break_long_words: bool = True, drop_whitespace: bool = True,
         break_on_hyphens: bool = True, tabsize: int = 8,
         max_lines: int = -1, placeholder: str = " [...]") -> str:
    """Wrap text and join the lines with newlines.

    See TextWrapper for the parameters.
    """
    w = TextWrapper(width, initial_indent, subsequent_indent, expand_tabs,
                    replace_whitespace, fix_sentence_endings,
                    break_long_words, drop_whitespace, break_on_hyphens,
                    tabsize, max_lines, placeholder)
    return w.fill(text)


def shorten(text: str, width: int, placeholder: str = " [...]",
            initial_indent: str = "", subsequent_indent: str = "",
            expand_tabs: bool = True, replace_whitespace: bool = True,
            fix_sentence_endings: bool = False, break_long_words: bool = True,
            drop_whitespace: bool = True, break_on_hyphens: bool = True,
            tabsize: int = 8) -> str:
    """Collapse whitespace, fit the text into width, add the placeholder.

    Argument note: CPython makes these parameters keyword-only and rejects
    positional calls, but pa keeps placeholder in third position so the earlier
    pa convention shorten(text, width, "...") still works. Keyword calls behave
    exactly as in CPython.
    """
    w = TextWrapper(width, initial_indent, subsequent_indent, expand_tabs,
                    replace_whitespace, fix_sentence_endings,
                    break_long_words, drop_whitespace, break_on_hyphens,
                    tabsize, 1, placeholder)
    return w.fill(" ".join(text.strip().split()))


def dedent(text: str) -> str:
    """Remove the leading whitespace common to all non-blank lines.

    Whitespace-only lines become empty strings.
    """
    lines: list[str] = text.split("\n")
    non_blank: list[str] = []
    for line in lines:
        if len(line) > 0 and not line.isspace():
            non_blank.append(line)
    margin: int = 0
    if non_blank:
        l1: str = non_blank[0]
        l2: str = non_blank[0]
        for line in non_blank:
            if line < l1:
                l1 = line
            if line > l2:
                l2 = line
        i: int = 0
        while i < len(l1):
            c: str = l1[i]
            if c != l2[i] or (c not in (" ", "\t")):
                break
            margin = i + 1
            i = i + 1
    out: list[str] = []
    for line in lines:
        if line.isspace():
            out.append("")
        else:
            out.append(line[margin:])
    return "\n".join(out)


def indent(text: str, prefix: str, predicate: object = None) -> str:
    """Add prefix to the selected lines.

    By default every line that is not whitespace-only is prefixed; line endings
    are kept.
    """
    out: list[str] = []
    for line in _splitlines_keepends(text):
        if predicate is None:
            if not line.isspace():
                out.append(prefix)
        elif predicate(line):
            out.append(prefix)
        out.append(line)
    return "".join(out)
