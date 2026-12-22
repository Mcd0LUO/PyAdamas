"""Native CFG-liveness saved-register reuse regressions (SysV O2)."""

from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
_REF = os.environ.get("PYADAMAS_RA_REFERENCE", "")
REFERENCE = Path(_REF).resolve() if _REF else None


POSITIVE = '''def f(n: int) -> int:
    t: int = 0
    i: int = 0
    while i < n:
        t = (t + n * 3 + 1 + n * 5 + 2 + n * 7 + 3 + i) % 1000003
        i = i + 1
    j: int = 0
    while j < n:
        t = (t + n * 11 + 4 + n * 13 + 5 + n * 17 + 6 + n * 19 + 7 + n * 23 + 8 + j) % 1000003
        j = j + 1
    k: int = 0
    while k < n:
        m: int = 0
        while m < 2:
            t = (t + n * 29 + 9 + n * 31 + 10 + n * 37 + 11 + m) % 1000003
            m = m + 1
        k = k + 1
    return t

print(f(1000))
'''

NEGATIVE = '''def f(n: int) -> int:
    t: int = 0
    i: int = 0
    while i < n:
        t = (t + n * 3 + 1 + n * 5 + 2 + n * 7 + 3 + n * 11 + 4 + n * 13 + 5 + n * 17 + 6 + i) % 1000003
        i = i + 1
    return t

print(f(1000))
'''


def function_asm(asm, name):
    start = asm.find("# ---- " + name)
    if start < 0:
        raise AssertionError("missing asm section for " + name)
    end = asm.find("# ---- ", start + 1)
    return asm[start:end if end >= 0 else len(asm)]


def stack_counts(section):
    refs = section.count("(%rsp)")
    pushes = section.count("\tpushq")
    pops = section.count("\tpopq")
    return refs, pushes + pops


class RaReuseNativeTests(unittest.TestCase):
    def run_case(self, source, flags, compiler=None, extra_env=None):
        comp = COMPILER if compiler is None else compiler
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "case.py"
            out = root / "case.s"
            exe = root / "case"
            src.write_text(source)
            env = dict(os.environ)
            env["CANON_IR_TEXT"] = "1"
            if extra_env:
                env.update(extra_env)
            expected = subprocess.check_output([sys.executable, str(src)], timeout=120)
            proc = subprocess.run(
                [str(comp), str(src), str(out), "--mode=canonical", *flags],
                cwd=root, env=env, capture_output=True, timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            asm = out.read_text()
            subprocess.run(["cc", "-o", str(exe), str(out),
                            str(comp.parent / "rt.o"), "-lm", "-ldl", "-lpthread"],
                           check=True, cwd=root)
            actual = subprocess.check_output([str(exe)], timeout=120)
            return asm, proc.stderr.decode("utf-8", "replace"), expected, actual

    def test_positive_real_program_stack_reduction(self):
        asm, _, expected, actual = self.run_case(
            POSITIVE, ("--opt-level=2", "--opt=pipe"))
        self.assertEqual(actual, expected)
        refs, pushpop = stack_counts(function_asm(asm, "f_1"))
        self.assertLessEqual(refs, 65)
        self.assertLessEqual(pushpop, 16)
        if REFERENCE is not None and REFERENCE.exists():
            ref_asm, _, _, ref_out = self.run_case(
                POSITIVE, ("--opt-level=2", "--opt=pipe"), compiler=REFERENCE)
            self.assertEqual(ref_out, expected)
            ref_refs, ref_pushpop = stack_counts(function_asm(ref_asm, "f_1"))
            self.assertLess(refs, ref_refs)
            self.assertLessEqual(pushpop, ref_pushpop)

    def test_negative_overlap_keeps_stack_shape(self):
        asm, _, expected, actual = self.run_case(
            NEGATIVE, ("--opt-level=2", "--opt=pipe"))
        self.assertEqual(actual, expected)
        refs, pushpop = stack_counts(function_asm(asm, "f_1"))
        self.assertGreaterEqual(refs, 16)
        if REFERENCE is not None and REFERENCE.exists():
            ref_asm, _, _, ref_out = self.run_case(
                NEGATIVE, ("--opt-level=2", "--opt=pipe"), compiler=REFERENCE)
            self.assertEqual(ref_out, expected)
            ref_refs, ref_pushpop = stack_counts(function_asm(ref_asm, "f_1"))
            self.assertEqual(refs, ref_refs)
            self.assertEqual(pushpop, ref_pushpop)

    def test_no_ra_o0_and_stress_paths(self):
        asm, _, expected, actual = self.run_case(
            POSITIVE, ("--opt-level=2", "--opt=pipe"),
            extra_env={"PYADAMAS_NO_RA": "1"})
        self.assertEqual(actual, expected)
        no_ra_refs, _ = stack_counts(function_asm(asm, "f_1"))
        asm2, _, expected2, actual2 = self.run_case(
            POSITIVE, ("--opt-level=2", "--opt=pipe"))
        self.assertEqual(actual2, expected2)
        refs, _ = stack_counts(function_asm(asm2, "f_1"))
        self.assertLess(refs, no_ra_refs)
        o0_asm, _, expected0, actual0 = self.run_case(
            POSITIVE, ())
        self.assertEqual(actual0, expected0)
        stress = POSITIVE.replace("print(f(1000))", "print(f(20000))")
        _, _, expected_s, actual_s = self.run_case(
            stress, ("--opt-level=2", "--opt=pipe"))
        self.assertEqual(actual_s, expected_s)


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        REFERENCE = Path(sys.argv.pop(1)).resolve()
    ref = os.environ.get("PYADAMAS_RA_REFERENCE", "")
    if REFERENCE is None and ref:
        REFERENCE = Path(ref).resolve()
    unittest.main()
