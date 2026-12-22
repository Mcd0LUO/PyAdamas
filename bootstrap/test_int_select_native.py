"""P33 native integer test/jcc and affine LEA tests (accepts candidate binary)."""

from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
SOURCE = ROOT / "bootstrap/int_select_cases/hot.py"

NEG_MOD = '''def hot(x: int) -> int:
    if x % 3 == 0:
        return x + 1
    return x - 1


def main() -> None:
    total: int = 0
    x: int = -5
    while x < 6:
        total = total + hot(x)
        x = x + 1
    print(total)


main()
'''

NEG_MULTI = '''def hot(x: int) -> int:
    y: int = x % 2
    if y == 0:
        return y + 1
    return y + 2


def main() -> None:
    total: int = 0
    x: int = -5
    while x < 6:
        total = total + hot(x)
        x = x + 1
    print(total)


main()
'''

NEG_COEFF = '''def hot(x: int) -> int:
    return x * 6 + 2


def main() -> None:
    total: int = 0
    x: int = -5
    while x < 6:
        total = total + hot(x)
        x = x + 1
    print(total)


main()
'''

NEG_DISP = '''def hot(x: int) -> int:
    return x * 3 + 3000000000


def main() -> None:
    total: int = 0
    x: int = -5
    while x < 6:
        total = total + hot(x)
        x = x + 1
    print(total)


main()
'''


def clean_env(extra=None):
    env = dict(os.environ)
    for key in ("PYADAMAS_NO_RA", "PYADAMAS_RA_CALLER", "PYADAMAS_RA_SLOTALIAS"):
        env.pop(key, None)
    if extra:
        env.update(extra)
    return env


def compile_run(source, opt=2, extra_env=None):
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = tmp / "case.py"
        asm = tmp / "case.s"
        exe = tmp / "case"
        src.write_text(source)
        if opt == 2:
            flags = ["--mode=canonical", "--opt-level=2", "--opt=pipe"]
        elif opt == 3:
            flags = ["--mode=canonical", "--opt-level=3", "--opt=pipe3"]
        else:
            flags = ["--mode=canonical"]
        proc = subprocess.run([str(COMPILER), str(src), str(asm)] + flags,
                              env=clean_env(extra_env), capture_output=True, text=True)
        if proc.returncode != 0:
            raise AssertionError(proc.stderr)
        subprocess.run(["cc", "-o", str(exe), str(asm), str(COMPILER.parent / "rt.o"),
                        "-lm", "-ldl", "-lpthread"], check=True)
        out = subprocess.check_output([str(exe)], text=True).strip()
        expected = subprocess.check_output([sys.executable, str(src)], text=True).strip()
        return asm.read_text(), out, expected


def hot_section(asm):
    start = asm.find("# ---- hot_")
    if start < 0:
        raise AssertionError("missing hot function assembly")
    end = asm.find("# ---- ", start + 1)
    return asm[start:end if end >= 0 else len(asm)]


class IntSelectNativeTests(unittest.TestCase):
    def test_hot_o2_o3_outputs_and_selection(self):
        source = SOURCE.read_text()
        for opt in (2, 3):
            asm, out, expected = compile_run(source, opt=opt)
            self.assertEqual(out, expected)
            hot = hot_section(asm)
            self.assertIn("testq $1,", hot)
            self.assertIn("testq $7,", hot)
            self.assertNotIn("andq $1,", hot)
            patterns = [
                r"leaq -7\(%r[a-z0-9]+,%r[a-z0-9]+,4\)",
                r"leaq -3\(,%r[a-z0-9]+,8\)",
                r"leaq 5\(,%r[a-z0-9]+,4\)",
                r"leaq 9\(%r[a-z0-9]+,%r[a-z0-9]+,1\)",
                r"leaq 11\(%r[a-z0-9]+\)",
                r"leaq 0\(%r[a-z0-9]+,%r[a-z0-9]+,8\)",
            ]
            for pat in patterns:
                self.assertRegex(hot, pat)
            self.assertIn("imulq", hot)  # coefficient 6 must keep the general path

    def test_no_ra_and_o0_preserve_output(self):
        source = SOURCE.read_text()
        asm, out, expected = compile_run(source, opt=2, extra_env={"PYADAMAS_NO_RA": "1"})
        self.assertEqual(out, expected)
        asm, out, expected = compile_run(source, opt=0)
        self.assertEqual(out, expected)
        self.assertNotIn("testq $1,", asm)
        self.assertNotRegex(asm, r"leaq 1\(%r[a-z0-9]+,%r[a-z0-9]+,2\)")

    def test_negative_variants_fall_back_and_match_cpython(self):
        cases = [
            (NEG_MOD, "testq $3,"),
            (NEG_MULTI, "testq $1,"),
        ]
        for source, forbidden in cases:
            asm, out, expected = compile_run(source, opt=2)
            self.assertEqual(out, expected)
            self.assertNotIn(forbidden, asm)
        asm, out, expected = compile_run(NEG_MULTI, opt=2)
        self.assertIn("andq $1,", asm)
        for source in (NEG_COEFF, NEG_DISP):
            asm, out, expected = compile_run(source, opt=2)
            self.assertEqual(out, expected)
            self.assertIn("imulq", asm)


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
