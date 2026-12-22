"""Compare two compiler executables. Keep uninstrumented timings separate from phase probes."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
from statistics import median
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
CASES = ("fib", "mandelbrot", "nbody", "nqueens", "spectral_norm", "sieve")
STAGES = ("frontend", "lower", "opt", "backend")


def sample(binary, args, env, dest):
    if dest.exists():
        dest.unlink()
    start = time.perf_counter_ns()
    result = subprocess.run([binary, *args], cwd=ROOT, env=env, capture_output=True, timeout=90)
    elapsed = (time.perf_counter_ns() - start) / 1000
    if result.returncode:
        raise RuntimeError(f"{binary} {args}: {result.returncode}: {result.stderr[-600:]!r}")
    if args[0] != "asm":
        return elapsed, None, {}
    data = dest.read_bytes()
    if not data:
        raise ValueError("empty assembly")
    timing = re.findall(rb"^stage-trace name=(\w+) us=(\d+)\r?$", result.stderr, re.M)
    if env.get("PYADAMAS_PASS_TRACE") and tuple(k.decode() for k, _ in timing) != STAGES:
        raise ValueError(f"incomplete phase trace: {binary} {args}")
    return elapsed, hashlib.sha256(data).hexdigest(), {k.decode(): int(v) for k, v in timing}


def measure(bins, args, dest, repeats, phases):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYADAMAS_") and k != "CANON_IR_TEXT"}
    env.update(PYADAMAS_NO_PROGCACHE="1", PYADAMAS_CODEGEN_JOBS="1")
    times, traces, digests = [[], []], [[], []], [None, None]
    # Warm up each binary once. Alternate order on every measured pair.
    for i in range(repeats + 1):
        for j in ((1, 0) if i % 2 else (0, 1)):
            wall, digest, _ = sample(bins[j], args, env, dest)
            if i and digest != digests[j]:
                raise ValueError(f"unstable output: {bins[j]} {args}")
            digests[j] = digest
            if i:
                times[j].append(wall)
    if phases and args[0] == "asm":
        for i in range(3):
            for j in ((1, 0) if i % 2 else (0, 1)):
                _, digest, trace = sample(bins[j], args, dict(env, PYADAMAS_PASS_TRACE="1"), dest)
                if digest != digests[j]:
                    raise ValueError(f"trace changed assembly: {bins[j]} {args}")
                traces[j].append(trace)
    return dict(wall_us=times, median_us=list(map(median, times)), traces_us=traces, sha256=digests)


def summarize(rows, budget):
    result = {}
    for level in ("help", "O0", "O2"):
        cases = [r for key, r in rows.items() if key.split("/")[0] == level]
        sums = [sum(row["median_us"][i] for row in cases) for i in range(2)]
        change = (sums[1] / sums[0] - 1) * 100
        result[level] = dict(total_us=sums, change_pct=change,
                             regression=budget is not None and change > budget)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--repeat", type=int, default=9)
    parser.add_argument("--phases", action="store_true", help="separate trace probes; requires P12 or newer")
    parser.add_argument("--max-regression", type=float, help="fail if any group exceeds this percentage")
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    budget = args.max_regression
    if args.repeat < 3 or (budget is not None and (not math.isfinite(budget) or budget < 0)):
        parser.error("need at least three pairs and a finite nonnegative regression budget")
    bins = [args.baseline.resolve(), args.candidate.resolve()]
    if args.json.resolve() in bins:
        parser.error("report path would overwrite a compiler")
    cpu = None
    if hasattr(os, "sched_setaffinity"):
        cpu = min(os.sched_getaffinity(0))
        os.sched_setaffinity(0, {cpu})
    def identities():
        return [hashlib.sha256(b.read_bytes()).hexdigest() for b in bins]
    hashes = identities()
    rows = {}
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "out.s"
        rows["help"] = measure(bins, ["--help"], dest, args.repeat, False)
        for level in ("O0", "O2"):
            for name in CASES:
                cmd = ["asm", "-" + level, "-o", dest, f"bench/compare/{name}.py"]
                rows[level + "/" + name] = measure(bins, cmd, dest, args.repeat, args.phases)
    if hashes != identities():
        raise ValueError("compiler changed during measurement")
    summary = summarize(rows, budget)
    report = dict(platform=platform.platform(), cpu=cpu, binary_sha256=hashes, repeats=args.repeat,
                  budget_pct=budget, summary=summary, rows=rows)
    args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for key, value in summary.items():
        print(f"{key}: {value['change_pct']:+.2f}%")
    return int(any(v["regression"] for v in summary.values()))


if __name__ == "__main__":
    raise SystemExit(main())
