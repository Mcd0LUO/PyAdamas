"""Standalone model of rt_subprocess_posix.c sp_resolve_path().

This does NOT execute PyAdamas or compile C.  It records the POSIX path-search
semantics implemented by the current uncommitted working tree and checks the
narrow getcwd-failure edge.  Run with: python path_resolution_model.py
"""

from __future__ import annotations

from dataclasses import dataclass
import posixpath


EACCES = 13
ENOENT = 2


@dataclass
class Entry:
    is_dir: bool = False
    executable: bool = True


def resolve(prog: str, path: str | None, cwd: str | None,
            base_available: bool = True,
            entries: dict[str, Entry] | None = None):
    """Return (resolved, found_err).  `entries` is a virtual POSIX filesystem."""
    entries = entries or {}
    found_err = 0
    if not prog or "/" in prog:
        return None, 0
    if prog == "":
        return None, ENOENT
    if path is None:
        path = "/bin:/usr/bin"

    # Current C code computes the absolute base before examining PATH entries.
    if not base_available:
        return None, ENOENT

    base = cwd if cwd and posixpath.isabs(cwd) else "/parent/cwd"
    saw_eacces = False

    for raw_dir in path.split(":"):
        if raw_dir and raw_dir.startswith("/"):
            directory = raw_dir
        elif raw_dir:
            directory = posixpath.join(base, raw_dir)
        else:
            directory = base
        candidate = posixpath.join(directory, prog)
        entry = entries.get(candidate)
        if entry is not None and not entry.is_dir:
            if entry.executable:
                return candidate, 0
            saw_eacces = True

    return None, EACCES if saw_eacces else ENOENT


def main() -> None:
    fs = {
        "/untrusted/proj/tool": Entry(),
        "/untrusted/proj/bin/tool": Entry(),
        "/untrusted/proj/rel/tool": Entry(),
        "/bin/tool": Entry(),
        "/denied/tool": Entry(executable=False),
    }
    cases = [
        ("missing bare name, PATH has no empty entry",
         "missing", "/bin:/usr/bin", "/untrusted/proj", True,
         (None, ENOENT)),
        ("explicit empty PATH entry means child cwd",
         "tool", ":/bin", "/untrusted/proj", True,
         ("/untrusted/proj/tool", 0)),
        ("relative PATH entry is relative to child cwd",
         "tool", "bin", "/untrusted/proj", True,
         ("/untrusted/proj/bin/tool", 0)),
        ("nested relative PATH entry",
         "tool", "rel", "/untrusted/proj", True,
         ("/untrusted/proj/rel/tool", 0)),
        ("absolute PATH survives unrelated relative entries",
         "tool", "missing:/bin", "/untrusted/proj", True,
         ("/bin/tool", 0)),
        ("EACCES remembered when a later executable exists",
         "tool", "/denied:/bin", "/untrusted/proj", True,
         ("/bin/tool", 0)),
        ("getcwd failure currently fails even absolute PATH",
         "tool", "/bin", None, False,
         (None, ENOENT)),
    ]

    failed = 0
    for name, prog, path, cwd, base_ok, expected in cases:
        actual = resolve(prog, path, cwd, base_ok, fs)
        ok = actual == expected
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'} {name}: {actual}")
        if not ok:
            print(f"  expected {expected}")

    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
