"""P27 native local object scalar-replacement O2/O3 checks."""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "bootstrap/effects40"


class LocalEscapeNativeTests(unittest.TestCase):
    def asm_case(self, name, level):
        source = FIXTURES / name
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out = root / (name + ".s")
            exe = root / (name + ".out")
            env = dict(os.environ, CANON_IR_TEXT="1")
            proc = subprocess.run(
                [str(COMPILER), "asm", "-O" + str(level), "-o", str(out), str(source)],
                env=env, capture_output=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            ir = out.with_suffix(".s.ir")
            ir_text = ir.read_text(encoding="utf-8") if ir.exists() else ""
            subprocess.run(["cc", "-o", str(exe), str(out),
                            str(COMPILER.parent / "rt.o"), "-lm", "-ldl", "-lpthread"],
                           check=True, capture_output=True, timeout=120)
            actual = subprocess.check_output([str(exe)], timeout=60)
        return ir_text, proc.stderr.decode("utf-8", "replace"), actual

    def build_case(self, name, level):
        source = FIXTURES / name
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / (name + ".out")
            proc = subprocess.run(
                [str(COMPILER), "build", "-O" + str(level), "-o", str(exe), str(source)],
                capture_output=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            actual = subprocess.check_output([str(exe)], timeout=60)
        return proc.stderr.decode("utf-8", "replace"), actual

    def test_positive_local_object_o2_o3_and_side_effect(self):
        for name in ("local_escape_positive.py", "local_escape_side.py"):
            with self.subTest(case=name):
                source = FIXTURES / name
                expected = subprocess.check_output([sys.executable, str(source)], timeout=60)
                o2_ir, _, o2_out = self.asm_case(name, 2)
                o3_ir, o3_report, o3_out = self.asm_case(name, 3)
                self.assertEqual(o2_out, expected)
                self.assertEqual(o3_out, expected)
                self.assertGreater(o2_ir.count("obj.new"), o3_ir.count("obj.new"))
                self.assertIn("opt=escape", o3_report)
                self.assertRegex(o3_report, r"objects=[1-9][0-9]*")
                b2_report, b2_out = self.build_case(name, 2)
                b3_report, b3_out = self.build_case(name, 3)
                self.assertEqual(b2_out, expected)
                self.assertEqual(b3_out, expected)
                self.assertNotIn("opt=escape", b2_report)
                self.assertIn("opt=escape", b3_report)
                self.assertRegex(b3_report, r"objects=[1-9][0-9]*")

    def test_negative_reassignment_keeps_o2_o3_allocations(self):
        name = "local_escape_negative.py"
        source = FIXTURES / name
        expected = subprocess.check_output([sys.executable, str(source)], timeout=60)
        o2_ir, o2_report, o2_out = self.asm_case(name, 2)
        o3_ir, o3_report, o3_out = self.asm_case(name, 3)
        self.assertEqual(o2_out, expected)
        self.assertEqual(o3_out, expected)
        self.assertEqual(o3_ir.count("obj.new"), o2_ir.count("obj.new"))
        self.assertIn("opt=escape lists=0 tuples=0 changed_funcs=0", o3_report)
        self.assertNotIn("objects=", o3_report)
        _, b2_out = self.build_case(name, 2)
        _, b3_out = self.build_case(name, 3)
        self.assertEqual(b2_out, expected)
        self.assertEqual(b3_out, expected)


COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
