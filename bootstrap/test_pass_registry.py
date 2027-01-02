"""Pass registry table invariants: single source for order, needs and CFG preservation."""
from pathlib import Path
import sys
import unittest


class PassRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest
            cls.ir = selfhost_manifest.load_ir_reference(("opt_registry.py", "opt_pipe.py"))
        finally:
            sys.path.pop(0)

    def test_table_is_valid_and_derives_order(self):
        ir = self.ir
        ir["validate_pass_registry"]()
        specs = ir["PASS_SPECS"]
        self.assertEqual(len(specs), 32)
        self.assertEqual([s.name for s in specs if s.opt_in == 0], ir["IR_PASS_ORDER"])
        self.assertEqual([s.name for s in specs if s.opt_in == 1],
                         ["sccp", "gvn", "dse", "escape"])
        self.assertEqual(len(set(ir["IR_PASS_ORDER"])), len(ir["IR_PASS_ORDER"]))
        self.assertEqual(ir["IR_PASS_ORDER"][0], "fold")
        self.assertEqual(ir["IR_PASS_ORDER"][-1], "scalar_ssa")

    def test_every_pass_has_needs_and_cfg_contract(self):
        ir = self.ir
        for spec in ir["PASS_SPECS"]:
            with self.subTest(pass_name=spec.name):
                self.assertTrue(ir["ir_pass_registered"](spec.name))
                self.assertEqual(ir["pass_needs"](spec.name), spec.needs)
                self.assertEqual(ir["pass_preserves_cfg"](spec.name), spec.preserves_cfg == 1)
                tokens = [t.strip() for t in spec.needs.split(",")]
                self.assertTrue(tokens)
                for tok in tokens:
                    self.assertIn(tok, ir["PASS_NEEDS_TOKENS"])
                self.assertNotEqual(spec.needs, "-")

    def test_unknown_names_fail_closed(self):
        ir = self.ir
        self.assertFalse(ir["ir_pass_registered"]("not_a_pass"))
        for fn in ("pass_needs", "pass_preserves_cfg", "pass_spec"):
            with self.assertRaisesRegex(ValueError, "unregistered IR pass"):
                ir[fn]("not_a_pass")
        with self.assertRaisesRegex(ValueError, "no report formatter"):
            ir["opt_pass_report"]("not_a_pass", None)

    def test_malformed_table_is_rejected(self):
        ir = self.ir
        spec_cls = type(ir["PASS_SPECS"][0])
        original = ir["PASS_SPECS"]
        try:
            ir["PASS_SPECS"] = [spec_cls("fold", "cfg", 0, 0), spec_cls("fold", "cfg", 0, 0)]
            with self.assertRaisesRegex(ValueError, "duplicate IR pass"):
                ir["validate_pass_registry"]()
            ir["PASS_SPECS"] = [spec_cls("fold", "cfg,bogus", 0, 0)]
            with self.assertRaisesRegex(ValueError, "unknown analysis need"):
                ir["validate_pass_registry"]()
            ir["PASS_SPECS"] = [spec_cls("fold", "", 0, 0)]
            with self.assertRaisesRegex(ValueError, "missing analysis needs"):
                ir["validate_pass_registry"]()
        finally:
            ir["PASS_SPECS"] = original


if __name__ == "__main__":
    unittest.main()
