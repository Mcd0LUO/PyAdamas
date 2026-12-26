#!/usr/bin/env python3
"""tools/pa_speed_profile.py -- self-hosted binary (pa_bin) compile-throughput profiling + batch acceleration.

Measurements and data: see docs/arch/127-r58-tspeed-batch.md. This script only adds measurement/engineering:
it does not change the compiler, runtime, or selfhost sources; instrumentation applies only to the generated
L5 copy under --work (fail-closed anchor checks).

Subcommands:
  build    splice L5 (tools/selfhost_splice.py gen) -> reference compiler builds pa_bin and instrumented
           pa_bin_prof, and verifies instrumentation transparency (same input -> identical asm/.ir bytes)
  profile  per-case phase breakdown: process overhead (start+exit) / source read / frontend (lex+parse) /
           IR generation / IR write / IR text reparse / asm metadata / analyze / emit_module / join /
           asm write; same-window comparison against the reference compiler's `asm -O0/-O2`
  batch    single-process batch mode (pa_bin batch <src> <out> ...) vs per-file CLI throughput A/B
           + byte-for-byte verification
  all      build + profile + batch

Corpora: bench = 12 benchmarks in bench/compare; run = tests/run (samples accepted cases per --run-sample);
         asm = tests/compiler/asm_cases (455 canonical cases).

Usage:
  python3 tools/pa_speed_profile.py all --work /tmp/paspeed
  python3 tools/pa_speed_profile.py profile --work /tmp/paspeed --corpus bench
  python3 tools/pa_speed_profile.py batch --work /tmp/paspeed --corpus asm --rounds 3
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
ASM_CASES = os.path.join(ROOT, "tests", "compiler", "asm_cases")
RUN_CASES = os.path.join(ROOT, "tests", "run")
BENCH_CASES = os.path.join(ROOT, "bench", "compare")

if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import prodbin_pipeline as pp  # noqa: E402  (reuse reference compiler parsing / run / JSON / L5 generation)

# 12 benchmarks (same source as BENCH_NAMES in tools/checkall.sh; canonical accepts only a subset, others are skipped)
BENCH_NAMES = ("binary_trees collatz fannkuch fasta fib mandelbrot matmul nbody nqueens "
               "sieve spectral_norm wordfreq").split()

# Instrumentation anchors: plain-text rewrite of the generated copy of compile_canonical in selfhost/pa_compiler.py.
# Each (old, new) pair must match exactly once (fail-closed); a missing anchor means selfhost source changed and this tool needs updating.
INSTR_PATCHES = [
    (
        # compile_canonical inserts desugar_module between parse and lower;
        # the anchor relies only on stable lines (read_source/parse_source adjacent); t0a marks the parse start.
        "    src: str = read_source(srcpath)\n"
        "    mod: Node = parse_source(src)",
        "    src: str = read_source(srcpath)\n"
        "    t0a: float = time.perf_counter()\n"
        "    mod: Node = parse_source(src)",
    ),
    (
        "    irpath: str = outpath + \".ir\"",
        "    t2a: float = time.perf_counter()\n"
        "    irpath: str = outpath + \".ir\"",
    ),
    (
        # canonical uses the pc_irfast fast load/scan path; the anchor follows the implementation line
        # (irparse_us = fast load + source text fast scan, same semantics as parse_ir+parse_ir_source).
        "    s: Src = irf_scan_src(read_text(srcpath)) if PC_IRFAST_ON == 1 else parse_ir_source(srcpath)",
        "    s: Src = irf_scan_src(read_text(srcpath)) if PC_IRFAST_ON == 1 else parse_ir_source(srcpath)\n"
        "    t2c: float = time.perf_counter()",
    ),
    (
        # Split asmgen (t2d - t2c) into "class/closure metadata" and "analyze_func" phases
        # (L5 measurements show analyze is 50%+ of the emit phase, the primary optimization target).
        "    mark_env_funcs(m)\n"
        "    apply_gen_meta(m)\n"
        "    for f in m.funcs:\n"
        "        analyze_func(m, f)\n",
        "    mark_env_funcs(m)\n"
        "    apply_gen_meta(m)\n"
        "    t2b: float = time.perf_counter()\n"
        "    for f in m.funcs:\n"
        "        analyze_func(m, f)\n"
        "    t2bb: float = time.perf_counter()\n",
    ),
    (
        # Inside the emit phase, split emit_module (eager) and join (concatenation).
        "    txt: str = \"\\n\".join(emit_module(m)) + \"\\n\"\n"
        "    fo = open(outpath, \"w\")",
        "    t2d: float = time.perf_counter()\n"
        "    eml: list[str] = emit_module(m)\n"
        "    t2f: float = time.perf_counter()\n"
        "    txt: str = \"\\n\".join(eml) + \"\\n\"\n"
        "    t2e: float = time.perf_counter()\n"
        "    fo = open(outpath, \"w\")",
    ),
    (
        "    if stats:\n"
        "        pu: int = int((t1 - t0) * 1000000.0 + 0.5)\n"
        "        lu: int = int((t2 - t1) * 1000000.0 + 0.5)\n"
        "        eu: int = int((t3 - t2) * 1000000.0 + 0.5)\n"
        "        tu: int = int((t3 - t0) * 1000000.0 + 0.5)\n"
        "        stats_out(pu, lu, eu, tu)\n"
        "    return 0\n\ndef parse_source_to_ast",
        "    if stats:\n"
        "        pu: int = int((t1 - t0) * 1000000.0 + 0.5)\n"
        "        lu: int = int((t2 - t1) * 1000000.0 + 0.5)\n"
        "        eu: int = int((t3 - t2) * 1000000.0 + 0.5)\n"
        "        tu: int = int((t3 - t0) * 1000000.0 + 0.5)\n"
        "        stats_out(pu, lu, eu, tu)\n"
        "        pru: int = int((t0a - t0) * 1000000.0 + 0.5)\n"
        "        pfu: int = int((t1 - t0a) * 1000000.0 + 0.5)\n"
        "        plu: int = int((t2a - t1) * 1000000.0 + 0.5)\n"
        "        piwu: int = int((t2 - t2a) * 1000000.0 + 0.5)\n"
        "        piru: int = int((t2c - t2) * 1000000.0 + 0.5)\n"
        "        pmetu: int = int((t2b - t2c) * 1000000.0 + 0.5)\n"
        "        panlu: int = int((t2bb - t2b) * 1000000.0 + 0.5)\n"
        "        pemu: int = int((t2f - t2d) * 1000000.0 + 0.5)\n"
        "        pjcu: int = int((t2e - t2f) * 1000000.0 + 0.5)\n"
        "        pawu: int = int((t3 - t2e) * 1000000.0 + 0.5)\n"
        "        sys.stderr.write(\"prof read_us=\" + str(pru) + \" frontend_us=\" + str(pfu)"
        " + \" lower_us=\" + str(plu) + \" irwrite_us=\" + str(piwu) + \" irparse_us=\" + str(piru)"
        " + \" asmmeta_us=\" + str(pmetu) + \" asmanalyze_us=\" + str(panlu)"
        " + \" emitmod_us=\" + str(pemu) + \" joincat_us=\" + str(pjcu)"
        " + \" asmwrite_us=\" + str(pawu)"
        " + chr(10))\n"
        "    return 0\n\ndef parse_source_to_ast",
    ),
]

# Instrumented output line (user-space phases, microseconds; all except read_us are within t0..t3)
PROF_KEYS = ("read_us", "frontend_us", "lower_us", "irwrite_us", "irparse_us",
             "asmmeta_us", "asmanalyze_us", "emitmod_us", "joincat_us", "asmwrite_us")
PROF_RE = re.compile(r"prof ((?:[a-z_]+_us=\d+ ?)+)")
STATS_RE = re.compile(r"stats parse_us=(\d+) lower_us=(\d+) emit_us=(\d+) total_us=(\d+)")


def clean_env(extra=None):
    env = pp.clean_env()
    # Production default A2 (CANON_IR_TEXT=0) does not write .ir; this tool's instrumentation transparency,
    # phase (irwrite), and batch criteria all need .ir, so explicitly enable contract mode (A/B uses ir_handoff_probe variant env).
    env["CANON_IR_TEXT"] = "1"
    if extra:
        env.update(extra)
    return env


def reset_tmp(wp):
    """Clear <work>/tmp: shared hosts have a /tmp user quota; clear the previous run's temp output before long runs."""
    shutil.rmtree(wp["tmp"], ignore_errors=True)
    os.makedirs(wp["tmp"], exist_ok=True)


_DEVNULL = None


def spawn_ms(cmd, env=None, err_file=None):
    """Run once (stdout discarded; stderr to err_file or null), returning (wall ms, rc, stderr text)."""
    global _DEVNULL
    if _DEVNULL is None:
        _DEVNULL = open(os.devnull, "wb")
    t0 = time.perf_counter()
    if err_file is not None:
        err_file.seek(0)
        err_file.truncate(0)
        p = subprocess.run(cmd, cwd=ROOT, env=env, stdout=_DEVNULL, stderr=err_file)
        err_file.flush()
        err_file.seek(0)
        err = err_file.read()
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
    else:
        p = subprocess.run(cmd, cwd=ROOT, env=env, stdout=_DEVNULL, stderr=_DEVNULL)
        err = ""
    return (time.perf_counter() - t0) * 1000.0, p.returncode, err


def timed_min(cmd, reps, env=None, err_file=None):
    """Run reps times and take the minimum wall time; returns (min_ms, that run's stderr text, first nonzero rc or 0)."""
    best = None
    best_err = ""
    rc_nz = 0
    for _ in range(max(1, reps)):
        ms, rc, err = spawn_ms(cmd, env, err_file)
        if rc != 0 and rc_nz == 0:
            rc_nz = rc
        if best is None or ms < best:
            best = ms
            best_err = err
    return best, best_err, rc_nz


def parse_phases(err):
    m = PROF_RE.search(err)
    if not m:
        return None
    out = dict()
    for kv in m.group(1).split():
        k, v = kv.split("=")
        out[k] = int(v)
    return out


def startup_floor(binp, env, reps):
    """Process start+exit floor: no-arg invocation (driver prints usage then rc=2), minimum wall time over reps runs."""
    ms, _, _ = timed_min([binp], max(25, reps), env)
    return ms


def instrument_l5(l5_src, l5_out):
    with open(l5_src, "r", encoding="utf-8") as f:
        txt = f.read()
    for old, new in INSTR_PATCHES:
        n = txt.count(old)
        if n != 1:
            pp.die("插桩锚点不匹配（命中 " + str(n) + " 次）：selfhost/pa_compiler.py compile_canonical 已变；"
                   "更新 tools/pa_speed_profile.py INSTR_PATCHES。锚点首行：" + old.split(chr(10))[0])
        txt = txt.replace(old, new, 1)
    with open(l5_out, "w", encoding="utf-8") as f:
        f.write(txt)
    return pp.file_meta(l5_out)


def build_bin(stage0, l5, out, cache_dir):
    shutil.rmtree(cache_dir, ignore_errors=True)
    os.makedirs(cache_dir, exist_ok=True)
    env = clean_env({"PYADAMAS_CACHE_DIR": cache_dir})
    t0 = time.perf_counter()
    rc, outb, errb, _ = pp.run([stage0, "build", "-O2", "-o", out, l5], env=env, timeout=1800)
    ms = (time.perf_counter() - t0) * 1000.0
    if rc != 0 or not os.path.exists(out):
        pp.die("stage0 build failed rc=" + str(rc) + "：" + pp.first_line(errb))
    return dict(binary=pp.file_meta(out), build_ms=round(ms, 1))


def cmd_build(args):
    wp = pp.work_paths(args.work)
    pp.ensure_dirs(wp)
    reset_tmp(wp)
    stage0 = pp.resolve_stage0(args.stage0)
    l5 = pp.ensure_l5(wp, args.regen)
    prof_l5 = os.path.join(wp["amal"], "L5_prof.py")
    instr = instrument_l5(wp["l5"], prof_l5)
    doc = dict(schema="r58-pa-speed-build/1", generated_at=pp.iso_now(), root=ROOT,
               stage0=pp.stage0_meta(stage0), l5=l5, l5_prof=instr)
    pp.say("[build] pa_bin（未插桩）")
    doc["pa_bin"] = build_bin(stage0, wp["l5"], os.path.join(wp["bin"], "pa_bin"),
                              os.path.join(wp["work"], "cache", "plain"))
    pp.say("[build] pa_bin_prof（插桩）")
    doc["pa_bin_prof"] = build_bin(stage0, prof_l5, os.path.join(wp["bin"], "pa_bin_prof"),
                                   os.path.join(wp["work"], "cache", "prof"))
    # Instrumentation transparency: asm / .ir must be byte-identical for the same input
    verify = sorted(glob.glob(os.path.join(ASM_CASES, "*.py")))[:args.verify_cases]
    plain = os.path.join(wp["bin"], "pa_bin")
    prof = os.path.join(wp["bin"], "pa_bin_prof")
    tmp = os.path.join(wp["tmp"], "verify")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    bad = []
    for i, src in enumerate(verify):
        a = os.path.join(tmp, "a%02d.s" % i)
        b = os.path.join(tmp, "b%02d.s" % i)
        ra = pp.run([plain, "canonical", src, a], env=clean_env())[0]
        rb = pp.run([prof, src, b, "--mode=canonical", "--stats"], env=clean_env())[0]
        if ra != 0 or rb != 0 or not pp.files_equal(a, b) or not pp.files_equal(a + ".ir", b + ".ir"):
            bad.append(os.path.relpath(src, ROOT))
    doc["instr_verify"] = dict(cases=len(verify), mismatch=bad)
    pp.write_json(os.path.join(wp["results"], "build.json"), doc)
    if bad:
        pp.die("插桩透明性校验失败：" + ", ".join(bad[:5]))
    pp.say("[build] 插桩透明：asm/.ir 逐字节一致 " + str(len(verify)) + "/" + str(len(verify)))
    return doc


def select_corpus(args, wp, mode="profile"):
    """Return [(label, path)].

    profile: scan the run corpus for acceptance first, then sample --run-sample accepted cases by stride (phases/comparison).
    batch: use the **full** run corpus (including unsupported cases, to measure batch behavior on failure paths;
           the accepted subset is used for byte-for-byte verification).
    """
    corpus = args.corpus
    if corpus == "all":
        corpus = ("bench", "run") if mode == "profile" else ("bench", "asm", "run")
    else:
        corpus = (corpus,)
    out = []
    if "bench" in corpus:
        for n in BENCH_NAMES:
            out.append(("bench", os.path.join(BENCH_CASES, n + ".py")))
    if "asm" in corpus:
        for p in sorted(glob.glob(os.path.join(ASM_CASES, "*.py"))):
            out.append(("asm", p))
    if "run" in corpus:
        files = sorted(glob.glob(os.path.join(RUN_CASES, "*.py")))
        pa = args.pa or os.path.join(wp["bin"], "pa_bin")
        tmp = os.path.join(wp["tmp"], "accept")
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        acc = set()
        for i, p in enumerate(files):
            rc = pp.run([pa, "canonical", p, os.path.join(tmp, str(i) + ".s")], env=clean_env())[0]
            if rc == 0:
                acc.add(p)
        pp.say("[corpus] run: " + str(len(files)) + " 例中 accepted " + str(len(acc)))
        if mode == "profile":
            acc_sorted = [p for p in files if p in acc]
            want = min(args.run_sample, len(acc_sorted))
            step = max(1, len(acc_sorted) // max(1, want))
            picked = acc_sorted[::step][:want]
            pp.say("[corpus] run 抽样 " + str(len(picked)) + " 例（stride=" + str(step) + "）")
            for p in picked:
                out.append(("run", p))
        else:
            for p in files:
                out.append(("run", p))
    return out


def phase_row(label, src, i, args, wp, env, err_file):
    pa = args.pa or os.path.join(wp["bin"], "pa_bin")
    prof = args.pa_prof or os.path.join(wp["bin"], "pa_bin_prof")
    stage0 = pp.resolve_stage0(args.stage0)
    d = os.path.join(wp["tmp"], "phase", "%02d" % i)
    os.makedirs(d, exist_ok=True)
    outp = os.path.join(d, "out.s")
    ms0, err0, rc0 = timed_min([pa, "canonical", src, outp], 1, env)
    accepted = rc0 == 0 and os.path.exists(outp)
    row = dict(label=label, file=os.path.relpath(src, ROOT), rc=rc0, accepted=accepted,
               wall_ms=round(ms0, 3), error="" if accepted else pp.first_line(err0.encode()),
               asm_bytes=os.path.getsize(outp) if accepted else 0, phases_us=dict())
    if not accepted:
        return row
    outp2 = os.path.join(d, "out2.s")
    r0 = os.path.join(d, "ref0.s")
    r2 = os.path.join(d, "ref2.s")
    best = dict(wall=None, prof=None, o0=None, o2=None)
    best_us = None
    best_err = ""
    # Interleave pa / pa_prof / reference -O0 / reference -O2 each round so shared-host load drift affects all four similarly
    reps = max(1, args.reps)
    for _ in range(reps):
        ms, rc, err = spawn_ms([pa, "canonical", src, outp], env)
        if best["wall"] is None or ms < best["wall"]:
            best["wall"] = ms
        ms, rc, err = spawn_ms([prof, src, outp2, "--mode=canonical", "--stats"], env, err_file)
        if best["prof"] is None or ms < best["prof"]:
            best["prof"] = ms
            best_us = parse_phases(err)
            best_err = err
        ms, _, _ = spawn_ms([stage0, "asm", "-O0", "-o", r0, src], env)
        if best["o0"] is None or ms < best["o0"]:
            best["o0"] = ms
        ms, _, _ = spawn_ms([stage0, "asm", "-O2", "-o", r2, src], env)
        if best["o2"] is None or ms < best["o2"]:
            best["o2"] = ms
    row["wall_ms"] = round(best["wall"], 3)
    row["wall_prof_ms"] = round(best["prof"], 3)
    row["phases_us"] = best_us or dict()
    row["stage0_asm_o0_ms"] = round(best["o0"], 3)
    row["stage0_asm_o2_ms"] = round(best["o2"], 3)
    if not best_us:
        pp.say("[warn] prof 行缺失：" + row["file"] + "：" + pp.first_line(best_err.encode()))
    return row


def summarize(rows, startup_ms):
    """Corpus-level summary: per-phase worker time sums (min-based) and shares."""
    tot = {k: 0 for k in PROF_KEYS}
    wall = 0.0
    n = 0
    for r in rows:
        if not r["accepted"]:
            continue
        n += 1
        wall += r["wall_ms"]
        for k in PROF_KEYS:
            tot[k] += r["phases_us"].get(k, 0) / 1000.0
    internal = sum(tot.values())
    startup = wall - internal
    shares = {k: (tot[k] / internal if internal else 0.0) for k in PROF_KEYS}
    return dict(cases=n, wall_sum_ms=round(wall, 1), internal_sum_ms=round(internal, 1),
                startup_sum_ms=round(startup, 1),
                startup_share=(startup / wall if wall else 0.0),
                startup_floor_ms=round(startup_ms, 3),
                phase_sum_ms={k: round(v, 1) for k, v in tot.items()},
                phase_share=shares)


def cmd_profile(args):
    wp = pp.work_paths(args.work)
    pp.ensure_dirs(wp)
    reset_tmp(wp)
    env = clean_env()
    pa = args.pa or os.path.join(wp["bin"], "pa_bin")
    prof = args.pa_prof or os.path.join(wp["bin"], "pa_bin_prof")
    for p in (pa, prof):
        if not (os.path.isfile(p) and os.access(p, os.X_OK)):
            pp.die("二进制不存在：" + p + "（先跑 build 或给 --pa/--pa-prof）")
    # Process start+exit floor: no-arg invocation (driver prints usage then rc=2).
    startup_ms = startup_floor(pa, env, args.reps)
    cases = select_corpus(args, wp, mode="profile")
    pp.say("[profile] " + str(len(cases)) + " 例；reps=" + str(args.reps) +
           "；startup_floor=" + str(round(startup_ms, 3)) + " ms")
    errp = os.path.join(wp["tmp"], "prof_err.txt")
    err_file = open(errp, "w+", encoding="utf-8")
    try:
        rows = [phase_row(lab, src, i, args, wp, env, err_file)
                for i, (lab, src) in enumerate(cases)]
    finally:
        err_file.close()
    doc = dict(schema="r58-pa-speed-profile/1", generated_at=pp.iso_now(), root=ROOT,
               stage0=pp.stage0_meta(pp.resolve_stage0(args.stage0)),
               binaries=dict(pa=pp.file_meta(pa), pa_prof=pp.file_meta(prof)),
               loadavg=os.getloadavg(), startup_floor_ms=round(startup_ms, 3),
               by_label={}, rows=rows)
    by_label = dict()
    for lab in ("bench", "asm", "run"):
        sub = [r for r in rows if r["label"] == lab]
        if sub:
            by_label[lab] = summarize(sub, startup_ms)
    doc["by_label"] = by_label
    pp.write_json(os.path.join(wp["results"], "profile.json"), doc)
    print_profile_md(rows, by_label, startup_ms)
    return doc


def print_profile_md(rows, by_label, startup_ms):
    pp.say("")
    pp.say("## 相分布（语料级，各例 min 口径；单位 ms，括号内 = 内部时间占比）")
    pp.say("")
    pp.say("| 语料 | 例数 | wall | 进程开销* | 读源 | 前端 | IR 生成 | IR 写 | IR 重解析 | "
           "asm 元数据 | analyze | emit_module | join | asm 写 |")
    pp.say("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    keys = ("read_us", "frontend_us", "lower_us", "irwrite_us", "irparse_us",
            "asmmeta_us", "asmanalyze_us", "emitmod_us", "joincat_us", "asmwrite_us")
    for lab, s in by_label.items():
        cells = []
        for k in keys:
            v = s["phase_sum_ms"][k]
            cells.append("%.1f (%.1f%%)" % (v, s["phase_share"][k] * 100.0))
        pp.say("| " + lab + " | " + str(s["cases"]) + " | " + ("%.1f" % s["wall_sum_ms"]) + " | "
               + ("%.1f (%.0f%%)" % (s["startup_sum_ms"], s["startup_share"] * 100.0)) + " | "
               + " | ".join(cells) + " |")
    pp.say("")
    pp.say("*进程开销 = wall − 内部相和（含 fork/exec、运行期初始化、退出清理）；"
           "startup_floor（无参调用）= " + str(round(startup_ms, 3)) + " ms。")
    pp.say("")
    pp.say("阶段0（C++ -O2）对照（同窗口各例 min 之和）：")
    for lab in by_label:
        sub = [r for r in rows if r["label"] == lab and r["accepted"]]
        o0 = sum(r.get("stage0_asm_o0_ms", 0) for r in sub)
        o2 = sum(r.get("stage0_asm_o2_ms", 0) for r in sub)
        w = by_label[lab]["wall_sum_ms"]
        if sub:
            pp.say("- " + lab + "：阶段0 asm -O0 %.1f ms / asm -O2 %.1f ms；pa_wall/阶段0_O2 = %.2f×"
                   % (o0, o2, (w / o2) if o2 else 0.0))


def bash_single_corpus(binp, outdir, files, script):
    for f in glob.glob(os.path.join(outdir, "*")):
        os.remove(f)
    t0 = time.perf_counter()
    rc = subprocess.run(["bash", "-c", script, "_", binp, outdir] + files,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    return (time.perf_counter() - t0) * 1000.0, rc


def batch_group(pa, label, files, args, env, tmp, script):
    """Batch vs per-file CLI A/B for one corpus (alternating order, min-based) + byte-for-byte verification."""
    single_dir = os.path.join(tmp, label, "single")
    batch_dir = os.path.join(tmp, label, "batch")
    for d in (single_dir, batch_dir):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    best_s = None
    best_b = None
    rcs = []
    for rnd in range(args.rounds):
        bargs = [pa, "batch"]
        for i, f in enumerate(files):
            bargs += [f, os.path.join(batch_dir, str(i) + ".s")]
        if rnd % 2 == 0:
            ms_s, _ = bash_single_corpus(pa, single_dir, files, script)
            t0 = time.perf_counter()
            rc_b = pp.run(bargs, env=env, timeout=3600)[0]
            ms_b = (time.perf_counter() - t0) * 1000.0
        else:
            t0 = time.perf_counter()
            rc_b = pp.run(bargs, env=env, timeout=3600)[0]
            ms_b = (time.perf_counter() - t0) * 1000.0
            ms_s, _ = bash_single_corpus(pa, single_dir, files, script)
        rcs.append(rc_b)
        if rc_b in (0, 1):
            best_s = ms_s if best_s is None else min(best_s, ms_s)
            best_b = ms_b if best_b is None else min(best_b, ms_b)
        else:
            pp.say("[warn] " + label + " round " + str(rnd + 1) + "：batch rc=" + str(rc_b) +
                   "，本轮不计入（非预期退出码）")
        pp.say("[" + label + "] round " + str(rnd + 1) + "/" + str(args.rounds) +
               "：single=" + str(round(ms_s, 1)) + " ms  batch=" + str(round(ms_b, 1)) +
               " ms（batch rc=" + str(rc_b) + "）")
    mismatch = []
    accepted = 0
    for i, f in enumerate(files):
        so = os.path.join(single_dir, str(i) + ".s")
        bo = os.path.join(batch_dir, str(i) + ".s")
        if os.path.exists(so) and os.path.getsize(so) > 0:
            accepted += 1
            if not (os.path.exists(bo) and pp.files_equal(so, bo)
                    and pp.files_equal(so + ".ir", bo + ".ir")):
                mismatch.append(os.path.relpath(f, ROOT))
    n = len(files)
    return dict(label=label, cases=n, accepted=accepted, mismatch=mismatch, batch_rcs=rcs,
                single_ms=round(best_s, 1) if best_s is not None else 0.0,
                batch_ms=round(best_b, 1) if best_b is not None else 0.0,
                speedup=(round(best_s / best_b, 3) if best_b else 0.0),
                single_ms_per_case=round(best_s / n, 2) if best_s is not None else 0.0,
                batch_ms_per_case=round(best_b / n, 2) if best_b is not None else 0.0)


def cmd_batch(args):
    wp = pp.work_paths(args.work)
    pp.ensure_dirs(wp)
    reset_tmp(wp)
    env = clean_env()
    pa = args.pa or os.path.join(wp["bin"], "pa_bin")
    if not (os.path.isfile(pa) and os.access(pa, os.X_OK)):
        pp.die("二进制不存在：" + pa + "（先跑 build 或给 --pa）")
    startup_ms = startup_floor(pa, env, args.reps)
    cases = select_corpus(args, wp, mode="batch")
    files = [src for (lab, src) in cases]
    # batch mode probe
    probe_dir = os.path.join(wp["tmp"], "batch_probe")
    shutil.rmtree(probe_dir, ignore_errors=True)
    os.makedirs(probe_dir)
    probe_out = os.path.join(probe_dir, "0.s")
    rc_probe = pp.run([pa, "batch", files[0], probe_out], env=env)[0]
    # Old L5 drivers do not know batch: they treat "batch" as the src path and exit rc=2 on unknown option;
    # new drivers return 0/1 for a (possibly unsupported) single case, so rc==2 means unsupported.
    if rc_probe == 2:
        pp.die("pa_bin 不支持 batch 模式（rc=2）；需用含 batch driver 的 L5 构建")
    tmp = os.path.join(wp["tmp"], "batch")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    script = ("B=$1; O=$2; shift 2; i=0; for f in \"$@\"; do "
              "\"$B\" canonical \"$f\" \"$O/$i.s\" >/dev/null 2>&1; i=$((i+1)); done")
    groups = dict()
    for lab in ("bench", "asm", "run"):
        sub = [src for (l, src) in cases if l == lab]
        if sub:
            groups[lab] = batch_group(pa, lab, sub, args, env, tmp, script)
    mismatch = []
    for g in groups.values():
        mismatch += g["mismatch"]
    doc = dict(schema="r58-pa-speed-batch/1", generated_at=pp.iso_now(), root=ROOT,
               loadavg=os.getloadavg(), rounds=args.rounds,
               startup_floor_ms=round(startup_ms, 3), groups=groups, mismatch=mismatch)
    pp.write_json(os.path.join(wp["results"], "batch.json"), doc)
    pp.say("")
    pp.say("## 批处理 A/B（逐语料，rounds=" + str(args.rounds) + "，min 口径）")
    pp.say("| 语料 | 例数 | 逐文件 CLI ms | batch ms | 每例 ms（CLI→batch） | 加速 | 逐字节 |")
    pp.say("|---|---|---|---|---|---|---|")
    for lab, g in groups.items():
        pp.say("| " + lab + " | " + str(g["cases"]) + " | " + str(g["single_ms"]) + " | "
               + str(g["batch_ms"]) + " | " + str(g["single_ms_per_case"]) + " → "
               + str(g["batch_ms_per_case"]) + " | " + str(g["speedup"]) + "× | "
               + str(g["accepted"]) + "/" + str(g["accepted"]) + " |")
    pp.say("")
    pp.say("进程启动+退出地板（无参调用，本窗口）= " + str(round(startup_ms, 3)) + " ms/进程；"
           "batch rc 序列见 JSON（0=全接受，1=含未支持例属预期）。")
    if mismatch:
        pp.die("batch 产物不一致：" + ", ".join(mismatch[:5]))
    return doc


def cmd_all(args):
    cmd_build(args)
    cmd_profile(args)
    cmd_batch(args)


def parse_args(argv):
    ap = argparse.ArgumentParser(description="T-SPEED：pa_bin 编译吞吐剖析 + batch 加速")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("build", "profile", "batch", "all"):
        p = sub.add_parser(name)
        p.add_argument("--work", default=os.environ.get("PYADAMAS_SPEED_WORK", "/tmp/paspeed"))
        p.add_argument("--stage0", default=None)
        p.add_argument("--pa", default=None)
        p.add_argument("--pa-prof", dest="pa_prof", default=None)
        p.add_argument("--reps", type=int, default=3)
        p.add_argument("--rounds", type=int, default=3)
        p.add_argument("--corpus", default="all", choices=("bench", "asm", "run", "all"),
                       help="profile: 默认 all（bench+asm+run 抽样）；batch: 默认 all")
        p.add_argument("--run-sample", dest="run_sample", type=int, default=24)
        p.add_argument("--verify-cases", dest="verify_cases", type=int, default=8)
        p.add_argument("--regen", action="store_true", help="build：强制重新拼合 L5")
    a = ap.parse_args(argv)
    return a


def main(argv):
    args = parse_args(argv)
    if args.cmd == "build":
        cmd_build(args)
    elif args.cmd == "profile":
        cmd_profile(args)
    elif args.cmd == "batch":
        cmd_batch(args)
    else:
        cmd_all(args)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
