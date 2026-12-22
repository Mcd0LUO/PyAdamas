"""Native bounded machine scheduler order and barrier regressions."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
_REF = os.environ.get("PYADAMAS_SCHED_REFERENCE", "")
REFERENCE = Path(_REF).resolve() if _REF else None


POSITIVE = '''def hot() -> int:
    x: int = 7
    return (x * 3 + (((((((x * 5) * (x * 7)) * (x * 11)) * (x * 13)) * (x * 17)) * (x * 19)) * (x * 23))) % 1000003


def main() -> None:
    total: int = 0
    i: int = 0
    while i < 1000:
        total = (total + hot()) % 1000003
        i = i + 1
    print(total)


main()
'''

NEGATIVE = '''def side(v: int) -> int:
    print(v)
    return v


def hot() -> int:
    x: int = 7
    a: int = x * 3
    b: int = side(x * 5)
    return (a + b + x * 7 + x * 11 + x * 13 + x * 17 + x * 19 + x * 23 + x * 29 + x * 31 + x * 37 + x * 41 + x * 43 + x * 47 + x * 53 + x * 59 + x * 61 + x * 67 + x * 71 + x * 73) % 1000003


print(hot())
'''


def hot_asm(asm):
    start = asm.find("# ---- hot_")
    if start < 0:
        raise AssertionError("missing hot asm section")
    end = asm.find("# ---- ", start + 1)
    return asm[start:end if end >= 0 else len(asm)]


class MachineScheduleNativeTests(unittest.TestCase):
    def run_case(self, source, compiler=None):
        comp = COMPILER if compiler is None else compiler
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "case.py"
            out = root / "case.s"
            exe = root / "case"
            src.write_text(source)
            env = dict(os.environ)
            env["CANON_IR_TEXT"] = "1"
            expected = subprocess.check_output([sys.executable, str(src)], timeout=120)
            proc = subprocess.run(
                [str(comp), str(src), str(out), "--mode=canonical",
                 "--opt-level=2", "--opt=pipe"],
                cwd=root, env=env, capture_output=True, timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            asm = out.read_text()
            subprocess.run(["cc", "-o", str(exe), str(out),
                            str(comp.parent / "rt.o"), "-lm", "-ldl", "-lpthread"],
                           check=True, cwd=root)
            actual = subprocess.check_output([str(exe)], timeout=120)
            return asm, expected, actual

    def test_positive_schedules_long_multiply_chain_first(self):
        asm, expected, actual = self.run_case(POSITIVE)
        self.assertEqual(actual, expected)
        sec = hot_asm(asm)
        self.assertGreaterEqual(sec.find("imulq $5"), 0)
        self.assertGreaterEqual(sec.find("imulq $3"), 0)
        self.assertLess(sec.find("imulq $5"), sec.find("imulq $3"))
        if REFERENCE is not None and REFERENCE.exists():
            ref_asm, _, ref_out = self.run_case(POSITIVE, compiler=REFERENCE)
            self.assertEqual(ref_out, expected)
            ref_sec = hot_asm(ref_asm)
            self.assertLess(ref_sec.find("imulq $3"), ref_sec.find("imulq $5"))
            self.assertNotEqual(sec, ref_sec)

    def test_negative_call_barrier_keeps_original_order(self):
        asm, expected, actual = self.run_case(NEGATIVE)
        self.assertEqual(actual, expected)
        sec = hot_asm(asm)
        self.assertGreaterEqual(sec.find("imulq $3"), 0)
        self.assertGreaterEqual(sec.find("imulq $5"), 0)
        self.assertLess(sec.find("imulq $3"), sec.find("imulq $5"))
        if REFERENCE is not None and REFERENCE.exists():
            ref_asm, _, ref_out = self.run_case(NEGATIVE, compiler=REFERENCE)
            self.assertEqual(ref_out, expected)
            self.assertEqual(hot_asm(ref_asm), sec)


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        REFERENCE = Path(sys.argv.pop(1)).resolve()
    unittest.main()
