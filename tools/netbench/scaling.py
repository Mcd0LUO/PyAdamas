#!/usr/bin/env python3
"""tools/netbench/scaling.py -- net IO M=1/2/4/8 scaling baseline (wall clock + CPU time).

Method (reuses gate.py build/pinning/parse; does not rebuild the compiler):
  1. tools/netbench/build_rt.sh relinks runtime objects from the baseline compiler into
     rt_base.o (byte-identical to baseline when the branch has no runtime changes) and
     rt_new.o (this worktree's runtime);
  2. the same bench .s links against each rt.o; this script runs only new by default;
  3. each (scenario, M) pins M cores (same rule as gate.py) and takes min over rounds;
     it also records child user+sys CPU time from wait4 rusage and reports wall / cpu /
     scaling ratio.

Purpose: the M scaling ceiling baseline, used to judge whether later changes improve
M>1 throughput or only add noise. Throughput verdicts still come from gate.py's
per-round paired A/B; this script only gives absolute numbers and scaling ratios.

Usage:
  python3 tools/netbench/scaling.py                       # all scenarios M=1,2,4,8, 5 rounds
  python3 tools/netbench/scaling.py --runs 9 --ms 1,4,8
  python3 tools/netbench/scaling.py --only stream --json /tmp/scaling.json
Exit code: 0 = completed normally.
"""
import argparse, json, os, statistics, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import gate  # reuses build_rt.sh method/scenario table/pinning/parse


def run_with_cpu(exe, env, m, args):
    """Run once and return (parsed result, cpu_ms). CPU uses the RUSAGE_CHILDREN delta (all threads)."""
    e = dict(os.environ)
    e.update(env)
    e["PYADAMAS_VT_M"] = str(m)
    cmd = gate.pin_args(args, m) + [exe]
    import resource
    r0 = resource.getrusage(resource.RUSAGE_CHILDREN)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, env=e,
                           timeout=args.timeout)
    except subprocess.TimeoutExpired:
        return None, None
    r1 = resource.getrusage(resource.RUSAGE_CHILDREN)
    if p.returncode != 0:
        return None, None
    d = gate.parse(p.stdout)
    if "ns" not in d or d.get("ops", 0) <= 0:
        return None, None
    cpu = (r1.ru_utime - r0.ru_utime) + (r1.ru_stime - r0.ru_stime)
    return d, cpu * 1e3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worktree", default=ROOT)
    ap.add_argument("--baseline-build", default=gate.default_build())
    ap.add_argument("--out", default="/tmp/netbench-scaling")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--ms", default="1,2,4,8")
    ap.add_argument("--only", default=None)
    ap.add_argument("--pin", default="auto")
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    ms = [int(x) for x in a.ms.split(",")]
    exes = gate.build(a, a.out)
    rows = []
    print("%-12s %3s %11s %10s %10s %9s %9s" %
          ("scenario", "M", "wall_min", "cpu_min", "wall_med", "wall/M=1", "cpu/op_ns"))
    print("-" * 74)
    for name, env in gate.SCEN:
        if a.only and a.only not in name:
            continue
        base_wall = None
        for m in ms:
            walls, cpus = [], []
            for _ in range(a.runs):
                d, cpu = run_with_cpu(exes["new"], env, m, a)
                if d is None:
                    continue
                walls.append(d["ns"] / 1e6)
                if cpu is not None:
                    cpus.append(cpu)
            if not walls:
                print("%-12s %3d  FAIL" % (name, m))
                continue
            wmin = min(walls)
            wmed = statistics.median(walls)
            cmin = min(cpus) if cpus else float("nan")
            if m == 1:
                base_wall = wmin
            speedup = (base_wall / wmin) if base_wall else float("nan")
            d0, _ = run_with_cpu(exes["new"], env, m, a) or ({}, None)
            ops = d0.get("ops", 0)
            nspop = cmin * 1e6 / ops if ops else float("nan")
            rows.append({"scenario": name, "m": m, "wall_min_ms": wmin,
                         "wall_med_ms": wmed, "cpu_min_ms": cmin,
                         "scaling_vs_m1": speedup, "cpu_ns_per_op": nspop})
            print("%-12s %3d %10.2fms %9.2fms %9.2fms %8.2fx %9.1f" %
                  (name, m, wmin, cmin, wmed, speedup, nspop))
    if a.json:
        with open(a.json, "w") as f:
            json.dump({"worktree": a.worktree, "runs": a.runs, "rows": rows}, f,
                      indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
