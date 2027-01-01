"""Read-only CPython path-model checks for audit partition 17.

The repository's tarfile/zipfile modules cannot be imported by stock CPython
because they use PyAdamas cimport syntax.  We therefore extract the two pure
path helper functions from current source with AST and execute only those.
No repository source or test is modified.
"""
from __future__ import annotations

import ast
import ntpath
import posixpath
from pathlib import Path

REPO = Path(r"D:\code\py\PyAdamas")
TARGETS = {
    "zip": REPO / "stdlib" / "zipfile.py",
    "tar": REPO / "stdlib" / "tarfile.py",
}


def extract_func(source_path: Path, name: str):
    """Extract a top-level function without parsing PyAdamas cimport lines."""
    lines = source_path.read_text(encoding="utf-8").splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.startswith(f"def {name}("):
            start = i
            break
    if start is None:
        raise RuntimeError(f"{name} not found in {source_path}")
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j] and not lines[j].startswith((" ", "\t")):
            end = j
            break
    source = "\n".join(lines[start:end])
    ns: dict = {}
    exec(compile(source, f"{source_path}:{start + 1}", "exec"), ns)
    return ns[name]


safe_zip = extract_func(TARGETS["zip"], "_safe_name")
safe_tar = extract_func(TARGETS["tar"], "_safe_name")
link_within = extract_func(TARGETS["tar"], "_linkname_within")

print("== ntpath/posixpath join of sanitized members ==")
names = [
    "../evil",
    "..\\..\\evil",
    "C:evil",
    "C:..\\evil",
    "C:/evil",
    "c:\\Windows\\evil",
    "/abs/path",
    "a/../../b",
    "foo/C:bar",
    "C:foo/../bar",
    "sub/..\\..\\x",
]
for raw in names:
    z = safe_zip(raw)
    t = safe_tar(raw)
    nt = ntpath.normpath(ntpath.join(r"D:\audit-root", z))
    px = posixpath.normpath(posixpath.join("/audit-root", t))
    print(f"raw={raw!r} zip={z!r} tar={t!r} nt={nt!r} posix={px!r}")

print("\n== tar lexical link policy (current implementation) ==")
links = [
    ("a/link", "../b"),
    ("a/b/link", "../../outside"),
    ("link", "/audit-root/inside"),
    ("a/link", "C:relative.txt"),
    ("a/link", "sub/../inside"),
]
for rel, target in links:
    print(f"rel={rel!r} target={target!r} within={link_within(rel, target)}")

print("\n== CPython splitdrive semantics ==")
for p in ["C:evil", "C:\\evil", "\\\\server\\share\\x", "/etc/x", "foo/C:bar"]:
    print(f"nt={p!r} -> {ntpath.splitdrive(p)!r}; "
          f"posix={p!r} -> {posixpath.splitdrive(p)!r}")
