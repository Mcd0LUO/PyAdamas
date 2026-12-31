"""Profile native short builds without editing production sources or the runtime.

The private partitioned compiler emits CLOCK_MONOTONIC phase boundaries. Only
successful, byte-checked builds of selected golden tests are samples.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import statistics
import subprocess
import tempfile
import time

import build
import parallel
import selfhost_standalone as suite

ROOT = build.ROOT
PREFIX = b"@pa-phase "

# (function, statement prefix, phase starting before the statement). Scope
# anchors to real bodies, never the signature stubs in the other partitions.
MARKS = {
    "main": {"args: list[str] = sys.argv": "driver"},
    "parse_source": {"return Parser(toks).parse()": "parse"},
    "cli_do_build": {"(rt, rt_rc) = build.tools.runtime(asan)": "driver"},
    "pc_compile_file": {
        "src: str = ctx.cache_source[0] if ctx.cache_source else read_source(srcpath)": "read",
        "mod: Node = pc_parse_source(src, ctx)": "lex",
        "desugar_module(mod, 0, srcpath)": "desugar",
        "lowered: IrMod = pc_lower_module(": "check",
        "irtxt = irf_optimize(": "opt",
        "irpath: str = outpath": "ir_output",
        'fo = open(tmp_out, "w")': "asm_output",
        "t3: float = time.perf_counter()": "dependencies",
    },
    "pc_emit_x86": {
        "m: Module = ir_handoff_take(": "backend_prep",
        "return pc_generate_module(": "emit",
    },
    "analyze_module": {
        "cabi_scan_into(": "imports",
        "pymod_scan_imports(m.imports, body, srcpath)": "interfaces",
        "prescan_classes(m, body)": "infer",
    },
    "lower_prepare_module": {
        "f0: IrFn = IrFn(0, m.identity.label": "lower",
    },
    "cli_mod_compile": {
        "return (op, sp, 0)": "hit",
    },
    "cli_mod_publish": {
        "rc: int = cli_compile_module(": "miss",
    },
    "cli_assemble": {"w: int = os.system(cmd)": "assemble", "if w != 0:": "dependencies"},
    "cli_link": {"w: int = os.system(cmd)": "link", "if w != 0:": "driver"},
}


# These measurements are nested in opt, not additional wall-clock phases.
PASS_MARKS = {
    "before: int = opt_pipe_insts(m)": "profile_scan: int = time.perf_counter_ns()",
    "result: list[int] = manager.run(name)": "profile_start: int = time.perf_counter_ns()",
    "changed: int = result[-1] if result else 0": (
        "profile_stop: int = time.perf_counter_ns()\n"
        "        profile_after: int = opt_pipe_insts(m)\n"
        "        profile_end: int = time.perf_counter_ns()"),
    "m.stats.passes_run += 1": (
        'sys.stderr.write("@pa-pass " + str(m.stats.passes_run) + " " + str(len(plan)) + " " + name + " " + '
        'str(profile_stop - profile_start) + " " + str(profile_start - profile_scan + profile_end - profile_stop) + '
        '" " + str(changed) + " " + str(before) + " " + str(profile_after) + chr(10))'),
}


def mark(name, indent="    "):
    return f'{indent}sys.stderr.write("@pa-phase {name} " + str(time.perf_counter_ns()) + chr(10))\n'


def instrument(tasks):
    counts = Counter()
    result = []
    for task in tasks:
        current = ""
        lines = []
        for line in task.source.decode().splitlines(keepends=True):
            if line.startswith("def "):
                current = line[4:].split("(")[0]
            elif line.strip() and not line.startswith((" ", "#")):
                current = ""
            body = line.strip()
            # Production skips diagnostic counting unless the pass log was
            # requested. Count in the isolated probe even without a log.
            if current == "opt_pipe_run" and body.endswith(" if report else 0"):
                stripped = body.removesuffix(" if report else 0")
                if stripped in PASS_MARKS:
                    line = line.replace(body, stripped)
                    body = stripped
            if current == "opt_pipe_run" and body in PASS_MARKS:
                counts[body] += 1
                lines.append("        " + PASS_MARKS[body] + "\n")
            if body == "sys.exit(main())":
                lines.extend(["profile_rc: int = main()\n", mark("exit", ""),
                              "sys.exit(profile_rc)\n"])
                counts["exit"] += 1
                continue
            for anchor, name in MARKS.get(current, {}).items():
                if body.startswith(anchor):
                    counts[current, anchor] += 1
                    lines.append(mark(name, line[:len(line)-len(line.lstrip())]))
            lines.append(line)
        result.append(replace(task, source="".join(lines).encode()))
    expected = [(fn, anchor) for fn, entries in MARKS.items() for anchor in entries]
    for key in expected + list(PASS_MARKS) + ["exit"]:
        need = 2 if key == ("cli_mod_compile", "return (op, sp, 0)") else 1
        if counts[key] != need:
            raise ValueError(f"profile anchor {key}: expected {need}, found {counts[key]}")
    return result


def pass_records(stderr, phases):
    """Keep repeated slots and multiple compiled modules separate; reject gaps."""
    records = []
    expected = None
    for line in stderr.splitlines():
        if line.startswith(PREFIX):
            if expected is not None and (not expected or slot != expected):
                raise ValueError("incomplete pass trace")
            if line.startswith(b"@pa-phase opt "):
                expected, slot = 0, 0
            else:
                expected = None
        elif line.startswith(b"@pa-pass "):
            _, index, count, name, elapsed, scans, changed, before, after = line.split()
            if (expected is None or int(index) != slot or expected not in (0, int(count))
                    or min(map(int, (elapsed, scans, changed, before, after))) < 0):
                raise ValueError("invalid pass trace")
            expected = int(count)
            records.append(dict(slot=slot, name=name.decode(), ns=int(elapsed), scans_ns=int(scans),
                                changed_funcs=int(changed), before=int(before), after=int(after)))
            slot += 1
    if (expected is not None or bool(records) != ("opt" in phases)
            or sum(p["ns"] + p["scans_ns"] for p in records) > phases.get("opt", 0)):
        raise ValueError("inconsistent pass time")
    return records


def aggregate_passes(rows):
    by_name = {}
    for row in rows:
        for p in row.get("passes", []):
            agg = by_name.setdefault(p["name"], Counter())
            agg.update(calls=1, ns=p["ns"], scans_ns=p["scans_ns"], changed_funcs=p["changed_funcs"],
                       unchanged_calls=int(p["changed_funcs"] == 0), inst_delta=p["after"]-p["before"])
    return dict(sorted(by_name.items(), key=lambda item: -item[1]["ns"]))


def prepare(base, dest, jobs):
    if dest.exists():
        raise ValueError(f"choose a new private directory: {dest}")
    meta = json.loads((base / "bootstrap/build.json").read_bytes())
    tasks, digest, elapsed = parallel.plan(parallel.units.DEFAULT_SHARDS, jobs)
    if digest != meta["source_sha256"] or parallel.sha(base / "pyadamas") != meta["binary_sha256"]:
        raise ValueError("stale source/build; rebuild the native compiler first")
    tasks = instrument(tasks)
    dest.mkdir(parents=True)
    shutil.copy2(base / "rt.o", dest / "rt.o")
    env = build.environment(dest)
    record = parallel.generate(dest, base / "pyadamas", meta["binary_sha256"], jobs, parallel.units.DEFAULT_SHARDS, env,
                               (tasks, digest, elapsed))
    parallel.link(dest, record, env, "cc")
    identity = dict(base=meta["binary_sha256"], source=digest, runtime=parallel.sha(dest / "rt.o"),
                    probe=parallel.sha(dest / "pyadamas"), tool=parallel.sha(Path(__file__)))
    parallel.write_atomic(dest / "profile.json", json.dumps(identity, indent=2)+"\n")


def split_build(stderr, begin, end, opt):
    """Convert an ordered event stream to nonoverlapping intervals, including modules."""
    seen = Counter()
    durations = Counter()
    phase, last = "startup", begin
    canonical = ["read", "lex", "parse", "desugar", "check", "imports", "interfaces", "infer", "lower"]
    if opt == 2:
        canonical.append("opt")
    canonical.extend(["ir_output", "backend_prep", "emit", "asm_output"])
    chain = []
    events = []
    for line in stderr.splitlines():
        if not line.startswith(PREFIX):
            continue
        _, label, stamp = line.split()
        name, now = label.decode(), int(stamp)
        if not last <= now <= end:
            raise ValueError("invalid phase clock")
        # Parsing an imported interface or C declaration is part of the
        # enclosing scanner, not a new module compilation.
        if name == "parse" and phase in ("imports", "interfaces", "dependencies", "lower"):
            continue
        durations[phase] += now - last
        seen[name] += 1
        events.append(name)
        last = now
        if name in canonical:
            chain.append(name)
        elif name not in {"driver", "hit", "miss", "dependencies", "assemble", "link", "exit"}:
            raise ValueError(f"unknown phase: {name}")
        phase = "dependencies" if name in ("hit", "miss") else name
    if (events[:1] != ["driver"] or events[-3:] != ["link", "driver", "exit"]
            or seen["exit"] != 1 or seen["link"] != 1 or not seen["read"]
            or chain != canonical * seen["read"] or seen["assemble"] != 1 + seen["miss"]
            or seen["read"] <= seen["miss"]):
        raise ValueError(f"incomplete profile: {events}")
    durations[phase] += end - last
    return dict(durations), dict(seen)


def split_program(data, begin, end):
    marks = list(re.finditer(rb"@pa-entry (\d+) (\d+) (\d+)\n", data))
    if len(marks) != 1:
        raise ValueError("expected one program entry measurement")
    mark = marks[0]
    entry, ready, done = map(int, mark.groups())
    if not begin <= entry <= ready <= done <= end:
        raise ValueError("invalid program clock")
    return (dict(launch=entry-begin, runtime_init=ready-entry, user=done-ready,
                 exit_wait=end-done), data[:mark.start()] + data[mark.end():])


def compile_one(driver, src, exe, opt, pkg, env):
    begin = time.monotonic_ns()
    rc, _, err, _, timeout = suite.matrix.run_cmd(
        [driver, "build", f"-O{opt}", "-o", exe, src], 120, pkg, env)
    end = time.monotonic_ns()
    if rc or timeout or not exe.is_file():
        raise RuntimeError(f"{src.name} -O{opt} build rc={rc}, timeout={timeout}: {err[-800:]}")
    return begin, end, err.encode()


def run_checked(exe, src, expected, env, entry=False):
    with tempfile.TemporaryDirectory(dir=exe.parent) as work, suite.execution_guard(src):
        for name in ("tests", "README.md"):
            (Path(work) / name).symlink_to(ROOT / name)
        begin = time.monotonic_ns()
        rc, out, err, _, truncated, timed = suite.matrix.run_prog(
            str(exe), work, dict(env, TMPDIR=work), 20, merge_stderr=True)
        end = time.monotonic_ns()
    if rc or truncated or timed:
        raise RuntimeError(f"{src.name}: rc={rc}, truncated={truncated}, timeout={timed}: {err}")
    result = end - begin
    if entry:
        result, out = split_program(out, begin, end)
    if out != expected:
        raise ValueError(f"{src.name}: {suite.first_diff(expected, out)}")
    return result


def measure(pkg, common, src, lane, opt, repeats, reverse, entry_obj):
    extra, flags = suite.matrix.case_env(str(src))
    env = dict(common, TZ="CST-8")
    env.update(extra)
    want = "14200\n" if src == suite.QUEENS else suite.matrix.expected_stdout(str(src))
    if want is None:
        raise ValueError(f"{src}: missing expectation")
    expected = want.encode()
    result = []
    with tempfile.TemporaryDirectory(dir=pkg) as td:
        root = Path(td)
        bindir = pkg / "bin"
        exe = root / "program"
        for i in range(repeats):
            timed_first = bool((i + reverse) % 2)
            hashes = []
            for kind in (("probe", "base") if timed_first else ("base", "probe")):
                binary = bindir / ("timed" if kind == "probe" else "pyadamas-selfhost")
                driver = binary if lane == "native" else bindir / "pyadamas"
                local = dict(env, TMPDIR=td, PYADAMAS_SELFHOST_BIN=str(binary),
                             PYADAMAS_MODCACHE=str(root / kind))
                exe.unlink(missing_ok=True)
                begin, end, stderr = compile_one(driver, src, exe, opt, pkg, local)
                if kind == "probe":
                    phases, counts = split_build(stderr, begin, end, opt)
                    passes = pass_records(stderr, phases)
                    total = end - begin
                else:
                    baseline = end - begin
                hashes.append(parallel.sha(exe))
            if hashes[0] != hashes[1]:
                raise ValueError(f"{src.name} O{opt} {lane}: executable differs with profiling")
            # Run the byte-identical ordinary ELF once. Its wall includes the guard runner.
            wall = run_checked(exe, src, expected, env)
            result.append(dict(file=src.name, lane=lane, opt=opt, flags=flags, iteration=i,
                               cache="fresh" if i == 0 else "reuse", probe_first=timed_first,
                               binary_sha256=hashes[0], build_ns=total, baseline_ns=baseline,
                               phases_ns=phases, counts=counts, passes=passes, run_ns=wall))
        if entry_obj:
            # A separate, untimed build: link wrappers do not touch the measured ELF.
            diag = root / "entry"
            cc = "cc -Wl,--wrap=main,--wrap=pa_sys_set_args " + shlex.quote(str(entry_obj))
            env2 = dict(env, TMPDIR=td, PYADAMAS_MODCACHE=str(root / "diagnostic"), PYADAMAS_CC=cc)
            driver = bindir / ("pyadamas" if lane == "standalone" else "pyadamas-selfhost")
            compile_one(driver, src, diag, opt, pkg, env2)
            for row in result:
                row["diagnostic_run_ns"] = run_checked(diag, src, expected, env, True)
    return result


def summarize(rows):
    summary = {}
    for state in ("fresh", "reuse"):
        part = [r for r in rows if r["cache"] == state]
        if not part:
            continue
        total = sum(r["build_ns"] for r in part)
        phases = Counter()
        for row in part:
            phases.update(row["phases_ns"])
        if sum(phases.values()) != total:
            raise ValueError("build time not conserved")
        def median_ms(key):
            return round(statistics.median(r[key] for r in part) / 1e6, 4)

        summary[state] = dict(
            n=len(part), baseline_ms=median_ms("baseline_ns"),
            probe_ms=median_ms("build_ns"), run_ms=median_ms("run_ns"),
            median_paired_delta_ms=round(statistics.median(
                r["build_ns"]-r["baseline_ns"] for r in part)/1e6, 4),
            paired_total_delta_pct=round(100*(total/sum(r["baseline_ns"] for r in part)-1), 2),
            share_pct={k: round(v*100/total, 2) for k, v in phases.most_common()},
            phase_median_ms={k: round(statistics.median(r["phases_ns"].get(k, 0) for r in part)/1e6, 4)
                             for k in phases})
        if "diagnostic_run_ns" in part[0]:
            summary[state]["program_median_ms"] = {
                k: round(statistics.median(r["diagnostic_run_ns"][k] for r in part)/1e6, 4)
                for k in part[0]["diagnostic_run_ns"]}
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=ROOT/"build/native")
    parser.add_argument("--probe", required=True, type=Path, help="private compiler directory")
    parser.add_argument("--prepare", action="store_true", help="build the private probe first (new directory)")
    parser.add_argument("--jobs", type=int, default=1, help="simultaneous case groups")
    parser.add_argument("--repeat", type=int, default=3, help="first pair fresh, subsequent pairs reuse modules")
    parser.add_argument("--case", action="append", default=[], help="tests/run basename; default: micro set")
    parser.add_argument("--lane", choices=("native", "standalone", "both"), default="both")
    parser.add_argument("--opt", type=int, choices=(0,2))
    parser.add_argument("--entry", action="store_true", help="include a separate diagnostic program startup run")
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    if min(args.jobs, args.repeat) < 1 or args.json.exists():
        parser.error("positive counts and a new report path required")
    base, probe = args.build_dir.resolve(), args.probe.resolve()
    cases = suite.select_cases(names=args.case or suite.MICRO)
    if args.prepare:
        prepare(base, probe, build.worker_limit())
    identity = json.loads((probe / "profile.json").read_bytes())
    for key, path in [("base", base/"pyadamas"), ("probe",probe/"pyadamas"),
                      ("runtime",base/"rt.o"), ("tool",Path(__file__))]:
        if parallel.sha(path) != identity[key]:
            parser.error(f"stale or modified {key}; rebuild with --prepare in a new folder")
    lanes = ("native", "standalone") if args.lane == "both" else (args.lane,)
    opts = (0, 2) if args.opt is None else (args.opt,)
    groups = [(src,lane,opt) for src in cases for lane in lanes for opt in opts]
    with tempfile.TemporaryDirectory(prefix="pa-phases-") as td:
        pkg = Path(td).resolve()
        env = suite.install(pkg, base/"pyadamas", base/"rt.o")
        shutil.copy2(probe/"pyadamas", pkg/"bin/timed")
        entry_obj = None
        if args.entry:
            entry_obj = pkg/"entry.o"
            subprocess.run(["cc", "-O2", "-c", build.BOOT/"profile_entry.c", "-o", entry_obj],
                           check=True, env=env)
        def sample(pair):
            index, (src,lane,opt) = pair
            # Alternate order within each pair of programs, including cold
            # runs of the same optimization level and lane.
            reverse = index // (len(lanes)*len(opts)) + lanes.index(lane) + opts.index(opt)
            return measure(pkg, env, src, lane, opt, args.repeat, reverse, entry_obj)
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            rows = [row for chunk in pool.map(sample, enumerate(groups)) for row in chunk]
    summary = summarize(rows)
    passes = aggregate_passes(rows)
    report = dict(schema=2, passes=passes, identity=identity, cpus=sorted(os.sched_getaffinity(0)), jobs=args.jobs,
                  repeat=args.repeat, cases=[s.name for s in cases], summary=summary, rows=rows,
                  entry_sha256=parallel.sha(build.BOOT/"profile_entry.c") if args.entry else None,
                  inputs={s.name:parallel.sha(s) for s in cases},
                  by_lane_opt={f"{lane}-O{opt}": summarize([r for r in rows if r["lane"] == lane
                                                           and r["opt"] == opt])
                               for lane in lanes for opt in opts})
    args.json.parent.mkdir(exist_ok=True, parents=True)
    parallel.write_atomic(args.json, json.dumps(report, indent=2)+"\n")
    print(json.dumps(summary, indent=2))
    if passes:
        print("Top passes by elapsed ns:", json.dumps(dict(list(passes.items())[:5])))


if __name__ == "__main__":
    main()
