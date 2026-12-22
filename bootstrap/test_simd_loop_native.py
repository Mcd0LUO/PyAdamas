"""P30 native contiguous list reduction SIMD O2/O3 checks."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]

POSITIVE = """def sum_loop(xs: list[int], start: int, n: int, init: int) -> int:
    s = init
    i = start
    while i < n:
        s += xs[i]
        i += 1
    return s

def xor_loop(xs: list[int], start: int, n: int, init: int) -> int:
    s = init
    i = start
    while i < n:
        s ^= xs[i]
        i += 1
    return s

xs = list(range(1000))
empty: list[int] = []
neg: list[int] = [-5, 7, -11, 13, -17, 19, -23, 29, -31, 37, -41, 43, -47, 53, -59, 61, -67]
print(sum_loop(empty, 0, 0, 7))
print(sum_loop(xs, 0, -1, 11))
print(sum_loop(xs, 0, 0, 7))
print(sum_loop(xs, 0, 1, 7))
print(sum_loop(xs, 0, 2, -3))
print(sum_loop(xs, 0, 3, 100))
print(sum_loop(xs, 0, 4, 5))
print(sum_loop(xs, 0, 5, -7))
print(sum_loop(xs, 0, 7, 13))
print(sum_loop(xs, 0, 8, 17))
print(sum_loop(xs, 0, 9, 19))
print(sum_loop(xs, 3, 23, 23))
print(sum_loop(xs, -2, 10, 29))
print(sum_loop(neg, 0, 16, 31))
print(sum_loop(neg, 0, 17, -37))
print(xor_loop(empty, 0, 0, 9))
print(xor_loop(xs, 0, 0, 9))
print(xor_loop(xs, 0, 1, 9))
print(xor_loop(xs, 0, 2, -9))
print(xor_loop(xs, 0, 3, 100))
print(xor_loop(xs, 0, 4, 5))
print(xor_loop(xs, 0, 5, -7))
print(xor_loop(xs, 0, 7, 13))
print(xor_loop(xs, 0, 8, 17))
print(xor_loop(xs, 0, 9, 19))
print(xor_loop(xs, 3, 23, 23))
print(xor_loop(xs, -2, 10, 29))
print(xor_loop(neg, 0, 16, 31))
print(xor_loop(neg, 0, 17, -37))
print(sum_loop(xs, 9223372036854775807, 9223372036854775807, 5))
try:
    print(sum_loop(xs, 0, 2000, 7))
except IndexError:
    print("caught")
"""

NEGATIVE = """def stride2(xs: list[int], n: int) -> int:
    s = 0
    i = 0
    while i < n:
        s += xs[i]
        i += 2
    return s

def mutate(xs: list[int], n: int) -> int:
    s = 0
    i = 0
    while i < n:
        s += xs[i]
        xs[i] = 0
        i += 1
    return s

def liveout(xs: list[int], n: int) -> int:
    s = 0
    i = 0
    last = 0
    while i < n:
        last = xs[i]
        s += last
        i += 1
    return s + last

def alias(a: list[int], b: list[int], n: int) -> int:
    s = 0
    i = 0
    while i < n:
        s += a[i]
        b[i] = 0
        i += 1
    return s

def float_sum(xs: list[float], n: int) -> float:
    s = 0.0
    i = 0
    while i < n:
        s += xs[i]
        i += 1
    return s

xs = list(range(100))
ys = list(range(100))
print(stride2(xs, 100))
print(mutate(xs, 100))
print(liveout(xs, 100))
print(alias(xs, ys, 100), xs[0], xs[1], ys[0])
print(float_sum([1.5, 2.5, 3.5, 4.5], 4))
"""


class SimdLoopNativeTests(unittest.TestCase):
    def asm_case(self, source, level):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "case.py"
            out = root / "case.s"
            src.write_text(source)
            env = dict(os.environ, CANON_IR_TEXT="1")
            proc = subprocess.run(
                [str(COMPILER), "asm", "-O" + str(level), "-o", str(out), str(src)],
                env=env, capture_output=True, timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            return out.read_text(encoding="utf-8"), proc.stderr.decode("utf-8", "replace")

    def build_case(self, source, level):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        src = root / "case.py"
        exe = root / "case"
        src.write_text(source)
        proc = subprocess.run(
            [str(COMPILER), "build", "-O" + str(level), "-o", str(exe), str(src)],
            capture_output=True, timeout=180)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        return exe, proc.stderr.decode("utf-8", "replace")

    def run_exe(self, exe, env=None):
        return subprocess.check_output([str(exe)], env=env, timeout=120)

    def label_next(self, text, prefix):
        lines = text.splitlines()
        i = 0
        while i < len(lines):
            if lines[i].strip().startswith(prefix):
                j = i + 1
                while j < len(lines) and lines[j].strip() == "":
                    j += 1
                return lines[j].strip() if j < len(lines) else ""
            i += 1
        return ""

    def test_positive_simd_o2_o3_and_edge_fallbacks(self):
        expected = subprocess.check_output([sys.executable, "-c", POSITIVE], timeout=120)
        o0, _ = self.asm_case(POSITIVE, 0)
        self.assertEqual(o0.count("# VECT"), 0)
        for level in (2, 3):
            with self.subTest(level=level):
                asm, report = self.asm_case(POSITIVE, level)
                self.assertGreater(asm.count("# VECT generic loop"), 0)
                self.assertGreater(asm.count("# VECT AVX512"), 0)
                self.assertGreater(asm.count("# VECT AVX2"), 0)
                self.assertGreater(asm.count("\tvpaddq "), 0)
                self.assertGreater(asm.count("\tvpxor "), 0)
                self.assertGreater(asm.count("\tpaddq "), 0)
                self.assertGreater(asm.count("\tpxor "), 0)
                self.assertIn("pa_cpu_avx2", asm)
                self.assertIn("pa_cpu_avx512", asm)
                self.assertGreaterEqual(asm.count("pa_cpu_avx2"), 2)
                self.assertNotIn("vpxorq %ymm", asm)
                self.assertIn("jo .Lvecttail", asm)
                self.assertIn("jo .Lvectexit512", asm)
                self.assertIn("jo .Lvectexit256", asm)
                self.assertIn("jo .Lvectexit_", asm)
                self.assertTrue(self.label_next(asm, ".Lvectexit512_").startswith("vextracti64x4"))
                self.assertTrue(self.label_next(asm, ".Lvectexit256_").startswith("vextracti128"))
                self.assertTrue(self.label_next(asm, ".Lvectexit_").startswith("movhlps"))
                self.assertIn("js .Lvecttail", asm)
                self.assertIn("jne .Lvecttail", asm)
                self.assertIn("jle .Lvecttail", asm)
                exe, _ = self.build_case(POSITIVE, level)
                self.assertEqual(self.run_exe(exe), expected)
        exe, _ = self.build_case(POSITIVE, 2)
        self.assertEqual(self.run_exe(exe), expected)
        env = dict(os.environ, PYADAMAS_AVX512="0", PYADAMAS_AVX2="0")
        self.assertEqual(self.run_exe(exe, env), expected)
        env = dict(os.environ, PYADAMAS_AVX512="0")
        self.assertEqual(self.run_exe(exe, env), expected)
        env = dict(os.environ, PYADAMAS_AVX2="0")
        self.assertEqual(self.run_exe(exe, env), expected)

    def test_negative_shapes_stay_scalar_o2_o3(self):
        expected = subprocess.check_output([sys.executable, "-c", NEGATIVE], timeout=120)
        o0, _ = self.asm_case(NEGATIVE, 0)
        self.assertEqual(o0.count("# VECT"), 0)
        for level in (2, 3):
            with self.subTest(level=level):
                asm, _ = self.asm_case(NEGATIVE, level)
                self.assertEqual(asm.count("# VECT"), 0)
                self.assertEqual(asm.count("\tvpaddq "), 0)
                self.assertEqual(asm.count("\tpaddq "), 0)
                exe, _ = self.build_case(NEGATIVE, level)
                self.assertEqual(self.run_exe(exe), expected)


COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
