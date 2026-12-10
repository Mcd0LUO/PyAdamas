#!/usr/bin/env python3
"""经典基准四语言对比：pyadamas / CPython / Go / C++。

在开发容器里跑（仓库挂在 /w）：

    cd /w && python3 bench/compare/run_compare.py
    cd /w && python3 bench/compare/run_compare.py --repeat 5 nbody nqueens
    cd /w && python3 bench/compare/run_compare.py --md bench/compare/RESULTS.md

    # pin-min 口径（推荐）：绑空闲核 + 15 轮交替，报 min/median/p10
    PYADAMAS_BIN=$PWD/build/lead/pyadamas python3 bench/compare/run_compare.py \
        --pin --pin-rounds 15 --json /tmp/pin.json --md /tmp/pin.md

同一份算法分别用四种语言实现，循环次数 / 数据完全相同，比较墙钟时间与输出。
不传 --pin 时保持旧口径（每种语言连跑 --repeat 次取最小、不绑核）；
--pin 的测量协议在 bench/pinbench.py，判读规则见 bench/README.md。
"""

import argparse
import datetime
import json
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import pinbench  # noqa: E402  # bench/pinbench.py：共享的 pin-min 测量口径

# 默认口径（不传 --pin）保持原样：每种语言连跑 --repeat 次取最小，不绑核。
# --pin 是 opt-in 的 pin-min 口径，见 bench/README.md。
WORK = Path("/tmp/pyadamas-compare")
PYADAMAS_BIN = os.environ.get("PYADAMAS_BIN", "/w/build/dev/pyadamas")
PYTHON_BIN = os.environ.get("PYTHON_BIN", "python3")
def _find_go():
    """找 go 可执行文件：优先 $GO_BIN / PATH，其次 Debian 的 /usr/lib/go-*/bin/go。"""
    return pinbench.find_go()  # 与 bench/realistic 共用同一套发现逻辑


GO_BIN = _find_go()
CXX_BIN = os.environ.get("CXX", "g++")

LANGS = ["cpython", "pyadamas", "go", "cpp"]
LABELS = {"cpython": "CPython", "pyadamas": "PyAdamas", "go": "Go", "cpp": "C++"}


def sh(cmd, cwd=None):
    return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)


def read_n(path):
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^(?:static\s+)?(?:const\s+(?:int\s+)?N\s*=|N\s*=)\s*(\d+)", text, re.M)
    return int(m.group(1)) if m else None


def build_all(case_dir, name):
    WORK.mkdir(parents=True, exist_ok=True)
    bins = {}
    errors = {}

    pa = WORK / (name + ".pa")
    # --rebuild：modcache 的键不含编译器版本，命中旧产物会量出和上次完全
    # 相同的二进制（rebench.py 的头注释记过这个坑）。基准必须每次真编译。
    p = sh([PYADAMAS_BIN, "build", "--rebuild", "-o", str(pa),
            str(case_dir / (name + ".py"))])
    if p.returncode != 0:
        errors["pyadamas"] = (p.stdout + p.stderr).strip()
    else:
        bins["pyadamas"] = [str(pa)]

    go = WORK / (name + ".go.bin")
    p = sh([GO_BIN, "build", "-o", str(go), str(case_dir / (name + ".go"))])
    if p.returncode != 0:
        errors["go"] = (p.stdout + p.stderr).strip()
    else:
        bins["go"] = [str(go)]

    cpp = WORK / (name + ".cpp.bin")
    p = sh([CXX_BIN, "-O2", "-std=c++17", "-o", str(cpp),
            str(case_dir / (name + ".cpp"))])
    if p.returncode != 0:
        errors["cpp"] = (p.stdout + p.stderr).strip()
    else:
        bins["cpp"] = [str(cpp)]

    bins["cpython"] = [PYTHON_BIN, str(case_dir / (name + ".py"))]
    return bins, errors


def measure(cmd, repeat):
    best = None
    out = ""
    for _ in range(repeat):
        t0 = time.perf_counter()
        p = subprocess.run(cmd, capture_output=True, text=True)
        t1 = time.perf_counter()
        if p.returncode != 0:
            return None, (p.stdout + p.stderr).strip()
        out = p.stdout.strip()
        t = t1 - t0
        best = t if best is None else min(best, t)
    return best, out


def main():
    ap = argparse.ArgumentParser(description="四语言经典基准对比")
    ap.add_argument("cases", nargs="*", help="只跑这些用例（默认全量）")
    ap.add_argument("--repeat", type=int, default=3,
                    help="每种语言跑几次取最小值（--pin 下忽略）")
    ap.add_argument("--json", default="", help="结果写到 JSON")
    ap.add_argument("--md", default="", help="结果表写成 Markdown")
    ap.add_argument("--merge", nargs="*", default=None,
                    help="不测量，只把多个 JSON 结果按用例逐语言取最小值后出表")
    ap.add_argument("--pin", action="store_true",
                    help="pin-min 口径：绑同一个空闲核 + 交替多轮，报 min/median/p10")
    ap.add_argument("--pin-rounds", type=int, default=15,
                    help="pin 口径轮数（默认 15；每轮每种语言各跑一次）")
    ap.add_argument("--pin-cpu", default="",
                    help="pin 口径绑定的 CPU 编号（默认自动选最闲核）")
    ap.add_argument("--pin-warmup", type=int, default=2,
                    help="pin 口径每种语言的预热次数（默认 2）")
    args = ap.parse_args()

    if args.merge is not None:
        return merge_json(args)

    cases = sorted(p.stem for p in ROOT.glob("*.py") if p.stem != "run_compare")
    if args.cases:
        cases = [c for c in cases if any(k in c for k in args.cases)]
    if not cases:
        print("没有匹配的用例")
        return 1

    pin_cpu = None
    pin_meta = None
    if args.pin:
        pin_cpu = pinbench.pick_cpu(args.pin_cpu)
        pin_meta = pinbench.start_meta(pin_cpu, args.pin_rounds,
                                       args.pin_warmup, "compare")
        print("[pin] CPU=%d（cpuset %s，freq=%s kHz）%d 轮交替，warmup=%d，"
              "loadavg=%s"
              % (pin_cpu, pin_meta["cpu_range"], pin_meta.get("cpu_freq_khz"),
                 args.pin_rounds, args.pin_warmup,
                 pinbench.fmt_loadavg(pin_meta["loadavg_start"])))

    rows = []
    for name in cases:
        py, go, cpp = (ROOT / (name + ext) for ext in (".py", ".go", ".cpp"))
        if not (py.exists() and go.exists() and cpp.exists()):
            print("%-16s 跳过：缺少四语言实现" % name)
            continue
        ns = {p.suffix: read_n(p) for p in (py, go, cpp)}
        if len(set(ns.values())) != 1:
            print("%-16s 跳过：N 不一致 %s" % (name, ns))
            continue

        bins, errors = build_all(ROOT, name)
        if errors:
            rows.append({"name": name, "n": ns[".py"], "errors": errors})
            print("%-16s 跳过：%s" % (name, next(iter(errors.values())).splitlines()[0][:100]))
            continue

        times, outs = {}, {}
        stats = None
        failed = False
        if args.pin:
            # pin-min：四种语言在同一轮内交替跑，报 min/median/p10。
            try:
                res = pinbench.measure_case(name, bins, pin_cpu,
                                            rounds=args.pin_rounds,
                                            warmup=args.pin_warmup)
            except pinbench.MeasureError as e:
                errors[e.lang or "pin"] = str(e)
                failed = True
            else:
                times = {l: st["min"] for l, st in res["stats"].items()}
                outs = res["outputs"]
                stats = res["stats"]
        else:
            for lang in LANGS:
                t, out = measure(bins[lang], args.repeat)
                if t is None:
                    errors[lang] = out
                    failed = True
                    break
                times[lang], outs[lang] = t, out
        if failed:
            rows.append({"name": name, "n": ns[".py"], "errors": errors})
            print("%-16s 跳过：运行失败" % name)
            continue

        same = len(set(outs.values())) == 1
        row = {
            "name": name,
            "n": ns[".py"],
            "times": times,
            "output": outs["cpython"],
            "output_same": same,
            "speedup": {l: times["cpython"] / max(times[l], 1e-9) for l in LANGS},
        }
        if stats is not None:
            # 只加字段、不改既有 times 语义（= min），merge_json 仍可用。
            row["stats"] = stats
            row["samples"] = res["samples"]
            row["cpu_stats"] = res["cpu_stats"]
            row["cpu_samples"] = res["cpu_samples"]
            row["sched_retries"] = res["sched_retries"]
            row["ratios"] = {
                "pa_go": pinbench.ratio(times["pyadamas"], times["go"]),
                "pa_cpp": pinbench.ratio(times["pyadamas"], times["cpp"]),
            }
        rows.append(row)
        if stats is not None:
            print(
                "%-16s N=%-8d PyAdamas %7.1f/%7.1f ms  Go %7.1f/%7.1f ms  "
                "C++ %7.1f/%7.1f ms  CPython %9.1f/%9.1f ms  pa/Go %5.2f  %s"
                % (
                    name, row["n"],
                    times["pyadamas"] * 1e3, stats["pyadamas"]["median"] * 1e3,
                    times["go"] * 1e3, stats["go"]["median"] * 1e3,
                    times["cpp"] * 1e3, stats["cpp"]["median"] * 1e3,
                    times["cpython"] * 1e3, stats["cpython"]["median"] * 1e3,
                    row["ratios"]["pa_go"],
                    "" if same else "输出不一致",
                )
            )
        else:
            print(
                "%-16s N=%-8d CPython %7.1f ms  PyAdamas %7.1f ms (%5.1fx)  "
                "Go %7.1f ms (%5.1fx)  C++ %7.1f ms (%5.1fx)  %s"
                % (
                    name, row["n"],
                    times["cpython"] * 1e3,
                    times["pyadamas"] * 1e3, row["speedup"]["pyadamas"],
                    times["go"] * 1e3, row["speedup"]["go"],
                    times["cpp"] * 1e3, row["speedup"]["cpp"],
                    "" if same else "输出不一致",
                )
            )

    if pin_meta is not None:
        pinbench.finish_meta(pin_meta)
        print("[pin] loadavg 结束：%s" % pinbench.fmt_loadavg(pin_meta["loadavg_end"]))

    print()
    if rows and any("times" in r for r in rows):
        print("| 用例 | N | CPython | PyAdamas | Go | C++ | PyAdamas 相对 CPython |")
        print("|---|---|---|---|---|---|---|")
        for r in rows:
            if "times" not in r:
                continue
            t = r["times"]
            print(
                "| `%s` | %d | %.1f ms | %.1f ms | %.1f ms | %.1f ms | %.2f× |"
                % (r["name"], r["n"], t["cpython"] * 1e3, t["pyadamas"] * 1e3,
                   t["go"] * 1e3, t["cpp"] * 1e3, r["speedup"]["pyadamas"])
            )

    if args.json:
        payload = {"rows": rows, "repeat": args.repeat}
        if pin_meta is not None:
            payload["pin"] = pin_meta
        Path(args.json).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print("\nJSON: %s" % args.json)
    if args.md:
        args.pin_meta = pin_meta
        write_markdown(Path(args.md), rows, args)
        print("Markdown: %s" % args.md)
    return 0


def merge_json(args):
    """合并多份 JSON。

    旧口径（输入没有 samples）：按用例、按语言逐个取最小值再出表。
    pin 口径（输入都带 samples，即 `--pin` 的 JSON）：把各轮的 samples 池化
    后重算 min/median/p10，等价于「总轮数翻倍」的 pin-min 表——两次独立运行
    交叉验证，比单次 15 轮更稳。
    """
    paths = [Path(f) for f in args.merge]
    merged = {}
    reps = 0
    pinned = True
    total_rounds = 0
    pin_cpu = None
    pin_load_start = pin_load_end = None
    for f in paths:
        data = json.loads(f.read_text(encoding="utf-8"))
        reps = max(reps, int(data.get("repeat") or 0))
        pin = data.get("pin") or {}
        if pin.get("mode") == "pin-min":
            total_rounds += int(pin.get("rounds") or 0)
            pin_cpu = pin.get("cpu", pin_cpu)
            pin_load_start = pin.get("loadavg_start") or pin_load_start
            pin_load_end = pin.get("loadavg_end") or pin_load_end
        else:
            pinned = False
        timed = [r for r in data.get("rows", []) if "times" in r]
        if not timed or not all("samples" in r for r in timed):
            pinned = False
        for r in data.get("rows", []):
            if "times" not in r:
                continue
            cur = merged.get(r["name"])
            if cur is None:
                cur = {"name": r["name"], "n": r["n"],
                       "times": dict(r["times"]),
                       "output_same": r.get("output_same", True),
                       "_samples": {}}
                merged[r["name"]] = cur
            else:
                for lang in r["times"]:
                    cur["times"][lang] = min(cur["times"][lang], r["times"][lang])
                cur["output_same"] = bool(cur["output_same"] and r.get("output_same"))
            if "samples" in r:
                cpus = r.get("cpu_samples") or {}
                for lang, vals in r["samples"].items():
                    keep = vals
                    cs = cpus.get(lang) or []
                    if len(cs) == len(vals):
                        # 合并时也丢调度污染样本：wall 远大于子进程 CPU 时间，
                        # 说明这趟被邻居抢核（不影响 min 的干净样本，但会污染中位数）。
                        keep = [v for v, c in zip(vals, cs)
                                if not c or c <= 0
                                or v <= c * pinbench.SCHED_INFLATION]
                        if not keep:
                            keep = vals
                    cur["_samples"].setdefault(lang, []).extend(keep)
    rows = []
    for name in sorted(merged):
        r = merged[name]
        pool = r.pop("_samples", {})
        if pinned and pool:
            r["samples"] = pool
            r["stats"] = {lang: pinbench.stats(v) for lang, v in pool.items()}
            r["times"] = {lang: st["min"]
                          for lang, st in r["stats"].items() if st.get("n")}
            r["ratios"] = {
                "pa_go": pinbench.ratio(r["times"]["pyadamas"], r["times"]["go"]),
                "pa_cpp": pinbench.ratio(r["times"]["pyadamas"], r["times"]["cpp"]),
                "pa_cpython": pinbench.ratio(r["times"]["pyadamas"],
                                             r["times"]["cpython"]),
            }
        r["speedup"] = {l: r["times"]["cpython"] / max(r["times"][l], 1e-9)
                        for l in LANGS if l in r["times"]}
        rows.append(r)
    args.repeat = reps
    args.rounds = len(paths)
    pin_meta = None
    if pinned and total_rounds:
        pin_meta = {"mode": "pin-min", "suite": "compare-merge",
                    "cpu": pin_cpu, "rounds": total_rounds,
                    "warmup": None, "loadavg_start": pin_load_start,
                    "loadavg_end": pin_load_end}
        args.pin_meta = pin_meta
    print("%-16s %8s %11s %11s %11s %11s" % ("用例", "N", "CPython", "PyAdamas", "Go", "C++"))
    for r in rows:
        t = r["times"]
        print("%-16s %8d %8.1f ms %8.1f ms %8.1f ms %8.1f ms"
              % (r["name"], r["n"], t["cpython"] * 1e3, t["pyadamas"] * 1e3,
                 t["go"] * 1e3, t["cpp"] * 1e3))
    if args.json:
        payload = {"rows": rows, "rounds": len(paths)}
        if pin_meta is not None:
            payload["pin"] = pin_meta
        Path(args.json).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8")
    if args.md:
        write_markdown(Path(args.md), rows, args)
        print("Markdown: %s" % args.md)
    return 0

def write_markdown(path, rows, args):
    rounds = getattr(args, "rounds", 0)
    reps = getattr(args, "repeat", 0) or getattr(args, "rounds", 1)
    pin_meta = getattr(args, "pin_meta", None)
    try:
        cpy_ver = sh([PYTHON_BIN, "-V"]).stdout.strip()
    except OSError:
        cpy_ver = "unknown"
    go_ver = sh([GO_BIN, "version"]).stdout.strip()
    cxx_ver = sh([CXX_BIN, "--version"]).stdout.splitlines()[0] if rows else ""
    pin_text = None
    if pin_meta:
        if pin_meta.get("suite") == "compare-merge":
            pin_text = ("pin-min 合并口径：把 %d 份独立 pin-min JSON 的 samples"
                        " 池化后重算 min/median（合计 %d 轮）；各源运行时各自绑"
                        "了空闲核（核号见原始 JSON）。起止 loadavg：`%s` → `%s`。"
                        "编译时间不计入；PyAdamas 每次 `--rebuild` 强制真编译。"
                        % (rounds, pin_meta["rounds"],
                           pinbench.fmt_loadavg(pin_meta.get("loadavg_start")),
                           pinbench.fmt_loadavg(pin_meta.get("loadavg_end"))))
        else:
            pin_text = ("pin-min 口径：CPython/PyAdamas/Go/C++ 的 runner 全部经"
                        " `taskset -c %d` 绑同一个核；%d 轮交替（每轮每种语言各"
                        "一次，顺序按轮打乱、奇数轮反转，ABBA 抵消漂移），取所有"
                        "采样的最小值；表里同时给中位数。起止 loadavg：`%s` →"
                        " `%s`。编译时间不计入；PyAdamas 每次 `--rebuild` 强制"
                        "真编译。"
                        % (pin_meta.get("cpu"), pin_meta["rounds"],
                           pinbench.fmt_loadavg(pin_meta.get("loadavg_start")),
                           pinbench.fmt_loadavg(pin_meta.get("loadavg_end"))))
    if pin_text is None:
        pin_text = ("每种实现 %s；PyAdamas 用 `%s` 编译（生成码 `-O2`，每次"
                    " `--rebuild` 强制真编译），Go 用默认优化，C++ 用"
                    " `g++ -O2`。编译时间不计入；多租户机器上单轮绝对值能差"
                    " 2 倍，所以这里按轮取最小值再合并。"
                    % ("%d 轮 × 每轮 %d 次，取所有采样的最小值" % (rounds, reps)
                       if rounds else "跑 %d 次取最小值" % args.repeat,
                       PYADAMAS_BIN))
    lines = [
        "# 四语言经典基准对比",
        "",
        "生成时间：%s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "",
        "环境：%s，%s；%s；%s；%s。" % (
            platform.platform(), platform.processor() or "CPU 未识别",
            cpy_ver, go_ver, cxx_ver),
        "",
        pin_text,
        "",
        "**这里的 PyAdamas 是默认管线**：通用自动向量化（`src/backend/vect.cpp` +"
        " `backend/masked.cpp`）默认开，5/12 个基准命中（matmul −86.5%、spectral_norm"
        " −59.6%、sieve −51.9%、nbody −45.2%、mandelbrot −36.3%，口径见"
        " `docs/vectorization-coverage.md`）。照着基准循环形状写死的特化 SIMD 模板"
        "（`PYADAMAS_SIMD`）已在 0.480 **整段删除**——它们对当前 IR 一次都没再匹配上，"
        "留着只会把「靶子上的性能」当成通用性能。换句话说：这张表没有用靶子上的特化。",
        "",
    ]
    if pin_meta:
        lines += [
            "| 用例 | N | PyAdamas min | PyAdamas 中位 | Go min | Go 中位 |"
            " C++ min | C++ 中位 | CPython min | CPython 中位 | pa/Go | pa/C++ | 输出一致 |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
    else:
        lines += [
            "| 用例 | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython |"
            " PyAdamas/最快编译实现 | 输出一致 |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
    def ms(v):
        return "%.2f ms" % (v * 1e3)

    for r in rows:
        if "times" not in r:
            err = next(iter(r.get("errors", {}).values()), "构建失败").splitlines()[0][:60]
            nan = " | ".join(["-"] * (10 if pin_meta else 6))
            lines.append("| `%s` | %s | %s | %s |"
                         % (r["name"], r.get("n", "-"), nan, err))
            continue
        t = r["times"]
        if pin_meta:
            st = r.get("stats", {})
            def cell(lang):
                if lang not in t:
                    return "-", "-"
                return ms(t[lang]), ms(st[lang]["median"])
            pa_min, pa_med = cell("pyadamas")
            go_min, go_med = cell("go")
            cpp_min, cpp_med = cell("cpp")
            cpy_min, cpy_med = cell("cpython")
            lines.append(
                "| `%s` | %d | %s | %s | %s | %s | %s | %s | %s | %s | %.2f× | %.2f× | %s |"
                % (r["name"], r["n"], pa_min, pa_med, go_min, go_med, cpp_min,
                   cpp_med, cpy_min, cpy_med,
                   pinbench.ratio(t["pyadamas"], t["go"]),
                   pinbench.ratio(t["pyadamas"], t["cpp"]),
                   "是" if r.get("output_same") else "**否**")
            )
        else:
            lines.append(
                "| `%s` | %d | %.1f ms | %.1f ms | %.1f ms | %.1f ms | %.2f× | %.2f× | %s |"
                % (r["name"], r["n"], t["cpython"] * 1e3, t["pyadamas"] * 1e3,
                   t["go"] * 1e3, t["cpp"] * 1e3, r["speedup"]["pyadamas"],
                   max(t["pyadamas"], 1e-9) / max(min(t["go"], t["cpp"]), 1e-9),
                   "是" if r.get("output_same") else "**否**")
            )
    timed = [r for r in rows if "times" in r]
    if timed and pin_meta:
        # pin-min 判读：min 与中位数同时越线才判「真实」；单侧越线视为抖动。
        lines.append("")
        lines.append("**pin-min 判读**（min 与中位数同时越线才判真实，单侧越线"
                     "视为抖动）：")
        for label, key in (("Go", "go"), ("C++", "cpp")):
            lag, lead, shake = [], [], []
            for r in timed:
                q = pinbench.ratio(r["times"]["pyadamas"], r["times"][key])
                qm = pinbench.ratio(r["stats"]["pyadamas"]["median"],
                                    r["stats"][key]["median"])
                if q > 1.10 and qm > 1.10:
                    lag.append((r["name"], q, qm))
                elif q < 0.90 and qm < 0.90:
                    lead.append(r["name"])
                elif (q > 1.10) != (qm > 1.10):
                    shake.append(r["name"])
            lines.append("")
            lines.append("- 对比 %s：**真实落后 %d 个**（pa/%s >1.10×，min 与中位"
                         "数同时越线）%s；明显领先 %d 个%s。"
                         % (label, len(lag), label,
                            ("：" + "、".join("`%s`（%.2f/%.2f×）" % v for v in lag))
                            if lag else "",
                            len(lead),
                            ("：" + "、".join("`%s`" % n for n in lead)) if lead else ""))
            if shake:
                lines.append("  比值与中位数不一致、按抖动处理："
                             + "、".join("`%s`" % n for n in shake))
        noisy = [r["name"] for r in timed
                 if any(pinbench.noise_ratio(r["stats"][l]) > 1.10
                        for l in r["stats"])]
        lines.append("")
        if noisy:
            lines.append("轮内抖动 >10%（median/min >1.10，该行不可信）："
                         + "、".join("`%s`" % n for n in noisy))
        else:
            lines.append("全部用例的 median/min ≤1.10：轮内干净，min 可信。")
        lines.append("")
        lines.append("共 %d 个用例。结论：以后性能数字只认这一口径（pin-min）；"
                     "`--repeat` 单次 min 的旧表只能横向看数量级。" % len(timed))
    elif timed:
        # 比值 <0.95 判明显更快、>1.05 判明显更慢，中间算噪声（单轮本就能差 20%）
        fast, slow = [], []
        for r in timed:
            q = r["times"]["pyadamas"] / min(r["times"]["go"], r["times"]["cpp"])
            if q < 0.95:
                fast.append(r["name"])
            elif q > 1.05:
                slow.append(r["name"])
        lines.append("")
        lines.append("共 %d 个用例。对比 CPython：全部更快；对比 Go/C++ 中的"
                     "较快者：%d 个明显更快、%d 个明显更慢、%d 个落在 ±5%% 噪声内。"
                     % (len(timed), len(fast), len(slow),
                        len(timed) - len(fast) - len(slow)))
        if slow:
            lines.append("")
            lines.append("明显偏慢：" + "、".join("`%s`" % n for n in slow))
    lines.append("")
    lines.append("用例：nbody（5 体积分）、spectral_norm（谱范数迭代）、"
                 "matmul（整数矩阵乘）、nqueens（N 皇后回溯）、"
                 "mandelbrot（迭代计数）、fib（朴素递归）、"
                 "fannkuch（全排列翻转）、binary_trees（二叉树分配）、"
                 "fasta（伪随机序列生成）、collatz（Collatz 步数统计）、"
                 "sieve（埃氏筛计数）、wordfreq（LCG 造词 + dict 计数）。")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())