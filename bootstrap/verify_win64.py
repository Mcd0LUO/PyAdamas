"""Cold Win64 fixed point. Native on Windows, explicit Wine mode on Linux."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import build
import parallel

TARGET = "x86_64-win64"


def generation(stage, compiler, runtime, inputs, args):
    stage.mkdir()
    shutil.copyfile(runtime, stage / runtime.name)
    env = build.environment(stage, TARGET)
    driver = compiler
    if args.wine:
        driver = stage / "driver"
        driver.write_text('#!/bin/sh\nexec wine "$WIN_COMPILER" "$@"\n', encoding="ascii")
        driver.chmod(0o700)
        env["WIN_COMPILER"] = str(compiler)
        env["PYADAMAS_STDLIB_DIR"] = "Z:" + str(build.ROOT / "stdlib").replace("/", chr(92))
    shards = parallel.units.DEFAULT_SHARDS
    total = parallel.units.UNIT_COUNT
    record = parallel.generate(stage, driver, parallel.sha(compiler), args.jobs, shards, env, inputs, target=TARGET)
    if record["hits"] or len(record["units"]) != total:
        raise ValueError(f"expected {total} freshly compiled units")
    parallel.link(stage, record, env, args.cc, target=TARGET)
    result = stage / "pyadamas.exe"
    subprocess.run((["wine"] if args.wine else []) + [result, "--version"], env=env, check=True)
    return result, {"source": record["source_sha256"], "seed": record["seed_sha256"],
                    "objects": [u["sha256"] for u in record["units"]], "binary": parallel.sha(result)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--cc", default="gcc" if os.name == "nt" else "x86_64-w64-mingw32-gcc")
    parser.add_argument("--jobs", type=int, default=4, choices=range(1, parallel.units.UNIT_COUNT + 1))
    parser.add_argument("--wine", action="store_true")
    args = parser.parse_args()
    if args.wine != (os.name != "nt"):
        parser.error("use --wine only on a non-Windows host")
    root = args.directory.resolve()
    runtime = root / "rt_win64_full.a"
    compiler = root / "pyadamas.exe"
    report = root / "bootstrap/win64-fixedpoint.json"
    report.parent.mkdir(exist_ok=True)
    result = {"host": "wine" if args.wine else "windows", "passed": False,
              "stage1": parallel.sha(compiler), "runtime": parallel.sha(runtime)}
    parallel.write_atomic(report, json.dumps(result, indent=2))
    inputs = parallel.plan(parallel.units.DEFAULT_SHARDS, 1, cache_dir=root / "bootstrap/plan-cache")
    with tempfile.TemporaryDirectory(dir=root) as temp:
        for number in (2, 3):
            key = f"stage{number}"
            compiler, result[key] = generation(Path(temp) / key, compiler, runtime, inputs, args)
            parallel.write_atomic(report, json.dumps(result, indent=2))
        for field in ("source", "objects", "binary"):
            if result["stage2"][field] != result["stage3"][field]:
                raise ValueError(f"Win64 stage2/stage3 mismatch: {field}")
        result["passed"] = True
        parallel.write_atomic(report, json.dumps(result, indent=2))
        print(f"{result['host']}: {parallel.units.UNIT_COUNT} objects equal; stage2 == stage3")


if __name__ == "__main__":
    main()
