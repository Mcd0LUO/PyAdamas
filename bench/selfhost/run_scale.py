#!/usr/bin/env python3
"""Measure pyadamas build scale on the generated bench/selfhost corpora.

Method (all numbers are on this machine, same binary, same flags):
  * every clean-build rep uses PYADAMAS_NO_PROGCACHE=1, a fresh PYADAMAS_CACHE_DIR
    and --rebuild, so the module cache and the program cache are both bypassed;
  * 3 reps per data point, report the median wall clock + max peak RSS
    (GNU /usr/bin/time -f "WALL %e / RSS %M", the same counters as time -v);
  * binary size = linked output, program output = one line digest (determinism check).

Usage:
    python3 bench/selfhost/run_scale.py --pyadamas build/lead/pyadamas
    python3 bench/selfhost/run_scale.py --pyadamas /abs/path/pyadamas --reps 3 \
        --json bench/selfhost/results.json --md bench/selfhost/results.md
    python3 bench/selfhost/run_scale.py --only scale,axes,sim,startup --no-generate
"""
import argparse
import ast
import hashlib
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import gen_scale  # noqa: E402


def corpus_metrics(path):
    """Cheap structural metrics of a corpus file (CPython AST)."""
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    funcs, classes = 0, 0
    max_blocks = 0
    max_fn_lines = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            funcs += 1
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            max_fn_lines = max(max_fn_lines, span)
            blocks = 1 + sum(1 for n in ast.walk(node)
                             if isinstance(n, (ast.If, ast.While, ast.For, ast.Try)))
            max_blocks = max(max_blocks, blocks)
        elif isinstance(node, ast.ClassDef):
            classes += 1
    return {"lines": src.count("\n"), "functions": funcs, "classes": classes,
            "max_if_loop_nodes_in_one_func": max_blocks, "max_func_lines": max_fn_lines}


def measure(pyadamas, src, mode, opt="-O2", extra_env=None, cwd=None):
    """One clean build/check rep. Returns dict wall/rss or error."""
    tmp = tempfile.mkdtemp(prefix="p36s_")
    out = os.path.join(tmp, "bin")
    env = dict(os.environ)
    env["PYADAMAS_NO_PROGCACHE"] = "1"
    env["PYADAMAS_CACHE_DIR"] = os.path.join(tmp, "cache")
    if extra_env:
        env.update(extra_env)
    args = ["/usr/bin/time", "-f", "WALL %e\nRSS %M", pyadamas, mode]
    if mode == "build":
        args += [opt, "--rebuild", "-o", out, src]
    else:
        args += [src]
    proc = subprocess.run(args, capture_output=True, text=True, env=env, cwd=cwd,
                          timeout=1800)
    err = proc.stderr
    wall = rss = None
    for line in err.splitlines():
        if line.startswith("WALL "):
            wall = float(line.split()[1])
        elif line.startswith("RSS "):
            rss = int(line.split()[1])
    res = {"wall_s": wall, "rss_kb": rss, "exit": proc.returncode}
    if proc.returncode != 0:
        res["error"] = "\n".join(err.splitlines()[-8:])
    elif mode == "build":
        res["bin_bytes"] = os.path.getsize(out)
        run = subprocess.run([out], capture_output=True, text=True, timeout=600)
        last = run.stdout.strip().splitlines()[-1] if run.stdout.strip() else ""
        res["out_sha"] = hashlib.sha256(run.stdout.encode()).hexdigest()[:16]
        res["out_last"] = last
        if run.returncode != 0:
            res["run_error"] = run.stderr.strip()[-400:]
    shutil.rmtree(tmp, ignore_errors=True)
    return res


def reps(pyadamas, src, mode, opt, n, extra_env=None, cwd=None):
    runs = [measure(pyadamas, src, mode, opt, extra_env, cwd) for _ in range(n)]
    ok = [r for r in runs if r.get("exit") == 0]
    if not ok:
        return {"runs": runs, "failed": True}
    walls = [r["wall_s"] for r in ok]
    rss = [r["rss_kb"] for r in ok]
    return {"runs": runs, "failed": False,
            "wall_median": statistics.median(walls),
            "wall_min": min(walls), "wall_max": max(walls),
            "rss_max": max(rss), "rss_median": statistics.median(rss),
            "wall_spread_pct": (max(walls) - min(walls)) / min(walls) * 100.0,
            "bin_bytes": ok[-1].get("bin_bytes"),
            "out_sha": ok[-1].get("out_sha"),
            "out_last": ok[-1].get("out_last")}


def warm_cached(pyadamas, src, opt="-O2", extra_env=None, cwd=None):
    """Build once to populate the caches, then measure the cached rebuild.

    This is the pa analogue of "ccache warm": PYADAMAS_NO_PROGCACHE is unset and
    --rebuild is not passed, so the second build is a program-cache hit."""
    tmp = tempfile.mkdtemp(prefix="p36warm_")
    out = os.path.join(tmp, "bin")
    env = dict(os.environ)
    env.pop("PYADAMAS_NO_PROGCACHE", None)
    env["PYADAMAS_CACHE_DIR"] = os.path.join(tmp, "cache")
    if extra_env:
        env.update(extra_env)
    base = ["/usr/bin/time", "-f", "WALL %e\nRSS %M", pyadamas, "build", opt,
            "-o", out, src]
    first = subprocess.run(base, capture_output=True, text=True, env=env, cwd=cwd,
                           timeout=1800)
    env2 = dict(env)
    env2["PYADAMAS_PROGCACHE_DEBUG"] = "1"
    second = subprocess.run(base, capture_output=True, text=True, env=env2, cwd=cwd,
                            timeout=1800)
    wall = rss = None
    for line in second.stderr.splitlines():
        if line.startswith("WALL "):
            wall = float(line.split()[1])
        elif line.startswith("RSS "):
            rss = int(line.split()[1])
    hit = "[progcache] hit" in second.stderr
    shutil.rmtree(tmp, ignore_errors=True)
    return {"first_exit": first.returncode, "exit": second.returncode,
            "wall_s": wall, "rss_kb": rss, "cache_hit": hit}


def fmt_row(label, r):
    if r.get("failed"):
        return "| {0} | FAILED | | | | |".format(label)
    return "| {0} | {1:.2f} | {2:.2f} | {3:d} | {4} | {5} |".format(
        label, r["wall_median"], r["wall_min"], r["rss_max"],
        r["bin_bytes"] if r["bin_bytes"] else "-", r["out_sha"])


def probe_env(pyadamas):
    return {
        "host": platform.node(),
        "cpu": platform.processor() or "unknown",
        "nproc": os.cpu_count(),
        "kernel": platform.platform(),
        "pyadamas": pyadamas,
        "pyadamas_ver": subprocess.run([pyadamas, "--help"], capture_output=True,
                                       text=True).stdout.splitlines()[0],
        "loadavg": list(os.getloadavg()),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pyadamas", default=os.path.join(ROOT, "build", "lead", "pyadamas"))
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--only", default="startup,scale,axes,sim")
    ap.add_argument("--no-generate", action="store_true")
    ap.add_argument("--json", default=os.path.join(HERE, "results.json"))
    ap.add_argument("--md", default=os.path.join(HERE, "results.md"))
    ap.add_argument("--jobs-modes",
                    default="JOBS=1:PYADAMAS_JOBS=1;JOBS=8(default):PYADAMAS_JOBS=8;J8+EMIT3:PYADAMAS_JOBS=8,PYADAMAS_JOBS_EMIT=3",
                    help="semicolon list of label:ENV=VAL[,ENV=VAL] for the multi-module build")

    args = ap.parse_args(argv)
    only = set(args.only.split(","))
    if not args.no_generate:
        subprocess.run([sys.executable, os.path.join(HERE, "gen_scale.py"), "all"],
                       cwd=ROOT, check=True)
    env_info = probe_env(args.pyadamas)
    out = {"env": env_info, "reps": args.reps, "points": {}}
    md = ["# pyadamas self-host build-scale measurements (generated)",
          "",
          "env: {0} / {1}, nproc={2}, reps={3} (median wall, max RSS).".format(
              env_info["pyadamas_ver"], env_info["kernel"], env_info["nproc"], args.reps),
          ""]

    if "startup" in only:
        tmp = tempfile.mkdtemp(prefix="p36start_")
        src = os.path.join(tmp, "hello.py")
        open(src, "w").write('print("hello")\n')
        r = reps(args.pyadamas, src, "build", "-O2", args.reps)
        out["points"]["startup_hello"] = r
        md += ["## startup floor (hello world)", "",
               "| corpus | wall_s | wall_min | RSS_kb | bin_bytes | out_sha |",
               "|---|---|---|---|---|---|", fmt_row("hello.py (1 line)", r), ""]
        shutil.rmtree(tmp, ignore_errors=True)

    if "scale" in only:
        md += ["## single-module scale (real stdlib core x copies + filler)",
               "",
               "| corpus | wall_s | wall_min | RSS_kb | bin_bytes | out_sha |",
               "|---|---|---|---|---|---|"]
        rows = []
        for target in (10000, 30000, 60000, 100000):
            path = os.path.join(HERE, "scale_{0}k.py".format(target // 1000))
            if not os.path.exists(path):
                continue
            r2 = reps(args.pyadamas, path, "build", "-O2", args.reps)
            r0 = reps(args.pyadamas, path, "build", "-O0", args.reps)
            rchk = reps(args.pyadamas, path, "check", "-O2", args.reps)
            m = corpus_metrics(path)
            point = {"metrics": m, "O2": r2, "O0": r0, "check": rchk}
            if not r2.get("failed") and not r0.get("failed"):
                point["opt_delta_s"] = r2["wall_median"] - r0["wall_median"]
                point["lines_per_s_O2"] = m["lines"] / r2["wall_median"]
                point["lines_per_s_O0"] = m["lines"] / r0["wall_median"]
            out["points"]["scale_{0}k".format(target // 1000)] = point
            md.append(fmt_row("scale_{0}k (lines={1}, funcs={2}, max_br={3})".format(
                target // 1000, m["lines"], m["functions"],
                m["max_if_loop_nodes_in_one_func"]), r2))
            rows.append(point)
        out["points"]["scale_table"] = rows
        md.append("")

    if "axes" in only:
        md += ["## axis A: blocks in ONE function (sequential if-branches)",
               "",
               "| K ifs | lines | O2 wall_s | O2 min | O0 wall_s | opt delta_s | RSS_kb | ratio O2/O0 |",
               "|---|---|---|---|---|---|---|---|"]
        for k in (160, 320, 640, 1280, 2560, 5120):
            path = os.path.join(HERE, "axis_blocks_k{0}.py".format(k))
            if not os.path.exists(path):
                continue
            r2 = reps(args.pyadamas, path, "build", "-O2", args.reps)
            r0 = reps(args.pyadamas, path, "build", "-O0", args.reps)
            point = {"K": k, "O2": r2, "O0": r0, "metrics": corpus_metrics(path)}
            if not r2.get("failed") and not r0.get("failed"):
                point["opt_delta_s"] = r2["wall_median"] - r0["wall_median"]
                point["opt_ratio"] = r2["wall_median"] / max(r0["wall_median"], 1e-9)
                md.append("| {0} | {1} | {2:.2f} | {3:.2f} | {4:.2f} | {5:.2f} | {6} | {7:.1f} |".format(
                    k, point["metrics"]["lines"], r2["wall_median"], r2["wall_min"],
                    r0["wall_median"], point["opt_delta_s"], r2["rss_max"],
                    point["opt_ratio"]))
            out["points"]["axis_blocks_k{0}".format(k)] = point
        md.append("")

        md += ["## axis B: small functions per module",
               "",
               "| M funcs | lines | O2 wall_s | O2 min | O0 wall_s | opt delta_s | RSS_kb |",
               "|---|---|---|---|---|---|---|"]
        for m in (250, 500, 1000, 2000, 4000):
            path = os.path.join(HERE, "axis_funcs_m{0}.py".format(m))
            if not os.path.exists(path):
                continue
            r2 = reps(args.pyadamas, path, "build", "-O2", args.reps)
            r0 = reps(args.pyadamas, path, "build", "-O0", args.reps)
            point = {"M": m, "O2": r2, "O0": r0, "metrics": corpus_metrics(path)}
            if not r2.get("failed") and not r0.get("failed"):
                point["opt_delta_s"] = r2["wall_median"] - r0["wall_median"]
                point["lines_per_s_O2"] = point["metrics"]["lines"] / r2["wall_median"]
                md.append("| {0} | {1} | {2:.2f} | {3:.2f} | {4:.2f} | {5:.2f} | {6} |".format(
                    m, point["metrics"]["lines"], r2["wall_median"], r2["wall_min"],
                    r0["wall_median"], point["opt_delta_s"], r2["rss_max"]))
            out["points"]["axis_funcs_m{0}".format(m)] = point
        md.append("")

    if "sim" in only:
        sim_root = os.path.join(HERE, "selfhost_sim")
        proj = None
        if os.path.isdir(sim_root):
            for name in sorted(os.listdir(sim_root)):
                cand = os.path.join(sim_root, name, "main.py")
                if os.path.exists(cand):
                    proj = os.path.dirname(cand)
        if proj:
            main_py = os.path.join(proj, "main.py")
            mods = sorted(f for f in os.listdir(proj) if re.match(r"mod_\d+\.py$", f))
            total_lines = sum(open(os.path.join(proj, f), encoding="utf-8").read().count("\n")
                              for f in mods)
            md += ["## self-host build simulation: {0} modules / {1} lines".format(
                len(mods), total_lines), "",
                "| mode | wall_s | wall_min | RSS_kb | bin_bytes | out_sha |",
                "|---|---|---|---|---|---|"]
            # Some original stdlib modules are not contract-clean when compiled as
            # project modules (for example weakref.WeakValueDictionary methods are
            # dynamic); the contract scan is an independent pass that does not change
            # codegen, so it is disabled here and the fact is recorded in the report.
            base_env = {"PYADAMAS_STRICT_CONTRACT": "0"}
            modes = []
            for spec in args.jobs_modes.split(";"):
                spec = spec.strip()
                if not spec:
                    continue
                label, _, kv = spec.partition(":")
                env = dict(base_env)
                if kv:
                    for pair in kv.split(","):
                        key, _, val = pair.partition("=")
                        env[key] = val
                modes.append((label, env))
            if not modes:
                modes = [("default", dict(base_env))]
            sim_points = {}
            for label, env in modes:
                r = reps(args.pyadamas, main_py, "build", "-O2", args.reps, env, cwd=proj)
                sim_points[label] = r
                md.append(fmt_row(label, r))
            out["points"]["sim"] = {"dir": proj, "modules": len(mods),
                                    "total_lines": total_lines, "modes": sim_points}
            lines_per_mod = [open(os.path.join(proj, f), encoding="utf-8").read().count("\n")
                             for f in mods]
            out["points"]["sim"]["lines_per_module"] = {
                "min": min(lines_per_mod), "max": max(lines_per_mod),
                "median": statistics.median(lines_per_mod)}
            warm = warm_cached(args.pyadamas, main_py, "-O2",
                               {"PYADAMAS_STRICT_CONTRACT": "0"}, cwd=proj)
            out["points"]["sim"]["warm_cached"] = warm
            md += ["", "warm program-cache rebuild (same source, cache populated): "
                   "{0:.2f}s (hit={1})".format(warm["wall_s"] or -1, warm["cache_hit"])]
            sample = mods[len(mods) // 2]
            sample_path = os.path.join(proj, sample)
            rsm = reps(args.pyadamas, sample_path, "build", "-O2", args.reps,
                       {"PYADAMAS_STRICT_CONTRACT": "0"}, cwd=proj)
            out["points"]["sim_sample_module"] = {"name": sample, "result": rsm,
                                                   "lines": open(sample_path).read().count("\n")}
            if not rsm.get("failed"):
                md += ["", "sample module {0} ({1} lines): median {2:.2f}s, RSS {3} KB".format(
                    sample, out["points"]["sim_sample_module"]["lines"],
                    rsm["wall_median"], rsm["rss_max"])]
            md.append("")

    out["loadavg_after"] = list(os.getloadavg())
    if args.json:
        open(args.json, "w", encoding="utf-8").write(json.dumps(out, indent=2))
    if args.md:
        open(args.md, "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
