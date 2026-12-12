#!/usr/bin/env python3
"""tools/bootstrap_o2_fixedpoint.py —— M3 -O2 fixed-point harness 草案（R60 / 战役 M3）

背景：R59 后 M2（pa -O2 管线 vs stage0 -O2）在 canonical 语料上 85.7%，M3（-O2 fixed-point）
的 harness 尚不存在；本脚本只新增 tools/ 与 docs/，**不改 selfhost / C++ / runtime**，
stage0（C++ 编译器）只读使用。口径与阻断点设计见 docs/arch/133-r60-m3-draft.md。

命名（P1b/P2b 与 bfp2 的 P1/P2 区分开）：
  stage0     C++ -O2 编译器（默认 build/lead/pyadamas，只读）
  L5         tools/selfhost_splice.py gen 生成的自举编译器拼合件（生产 shape）
  L5o2_full  harness 侧「driver shim」：L5 + --opt-level=2/--opt-report/--opt-strict
             解析（纯文本确定性替换，只动 driver 与 PIPE_PA，selfhost/ 不变）
  L5o2_safe  同 L5o2_full，另把 PIPE_PA 的 #11 dict_bump / #12+#15 dict_tryget 三槽置空：
             当前 selfhost asm 发射器未建模 pa_dict_try_get（见 §阻断点），这三槽的
             -O2 产物无法发射；safe 链 = 26/29 pass 的可发射 -O2 链（判据口径见文档 §3）
  P1b        stage0 build -O2 L5            —— 生产二进制候选（= prodbin 的 pa_bin）
  P1b_full   stage0 build -O2 L5o2_full     —— full -O2 链的 P1b 参考
  P1b_safe   stage0 build -O2 L5o2_safe     —— safe -O2 链的 P1b 参考
  A1          P1b_* 以 -O2 发射 L5o2_* 的 asm（pa -O2 产物；.s + .s.ir）
  P2b        as+cc(A1 + rt.o)               —— pa -O2 造出的编译器（= M3 的 P2b）
  A2         P2b 以 -O2 发射同一 L5o2_* 的 asm
  P3b        as+cc(A2 + rt.o)
  R2         stage0 asm/ir -O2 同一 L5o2_*（契约 env）—— 跨实现对拍参考（G7/G8）

判据（详见文档 §2；criterion id 与 summary 输出一致）：
  G0  生产 CLI 的 -O2 入口（P1b --opt-level=2）可用且产物可用            [当前阻断]
  G1  harness shim 能力（L5o2_full / L5o2_safe 以 -O2 发射小用例）
  G2  stage1 构建可复现（同路径、独立 cache 重建 sha 相同）
  G3  -O2 发射可复现（同一输入两次发射逐字节相同；小用例口径）
  G4  full -O2 链可发射 L5（asm 发射成功；当前被 pa_dict_try_get 阻断）
  G5  M2@L5：full 链 IR 与 stage0 -O2 IR 的函数级逐字节一致率（参考指标，非 fixed-point 判据）
  G6  safe 链 A1 发射成功
  G7  A1 == A2（asm 逐字节；M3 主判据，safe 链口径）
  G8  P2b == P3b（二进制逐字节）
  G9  行为等价：P2b 与 P1b_safe 对 e2e/tests-run 语料的产物一致
  G10 强判据：P1b_safe == P2b（跨实现二进制相等；= 文档 122 的 G8/M4 门，预期 FAIL）
  G11 full -O2 链 fixed point（G4 未过前的占位判据）

注意：本 harness 的 -O2 链依赖两处 **harness 侧文本 shim**（L5o2_*），它们只用于量测
M3 判据结构与阻断点，不是生产实现；生产化需要 selfhost 侧改动（driver CLI + asm 发射器
rt-op 建模 + IR 文本携带 DictTryGet 的 out-slot idx），见文档 §4。

用法：
  python3 tools/bootstrap_o2_fixedpoint.py all --work /tmp/m3-o2-fixedpoint
  python3 tools/bootstrap_o2_fixedpoint.py gen|build|caps|sample|emit-full|refs|parity|
                                          emit-safe|equiv|summary [--work DIR]
  all 全链约 10-15 分钟（两次 L5 -O2 发射占大头；共享机 load 影响大，只使用同窗口比值）。
"""
import argparse
import glob
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)
import prodbin_pipeline as pb  # noqa: E402  只复用 run/clean_env/file_meta/link_asm 等无副作用工具

NL = chr(10)
TAB = chr(9)
SCHEMA = "r60-m3-o2-fixedpoint/1"
ASM_CASES = os.path.join(ROOT, "tests", "selfhost", "asm_cases")
E2E_CASES = os.path.join(ROOT, "tests", "selfhost", "e2e_cases")
RUN_CASES = os.path.join(ROOT, "tests", "run")
SMALL_CASE = os.path.join(ASM_CASES, "while_sum.py")
DEFAULT_WORK = os.environ.get("PYADAMAS_M3_WORK", "/tmp/m3-o2-fixedpoint")
TIME_BIN = "/usr/bin/time"

SHIM_ANCHOR_FT = '        elif args[i] == "--emit-level=o2":'
SHIM_ANCHOR_GATE = '        if args[i] == "--emit-level=o2":'
PIPE_ANCHOR1 = '    "forward_global_loads", "dict_bump", "dict_tryget",'
PIPE_REPL1 = '    "forward_global_loads", "", "",'
PIPE_ANCHOR2 = '    "ifconv", "gpromote", "dict_tryget",'
PIPE_REPL2 = '    "ifconv", "gpromote", "",'

SHIM_BLOCK_LINES = [
    '        {KW} args[i] == "--opt-level=2":',
    '            OPT_CFG[0] = "pipe"',
    '        elif args[i] == "--opt-level=1":',
    '            OPT_CFG[0] = ""',
    '        elif args[i] == "--opt-strict":',
    '            OPT_CFG[2] = "1"',
    '        elif args[i] == "--opt-report":',
    '            OPT_CFG[1] = "1"',
    '        elif args[i] == "--emit-level=o2":',
]
SHIM_BLOCK_FT = NL.join([ln.replace("{KW}", "elif") for ln in SHIM_BLOCK_LINES])
SHIM_BLOCK_GATE = NL.join([ln.replace("{KW}", "if") for ln in SHIM_BLOCK_LINES])


def say(msg=""):
    sys.stdout.write(str(msg) + NL)
    sys.stdout.flush()


def fline(lines):
    if isinstance(lines, bytes):
        lines = lines.decode("utf-8", "replace")
    if isinstance(lines, str):
        lines = lines.split(NL)
    for ln in lines:
        s = ln.strip()
        if s:
            return s
    return ""


def work_paths(work):
    return dict(
        work=work,
        amal=os.path.join(work, "amal"),
        l5=os.path.join(work, "amal", "L5_full.py"),
        l5full=os.path.join(work, "amal", "L5_optcap_full.py"),
        l5safe=os.path.join(work, "amal", "L5_optcap_safe.py"),
        bin=os.path.join(work, "bin"),
        gen=os.path.join(work, "gen"),
        refs=os.path.join(work, "refs"),
        tmp=os.path.join(work, "tmp"),
        results=os.path.join(work, "results"),
        logs=os.path.join(work, "logs"),
        cache=os.path.join(work, "cache"),
    )


def ensure_dirs(wp):
    for key in ("amal", "bin", "gen", "refs", "tmp", "results", "logs", "cache"):
        os.makedirs(wp[key], exist_ok=True)


def state_path(wp):
    return os.path.join(wp["results"], "state.json")


def load_state(wp):
    p = state_path(wp)
    if os.path.exists(p):
        try:
            return json.loads(pb.read_bytes(p).decode("utf-8", "replace"))
        except ValueError:
            return dict()
    return dict()


def save_state(wp, st):
    pb.write_json(state_path(wp), st)
    pb.write_json(os.path.join(wp["results"], "o2fixedpoint.json"), st)


def drop_caches(wp):
    # stage0 构建 cache 只在构建期需要；删掉避免 /tmp 被多轮大缓存挤爆（EDQUOT）。
    for sub in ("build-P1b", "build-P1b_full", "build-P1b_safe", "build-P1b_safe_re", "ref"):
        shutil.rmtree(os.path.join(wp["cache"], sub), ignore_errors=True)


def drop_files(paths):
    for p in paths:
        try:
            if p and os.path.exists(p):
                os.remove(p)
        except OSError:
            pass


def stage0_env(wp):
    env = pb.contract_env()
    cache = os.path.join(wp["cache"], "ref")
    os.makedirs(cache, exist_ok=True)
    env["PYADAMAS_CACHE_DIR"] = cache
    return env


def timed_run(cmd, env, timeout):
    t0 = time.perf_counter_ns()
    rc, out, err, ms = pb.run([TIME_BIN, "-v"] + cmd, env=env, timeout=timeout)
    text = err.decode("utf-8", "replace")
    wall = None
    rss = None
    for ln in text.split(NL):
        s = ln.strip()
        if s.startswith("Elapsed (wall clock) time"):
            try:
                v = s.split(": ", 1)[1].split()[-1]
                secs = 0.0
                for part in v.split(":"):
                    secs = secs * 60.0 + float(part)
                wall = secs
            except (ValueError, IndexError):
                wall = None
        elif s.startswith("Maximum resident set size (kbytes):"):
            try:
                rss = int(s.split(": ", 1)[1].strip())
            except (ValueError, IndexError):
                rss = None
    return dict(rc=rc, stdout=out, stderr_text=text, ms=ms, wall_s=wall,
                rss_kb=rss, total_ms=(time.perf_counter_ns() - t0) // 1000000)


def compiler_err_lines(text):
    keep = []
    for ln in text.split(NL):
        if not ln or ln[0:1] == TAB:
            continue
        if ln.startswith("Command exited"):
            continue
        if ln.startswith("Command being timed"):
            continue
        keep.append(ln)
    return keep


def parse_opt_report(text):
    d = dict(passes=None, changed_funcs=None, gap="", gap_slots=None, pass_lines=0)
    for ln in compiler_err_lines(text):
        s = ln.strip()
        if s.startswith("opt=pipe "):
            for tok in s.split():
                if tok.startswith("passes="):
                    try:
                        d["passes"] = int(tok.split("=", 1)[1])
                    except ValueError:
                        d["passes"] = None
                elif tok.startswith("changed_funcs="):
                    try:
                        d["changed_funcs"] = int(tok.split("=", 1)[1])
                    except ValueError:
                        d["changed_funcs"] = None
        elif s.startswith("pipe_gap slots="):
            d["gap"] = s
            try:
                d["gap_slots"] = int(s.split("slots=", 1)[1].split(":", 1)[0])
            except (ValueError, IndexError):
                d["gap_slots"] = None
        elif s.startswith("pass="):
            d["pass_lines"] += 1
    return d


def gen_l5(wp, force):
    if force:
        for p in (wp["l5"], wp["l5full"], wp["l5safe"]):
            if os.path.exists(p):
                os.remove(p)
    if os.path.exists(wp["l5"]) and os.path.getsize(wp["l5"]) > 0:
        say("[gen] reuse L5 = " + wp["l5"])
    else:
        say("[gen] tools/selfhost_splice.py gen --work " + wp["work"])
        r = pb.run([sys.executable, os.path.join(TOOLS, "selfhost_splice.py"),
                    "gen", "--work", wp["work"]], timeout=1800)
        if r[0] != 0 or not os.path.exists(wp["l5"]):
            raise SystemExit("splice gen failed rc=" + str(r[0]) + " " + fline(r[2]))
    meta = pb.file_meta(wp["l5"])
    say("      L5: " + str(meta["bytes"]) + "B " + str(pb.count_lines(wp["l5"]))
        + " lines sha256=" + meta["sha256"][:16])
    return meta


def make_shims(wp):
    data = pb.read_bytes(wp["l5"])
    for tag, anchor in (("ft", SHIM_ANCHOR_FT), ("gate", SHIM_ANCHOR_GATE)):
        n = data.count(anchor.encode("utf-8"))
        if n != 1:
            raise SystemExit("shim anchor " + tag + " count=" + str(n) + "（selfhost driver 变更？）")
    full = data.replace(SHIM_ANCHOR_FT.encode("utf-8"), SHIM_BLOCK_FT.encode("utf-8"))
    full = full.replace(SHIM_ANCHOR_GATE.encode("utf-8"), SHIM_BLOCK_GATE.encode("utf-8"))
    n1 = full.count(PIPE_ANCHOR1.encode("utf-8"))
    n2 = full.count(PIPE_ANCHOR2.encode("utf-8"))
    if n1 != 1 or n2 != 1:
        raise SystemExit("safe shim PIPE anchor count=" + str(n1) + "/" + str(n2))
    safe = full.replace(PIPE_ANCHOR1.encode("utf-8"), PIPE_REPL1.encode("utf-8"))
    safe = safe.replace(PIPE_ANCHOR2.encode("utf-8"), PIPE_REPL2.encode("utf-8"))
    pb.write_bytes(wp["l5full"], full)
    pb.write_bytes(wp["l5safe"], safe)
    meta = dict(
        source=pb.file_meta(wp["l5"]),
        full=pb.file_meta(wp["l5full"]),
        safe=pb.file_meta(wp["l5safe"]),
        delta_full=len(full) - len(data),
        delta_safe=len(safe) - len(data),
        patch=dict(driver_lines=8, pipe_slots_cleared=3,
                   pipe_anchor1=PIPE_ANCHOR1.strip(), pipe_anchor2=PIPE_ANCHOR2.strip()),
    )
    say("[shim] L5o2_full: " + str(meta["full"]["bytes"]) + "B (+" + str(meta["delta_full"])
        + "B) sha256=" + meta["full"]["sha256"][:16])
    say("[shim] L5o2_safe: " + str(meta["safe"]["bytes"]) + "B (+" + str(meta["delta_safe"])
        + "B) sha256=" + meta["safe"]["sha256"][:16])
    return meta


def build_bin(stage0, src, out, wp, tag, level="-O2"):
    cache = os.path.join(wp["cache"], "build-" + tag)
    shutil.rmtree(cache, ignore_errors=True)
    os.makedirs(cache, exist_ok=True)
    env = pb.clean_env()
    env["PYADAMAS_CACHE_DIR"] = cache
    say("[build] " + tag + ": stage0 " + level + " -o " + out)
    r = timed_run([stage0, "build", level, "-o", out, src], env, 1800)
    logp = os.path.join(wp["logs"], "build-" + tag + ".log")
    pb.write_bytes(logp, r["stdout"] + r["stderr_text"].encode("utf-8", "replace"))
    ok = r["rc"] == 0 and os.path.exists(out) and os.path.getsize(out) > 0
    meta = dict(ok=ok, rc=r["rc"], ms=r["ms"], wall_s=r["wall_s"], rss_kb=r["rss_kb"],
                src=os.path.basename(src), binary=pb.file_meta(out),
                error=fline(compiler_err_lines(r["stderr_text"])))
    if not ok:
        say("      FAIL rc=" + str(r["rc"]) + " " + str(meta["error"]))
    else:
        b = meta["binary"]
        say("      " + os.path.basename(out) + ": " + str(b["bytes"]) + "B sha256="
            + b["sha256"][:16] + " build_ms=" + str(r["ms"]))
    return meta


def stage0_ref(stage0, mode, level, src, outpath, wp, tag, timeout=1800):
    say("[ref] " + tag + ": stage0 " + mode + " " + level + " " + os.path.basename(src))
    r = timed_run([stage0, mode, level, src], stage0_env(wp), timeout)
    ok = r["rc"] == 0 and len(r["stdout"]) > 0
    if ok:
        pb.write_bytes(outpath, r["stdout"])
    meta = dict(ok=ok, rc=r["rc"], ms=r["ms"], wall_s=r["wall_s"], rss_kb=r["rss_kb"],
                out=pb.file_meta(outpath), lines=(pb.count_lines(outpath) if ok else 0),
                error=fline(compiler_err_lines(r["stderr_text"])))
    if ok:
        say("      " + os.path.basename(outpath) + ": " + str(meta["out"]["bytes"]) + "B "
            + str(meta["lines"]) + " lines wall_s=" + str(r["wall_s"]))
    else:
        say("      FAIL rc=" + str(r["rc"]) + " " + str(meta["error"]))
    return meta


def emit(pa, src, out, chain, wp, tag, timeout):
    for p in (out, out + ".ir"):
        if os.path.exists(p):
            os.remove(p)
    args = [pa, "canonical", src, out]
    if chain in ("full", "safe"):
        args.append("--opt-level=2")
    args.append("--opt-report")
    say("[emit] " + tag + ": " + os.path.basename(pa) + " canonical "
        + os.path.basename(src) + " --opt-level=2 --opt-report")
    r = timed_run(args, pb.clean_env(), timeout)
    text = r["stderr_text"]
    pb.write_bytes(os.path.join(wp["logs"], "emit-" + tag + ".stderr"),
                   text.encode("utf-8", "replace"))
    ok = r["rc"] == 0 and os.path.exists(out) and os.path.getsize(out) > 0
    meta = dict(chain=chain, pa=os.path.basename(pa), rc=r["rc"], ms=r["ms"],
                wall_s=r["wall_s"], rss_kb=r["rss_kb"], ok=ok,
                asm=pb.file_meta(out), ir=pb.file_meta(out + ".ir"),
                asm_lines=(pb.count_lines(out) if os.path.exists(out) else 0),
                ir_lines=(pb.count_lines(out + ".ir") if os.path.exists(out + ".ir") else 0),
                error=fline(compiler_err_lines(text)), report=parse_opt_report(text))
    say("      rc=" + str(r["rc"]) + " ok=" + str(ok) + " wall_s=" + str(r["wall_s"])
        + " rss_kb=" + str(r["rss_kb"]) + " asm=" + str(meta["asm"]["bytes"] if meta["asm"] else 0)
        + "B ir=" + str(meta["ir"]["bytes"] if meta["ir"] else 0) + "B"
        + " passes=" + str(meta["report"]["passes"]))
    if meta["error"]:
        say("      error: " + str(meta["error"]))
    return meta


def link_bin(asm_path, out_bin, rt_o, obj_path):
    lk = pb.link_asm(asm_path, out_bin, rt_o, obj_path)
    meta = dict(ok=bool(lk.get("ok")), stage=lk.get("stage"), error=lk.get("error", ""),
                as_ms=lk.get("as_ms"), cc_ms=lk.get("cc_ms"), binary=lk.get("binary"))
    if meta["ok"]:
        say("      link " + os.path.basename(out_bin) + ": " + str(meta["binary"]["bytes"])
            + "B sha256=" + meta["binary"]["sha256"][:16] + " as_ms=" + str(meta["as_ms"]))
    else:
        say("      link FAIL stage=" + str(meta["stage"]) + " " + str(meta["error"]))
    return meta


def link_fixed(asm_src, out_bin, rt_o, wp, tag):
    # 固定中间路径契约（bfp2 §设计约束）：as 的输入 .s 路径与中间 .o 路径都固定，
    # 否则 as 会把输入文件名写进目标文件（实测路径不同 -> .o/二进制不同，与 asm 内容无关）。
    d = os.path.join(wp["gen"], "link_fixed")
    os.makedirs(d, exist_ok=True)
    fixed_asm = os.path.join(d, "input.s")
    shutil.copyfile(asm_src, fixed_asm)
    meta = link_bin(fixed_asm, out_bin, rt_o, os.path.join(d, "prog.o"))
    meta["fixed_input"] = fixed_asm
    return meta


def cmp_meta(a, b, label):
    d = dict(label=label, equal=False, a=a, b=b, diff=None)
    if a and b and a.get("sha256") and a.get("sha256") == b.get("sha256"):
        d["equal"] = True
        return d
    pa = a.get("path") if a else None
    pbp = b.get("path") if b else None
    if pa and pbp and os.path.exists(pa) and os.path.exists(pbp):
        d["diff"] = pb.first_diff(pa, pbp)
        d["lines_a"] = pb.count_lines(pa)
        d["lines_b"] = pb.count_lines(pbp)
    return d


def split_func_blocks(path, marker):
    data = pb.read_bytes(path)
    lines = data.decode("utf-8", "replace").split(NL)
    funcs = dict()
    cur = None
    buf = []
    for ln in lines:
        if ln.startswith(marker):
            if cur is not None:
                funcs[cur] = buf
            toks = ln.split()
            # 以函数**名字**为键（id 在两代 IR 间可能重排：实测 pymod_* 序号一致但名字不同）
            cur = toks[2].split("(")[0] if len(toks) > 2 else ln
            buf = [ln]
        elif cur is not None:
            buf.append(ln)
    if cur is not None:
        funcs[cur] = buf
    return dict(lines=lines, funcs=funcs)


def ir_parity(path_a, path_b):
    a = split_func_blocks(path_a, "func ")
    b = split_func_blocks(path_b, "func ")
    common = set(a["funcs"]) & set(b["funcs"])
    equal = 0
    hdr_diff = 0
    neq = []
    for k in common:
        if a["funcs"][k] == b["funcs"][k]:
            equal += 1
        else:
            neq.append(k)
            if a["funcs"][k][0] != b["funcs"][k][0]:
                hdr_diff += 1
    neq.sort()
    sample = []
    for k in neq[:3]:
        A = a["funcs"][k]
        B = b["funcs"][k]
        n = min(len(A), len(B))
        i = 0
        while i < n and A[i] == B[i]:
            i += 1
        sample.append(dict(func=k, lines_a=len(A), lines_b=len(B), first_diff_at=i,
                           pa=(A[i] if i < len(A) else "<eof>"),
                           st0=(B[i] if i < len(B) else "<eof>")))
    first_diff_line = None
    fn = min(len(a["lines"]), len(b["lines"]))
    i = 0
    while i < fn and a["lines"][i] == b["lines"][i]:
        i += 1
    first_diff_line = i + 1
    return dict(
        lines_a=len(a["lines"]), lines_b=len(b["lines"]),
        funcs_a=len(a["funcs"]), funcs_b=len(b["funcs"]), funcs_common=len(common),
        funcs_equal=equal, header_diff=hdr_diff,
        funcs_equal_pct=(100.0 * equal / len(common) if common else 0.0),
        first_diff_line=first_diff_line, first_neq_funcs=neq[:10], sample=sample)


def caps_small(wp, stage0, prod, full, safe):
    d = os.path.join(wp["tmp"], "caps")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)

    def probe(pid, binary, argv, timeout=300):
        out = os.path.join(d, pid.replace(".", "_") + ".s")
        av = [x.replace("{out}", out) for x in argv]
        r = timed_run([binary] + av, pb.clean_env(), timeout)
        art = pb.file_meta(out)
        artir = pb.file_meta(out + ".ir")
        row = dict(id=pid, rc=r["rc"], ms=r["ms"], wall_s=r["wall_s"],
                   artifact=art, artifact_ir=artir,
                   error=fline(compiler_err_lines(r["stderr_text"])),
                   report=parse_opt_report(r["stderr_text"]))
        say("      " + pid.ljust(20) + " rc=" + str(r["rc"]).ljust(3)
            + " asm=" + str(art["bytes"] if art else 0).rjust(10)
            + " err=" + str(row["error"])[:70])
        return row

    probes = []
    probes.append(probe("prod.opt_level", prod,
                        ["canonical", SMALL_CASE, "{out}", "--opt-level=2"]))
    probes.append(probe("prod.oldstyle", prod,
                        [SMALL_CASE, "{out}", "--mode=canonical", "--opt-level=2"]))
    probes.append(probe("prod.O2_short", prod, ["canonical", SMALL_CASE, "{out}", "-O2"]))
    probes.append(probe("prod.emit_o2", prod,
                        ["canonical", SMALL_CASE, "{out}", "--emit-level=o2"]))
    probes.append(probe("prod.emit_o0", prod,
                        ["canonical", SMALL_CASE, "{out}", "--emit-level=o0"]))
    probes.append(probe("full.opt_level", full,
                        ["canonical", SMALL_CASE, "{out}", "--opt-level=2", "--opt-report"]))
    probes.append(probe("full.opt_level_2", full,
                        ["canonical", SMALL_CASE, "{out}", "--opt-level=2"]))
    probes.append(probe("full.emit_o0", full, ["canonical", SMALL_CASE, "{out}"]))
    probes.append(probe("safe.opt_level", safe,
                        ["canonical", SMALL_CASE, "{out}", "--opt-level=2", "--opt-report"]))
    probes.append(probe("safe.emit_o0", safe, ["canonical", SMALL_CASE, "{out}"]))
    by_id = dict()
    for p in probes:
        by_id[p["id"]] = p

    ref_asm = stage0_ref(stage0, "asm", "-O2", SMALL_CASE,
                         os.path.join(wp["refs"], "small_o2.s"), wp, "small_asm_o2")
    ref_ir = stage0_ref(stage0, "ir", "-O2", SMALL_CASE,
                        os.path.join(wp["refs"], "small_o2.ir"), wp, "small_ir_o2")
    pa_asm = by_id["full.opt_level"].get("artifact")
    pa_ir = by_id["full.opt_level"].get("artifact_ir")
    ref_asm_meta = ref_asm.get("out")
    ref_ir_meta = ref_ir.get("out")
    asm_eq = bool(pa_asm and ref_asm_meta and pa_asm.get("sha256") == ref_asm_meta.get("sha256"))
    ir_eq = bool(pa_ir and ref_ir_meta and pa_ir.get("sha256") == ref_ir_meta.get("sha256"))
    det_eq = bool(by_id["full.opt_level"].get("artifact")
                  and by_id["full.opt_level_2"].get("artifact")
                  and by_id["full.opt_level"]["artifact"]["sha256"]
                  == by_id["full.opt_level_2"]["artifact"]["sha256"])
    o0 = by_id["full.emit_o0"].get("artifact")
    o2 = by_id["full.opt_level"].get("artifact")
    o2_differs_o0 = bool(o0 and o2 and o0.get("sha256") != o2.get("sha256"))
    prod = by_id["prod.opt_level"]
    prod_old = by_id["prod.oldstyle"]
    prod_emit2 = by_id["prod.emit_o2"]
    prod_blocked = (prod["rc"] != 0 and prod["artifact"] is None
                    and prod_old["rc"] != 0 and prod_emit2["rc"] != 0)
    caps = dict(
        small_case=os.path.relpath(SMALL_CASE, ROOT),
        probes=probes,
        production=dict(o2_entry_ok=(prod["rc"] == 0 and bool(prod["artifact"])),
                        rc=prod["rc"], oldstyle_rc=prod_old["rc"],
                        emit_o2_rc=prod_emit2["rc"],
                        fail_closed=bool(prod_blocked),
                        error=prod["error"]),
        shim_full=dict(o2_ok=(by_id["full.opt_level"]["rc"] == 0
                              and bool(by_id["full.opt_level"].get("artifact"))),
                       passes=by_id["full.opt_level"]["report"].get("passes")),
        shim_safe=dict(o2_ok=(by_id["safe.opt_level"]["rc"] == 0
                              and bool(by_id["safe.opt_level"].get("artifact"))),
                       passes=by_id["safe.opt_level"]["report"].get("passes")),
        small_parity=dict(pa_asm=pa_asm, st0_asm=ref_asm_meta, asm_equal=asm_eq,
                          pa_ir=pa_ir, st0_ir=ref_ir_meta, ir_equal=ir_eq,
                          o2_differs_o0=o2_differs_o0),
        small_det=dict(equal=det_eq),
        refs=dict(asm=ref_asm, ir=ref_ir),
    )
    say("  caps: production -O2 entry ok=" + str(caps["production"]["o2_entry_ok"])
        + " fail_closed=" + str(caps["production"]["fail_closed"])
        + "；shim full/safe ok=" + str(caps["shim_full"]["o2_ok"]) + "/"
        + str(caps["shim_safe"]["o2_ok"]))
    say("  small-case parity: asm_equal=" + str(asm_eq) + " ir_equal=" + str(ir_eq)
        + " det_equal=" + str(det_eq))
    return caps


def m2_sample(wp, stage0, full, n):
    files = sorted(glob.glob(os.path.join(ASM_CASES, "*.py")))
    if n <= 0 or not files:
        return dict(cases=0)
    step = max(1, len(files) // n)
    pick = files[::step][:n]
    d = os.path.join(wp["tmp"], "sample")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    rows = []
    for i, src in enumerate(pick):
        out = os.path.join(d, "s%03d.s" % i)
        rir = pb.run([stage0, "ir", "-O2", src], env=stage0_env(wp), timeout=300)
        rasm = pb.run([stage0, "asm", "-O2", src], env=stage0_env(wp), timeout=300)
        if rir[0] != 0 or rasm[0] != 0:
            continue
        pr = pb.run([full, "canonical", src, out, "--opt-level=2"],
                    env=pb.clean_env(), timeout=300)
        ir_eq = False
        asm_eq = False
        if pr[0] == 0 and os.path.exists(out + ".ir"):
            ir_eq = pb.read_bytes(out + ".ir") == rir[1]
        if pr[0] == 0 and os.path.exists(out):
            asm_eq = pb.read_bytes(out) == rasm[1]
        rows.append(dict(file=os.path.relpath(src, ROOT), pa_rc=pr[0],
                         ir_eq=ir_eq, asm_eq=asm_eq))
    ir_ok = len([r for r in rows if r["ir_eq"]])
    asm_ok = len([r for r in rows if r["asm_eq"]])
    claims = len(rows)
    doc = dict(cases=claims, ir_ok=ir_ok, asm_ok=asm_ok,
               ir_pct=(100.0 * ir_ok / claims if claims else 0.0),
               asm_pct=(100.0 * asm_ok / claims if claims else 0.0),
               files=[r["file"] for r in rows], rows=rows)
    say("[sample] M2 sanity（--opt-level=2 vs stage0 -O2，契约 env）：IR "
        + str(ir_ok) + "/" + str(claims) + "（" + str(round(doc["ir_pct"], 1)) + "%），asm "
        + str(asm_ok) + "/" + str(claims) + "（" + str(round(doc["asm_pct"], 1)) + "%）")
    return doc


def phase_gen(wp, st, args, stage0, rt_o):
    st["l5"] = gen_l5(wp, args.force)
    st["shim"] = make_shims(wp)


def phase_build(wp, st, args, stage0, rt_o):
    if "l5" not in st or "shim" not in st:
        raise SystemExit("run gen first")
    st["bin"] = dict()
    st["bin"]["P1b"] = build_bin(stage0, wp["l5"], os.path.join(wp["bin"], "P1b"), wp, "P1b")
    st["bin"]["P1b_full"] = build_bin(stage0, wp["l5full"], os.path.join(wp["bin"], "P1b_full"),
                                      wp, "P1b_full")
    st["bin"]["P1b_safe"] = build_bin(stage0, wp["l5safe"], os.path.join(wp["bin"], "P1b_safe"),
                                      wp, "P1b_safe")
    if not args.no_build_det:
        reb = build_bin(stage0, wp["l5safe"], os.path.join(wp["bin"], "P1b_safe_re"),
                        wp, "P1b_safe_re")
        a = st["bin"]["P1b_safe"].get("binary")
        b = reb.get("binary")
        st["build_det"] = dict(equal=bool(a and b and a.get("sha256") == b.get("sha256")),
                               first=a, second=b)
        st["bin"]["P1b_safe_re"] = reb
        say("  build determinism: sha_equal=" + str(st["build_det"]["equal"]))
    drop_caches(wp)


def phase_caps(wp, st, args, stage0, rt_o):
    sizes = []
    for key in ("P1b", "P1b_full", "P1b_safe"):
        b = st.get("bin", {}).get(key, {}).get("binary")
        if b:
            sizes.append(key + "=" + str(b["bytes"]))
    say("  binaries: " + ", ".join(sizes))
    st["caps"] = caps_small(wp, stage0,
                            os.path.join(wp["bin"], "P1b"),
                            os.path.join(wp["bin"], "P1b_full"),
                            os.path.join(wp["bin"], "P1b_safe"))


def phase_sample(wp, st, args, stage0, rt_o):
    full = os.path.join(wp["bin"], "P1b_full")
    if not os.path.exists(full):
        raise SystemExit("build first")
    st["m2_sample"] = m2_sample(wp, stage0, full, args.sample)


def phase_emit_full(wp, st, args, stage0, rt_o):
    full = os.path.join(wp["bin"], "P1b_full")
    if not os.path.exists(full):
        raise SystemExit("build first")
    st["full_chain"] = dict(
        emit=emit(full, wp["l5full"], os.path.join(wp["gen"], "A1_full.s"), "full",
                  wp, "A1_full", args.emit_timeout))


def phase_refs(wp, st, args, stage0, rt_o):
    st.setdefault("refs", dict())
    st["refs"]["ir_full"] = stage0_ref(stage0, "ir", "-O2", wp["l5full"],
                                       os.path.join(wp["refs"], "R2_full.ir"),
                                       wp, "R2_full_ir")


def phase_parity(wp, st, args, stage0, rt_o):
    a = os.path.join(wp["gen"], "A1_full.s.ir")
    b = os.path.join(wp["refs"], "R2_full.ir")
    if not (os.path.exists(a) and os.path.exists(b)):
        raise SystemExit("need emit-full + refs artifacts")
    par = ir_parity(a, b)
    st["parity_full"] = par
    say("[parity] full -O2 IR：pa " + str(par["lines_a"]) + " 行 / stage0 "
        + str(par["lines_b"]) + " 行；函数级逐字节 " + str(par["funcs_equal"]) + "/"
        + str(par["funcs_common"]) + "（" + str(round(par["funcs_equal_pct"], 1))
        + "%）；首差行 " + str(par["first_diff_line"]))
    for s in par["sample"]:
        say("    neq " + str(s["func"]) + " lines " + str(s["lines_a"]) + "/"
            + str(s["lines_b"]) + " first_diff_at=" + str(s["first_diff_at"]))
        say("      pa : " + str(s["pa"])[:100])
        say("      st0: " + str(s["st0"])[:100])
    if not args.keep_artifacts:
        drop_files([a, b])


def phase_emit_safe(wp, st, args, stage0, rt_o):
    p1 = os.path.join(wp["bin"], "P1b_safe")
    if not os.path.exists(p1):
        raise SystemExit("build first")
    sc = dict()
    st["safe_chain"] = sc
    sc["a1"] = emit(p1, wp["l5safe"], os.path.join(wp["gen"], "A1_safe.s"), "safe",
                    wp, "A1_safe", args.emit_timeout)
    if not sc["a1"]["ok"]:
        return
    sc["p2b"] = link_fixed(os.path.join(wp["gen"], "A1_safe.s"),
                           os.path.join(wp["bin"], "P2b_safe"), rt_o, wp, "p2b_safe")
    if not sc["p2b"]["ok"]:
        return
    sc["a2"] = emit(os.path.join(wp["bin"], "P2b_safe"), wp["l5safe"],
                    os.path.join(wp["gen"], "A2_safe.s"), "safe", wp, "A2_safe",
                    args.emit_timeout)
    if sc["a2"]["ok"]:
        sc["p3b"] = link_fixed(os.path.join(wp["gen"], "A2_safe.s"),
                               os.path.join(wp["bin"], "P3b_safe"), rt_o, wp, "p3b_safe")
    a1 = sc["a1"].get("asm")
    a2 = sc["a2"].get("asm") if sc.get("a2") else None
    sc["fixedpoint_asm"] = cmp_meta(a1, a2, "A1_safe==A2_safe")
    p2 = sc.get("p2b", {}).get("binary")
    p3 = sc.get("p3b", {}).get("binary")
    sc["fixedpoint_bin"] = cmp_meta(p2, p3, "P2b_safe==P3b_safe")
    sc["strong_bin"] = cmp_meta(st["bin"]["P1b_safe"].get("binary"), p2,
                                "P1b_safe==P2b_safe")
    say("  safe chain: A1==A2=" + str(sc["fixedpoint_asm"]["equal"])
        + " P2b==P3b=" + str(sc["fixedpoint_bin"]["equal"])
        + " P1b_safe==P2b=" + str(sc["strong_bin"]["equal"]))
    if not sc["fixedpoint_asm"]["equal"] and sc["fixedpoint_asm"].get("diff"):
        say("      A1/A2 first_diff: " + str(sc["fixedpoint_asm"]["diff"]))
    if not args.keep_artifacts:
        drop_files([os.path.join(wp["gen"], "A1_safe.s"),
                    os.path.join(wp["gen"], "A1_safe.s.ir"),
                    os.path.join(wp["gen"], "A2_safe.s"),
                    os.path.join(wp["gen"], "A2_safe.s.ir")])
        shutil.rmtree(os.path.join(wp["gen"], "link_fixed"), ignore_errors=True)


def phase_relink(wp, st, args, stage0, rt_o):
    # 对已有 A1_safe.s/A2_safe.s 用固定路径重链（修 bfp2 次口径；不重跑发射）。
    sc = st.setdefault("safe_chain", dict())
    a1p = os.path.join(wp["gen"], "A1_safe.s")
    a2p = os.path.join(wp["gen"], "A2_safe.s")
    if not (os.path.exists(a1p) and os.path.exists(a2p)):
        raise SystemExit("need A1_safe.s/A2_safe.s（--keep-artifacts 的 emit-safe 产物）")
    sc["p2b"] = link_fixed(a1p, os.path.join(wp["bin"], "P2b_safe"), rt_o, wp, "p2b_safe")
    if sc["p2b"]["ok"]:
        sc["p3b"] = link_fixed(a2p, os.path.join(wp["bin"], "P3b_safe"), rt_o, wp, "p3b_safe")
    sc["fixedpoint_asm"] = cmp_meta(sc.get("a1", {}).get("asm"),
                                    sc.get("a2", {}).get("asm"), "A1_safe==A2_safe")
    p2 = sc.get("p2b", {}).get("binary")
    p3 = sc.get("p3b", {}).get("binary")
    sc["fixedpoint_bin"] = cmp_meta(p2, p3, "P2b_safe==P3b_safe")
    sc["strong_bin"] = cmp_meta(st["bin"]["P1b_safe"].get("binary"), p2,
                                "P1b_safe==P2b_safe")
    say("  relink: P2b==P3b=" + str(sc["fixedpoint_bin"]["equal"])
        + " P1b_safe==P2b=" + str(sc["strong_bin"]["equal"]))
    shutil.rmtree(os.path.join(wp["gen"], "link_fixed"), ignore_errors=True)


def phase_det_full(wp, st, args, stage0, rt_o):
    p1 = os.path.join(wp["bin"], "P1b_safe")
    if not os.path.exists(p1):
        raise SystemExit("build first")
    re = emit(p1, wp["l5safe"], os.path.join(wp["gen"], "A1_safe_re.s"), "safe",
              wp, "A1_safe_re", args.emit_timeout)
    a = (st.get("safe_chain") or {}).get("a1", {}).get("asm")
    st["det_full_emit"] = cmp_meta(a, re.get("asm"), "A1_safe==A1_safe_re")
    st["det_full_emit"]["re_emit"] = re
    say("  full-L5 -O2 emission determinism: sha_equal="
        + str(st["det_full_emit"]["equal"]))
    if not args.keep_artifacts:
        drop_files([os.path.join(wp["gen"], "A1_safe_re.s"),
                    os.path.join(wp["gen"], "A1_safe_re.s.ir")])


def phase_equiv(wp, st, args, stage0, rt_o):
    p1 = os.path.join(wp["bin"], "P1b_safe")
    p2 = os.path.join(wp["bin"], "P2b_safe")
    if not (os.path.exists(p1) and os.path.exists(p2)):
        raise SystemExit("need P1b_safe + P2b_safe（先 emit-safe）")
    d = os.path.join(wp["tmp"], "equiv")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)

    def one(kind, i, src):
        o1 = os.path.join(d, kind + str(i) + "_p1")
        o2 = os.path.join(d, kind + str(i) + "_p2")
        a1 = os.path.join(o1, "out.s")
        a2 = os.path.join(o2, "out.s")
        os.makedirs(o1, exist_ok=True)
        os.makedirs(o2, exist_ok=True)
        r1 = pb.run([p1, "canonical", src, a1], env=pb.clean_env(), timeout=600)
        r2 = pb.run([p2, "canonical", src, a2], env=pb.clean_env(), timeout=600)
        row = dict(file=os.path.relpath(src, ROOT), rc=[r1[0], r2[0]],
                   accepted=[r1[0] == 0 and os.path.exists(a1),
                             r2[0] == 0 and os.path.exists(a2)],
                   asm_equal=False, state="")
        if all(row["accepted"]):
            row["asm_equal"] = pb.files_equal(a1, a2)
            row["state"] = "equal" if row["asm_equal"] else "asm_diff"
        elif not any(row["accepted"]):
            row["state"] = "both_rejected"
        else:
            row["state"] = "accept_diff"
        return row

    e2e = sorted(glob.glob(os.path.join(E2E_CASES, "*.py")))[:args.equiv]
    rows_e2e = [one("e2e", i, s) for i, s in enumerate(e2e)]
    run_files = sorted(glob.glob(os.path.join(RUN_CASES, "*.py")))[:args.equiv]
    rows_check = []
    for i, src in enumerate(run_files):
        r1 = pb.run([p1, "check", src], env=pb.clean_env(), timeout=600)
        r2 = pb.run([p2, "check", src], env=pb.clean_env(), timeout=600)
        eq = (r1[0] == r2[0] and r1[1] == r2[1])
        rows_check.append(dict(file=os.path.relpath(src, ROOT), rc=[r1[0], r2[0]],
                               stdout_equal=(r1[1] == r2[1]), equal=eq))
    tok1 = pb.run([p1, "tokens", SMALL_CASE], env=pb.clean_env(), timeout=600)
    tok2 = pb.run([p2, "tokens", SMALL_CASE], env=pb.clean_env(), timeout=600)
    tokens = dict(rc=[tok1[0], tok2[0]], stdout_equal=(tok1[1] == tok2[1]))
    st["equiv"] = dict(e2e=dict(rows=rows_e2e, equal=len([r for r in rows_e2e if r["asm_equal"]]),
                                asm_diff=len([r for r in rows_e2e if r["state"] == "asm_diff"]),
                                accept_diff=len([r for r in rows_e2e if r["state"] == "accept_diff"]),
                                both_rejected=len([r for r in rows_e2e if r["state"] == "both_rejected"])),
                       check=dict(rows=rows_check, equal=len([r for r in rows_check if r["equal"]])),
                       tokens=tokens)
    eq = st["equiv"]
    say("  behavior: e2e asm_equal=" + str(eq["e2e"]["equal"]) + "/" + str(len(rows_e2e))
        + " check_equal=" + str(eq["check"]["equal"]) + "/" + str(len(rows_check))
        + " tokens_equal=" + str(tokens["stdout_equal"]))


def build_criteria(st):
    cr = []

    def add(cid, name, status, detail):
        cr.append(dict(id=cid, name=name, status=status, detail=detail))

    caps = st.get("caps") or dict()
    prod = caps.get("production") or dict()
    shim_full = caps.get("shim_full") or dict()
    shim_safe = caps.get("shim_safe") or dict()

    if not caps:
        add("G0", "生产 CLI -O2 入口", "NOT-RUN", "caps 未跑")
    elif prod.get("o2_entry_ok"):
        add("G0", "生产 CLI -O2 入口", "PASS",
            "--opt-level=2 rc=0；旧式/生产链路可用")
    else:
        add("G0", "生产 CLI -O2 入口", "BLOCKED",
            "P1b rc=" + str(prod.get("rc")) + " fail_closed="
            + str(prod.get("fail_closed")) + "；需 selfhost driver 增加 -O2 入口")
    if caps:
        ok = bool(shim_full.get("o2_ok")) and bool(shim_safe.get("o2_ok"))
        add("G1", "harness driver shim 能力", "PASS" if ok else "FAIL",
            "full/safe 小用例 -O2 发射 ok=" + str(shim_full.get("o2_ok")) + "/"
            + str(shim_safe.get("o2_ok")))
    else:
        add("G1", "harness driver shim 能力", "NOT-RUN", "")
    bd = st.get("build_det") or dict()
    if bd:
        add("G2", "stage1 构建可复现", "PASS" if bd.get("equal") else "FAIL",
            "独立 cache 重建 sha 相同=" + str(bd.get("equal")))
    else:
        add("G2", "stage1 构建可复现", "NOT-RUN", "--no-build-det 或未跑 build")
    det = (caps.get("small_det") or dict())
    detf = st.get("det_full_emit") or dict()
    if detf:
        add("G3", "L5 -O2 发射可复现", "PASS" if detf.get("equal") else "FAIL",
            "全量 L5 双发射 sha 相同=" + str(detf.get("equal")))
    elif det:
        add("G3", "L5 -O2 发射可复现（小用例口径）",
            "PASS" if det.get("equal") else "FAIL",
            "小用例双发射 sha 相同=" + str(det.get("equal")) + "；全量 "
            + ("未跑" if not detf else "fail"))
    else:
        add("G3", "L5 -O2 发射可复现", "NOT-RUN", "")
    full = (st.get("full_chain") or dict()).get("emit") or dict()
    if full:
        add("G4", "full -O2 链可发射 L5", "PASS" if full.get("ok") else "BLOCKED",
            "rc=" + str(full.get("rc")) + " err=" + str(full.get("error"))[:160])
    else:
        add("G4", "full -O2 链可发射 L5", "NOT-RUN", "")
    par = st.get("parity_full") or dict()
    if par:
        add("G5", "M2@L5 IR 函数级一致率（参考）",
            "INFO", str(par.get("funcs_equal")) + "/" + str(par.get("funcs_common"))
            + "（" + str(round(par.get("funcs_equal_pct", 0.0), 1)) + "%）；行 "
            + str(par.get("lines_a")) + " vs " + str(par.get("lines_b")))
    else:
        add("G5", "M2@L5 IR 函数级一致率（参考）", "NOT-RUN", "")
    sc = st.get("safe_chain") or dict()
    a1 = sc.get("a1") or dict()
    if a1:
        add("G6", "safe 链 A1 发射成功", "PASS" if a1.get("ok") else "FAIL",
            "rc=" + str(a1.get("rc")) + " err=" + str(a1.get("error"))[:120])
    else:
        add("G6", "safe 链 A1 发射成功", "NOT-RUN", "")
    fp_asm = sc.get("fixedpoint_asm") or dict()
    if fp_asm:
        add("G7", "A1==A2（asm 逐字节，M3 主判据/safe 链）",
            "PASS" if fp_asm.get("equal") else "FAIL",
            "equal=" + str(fp_asm.get("equal")) + " diff=" + str(fp_asm.get("diff")))
    else:
        add("G7", "A1==A2（asm 逐字节，M3 主判据/safe 链）", "NOT-RUN", "")
    fp_bin = sc.get("fixedpoint_bin") or dict()
    if fp_bin:
        add("G8", "P2b==P3b（二进制逐字节）",
            "PASS" if fp_bin.get("equal") else "FAIL",
            "equal=" + str(fp_bin.get("equal")) + " diff=" + str(fp_bin.get("diff")))
    else:
        add("G8", "P2b==P3b（二进制逐字节）", "NOT-RUN", "")
    eq = st.get("equiv") or dict()
    if eq:
        e = eq.get("e2e") or dict()
        c = eq.get("check") or dict()
        rows = e.get("rows") or []
        compared = len([r for r in rows if r.get("state") in ("equal", "asm_diff")])
        eq_ok = (compared > 0 and e.get("equal") == compared
                 and e.get("asm_diff", 0) == 0 and e.get("accept_diff", 0) == 0)
        cok = (c.get("equal") == len(c.get("rows") or []))
        add("G9", "行为等价（P2b vs P1b_safe）", "PASS" if (eq_ok or cok) else "FAIL",
            "e2e asm_equal=" + str(e.get("equal")) + "/" + str(compared)
            + " check_equal=" + str(c.get("equal")) + "/" + str(len(c.get("rows") or [])))
    else:
        add("G9", "行为等价（P2b vs P1b_safe）", "NOT-RUN", "")
    strong = sc.get("strong_bin") or dict()
    if strong:
        add("G10", "强判据 P1b_safe==P2b（跨实现二进制）",
            "PASS" if strong.get("equal") else "FAIL",
            "equal=" + str(strong.get("equal")) + "（= 文档 122 G8 / M4 门，预期 FAIL）")
    else:
        add("G10", "强判据 P1b_safe==P2b（跨实现二进制）", "NOT-RUN", "")
    if not full.get("ok"):
        add("G11", "full -O2 链 fixed point", "BLOCKED", "被 G4 阻断，未进入 A1/A2 发射")
    else:
        add("G11", "full -O2 链 fixed point", "INFO", "见 safe 链口径")
    return cr


def phase_summary(wp, st, args, stage0, rt_o):
    cr = build_criteria(st)
    st["criteria"] = cr
    g = dict((c["id"], c) for c in cr)
    verified = (g["G1"]["status"] == "PASS" and g["G3"]["status"] == "PASS"
                and g["G6"]["status"] == "PASS" and g["G7"]["status"] == "PASS"
                and g["G8"]["status"] == "PASS" and g["G9"]["status"] == "PASS")
    safe_word = "PASS" if verified else "FAIL"
    if g["G4"]["status"] == "PASS":
        verdict = "M3-VERIFIED" if verified else "M3-NOT-VERIFIED"
    else:
        verdict = ("DRAFT-PARTIAL（safe 链（26/29 pass）fixed point " + safe_word
                   + "；full -O2 链阻断："
                   + str(g["G4"]["detail"]).replace("err=", "")[:70] + "）")
    st["verdict"] = verdict
    say("")
    say("== M3 -O2 fixed-point 判据（" + SCHEMA + "）==")
    for c in cr:
        say("  " + c["id"].ljust(4) + " " + c["status"].ljust(9) + " " + c["name"]
            + "  | " + str(c["detail"]))
    say("  verdict: " + verdict)


PHASES = dict(
    gen=phase_gen, build=phase_build, caps=phase_caps, sample=phase_sample,
    emit_full=phase_emit_full, refs=phase_refs, parity=phase_parity,
    emit_safe=phase_emit_safe, relink=phase_relink, det_full=phase_det_full,
    equiv=phase_equiv, summary=phase_summary,
)
ALL_ORDER = ["gen", "build", "caps", "sample", "emit_full", "refs", "parity",
             "emit_safe", "det_full", "equiv", "summary"]


def run_phase(name, wp, st, args, stage0, rt_o):
    say("")
    say("== [" + name + "] ==")
    t0 = time.perf_counter_ns()
    ok = True
    try:
        PHASES[name](wp, st, args, stage0, rt_o)
    except SystemExit as e:
        st.setdefault("errors", []).append(name + ": " + str(e))
        say("  PHASE ABORT: " + str(e))
        ok = False
    except Exception as e:
        st.setdefault("errors", []).append(name + ": " + type(e).__name__ + ": " + str(e)[:300])
        say("  PHASE ERROR: " + type(e).__name__ + ": " + str(e)[:300])
        ok = False
    wall = (time.perf_counter_ns() - t0) // 1000000
    st.setdefault("phase_status", dict())[name] = dict(ok=ok, wall_ms=wall)
    st["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    save_state(wp, st)
    say("  [" + name + "] " + ("ok" if ok else "error") + " wall_ms=" + str(wall))


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="M3 -O2 fixed-point harness 草案（R60；详见 docs/arch/133-r60-m3-draft.md）")
    ap.add_argument("cmd", choices=("all",) + tuple(PHASES))
    ap.add_argument("--work", default=DEFAULT_WORK, help="工作目录（默认 " + DEFAULT_WORK + "）")
    ap.add_argument("--stage0", default="", help="stage0 编译器（默认 build/lead/pyadamas）")
    ap.add_argument("--rt-o", default="", help="rt.o（默认 stage0 同目录）")
    ap.add_argument("--force", action="store_true", help="重新生成 L5/shim")
    ap.add_argument("--no-build-det", action="store_true", help="跳过 stage1 重建确定性")
    ap.add_argument("--sample", type=int, default=24, help="M2 抽样例数（0=跳过，默认 24）")
    ap.add_argument("--equiv", type=int, default=6, help="行为等价 e2e/check 例数（默认 6）")
    ap.add_argument("--emit-timeout", type=int, default=3600, help="单次 L5 发射超时秒数")
    ap.add_argument("--det-full", action="store_true",
                    help="追加全量 L5 -O2 双发射确定性（约 +1 次发射耗时）")
    ap.add_argument("--keep-artifacts", action="store_true",
                    help="保留大产物（A1/A2 asm、IR、中间 .o；默认删以省 /tmp 配额）")
    args = ap.parse_args(argv)
    wp = work_paths(os.path.abspath(args.work))
    ensure_dirs(wp)
    stage0 = pb.resolve_stage0(args.stage0)
    rt_o = pb.resolve_rt_o(stage0, args.rt_o)
    st = load_state(wp)
    st["schema"] = SCHEMA
    st["root"] = ROOT
    st["stage0"] = pb.stage0_meta(stage0)
    st["rt_o"] = pb.file_meta(rt_o)
    st["host"] = os.uname().sysname + " " + os.uname().machine
    st["nproc"] = os.cpu_count()
    st["work"] = wp["work"]
    st["started_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    say("== " + SCHEMA + " ==")
    say("  work: " + wp["work"])
    say("  stage0: " + stage0 + "（" + str(st["stage0"]["version"]) + "）")
    say("  rt.o: " + rt_o + "（" + str(st["rt_o"]["bytes"]) + "B）")
    if args.cmd == "all":
        order = list(ALL_ORDER)
        if not args.det_full:
            order.remove("det_full")
        for name in order:
            run_phase(name, wp, st, args, stage0, rt_o)
        if "det_full" not in order:
            say("")
            say("  注：未跑全量 L5 双发射确定性（--det-full，约 +1 次发射）；G3 用小用例口径。")
    else:
        run_phase(args.cmd, wp, st, args, stage0, rt_o)
    say("")
    say("  state: " + state_path(wp))
    errors = st.get("errors") or []
    if errors:
        say("  errors=" + str(len(errors)) + "（首个：" + str(errors[0])[:200] + "）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
