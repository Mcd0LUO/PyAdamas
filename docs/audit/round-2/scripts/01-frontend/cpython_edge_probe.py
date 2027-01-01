"""Read-only CPython semantics probes for PyAdamas round-2 frontend audit.

This script only uses the host CPython standard library and evaluates small
syntax/scope snippets.  It does not import or execute PyAdamas build artifacts.
Output is intended as evidence for docs/audit/round-2/01-frontend.md.
"""
from __future__ import annotations

import sys
import warnings


def syntax(name: str, source: str) -> None:
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            compile(source, f"<{name}>", "exec")
        msgs = "; ".join(f"{w.category.__name__}: {w.message}" for w in caught)
        print(f"[OK]   {name}: compile accepted" + (f" | {msgs}" if msgs else ""))
    except SyntaxError as exc:
        print(f"[SYN]  {name}: {exc.msg} (line={exc.lineno}, offset={exc.offset})")
    except Exception as exc:  # pragma: no cover - diagnostic only
        print(f"[ERR]  {name}: {type(exc).__name__}: {exc}")


def runtime(name: str, source: str) -> None:
    try:
        ns: dict[str, object] = {}
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            exec(compile(source, f"<{name}>", "exec"), ns)
        msgs = "; ".join(f"{w.category.__name__}: {w.message}" for w in caught)
        print(f"[RUN]  {name}: {ns.get('out')!r}" + (f" | {msgs}" if msgs else ""))
    except Exception as exc:
        print(f"[RUN-ERR] {name}: {type(exc).__name__}: {exc}")


def main() -> None:
    print(f"python={sys.version.split()[0]}")

    print("\n-- string prefixes --")
    prefixes = [
        "r", "u", "b", "f", "t",
        "br", "rb", "fr", "rf", "tr", "rt",
        "fb", "fu", "bf", "bu", "uf", "ur", "ru",
        "ft", "tf", "bt", "tb", "ut", "tu", "frt", "rft",
    ]
    for pfx in prefixes:
        syntax(f"prefix {pfx!r}", f"x = {pfx}\"a{{1}}\"\n")

    print("\n-- byte escapes --")
    syntax("bytes octal 777", "x = b'\\777'\n")
    syntax("bytes unicode escape", "x = b'\\u00e9'\n")
    runtime("bytes octal 777 value", "out = b'\\777'")
    runtime("bytes unicode escape value", "out = b'\\u00e9'")

    print("\n-- walrus parser restrictions --")
    syntax("starred unparenthesized", "f(*x := [1])\n")
    syntax("starred parenthesized", "f(*(x := [1]))\n")
    syntax("outer comp iter parenthesized", "[z for z in (y := [1])]\n")
    syntax("outer comp iter unparenthesized", "[z for z in y := [1]]\n")
    syntax("nested for iter parenthesized", "[z for a in [1] for z in (y := [2])]\n")
    syntax("walrus in if condition", "[z for z in [1] if (y := z)]\n")

    print("\n-- walrus scopes --")
    runtime(
        "function generator element",
        "def f():\n"
        "    g = (y := v * 2 for v in [1, 2, 3])\n"
        "    list(g)\n"
        "    return y\n"
        "out = f()",
    )
    runtime(
        "nested list comp element",
        "def f():\n"
        "    y = -1\n"
        "    [[(y := v) for v in row] for row in [[1, 2], [3]]]\n"
        "    return y\n"
        "out = f()",
    )
    runtime(
        "nested generator element",
        "def f():\n"
        "    y = -1\n"
        "    list((((y := v) for v in row) for row in [[1, 2], [3]]))\n"
        "    return y\n"
        "out = f()",
    )
    syntax(
        "class-body generator walrus",
        "class C:\n"
        "    g = (y := i for i in range(2))\n",
    )
    syntax(
        "class-body list-comp walrus",
        "class C:\n"
        "    g = [(y := i) for i in range(2)]\n",
    )

    print("\n-- EOF line continuation --")
    syntax("backslash EOF", "x = 1 + \\\n")
    syntax("backslash CR EOF", "x = 1 + \\\r")

    print("\n-- deep nesting (parser acceptance) --")
    for n in (50, 100, 150, 200, 250, 300, 500):
        syntax(f"parens depth {n}", "x = " + "(" * n + "1" + ")" * n + "\n")
        syntax(f"calls depth {n}", "x = " + "f(" * n + "1" + ")" * n + "\n")
        if n in (100, 200, 300):
            lines = ["if True:"] * n
            # Each nested if needs an indented body; use a compact one-line suite.
            source = "\n".join(" " * (4 * i) + "if True: x = 1" for i in range(n))
            syntax(f"nested if depth {n}", source + "\n")

    print("\n-- dataclass semantics (host CPython) --")
    runtime(
        "frozen assignment",
        "from dataclasses import dataclass, FrozenInstanceError\n"
        "@dataclass(frozen=True)\n"
        "class C:\n"
        "    x: int\n"
        "try:\n"
        "    C(1).x = 2\n"
        "    out = 'assigned'\n"
        "except FrozenInstanceError:\n"
        "    out = 'FrozenInstanceError'\n",
    )
    syntax(
        "dataclass init=False",
        "from dataclasses import dataclass\n"
        "@dataclass(init=False)\n"
        "class C:\n"
        "    x: int\n",
    )
    syntax(
        "dataclass field compare=False",
        "from dataclasses import dataclass, field\n"
        "@dataclass\n"
        "class C:\n"
        "    x: int = field(default=1, compare=False)\n",
    )


if __name__ == "__main__":
    main()
