"""P31 offline PGO profile parsing, probes and layout branch-probability regressions."""

from pathlib import Path
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest.mock import patch


IR = '''func f0 __pa_main() -> int {
  slots: s0=bool
bb0 (entry):
  %0 = const.int 1  ; int @1
  branch %0, bb2, bb1  ; @1
bb1 (if.end):
  %1 = const.int 2  ; int @1
  return %1  ; @1
bb2 (if.then):
  %2 = const.int 3  ; int @1
  return %2  ; @1
}
'''

MULTI_IR = '''func f0 __pa_main() -> int {
  slots: s0=bool
bb0 (entry):
  %0 = const.int 1  ; int @1
  branch %0, bb2, bb1  ; @1
bb1 (second):
  %1 = const.int 2  ; int @1
  branch %1, bb4, bb3  ; @1
bb2 (first):
  %2 = const.int 3  ; int @1
  return %2  ; @1
bb3 (false):
  %3 = const.int 4  ; int @1
  return %3  ; @1
bb4 (true):
  %4 = const.int 5  ; int @1
  return %4  ; @1
}
'''


class PgoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = Path(__file__).resolve().parents[1] / "tools"
        with patch.object(sys, "path", [str(tools), *sys.path]):
            import pc_irfast_check
            import pgo
            cls.tool = pgo
            cls.ns = pc_irfast_check.load_ns()
            if "pgo_configure" not in cls.ns:
                exec((Path(__file__).resolve().parents[1] / "src/backend/pgo.py").read_text(), cls.ns)

    def module(self):
        ns = self.ns
        m = ns["irf_load_module"](IR)
        m.plan.opt2 = 1
        m.plan.linear_ra = 1
        m.plan.slot_alias = 1
        m.plan.target = "x86_64-sysv"
        return m

    def multi_module(self):
        ns = self.ns
        m = ns["irf_load_module"](MULTI_IR)
        m.plan.opt2 = 1
        m.plan.linear_ra = 1
        m.plan.slot_alias = 1
        m.plan.target = "x86_64-sysv"
        return m

    def profile(self, root, name="p.pgo", source="src", opt="2", target="x86_64-sysv",
                cfg="123", counts=None):
        path = Path(root) / name
        counts = counts or {"0:0": 10, "0:1": 0, "0:2": 10}
        lines = ["PYADAMAS-PGO 1", "source " + source, "opt " + opt,
                 "target " + target, "cfg " + cfg, "blocks " + str(len(counts))]
        for key, value in counts.items():
            fidx, bi = key.split(":")
            lines.append("block " + fidx + " " + bi + " " + str(value))
        path.write_text("\n".join(lines) + "\n")
        return path

    def test_profile_parses_counts_and_binding(self):
        ns = self.ns
        with tempfile.TemporaryDirectory() as td:
            p = self.profile(td)
            plan = ns["OutputPlan"]()
            plan.opt2 = 1
            plan.pgo_source = "src"
            plan.pgo_opt = "2"
            ns["pgo_load_profile"](plan, str(p), "x86_64-sysv")
        self.assertEqual(plan.pgo_valid, 1)
        self.assertEqual(plan.pgo_cfg, "123")
        self.assertEqual(plan.pgo_blocks["0:0"], 10)
        self.assertEqual(plan.pgo_blocks["0:1"], 0)

    def test_binding_confirmation_distinguishes_caller_checks(self):
        for source, opt, binding in (("", "", "cfg_only"), ("src", "", "source_only"),
                                     ("", "2", "opt_only"), ("src", "2", "full"),
                                     ("other", "2", "source mismatch"), ("src", "3", "opt mismatch")):
            with self.subTest(binding=binding), tempfile.TemporaryDirectory() as td, contextlib.redirect_stderr(io.StringIO()):
                m = self.module()
                plan = m.plan
                plan.pgo_requested = 1
                plan.pgo_source = source
                plan.pgo_opt = opt
                plan.pgo_confirm = str(Path(td) / "confirm")
                profile = self.profile(td, cfg=self.ns["pgo_cfg_hash"](m))
                self.ns["pgo_load_profile"](plan, str(profile), plan.target)
                self.ns["pgo_write_confirm"](m)
                fields, _ = self.tool.read_confirm(plan.pgo_confirm)
                if "mismatch" in binding:
                    self.assertEqual(fields["status"], "ignored")
                    self.assertIn(binding, fields["reason"])
                    self.assertEqual(self.ns["pgo_validate_profile"](m), 0)
                    continue
                self.assertEqual(fields["status"], "no_hit")
                self.assertEqual(fields["binding"], binding)
                self.assertEqual(fields.get("source", ""), source)
                self.assertEqual(fields.get("opt", ""), opt)
                expected, _ = self.tool.read_fields(profile)
                if binding == "full":
                    self.tool.require_binding(fields, expected)
                    for key in ("source", "opt", "target"):
                        with self.assertRaises(SystemExit):
                            self.tool.require_binding({**fields, key: "other"}, expected)
                else:
                    with self.assertRaises(SystemExit):
                        self.tool.require_binding(fields, expected)

    def test_bad_profiles_are_ignored_with_a_warning(self):
        ns = self.ns
        cases = {
            "empty": "",
            "header": "PYADAMAS-PGO 9\nsource s\nopt 2\ntarget x86_64-sysv\ncfg c\nblocks 0\n",
            "truncated": "PYADAMAS-PGO 1\nsource s\nopt 2\ntarget x86_64-sysv\ncfg c\nblocks 2\nblock 0 0 1\n",
            "blank": "PYADAMAS-PGO 1\nsource s\n\nopt 2\ntarget x86_64-sysv\ncfg c\nblocks 0\n",
            "target": "PYADAMAS-PGO 1\nsource s\nopt 2\ntarget x86_64-win64\ncfg c\nblocks 0\n",
            "opt": "PYADAMAS-PGO 1\nsource s\nopt 9\ntarget x86_64-sysv\ncfg c\nblocks 0\n",
            "negative": "PYADAMAS-PGO 1\nsource s\nopt 2\ntarget x86_64-sysv\ncfg c\nblocks 1\nblock 0 0 -1\n",
            "duplicate": "PYADAMAS-PGO 1\nsource s\nopt 2\ntarget x86_64-sysv\ncfg c\nblocks 2\nblock 0 0 1\nblock 0 0 2\n",
            "dupfield": "PYADAMAS-PGO 1\nsource s\nsource t\nopt 2\ntarget x86_64-sysv\ncfg c\nblocks 0\n",
            "unknown": "PYADAMAS-PGO 1\nsource s\nopt 2\ntarget x86_64-sysv\ncfg c\nblocks 0\nwhat x\n",
        }
        with tempfile.TemporaryDirectory() as td:
            for label, text in cases.items():
                p = Path(td) / (label + ".pgo")
                p.write_text(text)
                plan = ns["OutputPlan"]()
                plan.opt2 = 1
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    ns["pgo_load_profile"](plan, str(p), "x86_64-sysv")
                self.assertEqual(plan.pgo_valid, 0, label)
                self.assertIn("PGO ignored", err.getvalue(), label)
            big = Path(td) / "big.pgo"
            big.write_text("x" * (4 * 1024 * 1024 + 1))
            plan = ns["OutputPlan"]()
            plan.opt2 = 1
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                ns["pgo_load_profile"](plan, str(big), "x86_64-sysv")
            self.assertEqual(plan.pgo_valid, 0)
            self.assertIn("too large", err.getvalue())

    def test_pgo_changes_layout_and_cfg_mismatch_falls_back(self):
        ns = self.ns
        m = self.module()
        f = m.funcs[0]
        plan = m.plan
        plan.pgo_valid = 1
        plan.pgo_source = "s"
        plan.pgo_opt = "2"
        plan.pgo_target = "x86_64-sysv"
        plan.pgo_cfg = ns["pgo_cfg_hash"](m)
        plan.pgo_blocks = {"0:0": 100, "0:1": 0, "0:2": 100}
        plan.pgo_cfg_checked = 0
        ns["o2_layout_plan"](m, f)
        self.assertEqual(f.layout_order, [0, 2, 1])
        # Same CFG, opposite training: IR-order false fallthrough remains identity.
        plan.pgo_blocks = {"0:0": 100, "0:1": 100, "0:2": 0}
        plan.pgo_cfg_checked = 0
        f.layout_order = []
        ns["o2_layout_plan"](m, f)
        self.assertEqual(f.layout_order, [])
        # A profile for another CFG must be ignored, not used to reorder.
        plan.pgo_blocks = {"0:0": 100, "0:1": 0, "0:2": 100}
        plan.pgo_cfg = "0"
        plan.pgo_cfg_checked = 0
        f.layout_order = []
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            ns["o2_layout_plan"](m, f)
        self.assertEqual(f.layout_order, [])
        self.assertEqual(plan.pgo_valid, 0)
        self.assertIn("CFG mismatch", err.getvalue())
        # Missing or extra profile block keys must also be ignored.
        plan.pgo_valid = 1
        plan.pgo_blocks = {"0:0": 100, "0:2": 100}
        plan.pgo_cfg = ns["pgo_cfg_hash"](m)
        plan.pgo_cfg_checked = 0
        plan.pgo_warned = 0
        f.layout_order = []
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            ns["o2_layout_plan"](m, f)
        self.assertEqual(plan.pgo_valid, 0)
        self.assertIn("block set", err.getvalue())

    def test_eh_function_is_not_reordered_by_pgo(self):
        ns = self.ns
        m = self.module()
        f = m.funcs[0]
        m.handler_flags = [1]
        m.plan.pgo_valid = 1
        m.plan.pgo_cfg = ns["pgo_cfg_hash"](m)
        m.plan.pgo_blocks = {"0:0": 100, "0:1": 0, "0:2": 100}
        m.plan.pgo_cfg_checked = 0
        ns["o2_layout_plan"](m, f)
        self.assertEqual(f.layout_order, [])

    def test_multiple_branches_are_counted_and_preferenced(self):
        ns = self.ns
        m = self.multi_module()
        f = m.funcs[0]
        plan = m.plan
        plan.pgo_valid = 1
        plan.pgo_cfg = ns["pgo_cfg_hash"](m)
        plan.pgo_source = "s"
        plan.pgo_opt = "2"
        plan.pgo_target = "x86_64-sysv"
        plan.pgo_cfg_checked = 0
        plan.pgo_cfg_captured = 0
        plan.pgo_used_branches = 0
        plan.pgo_blocks = {"0:0": 100, "0:1": 0, "0:2": 100,
                           "0:3": 0, "0:4": 100}
        ns["o2_layout_plan"](m, f)
        self.assertEqual(plan.pgo_used_branches, 2)
        self.assertEqual(f.layout_order, [0, 2, 1, 4, 3])

    def test_schema_and_confirm_use_captured_pre_transform_cfg(self):
        ns = self.ns
        m = self.module()
        ns["pgo_capture_cfg"](m)
        pre = m.plan.pgo_cfg_pre
        self.assertTrue(pre)
        # Simulate a later backend transform changing block instruction counts.
        m.funcs[0].blocks[0].insts = []
        with tempfile.TemporaryDirectory() as td:
            schema = Path(td) / "schema.txt"
            confirm = Path(td) / "confirm.txt"
            m.plan.pgo_train = 1
            m.plan.pgo_schema = str(schema)
            m.plan.pgo_source = "s"
            m.plan.pgo_opt = "2"
            ns["pgo_write_schema"](m)
            self.assertIn("cfg " + pre, schema.read_text())
            m.plan.pgo_train = 0
            m.plan.pgo_confirm = str(confirm)
            m.plan.pgo_requested = 1
            m.plan.pgo_valid = 1
            m.plan.pgo_cfg = pre
            m.plan.pgo_blocks = {"0:0": 1, "0:1": 1, "0:2": 1}
            m.plan.pgo_used_branches = 1
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                ns["pgo_write_confirm"](m)
            self.assertIn("cfg " + pre, confirm.read_text())

    def test_training_schema_and_probe_preserve_flags_and_cfi(self):
        ns = self.ns
        m = self.module()
        f = m.funcs[0]
        with tempfile.TemporaryDirectory() as td:
            schema = Path(td) / "schema.txt"
            m.plan.pgo_train = 1
            m.plan.pgo_schema = str(schema)
            m.plan.pgo_source = "s"
            m.plan.pgo_opt = "2"
            ns["pgo_write_schema"](m)
            lines = schema.read_text().splitlines()
            self.assertEqual(lines[0], "PYADAMAS-PGO-SCHEMA 1")
            self.assertIn("source s", lines)
            self.assertIn("target x86_64-sysv", lines)
            self.assertIn("blocks 3", lines)
            st = ns["EmitState"](0)
            ns["pgo_emit_block_probe"](st, m, f, 0)
            text = "\n".join(st.out)
            self.assertIn("pushfq", text)
            self.assertIn("popfq", text)
            self.assertIn("lock incq pa_pgo_counts+", text)
            self.assertIn(".cfi_adjust_cfa_offset 8", text)
            self.assertIn(".cfi_adjust_cfa_offset -8", text)
            self.assertLess(text.index("pushfq"), text.index(".cfi_adjust_cfa_offset 8"))
            self.assertLess(text.index(".cfi_adjust_cfa_offset 8"), text.index("popfq"))
            self.assertNotIn("call", text)

    def test_parse_uint_rejects_before_overflow(self):
        ns = self.ns
        self.assertEqual(ns["pgo_parse_uint"]("18446744073709551616"), -1)
        self.assertEqual(ns["pgo_parse_uint"]("99999999999999999999999999999999999999"), -1)

    def test_confirmation_reports_used_and_no_hit(self):
        ns = self.ns
        m = self.module()
        f = m.funcs[0]
        with tempfile.TemporaryDirectory() as td:
            confirm = Path(td) / "confirm.txt"
            m.plan.pgo_confirm = str(confirm)
            m.plan.pgo_requested = 1
            m.plan.pgo_valid = 1
            m.plan.pgo_cfg = ns["pgo_cfg_hash"](m)
            m.plan.pgo_blocks = {"0:0": 1, "0:1": 1, "0:2": 1}
            m.plan.pgo_used_branches = 1
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                ns["pgo_write_confirm"](m)
            lines = confirm.read_text().splitlines()
            self.assertIn("status used", lines)
            self.assertIn("used_branches 1", lines)
            self.assertIn("PGO used", err.getvalue())
            m.plan.pgo_used_branches = 0
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                ns["pgo_write_confirm"](m)
            self.assertIn("status no_hit", confirm.read_text())
            self.assertIn("no branch matched", err.getvalue())

    def test_configure_is_explicit_and_rejects_lto(self):
        ns = self.ns
        with tempfile.TemporaryDirectory() as td:
            p = self.profile(td)
            plan = ns["OutputPlan"]()
            plan.opt2 = 1
            env = {"PYADAMAS_PGO_PROFILE": str(p), "PYADAMAS_PGO_SOURCE": "src",
                   "PYADAMAS_PGO_OPT": "2"}
            with patch.dict(os.environ, env, clear=True):
                ns["bind_output_plan_target"](plan, "x86_64-sysv")
            self.assertEqual(plan.pgo_valid, 1)
            plan2 = ns["OutputPlan"]()
            plan2.opt2 = 1
            env["PYADAMAS_LTO"] = "1"
            err = io.StringIO()
            with patch.dict(os.environ, env, clear=True), contextlib.redirect_stderr(err):
                ns["bind_output_plan_target"](plan2, "x86_64-sysv")
            self.assertEqual(plan2.pgo_valid, 0)
            self.assertIn("LTO+PGO", err.getvalue())

    def test_training_rejects_incomplete_provenance(self):
        for source, opt in (("", "2"), ("src", ""), ("src", "1")):
            env = {"PYADAMAS_PGO_TRAIN": "1", "PYADAMAS_PGO_SCHEMA": "schema",
                   "PYADAMAS_PGO_SOURCE": source, "PYADAMAS_PGO_OPT": opt}
            plan = self.module().plan
            with patch.dict(os.environ, env, clear=True), contextlib.redirect_stderr(io.StringIO()):
                self.ns["pgo_configure"](plan, plan.target)
            self.assertEqual(plan.pgo_train, 0)
            self.assertIn("requires source and opt", plan.pgo_reason)

    def test_training_configuration_is_explicit_and_needs_schema(self):
        ns = self.ns
        plan = ns["OutputPlan"]()
        plan.opt2 = 1
        env = {"PYADAMAS_PGO_TRAIN": "1", "PYADAMAS_PGO_SCHEMA": "/tmp/schema.txt",
               "PYADAMAS_PGO_SOURCE": "src", "PYADAMAS_PGO_OPT": "2"}
        with patch.dict(os.environ, env, clear=True):
            ns["bind_output_plan_target"](plan, "x86_64-sysv")
        self.assertEqual(plan.pgo_train, 1)
        self.assertEqual(plan.pgo_schema, "/tmp/schema.txt")
        plan2 = ns["OutputPlan"]()
        plan2.opt2 = 1
        env.pop("PYADAMAS_PGO_SCHEMA")
        err = io.StringIO()
        with patch.dict(os.environ, env, clear=True), contextlib.redirect_stderr(err):
            ns["bind_output_plan_target"](plan2, "x86_64-sysv")
        self.assertEqual(plan2.pgo_train, 0)
        self.assertIn("SCHEMA required", err.getvalue())

    def test_unsupported_opt_and_target_are_ignored(self):
        ns = self.ns
        with tempfile.TemporaryDirectory() as td:
            p = self.profile(td)
            env = {"PYADAMAS_PGO_PROFILE": str(p), "PYADAMAS_PGO_SOURCE": "src",
                   "PYADAMAS_PGO_OPT": "2"}
            for opt2, target, word in ((0, "x86_64-sysv", "O2/O3"),
                                       (1, "x86_64-win64", "target unsupported")):
                plan = ns["OutputPlan"]()
                plan.opt2 = opt2
                err = io.StringIO()
                with patch.dict(os.environ, env, clear=True), contextlib.redirect_stderr(err):
                    ns["bind_output_plan_target"](plan, target)
                self.assertEqual(plan.pgo_valid, 0)
                self.assertIn(word, err.getvalue())

    def test_default_analysis_does_not_capture_pgo_hash(self):
        ns = self.ns
        m = self.multi_module()
        for f in m.funcs:
            ns["analyze_func"](m, f)
        self.assertEqual(m.plan.pgo_cfg_captured, 0)
        self.assertEqual(m.plan.pgo_cfg_pre, "")


if __name__ == "__main__":
    unittest.main()
