"""Self-hosted runtime contract: ABI tables and C bridges match PyAdamas defs."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_signatures as signatures


class SelfhostContract(unittest.TestCase):
    def test_live_tree_contract_holds(self):
        signatures.check_selfhost_names(ROOT)

    def test_missing_kernel_and_abi_names_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "runtime/selfhost").mkdir(parents=True)
            (root / "bootstrap").mkdir()
            (root / "runtime/selfhost/mod.py").write_text(
                "def rt_ok(x: int) -> int:\n    return x\n", encoding="utf-8")
            (root / "runtime/abi.h").write_text("int pa_known(void);\n", encoding="utf-8")
            (root / "bootstrap/runtime_selfhost_mod.c").write_text(
                "extern long kernel_rt_ok(long);\nextern long kernel_rt_missing(long);\n",
                encoding="utf-8")
            (root / "bootstrap/runtime_selfhost.py").write_text(
                'TABLE = {"rt_ok": ("pa_known", "i")}\n', encoding="utf-8")
            (root / "bootstrap/runtime_selfhost_modules.py").write_text(
                'EXTRA = "pa_missing"\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "kernel definitions missing: rt_missing"):
                signatures.check_selfhost_names(root)
            (root / "bootstrap/runtime_selfhost_mod.c").write_text(
                "extern long kernel_rt_ok(long);\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ABI names without definition: pa_missing"):
                signatures.check_selfhost_names(root)
            (root / "bootstrap/runtime_selfhost_modules.py").write_text(
                'EXTRA = "pa_known"\n', encoding="utf-8")
            signatures.check_selfhost_names(root)
        self.assertEqual(signatures.main(["--selfhost"]), 0)
        self.assertEqual(signatures.main(["--nope"]), 2)


if __name__ == "__main__":
    unittest.main()
