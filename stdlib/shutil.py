"""File and directory operations: copy, move, rmtree, copytree, which, disk_usage.

Covers copyfile / copymode / copystat / copy / copy2 / move / rmtree / copytree /
ignore_patterns / which / disk_usage, with Error / SameFileError /
SpecialFileError / DiskUsage, on top of the stat/utime/symlink C glue in
stdlib/shutil_glue.c.
Binary IO uses the verified byte-passthrough route (open rb/wb with str carrying
raw bytes).

Semantic boundaries:
- copyfile copies in 64KB chunks and does not check for special files (fifo and
  friends); with follow_symlinks=False a symlink source is copied as a link.
- copystat copies the permission bits plus atime/mtime (nanoseconds) but not
  flags (UF_IMMUTABLE and similar). The Linux rule "chmod does not follow
  symlinks" is not modeled (follow_symlinks has no effect on chmod).
- move has no copy_function parameter (copy2 is fixed) and falls back to
  copy + delete across devices.
- rmtree is a plain recursion (not the fd-based race-free variant); onerror/onexc
  are not supported while ignore_errors is. Symlinks are not followed (the same
  safety rule as CPython).
- copytree aggregates errors into Error (the message is merged text, not CPython's
  (src, dst, why) list repr); ignore takes a callable (ignore_patterns or a custom
  (path, names) function).
- which only searches PATH (os.getenv), not PATHEXT (POSIX rule); mode defaults to
  F_OK|X_OK (=1, from the literal default value restriction).
- disk_usage calls os._disk_usage (GetDiskFreeSpaceExW on Win64, statvfs on POSIX)
  and returns a DiskUsage instance (total/used/free attributes, indices 0/1/2 and
  3-element unpacking). get_terminal_size / make_archive / unpack_archive are not
  implemented.
- Error messages are reasonable rather than byte-identical to CPython.
"""

import os
import os.path as _osp
import fnmatch as _fnmatch
cimport _shutilc as _c
from typing import cast


class Error(Exception):
    pass


class SameFileError(Error):
    pass


class SpecialFileError(Error):
    pass


_BUFSIZE: int = 65536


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


def _stat(path: str, follow: bool) -> list[int]:
    out: list[int] = [0, 0, 0, 0, 0, 0, 0]
    f = 0
    if follow:
        f = 1
    rc = _c.stat(path, f, out)
    if rc != 0:
        _raise_os("stat", rc, path)
    return out


def _islink(path: str) -> bool:
    st = _stat(path, False)
    return (st[6] & 4) != 0


def _readlink(path: str) -> str:
    cap = 4096
    while True:
        buf = bytes(cap)
        n = _c.readlink(path, buf, cap)
        if n >= 0:
            return buf[:n].decode("utf-8", "replace")
        if n == -1 and cap < 1048576:
            cap = cap * 2
            continue
        _raise_os("readlink", n, path)
        return ""


def _copylink(src: str, dst: str) -> None:
    target = _readlink(src)
    rc = _c.symlink(target, dst)
    if rc != 0:
        _raise_os("symlink", rc, dst)


def _samefile(a: str, b: str) -> bool:
    try:
        return _osp.samefile(a, b)
    except OSError:
        return False


def copyfile(src: str, dst: str, *, follow_symlinks: bool = True) -> str:
    if _samefile(src, dst):
        raise SameFileError(repr(src) + " and " + repr(dst) + " are the same file")
    if not follow_symlinks and _islink(src):
        _copylink(src, dst)
        return dst
    # Single-level try/finally only: raising inside nested try/finally blocks hits
    # the baseline exception-stack mark defect (ehx.py is the minimal repro); fdst
    # is released by frame RC on the error path and closed explicitly on success.
    fsrc = open(src, "rb")
    try:
        fdst = open(dst, "wb")
        while True:
            chunk = fsrc.read(_BUFSIZE)
            if len(chunk) == 0:
                break
            fdst.write(chunk)
        fdst.close()
    finally:
        fsrc.close()
    return dst


def copymode(src: str, dst: str, *, follow_symlinks: bool = True) -> None:
    st = _stat(src, follow_symlinks)
    os.chmod(dst, st[0] & 0o7777)


def copystat(src: str, dst: str, *, follow_symlinks: bool = True) -> None:
    st = _stat(src, follow_symlinks)
    os.chmod(dst, st[0] & 0o7777)
    f = 0
    if follow_symlinks:
        f = 1
    rc = _c.utime(dst, st[3], st[4], st[1], st[2], f)
    if rc != 0:
        _raise_os("utime", rc, dst)


def copy(src: str, dst: str, *, follow_symlinks: bool = True) -> str:
    if _osp.isdir(dst):
        dst = _osp.join(dst, _osp.basename(src))
    copyfile(src, dst, follow_symlinks=follow_symlinks)
    copymode(src, dst, follow_symlinks=follow_symlinks)
    return dst


def copy2(src: str, dst: str, *, follow_symlinks: bool = True) -> str:
    if _osp.isdir(dst):
        dst = _osp.join(dst, _osp.basename(src))
    copyfile(src, dst, follow_symlinks=follow_symlinks)
    copystat(src, dst, follow_symlinks=follow_symlinks)
    return dst


def _destinsrc(src: str, dst: str) -> bool:
    s = _osp.abspath(src)
    d = _osp.abspath(dst)
    if s == d:
        return True
    if not s.endswith("/") and not s.endswith("\\"):
        s = s + "/"
    if d.startswith(s):
        return True
    if s.endswith("/"):
        s2 = s[:len(s) - 1] + "\\"
        return d.startswith(s2)
    return False


def move(src: str, dst: str) -> str:
    real_dst = dst
    if _osp.isdir(dst):
        real_dst = _osp.join(dst, _osp.basename(src))
        if _osp.exists(real_dst):
            raise Error("Destination path '" + real_dst + "' already exists")
    try:
        os.rename(src, real_dst)
    except OSError:
        if _islink(src):
            _copylink(src, real_dst)
            os.unlink(src)
        elif _osp.isdir(src):
            if _destinsrc(src, dst):
                raise Error("Cannot move a directory '" + src + "' into itself '" + dst + "'.")
            copytree(src, real_dst, symlinks=True)
            rmtree(src)
        else:
            copy2(src, real_dst)
            os.unlink(src)
    return real_dst


def rmtree(path: str, ignore_errors: bool = False) -> None:
    try:
        if _islink(path):
            raise OSError("Cannot call rmtree on a symbolic link")
        names = os.listdir(path)
    except OSError:
        if ignore_errors:
            return
        raise
    for name in names:
        full = _osp.join(path, name)
        try:
            if _islink(full) or not _osp.isdir(full):
                os.unlink(full)
            else:
                rmtree(full, ignore_errors)
        except OSError:
            if not ignore_errors:
                raise
    try:
        os.rmdir(path)
    except OSError:
        if not ignore_errors:
            raise


def ignore_patterns(*patterns: str) -> object:
    """Return a closure (path, names) -> list[str] (the CPython callable surface).

    A closure is used instead of a __call__ class instance: an indirect call on
    an instance of an unknown class currently jumps into vtable data (a baseline
    defect), while indirect calls on function values are a verified path."""
    pats: list[str] = []
    for p in patterns:
        pats.append(p)

    def _ignore(path: str, names: list[str]) -> list[str]:
        out: list[str] = []
        for n in names:
            for p in pats:
                if _fnmatch.fnmatch(n, p):
                    out.append(n)
                    break
        return out

    return _ignore


def copytree(src: str, dst: str, symlinks: bool = False, ignore: object = None,
             *, dirs_exist_ok: bool = False) -> str:
    names = os.listdir(src)
    ignored: list[str] = []
    if not (ignore is None):
        ig: object = ignore(src, names)
        ignored = list(ig)
    os.makedirs(dst, exist_ok=dirs_exist_ok)
    errors: list[str] = []
    for name in names:
        if name in ignored:
            continue
        s = _osp.join(src, name)
        d = _osp.join(dst, name)
        try:
            if _islink(s):
                if symlinks:
                    _copylink(s, d)
                elif _osp.isdir(s):
                    copytree(s, d, symlinks, ignore, dirs_exist_ok=dirs_exist_ok)
                else:
                    copy2(s, d)
            elif _osp.isdir(s):
                copytree(s, d, symlinks, ignore, dirs_exist_ok=dirs_exist_ok)
            else:
                copy2(s, d)
        except Error as e:
            errors.append(str(e))
        except OSError as e:
            errors.append(str(e))
    if len(errors) > 0:
        raise Error("copytree errors: " + "; ".join(errors))
    return dst


def which(cmd: str, mode: int = 1, path: object = None) -> object:
    is_win = os.getenv("OS", "") == "Windows_NT"
    if len(_osp.dirname(cmd)) > 0:
        if _osp.isfile(cmd) and os.access(cmd, mode):
            return cmd
        if is_win and not cmd.lower().endswith(".exe"):
            exe = cmd + ".exe"
            if _osp.isfile(exe) and os.access(exe, mode):
                return exe
        return None
    p: str = ""
    if path is None:
        p = os.getenv("PATH", "")
    else:
        p = path
    if len(p) == 0:
        return None
    sep = ";" if is_win else ":"
    for d in p.split(sep):
        dd = d
        if len(dd) == 0:
            dd = "."
        full = _osp.join(dd, cmd)
        if _osp.isfile(full) and os.access(full, mode):
            return full
        if is_win and not cmd.lower().endswith(".exe"):
            full_exe = full + ".exe"
            if _osp.isfile(full_exe) and os.access(full_exe, mode):
                return full_exe
    return None


class DiskUsage:
    """The disk_usage result: total/used/free attributes plus indexing (namedtuple surface)."""
    total: int
    used: int
    free: int

    def __init__(self, total: int, used: int, free: int) -> None:
        self.total = total
        self.used = used
        self.free = free

    def __len__(self) -> int:
        return 3

    def __getitem__(self, i: int) -> int:
        if i == 0:
            return self.total
        if i == 1:
            return self.used
        if i == 2:
            return self.free
        raise IndexError("tuple index out of range")

    def __repr__(self) -> str:
        return "usage(total=" + str(self.total) + ", used=" + str(self.used) + ", free=" + str(self.free) + ")"


def disk_usage(path: str) -> DiskUsage:
    """Return the disk usage of the filesystem holding path (total/used/free in bytes)."""
    u = os._disk_usage(path)
    return DiskUsage(u[0], u[1], u[2])
