#!/usr/bin/env python3
"""tools/selfhost_l5_gaps.py -- stage1-full reconnaissance: L5 (the whole selfhost compiler) gap list.

Background: stage1-frontend is at 4/5 (L0..L3 are accepted by pa_compiler canonical, L4
only lacks `str.split`). The next layer is L5 = the whole selfhost compiler:
lexer/parser/desugar/typecheck + the lower three shards + asm four shards + pa_compiler
driver (the L5_full layer of tools/selfhost_splice.py). This tool only does
reconnaissance measurement; it does not modify selfhost/*.py:

  1. Build pa_compiler on the fly with the reference compiler (the compiler splice source),
     run canonical on the L5 splice and record the first error;
  2. Run canonical on the "compiler splice source" itself (stage2 self-compile rehearsal),
     recording the first error;
  3. Chase by neutralizing (bypassing) the first error round by round: each round records
     one gap + neutralization method until accepted/no rule. The chase is measured on the
     L5 splice (the deduplicated acceptance target); the 6 groups of duplicated bindings
     copied at shard boundaries are deterministically deduplicated during splice by
     tools/selfhost_splice.py dedupe_shadowed (original selfhost/*.py untouched), so
     duplicate defs no longer appear in the L5 gap chain;
  4. Minimal repro matrix: one reference-compiler-valid tiny case per gap class, recording
     the expected reference-compiler `ir -O0` form; the duplicate def case is listed
     separately as "avoided by splice dedupe" (no longer counted as an L5 gap);
  5. Static census: frequency of class decorators/implicit fields/non-Name AugAssign/
     duplicate defs in the compiler shards; also outputs the L5 splice's dup_tops and
     dedupe decision list (splice self-check).

Usage:
  python3 tools/selfhost_l5_gaps.py [--stage0 PATH] [--work DIR] [--json FILE]
                                    [--rounds N] [--no-chase]

Exit code: 0 = completed; 2 = environment problem (missing reference compiler / splice or build failed).
"""
import argparse
import ast
import collections
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SELFHOST = os.path.join(ROOT, "src")
TOOLS = os.path.join(ROOT, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import selfhost_splice as S  # noqa: E402
import selfhost_manifest as MF  # noqa: E402

NL = chr(10)
PC_PREFIX = "pa_compiler: "
HEAD = "import sys" + NL
# Static audit scans reconstructed logical source files so line numbers match originals.
COMPILER_FILES = ["asm.py", "lower.py", "pa_compiler.py"]
FRONT_FILES = ["lexer.py", "parser.py", "desugar.py", "typecheck.py"]
ANALYSIS_DIR = SELFHOST


def read(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def write(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)


def first_err(stderr):
    for ln in stderr.decode("utf-8", "replace").split(NL):
        s = ln.strip()
        if not s or s.startswith("stats "):
            continue
        if s.startswith(PC_PREFIX):
            s = s[len(PC_PREFIX):]
        return s
    return ""


def attempt(pc, path, out, timeout=900):
    t0 = time.time()
    rc, outb, errb = S.run_bytes([pc, path, out, "--mode=canonical"], timeout=timeout)
    return dict(rc=rc, accepted=(rc == 0), ms=int((time.time() - t0) * 1000),
                first_error=(first_err(errb) if rc != 0 else ""),
                asm_lines=(len(read(out).split(NL)) if rc == 0 and os.path.exists(out) else 0))


def attempt_text(pc, text, work):
    p = os.path.join(work, "l5_gaps_chase.py")
    write(p, text)
    out = os.path.join(work, "l5_gaps_chase.s")
    if os.path.exists(out):
        os.remove(out)
    return attempt(pc, p, out)


# Neutralization bypass chain used only to rank the next gap, not as a fix.

def patch_class_decorator(src):
    n = len(re.findall(r"^@dataclass[ \t]*$", src, flags=re.M))
    src = re.sub(r"^@dataclass[ \t]*" + NL, "", src, flags=re.M)
    m = len(re.findall(r"^from dataclasses import dataclass[ \t]*$", src, flags=re.M))
    src = re.sub(r"^from dataclasses import dataclass[ \t]*" + NL, "", src, flags=re.M)
    return src, "删去 @dataclass 与 from dataclasses import dataclass", dict(decorators=n, imports=m)


def patch_from_import(src):
    pat = re.compile(r"^from [\w.]+ import [^" + NL + r"]*" + NL, re.M)
    src, n = pat.subn("", src)
    return src, "删去全部 from-import 行", dict(imports=n)


def patch_implicit_field_name(src, cls, fld, val):
    pat = re.compile(r"^(\s*)self\." + re.escape(fld) + r" = " + re.escape(val) + r"\s*$", re.M)
    src, n = pat.subn(lambda mm: mm.group(1) + "pass  # l5probe", src)
    return src, "中和隐式字段 " + cls + "." + fld + " = " + val + "（局部名推断未建模）", dict(sites=n)


def patch_implicit_field_kind(src, cls, fld, kind, rest):
    pat = re.compile(r"^(\s*)self\." + re.escape(fld) + r" = .*$", re.M)
    src, n = pat.subn(lambda mm: mm.group(1) + "pass  # l5probe", src)
    return src, "中和隐式字段 " + cls + "." + fld + " 的全部赋值（" + kind + " " + rest + "）", dict(sites=n)


def patch_import(src, mod):
    src = re.sub(r"^import " + re.escape(mod) + r"[ \t]*" + NL, "", src, flags=re.M)
    if mod == "time":
        src = src.replace("time.perf_counter()", "0.0")
        return src, "删去 import time，time.perf_counter() -> 0.0", dict(sites=1)
    return src, "删去 import " + mod, dict(sites=0)


def patch_split(src):
    pat = re.compile(r"([A-Za-z_][\w.]*)\.split\([^()]*\)")
    src, n = pat.subn(lambda mm: "[" + mm.group(1) + "]", src)
    return src, "X.split(...) -> [X]（返回 list[str]，类型面等价）", dict(sites=n)


def patch_nonname_augassign(src):
    # Only subscript targets are unsupported; attribute targets are accepted.
    pat = re.compile(r"^(\s*)[A-Za-z_][\w.]*\[[^" + NL + r"]+?\]"
                     r"\s(\+=|-=|\*=|//=|%=|/=|&=|\|=|\^=|<<=|>>=)\s.*$", re.M)
    src, n = pat.subn(lambda mm: mm.group(1) + "pass  # l5probe aug", src)
    return src, "中和下标目标 AugAssign（非 Name；属性目标已被接受）", dict(sites=n)


def apply_bypass(msg, src):
    if msg.startswith("unsupported: "):
        msg = msg[len("unsupported: "):]
    if msg == "class decorator":
        return patch_class_decorator(src)
    if msg == "from-import":
        return patch_from_import(src)
    m = re.match(r"implicit field (\w+)\.(\w+) initializer name (\w+)", msg)
    if m:
        return patch_implicit_field_name(src, m.group(1), m.group(2), m.group(3))
    m = re.match(r"implicit field (\w+)\.(\w+) initializer kind (\w+) (.+)$", msg)
    if m:
        return patch_implicit_field_kind(src, m.group(1), m.group(2), m.group(3), m.group(4))
    m = re.match(r"import (\w+)$", msg)
    if m:
        return patch_import(src, m.group(1))
    m = re.match(r"method call \.(\w+)$", msg)
    if m and m.group(1) == "split":
        return patch_split(src)
    if msg == "non-name augassign target":
        return patch_nonname_augassign(src)
    return None


def chase(pc, src, work, max_rounds):
    steps = []
    for step in range(max_rounds):
        res = attempt_text(pc, src, work)
        row = dict(step=step, msg=res["first_error"], accepted=res["accepted"],
                   ms=res["ms"])
        steps.append(row)
        if res["accepted"]:
            break
        byp = apply_bypass(res["first_error"], src)
        if byp is None:
            row["stopped"] = True
            break
        src, desc, meta = byp
        row["patch"] = desc
        row["patch_meta"] = meta
    return steps, src


def build_cases():
    cases = []

    def add(name, cat, desc, body, avoided=False):
        cases.append(dict(name=name, cat=cat, desc=desc, code=HEAD + body,
                          avoided=avoided))

    add("class_decorator_dataclass", "类/装饰器",
        "@dataclass 类装饰器（asm_parse.py 的 Inst/Tok 等 2 处；类预扫描在方法体之前命中）",
        "from dataclasses import dataclass" + NL +
        "@dataclass" + NL +
        "class P:" + NL +
        "    x: int" + NL +
        "    y: int" + NL +
        "def main() -> int:" + NL +
        "    p: P = P(1, 2)" + NL +
        "    print(p.x + p.y)" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL)
    add("from_import_dataclasses", "导入",
        "from-import（dataclasses；splice 会把同层 from-import 去掉，但 stdlib 的保留）",
        "from dataclasses import dataclass" + NL +
        "def main() -> int:" + NL +
        "    print(1)" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL)
    add("implicit_field_from_local", "隐式字段",
        "隐式字段在非 __init__ 方法里由**局部变量**赋值（lower_base UMap.buckets = nb）",
        "class A:" + NL +
        "    def __init__(self) -> None:" + NL +
        "        self.x = 1" + NL +
        "    def setv(self, p: int) -> None:" + NL +
        "        q: int = p + 1" + NL +
        "        self.x = q" + NL +
        "def main() -> int:" + NL +
        "    a: A = A()" + NL +
        "    a.setv(1)" + NL +
        "    print(a.x)" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL)
    add("implicit_field_unary", "隐式字段",
        "隐式字段由一元表达式赋值（UMap.before = -1）",
        "class B:" + NL +
        "    def __init__(self) -> None:" + NL +
        "        self.v = 0" + NL +
        "    def reset(self) -> None:" + NL +
        "        self.v = -1" + NL +
        "def main() -> int:" + NL +
        "    b: B = B()" + NL +
        "    b.reset()" + NL +
        "    print(b.v)" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL)
    add("import_time_perf", "导入/内建模块",
        "import time + time.perf_counter()（pa_compiler.py 计时统计用 8 处）",
        "import time" + NL +
        "def main() -> int:" + NL +
        "    t: float = time.perf_counter()" + NL +
        "    print(t > 0.0)" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL)
    add("str_split", "str 方法",
        "str.split（L4 唯一缺口，编译器段 asm_parse.py:724/1150/1247、pa_compiler.py:2238/2247 也在用）",
        "def main() -> int:" + NL +
        "    s: str = " + chr(39) + "a b c" + chr(39) + NL +
        "    parts: list[str] = s.split(" + chr(39) + " " + chr(39) + ")" + NL +
        "    print(len(parts))" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL)
    add("augassign_subscript", "AugAssign",
        "下标目标 AugAssign（asm_emit/lower_base 的 r[i+j] += ...、use_count[u] += 1）",
        "def main() -> int:" + NL +
        "    xs: list[int] = [1, 2, 3]" + NL +
        "    i: int = 0" + NL +
        "    xs[i] += 1" + NL +
        "    print(xs[0])" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL)
    add("augassign_attr", "AugAssign",
        "属性目标 AugAssign（lower_base UMap.size/pa_compiler Native.labeln += 1）",
        "class C:" + NL +
        "    def __init__(self) -> None:" + NL +
        "        self.n = 0" + NL +
        "    def bump(self) -> None:" + NL +
        "        self.n += 1" + NL +
        "def main() -> int:" + NL +
        "    c: C = C()" + NL +
        "    c.bump()" + NL +
        "    print(c.n)" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL)
    add("duplicate_top_def", "重名 def（R41 已由 splice 去重规避）",
        "同层同名顶层 def：pa 编译器 lower_stmt.gen_funcdef 不建模重名（报 function "
        "index order mismatch）。R41 起 L5 拼接期由 tools/selfhost_splice.py 的 "
        "dedupe_shadowed 确定性去重（6 组拆分边界复制绑定），本 case 不再计为 L5 缺口；"
        "仅作「pa 编译器本身仍不支持重名」的记录。",
        "def f(x: int) -> int:" + NL +
        "    return x + 1" + NL +
        "def f(x: int) -> int:" + NL +
        "    return x + 2" + NL +
        "def main() -> int:" + NL +
        "    print(f(1))" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL,
        avoided=True)
    add("ifexp_ternary", "对照（预期接受）",
        "条件表达式（编译器段 20 处；L4 前端无此形态，预期 pc 已支持）",
        "def main() -> int:" + NL +
        "    x: int = 1 if True else 2" + NL +
        "    print(x)" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL)
    add("list_list_ann", "对照（预期接受）",
        "list[list[int]] 注解与嵌套容器（lower/asm 段大量使用）",
        "def main() -> int:" + NL +
        "    xs: list[list[int]] = []" + NL +
        "    ys: list[int] = [1, 2]" + NL +
        "    xs.append(ys)" + NL +
        "    print(len(xs))" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL)
    return cases


IR_INTEREST = ("class c", " = field.", " = list.", " = dict.", " = str.", " = tuple.",
               " = bin.", " = cmp.", "branch", "call.rt", " = const.", "convert",
               "index.", " = func.", "func f", " = obj.new", " = call")
IR_SKIP = ("pa_rc_mark", "pa_rc_inc", "pa_rc_dec", "load.global", "store.global",
           "; globals", "global g", "string #", "slots:", "bb0 (entry)")


def ir_excerpt(stage0, path):
    env = S.stage0_contract_env()
    rc, out, err = S.run_bytes([stage0, "ir", "-O0", path], timeout=180, env=env)
    if rc != 0:
        return ""
    keep = []
    for ln in out.decode("utf-8", "replace").splitlines():
        s = ln.strip()
        if not s or any(t in s for t in IR_SKIP):
            continue
        if not any(t in s for t in IR_INTEREST):
            continue
        keep.append(s)
        if len(keep) >= 10:
            break
    return " ; ".join(keep)[:460]


def run_cases(stage0, pc, work, cases):
    cdir = os.path.join(work, "l5cases")
    os.makedirs(cdir, exist_ok=True)
    rows = []
    for case in cases:
        p = os.path.join(cdir, case["name"] + ".py")
        write(p, case["code"])
        s0 = S.run_bytes([stage0, "build", "-O0", "-o",
                          os.path.join(cdir, case["name"] + ".bin"), p], timeout=300)
        out = os.path.join(cdir, case["name"] + ".s")
        if os.path.exists(out):
            os.remove(out)
        res = attempt(pc, p, out)
        rows.append(dict(name=case["name"], cat=case["cat"], desc=case["desc"],
                         path=p, s0_rc=s0[0], canon_rc=res["rc"],
                         canon_err=res["first_error"],
                         avoided=bool(case.get("avoided")),
                         ir=(ir_excerpt(stage0, p) if s0[0] == 0 else ""),
                         gap=(s0[0] == 0 and res["rc"] != 0 and
                              not case.get("avoided"))))
    return rows


def collect_tops(tree):
    """Top-level binding names (def/class/single-name global assign/annotated assign) -> first defining line.

    Global assignments are included too: shard boundaries also copy the EXC_TYPE_NAMES global list."""
    tops = collections.OrderedDict()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            tops.setdefault(n.name, n.lineno)
        elif isinstance(n, ast.Assign):
            if len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                tops.setdefault(n.targets[0].id, n.lineno)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            tops.setdefault(n.target.id, n.lineno)
    return tops


def census(src_path):
    src = read(src_path)
    tree = ast.parse(src)
    c = collections.Counter()
    first = {}

    def bump(k, ln):
        c[k] += 1
        if ln and (k not in first or ln < first[k]):
            first[k] = ln

    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef):
            for d in n.decorator_list:
                bump("classdeco", n.lineno)
            if n.bases:
                bump("class:bases", n.lineno)
        if isinstance(n, ast.IfExp):
            bump("ifexp", n.lineno)
        if isinstance(n, ast.ImportFrom):
            bump("import:from:" + str(n.module), n.lineno)
        if isinstance(n, ast.Import):
            for al in n.names:
                bump("import:" + al.name.split(".")[0], n.lineno)
        if isinstance(n, ast.AugAssign):
            if isinstance(n.target, ast.Name):
                bump("aug:Name", n.lineno)
            elif isinstance(n.target, ast.Attribute):
                bump("aug:Attribute", n.lineno)
            elif isinstance(n.target, ast.Subscript):
                bump("aug:Subscript", n.lineno)
            else:
                bump("aug:other", n.lineno)
        if isinstance(n, (ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp)):
            bump("comp", n.lineno)
        if isinstance(n, ast.Lambda):
            bump("lambda", n.lineno)
        if isinstance(n, ast.JoinedStr):
            bump("fstring", n.lineno)
        if isinstance(n, ast.Try):
            if n.finalbody:
                bump("try:finally", n.lineno)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            bump("mcall:" + n.func.attr, n.lineno)
    return c, first, tree


def implicit_field_census(tree):
    """Implicit field assignment census: class bodies without annotations, classified by `self.f = <value>` in methods."""
    c = collections.Counter()
    sites = []
    for cd in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
        decl = set()
        for b in cd.body:
            if isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name):
                decl.add(b.target.id)
        for fn in cd.body:
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            params = set()
            for a in list(fn.args.posonlyargs) + list(fn.args.args) + list(fn.args.kwonlyargs):
                params.add(a.arg)
            for st in ast.walk(fn):
                if not isinstance(st, ast.Assign):
                    continue
                for tg in st.targets:
                    if not (isinstance(tg, ast.Attribute) and isinstance(tg.value, ast.Name)
                            and tg.value.id == "self"):
                        continue
                    if tg.attr in decl:
                        continue
                    v = st.value
                    if isinstance(v, ast.Constant):
                        kind = "const" if v.value is not None else "none"
                    elif isinstance(v, ast.List):
                        kind = "listlit" if v.elts else "emptylist"
                    elif isinstance(v, ast.Name):
                        kind = "param" if v.id in params else "local"
                    elif isinstance(v, ast.UnaryOp):
                        kind = "unary:" + type(v.op).__name__
                    elif isinstance(v, ast.BinOp):
                        kind = "binop"
                    elif isinstance(v, ast.Attribute):
                        kind = "attr"
                    elif isinstance(v, ast.Subscript):
                        kind = "subscript"
                    elif isinstance(v, ast.Call):
                        kind = "call"
                    else:
                        kind = "other"
                    c[kind] += 1
                    if len(sites) < 200:
                        sites.append(dict(cls=cd.name, field=tg.attr, kind=kind,
                                          line=st.lineno))
    return c, sites


def duplicate_tops(files):
    owner = collections.defaultdict(list)
    for f in files:
        tree = ast.parse(read(os.path.join(ANALYSIS_DIR, f)))
        for name in collect_tops(tree):
            owner[name].append(f)
    return {k: v for k, v in owner.items() if len(v) > 1}



def md_table(headers, rows):
    out = ["| " + " | ".join(str(h) for h in headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return out


def resolve_stage0(arg):
    cands = []
    if arg:
        cands.append(arg)
    env = os.environ.get("PYADAMAS_STAGE0")
    if env:
        cands.append(env)
    cands += [os.path.join(ROOT, "build", "lead", "pyadamas"),
              os.path.join(ROOT, "build", "dev", "pyadamas")]
    for c in cands:
        if c and os.access(c, os.X_OK):
            return os.path.abspath(c)
    return ""


def analyze(stage0, work, rounds, do_chase):
    global ANALYSIS_DIR
    t0 = time.time()
    # Reconstruct whole logical files (stripping shard headers) for per-file AST audit.
    ANALYSIS_DIR = os.path.join(work, "plain_selfhost")
    os.makedirs(ANALYSIS_DIR, exist_ok=True)
    MF.emit_plain_modules(ANALYSIS_DIR)
    manifest, inter = S.generate_all(work, "drop")
    l5path = manifest["layers"]["L5_full"]["path"]
    pc_info = S.build_pa_compiler(stage0, work)
    if pc_info["rc"] != 0:
        raise S.SpliceError("pa_compiler build failed: " + pc_info["error"][:400])
    pc = pc_info["exe"]
    comp_src_path = pc_info["src"]
    out_l5 = os.path.join(work, "L5_full.s")
    l5_attempt = attempt(pc, l5path, out_l5)
    out_comp = os.path.join(work, "compiler_self.s")
    comp_attempt = attempt(pc, comp_src_path, out_comp)
    steps, final_src = ([], "")
    if do_chase:
        # Measure progression against the deduplicated L5 splice artifact.
        steps, final_src = chase(pc, read(l5path), work, rounds)
        if steps and steps[-1]["accepted"]:
            write(os.path.join(work, "l5_chase_accepted.py"), final_src)
    cases = run_cases(stage0, pc, work, build_cases())
    seg_census = collections.OrderedDict()
    for f in COMPILER_FILES:
        c, first, tree = census(os.path.join(ANALYSIS_DIR, f))
        seg_census[f] = dict(c=dict(c), first=first)
    front_census = collections.Counter()
    for f in FRONT_FILES:
        c, first, tree = census(os.path.join(ANALYSIS_DIR, f))
        front_census.update(c)
    comp_all = collections.Counter()
    comp_first = {}
    comp_tree_body = []
    for f in COMPILER_FILES:
        c, first, tree = census(os.path.join(ANALYSIS_DIR, f))
        comp_all.update(c)
        for k, v in first.items():
            if k not in comp_first or v < comp_first[k]:
                comp_first[k] = v
        comp_tree_body.extend(tree.body)
    synth = ast.Module(body=comp_tree_body, type_ignores=[])
    imp_c, imp_sites = implicit_field_census(synth)
    dups = duplicate_tops(COMPILER_FILES)
    all_files = FRONT_FILES + COMPILER_FILES
    dups_all = duplicate_tops(all_files)
    gap_cases = [r for r in cases if r["gap"]]
    gap_items = []
    for r in gap_cases:
        gap_items.append(dict(id=r["name"], title=r["desc"], first_error=r["canon_err"]))
    l5lay = manifest["layers"]["L5_full"]
    l5_dedupe = l5lay.get("dedupe") or []
    l5_dup_ok = not l5lay["dup_tops"]
    res = dict(
        schema="r41-l5-gaps/1",
        generated_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        stage0=stage0,
        work=work,
        l5=dict(path=l5path, lines=l5lay["lines"], top_count=l5lay["top_count"],
                dup_tops=l5lay["dup_tops"], dup_ok=l5_dup_ok,
                dedupe=l5_dedupe, chase_target="L5_full",
                attempt=l5_attempt),
        compiler=dict(path=comp_src_path, lines=pc_info["lines"],
                      attempt=comp_attempt),
        chain=steps,
        cases=cases,
        gap_count=len(gap_items),
        gap_items=gap_items,
        census=dict(compiler=dict(comp_all), front=dict(front_census),
                    first=comp_first),
        implicit_fields=dict(counts=dict(imp_c), sites=imp_sites[:40]),
        duplicates_compiler=dups,
        duplicates_all=dups_all,
        ms=int((time.time() - t0) * 1000),
    )
    return res


def build_markdown(res):
    lines = []
    l5 = res["l5"]
    comp = res["compiler"]
    lines.append("# R40/R41 stage1-full：L5（整个自举编译器）缺口清单")
    lines.append("")
    lines.append("> 生成时间：" + res["generated_at"] + "；stage0：" + res["stage0"])
    lines.append("> 工具：tools/selfhost_l5_gaps.py（只读 selfhost/*.py）")
    lines.append("")
    lines.append("## 0. 结论")
    lines.append("")
    lines.append("- L5 拼接件：%d 行；顶层名 %d；**dup_tops=%s**；R41 拆分边界重复绑定去重 %d 组" % (
                 l5["lines"], l5.get("top_count", 0), repr(l5["dup_tops"]),
                 len(l5.get("dedupe") or [])))
    if not l5.get("dup_ok", True):
        lines.append("- ⚠ **L5 拼接件仍有顶层重名 " + repr(l5["dup_tops"]) +
                     "（splice 去重失效，必须修复）**")
    lines.append("- pa_compiler canonical 对 **L5** 首错：**" + (l5["attempt"]["first_error"] or "接受") + "**")
    lines.append("- pa_compiler canonical 对 **编译器拼接源自身**（stage2 预演）首错：**" +
                 (comp["attempt"]["first_error"] or "接受") + "**")
    lines.append("- 最小 repro：%d 例，缺口 %d 项（重名 def 一例按「splice 去重规避」单列、不计缺口）。" % (
                 len(res["cases"]), res["gap_count"]))
    if res["chain"]:
        lines.append("- 首错推进链（在 **L5 拼接件** 上逐轮 bypass，仅测量排序）：" +
                     " -> ".join([("ACCEPT" if s["accepted"] else s["msg"]) for s in res["chain"]]))
        if res["chain"][-1]["accepted"]:
            lines.append("- **推进链结论：按已登记 bypass 逐轮中和后 L5 被 pa_compiler canonical "
                         "接受 → 去重后无重名类缺口，L5 剩余缺口即链上前几项（l5a/l5b 负责）。**")
    lines.append("")
    lines.append("## 1. 两处 canonical 尝试")
    lines.append("")
    rows = []
    for name, a in (("L5_full（整个编译器拼合件）", l5["attempt"]),
                    ("compiler 拼接源（自编译预演）", comp["attempt"])):
        rows.append([name, a["rc"], "接受" if a["accepted"] else "拒绝",
                     a["first_error"] or "-", str(a["ms"]) + " ms"])
    lines.extend(md_table(["对象", "rc", "结果", "首错", "耗时"], rows))
    lines.append("")
    lines.append("## 2. 缺口推进链（每轮中和当前首错后重试，直到接受/无规则）")
    lines.append("")
    if res["chain"]:
        lines.append("| 轮 | 首错 | 中和手法 | 站点数 |")
        lines.append("|---|---|---|---|")
        for s in res["chain"]:
            meta = s.get("patch_meta") or {}
            lines.append("| " + str(s["step"]) + " | " + (s["msg"] or "ACCEPT") + " | " +
                         (s.get("patch") or ("终止：无通用中和规则" if s.get("stopped") else "-")) +
                         " | " + str(sum(v for v in meta.values() if isinstance(v, int))) + " |")
    else:
        lines.append("（--no-chase：跳过）")
    lines.append("")
    lines.append("## 3. 最小 repro 矩阵（每项含 stage0 `ir -O0` 期望形态）")
    lines.append("")
    lines.append("| case | 类别 | stage0 | canonical | 首错 | 缺口 |")
    lines.append("|---|---|---|---|---|---|")
    for r in res["cases"]:
        if r.get("avoided"):
            gap_txt = "规避（splice 去重）"
        elif r["gap"]:
            gap_txt = "是"
        else:
            gap_txt = ""
        lines.append("| " + r["name"] + " | " + r["cat"] + " | " +
                     ("ok" if r["s0_rc"] == 0 else "fail") + " | " +
                     ("接受" if r["canon_rc"] == 0 else "拒绝") + " | " +
                     (r["canon_err"] or "-") + " | " + gap_txt + " |")
    lines.append("")
    for r in res["cases"]:
        lines.append("### " + r["name"] + "（" + r["cat"] + "）")
        lines.append("")
        lines.append("- 说明：" + r["desc"])
        lines.append("- stage0 build：" + ("ok" if r["s0_rc"] == 0 else "fail") +
                     "；canonical：" + ("接受" if r["canon_rc"] == 0 else ("拒绝（" + r["canon_err"] + "）")))
        if r.get("avoided"):
            lines.append("- R41 判定：**splice 去重规避**，不计入 L5 缺口"
                         "（pa 编译器本身仍不建模重名 def）")
        lines.append("- 期望 IR（stage0 ir -O0 实录片段）：" + (r["ir"] or "-"))
        lines.append("- 复现文件：" + r["path"])
        lines.append("")
    lines.append("## 4. 静态普查（编译器段 vs 前端 L0..L4）")
    lines.append("")
    rows = []
    comp_c = res["census"]["compiler"]
    front_c = res["census"]["front"]
    first = res["census"]["first"]
    for k in sorted(comp_c):
        rows.append([k, comp_c[k], first.get(k), front_c.get(k, 0)])
    lines.extend(md_table(["构造", "编译器段次数", "首行", "前端 L0..L4 次数"], rows))
    lines.append("")
    lines.append("### 4.1 隐式字段赋值形态（编译器段；pc 仅建模 const/none/空 list/param）")
    lines.append("")
    rows = [[k, v] for k, v in sorted(res["implicit_fields"]["counts"].items(),
                                      key=lambda kv: -kv[1])]
    lines.extend(md_table(["初始化形态", "次数"], rows))
    lines.append("")
    lines.append("### 4.2 原始 selfhost/*.py 中的重名顶层绑定（R39 拆分边界复制；splice 已去重）")
    lines.append("")
    lines.append("> 原始文件**不改**（e2e/拆分契约不变）；这些重名由 R41 的 splice 去重处理，")
    lines.append("> 因此 pa 编译器看到的 L5 拼接件里同名绑定只有一份。")
    lines.append("")
    extra = {k: v for k, v in res["duplicates_all"].items()
             if all(f in COMPILER_FILES for f in v) and k != "main"}
    rows = [[k, ",".join(v)] for k, v in sorted(extra.items())]
    lines.extend(md_table(["顶层名", "定义文件"], rows) if rows else ["（无）"])
    lines.append("")
    lines.append("> 另：`main`（asm.py / pa_compiler.py 各一份）由 splice 的入口尾裁剪消除"
                 "（MODULES.compiler.cut_main），两份都不进入拼合件；上表只列留在拼合件里的重名。")
    lines.append("")
    lines.append("### 4.3 L5 拼接件去重判定（R41：splice 自校验；交付口径）")
    lines.append("")
    dedupe = l5.get("dedupe") or []
    rows = []
    for rec in dedupe:
        rows.append([rec["name"], rec["loser_kind"],
                     rec["dropped_file"] + ":" + str(rec["dropped_line"]),
                     rec["winner_file"] + ":" + str(rec["winner_line"]),
                     "是" if rec["same_ast"] else "否",
                     "是" if rec["alpha_equivalent"] else "-",
                     "是" if rec.get("literal_only") else "-"])
    lines.extend(md_table(["名字", "类别", "丢弃（被覆盖）", "保留（最后绑定）",
                           "同 AST", "alpha 等价", "仅字面量差"],
                          rows) if rows else ["（无）"])
    lines.append("")
    lines.append("> 判定规则：模块级同名绑定按源码顺序「后定义覆盖」，只有最后一份在加载后可见；"
                 "被覆盖的前几份若在两次定义之间从未被模块加载期的代码读到、且其求值无副作用，"
                 "删除不改变任何可观察行为。splice 删除后做 AST 自校验（文本结果 == "
                 "「原 AST 仅移除这些顶层节点」）。R41 后 L5 dup_tops=" + repr(l5["dup_tops"]) + "。")
    lines.append("")
    lines.append("## 5. 复现")
    lines.append("")
    lines.append("    PYADAMAS_STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas \\")
    lines.append("      python3 tools/selfhost_l5_gaps.py --work /tmp/l5gaps --json /tmp/l5gaps.json")
    lines.append("")
    lines.append("    bash tools/selfhost_stage1_frontend.sh --work /tmp/s1   # L5 基础层 + canonical 基线")
    lines.append("    bash tools/selfhost_l5_baseline.sh --canonical --check-diff   # L5 基线回归（R41）")
    lines.append("")
    lines.append("用时 %d ms。" % res["ms"])
    return NL.join(lines) + NL


def main(argv):
    ap = argparse.ArgumentParser(description="R40 stage1-full 预研：L5（整个编译器）缺口清单")
    ap.add_argument("--stage0", default="", help="stage0 编译器（默认 PYADAMAS_STAGE0 / build/lead/pyadamas）")
    ap.add_argument("--work", default="", help="work 目录（默认 mktemp）")
    ap.add_argument("--json", default="", help="额外写 JSON")
    ap.add_argument("--rounds", type=int, default=12, help="按需推进链最大轮数（默认 12）")
    ap.add_argument("--no-chase", action="store_true", help="跳过首错推进链")
    ap.add_argument("--markdown", default="", help="额外写 markdown")
    args = ap.parse_args(argv)
    stage0 = resolve_stage0(args.stage0)
    if not stage0:
        sys.stderr.write("selfhost_l5_gaps: stage0 compiler not found" + NL)
        return 2
    work = args.work or S.tempfile.mkdtemp(prefix="l5-gaps-")
    os.makedirs(work, exist_ok=True)
    try:
        res = analyze(stage0, work, max(1, args.rounds), not args.no_chase)
    except S.SpliceError as e:
        sys.stderr.write("selfhost_l5_gaps: " + str(e) + NL)
        return 2
    md = build_markdown(res)
    print(md)
    if args.markdown:
        write(args.markdown, md)
    write(os.path.join(work, "l5_gaps.json"),
          json.dumps(res, indent=1, ensure_ascii=False) + NL)
    if args.json:
        write(args.json, json.dumps(res, indent=1, ensure_ascii=False) + NL)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
