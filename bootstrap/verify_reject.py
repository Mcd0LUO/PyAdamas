"""Require identical clean refusal by both native stages and the pinned reference."""
from pathlib import Path
import subprocess
import sys
import tempfile

import build


def check(src, mode, first, second):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        reference = work / "seed"
        build.unpack(build.BOOT / build.seed_info()["seed_file"], reference)
        env = build.environment(work)
        expected = None
        for i, compiler in enumerate((reference, first, second)):
            asm = work / f"out{i}.s"
            run = subprocess.run([compiler, src, asm, "--mode=" + mode], cwd=build.ROOT,
                                 env=env, capture_output=True, timeout=60)
            if run.returncode != 2 or asm.exists() or b"pa_compiler: unsupported:" not in run.stderr:
                raise ValueError(f"{compiler}: not a clean refusal for {src}: {run.stderr[:200]!r}")
            if expected is None:
                expected = (run.stdout, run.stderr)
            elif (run.stdout, run.stderr) != expected:
                raise ValueError(f"{compiler}: rejection differs from pinned seed for {src}")
        return expected[1].decode(errors="replace").strip()


if __name__ == "__main__":
    print(check(Path(sys.argv[1]), *sys.argv[2:]))
