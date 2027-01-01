"""Round-2 audit 13: verify the Windows CRT quoting fix and remaining cmd.exe gaps.

Extracts the exact function bodies from src/driver/win.py and cli.py via AST
(no compiler module is imported/executed beyond those functions) and parses the
resulting command-line token with Windows' own CommandLineToArgvW.

Read-only: no build, no repository writes other than this script.
"""
from __future__ import annotations

import ast
import ctypes
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"D:\code\py\PyAdamas")


def extract(path: Path, names: set[str]) -> dict:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    ns: dict = {"os": os}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            mod = ast.Module(body=[node], type_ignores=[])
            exec(compile(mod, str(path), "exec"), ns)
    missing = names - set(ns)
    if missing:
        raise SystemExit(f"missing functions in {path}: {missing}")
    return ns


win_ns = extract(ROOT / "src/driver/win.py", {"cli_shq_win"})
cli_ns = extract(ROOT / "src/driver/cli.py", {"cli_shq", "cli_tool_q"})
cli_shq_win = win_ns["cli_shq_win"]
cli_ns["cli_shq_win"] = cli_shq_win
cli_tool_q = cli_ns["cli_tool_q"]

shell32 = ctypes.windll.shell32
shell32.CommandLineToArgvW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
shell32.CommandLineToArgvW.restype = ctypes.POINTER(ctypes.c_wchar_p)
kernel32 = ctypes.windll.kernel32
kernel32.LocalFree.argtypes = [ctypes.c_void_p]
kernel32.LocalFree.restype = ctypes.c_void_p


def crt_argv(cmdline: str) -> list[str]:
    argc = ctypes.c_int(0)
    argv = shell32.CommandLineToArgvW(cmdline, ctypes.byref(argc))
    if not argv:
        raise ctypes.WinError()
    try:
        return [argv[i] for i in range(argc.value)]
    finally:
        kernel32.LocalFree(argv)


cases = [
    r"C:\Users\me\docs" + "\\",  # exactly one trailing backslash
    r'C:\dir\"quoted"',
    "simple",
    r"C:\Program Files\PyAdamas\bin\pyadamas.exe",
    r"a\b\\c",
    r"100% done",
    r"C:\%TEMP%\x",
]

print("== CRT round trip (directory is argv[1], not the special argv[0]) ==")
ok = True
for s in cases:
    q = cli_shq_win(s)
    # CommandLineToArgvW applies argv[0] path parsing specially; real program
    # arguments follow the executable token, so prepend a dummy argv0.
    parsed = crt_argv("prog.exe " + q)
    expected = ["prog.exe", s]
    match = parsed == expected
    ok &= match
    print(f"input ={s!r}")
    print(f"quote ={q!r}")
    print(f"argv  ={parsed!r} match={match}")

# CPython's own list2cmdline for comparison. It only quotes when the argument
# contains whitespace/quotes/empty; its trailing-backslash handling differs
# in style but is also CRT-correct.
import subprocess as sp  # noqa: E402

print("\n== CPython subprocess.list2cmdline comparison ==")
for s in cases[:5]:
    ref = sp.list2cmdline([s])
    print(f"{s!r:45} -> py={ref!r:55} new={cli_shq_win(s)!r}")

print("\n== cli_tool_q with an assembler that already carries '-c' ==")
# Windows target assembler(): when PYADAMAS_CC_FLAGS is non-empty (SysV only in
# current base.py, but AS/CC configurations can still embed args), it is
# compiler() + " -c". A full compiler path with a separator makes cli_tool_q
# quote the *whole* command prefix, including the argument.
for tool in [
    r"C:\msys64\mingw64\bin\gcc.exe -c",
    r"C:\Program Files\LLVM\bin\clang.exe -c",
    "gcc -c",
]:
    q = cli_tool_q(tool)
    first = crt_argv(q)[0]
    print(f"tool={tool!r}")
    print(f"cmd prefix={q!r}")
    print(f"first CRT argv={first!r} (expected executable path only)")

print("\n== cmd.exe percent expansion through os.system-style shell ==")
env = dict(os.environ)
env["PYADAMAS_AUDIT_VAR"] = "EXPANDED"
proc = subprocess.run(
    ["cmd", "/c", "echo", "%PYADAMAS_AUDIT_VAR%"],
    capture_output=True,
    text=True,
    env=env,
)
print(f"rc={proc.returncode} stdout={proc.stdout!r} stderr={proc.stderr!r}")
print("Note: Python's subprocess with shell=False does not perform this expansion;")
print("the driver uses os.system(), i.e. cmd /c, on Windows.")

raise SystemExit(0 if ok else 1)
