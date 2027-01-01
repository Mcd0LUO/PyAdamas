"""In-memory desugaring probe for walrus scopes and dataclass aliases.

Runs the read-only frontend shards (parser + desugar + class desugar +
dataclass desugar) inside the host CPython process.  No build, C compilation,
test-suite execution, source edit, or generated binary is involved.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
FRONTEND = ROOT / "src" / "frontend"
SHARED = ROOT / "src" / "shared"
FILES = [
    FRONTEND / "parser.py",
    SHARED / "compare.py",
    SHARED / "number.py",
    FRONTEND / "parse.py",
    FRONTEND / "atom.py",
    FRONTEND / "parser_methods2.py",
    FRONTEND / "parser_main.py",
]
DESUGAR_FILES = [
    FRONTEND / "desugar.py",
    FRONTEND / "class_desugar.py",
    FRONTEND / "desugar_dataclass.py",
]


def load() -> dict[str, object]:
    ns: dict[str, object] = {"__name__": "pa_round2_desugar_probe"}
    ns["len_bytes"] = lambda value: len(value.encode("utf-8"))
    for path in FILES:
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), ns)
    parser_module = types.ModuleType("parser")
    parser_module.__dict__.update(ns)
    sys.modules["parser"] = parser_module
    for path in DESUGAR_FILES:
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), ns)
    return ns


def walk(node: object):
    if node is None or not hasattr(node, "kind"):
        return
    yield node
    for child in getattr(node, "kids", []) or []:
        yield from walk(child)
    for group in getattr(node, "groups", []) or []:
        for child in getattr(group, "kids", []) or []:
            yield from walk(child)
    for child in getattr(node, "dec_exprs", []) or []:
        yield from walk(child)


def heads(mod: object, predicate) -> list[str]:
    return [str(n.head) for n in walk(mod) if predicate(n)]


def first_class(mod: object):
    for n in walk(mod):
        if getattr(n, "kind", "") == "CLASSDEF":
            return n
    return None


def func_heads(cls) -> list[str]:
    out = []
    for n in getattr(cls, "kids", []) or []:
        if getattr(n, "kind", "") == "FUNCDEF":
            out.append(str(n.head))
    return out


def find_paths(node, predicate, path=()):
    if node is None or not hasattr(node, "kind"):
        return
    next_path = path + (node,)
    if predicate(node):
        yield next_path
    for child in getattr(node, "kids", []) or []:
        yield from find_paths(child, predicate, next_path)
    for group in getattr(node, "groups", []) or []:
        for child in getattr(group, "kids", []) or []:
            yield from find_paths(child, predicate, next_path)
    for child in getattr(node, "dec_exprs", []) or []:
        yield from find_paths(child, predicate, next_path)


def print_scope_locations(mod) -> None:
    for target in ("Nonlocal y", "Global y", "AnnAssign"):
        paths = list(find_paths(
            mod,
            lambda n, t=target: str(getattr(n, "head", "")) == t or t == "AnnAssign" and getattr(n, "head", "") == "AnnAssign",
        ))
        print(f"locations {target}: {len(paths)}")
        for path in paths[:3]:
            funcs = [str(n.head) for n in path if getattr(n, "kind", "") == "FUNCDEF"]
            print("  funcs=", funcs[-2:])


def print_imports(mod) -> None:
    for n in walk(mod):
        if str(getattr(n, "head", "")).startswith("Import"):
            print("import labels=", getattr(n, "labels", None),
                  "imp_names=", getattr(n, "imp_names", None))


def main() -> int:
    print(f"host={sys.version.split()[0]}")
    ns = load()
    parse_source = ns["parse_source"]
    desugar_module = ns["desugar_module"]

    def run(name: str, source: str, dc: int = 0) -> None:
        print(f"\n== {name} (dc={dc}) ==")
        try:
            mod = parse_source(source)
            desugar_module(mod, dc)
        except Exception as exc:  # noqa: BLE001 - diagnostic boundary
            print(f"[EXC {type(exc).__name__}] {exc}")
            return
        named = heads(mod, lambda n: "NamedExpr" in str(getattr(n, "head", "")))
        nonlocal_ = heads(mod, lambda n: str(getattr(n, "head", "")).startswith("Nonlocal "))
        global_ = heads(mod, lambda n: str(getattr(n, "head", "")).startswith("Global "))
        anns = heads(mod, lambda n: str(getattr(n, "head", "")) == "AnnAssign")
        imports = heads(mod, lambda n: str(getattr(n, "head", "")).startswith("Import"))
        print(f"NamedExpr={len(named)} Nonlocal={nonlocal_} Global={global_}")
        print(f"AnnAssign={len(anns)} ImportHeads={imports}")
        if "walrus" in name:
            print_scope_locations(mod)
        if "dataclass" in name:
            print_imports(mod)
        cls = first_class(mod)
        if cls is not None:
            print(f"class={cls.head} funcs={func_heads(cls)}")
            for n in walk(cls):
                if getattr(n, "kind", "") == "FUNCDEF" and "__init__" in str(n.head):
                    body = []
                    for g in getattr(n, "groups", []):
                        if getattr(g, "label", "") == "body:":
                            body.extend(str(getattr(c, "head", "")) for c in g.kids)
                    print("init body heads:", body)

    run(
        "function gen walrus",
        "def f():\n"
        "    y = 9\n"
        "    g = (y := v * 2 for v in [1, 2, 3])\n"
        "    return list(g)\n",
    )
    run(
        "class-body gen walrus",
        "class C:\n"
        "    g = (y := i for i in range(2))\n",
    )
    run(
        "nested generator walrus",
        "def f():\n"
        "    y = -1\n"
        "    g = list((((y := v) for v in row) for row in [[1], [2]]))\n"
        "    return y\n",
    )
    run(
        "dataclass field alias dc0",
        "from dataclasses import dataclass, field as f, asdict as ad\n"
        "@dataclass\n"
        "class C:\n"
        "    x: int = f(default=3)\n"
        "    y: int = f(default_factory=list)\n"
        "z = ad(C(1))\n",
        dc=0,
    )
    run(
        "dataclass field alias shadowed dc1",
        "from dataclasses import dataclass, field as f\n"
        "def f(default):\n"
        "    return default\n"
        "@dataclass\n"
        "class C:\n"
        "    x: int = f(default=3)\n",
        dc=1,
    )
    run(
        "dataclass post_init literal default dc0",
        "from dataclasses import dataclass\n"
        "@dataclass\n"
        "class C:\n"
        "    x: int\n"
        "    y: int = 3\n"
        "    def __post_init__(self):\n"
        "        self.x += 1\n",
        dc=0,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
