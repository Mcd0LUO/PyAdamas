"""Targeted optional SCCP/GVN/DSE regressions on real IR and reports."""
from pathlib import Path
import os
import sys
import unittest


class GvnDseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest
            cls.ir = selfhost_manifest.load_ir_reference((
                "opt_fold.py", "opt_sccp.py",
                "opt_gvn.py", "opt_dse.py", "opt_registry.py", "opt_pipe.py"))
        finally:
            sys.path.pop(0)
        cls.ir["os"] = os
        cls.ir["sys"] = sys

    def parse(self, text):
        return self.ir["ir_parse_text"](text)

    def run_opt(self, text, name):
        mod = self.parse(text)
        self.ir["verify_pass_ir"](mod, "before " + name)
        ret = self.ir["opt_run_module"](mod, name, False, False)
        self.ir["verify_pass_ir"](mod, "after " + name)
        return mod, ret

    def run_field_opt(self, text, name, fields=None):
        mod = self.parse(text)
        mod.class_field_tys = [["int", "int"]] if fields is None else [fields]
        self.ir["verify_pass_ir"](mod, "before " + name)
        ret = self.ir["opt_run_module"](mod, name, False, False)
        self.ir["verify_pass_ir"](mod, "after " + name)
        return mod, ret

    def test_gvn_reuses_pure_expression_across_dominated_blocks(self):
        text = (
            "func f0 sample(s0:int, s1:int) -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s1  ; int\n"
            "  %2 = bin.add %0, %1  ; int\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %3 = bin.add %1, %0  ; int\n"
            "  %4 = cmp.eq %2, %3  ; bool\n"
            "  branch %4, bb2, bb3\n"
            "bb2 (yes):\n"
            "  %5 = const.int 1  ; int\n"
            "  return %5\n"
            "bb3 (no):\n"
            "  %6 = const.int 0  ; int\n"
            "  return %6\n"
            "}\n")
        mod, _ = self.run_opt(text, "gvn")
        self.assertEqual(mod.stats.gvn, [1, 0, 1])
        self.assertEqual(mod.funcs[0].blocks[1].insts[0].op, "mov")
        self.assertEqual(mod.funcs[0].blocks[1].insts[0].uses, [2])

    def test_gvn_reuses_slot_load_with_same_def_token(self):
        text = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 5  ; int\n"
            "  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %2 = load.slot s0  ; int\n"
            "  %3 = cmp.eq %1, %2  ; bool\n"
            "  branch %3, bb2, bb3\n"
            "bb2 (yes):\n"
            "  %4 = const.int 1  ; int\n"
            "  return %4\n"
            "bb3 (no):\n"
            "  %5 = const.int 0  ; int\n"
            "  return %5\n"
            "}\n")
        mod, _ = self.run_opt(text, "gvn")
        self.assertEqual(mod.stats.gvn, [0, 1, 1])
        self.assertEqual(mod.funcs[0].blocks[1].insts[0].op, "mov")
        self.assertEqual(mod.funcs[0].blocks[1].insts[0].uses, [1])

    def test_gvn_reuses_adjacent_same_slot_load(self):
        text = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 5  ; int\n"
            "  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = load.slot s0  ; int\n"
            "  %3 = cmp.eq %1, %2  ; bool\n"
            "  branch %3, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %4 = const.int 1  ; int\n"
            "  return %4\n"
            "bb2 (no):\n"
            "  %5 = const.int 0  ; int\n"
            "  return %5\n"
            "}\n")
        mod, _ = self.run_opt(text, "gvn")
        self.assertEqual(mod.stats.gvn, [0, 1, 1])
        self.assertEqual(mod.funcs[0].blocks[0].insts[3].op, "mov")
        self.assertEqual(mod.funcs[0].blocks[0].insts[3].uses, [1])

    def test_gvn_does_not_reuse_across_non_dominating_branches(self):
        text = (
            "func f0 sample(s0:int, s1:int, s2:bool) -> int {\n"
            "  slots: s0=int s1=int s2=bool\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s1  ; int\n"
            "  %2 = load.slot s2  ; bool\n"
            "  branch %2, bb1, bb2\n"
            "bb1 (left):\n"
            "  %3 = bin.add %0, %1  ; int\n"
            "  jump bb3\n"
            "bb2 (right):\n"
            "  %4 = bin.add %0, %1  ; int\n"
            "  jump bb3\n"
            "bb3 (join):\n"
            "  %5 = bin.add %0, %1  ; int\n"
            "  %6 = const.int 0  ; int\n"
            "  return %6\n"
            "}\n")
        mod, _ = self.run_opt(text, "gvn")
        self.assertEqual(mod.stats.gvn, [0, 0, 0])
        self.assertEqual(mod.funcs[0].blocks[1].insts[0].op, "bin.add")
        self.assertEqual(mod.funcs[0].blocks[2].insts[0].op, "bin.add")
        self.assertEqual(mod.funcs[0].blocks[3].insts[0].op, "bin.add")

    def test_gvn_handles_more_than_64_blocks(self):
        lines = ["func f0 sample(s0:int, s1:int) -> int {",
                 "  slots: s0=int s1=int",
                 "bb0 (entry):",
                 "  %0 = load.slot s0  ; int",
                 "  %1 = load.slot s1  ; int",
                 "  %2 = bin.add %0, %1  ; int",
                 "  jump bb1"]
        blocks = 65
        i = 1
        while i < blocks:
            lines.append("bb" + str(i) + " (b" + str(i) + "):")
            lines.append("  %" + str(2 + i) + " = bin.add %0, %1  ; int")
            if i + 1 < blocks:
                lines.append("  jump bb" + str(i + 1))
            else:
                lines.append("  %" + str(2 + blocks) + " = const.int 0  ; int")
                lines.append("  return %" + str(2 + blocks))
            i += 1
        lines.append("}")
        mod, _ = self.run_opt("\n".join(lines) + "\n", "gvn")
        self.assertEqual(mod.stats.gvn, [blocks - 1, 0, 1])
        self.assertEqual(mod.funcs[0].blocks[1].insts[0].op, "mov")
        self.assertEqual(mod.funcs[0].blocks[blocks - 1].insts[0].op, "mov")

    def test_gvn_does_not_normalize_float_bin_operands(self):
        text = (
            "func f0 sample(s0:float, s1:float) -> int {\n"
            "  slots: s0=float s1=float\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; float\n"
            "  %1 = load.slot s1  ; float\n"
            "  %2 = bin.add %0, %1  ; float\n"
            "  %3 = bin.add %1, %0  ; float\n"
            "  %4 = bin.mul %0, %1  ; float\n"
            "  %5 = bin.mul %1, %0  ; float\n"
            "  %6 = const.int 0  ; int\n"
            "  return %6\n"
            "}\n")
        mod, _ = self.run_opt(text, "gvn")
        self.assertEqual(mod.stats.gvn, [0, 0, 0])
        self.assertEqual(mod.funcs[0].blocks[0].insts[3].op, "bin.add")
        self.assertEqual(mod.funcs[0].blocks[0].insts[5].op, "bin.mul")

    def test_gvn_bails_on_multiple_definitions_and_eh(self):
        multi = (
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = const.int 2  ; int\n"
            "  %2 = bin.add %1, %1  ; int\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %0 = const.int 3  ; int\n"
            "  %3 = bin.add %1, %1  ; int\n"
            "  %4 = const.int 0  ; int\n"
            "  return %4\n"
            "}\n")
        mod, _ = self.run_opt(multi, "gvn")
        self.assertEqual(mod.stats.gvn, [0, 0, 0])
        self.assertEqual(mod.funcs[0].blocks[1].insts[1].op, "bin.add")
        eh = (
            "func f0 sample() -> int {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  eh.begin\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = bin.add %0, %0  ; int\n"
            "  jump bb1\n"
            "bb1 (yes):\n"
            "  eh.end\n"
            "  %2 = bin.add %0, %0  ; int\n"
            "  %3 = const.int 0  ; int\n"
            "  return %3\n"
            "bb2 (land):\n"
            "  eh.landing.pad\n"
            "  %4 = const.int 0  ; int\n"
            "  return %4\n"
            "}\n")
        mod2, _ = self.run_opt(eh, "gvn")
        self.assertEqual(mod2.stats.gvn, [0, 0, 0])
        self.assertEqual(mod2.funcs[0].blocks[1].insts[1].op, "bin.add")

    def test_gvn_rejects_unknown_call_and_loop_exit_reuse(self):
        call_text = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  _ = call.rt pa_lang_gaps_enable()\n"
            "  %2 = load.slot s0  ; int\n"
            "  %3 = cmp.eq %1, %2  ; bool\n"
            "  branch %3, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %4 = const.int 1  ; int\n"
            "  return %4\n"
            "bb2 (no):\n"
            "  %5 = const.int 0  ; int\n"
            "  return %5\n"
            "}\n")
        mod, _ = self.run_opt(call_text, "gvn")
        self.assertEqual(mod.stats.gvn, [0, 0, 0])
        self.assertEqual(mod.funcs[0].blocks[0].insts[4].op, "load.slot")
        loop = (
            "func f0 sample(s0:int, s1:int) -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s1  ; int\n"
            "  jump bb1\n"
            "bb1 (head):\n"
            "  %2 = const.int 0  ; int\n"
            "  %3 = load.slot s0  ; int\n"
            "  %4 = cmp.lt %2, %3  ; bool\n"
            "  branch %4, bb2, bb3\n"
            "bb2 (body):\n"
            "  %5 = bin.add %0, %1  ; int\n"
            "  jump bb1\n"
            "bb3 (exit):\n"
            "  %6 = bin.add %0, %1  ; int\n"
            "  return %6\n"
            "}\n")
        mod2, _ = self.run_opt(loop, "gvn")
        self.assertEqual(mod2.stats.gvn, [0, 0, 0])
        self.assertEqual(mod2.funcs[0].blocks[2].insts[0].op, "bin.add")
        self.assertEqual(mod2.funcs[0].blocks[3].insts[0].op, "bin.add")

    def test_gvn_rejects_entry_and_merge_memory_tokens(self):
        entry = (
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = cmp.eq %0, %1  ; bool\n"
            "  branch %2, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %3 = const.int 1  ; int\n"
            "  return %3\n"
            "bb2 (no):\n"
            "  %4 = const.int 0  ; int\n"
            "  return %4\n"
            "}\n")
        mod, _ = self.run_opt(entry, "gvn")
        self.assertEqual(mod.stats.gvn, [0, 0, 0])
        self.assertEqual(mod.funcs[0].blocks[0].insts[1].op, "load.slot")
        merge = (
            "func f0 sample(s1:bool) -> int {\n"
            "  slots: s0=int s1=bool\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = load.slot s1  ; bool\n"
            "  branch %2, bb1, bb2\n"
            "bb1 (left):\n"
            "  %3 = const.int 2  ; int\n"
            "  store.slot s0, %3\n"
            "  jump bb3\n"
            "bb2 (right):\n"
            "  jump bb3\n"
            "bb3 (join):\n"
            "  %4 = load.slot s0  ; int\n"
            "  %5 = cmp.eq %1, %4  ; bool\n"
            "  branch %5, bb4, bb5\n"
            "bb4 (yes):\n"
            "  %6 = const.int 1  ; int\n"
            "  return %6\n"
            "bb5 (no):\n"
            "  %7 = const.int 0  ; int\n"
            "  return %7\n"
            "}\n")
        mod2, _ = self.run_opt(merge, "gvn")
        self.assertEqual(mod2.stats.gvn, [0, 0, 0])
        self.assertEqual(mod2.funcs[0].blocks[3].insts[0].op, "load.slot")

    def test_dse_deletes_overwritten_store_and_keeps_evaluation(self):
        text = (
            "func f0 sample(s0:int, s1:int) -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s1  ; int\n"
            "  %2 = bin.add %0, %1  ; int\n"
            "  _ = call.rt pa_lang_gaps_enable()\n"
            "  store.slot s0, %2\n"
            "  %3 = const.int 9  ; int\n"
            "  store.slot s0, %3\n"
            "  %4 = load.slot s0  ; int\n"
            "  return %4\n"
            "}\n")
        mod, _ = self.run_opt(text, "dse")
        self.assertEqual(mod.stats.dse, [1, 1])
        insts = mod.funcs[0].blocks[0].insts
        stores = [i for i in insts if i.op == "store.slot"]
        self.assertEqual(len(stores), 1)
        self.assertEqual(stores[0].uses, [3])
        self.assertTrue(any(i.op == "call.rt" for i in insts))
        self.assertTrue(any(i.op == "bin.add" for i in insts))

    def test_dse_rejects_read_barrier_escape_cross_block_and_eh(self):
        read = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = const.int 2  ; int\n"
            "  store.slot s0, %0\n"
            "  %2 = load.slot s0  ; int\n"
            "  store.slot s0, %1\n"
            "  return %2\n"
            "}\n")
        mod, _ = self.run_opt(read, "dse")
        self.assertEqual(mod.stats.dse, [0, 0])
        self.assertEqual(sum(1 for i in mod.funcs[0].blocks[0].insts if i.op == "store.slot"), 2)
        addressed = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = slot.addr s0  ; ptr\n"
            "  store.slot s0, %0\n"
            "  store.slot s0, %0\n"
            "  %2 = load.slot s0  ; int\n"
            "  return %2\n"
            "}\n")
        mod2, _ = self.run_opt(addressed, "dse")
        self.assertEqual(mod2.stats.dse, [0, 0])
        self.assertEqual(sum(1 for i in mod2.funcs[0].blocks[0].insts if i.op == "store.slot"), 2)
        cross = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  return %1\n"
            "}\n")
        mod3, _ = self.run_opt(cross, "dse")
        self.assertEqual(mod3.stats.dse, [1, 1])
        self.assertEqual(sum(1 for i in mod3.funcs[0].blocks[0].insts
                             if i.op == "store.slot"), 0)
        self.assertEqual(sum(1 for i in mod3.funcs[0].blocks[1].insts
                             if i.op == "store.slot"), 1)
        self.assertTrue(any(i.op == "load.slot" for i in mod3.funcs[0].blocks[1].insts))
        cross_read = (
            "func f0 sample() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  store.slot s0, %0\n  jump bb1\n"
            "bb1 (next):\n  %1 = load.slot s0  ; int\n"
            "  store.slot s0, %0\n  return %1\n}\n")
        mod3b, _ = self.run_opt(cross_read, "dse")
        self.assertEqual(mod3b.stats.dse, [0, 0])
        self.assertEqual(sum(1 for i in mod3b.funcs[0].blocks[0].insts
                             if i.op == "store.slot"), 1)
        self.assertEqual(sum(1 for i in mod3b.funcs[0].blocks[1].insts
                             if i.op == "store.slot"), 1)
        eh = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  eh.begin\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  store.slot s0, %0\n"
            "  eh.end\n"
            "  %1 = load.slot s0  ; int\n"
            "  return %1\n"
            "bb1 (land):\n"
            "  eh.landing.pad\n"
            "  %2 = const.int 0  ; int\n"
            "  return %2\n"
            "}\n")
        mod4, _ = self.run_opt(eh, "dse")
        self.assertEqual(mod4.stats.dse, [0, 0])
        self.assertEqual(sum(1 for i in mod4.funcs[0].blocks[0].insts if i.op == "store.slot"), 2)

    def test_optional_passes_are_not_in_default_pipeline(self):
        ir = self.ir
        for name in ("sccp", "gvn", "dse"):
            self.assertTrue(ir["ir_pass_registered"](name))
            self.assertNotIn(name, ir["IR_PASS_ORDER"])
        plan = ir["opt_pipe_plan"](False)
        for name in ("sccp", "gvn", "dse"):
            self.assertNotIn(name, plan)
        self.assertTrue(ir["pass_preserves_cfg"]("gvn"))
        self.assertTrue(ir["pass_preserves_cfg"]("dse"))
        self.assertFalse(ir["pass_preserves_cfg"]("sccp"))

    def test_cli_report_and_independent_combination_chains(self):
        text = (
            "func f0 sample(s0:int, s1:int) -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s1  ; int\n"
            "  %2 = bin.add %0, %1  ; int\n"
            "  store.slot s0, %2\n"
            "  %3 = const.int 9  ; int\n"
            "  store.slot s0, %3\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %4 = bin.add %0, %1  ; int\n"
            "  %5 = load.slot s0  ; int\n"
            "  %6 = cmp.eq %4, %5  ; bool\n"
            "  branch %6, bb2, bb3\n"
            "bb2 (yes):\n"
            "  %7 = const.int 1  ; int\n"
            "  return %7\n"
            "bb3 (no):\n"
            "  %8 = const.int 0  ; int\n"
            "  return %8\n"
            "}\n")
        ir = self.ir
        for name, expected in (
                ("sccp", "opt=sccp folded_branches=0 unreachable_blocks=0 changed_funcs=0"),
                ("gvn", "opt=gvn reused_exprs=1 reused_loads=0 changed_funcs=1"),
                ("dse", "opt=dse deleted_stores=1 changed_funcs=1")):
            with self.subTest(name=name):
                mod, ret = self.run_opt(text, name)
                self.assertFalse(ret)
                self.assertIn(expected, ir["opt_report"](name, mod.stats))
        mod, ret = self.run_opt(text, "sccp,gvn,dse")
        self.assertTrue(ret)
        report = ir["opt_report"]("sccp,gvn,dse", mod.stats)
        self.assertIn("opt=chain sccp,gvn,dse", report)
        self.assertIn("opt=sccp folded_branches=0 unreachable_blocks=0 changed_funcs=0", report)
        self.assertIn("opt=gvn reused_exprs=1 reused_loads=0 changed_funcs=1", report)
        self.assertIn("opt=dse deleted_stores=1 changed_funcs=1", report)
        self.assertEqual(report.splitlines()[1].startswith("opt=sccp "), True)
        self.assertEqual(report.splitlines()[2].startswith("opt=gvn "), True)
        self.assertEqual(report.splitlines()[3].startswith("opt=dse "), True)
        opt = ir["OptOptions"]()
        self.assertTrue(ir["opt_cli_parse"]("--opt-report", opt))
        self.assertTrue(ir["opt_cli_parse"]("--opt=sccp,gvn,dse", opt))
        self.assertEqual(opt.passes, "sccp,gvn,dse")
        self.assertTrue(opt.report)
        mod2 = self.parse(text)
        self.assertTrue(ir["opt_run_module"](mod2, opt.passes, opt.strict, opt.report))
        self.assertIn("opt=chain sccp,gvn,dse", ir["opt_report"](opt.passes, mod2.stats))

    def test_gvn_and_dse_invalidate_active_analysis_values(self):
        text = (
            "func f0 sample(s0:int, s1:int) -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s1  ; int\n"
            "  %2 = bin.add %0, %1  ; int\n"
            "  store.slot s0, %2\n"
            "  %3 = const.int 9  ; int\n"
            "  store.slot s0, %3\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %4 = bin.add %0, %1  ; int\n"
            "  %5 = load.slot s0  ; int\n"
            "  %6 = cmp.eq %4, %5  ; bool\n"
            "  branch %6, bb2, bb3\n"
            "bb2 (yes):\n"
            "  %7 = const.int 1  ; int\n"
            "  return %7\n"
            "bb3 (no):\n"
            "  %8 = const.int 0  ; int\n"
            "  return %8\n"
            "}\n")
        ir = self.ir
        for name in ("gvn", "dse"):
            with self.subTest(name=name):
                mod = self.parse(text)
                mgr = ir["AnalysisManager"]()
                mod.active_analyses.append(mgr)
                fa = mgr.function(mod.funcs[0])
                fa.use_def()
                fa.slots()
                fa.flow([])
                self.assertEqual(len(fa.definitions), 1)
                self.assertEqual(len(fa.memory), 1)
                self.assertEqual(len(fa.flows), 1)
                if name == "gvn":
                    ir["opt_pass_gvn"](mod)
                else:
                    ir["opt_pass_dse"](mod)
                self.assertEqual(len(fa.definitions), 0)
                self.assertEqual(len(fa.memory), 0)
                self.assertEqual(len(fa.flows), 1)
                self.assertEqual(len(mgr.calls), 0)
                self.assertEqual(len(mgr.references), 0)
                self.assertEqual(len(mgr.shapes), 0)
                self.assertEqual(len(mod.active_analyses), 1)

    def test_gvn_reuses_slot_load_across_safe_direct_call(self):
        text = (
            "func f0 callee() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  return %0\n}\n"
            "func f1 caller() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 5  ; int\n  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = call.direct f0()  ; int\n"
            "  %3 = load.slot s0  ; int\n"
            "  %4 = bin.add %1, %3  ; int\n  return %4\n}\n")
        mod, _ = self.run_opt(text, "gvn")
        self.assertEqual(mod.stats.gvn, [0, 1, 1])
        insts = mod.funcs[1].blocks[0].insts
        self.assertEqual(insts[3].op, "call.direct")
        self.assertEqual(insts[4].op, "mov")
        self.assertEqual(insts[4].uses, [1])
        cross = (
            "func f0 callee() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  return %0\n}\n"
            "func f1 caller() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 5  ; int\n  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = call.direct f0()  ; int\n  jump bb1\n"
            "bb1 (next):\n  %3 = load.slot s0  ; int\n"
            "  %4 = bin.add %1, %3  ; int\n  return %4\n}\n")
        mod2, _ = self.run_opt(cross, "gvn")
        self.assertEqual(mod2.stats.gvn, [0, 1, 1])
        self.assertEqual(mod2.funcs[1].blocks[1].insts[0].op, "mov")

    def test_gvn_rejects_unsafe_direct_call_and_dse_keeps_call_barrier(self):
        wrong = (
            "func f0 callee(s0:int) -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n  return %0\n}\n"
            "func f1 caller() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 5  ; int\n  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = call.direct f0()  ; int\n"
            "  %3 = load.slot s0  ; int\n"
            "  %4 = bin.add %1, %3  ; int\n  return %4\n}\n")
        mod, _ = self.run_opt(wrong, "gvn")
        self.assertEqual(mod.stats.gvn, [0, 0, 0])
        self.assertEqual(mod.funcs[1].blocks[0].insts[4].op, "load.slot")
        addressed = (
            "func f0 callee() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  return %0\n}\n"
            "func f1 caller() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 5  ; int\n  store.slot s0, %0\n"
            "  %1 = slot.addr s0  ; ptr\n"
            "  %2 = load.slot s0  ; int\n"
            "  %3 = call.direct f0()  ; int\n"
            "  %4 = load.slot s0  ; int\n"
            "  %5 = bin.add %2, %4  ; int\n  return %5\n}\n")
        mod2, _ = self.run_opt(addressed, "gvn")
        self.assertEqual(mod2.stats.gvn, [0, 0, 0])
        dse = (
            "func f0 callee() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  return %0\n}\n"
            "func f1 caller() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  store.slot s0, %0\n"
            "  %1 = call.direct f0()  ; int\n"
            "  %2 = const.int 2  ; int\n  store.slot s0, %2\n"
            "  %3 = load.slot s0  ; int\n  return %3\n}\n")
        mod3, _ = self.run_opt(dse, "dse")
        self.assertEqual(mod3.stats.dse, [0, 0])
        insts = mod3.funcs[1].blocks[0].insts
        self.assertEqual(sum(1 for i in insts if i.op == "store.slot"), 2)
        self.assertEqual(sum(1 for i in insts if i.op == "call.direct"), 1)

    def test_call_effects_summary_built_once_per_module(self):
        text = (
            "func f0 callee() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  return %0\n}\n"
            "func f1 caller() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 5  ; int\n  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = call.direct f0()  ; int\n"
            "  %3 = load.slot s0  ; int\n"
            "  %4 = bin.add %1, %3  ; int\n  return %4\n}\n")
        ir = self.ir
        mod = self.parse(text)
        mgr = ir["AnalysisManager"]()
        mod.active_analyses.append(mgr)
        calls = [0]
        original = mgr.call_effects
        def counted(m):
            calls[0] += 1
            return original(m)
        mgr.call_effects = counted
        ir["ir_memory_module_ssa"](mod)
        self.assertEqual(calls[0], 1)
        mod2 = self.parse(text)
        mgr2 = ir["AnalysisManager"]()
        mod2.active_analyses.append(mgr2)
        calls[0] = 0
        original = mgr2.call_effects
        mgr2.call_effects = counted
        ir["opt_pass_gvn"](mod2)
        self.assertEqual(calls[0], 1)

    def test_gvn_reuses_fresh_field_get_same_and_cross_block(self):
        same = (
            "class c0 Point (2 fields, vtable:)\n\n"
            "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n  %1 = const.int 7  ; int\n"
            "  field.set %0+8 = %1\n"
            "  %2 = field.get %0+8  ; int\n"
            "  %3 = field.get %0+8  ; int\n"
            "  %4 = bin.add %2, %3  ; int\n  return %4\n}\n")
        mod, _ = self.run_field_opt(same, "gvn")
        self.assertEqual(mod.stats.gvn, [0, 1, 1])
        insts = mod.funcs[0].blocks[0].insts
        self.assertEqual(sum(1 for i in insts if i.op == "field.get"), 1)
        self.assertEqual(sum(1 for i in insts if i.op == "field.set"), 1)
        self.assertEqual(insts[4].op, "mov")
        self.assertEqual(insts[4].uses, [2])
        cross = (
            "class c0 Point (2 fields, vtable:)\n\n"
            "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n  %1 = const.int 7  ; int\n"
            "  field.set %0+8 = %1\n"
            "  %2 = field.get %0+8  ; int\n  jump bb1\n"
            "bb1 (next):\n  %3 = field.get %0+8  ; int\n"
            "  %4 = bin.add %2, %3  ; int\n  return %4\n}\n")
        mod2, _ = self.run_field_opt(cross, "gvn")
        self.assertEqual(mod2.stats.gvn, [0, 1, 1])
        self.assertEqual(mod2.funcs[0].blocks[1].insts[0].op, "mov")
        self.assertEqual(mod2.funcs[0].blocks[1].insts[0].uses, [2])

    def test_gvn_rejects_unsafe_fresh_field_reads(self):
        cases = [
            ("unknown_call",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Point\n  %1 = const.int 7  ; int\n"
             "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
             "  %3 = call.extern ext()  ; int\n"
             "  %4 = field.get %0+8  ; int\n"
             "  %5 = bin.add %2, %4  ; int\n  return %5\n}\n"),
            ("escape_slot",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots: s0=Point\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Point\n  %1 = const.int 7  ; int\n"
             "  field.set %0+8 = %1\n  store.slot s0, %0\n"
             "  %2 = field.get %0+8  ; int\n  %3 = field.get %0+8  ; int\n"
             "  %4 = bin.add %2, %3  ; int\n  return %4\n}\n"),
            ("mutation",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Point\n  %1 = const.int 7  ; int\n"
             "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
             "  %3 = const.int 8  ; int\n  field.set %0+8 = %3\n"
             "  %4 = field.get %0+8  ; int\n"
             "  %5 = bin.add %2, %4  ; int\n  return %5\n}\n"),
            ("different_field",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Point\n  %1 = const.int 7  ; int\n"
             "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
             "  %3 = field.get %0+16  ; int\n"
             "  %4 = bin.add %2, %3  ; int\n  return %4\n}\n"),
        ]
        for name, text in cases:
            with self.subTest(case=name):
                mod, _ = self.run_field_opt(text, "gvn")
                self.assertEqual(mod.stats.gvn, [0, 0, 0])
                self.assertEqual(sum(1 for i in mod.funcs[0].blocks[0].insts
                                     if i.op == "field.get"), 2)
                self.assertEqual(sum(1 for i in mod.funcs[0].blocks[0].insts
                                     if i.op == "call.extern"), 1 if name == "unknown_call" else 0)
        guarded = self.parse(
            "class c0 Point (2 fields, vtable:)\n\n"
            "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n  %1 = const.int 7  ; int\n"
            "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
            "  %3 = field.get %0+8  ; int\n"
            "  %4 = bin.add %2, %3  ; int\n  return %4\n}\n")
        guarded.class_field_tys = [["int", "int"]]
        for ins in guarded.funcs[0].blocks[0].insts:
            if ins.op == "field.get" and ins.dst == 3:
                ins.guarded_index = 1
        self.ir["verify_pass_ir"](guarded, "before gvn")
        self.ir["opt_run_module"](guarded, "gvn", False, False)
        self.ir["verify_pass_ir"](guarded, "after gvn")
        self.assertEqual(guarded.stats.gvn, [0, 0, 0])
        self.assertEqual(sum(1 for i in guarded.funcs[0].blocks[0].insts
                             if i.op == "field.get"), 2)
        wrong = (
            "class c0 Point (2 fields, vtable:)\n\n"
            "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n  %1 = const.int 7  ; int\n"
            "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
            "  %3 = field.get %0+8  ; int\n"
            "  %4 = bin.add %2, %3  ; int\n  return %4\n}\n")
        modw, _ = self.run_field_opt(wrong, "gvn", ["float", "int"])
        self.assertEqual(modw.stats.gvn, [0, 0, 0])

    def test_gvn_field_filter_limits_distance_and_pressure(self):
        long_lines = [
            "class c0 Point (2 fields, vtable:)", "",
            "func f0 sample() -> int {", "  slots:", "bb0 (entry):",
            "  %0 = obj.new c0  ; Point", "  %1 = const.int 7  ; int",
            "  field.set %0+8 = %1", "  %2 = field.get %0+8  ; int"]
        k = 0
        while k < 40:
            long_lines.append("  %" + str(10 + k) + " = const.int " + str(k + 1) + "  ; int")
            k += 1
        long_lines += ["  %3 = field.get %0+8  ; int",
                       "  %4 = bin.add %2, %3  ; int", "  return %4", "}", ""]
        long_mod, _ = self.run_field_opt("\n".join(long_lines), "gvn")
        self.assertEqual(long_mod.stats.gvn, [0, 0, 0])
        self.assertEqual(sum(1 for i in long_mod.funcs[0].blocks[0].insts
                             if i.op == "field.get"), 2)
        lines = [
            "class c0 Point (2 fields, vtable:)", "",
            "func f0 pressure() -> int {", "  slots: s0=int", "bb0 (entry):",
            "  %0 = obj.new c0  ; Point", "  %1 = const.int 7  ; int",
            "  field.set %0+8 = %1", "  %2 = field.get %0+8  ; int",
            "  %3 = const.int 5  ; int", "  store.slot s0, %3",
            "  %4 = load.slot s0  ; int"]
        base = 10
        k = 0
        while k < 70:
            lines.append("  %" + str(base + k) + " = const.int " + str(k + 1) + "  ; int")
            k += 1
        lines += ["  jump bb1", "bb1 (next):",
                  "  %100 = field.get %0+8  ; int",
                  "  %101 = load.slot s0  ; int",
                  "  %102 = bin.add %2, %100  ; int",
                  "  %103 = bin.add %102, %101  ; int"]
        prev = 103
        k = 0
        while k < 70:
            lines.append("  %" + str(110 + k) + " = bin.add %" + str(prev) +
                         ", %" + str(base + k) + "  ; int")
            prev = 110 + k
            k += 1
        lines += ["  return %" + str(prev), "}", ""]
        pressure, _ = self.run_field_opt("\n".join(lines), "gvn")
        self.assertEqual(pressure.stats.gvn[1], 1)
        self.assertEqual(sum(1 for i in pressure.funcs[0].blocks[1].insts
                             if i.op == "field.get"), 1)
        self.assertEqual(sum(1 for i in pressure.funcs[0].blocks[1].insts
                             if i.op == "load.slot"), 0)
        self.assertTrue(any(i.op == "mov" for i in pressure.funcs[0].blocks[1].insts))

    def test_gvn_field_rejects_cross_loop_reuse(self):
        text = (
            "class c0 Point (2 fields, vtable:)\n\n"
            "func f0 sample(s0:int) -> int {\n  slots: s0=int\n"
            "bb0 (entry):\n  %0 = obj.new c0  ; Point\n"
            "  %1 = const.int 7  ; int\n  field.set %0+8 = %1\n"
            "  %2 = field.get %0+8  ; int\n  jump bb1\n"
            "bb1 (loop):\n  %3 = field.get %0+8  ; int\n"
            "  %4 = const.int 0  ; int\n  %5 = load.slot s0  ; int\n"
            "  %6 = cmp.lt %4, %5  ; bool\n  branch %6, bb2, bb3\n"
            "bb2 (body):\n  %7 = field.get %0+8  ; int\n  jump bb1\n"
            "bb3 (exit):\n  %8 = bin.add %2, %3  ; int\n  return %8\n}\n")
        mod, _ = self.run_field_opt(text, "gvn")
        self.assertEqual(mod.stats.gvn, [0, 0, 0])
        self.assertEqual(sum(1 for f in mod.funcs for b in f.blocks for i in b.insts
                             if i.op == "field.get"), 3)


if __name__ == "__main__":
    unittest.main()
