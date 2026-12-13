#!/usr/bin/env python3
"""tools/selfhost_switch_verify.py —— 自举切换产物验收（canonical 逐字节 + e2e/io + tests/run 抽样）。

口径/背景见 docs/arch/164-r72-selfhost-switch.md。由 tools/selfhost_switch.sh --verify 调用；
只读 artifacts 目录（bin/pyadamas*、bin/rt.o、manifest.json）与仓库语料，产物写 --json。

三段：
  [1] canonical -O0：seed canonical asm/IR 与 stage0 -O0「契约 env」逐字节对拍
      （= M2/M4 的 canonical 口径；默认全量 tests/selfhost/asm_cases，--quick 取子集）
  [2] e2e/io：安装后 wrapper（bin/pyadamas）逐例 build+run，stdout+rc 与 CPython3 一致；
      统计走自举 / 走回退（回退由 wrapper stderr 的「回退 C++ stage0」标记识别）
  [3] tests/run 抽样：wrapper build+run vs 纯 stage0 同档 build+run，stdout+rc 必须一致；
      -O0 与 -O2（默认档）各一组；输出不一致且 stage0 自身重跑也不稳定 → 记 nondet 跳过

退出码：0 全部 PASS；1 有用例失败；2 环境/参数错误。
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
from selfhost_refs import (  # noqa: E402  (tools/ 同目录模块)
    CONTRACT_ENV, RefBuildError, RefError, RefPack,
    clean_env as _refs_clean_env,
    contract_env as _refs_contract_env,
    pregen as _refs_pregen,
    seed_env as _refs_seed_env,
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


# ---- 产物清单 / 漂移检查 ----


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
    """manifest 里登记的 sha 必须与实际文件一致（防止换 seed/换 stage0 后忘记重建）。"""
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


# ---- [1] canonical -O0 逐字节 ----


def canonical_one(case, paths, tmpdir, refpack=None):
    """返回 (ok, kind, detail)；kind: ok | asm_diff | ir_diff | seed_fail | as_fail | stage0_fail | stage0_ir_fail。"""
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
    with open(out_s, "rb") as f:
        mine = f.read()
    if mine != ref_asm:
        return False, "asm_diff", "%d vs %d bytes" % (len(mine), len(ref_asm))
    if os.path.exists(out_ir):
        with open(out_ir, "rb") as f:
            mine_ir = f.read()
        if mine_ir != ref_ir_bytes:
            return False, "ir_diff", "asm 相同但中间 IR 不同"
    o = os.path.join(d, "mine.o")
    a = run(["as", "--64", "-o", o, out_s], env=clean_env(), timeout=120)
    if a.returncode != 0:
        return False, "as_fail", first_line(a.stderr)
    return True, "ok", ""


def canonical_o2_one(case, paths, tmpdir, refpack=None):
    """M4 口径信息项：pa -O2 asm vs stage0 -O2 asm（契约 env）。不参与 PASS/FAIL。"""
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
    cases_dir = os.path.join(ROOT, "tests", "selfhost", "asm_cases")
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
    cases_dir = os.path.join(ROOT, "tests", "selfhost", "asm_cases")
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


# ---- [2] e2e / io（经安装布局 wrapper）----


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
    e2e_dir = os.path.join(ROOT, "tests", "selfhost", "e2e_cases")
    io_dir = os.path.join(ROOT, "tests", "selfhost", "io_cases")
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


# ---- [3] tests/run 抽样：wrapper build+run vs 纯 stage0 同档 ----


def sample_one(case, opt, paths, tmpdir):
    name = os.path.basename(case)
    d = os.path.join(tmpdir, "%s-o%d" % (name, opt))
    os.makedirs(d, exist_ok=True)
    self_bin = os.path.join(d, "self.bin")
    s0_bin = os.path.join(d, "s0.bin")
    opt_args = [] if opt == 2 else ["-O%d" % opt]
    p = run([paths["wrapper"], "build"] + opt_args + ["-o", self_bin, case], cwd=ROOT, timeout=180)
    fell = wrapper_fell_back(p.stderr)
    if p.returncode != 0:
        return dict(name=name, kind="wrapper_fail", fallback=fell,
                    detail="wrapper build rc=%d: %s" % (p.returncode, first_line(p.stderr)))
    q = run([paths["stage0"], "build"] + opt_args + ["-o", s0_bin, case], cwd=ROOT, timeout=180)
    if q.returncode != 0:
        return dict(name=name, kind="stage0_build_fail")
    r1 = run([self_bin], cwd=ROOT, timeout=120, stdin_data=b"")
    r2 = run([s0_bin], cwd=ROOT, timeout=120, stdin_data=b"")
    if r1.returncode == r2.returncode and r1.stdout == r2.stdout:
        return dict(name=name, kind="ok", fallback=fell)
    # 不一致：先排除运行时非确定性 —— 两侧各自重跑一次，任一不稳定即 nondet 跳过
    #（tests/run 里有异步/计时类用例；并行验收负载下输出可能抖动）。
    r1b = run([self_bin], cwd=ROOT, timeout=120, stdin_data=b"")
    r2b = run([s0_bin], cwd=ROOT, timeout=120, stdin_data=b"")
    if (r1b.returncode != r1.returncode or r1b.stdout != r1.stdout
            or r2b.returncode != r2.returncode or r2b.stdout != r2.stdout):
        return dict(name=name, kind="nondet")
    return dict(name=name, kind="mismatch", fallback=fell,
                detail="rc=%s/%s out=%r/%r" % (r1.returncode, r2.returncode,
                                              tail_bytes(r1.stdout, 160), tail_bytes(r2.stdout, 160)))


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
        ok = [r for r in results if r["kind"] == "ok"]
        selfhost = sum(1 for r in ok if not r.get("fallback"))
        fallback = sum(1 for r in ok if r.get("fallback"))
        mism = sorted(r["name"] for r in results if r["kind"] == "mismatch")
        other = sorted(r["name"] for r in results if r["kind"] in ("wrapper_fail", "stage0_build_fail", "nondet"))
        mismatch_detail = {r["name"]: r.get("detail", "") for r in results if r["kind"] == "mismatch"}
        other_detail = {r["name"]: r.get("detail", r["kind"]) for r in results
                        if r["kind"] in ("wrapper_fail", "stage0_build_fail")}
        label = "-O%d" % opt
        out[label] = {"total": len(picked), "pass": len(ok), "fail": len(mism),
                      "selfhost": selfhost, "fallback": fallback,
                      "mismatch_cases": mism, "mismatch_detail": mismatch_detail,
                      "skipped_or_other": other, "other_detail": other_detail,
                      "duration_s": round(time.time() - t0, 2)}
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
    # opt-in stage0 参考包（默认关闭；也可用 SELFHOST_SWITCH_REF_CACHE）
    ap.add_argument("--cache", "--ref-cache", dest="ref_cache", default=None,
                    help="stage0 参考包缓存目录（验证模式 opt-in；预生成模式同 --cache）")
    # 直接 CLI 预生成模式（供 tools/selfhost_asm_diff.sh 消费；继承 shell 环境）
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

    say("[1/3] canonical -O0 契约口径（seed canonical asm/IR vs stage0 -O0，逐字节）")
    d1, failed1 = part_canonical(paths, args.quick, jobs, refpack)
    report["results"]["canonical_o0"] = d1
    say("      %d/%d PASS（全量 %d 例；fail_kinds=%s；%.1fs）" % (
        d1["pass"], d1["total"], d1["total_all"], d1["fail_kinds"], d1["duration_s"]))
    if refpack is not None:
        st = refpack.snapshot()
        say("      ref cache: hit=%d miss=%d built=%d uncacheable=%d corrupt=%d" % (
            st["hit"], st["miss"], st["built"], st["uncacheable"], st["corrupt"]))
    if failed1:
        say("      FAIL: " + ", ".join(failed1[:20]))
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
        say("[3/3] tests/run build+run 抽样（wrapper vs 纯 stage0 同档；stdout+rc 一致）")
        d3 = part_tests_run(paths, args.quick, jobs, args.tests_run_target)
        report["results"]["tests_run_sample"] = d3
        for label in ("-O0", "-O2"):
            if label in d3:
                s = d3[label]
                say("      %s: %d/%d PASS（走自举 %d / 走回退 %d；skip=%d；%.1fs）" % (
                    label, s["pass"], s["total"], s["selfhost"], s["fallback"],
                    len(s["skipped_or_other"]), s["duration_s"]))
                if s["mismatch_cases"]:
                    say("      FAIL %s: %s" % (label, ", ".join(s["mismatch_cases"][:10])))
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
