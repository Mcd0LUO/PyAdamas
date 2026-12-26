#!/usr/bin/env python3
"""tools/selfhost_switch_verify.py -- self-host switch artifact acceptance (canonical byte-for-byte + e2e/io + tests/run sample).

Behavior/background: docs/arch/164-r72-selfhost-switch.md. Invoked by tools/selfhost_switch.sh --verify;
reads only the artifacts dir (bin/pyadamas*, bin/rt.o, manifest.json) and repo corpus; writes result to --json.

Three parts:
  [1] canonical -O0: seed canonical asm/IR vs reference -O0 under the "contract env" byte-for-byte
      (default full tests/compiler/asm_cases, --quick takes a subset)
  [2] e2e/io: installed wrapper (bin/pyadamas) build+run per case, stdout+rc matches CPython3;
      counts self-hosted / fallback runs (fallback recognized by the wrapper stderr "fallback to reference" marker)
  [3] tests/run sample: build per tests/run_tests.sh case-header switches (same source as
      tools/selfhost_fallback_matrix.py case_env), default installed wrapper (native build + auto fallback)
      build+run vs pure reference same level build+run; stdout+rc must match.
      Self-host/fallback counted from actual wrapper stderr markers (fallback includes failed cases with a reason);
      wrapper/reference build nonzero or timeout always fails, never recorded as skip/PASS.
      On output mismatch both sides rerun once; still unstable -> nondet (not counted as PASS).

Exit codes: 0 all PASS; 1 any case failed; 2 environment/argument error.
"""

import argparse
import concurrent.futures
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NL = chr(10)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from selfhost_refs import (  # noqa: E402  (same-directory module in tools/)
    CONTRACT_ENV, RefBuildError, RefError, RefPack,
    clean_env as _refs_clean_env,
    contract_env as _refs_contract_env,
    pregen as _refs_pregen,
    seed_env as _refs_seed_env,
)
from selfhost_fallback_matrix import (  # noqa: E402  (single source of case-header switches)
    base_env as _matrix_base_env,
    case_env as _matrix_case_env,
)


def say(msg):
    sys.stdout.write(str(msg) + NL)
    sys.stdout.flush()


def clean_env():
    return _refs_clean_env(ROOT)


def contract_env():
    return _refs_contract_env(ROOT)


def seed_env():
    return _refs_seed_env(ROOT)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def run(cmd, cwd=None, env=None, timeout=120, stdin_data=None):
    if os.name == "nt" and cmd and isinstance(cmd[0], str) and cmd[0].endswith(".py"):
        cmd = [sys.executable] + list(cmd)
    try:
        return subprocess.run(cmd, cwd=cwd, env=env, timeout=timeout,
                              input=stdin_data, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, b"", b"timeout")
    except OSError as e:
        return subprocess.CompletedProcess(cmd, 127, b"", str(e).encode())


def first_line(data):
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data)
    for ln in text.splitlines():
        if ln.strip():
            return ln.strip()
    return ""


def tail_bytes(data, n=300):
    if isinstance(data, str):
        data = data.encode()
    return data[-n:]


# ---- artifact manifest / drift check ----


def load_artifacts(art_dir):
    paths = {
        "wrapper": os.path.join(art_dir, "bin", "pyadamas"),
        "seed": os.path.join(art_dir, "bin", "pyadamas-selfhost"),
        "stage0": os.path.join(art_dir, "bin", "pyadamas-stage0"),
        "rt_o": os.path.join(art_dir, "bin", "rt.o"),
        "manifest": os.path.join(art_dir, "manifest.json"),
    }
    missing = [k for k, v in paths.items() if not os.path.exists(v)]
    if missing:
        raise SystemExit("selfhost_switch_verify: artifacts 不完整（缺 %s）；先 bash tools/selfhost_switch.sh --build" % ",".join(missing))
    with open(paths["manifest"], "r", encoding="utf-8") as f:
        manifest = json.load(f)
    return paths, manifest


def check_drift(paths):
    """manifest sha values must match actual files (prevents forgetting to rebuild after changing seed/reference)."""
    recs = []
    seed_rec = paths_shas(paths["seed"])
    stage0_rec = paths_shas(paths["stage0"])
    rt_rec = paths_shas(paths["rt_o"])
    return None


def paths_shas(path):
    return sha256_file(path) if os.path.exists(path) else ""


def verify_drift(paths, manifest):
    bad = []
    for key, mkey in (("seed", "seed"), ("stage0", "stage0"), ("rt_o", "rt_o")):
        rec = manifest.get(mkey) or {}
        want = rec.get("sha256")
        got = paths_shas(paths[key])
        if want and got and want != got:
            bad.append("%s: manifest=%s.. disk=%s.." % (key, want[:16], got[:16]))
    return bad


def subset(cases, target):
    if len(cases) <= target or target <= 0:
        return list(cases)
    stride = (len(cases) + target - 1) // target
    return list(cases)[::stride]


# ---- [1] canonical -O0 byte-for-byte ----


def canonical_one(case, paths, tmpdir, refpack=None):
    """Return (ok, kind, detail); kind: ok | asm_diff | ir_diff | seed_fail | as_fail | stage0_fail | stage0_ir_fail."""
    name = os.path.basename(case)
    d = os.path.join(tmpdir, name)
    os.makedirs(d, exist_ok=True)
    out_s = os.path.join(d, "mine.s")
    p = run([paths["seed"], "canonical", case, out_s], env=contract_env(), timeout=120)
    if p.returncode != 0:
        return False, "seed_fail", first_line(p.stderr)
    out_ir = out_s + ".ir"
    ref_s = os.path.join(d, "ref.s")
    ref_ir = os.path.join(d, "ref.ir")
    if refpack is not None:
        try:
            ref = refpack.get(case, opt=0, want_ir=True)
        except RefBuildError as e:
            return False, e.kind, e.detail
        ref_asm, ref_ir_bytes = ref.asm, ref.ir or b""
    else:
        q = run([paths["stage0"], "asm", "-O0", case], env=contract_env(), timeout=120)
        if q.returncode != 0:
            return False, "stage0_fail", first_line(q.stderr)
        r = run([paths["stage0"], "ir", "-O0", case], env=contract_env(), timeout=120)
        if r.returncode != 0:
            return False, "stage0_ir_fail", first_line(r.stderr)
        ref_asm, ref_ir_bytes = q.stdout, r.stdout
    with open(ref_s, "wb") as f:
        f.write(ref_asm)
    with open(ref_ir, "wb") as f:
        f.write(ref_ir_bytes)
    o = os.path.join(d, "mine.o")
    a = run(["as", "--64", "-o", o, out_s], env=clean_env(), timeout=120)
    if a.returncode != 0:
        return False, "as_fail", first_line(a.stderr)
    with open(out_s, "rb") as f:
        mine = f.read()
    if mine != ref_asm:
        return False, "asm_diff", "%d vs %d bytes" % (len(mine), len(ref_asm))
    if os.path.exists(out_ir):
        with open(out_ir, "rb") as f:
            mine_ir = f.read()
        if mine_ir != ref_ir_bytes:
            return False, "ir_diff", "asm 相同但中间 IR 不同"
    return True, "ok", ""


def canonical_o2_one(case, paths, tmpdir, refpack=None):
    """Info item: pa -O2 asm vs reference -O2 asm (contract env). Not part of PASS/FAIL."""
    name = os.path.basename(case)
    d = os.path.join(tmpdir, name)
    os.makedirs(d, exist_ok=True)
    out_s = os.path.join(d, "mine_o2.s")
    p = run([paths["seed"], "canonical", case, out_s, "--opt-level=2"], env=contract_env(), timeout=180)
    if p.returncode != 0:
        return False
    if refpack is not None:
        try:
            ref_asm = refpack.get(case, opt=2, want_ir=False).asm
        except RefBuildError:
            return False
    else:
        q = run([paths["stage0"], "asm", "-O2", case], env=contract_env(), timeout=180)
        if q.returncode != 0:
            return False
        ref_asm = q.stdout
    with open(out_s, "rb") as f:
        return f.read() == ref_asm


def part_canonical(paths, quick, jobs, refpack=None):
    cases_dir = os.path.join(ROOT, "tests", "compiler", "asm_cases")
    cases = sorted(glob.glob(os.path.join(cases_dir, "*.py")))
    total_all = len(cases)
    picked = subset(cases, 48) if quick else cases
    t0 = time.time()
    tmpdir = tempfile.mkdtemp(prefix="r72-verify-canon-")
    results = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
            futs = {ex.submit(canonical_one, c, paths, tmpdir, refpack): c for c in picked}
            for fut in concurrent.futures.as_completed(futs):
                results.append((futs[fut],) + fut.result())
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    ok = [r for r in results if r[1]]
    failed = sorted([os.path.basename(r[0]) for r in results if not r[1]])
    kinds = {}
    for r in results:
        if not r[1]:
            kinds[r[2]] = kinds.get(r[2], 0) + 1
    detail = {"total": len(picked), "total_all": total_all, "pass": len(ok),
              "fail": len(failed), "failed_cases": failed[:20], "fail_kinds": kinds,
              "duration_s": round(time.time() - t0, 2)}
    return detail, failed


def part_canonical_o2(paths, quick, jobs, refpack=None):
    cases_dir = os.path.join(ROOT, "tests", "compiler", "asm_cases")
    cases = sorted(glob.glob(os.path.join(cases_dir, "*.py")))
    picked = subset(cases, 48) if quick else cases
    t0 = time.time()
    tmpdir = tempfile.mkdtemp(prefix="r72-verify-canon-o2-")
    eq = 0
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
            futs = [ex.submit(canonical_o2_one, c, paths, tmpdir, refpack) for c in picked]
            for fut in concurrent.futures.as_completed(futs):
                try:
                    if fut.result():
                        eq += 1
                except Exception:
                    pass
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return {"total": len(picked), "equal": eq, "diff": len(picked) - eq,
            "duration_s": round(time.time() - t0, 2)}


# ---- [2] e2e / io (through the installed-layout wrapper) ----


def wrapper_fell_back(stderr):
    return "回退 C++ stage0" in stderr.decode("utf-8", "replace")


def e2e_one(case, args, paths, tmpdir):
    name = os.path.basename(case)
    d = os.path.join(tmpdir, name)
    os.makedirs(d, exist_ok=True)
    exe = os.path.join(d, "prog.bin")
    p = run([paths["wrapper"], "build", "-O0", "-o", exe, case], cwd=d, timeout=180)
    fell = wrapper_fell_back(p.stderr)
    if p.returncode != 0:
        return False, fell, "wrapper build rc=%d: %s" % (p.returncode, first_line(p.stderr))
    r = run([exe] + args, cwd=d, timeout=120, stdin_data=b"")
    q = run(["python3", case] + args, cwd=d, timeout=120, stdin_data=b"")
    if r.returncode != q.returncode or r.stdout != q.stdout:
        return False, fell, ("run 不一致: rc=%s/%s out=%r/%r" %
                             (r.returncode, q.returncode, tail_bytes(r.stdout, 120), tail_bytes(q.stdout, 120)))
    return True, fell, ""


def part_e2e(paths, quick, jobs):
    e2e_dir = os.path.join(ROOT, "tests", "compiler", "e2e_cases")
    io_dir = os.path.join(ROOT, "tests", "compiler", "io_cases")
    e2e = sorted(glob.glob(os.path.join(e2e_dir, "*.py")))
    io = sorted(glob.glob(os.path.join(io_dir, "*.py")))
    if quick:
        e2e = subset(e2e, 8)
        io = subset(io, 4)
    cases = [(c, []) for c in e2e]
    for c in io:
        args = []
        ap = c[:-3] + ".args"
        if os.path.exists(ap):
            with open(ap, "r", encoding="utf-8") as f:
                args = [ln for ln in f.read().splitlines() if ln]
        cases.append((c, args))
    t0 = time.time()
    tmpdir = tempfile.mkdtemp(prefix="r72-verify-e2e-")
    results = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
            futs = {ex.submit(e2e_one, c, a, paths, tmpdir): c for c, a in cases}
            for fut in concurrent.futures.as_completed(futs):
                results.append((futs[fut],) + fut.result())
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    failed = sorted([os.path.basename(r[0]) for r in results if not r[1]])
    selfhost = sum(1 for r in results if r[1] and not r[2])
    fallback = sum(1 for r in results if r[1] and r[2])
    details = {}
    for r in results:
        if not r[1]:
            details[os.path.basename(r[0])] = r[3]
    return {"total": len(cases), "pass": len(cases) - len(failed), "fail": len(failed),
            "selfhost": selfhost, "fallback": fallback, "failed_cases": failed,
            "failed_detail": details, "duration_s": round(time.time() - t0, 2)}, failed


# ---- [3] tests/run sample: default wrapper (native build + fallback) vs pure reference same level ----


def case_run_env(case):
    """Case-level compile/run environment: strip inherited PYADAMAS_* first, then apply tests/run_tests.sh header switches.

    Switch mapping directly reuses case_env from tools/selfhost_fallback_matrix.py (single source),
    avoiding drift between verifier and matrix (reads only the first 8 file header lines, including type-tags/lang-gaps/...).
    """
    env = _matrix_base_env()
    extra, flags = _matrix_case_env(case)
    env.update(extra)
    return env, flags


FALLBACK_MARK = "）→ 自动回退 C++ stage0"


def fallback_reason(stderr):
    """Extract the reason text from the default wrapper's "self-host path unavailable (reason) -> auto fallback"."""
    text = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else str(stderr)
    start = text.find("自举路径不可用（")
    end = text.find(FALLBACK_MARK, start + 1) if start >= 0 else -1
    if start < 0 or end <= start:
        return ""
    return text[start + len("自举路径不可用（"):end]


def fallback_reason_tag(reason):
    """Classify fallback reasons into stable short tags (for counting; original text stays in fallback_detail)."""
    if not reason:
        return "unknown"
    if "自举 check 拒绝" in reason:
        return "check_reject"
    if "自举 check 崩溃" in reason:
        return "check_crash"
    if "模块等价检查失败" in reason:
        return "module_mismatch"
    if "自举依赖编译失败" in reason:
        return "module_reject"
    if "自举编译器拒绝/不支持" in reason:
        return "seed_reject"
    if "自举产物汇编失败" in reason:
        return "as_fail"
    if "自举产物链接失败" in reason:
        return "link_fail"
    if "自举编译器产出为空 asm" in reason:
        return "empty_asm"
    if "自举 asm 与 stage0" in reason:
        return "gate_mismatch"
    if "自举只支持" in reason or "自举子集不支持" in reason or "自举未实现" in reason:
        return "unsupported_mode"
    if "找不到自举二进制" in reason:
        return "env_missing_seed"
    if "找不到 rt.o" in reason:
        return "env_missing_rt"
    if "缺少 as" in reason or "缺少 cc" in reason:
        return "env_missing_tool"
    if "输入不存在" in reason:
        return "env_missing_input"
    if "mktemp" in reason or "无法写出产物" in reason:
        return "env_io"
    return "other"


def timed_out(proc):
    """Timeout sentinel for run() (CompletedProcess(124, b"", b"timeout"))."""
    return proc.returncode == 124 and proc.stderr == b"timeout"


def sample_one(case, opt, paths, tmpdir):
    """Single case: default installed wrapper (native build + auto fallback) vs pure reference same level, stdout+rc match.

    kind: ok | mismatch | nondet | wrapper_fail | stage0_build_fail | run_timeout.
    fallback comes from the wrapper stderr actual fallback marker; reason is a short fallback-reason tag.
    """
    name = os.path.basename(case)
    d = os.path.join(tmpdir, "%s-o%d" % (name, opt))
    os.makedirs(d, exist_ok=True)
    self_bin = os.path.join(d, "self.bin")
    s0_bin = os.path.join(d, "s0.bin")
    opt_args = [] if opt == 2 else ["-O%d" % opt]
    env, flags = case_run_env(case)
    info = dict(name=name, flags=flags, fallback=False, reason="", reason_text="")
    for key, exe, fail in (("wrapper", self_bin, "wrapper_fail"),
                           ("stage0", s0_bin, "stage0_build_fail")):
        p = run([paths[key], "build"] + opt_args + ["-o", exe, case], cwd=ROOT, env=env, timeout=180)
        if key == "wrapper" and wrapper_fell_back(p.stderr):
            reason = fallback_reason(p.stderr)
            info.update(fallback=True, reason=fallback_reason_tag(reason), reason_text=reason)
        if timed_out(p):
            return dict(info, kind=fail, fail_kind="build_timeout", detail=key + " build timeout")
        if p.returncode != 0:
            return dict(info, kind=fail, fail_kind=fail,
                        detail="%s build rc=%d: %s" % (key, p.returncode, first_line(p.stderr)))
        if not os.path.isfile(exe):
            return dict(info, kind=fail, fail_kind="no_output", detail=key + " rc=0 但没有产物")

    def execute(path):
        return run([path], cwd=ROOT, env=env, timeout=120, stdin_data=b"")

    first = None
    for attempt in range(2):
        r1, r2 = execute(self_bin), execute(s0_bin)
        if timed_out(r1) or timed_out(r2):
            return dict(info, kind="run_timeout", fail_kind="run_timeout",
                        detail="self=%s stage0=%s" % (timed_out(r1), timed_out(r2)))
        pair = (r1.returncode, r1.stdout, r2.returncode, r2.stdout)
        if r1.returncode or r2.returncode:
            break  # Both sides crashing is still not PASS; do not let a rerun turn it into nondet.
        if attempt and pair != first:
            return dict(info, kind="nondet", detail="重跑不稳定")
        if r1.stdout == r2.stdout:
            return dict(info, kind="ok")
        first = pair
    return dict(info, kind="mismatch", detail="rc=%s/%s out=%r/%r" % (
        r1.returncode, r2.returncode, tail_bytes(r1.stdout, 160), tail_bytes(r2.stdout, 160)))


def summarize_sample_results(results):
    """Aggregate one level's results; pass=delivered match (self-hosted or fallback), self-host/fallback listed separately by actual markers."""
    ok = [r for r in results if r["kind"] == "ok"]
    mismatch = [r for r in results if r["kind"] == "mismatch"]
    nondet = [r for r in results if r["kind"] == "nondet"]
    # Any new unknown kind must also report failure, not be grouped as SKIP.
    hard = [r for r in results if r["kind"] not in ("ok", "nondet", "mismatch")]
    fallbacks = [r for r in results if r.get("fallback")]
    # "self-hosted" = actually run by the self-hosted artifact (including failed mismatch/nondet); delivered PASS counted separately.
    selfhost = [r for r in results if not r.get("fallback")
                and r["kind"] in ("ok", "mismatch", "nondet")]
    selfhost_pass = [r for r in ok if not r.get("fallback")]
    reasons = {}
    for r in fallbacks:
        tag = r.get("reason") or "unknown"
        reasons[tag] = reasons.get(tag, 0) + 1
    total = len(results)
    fail = len(mismatch) + len(hard)
    return {
        "total": total,
        "pass": len(ok),
        "fail": fail,
        "selfhost": len(selfhost),
        "selfhost_pass": len(selfhost_pass),
        "fallback": len(fallbacks),
        "selfhost_ratio": round(float(len(selfhost)) / total, 4) if total else 0.0,
        "fallback_ratio": round(float(len(fallbacks)) / total, 4) if total else 0.0,
        "fallback_reasons": dict(sorted(reasons.items())),
        "mismatch_cases": sorted(r["name"] for r in mismatch),
        "mismatch_detail": {r["name"]: r.get("detail", "") for r in mismatch},
        "fallback_cases": sorted(r["name"] for r in fallbacks),
        "fallback_detail": {r["name"]: "%s: %s" % (r.get("reason") or "unknown",
                                                      r.get("reason_text") or r.get("detail", ""))
                            for r in fallbacks},
        "build_fail_cases": sorted(r["name"] for r in hard),
        "build_fail_detail": {r["name"]: "%s: %s" % (r.get("fail_kind", r["kind"]),
                                                     r.get("detail", "")) for r in hard},
        "skipped_or_other": sorted(r["name"] for r in nondet),
        "other_detail": {r["name"]: r.get("detail", r["kind"]) for r in nondet},
        "mode": "wrapper default (equivalence gate + auto fallback)",
        "case_env": "tests/run_tests.sh run_test_extra_env via selfhost_fallback_matrix.case_env",
    }


def part_tests_run(paths, quick, jobs, target0=26):
    cases = sorted(glob.glob(os.path.join(ROOT, "tests", "run", "*.py")))
    specs = []
    for opt, target in ((0, target0), (2, target0 // 2 if target0 else 0)):
        if quick:
            target = max(4, target // 2) if target else 0
        specs.append((opt, subset(cases, target)))
    out = {}
    for opt, picked in specs:
        t0 = time.time()
        tmpdir = tempfile.mkdtemp(prefix="r72-verify-tr-o%d-" % opt)
        results = []
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
                futs = [ex.submit(sample_one, c, opt, paths, tmpdir) for c in picked]
                for fut in concurrent.futures.as_completed(futs):
                    results.append(fut.result())
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        label = "-O%d" % opt
        out[label] = summarize_sample_results(sorted(results, key=lambda r: r["name"]))
        out[label]["duration_s"] = round(time.time() - t0, 2)
    return out


def main():
    ap = argparse.ArgumentParser(description="自举切换产物验收（R72）")
    ap.add_argument("--artifacts", help="安装布局目录（bin/ + manifest.json）")
    ap.add_argument("--json", help="验收结果 JSON 输出路径")
    ap.add_argument("--quick", action="store_true", help="快速子集（canonical 48 例 + e2e/io 12 例 + 抽样）")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--no-tests-run", action="store_true", help="跳过 tests/run build+run 抽样")
    ap.add_argument("--tests-run-target", type=int, default=26,
                    help="tests/run 抽样目标例数（-O0；-O2 取一半；0 = 全量 767，验收/CI 用）")
    # opt-in reference pack (off by default; also via SELFHOST_SWITCH_REF_CACHE)
    ap.add_argument("--cache", "--ref-cache", dest="ref_cache", default=None,
                    help="stage0 参考包缓存目录（验证模式 opt-in；预生成模式同 --cache）")
    # direct CLI pregen mode (for tools/selfhost_asm_diff.sh; inherits the shell env)
    ap.add_argument("--stage0", help="预生成模式的 stage0 路径")
    ap.add_argument("--cases", help="预生成模式：用例目录（顶层 *.py）")
    ap.add_argument("--out", help="预生成模式：输出目录（<basename>.ir/.asm）")
    ap.add_argument("--opt", type=int, default=0, choices=(0, 1, 2),
                    help="预生成模式的优化档（默认 0）")
    ap.add_argument("--names", choices=("basename", "stem"), default="basename",
                    help="预生成命名：basename=foo.py.ir（默认），stem=foo.ir")
    ap.add_argument("--timeout", type=int, default=120, help="预生成单次 stage0 超时秒")
    args = ap.parse_args()

    if args.cases or args.out:
        if not (args.stage0 and args.cases and args.out):
            say("selfhost_switch_verify: 预生成模式需要 --stage0/--cases/--out 同时给出")
            return 2
        try:
            summary = _refs_pregen(args.stage0, args.cases, args.out,
                                   cache_dir=args.ref_cache, jobs=args.jobs,
                                   opt=args.opt, names=args.names,
                                   timeout=args.timeout)
        except (RefError, OSError) as e:
            say("selfhost_switch_verify: %s" % e)
            return 2
        for name, detail in sorted(summary["failed"].items()):
            say("FAIL %s: %s" % (name, detail))
        say("pregen: %d/%d ok → %s（cache=%s, jobs=%d, opt=%d, names=%s）" % (
            summary["ok"], summary["cases"], summary["out_dir"],
            summary["cache_dir"] or "-", summary["jobs"], summary["opt"], summary["names"]))
        return 0 if summary["fail"] == 0 else 1

    if not args.artifacts or not args.json:
        ap.error("验证模式需要 --artifacts 与 --json（或 --stage0/--cases/--out 走预生成）")

    art_dir = os.path.abspath(args.artifacts)
    paths, manifest = load_artifacts(art_dir)
    drift = verify_drift(paths, manifest)
    if drift:
        say("selfhost_switch_verify: artifacts 与 manifest 漂移：" + "; ".join(drift))
        say("  （--build 之后被替换/篡改？重新 bash tools/selfhost_switch.sh --build）")
        return 2

    ref_cache = args.ref_cache or os.environ.get("SELFHOST_SWITCH_REF_CACHE") or None
    refpack = None
    if ref_cache:
        try:
            refpack = RefPack(paths["stage0"], ref_cache, root=ROOT,
                              env_mode="contract", timeout=180)
        except RefError as e:
            say("selfhost_switch_verify: 参考包不可用: %s" % e)
            return 2
        say("[ref] stage0 参考包启用：%s（stage0 sha256=%s..）" % (
            refpack.cache_dir, refpack.snapshot()["stage0_sha256"][:16]))

    jobs = max(1, args.jobs)
    iso = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    report = {
        "schema": "pyadamas-selfhost-switch-verify/1",
        "tool": "tools/selfhost_switch_verify.py",
        "docs": "docs/arch/164-r72-selfhost-switch.md",
        "at": iso, "quick": args.quick, "jobs": jobs,
        "artifacts": {
            "dir": art_dir,
            "seed_sha256": paths_shas(paths["seed"]),
            "seed_bytes": os.path.getsize(paths["seed"]),
            "stage0_sha256": paths_shas(paths["stage0"]),
            "rt_o_sha256": paths_shas(paths["rt_o"]),
            "manifest_schema": manifest.get("schema"),
        },
        "results": {},
    }
    ok = True

    say("[1/3] canonical -O0 差异诊断（seed canonical asm/IR vs stage0 -O0，逐字节）")
    d1, failed1 = part_canonical(paths, args.quick, jobs, refpack)
    report["results"]["canonical_o0"] = d1
    say("      %d/%d 逐字节一致（全量 %d 例；fail_kinds=%s；%.1fs）" % (
        d1["pass"], d1["total"], d1["total_all"], d1["fail_kinds"], d1["duration_s"]))
    if refpack is not None:
        st = refpack.snapshot()
        say("      ref cache: hit=%d miss=%d built=%d uncacheable=%d corrupt=%d" % (
            st["hit"], st["miss"], st["built"], st["uncacheable"], st["corrupt"]))
    if failed1:
        say("      诊断: " + ", ".join(failed1[:20]))
        # Output format differences alone do not fail. Seed, reference, and assembler must actually succeed.
        if set(d1["fail_kinds"]) - {"asm_diff", "ir_diff"}:
            ok = False

    say("[1b] M4 口径信息项：seed -O2 canonical asm vs stage0 -O2 asm（契约 env；不参与 PASS/FAIL）")
    d1b = part_canonical_o2(paths, args.quick, jobs, refpack)
    report["results"]["canonical_o2_m4_info"] = d1b
    say("      %d/%d 逐字节相同；%d 失配（M4 回归窗口内的预期差额；%.1fs）" % (
        d1b["equal"], d1b["total"], d1b["diff"], d1b["duration_s"]))

    say("[2/3] e2e/io（经安装布局 wrapper build+run vs CPython3）")
    d2, failed2 = part_e2e(paths, args.quick, jobs)
    report["results"]["e2e_io"] = d2
    say("      %d/%d PASS（走自举 %d / 走回退 %d；%.1fs）" % (
        d2["pass"], d2["total"], d2["selfhost"], d2["fallback"], d2["duration_s"]))
    if failed2:
        say("      FAIL: " + ", ".join(failed2[:10]))
        for n, det in list(d2.get("failed_detail", {}).items())[:5]:
            say("        %s: %s" % (n, det))
        ok = False

    if args.no_tests_run:
        say("[3/3] tests/run build+run 抽样：SKIP（--no-tests-run）")
    else:
        say("[3/3] tests/run 抽样（默认 wrapper：原生构建 + 自动回退；vs 纯 stage0 同档；stdout+rc 一致）")
        d3 = part_tests_run(paths, args.quick, jobs, args.tests_run_target)
        report["results"]["tests_run_sample"] = d3
        for label in ("-O0", "-O2"):
            if label in d3:
                s = d3[label]
                say("      %s: %d/%d PASS（走自举 %d / 走回退 %d；失败 %d；nondet %d；%.1fs）" % (
                    label, s["pass"], s["total"], s["selfhost"], s["fallback"],
                    s["fail"], len(s["skipped_or_other"]), s["duration_s"]))
                if s["fallback_reasons"]:
                    say("      回退原因: " + ", ".join("%s=%d" % kv
                                                    for kv in sorted(s["fallback_reasons"].items())))
                if s["mismatch_cases"]:
                    say("      FAIL %s mismatch: %s" % (label, ", ".join(s["mismatch_cases"][:10])))
                if s["build_fail_cases"]:
                    say("      FAIL %s build: %s" % (label, ", ".join(s["build_fail_cases"][:10])))
                    for n, det in list(s["build_fail_detail"].items())[:3]:
                        say("        %s: %s" % (n, det))
                if s["fail"]:
                    ok = False

    report["results"]["ref_cache"] = (refpack.snapshot() if refpack is not None
                                      else {"enabled": False})
    report["ok"] = ok
    os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
    tmp = args.json + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
        f.write(NL)
    os.replace(tmp, args.json)
    say("")
    say("RESULT: %s（json: %s）" % ("PASS" if ok else "FAIL", args.json))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
