#!/usr/bin/env python3
"""tools/selfhost_module_e2e.py -- selfhost module compile-chain acceptance (the old "accepted but link fails" cases).

Background: in the fallback matrix of tests/run (767 cases), the selfhost seed canonical
accepted but linking failed for 98 cases: 97 lacked pyadamas$<mod>$v$0$ module symbols
(pure Python stdlib modules had no module compile chain) + 1 assembly error. The selfhost
driver now has a module compile chain (selfhost/pc_mod.py: entry .s module symbol closure
-> recursive module mode emit/assemble/cache -> link).

This tool is the reproducible acceptance for that chain: for each candidate case
  1) seed build -O0 produces an executable (rc=3 = module chain fail-closed fallback signal,
     recorded as unsupported);
  2) seed output is compared byte-for-byte (stdout+rc) against reference-compiler build -O0 output;
  3) the case's embedded `# --- expect ---` is only a third-party oracle reference (output
     matching the reference compiler takes priority).

Candidate source: --from-matrix gives matrix.json (uses pa_link_fail_files, same method as
the fallback matrix); otherwise look for build/r72-fallback/matrix.json, else scan the --cases
directory (seed canonical accepts and asm contains module symbols).

--check-table: verify selfhost/pc_mod.py CLI_MOD_TABLE exactly matches entries with a
registered source file in src/driver/modules.cpp kModuleTable (prevents module table drift).

Verdict: parity_ok >= --min-pass (default 20) and no process failures (build rc neither 0
nor 3) -> rc=0; build success but output mismatch counts as divergences (listed separately,
a canonical semantics quality debt), not affecting the pass verdict but must be visible in
the report.

Exit code: 0 = passed; 1 = not passed; 2 = environment/argument error.
"""
from compiler_layout import source_path
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULE_SYM_RE = re.compile(r"pyadamas\$[A-Za-z][A-Za-z0-9_]*\$v\$0\$")
EXPECT_MARK = "# --- expect ---"


def run(cmd, timeout=300, cwd=None, env=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout)
        return dict(rc=p.returncode, out=p.stdout, err=p.stderr, timeout=False)
    except subprocess.TimeoutExpired as e:
        return dict(rc=124, out=e.stdout or b"", err=e.stderr or b"", timeout=True)
    except FileNotFoundError as e:
        return dict(rc=127, out=b"", err=str(e).encode(), timeout=False)


def dec(b):
    return (b or b"").decode("utf-8", "replace")


def firstline(b):
    for ln in dec(b).splitlines():
        s = ln.strip()
        if s:
            return s
    return ""


def sha16_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()[:16]


def read_text(p):
    with open(p, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def write_json(path, obj):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write(chr(10))
    os.replace(tmp, path)


def expected_stdout(src):
    lines = read_text(src).split(chr(10))
    idx = -1
    for i, ln in enumerate(lines):
        if ln == EXPECT_MARK:
            idx = i
            break
    if idx < 0:
        return None
    out = []
    for ln in lines[idx + 1:]:
        out.append(re.sub(r"^# ?", "", ln))
    return chr(10).join(out)


def base_env(work):
    env = dict((k, v) for (k, v) in os.environ.items() if not k.startswith("PYADAMAS_"))
    env["LC_ALL"] = "C"
    env["TMPDIR"] = os.path.join(work, "tmp")
    env["PYADAMAS_MODCACHE"] = os.path.join(work, "modcache")
    return env


def check_table():
    """CLI_MOD_TABLE (selfhost/pc_mod.py) == entries with source files in modules.cpp."""
    cpp = read_text(os.path.join(ROOT, "src", "driver", "modules.cpp"))
    want = []
    for m in re.finditer(r'\{"([^"]+)", ModuleKind::(\w+), "([^"]*)", "([^"]*)"\}', cpp):
        name, _kind, source, _deps = m.group(1), m.group(2), m.group(3), m.group(4)
        if source != "":
            want.append(name + "|" + source)
    py = read_text(source_path("pc_mod.py"))
    got = re.findall(r'^    "([^"]+\|[^"]+)",$', py, re.M)
    only_cpp = [x for x in want if x not in got]
    only_py = [x for x in got if x not in want]
    ok = (len(only_cpp) == 0 and len(only_py) == 0)
    return dict(ok=ok, cpp=len(want), py=len(got), only_cpp=only_cpp, only_py=only_py)


def candidate_from_matrix(path):
    m = json.loads(read_text(path))
    return list(m.get("summary", {}).get("pa_link_fail_files", [])), m


def scan_candidates(seed, cases_dir, env, jobs, cap=0):
    files = sorted(n for n in os.listdir(cases_dir) if n.endswith(".py"))
    if cap > 0:
        files = files[:cap]

    def one(name):
        src = os.path.join(cases_dir, name)
        out_s = os.path.join(env["TMPDIR"], "scan-" + name + ".s")
        r = run([seed, src, out_s, "--mode=canonical"], timeout=300, cwd=ROOT, env=env)
        if r["rc"] != 0:
            return None
        try:
            txt = read_text(out_s)
        except OSError:
            return None
        if MODULE_SYM_RE.search(txt):
            return name
        return None

    names = []
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        for r in ex.map(one, files):
            if r is not None:
                names.append(r)
    return names


def eval_one(name, cases_dir, seed, stage0, work, env):
    src = os.path.join(cases_dir, name)
    d = os.path.join(work, "cases", name)
    os.makedirs(d, exist_ok=True)
    pa_bin = os.path.join(d, "pa.bin")
    s0_bin = os.path.join(d, "s0.bin")
    rec = dict(file=name, build_rc=None, build_err="", status="",
               pa_rc=None, s0_rc=None, stdout_same=False, rc_same=False,
               exp_ok=None)
    rb = run([seed, "build", "-O0", "-o", pa_bin, src], timeout=600, cwd=ROOT, env=env)
    rec["build_rc"] = rb["rc"]
    if rb["rc"] != 0:
        rec["build_err"] = firstline(rb["err"])
        rec["status"] = "unsupported" if rb["rc"] == 3 else "build_fail"
        return rec
    if not os.path.isfile(pa_bin):
        rec["status"] = "build_fail"
        rec["build_err"] = "no binary produced"
        return rec
    rr = run([stage0, "build", "-O0", "-o", s0_bin, src], timeout=600, cwd=ROOT, env=env)
    if rr["rc"] != 0 or not os.path.isfile(s0_bin):
        rec["status"] = "ref_fail"
        rec["build_err"] = "stage0: " + firstline(rr["err"])
        return rec
    p1 = run([pa_bin], timeout=120, cwd=d, env=env)
    p2 = run([s0_bin], timeout=120, cwd=d, env=env)
    rec["pa_rc"] = p1["rc"]
    rec["s0_rc"] = p2["rc"]
    rec["stdout_same"] = (p1["out"] == p2["out"])
    rec["rc_same"] = (p1["rc"] == p2["rc"])
    exp = expected_stdout(src)
    if exp is not None:
        eb = exp.encode("utf-8", "surrogateescape")
        rec["exp_ok"] = (p1["out"] == eb)
    if rec["stdout_same"] and rec["rc_same"]:
        rec["status"] = "parity_ok"
    else:
        rec["status"] = "divergence"
        la = dec(p2["out"]).split(chr(10))
        lb = dec(p1["out"]).split(chr(10))
        i = 0
        while i < len(la) and i < len(lb) and la[i] == lb[i]:
            i += 1
        rec["first_diff"] = dict(line=i + 1,
                                 s0=(la[i] if i < len(la) else "<eof>")[:200],
                                 pa=(lb[i] if i < len(lb) else "<eof>")[:200])
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description="R73 自举模块编译链验收")
    ap.add_argument("--seed", default=os.path.join(ROOT, "build", "seed", "seed"))
    ap.add_argument("--stage0", default=os.path.join(ROOT, "build", "lead", "pyadamas"))
    ap.add_argument("--cases", default=os.path.join(ROOT, "tests", "run"))
    ap.add_argument("--from-matrix", default="",
                    help="R72 matrix.json（取 pa_link_fail_files 为候选）")
    ap.add_argument("--work", default=os.path.join(ROOT, "build", "selfhost-module-e2e"))
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--scan-cap", type=int, default=0)
    ap.add_argument("--min-pass", type=int, default=20)
    ap.add_argument("--json", default="")
    ap.add_argument("--check-table", action="store_true")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args(argv)

    seed = os.path.abspath(args.seed)
    stage0 = os.path.abspath(args.stage0)
    cases_dir = os.path.abspath(args.cases)
    for what, p in (("seed", seed), ("stage0", stage0)):
        if not os.access(p, os.X_OK):
            sys.stderr.write("selfhost_module_e2e: " + what + " 不可执行: " + p + chr(10))
            return 2
    if not os.path.isdir(cases_dir):
        sys.stderr.write("selfhost_module_e2e: 语料目录不存在: " + cases_dir + chr(10))
        return 2
    work = os.path.abspath(args.work)
    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)
    os.makedirs(os.path.join(work, "tmp"), exist_ok=True)
    env = base_env(work)

    T0 = time.time()
    print("selfhost_module_e2e: seed=" + seed)
    print("                     stage0=" + stage0)
                     
    table = None
    if args.check_table:
        table = check_table()
        print("[table] CLI_MOD_TABLE vs modules.cpp: cpp=" + str(table["cpp"]) +
              " py=" + str(table["py"]) + " ok=" + str(table["ok"]))
        if not table["ok"]:
            print("  only_cpp=" + repr(table["only_cpp"][:8]))
            print("  only_py=" + repr(table["only_py"][:8]))

    names = None
    matrix_path = args.from_matrix
    if matrix_path == "" :
        d = os.path.join(ROOT, "build", "r72-fallback", "matrix.json")
        if os.path.isfile(d):
            matrix_path = d
    if matrix_path != "" and os.path.isfile(matrix_path):
        names, _matrix = candidate_from_matrix(matrix_path)
        print("[candidates] from matrix: " + matrix_path + " -> " + str(len(names)))
    else:
        print("[candidates] 扫描语料（seed canonical 接受且含模块符号）...")
        names = scan_candidates(seed, cases_dir, env, args.jobs, args.scan_cap)
        print("[candidates] scanned -> " + str(len(names)))
    if not names:
        sys.stderr.write("selfhost_module_e2e: 没有候选用例" + chr(10))
        return 2

    def task(name):
        return eval_one(name, cases_dir, seed, stage0, work, env)

    recs = []
    done = [0]
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for r in ex.map(task, names):
            recs.append(r)
            done[0] += 1
            if done[0] % 10 == 0 or done[0] == len(names):
                print("[run] %d/%d" % (done[0], len(names)))
    recs.sort(key=lambda r: r["file"])
    ok = [r for r in recs if r["status"] == "parity_ok"]
    div = [r for r in recs if r["status"] == "divergence"]
    unsup = [r for r in recs if r["status"] == "unsupported"]
    fails = [r for r in recs if r["status"] in ("build_fail", "ref_fail")]
    elapsed = round(time.time() - T0, 1)
    summary = dict(candidates=len(recs), parity_ok=len(ok), divergences=len(div),
                   unsupported=len(unsup), process_fail=len(fails), elapsed_s=elapsed)
    out = dict(schema="r73-selfhost-module-e2e/1",
               seed=dict(path=seed, sha16=sha16_file(seed), bytes=os.path.getsize(seed)),
               stage0=dict(path=stage0, sha16=sha16_file(stage0)),
               matrix=matrix_path, table=table, summary=summary, cases=recs)
    if args.json:
        write_json(os.path.abspath(args.json), out)
    print("")
    print("selfhost_module_e2e: candidates=" + str(len(recs)) +
          " parity_ok=" + str(len(ok)) + "/" + str(args.min_pass) +
          " divergences=" + str(len(div)) +
          " unsupported=" + str(len(unsup)) +
          " process_fail=" + str(len(fails)) +
          " " + str(elapsed) + "s")
    for r in fails:
        print("  FAIL[" + r["status"] + "] " + r["file"] + " :: " + r["build_err"])
    for r in div:
        fd = r.get("first_diff") or {}
        print("  DIVERGE " + r["file"] + " rc=" + str(r["pa_rc"]) + "/" + str(r["s0_rc"]) +
              " first_diff=L" + str(fd.get("line", "?")) +
              " s0=" + repr(fd.get("s0", "")) + " pa=" + repr(fd.get("pa", "")))
    okflag = (len(ok) >= args.min_pass and len(fails) == 0 and
              (table is None or table["ok"]))
    if okflag:
        print("RESULT: OK（" + str(len(ok)) + " 例原「接受但链接失败」用例经自举 build+run " +
              "与 C++ stage0 逐字节一致；模块链 fail-closed 回退 " + str(len(unsup)) + " 例）")
        return 0
    why: list[str] = []
    if len(ok) < args.min_pass:
        why.append("parity_ok=" + str(len(ok)) + " < " + str(args.min_pass))
    if len(fails) > 0:
        why.append("process_fail=" + str(len(fails)))
    if table is not None and not table["ok"]:
        why.append("module table drift")
    print("RESULT: FAIL（" + "；".join(why) + "）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
