"""Build the compiler offline from the archived R89 seed and the C runtime."""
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


def seed_info():
    lines = (BOOT / "seed.lock").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def unpack(source, target):
    # Verify the bytes actually executed, including when the user supplies a raw seed.
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("R89 bootstrap requires Linux x86-64")
    opener = lzma.open if source.suffix == ".xz" else open
    digest = hashlib.sha256()
    with opener(source, "rb") as src, target.open("xb") as dst:
        while block := src.read(1024 * 1024):
            digest.update(block)
            dst.write(block)
    if digest.hexdigest() != seed_info()["seed_sha256"]:
        raise SystemExit("R89 seed digest mismatch; refusing to execute")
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--seed", type=Path, default=BOOT / seed_info()["seed_file"])
    args = parser.parse_args()
    build = args.build_dir.resolve()
    if not (build / "rt.o").is_file():
        raise SystemExit("Missing rt.o; build the pyadamas_rt target first")
    env = environment(build)
    env["PYADAMAS_TRAIN_SPLICE_CACHE"] = str(build / "bootstrap/cache")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        seed = Path(tmp) / "seed"
        unpack(args.seed, seed)
        source = splice(build / "bootstrap", env)
        candidate = Path(tmp) / "pyadamas"
        compiled = time.monotonic()
        subprocess.run([seed, "build", "-O0", "-o", candidate, source], cwd=ROOT, env=env, check=True)
        subprocess.run([candidate, "--version"], cwd=ROOT, env=env, check=True)
        candidate.replace(build / "pyadamas")
    stats = {"prepare_seconds": compiled - start, "compiler_seconds": time.monotonic() - compiled,
             "seed_sha256": seed_info()["seed_sha256"],
             "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
             "binary_sha256": hashlib.sha256((build / "pyadamas").read_bytes()).hexdigest()}
    (build / "bootstrap/build.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
