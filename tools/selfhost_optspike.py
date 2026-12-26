#!/usr/bin/env python3
# Verify opt-in --opt=fold pass for zero regression, IR/asm size deltas, and A/B output equivalence.
# Usage: python3 tools/selfhost_optspike.py [options]  (see --help)
# Exit codes: 0 pass, 1 mismatch/failure, 2 environment/build error.
import argparse
import concurrent.futures
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SELFHOST = os.path.join(ROOT, "src")
# Splice order comes from tools/selfhost_manifest.py (--emit compiler).
MANIFEST = os.path.join(ROOT, "tools", "selfhost_manifest.py")
SIMPLIFY_ENV = {
    "PYADAMAS_NO_RA": "1", "PYADAMAS_FWD_TEMP": "0", "PYADAMAS_SLOT_FWD": "0",
    "PYADAMAS_FWD_GLOBAL": "0", "PYADAMAS_CALL_LEA": "0", "PYADAMAS_INT_TESTFUSE": "0",
    "PYADAMAS_STG_FWD": "0", "PYADAMAS_LEN_CMP": "0", "PYADAMAS_IDX_FAST": "0",
    "PYADAMAS_RA_SLOTALIAS": "0", "PYADAMAS_EXIT_DEC_ELIDE": "0",
    "PYADAMAS_STR_INT_INLINE": "1", "PYADAMAS_I2S_RANGE": "0",
    # Enable .ir output explicitly for IR diffs.
    "CANON_IR_TEXT": "1",
}


def say(msg):
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


def run(cmd, cwd=None, timeout=60):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout,
                           env=dict(os.environ, **SIMPLIFY_ENV))
        return p.returncode, p.stdout, p.stderr
    except (subprocess.TimeoutExpired, OSError) as e:
        return 124, b"", str(e).encode()


def build_pa(stage0, work):
    src = os.path.join(work, "pa_compiler_src.py")
    p = subprocess.run([sys.executable, MANIFEST, "--emit", "compiler", "--abi-dir", work],
                       capture_output=True, timeout=300)
    if p.returncode != 0:
        say("[build] selfhost_manifest --emit compiler FAILED")
        say(p.stderr.decode("utf-8", "replace")[:2000])
        return None
    with open(src, "wb") as f:
        f.write(p.stdout)
    exe = os.path.join(work, "pa_compiler")
    rc, out, err = run([stage0, "build", "-O1", "-o", exe, src], timeout=600)
    if rc != 0:
        say("[build] pa_compiler build FAILED rc=%d" % rc)
        say(err.decode("utf-8", "replace")[:2000])
        return None
    say("[build] pa_compiler OK（selfhost_manifest --emit compiler，stage0=%s）" % stage0)
    return exe


def lines_of(path):
    try:
        with open(path, "rb") as f:
            return f.read().count(b"\n")
    except OSError:
        return 0


def inst_lines(path):
    n = 0
    try:
        with open(path, "r", errors="replace") as f:
            for ln in f:
                if ln.startswith("  ") and not ln.startswith("  slots:"):
                    n += 1
    except OSError:
        pass
    return n


def one_case(stage0, pa, rt, cases_dir, src, want_run=True, check_byte=True):
    name = os.path.splitext(os.path.basename(src))[0]
    r = {"name": name, "status": "ok"}
    base_s = os.path.join(pa["work"], name + ".base.s")
    opt_s = os.path.join(pa["work"], name + ".opt.s")
    ref_ir = os.path.join(pa["work"], name + ".ref.ir")
    ref_asm = os.path.join(pa["work"], name + ".ref.s")
    if check_byte:
        # Byte-exact zero-regression applies to asm_cases; corpus checks require acceptance and output equivalence.
        rc, out, err = run([stage0, "ir", "-O0", src], timeout=120)
        if rc != 0:
            r["status"] = "stage0-ir-fail"; return r
        open(ref_ir, "wb").write(out)
        rc, out, err = run([stage0, "asm", "-O0", src], timeout=120)
        if rc != 0:
            r["status"] = "stage0-asm-fail"; return r
        open(ref_asm, "wb").write(out)
    rc, out, err = run([pa["exe"], src, base_s, "--mode=canonical"], timeout=300)
    if rc != 0:
        r["status"] = "pa-base-fail"; r["err"] = err.decode("utf-8", "replace")[:200]; return r
    if check_byte:
        if open(base_s + ".ir", "rb").read() != open(ref_ir, "rb").read():
            r["status"] = "base-ir-diff"; return r
        if open(base_s, "rb").read() != open(ref_asm, "rb").read():
            r["status"] = "base-asm-diff"; return r
    rc, out, err = run([pa["exe"], src, opt_s, "--mode=canonical", "--opt=fold"], timeout=300)
    if rc != 0:
        r["status"] = "pa-opt-fail"; r["err"] = err.decode("utf-8", "replace")[:200]; return r
    rep = err.decode("utf-8", "replace").strip().splitlines()
    r["report"] = rep[-1] if rep else ""
    r["ir_base"] = lines_of(base_s + ".ir"); r["ir_opt"] = lines_of(opt_s + ".ir")
    r["inst_base"] = inst_lines(base_s + ".ir"); r["inst_opt"] = inst_lines(opt_s + ".ir")
    r["asm_base"] = lines_of(base_s); r["asm_opt"] = lines_of(opt_s)
    if not want_run:
        return r
    bins = {}
    for tag, sp in (("base", base_s), ("opt", opt_s)):
        o = os.path.join(pa["work"], name + "." + tag + ".o")
        b = os.path.join(pa["work"], name + "." + tag + ".bin")
        rc, _, err = run(["as", "--64", "-o", o, sp], timeout=120)
        if rc != 0:
            r["status"] = tag + "-as-fail"; return r
        rc, _, err = run(["cc", "-o", b, o, rt, "-lm", "-lpthread", "-ldl"], timeout=120)
        if rc != 0:
            r["status"] = tag + "-cc-fail"; return r
        bins[tag] = b
    def exe(binp):
        rc, out, err = run([binp], cwd=cases_dir, timeout=60)
        return rc, out
    brc, bout = exe(bins["base"])
    orc, oout = exe(bins["opt"])
    if brc == 124 or orc == 124:
        r["status"] = "run-timeout"; return r
    if bout != oout or brc != orc:
        r["status"] = "base-vs-opt-diff"; return r
    r["rc"] = (brc, orc)
    prc, pout, _ = run([sys.executable, src], cwd=cases_dir, timeout=60)
    r["py_same"] = (pout == oout)
    r["py_rc_same"] = (prc == orc)
    return r


def summarize(title, results):
    ok = [r for r in results if r["status"] == "ok"]
    bad = [r for r in results if r["status"] != "ok"]
    say("\n== %s ==" % title)
    say("cases=%d ok=%d fail=%d" % (len(results), len(ok), len(bad)))
    if bad:
        say("失败/跳过：")
        for r in bad[:20]:
            say("  %-40s %s %s" % (r["name"], r["status"], r.get("err", "")))
    ib = sum(r.get("ir_base", 0) for r in ok); io = sum(r.get("ir_opt", 0) for r in ok)
    cb = sum(r.get("inst_base", 0) for r in ok); co = sum(r.get("inst_opt", 0) for r in ok)
    ab = sum(r.get("asm_base", 0) for r in ok); ao = sum(r.get("asm_opt", 0) for r in ok)
    if ib:
        say("IR   行: %d -> %d (-%d, %.2f%%)" % (ib, io, ib - io, 100.0 * (ib - io) / ib))
        say("IR 指令: %d -> %d (-%d, %.2f%%)" % (cb, co, cb - co, 100.0 * (cb - co) / cb))
        say("ASM  行: %d -> %d (-%d, %.2f%%)" % (ab, ao, ab - ao, 100.0 * (ab - ao) / ab))
    if ok:
        say("stdout(未优化==优化): %d/%d；优化产物 stdout==CPython3: %d/%d" % (
            len(ok), len(ok), sum(1 for r in ok if r.get("py_same")), len(ok)))
    return len(bad) == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage0", default=os.environ.get("SELFHOST_OPTSPIKE_STAGE0") or os.environ.get("PYADAMAS_BIN"))
    ap.add_argument("--cases", default=os.path.join(ROOT, "tests", "compiler", "asm_cases"))
    ap.add_argument("--corpus", default=os.path.join(ROOT, "tests", "run"))
    ap.add_argument("--work", default="")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--no-corpus", action="store_true")
    a = ap.parse_args()
    stage0 = a.stage0 or os.path.join(ROOT, "build", "lead", "pyadamas")
    if not os.access(stage0, os.X_OK):
        say("stage0 不可执行：%s（用 --stage0 指定）" % stage0)
        return 2
    rt = os.path.join(os.path.dirname(stage0), "rt.o")
    if not os.path.exists(rt):
        say("找不到 rt.o：%s（应与 stage0 同目录）" % rt)
        return 2
    if not os.path.isdir(a.cases):
        say("用例目录不存在：%s" % a.cases)
        return 2
    work = a.work or tempfile.mkdtemp(prefix="optspike-")
    os.makedirs(work, exist_ok=True)
    say("[work] %s" % work)
    exe = build_pa(stage0, work)
    if not exe:
        return 2
    pa = {"exe": exe, "work": work}
    srcs = sorted(os.path.join(a.cases, f) for f in os.listdir(a.cases) if f.endswith(".py"))
    say("[A/B] asm_cases=%d（零回归 + 收益 + 语义）" % len(srcs))
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
        results = list(pool.map(lambda s: one_case(stage0, pa, rt, a.cases, s), srcs))
    all_ok = summarize("canonical %d 例（IR/asm 逐字节 + opt A/B）" % len(srcs), results)
    if not a.no_corpus and os.path.isdir(a.corpus):
        cfiles = sorted(os.path.join(a.corpus, f) for f in os.listdir(a.corpus) if f.endswith(".py"))
        say("\n[corpus] 扫描 %d 个 tests/run 用例的 canonical accepted 子集..." % len(cfiles))
        def accept(s):
            out = os.path.join(work, "acc_" + os.path.basename(s) + ".s")
            rc, _, _ = run([exe, s, out, "--mode=canonical"], timeout=300)
            return s if rc == 0 else None
        with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
            acc = [s for s in pool.map(accept, cfiles) if s]
        say("[corpus] canonical accepted: %d/%d" % (len(acc), len(cfiles)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
            cres = list(pool.map(lambda s: one_case(stage0, pa, rt, a.corpus, s, check_byte=False), acc))
        all_ok = summarize("tests/run 抽样 %d 例（opt A/B + CPython）" % len(acc), cres) and all_ok
    say("\nRESULT: %s" % ("PASS" if all_ok else "FAIL"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
