"""Register lifetimes across calls, loop backedges, exceptional edges and negative indices."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
CC = ROOT / "build/native/pyadamas"
if __name__ == "__main__" and len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
    CC = Path(sys.argv.pop(1)).resolve()


PROGRAM = '''
import math

def mixed(a: list[float], i: int, y: float) -> float:
    u = a[i] * (y + 1.0) - a[0] * (y - 1.0)
    v = (u * u + y * y) + 0.25
    return math.sqrt(v) * (u + y) + a[-1] * y

def branch(n: int, a: int, b: int, c: int, d: int) -> int:
    if n < 2:
        return (a + b * 2 - c + d) % 101
    t = a + b
    total = 0
    for j in range(n):
        if (j + t) % 3 == 0:
            total += branch(n-2, b, c, d, a) + (a + j)
        else:
            total += (b - j) * (d + n)
    return (total + branch(n-1, c, d, a, b) + t) % 997

def orbit(n: int, x: float, y: float, u: float, v: float, t: float) -> float:
    z = 0.0
    for i in range(n):
        p = x * y + 1.25
        q = u * v - 0.5
        for j in range(i + 1):
            if z < 5.0:
                z = (z * t + p) - q
            else:
                z = x + u * t - v
            if z > 15.5:
                break
        x = (x + z) * 0.125
    return z + u + p + q

def catches(a: list[float], i: int) -> float:
    p = a[0] * a[0] + 1.0
    try:
        return a[i] * p + 0.25
    except IndexError:
        return p - 0.25

def main() -> None:
    a = [1.5, -1.0, 4.5, 3.75]
    for i in range(-4, 4):
        print(int(mixed(a, i, 1.75) * 10000.0))
    print(catches(a, 12), catches(a, -2))
    for n in range(2, 11):
        print(branch(n, 2, 3, 5, 7))
        print(int(orbit(n, 1.75, 0.25, 4.5, 2.0, 0.5) * 10000.0))

main()

def drift(a: list[float], scale: float, first: int, end: int) -> None:
    for i in range(first, end):
        a[i * 4] += scale * a[i * 4 + 2]
        a[i * 4 + 1] -= scale * a[i * 4]

def combine(x: float, y: float, z: float, n: int) -> float:
    for i in range(n):
        z = (x - y) + z
        x = (x + y) * z
        y = (y - z) + x
    return z + x + y

def run_updates() -> None:
    a = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    drift(a, 0.5, 0, 2)
    drift(a, -0.25, -1, 0)
    print(a)
    print(combine(1.25, -0.25, 0.75, 3))
    b = [1.5, 3.25, -0.75]
    try:
        drift(b, 1.0, 0, 2)
    except IndexError:
        print(b)

run_updates()

def project(a: list[float], first: int, end: int) -> float:
    acc = 0.0
    for i in range(first, end):
        x = a[0] - a[i * 3]
        y = a[1] - a[i * 3 + 1]
        z = a[2] - a[i * 3 + 2]
        acc += x * y + z
    return acc

def partial(a: list[float], start: int) -> None:
    for i in range(start, start + 1):
        a[i * 2] += 1.5 * a[i * 2 + 1]
        a[i * 2 + 1] += 2.5 * a[i * 2 + 2]

def check_edges() -> None:
    a = [3.0, -1.5, 4.25, 2.0, -1.75, 0.25]
    print(project(a, 0, 2), project(a, -1, 0))
    try:
        partial(a, 2)
    except IndexError:
        print(a)

check_edges()
'''


class RegisterLiveness(unittest.TestCase):
    def test_register_pressure(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "liveness.py"
            exe = Path(tmp) / "liveness"
            src.write_text(PROGRAM, encoding="utf-8")
            expected = subprocess.check_output([sys.executable, "-I", src], timeout=30)
            clean = os.environ.copy()
            for name in ("PYADAMAS_NO_RA", "PYADAMAS_RA_CALLER", "PYADAMAS_RA_SLOTALIAS"):
                clean.pop(name, None)
            for level, flags in [("-O0", {}), ("-O2", {}),
                                 ("-O2", {"PYADAMAS_NO_RA": "1"}),
                                 ("-O2", {"PYADAMAS_RA_CALLER": "1"}),
                                 ("-O2", {"PYADAMAS_RA_SLOTALIAS": "0"})]:
                with self.subTest(level=level, flags=flags):
                    subprocess.run([CC, "build", level, "-o", exe, src], cwd=ROOT,
                                   env={**clean, **flags}, check=True, timeout=90)
                    self.assertEqual(subprocess.check_output([exe], cwd=tmp, timeout=30), expected)


if __name__ == "__main__":
    unittest.main()
