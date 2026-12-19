"""platform —— 平台信息探测（纯 pyadamas 源码子集）。

优先通过 os.uname() 取真实的 sysname / nodename / release / machine（与
CPython platform.system/machine/release/node 在本机逐字节一致）；os.uname
不可用时退回目标平台常量（Linux/x86_64）与 PYADAMAS_OS_RELEASE 环境变量。
（注意：PA 的 uname_result 不能作为函数返回值跨帧传递，所以每个函数都在
本地取一次 os.uname() 再取字段。）

提供 system() / machine() / release() / node() / python_version() /
python_version_tuple() / processor() / architecture() / platform()。
python_version() 返回 PyAdamas 声明的 CPython 兼容版本号形态（"3.12.0"），
不是编译器版本；python_version_tuple() 是它的 (major, minor, patch) 元组。
platform() 生成 "Linux-<release>-<machine>[-with-glibc<ver>]" 形态，glibc
版本通过 ldd --version 探测，失败时省略后缀。
"""


import os
import subprocess


def system() -> str:
    """操作系统名（os.uname().sysname，退回 "Linux"）。"""
    try:
        return os.uname().sysname
    except OSError:
        return "Linux"


def machine() -> str:
    """机器架构名（os.uname().machine，退回 "x86_64"）。"""
    try:
        return os.uname().machine
    except OSError:
        return "x86_64"


def node() -> str:
    """网络节点名（os.uname().nodename，失败返回空串）。"""
    try:
        return os.uname().nodename
    except OSError:
        return ""


def release() -> str:
    """内核版本（os.uname().release；失败时读 PYADAMAS_OS_RELEASE）。"""
    try:
        return os.uname().release
    except OSError:
        return os.getenv("PYADAMAS_OS_RELEASE", "")


def python_version() -> str:
    """PyAdamas 的 CPython 兼容版本号（兼容形态，非编译器版本号）。"""
    return "3.12.0"


def python_version_tuple() -> tuple[str, str, str]:
    parts = python_version().split(".")
    a = ""
    b = ""
    c = ""
    if len(parts) > 0:
        a = parts[0]
    if len(parts) > 1:
        b = parts[1]
    if len(parts) > 2:
        c = parts[2]
    return (a, b, c)


def processor() -> str:
    """处理器名；PA 没有 gcc/ELF 探测原语，按 CPython Linux 本机常见值返回空串。"""
    return ""


def architecture(executable: str = "", bits: str = "") -> tuple[str, str]:
    """返回 (执行位宽, 链接格式)；目标平台为 x86_64 ELF。"""
    if len(bits) > 0:
        return (bits, "ELF")
    return ("64bit", "ELF")


def _libc_version() -> str:
    try:
        r = subprocess.run(["ldd", "--version"], capture_output=True, text=True)
    except OSError:
        return ""
    text = r.stdout + r.stderr
    lines = text.split("\n")
    for line in lines:
        if line.find("GLIBC") >= 0 or line.find("glibc") >= 0:
            # 取该行最后一个非空 token（运行时实际 libc 版本，如 2.43）
            toks = line.split()
            if len(toks) > 0:
                last = toks[len(toks) - 1]
                if last.endswith(")"):
                    last = last[:len(last) - 1]
                return last
    return ""


def platform(aliased: bool = False, terse: bool = False) -> str:
    """平台串：系统-内核-架构，Linux 上附加 -with-glibc<版本>。"""
    s = system() + "-" + release() + "-" + machine()
    if system() == "Linux":
        lv = _libc_version()
        if len(lv) > 0:
            s = s + "-with-glibc" + lv
    return s
