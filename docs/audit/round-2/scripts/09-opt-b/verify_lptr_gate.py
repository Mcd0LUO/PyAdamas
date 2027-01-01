#!/usr/bin/env python3
"""Static evidence for round-2 partition 09-opt-b.

Verifies the current lptr type gate (src/opt/lptr.py:157):
    bce_ty_heap(t) == 1 and "|" not in t and "None" not in t

The script only reads source text and evaluates type expressions with the
host CPython.  It does NOT import the PyAdamas compiler or any build artifact.

Usage:
    python verify_lptr_gate.py [repo_root]
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path


def find_repo_root(start: Path) -> Path:
    cur = start.resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / "src" / "opt" / "lptr.py").is_file():
            return candidate
    raise SystemExit("cannot locate repository root (src/opt/lptr.py)")


def top_level_has_bar(text: str) -> bool:
    """Whether ' | ' occurs outside []/()/{} (mirrors type_rules splitting)."""
    depth = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in "[({":
            depth += 1
        elif ch in "])}":
            depth -= 1
        elif depth == 0 and text.startswith(" | ", i):
            return True
        i += 1
    return False


def load_nonheap_names(bce_src: str) -> set[str]:
    match = re.search(
        r"BCE_NONHEAP_NAMES\s*:\s*list\[str\]\s*=\s*(\[.*?\])",
        bce_src,
        re.S,
    )
    if not match:
        raise SystemExit("cannot parse BCE_NONHEAP_NAMES")
    value = ast.literal_eval(match.group(1))
    return set(value)


def bce_ty_heap(text: str, nonheap: set[str]) -> int:
    """Approximation of src/opt/bce.py:50-58 for a top-level union."""
    if text == "":
        return 0
    if " | " in text:
        # bce.py recurses on the first ' | ' component.  For the cases here
        # the first component is either a concrete heap/non-heap type or None.
        first = text.split(" | ", 1)[0]
        return bce_ty_heap(first, nonheap)
    return 0 if text in nonheap else 1


def lptr_gate(text: str, nonheap: set[str]) -> bool:
    # Exact current predicate, including the deliberately naive substring
    # checks for "|" and "None" (not a top-level/type-argument-aware parse).
    return (
        bce_ty_heap(text, nonheap) == 1
        and "|" not in text
        and "None" not in text
    )


def scan_unchecked_producers(repo: Path) -> list[tuple[str, int, str]]:
    """Find assignments/construction of index.get.unchecked (producers only)."""
    hits: list[tuple[str, int, str]] = []
    for path in (repo / "src").rglob("*.py"):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for no, line in enumerate(lines, 1):
            if "index.get.unchecked" not in line:
                continue
            is_assignment = re.search(r"\.op\s*=\s*[\"']index\.get\.unchecked[\"']", line)
            is_ir_make = re.search(
                r"ir_make\(\s*[\"']index\.get\.unchecked[\"']", line
            )
            if is_assignment or is_ir_make:
                rel = path.relative_to(repo).as_posix()
                hits.append((rel, no, line.strip()))
    return hits


def main() -> int:
    repo = find_repo_root(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__))
    lptr = (repo / "src" / "opt" / "lptr.py").read_text(encoding="utf-8")
    bce = (repo / "src" / "opt" / "bce.py").read_text(encoding="utf-8")
    nonheap = load_nonheap_names(bce)

    print(f"repo={repo}")
    m = re.search(
        r"if (bce_ty_heap\(f\.slot_tys\[sidx\]\).*?):",
        lptr,
        re.S,
    )
    print("current gate source:")
    print(m.group(1).strip() if m else "  <not found>")
    print()

    cases = [
        ("list[int]", "non-optional concrete container"),
        ("list[int] | None", "canonical optional container"),
        ("None | list[int]", "canonical optional, None first"),
        ("tuple[int, int, None]", "heterogeneous tuple with None element; int indices remain scalar"),
        ("list[None]", "homogeneous None elements; gets are not scalar-int candidates"),
        ("list[int | None]", "nested element union; bce list/tuple gate also rejects"),
        ("str | None", "optional scalar-ish heap type"),
        ("dict[str, list[int]]", "container with nested list arg; no bar at outer level"),
        ("int", "non-heap scalar"),
    ]
    print(f"{'type':28} {'heap':4} {'lptr_eligible':14} note")
    for ty, note in cases:
        heap = bce_ty_heap(ty, nonheap)
        eligible = lptr_gate(ty, nonheap)
        print(f"{ty:28} {heap:<4} {str(eligible):<14} {note}")

    print()
    print("index.get.unchecked producers (src/**):")
    for rel, no, text in scan_unchecked_producers(repo):
        print(f"  {rel}:{no}: {text[:110]}")

    print()
    print("CPython legality of nested None type arguments:")
    g = {"NoneType": type(None)}
    for expr in ("tuple[int, int, None]", "list[None]", "tuple[int, int, NoneType]"):
        try:
            value = eval(expr, {"__builtins__": {}}, g)  # noqa: S307 - literal type expr
            print(f"  {expr} -> {value!r}")
        except Exception as exc:  # noqa: BLE001 - evidence script
            print(f"  {expr} -> ERROR {type(exc).__name__}: {exc}")

    print()
    print(
        "interpretation:\n"
        "  * canonical Optional[T] is T | None (type_rules ann_split_bar / "
        "lower assertions join with ' | '), so the bar clause excludes it.\n"
        "  * tuple[int,int,None] has no outer union bar but contains the literal "
        "substring 'None'; the new clause conservatively skips it even though "
        "constant int indices have int result types.  This is a missed "
        "data-pointer-cache opportunity, not a wrong value or RC defect.\n"
        "  * list[None] is also skipped, but every element get has None type and "
        "lptr only accepts scalar-int gets/sets, so no rewrite/cache is created."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
