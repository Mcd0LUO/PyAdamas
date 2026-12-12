#!/usr/bin/env python3
"""tools/selfhost_strict_parity.py -- tests/strict 负例在 pa canonical 与 stage0 的行为 parity。

背景（R58 T-COV strict）：pa canonical 全链 = parser + lower + asm（不含 typecheck 段）。
tests/strict 的负例应被拒绝，但 stage0 的拒绝多数发生在 typecheck 期——canonical 路径
如果漏掉这些检查，就会 fail-open（静默降级成 0/丢参）。本工具把「pa canonical 的
接受/拒绝 + 首错文本」与 stage0 逐例对比，量化 fail-closed 面：

  DANGER      stage0 拒绝、pa 接受            —— fail-open，最危险（静默错值）
  OVER_REJECT stage0 接受、pa 拒绝            —— 缺口/误杀（canonical 子集不足）
  MSG_DIFF    双方都拒绝，但 pa 首错文本不含用例首行 '# expect: ...' —— 已 fail-closed，
              首错口径与 stage0 不同（缺口，非危险）
  OK          双方都拒绝且 pa 首错文本命中 expect —— 完全 parity

口径：
  * gold = stage0 'build -o <bin> <case>'（tests/run_tests.sh 的 strict 口径：报任何
    错误即 PASS；期望文本取用例首行 '# expect: ...'）；
  * ours = pa_compiler '<case> <out.s> --mode=canonical'（退出码 + stderr 首条有效行）。

用法：
  python3 tools/selfhost_strict_parity.py [--stage0 PATH] [--pa-compiler PATH]
      [--build] [--work DIR] [--json FILE] [--jobs N] [--strict-msg] [--verbose]

  --build         强制现场构建 pa_compiler（manifest --emit compiler -> stage0 build -O2，约 10s）
  --pa-compiler   复用已有 pa_compiler（缺省时自动构建到 --work）
  --strict-msg    MSG_DIFF 也判失败（默认只要求无 DANGER/OVER_REJECT）
  --json FILE     写逐例结果（供 before/after 对比）

退出码：0 = 无 DANGER 且无 OVER_REJECT（--strict-msg 时还要求无 MSG_DIFF）；
        1 = 有行为不一致（默认 = 有 DANGER 或 OVER_REJECT）；
        2 = 环境问题（stage0/rt.o 缺失、pa_compiler 构建失败）。
"""
import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STRICT_DIR = os.path.join(ROOT, "tests", "strict")
NL = chr(10)


def first_line(text):
    for ln in text.split(NL):
        s = ln.strip()
        if not s or s.startswith("stats "):
            continue
        return s
    return ""


def run(args, timeout=300):
    t0 = time.time()
    p = subprocess.run(args, capture_output=True, timeout=timeout)
    return dict(rc=p.returncode,
                out=p.stdout.decode("utf-8", "replace"),
                err=p.stderr.decode("utf-8", "replace"),
                ms=int((time.time() - t0) * 1000))


def resolve_stage0(arg):
    for cand in (arg, os.environ.get("PYADAMAS_STAGE0", ""),
                 os.path.join(ROOT, "build", "lead", "pyadamas")):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return os.path.abspath(cand)
    return ""


def build_pa_compiler(stage0, work):
    """按 tools/selfhost_manifest.py 的显式顺序拼 canonical 编译器并用 stage0 构建。"""
    src = os.path.join(work, "pa_compiler_src.py")
    exe = os.path.join(work, "pa_compiler")
    with open(src, "wb") as f:
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "selfhost_manifest.py"),
                            "--emit", "compiler"], stdout=f, stderr=subprocess.PIPE)
    if p.returncode != 0:
        sys.stderr.write("selfhost_strict_parity: manifest --emit compiler failed: " +
                         p.stderr.decode("utf-8", "replace")[:400] + NL)
        return ""
    r = run([stage0, "build", "-O2", "-o", exe, src], timeout=900)
    if r["rc"] != 0 or not os.path.isfile(exe):
        sys.stderr.write("selfhost_strict_parity: pa_compiler build failed: " +
                         first_line(r["err"]) + NL)
        return ""
    return exe


def expect_text(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        head = f.readline().rstrip(NL)
    if head.startswith("# expect: "):
        return head[len("# expect: "):]
    return ""


def classify(gold_rc, ours_rc, ours_first, want):
    if gold_rc != 0 and ours_rc == 0:
        return "DANGER"
    if gold_rc == 0 and ours_rc != 0:
        return "OVER_REJECT"
    if gold_rc != 0 and ours_rc != 0:
        if want and want in ours_first:
            return "OK"
        return "MSG_DIFF"
    return "OK"


def main(argv):
    ap = argparse.ArgumentParser(description="tests/strict 负例：pa canonical vs stage0 parity")
    ap.add_argument("--stage0", default="", help="stage0 编译器（默认 PYADAMAS_STAGE0 / build/lead/pyadamas）")
    ap.add_argument("--pa-compiler", default="", help="复用已有 pa_compiler（缺省现场构建到 --work）")
    ap.add_argument("--build", action="store_true", help="强制现场构建 pa_compiler")
    ap.add_argument("--work", default="", help="工作目录（默认 mktemp；构建产物/中间 .s 落在里面）")
    ap.add_argument("--json", default="", help="把逐例结果写成 JSON")
    ap.add_argument("--jobs", type=int, default=8, help="并发数（默认 8）")
    ap.add_argument("--strict-msg", action="store_true", help="首错文本不匹配（MSG_DIFF）也判失败")
    ap.add_argument("--verbose", action="store_true", help="打印非 OK 用例的 stage0/pa 首错")
    args = ap.parse_args(argv)

    stage0 = resolve_stage0(args.stage0)
    if not stage0:
        sys.stderr.write("selfhost_strict_parity: stage0 not found（--stage0 / PYADAMAS_STAGE0）" + NL)
        return 2
    work = args.work or tempfile.mkdtemp(prefix="strict-parity-")
    os.makedirs(work, exist_ok=True)
    pa = args.pa_compiler
    if args.build or not pa:
        pa = build_pa_compiler(stage0, work)
        if not pa:
            return 2
    if not (os.path.isfile(pa) and os.access(pa, os.X_OK)):
        sys.stderr.write("selfhost_strict_parity: pa_compiler not executable: " + pa + NL)
        return 2
    cases = sorted(f for f in os.listdir(STRICT_DIR) if f.endswith(".py"))
    if not cases:
        sys.stderr.write("selfhost_strict_parity: no cases in " + STRICT_DIR + NL)
        return 2

    def one(name):
        path = os.path.join(STRICT_DIR, name)
        want = expect_text(path)
        g = run([stage0, "build", "-o", os.path.join(work, name + ".bin"), path])
        o = run([pa, path, os.path.join(work, name + ".s"), "--mode=canonical"])
        gfirst = first_line(g["err"])
        ofirst = first_line(o["err"])
        return dict(file=name, want=want,
                    gold_rc=g["rc"], gold_first=gfirst,
                    ours_rc=o["rc"], ours_first=ofirst,
                    kind=classify(g["rc"], o["rc"], ofirst, want))

    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        for row in ex.map(one, cases):
            rows.append(row)
    rows.sort(key=lambda r: r["file"])

    counts = dict(total=len(rows), OK=0, MSG_DIFF=0, DANGER=0, OVER_REJECT=0)
    for r in rows:
        counts[r["kind"]] += 1
    behavioral = counts["OK"] + counts["MSG_DIFF"]
    counts["behavioral_parity"] = behavioral
    counts["behavioral_rate"] = round(behavioral * 100.0 / counts["total"], 1) if counts["total"] else 0.0
    counts["msg_parity"] = counts["OK"]
    counts["msg_rate"] = round(counts["OK"] * 100.0 / counts["total"], 1) if counts["total"] else 0.0

    for r in rows:
        print("  %-40s stage0=%-3s pa=%-3s %s" % (
            r["file"], "REJ" if r["gold_rc"] != 0 else "OK",
            "REJ" if r["ours_rc"] != 0 else "OK", r["kind"]))
        if args.verbose and r["kind"] != "OK":
            print("      want : " + r["want"])
            print("      gold : " + r["gold_first"])
            print("      ours : " + r["ours_first"])
    print("")
    print("strict parity: total=%d OK=%d MSG_DIFF=%d DANGER=%d OVER_REJECT=%d"
          " behavioral=%d/%d (%.1f%%) msg=%d/%d (%.1f%%)" % (
              counts["total"], counts["OK"], counts["MSG_DIFF"], counts["DANGER"],
              counts["OVER_REJECT"], counts["behavioral_parity"], counts["total"],
              counts["behavioral_rate"], counts["msg_parity"], counts["total"],
              counts["msg_rate"]))
    if counts["DANGER"] or counts["OVER_REJECT"]:
        print("  fail-closed 面未达标：DANGER=%d OVER_REJECT=%d" %
              (counts["DANGER"], counts["OVER_REJECT"]))
    elif counts["MSG_DIFF"]:
        print("  fail-closed 达标；首错文本仍与 stage0 不一致 %d 例（--strict-msg 可卡）" %
              counts["MSG_DIFF"])
    else:
        print("  fail-closed + 首错文本全部一致")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(dict(schema="selfhost-strict-parity/1",
                           generated_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                           stage0=stage0, pa_compiler=os.path.abspath(pa),
                           counts=counts, cases=rows), f, indent=1, ensure_ascii=False)
            f.write(NL)
        print("  json: " + args.json)

    if counts["DANGER"] or counts["OVER_REJECT"]:
        return 1
    if args.strict_msg and counts["MSG_DIFF"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
