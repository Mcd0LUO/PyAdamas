#!/usr/bin/env python3
"""tools/selfhost_stage1_probe.py -- stage1 frontend milestone probe.

Question: what must pa_compiler still implement to compile the "spliced self-hosted frontend"
(lexer+parser+desugar) and reproduce reference tokens/ast 100% on tests/run?

This script only reads selfhost/*.py (no modifications); all generated output goes to the work dir. Four parts:
  1. Layered amalgamation + reference baseline:
     L0 = lexer + tokens-driver; L1 = parser + raw ast-driver;
     L2 = parser + desugar + ast-driver; L3 = full frontend + dual-mode driver.
     lexer.py and parser.py have top-level duplicates (Lexer/read_source/utf8_char); at splice time only
     the lexer copy gets deterministic renames (TokLexer/read_source_tok/utf8_char_tok).
     Build the 4 layers with the reference compiler as baseline binaries and diff tokens/ast on tests/run;
     this is evidence that "the splice + drivers are correct".
  2. Build selfhost/pa_compiler.py (parser+asm+lower+driver splice) with the reference compiler to get
     pa_compiler; attempt canonical/native compilation of the 4 layers and 4 selfhost modules
     (lexer/parser/desugar/frontend), recording accept / first error. Also run a diagnostic variant
     with "import sys removed" to see the next wall.
  3. Minimal repro matrix: about 55 natural small pa cases embedded (each first passes reference build to
     prove valid pa); run pa_compiler canonical/native per case, recording rc/first error; each gap is
     pinned by one small case.
  4. Gap census: existing tools/selfhost_gap_census.py TOTAL behavior + this script's finer breakdown
     (annotation classes/runtime API/semantic constructs, including first occurrence file:line),
     computed for the original files and each layer.

Usage:
  bash tools/selfhost_stage1_probe.sh [--stage0 PATH] [--corpus-limit N] [--work DIR] [--keep]
Output: stdout report + $WORK/report.md + $WORK/summary.json (--keep keeps the work dir).
Exit codes: 0 = probe finished and reference baseline diff 100%; 1 = baseline itself differs (manual review);
        2 = environment problem (reference/pa_compiler build failure).
"""
import argparse
import ast
import collections
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SELFHOST = os.path.join(ROOT, "src")
PC_PREFIX = "pa_compiler: "
# Module splice order comes from tools/selfhost_manifest.py; whole-module files for module-build are generated under work.
if SELFHOST not in sys.path:
    sys.path.insert(0, SELFHOST)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import selfhost_manifest as MF  # noqa: E402
MODULE_DIR = SELFHOST  # changed in main() to <work>/modules (output of --emit-modules)


# ------------------------------ helpers ------------------------------
def read(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)


def run(cmd, timeout=300, cwd=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                           timeout=timeout, cwd=cwd)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"


def first_err(stderr):
    for ln in stderr.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("stats "):
            continue
        if ln.startswith(PC_PREFIX):
            ln = ln[len(PC_PREFIX):]
        return ln
    return ""


def cut_at(text, marker):
    i = text.find("\n" + marker)
    if i < 0:
        i = text.find(marker)
    if i < 0:
        raise SystemExit("probe: marker not found: " + marker)
    return text[:i] + "\n"


def strip_imports(text):
    out = []
    for ln in text.split("\n"):
        s = ln.strip()
        if s == "import sys" or s.startswith("from parser import"):
            continue
        out.append(ln)
    return "\n".join(out) + "\n"


RENAMES = [("Lexer", "TokLexer"), ("read_source", "read_source_tok"),
           ("utf8_char", "utf8_char_tok")]


def rename_lexer(text):
    for a, b in RENAMES:
        text = re.sub(r"\b" + a + r"\b", b, text)
    return text


# ------------------------- driver source (pa subset, natural style) -------------------------
DRV_TOKENS = """
def main() -> int:
    args: list[str] = sys.argv
    if len(args) < 2:
        return 2
    lx: Lexer = Lexer(read_source(args[1]))
    lx.run()
    sys.stdout.write("".join(lx.out))
    return 0
sys.exit(main())
"""

DRV_AST_RAW = """
def main() -> int:
    args: list[str] = sys.argv
    if len(args) < 2:
        return 2
    mod: Node = parse_source(read_source(args[1]))
    dump_module(mod)
    return 0
sys.exit(main())
"""

DRV_AST = """
def main() -> int:
    args: list[str] = sys.argv
    if len(args) < 2:
        return 2
    mod: Node = parse_source(read_source(args[1]))
    desugar_module(mod)
    dump_module(mod)
    return 0
sys.exit(main())
"""

DRV_DUAL = """
def main() -> int:
    args: list[str] = sys.argv
    if len(args) < 3:
        return 2
    if args[1] == "tokens":
        lx: TokLexer = TokLexer(read_source_tok(args[2]))
        lx.run()
        sys.stdout.write("".join(lx.out))
        return 0
    mod: Node = parse_source(read_source(args[2]))
    desugar_module(mod)
    dump_module(mod)
    return 0
sys.exit(main())
"""

DRV_CTOR_SMOKE = """
def main() -> int:
    lx: Lexer = Lexer("x")
    print(42)
    return 0
main()
"""

DRV_SMOKE = """
def main() -> int:
    print(42)
    return 0
main()
"""


def gen_sources(work):
    lexer = read(os.path.join(MODULE_DIR, "lexer.py"))
    parser = read(os.path.join(MODULE_DIR, "parser.py"))
    desugar = read(os.path.join(MODULE_DIR, "desugar.py"))
    lexer_body = cut_at(lexer, "def main() -> None:")
    parser_body = cut_at(parser, "def main() -> int:")
    desugar_body = strip_imports(desugar)
    lexer_ren = rename_lexer(lexer_body)

    layers = collections.OrderedDict()
    layers["L0_lexer"] = (lexer_body + DRV_TOKENS, "lexer + tokens-driver")
    layers["L1_parser"] = (parser_body + DRV_AST_RAW, "parser + 裸 ast-driver（无 desugar）")
    layers["L2_frontend"] = (parser_body + desugar_body + DRV_AST, "parser+desugar + ast-driver")
    layers["L3_full"] = (lexer_ren + parser_body + desugar_body + DRV_DUAL,
                         "全前端（lexer 改名）+ 双模 driver")

    diag = collections.OrderedDict()
    diag["E0_lexer_noimport"] = (strip_imports(lexer_body) + DRV_CTOR_SMOKE,
                                 "lexer 去 import（诊断：import 之后下一堵墙）")
    diag["E3_full_noimport"] = (strip_imports(lexer_ren) + strip_imports(parser_body)
                                + desugar_body + DRV_SMOKE,
                                "全前端去 import（诊断：不构造类，仅看 pre-scan 之后）")

    out = {}
    adir = os.path.join(work, "amal")
    os.makedirs(adir, exist_ok=True)
    for name, (text, desc) in list(layers.items()) + list(diag.items()):
        path = os.path.join(adir, name + ".py")
        write(path, text)
        out[name] = dict(path=path, desc=desc, lines=len(text.split("\n")),
                         natural=name in layers)
    tree = ast.parse(read(out["L3_full"]["path"]))
    tops = []
    for n in tree.body:
        if isinstance(n, (ast.ClassDef, ast.FunctionDef)):
            tops.append(n.name)
    dup = [x for x, c in collections.Counter(tops).items() if c > 1]
    out["L3_full"]["dup_tops"] = dup
    return out


# -------------------------- [1] reference baseline --------------------------
def build_layers(work, stage0, sources):
    bdir = os.path.join(work, "bin")
    os.makedirs(bdir, exist_ok=True)
    res = {}
    for name, meta in sources.items():
        if not meta["natural"]:
            continue
        exe = os.path.join(bdir, name)
        t0 = time.time()
        rc, out, err = run([stage0, "build", "-O2", "-o", exe, meta["path"]])
        ms = int((time.time() - t0) * 1000)
        res[name] = dict(exe=exe, rc=rc, ms=ms, err=err, lines=meta["lines"])
    return res


def baseline(work, stage0, bins, limit):
    files = sorted(glob.glob(os.path.join(ROOT, "tests", "run", "*.py")))
    if limit and limit > 0:
        files = files[:limit]
    st = collections.Counter()
    fails = []
    for f in files:
        rel = os.path.relpath(f, ROOT)
        rct, outt, _ = run([stage0, "tokens", f])
        rca, outa, _ = run([stage0, "ast", f])
        if rct == 0 and bins["L0_lexer"]["rc"] == 0:
            st["tok_ref"] += 1
            rc, out, err = run([bins["L0_lexer"]["exe"], f], timeout=60)
            if rc == 0 and out == outt:
                st["tok_ok"] += 1
            else:
                st["tok_bad"] += 1
                fails.append(["L0_tokens", rel, first_err(err) or ("rc=" + str(rc))])
            rc, out, err = run([bins["L3_full"]["exe"], "tokens", f], timeout=60)
            st["l3_tok_ok" if (rc == 0 and out == outt) else "l3_tok_bad"] += 1
        if rca == 0:
            st["ast_ref"] += 1
            rc, out, err = run([bins["L2_frontend"]["exe"], f], timeout=60)
            if rc == 0 and out == outa:
                st["l2_ast_ok"] += 1
            else:
                st["l2_ast_bad"] += 1
                fails.append(["L2_ast", rel, first_err(err) or ("rc=" + str(rc))])
            rc, out, err = run([bins["L1_parser"]["exe"], f], timeout=60)
            if rc != 0:
                st["l1_run_err"] += 1
            elif out == outa:
                st["l1_ast_same"] += 1
            else:
                st["l1_ast_diff"] += 1
            rc, out, err = run([bins["L3_full"]["exe"], "ast", f], timeout=60)
            st["l3_ast_ok" if (rc == 0 and out == outa) else "l3_ast_bad"] += 1
    return dict(files=len(files), st=dict(st), fails=fails[:10])


def frontend_diff(exe, stage0, limit):
    """Run tokens/ast diff on the frontend binary (stage1 acceptance behavior)."""
    files = sorted(glob.glob(os.path.join(ROOT, "tests", "run", "*.py")))
    if limit and limit > 0:
        files = files[:limit]
    st = collections.Counter()
    fails = []
    for f in files:
        rel = os.path.relpath(f, ROOT)
        rct, outt, _ = run([stage0, "tokens", f])
        rca, outa, _ = run([stage0, "ast", f])
        if rct == 0:
            st["tok_ref"] += 1
            rc, out, err = run([exe, "tokens", f], timeout=60)
            if rc == 0 and out == outt:
                st["tok_ok"] += 1
            else:
                st["tok_bad"] += 1
                fails.append(["tokens", rel, first_err(err) or ("rc=" + str(rc))])
        if rca == 0:
            st["ast_ref"] += 1
            rc, out, err = run([exe, "ast", f], timeout=60)
            if rc == 0 and out == outa:
                st["ast_ok"] += 1
            else:
                st["ast_bad"] += 1
                fails.append(["ast", rel, first_err(err) or ("rc=" + str(rc))])
    return dict(files=len(files), st=dict(st), fails=fails[:10])


# -------------------------- [2] pa_compiler --------------------------
def build_pa_compiler(work, stage0):
    # Order contract after splitting (explicit list, no glob): parser.py -> asm_parse -> asm_analysis
    # -> asm_emit -> asm.py -> lower_base -> lower_expr -> lower_stmt -> pa_compiler.py
    # Splice order comes from tools/selfhost_manifest.py (--emit compiler, explicit file list).
    src = os.path.join(work, "pa_compiler_src.py")
    MF.stage_jobs_abi(work)
    write(src, MF.compiler_text())
    exe = os.path.join(work, "pa_compiler")
    t0 = time.time()
    rc, out, err = run([stage0, "build", "-O2", "-o", exe, src])
    ms = int((time.time() - t0) * 1000)
    return dict(exe=exe, rc=rc, ms=ms, err=err, lines=len(read(src).split("\n")))


def probe_one(pc, path, mode):
    out = path + "." + mode + ".s"
    if os.path.exists(out):
        os.remove(out)
    rc, so, se = run([pc, path, out, "--mode=" + mode], timeout=180)
    exists = os.path.exists(out)
    if exists:
        os.remove(out)
    return dict(rc=rc, mode=mode, msg=(first_err(se) if rc != 0 else ""), asm=exists)


def probe_compiler(pc, sources, modules):
    rows = []
    for name, meta in sources.items():
        if not meta["natural"]:
            continue
        rows.append(dict(label=name, path=meta["path"],
                         ok_c=probe_one(pc, meta["path"], "canonical"),
                         ok_n=probe_one(pc, meta["path"], "native")))
    mod_rows = []
    for name in modules:
        path = os.path.join(MODULE_DIR, name)
        mod_rows.append(dict(label=name, path=path,
                             ok_c=probe_one(pc, path, "canonical"),
                             ok_n=probe_one(pc, path, "native")))
    diag_rows = []
    for name, meta in sources.items():
        if meta["natural"]:
            continue
        diag_rows.append(dict(label=name, path=meta["path"],
                              ok_c=probe_one(pc, meta["path"], "canonical"),
                              ok_n=probe_one(pc, meta["path"], "native")))
    return rows, mod_rows, diag_rows


# -------------------------- [3] minimal repro matrix --------------------------
CASES = [
    dict(name="import_sys", cat="构造", feat="G4", desc="模块级 import sys",
         code="""import sys

def main() -> int:
    print(sys.argv[1])
    return 0

sys.exit(main())
"""),
    dict(name="from_import", cat="构造", feat="REF", desc="from-import（拼合目标不需要）",
         code="""from math import sqrt

def main() -> int:
    print(1)
    return 0

main()
"""),
    dict(name="try_except", cat="构造", feat="G15", desc="try/except + raise",
         code="""def main() -> int:
    try:
        raise ValueError("bad")
    except ValueError:
        print(1)
    return 0

main()
"""),
    dict(name="raise_stmt", cat="构造", feat="G15", desc="raise ValueError(...)",
         code="""def f(x: int) -> int:
    if x < 0:
        raise ValueError("neg")
    return x

def main() -> int:
    print(f(1))
    return 0

main()
"""),
    dict(name="dict_literal", cat="构造", feat="G11", desc="dict 字面量 + 注解",
         code="""def main() -> int:
    d: dict[str, int] = {"a": 1}
    print(1)
    return 0

main()
"""),
    dict(name="class_dict_field", cat="构造", feat="G11", desc="类 dict[str,str] 字段读写",
         code="""class C:
    kw: dict[str, str]
    def __init__(self) -> None:
        self.kw = {}
    def get(self, k: str) -> str:
        return self.kw[k]

def main() -> int:
    c: C = C()
    c.kw["a"] = "b"
    print(c.get("a"))
    return 0

main()
"""),
    dict(name="tuple_literal", cat="构造", feat="G2", desc="tuple 字面量/注解",
         code="""def main() -> int:
    t: tuple[int, int] = (1, 2)
    print(1)
    return 0

main()
"""),
    dict(name="tuple_idx", cat="构造", feat="G2", desc="tuple 返回 + 下标读",
         code="""def f() -> tuple[str, int]:
    s: str = "a"
    i: int = 1
    return (s, i)

def main() -> int:
    r: tuple[str, int] = f()
    print(r[1])
    return 0

main()
"""),
    dict(name="class_list_field", cat="构造", feat="G1", desc="类字段 list[Node]",
         code="""class Node:
    kids: list[Node]
    def __init__(self) -> None:
        self.kids = []

def use(n: Node) -> int:
    return len(n.kids)

def main() -> int:
    n: Node = Node()
    print(use(n))
    return 0

main()
"""),
    dict(name="list_class_append", cat="构造", feat="G1", desc="list[Node] append",
         code="""class Node:
    x: int
    def __init__(self) -> None:
        self.x = 1

def main() -> int:
    ns: list[Node] = []
    ns.append(Node())
    print(len(ns))
    return 0

main()
"""),
    dict(name="class_inherit", cat="构造", feat="REF", desc="类继承（目标不在用）",
         code="""class A:
    x: int
    def __init__(self) -> None:
        self.x = 1

class B(A):
    y: int
    def __init__(self) -> None:
        self.y = 2

def main() -> int:
    a: A = A()
    b: B = B()
    print(a.x)
    print(b.y)
    return 0

main()
"""),
    dict(name="class_decorator", cat="构造", feat="REF", desc="@dataclass 类装饰器（目标不在用）",
         code="""from dataclasses import dataclass

@dataclass
class P:
    x: int

def main() -> int:
    p: P = P(1)
    print(p.x)
    return 0

main()
"""),
    dict(name="nested_def", cat="构造", feat="REF", desc="嵌套 def（目标不在用）",
         code="""def main() -> int:
    def inner(x: int) -> int:
        return x + 1
    print(inner(1))
    return 0

main()
"""),
    dict(name="default_param", cat="构造", feat="REF", desc="默认参数（目标不在用）",
         code="""def f(x: int = 1) -> int:
    return x

def main() -> int:
    print(f())
    return 0

main()
"""),
    dict(name="lambda_genexp", cat="构造", feat="REF", desc="lambda/生成器（目标不在用）",
         code="""def g() -> int:
    f = lambda x: x
    return 0

def main() -> int:
    print(g())
    return 0

main()
"""),
    dict(name="global_stmt", cat="构造", feat="OK", desc="global（已支持，对照）",
         code="""g: int = 0

def f() -> int:
    global g
    g = g + 1
    return g

def main() -> int:
    print(f())
    return 0

main()
"""),
    dict(name="class_self_heap", cat="构造", feat="OK", desc="class/self/堆字段/ctor 堆形参（已支持，对照）",
         code="""class C:
    s: str
    def __init__(self, s: str) -> None:
        self.s = s
    def put(self, w: str) -> str:
        return self.s + w

def main() -> int:
    c: C = C("a")
    print(c.put("b"))
    return 0

main()
"""),
    dict(name="ann_big", cat="注解", feat="G10", desc="big 注解 + big 字面量",
         code="""def main() -> int:
    x: big = 170141183460469231731687303715884105727
    print(1)
    return 0

main()
"""),
    dict(name="ann_u64", cat="注解", feat="G9", desc="u64 注解 + u64 字面量",
         code="""def main() -> int:
    x: u64 = 18446744073709551615
    print(1)
    return 0

main()
"""),
    dict(name="cast_u64", cat="注解", feat="G9", desc="cast_u64()",
         code="""def main() -> int:
    x: u64 = cast_u64(0)
    print(1)
    return 0

main()
"""),
    dict(name="dict_class_ann", cat="注解", feat="G3", desc="dict[str, 类] 注解",
         code="""class Node:
    x: int
    def __init__(self) -> None:
        self.x = 1

def main() -> int:
    d: dict[str, Node] = {}
    n: Node = Node()
    d["a"] = n
    print(len(d))
    return 0

main()
"""),
    dict(name="list_dict_ann", cat="注解", feat="G3", desc="list[dict[str, 类]] 注解",
         code="""class Node:
    x: int
    def __init__(self) -> None:
        self.x = 1

def main() -> int:
    ds: list[dict[str, Node]] = []
    n: Node = Node()
    d: dict[str, Node] = {}
    d["a"] = n
    ds.append(d)
    print(len(ds))
    return 0

main()
"""),
    dict(name="float_basic", cat="注解", feat="OK", desc="float 注解/参数/返回/算符（R36 已支持，对照）",
         code="""def f(x: float) -> float:
    return x * 2.5

def main() -> int:
    y: float = f(2.0)
    print(y)
    return 0

main()
"""),
    dict(name="bare_class_ann", cat="注解", feat="OK", desc="裸类名注解/形参/返回（已支持，对照）",
         code="""class A:
    x: int
    def __init__(self) -> None:
        self.x = 1

def f(a: A) -> A:
    return a

def main() -> int:
    a: A = A()
    b: A = f(a)
    print(b.x)
    return 0

main()
"""),
    dict(name="ord_chr", cat="运行期API", feat="G6", desc="ord/chr",
         code="""def main() -> int:
    c: str = chr(65)
    o: int = ord(c)
    print(o)
    return 0

main()
"""),
    dict(name="bytes_decode", cat="运行期API", feat="G7", desc="bytes([...]).decode(...)",
         code="""def f() -> str:
    return bytes([65, 66]).decode("utf-8")

def main() -> int:
    print(f())
    return 0

main()
"""),
    dict(name="str_encode", cat="运行期API", feat="G7", desc="str.encode() 返回 bytes",
         code="""def main() -> int:
    s: str = "a"
    b: bytes = s.encode("utf-8")
    print(1)
    return 0

main()
"""),
    dict(name="open_read", cat="运行期API", feat="G8", desc="open/read/close",
         code="""def main() -> int:
    f = open("/tmp/x", "r")
    s: str = f.read()
    f.close()
    print(len(s))
    return 0

main()
"""),
    dict(name="sys_argv", cat="运行期API", feat="G5", desc="sys.argv（list[str]）",
         code="""import sys

def main() -> int:
    print(sys.argv[1])
    return 0

sys.exit(main())
"""),
    dict(name="sys_stdout_write", cat="运行期API", feat="G5", desc="sys.stdout.write(str)",
         code="""import sys

def main() -> int:
    sys.stdout.write("x")
    return 0

sys.exit(main())
"""),
    dict(name="format_builtin", cat="运行期API", feat="G13", desc="format(float, spec)",
         code="""def main() -> int:
    x: float = 1.5
    s: str = format(x, ".6g")
    print(s)
    return 0

main()
"""),
    dict(name="str_join", cat="运行期API", feat="G13", desc="str.join(list[str])",
         code="""def main() -> int:
    xs: list[str] = ["a", "b"]
    s: str = "".join(xs)
    print(s)
    return 0

main()
"""),
    dict(name="str_endswith", cat="运行期API", feat="G13", desc="str.endswith",
         code="""def main() -> int:
    s: str = "abc"
    if s.endswith("c"):
        print(1)
    return 0

main()
"""),
    dict(name="str_rfind", cat="运行期API", feat="G13", desc="str.rfind",
         code="""def main() -> int:
    s: str = "abc"
    print(s.rfind("b"))
    return 0

main()
"""),
    dict(name="list_pop", cat="运行期API", feat="G14", desc="list.pop()",
         code="""def main() -> int:
    xs: list[int] = [1, 2]
    x: int = xs.pop()
    print(x)
    return 0

main()
"""),
    dict(name="list_insert", cat="运行期API", feat="G14", desc="list.insert",
         code="""def main() -> int:
    xs: list[str] = ["a"]
    xs.insert(0, "b")
    print(len(xs))
    return 0

main()
"""),
    dict(name="str_eq", cat="语义", feat="G12", desc="str == / !=（变量）",
         code="""def main() -> int:
    a: str = "a"
    b: str = "a"
    if a == b:
        print(1)
    if a != b:
        print(2)
    return 0

main()
"""),
    dict(name="str_eq_lit", cat="语义", feat="G12", desc="str == 字符串字面量（kind 判定形态）",
         code="""class Tok:
    kind: str
    def __init__(self) -> None:
        self.kind = "NAME"

def main() -> int:
    t: Tok = Tok()
    if t.kind == "NAME":
        print(1)
    return 0

main()
"""),
    dict(name="str_lt", cat="语义", feat="G12", desc="str 序比较 < <= > >=",
         code="""def main() -> int:
    a: str = "a"
    b: str = "b"
    if a < b:
        print(1)
    return 0

main()
"""),
    dict(name="boolop_value_str", cat="语义", feat="G18", desc="str 操作数的 a and b（值语义）",
         code="""def main() -> int:
    a: str = "a"
    b: str = "b"
    x: str = a and b
    print(x)
    return 0

main()
"""),
    dict(name="boolop_value_int", cat="语义", feat="OK", desc="int 的 a and b（已支持，对照）",
         code="""def main() -> int:
    a: int = 1
    b: int = 2
    x: int = a and b
    print(x)
    return 0

main()
"""),
    dict(name="for_list_str", cat="语义", feat="G16", desc="for x in list[str]",
         code="""def main() -> int:
    xs: list[str] = ["a"]
    s: int = 0
    for x in xs:
        s += len(x)
    print(s)
    return 0

main()
"""),
    dict(name="for_list_int", cat="语义", feat="OK", desc="for x in list[int]（已支持，对照）",
         code="""def main() -> int:
    xs: list[int] = [1, 2]
    s: int = 0
    for x in xs:
        s += x
    print(s)
    return 0

main()
"""),
    dict(name="in_list", cat="语义", feat="G11", desc="x in list（成员测试）",
         code="""def main() -> int:
    xs: list[int] = [1, 2]
    if 1 in xs:
        print(1)
    return 0

main()
"""),
    dict(name="in_dict", cat="语义", feat="G11", desc="k in dict（成员测试）",
         code="""def main() -> int:
    d: dict[str, int] = {}
    d["a"] = 1
    if "a" in d:
        print(1)
    return 0

main()
"""),
    dict(name="fstring_spec", cat="语义", feat="G13", desc="f-string 格式说明 {x:4d}",
         code="""def main() -> int:
    x: int = 3
    s: str = f"{x:4d}"
    print(s)
    return 0

main()
"""),
    dict(name="fstring_plain", cat="语义", feat="OK", desc="f-string 无 spec（R35 已支持，对照）",
         code="""def main() -> int:
    x: int = 1
    s: str = f"v={x}"
    print(s)
    return 0

main()
"""),
    dict(name="empty_list_str_ann", cat="语义", feat="G17", desc="xs: list[str] = []（注解定元素类型）",
         code="""def main() -> int:
    xs: list[str] = []
    xs.append("a")
    print(len(xs))
    return 0

main()
"""),
    dict(name="empty_list_int_ann", cat="语义", feat="OK", desc="xs: list[int] = []（已支持，对照）",
         code="""def main() -> int:
    xs: list[int] = []
    xs.append(1)
    print(len(xs))
    return 0

main()
"""),
    dict(name="ifexp_int", cat="语义", feat="OK", desc="条件表达式（已支持，对照）",
         code="""def main() -> int:
    a: int = 1
    x: int = a if a > 0 else 0
    print(x)
    return 0

main()
"""),
    dict(name="print_str", cat="语义", feat="OK", desc="print(str)（已支持，对照）",
         code="""def main() -> int:
    s: str = "a"
    print(s)
    return 0

main()
"""),
    dict(name="str_index", cat="语义", feat="G19", desc="str 下标读 s[i]（index.get ; str）",
         code="""def main() -> int:
    s: str = "abc"
    c: str = s[0]
    print(c)
    return 0

main()
"""),
    dict(name="str_slice", cat="语义", feat="G19", desc="str 切片 s[i:j]（pa_str_slice）",
         code="""def main() -> int:
    s: str = "abc"
    t: str = s[1:2]
    print(t)
    return 0

main()
"""),
    dict(name="class_field_aug", cat="语义", feat="G20", desc="属性 AugAssign（self.x += 1）",
         code="""class C:
    x: int
    def __init__(self) -> None:
        self.x = 1
    def inc(self) -> None:
        self.x += 1

def main() -> int:
    c: C = C()
    c.inc()
    print(c.x)
    return 0

main()
"""),
    dict(name="isinstance_call", cat="运行期API", feat="REF", desc="isinstance（目标不在用）",
         code="""def main() -> int:
    x: int = 1
    if isinstance(x, int):
        print(1)
    return 0

main()
"""),
]

# Gap definitions: id -> title / counters / minimal repro / expected (reference IR key forms)
FEATURES = collections.OrderedDict([
    ("G1", dict(title="list[类] 容器类型（list[Node]/list[Tok]/list[Group]/list[ArgRec]）",
                counters=["ann:list[class]"], case="class_list_field",
                expect="lower: ann_ty 支持 list[类]；期望 IR list.new{} ; list[Node] / field.get ; list[Node] / pa_list_append(base, v, 1)；asm: list[类] 字段判堆字段（.Ldtor/.Lgcrel），与 stage0 ir -O0 / asm -O0 逐字节")),
    ("G2", dict(title="tuple 类型（注解 tuple[...] + 字面量 + 下标）",
                counters=["ann:tuple", "tuple_expr"], case="tuple_idx",
                expect="期望 IR tuple.new{%a, %b} ; tuple[str, int]；下标 index.get.unchecked base[idx] ; <elem ty>")),
    ("G3", dict(title="dict[str, 类] / list[dict[str, 类]] 注解",
                counters=["ann:dict[class]", "ann:list[dict]"], case="dict_class_ann",
                expect="lower: ann_ty 支持 dict[str, 类]（值类型为堆对象）；asm: dict 字段判堆（dtor/gcrel），字典值 RC 口径同 list[类]")),
    ("G4", dict(title="模块级 import sys",
                counters=["import"], case="import_sys",
                expect="lower: Import sys 为名字声明（无 IR）；随后 sys.argv/stdout/exit 走 runtime 全局；stage0 ir -O0 中无 import 指令")),
    ("G5", dict(title="sys 运行期 API：sys.argv / sys.stdout(.write) / sys.exit",
                counters=["sys.argv", "sys.exit", "sys.stdout", "sys.stderr"], case="sys_argv",
                expect="期望 IR: call.rt pa_sys_argv() ; list[str]；call.rt pa_sys_stream(1) ; file + pa_file_write(file, str) ; call.rt pa_sys_exit(int)")),
    ("G6", dict(title="ord/chr 内建",
                counters=["call:ord", "call:chr"], case="ord_chr",
                expect="期望 IR: call.rt pa_ord(str) ; int；call.rt pa_chr(int) ; str（heap 返回值 rc_temp 口径）")),
    ("G7", dict(title="bytes：bytes([...]) / .decode() / str.encode()（含 bytes 迭代）",
                counters=["call:bytes", "mcall:decode", "mcall:encode"], case="bytes_decode",
                expect="期望 IR: pa_bytes_from_list(list) ; bytes；pa_bytes_decode(bytes) ; str；for b in s.encode() 迭代 bytes 得 int（parser.to_latin1_text/quote_bytes 依赖）")),
    ("G8", dict(title="文件 I/O：open/read/close（read_source 读输入源）",
                counters=["call:open", "mcall:read", "mcall:close"], case="open_read",
                expect="期望 IR: pa_file_open(path, mode, ...) ; file；pa_file_read(file) ; str；close 口径同 stage0 ir -O0")),
    ("G9", dict(title="u64 标量类型（注解/常量/cast_u64/算术/比较）",
                counters=["ann:u64", "call:cast_u64"], case="ann_u64",
                expect="期望 IR: slots s0=u64；const.int <值> ; u64；convert %x ; u64（cast_u64）；bin.add/bin.mul ; u64；cmp.lt ; bool；无溢出 panic（u64 回绕）")),
    ("G10", dict(title="big 类型（注解/大整数字面量/算术/比较）",
                 counters=["ann:big", "big_literal"], case="ann_big",
                 expect="期望 IR: const.big #k ; big；算术走 call.rt pa_big_add/sub/mul/floordiv/mod(...) ; big；比较 pa_big_cmp(...) ; int + cmp；heap RC/dtor/gcrel 口径")),
    ("G11", dict(title="dict 值语义：字面量/下标读写/in（含类字段 dict）",
                 counters=["dict_literal", "subscript:attr", "cmp_in"], case="dict_literal",
                 expect="期望 IR: pa_dict_new(5 参) ; dict[...]；pa_dict_set(dict, key, val)；pa_dict_get(dict, key) ; <值类型>；成员测试按 stage0 ir -O0")),
    ("G12", dict(title="str 比较（==/!= 与序比较）",
                 counters=["cmp_str_typed"], case="str_eq",
                 expect="期望 IR: cmp.eq %a, %b ; bool / cmp.lt ...；asm 复刻 stage0 内联快路径（len+字节比较 + pa_str_eq 慢路径）与 pa_str_cmp + setcc")),
    ("G13", dict(title="str 方法 join/endswith/rfind + format() 内建 + f-string spec",
                 counters=["mcall:join", "mcall:endswith", "mcall:rfind", "call:format", "fstring_spec"],
                 case="str_join",
                 expect="期望 IR: join 等走 pa_str_method(recv, op, a0..a2) 对应 StrOp；format(v, spec) 走 pa_fmt_i64/pa_fmt_f64(v, spec)；f-string spec 同 pa_fmt_*(value, spec)")),
    ("G14", dict(title="list.pop / list.insert",
                 counters=["mcall:pop", "mcall:insert"], case="list_pop",
                 expect="期望 IR: pop 走 call.rt pa_list_del_index(base, idx)；insert 走 call.rt pa_list_insert(base, idx, v, kind)（与 stage0 ir -O0 逐字节）")),
    ("G15", dict(title="raise / try-except",
                 counters=["raise", "try"], case="try_except",
                 expect="期望 IR: pa_exc_value_new(name, msg) ; <Exc>；pa_eh_raise_value_from(exc, 0)；try 块 eh.begin/eh.end/eh.landing.pad/eh.land/eh.leave + pa_exc_matches/pa_exc_accept_value/pa_eh_rethrow")),
    ("G16", dict(title="for 迭代堆元素 list：list[str] / list[类]（+ for c in str）",
                 counters=["for_heap_list_typed", "for_str_typed"], case="for_list_str",
                 expect="期望 IR: len + index.get base[i] 循环；list[str] 元素为堆借用（循环体按 stage0 rc 口径）；for c in str 按码点切片")),
    ("G17", dict(title="空 list 字面量按注解定元素类型（xs: list[str] = []）",
                 counters=["empty_list_ann:nonint"], case="empty_list_str_ann",
                 expect="期望 IR: list.new{} ; list[str]（元素类型取自注解，不先推成 list[int] 再 coerce 失败）")),
    ("G18", dict(title="BoolOp 堆值语义（str 等操作数的 a and b）",
                 counters=["boolop_heap_typed"], case="boolop_value_str",
                 expect="期望 IR: 两个 borrow 槽 + branch 真值 + and.end/and.rhs 块，and.end 对选中值 rc_inc（stage0 ir -O0 形态）")),
    ("G19", dict(title="str 下标读/切片（index.get ; str / pa_str_slice）",
                 counters=["subscript_str_typed", "slice"], case="str_index",
                 expect="期望 IR: index.get %base[%idx] ; str（含 RC temp 口径）；切片 pa_str_slice(base, lo, hi, step)，缺省端/步长按 stage0 ir -O0 的 INT64_MIN 哨兵发")),
    ("G20", dict(title="属性 AugAssign（self.x += v / 类字段增量写）",
                 counters=["augassign:attr"], case="class_field_aug",
                 expect="期望 IR: field.get %base+off ; ty -> bin.add -> field.set %base+off = %r（堆字段还要 retain/dec 旧值），与 stage0 ir -O0 逐字节")),
])


def probe_cases(work, stage0, pc):
    cdir = os.path.join(work, "cases")
    os.makedirs(cdir, exist_ok=True)
    rows = []
    for c in CASES:
        path = os.path.join(cdir, c["name"] + ".py")
        write(path, c["code"])
        rc_s0, _, se_s0 = run([stage0, "build", "-O0", "-o", os.path.join(cdir, "a.out"), path])
        rc_ir, _, _ = run([stage0, "ir", "-O0", path])
        ok_c = probe_one(pc, path, "canonical")
        ok_n = probe_one(pc, path, "native")
        rows.append(dict(name=c["name"], cat=c["cat"], feat=c["feat"], desc=c["desc"],
                         path=path, s0=rc_s0,
                         s0_err=(se_s0.strip().split("\n")[-1] if rc_s0 else ""),
                         ir=(rc_ir == 0), canon=ok_c, native=ok_n))
    return rows


# -------------------------- [4] gap census --------------------------
SCALAR_OK = {"int", "float", "str", "bool", "None", "list[int]", "list[str]",
             "list[bool]", "list[float]", "dict[str, int]", "dict[str, str]",
             "dict[str, bool]"}
BUILTIN_TYS = {"len": "int", "ord": "int", "chr": "str", "open": "file",
               "format": "str", "str": "str", "int": "int", "float": "float",
               "bytes": "bytes", "cast_u64": "u64", "print": "None"}


def ann_text(node):
    try:
        return ast.unparse(node)
    except Exception:
        return "<?>"


class Census:
    def __init__(self):
        self.c = collections.Counter()
        self.first = {}

    def bump(self, key, lineno):
        self.c[key] += 1
        if lineno and (key not in self.first or lineno < self.first[key]):
            self.first[key] = lineno

    def analyze(self, path):
        tree = ast.parse(read(path))
        classes = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
        fields = {}
        for cname, cnode in classes.items():
            for b in cnode.body:
                if isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name):
                    fields.setdefault(b.target.id, ann_text(b.annotation))
        ann_ids = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.AnnAssign):
                ann_ids.add(id(n.annotation))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for a in list(n.args.args) + list(n.args.kwonlyargs):
                    if a is not None and a.annotation is not None:
                        ann_ids.add(id(a.annotation))
                if n.returns is not None:
                    ann_ids.add(id(n.returns))
        var_tys = {}

        def etype(node):
            if node is None:
                return ""
            if isinstance(node, ast.Constant):
                if isinstance(node.value, str):
                    return "str"
                if isinstance(node.value, bool):
                    return "bool"
                if isinstance(node.value, int):
                    return "int"
                if isinstance(node.value, float):
                    return "float"
                return ""
            if isinstance(node, ast.Name):
                return var_tys.get(node.id, "")
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                    and node.value.id == "self":
                return fields.get(node.attr, "")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                return BUILTIN_TYS.get(node.func.id, "")
            if isinstance(node, ast.JoinedStr):
                return "str"
            if isinstance(node, ast.BinOp):
                lt, rt = etype(node.left), etype(node.right)
                if lt == rt and lt:
                    return lt
                if lt and rt and lt in ("int", "bool") and rt in ("int", "bool"):
                    return "int"
                if lt and rt and lt in ("int", "bool", "float") and rt in ("int", "bool", "float"):
                    return "float"
                if lt == "str" and rt == "str" and isinstance(node.op, ast.Add):
                    return "str"
            if isinstance(node, ast.Compare):
                return "bool"
            return ""

        def check_ann(node, lineno):
            if node is None:
                return
            txt = ann_text(node)
            if txt in SCALAR_OK or txt in classes:
                return
            if txt.startswith("list[") and txt[5:-1] in classes:
                self.bump("ann:list[class]", lineno)
            elif txt.startswith("list[list["):
                self.bump("ann:list[list]", lineno)
            elif txt.startswith("tuple["):
                self.bump("ann:tuple", lineno)
            elif txt.startswith("dict[str,"):
                self.bump("ann:dict[class]", lineno)
            elif txt.startswith("list[dict["):
                self.bump("ann:list[dict]", lineno)
            elif txt in ("u64", "big", "bytes"):
                self.bump("ann:" + txt, lineno)
            elif re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", txt):
                # Bare class-name annotation: supported when ann_ty hits CLASS_TYS (cross-module refs are in the table after splicing)
                return
            else:
                self.bump("ann:other", lineno)

        for n in ast.walk(tree):
            if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
                var_tys.setdefault(n.target.id, ann_text(n.annotation))
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for a in list(n.args.args) + list(n.args.kwonlyargs):
                    if a is not None and a.annotation is not None:
                        var_tys.setdefault(a.arg, ann_text(a.annotation))

        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for a in list(n.args.args) + list(n.args.kwonlyargs) + \
                        ([n.args.vararg] if n.args.vararg else []) + \
                        ([n.args.kwarg] if n.args.kwarg else []):
                    if a is not None:
                        check_ann(a.annotation, a.lineno or n.lineno)
                check_ann(n.returns, n.lineno)
                if n.args.defaults or n.args.kw_defaults:
                    self.bump("def:default_param", n.lineno)
                if n.args.vararg:
                    self.bump("def:vararg", n.lineno)
                if n.args.kwarg:
                    self.bump("def:kwarg", n.lineno)
                if n.decorator_list:
                    self.bump("def:decorator", n.lineno)
                for ch in ast.walk(n):
                    if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) and ch is not n:
                        self.bump("def:nested", ch.lineno)
                        break
            if isinstance(n, ast.AnnAssign):
                check_ann(n.annotation, n.lineno)
                if isinstance(n.value, ast.List) and not n.value.elts \
                        and ann_text(n.annotation).startswith("list["):
                    if ann_text(n.annotation) != "list[int]":
                        self.bump("empty_list_ann:nonint", n.lineno)
            if isinstance(n, ast.Import):
                self.bump("import", n.lineno)
            if isinstance(n, ast.ImportFrom):
                self.bump("import_from", n.lineno)
            if isinstance(n, ast.Dict):
                self.bump("dict_literal", n.lineno)
            if isinstance(n, ast.Slice):
                self.bump("slice", n.lineno)
            if isinstance(n, ast.Subscript):
                self.bump("subscript", n.lineno)
                if etype(n.value) == "str":
                    self.bump("subscript_str_typed", n.lineno)
                if isinstance(n.value, ast.Attribute):
                    self.bump("subscript:attr", n.lineno)
            if isinstance(n, ast.BoolOp):
                self.bump("boolop", n.lineno)
                for kid in n.values:
                    kt = etype(kid)
                    if kt and (kt in ("str", "bytes", "big")
                               or kt.startswith(("list[", "dict[")) or kt in classes):
                        self.bump("boolop_heap_typed", n.lineno)
                        break
            if isinstance(n, ast.Raise):
                self.bump("raise", n.lineno)
            if isinstance(n, ast.Try):
                self.bump("try", n.lineno)
            if isinstance(n, ast.IfExp):
                self.bump("ifexp", n.lineno)
            if isinstance(n, ast.Lambda):
                self.bump("lambda", n.lineno)
            if isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                self.bump("comp", n.lineno)
            if isinstance(n, ast.FormattedValue):
                if n.conversion != -1:
                    self.bump("fstring_conversion", n.lineno)
                if n.format_spec is not None:
                    self.bump("fstring_spec", n.lineno)
            if isinstance(n, ast.Compare):
                self.bump("compare", n.lineno)
                ops = [type(o).__name__ for o in n.ops]
                if any(o in ("In", "NotIn") for o in ops):
                    self.bump("cmp_in", n.lineno)
                if any(o in ("Is", "IsNot") for o in ops):
                    self.bump("cmp_is", n.lineno)
                if len(n.ops) > 1:
                    self.bump("cmp_chained", n.lineno)
                operands = [n.left] + list(n.comparators)
                if any(etype(o) == "str" for o in operands):
                    self.bump("cmp_str_typed", n.lineno)
            if isinstance(n, ast.For):
                self.bump("for", n.lineno)
                it = n.iter
                if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) \
                        and it.func.id == "range":
                    self.bump("for_range", n.lineno)
                else:
                    self.bump("for_other", n.lineno)
                    ity = etype(it)
                    if ity == "str":
                        self.bump("for_str_typed", n.lineno)
                    elif ity.startswith("list["):
                        if ity[5:-1] != "int":
                            self.bump("for_heap_list_typed", n.lineno)
                    elif isinstance(it, ast.Constant) and isinstance(it.value, str):
                        self.bump("for_str_typed", n.lineno)
            if isinstance(n, ast.Tuple) and id(n) not in ann_ids:
                self.bump("tuple_expr", n.lineno)
            if isinstance(n, ast.ClassDef):
                if n.bases:
                    self.bump("class_base", n.lineno)
                if n.decorator_list:
                    self.bump("class_decorator", n.lineno)
            if isinstance(n, ast.Call):
                fn = n.func
                if isinstance(fn, ast.Name):
                    nm = fn.id
                    if nm in ("ord", "chr", "bytes", "open", "isinstance", "format",
                              "cast_u64", "type", "getattr", "enumerate", "zip", "map",
                              "filter", "min", "max", "input", "next", "iter"):
                        self.bump("call:" + nm, n.lineno)
                elif isinstance(fn, ast.Attribute):
                    if not (isinstance(fn.value, ast.Name) and fn.value.id == "self"):
                        self.bump("mcall:" + fn.attr, n.lineno)
            if isinstance(n, ast.Attribute):
                if isinstance(n.value, ast.Name) and n.value.id == "sys":
                    self.bump("sys." + n.attr, n.lineno)
            if isinstance(n, ast.Assign):
                for tg in n.targets:
                    if isinstance(tg, (ast.Tuple, ast.List)):
                        self.bump("assign_destructure", n.lineno)
            if isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Attribute):
                self.bump("augassign:attr", n.lineno)
            if isinstance(n, (ast.If, ast.While)):
                if etype(n.test) == "str":
                    self.bump("truthy_str_typed", n.lineno)
            if isinstance(n, ast.Constant) and isinstance(n.value, int) \
                    and not isinstance(n.value, bool) and abs(n.value) > (2 ** 63 - 1):
                self.bump("big_literal", n.lineno)
        return self.c, self.first


def census(work):
    per_module = {}
    mods = [("lexer.py", os.path.join(MODULE_DIR, "lexer.py")),
            ("parser.py", os.path.join(MODULE_DIR, "parser.py")),
            ("desugar.py", os.path.join(MODULE_DIR, "desugar.py"))]
    for label, path in mods:
        cs = Census()
        cnt, first = cs.analyze(path)
        per_module[label] = dict(counts=dict(cnt),
                                 first={k: (label, v) for k, v in first.items()})
    per_layer = {}
    for name in ("L0_lexer", "L1_parser", "L2_frontend", "L3_full"):
        cs = Census()
        cnt, first = cs.analyze(os.path.join(work, "amal", name + ".py"))
        per_layer[name] = dict(counts=dict(cnt), first=first)
    existing = {}
    rc, out, err = run([sys.executable,
                        os.path.join(ROOT, "tools", "selfhost_gap_census.py"),
                        os.path.join(MODULE_DIR, "lexer.py"),
                        os.path.join(MODULE_DIR, "parser.py"),
                        os.path.join(MODULE_DIR, "desugar.py")], timeout=180)
    for ln in out.splitlines():
        parts = ln.split("\t")
        if len(parts) == 3 and parts[0] == "TOTAL":
            existing[parts[1]] = int(parts[2])
    return per_module, per_layer, existing


# -------------------------- [5] gap list --------------------------
def feature_count(per_module, feats):
    total = 0
    loc = None
    for f in ("lexer.py", "parser.py", "desugar.py"):
        x = per_module[f]
        for c in feats:
            n = x["counts"].get(c, 0)
            total += n
            if n and loc is None:
                loc = (f, x["first"].get(c, (f, 0))[1])
    return total, loc


def case_by_name(rows, name):
    for r in rows:
        if r["name"] == name:
            return r
    return None


def gap_list(per_module, case_rows):
    out = []
    for gid, f in FEATURES.items():
        n, loc = feature_count(per_module, f["counters"])
        row = case_by_name(case_rows, f["case"])
        status = "N/A"
        err = ""
        if row is not None:
            if row["canon"]["rc"] == 0:
                status = "已支持"
            else:
                status = "缺"
                err = row["canon"]["msg"]
        out.append(dict(id=gid, title=f["title"], count=n,
                        loc=("%s:%d" % loc) if loc else "-", case=f["case"],
                        status=status, err=err, expect=f["expect"],
                        counters=f["counters"]))
    return out


SYMPTOMS = [
    ("statement leaf Import", "import"),
    ("unsupported: import", "import"),
    ("from-import", "import_from"),
    ("list element type", "ann:list[class]"),
    ("annotation Subscript", "ann:tuple"),
    ("annotation Name(u64)", "ann:u64"),
    ("annotation Name(big)", "ann:big"),
    ("dict key/value type", "ann:dict[class]"),
    ("class decorator", "class_decorator"),
    ("statement Raise", "raise"),
    ("statement kind TRY", "try"),
    ("call to unknown function ord", "call:ord"),
    ("call to unknown function chr", "call:chr"),
    ("call to unknown function bytes", "call:bytes"),
    ("call to unknown function open", "call:open"),
    ("call to unknown function format", "call:format"),
    ("call to unknown function isinstance", "call:isinstance"),
    ("subscript base type str", "subscript"),
    ("comparison on non-int", "cmp_str_typed"),
    ("expression kind LABELED", "dict_literal"),
    ("boolop on str", "boolop_heap_typed"),
    ("for iterable type list[", "for_heap_list_typed"),
    ("coerce list[int]", "empty_list_ann:nonint"),
    ("method call .join", "mcall:join"),
    ("method call .decode", "mcall:decode"),
    ("method call .pop", "mcall:pop"),
    ("method call .insert", "mcall:insert"),
    ("non-name augassign", "augassign:attr"),
    ("big/int-typed constant", "big_literal"),
    ("unknown name sys", "sys.argv"),
]


def symptom_loc(msg, per_layer):
    for sub, key in SYMPTOMS:
        if sub in msg:
            if key in per_layer["L3_full"]["first"]:
                return key + "@L3:" + str(per_layer["L3_full"]["first"][key])
            return key
    return ""


# -------------------------- main flow --------------------------
def default_stage0():
    cands = []
    if os.environ.get("PYADAMAS_STAGE0"):
        cands.append(os.environ["PYADAMAS_STAGE0"])
    cands += [os.path.join(ROOT, "build", "lead", "pyadamas"),
              os.path.join(ROOT, "build", "dev", "pyadamas"),
              os.path.join(ROOT, "build", "release", "pyadamas")]
    w = shutil.which("pyadamas")
    if w:
        cands.append(w)
    for c in cands:
        if os.access(c, os.X_OK):
            return c
    return cands[0] if cands else "pyadamas"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage0", default=default_stage0())
    ap.add_argument("--pa-compiler", default="")
    ap.add_argument("--corpus-limit", type=int, default=30)
    ap.add_argument("--work", default="")
    ap.add_argument("--accept-bin", default="",
                    help="用给定的前端二进制跑 tokens/ast 语料对拍（自检/stage1 验收用）")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    stage0 = os.path.abspath(args.stage0)
    if not os.access(stage0, os.X_OK):
        sys.stderr.write("probe: stage0 compiler not executable: " + stage0 + "\n")
        return 2
    work = args.work or tempfile.mkdtemp(prefix="stage1-probe-")
    os.makedirs(work, exist_ok=True)
    report = []

    def out(s=""):
        report.append(s)
        print(s)

    out("# selfhost stage1 probe")
    out("stage0 = " + stage0)
    out("work   = " + work)

    global MODULE_DIR
    MODULE_DIR = os.path.join(work, "modules")
    os.makedirs(MODULE_DIR, exist_ok=True)
    MF.emit_modules(MODULE_DIR)
    sources = gen_sources(work)
    out("\n## 1. 分层拼合（amalgamation）")
    for name, meta in sources.items():
        out("  %-22s %5d 行  %s" % (name, meta["lines"], meta["desc"]))
    dup = sources["L3_full"].get("dup_tops", [])
    out("  L3 顶层重名: " + ("无" if not dup else str(dup)))

    bins = build_layers(work, stage0, sources)
    out("\n## 2. stage0 基线编译 + tokens/ast 对拍（tests/run，limit=%d）" % args.corpus_limit)
    bad_build = [n for n, b in bins.items() if b["rc"] != 0]
    if bad_build:
        for n in bad_build:
            out("  BUILD FAIL " + n + ":\n" + bins[n]["err"][:500])
        return 2
    for n, b in bins.items():
        out("  build %-12s %6d ms" % (n, b["ms"]))
    base = baseline(work, stage0, bins, args.corpus_limit)
    st = base["st"]
    out("  corpus files=%d | stage0 tokens ok=%d ast ok=%d" %
        (base["files"], st.get("tok_ref", 0), st.get("ast_ref", 0)))
    out("  L0 tokens  : ok=%d bad=%d" % (st.get("tok_ok", 0), st.get("tok_bad", 0)))
    out("  L2 ast     : ok=%d bad=%d" % (st.get("l2_ast_ok", 0), st.get("l2_ast_bad", 0)))
    out("  L1 raw ast : same-as-stage0=%d diff=%d（diff=未做 desugar，预期）run_err=%d" %
        (st.get("l1_ast_same", 0), st.get("l1_ast_diff", 0), st.get("l1_run_err", 0)))
    out("  L3 dual    : tokens ok=%d bad=%d | ast ok=%d bad=%d" %
        (st.get("l3_tok_ok", 0), st.get("l3_tok_bad", 0),
         st.get("l3_ast_ok", 0), st.get("l3_ast_bad", 0)))
    for f in base["fails"]:
        out("  FAIL " + " | ".join(str(x) for x in f))
    baseline_ok = (st.get("tok_bad", 0) == 0 and st.get("l2_ast_bad", 0) == 0
                   and st.get("l3_tok_bad", 0) == 0 and st.get("l3_ast_bad", 0) == 0)

    if args.pa_compiler:
        pc = os.path.abspath(args.pa_compiler)
        pc_info = dict(exe=pc, rc=0, ms=0, lines=0)
    else:
        pc_info = build_pa_compiler(work, stage0)
        pc = pc_info["exe"]
    out("\n## 3. pa_compiler（%s）" % ("复用 " + pc if args.pa_compiler else
        "构建 %d 行 / %d ms" % (pc_info["lines"], pc_info["ms"])))
    if pc_info.get("rc", 0) != 0:
        out("  BUILD FAIL:\n" + pc_info.get("err", "")[:800])
        return 2

    per_module, per_layer, existing = census(work)
    modules = ["lexer.py", "parser.py", "desugar.py", "frontend.py"]
    lay_rows, mod_rows, diag_rows = probe_compiler(pc, sources, modules)

    def loc_of(msg):
        return symptom_loc(msg, per_layer)

    out("\n### 3.1 分层尝试（natural）")
    for r in lay_rows:
        out("  %-12s canonical rc=%-3d %-58s | native rc=%-3d %s" % (
            r["label"], r["ok_c"]["rc"],
            (r["ok_c"]["msg"][:44] + "  [" + loc_of(r["ok_c"]["msg"]) + "]")
            if r["ok_c"]["rc"] else "(accept)",
            r["ok_n"]["rc"], r["ok_n"]["msg"][:50] or "(accept)"))
    out("\n### 3.2 selfhost 模块尝试")
    for r in mod_rows:
        out("  %-12s canonical rc=%-3d %-58s | native rc=%-3d %s" % (
            r["label"], r["ok_c"]["rc"],
            (r["ok_c"]["msg"][:44] + "  [" + loc_of(r["ok_c"]["msg"]) + "]")
            if r["ok_c"]["rc"] else "(accept)",
            r["ok_n"]["rc"], r["ok_n"]["msg"][:50] or "(accept)"))
    out("\n### 3.3 诊断变体（去 import sys；非合法 stage1 源码，只用于看下一堵墙）")
    for r in diag_rows:
        out("  %-20s canonical rc=%-3d %s" % (r["label"], r["ok_c"]["rc"],
                                              r["ok_c"]["msg"][:100] or "(accept)"))

    if args.accept_bin:
        exe = os.path.abspath(args.accept_bin)
        out("\n### 3.4 --accept-bin 前端对拍: " + exe)
        acc = frontend_diff(exe, stage0, args.corpus_limit)
        ast_ = acc["st"]
        out("  tokens %d/%d | ast %d/%d" % (ast_.get("tok_ok", 0), ast_.get("tok_ref", 0),
                                            ast_.get("ast_ok", 0), ast_.get("ast_ref", 0)))
        for f in acc["fails"]:
            out("  FAIL " + " | ".join(str(x) for x in f))

    l3 = [r for r in lay_rows if r["label"] == "L3_full"][0]
    if l3["ok_c"]["rc"] == 0:
        # stage1 acceptance: pa_compiler accepts L3 -> assemble+link -> run tokens/ast diff
        s_path = os.path.join(work, "L3_full.stage1.s")
        rc = run([pc, sources["L3_full"]["path"], s_path, "--mode=canonical"])[0]
        rt_o = os.path.join(os.path.dirname(stage0), "rt.o")
        exe2 = os.path.join(work, "L3_full.stage1")
        link = run(["cc", "-O0", "-o", exe2, s_path, rt_o, "-lm", "-lpthread", "-ldl"]) \
            if (rc == 0 and os.path.exists(rt_o)) else (1, "", "no rt.o or compile fail")
        out("\n### 3.4 stage1 验收（pa_compiler 产物）")
        if link[0] == 0:
            acc = frontend_diff(exe2, stage0, args.corpus_limit)
            ast_ = acc["st"]
            out("  tokens %d/%d | ast %d/%d" % (ast_.get("tok_ok", 0), ast_.get("tok_ref", 0),
                                                ast_.get("ast_ok", 0), ast_.get("ast_ref", 0)))
            for f in acc["fails"]:
                out("  FAIL " + " | ".join(str(x) for x in f))
        else:
            out("  L3 canonical 已接受，但汇编/链接失败: " + str(link[2])[:300])
    else:
        out("\n### 3.4 stage1 验收：未触发（L3 canonical 仍被拒绝，首错见 3.1）")

    out("\n## 4. 最小 repro 矩阵（%d 例；每例先用 stage0 验证是合法 pa）" % len(CASES))
    case_rows = probe_cases(work, stage0, pc)
    illegal = [r for r in case_rows if r["s0"] != 0 or not r["ir"]]
    out("  stage0 合法性: %d/%d（非法例：%s）" %
        (len(case_rows) - len(illegal), len(case_rows),
         ",".join(r["name"] for r in illegal) or "无"))
    for cat in ("构造", "注解", "运行期API", "语义"):
        out("\n  [%s]" % cat)
        for r in case_rows:
            if r["cat"] != cat:
                continue
            mark = "OK" if r["canon"]["rc"] == 0 else "缺"
            out("  %-22s %-3s canon rc=%-3d %-55s native=%s" % (
                r["name"], mark, r["canon"]["rc"], r["canon"]["msg"][:55],
                ("OK" if r["native"]["rc"] == 0 else "rej")))

    out("\n## 5. 缺口量化")
    out("\n### 5.1 现有 tools/selfhost_gap_census.py 口径（static 上界；TOTAL）")
    keys = ["ann_ok", "ann_unsup", "node:Import", "node:ImportFrom", "node:ClassDef",
            "node:Dict", "node:Subscript", "node:Slice", "node:BoolOp", "node:Raise",
            "node:Try", "node:Tuple", "node:JoinedStr", "node:fstring_value",
            "call:ord", "call:chr", "call:bytes", "call:open", "call:str", "call:int"]
    out("  " + " | ".join("%s=%s" % (k, existing.get(k, 0)) for k in keys))
    out("  注：method:UNSUP 列对本前端无意义（大量 self.xxx 自方法），不要当缺口读。")

    out("\n### 5.2 原文件口径（含被拼合裁掉的 main；首现 file:line）")
    show = ["import", "ann:list[class]", "ann:tuple", "ann:dict[class]", "ann:list[dict]",
            "ann:u64", "ann:big", "dict_literal", "subscript", "subscript_str_typed",
            "slice", "cmp_str_typed", "boolop", "boolop_heap_typed", "raise", "try",
            "for", "for_other", "for_heap_list_typed", "for_str_typed", "tuple_expr",
            "empty_list_ann:nonint", "fstring_spec", "call:ord", "call:chr", "call:bytes",
            "call:open", "call:format", "call:cast_u64", "mcall:join", "mcall:endswith",
            "mcall:rfind", "mcall:decode", "mcall:encode", "mcall:read", "mcall:close",
            "mcall:pop", "mcall:insert", "sys.argv", "sys.exit", "sys.stdout",
            "big_literal"]
    out("  %-28s %6s %6s %6s  %s" % ("counter", "lexer", "parser", "desugar", "first"))
    for k in show:
        cells = []
        total = 0
        loc = None
        for m in ("lexer.py", "parser.py", "desugar.py"):
            n = per_module[m]["counts"].get(k, 0)
            cells.append(n)
            total += n
            if n and loc is None:
                loc = (m, per_module[m]["first"].get(k, (m, 0))[1])
        if total == 0:
            continue
        out("  %-28s %6d %6d %6d  %s" % (k, cells[0], cells[1], cells[2],
                                          ("%s:%d" % loc) if loc else "-"))

    out("\n### 5.3 分层口径（拼合后实际交给 pa_compiler 的源）")
    keys2 = ["import", "ann:list[class]", "ann:tuple", "ann:dict[class]", "ann:u64",
             "ann:big", "dict_literal", "subscript", "slice", "boolop", "raise", "try",
             "for_other", "tuple_expr", "empty_list_ann:nonint"]
    out("  %-24s %8s %8s %8s %8s" % ("counter", "L0", "L1", "L2", "L3"))
    for k in keys2:
        vs = [per_layer[n]["counts"].get(k, 0) for n in
              ("L0_lexer", "L1_parser", "L2_frontend", "L3_full")]
        if sum(vs) == 0:
            continue
        out("  %-24s %8d %8d %8d %8d" % (k, vs[0], vs[1], vs[2], vs[3]))

    gaps = gap_list(per_module, case_rows)
    out("\n## 6. 距 stage1-frontend 的缺口清单（按首次出现排序）")
    out("  %-4s %-6s %-16s %-4s %-20s %s" % ("id", "count", "first", "st", "case", "counters"))
    for g in gaps:
        if g["count"] == 0 and g["status"] != "缺":
            continue
        out("  %-4s %-6d %-16s %-4s %-20s %s" % (
            g["id"], g["count"], g["loc"], g["status"], g["case"],
            ",".join(g["counters"])))
        if g["status"] == "缺":
            out("       首错: " + g["err"])
            out("       期望: " + g["expect"])

    summary = dict(stage0=stage0, work=work, baseline=base, layers=lay_rows,
                   modules=mod_rows, diag=diag_rows, cases=case_rows,
                   gap=gaps, existing_census=existing,
                   per_module={m: per_module[m]["counts"] for m in per_module},
                   per_layer={m: per_layer[m]["counts"] for m in per_layer})
    write(os.path.join(work, "summary.json"),
          json.dumps(summary, indent=1, ensure_ascii=False))
    write(os.path.join(work, "report.md"), "\n".join(report) + "\n")
    out("\n(工件: %s/report.md, %s/summary.json)" % (work, work))
    return 0 if baseline_ok else 1


if __name__ == "__main__":
    sys.exit(main())
