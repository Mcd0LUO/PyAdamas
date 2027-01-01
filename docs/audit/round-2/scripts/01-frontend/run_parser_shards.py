"""In-memory parser-shard behavior probe for the round-2 frontend audit.

The current frontend files are self-host shards concatenated by
tools/selfhost_manifest.py.  This script execs only those read-only source
texts into an isolated namespace and calls parse_source(); it does not build,
compile to C, run a PyAdamas binary, write into the repository, or import any
generated artifact.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
FRONTEND = ROOT / "src" / "frontend"
SHARED = ROOT / "src" / "shared"
ORDER = [
    (FRONTEND / "parser.py", None),
    (SHARED / "compare.py", None),
    (SHARED / "number.py", None),
    (FRONTEND / "parse.py", None),
    (FRONTEND / "atom.py", None),
    (FRONTEND / "parser_methods2.py", None),
    (FRONTEND / "parser_main.py", None),
]


def load_parser() -> dict[str, object]:
    ns: dict[str, object] = {"__name__": "pa_round2_probe"}
    for path, _ in ORDER:
        text = path.read_text(encoding="utf-8")
        exec(compile(text, str(path), "exec"), ns)
    return ns


def node_summary(node: object, depth: int = 0, seen: set[int] | None = None) -> str:
    if seen is None:
        seen = set()
    if node is None or not hasattr(node, "kind"):
        return repr(node)
    ident = id(node)
    if ident in seen or depth > 4:
        return "..."
    seen.add(ident)
    kind = getattr(node, "kind", "?")
    head = getattr(node, "head", "")
    label = f"{kind}:{head}" if head else kind
    kids = getattr(node, "kids", []) or []
    groups = getattr(node, "groups", []) or []
    parts = [label]
    for child in kids[:4]:
        parts.append(node_summary(child, depth + 1, seen))
    for group in groups[:4]:
        glabel = getattr(group, "label", "?")
        gkids = getattr(group, "kids", []) or []
        parts.append(f"{glabel}=[{', '.join(node_summary(c, depth + 2, seen) for c in gkids[:3])}]")
    return " ".join(parts)


def main() -> int:
    print(f"host={sys.version.split()[0]} root={ROOT}")
    ns = load_parser()
    # The self-host runtime injects len_bytes(); the parser only needs UTF-8
    # byte length here to decide whether escape decoding has non-ASCII chars.
    ns["len_bytes"] = lambda value: len(value.encode("utf-8"))
    parse_source = ns["parse_source"]

    cases: list[tuple[str, str]] = [
        ("bytes octal 777", "x = b'\\777'\n"),
        ("bytes unicode escape", "x = b'\\u00e9'\n"),
        ("prefix fb", 'x = fb"a{b}"\n'),
        ("prefix fu", 'x = fu"a{b}"\n'),
        ("prefix rf", 'x = rf"a{b}"\n'),
        ("prefix t (PyAdamas extension)", 'x = t"a{b}"\n'),
        ("prefix tr", 'x = tr"a{b}"\n'),
        ("prefix tf", 'x = tf"a{b}"\n'),
        ("EOF backslash LF", "x = 1 + \\\n"),
        ("EOF backslash CR", "x = 1 + \\\r"),
        ("walrus starred unparenthesized", "f(*x := [1])\n"),
        ("walrus starred parenthesized", "f(*(x := [1]))\n"),
        ("walrus comp iter parens", "[z for z in (y := [1, 2])]\n"),
        ("walrus nested for iter", "[z for a in [1] for z in (y := [2])]\n"),
        ("walrus comp if", "[z for z in [1] if (y := z)]\n"),
        ("class-body gen walrus", "class C:\n    g = (y := i for i in range(2))\n"),
        ("class-body list walrus", "class C:\n    g = [(y := i) for i in range(2)]\n"),
        ("with complex target", "with cm()[0] as x:\n    pass\n"),
        ("dataclass aliased imports",
         "from dataclasses import dataclass, field as f, asdict as ad\n"
         "@dataclass\n"
         "class C:\n"
         "    x: int = f(default=1)\n"),
        ("dataclass field compare",
         "from dataclasses import dataclass, field\n"
         "@dataclass\n"
         "class C:\n"
         "    x: int = field(default=1, compare=False)\n"),
        ("dataclass init false",
         "from dataclasses import dataclass\n"
         "@dataclass(init=False)\n"
         "class C:\n"
         "    x: int\n"),
    ]

    for n in (198, 199, 200, 201, 249, 250):
        cases.append((f"paren depth {n}", "x = " + "(" * n + "1" + ")" * n + "\n"))
        cases.append((f"call depth {n}", "x = " + "f(" * n + "1" + ")" * n + "\n"))

    for name, src in cases:
        try:
            mod = parse_source(src)
            print(f"[ACCEPT] {name}: {node_summary(mod)}")
        except RecursionError as exc:
            print(f"[RECURSION] {name}: {exc}")
        except (ValueError, IndexError, KeyError, TypeError) as exc:
            print(f"[REJECT {type(exc).__name__}] {name}: {exc}")
        except Exception as exc:  # noqa: BLE001 - diagnostic only
            print(f"[OTHER {type(exc).__name__}] {name}: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
