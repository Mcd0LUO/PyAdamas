#!/usr/bin/env python3
"""Generate self-hosting scale corpora for pyadamas build-scale measurements.

Why: docs/self-hosting.md P2 requires the ~100k-line pa compiler source to be
buildable in a predictable time.  Before writing that source we need real numbers:
pa build throughput, superlinear knees (blocks per function / functions per
module), peak memory, and the shape of a ~100k-line multi-module build.

Corpus construction (reproducible, real code first):
  * "real core": every stdlib/*.py module that (a) parses with CPython's ast and
    (b) has only defs/classes/constants/imports/module-init code at top level is
    merged into ONE module.  Top-level names are prefixed per source module, and
    every reference is renamed scope-aware, so cross-module collisions disappear
    while code and type annotations stay exactly the real pa stdlib source.
    Module docstrings are dropped, imports deduped.  => ~7.7k lines of real pa.
  * scale_*.py: N copies of the real core (copy-prefixed) plus a deterministic
    filler of small typed functions/classes and a driver that calls a sample of
    the corpus, padded to the requested line count.
  * axis_blocks_k*.py: ONE function carrying K sequential if-branches (probes the
    documented O(nb^2..3) opt passes at the per-function-block axis).
  * axis_funcs_m*.py: M small typed functions (probes the per-module function axis).
  * selfhost_sim/nmod*/: the real core replicated and split into ~3k-line modules
    plus a main that imports all of them: the shape a ~100k-line self-hosted
    compiler build takes (N modules, one entry program).

Usage:
    python3 bench/selfhost/gen_scale.py all
    python3 bench/selfhost/gen_scale.py scale --out-dir /tmp/sb --lines 10000 100000
    python3 bench/selfhost/gen_scale.py axes
    python3 bench/selfhost/gen_scale.py selfhost --sim-copies 13
"""
import argparse
import ast
import glob
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

ALLOWED_TOP = (ast.FunctionDef, ast.ClassDef, ast.Assign, ast.AnnAssign,
               ast.Import, ast.ImportFrom, ast.Expr, ast.While)

# pa's annotation parser recognizes a fixed vocabulary by *name* (Any, Optional,
# Union, Callable, Iterable, Mapping, Sequence, ...).  A module that defines those
# names cannot be merged with a prefix (renaming would silently degrade every
# annotation to "unknown"), so such modules are excluded from the real core; their
# code is not needed because imports of them (from typing / collections.abc) are
# kept and resolve against the real stdlib modules.
SPECIAL_ANNOTATION_NAMES = {
    "Any", "object", "unknown", "Optional", "Union", "Callable", "Iterable",
    "Iterator", "Generator", "AsyncGenerator", "Sequence", "Mapping",
    "MutableMapping", "List", "Dict", "Set", "Tuple", "FrozenSet", "Type",
    "Container", "Hashable", "Sized", "Collection", "Reversible",
    "MutableSequence", "MutableSet", "ByteString", "AbstractSet", "Coroutine",
    "Awaitable",
}


# --------------------------------------------------------------------------
# stdlib analysis / binding-aware rename (one source module -> one "body")
# --------------------------------------------------------------------------
def top_names(tree):
    """Names bound at module top level (what a merge has to keep disjoint)."""
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name):
                        names.append(sub.id)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name):
                names.append(node.target.id)
    return names


def local_bindings(fn):
    """Names local to a function scope (params, stores, nested def names)."""
    out = set()
    for arg in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs:
        out.add(arg.arg)
    if fn.args.vararg:
        out.add(fn.args.vararg.arg)
    if fn.args.kwarg:
        out.add(fn.args.kwarg.arg)

    def walk(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
            return
        if isinstance(node, ast.Lambda):
            return
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            out.add(node.id)
        for child in ast.iter_child_nodes(node):
            walk(child)

    for stmt in fn.body:
        walk(stmt)
    for node in ast.walk(fn):
        if isinstance(node, ast.Global):
            for g in node.names:
                out.discard(g)
    return out


class Renamer(ast.NodeTransformer):
    """Rename module-level bindings + their references, scope-aware.

    Local variables that shadow a renamed global keep their name (they are not
    global references); class-body store targets are class attributes and keep
    their name; quoted annotations (for example an annotation string
    'RawConfigParser') are mapped too.
    """

    def __init__(self, mapping):
        self.map = mapping
        self.scopes = [set()]       # function local-name stack; module scope = empty
        self.depth_class = 0

    def _map_annotation(self, ann):
        if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
            if ann.value in self.map:
                ann.value = self.map[ann.value]
            return ann
        return self.visit(ann)

    def visit_AnnAssign(self, node):
        node.target = self.visit(node.target)
        node.annotation = self._map_annotation(node.annotation)
        if node.value is not None:
            node.value = self.visit(node.value)
        return node

    def visit_Name(self, node):
        if node.id not in self.map:
            return node
        if self.scopes[-1] and node.id in self.scopes[-1]:
            return node                       # local shadowing a global name
        if self.depth_class > 0 and isinstance(node.ctx, ast.Store):
            return node                       # class attribute, not a global ref
        node.id = self.map[node.id]
        return node

    def _rename_defname(self, node):
        if len(self.scopes) == 1 and self.depth_class == 0 and node.name in self.map:
            node.name = self.map[node.name]

    def _visit_sig(self, node):
        node.decorator_list = [self.visit(d) for d in node.decorator_list]
        node.args = self.visit(node.args)
        for arg in ast.walk(node.args):
            if isinstance(arg, ast.arg) and arg.annotation is not None:
                arg.annotation = self._map_annotation(arg.annotation)
        if node.returns is not None:
            node.returns = self._map_annotation(node.returns)
        return node

    def visit_FunctionDef(self, node):
        self._rename_defname(node)
        node = self._visit_sig(node)
        self.scopes.append(local_bindings(node))
        node.body = [self.visit(stmt) for stmt in node.body]
        self.scopes.pop()
        return node

    def visit_Lambda(self, node):
        node.args = self.visit(node.args)
        loc = set(a.arg for a in node.args.args + node.args.posonlyargs + node.args.kwonlyargs)
        if node.args.vararg:
            loc.add(node.args.vararg.arg)
        if node.args.kwarg:
            loc.add(node.args.kwarg.arg)
        self.scopes.append(loc)
        node.body = self.visit(node.body)
        self.scopes.pop()
        return node

    def visit_ClassDef(self, node):
        self._rename_defname(node)
        node.decorator_list = [self.visit(d) for d in node.decorator_list]
        node.bases = [self.visit(b) for b in node.bases]
        node.keywords = [self.visit(k) for k in node.keywords]
        self.depth_class += 1
        node.body = [self.visit(stmt) for stmt in node.body]
        self.depth_class -= 1
        return node


def transform_module(path, src, prefix):
    """Return (import lines, renamed body text) for one source module."""
    tree = ast.parse(src)
    names = top_names(tree)
    def _prefixed(name):
        # Keep a leading underscore: it is pa's "not exported" convention used by
        # the multi-module export contract.  Prefixing must not turn a private
        # helper into an exported symbol (that is what the contract checks).
        if name.startswith("_"):
            return "_" + prefix + name[1:]
        return prefix + name

    mapping = {name: _prefixed(name) for name in names}
    tree = Renamer(mapping).visit(tree)
    imports, body = [], []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imports.append(ast.unparse(node))
        else:
            body.append(node)
    while body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body.pop(0)                            # module docstring: no codegen value
    return imports, "\n".join(ast.unparse(node) for node in body)


def load_candidates():
    """All stdlib pa modules that can be merged into one namespace safely."""
    candidates = []
    for path in sorted(glob.glob(os.path.join(ROOT, "stdlib", "*.py"))) + \
            sorted(glob.glob(os.path.join(ROOT, "stdlib", "collections", "*.py"))):
        src = open(path, encoding="utf-8").read()
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue                           # cimport / pa-only syntax: skip
        ok = True
        for node in tree.body:
            if isinstance(node, ast.Expr):
                if not (isinstance(node.value, ast.Constant)
                        and isinstance(node.value.value, str)):
                    ok = False
            elif not isinstance(node, ALLOWED_TOP):
                ok = False
        names = top_names(tree)
        if not ok or not names:
            continue
        if set(names) & SPECIAL_ANNOTATION_NAMES:
            continue                           # see SPECIAL_ANNOTATION_NAMES
        candidates.append((path, src))
    return candidates


def dedupe(items):
    seen = set()
    return [item for item in items if not (item in seen or seen.add(item))]


def core_once(candidates, copy=0):
    """One full copy of the real core: deduped imports + bodies, prefixed per module."""
    imports, bodies, modules = [], [], []
    for idx, (path, src) in enumerate(candidates):
        prefix = "k{0:02d}m{1:02d}_".format(copy, idx)
        imps, body = transform_module(path, src, prefix)
        imports.extend(imps)
        bodies.append(body)
        modules.append(os.path.basename(path))
    text = "\n".join(dedupe(imports)) + "\n\n" + "\n\n".join(bodies) + "\n"
    return text, modules


# --------------------------------------------------------------------------
# deterministic filler code (small typed functions / classes)
# --------------------------------------------------------------------------
FILLER_TEMPLATES = [
    ("loop_sum", """
def {name}_loop_sum(n: int) -> int:
    total = 0
    i = 0
    while i < n:
        if i % 3 == 0:
            total = total + i
        elif i % 7 == 0:
            total = total - 1
        else:
            total = total + 2
        i = i + 1
    return total
"""),
    ("str_score", """
def {name}_str_score(s: str) -> int:
    score = 0
    for ch in s:
        if ch == "a":
            score = score + 3
        elif ch == "b":
            score = score + 2
        else:
            score = score + 1
    return score
"""),
    ("dict_hist", """
def {name}_dict_hist(n: int) -> int:
    hist: dict[int, int] = {{}}
    i = 0
    while i < n:
        k = i % 11
        if k in hist:
            hist[k] = hist[k] + 1
        else:
            hist[k] = 1
        i = i + 1
    total = 0
    for k in hist:
        total = total + hist[k] * k
    return total
"""),
    ("list_fold", """
def {name}_list_fold(xs: list[int]) -> int:
    acc = 0
    for v in xs:
        acc = acc + v * v
    return acc
"""),
    ("float_mix", """
def {name}_float_mix(n: int) -> float:
    acc = 0.0
    i = 0
    while i < n:
        acc = acc + 1.0 / (i + 2)
        i = i + 1
    return acc
"""),
    ("acc", """
class {name}_Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def step(self, x: int) -> int:
        self.base = self.base + x
        return self.base

    def total(self) -> int:
        return self.base
"""),
]


class Filler:
    def __init__(self):
        self.n = 0

    def block(self):
        kind, tmpl = FILLER_TEMPLATES[self.n % len(FILLER_TEMPLATES)]
        name = "g{0:04d}".format(self.n)
        self.n += 1
        return kind, tmpl.format(name=name).strip("\n") + "\n"


def filler_call(name, kind):
    if kind == "loop_sum":
        return "{0}_loop_sum(500)".format(name)
    if kind == "str_score":
        return '{0}_str_score("aabbccddeeffgghhiijj")'.format(name)
    if kind == "dict_hist":
        return "{0}_dict_hist(64)".format(name)
    if kind == "list_fold":
        return "{0}_list_fold([1, 2, 3, 4, 5, 6, 7, 8])".format(name)
    if kind == "float_mix":
        return "int({0}_float_mix(100) * 1000.0)".format(name)
    if kind == "acc":
        return "{0}_Acc(3).step(4)".format(name)
    raise AssertionError(kind)


def nlines(text):
    return text.count("\n")


def make_driver(core_modules, copies, filler_calls):
    """Deterministic driver: call a sample of real-core + filler functions, print digest."""
    lines = ["# ---- driver (deterministic; exercises a sample of the corpus) ----",
             "acc: int = 0"]
    bisect_idx = None
    for idx, mod in enumerate(core_modules):
        if mod == "bisect.py":
            bisect_idx = idx
            break
    if bisect_idx is not None:
        for copy in range(copies):
            lines.append(
                "acc = acc + k{0:02d}m{1:02d}_bisect_left([1, 2, 3, 5, 8, 13], 5)"
                .format(copy, bisect_idx))
    for call in filler_calls:
        lines.append("acc = acc + " + call)
    lines.append('print("scale-ok", acc)')
    return "\n".join(lines) + "\n"


def build_scale_text(lines_target, candidates, out_path):
    """N copies of the real core + filler + driver, padded to exactly lines_target."""
    core_text, modules = core_once(candidates)
    core_lines = nlines(core_text)
    copies = max(1, (lines_target - 300) // core_lines)
    parts = [core_text]
    for copy in range(1, copies):
        copy_text, _ = core_once(candidates, copy)
        # later copies re-emit the same import set at their top: strip their header
        # (copy 0 already imported everything at module top).
        body_start = copy_text.find("\n\n")
        parts.append(copy_text[body_start + 2:] if body_start >= 0 else copy_text)
    text = "\n".join(parts)
    driver_reserve = nlines(make_driver(modules, copies, ["x"] * 8))
    filler = Filler()
    filler_calls = []
    while True:
        kind, block = filler.block()
        block_lines = nlines(block) + 1
        if nlines(text) + block_lines > lines_target - driver_reserve - 2:
            break
        text += block + "\n"
        if len(filler_calls) < 8:
            filler_calls.append(filler_call("g{0:04d}".format(filler.n - 1), kind))
        if filler.n > 100000:
            break
    text += "\n" + make_driver(modules, copies, filler_calls)
    missing = lines_target - nlines(text)
    if missing > 0:
        text += "\n".join(["# pad"] * missing) + "\n"
    open(out_path, "w", encoding="utf-8").write(text)
    return {"path": out_path, "lines": nlines(text), "copies": copies,
            "core_lines": core_lines, "filler_units": filler.n,
            "modules_in_core": len(modules)}


# --------------------------------------------------------------------------
# axis corpora
# --------------------------------------------------------------------------
def gen_axis_blocks(k_values, out_dir):
    out = []
    for k in k_values:
        body = ["# one function with K sequential if-branches: block-count axis",
                "def blocky(x: int) -> int:", "    t = 0"]
        for i in range(k):
            body.append("    if x > {0}:".format(i))
            body.append("        t = t + {0}".format((i % 97) + 1))
        body.append("    return t")
        body.append("")
        body.append("print(blocky(7))")
        path = os.path.join(out_dir, "axis_blocks_k{0}.py".format(k))
        open(path, "w", encoding="utf-8").write("\n".join(body) + "\n")
        out.append({"path": path, "lines": len(body), "if_branches": k})
    return out


SMALL_TEMPLATES = [
    """
def {n}_f(n: int) -> int:
    t = 0
    i = 0
    while i < n:
        t = t + i * 3
        i = i + 1
    return t
""",
    """
def {n}_g(s: str) -> int:
    t = 0
    for ch in s:
        if ch == "x":
            t = t + 2
        else:
            t = t + 1
    return t
""",
    """
class {n}_C:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def bump(self) -> int:
        self.v = self.v + 1
        return self.v
""",
]


def gen_axis_funcs(m_values, out_dir):
    out = []
    for m in m_values:
        text = ["# M small typed functions: module function-count axis"]
        calls = []
        step = max(1, m // 8)
        for i in range(m):
            tmpl = SMALL_TEMPLATES[i % len(SMALL_TEMPLATES)]
            name = "f{0:05d}".format(i)
            text.append(tmpl.format(n=name).strip("\n"))
            text.append("")
            if i % step == 0 and len(calls) < 8:
                which = i % len(SMALL_TEMPLATES)
                if which == 0:
                    calls.append("{0}_f(100)".format(name))
                elif which == 1:
                    calls.append('{0}_g("xxyx")'.format(name))
                else:
                    calls.append("{0}_C(2).bump()".format(name))
        text.append("acc: int = 0")
        for call in calls:
            text.append("acc = acc + " + call)
        text.append('print("axis-ok", acc)')
        path = os.path.join(out_dir, "axis_funcs_m{0}.py".format(m))
        open(path, "w", encoding="utf-8").write("\n".join(text) + "\n")
        out.append({"path": path, "lines": len(text), "funcs": m})
    return out


# --------------------------------------------------------------------------
# selfhost_sim: real core replicated and split into ~chunk_lines modules + main
# --------------------------------------------------------------------------
def gen_selfhost_sim(candidates, out_dir, chunk_lines=3000, copies=13):
    units = []
    for copy in range(copies):
        for idx, (path, src) in enumerate(candidates):
            prefix = "c{0:02d}m{1:02d}_".format(copy, idx)
            imps, body = transform_module(path, src, prefix)
            units.append({"name": os.path.basename(path), "imports": imps, "body": body,
                          "lines": nlines(body) + 1})
    chunks = []
    cur = {"imports": [], "bodies": [], "lines": 0}
    for unit in units:
        if cur["lines"] and cur["lines"] + unit["lines"] > chunk_lines:
            chunks.append(cur)
            cur = {"imports": [], "bodies": [], "lines": 0}
        cur["bodies"].append(unit["body"])
        cur["imports"].extend(unit["imports"])
        cur["lines"] += unit["lines"]
    if cur["lines"]:
        chunks.append(cur)
    proj_dir = os.path.join(out_dir, "selfhost_sim", "nmod{0}".format(len(chunks)))
    os.makedirs(proj_dir, exist_ok=True)
    mod_names = []
    for ci, chunk in enumerate(chunks):
        name = "mod_{0:02d}".format(ci)
        mod_names.append(name)
        text = "\n".join(dedupe(chunk["imports"])) + "\n\n" + "\n\n".join(chunk["bodies"]) + "\n"
        open(os.path.join(proj_dir, name + ".py"), "w", encoding="utf-8").write(text)
    main = "\n".join("import " + name for name in mod_names)
    main += '\nprint("selfhost-sim", {0})\n'.format(len(mod_names))
    open(os.path.join(proj_dir, "main.py"), "w", encoding="utf-8").write(main)
    total = sum(nlines(open(os.path.join(proj_dir, n + ".py"), encoding="utf-8").read())
                for n in mod_names)
    return {"dir": proj_dir, "modules": len(mod_names), "total_lines": total,
            "main_lines": nlines(main), "copies": copies}


# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["all", "scale", "axes", "selfhost", "core"])
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "bench", "selfhost"))
    ap.add_argument("--lines", type=int, nargs="+", default=[10000, 30000, 60000, 100000])
    ap.add_argument("--blocks", type=int, nargs="+", default=[160, 320, 640, 1280, 2560, 5120])
    ap.add_argument("--funcs", type=int, nargs="+", default=[250, 500, 1000, 2000, 4000])
    ap.add_argument("--chunk-lines", type=int, default=3000)
    ap.add_argument("--sim-copies", type=int, default=13)
    args = ap.parse_args(argv)
    os.makedirs(args.out_dir, exist_ok=True)
    candidates = load_candidates()
    results = []
    if args.mode in ("all", "core", "scale"):
        core_text, modules = core_once(candidates)
        if args.mode in ("all", "core"):
            path = os.path.join(args.out_dir, "core_stdlib.py")
            open(path, "w", encoding="utf-8").write(core_text)
            results.append({"path": path, "lines": nlines(core_text),
                            "modules": len(modules)})
        if args.mode in ("all", "scale"):
            for target in args.lines:
                path = os.path.join(args.out_dir, "scale_{0}k.py".format(target // 1000))
                results.append(build_scale_text(target, candidates, path))
    if args.mode in ("all", "axes"):
        results.extend(gen_axis_blocks(args.blocks, args.out_dir))
        results.extend(gen_axis_funcs(args.funcs, args.out_dir))
    if args.mode in ("all", "selfhost"):
        results.append(gen_selfhost_sim(candidates, args.out_dir, args.chunk_lines,
                                        args.sim_copies))
    for info in results:
        print(info)
    return 0


if __name__ == "__main__":
    sys.exit(main())
