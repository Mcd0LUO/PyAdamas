#!/usr/bin/env python3
# tools/selfhost_irframe_check.py —— R45 结构化 IR 框架（irframe）一键验证
#
# 判据（对应 docs/arch/98-r45-irframe.md）：
#   [1] 用 stage0 `ir -O0` 对全部 canonical 用例生成中间 IR（固定与 canonical 对拍同组
#       简化开关；口径同 tools/selfhost_asm_diff.sh --canonical）；
#   [2] plain Python：exec selfhost/ir_model.py，对每份 IR 做 parse -> emit，逐字节相同；
#       同时对每个函数跑 ir_func_check（use-def/CFG 结构自检）；
#   [3] 编译版：manifest 的 "ir" 组 + 本工具的 driver 用 stage0 编成 pa_irframe，
#       对同一批 IR 做 parse -> emit，逐字节相同；并给出 335 例解析+发射墙钟（含 I/O
#       基线对照，rt - rw = 净解析+发射耗时）；
#   [4] （默认开，--no-pa 跳过）核心链路：pa compiler canonical 产出的 .ir 与 stage0
#       ir -O0 逐字节相同，且这些 **pa 自己发射的中间 IR** 也能 parse -> emit 逐字节；
#   [5] （可选 --opt-ab）opt_fold 迁移口径：plain Python 框架参考实现的 --opt=fold 输出
#       与 pa `--opt=fold` 的 .ir 逐字节相同，并汇总 IR 行/指令行收益。
#
# 用法：
#   python3 tools/selfhost_irframe_check.py                    # 默认全跑（stage0=build/lead）
#   python3 tools/selfhost_irframe_check.py --no-pa            # 跳过 pa canonical（快速）
#   python3 tools/selfhost_irframe_check.py --opt-ab           # 加 opt_fold 迁移口径
#   PYADAMAS_STAGE0=/path/pyadamas python3 tools/selfhost_irframe_check.py
# 退出码：0 全绿；1 有差异；2 环境/构建失败。产物写临时目录（--keep 保留）。
import argparse
import concurrent.futures
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import selfhost_manifest  # noqa: E402  （拼接顺序唯一来源）

NL = chr(10)
TAB = chr(9)

# 与 canonical 对拍同一组简化开关（tools/selfhost_asm_diff.sh / selfhost_optspike.py 同集）。
SIMPLIFY_ENV = {
    "PYADAMAS_NO_RA": "1", "PYADAMAS_FWD_TEMP": "0", "PYADAMAS_SLOT_FWD": "0",
    "PYADAMAS_FWD_GLOBAL": "0", "PYADAMAS_CALL_LEA": "0", "PYADAMAS_INT_TESTFUSE": "0",
    "PYADAMAS_STG_FWD": "0", "PYADAMAS_LEN_CMP": "0", "PYADAMAS_IDX_FAST": "0",
    "PYADAMAS_RA_SLOTALIAS": "0", "PYADAMAS_EXIT_DEC_ELIDE": "0",
    "PYADAMAS_STR_INT_INLINE": "1", "PYADAMAS_I2S_RANGE": "0",
    # R70：生产默认 A2（CANON_IR_TEXT=0）不落 .ir；本 harness 对拍 .ir，显式开契约模式。
    "CANON_IR_TEXT": "1",
}

# 编译版 irframe 的 driver：拼在 manifest "ir" 组源码之后，由 stage0 编成独立二进制。
# 只被本工具的 --compiled 口径使用；不进编译器 splice（L5 不需要 main）。
IRFRAME_MAIN = """
def main() -> int:
    args: list[str] = sys.argv
    if len(args) < 3:
        sys.stderr.write("usage: pa_irframe <rt|rw> <listfile>" + chr(10))
        return 2
    mode: str = args[1]
    listpath: str = args[2]
    f = open(listpath, "r")
    text: str = f.read()
    f.close()
    lines: list[str] = text.split(chr(10))
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        if ln != "":
            tab: int = -1
            k: int = 0
            while k < len(ln):
                if ln[k] == chr(9):
                    tab = k
                    break
                k += 1
            if tab < 0:
                sys.stderr.write("bad list line: " + ln + chr(10))
                return 2
            inp: str = ln[0:tab]
            outp: str = ln[tab + 1:]
            # IR dump 的字符串常量可含裸 CR（stage0 Constant::quote 只转义引号/反斜杠/
            # 换行/TAB）：必须 newline="" 原样读（口径同 asm_parse_meta.read_ir_text）。
            g = open(inp, "r", newline="")
            src: str = g.read()
            g.close()
            out: str = src
            if mode == "rt":
                m: IRModule = ir_parse_text(src)
                out = ir_emit_text(m)
                if out != src:
                    sys.stderr.write("MISMATCH " + inp + chr(10))
                    return 1
            h = open(outp, "w")
            h.write(out)
            h.close()
        i += 1
    return 0
sys.exit(main())
"""


def say(msg):
    sys.stdout.write(msg + NL)
    sys.stdout.flush()


def run(cmd, cwd=None, timeout=900, env_extra=None):
    env = dict(os.environ)
    env.update(SIMPLIFY_ENV)
    if env_extra:
        env.update(env_extra)
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except (subprocess.TimeoutExpired, OSError) as e:
        return 124, b"", str(e).encode()


def resolve_stage0(arg):
    if arg:
        return os.path.abspath(arg)
    for cand in (os.path.join(ROOT, "build", "lead", "pyadamas"),):
        if os.access(cand, os.X_OK):
            return cand
    # worktree 回退：主仓库同路径（git-common-dir 的父目录）。
    q = subprocess.run(["git", "-C", ROOT, "rev-parse", "--path-format=absolute",
                        "--git-common-dir"], capture_output=True)
    if q.returncode == 0:
        common = q.stdout.decode("utf-8", "replace").strip()
        # common dir = 主仓库 <root>/.git（普通仓库）；worktree 下 --git-common-dir 也指这里。
        main_root = os.path.dirname(common)
        cand = os.path.join(main_root, "build", "lead", "pyadamas")
        if os.access(cand, os.X_OK):
            return cand
    return os.path.join(ROOT, "build", "lead", "pyadamas")


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def read_text_raw(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as f:
        return f.read()


def write_text_raw(path, text):
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(text)


def case_sources(cases_dir):
    return sorted(os.path.join(cases_dir, f) for f in os.listdir(cases_dir)
                  if f.endswith(".py"))


def gen_stage0_ir(stage0, cases, outdir, jobs):
    os.makedirs(outdir, exist_ok=True)
    def one(src):
        name = os.path.splitext(os.path.basename(src))[0]
        out = os.path.join(outdir, name + ".ir")
        rc, stdout, stderr = run([stage0, "ir", "-O0", src], timeout=300)
        if rc != 0:
            return (name, out, rc, stderr.decode("utf-8", "replace")[:200])
        with open(out, "wb") as f:
            f.write(stdout)
        return (name, out, 0, "")
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(one, cases))


def exec_ir_modules(paths):
    ns = {}
    for p in paths:
        with open(p, "r", encoding="utf-8") as f:
            src = f.read()
        exec(compile(src, os.path.basename(p), "exec"), ns)
    return ns


def plain_roundtrip(ir_files):
    ns = exec_ir_modules([os.path.join(ROOT, "selfhost", "ir_model.py")])
    parse = ns["ir_parse_text"]
    emit = ns["ir_emit_text"]
    nfuncs = 0
    dup = 0
    undef = 0
    badt = 0
    bad = []
    t0 = time.perf_counter()
    for path in ir_files:
        text = read_text_raw(path)
        try:
            m = parse(text)
            out = emit(m)
        except Exception as e:  # noqa: BLE001  （parse 的 fail-closed 错误都算失败）
            bad.append((os.path.basename(path), "EXC " + repr(e)[:160]))
            continue
        if out != text:
            bad.append((os.path.basename(path), "EMIT-DIFF"))
            continue
        for fn in m.funcs:
            nfuncs += 1
            r = ns["ir_func_check"](fn)
            dup += r[0]
            undef += r[1]
            badt += r[2]
    ms = (time.perf_counter() - t0) * 1000.0
    return bad, len(ir_files), ms, nfuncs, dup, undef, badt, ns


def build_irframe(stage0, work):
    # ir_model 被 opt_fold 以裸名调用（spliced compiler 单模块语义）：harness 里也把 opt 组
    # 拼进来，保证 ir_run_pass 的 "fold" dispatch 有定义（rt/rw 模式本身不跑 pass）。
    src = ("import sys" + NL + selfhost_manifest.group_text("ir") +
           selfhost_manifest.group_text("opt") + IRFRAME_MAIN)
    srcpath = os.path.join(work, "pa_irframe_src.py")
    with open(srcpath, "w", encoding="utf-8") as f:
        f.write(src)
    exe = os.path.join(work, "pa_irframe")
    rc, _, err = run([stage0, "build", "-O1", "-o", exe, srcpath], timeout=600)
    if rc != 0:
        say("[build] pa_irframe FAILED rc=%d" % rc)
        say(err.decode("utf-8", "replace")[:2000])
        return None
    return exe


def write_pair_list(path, pairs):
    lines = [a + TAB + b for (a, b) in pairs]
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(NL.join(lines) + NL)
    return path


def timed(exe, mode, listfile, reps):
    best = None
    rc = 0
    err = b""
    for _ in range(reps):
        t0 = time.perf_counter()
        rc, _, err = run([exe, mode, listfile], timeout=600)
        dt = time.perf_counter() - t0
        if rc != 0:
            return rc, dt, err
        if best is None or dt < best:
            best = dt
    return rc, best, err


def compiled_roundtrip(exe, ir_files, work, reps):
    outdir = os.path.join(work, "compiled_out")
    os.makedirs(outdir, exist_ok=True)
    pairs = []
    for p in ir_files:
        pairs.append((p, os.path.join(outdir, os.path.basename(p))))
    listfile = write_pair_list(os.path.join(work, "pairs.tsv"), pairs)
    rc, dt_rt, err = timed(exe, "rt", listfile, reps)
    if rc != 0:
        return rc, dt_rt, err, [], dt_rt, 0.0
    bad = []
    for (src, dst) in pairs:
        if read_bytes(src) != read_bytes(dst):
            bad.append((os.path.basename(src), "EMIT-DIFF"))
    rwdir = os.path.join(work, "rw_out")
    os.makedirs(rwdir, exist_ok=True)
    rwpairs = [(p, os.path.join(rwdir, os.path.basename(p))) for p in ir_files]
    rwlist = write_pair_list(os.path.join(work, "pairs_rw.tsv"), rwpairs)
    rc2, dt_rw, err2 = timed(exe, "rw", rwlist, reps)
    if rc2 != 0:
        return rc2, dt_rt, err2, bad, dt_rt, dt_rw
    return 0, dt_rt, b"", bad, dt_rt, dt_rw



def build_pa(stage0, work):
    srcpath = os.path.join(work, "pa_compiler_src.py")
    with open(srcpath, "wb") as f:
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "selfhost_manifest.py"),
                            "--emit", "compiler"], capture_output=True, timeout=300)
        if p.returncode != 0:
            say("[build] selfhost_manifest --emit compiler FAILED")
            say(p.stderr.decode("utf-8", "replace")[:1500])
            return None
        f.write(p.stdout)
    exe = os.path.join(work, "pa_compiler")
    rc, _, err = run([stage0, "build", "-O1", "-o", exe, srcpath], timeout=900)
    if rc != 0:
        say("[build] pa_compiler FAILED rc=%d" % rc)
        say(err.decode("utf-8", "replace")[:2000])
        return None
    return exe


def pa_canonical_ir(pa, cases, outdir, jobs):
    os.makedirs(outdir, exist_ok=True)
    def one(src):
        name = os.path.splitext(os.path.basename(src))[0]
        out = os.path.join(outdir, name + ".s")
        rc, _, err = run([pa, src, out, "--mode=canonical"], timeout=300)
        return (name, out + ".ir", rc, err.decode("utf-8", "replace")[:200])
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(one, cases))


def count_ir(lines):
    """(总行, 指令行)：总行 = NL 分隔行数（去掉 split 末尾空元素，等于 wc -l 口径）；
    指令行口径同 tools/selfhost_optspike.py（两空格起且非 slots）。"""
    n = 0
    inst = 0
    if lines and lines[-1] == "":
        lines = lines[:-1]
    for ln in lines:
        n += 1
        if ln.startswith("  ") and not ln.startswith("  slots:"):
            inst += 1
    return n, inst


def opt_migration_check(ns, pa, pa_irs, stage0_irs, case_by_name, outdir, jobs):
    """R45 opt_fold 迁移口径：plain Python 框架参考实现 vs pa --opt=fold 逐字节。
    返回 (bad, stats, base_lines, opt_lines, base_inst, opt_inst)。"""
    os.makedirs(outdir, exist_ok=True)
    cases = sorted(pa_irs.keys())
    def one(name):
        src = case_by_name[name]
        out = os.path.join(outdir, name + ".s")
        rc, _, err = run([pa, src, out, "--mode=canonical", "--opt=fold"], timeout=300)
        return (name, out + ".ir", rc, err.decode("utf-8", "replace")[:200])
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        res = list(pool.map(one, cases))
    bad = []
    base_lines = 0
    opt_lines = 0
    base_inst = 0
    opt_inst = 0
    for (name, opt_ir, rc, err) in res:
        if rc != 0:
            bad.append((name, "PA-OPT-FAIL " + err))
            continue
        ref = ns["opt_fold_text"](read_text_raw(stage0_irs[name]))
        got = read_text_raw(opt_ir)
        if ref != got:
            bad.append((name, "OPT-IR-DIFF"))
            continue
        bl, bi = count_ir(read_text_raw(pa_irs[name]).split(NL))
        ol, oi = count_ir(got.split(NL))
        base_lines += bl
        opt_lines += ol
        base_inst += bi
        opt_inst += oi
    stats = ns["OPT_STATS"]
    return bad, stats, base_lines, opt_lines, base_inst, opt_inst


def main():
    ap = argparse.ArgumentParser(description="R45 irframe 一键验证（结构化 IR parse->emit 逐字节保真）")
    ap.add_argument("--stage0", default=os.environ.get("PYADAMAS_STAGE0") or
                    os.environ.get("SELFHOST_IRFRAME_STAGE0"))
    ap.add_argument("--cases", default=os.path.join(ROOT, "tests", "selfhost", "asm_cases"))
    ap.add_argument("--work", default="")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--reps", type=int, default=3, help="编译版计时重复次数（取最好值）")
    ap.add_argument("--no-compiled", action="store_true", help="跳过编译版（只做 plain Python）")
    ap.add_argument("--no-pa", action="store_true", help="跳过 pa canonical 中间 IR 链路")
    ap.add_argument("--opt-ab", action="store_true", help="加 opt_fold 迁移口径（需 pa 链路）")
    ap.add_argument("--keep", action="store_true", help="保留 work 目录")
    a = ap.parse_args()
    stage0 = resolve_stage0(a.stage0)
    if not os.access(stage0, os.X_OK):
        say("stage0 不可执行：%s（用 --stage0 指定）" % stage0)
        return 2
    if not os.path.isdir(a.cases):
        say("用例目录不存在：%s" % a.cases)
        return 2
    work = a.work or tempfile.mkdtemp(prefix="irframe-")
    os.makedirs(work, exist_ok=True)
    say("[work] %s" % work)
    say("[stage0] %s" % stage0)
    cases = case_sources(a.cases)
    say("cases=%d（canonical 用例目录 %s）" % (len(cases), a.cases))

    # ── [1] stage0 中间 IR ──
    ir_dir = os.path.join(work, "stage0_ir")
    t0 = time.perf_counter()
    gen = gen_stage0_ir(stage0, cases, ir_dir, a.jobs)
    gen_ms = (time.perf_counter() - t0) * 1000.0
    gen_bad = [(n, e) for (n, _p, rc, e) in gen if rc != 0]
    if gen_bad:
        say("[1] stage0 ir -O0: FAIL %d" % len(gen_bad))
        for n, e in gen_bad[:10]:
            say("    %s %s" % (n, e))
        return 1
    stage0_irs = {}
    for (n, p, _rc, _e) in gen:
        stage0_irs[n] = p
    ir_files = [stage0_irs[k] for k in sorted(stage0_irs)]
    total_bytes = sum(len(read_bytes(p)) for p in ir_files)
    total_lines = 0
    for p in ir_files:
        ls = read_text_raw(p).split(NL)
        if ls and ls[-1] == "":
            ls = ls[:-1]
        total_lines += len(ls)
    say("[1] stage0 ir -O0: %d/%d ok（IR 共 %d 行 / %d 字节；生成 %.1fs）" %
        (len(ir_files), len(cases), total_lines, total_bytes, gen_ms / 1000.0))

    # ── [2] plain Python parse -> emit 逐字节 ──
    bad, nfiles, plain_ms, nfuncs, dup, undef, badt, ns = plain_roundtrip(ir_files)
    if bad:
        say("[2] plain Python parse->emit: FAIL %d/%d" % (len(bad), nfiles))
        for b in bad[:10]:
            say("    %s %s" % b)
        return 1
    say("[2] plain Python parse->emit: %d/%d 逐字节相同（%.0fms，%.2fms/例）；"
        "use-def/CFG 自检 funcs=%d dup_def=%d undef_use=%d bad_target=%d" %
        (nfiles, nfiles, plain_ms, plain_ms / max(1, nfiles), nfuncs, dup, undef, badt))
    if dup or undef or badt:
        say("[2] use-def/CFG 自检未过（dup_def/undef_use/bad_target 应全 0）")
        return 1

    # ── [3] 编译版 pa_irframe parse -> emit + 计时 ──
    compiled_ok = 1
    rt_s = 0.0
    rw_s = 0.0
    if not a.no_compiled:
        exe = build_irframe(stage0, work)
        if exe is None:
            return 2
        rc, rt, err, cbad, rt_s, rw_s = compiled_roundtrip(exe, ir_files, work, a.reps)
        if rc != 0:
            say("[3] 编译版 pa_irframe: FAIL rc=%d %s" % (rc, err.decode("utf-8", "replace")[:500]))
            for b in cbad[:10]:
                say("    %s %s" % b)
            return 1
        if cbad:
            say("[3] 编译版 pa_irframe: FAIL %d/%d EMIT-DIFF" % (len(cbad), len(ir_files)))
            for b in cbad[:10]:
                say("    %s %s" % b)
            return 1
        net = rt_s - rw_s
        say("[3] 编译版 pa_irframe parse->emit: %d/%d 逐字节相同；墙钟 rt=%.2fs rw(I/O 基线)=%.2fs "
            "net=%.2fs（%.2fms/例；best of %d）" %
            (len(ir_files), len(ir_files), rt_s, rw_s, net, net * 1000.0 / max(1, len(ir_files)), a.reps))

    # ── [4] pa canonical 中间 IR：== stage0 IR 且可 parse->emit ──
    pa_exe = None
    pa_irs = {}
    if not a.no_pa:
        pa_exe = build_pa(stage0, work)
        if pa_exe is None:
            return 2
        pa_out = os.path.join(work, "pa_canonical")
        res = pa_canonical_ir(pa_exe, cases, pa_out, a.jobs)
        pa_bad = [(n, e) for (n, _p, rc, e) in res if rc != 0]
        if pa_bad:
            say("[4] pa canonical: FAIL %d/%d" % (len(pa_bad), len(res)))
            for n, e in pa_bad[:10]:
                say("    %s %s" % (n, e))
            return 1
        ir_diff = []
        for (n, p, _rc, _e) in res:
            pa_irs[n] = p
            if read_bytes(p) != read_bytes(stage0_irs[n]):
                ir_diff.append(n)
        if ir_diff:
            say("[4] pa canonical IR != stage0 ir -O0：%d/%d 差异" % (len(ir_diff), len(res)))
            for n in ir_diff[:10]:
                say("    %s" % n)
            return 1
        pa_ir_files = [pa_irs[k] for k in sorted(pa_irs)]
        if not a.no_compiled:
            rc, rt, err, cbad, rt_s2, rw_s2 = compiled_roundtrip(
                exe, pa_ir_files, os.path.join(work, "pa_compiled_out"), a.reps)
            if rc != 0 or cbad:
                say("[4] pa 自己发射的中间 IR parse->emit: FAIL rc=%d bad=%d" % (rc, len(cbad)))
                return 1
        say("[4] pa canonical IR == stage0 ir -O0: %d/%d；pa 中间 IR parse->emit: %d/%d 逐字节" %
            (len(res), len(res), len(pa_ir_files), len(pa_ir_files)))
        # ── [5] opt_fold 迁移口径（可选）──
        if a.opt_ab:
            ns2 = exec_ir_modules([os.path.join(ROOT, "selfhost", "ir_model.py"),
                                   os.path.join(ROOT, "selfhost", "opt_fold.py")])
            case_by_name = {}
            for src in cases:
                case_by_name[os.path.splitext(os.path.basename(src))[0]] = src
            obad, stats, bl, ol, bi, oi = opt_migration_check(
                ns2, pa_exe, pa_irs, stage0_irs, case_by_name,
                os.path.join(work, "pa_opt"), a.jobs)
            if obad:
                say("[5] opt_fold 迁移: FAIL %d/%d" % (len(obad), len(pa_irs)))
                for b in obad[:10]:
                    say("    %s %s" % b)
                return 1
            say("[5] opt_fold 迁移: plain Python 框架参考实现 == pa --opt=fold 的 IR %d/%d 逐字节；"
                "folded=%d branch=%d deleted=%d changed_funcs=%d；IR 行 %d->%d（%.2f%%）、"
                "指令行 %d->%d（%.2f%%）" %
                (len(pa_irs), len(pa_irs), stats[0], stats[1], stats[2], stats[3],
                 bl, ol, 100.0 * (bl - ol) / max(1, bl), bi, oi, 100.0 * (bi - oi) / max(1, bi)))

    say("RESULT: PASS（%d 例 canonical IR parse->emit 逐字节；criterion：parse->emit == 原文）" % len(ir_files))
    if not a.keep and not a.work:
        subprocess.run(["rm", "-rf", work])
    else:
        say("[keep] work=%s" % work)
    return 0


if __name__ == "__main__":
    sys.exit(main())
