#!/usr/bin/env python3
"""Linux: compare compiler asm output, median paired time and process peak RSS."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CASES = ("decimal_arith_format_context", "stdlib_statistics_compare", "vect_stride_scatter", "exc_direct_shapes",
         "match_pattern_basics", "match_class_patterns", "generator_frame_binding",
         "dynamic_typed_boundaries", "closure_unpacked_names", "augassign_target_once")


def compile_one(binary, opt, case, dest, env):
    args = [binary, "asm", f"-O{opt}", "-o", dest, f"tests/run/{case}.py"]
    dest.unlink(missing_ok=True)
    with tempfile.TemporaryFile() as errors:
        start = time.perf_counter_ns()
        with subprocess.Popen(args, cwd=ROOT, env=env, stderr=errors) as proc:
            _, status, usage = os.wait4(proc.pid, 0)
            proc.returncode = os.waitstatus_to_exitcode(status)
            elapsed = time.perf_counter_ns() - start
            if proc.returncode:
                errors.seek(0)
                raise RuntimeError(f"{args}: {errors.read().decode(errors='replace')}")
    return {"ns": elapsed, "rss_kib": usage.ru_maxrss,
            "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}


def measure(binaries, cases, rounds, dest):
    env = dict(os.environ, PYADAMAS_CODEGEN_JOBS="1", PYADAMAS_NO_PROGCACHE="1",
               PYADAMAS_STDLIB_DIR=str(ROOT / "stdlib"))
    keys = list(binaries)
    samples = []
    reference = {}
    # Warm up once, then rotate the first compiler and reverse every other cycle.
    for index in range(-1, rounds):
        offset = index % len(keys)
        order = keys[offset:] + keys[:offset]
        if (index // len(keys)) % 2:
            order.reverse()
        for opt in ((0, 2) if index % 2 == 0 else (2, 0)):
            for key in order:
                rows = {}
                for case in cases:
                    row = compile_one(binaries[key], opt, case, dest, env)
                    expected = reference.setdefault((opt, case), row["sha256"])
                    if row["sha256"] != expected:
                        raise ValueError(f"assembly differs: {key} -O{opt} {case}, round {index}")
                    rows[case] = row
                if index >= 0:
                    samples.append({"round": index, "opt": opt, "binary": key, "cases": rows})
    return samples


def summarize(samples, keys):
    for opt in (0, 2):
        batches = {}
        for row in samples:
            if row["opt"] != opt:
                continue
            values = row["cases"].values()
            batches.setdefault(row["binary"], []).append((
                sum(v["ns"] for v in values) / 1e6, max(v["rss_kib"] for v in values)))
        for key in keys:
            results = []
            for values, base in zip(zip(*batches[key]), zip(*batches[keys[0]])):
                delta = median((x / y - 1) * 100 for x, y in zip(values, base))
                results.append(f"{median(values):.2f} ({delta:+.2f}%)")
            print(f"O{opt} {key}: {results[0]} ms, {results[1]} KiB")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", nargs="+", help="label=path; first compiler is the baseline")
    parser.add_argument("--cpu", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--case", action="append", choices=CASES)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    binaries = {}
    for spec in args.compiler:
        label, _, path = spec.partition("=")
        if not label or label in binaries or not Path(path).is_file():
            parser.error(f"invalid compiler: {spec}")
        binaries[label] = Path(path).resolve()
    if len(binaries) < 2 or args.rounds < 1 or args.json.exists():
        parser.error("need two compilers, positive rounds and a new output path")
    os.sched_setaffinity(0, {args.cpu})
    # Loading the same compiler from different build trees can shift its peak RSS.
    # Copy (not symlink) to equal-length names beside a common output location.
    versions = {}
    with tempfile.TemporaryDirectory(dir=args.json.resolve().parent) as tmp:
        staged = {}
        for index, (key, binary) in enumerate(binaries.items()):
            target = Path(tmp) / f"compiler-{index:04d}"
            shutil.copyfile(binary, target)
            target.chmod(0o700)
            versions[key] = hashlib.sha256(target.read_bytes()).hexdigest()
            staged[key] = target
        samples = measure(staged, list(dict.fromkeys(args.case or CASES)), args.rounds,
                          Path(tmp) / "program.s")
    with args.json.open("x") as out:
        json.dump({"cpu": args.cpu, "sha256": versions, "samples": samples}, out)
    summarize(samples, list(binaries))


if __name__ == "__main__":
    main()
