#!/usr/bin/env python3
"""Same-machine benchmark for the opt-in P22 pipeline passes.

Compares the real --opt-level=2 --opt=pipe product against an explicit chain
extracted from opt_pipe_plan (verified byte-equal), then against the same
chain with sccp,gvn,dse inserted before the terminal scalar_ssa and a third
variant adding escape. Timing rounds disable --opt-report; per-pass counts
are collected separately. All failures and timeouts fail closed.
"""
import argparse
import datetime
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 1
P22_EXTRAS = ("sccp", "gvn", "dse")
ESCAPE_EXTRAS = ("sccp", "gvn", "dse", "escape")
ALLOWED_VARIANTS = ("baseline", "p22", "escape")
PASS_REPORT_FIELDS = {
    "sccp": ("folded_branches", "unreachable_blocks", "changed_funcs"),
    "gvn": ("reused_exprs", "reused_loads", "changed_funcs"),
    "dse": ("deleted_stores", "changed_funcs"),
    "escape": ("lists", "tuples", "changed_funcs"),
}


class BenchError(RuntimeError):
    pass


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def summary_ms(values):
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return {"n": 0}
    p10_rank = max(1, (n + 9) // 10)
    median = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2.0
    return {
        "n": n,
        "min_ms": vals[0],
        "p10_ms": vals[p10_rank - 1],
        "median_ms": median,
        "max_ms": vals[-1],
        "mean_ms": sum(vals) / n,
    }


def ratio_median(numer, denom):
    ratios = []
    i = 0
    while i < len(numer) and i < len(denom):
        if denom[i] > 0:
            ratios.append(numer[i] / denom[i])
        i += 1
    if not ratios:
        return None
    ratios.sort()
    n = len(ratios)
    return ratios[n // 2] if n % 2 else (ratios[n // 2 - 1] + ratios[n // 2]) / 2.0


def clean_env(repo_root=ROOT):
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("PYADAMAS_") or key == "CANON_IR_TEXT":
            del env[key]
    env["PYADAMAS_CODEGEN_JOBS"] = "1"
    env["PYADAMAS_SCALAR_SSA"] = "1"
    env["CANON_IR_TEXT"] = "1"
    env["PYADAMAS_NO_PROGCACHE"] = "1"
    env["PYADAMAS_STDLIB_DIR"] = str(Path(repo_root) / "stdlib")
    return env


def load_pipe_plan(repo_root=ROOT):
    repo_root = Path(repo_root).resolve()
    tools_dir = str(repo_root / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import selfhost_manifest
    old = os.environ.get("PYADAMAS_SCALAR_SSA")
    os.environ["PYADAMAS_SCALAR_SSA"] = "1"
    try:
        ns = selfhost_manifest.load_ir_reference(("opt_registry.py", "opt_pipe.py"))
        ns["os"] = os
        ns["sys"] = sys
        plan = list(ns["opt_pipe_plan"](False))
    finally:
        if old is None:
            os.environ.pop("PYADAMAS_SCALAR_SSA", None)
        else:
            os.environ["PYADAMAS_SCALAR_SSA"] = old
    if not plan or plan[-1] != "scalar_ssa":
        raise BenchError("real opt_pipe_plan does not end in scalar_ssa")
    return plan


def chain_with_extras(plan, extras):
    plan = list(plan)
    if not plan or plan[-1] != "scalar_ssa":
        raise BenchError("explicit chain requires terminal scalar_ssa")
    extras = list(extras)
    for extra in extras:
        if extra == "":
            raise BenchError("empty pass name in chain extras")
        if extra in plan:
            raise BenchError("extra pass already in pipe plan: " + extra)
    return ",".join(plan[:-1] + extras + [plan[-1]])


def build_chains(plan):
    return {
        "baseline": chain_with_extras(plan, ()),
        "p22": chain_with_extras(plan, P22_EXTRAS),
        "escape": chain_with_extras(plan, ESCAPE_EXTRAS),
    }


def chain_parts(spec):
    return [p.strip() for p in spec.split(",")]


def parse_opt_reports(text):
    reports = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("opt="):
            continue
        m = re.match(r"^opt=([A-Za-z_][A-Za-z0-9_]*)(.*)$", line)
        if not m:
            continue
        name = m.group(1)
        rest = m.group(2)
        fields = {}
        for key, val in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)=(-?[0-9]+)", rest):
            fields[key] = int(val)
        reports.append({"line": line, "pass": name, "fields": fields})
    return reports


def require_report(reports, name):
    for item in reports:
        if item["pass"] == name:
            fields = item["fields"]
            for key in PASS_REPORT_FIELDS.get(name, ()):
                if key not in fields:
                    raise BenchError("report opt=" + name + " missing field " + key +
                                     ": " + item["line"])
            return item
    raise BenchError("missing opt=" + name + " report line")


def find_chain_report(reports):
    for item in reports:
        if item["pass"] == "chain":
            return item
    return None


class RunBudget:
    def __init__(self, seconds):
        self.deadline = None if seconds is None or seconds <= 0 else time.monotonic() + seconds

    def limit(self, timeout, label):
        if self.deadline is None:
            return timeout
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise BenchError("time budget exhausted before " + label)
        return min(timeout, remaining)


def run_step(argv, env, timeout, budget, cwd, label):
    limit = budget.limit(timeout, label)
    t0 = time.perf_counter_ns()
    try:
        proc = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, timeout=limit)
    except subprocess.TimeoutExpired:
        raise BenchError(label + " timed out after %.3fs" % limit)
    except OSError as exc:
        raise BenchError(label + " could not start: " + str(exc))
    elapsed_ms = (time.perf_counter_ns() - t0) / 1e6
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        tail = detail[-1] if detail else ""
        raise BenchError(label + " failed rc=" + str(proc.returncode) +
                         ((": " + tail) if tail else ""))
    return proc, elapsed_ms


def artifact_paths(base):
    base = Path(base)
    asm = base.with_suffix(".s")
    ir = base.with_suffix(".s.ir")
    exe = base
    return asm, ir, exe


def compile_cmd(compiler, src, asm, opt_spec, pin_prefix, report):
    argv = list(pin_prefix) + [str(compiler), str(src), str(asm),
                               "--mode=canonical", "--opt-level=2",
                               "--opt=" + opt_spec]
    if report:
        argv.append("--opt-report")
    return argv


def link_cmd(cc, asm, exe, rt, pin_prefix):
    return list(pin_prefix) + [str(cc), "-o", str(exe), str(asm), str(rt),
                               "-lm", "-ldl", "-lpthread"]


def compile_once(compiler, src, base, opt_spec, env, timeout, budget, pin_prefix, report):
    base = Path(base)
    base.parent.mkdir(parents=True, exist_ok=True)
    asm, ir, _ = artifact_paths(base)
    for path in (asm, ir):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    argv = compile_cmd(compiler, src, asm, opt_spec, pin_prefix, report)
    label = "compile " + Path(src).name + " opt=" + opt_spec
    proc, elapsed = run_step(argv, env, timeout, budget, base.parent, label)
    if not asm.is_file():
        raise BenchError(label + " did not produce " + str(asm))
    if not ir.is_file():
        raise BenchError(label + " did not produce IR " + str(ir))
    return proc, elapsed


def link_once(cc, asm, exe, rt, env, timeout, budget, pin_prefix, label):
    exe = Path(exe)
    exe.parent.mkdir(parents=True, exist_ok=True)
    try:
        exe.unlink()
    except FileNotFoundError:
        pass
    argv = link_cmd(cc, asm, exe, rt, pin_prefix)
    proc, elapsed = run_step(argv, env, timeout, budget, exe.parent, label)
    if not exe.is_file():
        raise BenchError(label + " did not produce " + str(exe))
    return proc, elapsed


def run_program(exe, env, timeout, budget, pin_prefix, label):
    argv = list(pin_prefix) + [str(exe)]
    return run_step(argv, env, timeout, budget, exe.parent, label)


def round_order(variants, r):
    order = list(variants)
    if order:
        k = r % len(order)
        order = order[k:] + order[:k]
        if r % 2 == 1:
            order.reverse()
    return order


def cpython_reference(src, env, timeout, budget):
    argv = [sys.executable, str(src)]
    label = "cpython reference " + Path(src).name
    proc, _ = run_step(argv, env, timeout, budget, Path(src).resolve().parent, label)
    return proc.stdout


def probe_version(compiler, env, timeout):
    try:
        proc = subprocess.run([str(compiler), "--version"], env=env,
                              capture_output=True, timeout=timeout)
        out = (proc.stdout + proc.stderr).decode("utf-8", "replace").strip()
        return out.splitlines()[0] if out else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def cpu_model():
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def loadavg():
    try:
        with open("/proc/loadavg", encoding="utf-8") as f:
            parts = f.read().split()
        return {"1m": float(parts[0]), "5m": float(parts[1]), "15m": float(parts[2])}
    except (OSError, ValueError, IndexError):
        return {}


def pin_setup(args):
    if args.no_pin:
        return None, []
    bench_dir = str(ROOT / "bench")
    if bench_dir not in sys.path:
        sys.path.insert(0, bench_dir)
    try:
        import pinbench
        cpu = pinbench.pick_cpu(args.pin_cpu)
        if cpu is not None:
            pinbench.warm_cpu(cpu)
    except SystemExit as exc:
        raise BenchError(str(exc))
    if cpu is None:
        return None, []
    return cpu, ["taskset", "-c", str(cpu)]


def sample_paths(sample_dir, names):
    sample_dir = Path(sample_dir)
    if names:
        paths = []
        for name in names:
            p = Path(name)
            if not p.is_absolute():
                p = sample_dir / name
            if not p.is_file():
                raise BenchError("sample not found: " + str(p))
            paths.append(p.resolve())
        return paths
    paths = sorted(p.resolve() for p in sample_dir.glob("*.py"))
    if not paths:
        raise BenchError("no benchmark samples in " + str(sample_dir))
    return paths


def parse_variants(spec):
    names = [x.strip() for x in spec.split(",") if x.strip()]
    if not names:
        raise BenchError("--variants is empty")
    for name in names:
        if name not in ALLOWED_VARIANTS:
            raise BenchError("unknown variant: " + name)
    if "baseline" not in names:
        raise BenchError("baseline variant is required")
    if len(set(names)) != len(names):
        raise BenchError("duplicate variant in --variants")
    return [name for name in ALLOWED_VARIANTS if name in names]


def collect_counts(src, chains, variants, extras_by_variant, work, compiler, env,
                   timeout, budget, pin_prefix):
    report_dir = work / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    single_names = []
    for variant in variants:
        for name in extras_by_variant.get(variant, ()):
            if name not in single_names:
                single_names.append(name)
    single = {}
    for name in single_names:
        base = report_dir / (src.stem + "_single_" + name)
        proc, _ = compile_once(compiler, src, base, name, env, timeout, budget,
                               pin_prefix, True)
        reports = parse_opt_reports(proc.stderr.decode("utf-8", "replace"))
        item = require_report(reports, name)
        single[name] = {"line": item["line"], "fields": item["fields"]}
    chain = {}
    for variant in variants:
        if not extras_by_variant.get(variant):
            continue
        spec = chains[variant]
        base = report_dir / (src.stem + "_chain_" + variant)
        proc, _ = compile_once(compiler, src, base, spec, env, timeout, budget,
                               pin_prefix, True)
        reports = parse_opt_reports(proc.stderr.decode("utf-8", "replace"))
        chain_line = find_chain_report(reports)
        if chain_line is None:
            raise BenchError("missing opt=chain report for " + variant)
        passes = {}
        for name in extras_by_variant[variant]:
            item = require_report(reports, name)
            passes[name] = {"line": item["line"], "fields": item["fields"]}
        chain[variant] = {"line": chain_line["line"], "passes": passes}
    return {"single": single, "chain": chain}


def run_sample(src, args, plan, chains, variants, extras_by_variant, work, compiler, rt,
               cc, env, timeout, budget, pin_prefix, cpu):
    sample_work = work / src.stem
    sample_work.mkdir(parents=True, exist_ok=True)
    cpython_out = cpython_reference(src, env, timeout, budget)
    counts = collect_counts(src, chains, variants, extras_by_variant, sample_work,
                            compiler, env, timeout, budget, pin_prefix)
    # Verify the explicit baseline chain is byte-identical to the real pipe.
    equiv_dir = sample_work / "equiv"
    equiv_dir.mkdir(parents=True, exist_ok=True)
    pipe_proc, _ = compile_once(compiler, src, equiv_dir / "pipe", "pipe", env,
                                timeout, budget, pin_prefix, False)
    base_proc, _ = compile_once(compiler, src, equiv_dir / "baseline", chains["baseline"],
                                env, timeout, budget, pin_prefix, False)
    pipe_asm, pipe_ir, _ = artifact_paths(equiv_dir / "pipe")
    base_asm, base_ir, _ = artifact_paths(equiv_dir / "baseline")
    if pipe_asm.read_bytes() != base_asm.read_bytes():
        raise BenchError("explicit baseline assembly differs from pipe for " + src.name)
    if pipe_ir.read_bytes() != base_ir.read_bytes():
        raise BenchError("explicit baseline IR differs from pipe for " + src.name)
    pipe_exe = equiv_dir / "pipe_bin"
    link_once(cc, pipe_asm, pipe_exe, rt, env, timeout, budget, pin_prefix,
              "pipe link " + src.name)
    pipe_run, _ = run_program(pipe_exe, env, timeout, budget, pin_prefix,
                              "pipe run " + src.name)
    if pipe_run.stdout != cpython_out:
        raise BenchError("pipe output differs from CPython for " + src.name)
    equivalence = {
        "pipe_vs_baseline_asm_equal": True,
        "pipe_vs_baseline_ir_equal": True,
        "pipe_asm_sha256": sha256_file(pipe_asm),
        "baseline_asm_sha256": sha256_file(base_asm),
        "pipe_ir_sha256": sha256_file(pipe_ir),
        "baseline_ir_sha256": sha256_file(base_ir),
        "pipe_output_matches_cpython": True,
    }
    warmup = max(0, args.warmup)
    timing = {}
    for variant in variants:
        timing[variant] = {
            "compile_ms": [],
            "link_ms": [],
            "run_ms": [],
            "sizes": None,
            "sha256": None,
            "exe_sha256": None,
            "exe_sha256_stable": True,
            "exe_size_stable": True,
            "output_sha256": None,
            "output_bytes": None,
        }
        vdir = sample_work / "run" / variant
        vdir.mkdir(parents=True, exist_ok=True)
        base = vdir / "prog"
        asm, ir, exe = artifact_paths(base)
        spec = chains[variant]
        for _ in range(warmup):
            _, _ = compile_once(compiler, src, base, spec, env, timeout, budget,
                                pin_prefix, False)
            _, _ = link_once(cc, asm, exe, rt, env, timeout, budget, pin_prefix,
                             "warmup link " + variant + " " + src.name)
            proc, _ = run_program(exe, env, timeout, budget, pin_prefix,
                                  "warmup run " + variant + " " + src.name)
            if proc.stdout != cpython_out:
                raise BenchError("warmup output differs from CPython for " +
                                 src.name + " " + variant)
    for r in range(args.rounds):
        order = round_order(variants, r)
        for current in order:
            cdir = sample_work / "run" / current
            cdir.mkdir(parents=True, exist_ok=True)
            cbase = cdir / "prog"
            casm, cir, cexe = artifact_paths(cbase)
            cspec = chains[current]
            _, c_ms = compile_once(compiler, src, cbase, cspec, env, timeout,
                                   budget, pin_prefix, False)
            _, l_ms = link_once(cc, casm, cexe, rt, env, timeout, budget,
                                pin_prefix, "link " + current + " " + src.name)
            proc, r_ms = run_program(cexe, env, timeout, budget, pin_prefix,
                                     "run " + current + " " + src.name)
            if proc.stdout != cpython_out:
                raise BenchError("output differs from CPython for " + src.name +
                                 " " + current)
            rec = timing[current]
            cur_sizes = {
                "asm_bytes": casm.stat().st_size,
                "ir_bytes": cir.stat().st_size,
                "exe_bytes": cexe.stat().st_size,
            }
            cur_shas = {
                "asm": sha256_file(casm),
                "ir": sha256_file(cir),
            }
            cur_exe_sha = sha256_file(cexe)
            if rec["sizes"] is None:
                rec["sizes"] = cur_sizes
                rec["sha256"] = cur_shas
                rec["exe_sha256"] = cur_exe_sha
            else:
                if (rec["sha256"] != cur_shas or
                        rec["sizes"]["asm_bytes"] != cur_sizes["asm_bytes"] or
                        rec["sizes"]["ir_bytes"] != cur_sizes["ir_bytes"]):
                    raise BenchError("non-deterministic compiler artifacts for " +
                                     src.name + " " + current)
                if rec["sizes"]["exe_bytes"] != cur_sizes["exe_bytes"]:
                    rec["exe_size_stable"] = False
                if rec["exe_sha256"] != cur_exe_sha:
                    rec["exe_sha256_stable"] = False
                rec["exe_sha256"] = cur_exe_sha
                rec["sizes"]["exe_bytes"] = cur_sizes["exe_bytes"]
            rec["compile_ms"].append(c_ms)
            rec["link_ms"].append(l_ms)
            rec["run_ms"].append(r_ms)
            rec["output_sha256"] = sha256_bytes(proc.stdout)
            rec["output_bytes"] = len(proc.stdout)
    variant_results = {}
    for variant in variants:
        rec = timing[variant]
        if len(rec["compile_ms"]) != args.rounds:
            raise BenchError("internal round accounting mismatch for " + variant)
        run_stats = summary_ms(rec["run_ms"])
        if run_stats["median_ms"] < args.min_run_ms:
            raise BenchError("sample too short for " + src.name + " " + variant +
                             ": median run %.3fms < %.3fms" %
                             (run_stats["median_ms"], args.min_run_ms))
        variant_results[variant] = {
            "compile_ms": summary_ms(rec["compile_ms"]),
            "link_ms": summary_ms(rec["link_ms"]),
            "run_ms": run_stats,
            "samples": {
                "compile_ms": rec["compile_ms"],
                "link_ms": rec["link_ms"],
                "run_ms": rec["run_ms"],
            },
            "sizes": rec["sizes"],
            "sha256": rec["sha256"],
            "exe_sha256": rec["exe_sha256"],
            "exe_sha256_stable": rec["exe_sha256_stable"],
            "exe_size_stable": rec["exe_size_stable"],
            "output_sha256": rec["output_sha256"],
            "output_bytes": rec["output_bytes"],
            "output_matches_cpython": True,
            "output_matches_baseline": True,
        }
    if "baseline" in variant_results:
        base = variant_results["baseline"]
        for variant in variants:
            if variant == "baseline":
                continue
            cur = variant_results[variant]
            cur["ratios_vs_baseline"] = {
                "compile_median": ratio_median(cur["samples"]["compile_ms"],
                                               base["samples"]["compile_ms"]),
                "link_median": ratio_median(cur["samples"]["link_ms"],
                                            base["samples"]["link_ms"]),
                "run_median": ratio_median(cur["samples"]["run_ms"],
                                           base["samples"]["run_ms"]),
            }
    return {
        "name": src.name,
        "path": str(src.relative_to(ROOT)) if str(src).startswith(str(ROOT)) else str(src),
        "sha256": sha256_file(src),
        "size_bytes": src.stat().st_size,
        "cpython": {
            "returncode": 0,
            "stdout_sha256": sha256_bytes(cpython_out),
            "stdout_bytes": len(cpython_out),
        },
        "equivalence": equivalence,
        "counts": counts,
        "variants": variant_results,
    }


def run_benchmark(args):
    compiler = Path(args.compiler).resolve()
    if not compiler.is_file():
        raise BenchError("compiler not found: " + str(compiler))
    rt = Path(args.rt).resolve() if args.rt else compiler.parent / "rt.o"
    if not rt.is_file():
        raise BenchError("runtime object not found: " + str(rt))
    cc = args.cc
    if shutil.which(cc) is None:
        raise BenchError("cc not found: " + cc)
    json_path = Path(args.json).resolve()
    if json_path.exists():
        raise BenchError("refusing to overwrite existing report: " + str(json_path))
    compiler_sha_start = sha256_file(compiler)
    rt_sha_start = sha256_file(rt)
    variants = parse_variants(args.variants)
    samples = sample_paths(args.sample_dir, args.samples)
    plan = load_pipe_plan(ROOT)
    chains = build_chains(plan)
    if chains["baseline"] != ",".join(plan):
        raise BenchError("internal baseline chain mismatch")
    extras_by_variant = {
        "baseline": (),
        "p22": P22_EXTRAS,
        "escape": ESCAPE_EXTRAS,
    }
    timeout = args.timeout
    if timeout <= 0:
        raise BenchError("--timeout must be > 0")
    if args.rounds < 1:
        raise BenchError("--rounds must be >= 1")
    if args.warmup < 0:
        raise BenchError("--warmup must be >= 0")
    if args.min_run_ms < 0:
        raise BenchError("--min-run-ms must be >= 0")
    budget = RunBudget(args.time_budget)
    env = clean_env(ROOT)
    cpu, pin_prefix = pin_setup(args)
    load_start = loadavg()
    work = None
    cleanup = False
    try:
        if args.work_dir:
            work = Path(args.work_dir).resolve()
            if work.exists():
                raise BenchError("refusing to reuse existing work dir: " + str(work))
            work.mkdir(parents=True)
            cleanup = False
        else:
            work = Path(tempfile.mkdtemp(prefix="pyadamas-p22-bench-"))
            cleanup = True
        sample_results = []
        for src in samples:
            sample_results.append(run_sample(
                src, args, plan, chains, variants, extras_by_variant, work,
                compiler, rt, cc, env, timeout, budget, pin_prefix, cpu))
        version = probe_version(compiler, env, timeout)
        compiler_sha_end = sha256_file(compiler)
        rt_sha_end = sha256_file(rt)
        if compiler_sha_end != compiler_sha_start:
            raise BenchError("compiler changed during measurement: " + str(compiler))
        if rt_sha_end != rt_sha_start:
            raise BenchError("runtime object changed during measurement: " + str(rt))
        report = {
            "schema": SCHEMA,
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "platform": {
                "system": platform.system(),
                "release": platform.release(),
                "machine": platform.machine(),
                "platform": platform.platform(),
                "python": platform.python_version(),
                "cpu_model": cpu_model(),
                "cpu_count": os.cpu_count(),
                "loadavg_start": load_start,
                "loadavg_end": loadavg(),
            },
            "compiler": {
                "path": str(compiler),
                "sha256": compiler_sha_start,
                "start_sha256": compiler_sha_start,
                "end_sha256": compiler_sha_end,
                "unchanged": True,
                "size_bytes": compiler.stat().st_size,
                "version": version,
            },
            "runtime_object": {
                "path": str(rt),
                "sha256": rt_sha_start,
                "start_sha256": rt_sha_start,
                "end_sha256": rt_sha_end,
                "unchanged": True,
                "size_bytes": rt.stat().st_size,
            },
            "pipeline": {
                "pipe_plan": plan,
                "pipe_plan_length": len(plan),
                "baseline_chain": chains["baseline"],
                "baseline_chain_length": len(chain_parts(chains["baseline"])),
                "p22_chain": chains["p22"],
                "p22_chain_length": len(chain_parts(chains["p22"])),
                "escape_chain": chains["escape"],
                "escape_chain_length": len(chain_parts(chains["escape"])),
                "insert_before": "scalar_ssa",
                "variants": variants,
            },
            "measurement": {
                "rounds": args.rounds,
                "warmup": args.warmup,
                "timeout_sec": timeout,
                "time_budget_sec": args.time_budget,
                "min_run_ms": args.min_run_ms,
                "pinned": cpu is not None,
                "pin_cpu": cpu,
                "cc": cc,
                "codegen_workers": 1,
                "timing_opt_report": False,
                "counts_collected_separately": True,
                "round_orders": [round_order(variants, r) for r in range(args.rounds)],
            },
            "samples": sample_results,
        }
        json_path.parent.mkdir(parents=True, exist_ok=True)
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
            f.write("\n")
        return report
    finally:
        if cleanup and work is not None:
            shutil.rmtree(work, ignore_errors=True)


def build_parser():
    parser = argparse.ArgumentParser(description="Same-machine opt-in P22 benchmark")
    parser.add_argument("--compiler", default=os.environ.get("PYADAMAS_BIN",
                        str(ROOT / "build/native/pyadamas")))
    parser.add_argument("--rt", default=None)
    parser.add_argument("--cc", default=os.environ.get("CC", "cc"))
    parser.add_argument("--sample-dir", default=str(ROOT / "bench/p22"))
    parser.add_argument("--samples", nargs="*", default=None,
                        help="sample basenames (default: all .py in sample dir)")
    parser.add_argument("--variants", default="baseline,p22,escape",
                        help="comma list from baseline,p22,escape (baseline required)")
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--time-budget", type=float, default=900.0)
    parser.add_argument("--min-run-ms", type=float, default=20.0)
    parser.add_argument("--json", required=True)
    parser.add_argument("--pin-cpu", default="auto")
    parser.add_argument("--no-pin", action="store_true")
    parser.add_argument("--work-dir", default=None)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        report = run_benchmark(args)
    except BenchError as exc:
        print("p22_bench: error: " + str(exc), file=sys.stderr)
        return 1
    print("p22_bench: OK compiler=%s plan=%d variants=%s" %
          (report["compiler"]["path"], report["pipeline"]["pipe_plan_length"],
           ",".join(report["pipeline"]["variants"])))
    for sample in report["samples"]:
        parts = []
        for variant in report["pipeline"]["variants"]:
            st = sample["variants"][variant]
            parts.append("%s c=%.2f l=%.2f r=%.2f" % (
                variant, st["compile_ms"]["median_ms"],
                st["link_ms"]["median_ms"], st["run_ms"]["median_ms"]))
        print("  %s: %s" % (sample["name"], " | ".join(parts)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
