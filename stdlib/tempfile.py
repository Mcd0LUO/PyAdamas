"""tempfile 模块的 pyadamas 子集（纯 pyadamas 源码 + 独占创建 C 胶水）。

覆盖：mkstemp / mkdtemp / mktemp / NamedTemporaryFile / TemporaryFile /
SpooledTemporaryFile / TemporaryDirectory / gettempdir / gettempdirb /
gettempprefix / gettempprefixb / tempdir 全局；TMP_MAX。
mkstemp 走 C 胶水 open(O_CREAT|O_EXCL|O_RDWR, 0600)（同 CPython 语义），
随机名 8 字符 [a-z0-9_]（同 CPython 字符集）；mkdtemp 用 os.mkdir 的
FileExistsError 重试（errno 映射是 stdlib2 使能）。

语义边界（轻量标尺，见 docs/stdlib-batch2.md 与 docs/stdlib-gaps.md 第 8 节）：
- mkstemp 返回 (fd, 绝对路径)；fd 用 open(fd, mode) 包装（os.fdopen 的
  替代，closefd 默认 True），裸 fd 用 os.close(fd)（stdlib2 新增）。
- NamedTemporaryFile newline 参数透传给 open（支持 None/''/\n/\r/\r\n）；
  encoding/errors 文本模式可用。delete=True 在 close() 时删文件；
  delete_on_close=False 时 close() 保留、with 退出删（无 __del__ 终结器，
  忘记 close/exit 仍可能留下文件，CPython 有弱引用终结）。
- TemporaryFile 落成磁盘临时文件（CPython 用 O_TMPFILE/立即 unlink）；接口
  等价、close 删除，name 属性暴露路径（CPython 是 fd 整数）。
- SpooledTemporaryFile 同样落成磁盘临时文件（不模拟内存 rollover 阈值）；
  max_size 收下、rollover() 为 no-op，读写/seek/close/上下文语义一致。
- TemporaryDirectory 用 with 或显式 cleanup()；delete=False 时清理不删除
  目录（CPython 3.12+）；ignore_cleanup_errors=True 用 rmtree ignore_errors。
- tempdir 全局默认空串（CPython 是 None）：历史哨兵保留；0.953 起动态域
  None 与 0/空串已可区分，设值后 gettempdir 优先用它。
- mktemp 用 mkstemp 创建后立即 close+unlink 再返回名字（同 CPython 的
  「不占用文件」语义，但同样有 TOCTOU 竞态；CPython 已标记 deprecated）。
- 随机名不与 CPython 逐字一致（随机源不同）；差分只钉前缀/后缀/存在性/
  权限/内容等功能属性。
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
        try:
            os.mkdir(name)
            return name
        except FileExistsError:
            i += 1
            continue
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
    """返回一个临时文件路径但不创建文件（CPython deprecated 的同名 API）。

    实现：mkstemp 独占创建 → os.close(fd) → os.unlink(path) → 返回 path。
    与 CPython 一样存在 TOCTOU 竞态，不用于安全场景。
    """
    fd, path = mkstemp(suffix, prefix, dir)
    os.close(fd)
    os.unlink(path)
    return path


class _TemporaryFileWrapper:
    """NamedTemporaryFile/TemporaryFile 的包装（代理底层 file，close 时按 delete 删文件）。"""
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
    """临时目录上下文管理（with 退出或 cleanup() 时 rmtree；delete=False 保留）。"""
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
