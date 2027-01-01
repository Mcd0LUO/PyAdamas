"""Cold fixed point of the shipped compiler graph. No stage reads the object cache.
The independent whole-L5 oracle remains in tools/bootstrap_fixedpoint2.sh.
"""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import hashlib
import json
from multiprocessing import get_context
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

import build
import objects
import verify_reject
import parallel

ROOT = build.ROOT
SMOKE = ROOT / "tests/compiler/e2e_cases/rec_fact.py"
BENCH = ("collatz", "fib", "mandelbrot", "sieve", "binary_trees", "fannkuch",
         "fasta", "matmul", "nbody", "nqueens", "spectral_norm", "wordfreq")


def require_same(left, right, label):
    """Compare the actual streams, including any trailing bytes (not just hashes)."""
    with left.open("rb") as a, right.open("rb") as b:
        offset = 0
        while True:
            x, y = a.read(1 << 20), b.read(1 << 20)
            if x != y:
                first = next((i for i, (u,v) in enumerate(zip(x,y)) if u != v), min(len(x),len(y)))
                raise ValueError(f"{label}: {left.name} differs at byte {offset+first+1}")
            if not x:
                if not offset:
                    raise ValueError(f"{label}: empty result")
                return
            offset += len(x)


def command(cmd, wd, env, **kwargs):
    return subprocess.run(cmd, cwd=wd, env=env, timeout=180, check=True, **kwargs)


def compile_one(task):
    unit, total, parent, stage, number, env = task
    name = f"unit-{unit.index:03}"
    source = stage.parent / "inputs" / (name + ".py")
    destination = stage / "bootstrap/objects" / name
    destination.mkdir(parents=True)
    raw = destination / "native.s"
    obj = destination / "code.o"
    start = time.monotonic()
    # Use exactly the same source pathname at all three generations.
    command([parent, source.name, raw, "--mode=canonical"], source.parent, env)
    if source.read_bytes() != unit.source:
        raise ValueError(f"input changed: {source}")
    if number == 3:
        previous = stage.parent / "stage2/bootstrap/objects" / name
        require_same(previous / raw.name, raw, f"P1/P2 {name} raw assembly")
    data = raw.read_bytes()
    if b'\t.file 1 "' + source.name.encode() + b'"\n' not in data:
        raise ValueError(f"unexpected input path in {name}")
    adapted, layout = objects.assemble_unit(data, unit, total)
    prefix = f"--debug-prefix-map={destination}=./bootstrap/objects/{name}"
    command(["as", "--64", prefix, "-o", obj], destination, env, input=adapted)
    if number == 3:
        require_same(previous / obj.name, obj, f"P1/P2 {name} assembled objects")
    return dict(unit=unit.index, layout=layout, sha256=parallel.sha(obj),
                raw_sha256=hashlib.sha256(data).hexdigest(), asm_bytes=len(data),
                adapted_sha256=hashlib.sha256(adapted).hexdigest(), seconds=time.monotonic()-start)


def plan(work, jobs, cache_dir=None):
    tasks, digest, seconds = parallel.plan(parallel.units.DEFAULT_SHARDS, jobs, cache_dir=cache_dir)
    inputs = work / "inputs"
    inputs.mkdir()
    (inputs / "_pa_jobs.cpya").write_bytes(parallel.units.JOBS_ABI.read_bytes())
    for u in tasks:
        (inputs / f"unit-{u.index:03}.py").write_bytes(u.source)
    return tasks, digest, seconds


def generation(work, tasks, jobs, number, parent, runtime, env):
    start = time.monotonic()
    stage = work / f"stage{number}"
    stage.mkdir()
    (stage / "rt.o").symlink_to(runtime)
    local = dict(env, PYADAMAS_GC_THRESHOLD_MB="512", PYADAMAS_MODCACHE=str(stage / "modules"))
    # Dispatch largest units first (LPT) to minimize tail stragglers; restore unit order afterward.
    ordered = sorted(tasks, key=lambda u: (-len(u.source), u.index))
    args = [(unit, len(tasks), parent, stage, number, local) for unit in ordered]
    with ProcessPoolExecutor(max_workers=min(jobs, len(tasks)), mp_context=get_context("fork")) as pool:
        records = list(pool.map(compile_one, args))
    records.sort(key=lambda r: r["unit"])
    parallel.validate_objects(records)
    compiled = time.monotonic()
    parallel.link(stage, {"units": records}, local, "cc")
    compiler = stage / "pyadamas"
    if number == 3:
        require_same(parent, compiler, "stage2/stage3 binaries")
    result = dict(parent_sha256=parallel.sha(parent), sha256=parallel.sha(compiler),
                  objects_seconds=compiled-start, link_seconds=time.monotonic()-compiled,
                  seconds=time.monotonic()-start, units=records,
                  asm_bytes=sum(r["asm_bytes"] for r in records))
    print(f"stage{number}: {len(records)} fresh units, {result['seconds']:.2f}s, "
          f"{result['asm_bytes']} bytes asm, sha256={result['sha256']}", flush=True)
    return compiler, result


def emit(compiler, src, path, env, mode="canonical"):
    command([compiler, src, path, "--mode=" + mode], ROOT, env)
    if not path.stat().st_size:
        raise ValueError(f"empty assembly: {src}")
    return path


def execute(assembly, runtime, env):
    obj, exe = assembly.with_suffix(".o"), assembly.with_suffix(".exe")
    wd = assembly.parent
    command(["as", "--64", "-o", obj, assembly], wd, env)
    command(["cc", "-O0", "-o", exe, obj, runtime, "-lm", "-lpthread", "-ldl"], wd, env)
    res = subprocess.run([exe], cwd=wd, env=env, capture_output=True, timeout=120)
    if res.returncode < 0:
        raise RuntimeError(f"{exe} killed by signal {-res.returncode}")
    return res.returncode, res.stdout


def smoke(work, first, second, runtime, env):
    src = SMOKE
    a = emit(first, src, work / "smoke.s", env)
    require_same(a, emit(first, src, work / "repeat.s", env), "same source path")
    require_same(a, emit(second, src, work / "again.s", env), "stage1/stage2 smoke")
    ref = subprocess.run([sys.executable, src], cwd=work, capture_output=True, env=env, timeout=30)
    if execute(a, runtime, env) != (ref.returncode, ref.stdout):
        raise ValueError("stage1 smoke differs from CPython")
    alt = work / src.name
    shutil.copyfile(src, alt)
    other = emit(first, alt, work / "other.s", env).read_bytes()
    original = a.read_bytes()
    if str(src).encode() not in original or other == original:
        raise ValueError("smoke input path missing from assembly")
    # The emitter also encodes path strings as byte sequences. Compare
    # same-path output strictly, keep alternate-path diagnostics separately.
    return dict(same_path_emit_equal=True, alt_path_diff=True, mode="canonical")


def examples(full):
    tests = sorted((ROOT / "tests/compiler/e2e_cases").glob("*.py"))
    if len(tests) < 36:
        raise ValueError("incomplete e2e input set")
    if not full:
        tests = [tests[i * len(tests) // 12] for i in range(12)]
    return tests + [ROOT / "bench/compare" / (name+".py") for name in (BENCH if full else BENCH[:4])]


def compare(src, first, second, runtime, env, work):
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        wd = Path(tmp)
        try:
            left = emit(first, src, wd / "one.s", env, "auto")
        except subprocess.CalledProcessError as exc:
            if exc.returncode != 2 or (wd / "one.s").exists():
                raise
            reason = verify_reject.check(src, "auto", first, second)
            return dict(name=src.stem, result="verified_rejection", detail=reason)
        right = emit(second, src, wd / "two.s", env, "auto")
        require_same(left, right, f"stage1/stage2 {src}")
        if execute(left, runtime, env) != execute(right, runtime, env):
            raise ValueError(f"stage1/stage2 stdout or status differs: {src}")
        return dict(name=src.stem, result="equal", asm_equal=True, out_equal=True, rc_equal=True)


def verify(directory, work, jobs, guards, full, output, *, single=False):
    started = time.monotonic()
    runtime = directory / "rt.o"
    parent = directory / "pyadamas"
    meta = json.loads((directory / "bootstrap/build.json").read_bytes())
    if parallel.sha(parent) != meta["binary_sha256"]:
        raise ValueError("candidate does not match build manifest")
    env = dict(build.environment(directory), LC_ALL="C", TZ="UTC",
               CANON_IR_TEXT="0", PYADAMAS_IR_HANDOFF="1")
    # Partition planning is a pure function of the source tree; reuse the
    # build directory's cache. Objects and cold compilation stay uncached.
    tasks, digest, plan_sec = plan(work, jobs, directory / "bootstrap/plan-cache")
    if digest != meta["source_sha256"]:
        raise ValueError("candidate is stale: rebuild the compiler first")
    result = dict(kind="partitioned-fixedpoint", stage0_sha256=meta["binary_sha256"],
                  rt_o_sha256=parallel.sha(runtime), source_sha256=digest,
                  cache={"enabled":0, "hit":0}, plan_seconds=plan_sec, stages=[])
    stage1, r1 = generation(work, tasks, jobs, 1, parent, runtime, env)
    if single:
        # Run the freshly linked compiler, not just --version. The merge
        # gate separately checks both opt levels on the frozen candidate.
        assembly = emit(stage1, SMOKE, work / "smoke.s", env)
        reference = subprocess.run([sys.executable, SMOKE], cwd=work, capture_output=True,
                                   env=env, timeout=30, check=True)
        if execute(assembly, runtime, env) != (reference.returncode, reference.stdout):
            raise ValueError("self-built compiler smoke differs from CPython")
        if (parallel.sha(parent) != meta["binary_sha256"] or parallel.sha(runtime) != result["rt_o_sha256"]
                or parallel.sha(stage1) != r1["sha256"]):
            raise ValueError("self-build inputs or output changed")
        result.update(kind="single-selfbuild", stages=[r1], smoke_matches_cpython=True,
                      verdict={"result":"selfbuilt"}, seconds=time.monotonic()-started)
        parallel.write_atomic(output, json.dumps(result, indent=2)+"\n")
        print(f"Fresh self-build and CPython smoke passed in {result['seconds']:.2f}s (not a fixed point)")
        return
    guard_log = output.with_name(output.stem+"-standalone.json")
    cmd = [sys.executable, ROOT / "tools/selfhost_standalone.py", "--seed", stage1,
           "--rt-o", runtime, "--jobs", str(guards), "--json", guard_log]
    with subprocess.Popen(cmd, cwd=ROOT, env=env) as guard:
        try:
            stage2, r2 = generation(work, tasks, jobs, 2, stage1, runtime, env)
            stage3, r3 = generation(work, tasks, jobs, 3, stage2, runtime, env)
            result["stages"] = [r1, r2, r3]
            result["path_contract"] = smoke(work, stage1, stage2, runtime, env)
            with ThreadPoolExecutor(max_workers=min(jobs, 12)) as pool:
                rows = list(pool.map(lambda src: compare(src, stage1, stage2, runtime, env, work),
                                     examples(full)))
            if guard.wait() != 0:
                raise RuntimeError("stage1 independent guard failed")
        finally:
            if guard.poll() is None:
                guard.terminate()
    report = json.loads(guard_log.read_bytes())
    if (report["seed_sha256"] != r1["sha256"] or report["rt_sha256"] != result["rt_o_sha256"]
            or report["failures"] or len(report["cases"]) < 213):
        raise ValueError("stage1 standalone report inconsistent")
    if (parallel.sha(parent) != meta["binary_sha256"] or parallel.sha(runtime) != result["rt_o_sha256"]
            or r2["parent_sha256"] != r1["sha256"] or r3["parent_sha256"] != r2["sha256"]):
        raise ValueError("fixed-point inputs changed during verification")
    rejected = sum(row["result"] == "verified_rejection" for row in rows)
    result.update(standalone={"verified": 1}, tables={"equiv": rows},
                  fixedpoint={"p1_p2_equal": True, "binaries_equal": True},
                  equiv=dict(total=len(rows), compared=len(rows)-rejected, rejected=rejected,
                             diff=0, skip=0, asm_diff=0),
                  verdict=dict(result="verified", fixed_point=1, binaries_equal=True, equiv_diff=0),
                  seconds=time.monotonic()-started)
    parallel.write_atomic(output, json.dumps(result, indent=2)+"\n")
    print(f"Partitioned fixed point: {len(tasks)} raw assemblies and objects equal, "
          f"stage2 == stage3, {len(rows)-rejected} program comparisons, {rejected} verified refusals, {result['seconds']:.2f}s")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--jobs", type=int, required=True)
    parser.add_argument("--guards", type=int, default=1)
    parser.add_argument("--json", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--full", action="store_true")
    mode.add_argument("--single", action="store_true", help="one cold generation and an executable smoke check")
    args = parser.parse_args()
    if min(args.jobs, args.guards) < 1:
        parser.error("positive worker counts required")
    with tempfile.TemporaryDirectory(prefix="pa-cold-fp-") as tmp:
        verify(args.directory.resolve(), Path(tmp), args.jobs, args.guards, args.full, args.json.resolve(), single=args.single)
