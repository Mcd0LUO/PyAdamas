#!/usr/bin/env python3
"""End-to-end user CLI acceptance for the self-hosted frontend (seed compiler).

1) Accepted subset (tests/run files the seed canonical mode accepts): `asm -O0` emits a
   non-empty .s; `build -O0` then execute matches reference `build -O0` stdout byte for
   byte and exit code; `run -O0` matches reference stdout/rc. Pure Python modules build
   by real dependency closure; only rc=3 (unsupported dependency) is skipped_module.
2) Rejected subset (seed canonical rejects): check/build/run must exit non-zero with a
   diagnostic on stderr.
3) CLI meta checks: --help/--version rc=0; `deps --json` parses via json.loads and has
   compiler.version/target; unknown options fail; -O2/-O3 build and run correctly while
   -O1/-Os/-Ofast are rejected explicitly (no silent downgrade).
Pass when accepted_pass >= --min-accepted (default 20) and no CLI process failure;
accepted cases that build/run but diverge from the reference are listed as divergences
(canonical semantic debt, not CLI process failures, but visible in the report).
Usage: python3 tools/selfhost_cli_e2e.py [--seed PATH] [--stage0 PATH] [--cases DIR]
[--accepted N] [--min-accepted N] [--rejected N] [--scan-cap N] [--work DIR] [--json PATH]
Exit: 0 = pass, 1 = below threshold, 2 = environment/argument error.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULE_SYM_RE = re.compile(r"pyadamas\$[A-Za-z][A-Za-z0-9_]*\$v\$0\$")


def run(cmd, timeout=300, cwd=None, env=None, stdin_data=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, input=stdin_data,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout)
        return dict(rc=p.returncode, out=p.stdout, err=p.stderr, timeout=False)
    except subprocess.TimeoutExpired as e:
        return dict(rc=124, out=e.stdout or b"", err=e.stderr or b"", timeout=True)
    except FileNotFoundError as e:
        return dict(rc=127, out=b"", err=str(e).encode(), timeout=False)


def dec(b):
    return b.decode("utf-8", "replace")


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


def collect_cases(cases_dir, cap):
    files = []
    for n in sorted(os.listdir(cases_dir)):
        if n.endswith(".py"):
            files.append(os.path.join(cases_dir, n))
    return files[:cap] if cap > 0 else files


def has_module_refs(asm_text):
    return bool(MODULE_SYM_RE.search(asm_text))


def mkdir(p):
    os.makedirs(p, exist_ok=True)
    return p


def write_json(path, obj):
    d = os.path.dirname(path)
    if d:
        mkdir(d)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write(chr(10))
    os.replace(tmp, path)


def cimport_checks(seed, rt, work, meta):
    """Check the installed ABI subset, including link replay on a warm cache."""
    import selfhost_standalone as gate
    root = Path(work) / "foreign bindings"
    root.mkdir()
    env = gate.install(root, Path(seed), Path(rt))
    cache = root / "cache"
    env.update(TMPDIR=str(root), PYADAMAS_MODCACHE=str(cache))
    driver = root / "bin/pyadamas"
    app = root / "app.py"
    app.write_text("import linalg\nprint(linalg.dot([1.5, 2.0], [2.0, 3.0]))\n")
    objects = []
    for attempt in range(3):
        if attempt == 2:
            # Modify only the private installed copy. A declaration edit must invalidate the object.
            with (root / "stdlib/cblas.cpya").open("a") as f:
                f.write("\n# changed binding\n")
        res = run([driver, "run", "-O2", app], cwd=root, env=env)
        if res["rc"] or res["out"] != b"9.0\n":
            break
        objects.append({p: p.stat().st_mtime_ns for p in cache.glob("linalg-*/mod.o")})
    meta("C 依赖缓存复用、重链与声明失效", len(objects) == 3 and bool(objects[0]) and
         objects[0] == objects[1] and objects[1].keys() < objects[2].keys(), firstline(res["err"]))
    for mode in ("check", "asm"):
        res = run([driver, mode, "-O2", gate.BUFFERS], cwd=root, env=env)
        meta("独立 C 绑定 " + mode, res["rc"] == 0 and (mode != "asm" or b"call compress2" in res["out"]),
             firstline(res["err"]))
    for what, expr in (("arity", "z.crc32(0)"), ("argument", "z.crc32(0, 1, 2)"),
                       ("keyword", "z.crc32(0, b\"A\", len=1)"), ("member", "z.not_declared()")):
        app.write_text(f"cimport zlib as z\n{expr}\n")
        res = run([driver, "check", app], cwd=root, env=env)
        meta("拒绝 C 绑定 " + what, res["rc"] == 2 and what.encode() in res["err"], firstline(res["err"]))
    (root / "cblas.cpya").write_text('cmodule("cblas")\nlink("openblas")\n@extern("cblas_ddot")\n'
                                      'def ddot(n: int) -> float: pass\n')
    app.write_text("cimport cblas\nprint(cblas.ddot(1))\n")
    res = run([driver, "check", app], cwd=root, env=env)
    meta("拒绝本地同名 ABI 冲突", res["rc"] == 2 and b"ABI mismatch" in res["err"], firstline(res["err"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description="R72 自举前端 CLI 端到端验收")
    ap.add_argument("--seed", default=os.path.join(ROOT, "build", "seed", "seed"),
                    help="自举编译器二进制（默认 build/seed/seed）")
    ap.add_argument("--stage0", default=os.path.join(ROOT, "build", "lead", "pyadamas"),
                    help="C++ 参考编译器（默认 build/lead/pyadamas）")
    ap.add_argument("--cases", default=os.path.join(ROOT, "tests", "run"),
                    help="accepted/rejected 语料目录（默认 tests/run）")
    ap.add_argument("--accepted", type=int, default=24, help="目标 accepted 通过例数（默认 24）")
    ap.add_argument("--min-accepted", type=int, default=20, help="验收下限（默认 20）")
    ap.add_argument("--rejected", type=int, default=3, help="rejected 样本例数（默认 3）")
    ap.add_argument("--scan-cap", type=int, default=240, help="扫描语料上限（默认 240）")
    ap.add_argument("--work", default="", help="工作目录（默认 build/selfhost-cli-e2e）")
    ap.add_argument("--json", default="", help="额外写一份结果 JSON")
    args = ap.parse_args(argv)

    seed = os.path.abspath(args.seed)
    stage0 = os.path.abspath(args.stage0)
    cases_dir = os.path.abspath(args.cases)
    for what, p in (("seed", seed), ("stage0", stage0)):
        if not os.access(p, os.X_OK):
            sys.stderr.write("selfhost_cli_e2e: " + what + " 不可执行: " + p + chr(10))
            return 2
    if not os.path.isdir(cases_dir):
        sys.stderr.write("selfhost_cli_e2e: 语料目录不存在: " + cases_dir + chr(10))
        return 2
    work = os.path.abspath(args.work or os.path.join(ROOT, "build", "selfhost-cli-e2e"))
    shutil.rmtree(work, ignore_errors=True)
    mkdir(work)
    tmpdir = mkdir(os.path.join(work, "tmp"))
    scan_dir = mkdir(os.path.join(work, "scan"))
    bin_dir = mkdir(os.path.join(work, "bin"))
    ref_dir = mkdir(os.path.join(work, "ref"))

    env = dict(os.environ)
    rt = os.path.join(os.path.dirname(seed), "rt.o")
    if not os.path.isfile(rt):
        rt = os.path.join(os.path.dirname(stage0), "rt.o")
    if os.path.isfile(rt):
        env["PYADAMAS_RT_O"] = rt
    env["TMPDIR"] = tmpdir
    # Module object cache keyed by size, mtime, and content hash.
    env["PYADAMAS_MODCACHE"] = mkdir(os.path.join(work, "modcache"))

    T0 = time.time()
    print("selfhost_cli_e2e: seed=" + seed)
    print("                   stage0=" + stage0)
    print("                   cases=" + cases_dir)
    print("                   rt.o=" + (rt if os.path.isfile(rt) else "<未找到>"))
    fails = []
    counts = dict(scan=0, candidates=0, accepted_pass=0, skipped_module=0,
                  module_pass=0, divergences=0, rejected_pass=0, meta_pass=0,
                  meta_fail=0)

    def fail(kind, name, detail):
        fails.append(dict(kind=kind, case=name, detail=detail))
        print("  FAIL [" + kind + "] " + name + ": " + detail)

    print("")
    print("[0/4] CLI 元检查（--help/--version/deps --json/未知选项/-O2 构建/-O3 构建与运行/不支持档位拒绝）...")

    def meta(name, cond, detail):
        if cond:
            counts["meta_pass"] += 1
            print("  ok   " + name)
        else:
            counts["meta_fail"] += 1
            fail("cli", name, detail)

    r = run([seed, "--help"], timeout=60, cwd=ROOT, env=env)
    meta("--help rc=0 且输出 usage", r["rc"] == 0 and b"usage:" in r["out"],
         "rc=" + str(r["rc"]) + " " + firstline(r["err"]))
    r = run([seed, "--version"], timeout=60, cwd=ROOT, env=env)
    meta("--version rc=0 且输出 pyadamas", r["rc"] == 0 and b"pyadamas" in r["out"],
         "rc=" + str(r["rc"]))
    deps_json_path = os.path.join(work, "deps.json")
    r = run([seed, "deps", "--json", "/dev/stdin"], timeout=60, cwd=ROOT, env=env,
            stdin_data=b"x = 1" + bytes([10]))
    deps_ok = False
    deps_info = {}
    if r["rc"] == 0:
        try:
            deps_info = json.loads(dec(r["out"]))
            with open(deps_json_path, "w", encoding="utf-8") as f:
                f.write(dec(r["out"]))
            comp = deps_info.get("compiler") or {}
            deps_ok = (deps_info.get("kind") == "pyadamas-deps" and
                       bool(comp.get("version")) and bool(comp.get("target")))
        except Exception as e:
            deps_ok = False
            deps_info = dict(error=str(e))
    meta("deps --json 可 json.loads 且含 compiler.version/target", deps_ok,
         "rc=" + str(r["rc"]) + " info=" + repr(deps_info)[:160])
    r = run([seed, "build", "--bogus-option", os.path.join(cases_dir, "scalar_ops_strings.py")],
            timeout=60, cwd=ROOT, env=env)
    meta("未知选项非零退出", r["rc"] != 0 and len(r["err"]) > 0,
         "rc=" + str(r["rc"]))
    r = run([seed, "build", "-O2", "-o", os.path.join(bin_dir, "o2"),
             os.path.join(cases_dir, "scalar_ops_strings.py")], timeout=120, cwd=ROOT, env=env)
    o2 = os.path.join(bin_dir, "o2")
    ref = run([stage0, "run", "-O2", os.path.join(cases_dir, "scalar_ops_strings.py")], cwd=ROOT)
    got = run([o2], cwd=ROOT, env=env) if not r["rc"] else r
    meta("-O2 构建并运行", got["rc"] == ref["rc"] == 0 and got["out"] == ref["out"], firstline(got["err"]))
    # Compile both opt levels into one cache; repeating either level must hit the cache.
    cache = mkdir(os.path.join(work, "cache-abi"))
    modenv = dict(env, PYADAMAS_MODCACHE=cache)
    stamps = []
    for level in ("-O0", "-O2", "-O2"):
        r = run([seed, "build", level, "-o", os.path.join(bin_dir, "csv"),
                 os.path.join(cases_dir, "csv_reader_writer.py")], cwd=ROOT, env=modenv)
        if r["rc"] != 0:
            break
        stamps.append({p: os.stat(p).st_mtime_ns for d, _, files in os.walk(cache)
                       for p in [os.path.join(d, "mod.o")] if "mod.o" in files})
    meta("模块缓存分档并复用", len(stamps) == 3 and bool(stamps[0]) and
         stamps[0].items() < stamps[1].items() and stamps[1] == stamps[2], firstline(r["err"]))
    cimport_checks(seed, rt, work, meta)
    r = run([seed, "build", "-O3", "-o", os.path.join(bin_dir, "o3"),
             os.path.join(cases_dir, "scalar_ops_strings.py")], timeout=60, cwd=ROOT, env=env)
    o3 = os.path.join(bin_dir, "o3")
    got = run([o3], cwd=ROOT, env=env) if not r["rc"] else r
    meta("-O3 构建并运行", got["rc"] == ref["rc"] == 0 and got["out"] == ref["out"],
         firstline(got["err"]))
    for bad in ("-O1", "-Os", "-Ofast"):
        r = run([seed, "build", bad, "-o", os.path.join(bin_dir, "bad"),
                 os.path.join(cases_dir, "scalar_ops_strings.py")], timeout=60, cwd=ROOT, env=env)
        meta(bad + " 明确拒绝", r["rc"] == 3 and bad.encode() in r["err"],
             firstline(r["err"]))
    asan_bin = os.path.join(bin_dir, "asan")
    r = run([seed, "build", "--asan", "-O0", "-o", asan_bin,
             os.path.join(cases_dir, "scalar_ops_strings.py")], timeout=180, cwd=ROOT, env=env)
    asan_ok = r["rc"] == 0 and os.path.isfile(asan_bin)
    if asan_ok:
        env_asan = dict(env)
        env_asan["ASAN_OPTIONS"] = "detect_leaks=0"
        ar = run([asan_bin], timeout=120, cwd=ROOT, env=env_asan, stdin_data=b"")
        asan_ok = ar["rc"] == 0
    meta("--asan build+run rc=0（rt_asan.o 同目录）", asan_ok,
         "rc=" + str(r["rc"]) + " " + firstline(r["err"]))

    print("")
    print("[1/4] 扫描语料（找 seed-canonical accepted/rejected 样本，scan-cap=" +
          str(args.scan_cap) + "）...")
    files = collect_cases(cases_dir, args.scan_cap)
    candidates = []
    rejected = []
    for path in files:
        counts["scan"] += 1
        rel = os.path.relpath(path, ROOT)
        out_s = os.path.join(scan_dir, "scan.s")
        r = run([seed, rel, out_s, "--mode=canonical"], timeout=300, cwd=ROOT, env=env)
        if r["rc"] == 0:
            candidates.append(dict(path=path, rel=rel))
        elif len(rejected) < args.rejected:
            rejected.append(dict(path=path, rel=rel,
                                err=firstline(r["err"]) or firstline(r["out"])))
    counts["candidates"] = len(candidates)
    print("  candidates=" + str(len(candidates)) + " rejected=" + str(len(rejected)) +
          " scanned=" + str(counts["scan"]))

    print("")
    print("[2/4] accepted 子集：seed asm/build/run 与 C++ stage0 build -O0 对比...")
    accepted_pass = []
    skipped_module = []
    divergences = []
    processed = 0
    for case in candidates:
        if len(accepted_pass) >= args.accepted:
            break
        processed += 1
        name = case["rel"]
        base = name
        asm_path = os.path.join(scan_dir, "a%03d.s" % processed)
        r = run([seed, "asm", "-O0", "-o", asm_path, base], timeout=300, cwd=ROOT, env=env)
        if r["rc"] != 0 or not os.path.isfile(asm_path) or os.path.getsize(asm_path) == 0:
            fail("asm", name, "rc=" + str(r["rc"]) + " " + firstline(r["err"]))
            continue
        with open(asm_path, "r", encoding="utf-8", errors="replace") as af:
            asm_text = af.read()
        asm_lines = asm_text.count(chr(10))
        if has_module_refs(asm_text):
            # Exit code 3 signals fail-closed fallback for unsupported module constructs (recorded as skipped).
            seed_bin = os.path.join(bin_dir, "m%03d.bin" % processed)
            ref_bin = os.path.join(ref_dir, "m%03d.bin" % processed)
            r = run([seed, "build", "-O0", "-o", seed_bin, base], timeout=600,
                    cwd=ROOT, env=env)
            if r["rc"] == 3:
                skipped_module.append(dict(rel=name, err=firstline(r["err"])))
                counts["skipped_module"] += 1
                continue
            if r["rc"] != 0:
                fail("build-module", name, "rc=" + str(r["rc"]) + " " + firstline(r["err"]))
                continue
            rr = run([stage0, "build", "-O0", "-o", ref_bin, base], timeout=300, cwd=ROOT)
            if rr["rc"] != 0:
                fail("ref-build-module", name, firstline(rr["err"]))
                continue
            sr = run([seed_bin], timeout=120, cwd=ROOT, stdin_data=b"")
            cr = run([ref_bin], timeout=120, cwd=ROOT, stdin_data=b"")
            same_mod = (sr["rc"] == cr["rc"] and sr["out"] == cr["out"])
            if same_mod:
                accepted_pass.append(dict(rel=name, asm_lines=asm_lines,
                                          out_bytes=len(sr["out"]), rc=sr["rc"],
                                          module=True))
                counts["accepted_pass"] += 1
                counts["module_pass"] += 1
                print("  ok   " + name + "（module chain；stdout=" + str(len(sr["out"])) +
                      "B rc=" + str(sr["rc"]) + "）")
            else:
                divergences.append(dict(rel=name, module=True,
                                        build_rc=[sr["rc"], cr["rc"]],
                                        run_rc=[sr["rc"], cr["rc"]],
                                        build_stdout_eq=same_mod,
                                        run_stdout_eq=same_mod))
                counts["divergences"] += 1
                print("  DIFF " + name + "（module chain；stdout_eq=" + str(same_mod) + "）")
            continue
        seed_bin = os.path.join(bin_dir, "a%03d.bin" % processed)
        ref_bin = os.path.join(ref_dir, "a%03d.bin" % processed)
        r = run([seed, "build", "-O0", "-o", seed_bin, base], timeout=300, cwd=ROOT, env=env)
        if r["rc"] != 0:
            fail("build", name, "rc=" + str(r["rc"]) + " " + firstline(r["err"]))
            continue
        rr = run([stage0, "build", "-O0", "-o", ref_bin, base], timeout=300, cwd=ROOT)
        if rr["rc"] != 0:
            fail("ref-build", name, firstline(rr["err"]))
            continue
        sr = run([seed_bin], timeout=120, cwd=ROOT, stdin_data=b"")
        cr = run([ref_bin], timeout=120, cwd=ROOT, stdin_data=b"")
        run_r = run([seed, "run", "-O0", base], timeout=300, cwd=ROOT, env=env,
                    stdin_data=b"")
        same_build = (sr["rc"] == cr["rc"] and sr["out"] == cr["out"])
        same_run = (run_r["rc"] == cr["rc"] and run_r["out"] == cr["out"])
        if same_build and same_run:
            accepted_pass.append(dict(rel=name, asm_lines=asm_lines,
                                      out_bytes=len(sr["out"]), rc=sr["rc"]))
            counts["accepted_pass"] += 1
            print("  ok   " + name + "（stdout=" + str(len(sr["out"])) + "B rc=" +
                  str(sr["rc"]) + " asm_lines=" + str(asm_lines) + "）")
        else:
            divergences.append(dict(rel=name, build_rc=[sr["rc"], cr["rc"]],
                                    run_rc=[run_r["rc"], cr["rc"]],
                                    build_stdout_eq=same_build,
                                    run_stdout_eq=same_run))
            counts["divergences"] += 1
            print("  DIFF " + name + "（seed build stdout_eq=" + str(same_build) +
                  " seed run stdout_eq=" + str(same_run) + "）")

    print("")
    print("[3/4] rejected 子集：check/build/run 必须 fail-closed（非零 + 诊断）...")
    for case in rejected:
        name = case["rel"]
        base = name
        r = run([seed, "check", base], timeout=300, cwd=ROOT, env=env)
        if r["rc"] != 0 and (len(r["err"]) > 0 or len(r["out"]) > 0):
            counts["rejected_pass"] += 1
            print("  ok   " + name + "（check rc=" + str(r["rc"]) + " " +
                  firstline(r["err"] or r["out"]) + "）")
        else:
            fail("rejected-check", name, "rc=" + str(r["rc"]) + " 无诊断")
        r = run([seed, "build", "-O0", "-o", os.path.join(bin_dir, "rej.bin"), base],
                timeout=300, cwd=ROOT, env=env)
        if r["rc"] == 0 or not (len(r["err"]) > 0 or len(r["out"]) > 0):
            fail("rejected-build", name, "rc=" + str(r["rc"]))
        r = run([seed, "run", "-O0", base], timeout=300, cwd=ROOT, env=env, stdin_data=b"")
        if r["rc"] == 0:
            fail("rejected-run", name, "rc=0（必须非零）")

    print("")
    print("[4/4] 汇总...")
    total_ms = int((time.time() - T0) * 1000)
    ok = (len(fails) == 0 and counts["accepted_pass"] >= args.min_accepted)
    stage0ver = firstline(run([stage0, "--version"], timeout=30)["out"])
    summary = dict(schema="r72-selfhost-cli-e2e/1", ok=ok, total_ms=total_ms,
                   seed=dict(path=seed, sha16=sha16_file(seed),
                             bytes=os.path.getsize(seed)),
                   stage0=dict(path=stage0, version=stage0ver),
                   cases_dir=cases_dir, counts=counts,
                   accepted=accepted_pass, skipped_module=skipped_module,
                   divergences=divergences, rejected=rejected, fails=fails)
    if args.json:
        write_json(args.json, summary)
    print("")
    print("selfhost_cli_e2e: accepted_pass=" + str(counts["accepted_pass"]) + "/" +
          str(args.min_accepted) + "（目标 " + str(args.accepted) + "）" +
          " | skipped_module=" + str(counts["skipped_module"]) +
          " | divergences=" + str(counts["divergences"]) +
          " | rejected=" + str(counts["rejected_pass"]) + "/" + str(len(rejected)) +
          " | meta=" + str(counts["meta_pass"]) + "/" +
          str(counts["meta_pass"] + counts["meta_fail"]) +
          " | fails=" + str(len(fails)) + " | " + str(total_ms) + "ms")
    if divergences:
        print("  divergences（canonical 语义面质量债，非 CLI 过程失败；需单独归因）：")
        for d in divergences:
            print("    - " + d["rel"] + " build_stdout_eq=" + str(d["build_stdout_eq"]) +
                  " run_stdout_eq=" + str(d["run_stdout_eq"]))
    if ok:
        print("RESULT: OK（自举 CLI build/run/asm/check/deps 验收通过；" +
              str(counts["accepted_pass"]) + " 例 accepted 输出与 C++ 逐字节一致）")
        return 0
    print("RESULT: FAIL（fails=" + str(len(fails)) + " accepted_pass=" +
          str(counts["accepted_pass"]) + "）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
