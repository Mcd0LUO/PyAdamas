#!/usr/bin/env python3
"""tools/ir_handoff_probe.py -- read-only feasibility measurement for IR memory handoff (data in historical design notes).

Method and conclusions: historical design notes This script only measures:
  * Does not modify any behavior code in src/ / runtime/ / selfhost/; instrumentation
    only touches L5 copies generated under --work by tools/selfhost_splice.py (same
    method as tools/pa_speed_profile.py; timing statements write only to stderr, and
    .s/.ir artifacts must be byte-identical to uninstrumented ones, checked in-script).
  * Build first (L5 splice + pa_bin / pa_bin_prof):
      python3 tools/pa_speed_profile.py build --work /tmp/irhandoff --regen
  * Then measure:
      python3 tools/ir_handoff_probe.py l5     --work /tmp/irhandoff --rounds 2 --dump
      python3 tools/ir_handoff_probe.py corpus --work /tmp/irhandoff --reps 2

Subcommands:
  l5      L5 self-compile (pa_bin canonical L5_full.py) per-phase breakdown: plain wall
          clock / instrumented phase breakdown
          (read/frontend/lower/irwrite/irparse/asmmeta/analyze/emit/join/write),
          interleaving plain and prof over rounds taking min; --dump adds "dump_ir text
          assembly" and "per-instruction parse inside irparse" timing variants (for gain
          decomposition).
  corpus  572 tests/compiler/asm_cases corpus-level phase breakdown (delegates to
          pa_speed_profile.py).
  all     l5 + corpus.

The default method of `--handoff` follows the production switch: A1 = no env var set,
the production default (handoff + .ir on disk), A0 explicitly sets PYADAMAS_IR_HANDOFF=0
to fall back to the text path, A2 = CANON_IR_TEXT=0 production form.

Exit code: 0 = measurement completed with matching artifacts; 1 = artifact mismatch /
instrumentation anchor mismatch; 2 = environment/argument error.
"""
import argparse
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
ASM_CASES = os.path.join(ROOT, "tests", "compiler", "asm_cases")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import prodbin_pipeline as pp  # noqa: E402

PROF_KEYS = ("read_us", "frontend_us", "lower_us", "irwrite_us", "irparse_us",
             "asmmeta_us", "asmanalyze_us", "emitmod_us", "joincat_us", "asmwrite_us")

# Add timing probes to L5_prof.py; each anchor must match exactly once.
DUMP_PATCHES = [
    # Hoist import time to the top (idempotent) so canonical mode resolves it before any lower-section call.
    ("# selfhost/lexer.py -- pyadamas lexer in pa (self-hosting P1 step 1).\n",
     "import time\n\n"
     "# selfhost/lexer.py -- pyadamas lexer in pa (self-hosting P1 step 1).\n"),
    ("def dump_ir(m: IrMod) -> str:\n",
     "DUMPUS_ACC: list[int] = []\n"
     "def dump_ir(m: IrMod) -> str:\n"
     "    _td0: float = time.perf_counter()\n"),
    ("    return chr(10).join(lines) + chr(10)\n",
     "    _td1: float = time.perf_counter()\n"
     "    _dus: int = int((_td1 - _td0) * 1000000.0 + 0.5)\n"
     "    DUMPUS_ACC.append(_dus)\n"
     "    sys.stderr.write(\"dumpprof dump_us=\" + str(_dus) + chr(10))\n"
     "    return chr(10).join(lines) + chr(10)\n"),
    ("def irf_inst_line(cl: str) -> Inst:\n",
     "INSTPARSE_ACC: list[int] = [0]\n"
     "def irf_inst_line(cl: str) -> Inst:\n"),
    ("                    cur.append(irf_inst_line(cl))\n",
     "                    _tia: float = time.perf_counter()\n"
     "                    cur.append(irf_inst_line(cl))\n"
     "                    INSTPARSE_ACC[0] += int((time.perf_counter() - _tia) * 1000000.0 + 0.5)\n"),
    ('" asmwrite_us=" + str(pawu) + chr(10))',
     '" asmwrite_us=" + str(pawu) + " instparse_us=" + str(INSTPARSE_ACC[0]) + chr(10))'),
]


def md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def clean_env(extra=None):
    env = pp.clean_env()
    # Require .ir output for per-phase measurements; handoff_env() sets per-variant env explicitly.
    env["CANON_IR_TEXT"] = "1"
    if extra:
        env.update(extra)
    return env


def run_timed(cmd, env, errpath):
    """Run once and return (wall ms, rc, stderr text); stdout is discarded."""
    t0 = time.perf_counter()
    with open(errpath, "wb") as ef:
        p = subprocess.run(cmd, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=ef)
    ms = (time.perf_counter() - t0) * 1000.0
    with open(errpath, "r", encoding="utf-8", errors="replace") as f:
        err = f.read()
    return ms, p.returncode, err


def parse_prof(err):
    """Extract the `prof k_us=v ...` line from instrumented stderr (same as pa_speed_profile.PROF_RE)."""
    for line in err.splitlines():
        if line.startswith("prof "):
            out = {}
            for kv in line[5:].split():
                k, _, v = kv.partition("=")
                out[k] = int(v)
            if all(k in out for k in PROF_KEYS):
                return out
    return None


def phase_row(plain_ms, prof_ms, prof_err):
    ph = parse_prof(prof_err)
    if ph is None:
        pp.die("插桩 prof 行缺失（看 --work/tmp/l5/*.err）")
    internal = sum(ph[k] / 1000.0 for k in PROF_KEYS)
    return dict(plain_ms=round(plain_ms, 3), prof_ms=round(prof_ms, 3),
                phases_us=ph, internal_ms=round(internal, 3),
                process_ms=round(prof_ms - internal, 3),
                share={k: round(ph[k] / 1000.0 / internal, 4) for k in PROF_KEYS})


def build_dump_variant(wp, stage0):
    """L5_prof.py + dump/per-instruction parse timing -> L5_dupprof.py -> pa_bin_dupprof."""
    src = os.path.join(wp["amal"], "L5_prof.py")
    dst = os.path.join(wp["amal"], "L5_dupprof.py")
    out = os.path.join(wp["bin"], "pa_bin_dupprof")
    with open(src, "r", encoding="utf-8") as f:
        txt = f.read()
    for old, new in DUMP_PATCHES:
        n = txt.count(old)
        if n != 1:
            pp.die("dump 插桩锚点命中 " + str(n) + " 次（应 1）：first=" + old.split(chr(10))[0])
        txt = txt.replace(old, new, 1)
    with open(dst, "w", encoding="utf-8") as f:
        f.write(txt)
    cache = os.path.join(wp["work"], "cache", "dump")
    shutil.rmtree(cache, ignore_errors=True)
    os.makedirs(cache, exist_ok=True)
    t0 = time.perf_counter()
    rc, outb, errb, _ = pp.run([stage0, "build", "-O2", "-o", out, dst],
                              env=clean_env({"PYADAMAS_CACHE_DIR": cache}), timeout=1800)
    ms = (time.perf_counter() - t0) * 1000.0
    if rc != 0 or not os.path.exists(out):
        pp.die("dupprof 构建失败 rc=" + str(rc) + "：" + pp.first_line(errb))
    return dict(binary=pp.file_meta(out), build_ms=round(ms, 1), l5_dupprof=pp.file_meta(dst))


def measure_dump_variant(wp, stage0, l5, env):
    """Build and run the dump/per-instruction parse timing variant; returns a dict with timing fields."""
    dv = build_dump_variant(wp, stage0)
    d = os.path.join(wp["tmp"], "l5")
    os.makedirs(d, exist_ok=True)
    os_ = os.path.join(d, "dump.s")
    oe = os.path.join(d, "dump.err")
    dms, drc, derr = run_timed([dv["binary"]["path"], l5, os_, "--mode=canonical", "--stats"],
                               env, oe)
    if drc != 0:
        pp.die("dupprof 运行失败 rc=" + str(drc) + "（stderr " + oe + "）")
    ph = parse_prof(derr) or {}
    dump_us = 0
    for line in derr.splitlines():
        if line.startswith("dumpprof dump_us="):
            dump_us = int(line.split("=", 1)[1])
    inst_us = int(ph.get("instparse_us", 0))
    if dump_us == 0:
        pp.die("dupprof dump_us 行缺失（stderr " + oe + "）")
    dv.update(dict(wall_ms=round(dms, 3), phases_us=ph, dump_us=dump_us,
                   instparse_us=inst_us))
    os.remove(os_)
    os.remove(os_ + ".ir")
    pp.say("[l5] dump_ir=" + str(dump_us / 1000.0) + " ms；irparse 中逐指令解析=" +
           str(inst_us / 1000.0) + " ms（irparse 全量=" +
           str(ph.get("irparse_us", 0) / 1000.0) + " ms）")
    return dv


# Variants: A0=text path + .ir, A1=handoff + .ir, A2=default env (handoff, no .ir).
HANDOFF_VARIANTS = (
    ("A0", {"PYADAMAS_IR_HANDOFF": "0", "CANON_IR_TEXT": "1"}),
    ("A1", {"CANON_IR_TEXT": "1"}),
    ("A2", {}),  # default path: keep clean_env unmodified
)


def handoff_env(extra):
    env = pp.clean_env()
    env.pop("CANON_IR_TEXT", None)
    env.update(extra)
    return env


def handoff_md5_list(paths):
    h = hashlib.md5()
    for p in paths:
        h.update(md5_file(p).encode())
        h.update(b"\n")
    return h.hexdigest()


def cmd_l5_handoff(args):
    wp = pp.work_paths(args.work)
    pp.ensure_dirs(wp)
    l5 = args.l5 or wp["l5"]
    pa = os.path.join(wp["bin"], "pa_bin")
    for p in (l5, pa):
        if not os.path.exists(p):
            pp.die("缺少 " + p + "（先跑 tools/pa_speed_profile.py build --work " + args.work + " --regen）")
    d = os.path.join(wp["tmp"], "handoff_l5")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    rounds = []
    for ridx in range(max(1, args.rounds)):
        for name, extra in HANDOFF_VARIANTS:
            outp = os.path.join(d, name + ".s")
            errp = os.path.join(d, name + ".err")
            ms, rc, _ = run_timed([pa, "canonical", l5, outp], handoff_env(extra), errp)
            if rc != 0:
                pp.die("L5 A/B 失败 variant=" + name + " rc=" + str(rc) + "（stderr " + errp + "）")
            irp = outp + ".ir"
            row = dict(round=ridx, variant=name, wall_ms=round(ms, 3),
                       s_md5=md5_file(outp), s_bytes=os.path.getsize(outp),
                       ir_exists=os.path.exists(irp))
            if os.path.exists(irp):
                row["ir_md5"] = md5_file(irp)
                row["ir_bytes"] = os.path.getsize(irp)
            else:
                row["ir_md5"] = ""
                row["ir_bytes"] = 0
            rounds.append(row)
            os.remove(outp)
            if os.path.exists(irp):
                os.remove(irp)
            pp.say("[l5-ab] round " + str(ridx + 1) + " " + name + "：" +
                   str(round(ms, 1)) + " ms  s_md5=" + row["s_md5"][:12] +
                   "  ir_md5=" + (row["ir_md5"][:12] if row["ir_md5"] else "(不落盘)"))
    sm = set()
    irm = set()
    bad = 0
    for row in rounds:
        sm.add(row["s_md5"])
        if row["variant"] != "A2":
            irm.add(row["ir_md5"])
        elif row["ir_exists"]:
            bad += 1
    if len(sm) != 1:
        bad += 1
    if len(irm) != 1:
        bad += 1
    best = {}
    for name, _e in HANDOFF_VARIANTS:
        vals = [r["wall_ms"] for r in rounds if r["variant"] == name]
        best[name] = round(min(vals), 3) if vals else 0.0
    doc = dict(schema="r69-ir-handoff-ab/1", generated_at=pp.iso_now(), root=ROOT,
               work=os.path.abspath(args.work), l5=pp.file_meta(l5),
               binary=pp.file_meta(pa), loadavg=os.getloadavg(), rounds=rounds,
               default_variant="A1",
               best_wall_ms=best,
               delta_a1_ms=round(best["A0"] - best["A1"], 3),
               delta_a2_ms=round(best["A0"] - best["A2"], 3),
               delta_a1_pct=round((best["A0"] - best["A1"]) / best["A0"] * 100.0, 2) if best["A0"] else 0.0,
               delta_a2_pct=round((best["A0"] - best["A2"]) / best["A0"] * 100.0, 2) if best["A0"] else 0.0,
               s_all_equal=(len(sm) == 1), ir_equal=(len(irm) == 1),
               a2_no_ir=(not any(r["variant"] == "A2" and r["ir_exists"] for r in rounds)))
    pp.write_json(os.path.join(wp["results"], "handoff_ab_l5.json"), doc)
    lab = {"A0": "PYADAMAS_IR_HANDOFF=0 回退：文本路径 + .ir 落盘（基线）",
           "A1": "默认（生产路径）：内存交接 + .ir 落盘（A1 契约形态）",
           "A2": "生产形态：内存交接 + 不落 .ir（CANON_IR_TEXT=0）"}
    pp.say("")
    pp.say("## L5 自编译 A/B（min 轮；同窗口）")
    pp.say("")
    pp.say("| 变体 | 语义 | min wall ms | Δ vs A0 |")
    pp.say("|---|---|---|---|")
    for name, _e in HANDOFF_VARIANTS:
        dd = best["A0"] - best[name]
        pc = (dd / best["A0"] * 100.0) if best["A0"] else 0.0
        pp.say("| " + name + " | " + lab[name] + " | " + str(best[name]) + " | " +
               ("-" if name == "A0" else ("-" + str(round(dd, 1)) + " ms（" + str(round(pc, 2)) + "%）")) + " |")
    pp.say("")
    pp.say("逐字节：三变体 .s " + ("全等（md5 " + list(sm)[0][:12] + "）" if len(sm) == 1 else "不等！") +
           "；A0/A1 的 .ir " + ("全等（md5 " + list(irm)[0][:12] + "）" if len(irm) == 1 else "不等！") +
           "；A2 无 .ir = " + str(doc["a2_no_ir"]) + "；loadavg " +
           str([round(x, 2) for x in doc["loadavg"]]))
    if bad != 0:
        pp.say("[FAIL] 交接路径与文本路径产物不一致（bad=" + str(bad) + "）")
    return 0 if bad == 0 else 1


def cmd_corpus_handoff(args):
    wp = pp.work_paths(args.work)
    pp.ensure_dirs(wp)
    pa = os.path.join(wp["bin"], "pa_bin")
    if not os.path.exists(pa):
        pp.die("缺少 " + pa + "（先跑 tools/pa_speed_profile.py build --work " + args.work + " --regen）")
    files = sorted(glob.glob(os.path.join(ASM_CASES, "*.py")))
    d = os.path.join(wp["tmp"], "handoff_corpus")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    rounds = []
    for ridx in range(max(1, args.reps)):
        for name, extra in HANDOFF_VARIANTS:
            od = os.path.join(d, name + "_" + str(ridx))
            os.makedirs(od)
            cmd = [pa, "batch"]
            outs = []
            i = 0
            for src in files:
                o = os.path.join(od, str(i) + ".s")
                cmd.append(src)
                cmd.append(o)
                outs.append(o)
                i += 1
            t0 = time.perf_counter()
            proc = subprocess.run(cmd, cwd=ROOT, env=handoff_env(extra),
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            ms = (time.perf_counter() - t0) * 1000.0
            if proc.returncode != 0:
                pp.die("corpus batch 失败 variant=" + name + " rc=" + str(proc.returncode) +
                       "：" + pp.first_line(proc.stderr))
            irc = 0
            for o in outs:
                if os.path.exists(o + ".ir"):
                    irc += 1
            row = dict(round=ridx, variant=name, wall_ms=round(ms, 3), cases=len(files),
                       s_md5_all=handoff_md5_list(outs), ir_files=irc)
            rounds.append(row)
            shutil.rmtree(od, ignore_errors=True)
            pp.say("[corpus-ab] round " + str(ridx + 1) + " " + name + "：" +
                   str(round(ms, 1)) + " ms  cases=" + str(len(files)) +
                   "  s_md5_all=" + row["s_md5_all"][:12] + "  .ir=" + str(irc))
    sm = set()
    bad = 0
    for row in rounds:
        sm.add(row["s_md5_all"])
    if len(sm) != 1:
        bad += 1
    best = {}
    for name, _e in HANDOFF_VARIANTS:
        vals = [r["wall_ms"] for r in rounds if r["variant"] == name]
        best[name] = round(min(vals), 3) if vals else 0.0
    doc = dict(schema="r69-ir-handoff-ab-corpus/1", generated_at=pp.iso_now(), root=ROOT,
               work=os.path.abspath(args.work), binary=pp.file_meta(pa),
               loadavg=os.getloadavg(), rounds=rounds, best_wall_ms=best,
               default_variant="A1",
               delta_a1_ms=round(best["A0"] - best["A1"], 3),
               delta_a2_ms=round(best["A0"] - best["A2"], 3),
               s_all_equal=(len(sm) == 1), cases=len(files))
    pp.write_json(os.path.join(wp["results"], "handoff_ab_corpus.json"), doc)
    pp.say("")
    pp.say("## 572 asm_cases 语料 A/B（pa_bin batch 单进程，min 轮；同窗口）")
    pp.say("")
    pp.say("| 变体 | min wall ms | Δ vs A0 | .s 逐字节 |")
    pp.say("|---|---|---|---|")
    for name, _e in HANDOFF_VARIANTS:
        dd = best["A0"] - best[name]
        pp.say("| " + name + " | " + str(best[name]) + " | " +
               ("-" if name == "A0" else ("-" + str(round(dd, 1)) + " ms")) +
               " | " + ("全等" if len(sm) == 1 else "不等！") + " |")
    pp.say("")
    pp.say("572 例 .s 聚合 md5=" + (list(sm)[0][:12] if len(sm) == 1 else "UNSTABLE") +
           "；loadavg " + str([round(x, 2) for x in doc["loadavg"]]))
    return 0 if bad == 0 else 1


def cmd_l5(args):
    wp = pp.work_paths(args.work)
    pp.ensure_dirs(wp)
    l5 = args.l5 or wp["l5"]
    pa = os.path.join(wp["bin"], "pa_bin")
    prof = os.path.join(wp["bin"], "pa_bin_prof")
    for p in (l5, pa, prof):
        if not os.path.exists(p):
            pp.die("缺少 " + p + "（先跑 tools/pa_speed_profile.py build --work " + args.work + " --regen）")
    stage0 = pp.resolve_stage0(args.stage0)
    env = clean_env()
    d = os.path.join(wp["tmp"], "l5")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    startup = min(run_timed([pa], env, os.path.join(d, "usage.err"))[0] for _ in range(25))
    rounds = []
    for ridx in range(max(1, args.rounds)):
        ps = os.path.join(d, "plain%d.s" % ridx)
        qs = os.path.join(d, "prof%d.s" % ridx)
        pe = os.path.join(d, "plain%d.err" % ridx)
        qe = os.path.join(d, "prof%d.err" % ridx)
        pms, prc, _ = run_timed([pa, "canonical", l5, ps], env, pe)
        qms, qrc, qerr = run_timed([prof, l5, qs, "--mode=canonical", "--stats"], env, qe)
        if prc != 0 or qrc != 0:
            pp.die("L5 自编译失败 plain rc=" + str(prc) + " prof rc=" + str(qrc) +
                   "（stderr " + pe + " / " + qe + "）")
        same_s = md5_file(ps) == md5_file(qs)
        same_ir = md5_file(ps + ".ir") == md5_file(qs + ".ir")
        row = phase_row(pms, qms, qerr)
        row.update(dict(round=ridx, s_md5=md5_file(ps), ir_md5=md5_file(ps + ".ir"),
                        s_bytes=os.path.getsize(ps), ir_bytes=os.path.getsize(ps + ".ir"),
                        prof_s_equal_plain=same_s, prof_ir_equal_plain=same_ir))
        if not (same_s and same_ir):
            pp.die("插桩不透明：round " + str(ridx) + " 的 .s/.ir 与 plain 不一致")
        rounds.append(row)
        for p in (ps, qs, ps + ".ir", qs + ".ir"):
            try:
                os.remove(p)
            except OSError:
                pass
        pp.say("[l5] round " + str(ridx + 1) + "/" + str(args.rounds) +
               "：plain=" + str(round(pms, 1)) + " ms  prof=" + str(round(qms, 1)) +
               " ms  内部=" + str(round(row["internal_ms"], 1)) + " ms  产物一致")
    best = min(rounds, key=lambda r: r["plain_ms"])
    doc = dict(schema="r67-ir-handoff-probe/1", generated_at=pp.iso_now(), root=ROOT,
               work=os.path.abspath(args.work), l5=pp.file_meta(l5),
               binaries=dict(pa=pp.file_meta(pa), pa_prof=pp.file_meta(prof)),
               loadavg=os.getloadavg(), startup_floor_ms=round(startup, 3),
               rounds=rounds, best=best)
    if args.dump:
        pp.say("[l5] 构建 dump/逐指令解析计时变体（pa_bin_dupprof）")
        doc["dump_variant"] = measure_dump_variant(wp, stage0, l5, env)
    pp.write_json(os.path.join(wp["results"], "l5_handoff.json"), doc)
    print_l5_md(doc)
    return 0


def cmd_dump_only(args):
    """Only (re)measure the dump variant and merge into existing l5_handoff.json (for rerun after anchor fix)."""
    wp = pp.work_paths(args.work)
    pp.ensure_dirs(wp)
    l5 = args.l5 or wp["l5"]
    jp = os.path.join(wp["results"], "l5_handoff.json")
    if not os.path.exists(jp):
        pp.die("--dump-only 需要已有 l5_handoff.json（先跑一次 l5 测量）")
    with open(jp, encoding="utf-8") as f:
        doc = json.load(f)
    stage0 = pp.resolve_stage0(args.stage0)
    env = clean_env()
    pp.say("[l5] 构建 dump/逐指令解析计时变体（pa_bin_dupprof）")
    doc["dump_variant"] = measure_dump_variant(wp, stage0, l5, env)
    pp.write_json(jp, doc)
    print_l5_md(doc)
    return 0


def print_l5_md(doc):
    b = doc["best"]
    pp.say("")
    pp.say("## L5 自编译逐相（min 轮；单位 ms；内部 = 各相和，进程开销 = prof 墙钟 − 内部）")
    pp.say("")
    pp.say("| 相 | us | ms | 内部占比 |")
    pp.say("|---|---|---|---|")
    for k in PROF_KEYS:
        pp.say("| " + k[:-3] + " | " + str(b["phases_us"][k]) + " | " +
               str(round(b["phases_us"][k] / 1000.0, 1)) + " | " +
               str(round(b["share"][k] * 100.0, 1)) + "% |")
    pp.say("")
    pp.say("plain 墙钟 " + str(b["plain_ms"]) + " ms / prof 墙钟 " + str(b["prof_ms"]) +
           " ms / 内部 " + str(b["internal_ms"]) + " ms / 进程开销 " + str(b["process_ms"]) +
           " ms（启动地板 " + str(doc["startup_floor_ms"]) + " ms）；.s " +
           str(b["s_bytes"]) + " B / .ir " + str(b["ir_bytes"]) + " B；loadavg " +
           str([round(x, 2) for x in doc["loadavg"]]))
    if "dump_variant" in doc:
        dv = doc["dump_variant"]
        pp.say("")
        pp.say("dump 变体：墙钟 " + str(dv["wall_ms"]) + " ms；dump_ir=" +
               str(round(dv["dump_us"] / 1000.0, 1)) + " ms；irparse=" +
               str(round(dv["phases_us"].get("irparse_us", 0) / 1000.0, 1)) +
               " ms（其中逐指令解析 " + str(round(dv["instparse_us"] / 1000.0, 1)) + " ms）")


def cmd_corpus(args):
    wp = pp.work_paths(args.work)
    pp.ensure_dirs(wp)
    cmd = [sys.executable, os.path.join(TOOLS, "pa_speed_profile.py"), "profile",
           "--work", args.work, "--corpus", "asm", "--reps", str(args.reps)]
    p = subprocess.run(cmd, cwd=ROOT, env=clean_env())
    if p.returncode != 0:
        pp.die("pa_speed_profile profile 失败 rc=" + str(p.returncode))
    src = os.path.join(wp["results"], "profile.json")
    dst = os.path.join(wp["results"], "profile_asm.json")
    shutil.copyfile(src, dst)
    with open(dst, encoding="utf-8") as f:
        doc = json.load(f)
    s = doc.get("by_label", {}).get("asm")
    if not s:
        pp.die("profile_asm.json 缺 asm 汇总")
    pp.say("")
    pp.say("## 语料级（asm 例，min 轮，单位 ms / 内部占比）")
    pp.say("")
    pp.say("| 例数 | wall | 进程开销 | 读源 | 前端 | lower | IR 写 | irparse | asmmeta | analyze | emit | join | asm 写 |")
    pp.say("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    cells = [str(s["wall_sum_ms"]),
             str(round(s["startup_sum_ms"], 1)) + " (" + str(round(s["startup_share"] * 100.0)) + "%)"]
    for k in PROF_KEYS:
        cells.append(str(s["phase_sum_ms"][k]) + " (" + str(round(s["phase_share"][k] * 100.0, 1)) + "%)")
    pp.say("| " + str(s["cases"]) + " | " + " | ".join(cells) + " |")
    pp.say("")
    pp.say("（逐例行与 stage0 对照见 " + dst + "；口径 = tools/pa_speed_profile.py）")
    return 0


def parse_args(argv):
    ap = argparse.ArgumentParser(description="R67/R68/R69 IR 内存交接可行性测量（只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("l5", "corpus", "all"):
        p = sub.add_parser(name)
        p.add_argument("--work", default=os.environ.get("PYADAMAS_SPEED_WORK", "/tmp/paspeed-r67"))
        p.add_argument("--stage0", default=None)
        p.add_argument("--rounds", type=int, default=2)
        p.add_argument("--reps", type=int, default=2)
        p.add_argument("--l5", default=None, help="覆盖 L5 拼合件路径（默认 <work>/amal/L5_full.py）")
        p.add_argument("--dump", action="store_true", help="l5：追加 dump/逐指令解析计时变体")
        p.add_argument("--dump-only", dest="dump_only", action="store_true",
                       help="l5：只用已有 l5_handoff.json 重测 dump 变体")
        p.add_argument("--handoff", action="store_true",
                       help="l5/corpus：IR 内存交接 A/B（A0=PYADAMAS_IR_HANDOFF=0 回退文本路径 / "
                            "A1=默认（交接+.ir 落盘）/ A2=交接+CANON_IR_TEXT=0 不落 .ir；"
                            "同窗口 min 轮 + 产物 md5 逐字节判据）")
    return ap.parse_args(argv)


def main(argv):
    args = parse_args(argv)
    rc = 0
    if args.cmd in ("l5", "all"):
        if args.handoff:
            rc = cmd_l5_handoff(args)
        elif args.dump_only:
            cmd_dump_only(args)
        else:
            cmd_l5(args)
    if args.cmd in ("corpus", "all"):
        if args.handoff:
            r2 = cmd_corpus_handoff(args)
            if r2 != 0:
                rc = r2
        else:
            cmd_corpus(args)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
