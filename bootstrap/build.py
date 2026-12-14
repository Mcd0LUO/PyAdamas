"""Build offline with the selected verified native seed and the C runtime."""
import argparse
import hashlib
import json
import lzma
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / "bootstrap"


SEED_LOCKS = {"R93": "seed.lock", "R89": "r89.lock"}
REFERENCE = "R89"  # Historical canonical and refusal oracle, not the rolling seed.


def seed_info(revision="R93"):
    lines = (BOOT / SEED_LOCKS[revision]).read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def unpack_reference(target):
    pin = seed_info(REFERENCE)
    unpack(BOOT / pin["seed_file"], target, pin["seed_sha256"])


def unpack(source, target, expected=None):
    # The selector is explicit. Never trust a different revision on failure.
    if expected is None:
        expected = seed_info()["seed_sha256"]
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("native bootstrap requires Linux x86-64")
    opener = lzma.open if source.suffix == ".xz" else open
    digest = hashlib.sha256()
    with opener(source, "rb") as src, target.open("xb") as dst:
        while block := src.read(1024 * 1024):
            digest.update(block)
            dst.write(block)
    if digest.hexdigest() != expected:
        raise SystemExit("bootstrap seed digest mismatch; refusing to execute")
    target.chmod(0o755)


def environment(build):
    # Keep user tuning and old switching scripts out of compiler generation.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYADAMAS_", "CANON_", "BOOTSTRAP_"))}
    env.update(PYADAMAS_NO_FALLBACK="1", PYADAMAS_RT_O=str(build / "rt.o"),
               PYADAMAS_STDLIB_DIR=str(ROOT / "stdlib"), PYADAMAS_MODCACHE=str(build / "modcache"))
    return env


def splice(work, env):
    cmd = [sys.executable, ROOT / "tools/selfhost_splice.py", "gen", "--l5-only", "--work", work]
    log = work / "splice.log"
    work.mkdir(parents=True, exist_ok=True)
    with log.open("w") as out:
        result = subprocess.run(cmd, cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT)
    if result.returncode:
        raise SystemExit(f"compiler assembly failed; see {log}")
    return work / "amal/L5_full.py"


def serial(build, source_seed, env, expected):
    """One original translation unit, selected explicitly for reference tests."""
    env["PYADAMAS_TRAIN_SPLICE_CACHE"] = str(build / "bootstrap/cache")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        seed = Path(tmp) / "seed"
        unpack(source_seed, seed, expected)
        source = splice(build / "bootstrap", env)
        candidate = Path(tmp) / "pyadamas"
        compiled = time.monotonic()
        subprocess.run([seed, "build", "-O0", "-o", candidate, source], cwd=ROOT, env=env, check=True)
        subprocess.run([candidate, "--version"], cwd=ROOT, env=env, check=True)
        candidate.replace(build / "pyadamas")
    return {"mode": "serial", "prepare_seconds": compiled - start,
            "compiler_seconds": time.monotonic() - compiled,
            "seed_sha256": expected,
            "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()}


def worker_limit():
    # The root, pool and large dispatchers need more memory than ordinary units.
    available = os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    try:
        cg = Path("/sys/fs/cgroup")
        free = int((cg / "memory.max").read_text()) - int((cg / "memory.current").read_text())
        available = min(available, free)
    except (OSError, ValueError):
        pass
    return max(1, min(19, len(os.sched_getaffinity(0)), (available - 2**31) // (800 << 20)))


def unpack_timed(source, target, elapsed, expected):
    start = time.monotonic()
    unpack(source, target, expected)
    elapsed.value = time.monotonic() - start


def prepare(source, target, jobs, expected):
    """Plan sources while verifying the seed. No objects before a successful join."""
    from multiprocessing import get_context
    import parallel
    start = time.monotonic()
    if jobs <= 1:
        unpack(source, target, expected)
        seconds = time.monotonic() - start
        return parallel.plan(18, 1), seconds
    ctx = get_context("fork")
    elapsed = ctx.RawValue("d")
    child = ctx.Process(target=unpack_timed, args=(source, target, elapsed, expected))
    child.start()
    try:
        inputs = parallel.plan(18, jobs - 1)
    finally:
        child.join()
    if child.exitcode != 0 or not os.access(target, os.X_OK):
        raise SystemExit("offline seed verification failed; no compiler was run")
    return inputs, elapsed.value


def main():
    import parallel
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--seed-revision", choices=SEED_LOCKS, default="R93")
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--phase", choices=("objects", "link", "all", "serial"), default="all")
    parser.add_argument("--jobs", type=int, default=0, help="concurrent compiler workers; 0 = automatic")
    parser.add_argument("--cc", default="cc")
    args = parser.parse_args()
    pin = seed_info(args.seed_revision)
    expected = pin["seed_sha256"]
    source_seed = args.seed or BOOT / pin["seed_file"]
    if not 0 <= args.jobs <= 19:
        parser.error("--jobs must be between 0 and 19")
    build = args.build_dir.resolve()
    work = build / "bootstrap"
    work.mkdir(exist_ok=True, parents=True)
    if args.phase != "objects" and not (build / "rt.o").is_file():
        raise SystemExit("Missing rt.o; build the pyadamas_rt target first")
    env = environment(build)
    manifest = work / "objects.json"
    if args.phase == "serial":
        stats = serial(build, source_seed, env, expected)
    else:
        if args.phase != "link":
            start = time.monotonic()
            with tempfile.TemporaryDirectory(dir=build) as tmp:
                seed = Path(tmp) / "seed"
                jobs = args.jobs or worker_limit()
                inputs, unpack_seconds = prepare(source_seed, seed, jobs, expected)
                ready = time.monotonic()
                record = parallel.generate(build, seed, expected, jobs, 18, env, inputs)
            record["seed_revision"] = args.seed_revision
            record["unpack_seconds"] = unpack_seconds
            record["prepare_seconds"] = ready - start
            parallel.write_atomic(manifest, json.dumps(record, indent=2) + "\n")
            print(f"native objects: {record['hits']}/{len(record['units'])} cached, "
                  f"{record['jobs']} workers, {time.monotonic()-start:.2f}s")
            if args.phase == "objects":
                return
        start = time.monotonic()
        record = json.loads(manifest.read_bytes())
        if record["seed_sha256"] != expected:
            raise SystemExit("incompatible object seed")
        parallel.link(build, record, env, args.cc)
        stats = {k:v for k,v in record.items() if k != "units"}
        stats.update(mode="partitioned", link_seconds=time.monotonic()-start, units=len(record["units"]))
    stats["seed_revision"] = args.seed_revision
    stats["seed_commit"] = pin["seed_commit"]
    stats["binary_sha256"] = parallel.sha(build / "pyadamas")
    parallel.write_atomic(work / "build.json", json.dumps(stats, indent=2) + "\n")
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
