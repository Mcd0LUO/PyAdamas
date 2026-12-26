"""Logging: levels, loggers, handlers, formatters and basicConfig.

Covers the level constants with getLevelName (int/str both ways) / addLevelName /
getLevelNamesMapping, Logger (level inheritance, propagate, handlers, setLevel
accepting a level name, isEnabledFor, add/removeHandler, hasHandlers, getChild,
traceback appended on exception), Handler/StreamHandler/FileHandler/NullHandler,
Formatter (the common fields %(levelname)s / %(levelno)d / %(name)s /
%(message)s / %(asctime)s / %(filename)s / %(pathname)s / %(module)s /
%(funcName)s / %(lineno)d / %(process)d / %(thread)d / %(threadName)s, with
width/precision and %% escapes) and basicConfig(level=, filename=, filemode=,
format=, datefmt=, stream=, handlers=, force=).

Semantic boundaries (differences from CPython):
- Formatter takes (levelname, name, message[, levelno]) instead of a LogRecord;
  filename/pathname/module/funcName/lineno have no stack frame information and
  render as an empty string / 0; asctime uses time.localtime + time.strftime and
  its default format includes milliseconds.
- No Filter / LoggerAdapter / raiseExceptions; only the current exception is
  chained.
- With no handler installed the pyadamas fallback applies: the default formatter
  (LEVEL:name:message, replaceable with basicConfig(format=...)) writes to
  sys.stderr (CPython's lastResort writes the message only; this behavior is kept
  to stay compatible with existing tests).
- StreamHandler accepts an omitted stream (sys.stderr), sys.stdout/sys.stderr, or
  a class instance with .write() (such as io.StringIO); a bare file object passed
  explicitly is outside dynamic method dispatch.
- basicConfig keeps CPython's "install only when root has no handler" gate but
  does not install a stderr StreamHandler itself (the fallback path handles that),
  so a second call with filename= still installs a FileHandler.
- FileHandler defaults to "a" (append, as in CPython) and supports encoding= and
  delay=True.
"""

import sys
import time
import traceback

CRITICAL = 50
FATAL = 50
ERROR = 40
WARNING = 30
WARN = 30
INFO = 20
DEBUG = 10
NOTSET = 0

BASIC_FORMAT = "%(levelname)s:%(name)s:%(message)s"

_levelToName: dict[int, str] = {
    CRITICAL: "CRITICAL",
    ERROR: "ERROR",
    WARNING: "WARNING",
    INFO: "INFO",
    DEBUG: "DEBUG",
    NOTSET: "NOTSET",
}
_nameToLevel: dict[str, int] = {
    "CRITICAL": CRITICAL,
    "FATAL": FATAL,
    "ERROR": ERROR,
    "WARN": WARN,
    "WARNING": WARNING,
    "INFO": INFO,
    "DEBUG": DEBUG,
    "NOTSET": NOTSET,
}

_disable_level: int = 0
_root_level: int = WARNING


def addLevelName(level: int, levelName: str) -> None:
    old = _levelToName.get(level)
    if old is not None and old in _nameToLevel:
        if _nameToLevel[old] == level:
            _nameToLevel.pop(old, None)
    _levelToName[level] = levelName
    _nameToLevel[levelName] = level


def getLevelName(level: Any) -> Any:
    if isinstance(level, str):
        if level in _nameToLevel:
            return _nameToLevel[level]
        return "Level " + level
    if level in _levelToName:
        return _levelToName[level]
    return "Level " + str(level)


def getLevelNamesMapping() -> dict[str, int]:
    out: dict[str, int] = {}
    for k in _nameToLevel:
        out[k] = _nameToLevel[k]
    return out


def _checkLevel(level: Any) -> int:
    if isinstance(level, str):
        if level in _nameToLevel:
            return _nameToLevel[level]
        raise ValueError("Unknown level: '" + level + "'")
    return level


def _format_log_message(msg: str, args: Any) -> str:
    """printf-style formatting of log arguments (avoids the runtime % path, which cannot take unknown numeric arguments)."""
    nargs = len(args)
    mapping: Any = None
    if nargs == 1:
        if isinstance(args[0], dict):
            mapping = args[0]
    out = ""
    i = 0
    n = len(msg)
    ai = 0
    while i < n:
        ch = msg[i]
        if ch != "%":
            out = out + ch
            i = i + 1
            continue
        if i + 1 < n and msg[i + 1] == "%":
            out = out + "%"
            i = i + 2
            continue
        j = i + 1
        key = ""
        if j < n and msg[j] == "(":
            close = msg.find(")", j + 1)
            if close < 0:
                out = out + ch
                i = i + 1
                continue
            key = msg[j + 1:close]
            j = close + 1
        fstart = j
        while j < n:
            c2 = msg[j]
            if c2 in "-+ #0":
                j = j + 1
            else:
                break
        flags = msg[fstart:j]
        wstart = j
        while j < n and msg[j].isdigit():
            j = j + 1
        width = msg[wstart:j]
        prec = ""
        if j < n and msg[j] == ".":
            pstart = j
            j = j + 1
            while j < n and msg[j].isdigit():
                j = j + 1
            prec = msg[pstart:j]
        while j < n:
            c3 = msg[j]
            if c3 == "h" or c3 == "l" or c3 == "L":
                j = j + 1
            else:
                break
        if j >= n:
            out = out + msg[i:]
            break
        conv = msg[j]
        if mapping is not None and key != "":
            val = mapping[key]
        else:
            if ai >= nargs:
                raise TypeError("not enough arguments for format string")
            val = args[ai]
            ai = ai + 1
        spec = flags + width + prec
        if conv == "s":
            out = out + format(str(val), spec + "s")
        elif conv == "r":
            out = out + format(repr(val), spec + "s")
        elif conv == "c":
            if isinstance(val, str):
                out = out + format(str(val), spec + "s")
            else:
                out = out + format(chr(int(val)), spec + "s")
        elif conv == "d" or conv == "i" or conv == "u":
            out = out + format(int(val), spec + "d")
        elif conv == "x" or conv == "X" or conv == "o":
            out = out + format(int(val), spec + conv)
        elif conv == "f" or conv == "F" or conv == "e" or conv == "E" or conv == "g" or conv == "G":
            out = out + format(float(val), spec + conv)
        else:
            out = out + format(str(val), spec + "s")
        i = j + 1
    return out


class Formatter:
    """Log formatter; the supported fields are listed in the module documentation."""

    fmt: str
    datefmt: str

    def __init__(self, fmt: str = BASIC_FORMAT, datefmt: str = "") -> None:
        self.fmt = fmt
        self.datefmt = datefmt

    def usesTime(self) -> bool:
        return "%(asctime)" in self.fmt

    def _format_time(self) -> str:
        now = time.time()
        sec = int(now)
        fmt = self.datefmt
        if fmt == "":
            base = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(sec)))
            msec = int((now - float(sec)) * 1000.0)
            if msec < 10:
                return base + ",00" + str(msec)
            if msec < 100:
                return base + ",0" + str(msec)
            return base + "," + str(msec)
        return time.strftime(fmt, time.localtime(float(sec)))

    def format(self, levelname: str, name: str, message: str,
               levelno: int = -1) -> str:
        if levelno < 0:
            if levelname in _nameToLevel:
                levelno = _nameToLevel[levelname]
            else:
                levelno = 0
        asctime = ""
        if self.usesTime():
            asctime = self._format_time()
        fmt = self.fmt
        out = ""
        i = 0
        n = len(fmt)
        while i < n:
            ch = fmt[i]
            if ch != "%":
                out = out + ch
                i = i + 1
                continue
            if i + 1 < n and fmt[i + 1] == "%":
                out = out + "%"
                i = i + 2
                continue
            if i + 1 < n and fmt[i + 1] == "(":
                close = fmt.find(")", i + 2)
                if close < 0:
                    out = out + fmt[i:]
                    break
                key = fmt[i + 2:close]
                j = close + 1
                while j < n:
                    c2 = fmt[j]
                    if c2 in "diouxXeEfFgGcrsa":
                        break
                    j = j + 1
                if j >= n:
                    out = out + fmt[i:]
                    break
                conv = fmt[j]
                spec = fmt[close + 1:j + 1]
                if key == "levelname":
                    sv = levelname
                    if conv == "r":
                        sv = repr(sv)
                    out = out + format(sv, spec[0:len(spec) - 1] + "s")
                elif key == "name":
                    sv = name
                    if conv == "r":
                        sv = repr(sv)
                    out = out + format(sv, spec[0:len(spec) - 1] + "s")
                elif key == "message":
                    sv = message
                    if conv == "r":
                        sv = repr(sv)
                    out = out + format(sv, spec[0:len(spec) - 1] + "s")
                elif key == "asctime":
                    sv = asctime
                    if conv == "r":
                        sv = repr(sv)
                    out = out + format(sv, spec[0:len(spec) - 1] + "s")
                elif key == "levelno":
                    out = out + format(levelno, spec)
                elif key == "lineno":
                    out = out + format(0, spec)
                elif key == "process":
                    out = out + format(0, spec)
                elif key == "thread":
                    out = out + format(0, spec)
                elif key == "msecs":
                    out = out + format(0, spec)
                elif key == "relativeCreated":
                    out = out + format(0, spec)
                elif key == "created":
                    out = out + format(0.0, spec)
                elif key == "filename" or key == "pathname" or key == "module" or key == "funcName":
                    sv = ""
                    if conv == "r":
                        sv = "''"
                    out = out + format(sv, spec[0:len(spec) - 1] + "s")
                elif key == "threadName":
                    sv2 = "MainThread"
                    if conv == "r":
                        sv2 = "'MainThread'"
                    out = out + format(sv2, spec[0:len(spec) - 1] + "s")
                elif key == "taskName":
                    sv3 = "MainThread"
                    if conv == "r":
                        sv3 = "'MainThread'"
                    out = out + format(sv3, spec[0:len(spec) - 1] + "s")
                i = j + 1
                continue
            out = out + ch
            i = i + 1
        return out


class Handler:
    """Handler base class: stores the level and formatter; emit is implemented by subclasses."""

    level: int
    formatter: Formatter

    def __init__(self) -> None:
        self.level = NOTSET
        self.formatter = Formatter()

    def setLevel(self, level: Any) -> None:
        self.level = _checkLevel(level)

    def getLevel(self) -> int:
        return self.level

    def setFormatter(self, fmt: Formatter) -> None:
        self.formatter = fmt

    def format(self, levelname: str, name: str, message: str,
               levelno: int = -1) -> str:
        return self.formatter.format(levelname, name, message, levelno)

    def emit(self, levelname: str, name: str, message: str) -> None:
        pass

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


class StreamHandler(Handler):
    """Write to a stream: sys.stderr by default, or sys.stdout / a class instance with write."""

    stream: object

    def __init__(self, stream: Any = None) -> None:
        self.level = NOTSET
        self.formatter = Formatter()
        self.stream = stream

    def emit(self, levelname: str, name: str, message: str) -> None:
        s = self.format(levelname, name, message)
        o = self.stream
        if o is None or o is sys.stderr:
            sys.stderr.write(s + "\n")
        elif o is sys.stdout:
            sys.stdout.write(s + "\n")
        else:
            o.write(s + "\n")

    def flush(self) -> None:
        o = self.stream
        if o is None or o is sys.stderr:
            sys.stderr.flush()
        elif o is sys.stdout:
            sys.stdout.flush()
        else:
            o.flush()


def _file_write(f: file, s: str) -> None:
    f.write(s)


def _file_flush(f: file) -> None:
    f.flush()


class FileHandler(Handler):
    """Write to a file; append mode ("a") by default, with encoding and delay support."""

    f: Any
    _filename: str
    _mode: str
    _encoding: str
    _delay: bool
    _closed: bool

    def __init__(self, filename: str, mode: str = "a",
                 encoding: Any = None, delay: bool = False) -> None:
        self.level = NOTSET
        self.formatter = Formatter()
        self._filename = filename
        self._mode = mode
        if encoding is None:
            self._encoding = ""
        else:
            self._encoding = encoding
        self._delay = delay
        self._closed = False
        if delay:
            self.f = None
        else:
            self.f = self._open_file()

    def _open_file(self) -> Any:
        if self._encoding != "":
            return open(self._filename, self._mode, encoding=self._encoding)
        return open(self._filename, self._mode)

    def emit(self, levelname: str, name: str, message: str) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")
        if self.f is None:
            self.f = self._open_file()
        s = self.format(levelname, name, message)
        _file_write(self.f, s + "\n")
        _file_flush(self.f)

    def flush(self) -> None:
        if self.f is not None and not self._closed:
            _file_flush(self.f)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            if self.f is not None:
                __pa_close(self.f)


class NullHandler(Handler):
    """Handler that emits nothing (common in library code)."""

    def emit(self, levelname: str, name: str, message: str) -> None:
        pass


class Logger:
    name: str
    level: int
    _configured: bool
    handlers: list
    propagate: bool
    disabled: bool

    def __init__(self, name: str) -> None:
        self.name = name
        self.level = NOTSET
        self._configured = False
        self.handlers = []
        self.propagate = True
        self.disabled = False

    def setLevel(self, level: Any) -> None:
        lvl = _checkLevel(level)
        self.level = lvl
        self._configured = lvl != NOTSET
        if self.name == "root":
            global _root_level
            _root_level = lvl

    def addHandler(self, h: Handler) -> None:
        self.handlers.append(h)

    def removeHandler(self, h: Handler) -> None:
        if h in self.handlers:
            self.handlers.remove(h)

    def hasHandlers(self) -> bool:
        if len(self.handlers) > 0:
            return True
        if not self.propagate or self.name == "root":
            return False
        nm = self.name
        while True:
            idx = nm.rfind(".")
            if idx >= 0:
                nm = nm[0:idx]
            else:
                nm = "root"
            if nm in _loggers:
                if len(_loggers[nm].handlers) > 0:
                    return True
                if not _loggers[nm].propagate:
                    return False
            if nm == "root":
                return False
        return False

    def getChild(self, suffix: str) -> "Logger":
        if self.name == "root":
            return getLogger(suffix)
        return getLogger(self.name + "." + suffix)

    def setFormatter(self, fmt: Formatter) -> None:
        # CPython's Logger has no setFormatter; kept for symmetry.
        i: int = len(self.handlers) - 1
        if i >= 0:
            self.handlers[i].setFormatter(fmt)

    def getEffectiveLevel(self) -> int:
        if self.level != NOTSET:
            return self.level
        if self.name == "root":
            return _root_level
        nm = self.name
        while True:
            idx = nm.rfind(".")
            if idx >= 0:
                nm = nm[0:idx]
            else:
                nm = "root"
            if nm in _loggers:
                p = _loggers[nm]
                if p.level != NOTSET:
                    return p.level
                if nm == "root":
                    return _root_level
            if nm == "root":
                break
        return _root_level

    def isEnabledFor(self, level: int) -> bool:
        if self.disabled:
            return False
        if _disable_level >= level:
            return False
        return level >= self.getEffectiveLevel()

    def _emit(self, level: int, msg: str) -> None:
        levelname = getLevelName(level)
        found = False
        cur: Logger = self
        while True:
            if len(cur.handlers) > 0:
                found = True
                i = 0
                while i < len(cur.handlers):
                    h = cur.handlers[i]
                    if level >= h.level:
                        h.emit(levelname, self.name, msg)
                    i = i + 1
            if not cur.propagate or cur.name == "root":
                break
            nm = cur.name
            nxt = False
            while True:
                idx = nm.rfind(".")
                if idx >= 0:
                    nm = nm[0:idx]
                else:
                    nm = "root"
                if nm in _loggers:
                    cur = _loggers[nm]
                    nxt = True
                    break
                if nm == "root":
                    break
            if not nxt:
                break
        if not found:
            s = _fallback_formatter.format(levelname, self.name, msg, level)
            sys.stderr.write(s + "\n")

    def log(self, level: int, msg: str, *args: object) -> None:
        if not self.isEnabledFor(level):
            return
        if len(args) > 0:
            msg = _format_log_message(msg, args)
        self._emit(level, msg)

    def debug(self, msg: str, *args: object) -> None:
        self.log(DEBUG, msg, *args)

    def info(self, msg: str, *args: object) -> None:
        self.log(INFO, msg, *args)

    def warning(self, msg: str, *args: object) -> None:
        self.log(WARNING, msg, *args)

    def warn(self, msg: str, *args: object) -> None:
        self.log(WARNING, msg, *args)

    def error(self, msg: str, *args: object) -> None:
        self.log(ERROR, msg, *args)

    def critical(self, msg: str, *args: object) -> None:
        self.log(CRITICAL, msg, *args)

    def fatal(self, msg: str, *args: object) -> None:
        self.log(CRITICAL, msg, *args)

    def exception(self, msg: str, *args: object) -> None:
        if not self.isEnabledFor(ERROR):
            return
        if len(args) > 0:
            msg = _format_log_message(msg, args)
        tb = traceback.format_exc()
        if tb.endswith("\n"):
            tb = tb[:-1]
        self._emit(ERROR, msg + "\n" + tb)


_root_level = WARNING
_fallback_formatter = Formatter()
_loggers: dict[str, Logger] = {}
_root_logger = Logger("root")
_loggers["root"] = _root_logger
root = _root_logger


def basicConfig(level: Any = WARNING, filename: str = "", filemode: str = "a",
                format: str = "", datefmt: str = "", stream: Any = None,
                handlers: Any = None, force: bool = False) -> None:
    global _fallback_formatter
    lg = getLogger("root")
    if force:
        i = 0
        while i < len(lg.handlers):
            h = lg.handlers[i]
            h.close()
            i = i + 1
        lg.handlers = []
    if len(lg.handlers) > 0:
        return
    fmt_str = format
    if fmt_str == "":
        fmt_str = BASIC_FORMAT
    fmt = Formatter(fmt_str, datefmt)
    if filename != "":
        h2 = FileHandler(filename, filemode)
        h2.setFormatter(fmt)
        lg.addHandler(h2)
    elif stream is not None:
        h3 = StreamHandler(stream)
        h3.setFormatter(fmt)
        lg.addHandler(h3)
    elif handlers is not None:
        for h4 in handlers:
            if format != "" or datefmt != "":
                h4.setFormatter(fmt)
            lg.addHandler(h4)
    _fallback_formatter = fmt
    if level is not None:
        lg.setLevel(level)


def getLogger(name: str = "root") -> Logger:
    if name in _loggers:
        return _loggers[name]
    lg = Logger(name)
    _loggers[name] = lg
    return lg


def setLevel(level: Any) -> None:
    lg = getLogger("root")
    lg.setLevel(level)


def isEnabledFor(level: int) -> bool:
    lg = getLogger("root")
    return lg.isEnabledFor(level)


def disable(level: Any = CRITICAL) -> None:
    global _disable_level
    _disable_level = _checkLevel(level)


def shutdown() -> None:
    for nm in _loggers:
        lg = _loggers[nm]
        i = 0
        while i < len(lg.handlers):
            lg.handlers[i].flush()
            i = i + 1


def log(level: int, msg: str, *args: object) -> None:
    lg = getLogger("root")
    lg.log(level, msg, *args)


def debug(msg: str, *args: object) -> None:
    lg = getLogger("root")
    lg.debug(msg, *args)


def info(msg: str, *args: object) -> None:
    lg = getLogger("root")
    lg.info(msg, *args)


def warning(msg: str, *args: object) -> None:
    lg = getLogger("root")
    lg.warning(msg, *args)


def warn(msg: str, *args: object) -> None:
    lg = getLogger("root")
    lg.warn(msg, *args)


def error(msg: str, *args: object) -> None:
    lg = getLogger("root")
    lg.error(msg, *args)


def critical(msg: str, *args: object) -> None:
    lg = getLogger("root")
    lg.critical(msg, *args)


def fatal(msg: str, *args: object) -> None:
    lg = getLogger("root")
    lg.fatal(msg, *args)


def exception(msg: str, *args: object) -> None:
    lg = getLogger("root")
    lg.exception(msg, *args)
