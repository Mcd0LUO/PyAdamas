#!/usr/bin/env python3
"""A/B driver for the re benchmark: alternating runs, odd/even swaps, pinning, medians.

bench/re/bench_re.py runs all cases once and prints "<case> <ms> <count>" per line.
This script builds that benchmark with two compilers, runs the resulting binaries
alternately, takes per-case medians, and reports the percent change.
Usage: python3 tools/rebench.py --base BIN --cur BIN [--reps N] [--case NAME].
Both sides must build with --rebuild (the modcache key omits the compiler version, so
without it old artifacts are reused and both binaries are identical); runs pin to the
first available cpuset core (unpinned variance is about 20% on shared machines); order
alternates and swaps on odd/even rounds to cancel drift; median and p25 are reported.
"""
import argparse
import os
import random
import statistics
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BENCH = os.path.join(ROOT, "bench", "re", "bench_re.py")
OUT = "/tmp/pyadamas-rebench"


def pin_cpu() -> str:
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("Cpus_allowed_list:"):
                first = line.split()[1].split(",")[0]
                return first.split("-")[0]
    return "0"


def build(binp: str, src: str, out: str) -> None:
    r = subprocess.run([binp, "build", "-O2", "--rebuild", src, "-o", out],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if r.returncode != 0:
        sys.exit("build failed: %s\n%s" % (out, r.stderr.decode()[:500]))


def run(execu: str, cpu: str) -> dict:
    r = subprocess.run(["taskset", "-c", cpu, execu], capture_output=True, timeout=600)
    out = {}
    for line in r.stdout.decode().splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        try:
            out[parts[0]] = float(parts[1])
        except ValueError:
            continue
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="基线 pyadamas 可执行文件")
    ap.add_argument("--cur", required=True, help="当前 pyadamas 可执行文件")
    ap.add_argument("--reps", type=int, default=7, help="交替轮数（默认 7）")
    ap.add_argument("--case", action="append", default=None,
                    help="只比较指定用例（可重复；默认全部）")
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    build(args.base, BENCH, OUT + "/a")
    build(args.cur, BENCH, OUT + "/b")
    cpu = pin_cpu()

    # Correctness gate: printed match counts must match (timing columns excluded).
    def counts(exe):
        return {line.rsplit(" ", 2)[0]: line.rsplit(" ", 1)[1]
                for line in subprocess.run(["taskset", "-c", cpu, exe],
                                           capture_output=True).stdout.decode().splitlines()
                if len(line.split()) == 3}

    if counts(OUT + "/a") != counts(OUT + "/b"):
        sys.exit("两侧输出不一致：先修正确性，再谈性能")

    res = {}
    for rep in range(args.reps):
        order = ["a", "b"] if rep % 2 == 0 else ["b", "a"]
        for side in order:
            got = run(OUT + "/" + side, cpu)
            for name, ms in got.items():
                res.setdefault(name, {"a": [], "b": []})[side].append(ms)

    cases = args.case or sorted(res)
    total_a = total_b = 0.0
    print("%-22s %10s %10s %9s %9s" % ("case", "base", "cur", "delta", "p25d"))
    for name in cases:
        a = sorted(res[name]["a"])
        b = sorted(res[name]["b"])
        am, bm = statistics.median(a), statistics.median(b)
        ap, bp = a[len(a) // 4], b[len(b) // 4]
        total_a += am
        total_b += bm
        print("%-22s %9.3fms %9.3fms %+8.1f%% %+8.1f%%"
              % (name, am, bm, (bm - am) * 100 / am, (bp - ap) * 100 / ap))
    print("%-22s %9.3fms %9.3fms %+8.1f%%"
          % ("TOTAL", total_a, total_b, (total_b - total_a) * 100 / total_a))


if __name__ == "__main__":
    main()
