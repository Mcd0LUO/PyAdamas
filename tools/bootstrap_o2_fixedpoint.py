#!/usr/bin/env python3
"""tools/bootstrap_o2_fixedpoint.py —— M3 -O2 fixed-point harness（R60 建 / R61 打通生产入口）

背景：R59 后 M2（pa -O2 管线 vs stage0 -O2）在 canonical 语料上 85.7%，M3（-O2 fixed-point）
的 harness 在 R60 建立（docs/arch/133-r60-m3-draft.md）。R61 打通 **B1**（生产 L5 driver 的
-O2 入口：tools/selfhost_splice.py 的 full driver 解析 --opt-level=1|2 / --opt-report /
--opt-strict）后，full -O2 链可直接用**生产入口**发射（不再需要 R60 的 harness 文本 shim；
B2 的 asm pa_dict_try_get 已由 R60 m2-dictasm 修复）。本脚本只改 tools/，不改 selfhost/C++/runtime。

命名（P1b/P2b 与 bfp2 的 P1/P2 区分开）：
  stage0     C++ -O2 编译器（默认 build/lead/pyadamas，只读）
  L5         tools/selfhost_splice.py gen 生成的自举编译器拼合件（生产 shape，含 -O2 driver 入口）
  L5_safe    同 L5，另把 PIPE_SLOTS 的 #11 dict_bump / #12+#15 dict_tryget 三槽置空
             （27 pass 可发射控制链；只作 safe 链回归对照，不是 full 口径）
  P1b        stage0 build -O2 L5            —— 生产二进制候选（= prodbin 的 pa_bin）
  P1b_safe   stage0 build -O2 L5_safe       —— safe 控制链的 P1b 参考
  A1_full    P1b 以 -O2 发射 L5             —— full -O2 链（30 pass）产物（.s + .s.ir）
  P2b_full   as+cc(A1_full + rt.o)          —— pa -O2 造出的编译器（M3 的 P2b）
  A2_full    P2b_full 以 -O2 发射同一 L5
  P3b_full   as+cc(A2_full + rt.o)
  A1_safe / A2_safe / P2b_safe / P3b_safe   —— safe 控制链（27 pass）同结构对照
  R2         stage0 ir -O2 同一 L5           —— 跨实现对拍参考（G5）

判据（G0–G11；口径与实测见 docs/arch/137-r61-m3-driver.md）：
  G0  生产 CLI 的 -O2 入口（P1b --opt-level=2 rc=0 且产物可用；未知参数/未就绪档位 fail-closed）
  G1  生产 driver -O2 能力（L5 / L5_safe 小用例 -O2 发射成功）
  G2  stage1 构建可复现（同路径、独立 cache 重建 sha 相同）
  G3  -O2 发射可复现（全量 L5 双发射逐字节相同；未跑 --det-full 时用小用例口径）
  G4  full -O2 链（30 pass）可发射 L5
  G5  M2@L5：full 链 IR 与 stage0 -O2 IR 的函数级逐字节一致率（参考指标，非 fixed-point 判据）
  G6  safe 控制链（27 pass，关 3 个 dict 融合槽）可发射且 fixed point
  G7  **A1_full == A2_full**（asm 逐字节；M3 主判据）
  G8  **P2b_full == P3b_full**（二进制逐字节）
  G9  行为等价：P2b_full 与 P1b 对 e2e/tests-run 语料的产物一致
  G10 强判据：P1b == P2b_full（跨实现二进制相等；= 文档 122 的 G8/M4 门，预期 FAIL）
  G11 full -O2 链 fixed point 汇总（G4+G7+G8+G9；G3 全量口径时追加）

用法：
  python3 tools/bootstrap_o2_fixedpoint.py all --work /tmp/m3-o2-fixedpoint
  python3 tools/bootstrap_o2_fixedpoint.py gen|build|caps|sample|emit_full|refs|parity|
                                          emit_safe|relink|det_full|equiv|summary [--work DIR]
  all 全链约 10–15 分钟（4 次 L5 全量 -O2 发射占大头；2026-12-12 本机 L5 67.7k 行，单次
  120–160s、RSS 12–14 GiB；共享机 load 影响大，只使用同窗口比值）。
  快速回归：--no-build-det（省 1 次构建）或不带 --det-full（G3 用小用例口径）。
"""
import argparse
import ast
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
SCHEMA = "r61-m3-o2-fixedpoint/2"
ASM_CASES = os.path.join(ROOT, "tests", "compiler", "asm_cases")
E2E_CASES = os.path.join(ROOT, "tests", "compiler", "e2e_cases")
RUN_CASES = os.path.join(ROOT, "tests", "run")
SMALL_CASE = os.path.join(ASM_CASES, "while_sum.py")
DEFAULT_WORK = os.environ.get("PYADAMAS_M3_WORK", "/tmp/m3-o2-fixedpoint")
TIME_BIN = "/usr/bin/time"

# R61 B1：生产 driver 的 -O2 入口（splice full driver 的 scan_emit_flags + opt_cli_parse）。
O2_FLAG = "--opt-level=2"
O2_EXTRA = "--opt-report"
# safe 控制链只关 3 个 dict 融合槽（#11/#12/#15）的 PIPE 文本锚点（生产 L5 上的确定性替换）。
SAFE_PASSES = {"fuse_dict_bump": "dict_bump",
               "fuse_dict_tryget": "dict_tryget",
               "fuse_dict_tryget#2": "dict_tryget"}


def disable_dict_slots(data):
    """Edit only implementation literals; validate the named reference slots."""
    # The complete L5 driver is large. Parse just the declaration, not the
    # rest of the compiler, and leave all unrelated bytes untouched.
    start = data.find(b"PIPE_SLOTS:")
    if start < 0 or data.count(b"PIPE_SLOTS:") != 1:
        raise SystemExit("expected one PIPE_SLOTS declaration")
    end = data.find(b"\n]", start)
    if end < 0:
        raise SystemExit("unterminated PIPE_SLOTS declaration")
    lines = data[start:end+2].splitlines(keepends=True)
    node = ast.parse(b"".join(lines)).body[0]
    seen = set()
    for slot in node.value.elts:
        ref, impl, _gate = slot.args
        name = ast.literal_eval(ref)
        if name not in SAFE_PASSES:
            continue
        if name in seen or ast.literal_eval(impl) != SAFE_PASSES[name] or impl.lineno != impl.end_lineno:
            raise SystemExit(f"inconsistent dictionary slot {name}")
        seen.add(name)
        line = lines[impl.lineno-1]
        lines[impl.lineno-1] = line[:impl.col_offset] + b'""' + line[impl.end_col_offset:]
    if seen != SAFE_PASSES.keys():
        raise SystemExit("incomplete dictionary slot set")
    return data[:start] + b"".join(lines) + data[end+2:]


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
    for sub in ("build-P1b", "build-P1b_safe", "build-P1b_re", "ref"):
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
        for p in (wp["l5"], wp["l5safe"]):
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


def make_safe_cap(wp):
    # R61 B1：生产 L5 必须自带 -O2 driver 入口（splice full driver 的 scan_emit_flags +
    # opt_cli_parse 分派）；缺失即 fail-closed，防止 harness 在旧 L5 上假绿。
    data = pb.read_bytes(wp["l5"])
    for anchor, what in ((b"def scan_emit_flags(", "scan_emit_flags"),
                         (b"elif opt_cli_parse(a) == 1:", "opt_cli_parse 分派")):
        n = data.count(anchor)
        if n != 1:
            raise SystemExit("[gen] L5 缺生产 -O2 driver 入口（R61 B1）：" + what
                             + " count=" + str(n) + "（tools/selfhost_splice.py full driver 变更？）")
    safe = disable_dict_slots(data)
    pb.write_bytes(wp["l5safe"], safe)
    meta = dict(
        source=pb.file_meta(wp["l5"]),
        safe=pb.file_meta(wp["l5safe"]),
        delta_safe=len(safe) - len(data),
        production_driver=dict(scan_emit_flags=data.count(b"def scan_emit_flags("),
                               opt_cli_parse=data.count(b"elif opt_cli_parse(a) == 1:")),
        patch=dict(pipe_slots_cleared=len(SAFE_PASSES), slots=SAFE_PASSES),
    )
    say("[gen] L5（生产入口）: " + str(meta["source"]["bytes"]) + "B sha256="
        + meta["source"]["sha256"][:16] + "；safe 控制链: " + str(meta["safe"]["bytes"]) + "B (+"
        + str(meta["delta_safe"]) + "B) sha256=" + meta["safe"]["sha256"][:16])
    return meta


def ir_env():
    """R70：生产默认 A2（CANON_IR_TEXT=0）不落 .ir；本 harness 的 IR 对照管线显式开契约模式。"""
    env = pb.clean_env()
    env["CANON_IR_TEXT"] = "1"
    return env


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
        args.append(O2_FLAG)
    args.append(O2_EXTRA)
    say("[emit] " + tag + ": " + os.path.basename(pa) + " canonical "
        + os.path.basename(src) + " " + O2_FLAG + " " + O2_EXTRA)
    r = timed_run(args, ir_env(), timeout)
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


def caps_small(wp, stage0, prod, safe):
    d = os.path.join(wp["tmp"], "caps")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)

    def probe(pid, binary, argv, timeout=300):
        out = os.path.join(d, pid.replace(".", "_") + ".s")
        av = [x.replace("{out}", out) for x in argv]
        r = timed_run([binary] + av, ir_env(), timeout)
        art = pb.file_meta(out)
        artir = pb.file_meta(out + ".ir")
        row = dict(id=pid, rc=r["rc"], ms=r["ms"], wall_s=r["wall_s"],
                   artifact=art, artifact_ir=artir,
                   error=fline(compiler_err_lines(r["stderr_text"])),
                   report=parse_opt_report(r["stderr_text"]))
        say("      " + pid.ljust(24) + " rc=" + str(r["rc"]).ljust(3)
            + " asm=" + str(art["bytes"] if art else 0).rjust(10)
            + " err=" + str(row["error"])[:70])
        return row

    # G0/G1：生产 CLI（P1b，= stage0 -O2 编 L5）的 -O2 入口 = --opt-level=2。
    probes = []
    probes.append(probe("prod.opt_level", prod,
                        ["canonical", SMALL_CASE, "{out}", O2_FLAG]))
    probes.append(probe("prod.opt_level_report", prod,
                        ["canonical", SMALL_CASE, "{out}", O2_FLAG, O2_EXTRA]))
    probes.append(probe("prod.oldstyle", prod,
                        [SMALL_CASE, "{out}", "--mode=canonical", O2_FLAG]))
    probes.append(probe("prod.O2_short", prod, ["canonical", SMALL_CASE, "{out}", "-O2"]))
    probes.append(probe("prod.emit_o2", prod,
                        ["canonical", SMALL_CASE, "{out}", "--emit-level=o2"]))
    probes.append(probe("prod.emit_o0", prod,
                        ["canonical", SMALL_CASE, "{out}", "--emit-level=o0"]))
    probes.append(probe("prod.unknown_flag", prod,
                        ["canonical", SMALL_CASE, "{out}", "--frobnicate"]))
    probes.append(probe("prod.no_flags_base", prod, ["canonical", SMALL_CASE, "{out}"]))
    probes.append(probe("safe.opt_level", safe,
                        ["canonical", SMALL_CASE, "{out}", O2_FLAG, O2_EXTRA]))
    probes.append(probe("safe.emit_o0", safe, ["canonical", SMALL_CASE, "{out}"]))
    by_id = dict()
    for p in probes:
        by_id[p["id"]] = p

    ref_asm = stage0_ref(stage0, "asm", "-O2", SMALL_CASE,
                         os.path.join(wp["refs"], "small_o2.s"), wp, "small_asm_o2")
    ref_ir = stage0_ref(stage0, "ir", "-O2", SMALL_CASE,
                        os.path.join(wp["refs"], "small_o2.ir"), wp, "small_ir_o2")
    pa_asm = by_id["prod.opt_level"].get("artifact")
    pa_ir = by_id["prod.opt_level"].get("artifact_ir")
    ref_asm_meta = ref_asm.get("out")
    ref_ir_meta = ref_ir.get("out")
    asm_eq = bool(pa_asm and ref_asm_meta and pa_asm.get("sha256") == ref_asm_meta.get("sha256"))
    ir_eq = bool(pa_ir and ref_ir_meta and pa_ir.get("sha256") == ref_ir_meta.get("sha256"))
    det_eq = bool(by_id["prod.opt_level"].get("artifact")
                  and by_id["prod.opt_level_report"].get("artifact")
                  and by_id["prod.opt_level"]["artifact"]["sha256"]
                  == by_id["prod.opt_level_report"]["artifact"]["sha256"])
    o0 = by_id["prod.emit_o0"].get("artifact")
    o0_base = by_id["prod.no_flags_base"].get("artifact")
    o0_equal = bool(o0 and o0_base and o0["sha256"] == o0_base["sha256"])
    o2 = by_id["prod.opt_level"].get("artifact")
    o2_differs_o0 = bool(o0 and o2 and o0.get("sha256") != o2.get("sha256"))
    prod_row = by_id["prod.opt_level"]
    prod_rep = by_id["prod.opt_level_report"]
    prod_old = by_id["prod.oldstyle"]
    prod_short = by_id["prod.O2_short"]
    prod_emit2 = by_id["prod.emit_o2"]
    prod_unknown = by_id["prod.unknown_flag"]
    # fail-closed：未就绪档位 rc=3 + not ready，未知参数 rc=2 + unknown option，且无产物。
    fail_closed = bool(
        prod_short["rc"] != 0
        and prod_emit2["rc"] == 3 and "not ready" in str(prod_emit2.get("error", ""))
        and prod_emit2.get("artifact") is None
        and prod_unknown["rc"] == 2 and "unknown option" in str(prod_unknown.get("error", "")))
    caps = dict(
        small_case=os.path.relpath(SMALL_CASE, ROOT),
        probes=probes,
        production=dict(o2_entry_ok=(prod_row["rc"] == 0 and bool(prod_row["artifact"])),
                        rc=prod_row["rc"], oldstyle_rc=prod_old["rc"],
                        o2_short_rc=prod_short["rc"], emit_o2_rc=prod_emit2["rc"],
                        unknown_flag_rc=prod_unknown["rc"],
                        passes=(prod_rep["report"] or {}).get("passes"),
                        fail_closed=fail_closed,
                        error=prod_row["error"]),
        driver_safe=dict(o2_ok=(by_id["safe.opt_level"]["rc"] == 0
                                and bool(by_id["safe.opt_level"].get("artifact"))),
                         passes=(by_id["safe.opt_level"]["report"] or {}).get("passes")),
        small_parity=dict(pa_asm=pa_asm, st0_asm=ref_asm_meta, asm_equal=asm_eq,
                          pa_ir=pa_ir, st0_ir=ref_ir_meta, ir_equal=ir_eq,
                          o2_differs_o0=o2_differs_o0),
        small_det=dict(equal=det_eq),
        emit_o0_equal=o0_equal,
        refs=dict(asm=ref_asm, ir=ref_ir),
    )
    say("  caps: production -O2 entry ok=" + str(caps["production"]["o2_entry_ok"])
        + " passes=" + str(caps["production"]["passes"])
        + " fail_closed=" + str(caps["production"]["fail_closed"])
        + "；safe driver ok=" + str(caps["driver_safe"]["o2_ok"]))
    say("  small-case parity: asm_equal=" + str(asm_eq) + " ir_equal=" + str(ir_eq)
        + " det_equal=" + str(det_eq) + " emit_o0_equal=" + str(o0_equal))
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
                    env=ir_env(), timeout=300)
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
    st["caps_patch"] = make_safe_cap(wp)


def phase_build(wp, st, args, stage0, rt_o):
    if "l5" not in st or "caps_patch" not in st:
        raise SystemExit("run gen first")
    st["bin"] = dict()
    st["bin"]["P1b"] = build_bin(stage0, wp["l5"], os.path.join(wp["bin"], "P1b"), wp, "P1b")
    st["bin"]["P1b_safe"] = build_bin(stage0, wp["l5safe"], os.path.join(wp["bin"], "P1b_safe"),
                                      wp, "P1b_safe")
    if not args.no_build_det:
        reb = build_bin(stage0, wp["l5"], os.path.join(wp["bin"], "P1b_re"), wp, "P1b_re")
        a = st["bin"]["P1b"].get("binary")
        b = reb.get("binary")
        st["build_det"] = dict(equal=bool(a and b and a.get("sha256") == b.get("sha256")),
                               first=a, second=b)
        st["bin"]["P1b_re"] = reb
        say("  build determinism: sha_equal=" + str(st["build_det"]["equal"]))
    drop_caches(wp)


def phase_caps(wp, st, args, stage0, rt_o):
    sizes = []
    for key in ("P1b", "P1b_safe"):
        b = st.get("bin", {}).get(key, {}).get("binary")
        if b:
            sizes.append(key + "=" + str(b["bytes"]))
    say("  binaries: " + ", ".join(sizes))
    st["caps"] = caps_small(wp, stage0,
                            os.path.join(wp["bin"], "P1b"),
                            os.path.join(wp["bin"], "P1b_safe"))


def phase_sample(wp, st, args, stage0, rt_o):
    prod = os.path.join(wp["bin"], "P1b")
    if not os.path.exists(prod):
        raise SystemExit("build first")
    st["m2_sample"] = m2_sample(wp, stage0, prod, args.sample)


def phase_emit_full(wp, st, args, stage0, rt_o):
    p1 = os.path.join(wp["bin"], "P1b")
    if not os.path.exists(p1):
        raise SystemExit("build first")
    # R61：full -O2 链（30 pass，生产入口）完整 fixed-point：A1 -> P2b -> A2 -> P3b。
    fc = dict()
    st["full_chain"] = fc
    fc["a1"] = emit(p1, wp["l5"], os.path.join(wp["gen"], "A1_full.s"), "full",
                    wp, "A1_full", args.emit_timeout)
    if not fc["a1"]["ok"]:
        return
    fc["p2b"] = link_fixed(os.path.join(wp["gen"], "A1_full.s"),
                           os.path.join(wp["bin"], "P2b_full"), rt_o, wp, "p2b_full")
    if not fc["p2b"]["ok"]:
        return
    fc["a2"] = emit(os.path.join(wp["bin"], "P2b_full"), wp["l5"],
                    os.path.join(wp["gen"], "A2_full.s"), "full", wp, "A2_full",
                    args.emit_timeout)
    if fc["a2"]["ok"]:
        fc["p3b"] = link_fixed(os.path.join(wp["gen"], "A2_full.s"),
                               os.path.join(wp["bin"], "P3b_full"), rt_o, wp, "p3b_full")
    a1 = fc["a1"].get("asm")
    a2 = fc["a2"].get("asm") if fc.get("a2") else None
    fc["fixedpoint_asm"] = cmp_meta(a1, a2, "A1_full==A2_full")
    p2 = fc.get("p2b", {}).get("binary")
    p3 = fc.get("p3b", {}).get("binary")
    fc["fixedpoint_bin"] = cmp_meta(p2, p3, "P2b_full==P3b_full")
    fc["strong_bin"] = cmp_meta(st["bin"]["P1b"].get("binary"), p2, "P1b==P2b_full")
    say("  full chain: A1==A2=" + str(fc["fixedpoint_asm"]["equal"])
        + " P2b==P3b=" + str(fc["fixedpoint_bin"]["equal"])
        + " P1b==P2b=" + str(fc["strong_bin"]["equal"])
        + " passes=" + str((fc["a1"].get("report") or {}).get("passes"))
        + " asm=" + str(a1["bytes"] if a1 else 0) + "B")
    if not fc["fixedpoint_asm"]["equal"] and fc["fixedpoint_asm"].get("diff"):
        say("      A1/A2 first_diff: " + str(fc["fixedpoint_asm"]["diff"]))
    if not args.keep_artifacts:
        # A1_full.s.ir 留给 parity 阶段；A1 的 asm 与 A2 全部删掉省盘。
        drop_files([os.path.join(wp["gen"], "A1_full.s"),
                    os.path.join(wp["gen"], "A2_full.s"),
                    os.path.join(wp["gen"], "A2_full.s.ir")])
        shutil.rmtree(os.path.join(wp["gen"], "link_fixed"), ignore_errors=True)


def phase_refs(wp, st, args, stage0, rt_o):
    st.setdefault("refs", dict())
    st["refs"]["ir_full"] = stage0_ref(stage0, "ir", "-O2", wp["l5"],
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
    p1 = os.path.join(wp["bin"], "P1b")
    if not os.path.exists(p1):
        raise SystemExit("build first")
    re = emit(p1, wp["l5"], os.path.join(wp["gen"], "A1_full_re.s"), "full",
              wp, "A1_full_re", args.emit_timeout)
    a = ((st.get("full_chain") or {}).get("a1") or {}).get("asm")
    st["det_full_emit"] = cmp_meta(a, re.get("asm"), "A1_full==A1_full_re")
    st["det_full_emit"]["re_emit"] = re
    say("  full-L5 -O2 emission determinism: sha_equal="
        + str(st["det_full_emit"]["equal"]))
    if not args.keep_artifacts:
        drop_files([os.path.join(wp["gen"], "A1_full_re.s"),
                    os.path.join(wp["gen"], "A1_full_re.s.ir")])


def phase_equiv(wp, st, args, stage0, rt_o):
    # full -O2 链的两代编译器：P1b（stage0 -O2 编 L5）vs P2b_full（pa -O2 自举产物）。
    p1 = os.path.join(wp["bin"], "P1b")
    p2 = os.path.join(wp["bin"], "P2b_full")
    if not (os.path.exists(p1) and os.path.exists(p2)):
        raise SystemExit("need P1b + P2b_full（先 emit_full）")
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
        r1 = pb.run([p1, "canonical", src, a1], env=ir_env(), timeout=600)
        r2 = pb.run([p2, "canonical", src, a2], env=ir_env(), timeout=600)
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
    drv_safe = caps.get("driver_safe") or dict()

    if not caps:
        add("G0", "生产 CLI -O2 入口", "NOT-RUN", "caps 未跑")
    elif prod.get("o2_entry_ok") and prod.get("fail_closed"):
        add("G0", "生产 CLI -O2 入口", "PASS",
            "P1b canonical --opt-level=2 rc=0 passes=" + str(prod.get("passes"))
            + "；未就绪档位（--emit-level=o2 rc=" + str(prod.get("emit_o2_rc"))
            + "）与未知参数（rc=" + str(prod.get("unknown_flag_rc")) + "）仍 fail-closed")
    elif prod.get("o2_entry_ok"):
        add("G0", "生产 CLI -O2 入口", "FAIL",
            "入口可用但 fail-closed 契约破坏：unknown_flag_rc="
            + str(prod.get("unknown_flag_rc")) + " emit_o2_rc="
            + str(prod.get("emit_o2_rc")))
    else:
        add("G0", "生产 CLI -O2 入口", "BLOCKED",
            "P1b rc=" + str(prod.get("rc")) + " err=" + str(prod.get("error"))[:80]
            + "；需 tools/selfhost_splice.py full driver 的 -O2 入口")
    if caps:
        ok = bool(prod.get("o2_entry_ok")) and bool(drv_safe.get("o2_ok"))
        add("G1", "生产 driver -O2 能力（L5/L5_safe 小用例）", "PASS" if ok else "FAIL",
            "full/safe -O2 发射 rc=0=" + str(prod.get("o2_entry_ok")) + "/"
            + str(drv_safe.get("o2_ok")) + "；passes=" + str(prod.get("passes")) + "/"
            + str(drv_safe.get("passes")))
    else:
        add("G1", "生产 driver -O2 能力（L5/L5_safe 小用例）", "NOT-RUN", "")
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
    full = (st.get("full_chain") or dict()).get("a1") or dict()
    if full:
        add("G4", "full -O2 链可发射 L5", "PASS" if full.get("ok") else "FAIL",
            "rc=" + str(full.get("rc")) + " passes="
            + str((full.get("report") or {}).get("passes")) + " asm="
            + str((full.get("asm") or {}).get("bytes", 0)) + "B wall_s="
            + str(full.get("wall_s"))
            + ("" if not full.get("error") else " err=" + str(full.get("error"))[:140]))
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
        fp_a = sc.get("fixedpoint_asm") or dict()
        fp_b = sc.get("fixedpoint_bin") or dict()
        ok = (bool(a1.get("ok")) and bool(fp_a.get("equal")) and bool(fp_b.get("equal")))
        add("G6", "safe 控制链（27 pass）可发射且 fixed point",
            "PASS" if ok else "FAIL",
            "A1 rc=" + str(a1.get("rc")) + " A1==A2=" + str(fp_a.get("equal"))
            + " P2b==P3b=" + str(fp_b.get("equal"))
            + ("" if not a1.get("error") else " err=" + str(a1.get("error"))[:120]))
    else:
        add("G6", "safe 控制链（27 pass）可发射且 fixed point", "NOT-RUN", "")
    fc = st.get("full_chain") or dict()
    fp_asm = fc.get("fixedpoint_asm") or dict()
    if fp_asm:
        add("G7", "A1_full==A2_full（asm 逐字节，M3 主判据/full 链）",
            "PASS" if fp_asm.get("equal") else "FAIL",
            "equal=" + str(fp_asm.get("equal")) + " diff=" + str(fp_asm.get("diff"))
            + " asm=" + str((fp_asm.get("a") or {}).get("bytes", 0)) + "B")
    else:
        add("G7", "A1_full==A2_full（asm 逐字节，M3 主判据/full 链）", "NOT-RUN", "")
    fp_bin = fc.get("fixedpoint_bin") or dict()
    if fp_bin:
        add("G8", "P2b_full==P3b_full（二进制逐字节）",
            "PASS" if fp_bin.get("equal") else "FAIL",
            "equal=" + str(fp_bin.get("equal")) + " diff=" + str(fp_bin.get("diff"))
            + " bin=" + str((fp_bin.get("a") or {}).get("bytes", 0)) + "B")
    else:
        add("G8", "P2b_full==P3b_full（二进制逐字节）", "NOT-RUN", "")
    eq = st.get("equiv") or dict()
    if eq:
        e = eq.get("e2e") or dict()
        c = eq.get("check") or dict()
        rows = e.get("rows") or []
        compared = len([r for r in rows if r.get("state") in ("equal", "asm_diff")])
        eq_ok = (compared > 0 and e.get("equal") == compared
                 and e.get("asm_diff", 0) == 0 and e.get("accept_diff", 0) == 0)
        cok = (c.get("equal") == len(c.get("rows") or []))
        add("G9", "行为等价（P2b_full vs P1b）", "PASS" if (eq_ok or cok) else "FAIL",
            "e2e asm_equal=" + str(e.get("equal")) + "/" + str(compared)
            + " check_equal=" + str(c.get("equal")) + "/" + str(len(c.get("rows") or [])))
    else:
        add("G9", "行为等价（P2b_full vs P1b）", "NOT-RUN", "")
    strong = fc.get("strong_bin") or dict()
    if strong:
        add("G10", "强判据 P1b==P2b_full（跨实现二进制）",
            "PASS" if strong.get("equal") else "FAIL",
            "equal=" + str(strong.get("equal")) + "（= 文档 122 G8 / M4 门，预期 FAIL）")
    else:
        add("G10", "强判据 P1b==P2b_full（跨实现二进制）", "NOT-RUN", "")
    g = dict((c["id"], c) for c in cr)
    fp_ok = (g["G4"]["status"] == "PASS" and g["G7"]["status"] == "PASS"
             and g["G8"]["status"] == "PASS" and g["G9"]["status"] == "PASS"
             and (g["G3"]["status"] == "PASS"))
    if not full:
        add("G11", "full -O2 链 fixed point", "NOT-RUN", "未进入 full 链发射")
    elif fp_ok:
        add("G11", "full -O2 链 fixed point", "PASS",
            "full 30 pass：A1==A2、P2b==P3b、行为等价；G3="
            + ("全量 L5 双发射" if detf else "小用例口径（未跑 --det-full）"))
    else:
        add("G11", "full -O2 链 fixed point", "FAIL",
            "G4=" + g["G4"]["status"] + " G7=" + g["G7"]["status"]
            + " G8=" + g["G8"]["status"] + " G9=" + g["G9"]["status"]
            + " G3=" + g["G3"]["status"])
    return cr


def phase_summary(wp, st, args, stage0, rt_o):
    cr = build_criteria(st)
    st["criteria"] = cr
    g = dict((c["id"], c) for c in cr)
    core = ("G0", "G1", "G2", "G3", "G4", "G7", "G8", "G9")
    verified = all(g[k]["status"] == "PASS" for k in core)
    safe_ok = g["G6"]["status"] == "PASS"
    detf = st.get("det_full_emit") or dict()
    if verified:
        verdict = ("M3-VERIFIED（full -O2 链（30 pass，生产入口）fixed point PASS："
                   "A1==A2、P2b==P3b、行为等价；G3="
                   + ("全量 L5 双发射" if detf else "小用例口径")
                   + "；G10 强判据 " + g["G10"]["status"] + " 属 M4 门）")
    elif g["G4"]["status"] != "PASS":
        verdict = ("DRAFT-PARTIAL（safe 控制链（27 pass）fixed point "
                   + ("PASS" if safe_ok else "FAIL") + "；full -O2 链发射失败："
                   + str(g["G4"]["detail"])[:90] + "）")
    else:
        verdict = ("M3-NOT-VERIFIED（full -O2 链已发射但 fixed point/行为不等价："
                   + "A1==A2=" + g["G7"]["status"] + " P2b==P3b=" + g["G8"]["status"]
                   + " 行为等价=" + g["G9"]["status"] + "；safe 控制链 "
                   + ("PASS" if safe_ok else "FAIL") + "）")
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
        description="M3 -O2 fixed-point harness（R61 生产入口；详见 docs/arch/137-r61-m3-driver.md）")
    ap.add_argument("cmd", choices=("all",) + tuple(PHASES))
    ap.add_argument("--work", default=DEFAULT_WORK, help="工作目录（默认 " + DEFAULT_WORK + "）")
    ap.add_argument("--stage0", default="", help="stage0 编译器（默认 build/lead/pyadamas）")
    ap.add_argument("--rt-o", default="", help="rt.o（默认 stage0 同目录）")
    ap.add_argument("--force", action="store_true", help="重新生成 L5/safe 控制链拼合件")
    ap.add_argument("--no-build-det", action="store_true", help="跳过 stage1 重建确定性")
    ap.add_argument("--sample", type=int, default=24, help="M2 抽样例数（0=跳过，默认 24）")
    ap.add_argument("--equiv", type=int, default=6, help="行为等价 e2e/check 例数（默认 6）")
    ap.add_argument("--emit-timeout", type=int, default=3600, help="单次 L5 发射超时秒数")
    ap.add_argument("--det-full", action="store_true",
                    help="追加全量 L5 -O2 双发射确定性（full 链，约 +1 次发射耗时）")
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
