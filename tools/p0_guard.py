#!/usr/bin/env python3
"""tools/p0_guard.py -- regression guard for 17 P0 correctness blind spots

Background: docs/arch/165-r72-fallback-matrix.md section 4 (17 P0 cases: pa accepts and runs, but
stdout+rc differs from the reference compiler) + section 5 (5 more pa -O2 cases). These 17/20 cases
fall on the "self-hosted accept and run" path, where **automatic fallback by definition does not
trigger** -- so a separate behavioral diff is required to pin the "known wrong-value list of direct
pa compilation" as a baseline: the list may only shrink, any addition fails.

This tool is read-only analysis: it does not change compiler behavior, only builds+runs cases and
compares stdout+rc.

Usage:
  python3 tools/p0_guard.py check   [options]   # regression guard (optional checkall T4 gate)
  python3 tools/p0_guard.py direct  [options]   # run only direct self-hosted compile, print known wrong-value list
  python3 tools/p0_guard.py wrapper [options]   # run only wrapper fallback equivalence
  python3 tools/p0_guard.py list                # list cases and attributions
  python3 tools/p0_guard.py selftest            # offline self-check of first-diff/expect parsing

Options:
  --stage0 PATH   reference compiler (default $PYADAMAS_STAGE0 / build/lead/pyadamas)
  --seed PATH     self-hosted seed binary (default auto-discover build/selfhost-switch/... /
                  build/seed/seed / build/checkall/p0-guard/seed/seed)
  --rt-o PATH     rt.o for linking self-hosted output (default same dir as seed/reference)
  --opt {0,2}     optimization level (default 0)
  --only GLOB     run only cases whose filename matches (default all)
  --verbose       print per-case execution details
  --json PATH     write result JSON
  --dump-known    in direct mode, print the known wrong-value baseline table pasteable back into this file

check criteria (per case):
  1) reference: `reference build -O<N>` output stdout+rc matches the case's embedded `# --- expect ---`
     byte-for-byte (= case passes on the reference compiler; same behavior as run_tests);
  2) wrapper: `tools/pyadamas_selfhost.sh build` (self-host first, fall back to the old compiler on
     failure/inequivalence) output stdout+rc equals the reference (PA automatic fallback);
  3) direct: seed canonical .s + cc(rt.o) output compared against the reference. Equal = that P0 class
     is fixed (list shrinks, prints FIXED); unequal but matching KNOWN_DIRECT_BAD baseline = KNOWN
     (known blind spot, not a failure); neither equal nor in baseline = FAIL (baseline drift, review).
  type-tags directive cases (contract_mask): the wrapper's equivalence gate compares asm under the
  TYPE_TAGS=0 contract; without isinstance in source it does not enable tags on demand -> **no fallback**
  (KNOWN_NO_FALLBACK); these cases only assert wrapper == direct (i.e. equally wrong) and count as
  non-fallback entries.

Exit codes: 0 = all PASS/KNOWN; 1 = any FAIL; 2 = environment/argument error.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

VERBOSE = False

ROOT = Path(__file__).resolve().parent.parent
CASE_DIR = ROOT / "tests" / "run"
SELFHOST_WRAPPER = ROOT / "tools" / "pyadamas_selfhost.sh"

EXPECT_MARK = "# --- expect ---"

# Case table. fallback=False means the wrapper is known not to fall back (contract_mask / type-tags directives).
CASES = [
    {
        "file": "for_rebind_float_annotation.py",
        "p0": "P0-1",
        "area": "显式标注的 for 目标重绑定丢标注（lowering_divergence）",
        "fallback": True,
    },
    {
        "file": "nested_list_literal_eq.py",
        "p0": "P0-2",
        "area": "函数内嵌套 list 字面量判等退化为浅比较（lowering_divergence）",
        "fallback": True,
    },
    {
        "file": "mixed_list_nan_identity.py",
        "p0": "P0-3",
        "area": "异构 list 字面量推窄 + NaN 同一性（lowering_divergence）",
        "fallback": True,
    },
    {
        "file": "isinstance_object_value.py",
        "p0": "P0-4",
        "area": "isinstance 对 object/unknown 值静默恒 False（contract_mask）",
        "fallback": True,
    },
    {
        "file": "class_decorator_name.py",
        "p0": "P0-#1",
        "area": "类装饰器返回值降级成 None（139 同族，lowering）",
        "fallback": True,
    },
    {
        "file": "type_tags_repr_unknown.py",
        "p0": "P0-#6",
        "area": "repr(unknown) 按类型码分派（329 同族，contract_mask）",
        # The equivalence gate now triggers fallback on type-tags cases (gate pins TYPE_TAGS=0 via env -i,
        # self-hosted asm differs -> fall back to the reference); the baseline tree (seed edacbf0d) measures the same,
        # so assert wrapper == reference as "fallback-capable".
        "fallback": True,
    },
    {
        "file": "type_tags_rc_object.py",
        "p0": "P0-#7",
        "area": "unknown 形参/返回值的容器标签（331 同族，contract_mask）",
        "fallback": True,
    },
    {
        "file": "bytes_methods_edge.py",
        "p0": "P0-O2",
        "area": "bytes.isascii/rindex（-O2 档新增，§5）",
        "fallback": True,
    },
    {
        "file": "float_methods_hex_isinteger.py",
        "p0": "P0-O2",
        "area": "float.hex/is_integer + int.to_bytes（-O2 档新增，§5）",
        "fallback": True,
    },
    {
        "file": "nonneg_divmod_small.py",
        "p0": "P0-O2",
        "area": "非负 div/mod 无符号魔数路径（-O2 档新增，§5）",
        "fallback": True,
    },
    {
        "file": "list_self_ref_rc.py",
        "p0": "P0-#3/#8",
        "area": "自环列表/别名/clear 的 RC 与析构（204/487 同族）",
        "fallback": True,
    },
]

# Direct self-hosted compile (seed canonical + cc) known wrong-value baseline: (file, opt) -> (rc, stdout).
# Generated by `python3 tools/p0_guard.py direct --dump-known --opt 0` / `--opt 2`.
# Baseline semantics: direct output **differs** from the reference and matches the table = KNOWN (known blind spot);
# if direct output changes (still differs) = FAIL (review for a new P0); if it becomes equal = FIXED (list shrinks).
KNOWN_DIRECT_BAD: dict[tuple[str, int], tuple[int, str]] = {}
KNOWN_DIRECT_BAD.update({
    # Review (base edacbf0d seed and new L5 seed both run): 6 cases in the baseline table
    # were fixed by later commits (direct == reference), 2 more (class_decorator_name /
    # list_self_ref_rc) were fixed by P0-a; the list shrinks only, removing FIXED entries.
    # The -O2 level of mixed_list_nan_identity changed from "accepted but wrong" to fail-closed
    # reject (rc=2, asm.py -O2 does not model tagged elements), recorded as KNOWN per "reject = fallback, not silent wrong".
    # 2 type-tags directive cases: pa canonical does not model runtime tags (contract behavior), direct still emits
    # contract form (= known blind spot, baseline unchanged); the wrapper equivalence gate now triggers fallback ->
    # CASES.fallback=True asserts wrapper == reference.
    ("type_tags_repr_unknown.py", 0): (0, "0\n1\n0\n0\n2.5\n[1, 2]\n[]\n{1: 0, 2: 0}\n'xy'\n[1, 'a', 2.5]\n{'k': [1, 2]}\n"),
    ("type_tags_rc_object.py", 0): (0, "[7, 8]\n{9: 0}\n'q'\n"),
    ("mixed_list_nan_identity.py", 2): (2, ""),
    # -- -O2 level (--opt 2, 3 remaining of the 5 cases added in section 5) --
    ("type_tags_repr_unknown.py", 2): (0, "0\n1\n0\n0\n2.5\n[1, 2]\n[]\n{1: 0, 2: 0}\n'xy'\n[1, 'a', 2.5]\n{'k': [1, 2]}\n"),
    ("type_tags_rc_object.py", 2): (0, "[7, 8]\n{9: 0}\n'q'\n"),
    ("bytes_methods_edge.py", 2): (0, "True\nTrue\n4\n1\nValueError\n2 -1\n"),
    ("float_methods_hex_isinteger.py", 2): (0, "True False True\n0x1.0000000000000p+1\n-0x0.0p+0\n0x1.999999999999ap-4\nFalse\nFalse\n4\n"),
    ("nonneg_divmod_small.py", 2): (0, "loop 13218\nprop -13\nnegstart 70\nnegdiv -27\nvardiv 21\nimax 1 3074457345618258602 0 1317624576693539401\n"),
})


def first_diff(want: str, got: str):
    """Return (line number, want line, got line) or None; line number is 1-based, missing lines use <EOF>."""
    wl = want.splitlines()
    gl = got.splitlines()
    for i in range(max(len(wl), len(gl))):
        w = wl[i] if i < len(wl) else "<EOF>"
        g = gl[i] if i < len(gl) else "<EOF>"
        if w != g:
            return i + 1, w, g
    return None


def norm_rc(rc: int) -> int:
    """Normalize negative return codes (signals) to shell convention 128+sig for doc comparison."""
    return 128 - rc if rc < 0 else rc


def show_diff(want_rc: int, want: str, got_rc: int, got: str, tag: str = "") -> str:
    d = first_diff(want, got)
    bits = []
    if d:
        bits.append(f"首差 L{d[0]}: stage0={d[1]!r} vs {tag or 'target'}={d[2]!r}")
    if want_rc != got_rc:
        bits.append(f"rc: stage0={want_rc} vs {tag or 'target'}={got_rc}")
    return "；".join(bits) if bits else "stdout+rc 全等"


def parse_expect(path: Path) -> str | None:
    """Same behavior as tests/run_tests.sh: after the marker, strip leading '#' and one space per line."""
    lines = path.read_text(encoding="utf-8", errors="surrogateescape").splitlines(keepends=True)
    try:
        idx = next(i for i, ln in enumerate(lines) if ln.rstrip("\n") == EXPECT_MARK)
    except StopIteration:
        return None
    out = []
    for ln in lines[idx + 1:]:
        s = ln.rstrip("\n")
        if s.startswith("#"):
            s = s[1:]
        if s.startswith(" "):
            s = s[1:]
        out.append(s + "\n")
    return "".join(out)


def case_env(path: Path) -> dict[str, str]:
    """Case-level compile switches (currently only type-tags; other cases do not depend on switches)."""
    head = "".join(path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)[:8])
    env: dict[str, str] = {}
    if "# pyadamas: type-tags" in head:
        env["PYADAMAS_TYPE_TAGS"] = "1"
    if "# pyadamas: lang-gaps" in head:
        env["PYADAMAS_LANG_GAPS"] = "1"
    return env


def run_cmd(cmd, env_extra=None, timeout=300):
    env = os.environ.copy()
    env.setdefault("TMPDIR", str(ROOT / "build" / "tmp"))
    if env_extra:
        env.update(env_extra)
    if VERBOSE:
        print("    $ " + " ".join(str(c) for c in cmd), file=sys.stderr)
    p = subprocess.run(
        [str(c) for c in cmd],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
    )
    return norm_rc(p.returncode), p.stdout, p.stderr


def decode(b: bytes) -> str:
    return b.decode("utf-8", errors="backslashreplace")


def discover_seed(explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit).resolve()
        return p if p.exists() else None
    for cand in (
        os.environ.get("PYADAMAS_SELFHOST_BIN"),
        ROOT / "build" / "selfhost-switch" / "artifacts" / "bin" / "pyadamas-selfhost",
        ROOT / "build" / "selfhost-switch" / "current" / "bin" / "pyadamas-selfhost",
        ROOT / "build" / "seed" / "seed",
        ROOT / "build" / "checkall" / "p0-guard" / "seed" / "seed",
    ):
        if cand and Path(cand).exists():
            return Path(cand).resolve()
    return None


def discover_rt_o(explicit: str | None, seed: Path | None, stage0: Path) -> Path | None:
    if explicit:
        p = Path(explicit).resolve()
        return p if p.exists() else None
    for cand in (
        os.environ.get("PYADAMAS_RT_O"),
        (seed.parent / "rt.o") if seed else None,
        stage0.parent / "rt.o",
    ):
        if cand and Path(cand).exists():
            return Path(cand).resolve()
    return None


class LaneResult:
    def __init__(self, status, rc=0, stdout="", stderr="", note=""):
        self.status = status
        self.rc = rc
        self.stdout = stdout
        self.stderr = stderr
        self.note = note


def stage0_lane(case: Path, opt: int, stage0: Path, want: str, env_extra, workdir: Path) -> LaneResult:
    name = case.stem
    exe = workdir / f"{name}.s0.o{opt}"
    rc, so, se = run_cmd([stage0, "build", f"-O{opt}", "-o", exe, case], env_extra)
    if rc != 0 or not exe.exists():
        return LaneResult("FAIL", rc, decode(so), decode(se), note=f"stage0 build 失败: {decode(se)[:200]}")
    rc, so, se = run_cmd([exe], env_extra)
    got = decode(so)
    if want is None:
        return LaneResult("SKIP", rc, got, decode(se), note="缺 # --- expect --- 块")
    if got != want or rc != 0:
        return LaneResult("FAIL", rc, got, decode(se), note="stage0 输出与 expect 不符：" + show_diff(0, want, rc, got))
    return LaneResult("PASS", rc, got, decode(se))


def wrapper_lane(case: Path, opt: int, stage0: Path, seed: Path, rt_o: Path,
                 env_extra, workdir: Path) -> LaneResult:
    name = case.stem
    exe = workdir / f"{name}.wrap.o{opt}"
    env = dict(env_extra or {})
    env.update({
        "PYADAMAS_SELFHOST_BIN": str(seed),
        "PYADAMAS_STAGE0_BIN": str(stage0),
        "PYADAMAS_RT_O": str(rt_o),
    })
    rc, so, se = run_cmd(["bash", SELFHOST_WRAPPER, "build", f"-O{opt}", "-o", exe, case], env)
    if rc != 0 or not exe.exists():
        return LaneResult("FAIL", rc, decode(so), decode(se),
                          note="wrapper build 失败: " + decode(se).strip().splitlines()[-1][:200])
    build_se = decode(se)
    rc, so, se = run_cmd([exe], env_extra)
    fell = "自动回退" in build_se
    return LaneResult("PASS", rc, decode(so), build_se + decode(se),
                      note="自举回退 C++ stage0" if fell else "自举直用（未触发回退）")


def direct_lane(case: Path, opt: int, seed: Path, rt_o: Path, workdir: Path) -> LaneResult:
    name = case.stem
    asm = workdir / f"{name}.pa.o{opt}.s"
    exe = workdir / f"{name}.pa.o{opt}"
    extra = ["--opt-level=2"] if opt == 2 else []
    rc, so, se = run_cmd([seed, case, asm, "--mode=canonical", *extra])
    if rc != 0 or not asm.exists():
        return LaneResult("REJECT", rc, decode(so), decode(se), note="自举拒绝: " + decode(se).strip().splitlines()[-1][:200])
    rc, so, se = run_cmd(["cc", "-O0", "-o", exe, asm, rt_o, "-lm", "-lpthread", "-ldl"])
    if rc != 0 or not exe.exists():
        return LaneResult("CC_FAIL", rc, decode(so), decode(se), note="cc 失败: " + decode(se).strip().splitlines()[-1][:200])
    rc, so, se = run_cmd([exe])
    return LaneResult("PASS", rc, decode(so), decode(se))


def check_case(spec, opt, stage0, seed, rt_o, workdir):
    case = CASE_DIR / spec["file"]
    name = spec["file"]
    want = parse_expect(case)
    env_extra = case_env(case)
    row = {"file": name, "p0": spec["p0"], "area": spec["area"], "opt": opt,
           "fallback": spec["fallback"], "status": "SKIP", "lanes": {}, "diff": []}

    s0 = stage0_lane(case, opt, stage0, want, env_extra, workdir)
    row["lanes"]["stage0"] = {"status": s0.status, "rc": s0.rc, "note": s0.note}
    if s0.status != "PASS":
        row["status"] = "FAIL"
        row["diff"].append("stage0 基线失败：" + s0.note)
        return row

    known = KNOWN_DIRECT_BAD.get((name, opt))

    if spec["fallback"]:
        w = wrapper_lane(case, opt, stage0, seed, rt_o, env_extra, workdir)
        row["lanes"]["wrapper"] = {"status": w.status, "rc": w.rc, "note": w.note}
        if w.status != "PASS":
            row["status"] = "FAIL"
            row["diff"].append("wrapper build 失败：" + w.note)
            return row
        if w.rc != s0.rc or w.stdout != s0.stdout:
            row["status"] = "FAIL"
            row["diff"].append("wrapper 回退不等价：" + show_diff(s0.rc, s0.stdout, w.rc, w.stdout, "wrapper"))
            return row
    else:
        row["lanes"]["wrapper"] = {"status": "KNOWN_NO_FALLBACK"}

    d = direct_lane(case, opt, seed, rt_o, workdir)
    row["lanes"]["direct"] = {"status": d.status, "rc": d.rc,
                              "head": first_diff(s0.stdout, d.stdout)}
    if d.status in ("REJECT", "CC_FAIL"):
        # Reject/link failure is a "fallback-capable" path, not a silent wrong value; compare status text with the baseline.
        row["diff"].append(d.note)
        row["status"] = "KNOWN" if known is not None and known[0] == d.rc else "FAIL"
        if row["status"] == "FAIL":
            row["diff"].append(f"直编状态 {d.status} 不在基线（此前={known}）")
        return row

    if spec["fallback"] is False:
        # Known non-fallback: wrapper must match direct (equally wrong), no better and no worse.
        w = wrapper_lane(case, opt, stage0, seed, rt_o, env_extra, workdir)
        row["lanes"]["wrapper"] = {"status": w.status, "rc": w.rc,
                                   "note": "已知不回退；应与直编一致"}
        if w.status != "PASS" or w.rc != d.rc or w.stdout != d.stdout:
            row["status"] = "FAIL"
            row["diff"].append("KNOWN_NO_FALLBACK 用例的 wrapper 行为变化（应与直编一致）：" +
                               show_diff(d.rc, d.stdout, w.rc, w.stdout, "wrapper"))
            return row

    if d.rc == s0.rc and d.stdout == s0.stdout:
        if known is None:
            row["status"] = "PASS"
            row["diff"].append(f"-O{opt} 档直编与 stage0 全等（该档无此 P0）")
        else:
            row["status"] = "FIXED"
            row["diff"].append("直编已与 stage0 全等（P0 清单可缩小；请复核后更新基线）")
        return row
    if known is not None and (d.rc, d.stdout) == known:
        row["status"] = "KNOWN"
        row["diff"].append(show_diff(s0.rc, s0.stdout, d.rc, d.stdout, "pa直编"))
        return row
    row["status"] = "FAIL"
    if known is None:
        row["diff"].append("新的直编错值（不在 KNOWN_DIRECT_BAD 基线）：" +
                           show_diff(s0.rc, s0.stdout, d.rc, d.stdout, "pa直编"))
    else:
        bits = [f"基线 rc={known[0]} stdout={known[1]!r}"]
        db = first_diff(known[1], d.stdout)
        if db:
            bits.append(f"基线首差 L{db[0]}: 基线={db[1]!r} vs 现={db[2]!r}")
        if known[0] != d.rc:
            bits.append(f"rc: 基线={known[0]} vs 现={d.rc}")
        row["diff"].append("直编错值与基线不一致（行为漂移，需复核）：" + "；".join(bits))
    return row


def print_table(rows, args):
    n_pass = sum(1 for r in rows if r["status"] in ("PASS", "KNOWN", "FIXED"))
    print(f"== p0_guard {args.mode}（opt=-O{args.opt}, stage0={args.stage0_path}, seed={args.seed_path}）==")
    for r in rows:
        tag = {"PASS": "PASS", "KNOWN": "KNOWN", "FIXED": "FIXED",
               "FAIL": "FAIL", "SKIP": "SKIP"}[r["status"]]
        lanes = r["lanes"]
        parts = []
        if "stage0" in lanes:
            parts.append("stage0 " + lanes["stage0"]["status"])
        if "wrapper" in lanes:
            w = lanes["wrapper"]["status"]
            if w == "KNOWN_NO_FALLBACK" or (r.get("fallback") is False and w == "PASS"):
                parts.append("wrapper KNOWN-NO-FALLBACK")
            else:
                parts.append("wrapper " + w)
        if "direct" in lanes:
            parts.append("direct " + lanes["direct"]["status"])
        line = f"  {r['file']:<38} [{tag:5}] " + " | ".join(parts)
        if r["diff"]:
            line += "  ← " + r["diff"][-1]
        print(line)
    print(f"  结论：{n_pass}/{len(rows)} 通过（PASS/KNOWN/FIXED），FAIL {len(rows) - n_pass}，opt=-O{args.opt}")
    return 0 if n_pass == len(rows) else 1


def cmd_list(_args):
    for spec in CASES:
        fb = "wrapper 可回退" if spec["fallback"] else "wrapper 已知不回退（contract_mask）"
        print(f"{spec['file']:<38} {spec['p0']:<8} {fb:<32} {spec['area']}")
    print(f"\n共 {len(CASES)} 例；用例目录 tests/run/；基线见本文件 KNOWN_DIRECT_BAD。")
    return 0


def selftest() -> int:
    ok = True
    cases = [
        ("a\nb\n", "a\nb\n", None),
        ("a\nb\n", "a\nc\n", (2, "b", "c")),
        ("a\n", "a\nb\n", (2, "<EOF>", "b")),
        ("", "x\n", (1, "<EOF>", "x")),
    ]
    for want, got, exp in cases:
        d = first_diff(want, got)
        if d != exp:
            ok = False
            print(f"selftest FAIL first_diff({want!r},{got!r}) = {d} != {exp}")
    tmp = Path(tempfile.mkdtemp(prefix="p0guard-"))
    try:
        f = tmp / "t.py"
        f.write_text("# x\n# --- expect ---\n# a\n#b\n#\n")
        e = parse_expect(f)
        if e != "a\nb\n\n":
            ok = False
            print(f"selftest FAIL parse_expect -> {e!r}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("selftest: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="R72 P0 盲区回归守卫（stage0 vs 自举直编/wrapper）")
    ap.add_argument("mode", nargs="?", default="check",
                    choices=["check", "direct", "wrapper", "list", "selftest"])
    ap.add_argument("--stage0")
    ap.add_argument("--seed")
    ap.add_argument("--pa", help="自举前端命令（seed 二进制或 pyadamas_selfhost.sh wrapper）")
    ap.add_argument("--rt-o")
    ap.add_argument("--opt", type=int, default=0, choices=[0, 2])
    ap.add_argument("--only")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--json")
    ap.add_argument("--dump-known", action="store_true")
    args = ap.parse_args(argv)
    global VERBOSE
    VERBOSE = args.verbose

    if args.mode == "list":
        return cmd_list(args)
    if args.mode == "selftest":
        return selftest()

    stage0 = Path(args.stage0).resolve() if args.stage0 else Path(
        os.environ.get("PYADAMAS_STAGE0", ROOT / "build" / "lead" / "pyadamas"))
    if not stage0.exists():
        print(f"p0_guard: stage0 不存在: {stage0}", file=sys.stderr)
        return 2
    if args.pa:
        seed = Path(args.pa).resolve()
        if not seed.exists():
            print(f"p0_guard: --pa 不存在: {seed}", file=sys.stderr)
            return 2
        if seed.suffix == ".sh":
            print("p0_guard: --pa 需要自举 seed 二进制（canonical 发射器）；"
                  "wrapper 请用 check 模式（默认走 tools/pyadamas_selfhost.sh）", file=sys.stderr)
            return 2
    else:
        seed = discover_seed(args.seed)
    if seed is None:
        print("p0_guard: 找不到自举 seed（--seed / $PYADAMAS_SELFHOST_BIN / build/selfhost-switch/... / build/seed/seed）",
              file=sys.stderr)
        return 2
    rt_o = discover_rt_o(args.rt_o, seed, stage0)
    if rt_o is None:
        print("p0_guard: 找不到 rt.o（--rt-o / seed 同目录 / stage0 同目录）", file=sys.stderr)
        return 2

    args.stage0_path, args.seed_path = stage0, seed
    workdir = Path(tempfile.mkdtemp(prefix="p0guard-", dir=str(Path(os.environ.get("TMPDIR", "/tmp")))))
    specs = [s for s in CASES if not args.only or fnmatch.fnmatch(s["file"], args.only)]
    if not specs:
        print(f"p0_guard: --only {args.only!r} 没有匹配用例", file=sys.stderr)
        return 2
    rows = []
    try:
        for spec in specs:
            if args.mode == "direct":
                case = CASE_DIR / spec["file"]
                s0 = stage0_lane(case, args.opt, stage0, parse_expect(case), case_env(case), workdir)
                d = direct_lane(case, args.opt, seed, rt_o, workdir)
                known = KNOWN_DIRECT_BAD.get((spec["file"], args.opt))
                row = {"file": spec["file"], "p0": spec["p0"], "area": spec["area"],
                       "opt": args.opt, "fallback": spec["fallback"], "status": "PASS",
                       "lanes": {"stage0": {"status": s0.status, "rc": s0.rc},
                                 "direct": {"status": d.status, "rc": d.rc,
                                            "head": first_diff(s0.stdout, d.stdout)}},
                       "diff": [], "direct_rc": d.rc, "direct_stdout": d.stdout,
                       "s0_rc": s0.rc, "s0_stdout": s0.stdout}
                if s0.status != "PASS":
                    row["status"] = "FAIL"
                    row["diff"].append("stage0 基线失败：" + s0.note)
                elif d.status != "PASS":
                    row["status"] = "FAIL"
                    row["diff"].append(d.note)
                elif d.rc == s0.rc and d.stdout == s0.stdout:
                    row["status"] = "FIXED" if known is not None else "PASS"
                    if known is not None:
                        row["diff"].append("直编已与 stage0 全等（P0 清单可缩小；请复核后更新基线）")
                elif known is not None and (d.rc, d.stdout) == known:
                    row["status"] = "KNOWN"
                    row["diff"].append(show_diff(s0.rc, s0.stdout, d.rc, d.stdout, "pa直编"))
                else:
                    row["status"] = "FAIL"
                    row["diff"].append("新的/漂移的直编错值：" +
                                       show_diff(s0.rc, s0.stdout, d.rc, d.stdout, "pa直编"))
                rows.append(row)
            elif args.mode == "wrapper":
                case = CASE_DIR / spec["file"]
                s0 = stage0_lane(case, args.opt, stage0, parse_expect(case), case_env(case), workdir)
                w = wrapper_lane(case, args.opt, stage0, seed, rt_o, case_env(case), workdir)
                row = {"file": spec["file"], "p0": spec["p0"], "area": spec["area"],
                       "opt": args.opt, "fallback": spec["fallback"], "status": "PASS",
                       "lanes": {"stage0": {"status": s0.status, "rc": s0.rc},
                                 "wrapper": {"status": w.status, "rc": w.rc}},
                       "diff": []}
                if s0.status != "PASS" or w.status != "PASS":
                    row["status"] = "FAIL"
                    row["diff"].append(s0.note or w.note)
                elif s0.rc != w.rc or s0.stdout != w.stdout:
                    if spec["fallback"]:
                        row["status"] = "FAIL"
                        row["diff"].append("wrapper 回退不等价：" + show_diff(s0.rc, s0.stdout, w.rc, w.stdout, "wrapper"))
                    else:
                        row["status"] = "KNOWN"
                        row["diff"].append("KNOWN_NO_FALLBACK：wrapper 未回退（契约口径掩蔽，符合基线）")
                rows.append(row)
            else:
                rows.append(check_case(spec, args.opt, stage0, seed, rt_o, workdir))
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    rc = print_table(rows, args)
    if args.dump_known:
        print("\n# 直编已知错值基线（粘贴回 KNOWN_DIRECT_BAD）：")
        print("KNOWN_DIRECT_BAD = {")
        for r in rows:
            if "direct_rc" in r and (r["direct_rc"], r["direct_stdout"]) != (r.get("s0_rc"), r.get("s0_stdout")):
                print(f"    ({r['file']!r}, {args.opt}): ({r['direct_rc']}, {r['direct_stdout']!r}),")
        print("}")
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"json: {args.json}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
