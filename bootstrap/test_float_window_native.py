"""P34 native float-window packed-update checks (accepts a candidate compiler path)."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_float_window import (  # noqa: E402
    ADD, ALIAS, ALIAS_GUARD, BOUNDS, GUARD, INTERMEDIATE, LEFT_ROUND,
    NEG_INDEX, POS, REL_ALIAS, RIGHT_ROUND, SPECIAL,
)


class FloatWindowNativeTests(unittest.TestCase):
    def clean_env(self):
        env = {k: v for k, v in os.environ.items()
               if k != "PYADAMAS_LTO" and not k.startswith("PYADAMAS_PGO")}
        env["CANON_IR_TEXT"] = "1"
        return env

    def asm_case(self, source, level, target=None, compiler=None):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "case.py"
            out = root / "case.s"
            src.write_text(source, encoding="utf-8")
            cmd = [str(compiler or COMPILER), "asm", "-O" + str(level)]
            if target is not None:
                cmd.append("--target=" + target)
            cmd.extend(["-o", str(out), str(src)])
            proc = subprocess.run(cmd, env=self.clean_env(), capture_output=True, timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            return out.read_text(encoding="utf-8")

    def build_case(self, source, level):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        src = root / "case.py"
        exe = root / "case"
        src.write_text(source, encoding="utf-8")
        proc = subprocess.run([str(COMPILER), "build", "-O" + str(level),
                               "-o", str(exe), str(src)],
                              env=self.clean_env(), capture_output=True, timeout=180)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        return exe, src

    def expected(self, src):
        return subprocess.check_output([sys.executable, str(src)], timeout=120)

    def run_case(self, source, level):
        exe, src = self.build_case(source, level)
        return subprocess.check_output([str(exe)], timeout=120), self.expected(src)

    def packed_count(self, text):
        return sum(text.count("\t" + m) for m in ("mulpd", "subpd", "addpd", "movupd"))

    def test_positive_pair_packed_o2_o3(self):
        for level in (2, 3):
            with self.subTest(level=level):
                text = self.asm_case(POS, level)
                self.assertGreaterEqual(self.packed_count(text), 5)
                self.assertIn("\tmulpd ", text)
                self.assertIn("\tsubpd ", text)
                self.assertIn("\tmovupd ", text)
                self.assertNotIn("vfmadd", text)
                self.assertNotIn("vfmsub", text)
                self.assertIn("cmpq $7, %rcx", text)
                got, expected = self.run_case(POS, level)
                self.assertEqual(got, expected)
        text = self.asm_case(ADD, 2)
        self.assertIn("\taddpd ", text)
        got, expected = self.run_case(ADD, 2)
        self.assertEqual(got, expected)

    def test_real_nbody_hits_packed_window(self):
        source = (ROOT / "bench/compare/nbody.py").read_text(encoding="utf-8")
        for level in (2, 3):
            with self.subTest(level=level):
                text = self.asm_case(source, level)
                self.assertGreaterEqual(self.packed_count(text), 8)
                self.assertIn("\tmulpd ", text)
                self.assertIn("\tsubpd ", text)
                self.assertIn("\taddpd ", text)
                got, expected = self.run_case(source, level)
                self.assertEqual(got, expected)

    def test_negative_alias_intermediate_negative_index(self):
        for name, source in (("alias", ALIAS), ("intermediate", INTERMEDIATE),
                             ("negative_index", NEG_INDEX), ("relative_alias", REL_ALIAS)):
            with self.subTest(name=name):
                text = self.asm_case(source, 2)
                self.assertEqual(self.packed_count(text), 0)
                got, expected = self.run_case(source, 2)
                self.assertEqual(got, expected)

    def test_bounds_guard_and_base_lower_bound(self):
        text = self.asm_case(BOUNDS, 2)
        self.assertGreaterEqual(self.packed_count(text), 4)
        got, expected = self.run_case(BOUNDS, 2)
        self.assertEqual(got, expected)
        text = self.asm_case(GUARD, 2)
        self.assertIn("cmpq $7, %rcx", text)
        self.assertGreaterEqual(self.packed_count(text), 4)
        got, expected = self.run_case(GUARD, 2)
        self.assertEqual(got, expected)
        text = self.asm_case(ALIAS_GUARD, 2)
        self.assertIn("cmpq $1, %rcx", text)
        self.assertGreaterEqual(self.packed_count(text), 4)
        got, expected = self.run_case(ALIAS_GUARD, 2)
        self.assertEqual(got, expected)

    def test_left_chain_only_and_rounding_difference(self):
        left_text = self.asm_case(LEFT_ROUND, 2)
        right_text = self.asm_case(RIGHT_ROUND, 2)
        self.assertGreaterEqual(self.packed_count(left_text), 4)
        self.assertEqual(self.packed_count(right_text), 0)
        left_got, left_expected = self.run_case(LEFT_ROUND, 2)
        right_got, right_expected = self.run_case(RIGHT_ROUND, 2)
        self.assertEqual(left_got, left_expected)
        self.assertEqual(right_got, right_expected)
        self.assertNotEqual(left_got, right_got)

    def test_special_values_keep_nan_inf_and_signed_zero(self):
        text = self.asm_case(SPECIAL, 2)
        self.assertGreaterEqual(self.packed_count(text), 4)
        self.assertNotIn("vfmadd", text)
        self.assertNotIn("vfmsub", text)
        got, expected = self.run_case(SPECIAL, 2)
        self.assertEqual(got, expected)

    def test_o0_keeps_existing_path_and_win64_packs(self):
        text = self.asm_case(POS, 0)
        self.assertEqual(self.packed_count(text), 0)
        got, expected = self.run_case(POS, 0)
        self.assertEqual(got, expected)
        text = self.asm_case(POS, 2, target="x86_64-win64")
        self.assertGreaterEqual(self.packed_count(text), 5)

    def test_no_pair_fallback_matches_base_asm(self):
        base = ROOT / "build/solo/arch/p33-34/base/pyadamas"
        if not base.exists():
            self.skipTest("baseline compiler not present")
        for name, source in (("right_round", RIGHT_ROUND), ("alias", ALIAS),
                             ("negative_index", NEG_INDEX)):
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    src = root / "case.py"
                    src.write_text(source, encoding="utf-8")
                    texts = []
                    for tag, compiler in (("base", base), ("candidate", COMPILER)):
                        out = root / (tag + ".s")
                        proc = subprocess.run(
                            [str(compiler), "asm", "-O2", "-o", str(out), str(src)],
                            env=self.clean_env(), capture_output=True, timeout=180)
                        self.assertEqual(proc.returncode, 0,
                                         proc.stderr.decode("utf-8", "replace"))
                        texts.append(out.read_text(encoding="utf-8"))
                    self.assertEqual(texts[0], texts[1])

    def test_mandelbrot_unchanged_by_float_window(self):
        source = (ROOT / "bench/compare/mandelbrot.py").read_text(encoding="utf-8")
        text = self.asm_case(source, 3)
        self.assertEqual(self.packed_count(text), 0)
        self.assertIn("vmulpd", text)
        got, expected = self.run_case(source, 3)
        self.assertEqual(got, expected)


COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
