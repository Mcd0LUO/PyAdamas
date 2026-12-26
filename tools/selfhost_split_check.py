#!/usr/bin/env python3
"""tools/selfhost_split_check.py —— 自举源分片契约校验。

所有 harness 经 tools/selfhost_manifest.py 取拼接顺序；本工具不构建、不依赖
git 基线，只做静态检查：
  1) 顺序契约：分片头部有 R43-SPLIT-HEADER 块且含「顺序契约：」；
  2) 行数硬限：每片 <= 1200 行，且不含旧 R39 头；
  3) 拼接：按 manifest 顺序剥头拼接后是合法 Python，且顶层声明不重名。

用法：python3 tools/selfhost_split_check.py [--quiet]
退出码：0 = 通过；1 = 契约不满足；2 = 环境/文件缺失。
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

R43_START = "# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──"
R43_END = "# ── R43-SPLIT-HEADER 结束 ──"
R39_START = "# ── R39-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──"
R39_END = "# ── R39-SPLIT-HEADER 结束 ──"

# 显示名 -> manifest 组名；只校验 R43 拆分组（其余单文件组由 check_size.sh 覆盖）。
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


def strip_headers(text):
    """剥离所有 R43/R39 段头块；返回 (body, r43数, r39数, 是否结构良好, 契约行数)。"""
    lines = text.splitlines(keepends=True)
    body = []
    inside = False
    cur = ""
    n43 = 0
    n39 = 0
    starts = 0
    ends = 0
    contract = 0
    bad = ""
    for ln in lines:
        s = ln.strip()
        if not inside and (s == R43_START or s == R39_START):
            inside = True
            cur = "r43" if s == R43_START else "r39"
            if cur == "r43":
                n43 += 1
            else:
                n39 += 1
            starts += 1
            continue
        if inside and (s == R43_END or s == R39_END):
            expect = R43_END if cur == "r43" else R39_END
            if s != expect:
                bad = "头块开始/结束标记不配对"
            inside = False
            ends += 1
            continue
        if inside:
            if "顺序契约：" in s:
                contract += 1
            continue
        body.append(ln)
    if inside:
        return "".join(body), n43, n39, False, contract
    return "".join(body), n43, n39, (bad == "" and starts == ends), contract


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
    lines.append("%-22s %6s  %-16s %s" % ("part", "lines", "sha256[:16]", "header/契约/行限"))
    cat = []
    total = 0
    for name in parts:
        path = source_path(name)
        if not os.path.isfile(path):
            err_lines.append("FAIL: missing " + path)
            return lines, err_lines, 0, 2
        text = read_text(path)
        body, n43, n39, hdr_ok, contract = strip_headers(text)
        nl = len(text.splitlines())
        total += nl
        tag = "OK" if hdr_ok else "BAD-HEADER"
        tag += "/契约OK" if contract == 1 else "/缺顺序契约"
        tag += "/<=%d" % FILE_LIMIT if nl <= FILE_LIMIT else "/超行限"
        lines.append("%-22s %6d  %-16s %s" % (name, nl, sha256(body)[:16], tag))
        if not hdr_ok or contract != 1 or nl > FILE_LIMIT or n39 != 0:
            bad += 1
        cat.append(body)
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
            lines.append("  顶层声明: %d 个，无重名" % len(names))
    except SyntaxError as e:
        bad += 1
        lines.append("  FAIL: concatenated source syntax error: " + str(e))
    lines.append("  parts=%d lines=%d" % (len(parts), total))
    lines.append("")
    return lines, err_lines, bad, 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", action="store_true", help="只打印失败详情与最终结论")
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
    print("selfhost_split_check: OK（%d 组顺序契约 + 行限 + 顶层声明无重复）" % len(CHECK_GROUPS))
    return 0


if __name__ == '__main__':
    sys.exit(main())
