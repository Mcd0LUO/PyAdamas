#!/usr/bin/env python3
"""realistic 6 用例 pa/Go 墙钟对比（默认 pin-min 口径）。

bench/realistic/ 的 6 个用例（dict_wordfreq / obj_dispatch / str_build /
rec_memo / sort_struct / queue_sim）是长跑形态：PyAdamas 单次 250–290ms，
Go 20–250ms。长跑本身比 10ms 级基准稳，但「两种语言分批测」仍会把系统漂移
记到某一侧。本脚本用 bench/pinbench.py 的 pin-min 口径：

  python3 bench/realistic/run_realistic.py              # 全部 6 例，绑核 15 轮
  python3 bench/realistic/run_realistic.py queue_sim    # 只跑指定用例
  python3 bench/realistic/run_realistic.py --rounds 21 --json /tmp/r.json
  python3 bench/realistic/run_realistic.py --no-pin     # 旧口径（不绑核，回退用）

口径要点（详见 bench/README.md）：
  - 两种语言的 runner 都经 `taskset -c <空闲核>` 绑同一个核；
  - 每轮各跑一次，轮内顺序按轮打乱 + 奇数轮反转（ABBA）；
  - 报 min（干净样本）与 median（稳定性）；median/min >1.10 行标注不可信；
  - 起止 loadavg、核号、版本一起写进 JSON/MD。

PyAdamas 二进制：$PYADAMAS_BIN，否则依次找 build/lead/、build/release/、
build/dev/ 下的 pyadamas。
"""

import argparse
import datetime
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
sys.path.insert(0, str(REPO / "bench"))
import pinbench  # noqa: E402

WORK = Path(os.environ.get("REALISTIC_OUT", "/tmp/pyadamas-realistic"))
LANGS = ["pyadamas", "go"]
LABELS = {"pyadamas": "PyAdamas", "go": "Go", "cpython": "CPython"}


def find_pyadamas():
    env = os.environ.get("PYADAMAS_BIN")
    if env:
        return env
    for rel in ("build/lead/pyadamas", "build/release/pyadamas",
                "build/dev/pyadamas"):
        cand = REPO / rel
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return "pyadamas"


PYADAMAS_BIN = find_pyadamas()
GO_BIN = pinbench.find_go()


def sh(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def build_all(name):
    """编译 pyadamas / go 两侧；返回 (bins, errors)。"""
    WORK.mkdir(parents=True, exist_ok=True)
    bins, errors = {}, {}
    pa = WORK / (name + ".pa")
    p = sh([PYADAMAS_BIN, "build", "--rebuild", "-o", str(pa),
            str(ROOT / (name + ".py"))])
    if p.returncode != 0:
        errors["pyadamas"] = (p.stdout + p.stderr).strip()
    else:
        bins["pyadamas"] = [str(pa)]
    go = WORK / (name + ".go.bin")
    p = sh([GO_BIN, "build", "-o", str(go), str(ROOT / (name + ".go"))])
    if p.returncode != 0:
        errors["go"] = (p.stdout + p.stderr).strip()
    else:
        bins["go"] = [str(go)]
    return bins, errors


def measure_legacy(bins, repeat):
    """旧口径：每种语言连跑 repeat 次取最小（不绑核），用于 --no-pin 回退。"""
    times, outs = {}, {}
    for lang in bins:
        best = None
        out = ""
        for _ in range(repeat):
            t0 = time.perf_counter()
            p = subprocess.run(bins[lang], capture_output=True, text=True)
            t1 = time.perf_counter()
            if p.returncode != 0:
                return None, None, {lang: (p.stdout + p.stderr).strip()}
            best = t1 - t0 if best is None else min(best, t1 - t0)
            out = p.stdout.strip()
        times[lang], outs[lang] = best, out
    return times, outs, {}


def version_lines():
    try:
        pa_ver = sh([PYADAMAS_BIN, "--version"]).stdout.strip().splitlines()[0]
    except (OSError, IndexError):
        pa_ver = "unknown"
    try:
        go_ver = sh([GO_BIN, "version"]).stdout.strip()
    except OSError:
        go_ver = "unknown"
    return pa_ver, go_ver


def write_markdown(path, rows, meta):
    pa_ver, go_ver = version_lines()
    lines = [
        "# realistic 6 用例：pa/Go 墙钟对比（pin-min）",
        "",
        "生成时间：%s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "",
        "环境：%s，%s；%s；%s。" % (platform.platform(),
                                    platform.processor() or "CPU 未识别",
                                    pa_ver, go_ver),
        "",
        ("口径：pin-min。两种语言 runner 均 `taskset -c %d` 绑同一个核；"
         "%d 轮交替（每轮各一次，顺序打乱 + 奇数轮反转）；取最小值，表中同时"
         "给中位数。起止 loadavg：`%s` → `%s`。编译时间不计入，PyAdamas 每次"
         " `--rebuild` 强制真编译。"
         % (meta["cpu"], meta["rounds"],
            pinbench.fmt_loadavg(meta.get("loadavg_start")),
            pinbench.fmt_loadavg(meta.get("loadavg_end")))
         if meta.get("mode") == "pin-min" else
         "口径：legacy-min。不绑核、每种语言连跑 %d 次取最小（仅回退用，"
         "勿用于判 ±10%% 以内的胜负）。" % meta.get("repeat", 1)),
        "",
        "| 用例 | PyAdamas min | PyAdamas 中位 | Go min | Go 中位 | pa/Go | 输出一致 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if "times" not in r:
            err = next(iter(r.get("errors", {}).values()),
                       "构建失败").splitlines()[0][:60]
            lines.append("| `%s` | - | - | - | - | - | %s |"
                         % (r["name"], err))
            continue
        t, st = r["times"], r["stats"]
        lines.append(
            "| `%s` | %.2f ms | %.2f ms | %.2f ms | %.2f ms | %.2f× | %s |"
            % (r["name"], t["pyadamas"] * 1e3,
               st["pyadamas"]["median"] * 1e3, t["go"] * 1e3,
               st["go"]["median"] * 1e3,
               pinbench.ratio(t["pyadamas"], t["go"]),
               "是" if r.get("output_same") else "**否**")
        )
    timed = [r for r in rows if "times" in r]
    if timed:
        lag = [r["name"] for r in timed
               if pinbench.ratio(r["times"]["pyadamas"], r["times"]["go"]) > 1.10
               and pinbench.ratio(r["stats"]["pyadamas"]["median"],
                                  r["stats"]["go"]["median"]) > 1.10]
        lead = [r["name"] for r in timed
                if pinbench.ratio(r["times"]["pyadamas"], r["times"]["go"]) < 0.90
                and pinbench.ratio(r["stats"]["pyadamas"]["median"],
                                   r["stats"]["go"]["median"]) < 0.90]
        noisy = [r["name"] for r in timed
                 if any(pinbench.noise_ratio(r["stats"][l]) > 1.10
                        for l in r["stats"])]
        lines.append("")
        lines.append("**pin-min 判读**：真实落后（pa/Go >1.10×，min 与中位同时"
                     "越线）%d 个%s；明显领先 %d 个%s。"
                     % (len(lag),
                        ("：" + "、".join("`%s`" % n for n in lag)) if lag else "",
                        len(lead),
                        ("：" + "、".join("`%s`" % n for n in lead)) if lead else ""))
        if noisy:
            lines.append("")
            lines.append("轮内抖动 >10%（median/min >1.10，该行不可信）："
                         + "、".join("`%s`" % n for n in noisy))
    lines.append("")
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="realistic 6 用例 pa/Go 对比")
    ap.add_argument("cases", nargs="*", help="只跑这些用例（默认全部）")
    ap.add_argument("--rounds", type=int, default=15,
                    help="pin 口径轮数（默认 15）")
    ap.add_argument("--cpu", default="", help="绑定 CPU（默认自动选最闲核）")
    ap.add_argument("--warmup", type=int, default=2, help="每语言预热次数")
    ap.add_argument("--no-pin", action="store_true",
                    help="旧口径：不绑核、每种语言连跑 --repeat 次取最小")
    ap.add_argument("--repeat", type=int, default=5, help="--no-pin 时每语言运行次数")
    ap.add_argument("--with-cpython", action="store_true",
                    help="加测 CPython（很慢，默认不测）")
    ap.add_argument("--json", default="", help="结果写到 JSON")
    ap.add_argument("--md", default="", help="结果表写成 Markdown")
    args = ap.parse_args()

    names = sorted(p.stem for p in ROOT.glob("*.py") if p.stem != "run_realistic")
    if args.cases:
        names = [n for n in names if any(k in n for k in args.cases)]
    if not names:
        print("没有匹配的用例")
        return 1

    meta = pinbench.start_meta(None, args.rounds, args.warmup, "realistic")
    cpu = None
    if not args.no_pin:
        cpu = pinbench.pick_cpu(args.cpu)
        meta["cpu"] = cpu
        print("[pin] CPU=%d（cpuset %s，freq=%s kHz）%d 轮交替，warmup=%d，"
              "loadavg=%s"
              % (cpu, meta["cpu_range"], meta.get("cpu_freq_khz"), args.rounds,
                 args.warmup, pinbench.fmt_loadavg(meta["loadavg_start"])))
    else:
        meta["mode"] = "legacy-min"
        meta["repeat"] = args.repeat

    rows = []
    for name in names:
        if not (ROOT / (name + ".py")).exists() or not (ROOT / (name + ".go")).exists():
            print("%-16s 跳过：缺少 .py/.go 实现" % name)
            continue
        bins, errors = build_all(name)
        if errors:
            rows.append({"name": name, "errors": errors})
            print("%-16s 跳过：%s"
                  % (name, next(iter(errors.values())).splitlines()[0][:100]))
            continue
        if args.with_cpython:
            bins["cpython"] = [sys.executable or "python3", str(ROOT / (name + ".py"))]
        if args.no_pin:
            times, outs, errors = measure_legacy(bins, args.repeat)
            if times is None:
                rows.append({"name": name, "errors": errors})
                print("%-16s 跳过：运行失败" % name)
                continue
            stats = {l: {"min": times[l], "median": times[l]} for l in times}
            same = len(set(outs.values())) == 1
        else:
            try:
                res = pinbench.measure_case(name, bins, cpu,
                                            rounds=args.rounds,
                                            warmup=args.warmup)
            except pinbench.MeasureError as e:
                rows.append({"name": name, "errors": {e.lang or "pin": str(e)}})
                print("%-16s 跳过：%s" % (name, e))
                continue
            times = {l: st["min"] for l, st in res["stats"].items()}
            stats, outs = res["stats"], res["outputs"]
            same = res["output_same"]
        row = {"name": name, "times": times, "stats": stats,
               "output_same": same}
        if not args.no_pin:
            row["samples"] = res["samples"]
            row["cpu_stats"] = res["cpu_stats"]
            row["cpu_samples"] = res["cpu_samples"]
            row["sched_retries"] = res["sched_retries"]
            row["ratios"] = {"pa_go": pinbench.ratio(times["pyadamas"], times["go"])}
        rows.append(row)
        print("%-16s PyAdamas %8.2f/%8.2f ms  Go %8.2f/%8.2f ms  pa/Go %5.2f  %s"
              % (name, times["pyadamas"] * 1e3, stats["pyadamas"]["median"] * 1e3,
                 times["go"] * 1e3, stats["go"]["median"] * 1e3,
                 pinbench.ratio(times["pyadamas"], times["go"]),
                 "" if same else "输出不一致"))

    if not args.no_pin:
        pinbench.finish_meta(meta)
        print()
        print("[pin] loadavg 结束：%s" % pinbench.fmt_loadavg(meta["loadavg_end"]))

    if args.json:
        pinbench.write_json(args.json, {"rows": rows, "pin": meta})
        print("JSON: %s" % args.json)
    if args.md:
        write_markdown(Path(args.md), rows, meta)
        print("Markdown: %s" % args.md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())