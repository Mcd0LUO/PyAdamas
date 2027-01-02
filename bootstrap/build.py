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
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / "bootstrap"


CURRENT = "current"
SEED_LOCKS = {CURRENT: "seed.lock"}


def seed_info(revision=CURRENT):
    lines = (BOOT / SEED_LOCKS[revision]).read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def host_seed(pin):
    if os.name == "nt" and "win64_seed_file" in pin and "win64_seed_sha256" in pin:
        return pin["win64_seed_file"], pin["win64_seed_sha256"]
    return pin["seed_file"], pin["seed_sha256"]


def host_seed_url(pin):
    if os.name == "nt" and "win64_seed_url" in pin:
        return pin["win64_seed_url"]
    return pin.get("seed_url", "")


def seed_cache_dir():
    raw = os.environ.get("PYADAMAS_SEED_CACHE", "")
    if raw:
        return Path(raw)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData/Local")
        return Path(base) / "PyAdamas" / "seeds"
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "pyadamas" / "seeds"


def verify_seed_archive(path, expected, compressed=True):
    opener = lzma.open if compressed else open
    digest = hashlib.sha256()
    with opener(path, "rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest() == expected


def download_seed(url, expected, name, cache_dir=None):
    cache = cache_dir or seed_cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / Path(name).name
    compressed = Path(name).suffix == ".xz"
    if target.is_file():
        try:
            if verify_seed_archive(target, expected, compressed):
                return target
        except (OSError, lzma.LZMAError):
            pass
    if os.environ.get("PYADAMAS_OFFLINE") == "1":
        raise SystemExit(
            f"bootstrap seed missing offline: {target} (expected {expected}); "
            "use -DPYADAMAS_SEED=<path> or pre-populate PYADAMAS_SEED_CACHE"
        )
    mirror = os.environ.get("PYADAMAS_SEED_MIRROR", "").rstrip("/")
    fetch_url = mirror + "/" + url.rsplit("/", 1)[-1] if mirror else url
    last = None
    for attempt in range(3):
        tmp = None
        try:
            with urllib.request.urlopen(fetch_url, timeout=60) as resp:
                with tempfile.NamedTemporaryFile(dir=cache, delete=False) as tf:
                    tmp = Path(tf.name)
                    while block := resp.read(1024 * 1024):
                        tf.write(block)
            if not verify_seed_archive(tmp, expected, compressed):
                raise SystemExit("bootstrap seed digest mismatch; refusing to execute")
            for rep_try in range(5):
                try:
                    os.replace(tmp, target)
                    return target
                except PermissionError as exc:
                    if target.is_file():
                        try:
                            if verify_seed_archive(target, expected, compressed):
                                tmp.unlink(missing_ok=True)
                                return target
                        except (OSError, lzma.LZMAError):
                            pass
                    if rep_try == 4:
                        raise exc
                    time.sleep(0.2 * (rep_try + 1))
        except SystemExit:
            if tmp and tmp.exists():
                tmp.unlink()
            raise
        except (OSError, lzma.LZMAError, urllib.error.URLError) as exc:
            if tmp and tmp.exists():
                tmp.unlink()
            last = exc
            if attempt < 2:
                time.sleep(1 + attempt)
    raise SystemExit(f"failed to download bootstrap seed {fetch_url}: {last}")


def ensure_source_seed(revision, source=None):
    pin = seed_info(revision)
    file, expected = host_seed(pin)
    default = BOOT / file
    if source is None:
        source = default
    if source.is_file():
        return source
    if source.resolve() != default.resolve():
        return source
    url = host_seed_url(pin)
    if not url:
        raise SystemExit(f"bootstrap seed missing: {source} (no seed_url in lock)")
    return download_seed(url, expected, file)


def unpack_current(target):
    pin = seed_info(CURRENT)
    unpack(ensure_source_seed(CURRENT), target, host_seed(pin)[1])


def normalize_target(raw):
    if raw in ("", "auto"):
        return "x86_64-win64" if os.name == "nt" else "x86_64-sysv"
    if raw in ("sysv", "x86_64-sysv", "linux"):
        return "x86_64-sysv"
    if raw in ("win64", "x86_64-win64", "windows"):
        return "x86_64-win64"
    raise SystemExit(f"unsupported bootstrap target: {raw}")


def unpack(source, target, expected=None):
    # The selector is explicit. Never trust a different revision on failure.
    if expected is None:
        expected = host_seed(seed_info())[1]
    if platform.machine().lower() not in ("x86_64", "amd64"):
        raise SystemExit("native bootstrap requires x86-64 / AMD64")
    if expected and platform.system() not in ("Linux", "Windows"):
        raise SystemExit("pinned native seed requires Linux or Windows x86-64")
    opener = lzma.open if source.suffix == ".xz" else open
    digest = hashlib.sha256()
    with opener(source, "rb") as src, target.open("xb") as dst:
        while block := src.read(1024 * 1024):
            digest.update(block)
            dst.write(block)
    got = digest.hexdigest()
    if expected and got != expected:
        raise SystemExit("bootstrap seed digest mismatch; refusing to execute")
    target.chmod(0o755)
    return got


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def source_tree_sha256():
    """Manifest-ordered digest of the compiler shards that feed the build."""
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import selfhost_manifest
    return selfhost_manifest.shard_digest()


def ensure_seed(source, cache_dir, expected=None, binary_name="seed"):
    """Return a cached unpacked seed after verifying its SHA-256 on disk."""
    start = time.monotonic()
    src_sha = file_sha256(source)
    entry = cache_dir / src_sha
    entry.mkdir(parents=True, exist_ok=True)
    cached = entry / binary_name
    meta_path = entry / f"{binary_name}.json"
    try:
        meta = json.loads(meta_path.read_bytes())
        want = meta["seed_sha256"]
        if (meta.get("source_sha256") == src_sha and want
                and (not expected or want == expected) and cached.is_file()):
            got = file_sha256(cached)
            if got == want and (not expected or got == expected):
                if os.name != "nt" and not (cached.stat().st_mode & 0o111):
                    cached.chmod(0o755)
                return cached, got, time.monotonic() - start
    except (OSError, KeyError, ValueError, TypeError):
        pass
    with tempfile.TemporaryDirectory(dir=entry) as tmp:
        staged = Path(tmp) / binary_name
        got = unpack(source, staged, expected)
        os.replace(staged, cached)
    with tempfile.NamedTemporaryFile(dir=entry, mode="w", delete=False) as tf:
        tf.write(json.dumps({"source_sha256": src_sha, "seed_sha256": got}) + "\n")
    os.replace(tf.name, meta_path)
    return cached, got, time.monotonic() - start


def environment(build, target="x86_64-sysv"):
    # Keep user tuning and old switching scripts out of compiler generation.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYADAMAS_", "CANON_", "BOOTSTRAP_"))}
    env.update(PYADAMAS_NO_FALLBACK="1", PYADAMAS_TARGET=target,
               PYADAMAS_RT_O=str(build / "rt.o"),
               PYADAMAS_WIN64_RT=str(build / "rt_win64_full.a"),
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


def serial(build, source_seed, env, expected, target="x86_64-sysv", cc="cc"):
    """One original translation unit, selected explicitly for reference tests."""
    env["PYADAMAS_TRAIN_SPLICE_CACHE"] = str(build / "bootstrap/cache")
    start = time.monotonic()
    seed, got_sha, _ = ensure_seed(
        source_seed, build / "bootstrap/seed-cache", expected,
        "seed.exe" if os.name == "nt" else "seed",
    )
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        source = splice(build / "bootstrap", env)
        out_name = "pyadamas.exe" if target == "x86_64-win64" else "pyadamas"
        candidate = Path(tmp) / out_name
        compiled = time.monotonic()
        if target == "x86_64-win64":
            obj = Path(tmp) / "compiler.o"
            jobs_o = Path(tmp) / "pa_jobs_win.o"
            subprocess.run([seed, "build", "--target=win64", "-O0", "-c", "-o", obj, source], cwd=ROOT, env=env, check=True)
            subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror",
                            f"-ffile-prefix-map={ROOT}=.", f"-fmacro-prefix-map={ROOT}=.",
                            f"-fdebug-prefix-map={ROOT}=.", "-c",
                            BOOT / "pa_jobs_win.c", "-o", jobs_o], cwd=ROOT, env=env, check=True)
            import parallel
            rt_lib = parallel.win64_runtime(build, got_sha)
            subprocess.run([cc, "-o", candidate, obj, jobs_o, "-u", "pa_win32_init",
                            rt_lib, "-lws2_32", "-ladvapi32",
                            "-Wl,--stack,16777216,--no-insert-timestamp"], cwd=ROOT, env=env, check=True)
            if os.name == "nt":
                subprocess.run([candidate, "--version"], cwd=ROOT, env=env, check=True)
        else:
            subprocess.run([seed, "build", "-O0", "-o", candidate, source], cwd=ROOT, env=env, check=True)
            subprocess.run([candidate, "--version"], cwd=ROOT, env=env, check=True)
        candidate.replace(build / out_name)
    return {"mode": "serial", "target": target, "prepare_seconds": compiled - start,
            "compiler_seconds": time.monotonic() - compiled,
            "seed_sha256": got_sha,
            "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()}


def worker_limit():
    import units
    if not hasattr(os, "sysconf") or not hasattr(os, "sched_getaffinity"):
        return max(1, min(8, os.cpu_count() or 2))
    # The root, pool and large dispatchers need more memory than ordinary units.
    available = os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    try:
        cg = Path("/sys/fs/cgroup")
        free = int((cg / "memory.max").read_text()) - int((cg / "memory.current").read_text())
        available = min(available, free)
    except (OSError, ValueError):
        pass
    return max(1, min(units.UNIT_COUNT, len(os.sched_getaffinity(0)), (available - 2**31) // (800 << 20)))


def prepare(source, seed_cache, jobs, expected, binary_name="seed", plan_cache=None):
    """Prepare verified seed binary and partitioned compilation inputs."""
    import parallel
    seed, seed_digest, seconds = ensure_seed(source, seed_cache, expected, binary_name)
    plan_jobs = 1 if os.name == "nt" else jobs
    return seed, seed_digest, parallel.plan(parallel.units.DEFAULT_SHARDS, plan_jobs, cache_dir=plan_cache), seconds


def main():
    import parallel
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--seed-revision", choices=SEED_LOCKS, default=CURRENT)
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--allow-unpinned-seed", action="store_true")
    parser.add_argument("--target", default="auto")
    parser.add_argument("--phase", choices=("objects", "link", "all", "serial"), default="all")
    parser.add_argument("--jobs", type=int, default=0, help="concurrent compiler workers; 0 = automatic")
    parser.add_argument("--cc", default="")
    args = parser.parse_args()
    target = normalize_target(args.target)
    cc = args.cc or ("x86_64-w64-mingw32-gcc" if (target == "x86_64-win64" and os.name != "nt") else ("gcc" if target == "x86_64-win64" else "cc"))
    pin = seed_info(args.seed_revision)
    default_file, default_sha = host_seed(pin)
    source_seed = args.seed or BOOT / default_file
    source_seed = ensure_source_seed(args.seed_revision, source_seed)
    expected = False if args.allow_unpinned_seed else default_sha
    if not 0 <= args.jobs <= parallel.units.UNIT_COUNT:
        parser.error(f"--jobs must be between 0 and {parallel.units.UNIT_COUNT}")
    build = args.build_dir.resolve()
    work = build / "bootstrap"
    work.mkdir(exist_ok=True, parents=True)
    req_rt = build / ("rt_win64_full.a" if target == "x86_64-win64" else "rt.o")
    if args.phase != "objects" and not req_rt.is_file():
        raise SystemExit(f"Missing {req_rt.name}; build the runtime target first")
    env = environment(build, target)
    manifest = work / "objects.json"
    out_name = "pyadamas.exe" if target == "x86_64-win64" else "pyadamas"
    if args.phase == "serial":
        stats = serial(build, source_seed, env, expected, target=target, cc=cc)
    else:
        if args.phase != "link":
            start = time.monotonic()
            jobs = args.jobs or worker_limit()
            seed_name = "seed.exe" if os.name == "nt" else "seed"
            seed, seed_digest, inputs, unpack_seconds = prepare(
                source_seed, work / "seed-cache", jobs, expected,
                binary_name=seed_name, plan_cache=work / "plan-cache",
            )
            ready = time.monotonic()
            record = parallel.generate(build, seed, seed_digest, jobs, parallel.units.DEFAULT_SHARDS, env, inputs, target=target)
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
        if not args.allow_unpinned_seed and record["seed_sha256"] != default_sha:
            raise SystemExit("incompatible object seed")
        parallel.link(build, record, env, cc, target=target)
        stats = {k:v for k,v in record.items() if k != "units"}
        stats.update(mode="partitioned", link_seconds=time.monotonic()-start, units=len(record["units"]))
    stats["seed_revision"] = args.seed_revision
    stats["seed_commit"] = pin.get("win64_seed_commit", pin["seed_commit"]) if os.name == "nt" else pin["seed_commit"]
    stats["shards_sha256"] = source_tree_sha256()
    stats["binary_sha256"] = parallel.sha(build / out_name)
    if args.phase != "objects":
        rt_used = req_rt
        if target == "x86_64-win64":
            import parallel as _p_rt
            rt_used = _p_rt.win64_runtime(build, stats.get("seed_sha256", ""))
        stats["rt_sha256"] = parallel.sha(rt_used)
    parallel.write_atomic(work / "build.json", json.dumps(stats, indent=2) + "\n")
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
