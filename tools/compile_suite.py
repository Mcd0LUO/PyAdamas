#!/usr/bin/env python3
"""Compile-time rejection and multi-module suites for the native gate.

Suites (all under tests/):
  fail         check-time rejections: first line is `# expect: <substring>`
  strict       build-time rejections: first line is `# expect: <substring>`
  unsupported  unsupported diagnostics: first line is `# unsupported: <substring>`
  modules      multi-module projects: tests/modules/<name>/main.py with an
               expect block; compiled and run at the requested optimization
               levels, with an isolated module cache.

Usage:
  python3 tools/compile_suite.py --compiler build/native/pyadamas \
      [--runtime build/native/rt.o] [--suite fail] [--opt 0] [--opt 2] \
      [--jobs 4] [--json report.json]

Exit 0 when every selected case passes, 1 otherwise, 2 on usage/environment errors.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import selfhost_fallback_matrix as matrix  # noqa: E402

SUITES = ("fail", "strict", "unsupported", "modules")
SCHEMA = "pyadamas-compile-suite-v1"


def first_line(path: Path, prefix: str) -> str:
    line = path.read_text(encoding="utf-8").splitlines()[0].strip()
    if not line.startswith(prefix):
        raise ValueError(f"{path}: expected leading {prefix!r}")
    return line[len(prefix):].strip()


def expect_block(path: Path) -> str:
    text = matrix.expected_stdout(str(path))
    if text is None:
        raise ValueError(f"{path}: missing expect block")
    return text


def base_env(runtime: Path | None, cache_dir: Path) -> dict[str, str]:
    env = matrix.base_env()
    env["PYADAMAS_NO_FALLBACK"] = "1"
    env["PYADAMAS_STDLIB_DIR"] = str(ROOT / "stdlib")
    env["PYADAMAS_MODCACHE"] = str(cache_dir)
    env["PYADAMAS_CACHE_DIR"] = str(cache_dir)
    if runtime is not None:
        if os.name == "nt":
            env["PYADAMAS_WIN64_RT"] = str(runtime)
        else:
            env["PYADAMAS_RT_O"] = str(runtime)
    return env


def run_cmd(cmd, cwd: Path, env: dict[str, str], timeout: int) -> tuple[int | None, str, str, float]:
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True,
                           text=True, timeout=timeout)
        return p.returncode, p.stdout or "", p.stderr or "", time.perf_counter() - t0
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return None, out, err, time.perf_counter() - t0


def run_stage(cmd, env, timeout):
    started = time.perf_counter()
    try:
        rc, out, err, seconds = run_cmd(cmd, ROOT, env, timeout)
    except OSError as exc:
        return {"state": "launch_error", "detail": str(exc), "rc": None,
                "ms": round((time.perf_counter() - started) * 1000, 1)}, "", ""
    state, detail = "ok", ""
    if rc is None:
        state, detail = "timeout", f"timed out after {timeout}s"
    elif rc < 0:
        state, detail = "signal", f"terminated by signal {-rc}"
    return {"state": state, "detail": detail, "rc": rc, "ms": round(seconds * 1000, 1)}, out, err


def check_diag(compiler: Path, src: Path, needle: str, mode: str, cenv: dict[str, str],
               timeout: int, work: Path) -> dict:
    if mode == "check":
        cmd = [str(compiler), "check", str(src)]
    else:
        cmd = [str(compiler), "build", "-o", str(work / "prog"), str(src)]
    row, out, err = run_stage(cmd, cenv, timeout)
    row["stage"] = mode
    if row["state"] != "ok":
        return row
    rc = row["rc"]
    text = out + "\n" + err
    if not needle.strip():
        row.update(state="missing_expectation", detail="empty diagnostic expectation")
    elif rc == 0:
        row.update(state="accepted", detail=f"expected rejection containing {needle!r}")
    elif rc != 2:
        # cli_compile_one reports source diagnostics with 2, not a tool or I/O failure (1).
        row.update(state="wrong_rc", detail=f"expected rejection rc=2, got {rc}")
    elif needle not in text:
        first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        row.update(state="wrong_diagnostic", detail=f"want {needle!r}, got {first!r}")
    return row


def case_env(src: Path) -> dict[str, str]:
    extra, _flags = matrix.case_env(str(src))
    return extra


def run_fail_case(compiler: Path, runtime: Path | None, src: Path, timeout: int) -> dict:
    needle = first_line(src, "# expect:")
    with tempfile.TemporaryDirectory(prefix="cs-fail-") as td:
        work = Path(td)
        env = dict(base_env(runtime, work / "cache"), **case_env(src))
        return check_diag(compiler, src, needle, "check", env, timeout, work)


def run_strict_case(compiler: Path, runtime: Path | None, src: Path, timeout: int) -> dict:
    needle = first_line(src, "# expect:")
    with tempfile.TemporaryDirectory(prefix="cs-strict-") as td:
        work = Path(td)
        env = dict(base_env(runtime, work / "cache"), **case_env(src))
        return check_diag(compiler, src, needle, "build", env, timeout, work)


def run_unsupported_case(compiler: Path, runtime: Path | None, src: Path, timeout: int) -> dict:
    needle = first_line(src, "# unsupported:")
    with tempfile.TemporaryDirectory(prefix="cs-unsup-") as td:
        work = Path(td)
        env = dict(base_env(runtime, work / "cache"), **case_env(src))
        res = check_diag(compiler, src, needle, "check", env, timeout, work)
        stages = [res]
        if res["state"] == "ok":
            stages.append(check_diag(compiler, src, needle, "build", env, timeout, work))
        result = dict(stages[-1], stages=stages, ms=round(sum(s["ms"] for s in stages), 1))
        if result["state"] == "accepted" and len(stages) == 2:
            result.update(state="accepted_build", detail="unsupported case still built")
        return result


def run_module_case(compiler: Path, runtime: Path | None, mod_dir: Path, opts: list[str], timeout: int) -> list[dict]:
    main = mod_dir / "main.py"
    expected = expect_block(main)
    extra_env = case_env(main)
    local_modules = [f for f in mod_dir.iterdir() if f.is_file() and f.suffix == ".py" and f.name != "main.py"]
    rows = []
    with tempfile.TemporaryDirectory(prefix="cs-mod-") as td:
        work = Path(td)
        cache = work / "modcache"
        cache.mkdir()
        env = base_env(runtime, cache)
        env.update(extra_env)
        env["TZ"] = "CST-8"
        for opt in opts:
            cmd = [str(compiler), "run", f"-O{opt}", str(main)]
            row, out, err = run_stage(cmd, env, timeout)
            if row["state"] == "ok":
                if row["rc"] != 0:
                    first = next((ln.strip() for ln in (err or out).splitlines() if ln.strip()), "")
                    row.update(state="run_failed", detail=f"rc={row['rc']}: {first}")
                elif out.replace("\r\n", "\n") != expected.replace("\r\n", "\n"):
                    row.update(state="output_mismatch", detail=f"expected {expected[:80]!r}, got {out[:80]!r}")
            rows.append(dict(row, id=f"module/{mod_dir.name}", suite="modules", opt=opt))
            if row["state"] != "ok":
                break
        if rows and rows[-1]["state"] == "ok" and local_modules:
            has_cache = any(p.is_file() for p in cache.rglob("*"))
            if not has_cache:
                rows[-1]["state"] = "cache_miss"
                rows[-1]["detail"] = "module cache stayed empty for a multi-module project"
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--compiler", type=Path,
                    default=ROOT / ("build/win/pyadamas.exe" if os.name == "nt" else "build/native/pyadamas"))
    ap.add_argument("--runtime", type=Path)
    ap.add_argument("--suite", action="append", choices=SUITES, default=[])
    ap.add_argument("--opt", action="append", choices=["0", "2", "3"], default=[])
    ap.add_argument("--jobs", type=int, default=int(os.environ.get("PYADAMAS_TEST_JOBS", "0") or 0))
    ap.add_argument("--timeout", type=int, default=90)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args(argv)
    compiler = args.compiler.resolve()
    if not compiler.is_file():
        print(f"compile_suite: compiler not found: {compiler}", file=sys.stderr)
        return 2
    runtime = args.runtime.resolve() if args.runtime else None
    if runtime is None:
        cand = compiler.parent / ("rt_win64_full.a" if os.name == "nt" else "rt.o")
        if cand.is_file():
            runtime = cand
    suites = args.suite or list(SUITES)
    opts = args.opt or ["0", "2"]
    jobs = args.jobs if args.jobs > 0 else min(8, os.cpu_count() or 1)
    tasks = []
    for suite in suites:
        base = ROOT / "tests" / suite
        if not base.is_dir():
            print(f"compile_suite: missing suite directory: {base}", file=sys.stderr)
            return 2
        if suite == "modules":
            for d in sorted(base.iterdir()):
                if d.is_dir() and (d / "main.py").is_file():
                    tasks.append(("modules", d))
        else:
            for f in sorted(base.glob("*.py")):
                tasks.append((suite, f))
    started = time.perf_counter()
    rows = []

    def execute(task):
        suite, path = task
        try:
            if suite == "fail":
                return [dict(run_fail_case(compiler, runtime, path, args.timeout), id=f"fail/{path.name}", suite="fail", opt="")]
            if suite == "strict":
                return [dict(run_strict_case(compiler, runtime, path, args.timeout), id=f"strict/{path.name}", suite="strict", opt="")]
            if suite == "unsupported":
                return [dict(run_unsupported_case(compiler, runtime, path, args.timeout), id=f"unsupported/{path.name}", suite="unsupported", opt="")]
            return run_module_case(compiler, runtime, path, opts, args.timeout)
        except Exception as exc:  # keep one broken fixture from hiding other results
            return [{"id": f"{suite}/{path.name}", "suite": suite, "opt": "", "state": "error",
                     "detail": str(exc), "rc": -1, "ms": 0.0}]

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(execute, t) for t in tasks]
        for fut in as_completed(futures):
            rows.extend(fut.result())
    rows.sort(key=lambda r: (r["suite"], r["id"], r.get("opt", "")))
    failures = [r for r in rows if r["state"] != "ok"]
    for r in failures[:30]:
        print(f"FAIL {r['id']} opt={r.get('opt','')} state={r['state']}: {str(r.get('detail',''))[:300]}")
    counts = {}
    for r in rows:
        counts[r["suite"]] = counts.get(r["suite"], 0) + 1
    elapsed = time.perf_counter() - started
    print(f"compile_suite: selected={len(rows)} ok={len(rows)-len(failures)} failed={len(failures)} "
          f"by_suite={counts} elapsed={elapsed:.2f}s jobs={jobs}")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({"schema": SCHEMA, "selected": len(rows), "failed": len(failures),
                                         "elapsed_seconds": round(elapsed, 3), "cases": rows},
                                        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
