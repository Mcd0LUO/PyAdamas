"""stat —— 文件类型/权限位常量与 S_IS* / filemode 判定（纯 pyadamas 源码）。

S_IFMT 在 CPython 里是函数（S_IFMT(mode) 取类型位）。但 PyAdamas 的
类型检查不支持「常量既是 int 又能当函数调用」，因此这里按 POSIX 定义
把 S_IFMT 暴露为掩码常量 0o170000（61440），判定函数用 mode & S_IFMT
完成；S_IFMT(x) 的调用形式在 CPython 里返回 x & 0o170000，本模块不建议
按函数调用（需要时自己写 mode & S_IFMT）。S_IMODE 仍是函数（此前未导出，
不冲突），filemode(mode) 输出 ls -l 风格的 10 字符权限串。

其余常量与 S_IS* 判定、filemode 与 CPython 3.14（Linux x86_64）逐一对拍。
"""

S_IFMT = 61440
S_IFDIR = 16384
S_IFCHR = 8192
S_IFBLK = 24576
S_IFREG = 32768
S_IFIFO = 4096
S_IFLNK = 40960
S_IFSOCK = 49152
# Linux 上没有 Door/Port/Whiteout 文件类型（CPython 同平台也导出 0）。
S_IFDOOR = 0
S_IFPORT = 0
S_IFWHT = 0

S_ISUID = 2048
S_ISGID = 1024
S_ISVTX = 512
S_ENFMT = 1024

S_IRWXU = 448
S_IRUSR = 256
S_IWUSR = 128
S_IXUSR = 64
S_IRWXG = 56
S_IRGRP = 32
S_IWGRP = 16
S_IXGRP = 8
S_IRWXO = 7
S_IROTH = 4
S_IWOTH = 2
S_IXOTH = 1

S_IREAD = 256
S_IWRITE = 128
S_IEXEC = 64

# stat_result 下标常量（CPython stat.ST_*）。
ST_MODE = 0
ST_INO = 1
ST_DEV = 2
ST_NLINK = 3
ST_UID = 4
ST_GID = 5
ST_SIZE = 6
ST_ATIME = 7
ST_MTIME = 8
ST_CTIME = 9


def S_IMODE(mode: int) -> int:
    return mode & 4095


def S_ISDIR(mode: int) -> bool:
    return (mode & S_IFMT) == S_IFDIR


def S_ISCHR(mode: int) -> bool:
    return (mode & S_IFMT) == S_IFCHR


def S_ISBLK(mode: int) -> bool:
    return (mode & S_IFMT) == S_IFBLK


def S_ISREG(mode: int) -> bool:
    return (mode & S_IFMT) == S_IFREG


def S_ISFIFO(mode: int) -> bool:
    return (mode & S_IFMT) == S_IFIFO


def S_ISLNK(mode: int) -> bool:
    return (mode & S_IFMT) == S_IFLNK


def S_ISSOCK(mode: int) -> bool:
    return (mode & S_IFMT) == S_IFSOCK


def filemode(mode: int) -> str:
    """返回 ls -l 风格的文件类型与权限串（10 字符）。"""
    t = "?"
    if S_ISDIR(mode):
        t = "d"
    elif S_ISCHR(mode):
        t = "c"
    elif S_ISBLK(mode):
        t = "b"
    elif S_ISREG(mode):
        t = "-"
    elif S_ISFIFO(mode):
        t = "p"
    elif S_ISLNK(mode):
        t = "l"
    elif S_ISSOCK(mode):
        t = "s"
    out = t
    if (mode & S_IRUSR) != 0:
        out = out + "r"
    else:
        out = out + "-"
    if (mode & S_IWUSR) != 0:
        out = out + "w"
    else:
        out = out + "-"
    if (mode & S_ISUID) != 0:
        if (mode & S_IXUSR) != 0:
            out = out + "s"
        else:
            out = out + "S"
    elif (mode & S_IXUSR) != 0:
        out = out + "x"
    else:
        out = out + "-"
    if (mode & S_IRGRP) != 0:
        out = out + "r"
    else:
        out = out + "-"
    if (mode & S_IWGRP) != 0:
        out = out + "w"
    else:
        out = out + "-"
    if (mode & S_ISGID) != 0:
        if (mode & S_IXGRP) != 0:
            out = out + "s"
        else:
            out = out + "S"
    elif (mode & S_IXGRP) != 0:
        out = out + "x"
    else:
        out = out + "-"
    if (mode & S_IROTH) != 0:
        out = out + "r"
    else:
        out = out + "-"
    if (mode & S_IWOTH) != 0:
        out = out + "w"
    else:
        out = out + "-"
    if (mode & S_ISVTX) != 0:
        if (mode & S_IXOTH) != 0:
            out = out + "t"
        else:
            out = out + "T"
    elif (mode & S_IXOTH) != 0:
        out = out + "x"
    else:
        out = out + "-"
    return out
