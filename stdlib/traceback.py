"""Exception traceback formatting.

sys.exc_info() provides the current exception context and __pa_tb_frames(tb)
materialises the frame chain as list[(file, line, func)] from outermost to
innermost; source lines are read from the file at runtime and cached at module
level.

Provides extract_tb / format_list / format_tb / format_exception (both the 3.14
single-argument style and the older (etype, value, tb) form) /
format_exception_only / print_tb / print_exception / print_exc / print_list /
clear_frames. limit matches CPython: None means no frame limit, a negative value
keeps the last -limit frames and 0 emits no frames.

Documented boundaries:
- Output is byte-identical to CPython with PYTHONNODEBUGRANGES=1 (-X
  no_debug_ranges). 3.13+ adds ~~~^^^ anchors under the calling line by
  default, but this debug table carries line numbers without column ranges, so
  anchors are not reproduced (an explicit raise line has none by itself).
- Frame function names are <module>, a bare function name or a bare method name
  (filled in when the codegen gate is on); internal wrapper frames for
  construction and bound methods stay out of the chain.
- With the gate off, frame capture is disabled: exc_info still returns (class
  value, exception value, tb), but the chain is empty, so format_exc has only a
  head and a tail. Importing traceback in an entry module enables the gate; that
  is compiler/runtime behavior and not controlled by this file.
- format_exc / format_exception only format the current exception; recursive
  formatting of the __cause__/__context__ chain is absent (an exception value
  carries cause, but the frame chain exists only once).
- print_* writes to sys.stderr by default; file= accepts sys.stdout/sys.stderr
  and class instances that have .write() (e.g. io.StringIO), while a raw file
  object passed explicitly is outside dynamic method dispatch.
- extract_tb returns (file, line, func, src) tuples (CPython returns
  FrameSummary objects and there is no runtime attribute surface here), and
  format_list accepts only those tuples.
- The new-style format_exception(instance) without an active exception context
  (an instance built outside except) derives the type name from the builtin
  exception isinstance chain; a custom exception instance outside except cannot
  expose its class name because runtime exception values hide __class__.
- extract_stack / print_stack / format_stack / TracebackException need
  call-stack introspection and are not implemented.
"""
import sys

_src_cache: dict[str, list[str]] = {}


def _source_line(filename: str, lineno: int) -> str:
    """Return line lineno of the source file, stripped; "" when unreadable (like CPython)."""
    if filename not in _src_cache:
        try:
            f = open(filename, "r")
            _src_cache[filename] = f.readlines()
            f.close()
        except OSError:
            _src_cache[filename] = []
    lines: list[str] = _src_cache[filename]
    if lineno < 1 or lineno > len(lines):
        return ""
    return lines[lineno - 1].strip()


def _class_name_from_token(t: Any) -> str:
    s = str(t)
    if s.startswith("<class '") and s.endswith("'>"):
        inner = s[8:len(s) - 2]
        dot = inner.rfind(".")
        if dot >= 0:
            return inner[dot + 1:]
        return inner
    return s


def _builtin_exc_name(v: Any) -> str:
    if isinstance(v, FileNotFoundError):
        return "FileNotFoundError"
    if isinstance(v, PermissionError):
        return "PermissionError"
    if isinstance(v, IsADirectoryError):
        return "IsADirectoryError"
    if isinstance(v, ZeroDivisionError):
        return "ZeroDivisionError"
    if isinstance(v, OverflowError):
        return "OverflowError"
    if isinstance(v, UnicodeDecodeError):
        return "UnicodeDecodeError"
    if isinstance(v, UnicodeEncodeError):
        return "UnicodeEncodeError"
    if isinstance(v, ValueError):
        return "ValueError"
    if isinstance(v, TypeError):
        return "TypeError"
    if isinstance(v, KeyError):
        return "KeyError"
    if isinstance(v, IndexError):
        return "IndexError"
    if isinstance(v, LookupError):
        return "LookupError"
    if isinstance(v, RuntimeError):
        return "RuntimeError"
    if isinstance(v, RecursionError):
        return "RecursionError"
    if isinstance(v, NotImplementedError):
        return "NotImplementedError"
    if isinstance(v, AttributeError):
        return "AttributeError"
    if isinstance(v, NameError):
        return "NameError"
    if isinstance(v, AssertionError):
        return "AssertionError"
    if isinstance(v, OSError):
        return "OSError"
    if isinstance(v, ImportError):
        return "ImportError"
    if isinstance(v, MemoryError):
        return "MemoryError"
    if isinstance(v, StopIteration):
        return "StopIteration"
    if isinstance(v, ArithmeticError):
        return "ArithmeticError"
    if isinstance(v, SyntaxError):
        return "SyntaxError"
    if isinstance(v, EOFError):
        return "EOFError"
    if isinstance(v, SystemExit):
        return "SystemExit"
    if isinstance(v, KeyboardInterrupt):
        return "KeyboardInterrupt"
    if isinstance(v, GeneratorExit):
        return "GeneratorExit"
    if isinstance(v, BaseException):
        return "Exception"
    return "Exception"


def _exc_name_of_instance(v: Any) -> str:
    if v is None:
        return "NoneType"
    t0, v0, tb0 = sys.exc_info()
    if v0 is not None and v0 is v and t0 is not None:
        return _class_name_from_token(t0)
    return _builtin_exc_name(v)


def _raw_frames(tb: Any) -> list[tuple[str, int, str, str]]:
    out: list[tuple[str, int, str, str]] = []
    for fr in __pa_tb_frames(tb):
        file: str = fr[0]
        line: int = fr[1]
        func: str = fr[2]
        out.append((file, line, func, _source_line(file, line)))
    return out


_NO_LIMIT = -2147483648


def _apply_limit(frames: list[tuple[str, int, str, str]],
                 limit: unknown) -> list[tuple[str, int, str, str]]:
    if limit is None:
        return frames
    if not isinstance(limit, int):
        limit = int(limit)
    if limit == _NO_LIMIT:
        return frames
    out: list[tuple[str, int, str, str]] = []
    n = len(frames)
    if limit >= 0:
        i = 0
        while i < n and i < limit:
            out.append(frames[i])
            i = i + 1
        return out
    start = n + limit
    if start < 0:
        start = 0
    i = start
    while i < n:
        out.append(frames[i])
        i = i + 1
    return out


def extract_tb(tb: unknown, limit: unknown = _NO_LIMIT) -> list[tuple[str, int, str, str]]:
    """Materialise the frame chain as (file, line, func, source line) tuples, outer to inner; limit=None keeps all frames."""
    return _apply_limit(_raw_frames(tb), limit)


def _format_frame(file: str, line: int, func: str, src: str) -> str:
    out = '  File "' + file + '", line ' + str(line) + ", in " + func + "\n"
    if src != "":
        out = out + "    " + src + "\n"
    return out


def format_list(extracted_list: list) -> list[str]:
    """Format the tuple list produced by extract_tb into one string per frame."""
    out: list[str] = []
    for item in extracted_list:
        file: str = item[0]
        line: int = item[1]
        func: str = item[2]
        src: str = item[3]
        out.append(_format_frame(file, line, func, src))
    return out


def format_tb(tb: Any, limit: unknown = _NO_LIMIT) -> list[str]:
    """Format a traceback object into a list of per-frame strings."""
    return format_list(extract_tb(tb, limit))


def format_exception_only(exc: Any, value: Any = None,
                          show_group: bool = False) -> list[str]:
    """Format only the exception line (Name: msg); accepts the 3.14 single argument and the old (etype, value) form."""
    if value is None:
        v = exc
        if v is None:
            return ["NoneType: None\n"]
        name = _exc_name_of_instance(v)
    else:
        v = value
        if exc is None:
            name = _exc_name_of_instance(v)
        else:
            name = _class_name_from_token(exc)
    if v is None:
        return ["NoneType: None\n"]
    msg = str(v)
    if msg != "":
        return [name + ": " + msg + "\n"]
    return [name + "\n"]


def _format_exception_impl(name: str, v: Any, tb: Any, limit: unknown) -> list[str]:
    out: list[str] = []
    frames = _apply_limit(_raw_frames(tb), limit)
    if len(frames) > 0:
        out.append("Traceback (most recent call last):\n")
        for fr in frames:
            out.append(_format_frame(fr[0], fr[1], fr[2], fr[3]))
    msg = str(v)
    if msg != "":
        out.append(name + ": " + msg + "\n")
    else:
        out.append(name + "\n")
    return out


def format_exception(exc: Any, value: Any = None, tb: Any = None,
                     limit: unknown = _NO_LIMIT, chain: bool = True) -> list[str]:
    """Format an exception and its traceback as a list of lines; accepts the 3.14 single argument and the old (etype, value, tb) form."""
    if value is None:
        v = exc
        if v is None:
            return ["NoneType: None\n"]
        name = _exc_name_of_instance(v)
        use_tb = tb
        if use_tb is None:
            t0, v0, tb0 = sys.exc_info()
            if v0 is not None and v0 is v:
                use_tb = tb0
        return _format_exception_impl(name, v, use_tb, limit)
    if exc is None:
        name = _exc_name_of_instance(value)
    else:
        name = _class_name_from_token(exc)
    return _format_exception_impl(name, value, tb, limit)


def format_exc(limit: unknown = _NO_LIMIT, chain: bool = True) -> str:
    """Text of the current exception's full traceback, trailing newline included.

    Outside an except block this is "NoneType: None" plus a newline, as in CPython.
    """
    t, v, tb = sys.exc_info()
    if t is None:
        return "NoneType: None\n"
    out = ""
    frames = _apply_limit(_raw_frames(tb), limit)
    if len(frames) > 0:
        out = "Traceback (most recent call last):\n"
    for fr in frames:
        out = out + _format_frame(fr[0], fr[1], fr[2], fr[3])
    name = _class_name_from_token(t)
    msg = str(v)
    if msg != "":
        out = out + name + ": " + msg + "\n"
    else:
        out = out + name + "\n"
    return out


def _write_out(file: Any, text: str) -> None:
    if file is None or file is sys.stderr:
        sys.stderr.write(text)
    elif file is sys.stdout:
        sys.stdout.write(text)
    else:
        file.write(text)


def print_tb(tb: Any, limit: unknown = _NO_LIMIT, file: Any = None) -> None:
    text = "".join(format_tb(tb, limit))
    _write_out(file, text)


def print_list(extracted_list: list, file: Any = None) -> None:
    text = "".join(format_list(extracted_list))
    _write_out(file, text)


def print_exception(exc: Any, value: Any = None, tb: Any = None,
                    limit: unknown = _NO_LIMIT, file: Any = None,
                    chain: bool = True) -> None:
    text = "".join(format_exception(exc, value, tb, limit, chain))
    _write_out(file, text)


def print_exc(limit: unknown = _NO_LIMIT, file: Any = None, chain: bool = True) -> None:
    """Write the current exception's traceback to sys.stderr (CPython print_exc semantics)."""
    _write_out(file, format_exc(limit, chain))


def clear_frames(tb: Any) -> None:
    """Placeholder: frame chains are materialised by the runtime, so there are no frame locals to clear."""
    pass
