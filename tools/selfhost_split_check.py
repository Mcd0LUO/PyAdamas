#!/usr/bin/env python3
"""Static contract checks for concatenated compiler source shards.

All harnesses read concatenation order from ``tools/selfhost_manifest.py``.
This tool does not build or depend on a git baseline; it validates:
  1) Line limit: every shard is <= 1200 lines.
  2) Header hygiene: no legacy R43-SPLIT-HEADER or R39-SPLIT-HEADER markers remain.
  3) Concatenation: joining shards in manifest order yields valid Python with
     no duplicate top-level declarations.

Usage: python3 tools/selfhost_split_check.py [--quiet]
Exit codes: 0 = pass; 1 = contract failure; 2 = missing file/environment error.
"""
import argparse
import ast
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from compiler_layout import source_path
from selfhost_manifest import group_files

FILE_LIMIT = 1200
LEGACY_MARKERS = ("R43-SPLIT-HEADER", "R39-SPLIT-HEADER")

# Display name -> manifest group name (single-file groups are covered by check_size.sh).
CHECK_GROUPS = (
    ("parser", "parser"),
    ("desugar", "desugar"),
    ("typecheck", "typecheck"),
    ("asm", "asm"),
    ("lower", "lower"),
    ("pa_compiler", "pc"),
)


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def sha256(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def top_names(text):
    tree = ast.parse(text)
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.append(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append(node.target.id)
    return names


def check_group(label, group):
    lines = []
    err_lines = []
    bad = 0
    parts = group_files(group)
    lines.append("== " + label + " ==")
    lines.append("%-22s %6s  %-16s %s" % ("part", "lines", "sha256[:16]", "status"))
    cat = []
    total = 0
    for name in parts:
        path = source_path(name)
        if not os.path.isfile(path):
            err_lines.append("FAIL: missing " + path)
            return lines, err_lines, 0, 2
        text = read_text(path)
        nl = len(text.splitlines())
        total += nl
        legacy = [m for m in LEGACY_MARKERS if m in text]
        tag = "OK" if not legacy else "LEGACY-MARKER"
        tag += "/<=%d" % FILE_LIMIT if nl <= FILE_LIMIT else "/OVER-LIMIT"
        lines.append("%-22s %6d  %-16s %s" % (name, nl, sha256(text)[:16], tag))
        if legacy or nl > FILE_LIMIT:
            bad += 1
        cat.append(text)
    rebuilt = "".join(cat)
    try:
        names = top_names(rebuilt)
        seen = set()
        dups = []
        for n in names:
            if n in seen:
                if n not in dups:
                    dups.append(n)
            else:
                seen.add(n)
        if dups:
            bad += 1
            lines.append("  FAIL: duplicate top-level names: " + ", ".join(sorted(dups)))
        else:
            lines.append("  top-level declarations: %d, unique" % len(names))
    except SyntaxError as e:
        bad += 1
        lines.append("  FAIL: concatenated source syntax error: " + str(e))
    lines.append("  parts=%d lines=%d" % (len(parts), total))
    lines.append("")
    return lines, err_lines, bad, 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", action="store_true", help="Print only failures and summary")
    args = ap.parse_args()
    bad = 0
    for label, group in CHECK_GROUPS:
        lines, err_lines, gbad, fatal_rc = check_group(label, group)
        if fatal_rc:
            for el in err_lines:
                print(el, file=sys.stderr)
            return fatal_rc
        if not args.quiet or gbad:
            for ln in lines:
                print(ln)
        for el in err_lines:
            print(el, file=sys.stderr)
        bad += gbad
    if bad:
        print("selfhost_split_check: FAIL (%d)" % bad, file=sys.stderr)
        return 1
    print("selfhost_split_check: OK (%d groups: line limit + syntax + unique top-level names)" % len(CHECK_GROUPS))
    return 0


if __name__ == '__main__':
    sys.exit(main())
