"""Build the Windows x86-64 runtime archive from self-hosted bridges and kernels."""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import build as bootstrap_build  # noqa: E402
import runtime_selfhost as pilot  # noqa: E402


def win64_seed(pin):
    if "win64_seed_file" in pin and "win64_seed_sha256" in pin:
        return pin["win64_seed_file"], pin["win64_seed_sha256"]
    return bootstrap_build.host_seed(pin)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--work", type=Path, default=None)
    args = parser.parse_args()
    pin = bootstrap_build.seed_info()
    source = bootstrap_build.ensure_source_seed(bootstrap_build.CURRENT)
    seed, _, _ = bootstrap_build.ensure_seed(
        source, args.build_dir / "bootstrap/seed-cache", win64_seed(pin)[1],
        "seed.exe" if os.name == "nt" else "seed")
    pilot.NATIVE = args.build_dir
    pilot.COMPILER = seed
    pilot.TARGET = "win64"
    work = args.work or (args.build_dir / "runtime-selfhost-win64")
    work.mkdir(parents=True, exist_ok=True)
    candidate, _ = pilot.build(work, use_reference=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    candidate.replace(args.output)
    print(f"self-hosted Win64 runtime: {args.output}")


if __name__ == "__main__":
    main()
