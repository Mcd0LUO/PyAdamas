"""Native inline+gvn field.get reuse checks on permanent fixtures."""

from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
FIXTURES = ROOT / "bootstrap" / "effects40"


class GvnFieldsNativeTests(unittest.TestCase):
    def run_case(self, source, flags):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "case.py"
            out = root / "case.s"
            exe = root / "case"
            src.write_text(source)
            env = dict(os.environ)
            env["CANON_IR_TEXT"] = "1"
            expected = subprocess.check_output([sys.executable, str(src)], timeout=60)
            proc = subprocess.run(
                [str(COMPILER), str(src), str(out), "--mode=canonical", *flags],
                cwd=root, env=env, capture_output=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            ir = (root / "case.s.ir").read_text()
            subprocess.run(["cc", "-o", str(exe), str(out),
                            str(COMPILER.parent / "rt.o"), "-lm", "-ldl", "-lpthread"],
                           check=True, cwd=root)
            actual = subprocess.check_output([str(exe)], timeout=60)
            return ir, proc.stderr.decode("utf-8", "replace"), expected, actual

    def test_fresh_field_positive_native(self):
        source = (FIXTURES / "gvn_field_positive.py").read_text()
        base_flags = ("--opt=fold,inline",)
        gvn_flags = ("--opt=fold,inline,gvn", "--opt-report")
        self.assertNotIn("escape", " ".join(gvn_flags))
        base_ir, _, expected, base_out = self.run_case(source, base_flags)
        gvn_ir, trace, _, gvn_out = self.run_case(source, gvn_flags)
        self.assertEqual(base_out, expected)
        self.assertEqual(gvn_out, expected)
        self.assertLess(gvn_ir.count("field.get"), base_ir.count("field.get"))
        self.assertRegex(trace, r"opt=gvn reused_exprs=[0-9]+ reused_loads=[1-9][0-9]*")

    def test_field_negative_and_pressure_native(self):
        for name in ("gvn_field_negative.py", "gvn_field_pressure.py"):
            with self.subTest(case=name):
                source = (FIXTURES / name).read_text()
                base_ir, _, expected, base_out = self.run_case(
                    source, ("--opt=fold,inline",))
                gvn_ir, trace, _, gvn_out = self.run_case(
                    source, ("--opt=fold,inline,gvn", "--opt-report"))
                self.assertEqual(base_out, expected)
                self.assertEqual(gvn_out, expected)
                self.assertEqual(gvn_ir.count("field.get"), base_ir.count("field.get"))
                self.assertIn("reused_loads=0", trace)
                self.assertEqual(gvn_ir.count("call."), base_ir.count("call."))


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
