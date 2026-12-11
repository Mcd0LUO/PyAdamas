#!/usr/bin/env python3
"""tools/selfhost_splice.py -- R37 stage1 前端拼接 harness（lexer/parser/desugar -> 单文件 L0..L3）。

子命令：
  gen      生成 L0/L1/L2/L3 单文件 + 每层 driver + 改名/校验清单（不调用 stage0）
  stage1   分层 stage1 验收（tools/selfhost_stage1_frontend.sh 的实体）：
           a) stage0 编 L0..L3 基线，tests/run 全语料 tokens/ast 对拍；
           b) pa_compiler canonical 逐层尝试，记录 accept / 首个错误；
           c) 被接受的层自动组装/链接其产物，跑该层驱动模式的全语料对拍；
           d) 输出 JSON + markdown 报告（含 G1..G20 缺口清单对接）。

设计（详见 docs/arch/87-r37-splice.md）：
  * 不改 selfhost/*.py：拼合/改名/派生 driver 全部在 work 目录生成。
  * 改名确定性：按逆拼接顺序分配顶层名字（依赖方先占名字：desugar -> parser -> lexer），
    冲突方按 <name>_<tag> / <Tag><Name> 规则改名；每层独立分配，driver 用
    @module.name@ 占位符解析到该层最终名字。
  * 4 个顶层重名：Lexer/read_source/utf8_char 用改名解决；main 用入口尾裁剪解决
    （--mains keep 可切换为改名，用于验证改名器本身）。
  * 每次改名都做 AST + token 双校验：改名后 AST 反变换回去必须与原文 AST 相同；
    token 序列除被改名的 NAME 外必须逐 token 相同。
  * 正确性优先：stage0 基线必须 100%（L0 tokens / L2 ast / L3 tokens+ast；
    L1 是裸 ast 层，desugar-scope 的 53 例差异是预期）。
"""
import argparse
import ast
import collections
import concurrent.futures
import glob
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SELFHOST = os.path.join(ROOT, "selfhost")
TOOLS = os.path.join(ROOT, "tools")
CORPUS_DIR = os.path.join(ROOT, "tests", "run")
NL = chr(10)
Q = chr(34)


class SpliceError(Exception):
    pass


# ---- 基础工具 ----

def read_text(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def write_text(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)


def sha16(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def run_bytes(cmd, timeout=300, cwd=None):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=cwd)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, b"", b"timeout"
    except FileNotFoundError as e:
        return 127, b"", str(e).encode("utf-8", "replace")


def dec(data):
    return data.decode("utf-8", "replace")


def first_err(stderr, prefix=""):
    for ln in dec(stderr).split(NL):
        s = ln.strip()
        if not s or s.startswith("stats "):
            continue
        if prefix and s.startswith(prefix):
            s = s[len(prefix):]
        return s
    return ""


def ensure_nl(text):
    if text and not text.endswith(NL):
        return text + NL
    return text


def say(text=""):
    print(text)


def iso_now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


# ---- 模块 / 层 / driver 规格 ----

MODULES = collections.OrderedDict([
    ("lexer", dict(file="lexer.py", tag="tok",
                   desc="独立词法模块（read_source / utf8_char / Lexer）")),
    ("parser", dict(file="parser.py", tag="psr",
                    desc="语法模块（内置 Tok/Lexer + parser + ast dump）")),
    ("desugar", dict(file="desugar.py", tag="dsg",
                     desc="脱糖遍（from parser import 8 个名字）")),
])

DRIVERS = collections.OrderedDict([
    ("tokens", dict(
        modes=[("tokens", [])],
        lines=[
            "",
            "def main() -> int:",
            "    args: list[str] = sys.argv",
            "    if len(args) < 2:",
            "        return 2",
            "    lx: @lexer.Lexer@ = @lexer.Lexer@(@lexer.read_source@(args[1]))",
            "    lx.run()",
            "    sys.stdout.write(" + Q + Q + ".join(lx.out))",
            "    return 0",
            "sys.exit(main())",
        ])),
    ("ast_raw", dict(
        modes=[("ast_raw", [])],
        lines=[
            "",
            "def main() -> int:",
            "    args: list[str] = sys.argv",
            "    if len(args) < 2:",
            "        return 2",
            "    mod: @parser.Node@ = @parser.parse_source@(@parser.read_source@(args[1]))",
            "    @parser.dump_module@(mod)",
            "    return 0",
            "sys.exit(main())",
        ])),
    ("ast", dict(
        modes=[("ast", [])],
        lines=[
            "",
            "def main() -> int:",
            "    args: list[str] = sys.argv",
            "    if len(args) < 2:",
            "        return 2",
            "    mod: @parser.Node@ = @parser.parse_source@(@parser.read_source@(args[1]))",
            "    @desugar.desugar_module@(mod)",
            "    @parser.dump_module@(mod)",
            "    return 0",
            "sys.exit(main())",
        ])),
    ("dual", dict(
        modes=[("tokens", ["tokens"]), ("ast", ["ast"])],
        lines=[
            "",
            "def main() -> int:",
            "    args: list[str] = sys.argv",
            "    if len(args) < 3:",
            "        return 2",
            "    if args[1] == " + Q + "tokens" + Q + ":",
            "        lx: @lexer.Lexer@ = @lexer.Lexer@(@lexer.read_source@(args[2]))",
            "        lx.run()",
            "        sys.stdout.write(" + Q + Q + ".join(lx.out))",
            "        return 0",
            "    mod: @parser.Node@ = @parser.parse_source@(@parser.read_source@(args[2]))",
            "    @desugar.desugar_module@(mod)",
            "    @parser.dump_module@(mod)",
            "    return 0",
            "sys.exit(main())",
        ])),
])

MODE_META = collections.OrderedDict([
    ("tokens", dict(ref="tokens", semantic=True,
                    note="stage0 tokens 逐字节")),
    ("ast_raw", dict(ref="ast", semantic=False,
                     note="裸 ast（无 desugar）：desugar-scope 差异为预期")),
    ("ast", dict(ref="ast", semantic=True,
                 note="stage0 ast 逐字节")),
])

LAYERS = collections.OrderedDict([
    ("L0_lexer", dict(modules=["lexer"], driver="tokens",
                      desc="lexer + tokens driver")),
    ("L1_parser", dict(modules=["parser"], driver="ast_raw",
                       desc="裸 parser + raw ast driver（无 desugar）")),
    ("L2_frontend", dict(modules=["parser", "desugar"], driver="ast",
                         desc="parser+desugar + ast driver")),
    ("L3_full", dict(modules=["lexer", "parser", "desugar"], driver="dual",
                     desc="全前端（lexer 改名）+ 双模 driver")),
])


def layer_modes(layer_key):
    return DRIVERS[LAYERS[layer_key]["driver"]]["modes"]


# ---- AST 小工具 ----

def top_name_list(tree):
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.append(node.name)
        elif isinstance(node, ast.ClassDef):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            for tg in node.targets:
                collect_target_names(tg, names)
        elif isinstance(node, ast.AnnAssign):
            collect_target_names(node.target, names)
    return names


def collect_target_names(tg, out):
    if isinstance(tg, ast.Name):
        out.append(tg.id)
    elif isinstance(tg, (ast.Tuple, ast.List)):
        for e in tg.elts:
            collect_target_names(e, out)
    elif isinstance(tg, ast.Starred):
        collect_target_names(tg.value, out)


def collect_tops(tree):
    """顶层绑定名 -> {kind, line}（按源码顺序）。"""
    tops = collections.OrderedDict()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            tops[node.name] = dict(kind="def", line=node.lineno)
        elif isinstance(node, ast.ClassDef):
            tops[node.name] = dict(kind="class", line=node.lineno)
        elif isinstance(node, ast.Assign):
            tmp = []
            for tg in node.targets:
                collect_target_names(tg, tmp)
            for nm in tmp:
                tops[nm] = dict(kind="global", line=node.lineno)
        elif isinstance(node, ast.AnnAssign):
            tmp = []
            collect_target_names(node.target, tmp)
            for nm in tmp:
                tops[nm] = dict(kind="global", line=node.lineno)
    return tops


def collect_identifiers(tree):
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            ids.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            ids.add(node.name)
        elif isinstance(node, ast.arg):
            ids.add(node.arg)
        elif isinstance(node, ast.Global):
            ids.update(node.names)
        elif isinstance(node, ast.Nonlocal):
            ids.update(node.names)
        elif isinstance(node, ast.keyword) and node.arg:
            ids.add(node.arg)
    return ids


# ---- 入口尾裁剪（第 4 个顶层重名 main 的解法之一）----

def check_entry_tail(nodes, where):
    for node in nodes:
        ok = False
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            ok = True
        if isinstance(node, ast.If):
            ok = True
        if not ok:
            raise SpliceError("trim_entry: unexpected top-level statement after main in " + where +
                              ": " + type(node).__name__)


def trim_entry(text, where):
    """裁掉模块尾部的 def main 及其后的入口调用（默认 L0..L3 口径）。"""
    tree = ast.parse(text)
    idx = -1
    for i, node in enumerate(tree.body):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "main":
            idx = i
    if idx < 0:
        return text, None
    main = tree.body[idx]
    check_entry_tail(tree.body[idx + 1:], where)
    lines = text.split(NL)
    kept = lines[: main.lineno - 1]
    info = dict(dropped="def main", start_line=main.lineno,
                kept_lines=len(kept), total_lines=len(lines),
                mode="drop-entry")
    return NL.join(kept) + NL, info


def trim_keep_mains(text, where):
    """保留 def main（供改名器验证），只裁掉尾部的入口调用语句。"""
    tree = ast.parse(text)
    idx = -1
    for i, node in enumerate(tree.body):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "main":
            idx = i
    if idx < 0:
        return text, None
    after = tree.body[idx + 1:]
    if not after:
        return text, None
    check_entry_tail(after, where)
    lines = text.split(NL)
    kept = lines[: after[0].lineno - 1]
    info = dict(dropped="entry call tail", start_line=after[0].lineno,
                kept_lines=len(kept), total_lines=len(lines),
                mode="keep-mains")
    return NL.join(kept) + NL, info


def strip_layer_imports(text, layer_files):
    """去掉指向同层模块的 from-import 行（同文件内名字直接可见）。"""
    tree = ast.parse(text)
    drop_nodes = []
    imports = collections.OrderedDict()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module and (node.module + ".py") in layer_files:
            drop_nodes.append(node)
            for alias in node.names:
                local = alias.asname or alias.name
                imports[local] = (node.module + ".py", alias.name)
    if not drop_nodes:
        return text, [], imports
    lines = text.split(NL)
    drop = set()
    for node in drop_nodes:
        if node.col_offset != 0:
            raise SpliceError("strip_layer_imports: non-top-level import at line " + str(node.lineno))
        for ln in range(node.lineno, node.end_lineno + 1):
            drop.add(ln)
    kept = [ln for i, ln in enumerate(lines, start=1) if i not in drop]
    info = []
    for node in drop_nodes:
        info.append(dict(line=node.lineno, module=node.module,
                         names=[a.name for a in node.names]))
    return NL.join(kept) + NL, info, imports


# ---- 顶层名字分配（确定性改名）----

def propose_name(name, tag, used, ids):
    if name[:1].isupper():
        base = tag.capitalize() + name
    else:
        base = name + "_" + tag
    cand = base
    k = 2
    while cand in used or cand in ids:
        cand = base + str(k)
        k += 1
    return cand


def allocate_names(mods, reserved):
    """按逆拼接顺序分配最终名；返回每模块 local_map 与改名记录。"""
    used = set(reserved)
    used.add("main")
    order = list(reversed([m["key"] for m in mods]))
    by_key = {m["key"]: m for m in mods}
    for key in order:
        m = by_key[key]
        ids = collect_identifiers(m["tree"])
        local = collections.OrderedDict()
        records = []
        for name, meta in m["tops"].items():
            if name not in used:
                final = name
            else:
                final = propose_name(name, m["tag"], used, ids)
                records.append(dict(old=name, new=final, kind=meta["kind"],
                                    line=meta["line"]))
            used.add(final)
            local[name] = final
        m["local_map"] = local
        m["rename_records"] = records


def effective_visible(m, by_key):
    """本模块可见的模块级名字 -> 最终名（本地顶层 + 同层 import）。"""
    vis = collections.OrderedDict()
    for name, final in m["local_map"].items():
        vis[name] = final
    for local, (src_file, src_name) in m["imports"].items():
        src_key = None
        for key in MODULES:
            if MODULES[key]["file"] == src_file:
                src_key = key
        if src_key is None or src_key not in by_key:
            raise SpliceError("import source module not in layer: " + src_file)
        final = by_key[src_key]["local_map"].get(src_name)
        if final is None:
            raise SpliceError("import target not a top-level name: " + src_name)
        if local in vis and vis[local] != final:
            raise SpliceError("import/local name conflict: " + local)
        vis[local] = final
    return vis


# ---- driver 占位符解析 ----

def subst_placeholders(line, resolve):
    out = []
    i = 0
    while True:
        j = line.find("@", i)
        if j < 0:
            out.append(line[i:])
            break
        k = line.find("@", j + 1)
        if k < 0:
            out.append(line[i:])
            break
        out.append(line[i:j])
        ref = line[j + 1:k]
        out.append(resolve(ref))
        i = k + 1
    return "".join(out)


def resolve_ref(ref, by_key):
    if "." not in ref:
        raise SpliceError("bad driver placeholder: " + ref)
    mod_key, name = ref.split(".", 1)
    m = by_key.get(mod_key)
    if m is None:
        raise SpliceError("driver refs module not in layer: " + ref)
    final = m["local_map"].get(name)
    if final is None:
        raise SpliceError("driver refs unknown top-level name: " + ref)
    return final


def resolve_driver_text(driver_key, by_key):
    lines = DRIVERS[driver_key]["lines"]
    out = []
    for line in lines:
        out.append(subst_placeholders(line, lambda ref: resolve_ref(ref, by_key)))
    return ensure_nl(NL.join(out))


def driver_dummy_text(driver_key):
    lines = DRIVERS[driver_key]["lines"]
    out = []
    for line in lines:
        out.append(subst_placeholders(line, lambda ref: "X"))
    return ensure_nl(NL.join(out))


def driver_reserved_names(driver_key):
    tree = ast.parse(driver_dummy_text(driver_key))
    return set(top_name_list(tree))


# ---- 作用域感知改名器 ----

def scope_info(body, is_class):
    locals_ = set()
    globals_ = set()
    nonlocals_ = set()

    def visit(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return
        if isinstance(node, ast.Global):
            globals_.update(node.names)
            return
        if isinstance(node, ast.Nonlocal):
            nonlocals_.update(node.names)
            return
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            locals_.add(node.id)
        if isinstance(node, ast.ExceptHandler) and node.name:
            locals_.add(node.name)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.asname:
                    locals_.add(alias.asname)
                else:
                    locals_.add(alias.name.split(".")[0])
            return
        for child in ast.iter_child_nodes(node):
            visit(child)

    for stmt in body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            locals_.add(stmt.name)
            continue
        visit(stmt)
    locals_.difference_update(globals_)
    locals_.difference_update(nonlocals_)
    kind = "class" if is_class else "func"
    return dict(kind=kind, locals=locals_, globals=globals_)


def function_scope(fn):
    sc = scope_info(fn.body, False)
    a = fn.args
    for x in list(getattr(a, "posonlyargs", [])) + list(a.args) + list(a.kwonlyargs):
        sc["locals"].add(x.arg)
    if a.vararg:
        sc["locals"].add(a.vararg.arg)
    if a.kwarg:
        sc["locals"].add(a.kwarg.arg)
    return sc


TRY_TYPES = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)


class ModuleRenamer:
    """把模块源码里指向模块级绑定的名字改写成最终名（保持语义）。"""

    def __init__(self, text, vis_map):
        self.lines = text.split(NL)
        self.map = collections.OrderedDict()
        for name, final in vis_map.items():
            if final != name:
                self.map[name] = final
        self.edits = []
        self.scopes = []

    def add_edit(self, lineno, col, end_col, old, new):
        got = self.lines[lineno - 1][col:end_col]
        if got != old:
            raise SpliceError("rename edit mismatch at line " + str(lineno) +
                              ": " + repr(got) + " != " + repr(old))
        self.edits.append(dict(line=lineno, col=col, end=end_col, old=old, new=new))

    def rename_name(self, node):
        self.add_edit(node.lineno, node.col_offset, node.end_col_offset,
                      node.id, self.map[node.id])

    def def_name_pos(self, node):
        line = self.lines[node.lineno - 1]
        i = node.col_offset
        while i < len(line) and line[i] == " ":
            i += 1
        if line.startswith("async def ", i):
            i += 10
        elif line.startswith("def ", i):
            i += 4
        elif line.startswith("class ", i):
            i += 6
        else:
            raise SpliceError("def_name_pos: no def/class at line " + str(node.lineno))
        while i < len(line) and line[i] == " ":
            i += 1
        j = i
        while j < len(line) and (line[j].isalnum() or line[j] == "_"):
            j += 1
        if line[i:j] != node.name:
            raise SpliceError("def_name_pos: name mismatch " + repr(line[i:j]) +
                              " != " + repr(node.name))
        return i, j

    def rename_def(self, node):
        i, j = self.def_name_pos(node)
        self.add_edit(node.lineno, i, j, node.name, self.map[node.name])

    def resolve_load(self, name):
        if name not in self.map:
            return False
        seen_func = False
        for sc in reversed(self.scopes):
            if sc["kind"] == "class":
                if not seen_func and name in sc["locals"]:
                    return False
            else:
                seen_func = True
                if name in sc["globals"]:
                    return True
                if name in sc["locals"]:
                    return False
        return True

    def visit_store_name(self, node):
        if not self.scopes:
            if node.id in self.map:
                self.rename_name(node)
            return
        sc = self.scopes[-1]
        if node.id in sc["globals"] and node.id in self.map:
            self.rename_name(node)

    def visit_target(self, node):
        if isinstance(node, ast.Name):
            self.visit_store_name(node)
        elif isinstance(node, (ast.Tuple, ast.List)):
            for e in node.elts:
                self.visit_target(e)
        elif isinstance(node, ast.Starred):
            self.visit_target(node.value)
        elif isinstance(node, ast.Attribute):
            self.visit_expr(node.value)
        elif isinstance(node, ast.Subscript):
            self.visit_expr(node.value)
            self.visit_expr(node.slice)
        else:
            self.visit_expr(node)

    def visit_expr(self, node):
        if node is None:
            return
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load) and self.resolve_load(node.id):
                self.rename_name(node)
            return
        if isinstance(node, ast.Attribute):
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.Subscript):
            self.visit_expr(node.value)
            self.visit_expr(node.slice)
            return
        if isinstance(node, ast.Slice):
            self.visit_expr(node.lower)
            self.visit_expr(node.upper)
            self.visit_expr(node.step)
            return
        if isinstance(node, ast.Call):
            self.visit_expr(node.func)
            for a in node.args:
                self.visit_expr(a)
            for k in node.keywords:
                self.visit_expr(k.value)
            return
        if isinstance(node, ast.BinOp):
            self.visit_expr(node.left)
            self.visit_expr(node.right)
            return
        if isinstance(node, ast.UnaryOp):
            self.visit_expr(node.operand)
            return
        if isinstance(node, ast.BoolOp):
            for v in node.values:
                self.visit_expr(v)
            return
        if isinstance(node, ast.Compare):
            self.visit_expr(node.left)
            for c in node.comparators:
                self.visit_expr(c)
            return
        if isinstance(node, ast.IfExp):
            self.visit_expr(node.test)
            self.visit_expr(node.body)
            self.visit_expr(node.orelse)
            return
        if isinstance(node, ast.Starred):
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.NamedExpr):
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.JoinedStr):
            for v in node.values:
                self.visit_expr(v)
            return
        if isinstance(node, ast.FormattedValue):
            self.visit_expr(node.value)
            self.visit_expr(node.format_spec)
            return
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            for e in node.elts:
                self.visit_expr(e)
            return
        if isinstance(node, ast.Dict):
            for k in node.keys:
                self.visit_expr(k)
            for v in node.values:
                self.visit_expr(v)
            return
        if isinstance(node, ast.Lambda):
            a = node.args
            for d in a.defaults:
                self.visit_expr(d)
            for d in a.kw_defaults:
                self.visit_expr(d)
            names = set()
            for x in list(getattr(a, "posonlyargs", [])) + list(a.args) + list(a.kwonlyargs):
                names.add(x.arg)
            if a.vararg:
                names.add(a.vararg.arg)
            if a.kwarg:
                names.add(a.kwarg.arg)
            self.scopes.append(dict(kind="func", locals=names, globals=set()))
            self.visit_expr(node.body)
            self.scopes.pop()
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            self.visit_comp(node)
            return
        if isinstance(node, ast.Constant):
            return
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, ast.expr):
                self.visit_expr(ch)

    def visit_comp(self, node):
        gens = node.generators
        self.visit_expr(gens[0].iter)
        names = set()
        for g in gens:
            tmp = []
            collect_target_names(g.target, tmp)
            names.update(tmp)
        self.scopes.append(dict(kind="func", locals=names, globals=set()))
        for i, g in enumerate(gens):
            if i > 0:
                self.visit_expr(g.iter)
            for cond in g.ifs:
                self.visit_expr(cond)
        if isinstance(node, ast.DictComp):
            self.visit_expr(node.key)
            self.visit_expr(node.value)
        else:
            self.visit_expr(node.elt)
        self.scopes.pop()

    def visit_funcdef(self, node):
        for d in node.decorator_list:
            self.visit_expr(d)
        a = node.args
        anns = []
        for x in list(getattr(a, "posonlyargs", [])) + list(a.args) + list(a.kwonlyargs):
            if x.annotation is not None:
                anns.append(x.annotation)
        if a.vararg is not None and a.vararg.annotation is not None:
            anns.append(a.vararg.annotation)
        if a.kwarg is not None and a.kwarg.annotation is not None:
            anns.append(a.kwarg.annotation)
        if node.returns is not None:
            anns.append(node.returns)
        for an in anns:
            self.visit_expr(an)
        for d in a.defaults:
            self.visit_expr(d)
        for d in a.kw_defaults:
            self.visit_expr(d)
        is_module = not self.scopes
        if is_module and node.name in self.map:
            self.rename_def(node)
        self.scopes.append(function_scope(node))
        for s in node.body:
            self.visit_stmt(s)
        self.scopes.pop()

    def visit_classdef(self, node):
        for d in node.decorator_list:
            self.visit_expr(d)
        for b in node.bases:
            self.visit_expr(b)
        for k in node.keywords:
            self.visit_expr(k.value)
        if not self.scopes and node.name in self.map:
            self.rename_def(node)
        self.scopes.append(scope_info(node.body, True))
        for s in node.body:
            self.visit_stmt(s)
        self.scopes.pop()

    def visit_stmt(self, node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.visit_funcdef(node)
            return
        if isinstance(node, ast.ClassDef):
            self.visit_classdef(node)
            return
        if isinstance(node, ast.Assign):
            for tg in node.targets:
                self.visit_target(tg)
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.AnnAssign):
            self.visit_target(node.target)
            self.visit_expr(node.annotation)
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.AugAssign):
            self.visit_target(node.target)
            self.visit_expr(node.value)
            return
        if isinstance(node, (ast.For, ast.AsyncFor)):
            self.visit_target(node.target)
            self.visit_expr(node.iter)
            for s in node.body:
                self.visit_stmt(s)
            for s in node.orelse:
                self.visit_stmt(s)
            return
        if isinstance(node, ast.While):
            self.visit_expr(node.test)
            for s in node.body:
                self.visit_stmt(s)
            for s in node.orelse:
                self.visit_stmt(s)
            return
        if isinstance(node, ast.If):
            self.visit_expr(node.test)
            for s in node.body:
                self.visit_stmt(s)
            for s in node.orelse:
                self.visit_stmt(s)
            return
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                self.visit_expr(item.context_expr)
                if item.optional_vars is not None:
                    self.visit_target(item.optional_vars)
            for s in node.body:
                self.visit_stmt(s)
            return
        if isinstance(node, TRY_TYPES):
            for s in node.body:
                self.visit_stmt(s)
            for h in node.handlers:
                if h.type is not None:
                    self.visit_expr(h.type)
                for s in h.body:
                    self.visit_stmt(s)
            for s in node.orelse:
                self.visit_stmt(s)
            for s in node.finalbody:
                self.visit_stmt(s)
            return
        if isinstance(node, ast.Raise):
            self.visit_expr(node.exc)
            self.visit_expr(node.cause)
            return
        if isinstance(node, ast.Return):
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.Expr):
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.Assert):
            self.visit_expr(node.test)
            self.visit_expr(node.msg)
            return
        if isinstance(node, ast.Delete):
            for tg in node.targets:
                self.visit_target(tg)
            return
        if isinstance(node, (ast.Pass, ast.Break, ast.Continue)):
            return
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            return
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                if name in self.map:
                    raise SpliceError("rename: global declaration rename not supported: " + name)
            return
        raise SpliceError("rename: unsupported statement " + type(node).__name__)

    def run(self, tree):
        for node in tree.body:
            self.visit_stmt(node)
        return self.apply()

    def apply(self):
        by_line = collections.defaultdict(list)
        for e in self.edits:
            by_line[e["line"]].append(e)
        out = list(self.lines)
        for ln in by_line:
            s = out[ln - 1]
            lst = sorted(by_line[ln], key=lambda e: e["col"], reverse=True)
            last = None
            for e in lst:
                if last is not None and e["end"] > last:
                    raise SpliceError("overlapping rename edits at line " + str(ln))
                last = e["col"]
                s = s[: e["col"]] + e["new"] + s[e["end"]:]
            out[ln - 1] = s
        return NL.join(out)


# ---- 改名校验（AST + token 双校验）----

class InverseRenamer(ast.NodeTransformer):
    def __init__(self, inv):
        self.inv = inv

    def visit_Name(self, node):
        if node.id in self.inv:
            node.id = self.inv[node.id]
        return node

    def visit_FunctionDef(self, node):
        if node.name in self.inv:
            node.name = self.inv[node.name]
        self.generic_visit(node)
        return node

    def visit_AsyncFunctionDef(self, node):
        if node.name in self.inv:
            node.name = self.inv[node.name]
        self.generic_visit(node)
        return node

    def visit_ClassDef(self, node):
        if node.name in self.inv:
            node.name = self.inv[node.name]
        self.generic_visit(node)
        return node

    def visit_Global(self, node):
        node.names = [self.inv.get(x, x) for x in node.names]
        return node


def token_pairs(text):
    try:
        return [(t.type, t.string) for t in tokenize.generate_tokens(io.StringIO(text).readline)]
    except tokenize.TokenError as e:
        raise SpliceError("tokenize failed: " + str(e))


def validate_rename(before, after, forward, label):
    res = dict(label=label, ast_ok=False, token_ok=False, renamed=0, detail="")
    inv = {}
    marks = {}
    for old, new in forward.items():
        if old == new:
            continue
        res["renamed"] += 1
        inv[new] = old
        marks[old] = "<R:" + old + ">"
        marks[new] = "<R:" + old + ">"
    ta = token_pairs(before)
    tb = token_pairs(after)
    na = [(t, marks.get(s, s) if t == tokenize.NAME else s) for (t, s) in ta]
    nb = [(t, marks.get(s, s) if t == tokenize.NAME else s) for (t, s) in tb]
    if na != nb:
        i = 0
        while i < min(len(na), len(nb)) and na[i] == nb[i]:
            i += 1
        res["detail"] = "token diff at " + str(i) + ": " + repr(na[i:i + 3]) + " vs " + repr(nb[i:i + 3])
        return res
    res["token_ok"] = True
    tree_a = ast.parse(before)
    tree_b = ast.parse(after)
    tree_b2 = InverseRenamer(inv).visit(tree_b)
    da = ast.dump(tree_a, include_attributes=False)
    db = ast.dump(tree_b2, include_attributes=False)
    if da != db:
        res["detail"] = "ast dump diff (len " + str(len(da)) + " vs " + str(len(db)) + ")"
        return res
    res["ast_ok"] = True
    return res


# ---- 分层拼合 ----

def plan_layer(layer_key, mains):
    spec = LAYERS[layer_key]
    layer_files = set(MODULES[k]["file"] for k in spec["modules"])
    mods = []
    for mk in spec["modules"]:
        meta = MODULES[mk]
        path = os.path.join(SELFHOST, meta["file"])
        orig = read_text(path)
        if mains == "keep":
            trimmed, trim_info = trim_keep_mains(orig, meta["file"])
        else:
            trimmed, trim_info = trim_entry(orig, meta["file"])
        stripped, strip_info, imports = strip_layer_imports(trimmed, layer_files)
        tree = ast.parse(stripped)
        mods.append(dict(key=mk, file=meta["file"], tag=meta["tag"], path=path,
                         desc=meta["desc"], orig=orig, orig_lines=len(orig.split(NL)),
                         trim=trim_info, stripped_imports=strip_info, imports=imports,
                         text=stripped, tree=tree, tops=collect_tops(tree),
                         lines=len(stripped.split(NL))))
    reserved = driver_reserved_names(spec["driver"])
    allocate_names(mods, reserved)
    by_key = {m["key"]: m for m in mods}
    for m in mods:
        m["visible"] = effective_visible(m, by_key)
        renamer = ModuleRenamer(m["text"], m["visible"])
        m["text2"] = renamer.run(m["tree"])
        m["edits"] = len(renamer.edits)
        m["validation"] = validate_rename(m["text"], m["text2"], m["visible"], layer_key + "/" + m["key"])
        if not (m["validation"]["ast_ok"] and m["validation"]["token_ok"]):
            raise SpliceError("rename validation failed for " + layer_key + "/" + m["key"] +
                              ": " + m["validation"]["detail"])
    driver_text = resolve_driver_text(spec["driver"], by_key)
    parts = [ensure_nl(m["text2"]) for m in mods]
    parts.append(ensure_nl(driver_text))
    spliced = "".join(parts)
    for mk in MODULES:
        if "@" + mk + "." in spliced:
            raise SpliceError("unresolved driver placeholder in " + layer_key + ": " + mk)
    tree = ast.parse(spliced)
    names = top_name_list(tree)
    counts = collections.Counter(names)
    dup = sorted([name for name, cnt in counts.items() if cnt > 1])
    return dict(key=layer_key, desc=spec["desc"], spec=spec, mods=mods,
                driver_key=spec["driver"], driver_text=driver_text,
                text=spliced, lines=len(spliced.split(NL)), sha=sha16(spliced),
                dup_tops=dup, top_count=len(names), top_names=names)


def compact_layer(info, path, driver_path):
    mods = []
    for m in info["mods"]:
        mods.append(dict(key=m["key"], file=m["file"], tag=m["tag"], path=m["path"],
                         desc=m["desc"], orig_lines=m["orig_lines"], lines=m["lines"],
                         trim=m["trim"], stripped_imports=m["stripped_imports"],
                         imported_names=sorted(m["imports"].keys()),
                         rename=m["rename_records"], edits=m["edits"],
                         validation=m["validation"], sha=sha16(m["text2"])))
    return dict(key=info["key"], desc=info["desc"], path=path, lines=info["lines"],
                sha=info["sha"], dup_tops=info["dup_tops"],
                top_count=info["top_count"], modules=mods,
                driver=dict(key=info["driver_key"], path=driver_path,
                            lines=len(info["driver_text"].split(NL)),
                            sha=sha16(info["driver_text"]),
                            text=info["driver_text"]))


def generate_all(work, mains, keep_driver_text=False):
    amal_dir = os.path.join(work, "amal")
    drv_dir = os.path.join(work, "drivers")
    os.makedirs(amal_dir, exist_ok=True)
    os.makedirs(drv_dir, exist_ok=True)
    layers = collections.OrderedDict()
    internal = collections.OrderedDict()
    for layer_key in LAYERS:
        info = plan_layer(layer_key, mains)
        path = os.path.join(amal_dir, layer_key + ".py")
        write_text(path, info["text"])
        driver_path = os.path.join(drv_dir, info["driver_key"] + ".py")
        write_text(driver_path, info["driver_text"])
        internal[layer_key] = info
        layers[layer_key] = compact_layer(info, path, driver_path)
        if not keep_driver_text:
            layers[layer_key]["driver"].pop("text", None)
    manifest = dict(
        schema="r37-splice/1",
        generated_at=iso_now(),
        root=ROOT,
        selfhost=SELFHOST,
        mains=mains,
        modules=[dict(key=k, file=MODULES[k]["file"], tag=MODULES[k]["tag"],
                      desc=MODULES[k]["desc"]) for k in MODULES],
        layers=layers,
    )
    write_text(os.path.join(work, "manifest.json"),
               json.dumps(manifest, indent=1, ensure_ascii=False) + NL)
    return manifest, internal


def validations_ok(manifest):
    for layer_key in manifest["layers"]:
        lay = manifest["layers"][layer_key]
        if lay["dup_tops"]:
            return False, layer_key + " dup_tops=" + repr(lay["dup_tops"])
        for m in lay["modules"]:
            v = m["validation"]
            if not (v["ast_ok"] and v["token_ok"]):
                return False, layer_key + "/" + m["key"] + ": " + v["detail"]
    return True, ""


# ---- stage0 基线 ----

def resolve_stage0(arg):
    cands = []
    if arg:
        cands.append(arg)
    env = os.environ.get("PYADAMAS_STAGE0")
    if env:
        cands.append(env)
    cands += [os.path.join(ROOT, "build", "lead", "pyadamas"),
              os.path.join(ROOT, "build", "dev", "pyadamas"),
              os.path.join(ROOT, "build", "release", "pyadamas")]
    w = shutil.which("pyadamas")
    if w:
        cands.append(w)
    for c in cands:
        if c and os.access(c, os.X_OK):
            return os.path.abspath(c)
    return os.path.abspath(arg or cands[0])


def stage0_version(stage0):
    rc, out, err = run_bytes([stage0, "--version"], timeout=30)
    text = dec(out).strip() if rc == 0 else dec(err).strip()
    return text.split(NL)[0] if text else ""


def git_info():
    rc, out, err = run_bytes(["git", "-C", ROOT, "rev-parse", "HEAD"], timeout=30)
    head = dec(out).strip() if rc == 0 else ""
    rc, out, err = run_bytes(["git", "-C", ROOT, "rev-parse", "--abbrev-ref", "HEAD"], timeout=30)
    br = dec(out).strip() if rc == 0 else ""
    return dict(head=head, branch=br, root=ROOT)


def corpus_files(limit):
    files = sorted(glob.glob(os.path.join(CORPUS_DIR, "*.py")))
    if limit and limit > 0:
        files = files[:limit]
    return files


def build_layers(stage0, work, manifest):
    bdir = os.path.join(work, "bin")
    os.makedirs(bdir, exist_ok=True)
    bins = collections.OrderedDict()
    for layer_key in LAYERS:
        info = manifest["layers"][layer_key]
        exe = os.path.join(bdir, layer_key)
        t0 = time.time()
        rc, out, err = run_bytes([stage0, "build", "-O2", "-o", exe, info["path"]], timeout=600)
        ms = int((time.time() - t0) * 1000)
        bins[layer_key] = dict(exe=exe, rc=rc, ms=ms, error=first_err(err))
        say("  build %-12s rc=%-2d %6d ms" % (layer_key, rc, ms))
    return bins


def corpus_runners(layer_bins):
    runners = []
    for layer_key in LAYERS:
        if layer_key not in layer_bins:
            continue
        for (mode, prefix) in layer_modes(layer_key):
            runners.append(dict(layer=layer_key, mode=mode, prefix=list(prefix),
                                exe=layer_bins[layer_key]["exe"]))
    return runners


def baseline_corpus(stage0, layer_bins, limit, jobs):
    files = corpus_files(limit)
    runners = corpus_runners(layer_bins)

    def one(path):
        rel = os.path.relpath(path, ROOT)
        rct, outt, errt = run_bytes([stage0, "tokens", path], timeout=180)
        rca, outa, erra = run_bytes([stage0, "ast", path], timeout=180)
        statuses = []
        for r in runners:
            argv = [r["exe"]] + r["prefix"] + [path]
            rc, out, err = run_bytes(argv, timeout=180)
            meta = MODE_META[r["mode"]]
            if meta["ref"] == "tokens":
                ref_rc, ref_out = rct, outt
            else:
                ref_rc, ref_out = rca, outa
            statuses.append(dict(file=rel, layer=r["layer"], mode=r["mode"], rc=rc,
                                 ref_ok=(ref_rc == 0),
                                 match=(ref_rc == 0 and rc == 0 and out == ref_out),
                                 error=first_err(err)))
        return statuses

    counts = collections.OrderedDict()
    for layer_key in LAYERS:
        counts[layer_key] = collections.OrderedDict()
        for (mode, _prefix) in layer_modes(layer_key):
            counts[layer_key][mode] = dict(ref=0, ok=0, bad=0, same=0, diff=0, run_err=0)
    fails = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        for statuses in ex.map(one, files):
            for row in statuses:
                c = counts[row["layer"]][row["mode"]]
                if not row["ref_ok"]:
                    continue
                c["ref"] += 1
                if row["match"]:
                    c["ok"] += 1
                    c["same"] += 1
                else:
                    c["bad"] += 1
                    if row["rc"] != 0:
                        c["run_err"] += 1
                    else:
                        c["diff"] += 1
                    if len(fails) < 12 and (MODE_META[row["mode"]]["semantic"] or row["rc"] != 0):
                        fails.append(dict(file=row["file"], layer=row["layer"],
                                          mode=row["mode"], rc=row["rc"],
                                          error=row["error"]))
    baseline_ok = True
    expected = collections.OrderedDict()
    for layer_key in LAYERS:
        for (mode, _prefix) in layer_modes(layer_key):
            meta = MODE_META[mode]
            expected[layer_key + ":" + mode] = bool(meta["semantic"])
            if meta["semantic"] and counts[layer_key][mode]["bad"] != 0:
                baseline_ok = False
    return dict(files=len(files), layers=counts, baseline_ok=baseline_ok,
                semantic_layers=list(expected.keys()), fails=fails)


# ---- pa_compiler 构建与分层尝试 ----

def cut_at_main(text, where):
    tree = ast.parse(text)
    idx = None
    for i, node in enumerate(tree.body):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "main":
            idx = i
    if idx is None:
        raise SpliceError("cut_at_main: no main in " + where)
    lines = text.split(NL)
    return ensure_nl(NL.join(lines[: tree.body[idx].lineno - 1]))


def build_pa_compiler(stage0, work):
    parts = []
    for name in ("parser.py", "asm.py"):
        parts.append(cut_at_main(read_text(os.path.join(SELFHOST, name)), name))
    parts.append(read_text(os.path.join(SELFHOST, "lower.py")))
    parts.append(read_text(os.path.join(SELFHOST, "pa_compiler.py")))
    src = "".join(parts)
    src_path = os.path.join(work, "pa_compiler_src.py")
    write_text(src_path, src)
    exe = os.path.join(work, "pa_compiler")
    t0 = time.time()
    rc, out, err = run_bytes([stage0, "build", "-O2", "-o", exe, src_path], timeout=600)
    ms = int((time.time() - t0) * 1000)
    return dict(exe=exe, src=src_path, rc=rc, ms=ms, lines=len(src.split(NL)),
                error=first_err(err))


def probe_layers_canonical(pc, manifest, work):
    adir = os.path.join(work, "pa_attempts")
    os.makedirs(adir, exist_ok=True)
    rows = collections.OrderedDict()
    for layer_key in LAYERS:
        info = manifest["layers"][layer_key]
        out = os.path.join(adir, layer_key + ".s")
        ir = out + ".ir"
        for p in (out, ir):
            if os.path.exists(p):
                os.remove(p)
        t0 = time.time()
        rc, outb, errb = run_bytes([pc, info["path"], out, "--mode=canonical"], timeout=600)
        ms = int((time.time() - t0) * 1000)
        asm = (rc == 0 and os.path.exists(out))
        msg = "" if rc == 0 else first_err(errb, "pa_compiler: ")
        rows[layer_key] = dict(layer=layer_key, path=info["path"], rc=rc,
                               accepted=asm, ms=ms, first_error=msg,
                               asm=(out if asm else ""),
                               asm_sha=(sha16(read_text(out)) if asm else ""))
        say("  canonical %-12s rc=%-2d %6d ms %s" % (layer_key, rc, ms,
                                                     msg[:80] if msg else "ACCEPT"))
    return rows


# ---- stage1 验收钩子：产物 -> 汇编 -> 链接 -> 全语料对拍 ----

def find_rt_o(stage0):
    cands = [os.path.join(os.path.dirname(stage0), "rt.o"),
             os.path.join(ROOT, "build", "lead", "rt.o")]
    for c in cands:
        if os.path.isfile(c):
            return c
    return ""


def emit_layer_asm(layer_key, compiler, stage0, pc, manifest, work):
    info = manifest["layers"][layer_key]
    sdir = os.path.join(work, "stage1", compiler, layer_key)
    os.makedirs(sdir, exist_ok=True)
    spath = os.path.join(sdir, "layer.s")
    if os.path.exists(spath):
        os.remove(spath)
    t0 = time.time()
    if compiler == "pa_compiler":
        rc, outb, errb = run_bytes([pc, info["path"], spath, "--mode=canonical"], timeout=600)
        msg = "" if rc == 0 else first_err(errb, "pa_compiler: ")
        src_desc = "pa_compiler canonical"
    else:
        rc, outb, errb = run_bytes([stage0, "asm", "-O0", info["path"]], timeout=600)
        if rc == 0 and outb:
            with open(spath, "wb") as f:
                f.write(outb)
        msg = "" if rc == 0 else first_err(errb)
        src_desc = "stage0 asm -O0"
    ms = int((time.time() - t0) * 1000)
    return dict(rc=rc, ms=ms, error=msg, src_desc=src_desc, asm=spath,
                asm_ok=(rc == 0 and os.path.exists(spath)),
                asm_sha=(sha16(read_text(spath)) if os.path.exists(spath) else ""))


def link_asm(spath, binpath, rt_o):
    if os.path.exists(binpath):
        os.remove(binpath)
    t0 = time.time()
    rc, outb, errb = run_bytes(["cc", "-O0", "-o", binpath, spath, rt_o,
                                "-lm", "-lpthread", "-ldl"], timeout=600)
    ms = int((time.time() - t0) * 1000)
    return dict(rc=rc, ms=ms, error=first_err(errb),
                ok=(rc == 0 and os.path.exists(binpath)))


def hook_layer(layer_key, compiler, stage0, pc, manifest, work, baseline, limit, jobs):
    info = manifest["layers"][layer_key]
    res = dict(layer=layer_key, compiler=compiler, triggered=True, ok=False,
               stage="emit", error="", emit_rc=None, emit_ms=0, emit_sha="",
               link_rc=None, link_ms=0, bin="", milestones=collections.OrderedDict(),
               fails=[])
    emit = emit_layer_asm(layer_key, compiler, stage0, pc, manifest, work)
    res.update(emit_rc=emit["rc"], emit_ms=emit["ms"], emit_sha=emit["asm_sha"],
               src_desc=emit["src_desc"], emit_error=emit["error"])
    if not emit["asm_ok"]:
        res["error"] = emit["error"] or ("emit rc=" + str(emit["rc"]))
        return res
    rt_o = find_rt_o(stage0)
    if not rt_o:
        res["stage"] = "rt"
        res["error"] = "rt.o not found next to stage0 (build/lead/rt.o)"
        return res
    binpath = os.path.join(os.path.dirname(emit["asm"]), "layer.bin")
    link = link_asm(emit["asm"], binpath, rt_o)
    res.update(link_rc=link["rc"], link_ms=link["ms"], bin=binpath)
    if not link["ok"]:
        res["stage"] = "link"
        res["error"] = link["error"] or ("link rc=" + str(link["rc"]))
        return res
    modes = layer_modes(layer_key)
    counts = collections.OrderedDict()
    for (mode, _prefix) in modes:
        counts[mode] = dict(ref=0, ok=0, bad=0, run_err=0,
                            base_ok=0, base_bad=0, base_ref=0)

    def one(path):
        rel = os.path.relpath(path, ROOT)
        rows = []
        for (mode, prefix) in modes:
            meta = MODE_META[mode]
            argv = [binpath] + list(prefix) + [path]
            crc, cout, cerr = run_bytes(argv, timeout=180)
            rrc, rout, rerr = run_bytes([stage0, meta["ref"], path], timeout=180)
            row = dict(file=rel, mode=mode, stage_rc=crc,
                       stage_err=first_err(cerr), ref_ok=(rrc == 0),
                       stage_match=(rrc == 0 and crc == 0 and cout == rout),
                       base_match=False)
            if meta["semantic"]:
                brow = baseline["layers"][layer_key][mode]
                row["base_match"] = (row["ref_ok"] and brow["bad"] == 0 and row["stage_match"])
                row["base_count"] = row["ref_ok"]
            else:
                base_exe = os.path.join(work, "bin", layer_key)
                brc, bout, berr = run_bytes([base_exe] + list(prefix) + [path], timeout=180)
                row["base_match"] = (crc == 0 and crc == brc and cout == bout)
                row["base_count"] = True
            rows.append(row)
        return rel, rows

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        for rel, rows in ex.map(one, corpus_files(limit)):
            for row in rows:
                c = counts[row["mode"]]
                if row["base_count"]:
                    c["base_ref"] += 1
                    if row["base_match"]:
                        c["base_ok"] += 1
                    else:
                        c["base_bad"] += 1
                        if len(res["fails"]) < 12:
                            res["fails"].append(dict(file=rel, mode=row["mode"],
                                                     kind="vs_baseline", rc=row["stage_rc"],
                                                     error=row["stage_err"]))
                if row["ref_ok"]:
                    c["ref"] += 1
                    if row["stage_match"]:
                        c["ok"] += 1
                    else:
                        c["bad"] += 1
                        if row["stage_rc"] != 0:
                            c["run_err"] += 1
                        if len(res["fails"]) < 12 and MODE_META[row["mode"]]["semantic"]:
                            res["fails"].append(dict(file=rel, mode=row["mode"],
                                                     kind="vs_stage0", rc=row["stage_rc"],
                                                     error=row["stage_err"]))
    layer_ok = True
    for (mode, _prefix) in modes:
        meta = MODE_META[mode]
        c = counts[mode]
        good = (c["base_bad"] == 0)
        if meta["semantic"]:
            good = good and c["ref"] > 0 and c["bad"] == 0
        res["milestones"][mode] = dict(
            mode=mode, milestone=good, semantic=bool(meta["semantic"]),
            vs_baseline=dict(ref=c["base_ref"], ok=c["base_ok"], bad=c["base_bad"]),
            vs_stage0=dict(ref=c["ref"], ok=c["ok"], bad=c["bad"],
                           run_err=c["run_err"]))
        layer_ok = layer_ok and good
    res["ok"] = layer_ok
    res["stage"] = "done"
    return res


# ---- G 清单对接（复用 tools/selfhost_stage1_probe.py 的 FEATURES/CASES/Census）----

def load_probe_module():
    try:
        if TOOLS not in sys.path:
            sys.path.insert(0, TOOLS)
        import selfhost_stage1_probe as probe
        return probe
    except Exception:
        return None


def gids_for_message(msg, probe):
    if probe is None or not msg:
        return []
    gids = []
    for sub, key in probe.SYMPTOMS:
        if sub in msg:
            for gid, feat in probe.FEATURES.items():
                if key in feat["counters"] and gid not in gids:
                    gids.append(gid)
    return sorted(gids)


def g_census_counts(manifest, probe):
    if probe is None:
        return collections.OrderedDict()
    out = collections.OrderedDict()
    for layer_key in LAYERS:
        info = manifest["layers"][layer_key]
        census = probe.Census()
        counts, first = census.analyze(info["path"])
        row = collections.OrderedDict()
        for gid, feat in probe.FEATURES.items():
            total = 0
            loc = None
            for key in feat["counters"]:
                n = counts.get(key, 0)
                total += n
                if n and loc is None:
                    loc = first.get(key)
            row[gid] = dict(count=total, first_line=loc)
        out[layer_key] = row
    return out


def run_g_cases(probe, pc, work):
    if probe is None or not pc:
        return collections.OrderedDict(), []
    cdir = os.path.join(work, "gcases")
    os.makedirs(cdir, exist_ok=True)
    rows = []
    for case in probe.CASES:
        path = os.path.join(cdir, case["name"] + ".py")
        write_text(path, case["code"])
        out = os.path.join(cdir, case["name"] + ".s")
        if os.path.exists(out):
            os.remove(out)
        rc, outb, errb = run_bytes([pc, path, out, "--mode=canonical"], timeout=300)
        rows.append(dict(name=case["name"], cat=case["cat"], feat=case["feat"],
                         desc=case["desc"], accepted=(rc == 0), rc=rc,
                         first_error=(first_err(errb, "pa_compiler: ") if rc != 0 else "")))
    status = collections.OrderedDict()
    for gid, feat in probe.FEATURES.items():
        cases = [r for r in rows if r["feat"] == gid]
        accepted = sum(1 for r in cases if r["accepted"])
        if not cases:
            st = "N/A"
        elif accepted == len(cases):
            st = "已支持"
        else:
            st = "缺"
        status[gid] = dict(title=feat["title"], cases=len(cases),
                           accepted=accepted, status=st)
    return status, rows


def layer_blockers(attempts, probe):
    out = collections.OrderedDict()
    for layer_key, row in attempts.items():
        out[layer_key] = dict(first_error=row["first_error"],
                              gids=gids_for_message(row["first_error"], probe))
    return out


# ---- 报告 ----

def md_table(headers, rows):
    out = ["| " + " | ".join(str(h) for h in headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return out


def build_markdown(summary):
    lines = []
    lines.append("# R37 stage1 前端拼接验收（tools/selfhost_stage1_frontend.sh）")
    lines.append("")
    lines.append("> 生成时间：" + summary["generated_at"] + "；stage0：" +
                 summary["stage0"]["version"] + "（" + summary["stage0"]["path"] + "）")
    lines.append("> repo：" + summary["git"]["branch"] + " @ " + summary["git"]["head"][:12] +
                 "；work：" + summary["work"])
    lines.append("")
    lines.append("## 0. 结论（先看这个）")
    lines.append("")
    base = summary["baseline"]
    lines.append("| 口径 | 结果 |")
    lines.append("|---|---|")
    for layer_key in LAYERS:
        parts = []
        for (mode, _p) in layer_modes(layer_key):
            c = base["layers"][layer_key][mode]
            parts.append(mode + " " + str(c["ok"]) + "/" + str(c["ref"]))
        lines.append("| stage0 基线 " + layer_key + " | " + "；".join(parts) + " |")
    lines.append("| 拼合校验（AST+token 双校验 / L3 顶层重名） | " +
                 ("全部通过" if summary["splice"]["validations_ok"] else "失败") + "；L3 dup=" +
                 repr(summary["splice"]["l3_dup_tops"]) + " |")
    lines.append("| pa_compiler canonical 分层接受 | " +
                 str(summary["pa_compiler"]["accepted"]) + "/4（首错：L0=" +
                 (summary["pa_compiler"]["attempts"]["L0_lexer"]["first_error"] or "-") +
                 "；L1/L2/L3=" +
                 (summary["pa_compiler"]["attempts"]["L1_parser"]["first_error"] or "-") + "） |")
    lines.append("| main 重名口径 | " + summary["mains"] +
                 ("（裁入口尾；第 4 个重名 main 由此消除）" if summary["mains"] == "drop"
                  else "（入口 main 改名 main_tok/main_psr，验证改名器）") + " |")
    lines.append("| stage1-frontend 达成 | " +
                 ("是" if summary["stage1"]["achieved"] else "否（L3 未接受或产物对拍未 100%）") + " |")
    lines.append("")
    lines.append("## 1. 分层拼合与确定性改名")
    lines.append("")
    lines.append("| 层 | 模块 | 行数 | 顶层名 | 重名 | stage0 build |")
    lines.append("|---|---|---|---|---|---|")
    for layer_key in LAYERS:
        lay = summary["layers"][layer_key]
        build = summary["baseline"]["builds"].get(layer_key, {})
        mods = "+".join([m["file"] for m in lay["modules"]])
        lines.append("| " + layer_key + " | " + mods + " | " + str(lay["lines"]) + " | " +
                     str(lay["top_count"]) + " | " + repr(lay["dup_tops"]) + " | " +
                     str(build.get("ms", "?")) + " ms |")
    lines.append("")
    lines.append("### 1.1 4 个顶层重名与解法")
    lines.append("")
    lines.append("> 第 4 个重名 `main`：默认由入口尾裁剪消除（§1.2）；")
    lines.append("> `--mains keep` 时改为确定性改名（main_tok / main_psr），AST+token 双校验与全语料对拍同样通过。")
    lines.append("| 层 | 模块 | 原名 | 最终名 | 类别 | 行 |")
    lines.append("|---|---|---|---|---|---|")
    any_rename = False
    for layer_key in LAYERS:
        for m in summary["layers"][layer_key]["modules"]:
            for r in m["rename"]:
                any_rename = True
                lines.append("| " + layer_key + " | " + m["file"] + " | " + r["old"] + " | " +
                             r["new"] + " | " + r["kind"] + " | " + str(r["line"]) + " |")
    if not any_rename:
        lines.append("| - | - | - | - | - | - |")
    lines.append("")
    lines.append("### 1.2 入口尾裁剪 / 同层 from-import 去除")
    lines.append("")
    lines.append("| 层 | 模块 | 入口尾 | 裁掉行 | 去除 import |")
    lines.append("|---|---|---|---|---|")
    for layer_key in LAYERS:
        for m in summary["layers"][layer_key]["modules"]:
            trim = m["trim"]
            trim_txt = "-"
            if trim:
                trim_txt = trim["mode"] + " (line " + str(trim["start_line"]) + ")"
            drop = ",".join([i["module"] + ":" + str(i["line"]) for i in m["stripped_imports"]]) or "-"
            lines.append("| " + layer_key + " | " + m["file"] + " | " + trim_txt + " | " +
                         str(m["orig_lines"] - m["lines"]) + " | " + drop + " |")
    lines.append("")
    lines.append("### 1.3 改名校验（AST 反变换 + token 序列归一化）")
    lines.append("")
    lines.append("| 层 | 模块 | 改名数 | AST | token |")
    lines.append("|---|---|---|---|---|")
    for layer_key in LAYERS:
        for m in summary["layers"][layer_key]["modules"]:
            v = m["validation"]
            lines.append("| " + layer_key + " | " + m["file"] + " | " + str(v["renamed"]) + " | " +
                         ("OK" if v["ast_ok"] else "FAIL") + " | " +
                         ("OK" if v["token_ok"] else "FAIL") + " |")
    lines.append("")
    lines.append("## 2. stage0 基线（tests/run 全语料，逐字节）")
    lines.append("")
    lines.append("| 层:模式 | ref | ok/same | bad | run_err | 预期 |")
    lines.append("|---|---|---|---|---|---|")
    for layer_key in LAYERS:
        for (mode, _p) in layer_modes(layer_key):
            c = base["layers"][layer_key][mode]
            meta = MODE_META[mode]
            expected = "必须 100%" if meta["semantic"] else "裸 ast：desugar-scope 差异预期"
            lines.append("| " + layer_key + ":" + mode + " | " + str(c["ref"]) + " | " +
                         str(c["ok"]) + "/" + str(c["same"]) + " | " + str(c["bad"]) + " | " +
                         str(c["run_err"]) + " | " + expected + " |")
    if base["fails"]:
        lines.append("")
        lines.append("前若干失败：" )
        for f in base["fails"][:8]:
            lines.append("- " + f["file"] + " " + f["layer"] + ":" + f["mode"] + " rc=" +
                         str(f["rc"]) + " " + f["error"])
    lines.append("")
    lines.append("## 3. pa_compiler canonical 分层尝试")
    lines.append("")
    lines.append("| 层 | rc | 接受 | 首错 | 疑似 G |")
    lines.append("|---|---|---|---|---|")
    for layer_key in LAYERS:
        row = summary["pa_compiler"]["attempts"][layer_key]
        block = summary["g"]["blockers"].get(layer_key, {})
        lines.append("| " + layer_key + " | " + str(row["rc"]) + " | " +
                     ("是" if row["accepted"] else "否") + " | " + (row["first_error"] or "-") +
                     " | " + (",".join(block.get("gids", [])) or "-") + " |")
    lines.append("")
    lines.append("## 4. stage1 验收钩子（被接受层：产物 -> cc -> 全语料对拍）")
    lines.append("")
    if summary["stage1"]["hooks"]:
        for layer_key, h in summary["stage1"]["hooks"].items():
            lines.append("### " + layer_key + "（" + h.get("compiler", "?") + "）")
            lines.append("")
            if h["stage"] != "done":
                lines.append("- 失败于 " + h["stage"] + "：" + h.get("error", ""))
                continue
            lines.append("| 模式 | vs_baseline ok/bad | vs_stage0 ok/bad | 里程碑 |")
            lines.append("|---|---|---|---|")
            for mode, mm in h["milestones"].items():
                vb = mm["vs_baseline"]
                vs = mm["vs_stage0"]
                lines.append("| " + mode + " | " + str(vb["ok"]) + "/" + str(vb["bad"]) + " | " +
                             str(vs["ok"]) + "/" + str(vs["bad"]) + " | " +
                             ("达成" if mm["milestone"] else "未达成") + " |")
    else:
        lines.append("未触发：L0..L3 canonical 全部被拒绝（见 §3 首错与 §5 G 清单）。")
        lines.append("")
        lines.append("> 说明：pa_compiler 被接受后的 emit 分支当前未在真实层上触发（0/4）；")
        lines.append("> 其下游 cc 链接 + 全语料对拍与 §4.1 自检共用同一代码路径（自检用 stage0 asm 代替 emit 源）。")
    lines.append("")
    sc = summary["stage1"]["hook_self_check"]
    if sc:
        lines.append("### 4.1 钩子自检（用 stage0 asm 代替 pa_compiler 产物，验证判定逻辑本身）")
        lines.append("")
        lines.append("| 层 | emit | link | vs_baseline | vs_stage0 | 里程碑 |")
        lines.append("|---|---|---|---|---|---|")
        for layer_key, h in sc.items():
            if h["stage"] != "done":
                lines.append("| " + layer_key + " | FAIL | - | - | - | - |")
                continue
            vb_ok = sum(mm["vs_baseline"]["ok"] for mm in h["milestones"].values())
            vb_bad = sum(mm["vs_baseline"]["bad"] for mm in h["milestones"].values())
            vs_ok = sum(mm["vs_stage0"]["ok"] for mm in h["milestones"].values())
            vs_bad = sum(mm["vs_stage0"]["bad"] for mm in h["milestones"].values())
            ms = all(mm["milestone"] for mm in h["milestones"].values())
            lines.append("| " + layer_key + " | ok | ok | " + str(vb_ok) + "/" + str(vb_bad) +
                         " | " + str(vs_ok) + "/" + str(vs_bad) + " | " +
                         ("达成" if ms else "未达成") + " |")
    lines.append("")
    lines.append("## 5. G 清单对接（G1..G20）")
    lines.append("")
    if not summary["g"]["available"]:
        lines.append("tools/selfhost_stage1_probe.py 不可用，跳过 G 清单对接。")
    else:
        lines.append("### 5.1 分层计数（拼合后交给 pa_compiler 的源；口径同 probe.Census）")
        lines.append("")
        rows = []
        probe_feats = summary["g"]["features"]
        for gid in probe_feats:
            row = [gid]
            for layer_key in LAYERS:
                row.append(str(summary["g"]["counts"][layer_key][gid]["count"]))
            row.append(probe_feats[gid]["title"][:48])
            rows.append(row)
        lines.extend(md_table(["G", "L0", "L1", "L2", "L3", "缺口"], rows))
        lines.append("")
        lines.append("### 5.2 最小 repro case 状态（canonical）")
        lines.append("")
        rows = []
        for gid, st in summary["g"]["status"].items():
            rows.append([gid, st["status"], str(st["accepted"]) + "/" + str(st["cases"]),
                         st["title"][:56]])
        lines.extend(md_table(["G", "状态", "case", "缺口"], rows))
        lines.append("")
        lines.append("### 5.3 层首错 -> G 清单（当前接受数 " +
                     str(summary["pa_compiler"]["accepted"]) + "/4）")
        lines.append("")
        rows = []
        for layer_key, block in summary["g"]["blockers"].items():
            rows.append([layer_key, block["first_error"] or "-",
                         ",".join(block["gids"]) or "-"])
        lines.extend(md_table(["层", "canonical 首错", "疑似缺口"], rows))
    lines.append("")
    lines.append("## 6. 复现")
    lines.append("")
    lines.append("    bash tools/selfhost_stage1_frontend.sh --work /tmp/s1 --keep")
    lines.append("    bash tools/selfhost_stage1_frontend.sh --corpus-limit 30        # 快速")
    lines.append("    bash tools/selfhost_stage1_frontend.sh --hook-self-check        # 验证判定钩子")
    lines.append("    PYADAMAS_STAGE0=/path/to/pyadamas bash tools/selfhost_stage1_frontend.sh")
    lines.append("")
    lines.append("用时 %d ms（本机 Linux x86-64；时间随机器浮动）。" % summary["timings"]["total_ms"])
    lines.append("")
    lines.append("stage0 基线口径：L0 tokens / L2 ast / L3 tokens+ast 必须 100%；L1 是裸 ast 层，")
    lines.append("desugar-scope 差异（probe 实测 53 例）为预期。stage1 判定：层被 canonical 接受后")
    lines.append("自动 emit -> cc 链接 -> 全语料对拍；语义模式要求 vs_stage0 与 vs_baseline 均 100%。")
    return NL.join(lines) + NL


# ---- 子命令 ----

def add_common_args(parser):
    parser.add_argument("--work", default="", help="work 目录（默认 mktemp）")
    parser.add_argument("--keep", action="store_true", help="保留 work（本脚本默认只生成不删除）")
    parser.add_argument("--mains", default="drop", choices=["drop", "keep"],
                        help="入口 main 处理：drop=裁尾（默认）；keep=改名（验证改名器）")
    parser.add_argument("--json", default="", help="额外写一份 JSON 到该路径")


def cmd_gen(args):
    work = args.work or tempfile.mkdtemp(prefix="splice-gen-")
    os.makedirs(work, exist_ok=True)
    manifest, _internal = generate_all(work, args.mains)
    ok, why = validations_ok(manifest)
    say("# selfhost splice gen")
    say("work = " + work)
    for layer_key in LAYERS:
        lay = manifest["layers"][layer_key]
        say("  %-12s %5d 行 顶层名=%-3d dup=%-4s %s" % (
            layer_key, lay["lines"], lay["top_count"], repr(lay["dup_tops"]),
            lay["path"]))
    if args.json:
        write_text(args.json, json.dumps(manifest, indent=1, ensure_ascii=False) + NL)
    say("manifest = " + os.path.join(work, "manifest.json"))
    if not ok:
        say("SPLICE VALIDATION FAILED: " + why)
        return 2
    say("splice validation: AST+token 双校验通过，各层顶层重名 0")
    return 0


def cmd_stage1(args):
    t_start = time.time()
    work = args.work or tempfile.mkdtemp(prefix="stage1-frontend-")
    os.makedirs(work, exist_ok=True)
    stage0 = resolve_stage0(args.stage0)
    if not os.access(stage0, os.X_OK):
        sys.stderr.write("splice: stage0 compiler not executable: " + stage0 + NL)
        return 2
    jobs = max(1, min(32, args.jobs))
    say("# stage1 frontend splice acceptance")
    say("stage0 = " + stage0)
    say("work   = " + work)
    manifest, _internal = generate_all(work, args.mains)
    ok, why = validations_ok(manifest)
    if not ok:
        sys.stderr.write("splice: validation failed: " + why + NL)
        return 2
    l3 = manifest["layers"]["L3_full"]
    say("")
    say("## 1. 分层拼合（amalgamation）")
    for layer_key in LAYERS:
        lay = manifest["layers"][layer_key]
        say("  %-12s %5d 行 顶层名=%-3d dup=%s" % (
            layer_key, lay["lines"], lay["top_count"], repr(lay["dup_tops"])))
    renames = []
    for layer_key in LAYERS:
        for m in manifest["layers"][layer_key]["modules"]:
            for r in m["rename"]:
                renames.append(layer_key + "/" + m["file"] + " " + r["old"] + " -> " + r["new"])
    say("  改名: " + (", ".join(renames) if renames else "无"))
    say("  AST+token 双校验: 全部通过；L3 顶层重名: " +
        ("无" if not l3["dup_tops"] else repr(l3["dup_tops"])))
    say("")
    say("## 2. stage0 基线构建")
    bins = build_layers(stage0, work, manifest)
    bad_build = [k for k, v in bins.items() if v["rc"] != 0]
    if bad_build:
        for k in bad_build:
            sys.stderr.write("splice: stage0 build failed for " + k + ": " +
                             bins[k]["error"][:400] + NL)
        return 2
    say("")
    say("## 3. stage0 基线 tokens/ast 对拍（tests/run，limit=" + str(args.corpus_limit) + "）")
    base = baseline_corpus(stage0, bins, args.corpus_limit, jobs)
    for layer_key in LAYERS:
        for (mode, _prefix) in layer_modes(layer_key):
            c = base["layers"][layer_key][mode]
            say("  %-12s %-7s ref=%-4d ok=%-4d bad=%-4d run_err=%-3d" % (
                layer_key, mode, c["ref"], c["ok"], c["bad"], c["run_err"]))
    for f in base["fails"]:
        say("  FAIL " + f["file"] + " " + f["layer"] + ":" + f["mode"] +
            " rc=" + str(f["rc"]) + " " + f["error"])
    say("  baseline_ok = " + str(base["baseline_ok"]))
    say("")
    say("## 4. pa_compiler canonical 分层尝试")
    if args.pa_compiler:
        pc_info = dict(exe=os.path.abspath(args.pa_compiler), rc=0, ms=0,
                       lines=0, error="", src="")
    else:
        pc_info = build_pa_compiler(stage0, work)
        say("  build pa_compiler %d 行 rc=%d %d ms" % (pc_info["lines"], pc_info["rc"],
                                                       pc_info["ms"]))
    if pc_info["rc"] != 0:
        sys.stderr.write("splice: pa_compiler build failed: " + pc_info["error"][:400] + NL)
        return 2
    pc = pc_info["exe"]
    attempts = probe_layers_canonical(pc, manifest, work)
    accepted = [k for k in attempts if attempts[k]["accepted"]]
    say("  accepted = " + str(len(accepted)) + "/4 " + repr(accepted))
    say("")
    say("## 5. stage1 验收钩子")
    hooks = collections.OrderedDict()
    for layer_key in accepted:
        say("  hook " + layer_key + "（pa_compiler canonical 产物）")
        hooks[layer_key] = hook_layer(layer_key, "pa_compiler", stage0, pc, manifest,
                                      work, base, args.corpus_limit, jobs)
        h = hooks[layer_key]
        say("    stage=" + h["stage"] + " ok=" + str(h["ok"]) +
            (" error=" + h.get("error", "") if h.get("error") else ""))
    if not accepted:
        say("  未触发（L0..L3 canonical 全部被拒绝；首错见上）")
    hook_self = collections.OrderedDict()
    if args.hook_self_check:
        say("")
        say("## 5b. 钩子自检（stage0 asm 代跑 pa_compiler 产物，验证判定逻辑）")
        for layer_key in LAYERS:
            say("  hook-self-check " + layer_key)
            hook_self[layer_key] = hook_layer(layer_key, "stage0_asm", stage0, pc, manifest,
                                              work, base, args.corpus_limit, jobs)
            h = hook_self[layer_key]
            say("    stage=" + h["stage"] + " ok=" + str(h["ok"]) +
                (" error=" + h.get("error", "") if h.get("error") else ""))
            if h["stage"] == "done":
                for mode, mm in h["milestones"].items():
                    say("    %-7s vs_baseline %d/%d vs_stage0 %d/%d milestone=%s" % (
                        mode, mm["vs_baseline"]["ok"], mm["vs_baseline"]["bad"],
                        mm["vs_stage0"]["ok"], mm["vs_stage0"]["bad"],
                        str(mm["milestone"])))
    stage1_achieved = bool(hooks.get("L3_full", {}).get("ok", False))
    say("")
    say("## 6. G 清单对接")
    probe = load_probe_module()
    g = dict(available=(probe is not None), features=collections.OrderedDict(),
             counts=collections.OrderedDict(), status=collections.OrderedDict(),
             cases=[], blockers=collections.OrderedDict())
    if probe is not None:
        for gid, feat in probe.FEATURES.items():
            g["features"][gid] = dict(title=feat["title"], counters=list(feat["counters"]))
        g["counts"] = g_census_counts(manifest, probe)
        g["blockers"] = layer_blockers(attempts, probe)
        if not args.no_g_cases:
            g["status"], g["cases"] = run_g_cases(probe, pc, work)
            n_ok = len([1 for st in g["status"].values() if st["status"] == "已支持"])
            say("  G 已支持 " + str(n_ok) + "/" + str(len(g["status"])) +
                "；层首错疑似缺口: " + repr({k: v["gids"] for k, v in g["blockers"].items()}))
    else:
        say("  tools/selfhost_stage1_probe.py 不可用，跳过 G 清单")
    summary = dict(
        schema="r37-splice-stage1/1",
        generated_at=iso_now(),
        argv=sys.argv,
        work=work,
        git=git_info(),
        stage0=dict(path=stage0, version=stage0_version(stage0)),
        mains=args.mains,
        corpus=dict(dir=CORPUS_DIR, limit=args.corpus_limit, jobs=jobs,
                    files=base["files"]),
        splice=dict(validations_ok=ok, l3_dup_tops=l3["dup_tops"],
                    renames=renames),
        layers=manifest["layers"],
        baseline=dict(builds=bins, files=base["files"], baseline_ok=base["baseline_ok"],
                      layers=base["layers"], fails=base["fails"]),
        pa_compiler=dict(path=pc, src=pc_info.get("src", ""),
                         build=dict(rc=pc_info["rc"], ms=pc_info["ms"],
                                    lines=pc_info["lines"], error=pc_info["error"]),
                         attempts=attempts, accepted=len(accepted)),
        stage1=dict(achieved=stage1_achieved, hooks=hooks, hook_self_check=hook_self,
                    tail=dict(accepted=accepted)),
        g=g,
        timings=dict(total_ms=int((time.time() - t_start) * 1000)),
    )
    summary_path = os.path.join(work, "summary.json")
    write_text(summary_path, json.dumps(summary, indent=1, ensure_ascii=False) + NL)
    report_path = os.path.join(work, "report.md")
    write_text(report_path, build_markdown(summary))
    if args.json:
        write_text(args.json, json.dumps(summary, indent=1, ensure_ascii=False) + NL)
    say("")
    say("## 7. 结果")
    say("  stage0 基线: " + ("100% 通过" if base["baseline_ok"] else "有 diff（见上）"))
    say("  pa_compiler canonical 接受: " + str(len(accepted)) + "/4")
    say("  stage1-frontend: " + ("达成" if stage1_achieved else "未达成"))
    say("  报告: " + report_path)
    say("  总结: " + summary_path)
    say("  用时: %d ms" % summary["timings"]["total_ms"])
    if not base["baseline_ok"]:
        return 1
    if args.require_stage1 and not stage1_achieved:
        sys.stderr.write("splice: --require-stage1: stage1-frontend not achieved" + NL)
        return 1
    return 0


def main(argv):
    argv = list(argv)
    if not argv or argv[0] not in ("gen", "stage1"):
        argv = ["gen"] + argv
    ap = argparse.ArgumentParser(
        description="selfhost frontend splice harness (R37): deterministic rename + layered stage1 acceptance")
    sub = ap.add_subparsers(dest="cmd")
    gen = sub.add_parser("gen", help="生成 L0..L3 单文件 + driver + 校验清单")
    add_common_args(gen)
    st1 = sub.add_parser("stage1", help="分层 stage1 验收")
    add_common_args(st1)
    st1.add_argument("--stage0", default="", help="stage0 编译器（默认 PYADAMAS_STAGE0 / build/lead/pyadamas）")
    st1.add_argument("--pa-compiler", default="", help="复用已有 pa_compiler（默认现场构建）")
    st1.add_argument("--corpus-limit", type=int, default=0, help="0=全语料（默认）")
    st1.add_argument("--jobs", type=int, default=8, help="语料对拍并发数（默认 8）")
    st1.add_argument("--hook-self-check", action="store_true",
                     help="用 stage0 asm 代跑 stage1 钩子，验证判定逻辑")
    st1.add_argument("--require-stage1", action="store_true",
                     help="未达成 stage1 时返回 1（最终闸门用）")
    st1.add_argument("--no-g-cases", action="store_true", help="跳过 G 最小 repro case 实跑")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "gen":
            return cmd_gen(args)
        return cmd_stage1(args)
    except SpliceError as e:
        sys.stderr.write("splice: " + str(e) + NL)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
