"""P34 float-window packed-update reference safety tests (no native build)."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]

POS = """def step(a: list[float], n: int, dx: float, dy: float, k: float) -> None:
    i = 3
    while i < n:
        a[i * 3] -= dx * a[6] * k
        a[i * 3 + 1] -= dy * a[6] * k
        i += 1

x: list[float] = []
for j in range(30):
    x.append(float(j) + 0.5)
step(x, 9, 1.25, -0.75, 0.5)
print(x[9], x[10], x[12], x[13], x[18], x[19])
"""

ADD = """def step(a: list[float], n: int, dx: float, dy: float, k: float) -> None:
    i = 3
    while i < n:
        a[i * 3] += dx * a[6] * k
        a[i * 3 + 1] += dy * a[6] * k
        i += 1

x: list[float] = []
for j in range(30):
    x.append(float(j) + 0.5)
step(x, 9, 1.25, -0.75, 0.5)
print(x[9], x[10], x[12], x[13], x[18], x[19])
"""

GUARD = """def step(a: list[float], n: int, dx: float, dy: float, k: float) -> None:
    i = 0
    while i < n:
        a[i * 3] -= dx * a[6] * k
        a[i * 3 + 1] -= dy * a[6] * k
        i += 1

x: list[float] = []
for j in range(30):
    x.append(float(j) + 0.5)
step(x, 6, 1.25, -0.75, 0.5)
print(x[0], x[1], x[3], x[4], x[15], x[16])
"""

ALIAS = """def step(a: list[float], dx: float, dy: float, k: float) -> None:
    a[0] -= dx * a[0] * k
    a[1] -= dy * a[0] * k

a = [1.0, 2.0, 3.0]
step(a, 1.5, -2.0, 0.25)
print(a[0], a[1])
"""

INTERMEDIATE = """def step(a: list[float], dx: float, dy: float, k: float) -> None:
    a[0] -= dx * a[2] * k
    a[2] = a[0]
    a[1] -= dy * a[2] * k

a = [1.0, 2.0, 3.0]
step(a, 1.5, -2.0, 0.25)
print(a[0], a[1], a[2])
"""

BOUNDS = """def step(a: list[float], dx: float, dy: float, k: float) -> None:
    a[0] -= dx * a[2] * k
    a[1] -= dy * a[2] * k

a = [1.0, 2.0]
try:
    step(a, 1.5, -2.0, 0.25)
    print("no")
except IndexError:
    print("caught")
"""

ALIAS_GUARD = """def step(a: list[float], n: int, dx: float, dy: float, k: float) -> None:
    i = 0
    while i < n:
        a[i * 2] -= dx * a[0] * k
        a[i * 2 + 1] -= dy * a[0] * k
        i += 1

x: list[float] = []
for j in range(20):
    x.append(float(j) + 0.5)
step(x, 5, 1.25, -0.75, 0.5)
print(x[0], x[1], x[2], x[6], x[7])
"""

SPECIAL = """def step(a: list[float], n: int, dx: float, dy: float, k: float) -> None:
    i = 3
    while i < n:
        a[i * 3] -= dx * a[6] * k
        a[i * 3 + 1] -= dy * a[6] * k
        i += 1

pinf = 1e309
ninf = -1e309
nan = pinf - pinf
a: list[float] = []
for j in range(30):
    a.append(float(j) + 0.5)
a[6] = nan
step(a, 9, pinf, -0.0, -1.0)
print(a[9], a[10], a[12], a[13])
a[6] = pinf
step(a, 9, 1.25, -0.75, 0.0)
print(a[9], a[10])
a[6] = 0.0
a[9] = -0.0
a[10] = -0.0
step(a, 4, 1.0, 1.0, -1.0)
print(a[9], a[10])
"""

LEFT_ROUND = """def step(a: list[float], dx: float, k: float) -> None:
    a[0] -= dx * a[2] * k
    a[1] -= dx * a[2] * k

a = [1e-300, 1e-300, 1e-308]
step(a, 1e308, 1e-308)
print(a[0], a[1])
"""

RIGHT_ROUND = """def step(a: list[float], dx: float, k: float) -> None:
    a[0] -= dx * (a[2] * k)
    a[1] -= dx * (a[2] * k)

a = [1e-300, 1e-300, 1e-308]
step(a, 1e308, 1e-308)
print(a[0], a[1])
"""

NEG_INDEX = """def step(a: list[float], dx: float, dy: float, k: float) -> None:
    a[-1] -= dx * a[2] * k
    a[-2] -= dy * a[2] * k

a = [1.0, 2.0, 3.0]
step(a, 1.5, -2.0, 0.25)
print(a[0], a[1], a[2])
"""

REL_ALIAS = """def step(a: list[float], n: int, dx: float, dy: float, k: float) -> None:
    i = 0
    while i < n:
        a[i] -= dx * a[i] * k
        a[i + 1] -= dy * a[i] * k
        i += 1

x: list[float] = []
for j in range(10):
    x.append(float(j) + 0.5)
step(x, 6, 1.25, -0.75, 0.5)
print(x[0], x[1], x[2], x[6], x[7])
"""


class FloatWindowReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = ROOT / "tools"
        with patch.object(sys, "path", [str(tools), *sys.path]):
            import pc_irfast_check
            cls.ns = pc_irfast_check.load_ns()
        # The reference compiler is self-host Python code that uses the
        # permissive os.makedirs shim and a no-op job server, like the
        # standalone reference wrapper.
        orig = os.makedirs
        def makedirs(name, mode=0o777, exist_ok=False):
            if isinstance(mode, bool):
                exist_ok = mode
                mode = 0o777
            orig(name, mode=mode, exist_ok=exist_ok)
        os.makedirs = makedirs
        cls.addClassCleanup(setattr, os, "makedirs", orig)
        class Jobs:
            def open_directory(self, *a):
                return -1
            def lock_directory(self, *a):
                return -1
            def release(self, *a):
                return None
        cls.ns["pa_jobs"] = Jobs()
        build = Path(os.environ.get("PYADAMAS_BUILD_DIR", ROOT / "build/native")).resolve()
        rt = Path(os.environ.get("PYADAMAS_RT_O", build / "rt.o")).resolve()
        if not rt.is_file():
            raise FileNotFoundError(f"Missing float-window test runtime: {rt}")
        cls.rt = rt
        cls._old_rt = os.environ.get("PYADAMAS_RT_O")
        os.environ["PYADAMAS_RT_O"] = str(rt)

    @classmethod
    def tearDownClass(cls):
        if cls._old_rt is None:
            os.environ.pop("PYADAMAS_RT_O", None)
        else:
            os.environ["PYADAMAS_RT_O"] = cls._old_rt

    def invoke(self, args):
        with patch.object(sys, "argv", ["pyadamas"] + args):
            rc = self.ns["main"]()
        self.assertEqual(rc, 0)

    def compile_run(self, source, level=2, asm_only=False):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        src = root / "case.py"
        src.write_text(source, encoding="utf-8")
        asm = root / "case.s"
        self.invoke(["asm", "-O" + str(level), "-o", str(asm), str(src)])
        text = asm.read_text(encoding="utf-8")
        if asm_only:
            return text, None, src
        exe = root / "case"
        self.invoke(["build", "-O" + str(level), "-o", str(exe), str(src)])
        got = subprocess.check_output([str(exe)], timeout=120)
        expected = subprocess.check_output([sys.executable, str(src)], timeout=120)
        return text, got, expected

    def packed_count(self, text):
        return sum(text.count("\t" + m) for m in ("mulpd", "subpd", "addpd", "movupd"))

    def test_positive_pair_packed_and_ieee_order(self):
        for level in (2, 3):
            with self.subTest(level=level):
                text, got, expected = self.compile_run(POS, level)
                self.assertEqual(got, expected)
                self.assertGreaterEqual(self.packed_count(text), 5)
                self.assertIn("\tmulpd ", text)
                self.assertIn("\tsubpd ", text)
                self.assertIn("\tmovupd ", text)
                self.assertNotIn("vfmadd", text)
                self.assertNotIn("vfmsub", text)
                self.assertIn("cmpq $7, %rcx", text)
                self.assertIn("jl .Lfp_check_", text)
        text, got, expected = self.compile_run(ADD, 2)
        self.assertEqual(got, expected)
        self.assertIn("\taddpd ", text)

    def test_real_nbody_hits_packed_window(self):
        source = (ROOT / "bench/compare/nbody.py").read_text(encoding="utf-8")
        text, got, expected = self.compile_run(source, 3)
        self.assertEqual(got, expected)
        self.assertGreaterEqual(self.packed_count(text), 8)
        self.assertIn("\tmulpd ", text)
        self.assertIn("\tsubpd ", text)
        self.assertIn("\taddpd ", text)

    def test_negative_alias_and_intermediate_write_stay_scalar(self):
        for name, source in (("alias", ALIAS), ("intermediate", INTERMEDIATE)):
            with self.subTest(name=name):
                text, got, expected = self.compile_run(source, 2)
                self.assertEqual(got, expected)
                self.assertEqual(self.packed_count(text), 0)

    def test_bounds_guard_and_base_lower_bound(self):
        text, got, expected = self.compile_run(BOUNDS, 2)
        self.assertEqual(got, expected)
        self.assertGreaterEqual(self.packed_count(text), 4)
        text, got, expected = self.compile_run(GUARD, 2)
        self.assertEqual(got, expected)
        self.assertIn("cmpq $7, %rcx", text)
        self.assertGreaterEqual(self.packed_count(text), 4)
        text, got, expected = self.compile_run(ALIAS_GUARD, 2)
        self.assertEqual(got, expected)
        self.assertIn("cmpq $1, %rcx", text)
        self.assertGreaterEqual(self.packed_count(text), 4)

    def test_special_values_keep_nan_inf_and_signed_zero(self):
        text, got, expected = self.compile_run(SPECIAL, 2)
        self.assertEqual(got, expected)
        self.assertGreaterEqual(self.packed_count(text), 4)
        self.assertNotIn("vfmadd", text)
        self.assertNotIn("vfmsub", text)

    def test_left_chain_only_and_rounding_difference(self):
        left_text, left_got, left_expected = self.compile_run(LEFT_ROUND, 2)
        right_text, right_got, right_expected = self.compile_run(RIGHT_ROUND, 2)
        self.assertEqual(left_got, left_expected)
        self.assertEqual(right_got, right_expected)
        self.assertNotEqual(left_got, right_got)
        self.assertGreaterEqual(self.packed_count(left_text), 4)
        self.assertEqual(self.packed_count(right_text), 0)

    def test_negative_index_and_relative_alias_stay_scalar(self):
        text, got, expected = self.compile_run(NEG_INDEX, 2)
        self.assertEqual(got, expected)
        self.assertEqual(self.packed_count(text), 0)
        text, got, expected = self.compile_run(REL_ALIAS, 2)
        self.assertEqual(got, expected)
        self.assertEqual(self.packed_count(text), 0)


if __name__ == "__main__":
    unittest.main()
