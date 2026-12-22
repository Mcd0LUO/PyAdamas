"""P26 native DSE fixtures: cross-block deletion and side-effect safety."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "bootstrap/effects40"


class DsePathsNativeTests(unittest.TestCase):
    def compile_fixture(self, name):
        source = FIXTURES / name
        expected = subprocess.check_output([sys.executable, str(source)], timeout=10)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / (source.stem + ".s")
            env = dict(os.environ, CANON_IR_TEXT="1")
            proc = subprocess.run(
                [str(COMPILER), str(source), str(out), "--mode=canonical",
                 "--opt=dse", "--opt-report"],
                env=env, capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            report = proc.stderr.decode("utf-8", "replace")
            ir = out.with_suffix(".s.ir")
            ir_text = ir.read_text(encoding="utf-8") if ir.exists() else ""
            exe = Path(tmp) / (source.stem + ".out")
            subprocess.run(["cc", "-o", str(exe), str(out),
                            str(COMPILER.parent / "rt.o"), "-lm", "-ldl", "-lpthread"],
                           check=True, capture_output=True, timeout=30)
            actual = subprocess.check_output([str(exe)], timeout=10)
        return report, ir_text, actual, expected

    def test_positive_cross_block_dse_and_side_effect(self):
        report, ir_text, actual, expected = self.compile_fixture("dse_positive.py")
        self.assertIn("opt=dse deleted_stores=2 changed_funcs=1", report)
        self.assertEqual(actual, expected)
        self.assertIn(b"side 1", actual)
        self.assertIn(b"side 2", actual)
        hot = ir_text[ir_text.find("func f2 hot"):]
        self.assertGreaterEqual(hot.find("store.slot"), 0)
        self.assertEqual(hot.count("store.slot"), 1)

    def test_negative_read_before_overwrite_keeps_both_stores(self):
        report, ir_text, actual, expected = self.compile_fixture("dse_negative.py")
        self.assertIn("opt=dse deleted_stores=0 changed_funcs=0", report)
        self.assertEqual(actual, expected)
        hot = ir_text[ir_text.find("func f1 hot"):]
        self.assertEqual(hot.count("store.slot"), 4)


COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
