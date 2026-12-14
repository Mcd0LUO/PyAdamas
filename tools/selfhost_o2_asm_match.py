#!/usr/bin/env python3
"""tools/selfhost_o2_asm_match.py —— M4 口径：pa -O2 asm 与 stage0 -O2 asm 逐字节匹配率（R62）。

判据（docs/arch/140-r61-m4-ra.md / 145-r62-m4-layout.md 的测量口径）：
  对 tests/compiler/asm_cases 的每个用例，
    stage0: <stage0> asm -O2 <abs case>  → 参考 .s
    pa:     <pa> <abs case> <out.s> --mode=canonical --opt-level=2
  两侧都在 contract env（canonical -O0 简化开关，见 tools/selfhost_optpipe_check.py
  的 SIMPLIFY_ENV）+ PYADAMAS_STDLIB 下运行；.s 逐字节相同 = 命中。

  pa = tools/selfhost_manifest.py --emit compiler 拼合源经 stage0 build -O1 构建
  （--pa 可直接复用已构建二进制）。stage0 参考产物缓存在 --work 下；换 stage0 时
  用 --refresh 重建缓存。

用法：
  python3 tools/selfhost_o2_asm_match.py                  # 全量 572 例（默认）
  python3 tools/selfhost_o2_asm_match.py --list           # 额外的失配用例名
  python3 tools/selfhost_o2_asm_match.py --diff <case>    # 单例 unified diff（case 名或路径）
  python3 tools/selfhost_o2_asm_match.py --as             # 逐例 GNU as --64 可汇编校验
  python3 tools/selfhost_o2_asm_match.py --require 286    # 低于阈值退出码 1（CI/轨验收）
公共参数：--stage0 PATH --pa PATH --work DIR --jobs N --cases DIR --refresh --json PATH
退出码：0 = 测量完成；1 = --require 未达标或 --as 有失败；2 = 环境/构建错误。
"""

import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NL = chr(10)

# canonical -O0 契约 env（与 tools/selfhost_optpipe_check.py 的 SIMPLIFY_ENV 同集；M4 沿用）。
CONTRACT_ENV = {
    'PYADAMAS_NO_RA': '1', 'PYADAMAS_FWD_TEMP': '0', 'PYADAMAS_SLOT_FWD': '0',
    'PYADAMAS_FWD_GLOBAL': '0', 'PYADAMAS_CALL_LEA': '0', 'PYADAMAS_INT_TESTFUSE': '0',
    'PYADAMAS_STG_FWD': '0', 'PYADAMAS_LEN_CMP': '0', 'PYADAMAS_IDX_FAST': '0',
    'PYADAMAS_RA_SLOTALIAS': '0', 'PYADAMAS_EXIT_DEC_ELIDE': '0',
    'PYADAMAS_STR_INT_INLINE': '1', 'PYADAMAS_I2S_RANGE': '0', 'PYADAMAS_TYPE_TAGS': '0',
}


def say(msg=""):
    sys.stdout.write(str(msg) + NL)
    sys.stdout.flush()


def clean_env():
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("PYADAMAS_"):
            del env[k]
    env["PYADAMAS_STDLIB"] = os.path.join(ROOT, "stdlib")
    return env


def contract_env():
    env = clean_env()
    env.update(CONTRACT_ENV)
    return env


def run(cmd, timeout=300):
    try:
        return subprocess.run(cmd, capture_output=True, env=contract_env(), timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(cmd, 124, b"", str(e).encode())


def first_line(data):
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data)
    for ln in text.splitlines():
        if ln.strip():
            return ln.strip()
    return ""


def resolve_stage0(arg):
    cand = [arg if arg else os.environ.get("PYADAMAS_STAGE0", ""),
            os.path.join(ROOT, "build", "stage0", "pyadamas"),
            os.path.join(ROOT, "build", "lead", "pyadamas")]
    for c in cand:
        if c and os.access(c, os.X_OK):
            return os.path.abspath(c)
    return ""


def build_pa(stage0, work):
    bin_dir = os.path.join(work, "bin")
    os.makedirs(bin_dir, exist_ok=True)
    src = os.path.join(work, "pa_compiler_src.py")
    mf = os.path.join(ROOT, "tools", "selfhost_manifest.py")
    p = subprocess.run([sys.executable, mf, "--emit", "compiler", "--abi-dir", work], capture_output=True, cwd=ROOT)
    if p.returncode != 0:
        say("[build] selfhost_manifest --emit compiler 失败")
        say(first_line(p.stderr))
        return ""
    with open(src, "wb") as f:
        f.write(p.stdout)
    exe = os.path.join(bin_dir, "pa")
    q = run([stage0, "build", "-O1", "-o", exe, src], timeout=900)
    if q.returncode != 0:
        say("[build] pa_compiler 构建失败 rc=" + str(q.returncode))
        say(first_line(q.stderr))
        return ""
    say("[build] pa = " + exe + "（manifest --emit compiler；stage0=" + stage0 + "）")
    return exe


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage0", default="")
    ap.add_argument("--pa", default="")
    ap.add_argument("--work", default="/tmp/selfhost-o2-asm-match")
    ap.add_argument("--cases", default=os.path.join(ROOT, "tests", "compiler", "asm_cases"))
    ap.add_argument("--jobs", type=int, default=16)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--diff", default="")
    ap.add_argument("--as", dest="as_check", action="store_true")
    ap.add_argument("--require", type=int, default=-1)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    stage0 = resolve_stage0(args.stage0)
    if not stage0:
        say("找不到 stage0 编译器（--stage0 / PYADAMAS_STAGE0 / build/stage0 / build/lead）")
        return 2
    cases_dir = os.path.abspath(args.cases)
    if not os.path.isdir(cases_dir):
        say("cases 目录不存在：" + cases_dir)
        return 2
    cases = sorted(f for f in os.listdir(cases_dir) if f.endswith(".py"))
    work = os.path.abspath(args.work)
    ref_dir = os.path.join(work, "ref")
    out_dir = os.path.join(work, "out")
    os.makedirs(ref_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)

    pa = os.path.abspath(args.pa) if args.pa else build_pa(stage0, work)
    if not pa:
        return 2

    def ref_path(stem):
        return os.path.join(ref_dir, stem + ".s")

    def ensure_ref(case, stem):
        p = ref_path(stem)
        if os.path.exists(p) and os.path.getsize(p) > 0 and not args.refresh:
            return None
        r = run([stage0, "asm", "-O2", os.path.join(cases_dir, case)])
        if r.returncode != 0:
            return first_line(r.stderr) or "rc=" + str(r.returncode)
        with open(p, "wb") as f:
            f.write(r.stdout)
        return None

    failures = []

    def one(case):
        stem = case[:-3]
        err = ensure_ref(case, stem)
        if err:
            return (case, "REF_FAIL", err)
        out = os.path.join(out_dir, stem + ".s")
        for stale in (out, out + ".ir"):
            if os.path.exists(stale):
                os.remove(stale)
        r = run([pa, os.path.join(cases_dir, case), out, "--mode=canonical", "--opt-level=2"])
        if r.returncode != 0:
            return (case, "PA_FAIL", first_line(r.stderr) or "rc=" + str(r.returncode))
        with open(ref_path(stem), "rb") as f:
            ref = f.read()
        with open(out, "rb") as f:
            got = f.read()
        if ref != got:
            return (case, "DIFF", str(len(ref)) + "/" + str(len(got)))
        if args.as_check:
            a = subprocess.run(["as", "--64", "-o", os.devnull, out], capture_output=True)
            if a.returncode != 0:
                return (case, "AS_FAIL", first_line(a.stderr))
        return (case, "SAME", "")

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        rows = list(ex.map(one, cases))
    n = len(rows)
    same = [r for r in rows if r[1] == "SAME"]
    diff = [r for r in rows if r[1] == "DIFF"]
    other = [r for r in rows if r[1] not in ("SAME", "DIFF")]
    pct = 100.0 * len(same) / n if n else 0.0
    say("M4 口径：pa -O2 asm == stage0 -O2 asm  %d/%d（%.1f%%）" % (len(same), n, pct))
    if diff:
        say("失配 %d 例%s" % (len(diff), "；" + " ".join(r[0] for r in diff) if args.list else ""))
    if other:
        say("运行失败 %d 例：" % len(other))
        for r in other[:20]:
            say("  " + r[0] + " " + r[1] + " " + r[2])
    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        payload = {"stage0": stage0, "pa": pa, "cases": n, "same": len(same),
                   "pct": pct, "diff": [r[0] for r in diff],
                   "failed": [[r[0], r[1], r[2]] for r in other]}
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
            f.write(NL)
        say("JSON 已写 " + os.path.abspath(args.json))
    if args.diff:
        target = os.path.basename(args.diff)
        if not target.endswith(".py"):
            target = target + ".py"
        stem = target[:-3]
        a = ref_path(stem)
        b = os.path.join(out_dir, stem + ".s")
        if not os.path.exists(a) or not os.path.exists(b):
            say("--diff: 缺少参考/产物（先跑一次全量测量）：" + stem)
            return 2
        import difflib
        al = open(a, encoding="utf-8", errors="replace").read().splitlines()
        bl = open(b, encoding="utf-8", errors="replace").read().splitlines()
        for ln in list(difflib.unified_diff(al, bl, "stage0", "pa", lineterm=""))[:400]:
            say(ln)
    code = 0
    if args.as_check and other:
        code = 1
    if args.require >= 0 and len(same) < args.require:
        say("--require %d 未达标（实测 %d）" % (args.require, len(same)))
        code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
