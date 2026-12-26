"""Platform information probing for this stdlib subset.

system/machine/release/node prefer os.uname(), which is byte-identical to CPython
on this host; when os.uname is unavailable they fall back to the target platform
constants (Linux/x86_64) and the PYADAMAS_OS_RELEASE environment variable. Each
function calls os.uname() locally because uname_result cannot be returned across
frames here.

Also provides python_version() / python_version_tuple() / processor() /
architecture() / platform(). python_version() returns the CPython compatibility
version ("3.12.0") that PyAdamas declares, not a compiler version, and
python_version_tuple() is its (major, minor, patch) tuple. platform() builds
"Linux-<release>-<machine>[-with-glibc<ver>]", probing the glibc version through
`ldd --version` and dropping the suffix when the probe fails.
"""


import os
import subprocess


def system() -> str:
    """Operating system name (os.uname().sysname, falling back to "Linux")."""
    try:
        return os.uname().sysname
    except OSError:
        return "Linux"


def machine() -> str:
    """Machine architecture (os.uname().machine, falling back to "x86_64")."""
    try:
        return os.uname().machine
    except OSError:
        return "x86_64"


def node() -> str:
    """Network node name (os.uname().nodename, empty string on failure)."""
    try:
        return os.uname().nodename
    except OSError:
        return ""


def release() -> str:
    """Kernel release (os.uname().release; on failure reads PYADAMAS_OS_RELEASE)."""
    try:
        return os.uname().release
    except OSError:
        return os.getenv("PYADAMAS_OS_RELEASE", "")


def python_version() -> str:
    """CPython compatibility version declared by PyAdamas (not a compiler version)."""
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
    """Processor name; there is no gcc/ELF probing primitive, so it returns "" as CPython does on Linux."""
    return ""


def architecture(executable: str = "", bits: str = "") -> tuple[str, str]:
    """Return (word size, linkage format); the target platform is x86_64 ELF."""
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
            # Take the last non-empty token of the line (the actual runtime libc
            # version, e.g. 2.43)
            toks = line.split()
            if len(toks) > 0:
                last = toks[len(toks) - 1]
                if last.endswith(")"):
                    last = last[:len(last) - 1]
                return last
    return ""


def platform(aliased: bool = False, terse: bool = False) -> str:
    """Platform string: system-release-machine, with -with-glibc<version> appended on Linux."""
    s = system() + "-" + release() + "-" + machine()
    if system() == "Linux":
        lv = _libc_version()
        if len(lv) > 0:
            s = s + "-with-glibc" + lv
    return s
