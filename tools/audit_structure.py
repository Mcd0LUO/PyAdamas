#!/usr/bin/env python3
"""Report review candidates, never a style gate. Locations use physical fragments."""
import argparse
import ast
from bisect import bisect_right
from collections import Counter
from pathlib import Path

import selfhost_manifest as manifest


def depth(node):
    if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Lambda)):
        return 0
    nested = isinstance(node, (ast.If, ast.For, ast.While, ast.With, ast.Try, ast.Match))
    return int(nested) + max((depth(child) for child in ast.iter_child_nodes(node)), default=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=manifest.GROUPS, action="append")
    parser.add_argument("--list", action="store_true", help="include review locations")
    args = parser.parse_args()
    total = Counter()
    for group in args.group or manifest.GROUPS:
        paths = manifest.group_paths(group)
        starts, pieces, line = [], [], 1
        for path in paths:
            starts.append(line)
            part = manifest.ensure_nl(manifest.read_text(path))
            pieces.append(part)
            line += part.count(chr(10))
        tree = ast.parse("".join(pieces))
        counts = Counter()
        for node in ast.walk(tree):
            reasons = []
            if isinstance(node, ast.FunctionDef):
                counts["functions"] += 1
                size = node.end_lineno - node.lineno + 1
                nesting = max(map(depth, node.body))
                params = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
                width = sum(a.arg not in ("self", "cls") for a in params)
                for label, value, limit in [("lines", size, 100), ("depth", nesting, 5), ("args", width, 8)]:
                    if value > limit:
                        reasons.append(f"{label}={value}")
                        counts[label] += 1
                identifier = node.name
            elif isinstance(node, ast.AnnAssign) and node in tree.body and isinstance(node.value, (ast.List, ast.Dict, ast.Set)):
                counts["globals"] += 1
                identifier = ast.unparse(node.target)
                reasons.append("module container")
            if reasons and args.list:
                idx = bisect_right(starts, node.lineno) - 1
                path = Path(paths[idx]).relative_to(manifest.ROOT)
                print(f"{path}:{node.lineno - starts[idx] + 1} {identifier}", *reasons)
        total.update(counts)
        print(group, dict(counts))
    print("total", dict(total))


if __name__ == "__main__":
    main()
