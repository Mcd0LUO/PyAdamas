#!/usr/bin/env python3
"""tools/netbench/scaling.py —— net IO 的 M=1/2/4/8 扩展性基线（墙钟 + CPU 时间）。

口径（复用 gate.py 的构建/绑核/解析，不重建编译器）：
  1. tools/netbench/build_rt.sh 用基线编译器的运行期对象重组 rt_base.o（当前分支未改动时
     与基线逐字节等价）与 rt_new.o（本 worktree 运行期）；
  2. 同一份 bench .s 分别链接两个 rt.o；本脚本默认只跑 new；
  3. 每个 (场景, M) 绑 M 个核（与 gate.py 同规则），多轮取 min；同时用 wait4 的 rusage
     记录子进程 user+sys CPU 时间，报告 wall / cpu / 扩展比。

用途：R26 netperf4 轮建立的「M 缩放上限」基线；用来判断后续改动是提高 M>1 吞吐还是
只是噪声。**吞吐结论仍以 gate.py 的逐轮配对 A/B 为准**，本脚本只给绝对量与扩展比。

用法：
  python3 tools/netbench/scaling.py                       # 全场景 M=1,2,4,8，5 轮
  python3 tools/netbench/scaling.py --runs 9 --ms 1,4,8
  python3 tools/netbench/scaling.py --only stream --json /tmp/scaling.json
退出码：0 = 正常跑完。
"""
import argparse, json, os, statistics, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import gate  # 复用 build_rt.sh 口径/场景表/绑核/解析


def run_with_cpu(exe, env, m, args):
    """跑一次，返回 (解析结果, cpu_ms)。CPU 用 RUSAGE_CHILDREN 差值（含所有线程）。"""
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
