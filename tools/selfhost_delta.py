#!/usr/bin/env python3
"""Compare two selfhost verification runs, or summarize paired module assemblies."""
import argparse
import json
import sys
from collections import Counter
from itertools import zip_longest
from pathlib import Path


def load(path):
    return json.loads(path.read_bytes())


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def transitions(old, new):
    require(old.keys() == new.keys(), "standalone case sets differ")
    return [(k, old[k], new[k]) for k in sorted(old) if old[k] != new[k]]


def standalone(folder, opt):
    data = load(folder / f"out{opt}.json")
    cases = data["cases"]
    states = {(r["file"], lane): r[lane]["state"] for r in cases
              for lane in ("native", "standalone")}
    require(cases and len(states) == 2 * len(cases), f"{folder}: empty or duplicate cases")
    require(data["failures"] == 0, f"{folder}: standalone failures")
    return states


def delivery(folder, opt):
    data = load(folder / "delivery.json")
    row = data["results"]["tests_run_sample"][f"-O{opt}"]
    fallback = set(row["fallback_cases"])
    require(data["ok"] and row["pass"] == row["total"] > 0 and not row["fail"],
            f"{folder}: delivery verification failed")
    require(row["selfhost_pass"] + len(fallback) == row["total"] and
            fallback == row["fallback_detail"].keys(), f"{folder}: invalid fallback counts")
    return row, {f: v.partition(":")[0] for f, v in row["fallback_detail"].items()}


def compare(before, after, opt):
    a, old = delivery(before, opt)
    b, new = delivery(after, opt)
    require(a["total"] == b["total"], "delivery sample sizes differ")
    diff = transitions(standalone(before, opt), standalone(after, opt))
    moved = Counter((old.get(f, "self"), new.get(f, "self")) for f in old.keys() | new.keys()
                    if old.get(f) != new.get(f))
    return dict(total=b["total"], before=a["selfhost_pass"], after=b["selfhost_pass"],
                gained=sorted(old.keys() - new.keys()), lost=sorted(new.keys() - old.keys()),
                moves={f"{k} -> {v}": n for (k, v), n in sorted(moved.items())},
                reasons=dict(Counter(new.values())), standalone_changes=diff,
                regressions=[key for key, prev, curr in diff if prev == "ok" and curr != "ok"])


def first_diff(ref, seed):
    # Keep whitespace significant. Stop reading at the first mismatched line.
    with ref.open("rb") as left, seed.open("rb") as right:
        for number, (x, y) in enumerate(zip_longest(left, right), 1):
            if x != y:
                def short(line):
                    return None if line is None else line[:120].decode("utf8", "replace")
                return dict(line=number, ref=short(x), seed=short(y))
    return None


def modules(folder):
    pairs = {}
    for side, pattern, sep in (("ref", "ref/*/mod.s", "-v0-"), ("seed", "self/*/mod.s", "-")):
        for p in folder.glob(pattern):
            name, marker, _ = p.parent.name.rpartition(sep)
            require(name and marker, f"unrecognized cache path: {p}")
            if name == "_1_1entry_1_1":
                continue  # only the reference cache includes the entry
            pair = pairs.setdefault(name, {})
            require(side not in pair, f"duplicate {side} module {name}")
            pair[side] = p
    require(pairs, f"no paired cache data in {folder}")
    result = {}
    for name, pair in sorted(pairs.items()):
        if len(pair) != 2:
            result[name] = {"missing": "seed" if "ref" in pair else "ref"}
        else:
            d = first_diff(pair["ref"], pair["seed"])
            if d:
                result[name] = d
    return dict(total=len(pairs), differences=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="baseline run, or cache pair folder with --asm")
    parser.add_argument("after", type=Path, nargs="?")
    parser.add_argument("--asm", action="store_true", help="compare ref/ and self/ module caches")
    parser.add_argument("--json", type=Path, help="write complete changes to this file")
    parser.add_argument("--limit", type=int, default=3, help="maximum examples per section")
    args = parser.parse_args()
    if args.limit < 0 or args.asm != (args.after is None):
        parser.error("use BEFORE AFTER or --asm FOLDER, with a nonnegative limit")
    failed = False
    if args.asm:
        report = modules(args.before)
        diffs = report["differences"]
        print(f"modules={report['total']} differences={len(diffs)}")
        for name in list(diffs)[:args.limit]:
            print(name, json.dumps(diffs[name], ensure_ascii=False))
        failed = bool(diffs)
    else:
        report = {}
        for opt in (0, 2):
            row = report[f"-O{opt}"] = compare(args.before, args.after, opt)
            print(f"-O{opt} self={row['before']}->{row['after']}/{row['total']} "
                  f"+{len(row['gained'])} -{len(row['lost'])} "
                  f"standalone_changes={len(row['standalone_changes'])} moves={row['moves']}")
            for key in ("lost", "regressions", "gained"):
                if args.limit and row[key]:
                    print(f"  {key}: {row[key][:args.limit]}")
            failed |= bool(row["lost"] or row["regressions"])
    if args.json:
        args.json.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return int(failed)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.exit(f"invalid verification data: {exc}")
