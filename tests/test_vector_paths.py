"""Exercise scalar fallback, AVX2 groups and independent masked iteration."""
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
def stream_case(n: int, gap: int, factor: int) -> None:
    a: list[int] = []
    for i in range(n + 8):
        a.append(i % 3 - 1)
    for k in range(2):
        for j in range(n):
            a[gap * k + j] += factor * a[gap * (1 - k) + j]
    print(a)

import math

def update(a: list[int], b: list[int], off: int, start: int, scale: int, n: int) -> None:
    for i in range(n):
        a[off + i] += scale * b[start + i]

def weights(a: list[float], bias: int, n: int) -> float:
    total = 0.25
    for j in range(n):
        total += 1.25 / (((j + bias) * (j + bias + 1) // 2) + j + 1) * a[j]
    return total

def sweep(n: int, bound: int) -> int:
    total = 0
    for row in range(n):
        y = 1.5 * row / n - 0.75
        for col in range(n):
            x = 2.25 * col / n - 1.25
            a = 0.0
            b = 0.0
            i = 0
            while i < bound and a * a + b * b <= 3.5:
                t = a * a - b * b + x
                b = 2.0 * a * b + y
                a = t
                i += 1
            total += i
    return total

def norm(x: float, y: float) -> float:
    v = x * x + y * y
    return math.sqrt(v)

def check() -> None:
    for n in [0, 1, 3, 7, 8, 15, 16, 17, 19, 20, 23, 24, 25, 31, 32, 35, 65]:
        a: list[int] = []
        b: list[int] = []
        r: list[float] = []
        for i in range(n + 8):
            a.append((i % 5) - 2)
            b.append(4294967297 - i)
            r.append((i - 3.5) * 0.125)
        update(a, b, 2, 1, -65539, n)
        print(a)
        for d in [0, 1, 2, 3, 4, 6]:
            b = []
            for i in range(n + 8):
                b.append((i % 3) - 1)
            update(b, b, d, 0, 1, n)
            update(b, b, 0, d, -1, n)
            print(b)
        for bias in [0, 1, 11, 16383, 16384, -1]:
            print(int(weights(r, bias, n) * 1000000000000.0))
        for cap in [-1, 0, 1, 7, 8, 9, 20, 51]:
            print(sweep(n, cap))
    print(norm(-3.0, 4.0))

    for n in [13, 15, 16, 17, 19, 20, 33]:
        for gap in [0, 1, 2, 3, 4, 6]:
            stream_case(n, gap, 1)

check()

def finite_check(v: float) -> float:
    return math.sqrt(v * 2.0 + 1.0)

def validate() -> None:
    try:
        print(finite_check(-4.0))
    except ValueError:
        print(91)
    try:
        print(weights([1.5, 3.5], 0, 21))
    except IndexError:
        print(92)
    x = [1, 2, 3, 4]
    try:
        update(x, [10, 20], 0, 0, 2, 17)
    except IndexError:
        print(x)

validate()

def wide_stream(n: int, gap: int, factor: int) -> None:
    a: list[int] = []
    for i in range(n + 8):
        a.append((i % 5 - 2) * 4294967297)
    for k in range(1):
        for j in range(n):
            a[gap * k + j] += factor * a[gap * (1 - k) + j]
    print(a)

wide_stream(31, 4, -65537)

for length in [63, 64, 65, 67, 71, 72, 83, 97]:
    for gap in [0, 1, 3, 4, 5, 7, 8]:
        stream_case(length, gap, -1)
    wide_stream(length, 8, -65537)

def flip(data: list[int], i: int, j: int) -> None:
    t = -71
    while i < j:
        t = data[i]
        data[i] = data[j]
        data[j] = t
        i += 1
        j -= 1
    print(data, i, j, t)

def ends() -> None:
    for start in [0, 1, 3, -1]:
        for stop in [0, 1, 3, 4, 5, 6, 8]:
            xs = [10, 11, 12, 13, 14, 15]
            try:
                flip(xs, start, stop)
            except IndexError:
                print(97, xs)

ends()

def mark(a: list[int], i: int, n: int, delta: int) -> int:
    while i < n:
        a[i] = 3
        i += delta
    return i

def limits() -> None:
    for d in [1, 2, 5, 17, 100]:
        for n in [-1, 0, 3, 4, 5, 6, 15]:
            a = [1, 2, 3, 4, 5]
            try:
                print(mark(a, -1, n, d), a)
            except IndexError:
                print(88, a)

limits()

n = 83
xs: list[int] = []
j = 0
while j < n:
    xs.append(1)
    j += 1
stride = 1
while stride < 12:
    k = stride - 1
    while k < n:
        xs[k] = 2
        k = k + stride
    print(k)
    stride = stride + 3
i = 1
hits = -9
while i < n:
    if xs[i] == 2:
        hits = hits + 1
    i = i + 1
print(xs, hits, i)
'''


class VectorPaths(unittest.TestCase):
    def test_dispatch_and_boundaries(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "vector.py"
            exe = Path(tmp) / "vector"
            asm = Path(tmp) / "vector.s"
            src.write_text(PROGRAM, encoding="utf-8")
            expected = subprocess.check_output([sys.executable, "-I", src], timeout=30)
            env = os.environ.copy()
            for key in ("PYADAMAS_AVX2", "PYADAMAS_AVX512", "PYADAMAS_NO_RA",
                        "PYADAMAS_RA_CALLER", "PYADAMAS_RA_SLOTALIAS"):
                env.pop(key, None)
            subprocess.run([CC, src, asm, "--mode=canonical", "--opt-level=2"],
                           env=env, cwd=ROOT, timeout=90, check=True)
            text = asm.read_text()
            for name in ("stream_pack", "stream_eight", "pack_terms", "count_active",
                         "count_four", "stride_fill", "match_four", "swap_words"):
                self.assertIn(".L" + name + "_", text)
            for level in ("-O0", "-O2"):
                subprocess.run([CC, "build", level, "-o", exe, src], env=env, cwd=ROOT,
                               check=True, timeout=90)
                for flags in ({}, {"PYADAMAS_AVX512": "0"}, {"PYADAMAS_AVX2": "0"}):
                    with self.subTest(level=level, flags=flags):
                        actual = subprocess.check_output([exe], cwd=tmp, env={**env, **flags}, timeout=30)
                        self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
