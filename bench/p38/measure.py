#!/usr/bin/env python3
"""Single-core Linux comparison of RC page hints on the same linked binaries."""
import argparse
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from p22_bench import clean_env, sha256_bytes, sha256_file, summary_ms

SWITCH = "PYADAMAS_RC_PAGE_HINT"
CASES = [
    ROOT / "bench/p36/generated/classic_long/py/binary_trees.py",
    ROOT / "bench/p36/generated/long/py/obj_dispatch.py",
    Path(__file__).with_name("records.py").resolve(),
]


def invoke(cmd, cwd, env):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, check=True, timeout=120)


def compare(cmd, work, env, rounds, expected, artifact=None):
    samples = {"off": [], "on": []}
    stats = {}
    diagnostics = {}
    timing = work / "time.txt"
    for mode, switch in [("off", "0"), ("on", "1")]:
        diagnostic = env | {SWITCH: switch, "PYADAMAS_RC_STATS": "1", "PYADAMAS_RC_INDEX_STATS": "1"}
        result = invoke(cmd, work, diagnostic)
        data = artifact.read_bytes() if artifact else result.stdout
        if expected is None:
            expected = data
        if data != expected:
            raise ValueError(f"diagnostic output mismatch: {cmd}")
        log = result.stderr.decode()
        diagnostics[mode] = log
        stats[mode] = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", log)}
        if "hint_hits" not in stats[mode] or "payload_bytes" not in stats[mode]:
            raise ValueError("missing runtime telemetry; rebuild the compiler and runtime")
    if stats["off"]["hint_hits"]:
        raise ValueError("hint used in control run")
    for i in range(rounds):
        for mode in (("on", "off") if i % 2 else ("off", "on")):
            args = ["/usr/bin/time", "-f", "%U %S %M", "-o", timing, *cmd]
            flags = env | {SWITCH: "1" if mode == "on" else "0"}
            start = time.perf_counter_ns()
            result = invoke(args, work, flags)
            elapsed = (time.perf_counter_ns() - start) / 1e6
            data = artifact.read_bytes() if artifact else result.stdout
            if data != expected:
                raise ValueError(f"output mismatch in {mode} round {i}: {cmd}")
            user, system, rss = timing.read_text().split()
            samples[mode].append({"wall_ms": elapsed, "cpu_ms": (float(user) + float(system)) * 1000,
                                  "rss_kib": int(rss)})
    summary = {}
    for mode, rows in samples.items():
        wall = summary_ms([r["wall_ms"] for r in rows])
        summary[mode] = wall | {
            "noisy": wall["median_ms"] > 1.10 * wall["min_ms"],
            "cpu_ms": statistics.median(r["cpu_ms"] for r in rows),
            "peak_rss_kib": max(r["rss_kib"] for r in rows),
        }
    return {"command": list(map(str, cmd)), "output_sha256": sha256_bytes(expected),
            "stats": stats, "diagnostics": diagnostics, "summary": summary, "samples": samples}


def run(args, work):
    compiler = args.compiler.resolve()
    runtime = compiler.with_name("rt.o")
    unit = compiler.parent / "bootstrap/objects/unit-001/unit-001.py"
    inputs = [compiler, runtime, unit, ROOT / "bootstrap/_pa_jobs.cpya", Path(__file__).resolve(),
              ROOT / "tools/p22_bench.py", ROOT / "runtime/rt_core.c", *CASES]
    hashes = {str(path): sha256_file(path) for path in inputs}
    os.sched_setaffinity(0, {args.core})
    env = clean_env() | {"PYADAMAS_RT_O": str(runtime), "PYADAMAS_MODCACHE": str(work / "cache")}
    env.pop("CANON_IR_TEXT", None)
    env["LC_ALL"] = "C"
    results = {}
    startup = work / "startup.py"
    startup.write_text("print(1)\n")
    for src in [startup, *CASES]:
        expected = invoke([sys.executable, src], work, env).stdout
        for opt in args.opt:
            exe = work / src.stem
            build = [compiler, "build", f"-O{opt}", "-o", exe, src]
            invoke(build, work, env)
            binary = sha256_file(exe)
            result = compare([exe], work, env, args.rounds, expected)
            if src.stem == "startup" and result["stats"]["on"]["hint_hits"]:
                raise ValueError("startup no-hit control unexpectedly used the hint")
            if src.stem in ("binary_trees", "records") and not result["stats"]["on"]["hint_hits"]:
                raise ValueError(f"no measured page reuse for {src}")
            if binary != sha256_file(exe):
                raise ValueError("linked executable changed")
            result.update(binary_sha256=binary, binary_bytes=exe.stat().st_size, build=list(map(str, build)))
            results[f"{src.stem}-O{opt}"] = result
            print(src.stem, opt, result["summary"], flush=True)
    # Match the partition builder: relative input and a local jobs interface.
    shutil.copyfile(unit, work / unit.name)
    shutil.copyfile(ROOT / "bootstrap/_pa_jobs.cpya", work / "_pa_jobs.cpya")
    cmd = [compiler, unit.name, "native.s", "--mode=canonical"]
    results["compile"] = compare(cmd, work, env, args.rounds, None, work / "native.s")
    if hashes != {str(path): sha256_file(path) for path in inputs}:
        raise ValueError("input, compiler or runtime changed during measurement")
    return {"platform": platform.platform(), "core": args.core, "rounds": args.rounds,
            "compiler_bytes": compiler.stat().st_size, "runtime_bytes": runtime.stat().st_size,
            "python": sys.version, "toolchain": invoke(["cc", "--version"], work, env).stdout.decode().splitlines()[0],
            "command": sys.argv, "sha256": hashes, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, default=Path("build/native/pyadamas"))
    parser.add_argument("--core", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=15)
    parser.add_argument("--opt", type=int, nargs="+", choices=(2, 3), default=[2, 3])
    parser.add_argument("--json", required=True, type=Path)
    args = parser.parse_args()
    if args.rounds < 1 or args.json.exists():
        parser.error("provide a positive round count and a new report path")
    with tempfile.TemporaryDirectory(prefix="pa-p38-") as td:
        try:
            report = run(args, Path(td))
        except subprocess.CalledProcessError as exc:
            sys.exit(f"{exc}: {exc.stderr.decode(errors='replace')}")
    with args.json.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
