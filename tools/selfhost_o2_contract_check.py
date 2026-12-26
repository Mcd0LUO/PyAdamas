#!/usr/bin/env python3
"""tools/selfhost_o2_contract_check.py -- pa -O2 emit-level CLI contract check.

Background and criteria in historical design notes (contract) and historical design notes sec 4 B1 (blocker):
  * --emit-level=o0 = explicit current behavior (-O0 emit), must match no-flag output byte-for-byte;
  * --emit-level=o2 = -O2 emit level (not yet reached): must fail closed (rc=3, stderr contains
    not ready, no .s produced), never silently ignored (the old L5 driver silently swallowed
    extra args);
  * unknown --emit-level value / unknown flag = rc=2 (usage/unknown), never rc=0;
  * both entry points covered: high-level mode pa canonical <src> <out> and legacy-style
    pa <src> <out> --mode=canonical (the surface bfp2/harness actually calls).
Uses the pa binary read-only; does not modify selfhost or compiler sources.

Usage:
  python3 tools/selfhost_o2_contract_check.py --pa /path/pa_bin [--src case.py]
Exit code: 0 = all contract checks PASS; 1 = some FAIL; 2 = environment error.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOT_READY = "not ready"
DEFAULT_SRC = os.path.join(ROOT, "tests", "compiler", "asm_cases", "while_sum.py")


def say(msg=""):
    sys.stdout.write(str(msg) + chr(10))
    sys.stdout.flush()


def clean_env():
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("PYADAMAS_"):
            del env[k]
    return env


def run(cmd, timeout=300):
    t0 = time.perf_counter_ns()
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, env=clean_env())
        rc, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        rc, out, err = 124, b"", b"timeout"
    except FileNotFoundError as e:
        rc, out, err = 127, b"", str(e).encode("utf-8", "replace")
    return rc, out, err, (time.perf_counter_ns() - t0) // 1000000


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def one(pa, tmp, name, args, want_rc, base=None, want_not_ready=False, want_no_out=False):
    """Run one pa invocation and judge it. {out} in args is replaced."""
    out = os.path.join(tmp, name + ".s")
    for stale in (out, out + ".ir"):
        if os.path.exists(stale):
            os.remove(stale)
    argv = [pa] + [a.replace("{out}", out) for a in args]
    rc, _out, err, ms = run(argv)
    stderr = err.decode("utf-8", "replace")
    detail = []
    ok = True
    if rc != want_rc:
        ok = False
        detail.append("rc=" + str(rc) + " want=" + str(want_rc))
    if want_not_ready and NOT_READY not in stderr:
        ok = False
        detail.append("stderr 缺 not ready")
    if want_no_out and os.path.exists(out) and os.path.getsize(out) > 0:
        ok = False
        detail.append("产生非空产物（fail-closed 被破坏）")
    if base is not None:
        if not os.path.exists(out):
            ok = False
            detail.append("无产物")
        elif read_bytes(out) != read_bytes(base):
            ok = False
            detail.append("与基线不逐字节相同")
    first_err = stderr.strip().split(chr(10))[0] if stderr.strip() else ""
    return dict(ok=ok, detail="; ".join(detail), rc=rc, stderr=first_err, ms=ms)


def main():
    ap = argparse.ArgumentParser(description="pa --emit-level CLI 契约检查（R57）")
    ap.add_argument("--pa", required=True, help="pa 二进制（stage0 -O2 构建的 L5，例如 <work>/bin/pa_bin）")
    ap.add_argument("--src", default=DEFAULT_SRC, help="契约语料（默认 " + DEFAULT_SRC + "）")
    ap.add_argument("--json", default=None, help="JSON 结果路径")
    args = ap.parse_args()
    pa = os.path.abspath(args.pa)
    src = os.path.abspath(args.src)
    if not (os.path.isfile(pa) and os.access(pa, os.X_OK)):
        say("contract: pa binary not found: " + pa)
        return 2
    if not os.path.isfile(src):
        say("contract: src not found: " + src)
        return 2
    tmp = tempfile.mkdtemp(prefix="pa-o2-contract.")
    say("== pa -O2 发射档 CLI 契约（M3 前置）==")
    say("  pa : " + pa)
    say("  src: " + os.path.relpath(src, ROOT))
    rows = []
    base = os.path.join(tmp, "base.s")
    rc0, _o, err0, ms0 = run([pa, "canonical", src, base])
    if rc0 != 0 or not os.path.exists(base):
        say("  FAIL 基线（高层面 canonical）rc=" + str(rc0) + " "
            + err0.decode("utf-8", "replace")[:200])
        return 2
    rows.append(dict(id="baseline.hl", ok=True, detail="rc=0 byte-equal", rc=rc0, ms=ms0))
    rows.append(dict(id="hl.emit_o0_equal", **one(pa, tmp, "hl_o0",
        ["canonical", src, "{out}", "--emit-level=o0"], 0, base=base)))
    rows.append(dict(id="hl.emit_o2_fail_closed", **one(pa, tmp, "hl_o2",
        ["canonical", src, "{out}", "--emit-level=o2"], 3, want_not_ready=True, want_no_out=True)))
    for bad in ("o1", "O2", "fast", ""):
        rows.append(dict(id="hl.emit_level_bad[" + (bad or "empty") + "]", **one(pa, tmp,
            "hl_bad_" + (bad or "empty"),
            ["canonical", src, "{out}", "--emit-level=" + bad], 2)))
    rows.append(dict(id="hl.unknown_flag", **one(pa, tmp, "hl_unknown",
        ["canonical", src, "{out}", "--frobnicate"], 2)))
    rows.append(dict(id="fb.emit_o0_equal", **one(pa, tmp, "fb_o0",
        [src, "{out}", "--mode=canonical", "--emit-level=o0"], 0, base=base)))
    rows.append(dict(id="fb.emit_o2_fail_closed", **one(pa, tmp, "fb_o2",
        [src, "{out}", "--mode=canonical", "--emit-level=o2"], 3,
        want_not_ready=True, want_no_out=True)))
    rows.append(dict(id="fb.unknown_flag", **one(pa, tmp, "fb_unknown",
        [src, "{out}", "--mode=canonical", "--frobnicate"], 2)))
    rc, _out, err, _ms = run([pa, "ir", src, "--emit-level=o2"])
    ok = (rc == 3 and NOT_READY in err.decode("utf-8", "replace"))
    rows.append(dict(id="ir.emit_o2_fail_closed", ok=ok,
                     detail=("rc=3 + not ready" if ok else "rc=" + str(rc)), rc=rc))
    rc, out, _err, _ms = run([pa, "ir", src, "--emit-level=o0"])
    rc_base, out_base, _e, _m = run([pa, "ir", src])
    ok = (rc == 0 and out == out_base)
    rows.append(dict(id="ir.emit_o0_equal", ok=ok,
                     detail=("rc=0 byte-equal" if ok else "rc=" + str(rc)), rc=rc))
    n_ok = 0
    for r in rows:
        if r.get("ok"):
            n_ok += 1
        say("  " + ("PASS " if r.get("ok") else "FAIL ") + r["id"].ljust(30) + " "
            + str(r.get("detail", "")))
    say("  契约: " + str(n_ok) + "/" + str(len(rows)) + " PASS")
    doc = dict(schema="r57-pa-o2-contract/1",
               generated_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               root=ROOT, pa=pa, src=os.path.relpath(src, ROOT),
               rows=rows, passed=n_ok, total=len(rows))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=1, ensure_ascii=False)
            f.write(chr(10))
        say("  [json] " + args.json)
    return 0 if n_ok == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
