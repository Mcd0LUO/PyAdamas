#!/usr/bin/env python3
"""tools/selfhost_l5_parity.py -- cross-implementation parity report for the compiler source (L5) + compile-throughput A/B.

Parity (historical design notes campaign plan; discovery in historical design notes section 4 B3):
  ref = reference compiler emitting ir/asm -O0 for L5 (fixed STAGE0_CONTRACT_ENV,
        same -O0 contract behavior as pa canonical, see tools/selfhost_splice.py)
  pa  = pa_bin (self-hosted compiler built by reference -O2) emitting canonical for L5
  Both sides must use the **same absolute path** and same content (L5 path enters output: the reference
  normalizes to abspath, pa keeps the argument as given, so relative paths create false differences).

This tool only reads the reference compiler / pa_bin; all output lands under --work; it does not change
the compiler, runtime, or selfhost sources.

Subcommands:
  report  IR/asm diff classification report + gate states + parity criteria draft (default)
  speed   compile-throughput A/B: pa pipeline (canonical+as+cc) vs old -O2 pipeline (build -O2);
          12 benchmarks + tests/run sample; pa --stats phase attribution (parse/lower/emit/startup)
  Usage:
    python3 tools/selfhost_l5_parity.py report --work /tmp/prodbin
    python3 tools/selfhost_l5_parity.py report --work /tmp/prodbin --reuse
    python3 tools/selfhost_l5_parity.py speed  --work /tmp/prodbin --rounds 3
  Exit codes: 0 = all gates PASS (parity holds); 1 = differences; 2 = environment/emit error.
"""
import argparse
import collections
import concurrent.futures
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
DEFAULT_WORK = os.environ.get("PYADAMAS_PRODBIN_WORK", "/tmp/prodbin")
BENCH_NAMES = ["binary_trees", "collatz", "fannkuch", "fasta", "fib", "mandelbrot",
               "matmul", "nbody", "nqueens", "sieve", "spectral_norm", "wordfreq"]
CONTRACT_ENV_FALLBACK = dict([
    ("PYADAMAS_NO_RA", "1"), ("PYADAMAS_FWD_TEMP", "0"), ("PYADAMAS_SLOT_FWD", "0"),
    ("PYADAMAS_FWD_GLOBAL", "0"), ("PYADAMAS_CALL_LEA", "0"), ("PYADAMAS_INT_TESTFUSE", "0"),
    ("PYADAMAS_STG_FWD", "0"), ("PYADAMAS_LEN_CMP", "0"), ("PYADAMAS_IDX_FAST", "0"),
    ("PYADAMAS_RA_SLOTALIAS", "0"), ("PYADAMAS_EXIT_DEC_ELIDE", "0"),
    ("PYADAMAS_STR_INT_INLINE", "1"), ("PYADAMAS_I2S_RANGE", "0"), ("PYADAMAS_TYPE_TAGS", "0"),
])
IR_GLOB = re.compile(r"^global g(\d+) (.+?) : (.*)$")
IR_STR = re.compile(r"^string #(\d+) = (.*) \(pub (\d+)\)$")
IR_FUNC = re.compile(r"^func f(\d+) (\S+)\((.*)\) -> (.*) \{$")
IR_CLASS = re.compile(r"^class c(\d+) (\S+) \((\d+) fields, vtable: (.*)\)$")
IR_CSTR = re.compile(r"^  %(\d+) = const\.str #(\d+)")
IR_CINT = re.compile(r"^  %(\d+) = const\.int (-?\d+)")
IR_REG = re.compile(r"pa_method_register\(%(\d+), %(\d+), %(\d+)\)")
ASM_FUNC = re.compile(r"^# ---- (.*?) \((.*)\) ----$")
ASM_FUNC_DEF = re.compile(r"^\t\.type (\S+), @function$")


def say(msg=""):
    sys.stdout.write(str(msg) + chr(10))
    sys.stdout.flush()


def iso_now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def now_ns():
    return time.perf_counter_ns()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_meta(path):
    if not path or not os.path.exists(path):
        return None
    return dict(path=os.path.abspath(path), bytes=os.path.getsize(path), sha256=sha256_file(path))


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def write_bytes(path, data):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def write_json(path, doc):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)
        f.write(chr(10))


def count_lines(path):
    n = 0
    with open(path, "rb") as f:
        for _ in f:
            n += 1
    return n


def count_needle(path, needle):
    nb = needle.encode("utf-8")
    n = 0
    with open(path, "rb") as f:
        for ln in f:
            if nb in ln:
                n += 1
    return n


def clean_env():
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("PYADAMAS_"):
            del env[k]
    return env


def contract_env():
    env = clean_env()
    try:
        if TOOLS not in sys.path:
            sys.path.insert(0, TOOLS)
        import selfhost_splice  # noqa: F401  read-only reference contract constants
        env.update(dict(selfhost_splice.STAGE0_CONTRACT_ENV))
    except Exception:
        env.update(CONTRACT_ENV_FALLBACK)
    return env


def run(cmd, env=None, cwd=None, timeout=3600):
    cwd = cwd or ROOT
    t0 = now_ns()
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=timeout)
        rc, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        rc, out, err = 124, b"", b"timeout"
    except FileNotFoundError as e:
        rc, out, err = 127, b"", str(e).encode("utf-8", "replace")
    return rc, out, err, (now_ns() - t0) // 1000000


def first_line(data):
    for ln in data.decode("utf-8", "replace").split(chr(10)):
        s = ln.strip()
        if s:
            return s
    return ""


def die(msg):
    say("l5-parity: " + str(msg))
    sys.exit(2)


def main_repo_root():
    rc, out, _e, _m = run(["git", "-C", ROOT, "rev-parse", "--git-common-dir"], timeout=60)
    if rc == 0:
        gd = out.decode("utf-8", "replace").strip()
        if gd:
            if not os.path.isabs(gd):
                gd = os.path.join(ROOT, gd)
            return os.path.dirname(os.path.abspath(gd))
    return ROOT


def resolve_stage0(arg):
    cands = []
    if arg:
        cands.append(arg)
    env = os.environ.get("PYADAMAS_STAGE0")
    if env:
        cands.append(env)
    cands.append(os.path.join(ROOT, "build", "lead", "pyadamas"))
    cands.append(os.path.join(main_repo_root(), "build", "lead", "pyadamas"))
    for c in cands:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return os.path.abspath(c)
    die("stage0 not found（试过：" + ", ".join(cands) + "）；用 --stage0 PATH 指定")


def resolve_rt_o(stage0, arg):
    cand = arg or os.path.join(os.path.dirname(stage0), "rt.o")
    if not os.path.isfile(cand):
        die("rt.o not found: " + cand)
    return os.path.abspath(cand)


def work_paths(work):
    return dict(work=work, amal=os.path.join(work, "amal"),
                l5=os.path.join(work, "amal", "L5_full.py"),
                bin=os.path.join(work, "bin"), gen=os.path.join(work, "gen"),
                results=os.path.join(work, "results"), tmp=os.path.join(work, "tmp"))


def ensure_dirs(wp):
    for k in ("amal", "bin", "gen", "results", "tmp"):
        os.makedirs(wp[k], exist_ok=True)


def ensure_l5(wp, regen):
    if regen or not os.path.exists(wp["l5"]):
        say("[gen] tools/selfhost_splice.py gen --work " + wp["work"])
        rc, out, err, _ms = run([sys.executable, os.path.join(TOOLS, "selfhost_splice.py"),
                                 "gen", "--work", wp["work"]], timeout=1800)
        if rc != 0:
            die("splice gen failed: " + first_line(err))
        for ln in out.decode("utf-8", "replace").split(chr(10))[-4:]:
            say("      " + ln)
    return file_meta(wp["l5"])


def first_diff(a, b):
    da = read_bytes(a)
    db = read_bytes(b)
    n = min(len(da), len(db))
    i = 0
    while i < n and da[i] == db[i]:
        i += 1
    return dict(offset=i, line=da.count(b"\n", 0, i) + 1, bytes_a=len(da), bytes_b=len(db))


def line_at(path, lineno):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for i, ln in enumerate(f, 1):
            if i == lineno:
                return ln.rstrip(chr(10))
    return ""


# ---------------------------------------------------------------- IR parsing
def parse_ir(path):
    d = dict(globals=[], strings=[], funcs=[], classes=[], header_globals=None,
             method_registers=[], lang_gaps_enable=0, lines=0, dyn_attr_strings=[],
             string_func_use={}, func_names={})
    st = {}
    vstr = {}
    vint = {}
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            d["lines"] += 1
            if d["header_globals"] is None and ln.startswith("; globals:"):
                try:
                    d["header_globals"] = int(ln.split(":", 1)[1].strip())
                except ValueError:
                    pass
                continue
            if ln.startswith("global "):
                m = IR_GLOB.match(ln.rstrip(chr(10)))
                if m:
                    d["globals"].append((int(m.group(1)), m.group(2), m.group(3)))
                continue
            if ln.startswith("string #"):
                m = IR_STR.match(ln.rstrip(chr(10)))
                if m:
                    d["strings"].append((int(m.group(1)), m.group(2), int(m.group(3))))
                continue
            if ln.startswith("func f"):
                m = IR_FUNC.match(ln.rstrip(chr(10)))
                if m:
                    args = m.group(3).strip()
                    nargs = 0 if not args else args.count(",") + 1
                    d["funcs"].append((int(m.group(1)), m.group(2), nargs, m.group(4)))
                    d["func_idx_now"] = int(m.group(1))
                continue
            if ln.startswith("class c"):
                m = IR_CLASS.match(ln.rstrip(chr(10)))
                if m:
                    d["classes"].append((int(m.group(1)), m.group(2), int(m.group(3)),
                                         m.group(4).split()))
                continue
            if "pa_lang_gaps_enable" in ln:
                d["lang_gaps_enable"] += 1
            if ("pa_dyn_get_attr" in ln) or ("pa_dyn_set_attr" in ln) or ("pa_dyn_has_attr" in ln):
                for mref in re.finditer(r"%(\d+)", ln):
                    sidx = vstr.get(int(mref.group(1)))
                    if sidx is not None:
                        d["dyn_attr_strings"].append(sidx)
            if "pa_method_register" in ln:
                m = IR_REG.search(ln)
                if m:
                    q = vstr.get(int(m.group(1)))
                    meth = vstr.get(int(m.group(2)))
                    slot = vint.get(int(m.group(3)))
                    d["method_registers"].append((q, meth, slot))
                continue
            m = IR_CSTR.match(ln)
            if m:
                sidx = int(m.group(2))
                vstr[int(m.group(1))] = sidx
                fidx = d.get("func_idx_now", -1)
                if fidx >= 0:
                    d["string_func_use"].setdefault(sidx, set()).add(fidx)
                continue
            m = IR_CINT.match(ln)
            if m:
                vint[int(m.group(1))] = int(m.group(2))
    return d


# ---------------------------------------------------------------- asm parsing
def parse_asm(path):
    d = dict(lines=0, funcs=[])  # funcs: (norm_name, raw_name, start_line, end_line, size)
    cur = None
    start = 0
    n = 0
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for n, ln in enumerate(f, 1):
            m = ASM_FUNC.match(ln.rstrip(chr(10)))
            if m:
                if cur is not None:
                    d["funcs"].append((cur, start, n - 1, n - 1 - start))
                cur = m.group(1)
                start = n
    if cur is not None:
        d["funcs"].append((cur, start, n, n - start))
    d["lines"] = n
    return d


def norm_func(name):
    return re.sub(r"_\d+$", "", name)


# ---------------------------------------------------------------- emit
def emit_pa(pa, l5, out, reuse):
    if reuse and os.path.exists(out) and os.path.getsize(out) > 0:
        say("  [pa] 复用 " + out)
        return dict(rc=0, ms=None, reused=True)
    say("  [pa] pa_bin canonical L5 -> " + out)
    env = clean_env()
    env["CANON_IR_TEXT"] = "1"  # report phases need <out>.ir (production default A2 does not write it)
    rc, _o, err, ms = run([pa, "canonical", l5, out], env=env, timeout=3600)
    if rc != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
        die("pa canonical emit failed rc=" + str(rc) + " " + first_line(err))
    return dict(rc=rc, ms=ms, reused=False)


def emit_ref(stage0, l5, out_ir, out_s, reuse, cache_dir):
    env = contract_env()
    env["PYADAMAS_CACHE_DIR"] = cache_dir
    os.makedirs(cache_dir, exist_ok=True)
    res = {}
    if reuse and os.path.exists(out_ir) and os.path.getsize(out_ir) > 0:
        say("  [ref] 复用 " + out_ir)
        res["ir"] = dict(rc=0, ms=None, reused=True)
    else:
        say("  [ref] stage0 ir -O0 L5 -> " + out_ir)
        rc, out, err, ms = run([stage0, "ir", "-O0", l5], env=env, timeout=1800)
        if rc != 0:
            die("stage0 ir emit failed rc=" + str(rc) + " " + first_line(err))
        write_bytes(out_ir, out)
        res["ir"] = dict(rc=rc, ms=ms, reused=False)
    if reuse and os.path.exists(out_s) and os.path.getsize(out_s) > 0:
        say("  [ref] 复用 " + out_s)
        res["asm"] = dict(rc=0, ms=None, reused=True)
    else:
        say("  [ref] stage0 asm -O0 L5 -> " + out_s)
        rc, out, err, ms = run([stage0, "asm", "-O0", l5], env=env, timeout=1800)
        if rc != 0:
            die("stage0 asm emit failed rc=" + str(rc) + " " + first_line(err))
        write_bytes(out_s, out)
        res["asm"] = dict(rc=rc, ms=ms, reused=False)
    return res


# ---------------------------------------------------------------- classification
def parse_imports(src_text):
    """Import surface in L5 -> dict(current name or module attribute name -> source)."""
    imports = {}
    for ln in src_text.split(chr(10)):
        m = re.match(r"^from ([A-Za-z_][\w.]*) import (.+)$", ln.strip())
        if m:
            mod = m.group(1)
            for part in m.group(2).split(","):
                name = part.strip().split(" as ")[0].strip()
                if name and name != "(":
                    imports[name] = "from " + mod
                    imports[mod + "." + name] = "from " + mod
        m = re.match(r"^import ([A-Za-z_][\w.]*)( as \w+)?$", ln.strip())
        if m:
            imports[m.group(1)] = "import"
    return imports


def parse_dataclasses(src_text):
    """@dataclass classes in source -> (set of class names, {class name: [field names]}) (only bare annotated fields in the class body)."""
    names = set()
    fields = {}
    lines = src_text.split(chr(10))
    i = 0
    while i < len(lines):
        if lines[i].strip() == "@dataclass":
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            m = re.match(r"\s*class (\w+)", lines[j]) if j < len(lines) else None
            if m:
                cls = m.group(1)
                names.add(cls)
                fl = []
                k = j + 1
                while k < len(lines):
                    ln = lines[k]
                    if ln.strip() and not ln.startswith((" ", chr(9))):
                        break
                    fm = re.match(r"^\s+(\w+)\s*:", ln)
                    if fm:
                        fl.append(fm.group(1))
                    k += 1
                fields[cls] = fl
                i = k
                continue
        i += 1
    return names, fields


def classify(pa_ir, ref_ir, pa_asm, ref_asm, l5_path, report):
    ref_strings = [s[1] for s in ref_ir["strings"]]
    pa_strings = [s[1] for s in pa_ir["strings"]]
    ref_by_idx = {i: s for i, s, _p in ref_ir["strings"]}
    # Registry: pa_method_register in ref IR -> (qual string, method name string)
    reg_quals = set()
    reg_methods = set()
    for q, meth, _slot in ref_ir["method_registers"]:
        if q in ref_by_idx:
            reg_quals.add(ref_by_idx[q])
        if meth in ref_by_idx:
            reg_methods.add(ref_by_idx[meth])
    dyn_strings = set(ref_by_idx[i] for i in ref_ir["dyn_attr_strings"] if i in ref_by_idx)
    pcm = collections.Counter(pa_strings)
    rcm = collections.Counter(ref_strings)
    only_ref = [k for k, v in (rcm - pcm).items() for _ in range(v)]
    only_pa = [k for k, v in (pcm - rcm).items() for _ in range(v)]
    by_name = {}
    for idx, name, ty in ref_ir["globals"]:
        by_name[name] = ty
    pa_by_name = {}
    for idx, name, ty in pa_ir["globals"]:
        pa_by_name[name] = ty
    missing_globals = [(n, why) for n, why in
                       [(n, "unknown") for n in by_name if n not in pa_by_name]]
    type_diffs = [(n, pa_by_name[n], by_name[n]) for n in by_name
                  if n in pa_by_name and pa_by_name[n] != by_name[n]]
    src_text = ""
    try:
        with open(l5_path, "r", encoding="utf-8", errors="replace") as f:
            src_text = f.read()
    except OSError:
        pass
    imports = parse_imports(src_text)
    dataclass_classes, dataclass_fields = parse_dataclasses(src_text)
    dataclass_strings = set()
    for cls, flds in dataclass_fields.items():
        dataclass_strings.add('"' + cls + '("')
        for fld in flds:
            dataclass_strings.add('"' + fld + '="')
    dataclass_strings.add('", "')
    dataclass_strings.add('")"')
    b_strings = [s for s in only_ref if s in dataclass_strings]
    pfuncs = {norm_func(n): (nargs, ret) for _i, n, nargs, ret in pa_ir["funcs"]}
    rfuncs = {norm_func(n): (nargs, ret) for _i, n, nargs, ret in ref_ir["funcs"]}
    missing_funcs = [n for n in rfuncs if n not in pfuncs]
    pa_funcs_missing = [n for n in pfuncs if n not in rfuncs]
    missing_func_sizes = {}
    for norm, _s, _e, size in ref_asm["funcs"]:
        nm = norm_func(norm)
        if nm in missing_funcs:
            missing_func_sizes[nm] = size
    # --- asm function block alignment and breakdown
    pm = {}
    for raw, _s, _e, size in pa_asm["funcs"]:
        pm[norm_func(raw)] = pm.get(norm_func(raw), 0) + size
    rm = {}
    for raw, _s, _e, size in ref_asm["funcs"]:
        rm[norm_func(raw)] = rm.get(norm_func(raw), 0) + size
    common = sorted(set(pm) & set(rm))
    body_delta = sum(rm[n] - pm[n] for n in common)
    pa_prologue = pa_asm["funcs"][0][1] - 1 if pa_asm["funcs"] else 0
    ref_prologue = ref_asm["funcs"][0][1] - 1 if ref_asm["funcs"] else 0
    prologue_delta = ref_prologue - pa_prologue
    deltas = sorted(((rm[n] - pm[n], n) for n in common), reverse=True)
    # Category attribution (only evidence-based counts, no guessed padding)
    cls = collections.OrderedDict()
    cls["A.lang_gaps"] = dict(
        trigger="dataclass import/装饰器（stage0 的 program_wants_lang_gaps）",
        method_register_ref=len(ref_ir["method_registers"]),
        method_register_pa=len(pa_ir["method_registers"]),
        lang_gaps_enable_ref=ref_ir["lang_gaps_enable"],
        lang_gaps_enable_pa=pa_ir["lang_gaps_enable"],
        registered_quals=len(reg_quals), registered_methods=len(reg_methods),
        asm_lines_with_method_register=count_needle(
            report.get("ref_asm_path", ""), "pa_method_register") if report.get("ref_asm_path") else None,
        missing_strings_reg_method=sum(1 for s in only_ref if s in reg_methods),
        missing_strings_reg_qual=sum(1 for s in only_ref if s in reg_quals),
        missing_strings_dyn_attr=sum(1 for s in only_ref if s in dyn_strings),
        dyn_attr_strings_ref=len(dyn_strings),
    )
    ctd = class_table_diff(pa_ir, ref_ir)
    vt_delta = None
    if ctd["vtable_pairs"]:
        vt_delta = ctd["vtable_pairs"][0][0] - ctd["vtable_pairs"][0][1]
    cls["B.dataclass_synth"] = dict(
        missing_funcs=[(n, missing_func_sizes.get(n, 0)) for n in sorted(missing_funcs)
                       if n.endswith("___repr__") or n.endswith("___eq__")],
        dataclass_classes=sorted(dataclass_classes),
        dataclass_fields=dataclass_fields,
        asm_lines_missing=sum(missing_func_sizes.values()),
        missing_strings=len(b_strings), missing_strings_sample=b_strings[:8],
        vtable_len_pa=(ctd["vtable_pairs"][0][0] if ctd["vtable_pairs"] else None),
        vtable_len_ref=(ctd["vtable_pairs"][0][1] if ctd["vtable_pairs"] else None),
    )
    cls["C.native_import_globals"] = dict(
        missing=[n for n, _w in missing_globals if n in imports],
        evidence=dict((n, imports[n]) for n, _w in missing_globals if n in imports),
    )
    cls["D.forward_type_ref"] = dict(
        type_diffs=[(n, p, r) for n, p, r in type_diffs if "unknown" in r and "unknown" not in p],
        other_type_diffs=[(n, p, r) for n, p, r in type_diffs
                          if not ("unknown" in r and "unknown" not in p)],
    )
    unexplained = [s for s in only_ref
                   if s not in reg_methods and s not in reg_quals
                   and s not in dyn_strings
                   and s not in dataclass_strings
                   and s not in imports and s.strip('"') not in by_name]
    # Attribute residual strings by first using function in ref IR: used inside a missing function (B dataclass synthesis) -> B.
    ref_func_by_idx = {i: norm_func(n) for i, n, _a, _r in ref_ir["funcs"]}
    ref_idx_by_str = {}
    for i, s, _p in ref_ir["strings"]:
        ref_idx_by_str.setdefault(s, []).append(i)
    missing_norm = set(missing_funcs)
    b_resid = []
    e_resid = []
    for s in unexplained:
        users = set()
        for i in ref_idx_by_str.get(s, []):
            for fu in ref_ir["string_func_use"].get(i, set()):
                users.add(ref_func_by_idx.get(fu, ""))
        if users & missing_norm:
            b_resid.append(s)
        else:
            e_resid.append(s)
    b_strings = b_strings + b_resid
    cls["B.dataclass_synth"]["missing_strings"] = len(b_strings)
    cls["B.dataclass_synth"]["missing_strings_sample"] = b_strings[:8]
    cls["E.string_pool_residual"] = dict(count=len(e_resid), sample=e_resid[:12])
    doc = dict(
        ref=dict(globals=len(ref_ir["globals"]), header_globals=ref_ir["header_globals"],
                 strings=len(ref_ir["strings"]), funcs=len(ref_ir["funcs"]),
                 classes=len(ref_ir["classes"]), ir_lines=ref_ir["lines"],
                 asm_lines=ref_asm["lines"]),
        pa=dict(globals=len(pa_ir["globals"]), header_globals=pa_ir["header_globals"],
                strings=len(pa_ir["strings"]), funcs=len(pa_ir["funcs"]),
                classes=len(pa_ir["classes"]), ir_lines=pa_ir["lines"],
                asm_lines=pa_asm["lines"]),
        diff=dict(globals=len(ref_ir["globals"]) - len(pa_ir["globals"]),
                  strings=len(ref_ir["strings"]) - len(pa_ir["strings"]),
                  funcs=len(ref_ir["funcs"]) - len(pa_ir["funcs"]),
                  asm_lines=ref_asm["lines"] - pa_asm["lines"],
                  prologue_delta=prologue_delta, body_delta=body_delta,
                  missing_func_lines=sum(missing_func_sizes.values())),
        missing_globals=missing_globals, missing_globals_pa=[n for n in pa_by_name if n not in by_name],
        type_diffs=type_diffs, missing_funcs=missing_funcs, missing_funcs_pa=pa_funcs_missing,
        missing_func_sizes=missing_func_sizes,
        only_ref_strings=only_ref, only_pa_strings=only_pa,
        string_common_prefix=string_common_prefix(pa_strings, ref_strings),
        asm_top_deltas=[dict(name=n, delta=d, pa=pm[n], ref=rm[n]) for d, n in deltas[:12]],
        asm_delta_histogram=collections.Counter(d for d, _n in deltas).most_common(8),
        classes_ref=len(ref_ir["classes"]), classes_pa=len(pa_ir["classes"]),
        class_table_diff=class_table_diff(pa_ir, ref_ir),
        classification=cls,
    )
    return doc


def string_common_prefix(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def class_table_diff(pa_ir, ref_ir):
    pa = {n: (f, tuple(v)) for _i, n, f, v in pa_ir["classes"]}
    ref = {n: (f, tuple(v)) for _i, n, f, v in ref_ir["classes"]}
    only_ref = [n for n in ref if n not in pa]
    only_pa = [n for n in pa if n not in ref]
    diff = []
    for n in ref:
        if n in pa and pa[n] != ref[n]:
            diff.append(dict(name=n, pa_fields=pa[n][0], ref_fields=ref[n][0],
                             pa_vtable_len=len(pa[n][1]), ref_vtable_len=len(ref[n][1])))
    vt_pairs = [(len(pa[n][1]), len(ref[n][1])) for n in ref if n in pa and len(pa[n][1]) != len(ref[n][1])]
    fields_ok = (not only_ref) and (not only_pa) and all(
        pa[n][0] == ref[n][0] for n in ref if n in pa)
    return dict(only_ref=only_ref, only_pa=only_pa, diff=diff[:20], n_diff=len(diff),
                vtable_pairs=vt_pairs, fields_ok=fields_ok)


def print_report(doc, paths):
    g = doc["diff"]
    say("== G8：编译器源（L5）跨实现 parity ==")
    say("  L5        : " + paths["l5"] + " (" + str(paths["l5_meta"]["bytes"]) + "B sha256="
        + paths["l5_meta"]["sha256"][:16] + "... lines=" + str(paths["l5_lines"]) + ")")
    say("  ref(stage0): ir/asm -O0 契约 env  (ir_ms=" + str(paths["ref_ms"]["ir"])
        + " asm_ms=" + str(paths["ref_ms"]["asm"]) + ")")
    say("  pa(pa_bin) : canonical           (emit_ms=" + str(paths["pa_ms"]) + ")")
    say("")
    say("-- IR --")
    say("  globals : ref=" + str(doc["ref"]["globals"]) + " pa=" + str(doc["pa"]["globals"])
        + " delta=" + str(g["globals"]) + " (header " + str(doc["ref"]["header_globals"])
        + "/" + str(doc["pa"]["header_globals"]) + ")")
    if doc["missing_globals"]:
        say("    仅 ref 有: " + ", ".join(n for n, _w in doc["missing_globals"][:8])
            + (" …" if len(doc["missing_globals"]) > 8 else ""))
    if doc["missing_globals_pa"]:
        say("    仅 pa  有: " + ", ".join(doc["missing_globals_pa"][:8]))
    if doc["type_diffs"]:
        for n, p, r in doc["type_diffs"][:6]:
            say("    类型差: " + n + "  pa=" + p + "  ref=" + r)
    say("  strings : ref=" + str(doc["ref"]["strings"]) + " pa=" + str(doc["pa"]["strings"])
        + " delta=" + str(g["strings"]) + " common_prefix=" + str(doc["string_common_prefix"]))
    say("    仅 ref 有 " + str(len(doc["only_ref_strings"])) + " 串 / 仅 pa 有 "
        + str(len(doc["only_pa_strings"])) + " 串")
    say("  funcs   : ref=" + str(doc["ref"]["funcs"]) + " pa=" + str(doc["pa"]["funcs"])
        + " delta=" + str(g["funcs"]))
    if doc["missing_funcs"]:
        say("    仅 ref 有: " + ", ".join(doc["missing_funcs"][:10]))
    say("  classes : ref=" + str(doc["classes_ref"]) + " pa=" + str(doc["classes_pa"]))
    say("")
    say("-- asm --")
    say("  lines : ref=" + str(doc["ref"]["asm_lines"]) + " pa=" + str(doc["pa"]["asm_lines"])
        + " delta=" + str(g["asm_lines"]) + " (prologue " + str(g["prologue_delta"])
        + ", function bodies " + str(g["body_delta"]) + ", missing funcs "
        + str(g["missing_func_lines"]) + ")")
    say("  top 函数行数差: " + ", ".join(d["name"] + ("+" if d["delta"] >= 0 else "")
        + str(d["delta"]) for d in doc["asm_top_deltas"][:6]))
    say("")
    say("-- 根因分类（证据计数）--")
    cl = doc["classification"]
    a = cl["A.lang_gaps"]
    say("  A. lang_gaps 模式（dataclass 触发）: method_register ref="
        + str(a["method_register_ref"]) + " pa=" + str(a["method_register_pa"])
        + "；lang_gaps_enable ref=" + str(a["lang_gaps_enable_ref"]) + " pa="
        + str(a["lang_gaps_enable_pa"]))
    say("     缺失串中：注册方法名 " + str(a["missing_strings_reg_method"]) + "/"
        + str(a["registered_methods"]) + "，注册类限定名 " + str(a["missing_strings_reg_qual"])
        + "/" + str(a["registered_quals"]) + "，动态属性分派串 "
        + str(a["missing_strings_dyn_attr"]) + "/" + str(a["dyn_attr_strings_ref"]))
    b = cl["B.dataclass_synth"]
    say("  B. dataclass __repr__/__eq__ 未合成: " + str(len(b["missing_funcs"]))
        + " 个函数 / " + str(b["asm_lines_missing"]) + " 行 asm；源 @dataclass 类="
        + ",".join(b["dataclass_classes"]))
    say("     缺失串中 repr 格式串 " + str(b["missing_strings"]) + "；vtable 槽 "
        + str(b["vtable_len_pa"]) + " -> ref " + str(b["vtable_len_ref"])
        + "（B 的派生，非独立根因）")
    c = cl["C.native_import_globals"]
    say("  C. native import 全局缺失: " + str(len(c["missing"])) + " 个 " + str(c["missing"]))
    d = cl["D.forward_type_ref"]
    say("  D. 前向类型引用解析差（ref=unknown / pa=具体类型）: " + str(len(d["type_diffs"])) + " 个")
    e = cl["E.string_pool_residual"]
    say("  E. 未归类 missing 串: " + str(e["count"]) + " " + str(e["sample"][:4]))
    say("")
    say("-- G8 门状态（M4 判据草案，全 PASS 才算跨实现 parity）--")
    gates = gate_table(doc)
    for k, v in gates.items():
        say("  " + k.ljust(28) + ("PASS" if v else "FAIL"))
    say("")
    say("verdict: " + ("PARITY PASS" if all(gates.values()) else "PARITY NOT ESTABLISHED")
        + "（G8 是 M4 门；M3 主判据见 historical design notes §3.2）")


def gate_table(doc):
    return collections.OrderedDict([
        ("G8.0 path/emit contract", doc["path_contract_ok"]),
        ("G8.1 globals set+type", len(doc["missing_globals"]) == 0
         and len(doc["missing_globals_pa"]) == 0 and len(doc["type_diffs"]) == 0),
        ("G8.2 string multiset", len(doc["only_ref_strings"]) == 0),
        ("G8.3 funcs set+sig", len(doc["missing_funcs"]) == 0
         and len(doc["missing_funcs_pa"]) == 0),
        ("G8.4 IR text byte-equal", doc["ir_equal"]),
        ("G8.5 asm text byte-equal", doc["asm_equal"]),
        ("G8.6 class table (fields)", doc["class_table_diff"]["fields_ok"]),
    ])


def cmd_report(args):
    wp = work_paths(args.work)
    ensure_dirs(wp)
    stage0 = resolve_stage0(args.stage0)
    l5 = os.path.abspath(args.l5 or wp["l5"])
    if not os.path.exists(l5):
        l5 = ensure_l5(wp, args.regen)["path"]
    pa = args.pa or os.path.join(wp["bin"], "pa_bin")
    if not (os.path.isfile(pa) and os.access(pa, os.X_OK)):
        die("pa binary not found: " + pa + "（先跑 tools/prodbin_pipeline.py build）")
    pa = os.path.abspath(pa)
    l5 = os.path.abspath(l5)
    l5_meta = file_meta(l5)
    out_pa_s = os.path.join(wp["gen"], "P1.s")
    out_ref_ir = os.path.join(wp["gen"], "L5_ref_o0.ir")
    out_ref_s = os.path.join(wp["gen"], "L5_ref_o0.s")
    ref_cache = os.path.join(wp["work"], "cache", "ref")
    say("[emit] 两侧同一绝对路径：" + l5)
    t0 = now_ns()
    pa_emit = emit_pa(pa, l5, out_pa_s, args.reuse)
    ref_emit = emit_ref(stage0, l5, out_ref_ir, out_ref_s, args.reuse, ref_cache)
    wall = (now_ns() - t0) // 1000000
    pa_ir_path = out_pa_s + ".ir"
    if not os.path.exists(pa_ir_path):
        die("pa canonical 未产出 .ir: " + pa_ir_path)
    say("[analyze] 解析两侧 IR/asm ...")
    t1 = now_ns()
    pa_ir = parse_ir(pa_ir_path)
    ref_ir = parse_ir(out_ref_ir)
    pa_asm_raw = parse_asm(out_pa_s)
    ref_asm_raw = parse_asm(out_ref_s)
    report_stub = dict(ref_asm_path=out_ref_s)
    doc = classify(pa_ir, ref_ir, pa_asm_raw, ref_asm_raw, l5, report_stub)
    analyze_ms = (now_ns() - t1) // 1000000
    dd_ir = None
    if read_bytes(pa_ir_path) != read_bytes(out_ref_ir):
        dd_ir = first_diff(pa_ir_path, out_ref_ir)
        dd_ir["ref_line"] = line_at(out_ref_ir, dd_ir["line"])
        dd_ir["pa_line"] = line_at(pa_ir_path, dd_ir["line"])
    dd_asm = None
    if read_bytes(out_pa_s) != read_bytes(out_ref_s):
        dd_asm = first_diff(out_pa_s, out_ref_s)
        dd_asm["ref_line"] = line_at(out_ref_s, dd_asm["line"])
        dd_asm["pa_line"] = line_at(out_pa_s, dd_asm["line"])
    doc["ir_equal"] = dd_ir is None
    doc["asm_equal"] = dd_asm is None
    doc["ir_first_diff"] = dd_ir
    doc["asm_first_diff"] = dd_asm
    doc["path_contract_ok"] = True  # both sides of this tool use abspath; relative paths introduce false differences (see docs)
    doc["schema"] = "r57-l5-parity/1"
    doc["generated_at"] = iso_now()
    doc["root"] = ROOT
    doc["host"] = os.uname().sysname + " " + os.uname().machine
    doc["nproc"] = os.cpu_count()
    doc["inputs"] = dict(stage0=file_meta(stage0), pa=file_meta(pa), l5=l5_meta)
    doc["emit"] = dict(pa=pa_emit, ref=ref_emit, wall_ms=wall, analyze_ms=analyze_ms)
    doc["outputs"] = dict(pa_asm=file_meta(out_pa_s), pa_ir=file_meta(pa_ir_path),
                          ref_asm=file_meta(out_ref_s), ref_ir=file_meta(out_ref_ir))
    gates = gate_table(doc)
    doc["gates"] = dict(gates)
    doc["verdict"] = "PARITY_PASS" if all(gates.values()) else "PARITY_NOT_ESTABLISHED"
    jpath = args.json or os.path.join(wp["results"], "l5_parity.json")
    write_json(jpath, doc)
    paths = dict(l5=l5, l5_meta=l5_meta, l5_lines=count_lines(l5),
                 ref_ms=dict(ir=ref_emit["ir"]["ms"], asm=ref_emit["asm"]["ms"]),
                 pa_ms=pa_emit["ms"])
    print_report(doc, paths)
    if dd_ir is not None:
        say("IR 首差: line " + str(dd_ir["line"]) + " pa=" + dd_ir["pa_line"][:120]
            + " | ref=" + dd_ir["ref_line"][:120])
    if dd_asm is not None:
        say("asm 首差: line " + str(dd_asm["line"]) + " offset " + str(dd_asm["offset"])
            + " pa=" + dd_asm["pa_line"][:100] + " | ref=" + dd_asm["ref_line"][:100])
    say("[json] " + jpath)
    say("verdict: " + doc["verdict"])
    return 0 if all(gates.values()) else 1


# ---------------------------------------------------------------- speed
def compile_link_pa(pa, src, out_s, out_bin, rt_o, d):
    env = clean_env()
    rc, _o, err, ms1 = run([pa, "canonical", src, out_s], env=env, timeout=600)
    if rc != 0:
        return dict(ok=False, stage="pa-emit", ms=ms1, error=first_line(err))
    obj = os.path.join(d, "p.o")
    rc, _o, err, ms2 = run(["as", "--64", "-o", obj, out_s], timeout=600)
    if rc != 0:
        return dict(ok=False, stage="as", ms=ms1 + ms2, error=first_line(err))
    rc, _o, err, ms3 = run(["cc", "-O0", "-o", out_bin, obj, rt_o, "-lm", "-lpthread", "-ldl"],
                           timeout=600)
    return dict(ok=(rc == 0), stage=("ok" if rc == 0 else "cc"), ms=ms1 + ms2 + ms3,
                ms_emit=ms1, ms_as=ms2, ms_cc=ms3, error=("" if rc == 0 else first_line(err)))


def compile_cpp(stage0, src, out_bin, d):
    rc, _o, err, ms = run([stage0, "build", "--rebuild", "-O2", "-o", out_bin, src],
                          env=clean_env(), timeout=1200)
    return dict(ok=(rc == 0), stage=("ok" if rc == 0 else "build"), ms=ms,
                error=("" if rc == 0 else first_line(err)))


def pa_stats(pa, src, out_s):
    rc, out, err, _ms = run([pa, src, out_s, "--mode=canonical", "--stats"],
                            env=clean_env(), timeout=600)
    if rc != 0:
        return None
    txt = (out + err).decode("utf-8", "replace")
    m = re.search(r"stats parse_us=(\d+) lower_us=(\d+) emit_us=(\d+) total_us=(\d+)", txt)
    if not m:
        return None
    return dict(parse_us=int(m.group(1)), lower_us=int(m.group(2)),
                emit_us=int(m.group(3)), total_us=int(m.group(4)))


def cmd_speed(args):
    wp = work_paths(args.work)
    ensure_dirs(wp)
    stage0 = resolve_stage0(args.stage0)
    rt_o = resolve_rt_o(stage0, args.rt_o)
    pa = args.pa or os.path.join(wp["bin"], "pa_bin")
    if not (os.path.isfile(pa) and os.access(pa, os.X_OK)):
        die("pa binary not found: " + pa)
    pa = os.path.abspath(pa)
    cases = []
    for name in (args.benches.split(",") if args.benches else BENCH_NAMES):
        p = os.path.join(ROOT, "bench", "compare", name + ".py")
        if os.path.exists(p):
            cases.append(("bench:" + name, p))
    truns = sorted(glob.glob(os.path.join(ROOT, "tests", "run", "*.py")))
    n = 0
    for p in truns:
        if args.cases and n >= args.cases:
            break
        cases.append(("tests_run:" + os.path.basename(p)[:-3], p))
        n += 1
    say("[speed] 用例 " + str(len(cases)) + "（12 基准 + tests/run 抽样 " + str(n) + "）；rounds="
        + str(args.rounds))
    d = os.path.join(wp["tmp"], "speed")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    env = clean_env()
    rows = []
    for tag, src in cases:
        rows.append(dict(name=tag, src=os.path.relpath(src, ROOT), cpp_ms=[], pa_ms=[],
                         details=[], stats=None))
    for r in range(args.rounds):
        for idx, (tag, src) in enumerate(cases):
            row = rows[idx]
            rd = os.path.join(d, "r%d_%d" % (r, idx))
            os.makedirs(rd, exist_ok=True)
            # Alternating order: swap pa/old compiler on odd/even rounds to cancel cache/load trends
            order = ["pa", "cpp"] if (r + idx) % 2 == 0 else ["cpp", "pa"]
            for which in order:
                if which == "cpp":
                    res = compile_cpp(stage0, src, os.path.join(rd, "cpp.bin"), rd)
                    row["cpp_ms"].append(res["ms"])
                    row["details"].append(dict(which="cpp", round=r, ms=res["ms"], ok=res["ok"], stage=res["stage"]))
                else:
                    res = compile_link_pa(pa, src, os.path.join(rd, "pa.s"),
                                          os.path.join(rd, "pa.bin"), rt_o, rd)
                    row["pa_ms"].append(res["ms"])
                    row["details"].append(dict(which="pa", round=r, ms=res["ms"], ok=res["ok"],
                                               stage=res["stage"], **{k: res.get(k) for k in ("ms_emit", "ms_as", "ms_cc")}))
        say("  round " + str(r + 1) + "/" + str(args.rounds) + " done")
    def med(xs):
        if not xs:
            return None
        ys = sorted(xs)
        return ys[len(ys) // 2] if len(ys) % 2 == 1 else (ys[len(ys) // 2 - 1] + ys[len(ys) // 2]) // 2
    say("")
    say("  " + "case".ljust(28) + "C++ -O2 产线(ms)  pa 产线(ms)  pa/C++")
    total_cpp = 0
    total_pa = 0
    n_pa_ok = 0
    n_comparable = 0
    for row in rows:
        cpp_ok = all(x.get("ok") for x in row["details"] if x["which"] == "cpp")
        pa_ok = all(x.get("ok") for x in row["details"] if x["which"] == "pa")
        c = med(row["cpp_ms"]) if cpp_ok else None
        p = med(row["pa_ms"]) if pa_ok else None
        row["ok"] = dict(cpp=cpp_ok, pa=pa_ok)
        if pa_ok:
            n_pa_ok += 1
        if c is not None and p is not None:
            n_comparable += 1
            total_cpp += c
            total_pa += p
        row["median"] = dict(cpp_ms=c, pa_ms=p, ratio=(p / c if (c and p) else None))
        if c is None:
            ctxt = "reject"
        else:
            ctxt = str(c)
        if p is None:
            ptxt = "reject"
        else:
            ptxt = str(p)
        say("  " + row["name"].ljust(28) + ctxt.rjust(10) + ptxt.rjust(13)
            + ("  %.2f" % (p / c) if (c and p) else "  -"))
    say("  " + "TOTAL(可比 %d 例)" % n_comparable)
    if n_comparable:
        say("  " + "".ljust(28) + str(total_cpp).rjust(10) + str(total_pa).rjust(13)
            + "  %.2f" % (total_pa / total_cpp))
    say("  接受面: pa %d/%d, C++ %d/%d（被拒用例不进入比值；pa canonical 只覆盖子集）"
        % (n_pa_ok, len(rows),
           sum(1 for r in rows if r["ok"]["cpp"]), len(rows)))
    # Phase attribution (pa --stats: parse/lower/emit + wall residual = startup/IO)
    stats_sum = dict(parse_us=0, lower_us=0, emit_us=0, total_us=0, wall_ms=0, n=0)
    if args.attribution:
        say("[speed] pa --stats 相位归因（同一批用例）...")
        for row, (tag, src) in zip(rows, cases):
            s = pa_stats(pa, src, os.path.join(d, "stats.s"))
            if not s:
                continue
            rc, _o, _e, ms = run([pa, "canonical", src, os.path.join(d, "stats.s")], env=env)
            stats_sum["parse_us"] += s["parse_us"]
            stats_sum["lower_us"] += s["lower_us"]
            stats_sum["emit_us"] += s["emit_us"]
            stats_sum["total_us"] += s["total_us"]
            stats_sum["wall_ms"] += ms
            stats_sum["n"] += 1
            row["stats"] = s
            row["wall_ms"] = ms
        tot = stats_sum["total_us"] or 1
        say("  相位合计: parse=" + str(stats_sum["parse_us"]) + "us lower="
            + str(stats_sum["lower_us"]) + "us emit=" + str(stats_sum["emit_us"])
            + "us internal=" + str(stats_sum["total_us"]) + "us wall=" + str(stats_sum["wall_ms"])
            + "ms")
        if stats_sum["total_us"]:
            say("  占比: parse=%.1f%% lower=%.1f%% emit=%.1f%% 启动+IO=%.1f%%" % (
                100.0 * stats_sum["parse_us"] / tot, 100.0 * stats_sum["lower_us"] / tot,
                100.0 * stats_sum["emit_us"] / tot,
                100.0 * (stats_sum["wall_ms"] * 1000 - tot) / (stats_sum["wall_ms"] * 1000)))
    doc = dict(schema="r57-l5-speed/1", generated_at=iso_now(), root=ROOT,
               nproc=os.cpu_count(), rounds=args.rounds,
               inputs=dict(stage0=file_meta(stage0), pa=file_meta(pa), rt_o=file_meta(rt_o)),
               cases=rows, accepted=dict(pa=n_pa_ok, cpp=sum(1 for r in rows if r["ok"]["cpp"]),
                                         comparable=n_comparable, total=len(rows)),
               totals=dict(cpp_ms=total_cpp, pa_ms=total_pa,
                           ratio=(total_pa / total_cpp if total_cpp else None)),
               stats_sum=(stats_sum if args.attribution else None))
    jpath = args.json or os.path.join(wp["results"], "l5_speed.json")
    write_json(jpath, doc)
    say("[json] " + jpath)
    return 0


def parse_args():
    ap = argparse.ArgumentParser(
        description="G8 编译器源（L5）跨实现 parity 报告 + 编译吞吐 A/B（R57 T-PROD/T-SPEED）",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=["report", "speed"], default="report")
    ap.add_argument("--work", default=DEFAULT_WORK, help="工作目录（默认 " + DEFAULT_WORK + "）")
    ap.add_argument("--stage0", default=None, help="stage0 C++ 编译器（只读）")
    ap.add_argument("--pa", default=None, help="pa_bin（默认 <work>/bin/pa_bin）")
    ap.add_argument("--l5", default=None, help="L5 拼合件（默认 <work>/amal/L5_full.py）")
    ap.add_argument("--regen", action="store_true", help="强制重新 gen L5")
    ap.add_argument("--reuse", action="store_true", help="复用已有发射产物（跳过 emit 计时）")
    ap.add_argument("--json", default=None, help="JSON 结果路径")
    ap.add_argument("--rounds", type=int, default=3, help="speed：每用例测量轮数")
    ap.add_argument("--cases", type=int, default=12, help="speed：tests/run 抽样个数")
    ap.add_argument("--benches", default=None, help="speed：逗号分隔的 12 基准子集")
    ap.add_argument("--no-attribution", dest="attribution", action="store_false",
                    help="speed：跳过 pa --stats 相位归因")
    ap.add_argument("--rt-o", default=None, help="rt.o（默认 stage0 同目录）")
    return ap.parse_args()


def main():
    args = parse_args()
    if args.cmd == "speed":
        return cmd_speed(args)
    return cmd_report(args)


if __name__ == "__main__":
    sys.exit(main())
