#!/usr/bin/env python3
"""逐个内置函数的 PyAdamas 性能 bench（R39 起移除 CPython 对比）。

在容器里跑（仓库挂在 /w）：

    cd /w && python3 bench/run_bench.py              # 全量
    cd /w && python3 bench/run_bench.py 13_sum 32_sorted   # 只跑指定用例
    cd /w && python3 bench/run_bench.py --repeat 5

默认 16 路并行，每个用例绑定到独立 CPU（短进程不绑核会被迁移放大）；
`--jobs 1` 串行、`--no-linear` 跳过 2N 线性检查可进一步提速。

口径（R39 起）：
  1. 每个用例的 N 用脚本里的固定表 N_TABLE（按 PyAdamas 实测校准到约 0.25 秒）；
  2. 只测 PyAdamas：build + 跑原生二进制，编译时间不计入，多次运行取最小值；
  3. 再用 2N 跑一次 pyadamas，看耗时是不是线性——不线性就说明循环体被优化掉了
     （LICM 提出 / 常量折叠 / DCE），这时候数字没有意义；
  4. 输出 PyAdamas 绝对耗时与每次操作净耗时（扣进程启动基线），不做跨语言倍数。

新增/改动用例后用 `--calibrate` 重新生成 N_TABLE（打印可直接粘贴的字典）。
"""

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CASES_DIR = ROOT / "builtins"
WORK = Path("/tmp/pyadamasbench")
PYADAMAS_BIN = os.environ.get("PYADAMAS_BIN", "/w/build/dev/pyadamas")

# 校准目标：每例 PyAdamas 实测 ~0.25 秒（固定表见 N_TABLE）。
TARGET = 0.25

# 固定 N 表：由 `--calibrate` 按 PyAdamas 实测时间生成（目标约 0.25 秒）。
# 用固定表的理由：跨版本对比要的是同一个 N 下的绝对耗时/ns-per-op；
# 每次运行按目标秒数动态改 N，会让「更快」和「N 更大」混在一起分不开。
N_TABLE = {
    "01_print_int": 6087188,
    "02_print_str": 8569533,
    "03_len": 99623576,
    "04_int": 17115942,
    "05_float": 14689075,
    "06_str": 7050608,
    "07_bool": 81160863,
    "08_range": 490642257,
    "09_next": 5479984,
    "10_abs": 48909124,
    "11_min": 8198492,
    "12_max": 8168145,
    "13_sum": 16039572,
    "14_pow": 59600224,
    "15_any": 2536352,
    "16_all": 4567443,
    "17_complex": 2696739,
    "18_ord": 38148971,
    "19_chr": 17585016,
    "20_hex": 7464401,
    "21_bin": 6339833,
    "22_oct": 6468809,
    "23_round": 16148466,
    "24_divmod": 8452054,
    "25_repr": 7475555,
    "26_format": 6354654,
    "27_list": 3322306,
    "28_tuple": 3218815,
    "29_dict": 1112955,
    "30_set": 158367,
    "31_frozenset": 159984,
    "32_sorted": 713997,
    "33_reversed": 568826,
    "34_enumerate": 2000000,
    "35_zip": 1626680,
    "36_isinstance": 400000000,
    "37_getattr": 322987944,
    "38_setattr": 220697975,
    "39_hasattr": 217268660,
    "40_map": 100000,
    "41_filter": 670778,
    "42_callable": 400000000,
    "43_issubclass": 400000000,
    "44_hash": 36311136,
    "45_type": 160187421,
    "46_id": 141712193,
    "47_open": 22580,
    "48_print_sep": 2806919,
    "49_genexp_range": 6000000,
    "50_range_object": 124588614,
    "51_len_cjk": 80000000,
    "52_index_cjk": 7723161,
    "53_iter_cjk": 22461,
}


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def set_n(src, n):
    return re.sub(r"^N = \d+", "N = %d" % n, src, count=1, flags=re.M)


def source_n(src):
    return int(re.search(r"^N = (\d+)", src, re.M).group(1))


def timed_run(cmd):
    """跑一次返回墙钟秒数。输出丢 /dev/null（不比对输出，也不落盘）。"""
    t0 = time.perf_counter()
    p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t1 = time.perf_counter()
    if p.returncode != 0:
        return None, p.stderr.decode("utf-8", "replace")
    return t1 - t0, ""


def measure(cmd, repeat):
    """跑 repeat 次取最小值；噪声只会让时间变长，不会变短。"""
    best = None
    err = ""
    for _ in range(max(1, repeat)):
        t, e = timed_run(cmd)
        if t is None:
            return None, e
        err = e
        best = t if best is None else min(best, t)
    return best, err


def build(py, binpath):
    """编译一个用例；--rebuild 强制真编译（modcache 键不含编译器版本）。"""
    p = sh([PYADAMAS_BIN, "build", "--rebuild", "-o", str(binpath), str(py)])
    if p.returncode != 0:
        return p.stdout + p.stderr
    return None


def calibrate_case(path, target, work, rounds=6):
    """按 PyAdamas 实测时间把 N 校准到 target 秒左右。返回 (n, t, err)。"""
    name = path.stem
    src = path.read_text(encoding="utf-8")
    n = N_TABLE.get(name) or source_n(src)
    last_t = None
    for _ in range(rounds):
        py = work / (name + ".calib.py")
        py.write_text(set_n(src, n), encoding="utf-8")
        binpath = work / (name + ".calib.bin")
        err = build(py, binpath)
        if err:
            return None, None, "编译失败：" + err.strip()[:300]
        t, err = measure([str(binpath)], 2)
        if t is None:
            return None, None, "运行失败：" + err.strip()[:300]
        last_t = t
        if target * 0.7 <= t <= target * 1.8:
            return n, t, ""
        # 单次最多放大 20 倍：避免从毫秒级一步跨到几十秒（print 类用例）
        scale = target / max(t, 1e-4)
        n = max(1, int(n * min(max(scale, 0.2), 20.0)))
        if n > 2_000_000_000:
            break
    return n, last_t, ""


def case_note(path):
    """用例文件第一行是 `# <名字> —— <说明>`。"""
    first = path.read_text(encoding="utf-8").splitlines()[0]
    if "——" in first:
        return first.split("——", 1)[1].strip()
    return first.lstrip("# ").strip()


def bench_case(path, repeat, work, baseline, linear=True):
    name = path.stem
    src = path.read_text(encoding="utf-8")
    row = {"name": name, "note": case_note(path)}

    n = N_TABLE.get(name)
    if n is None:
        n = source_n(src)
        row["n_from_source"] = True
    row["n"] = n
    py = work / (name + ".py")
    py.write_text(set_n(src, n), encoding="utf-8")

    binpath = work / (name + ".bin")
    berr = build(py, binpath)
    if berr:
        row["error"] = "pyadamas 编译失败：" + berr.strip()[:500]
        return row
    t_pa, err = measure([str(binpath)], repeat)
    if t_pa is None:
        row["error"] = "pyadamas 运行失败：" + err.strip()[:300]
        return row

    # 线性检查：2N 的耗时应该接近 2 倍
    if linear:
        py2 = work / (name + ".2n.py")
        py2.write_text(set_n(src, n * 2), encoding="utf-8")
        bin2 = work / (name + ".2n.bin")
        berr = build(py2, bin2)
        row["n2"] = n * 2
        row["t_pa_2n"] = None
        if not berr:
            t2, _ = measure([str(bin2)], max(2, repeat // 2))
            row["t_pa_2n"] = t2
            if t2 is not None and t_pa > 0:
                row["linear"] = (t2 / max(t_pa, 1e-9)) > 1.4

    base_p = baseline.get("p23", 0.0)
    row["t_pyadamas"] = t_pa
    row["net_pyadamas"] = max(t_pa - base_p, 1e-9)
    row["ns_per_op"] = row["net_pyadamas"] / max(n, 1) * 1e9
    return row


def case_files(args):
    files = sorted(CASES_DIR.glob("*.py"))
    if args.cases:
        files = [f for f in files if any(c in f.stem for c in args.cases)]
    return files


def map_cases(files, fn, cpus, jobs):
    """并行跑多个用例；每路绑到独立 CPU。"""
    results = [None] * len(files)
    if jobs <= 1 or not cpus:
        cpu = cpus[0] if cpus else None
        for i, f in enumerate(files):
            if cpu is not None:
                try:
                    os.sched_setaffinity(0, {cpu})
                except OSError:
                    pass
            results[i] = fn(f)
        return results

    def run_one(idx, f, cpu):
        try:
            os.sched_setaffinity(0, {cpu})
        except OSError:
            pass
        return idx, fn(f)

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(run_one, i, f, cpus[i % len(cpus)])
                   for i, f in enumerate(files)]
        for fut in concurrent.futures.as_completed(futures):
            i, row = fut.result()
            results[i] = row
    return results


def main():
    ap = argparse.ArgumentParser(description="PyAdamas 内置函数逐个 bench")
    ap.add_argument("cases", nargs="*", help="只跑这些用例（文件名或前缀）")
    ap.add_argument("--repeat", type=int, default=3, help="每个用例跑几次取最小值")
    ap.add_argument("--jobs", type=int, default=0,
                    help="并行跑几个用例（0=自动，最多 16；每路绑定到独立 CPU）")
    ap.add_argument("--no-linear", action="store_true", help="跳过 2N 线性检查（更快）")
    ap.add_argument("--calibrate", action="store_true",
                    help="按 PyAdamas 实测时间重新校准 N，打印 N_TABLE 字典")
    ap.add_argument("--target", type=float, default=TARGET,
                    help="--calibrate 的目标秒数（默认 %.2f）" % TARGET)
    ap.add_argument("--json", default="", help="把结果写到 JSON 文件")
    ap.add_argument("--md", default="", help="把结果表写成 Markdown 文件")
    ap.add_argument("--from-json", default="", help="不重跑，直接用已有的 JSON 重新生成表格")
    args = ap.parse_args()

    if not Path(PYADAMAS_BIN).exists() and not args.from_json:
        print("找不到 pyadamas 可执行文件：%s（用 PYADAMAS_BIN 指定）" % PYADAMAS_BIN)
        return 1
    WORK.mkdir(parents=True, exist_ok=True)

    if args.from_json:
        data = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        base = data.get("baseline", {})
        rows = data.get("rows", [])
        args.repeat = data.get("repeat", args.repeat)
        if args.md:
            write_markdown(Path(args.md), base, rows, args,
                           jobs=data.get("jobs", 1))
            print("Markdown: %s" % args.md)
        return 0

    files = case_files(args)
    if not files:
        print("没有匹配的用例")
        return 1

    try:
        cpus = sorted(os.sched_getaffinity(0))
    except AttributeError:
        cpus = list(range(os.cpu_count() or 1))
    todo = [f for f in files if f.stem != "00_baseline"]
    jobs = args.jobs if args.jobs > 0 else min(16, len(cpus) or 1)
    jobs = max(1, min(jobs, len(todo), len(cpus) or 1))

    if args.calibrate:
        print("校准目标 %.2f 秒/例（PyAdamas，%d 路并行）" % (args.target, jobs))
        results = map_cases(
            todo, lambda f: (f.stem, calibrate_case(f, args.target, WORK)),
            cpus, jobs)
        table = {}
        for name, (n, t, err) in results:
            if err:
                print("%-18s 跳过：%s" % (name, err.splitlines()[0][:120]))
                continue
            table[name] = n
            print("%-18s N=%-10d %.1f ms" % (name, n, t * 1e3))
        print()
        print("N_TABLE = {")
        for name in sorted(table):
            print("    " + json.dumps(name) + ": %d," % table[name])
        print("}")
        if args.json:
            Path(args.json).write_text(
                json.dumps(table, ensure_ascii=False, indent=2), encoding="utf-8")
            print("\nJSON: %s" % args.json)
        return 0

    # 启动开销基线（空程序）
    base = {}
    base_path = CASES_DIR / "00_baseline.py"
    if base_path.exists():
        b = bench_case(base_path, args.repeat, WORK, {"p23": 0.0}, linear=False)
        base = {"p23": b.get("t_pyadamas", 0.0)}
        if "error" in b:
            print("启动基线测失败：%s" % b["error"].splitlines()[0][:120])
    print("启动基线：pyadamas %.2f ms" % (base.get("p23", 0.0) * 1e3))
    print()
    if jobs > 1:
        print("并行 %d 路（每路绑定独立 CPU）" % jobs)

    rows = map_cases(
        todo,
        lambda f: bench_case(f, args.repeat, WORK, base,
                             linear=not args.no_linear),
        cpus, jobs)

    for row in rows:
        if "error" in row:
            print("%-18s 跳过：%s" % (row["name"], row["error"].splitlines()[0][:120]))
        else:
            lin = "-" if row.get("linear") is None else (
                "是" if row["linear"] else "**否**")
            print("%-18s N=%-10d pyadamas %8.3f ms  %8.2f ns/op  线性 %s"
                  % (row["name"], row["n"], row["t_pyadamas"] * 1e3,
                     row["ns_per_op"], lin))

    print()
    print("| 用例 | N | pyadamas (ms) | ns/op | 线性 |")
    print("|---|---|---|---|---|")
    for r in rows:
        if "error" in r:
            print("| `%s` | - | - | - | %s |"
                  % (r["name"], r["error"].splitlines()[0][:80]))
            continue
        lin = "-" if r.get("linear") is None else ("是" if r["linear"] else "**否**")
        print("| `%s` | %d | %.3f | %.2f | %s |"
              % (r["name"], r["n"], r["t_pyadamas"] * 1e3,
                 r["ns_per_op"], lin))

    if args.json:
        Path(args.json).write_text(
            json.dumps({"baseline": base, "jobs": jobs, "repeat": args.repeat,
                        "linear": not args.no_linear, "rows": rows},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print("\nJSON: %s" % args.json)

    if args.md:
        write_markdown(Path(args.md), base, rows, args, jobs=jobs)
        print("Markdown: %s" % args.md)
    return 0


def builtin_name(case):
    """用例名 -> 内置函数名。用例名带后缀的（print_int 等）要还原。"""
    over = {
        "01_print_int": "print",
        "02_print_str": "print",
        "48_print_sep": "print",
        "49_genexp_range": "（生成器表达式）",
    }
    if case in over:
        return over[case]
    return case.split("_", 1)[-1]


def write_markdown(path, base, rows, args, jobs=1):
    import datetime
    import platform

    try:
        pa_ver = subprocess.run(
            [PYADAMAS_BIN, "--version"], capture_output=True, text=True
        ).stdout.strip().splitlines()[0]
    except (OSError, IndexError):
        pa_ver = "unknown"
    lines = []
    lines.append("# 内置函数逐个 bench 的结果（PyAdamas）")
    lines.append("")
    lines.append("生成时间：%s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    lines.append("")
    lines.append("环境：%s，%s；%s。"
                 % (platform.platform(), platform.processor() or "CPU 未识别",
                    pa_ver))
    lines.append("")
    lines.append("R39 起本表不再与 CPython 对比：只跟踪 PyAdamas 自身的绝对耗时。"
                 "N 是 `N_TABLE` 里的固定值（按 PyAdamas 实测校准到约 %.2f 秒），"
                 "跨版本比较请用 ns/op（`bench/cmp_bench.py` 就是按 ns/op 归一化的）。"
                 % args.target)
    lines.append("启动开销基线：pyadamas %.2f ms。表里的「净」耗时与 ns/op 已扣掉这部分；"
                 % (base.get("p23", 0) * 1e3))
    lines.append("每次取 %d 轮运行的最小值。" % args.repeat)
    if jobs > 1:
        lines.append("每个用例绑定到独立 CPU，%d 路并行执行（短进程不绑核会被调度迁移放大）。"
                     % jobs)
    else:
        lines.append("每个用例绑定到独立 CPU，串行执行。")
    lines.append("")
    lines.append("| 用例 | 内置 | 说明 | N | pyadamas (ms) | 净 ns/op | 线性 |")
    lines.append("|---|---|---|---|---|---|---|")
    for r in rows:
        if "error" in r:
            lines.append("| `%s` | %s | %s | - | - | - | %s |"
                         % (r["name"], builtin_name(r["name"]), r.get("note", ""),
                            r["error"].splitlines()[0][:60]))
            continue
        lin = "-" if r.get("linear") is None else ("是" if r["linear"] else "**否**")
        lines.append("| `%s` | `%s` | %s | %d | %.3f | %.2f | %s |"
                     % (r["name"], builtin_name(r["name"]), r.get("note", ""),
                        r["n"], r["t_pyadamas"] * 1e3, r["ns_per_op"], lin))
    lines.append("")
    lines.append("「线性」是用 2N 再跑一次 pyadamas 得到的：耗时没跟着翻倍，说明循环体被")
    lines.append("优化掉了（提到循环外 / 常量折叠 / 死代码删除），这时候数字只能当")
    lines.append("「优化器收益」看，不能当「内置函数成本」看。")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
