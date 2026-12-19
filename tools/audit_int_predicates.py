#!/usr/bin/env python3
"""Report potential boolean int returns, not automatic conversion targets."""
import argparse
import ast
from collections import Counter

import selfhost_manifest as manifest


class ReturnValues(ast.NodeVisitor):
    def __init__(self):
        self.values = []

    def visit_Return(self, node):
        self.values.append(node.value)

    def visit_FunctionDef(self, node):
        pass  # Nested scopes are counted separately.

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef


def literal_flag(value):
    if isinstance(value, ast.IfExp):
        return literal_flag(value.body) and literal_flag(value.orelse)
    return isinstance(value, ast.Constant) and type(value.value) is int and value.value in (0, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="show functions to review")
    args = parser.parse_args()
    total = Counter()
    for group in manifest.GROUPS:
        tree = ast.parse(manifest.group_text(group, standalone=False))
        counts = Counter()
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not isinstance(fn.returns, ast.Name) or fn.returns.id not in ("int", "bool"):
                continue
            counts[fn.returns.id] += 1
            if fn.returns.id != "int":
                continue
            returns = ReturnValues()
            for stmt in fn.body:
                returns.visit(stmt)
            if returns.values and all(map(literal_flag, returns.values)):
                counts["candidates"] += 1
                if args.list:
                    print(f"  {group}:{fn.lineno} {fn.name}")
        total.update(counts)
        print(f"{group:10} int={counts['int']:4} bool={counts['bool']:4} candidates={counts['candidates']:4}")
    print("total", dict(total))


if __name__ == "__main__":
    main()
