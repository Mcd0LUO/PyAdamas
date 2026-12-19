#!/usr/bin/env python3
"""tools/selfhost_gap_census.py —— 自举源码 vs pa_compiler native 子集的静态缺口普查。

只做静态计数（CPython ast），不参与任何判定；用于把「编译 lexer.py 还差什么」
量化成可复现的数字。口径说明：
  * supported: 本子集已支持的构造（R33 后）；unsupported: 仍需补的。
  * Subscript/Slice 无法静态区分 str/list（由从哪里来），按全部计数给出上界。
  * Annotation 按文本分类：int/float/str/bool/None/list[int]/list[float]/list[str]/
    list[bool]/dict[...] 之外全部记为 unsup（R36：float 与 list[float] 已进 canonical）。
  * R37：`import sys` / ord / chr / str 下标与切片 / BoolOp 值语义已进 canonical，
    Import 节点里 `import sys` 单列 import_sys（其余 import 仍记 node:Import）。

用法: python3 tools/selfhost_gap_census.py [selfhost/lexer.py ...]
"""
import ast
import sys
import collections

SUP_ANNOT = {"int", "float", "str", "bool", "None", "list[int]", "list[float]", "list[str]",
             "list[bool]", "dict[str, str]", "dict[str, int]", "dict[str, bool]" }
SUP_METHODS = {
    "append", "join", "find", "rfind", "startswith", "endswith", "isdigit",
    "isalpha", "isspace", "isalnum", "isupper", "islower", "isascii", "upper",
    "lower", "capitalize", "title", "strip", "lstrip", "rstrip", "split",
    "splitlines", "replace", "removeprefix", "removesuffix", "count",
    "read", "readline", "write", "close", "flush",
}
SUP_BUILTINS = {"print", "len", "str", "int", "float", "ord", "chr", "open", "range"}


def ann_text(node):
    try:
        return ast.unparse(node)
    except Exception:
        return "<?>"


def main():
    paths = sys.argv[1:] or ["src/frontend/lexer.py"]
    total = collections.Counter()
    for path in paths:
        with open(path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), path)
        c = collections.Counter()
        for n in ast.walk(tree):
            t = type(n).__name__
            if t in ("ClassDef", "Try", "Raise", "Lambda", "JoinedStr", "Dict",
                     "Set", "Tuple", "GeneratorExp", "ListComp", "DictComp",
                     "SetComp", "Yield", "With", "Match", "Global", "Nonlocal",
                     "Delete", "Assert", "Await", "AsyncFunctionDef"):
                c["node:" + t] += 1
            if isinstance(n, ast.Import):
                if [a.name for a in n.names] == ["sys"]:
                    c["import_sys"] += 1
                else:
                    c["node:Import"] += len(n.names)
            if isinstance(n, ast.ImportFrom):
                c["node:ImportFrom"] += 1
            if isinstance(n, ast.Subscript):
                c["node:Subscript"] += 1
            if isinstance(n, ast.Slice):
                c["node:Slice"] += 1 if n.lower is not None else 0
                c["node:SliceStep"] += 1 if n.step is not None else 0
            if isinstance(n, ast.Call):
                fn = n.func
                if isinstance(fn, ast.Name):
                    if fn.id in SUP_BUILTINS:
                        c["call:" + fn.id] += 1
                    else:
                        c["call:user_or_unsup"] += 1
                elif isinstance(fn, ast.Attribute):
                    if fn.attr in SUP_METHODS:
                        c["method:" + fn.attr] += 1
                    else:
                        c["method:UNSUP:" + fn.attr] += 1
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                c["func"] += 1
                for a in list(n.args.args) + list(n.args.kwonlyargs):
                    if a is not None:
                        txt = ann_text(a.annotation) if a.annotation else "<none>"
                        c["ann_ok" if txt in SUP_ANNOT else "ann_unsup"] += 1
                if n.returns is not None:
                    txt = ann_text(n.returns)
                    c["ret_ok" if txt in SUP_ANNOT else "ret_unsup"] += 1
            if isinstance(n, ast.AnnAssign):
                txt = ann_text(n.annotation)
                c["ann_ok" if txt in SUP_ANNOT else "ann_unsup"] += 1
            if isinstance(n, ast.BoolOp):
                c["node:BoolOp"] += 1
            if isinstance(n, ast.Compare):
                c["cmp_chain" if len(n.ops) > 1 else "cmp_simple"] += 1
            if isinstance(n, ast.Constant) and isinstance(n.value, bytes):
                c["node:BytesConst"] += 1
            if isinstance(n, ast.Starred):
                c["node:Starred"] += 1
            if isinstance(n, ast.IfExp):
                c["node:IfExp"] += 1
            if isinstance(n, ast.FormattedValue):
                c["node:fstring_value"] += 1
        for k, v in sorted(c.items()):
            print(f"{path}\t{k}\t{v}")
            total[k] += v
        print(f"{path}\tTOTAL_NODES\t{sum(1 for _ in ast.walk(tree))}")
    if len(paths) > 1:
        print("-- total --")
        for k, v in sorted(total.items()):
            print(f"TOTAL\t{k}\t{v}")


if __name__ == "__main__":
    main()
