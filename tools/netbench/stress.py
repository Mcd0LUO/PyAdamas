#!/usr/bin/env python3
"""tools/netbench/stress.py —— M>1 网络 IO 稳定性 / 唤醒延迟 / 功能一致性矩阵（R17）。

背景：R16 的 M>1 空闲 spin（PYADAMAS_VT_SPIN，默认 25µs）只测了 NO_GIL=1。GIL 模式
（M>1 + PYADAMAS_VT_NO_GIL=0，逃生口）此前从未压测；本脚本把「M × NO_GIL × SPIN ×
场景」全矩阵跑一遍，区分：硬失败（abort/SEGV/挂死/输出不符）与墙钟抖动，并单独量
ping-pong RTT 的 p50/p99。

口径（与 tools/netbench/gate.py 一致，不重建编译器）：
  1. build_rt.sh 用基线编译器的运行期对象 + 本 worktree 的 rt_net.c/rt_vthread.c
     重组出 rt_base.o（基线运行期）/ rt_new.o（候选运行期）；
  2. 基线 build/lead/pyadamas 把 bench .py 编成 .s，同一份 .s 分别链接两个 rt.o；
  3. 每轮按 M 绑核（gate.pin_args），超时记为挂死；逐跑解析确定性输出字段做一致性校验。
  定位：本脚本看「失败率/RTT 分位/输出一致性」；**吞吐/墙钟配对 A/B 仍用 gate.py**
  （逐轮交替 base/new，抵消共享机漂移），不要拿本脚本的 min/med 当性能结论。

用法：
  python3 tools/netbench/stress.py --worktree <工作树> --iters 100
  python3 tools/netbench/stress.py --nogils default --spins default --only fanin
                                       # 生产默认口径：不设 NO_GIL/SPIN（M>1 默认无 GIL）
  python3 tools/netbench/stress.py --base --base-iters 20        # 追加 HEAD 运行期对照
  python3 tools/netbench/stress.py --latency --lat-runs 7        # RTT p50/p99
  python3 tools/netbench/stress.py --functional --func-iters 10  # 用例输出一致性
  python3 tools/netbench/stress.py --json /tmp/netstress.json

退出码：0 = 候选运行期零硬失败且（--functional 时）输出一致；1 = 有硬失败/不一致。
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import gate  # 复用 build_rt.sh 口径、输出解析、绑核规则、LDFLAGS

# spin 臂：default=不设 PYADAMAS_VT_SPIN（用运行期默认；NO_GIL 25µs / GIL 模式自动关）；
# "0"/"25"=显式设置预算（GIL 模式下显式值被 R17 自动门槛忽略，除非 --force-gil-spin）。

# 稳定性矩阵场景：选 4 条覆盖唤醒路径的场景（与 gate.py 的 STAB 同参数）。
SCEN = [
    ("pp-1p",   {"NIO_KIND": "pp",     "NIO_PAIRS": "1",  "NIO_ROUNDS": "3000",  "NIO_SIZE": "8"}),
    ("udp-1p",  {"NIO_KIND": "udp",    "NIO_PAIRS": "1",  "NIO_ROUNDS": "3000",  "NIO_SIZE": "64"}),
    ("stream",  {"NIO_KIND": "stream", "NIO_ROUNDS": "40000", "NIO_SIZE": "8"}),
    ("fanin",   {"NIO_KIND": "fanin",  "NIO_WORKERS": "16", "NIO_ROUNDS": "200", "NIO_SIZE": "8"}),
]

# --functional 默认用例：覆盖 socketpair/udp/mn 跨 M/等 fd/join/drain 路径。
FUNC_CASES = [
    "net_vthread", "net_udp_vthread", "net_mn_pp", "net_wait", "net_udp_edge",
    "net_poll_stress", "net_getpeername", "net_getsockname", "net_recvbuf",
    "310_borrow_vthread", "228_vthread_drain", "mn_container_workers", "mn_stress",
]


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def loadavg():
    try:
        with open("/proc/loadavg") as f:
            return float(f.read().split()[0])
    except Exception:
        return -1.0


def validate_pin(pin):
    """--pin 显式 CPU 列表必须在本进程 cpuset 内；否则 taskset 每跑都失败，
    会被误记成 100% 硬失败。auto/none 不校验。"""
    if pin in ("none", "auto"):
        return
    cpus = []
    for part in pin.split(","):
        if "-" in part:
            a, b = part.split("-")
            cpus.extend(range(int(a), int(b) + 1))
        else:
            cpus.append(int(part))
    allowed = set(gate.affinity())
    bad = [c for c in cpus if c not in allowed]
    if bad:
        sys.exit("stress: --pin %s 含本进程 cpuset 之外的 CPU %s（允许样例 %s）" %
                 (pin, bad[:8], sorted(allowed)[:8]))


def build_rt(args):
    os.makedirs(args.out, exist_ok=True)
    r = sh(["bash", os.path.join(HERE, "build_rt.sh"), args.worktree, args.out])
    if r.returncode != 0:
        sys.exit("stress: build_rt.sh 失败:\n" + r.stdout + r.stderr)


def asm_link(args, src, tag):
    """基线编译器 asm -> 同一 .s 分别链接 rt_base.o / rt_new.o。返回 {variant: exe}。"""
    bld = args.baseline_build
    bin_ = os.path.join(bld, "pyadamas")
    if not os.path.exists(bin_):
        sys.exit("stress: 基线编译器不存在: " + bin_)
    s = sh([bin_, "asm", src])
    if s.returncode != 0:
        sys.exit("stress: asm 失败 %s: %s" % (src, s.stderr[:400]))
    sfile = os.path.join(args.out, tag + ".s")
    with open(sfile, "w") as f:
        f.write(s.stdout)
    exes = {}
    for v in ("base", "new"):
        exe = os.path.join(args.out, "bin_%s_%s" % (tag, v))
        r = sh(["cc"] + gate.LDFLAGS + [sfile, os.path.join(args.out, "rt_%s.o" % v), "-o", exe])
        if r.returncode != 0:
            sys.exit("stress: 链接 %s/%s 失败: %s" % (tag, v, r.stderr[:400]))
        exes[v] = exe
    return exes


def check_output(kind, d, env):
    """确定性字段校验：返回 None=OK，否则错误描述。ns/wall_ns 天然不定，不比对。"""
    if d.get("kind") != kind:
        return "kind=%r" % d.get("kind")
    if d.get("ops", 0) <= 0:
        return "ops 缺失"
    if kind == "stream":
        want = int(env["NIO_ROUNDS"]) * int(env["NIO_SIZE"])
        if d.get("bytes") != want:
            return "bytes=%r != %d" % (d.get("bytes"), want)
    if d.get("ns") is None:
        return "ns 缺失"
    return None


def spin_env(spin):
    return {} if spin == "default" else {"PYADAMAS_VT_SPIN": str(spin)}


def ng_str(nogil):
    """NO_GIL 臂的显示名：None = 不设环境变量（生产默认）。"""
    return "def" if nogil is None else str(nogil)


def run_once(exe, env, m, args):
    e = dict(os.environ)
    e.update(env)
    e["PYADAMAS_VT_M"] = str(m)
    if getattr(args, "force_gil_spin", False):
        e["PYADAMAS_VT_SPIN_GIL"] = "1"
    cmd = gate.pin_args(args, m) + [exe]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=e, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "sec": args.timeout, "ns": None}
    sec = time.time() - t0
    if r.returncode != 0:
        status = "sig%d" % (-r.returncode) if r.returncode < 0 else "rc%d" % r.returncode
        err = (r.stderr or "").strip().splitlines()
        return {"status": status, "sec": sec, "ns": None, "err": err[-1] if err else ""}
    d = gate.parse(r.stdout)
    d["kind"] = None
    for line in r.stdout.splitlines():
        p = line.split()
        if len(p) >= 2 and p[0] == "kind":
            d["kind"] = p[1]
            break
    bad = check_output(env["NIO_KIND"], d, env)
    if bad:
        return {"status": "badout", "sec": sec, "ns": None, "err": bad}
    return {"status": "ok", "sec": sec, "ns": d["ns"]}


def pct(xs, p):
    if not xs:
        return 0
    return xs[min(len(xs) - 1, int(len(xs) * p / 100.0))]


def cell_stats(samples):
    xs = sorted(x for x in samples if x)
    if not xs:
        return None
    return {"n": len(xs), "min": xs[0], "med": int(statistics.median(xs)),
            "p90": pct(xs, 90), "p99": pct(xs, 99), "max": xs[-1]}


def matrix(args, variants, iters):
    rows = []
    t0 = time.time()
    l0 = loadavg()
    for name, env in SCEN:
        for m in args.ms:
            for nogil in args.nogils:
                for spin in args.spins:
                    env2 = dict(env)
                    if nogil is not None:
                        env2["PYADAMAS_VT_NO_GIL"] = str(nogil)
                    env2.update(spin_env(spin))
                    plan = [("new", iters)]
                    if "base" in variants:
                        plan.append(("base", args.base_iters))
                    # 轮流交错 new/base（每轮各跑一次）：共享机负载漂移下，
                    # 失败率/耗时对比仍是同窗口样本，避免「先跑的一方吃高负载」。
                    seq = []
                    for i in range(max(n for _, n in plan)):
                        for var, n in plan:
                            if i < n:
                                seq.append(var)
                    acc = {var: {"st": {}, "ns": [], "errs": {}} for var, _ in plan}
                    for var in seq:
                        r = run_once(args.exes[var], env2, m, args)
                        a = acc[var]
                        a["st"][r["status"]] = a["st"].get(r["status"], 0) + 1
                        if r.get("err"):
                            a["errs"][r["err"]] = a["errs"].get(r["err"], 0) + 1
                        if r["status"] == "ok":
                            a["ns"].append(r["ns"])
                    for var, n in plan:
                        a = acc[var]
                        ok = a["st"].get("ok", 0)
                        fails = n - ok
                        row = {"scenario": name, "m": m, "nogil": nogil,
                               "spin": spin, "variant": var, "iters": n,
                               "ok": ok, "fail": fails,
                               "fail_pct": 100.0 * fails / max(1, n),
                               "statuses": a["st"], "errors": a["errs"],
                               "ns": cell_stats(a["ns"])}
                        rows.append(row)
                        if fails:
                            print("  FAIL %-6s M=%d ng=%-4s spin=%-7s %-4s %d/%d %s %s" %
                                  (name, m, ng_str(nogil), spin, var, fails, n,
                                   {k: v for k, v in a["st"].items() if k != "ok"},
                                   list(a["errs"])[:2]))
    elapsed = time.time() - t0
    print("")
    print("== 稳定性矩阵（每格 iters 次；失败=abort/SEGV/挂死/输出不符）==")
    hdr = ("%-7s %2s %4s %7s %5s %5s %8s %8s %8s %8s %8s" %
           ("scen", "M", "ng", "spin", "var", "iters", "fail%", "min_ms", "med_ms", "p99_ms", "max_ms"))
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        s = r["ns"] or {}
        print("%-7s %2d %4s %7s %5s %5d %7.1f%% %8s %8s %8s %8s" %
              (r["scenario"], r["m"], ng_str(r["nogil"]), r["spin"], r["variant"], r["iters"],
               r["fail_pct"],
               "%.2f" % (s["min"] / 1e6) if s else "-",
               "%.2f" % (s["med"] / 1e6) if s else "-",
               "%.2f" % (s["p99"] / 1e6) if s else "-",
               "%.2f" % (s["max"] / 1e6) if s else "-"))
    print("elapsed %.1fs；loadavg %.2f -> %.2f" % (elapsed, l0, loadavg()))
    return rows, elapsed


def latency(args):
    rows = []
    t0 = time.time()
    l0 = loadavg()
    print("")
    print("== ping-pong RTT 分布（每行 = 1 次进程的样本分位，取 lat_runs 次的中位）==")
    hdr = ("%2s %4s %7s %6s %9s %9s %9s %9s %9s" %
           ("M", "ng", "spin", "runs", "p50_us", "p90_us", "p99_us", "p999_us", "max_us"))
    print(hdr)
    print("-" * len(hdr))
    arms = [(m, ng, spin) for m in args.lat_ms
            for ng in args.nogils for spin in args.spins]
    per = {a: [] for a in arms}
    fails = {a: 0 for a in arms}
    # 交错跑各臂（每轮把全部臂各跑一次）：共享机负载漂移下仍可横向比较分位。
    for i in range(args.lat_runs):
        for a in arms:
            d = run_lat_once(args, a[0], a[1], a[2])
            if d:
                per[a].append(d)
            else:
                fails[a] += 1
    for m, ng, spin in arms:
        xs = per[(m, ng, spin)]

        def med(k):
            ys = sorted(x[k] for x in xs if x.get(k))
            return int(statistics.median(ys)) if ys else 0

        row = {"m": m, "nogil": ng, "spin": spin, "runs": len(xs),
               "fails": fails[(m, ng, spin)],
               "p50_us": med("p50") / 1e3, "p90_us": med("p90") / 1e3,
               "p99_us": med("p99") / 1e3, "p999_us": med("p999") / 1e3,
               "max_us": med("max") / 1e3}
        rows.append(row)
        print("%2d %4s %7s %6d %9.2f %9.2f %9.2f %9.2f %9.2f" %
              (m, ng_str(ng), spin, len(xs), row["p50_us"], row["p90_us"],
               row["p99_us"], row["p999_us"], row["max_us"]))
    print("elapsed %.1fs；loadavg %.2f -> %.2f" % (time.time() - t0, l0, loadavg()))
    return rows


def run_lat_once(args, m, nogil, spin):
    env = {"NIO_ROUNDS": str(args.lat_rounds), "NIO_SIZE": "8"}
    if nogil is not None:
        env["PYADAMAS_VT_NO_GIL"] = str(nogil)
    env.update(spin_env(spin))
    e = dict(os.environ)
    e.update(env)
    e["PYADAMAS_VT_M"] = str(m)
    if getattr(args, "force_gil_spin", False):
        e["PYADAMAS_VT_SPIN_GIL"] = "1"
    cmd = gate.pin_args(args, m) + [args.exes["lat_new"]]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=e, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        return None
    if r.returncode != 0:
        return None
    d = {}
    for line in r.stdout.splitlines():
        p = line.split()
        if len(p) >= 2:
            try:
                d[p[0]] = int(p[1])
            except ValueError:
                d[p[0]] = p[1]
    for key in ("min", "p50", "p90", "p99", "p999", "max"):
        if key not in d:
            return None
    return d


def functional(args):
    cases = [c for c in (args.cases or FUNC_CASES) if os.path.exists(
        os.path.join(args.worktree, "tests", "run", c + ".py"))]
    results = []
    t0 = time.time()
    for case in cases:
        src = os.path.join(args.worktree, "tests", "run", case + ".py")
        s = sh([os.path.join(args.baseline_build, "pyadamas"), "asm", src])
        if s.returncode != 0:
            print("  SKIP %-22s asm 失败" % case)
            continue
        sfile = os.path.join(args.out, "case_%s.s" % case)
        with open(sfile, "w") as f:
            f.write(s.stdout)
        exe = os.path.join(args.out, "case_%s" % case)
        r = sh(["cc"] + gate.LDFLAGS + [sfile, os.path.join(args.out, "rt_new.o"), "-o", exe])
        if r.returncode != 0:
            print("  SKIP %-22s 链接失败" % case)
            continue
        ref = run_case(exe, 1, args, case, repeat=1)
        if ref is None:
            print("  SKIP %-22s M=1 参考失败" % case)
            continue
        bad = []
        order_only = 0
        total = 0
        for m in args.ms:
            for nogil in args.nogils:
                for i in range(args.func_iters):
                    total += 1
                    got = run_case(exe, m, args, case, nogil=nogil)
                    if got != ref:
                        # 已知 M>1 无 GIL 的跨 M 打印交错（R16 记录 220_vthread 同类）：
                        # 行序不同但行多重集相同 → 算「行序抖动」，不算内容不一致。
                        if got[0] == ref[0] and sorted(got[1].splitlines()) == sorted(ref[1].splitlines()):
                            order_only += 1
                        else:
                            bad.append("M=%d ng=%s run=%d" % (m, ng_str(nogil), i))
        results.append({"case": case, "runs": total, "fail": len(bad),
                        "order_only": order_only, "bad": bad[:5]})
        if bad:
            print("  MISMATCH %-20s %d/%d %s" % (case, len(bad), total, bad[:3]))
        elif order_only:
            print("  OK       %-20s %d/%d（另有 %d 次仅行序交错，内容一致）" %
                  (case, total, total, order_only))
        else:
            print("  OK       %-20s %d/%d" % (case, total, total))
    print("functional elapsed %.1fs" % (time.time() - t0))
    return results


def run_case(exe, m, args, case, nogil=None, repeat=1):
    env = dict(os.environ)
    env["PYADAMAS_VT_M"] = str(m)
    if nogil is not None:
        env["PYADAMAS_VT_NO_GIL"] = str(nogil)
    cmd = gate.pin_args(args, m) + [exe]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        return ("TIMEOUT", "")
    return (r.returncode, r.stdout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worktree", default=ROOT)
    ap.add_argument("--baseline-build", default=gate.default_build())
    ap.add_argument("--out", default="/tmp/netbench-stress")
    ap.add_argument("--iters", type=int, default=100, help="候选运行期每格轮数")
    ap.add_argument("--base", action="store_true", help="追加附 HEAD 运行期对照（rt_base.o）")
    ap.add_argument("--base-iters", type=int, default=20, help="对照运行期每格轮数")
    ap.add_argument("--ms", default="2,3,8")
    ap.add_argument("--nogils", default="0,1",
                    help="NO_GIL 臂，逗号分隔：0 / 1 / default（不设环境变量 = 生产默认，"
                         "M>1 无 GIL；=0 是强制回 GIL 的逃生口）")
    ap.add_argument("--spins", default="0,25",
                    help="spin 臂，逗号分隔：default / 0 / µs 预算（default=不设环境变量）")
    ap.add_argument("--force-gil-spin", action="store_true",
                    help="设置 PYADAMAS_VT_SPIN_GIL=1（复现 GIL+spin 已知不安全路径）")
    ap.add_argument("--pin", default="auto")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--latency", action="store_true", help="只跑 RTT 分位测量")
    ap.add_argument("--lat-runs", type=int, default=7)
    ap.add_argument("--lat-rounds", type=int, default=3000)
    ap.add_argument("--lat-ms", default="1,2,8")
    ap.add_argument("--functional", action="store_true", help="只跑用例输出一致性矩阵")
    ap.add_argument("--func-iters", type=int, default=10)
    ap.add_argument("--cases", default=None)
    ap.add_argument("--json", default=None)
    ap.add_argument("--only", default=None, help="只跑名字含该子串的场景")
    a = ap.parse_args()
    if not os.path.isdir(os.path.join(a.worktree, "runtime")):
        sys.exit("stress: --worktree 不是 pyadamas 仓库: " + a.worktree)
    validate_pin(a.pin)
    a.ms = [int(x) for x in a.ms.split(",")]
    a.nogils = [None if x.strip() == "default" else int(x)
                for x in a.nogils.split(",")]
    a.spins = [x.strip() for x in a.spins.split(",") if x.strip()]
    a.lat_ms = [int(x) for x in a.lat_ms.split(",")]
    global SCEN
    if a.only:
        SCEN = [(n, e) for (n, e) in SCEN if a.only in n]
    build_rt(a)
    a.exes = {}
    exes = asm_link(a, os.path.join(HERE, "bench_netio.py"), "stress")
    a.exes["new"] = exes["new"]
    a.exes["base"] = exes["base"]
    if a.latency:
        lat = asm_link(a, os.path.join(HERE, "bench_netlat.py"), "lat")
        a.exes["lat_new"] = lat["new"]
        rows = latency(a)
        out = {"mode": "latency", "rows": rows}
        bad = 0
    elif a.functional:
        rows = functional(a)
        out = {"mode": "functional", "rows": rows}
        bad = sum(r["fail"] for r in rows)
    else:
        variants = ["new"] + (["base"] if a.base else [])
        rows, elapsed = matrix(a, variants, a.iters)
        out = {"mode": "matrix", "rows": rows, "elapsed": elapsed}
        newrows = [r for r in rows if r["variant"] == "new"]
        bad = sum(r["fail"] for r in newrows)
    if a.json:
        with open(a.json, "w") as f:
            json.dump(out, f, indent=1)
        print("json:", a.json)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
