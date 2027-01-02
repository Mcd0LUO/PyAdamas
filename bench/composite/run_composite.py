"""Run the five-language composite benchmark concurrently on pinned cores."""
import argparse
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bench"))
import pinbench  # noqa: E402

def exe_map(bin_dir):
    return {
        "pyadamas": Path(bin_dir) / "composite_pya.exe",
        "go": Path(bin_dir) / "composite_go.exe",
        "cpp": Path(bin_dir) / "composite_cpp.exe",
        "c": Path(bin_dir) / "composite_c.exe",
        "rust": Path(bin_dir) / "composite_rs.exe",
    }

EXES = exe_map(ROOT / "build" / "composite" / "bin")
EXPECTED = "1618102412"
DEFAULT_CORES = [0, 2, 4, 6, 8]


def one_round(order, cores, r):
    jobs = {}
    mapping = {}
    with ThreadPoolExecutor(max_workers=len(order)) as ex:
        for i, lang in enumerate(order):
            core = cores[(i + r) % len(cores)]
            mapping[lang] = core
            jobs[lang] = ex.submit(pinbench._run_pinned_win, [str(EXES[lang])], core)
        out = {}
        for lang in order:
            wall, cpu, cp = jobs[lang].result()
            if cp.returncode != 0:
                raise RuntimeError(f"{lang} rc={cp.returncode} err={cp.stderr[-200:]}")
            got = cp.stdout.strip()
            if got != EXPECTED:
                raise RuntimeError(f"{lang} output={got!r} expected={EXPECTED!r}")
            out[lang] = {"wall": wall, "cpu": cpu}
    return out, mapping


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=15)
    ap.add_argument("--cores", default=",".join(str(c) for c in DEFAULT_CORES))
    ap.add_argument("--bin-dir", default=str(ROOT / "build" / "composite" / "bin"))
    ap.add_argument("--json", default=str(ROOT / "build" / "composite" / "composite-result.json"))
    args = ap.parse_args()
    global EXES
    EXES = exe_map(args.bin_dir)
    cores = [int(x) for x in args.cores.split(",") if x.strip()]
    order = ["pyadamas", "go", "cpp", "c", "rust"]
    for lang in order:
        if not EXES[lang].is_file():
            raise SystemExit(f"missing binary: {EXES[lang]}")
    # Warm-up: one concurrent pass before measured rounds.
    one_round(order, cores, 0)
    samples = {lang: {"wall": [], "cpu": []} for lang in order}
    for r in range(args.rounds):
        res, _ = one_round(order, cores, r)
        for lang in order:
            samples[lang]["wall"].append(res[lang]["wall"])
            samples[lang]["cpu"].append(res[lang]["cpu"])
    table = {}
    for lang in order:
        w = samples[lang]["wall"]
        c = samples[lang]["cpu"]
        w_sorted = sorted(w)
        med = statistics.median(w)
        table[lang] = {
            "min_ms": round(min(w) * 1000, 2),
            "median_ms": round(med * 1000, 2),
            "p10_ms": round(w_sorted[max(0, (len(w_sorted) + 9) // 10 - 1)] * 1000, 2),
            "cpu_median_ms": round(statistics.median([x for x in c if x is not None]) * 1000, 2),
            "median_over_min": round(med / min(w), 3),
            "wall_ms": [round(x * 1000, 2) for x in w],
        }
    payload = {
        "rounds": args.rounds,
        "cores": cores,
        "core_assignment": "rotated per language per round",
        "expected_output": EXPECTED,
        "results": table,
    }
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print("{:<9} {:>10} {:>10} {:>9} {:>9} {:>8}".format(
        "lang", "min_ms", "median_ms", "p10_ms", "cpu_med", "med/min"))
    for lang in order:
        t = table[lang]
        print("{:<9} {:>10.2f} {:>10.2f} {:>9.2f} {:>9.2f} {:>8.3f}".format(
            lang, t["min_ms"], t["median_ms"], t["p10_ms"],
            t["cpu_median_ms"], t["median_over_min"]))
    print("json:", out)


if __name__ == "__main__":
    main()
