#!/usr/bin/env python3
"""tools/selfhost_l5_gaps.py -- R40 stage1-full 预研：L5（整个自举编译器）缺口清单。

背景（R39）：stage1-frontend 已 4/5（L0..L3 被 pa_compiler canonical 接受，L4 只剩
`str.split`）。R40 的下一层是 **L5 = 整个自举编译器**：lexer/parser/desugar/typecheck
+ R39 拆分的 lower 三段 + asm 四段 + pa_compiler 驱动（tools/selfhost_splice.py 的
L5_full 层，26751 行）。本工具只做**预研测量**，不改 selfhost/*.py：

  1. 用 stage0 现场构建 pa_compiler（= 编译器拼接源，18743 行），对 L5 拼接件跑
     canonical，记录首错；
  2. 对「编译器拼接源」本身跑 canonical（stage2 自编译预演），记录首错；
  3. 逐轮中和（bypass）首错推进链：每轮记录一条缺口 + 中和手法，直到接受/无规则；
  4. 最小 repro 矩阵：每类缺口一只 stage0 合法小例，实录 stage0 `ir -O0` 期望形态；
  5. 静态普查：编译器段的类装饰器/隐式字段/非 Name AugAssign/重名 def 等频次。

用法：
  python3 tools/selfhost_l5_gaps.py [--stage0 PATH] [--work DIR] [--json FILE]
                                    [--rounds N] [--no-chase]

退出码：0 = 跑完；2 = 环境问题（stage0 缺失 / 拼接或构建失败）。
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
SELFHOST = os.path.join(ROOT, "selfhost")
TOOLS = os.path.join(ROOT, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import selfhost_splice as S  # noqa: E402

NL = chr(10)
PC_PREFIX = "pa_compiler: "
HEAD = "import sys" + NL
COMPILER_FILES = ["asm_parse.py", "asm_analysis.py", "asm_emit.py", "asm.py",
                  "lower_base.py", "lower_expr.py", "lower_stmt.py", "pa_compiler.py"]
FRONT_FILES = ["lexer.py", "parser.py", "desugar.py", "typecheck.py"]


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


# ---- 缺口推进链（bypass 中和；仅用于“下一项是什么”的排序测量，不是修复）----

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
    # 只有下标目标是缺口；属性目标（self.n += 1）pc 已接受（见最小 repro augassign_attr）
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

# ---- 最小 repro 矩阵 ----

def build_cases():
    cases = []

    def add(name, cat, desc, body):
        cases.append(dict(name=name, cat=cat, desc=desc, code=HEAD + body))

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
    add("duplicate_top_def", "重名 def",
        "同层同名顶层 def（编译器段 u_utf8/unsup/EXC_TYPE_NAMES 等 6 组，后定义覆盖）",
        "def f(x: int) -> int:" + NL +
        "    return x + 1" + NL +
        "def f(x: int) -> int:" + NL +
        "    return x + 2" + NL +
        "def main() -> int:" + NL +
        "    print(f(1))" + NL +
        "    return 0" + NL +
        "sys.exit(main())" + NL)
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
                         ir=(ir_excerpt(stage0, p) if s0[0] == 0 else ""),
                         gap=(s0[0] == 0 and res["rc"] != 0)))
    return rows

# ---- 静态普查 ----

def collect_tops(tree):
    tops = collections.OrderedDict()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            tops.setdefault(n.name, n.lineno)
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
    """隐式字段赋值普查：类体内无注解、在方法里 self.f = <value> 的形态分类。"""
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
        tree = ast.parse(read(os.path.join(SELFHOST, f)))
        for name in collect_tops(tree):
            owner[name].append(f)
    return {k: v for k, v in owner.items() if len(v) > 1}


# ---- 报告 ----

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
    t0 = time.time()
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
        steps, final_src = chase(pc, read(comp_src_path), work, rounds)
    cases = run_cases(stage0, pc, work, build_cases())
    # 静态普查
    seg_census = collections.OrderedDict()
    for f in COMPILER_FILES:
        c, first, tree = census(os.path.join(SELFHOST, f))
        seg_census[f] = dict(c=dict(c), first=first)
    front_census = collections.Counter()
    for f in FRONT_FILES:
        c, first, tree = census(os.path.join(SELFHOST, f))
        front_census.update(c)
    comp_all = collections.Counter()
    comp_first = {}
    comp_tree_body = []
    for f in COMPILER_FILES:
        c, first, tree = census(os.path.join(SELFHOST, f))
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
    res = dict(
        schema="r40-l5-gaps/1",
        generated_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        stage0=stage0,
        work=work,
        l5=dict(path=l5path, lines=manifest["layers"]["L5_full"]["lines"],
                dup_tops=manifest["layers"]["L5_full"]["dup_tops"],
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
    lines.append("# R40 stage1-full 预研：L5（整个自举编译器）缺口清单")
    lines.append("")
    lines.append("> 生成时间：" + res["generated_at"] + "；stage0：" + res["stage0"])
    lines.append("> 工具：tools/selfhost_l5_gaps.py（只读 selfhost/*.py）")
    lines.append("")
    lines.append("## 0. 结论")
    lines.append("")
    lines.append("- L5 拼接件：%d 行（tools/selfhost_splice.py L5_full；compiler 段内部重名 %s）" % (
                 l5["lines"], repr(l5["dup_tops"])))
    lines.append("- pa_compiler canonical 对 **L5** 首错：**" + (l5["attempt"]["first_error"] or "接受") + "**")
    lines.append("- pa_compiler canonical 对 **编译器拼接源自身**（stage2 预演）首错：**" +
                 (comp["attempt"]["first_error"] or "接受") + "**")
    lines.append("- 最小 repro：%d 例，缺口 %d 项。" % (len(res["cases"]), res["gap_count"]))
    if res["chain"]:
        lines.append("- 首错推进链（bypass 中和，仅测量排序）：" +
                     " -> ".join([("ACCEPT" if s["accepted"] else s["msg"]) for s in res["chain"]]))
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
        lines.append("| " + r["name"] + " | " + r["cat"] + " | " +
                     ("ok" if r["s0_rc"] == 0 else "fail") + " | " +
                     ("接受" if r["canon_rc"] == 0 else "拒绝") + " | " +
                     (r["canon_err"] or "-") + " | " + ("是" if r["gap"] else "") + " |")
    lines.append("")
    for r in res["cases"]:
        lines.append("### " + r["name"] + "（" + r["cat"] + "）")
        lines.append("")
        lines.append("- 说明：" + r["desc"])
        lines.append("- stage0 build：" + ("ok" if r["s0_rc"] == 0 else "fail") +
                     "；canonical：" + ("接受" if r["canon_rc"] == 0 else ("拒绝（" + r["canon_err"] + "）")))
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
    lines.append("### 4.2 编译器段内重名顶层 def（后定义覆盖语义；pc canonical 拒绝）")
    lines.append("")
    extra = {k: v for k, v in res["duplicates_all"].items()
             if all(f in COMPILER_FILES for f in v)}
    rows = [[k, ",".join(v)] for k, v in sorted(extra.items())]
    lines.extend(md_table(["顶层名", "定义文件"], rows) if rows else ["（无）"])
    lines.append("")
    lines.append("## 5. 复现")
    lines.append("")
    lines.append("    PYADAMAS_STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas \\")
    lines.append("      python3 tools/selfhost_l5_gaps.py --work /tmp/l5gaps --json /tmp/l5gaps.json")
    lines.append("")
    lines.append("    bash tools/selfhost_stage1_frontend.sh --work /tmp/s1   # L5 基础层 + canonical 基线")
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
