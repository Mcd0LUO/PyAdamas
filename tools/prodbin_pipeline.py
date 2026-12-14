#!/usr/bin/env python3
"""tools/prodbin_pipeline.py —— T-PROD 生产二进制管线 harness（R56 / 战役 M3 前哨）。

口径与结论见 docs/arch/122-selfhost-o2-bootstrap-draft.md。本脚本只做工程化量测：
不改 C++ / runtime / selfhost；只读使用 stage0（C++ 编译器），产物全部落在 --work 下。

命名（与 tools/bootstrap_fixedpoint2.sh 对齐）：
  stage0    = C++ 编译器（默认 build/lead/pyadamas；只读使用，不构建）
  L5        = tools/selfhost_splice.py gen 生成的整个自举编译器拼合件（含 driver main）
  pa_bin    = stage0 build -O2 L5     —— 生产二进制候选（hybrid bootstrap 的 stage1）
  pa_bin_o0 = stage0 build -O0 L5     —— 对照：隔离「C++ -O2 编译编译器自身」的收益
  P1        = pa_bin canonical L5 的发射产物（.s + .ir）
  stage2    = as+cc(P1 + rt.o)        —— 当前 pa 产物（-O0 代码）自举出的编译器
  P2        = stage2 canonical L5 的发射产物
  stage3    = as+cc(P2 + rt.o)

判据（--selfapply）：P1==P2（asm 逐字节）+ stage2==stage3（二进制逐字节）+ 行为等价；
这就是 tools/bootstrap_fixedpoint2.sh 的既有 fixed-point 判据。-O2 扩展只需把 pa 侧
「canonical（-O0 发射）」换成 pa 侧 -O2 发射，判据结构不变（见 docs/arch/122 §3）。

子命令：
  build      生成 L5、构建 pa_bin / pa_bin_o0、记录元数据（JSON）
  canonical  canonical 语料（tests/compiler/asm_cases，默认 417）对拍 stage0 -O0 ref
  selfapply  自举链 P1/P2/stage2/stage3 + fixed-point 判据 + 行为等价 + 生产缺口量测
  speed      编译速度：canonical 全量（串行/并行）、L5 自编译（pa_bin vs -O0 对照）
  all        build + canonical + selfapply + speed（一步复现全部数据）

用法：
  python3 tools/prodbin_pipeline.py all --work /tmp/prodbin
  python3 tools/prodbin_pipeline.py canonical --work /tmp/prodbin --jobs 16 --limit 50
  python3 tools/prodbin_pipeline.py selfapply --work /tmp/prodbin --equiv-limit 12
  可选 --stage0 PATH（worktree 下默认回退主仓库 build/lead/pyadamas）。
"""
import argparse
import concurrent.futures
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
E2E_CASES = os.path.join(ROOT, "tests", "compiler", "e2e_cases")
DEFAULT_WORK = os.environ.get("PYADAMAS_PRODBIN_WORK", "/tmp/prodbin")

# 与 tools/selfhost_splice.py STAGE0_CONTRACT_ENV / tools/selfhost_asm_diff.sh 的 ref 契约一致
# （-O0 简化开关：canonical 发射器建模的是这些开关下的形态）。导入失败时退回硬编码。
CONTRACT_ENV_FALLBACK = dict([
    ("PYADAMAS_NO_RA", "1"), ("PYADAMAS_FWD_TEMP", "0"), ("PYADAMAS_SLOT_FWD", "0"),
    ("PYADAMAS_FWD_GLOBAL", "0"), ("PYADAMAS_CALL_LEA", "0"), ("PYADAMAS_INT_TESTFUSE", "0"),
    ("PYADAMAS_STG_FWD", "0"), ("PYADAMAS_LEN_CMP", "0"), ("PYADAMAS_IDX_FAST", "0"),
    ("PYADAMAS_RA_SLOTALIAS", "0"), ("PYADAMAS_EXIT_DEC_ELIDE", "0"),
    ("PYADAMAS_STR_INT_INLINE", "1"), ("PYADAMAS_I2S_RANGE", "0"), ("PYADAMAS_TYPE_TAGS", "0"),
])


def say(msg=""):
    sys.stdout.write(str(msg) + chr(10))
    sys.stdout.flush()


def iso_now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def now_ns():
    return time.perf_counter_ns()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_meta(path):
    if not path or not os.path.exists(path):
        return None
    return dict(path=os.path.abspath(path), bytes=os.path.getsize(path), sha256=sha256_file(path))


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def write_bytes(path, data):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def files_equal(a, b):
    if not (os.path.exists(a) and os.path.exists(b)):
        return False
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    return read_bytes(a) == read_bytes(b)


def first_diff(a, b):
    da = read_bytes(a)
    db = read_bytes(b)
    n = min(len(da), len(db))
    i = 0
    while i < n and da[i] == db[i]:
        i += 1
    return dict(offset=i, line=da.count(b"\n", 0, i) + 1, bytes_a=len(da), bytes_b=len(db))


def count_lines(path):
    n = 0
    with open(path, "rb") as f:
        for _ in f:
            n += 1
    return n


def count_prefix(path, prefix):
    n = 0
    with open(path, "rb") as f:
        for ln in f:
            if ln.startswith(prefix):
                n += 1
    return n


def write_json(path, doc):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)
        f.write(chr(10))


def clean_env():
    """清空继承的 PYADAMAS_*（它们会改 stage0 codegen / 缓存键；口径见 bfp2 §3）。"""
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("PYADAMAS_"):
            del env[k]
    return env


def contract_env():
    env = clean_env()
    try:
        if TOOLS not in sys.path:
            sys.path.insert(0, TOOLS)
        import selfhost_splice  # noqa: F401  只读 STAGE0 契约常量
        env.update(dict(selfhost_splice.STAGE0_CONTRACT_ENV))
    except Exception:
        env.update(CONTRACT_ENV_FALLBACK)
    return env


def canon_ir_env(env=None):
    """R70：生产默认 A2（CANON_IR_TEXT=0）不落 .ir；需要 <out>.ir 判据的 pa 调用显式开契约模式。"""
    e = dict(env) if env is not None else clean_env()
    e["CANON_IR_TEXT"] = "1"
    return e


def run(cmd, env=None, cwd=None, timeout=600):
    """返回 (rc, stdout_bytes, stderr_bytes, wall_ms)；超时 rc=124。"""
    cwd = cwd or ROOT
    t0 = now_ns()
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=timeout)
        rc, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        rc, out, err = 124, b"", b"timeout"
    except FileNotFoundError as e:
        rc, out, err = 127, b"", str(e).encode("utf-8", "replace")
    return rc, out, err, (now_ns() - t0) // 1000000


def first_line(data):
    for ln in data.decode("utf-8", "replace").split(chr(10)):
        s = ln.strip()
        if s and not s.startswith("stats "):
            return s
    return ""


def die(msg):
    say("prodbin: " + str(msg))
    sys.exit(2)


def main_repo_root():
    rc, out, err, _ = run(["git", "-C", ROOT, "rev-parse", "--git-common-dir"], timeout=60)
    if rc == 0:
        gd = out.decode("utf-8", "replace").strip()
        if gd:
            if not os.path.isabs(gd):
                gd = os.path.join(ROOT, gd)
            return os.path.dirname(os.path.abspath(gd))
    return ROOT


def resolve_stage0(arg):
    cands = []
    if arg:
        cands.append(arg)
    env = os.environ.get("PYADAMAS_STAGE0")
    if env:
        cands.append(env)
    cands.append(os.path.join(ROOT, "build", "lead", "pyadamas"))
    cands.append(os.path.join(main_repo_root(), "build", "lead", "pyadamas"))
    for c in cands:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return os.path.abspath(c)
    die("stage0 not found（试过：" + ", ".join(cands) + "）；用 --stage0 PATH 指定")


def resolve_rt_o(stage0, arg):
    cand = arg or os.path.join(os.path.dirname(stage0), "rt.o")
    if not os.path.isfile(cand):
        die("rt.o not found: " + cand + "（用 --rt-o PATH 指定）")
    return os.path.abspath(cand)


def stage0_meta(stage0):
    rc, out, err, _ = run([stage0, "--version"], timeout=60)
    ver = first_line(out) or first_line(err)
    m = file_meta(stage0)
    return dict(path=m["path"], bytes=m["bytes"], sha256=m["sha256"], version=ver)


def work_paths(work):
    return dict(work=work, amal=os.path.join(work, "amal"),
                l5=os.path.join(work, "amal", "L5_full.py"),
                bin=os.path.join(work, "bin"), gen=os.path.join(work, "gen"),
                results=os.path.join(work, "results"), tmp=os.path.join(work, "tmp"))


def ensure_dirs(wp):
    for k in ("amal", "bin", "gen", "results", "tmp"):
        os.makedirs(wp[k], exist_ok=True)


def ensure_l5(wp, regen=False):
    if regen or not os.path.exists(wp["l5"]):
        say("[gen] tools/selfhost_splice.py gen --work " + wp["work"])
        rc, out, err, _ = run([sys.executable, os.path.join(TOOLS, "selfhost_splice.py"),
                               "gen", "--work", wp["work"]], timeout=1800)
        if rc != 0:
            die("splice gen failed: " + first_line(err))
        for ln in out.decode("utf-8", "replace").split(chr(10))[-6:]:
            say("      " + ln)
    m = file_meta(wp["l5"])
    say("[gen] L5 = " + wp["l5"] + " (" + str(m["bytes"]) + "B sha256=" + m["sha256"][:16] + "...)")
    return m


def build_one(stage0, l5, level, out, wp):
    tag = level.strip("-").lower()
    cache = os.path.join(wp["work"], "cache", "local-" + tag)
    shutil.rmtree(cache, ignore_errors=True)
    os.makedirs(cache, exist_ok=True)
    env = clean_env()
    env["PYADAMAS_CACHE_DIR"] = cache
    say("[build] stage0 build " + level + " -o " + out + " L5")
    rc, outb, errb, ms = run([stage0, "build", level, "-o", out, l5], env=env, timeout=1800)
    logp = os.path.join(wp["results"], "build-" + tag + ".log")
    write_bytes(logp, outb + errb)
    if rc != 0 or not os.path.exists(out):
        say(first_line(errb))
        die("stage0 build failed (rc=" + str(rc) + ")，日志：" + logp)
    m = file_meta(out)
    say("      " + os.path.basename(out) + ": " + str(m["bytes"]) + "B sha256=" + m["sha256"][:16]
        + "... build_ms=" + str(ms))
    return dict(o_level=level, build_ms=ms, binary=m)


def cmd_build(args):
    wp = work_paths(args.work)
    ensure_dirs(wp)
    stage0 = resolve_stage0(args.stage0)
    l5 = ensure_l5(wp, args.regen)
    doc = dict(schema="r56-prodbin-build/1", generated_at=iso_now(), root=ROOT,
               host=os.uname().sysname + " " + os.uname().machine, nproc=os.cpu_count(),
               stage0=stage0_meta(stage0), l5=l5)
    builds = dict()
    builds["o2"] = build_one(stage0, wp["l5"], "-O2", os.path.join(wp["bin"], "pa_bin"), wp)
    if not args.no_o0:
        builds["o0"] = build_one(stage0, wp["l5"], "-O0", os.path.join(wp["bin"], "pa_bin_o0"), wp)
    doc["builds"] = builds
    path = os.path.join(wp["results"], "build.json")
    write_json(path, doc)
    say("[json] " + path)
    return doc


# R59 T-SPEED：L5 driver 的 batch 主路径（<pa> batch <src> <out> ...，单进程摊薄进程启动/
# 运行期初始化）。逐文件仍走完整 canonical 管线，产物与逐文件调用逐字节一致（R58 实测
# 455 例 1.83x / 748 例 1.42x，见 docs/arch/127-r58-tspeed-batch.md §2.3）。
def batch_probe(pa, tmpdir, env, src):
    """探测 pa 二进制是否支持 batch 模式。支持：对 1 对 (src,out) 返回 rc 0/1（0=接受，
    1=含未支持例）；R58 前的旧 driver 会把 "batch" 当 src 路径 -> unknown option rc=2。"""
    d = os.path.join(tmpdir, "batch_probe")
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, "probe.s")
    rc, _, _, _ = run([pa, "batch", os.path.abspath(src), out], env=env, timeout=120)
    if rc == 0:
        return os.path.exists(out) and os.path.getsize(out) > 0
    return rc == 1


def batch_run(pa, pairs, env, timeout):
    """单进程编译 pairs=[(src,out), ...]。返回 (rc, err_bytes, wall_ms, {idx: (rc, msg)})。"""
    args = [pa, "batch"]
    for src, out in pairs:
        args.append(src)
        args.append(out)
    rc, _out, err, ms = run(args, env=env, timeout=timeout)
    per = dict()
    text = err.decode("utf-8", "replace")
    for ln in text.splitlines():
        if not ln.startswith("batch: idx="):
            continue
        parts = ln.split(" ", 3)
        if len(parts) < 3:
            continue
        try:
            idx = int(parts[1][len("idx="):])
            rci = int(parts[2][len("rc="):])
        except ValueError:
            continue
        msg = parts[3] if len(parts) > 3 else ""
        per[idx] = (rci, msg)
    return rc, err, ms, per


def canon_ref(i, src, stage0, stage0_env, tmpdir):
    """每例 ref = stage0 -O0 契约 env 的 ir/asm 产物（与 pa 无关，batch/逐文件共用）。"""
    d = os.path.join(tmpdir, "c%04d" % i)
    os.makedirs(d, exist_ok=True)
    src = os.path.abspath(src)
    ref_ir = os.path.join(d, "ref.ir")
    ref_s = os.path.join(d, "ref.s")
    rrc, rout, rerr, _ = run([stage0, "ir", "-O0", src], env=stage0_env)
    arc, aout, aerr, _ = run([stage0, "asm", "-O0", src], env=stage0_env)
    ref_ok = (rrc == 0) and (arc == 0)
    if ref_ok:
        write_bytes(ref_ir, rout)
        write_bytes(ref_s, aout)
    return dict(idx=i, src=src, dir=d, ref_ok=ref_ok)


def canon_finish(ref, pa, tmpdir, do_det, pa_rc, pa_err, pa_ms):
    """产物的对拍/汇编/确定性检查。pa_rc < 0 = 本函数自己 spawn（batch 不可用时的旧口径）；
    否则用 batch 预先跑出的 per-case rc/err（batch 单进程一次算完）。"""
    src = ref["src"]
    d = ref["dir"]
    out = os.path.join(d, "out.s")
    if pa_rc < 0:
        env_pa = canon_ir_env()
        prc, pout, perr, pms = run([pa, "canonical", src, out], env=env_pa)
    else:
        prc, perr, pms = pa_rc, pa_err, pa_ms
    accepted = (prc == 0) and os.path.exists(out) and os.path.getsize(out) > 0
    row = dict(file=os.path.relpath(src, ROOT), ref_ok=ref["ref_ok"], rc=prc, ms=pms,
               accepted=accepted, ir_ok=False, asm_ok=False, as_ok=False, det_ok=False, error="")
    if accepted and ref["ref_ok"]:
        irop = out + ".ir"
        row["ir_ok"] = os.path.exists(irop) and (read_bytes(irop) == read_bytes(os.path.join(d, "ref.ir")))
        row["asm_ok"] = read_bytes(out) == read_bytes(os.path.join(d, "ref.s"))
    if accepted:
        if shutil.which("as"):
            rc2, _, _, _ = run(["as", "--64", "-o", os.path.join(d, "a.o"), out], timeout=300)
            row["as_ok"] = (rc2 == 0)
        if do_det:
            out2 = os.path.join(d, "out2.s")
            if pa_rc < 0:
                # 逐文件口径：第二遍同输入再发射（batch 口径下由第二遍 batch 预先生成）
                env_pa2 = canon_ir_env()
                run([pa, "canonical", src, out2], env=env_pa2)
            row["det_ok"] = os.path.exists(out2) and files_equal(out, out2)
    else:
        row["error"] = first_line(perr) if perr else ""
    return row


def canon_one(i, src, pa, stage0, stage0_env, tmpdir, do_det, pa_rc, pa_err, pa_ms):
    ref = canon_ref(i, src, stage0, stage0_env, tmpdir)
    return canon_finish(ref, pa, tmpdir, do_det, pa_rc, pa_err, pa_ms)


def cmd_canonical(args):
    wp = work_paths(args.work)
    ensure_dirs(wp)
    pa = args.pa or os.path.join(wp["bin"], "pa_bin")
    if not (os.path.isfile(pa) and os.access(pa, os.X_OK)):
        die("pa binary not found: " + pa + "（先跑 build 或给 --pa）")
    stage0 = resolve_stage0(args.stage0)
    files = sorted(glob.glob(os.path.join(ASM_CASES, "*.py")))
    if args.limit:
        files = files[:args.limit]
    tmpdir = os.path.join(wp["tmp"], "canon")
    shutil.rmtree(tmpdir, ignore_errors=True)
    os.makedirs(tmpdir)
    env_ref = contract_env()
    env_ref["PYADAMAS_CACHE_DIR"] = os.path.join(wp["work"], "cache", "ref")
    os.makedirs(env_ref["PYADAMAS_CACHE_DIR"], exist_ok=True)
    jobs = max(1, args.jobs)
    # ── pa 侧：优先单进程 batch（R59 主路径）；探测失败/异常回退逐文件 spawn ──
    pa_rcs = [(-1, b"", 0.0)] * len(files)
    pa_mode = "single"
    pa_wall = 0
    if files and not args.no_batch:
        env_batch = canon_ir_env()
        if batch_probe(pa, tmpdir, env_batch, files[0]):
            pairs = []
            i = 0
            while i < len(files):
                d = os.path.join(tmpdir, "c%04d" % i)
                os.makedirs(d, exist_ok=True)
                pairs.append((os.path.abspath(files[i]), os.path.join(d, "out.s")))
                i += 1
            rc_b, err_b, ms_b, per = batch_run(pa, pairs, env_batch, 1800)
            # 有效性：rc==0（全接受）或 rc==1 且带 driver 的 "batch: failures=" 汇总行；
            # 其它（如写盘失败 EDQUOT -> rc=2、中途未捕获异常 -> 无汇总行）一律回退逐文件。
            ok_batch = (rc_b == 0) or (rc_b == 1 and b"batch: failures=" in err_b)
            if ok_batch:
                pa_mode = "batch"
                pa_wall = int(ms_b)
                per_ms = ms_b / float(len(files)) if files else 0.0
                i = 0
                while i < len(files):
                    if i in per:
                        pair = per[i]
                        pa_rcs[i] = (pair[0], pair[1].encode("utf-8", "replace"), per_ms)
                    else:
                        pa_rcs[i] = (0, b"", per_ms)
                    i += 1
                say("[canonical] pa 侧 batch 单进程：rc=" + str(rc_b) + " wall=" + str(pa_wall) + "ms")
                if not args.no_determinism:
                    pairs2 = []
                    i = 0
                    while i < len(files):
                        pairs2.append((os.path.abspath(files[i]),
                                       os.path.join(tmpdir, "c%04d" % i, "out2.s")))
                        i += 1
                    rc_b2, err_b2, ms_b2, per2 = batch_run(pa, pairs2, env_batch, 1800)
                    ok_batch2 = (rc_b2 == 0) or (rc_b2 == 1 and b"batch: failures=" in err_b2)
                    if not ok_batch2:
                        say("[warn] batch 第二遍异常 rc=" + str(rc_b2) + "：回退逐文件 spawn 口径")
                        pa_mode = "single"
                        pa_rcs = [(-1, b"", 0.0)] * len(files)
            else:
                say("[warn] batch 运行异常 rc=" + str(rc_b) + "：回退逐文件 spawn 口径")
        else:
            say("[canonical] pa 二进制不支持 batch（旧 driver）：逐文件 spawn")
    say("[canonical] " + str(len(files)) + " cases（ref = stage0 -O0 契约 env；pa = " + pa + "；pa_mode=" + pa_mode + "）")
    t0 = now_ns()
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        futs = [ex.submit(canon_one, i, f, pa, stage0, env_ref, tmpdir, not args.no_determinism,
                          pa_rcs[i][0], pa_rcs[i][1], pa_rcs[i][2])
                for i, f in enumerate(files)]
        for fu in concurrent.futures.as_completed(futs):
            rows.append(fu.result())
    wall_ms = (now_ns() - t0) // 1000000
    rows.sort(key=lambda r: r["file"])
    counts = dict(files=len(rows), ref_ok=0, accepted=0, ir_ok=0, asm_ok=0, as_ok=0,
                  det_ok=0, rejected=0, broken=0)
    fails = []
    for r in rows:
        if r["ref_ok"]:
            counts["ref_ok"] += 1
        if r["accepted"]:
            counts["accepted"] += 1
            counts["ir_ok"] += 1 if r["ir_ok"] else 0
            counts["asm_ok"] += 1 if r["asm_ok"] else 0
            counts["as_ok"] += 1 if r["as_ok"] else 0
            counts["det_ok"] += 1 if r["det_ok"] else 0
            if not (r["ir_ok"] and r["asm_ok"] and r["as_ok"] and r["det_ok"]):
                fails.append(dict(file=r["file"], kind="mismatch",
                                  ir_ok=r["ir_ok"], asm_ok=r["asm_ok"],
                                  as_ok=r["as_ok"], det_ok=r["det_ok"]))
        elif r["rc"] == 2:
            counts["rejected"] += 1
            fails.append(dict(file=r["file"], kind="reject", error=r["error"]))
        else:
            counts["broken"] += 1
            fails.append(dict(file=r["file"], kind="broken", rc=r["rc"], error=r["error"]))
    meta = dict(schema="r56-prodbin-canonical/1", generated_at=iso_now(), root=ROOT,
                stage0=stage0_meta(stage0), pa=file_meta(pa), corpus=os.path.relpath(ASM_CASES, ROOT),
                jobs=jobs, wall_ms=wall_ms, counts=counts, fails=fails[:20],
                pa_mode=pa_mode, pa_wall_ms=pa_wall)
    path = os.path.join(wp["results"], "canonical.json")
    write_json(path, meta)
    say("  files=" + str(counts["files"]) + " ref_ok=" + str(counts["ref_ok"])
        + " accepted=" + str(counts["accepted"]) + " ir_ok=" + str(counts["ir_ok"])
        + " asm_ok=" + str(counts["asm_ok"]) + " as_ok=" + str(counts["as_ok"])
        + " det_ok=" + str(counts["det_ok"]) + " rejected=" + str(counts["rejected"])
        + " broken=" + str(counts["broken"]) + " wall=" + str(wall_ms) + "ms"
        + " pa_mode=" + pa_mode)
    for f in fails[:8]:
        say("  FAIL " + str(f))
    say("[json] " + path)
    return meta


def link_asm(asm, out, rt_o, obj_path):
    d = os.path.dirname(obj_path)
    if d:
        os.makedirs(d, exist_ok=True)
    rc, _, err, as_ms = run(["as", "--64", "-o", obj_path, asm], timeout=900)
    if rc != 0:
        return dict(ok=False, stage="as", error=first_line(err), as_ms=as_ms, cc_ms=0)
    rc, _, err, cc_ms = run(["cc", "-O0", "-o", out, obj_path, rt_o, "-lm", "-lpthread", "-ldl"],
                            timeout=900)
    if rc != 0:
        return dict(ok=False, stage="cc", error=first_line(err), as_ms=as_ms, cc_ms=cc_ms)
    return dict(ok=True, stage="ok", as_ms=as_ms, cc_ms=cc_ms, binary=file_meta(out))


def equiv_one(i, src, pa, stage2, rt_o, workdir):
    d = os.path.join(workdir, "e%03d" % i)
    os.makedirs(d, exist_ok=True)
    src = os.path.abspath(src)
    env = clean_env()
    asm1 = os.path.join(d, "pa.s")
    asm2 = os.path.join(d, "s2.s")
    rc1, _, err1, _ = run([pa, "canonical", src, asm1], env=env, timeout=300)
    rc2, _, err2, _ = run([stage2, "canonical", src, asm2], env=env, timeout=300)
    row = dict(file=os.path.relpath(src, ROOT), state="", asm_equal=False)
    if rc1 != 0 or rc2 != 0:
        row["state"] = "rejected"
        row["error"] = first_line(err1) or first_line(err2)
        return row
    row["asm_equal"] = files_equal(asm1, asm2)
    if not row["asm_equal"]:
        row["state"] = "asm_diff"
        return row
    b1 = os.path.join(d, "pa.bin")
    b2 = os.path.join(d, "s2.bin")
    l1 = link_asm(asm1, b1, rt_o, os.path.join(d, "pa.o"))
    if not l1["ok"]:
        row["state"] = "link_pa_" + l1["stage"]
        row["error"] = l1["error"]
        return row
    l2 = link_asm(asm2, b2, rt_o, os.path.join(d, "s2.o"))
    if not l2["ok"]:
        row["state"] = "link_s2_" + l2["stage"]
        row["error"] = l2["error"]
        return row
    r1 = os.path.join(d, "run1")
    r2 = os.path.join(d, "run2")
    os.makedirs(r1, exist_ok=True)
    os.makedirs(r2, exist_ok=True)
    o1, o2 = os.path.join(d, "run1.out"), os.path.join(d, "run2.out")
    rc_a, out_a, err_a, _ = run([b1], cwd=r1, timeout=120)
    rc_b, out_b, err_b, _ = run([b2], cwd=r2, timeout=120)
    write_bytes(o1, out_a)
    write_bytes(o2, out_b)
    row["stdout_equal"] = files_equal(o1, o2)
    row["rc_equal"] = (rc_a == rc_b)
    row["rc"] = [rc_a, rc_b]
    if row["stdout_equal"] and row["rc_equal"]:
        row["state"] = "equal"
    elif not row["stdout_equal"]:
        row["state"] = "stdout_diff"
    else:
        row["state"] = "rc_diff"
    return row


def cmd_selfapply(args):
    wp = work_paths(args.work)
    ensure_dirs(wp)
    pa = args.pa or os.path.join(wp["bin"], "pa_bin")
    if not (os.path.isfile(pa) and os.access(pa, os.X_OK)):
        die("pa binary not found: " + pa + "（先跑 build 或给 --pa）")
    stage0 = resolve_stage0(args.stage0)
    rt_o = resolve_rt_o(stage0, args.rt_o)
    if not os.path.exists(wp["l5"]):
        die("L5 not found: " + wp["l5"] + "（先跑 build）")
    l5 = os.path.abspath(wp["l5"])
    doc = dict(schema="r56-prodbin-selfapply/1", generated_at=iso_now(), root=ROOT,
               stage0=stage0_meta(stage0), rt_o=file_meta(rt_o), l5=file_meta(l5),
               pa=file_meta(pa))
    env = clean_env()
    p1 = os.path.join(wp["gen"], "P1.s")
    say("[selfapply] P1 = pa_bin canonical L5 ...")
    rc, _, err, ms1 = run([pa, "canonical", l5, p1], env=env, timeout=1800)
    ok1 = (rc == 0) and os.path.exists(p1) and os.path.getsize(p1) > 0
    if not ok1:
        die("P1 emit failed: rc=" + str(rc) + " " + first_line(err))
    say("      P1: " + str(os.path.getsize(p1)) + "B " + str(count_lines(p1)) + " lines; emit_ms=" + str(ms1))
    doc["p1"] = file_meta(p1)
    doc["p1"]["lines"] = count_lines(p1)
    lk1 = link_asm(p1, os.path.join(wp["bin"], "stage2"), rt_o,
                   os.path.join(wp["gen"], "link", "prog.o"))
    if not lk1["ok"]:
        die("stage2 link failed: " + str(lk1))
    say("      stage2: as_ms=" + str(lk1["as_ms"]) + " cc_ms=" + str(lk1["cc_ms"])
        + " bytes=" + str(lk1["binary"]["bytes"]))
    doc["stage2"] = lk1["binary"]
    p2 = os.path.join(wp["gen"], "P2.s")
    say("[selfapply] P2 = stage2 canonical L5 ...")
    rc, _, err, ms2 = run([os.path.join(wp["bin"], "stage2"), "canonical", l5, p2], env=env, timeout=1800)
    ok2 = (rc == 0) and os.path.exists(p2) and os.path.getsize(p2) > 0
    if not ok2:
        die("P2 emit failed: rc=" + str(rc) + " " + first_line(err))
    say("      P2: " + str(os.path.getsize(p2)) + "B " + str(count_lines(p2)) + " lines; emit_ms=" + str(ms2))
    p1_p2 = files_equal(p1, p2)
    doc["fixedpoint"] = dict(p1_p2_equal=p1_p2, p1_emit_ms=ms1, p2_emit_ms=ms2)
    if not p1_p2:
        doc["fixedpoint"]["first_diff"] = first_diff(p1, p2)
        say("      P1!=P2 first_diff " + str(doc["fixedpoint"]["first_diff"]))
    lk2 = link_asm(p2, os.path.join(wp["bin"], "stage3"), rt_o,
                   os.path.join(wp["gen"], "link", "prog.o"))
    if not lk2["ok"]:
        die("stage3 link failed: " + str(lk2))
    doc["stage3"] = lk2["binary"]
    b23 = files_equal(os.path.join(wp["bin"], "stage2"), os.path.join(wp["bin"], "stage3"))
    doc["fixedpoint"]["stage2_stage3_equal"] = b23
    say("      fixed point: P1==P2=" + str(p1_p2) + " stage2==stage3=" + str(b23))
    prod = file_meta(pa)
    campaign_equal = files_equal(pa, os.path.join(wp["bin"], "stage2"))
    doc["production_gap"] = dict(campaign_p1_equal_selfbuilt_p2=campaign_equal,
                                 campaign_p1=prod, campaign_p2=lk1["binary"],
                                 size_delta=lk1["binary"]["bytes"] - prod["bytes"])
    say("      production gap: pa_bin(C++ -O2 build) vs stage2(pa -O0 build): equal="
        + str(campaign_equal) + " bytes=" + str(prod["bytes"]) + " vs " + str(lk1["binary"]["bytes"]))
    if not args.no_diag_l5_ref:
        ref = os.path.join(wp["gen"], "L5_ref_o0.s")
        env_ref = contract_env()
        env_ref["PYADAMAS_CACHE_DIR"] = os.path.join(wp["work"], "cache", "ref")
        rc, outb, errb, rms = run([stage0, "asm", "-O0", l5], env=env_ref, timeout=900)
        if rc == 0:
            write_bytes(ref, outb)
            eq = files_equal(p1, ref)
            dd = None if eq else first_diff(p1, ref)
            doc["l5_cross_impl"] = dict(ok=True, equal=eq, ref=file_meta(ref), ref_ms=rms,
                                        p1_lines=count_lines(p1), ref_lines=count_lines(ref))
            if dd:
                doc["l5_cross_impl"]["first_diff"] = dd
            say("      L5 cross-impl diag: P1 vs stage0 asm -O0 equal=" + str(eq)
                + " lines=" + str(count_lines(p1)) + " vs " + str(count_lines(ref)))
        else:
            doc["l5_cross_impl"] = dict(ok=False, error=first_line(errb))
    eqrows = []
    if not args.no_equiv:
        cases = sorted(glob.glob(os.path.join(E2E_CASES, "*.py")))
        if args.equiv_limit:
            cases = cases[:args.equiv_limit]
        edir = os.path.join(wp["tmp"], "equiv")
        shutil.rmtree(edir, ignore_errors=True)
        os.makedirs(edir)
        say("[selfapply] behavior equivalence（pa_bin vs stage2，e2e_cases " + str(len(cases)) + " 例）")
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.equiv_jobs)) as ex:
            futs = [ex.submit(equiv_one, i, c, pa, os.path.join(wp["bin"], "stage2"), rt_o, edir)
                    for i, c in enumerate(cases)]
            for fu in concurrent.futures.as_completed(futs):
                eqrows.append(fu.result())
        eqrows.sort(key=lambda r: r["file"])
        st = dict()
        for r in eqrows:
            st[r["state"]] = st.get(r["state"], 0) + 1
        doc["equiv"] = dict(total=len(eqrows), states=st, rows=eqrows)
        say("      equiv: " + ", ".join([k + "=" + str(v) for k, v in sorted(st.items())]))
    path = os.path.join(wp["results"], "selfapply.json")
    write_json(path, doc)
    say("[json] " + path)
    return doc


def speed_compile_all(binp, tag, files, jobs, workdir, parallel):
    od = os.path.join(workdir, "speed", tag, "par" if parallel else "seq")
    shutil.rmtree(od, ignore_errors=True)
    os.makedirs(od, exist_ok=True)
    env = clean_env()

    def one(i, f):
        out = os.path.join(od, "p%04d.s" % i)
        rc, _, _, ms = run([binp, "canonical", os.path.abspath(f), out], env=env, timeout=600)
        return rc, ms

    t0 = now_ns()
    oks = 0
    if parallel:
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
            futs = [ex.submit(one, i, f) for i, f in enumerate(files)]
            for fu in concurrent.futures.as_completed(futs):
                rc, _ = fu.result()
                oks += 1 if rc == 0 else 0
    else:
        for i, f in enumerate(files):
            rc, _ = one(i, f)
            oks += 1 if rc == 0 else 0
    wall_ms = (now_ns() - t0) // 1000000
    return dict(cases=len(files), ok=oks, wall_ms=wall_ms, parallel=parallel,
                jobs=(jobs if parallel else 1))


def speed_batch_all(binp, tag, files, workdir):
    """R59：单进程 batch 编译全语料的墙钟（与 speed_compile_all 的逐文件 spawn 口径对照）。"""
    od = os.path.join(workdir, "speed", tag, "batch")
    shutil.rmtree(od, ignore_errors=True)
    os.makedirs(od, exist_ok=True)
    env = clean_env()
    pairs = []
    i = 0
    while i < len(files):
        pairs.append((os.path.abspath(files[i]), os.path.join(od, "p%04d.s" % i)))
        i += 1
    args = [binp, "batch"]
    for src, out in pairs:
        args.append(src)
        args.append(out)
    t0 = now_ns()
    rc, _, err, _ = run(args, env=env, timeout=3600)
    wall_ms = (now_ns() - t0) // 1000000
    oks = 0
    i = 0
    while i < len(pairs):
        if os.path.exists(pairs[i][1]) and os.path.getsize(pairs[i][1]) > 0:
            oks += 1
        i += 1
    return dict(cases=len(files), ok=oks, wall_ms=wall_ms, rc=rc,
                error=first_line(err) if rc not in (0, 1) else "")


def cmd_speed(args):
    wp = work_paths(args.work)
    ensure_dirs(wp)
    bins = [("pa_bin", os.path.join(wp["bin"], "pa_bin")),
            ("pa_bin_o0", os.path.join(wp["bin"], "pa_bin_o0")),
            ("stage2", os.path.join(wp["bin"], "stage2"))]
    bins = [(n, p) for n, p in bins if os.path.isfile(p) and os.access(p, os.X_OK)]
    if not bins:
        die("no binaries（先跑 build / selfapply）")
    files = sorted(glob.glob(os.path.join(ASM_CASES, "*.py")))
    if args.limit:
        files = files[:args.limit]
    doc = dict(schema="r56-prodbin-speed/1", generated_at=iso_now(), root=ROOT,
               nproc=os.cpu_count(), stage0=stage0_meta(resolve_stage0(args.stage0)),
               canonical_cases=len(files), jobs=max(1, args.jobs))
    results = dict()
    for name, path in bins:
        say("[speed] " + name + " canonical " + str(len(files)) + " cases（串行 + 并行 + batch）...")
        seq = speed_compile_all(path, name, files, 1, wp["tmp"], False)
        par = speed_compile_all(path, name, files, max(1, args.jobs), wp["tmp"], True)
        results[name] = dict(binary=file_meta(path), canonical_seq=seq, canonical_par=par)
        say("      seq wall=" + str(seq["wall_ms"]) + "ms  par(" + str(max(1, args.jobs))
            + ") wall=" + str(par["wall_ms"]) + "ms  ok=" + str(seq["ok"]) + "/" + str(seq["cases"]))
        # R59：batch 主路径对照（单进程；逐文件仍完整 canonical 管线）
        if not args.no_batch and files and batch_probe(path, wp["tmp"], clean_env(), files[0]):
            bat = speed_batch_all(path, name, files, wp["tmp"])
            results[name]["canonical_batch"] = bat
            say("      batch wall=" + str(bat["wall_ms"]) + "ms  ok=" + str(bat["ok"]) + "/"
                + str(bat["cases"]) + "  rc=" + str(bat["rc"]))
    l5_times = dict()
    sjpath = os.path.join(wp["results"], "selfapply.json")
    sj = None
    if os.path.exists(sjpath):
        with open(sjpath, "r", encoding="utf-8") as f:
            sj = json.load(f)
    reused = dict()
    if sj and not args.fresh_l5:
        fp = sj.get("fixedpoint") or dict()
        if fp.get("p1_emit_ms") is not None:
            reused["pa_bin"] = fp["p1_emit_ms"]
        if fp.get("p2_emit_ms") is not None:
            reused["stage2"] = fp["p2_emit_ms"]
    if not args.no_l5:
        l5 = os.path.abspath(wp["l5"])
        outdir = os.path.join(wp["tmp"], "speed", "l5")
        os.makedirs(outdir, exist_ok=True)
        existing = dict(pa_bin=os.path.join(wp["gen"], "P1.s"),
                        stage2=os.path.join(wp["gen"], "P2.s"))
        l5shas = dict()
        for name, path in bins:
            if name in reused:
                outp = existing.get(name)
                l5_times[name] = dict(binary=file_meta(path), l5_emit_ms=reused[name],
                                      source="reused:selfapply",
                                      out=file_meta(outp) if (outp and os.path.exists(outp)) else None)
                say("      " + name + " L5 self-compile wall=" + str(reused[name]) + "ms (reused)")
            else:
                out = os.path.join(outdir, name + ".s")
                say("[speed] " + name + " L5 self-compile ...")
                rc, _, err, ms = run([path, "canonical", l5, out], env=clean_env(), timeout=3600)
                ok = (rc == 0) and os.path.exists(out) and os.path.getsize(out) > 0
                l5_times[name] = dict(binary=file_meta(path), l5_emit_ms=ms, source="measured",
                                      ok=ok, out=file_meta(out) if ok else None)
                say("      " + name + " L5 self-compile wall=" + str(ms) + "ms ok=" + str(ok))
                if not ok:
                    say("      WARN: " + first_line(err))
            om = l5_times[name].get("out")
            if om and om.get("sha256"):
                l5shas[name] = om["sha256"]
        doc["l5_outputs_equal"] = (len(l5shas) == len(bins) and len(set(l5shas.values())) == 1)
    doc["results"] = results
    doc["l5_self_compile"] = l5_times
    base_name = "pa_bin"
    base_ms = None
    if base_name in results:
        base_ms = results[base_name]["canonical_seq"]["wall_ms"]
    say("")
    say("  编译速度口径（同机同窗口；canonical = tests/compiler/asm_cases）")
    say("  binary      canonical_seq  canonical_batch  canonical_par  L5_self")
    for name, _p in bins:
        r = results[name]
        l5ms = l5_times.get(name, dict()).get("l5_emit_ms")
        bat = r.get("canonical_batch")
        line = "  " + name.ljust(11)
        line += (str(r["canonical_seq"]["wall_ms"]) + "ms").ljust(14)
        line += (("-" if not bat else str(bat["wall_ms"]) + "ms")).ljust(17)
        line += (str(r["canonical_par"]["wall_ms"]) + "ms").ljust(14)
        line += ("-" if l5ms is None else str(l5ms) + "ms")
        if bat and bat.get("wall_ms"):
            line += "  seq/batch=" + "%.2f" % (r["canonical_seq"]["wall_ms"] / bat["wall_ms"])
        if base_ms and r["canonical_seq"]["wall_ms"]:
            line += "  seq/pa_bin=" + "%.2f" % (r["canonical_seq"]["wall_ms"] / base_ms)
        say(line)
    path = os.path.join(wp["results"], "speed.json")
    write_json(path, doc)
    say("[json] " + path)
    return doc


def cmd_all(args):
    say("== [1/4] build：生成 L5 + stage0 -O2/-O0 构建生产二进制候选 ==")
    cmd_build(args)
    say("")
    say("== [2/4] canonical：canonical 语料对拍 stage0 -O0 ref ==")
    cmd_canonical(args)
    say("")
    say("== [3/4] selfapply：自举链 + fixed-point 判据 + 行为等价 ==")
    cmd_selfapply(args)
    say("")
    say("== [4/4] speed：编译速度对照 ==")
    cmd_speed(args)
    say("")
    say("all done：结果 JSON 在 " + work_paths(args.work)["results"] + "/")


def parse_args():
    ap = argparse.ArgumentParser(
        description="T-PROD 生产二进制管线 harness（pa 源自举二进制 / M3 前哨）",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["build", "canonical", "selfapply", "speed", "all"])
    ap.add_argument("--work", default=DEFAULT_WORK, help="工作目录（默认 " + DEFAULT_WORK + "）")
    ap.add_argument("--stage0", default=None, help="stage0 C++ 编译器（只读；worktree 下默认回退主仓库）")
    ap.add_argument("--pa", default=None, help="pa 二进制（默认 <work>/bin/pa_bin）")
    ap.add_argument("--rt-o", default=None, help="rt.o（默认 stage0 同目录 rt.o）")
    ap.add_argument("--jobs", type=int, default=16, help="canonical/speed 并行度（默认 16）")
    ap.add_argument("--limit", type=int, default=0, help="语料上限（0=全量；排查用）")
    ap.add_argument("--regen", action="store_true", help="强制重新 gen L5")
    ap.add_argument("--no-o0", action="store_true", help="不构建 pa_bin_o0 对照")
    ap.add_argument("--no-determinism", action="store_true", help="canonical 跳过同输入二次发射")
    ap.add_argument("--no-batch", action="store_true",
                    help="canonical/speed 不用 batch 单进程模式（A/B 对照；默认自动探测）")
    ap.add_argument("--equiv-limit", type=int, default=12, help="行为等价 e2e 用例数（0=全部）")
    ap.add_argument("--equiv-jobs", type=int, default=4, help="行为等价并行度")
    ap.add_argument("--no-equiv", action="store_true", help="跳过行为等价")
    ap.add_argument("--no-diag-l5-ref", action="store_true", help="跳过 L5 跨实现对拍诊断")
    ap.add_argument("--no-l5", action="store_true", help="speed 跳过 L5 自编译计时")
    ap.add_argument("--fresh-l5", action="store_true", help="speed 不复用 selfapply 的 L5 计时")
    return ap.parse_args()


def main():
    args = parse_args()
    if args.cmd == "build":
        cmd_build(args)
    elif args.cmd == "canonical":
        cmd_canonical(args)
    elif args.cmd == "selfapply":
        cmd_selfapply(args)
    elif args.cmd == "speed":
        cmd_speed(args)
    else:
        cmd_all(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
