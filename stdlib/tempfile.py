"""Temporary files and directories, with exclusive creation from C glue.

Covers mkstemp / mkdtemp / mktemp / NamedTemporaryFile / TemporaryFile /
SpooledTemporaryFile / TemporaryDirectory / gettempdir / gettempdirb /
gettempprefix / gettempprefixb / the tempdir global, and TMP_MAX. mkstemp goes
through the C glue (stdlib/tempfile_glue.c) open(O_CREAT|O_EXCL|O_RDWR, 0600),
matching CPython semantics, with 8-character random names from [a-z0-9_] (the
CPython character set); mkdtemp uses the same exclusive C primitive with mode 0700
on POSIX (Windows inherits directory ACLs) and retries on EEXIST.

Semantic boundaries:
- mkstemp returns (fd, absolute path); the fd is wrapped with open(fd, mode) (the
  os.fdopen replacement, closefd defaults to True) and a bare fd is closed with
  os.close(fd).
- NamedTemporaryFile passes newline through to open (None/''/\\n/\\r/\\r\\n are
  supported) and honors encoding/errors in text mode. delete=True unlinks on
  close(); with delete_on_close=False close() keeps the file and the with block
  removes it (there is no __del__ finalizer, so a forgotten close/exit can leave
  the file behind, where CPython uses a weakref finalizer).
- TemporaryFile becomes a real temporary file on disk (CPython uses O_TMPFILE or
  unlinks immediately); the interface is equivalent, close() removes the file, and
  the name attribute exposes the path (CPython exposes the fd integer).
- SpooledTemporaryFile also lands on disk (no in-memory rollover threshold):
  max_size is accepted, rollover() is a no-op, and read/write/seek/close/context
  semantics are the same.
- TemporaryDirectory is cleaned up with with or an explicit cleanup(); delete=False
  keeps the directory on cleanup (CPython 3.12+) and ignore_cleanup_errors=True
  uses rmtree ignore_errors.
- The tempdir global defaults to the empty string (CPython uses None) as a legacy
  sentinel; None, 0 and "" are now distinguishable, and a non-empty value takes
  precedence in gettempdir.
- mktemp creates the name through mkstemp, then closes and unlinks it before
  returning (CPython's "leaves no file behind" semantics, with the same TOCTOU
  race; CPython marks it deprecated).
- Random names are not byte-identical to CPython (different random source); the
  diff harness only pins functional properties such as prefix/suffix, existence,
  permissions and content.
"""

import os
import os.path as _osp
import random as _random
import shutil as _shutil
cimport _tempfilec as _c
from typing import cast


TMP_MAX: int = 10000

tempdir: str = ""

_chars: str = "abcdefghijklmnopqrstuvwxyz0123456789_"


def gettempprefix() -> str:
    return "tmp"


def gettempprefixb() -> bytes:
    return b"tmp"


def gettempdir() -> str:
    global tempdir
    if len(tempdir) > 0:
        return tempdir
    candidates: list[str] = []
    for name in ["TMPDIR", "TEMP", "TMP"]:
        v = os.getenv(name)
        if v is not None and len(v) > 0:
            candidates.append(v)
    candidates.append("/tmp")
    candidates.append("/var/tmp")
    candidates.append("/usr/tmp")
    for d in candidates:
        if _osp.isdir(d) and os.access(d, os.W_OK | os.X_OK):
            tempdir = d
            return d
    raise FileNotFoundError("No usable temporary directory found")


def gettempdirb() -> bytes:
    return gettempdir().encode()


def _resolve_dir(dir: object) -> str:
    if dir is None:
        return gettempdir()
    s: str = dir
    return s


def _norm_suffix(suffix: object) -> str:
    if suffix is None:
        return ""
    s: str = suffix
    return s


def _norm_prefix(prefix: object) -> str:
    if prefix is None:
        return "tmp"
    s: str = prefix
    return s


def _random_name() -> str:
    parts: list[str] = []
    i = 0
    while i < 8:
        parts.append(_chars[_random.getrandbits(8) % 37])
        i += 1
    return "".join(parts)


def _raise_os(what: str, rc: int, path: str) -> None:
    msg = what + ": " + _c.strerror(rc) + ": " + repr(path)
    if rc == -1:
        raise FileNotFoundError(msg)
    if rc == -2:
        raise FileExistsError(msg)
    if rc == -3:
        raise PermissionError(msg)
    if rc == -4:
        raise NotADirectoryError(msg)
    if rc == -5:
        raise IsADirectoryError(msg)
    raise OSError(msg)


def mkdtemp(suffix: object = None, prefix: object = None, dir: object = None) -> str:
    d = _resolve_dir(dir)
    s = _norm_suffix(suffix)
    p = _norm_prefix(prefix)
    i = 0
    while i < TMP_MAX:
        name = _osp.join(d, p + _random_name() + s)
        rc = _c.mkdir_excl(name)
        if rc == 0:
            return name
        if rc == -2:
            i += 1
            continue
        _raise_os("mkdtemp", rc, name)
    raise FileExistsError("No usable temporary directory name found")


def mkstemp(suffix: object = None, prefix: object = None, dir: object = None) -> tuple[int, str]:
    d = _resolve_dir(dir)
    s = _norm_suffix(suffix)
    p = _norm_prefix(prefix)
    i = 0
    while i < TMP_MAX:
        name = _osp.join(d, p + _random_name() + s)
        fd = _c.open_excl(name)
        if fd >= 0:
            return (fd, _osp.abspath(name))
        if fd == -2:
            i += 1
            continue
        _raise_os("mkstemp", fd, name)
    raise FileExistsError("No usable temporary file name found")
    return (-1, "")


def mktemp(suffix: object = None, prefix: object = None, dir: object = None) -> str:
    """Return a temporary path without creating a file (CPython's deprecated API).

    Implemented as mkstemp -> os.close(fd) -> os.unlink(path) -> return the path.
    Like CPython it has a TOCTOU race and must not be used where security matters.
    """
    fd, path = mkstemp(suffix, prefix, dir)
    os.close(fd)
    os.unlink(path)
    return path


class _TemporaryFileWrapper:
    """Wrapper for NamedTemporaryFile/TemporaryFile: proxies the file and unlinks it on close when delete is set."""
    name: str
    delete: bool
    delete_on_close: bool
    mode: str
    encoding: object
    errors: object
    newline: object
    file: file
    _closed: bool

    def __init__(self, f: file, name: str, delete: bool, delete_on_close: bool = True,
                 mode: str = "", encoding: object = None, errors: object = None,
                 newline: object = None) -> None:
        self.file = f
        self.name = name
        self.delete = delete
        self.delete_on_close = delete_on_close
        self.mode = mode
        self.encoding = encoding
        self.errors = errors
        self.newline = newline
        self._closed = False

    def write(self, data: object) -> int:
        s: str = data
        return self.file.write(s)

    def writelines(self, lines: list[str]) -> None:
        self.file.writelines(lines)

    def read(self, size: int = -1) -> str:
        return self.file.read(size)

    def readline(self, size: int = -1) -> str:
        return self.file.readline(size)

    def readlines(self, hint: int = -1) -> list[str]:
        return self.file.readlines(hint)

    def seek(self, off: int, whence: int = 0) -> int:
        return self.file.seek(off, whence)

    def tell(self) -> int:
        return self.file.tell()

    def truncate(self, size: int = -1) -> int:
        return self.file.truncate(size)

    def flush(self) -> None:
        self.file.flush()

    def fileno(self) -> int:
        return self.file.fileno()

    def isatty(self) -> bool:
        return self.file.isatty()

    def readable(self) -> bool:
        return self.file.readable()

    def writable(self) -> bool:
        return self.file.writable()

    def seekable(self) -> bool:
        return self.file.seekable()

    def rollover(self) -> None:
        pass

    def _unlink_if_needed(self) -> None:
        if self.delete:
            try:
                os.unlink(self.name)
            except FileNotFoundError:
                pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.file.close()
        if self.delete and self.delete_on_close:
            self._unlink_if_needed()

    def __iter__(self) -> list[str]:
        return self.file.readlines()

    def __enter__(self) -> "_TemporaryFileWrapper":
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> bool:
        self.close()
        if self.delete and not self.delete_on_close:
            self._unlink_if_needed()
        return False


def _open_temp(fd: int, mode: str, buffering: int, encoding: object, errors: object, newline: object):
    if newline is None:
        return open(fd, mode, buffering, encoding, errors)
    if newline == "":
        return open(fd, mode, buffering, encoding, errors, "")
    if newline == "\n":
        return open(fd, mode, buffering, encoding, errors, "\n")
    if newline == "\r":
        return open(fd, mode, buffering, encoding, errors, "\r")
    if newline == "\r\n":
        return open(fd, mode, buffering, encoding, errors, "\r\n")
    raise ValueError("illegal newline value: " + str(newline))


def NamedTemporaryFile(mode: str = "w+b", buffering: int = -1, encoding: object = None,
                       newline: object = None, suffix: object = None, prefix: object = None,
                       dir: object = None, delete: bool = True,
                       errors: object = None, delete_on_close: bool = True) -> _TemporaryFileWrapper:
    fd, name = mkstemp(suffix, prefix, dir)
    try:
        f = _open_temp(fd, mode, buffering, encoding, errors, newline)
    except OSError:
        os.close(fd)
        try:
            os.unlink(name)
        except OSError:
            pass
        raise
    return _TemporaryFileWrapper(f, name, delete, delete_on_close, mode, encoding, errors, newline)


def TemporaryFile(mode: str = "w+b", buffering: int = -1, encoding: object = None,
                  newline: object = None, suffix: object = None, prefix: object = None,
                  dir: object = None, *, errors: object = None) -> _TemporaryFileWrapper:
    fd, name = mkstemp(suffix, prefix, dir)
    try:
        f = _open_temp(fd, mode, buffering, encoding, errors, newline)
    except OSError:
        os.close(fd)
        try:
            os.unlink(name)
        except OSError:
            pass
        raise
    w = _TemporaryFileWrapper(f, name, True, True, mode, encoding, errors, newline)
    return w


def SpooledTemporaryFile(max_size: int = 0, mode: str = "w+b", buffering: int = -1,
                         encoding: object = None, newline: object = None,
                         suffix: object = None, prefix: object = None,
                         dir: object = None, *, errors: object = None) -> _TemporaryFileWrapper:
    return NamedTemporaryFile(mode, buffering, encoding, newline, suffix, prefix, dir,
                              True, errors, True)


class TemporaryDirectory:
    """Temporary directory context manager (rmtree on with exit or cleanup(); delete=False keeps it)."""
    name: str
    _ignore_cleanup_errors: bool
    _delete: bool
    _closed: bool

    def __init__(self, suffix: object = None, prefix: object = None, dir: object = None,
                 ignore_cleanup_errors: bool = False, *, delete: bool = True) -> None:
        self.name = mkdtemp(suffix, prefix, dir)
        self._ignore_cleanup_errors = ignore_cleanup_errors
        self._delete = delete
        self._closed = False

    def __repr__(self) -> str:
        return "<TemporaryDirectory " + repr(self.name) + ">"

    def cleanup(self) -> None:
        if self._closed:
            return
        self._closed = True
        if not self._delete:
            return
        _shutil.rmtree(self.name, ignore_errors=self._ignore_cleanup_errors)

    def __enter__(self) -> str:
        return self.name

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> bool:
        self.cleanup()
        return False
