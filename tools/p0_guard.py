#!/usr/bin/env python3
"""tools/p0_guard.py —— R72 17 例 P0 正确性盲区的回归守卫（R73）

背景：docs/arch/165-r72-fallback-matrix.md §4（17 例 P0：pa 接受且可运行，但
stdout+rc 与 C++ stage0 不同）+ §5（pa -O2 档另 5 例）。这 17/20 例落在
「自举接受且可运行」路径，**自动回退按定义不触发**——所以必须单列一条
行为对拍，把「pa 直编的已知错值清单」钉成基线：清单只减不增，新增即红。

本工具只读分析：不改编译器行为，只 build+run 用例并比 stdout+rc。

用法：
  python3 tools/p0_guard.py check   [选项]   # 回归守卫（checkall T4 可选 gate 用）
  python3 tools/p0_guard.py direct  [选项]   # 只跑自举直编，打印已知错值清单
  python3 tools/p0_guard.py wrapper [选项]   # 只跑 wrapper 回退等价
  python3 tools/p0_guard.py list             # 列出用例与归因
  python3 tools/p0_guard.py selftest         # 对首差/expect 解析做离线自检

选项：
  --stage0 PATH   C++ stage0（默认 $PYADAMAS_STAGE0 / build/lead/pyadamas）
  --seed PATH     自举 seed 二进制（默认自动发现 build/selfhost-switch/... /
                  build/seed/seed / build/checkall/p0-guard/seed/seed）
  --rt-o PATH     自举产物链接用的 rt.o（默认 seed/stage0 同目录）
  --opt {0,2}     优化档（默认 0）
  --only GLOB     只跑文件名匹配的用例（默认全部）
  --verbose       打印每条执行明细
  --json PATH     写结果 JSON
  --dump-known    direct 模式下打印可粘贴回本文件的已知错值基线表

check 判据（逐用例）：
  1) stage0：`stage0 build -O<N>` 产物 stdout+rc 与用例内嵌 `# --- expect ---`
     逐字节一致（= 用例在 C++ 编译器上 PASS；与 run_tests 同口径）；
  2) wrapper：`tools/pyadamas_selfhost.sh build`（先自举、失败/不等价回退
     C++）产物 stdout+rc 与 stage0 全等（PA 自动回退兜底）；
  3) direct：seed canonical .s + cc(rt.o) 产物与 stage0 比。相等 = 该类 P0 已
     修（清单缩小，打印 FIXED）；不等但与 KNOWN_DIRECT_BAD 基线一致 = KNOWN
     （已知盲区，不算失败）；既不等也不在基线 = FAIL（基线漂移，需复核）。
  type-tags 指令用例（contract_mask）：wrapper 的等价闸按 TYPE_TAGS=0 契约比
  asm，源码无 isinstance 时不触发按需开标签 → **不回退**（KNOWN_NO_FALLBACK）；
  这些用例只断言 wrapper == direct（即同样错），并计入不可回退清单。

退出码：0 = 全部 PASS/KNOWN；1 = 有 FAIL；2 = 环境/参数错误。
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

# 用例表。fallback=False 表示已知 wrapper 不回退（contract_mask / type-tags 指令）。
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
        "fallback": False,
    },
    {
        "file": "type_tags_rc_object.py",
        "p0": "P0-#7",
        "area": "unknown 形参/返回值的容器标签（331 同族，contract_mask）",
        "fallback": False,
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

# 自举直编（seed canonical + cc）已知错值基线：(file, opt) -> (rc, stdout)。
# 由 `python3 tools/p0_guard.py direct --dump-known --opt 0` / `--opt 2` 生成。
# 基线语义：直编输出与 stage0 **不同**且与下表一致 = KNOWN（R72 已知盲区）；
# 若直编输出变了（仍不同） = FAIL（需复核是否新 P0）；若变相等 = FIXED（清单缩小）。
KNOWN_DIRECT_BAD: dict[tuple[str, int], tuple[int, str]] = {}
KNOWN_DIRECT_BAD.update({
    # ── canonical 默认档（-O0，R72 §4 的 17 例族）──
    ("for_rebind_float_annotation.py", 0): (0, "1\n2\n1.0\n2.0\n1.5\n2\n"),
    ("nested_list_literal_eq.py", 0): (0, "nested-eq False\nnested-ne False\nnested-len 1 1\ndeep-eq True False\nmixed-eq True False\nparam-eq True False\ndict-eq True True\n"),
    ("mixed_list_nan_identity.py", 0): (1, "False 0 "),
    ("isinstance_object_value.py", 0): (0, "False\n0 0 0 0\nTrue True True\nFalse True False\n"),
    ("class_decorator_name.py", 0): (0, "2\nNone\n3\n"),
    ("type_tags_repr_unknown.py", 0): (0, "0\n1\n0\n0\n2.5\n[1, 2]\n[]\n{1: 0, 2: 0}\n'xy'\n[1, 'a', 2.5]\n{'k': [1, 2]}\n"),
    ("type_tags_rc_object.py", 0): (0, "[7, 8]\n{9: 0}\n'q'\n"),
    ("list_self_ref_rc.py", 0): (139, ""),
    # ── -O2 档（--opt 2，R72 §5 新增 5 例中的 3 例 + 上面同族）──
    ("for_rebind_float_annotation.py", 2): (0, "1\n2\n1.0\n2.0\n1.5\n2\n"),
    ("nested_list_literal_eq.py", 2): (0, "nested-eq False\nnested-ne False\nnested-len 1 1\ndeep-eq True False\nmixed-eq True False\nparam-eq True False\ndict-eq True True\n"),
    ("mixed_list_nan_identity.py", 2): (1, "False 0 "),
    ("isinstance_object_value.py", 2): (0, "False\n0 0 0 0\nTrue True True\nFalse True False\n"),
    ("class_decorator_name.py", 2): (0, "2\nNone\n3\n"),
    ("type_tags_repr_unknown.py", 2): (0, "0\n1\n0\n0\n2.5\n[1, 2]\n[]\n{1: 0, 2: 0}\n'xy'\n[1, 'a', 2.5]\n{'k': [1, 2]}\n"),
    ("type_tags_rc_object.py", 2): (0, "[7, 8]\n{9: 0}\n'q'\n"),
    ("bytes_methods_edge.py", 2): (0, "True\nTrue\n4\n1\nValueError\n2 -1\n"),
    ("float_methods_hex_isinteger.py", 2): (0, "True False True\n0x1.0000000000000p+1\n-0x0.0p+0\n0x1.999999999999ap-4\nFalse\nFalse\n4\n"),
    ("nonneg_divmod_small.py", 2): (0, "loop 13218\nprop -13\nnegstart 70\nnegdiv -27\nvardiv 21\nimax 1 3074457345618258602 0 1317624576693539401\n"),
    ("list_self_ref_rc.py", 2): (139, ""),
})


def first_diff(want: str, got: str):
    """返回 (行号, want 行, got 行) 或 None；行号 1-based，缺行用 <EOF>。"""
    wl = want.splitlines()
    gl = got.splitlines()
    for i in range(max(len(wl), len(gl))):
        w = wl[i] if i < len(wl) else "<EOF>"
        g = gl[i] if i < len(gl) else "<EOF>"
        if w != g:
            return i + 1, w, g
    return None


def norm_rc(rc: int) -> int:
    """负返回码（信号）归一成 shell 口径 128+sig，便于与 R72 文档对照。"""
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
    """与 tests/run_tests.sh 同口径：marker 之后逐行去掉行首 '#' 和一个空格。"""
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
    """用例级编译开关（目前只需 type-tags；其余用例不依赖开关）。"""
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
        # 拒绝/链接失败属于「可回退」路径，不是静默错值；与基线比状态文本。
        row["diff"].append(d.note)
        row["status"] = "KNOWN" if known is not None and known[0] == d.rc else "FAIL"
        if row["status"] == "FAIL":
            row["diff"].append(f"直编状态 {d.status} 不在基线（此前={known}）")
        return row

    if spec["fallback"] is False:
        # 已知不可回退：wrapper 应与直编一致（同样错），不能比直编好也不能更差。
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
