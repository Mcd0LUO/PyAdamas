"""Build the default Linux x86-64 runtime from self-hosted bridges and kernels."""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import build as bootstrap_build  # noqa: E402
import runtime_selfhost as pilot  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--work", type=Path, default=None)
    parser.add_argument("--prefix", default="")
    parser.add_argument("--asan", action="store_true")
    args = parser.parse_args()
    pin = bootstrap_build.seed_info()
    source = bootstrap_build.ensure_source_seed(bootstrap_build.CURRENT)
    seed, _, _ = bootstrap_build.ensure_seed(
        source, args.build_dir / "bootstrap/seed-cache", bootstrap_build.host_seed(pin)[1])
    pilot.NATIVE = args.build_dir
    pilot.COMPILER = seed
    work_name = "runtime-selfhost-asan" if args.asan else "runtime-selfhost-default"
    work = args.work or (args.build_dir / work_name)
    work.mkdir(parents=True, exist_ok=True)
    candidate, _ = pilot.build(work, use_reference=False, prefix=args.prefix, asan=args.asan)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    candidate.replace(args.output)
    print(f"self-hosted runtime: {args.output}")


if __name__ == "__main__":
    main()
