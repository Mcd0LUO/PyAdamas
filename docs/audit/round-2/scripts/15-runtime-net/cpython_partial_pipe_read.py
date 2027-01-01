"""Check CPython's behavior when communicate() follows a partial pipe read.

This is host-CPython behavior, not a PyAdamas test.  The C runtime wraps Popen
pipes as binary unbuffered FILE* objects (runtime/rt_subprocess.c), but this
script documents whether CPython itself preserves bytes already consumed by
the child's stdout buffer.  Run: python cpython_partial_pipe_read.py
"""

from __future__ import annotations

import subprocess
import sys


def main() -> int:
    p = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'abcdef')"],
        stdout=subprocess.PIPE,
    )
    first = p.stdout.read(1) if p.stdout else b""
    out, err = p.communicate()
    print(f"first={first!r} communicate_stdout={out!r} stderr={err!r}")
    print("combined=", first + out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
