"""Targeted abstract-interpretation/SCCP regressions on real IR text."""
from pathlib import Path
import sys
import unittest


class SccpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest
            cls.ir = selfhost_manifest.load_ir_reference(("opt_fold.py", "opt_sccp.py"))
        finally:
            sys.path.pop(0)

    def parse(self, body):
        text = "func f0 sample() -> int {\n  slots:\n" + body + "\n}\n"
        return self.ir["ir_parse_text"](text)

    def analyze(self, body):
        mod = self.parse(body)
        self.ir["verify_pass_ir"](mod, "before sccp")
        return mod, self.ir["sccp_analyze"](mod.funcs[0])

    def test_constant_branch_fold_and_unreachable_mark(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 2  ; int\n"
            "  %1 = const.int 3  ; int\n"
            "  %2 = cmp.lt %0, %1  ; bool\n"
            "  branch %2, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %3 = const.int 10  ; int\n"
            "  return %3\n"
            "bb2 (no):\n"
            "  %4 = const.int 20  ; int\n"
            "  return %4")
        self.assertEqual(res.bailed, 0)
        self.assertEqual(res.kind[2], self.ir["SCCP_BOOL"])
        self.assertEqual(res.ints[2], 1)
        self.assertEqual(res.reachable, [1, 1, 0])
        self.assertEqual(res.unreachable, [2])
        self.assertEqual(res.folds, [[0, 3, 1]])
        self.assertEqual(res.kind[4], self.ir["SCCP_BOTTOM"])
        self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [1, 1, 1])
        self.assertEqual(mod.funcs[0].blocks[0].insts[3].op, "jump")
        self.assertEqual(mod.funcs[0].blocks[0].insts[3].operands.target, 1)
        self.assertEqual(len(mod.funcs[0].blocks), 3)
        self.ir["verify_pass_ir"](mod, "after sccp")
        self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [0, 1, 0])

    def test_bool_not_and_same_domain_mov(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 0  ; bool\n"
            "  %1 = un.not %0  ; bool\n"
            "  %2 = mov %1  ; bool\n"
            "  branch %2, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %3 = const.int 10  ; int\n"
            "  return %3\n"
            "bb2 (no):\n"
            "  %4 = const.int 20  ; int\n"
            "  return %4")
        self.assertEqual(res.kind[0], self.ir["SCCP_BOOL"])
        self.assertEqual(res.kind[1], self.ir["SCCP_BOOL"])
        self.assertEqual(res.ints[1], 1)
        self.assertEqual(res.kind[2], self.ir["SCCP_BOOL"])
        self.assertEqual(res.reachable, [1, 1, 0])
        self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [1, 1, 1])

    def test_false_bool_branch_folds_to_else_target(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 0  ; bool\n"
            "  branch %0, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %1 = const.int 10  ; int\n"
            "  return %1\n"
            "bb2 (no):\n"
            "  %2 = const.int 20  ; int\n"
            "  return %2")
        self.assertEqual(res.reachable, [1, 0, 1])
        self.assertEqual(res.unreachable, [1])
        self.assertEqual(res.folds, [[0, 1, 2]])
        self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [1, 1, 1])
        self.assertEqual(mod.funcs[0].blocks[0].insts[1].op, "jump")
        self.assertEqual(mod.funcs[0].blocks[0].insts[1].operands.target, 2)
        self.ir["verify_pass_ir"](mod, "after sccp")

    def test_lattice_distinguishes_domains_and_joins(self):
        res = self.ir["SCCPResult"](1, 1)
        join = self.ir["sccp_join"]
        bottom = self.ir["SCCP_BOTTOM"]
        bool_k = self.ir["SCCP_BOOL"]
        int_k = self.ir["SCCP_INT"]
        float_k = self.ir["SCCP_FLOAT"]
        none_k = self.ir["SCCP_NONE"]
        over = self.ir["SCCP_OVER"]
        self.assertEqual(res.kind[0], bottom)
        self.assertEqual(join(res, 0, bool_k, 1, 0.0), 1)
        self.assertEqual((res.kind[0], res.ints[0]), (bool_k, 1))
        self.assertEqual(join(res, 0, bool_k, 1, 0.0), 0)
        self.assertEqual(join(res, 0, bool_k, 0, 0.0), 1)
        self.assertEqual(res.kind[0], over)
        res2 = self.ir["SCCPResult"](1, 1)
        join(res2, 0, bool_k, 1, 0.0)
        join(res2, 0, int_k, 1, 0.0)
        self.assertEqual(res2.kind[0], over)
        res3 = self.ir["SCCPResult"](1, 1)
        join(res3, 0, float_k, 0, 1.0)
        self.assertEqual(res3.kind[0], float_k)
        self.assertEqual(join(res3, 0, float_k, 0, 1.0), 0)
        join(res3, 0, float_k, 0, 0.0)
        self.assertEqual(res3.kind[0], over)
        res4 = self.ir["SCCPResult"](1, 1)
        join(res4, 0, none_k, 0, 0.0)
        self.assertEqual(res4.kind[0], none_k)
        join(res4, 0, none_k, 0, 0.0)
        self.assertEqual(res4.kind[0], none_k)
        join(res4, 0, bool_k, 0, 0.0)
        self.assertEqual(res4.kind[0], over)

    def test_non_boolean_branch_conditions_are_not_folded(self):
        for line, kind_name in (
                ("%0 = const.int 0  ; int", "SCCP_INT"),
                ("%0 = const.float 0.0  ; float", "SCCP_FLOAT"),
                ("%0 = const.none  ; None", "SCCP_NONE")):
            with self.subTest(line=line):
                mod, res = self.analyze(
                    "bb0 (entry):\n"
                    "  " + line + "\n"
                    "  branch %0, bb1, bb2\n"
                    "bb1 (yes):\n"
                    "  %1 = const.int 10  ; int\n"
                    "  return %1\n"
                    "bb2 (no):\n"
                    "  %2 = const.int 20  ; int\n"
                    "  return %2")
                self.assertEqual(res.kind[0], self.ir[kind_name])
                self.assertEqual(res.reachable, [1, 1, 1])
                self.assertEqual(res.folds, [])
                self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [0, 0, 0])
                self.assertEqual(mod.funcs[0].blocks[0].insts[1].op, "branch")

    def test_cross_domain_mov_and_dynamic_unknown_become_overdefined(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; bool\n"
            "  %1 = mov %0  ; int\n"
            "  branch %1, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %2 = const.int 10  ; int\n"
            "  return %2\n"
            "bb2 (no):\n"
            "  %3 = const.int 20  ; int\n"
            "  return %3")
        self.assertEqual(res.kind[0], self.ir["SCCP_BOOL"])
        self.assertEqual(res.kind[1], self.ir["SCCP_OVER"])
        self.assertEqual(res.reachable, [1, 1, 1])
        self.assertEqual(res.folds, [])
        mod2, res2 = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; unknown\n"
            "  branch %0, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %1 = const.int 10  ; int\n"
            "  return %1\n"
            "bb2 (no):\n"
            "  %2 = const.int 20  ; int\n"
            "  return %2")
        self.assertEqual(res2.kind[0], self.ir["SCCP_OVER"])
        self.assertEqual(res2.reachable, [1, 1, 1])
        self.assertEqual(self.ir["sccp_function"](mod2.funcs[0]), [0, 0, 0])

    def test_slot_load_is_unknown(self):
        mod = self.ir["ir_parse_text"](
            "func f0 sample(s0:bool) -> int {\n"
            "  slots: s0=bool\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; bool\n"
            "  branch %0, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %1 = const.int 10  ; int\n"
            "  return %1\n"
            "bb2 (no):\n"
            "  %2 = const.int 20  ; int\n"
            "  return %2\n"
            "}\n")
        self.ir["verify_pass_ir"](mod, "before sccp")
        res = self.ir["sccp_analyze"](mod.funcs[0])
        self.assertEqual(res.kind[0], self.ir["SCCP_OVER"])
        self.assertEqual(res.reachable, [1, 1, 1])
        self.assertEqual(res.folds, [])

    def test_loop_backedge_and_multiple_definitions_degrade_to_overdefined(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; bool\n"
            "  jump bb1\n"
            "bb1 (head):\n"
            "  branch %0, bb2, bb3\n"
            "bb2 (body):\n"
            "  %0 = const.int 0  ; bool\n"
            "  jump bb1\n"
            "bb3 (exit):\n"
            "  %1 = const.int 7  ; int\n"
            "  return %1")
        self.assertEqual(res.kind[0], self.ir["SCCP_OVER"])
        self.assertEqual(res.reachable, [1, 1, 1, 1])
        self.assertEqual(res.folds, [])
        self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [0, 0, 0])

    def test_exception_control_flow_bails_out(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  eh.begin\n"
            "  %0 = const.int 1  ; bool\n"
            "  branch %0, bb1, bb2\n"
            "bb1 (yes):\n"
            "  eh.end\n"
            "  %1 = const.int 10  ; int\n"
            "  return %1\n"
            "bb2 (land):\n"
            "  eh.landing.pad\n"
            "  %2 = const.int 20  ; int\n"
            "  return %2")
        self.assertEqual(res.bailed, 1)
        self.assertEqual(res.reachable, [1, 1, 1])
        self.assertEqual(res.folds, [])
        self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [0, 0, 0])
        self.assertEqual(mod.funcs[0].blocks[0].insts[2].op, "branch")

    def test_setjmp_bails_out(self):
        mod = self.ir["ir_parse_text"](
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = setjmp %0  ; int\n"
            "  %2 = const.int 1  ; bool\n"
            "  branch %2, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %3 = const.int 10  ; int\n"
            "  return %3\n"
            "bb2 (no):\n"
            "  %4 = const.int 20  ; int\n"
            "  return %4\n"
            "}\n")
        res = self.ir["sccp_analyze"](mod.funcs[0])
        self.assertEqual(res.bailed, 1)
        self.assertEqual(res.folds, [])
        self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [0, 0, 0])

    def test_side_effect_call_block_is_not_deleted(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; bool\n"
            "  branch %0, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %1 = const.int 10  ; int\n"
            "  return %1\n"
            "bb2 (no):\n"
            "  _ = call.rt pa_lang_gaps_enable()\n"
            "  %2 = const.int 20  ; int\n"
            "  return %2")
        self.assertEqual(res.reachable, [1, 1, 0])
        self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [1, 1, 1])
        self.assertEqual(len(mod.funcs[0].blocks), 3)
        self.assertEqual(mod.funcs[0].blocks[2].insts[0].op, "call.rt")
        self.ir["verify_pass_ir"](mod, "after sccp")

    def test_int64_max_plus_one_wraps_to_min(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 9223372036854775807  ; int\n"
            "  %1 = const.int 1  ; int\n"
            "  %2 = bin.add %0, %1  ; int\n"
            "  %3 = const.int 0  ; int\n"
            "  %4 = cmp.lt %2, %3  ; bool\n"
            "  branch %4, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %5 = const.int 10  ; int\n"
            "  return %5\n"
            "bb2 (no):\n"
            "  %6 = const.int 20  ; int\n"
            "  return %6")
        self.assertEqual(res.ints[2], -9223372036854775808)
        self.assertEqual(res.kind[4], self.ir["SCCP_BOOL"])
        self.assertEqual(res.ints[4], 1)
        self.assertEqual(res.folds, [[0, 5, 1]])
        self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [1, 1, 1])
        self.ir["verify_pass_ir"](mod, "after sccp")

    def test_int64_min_negation_wraps_to_min(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int -9223372036854775808  ; int\n"
            "  %1 = un.neg %0  ; int\n"
            "  %2 = const.int 0  ; int\n"
            "  %3 = cmp.lt %1, %2  ; bool\n"
            "  branch %3, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %4 = const.int 10  ; int\n"
            "  return %4\n"
            "bb2 (no):\n"
            "  %5 = const.int 20  ; int\n"
            "  return %5")
        self.assertEqual(res.ints[1], -9223372036854775808)
        self.assertEqual(res.ints[3], 1)
        self.assertEqual(res.folds, [[0, 4, 1]])
        self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [1, 1, 1])

    def test_u64_high_bit_uses_unsigned_compare(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 9223372036854775807  ; u64\n"
            "  %1 = const.int 1  ; u64\n"
            "  %2 = bin.add %0, %1  ; u64\n"
            "  %3 = const.int 0  ; u64\n"
            "  %4 = cmp.lt %2, %3  ; bool\n"
            "  branch %4, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %5 = const.int 10  ; int\n"
            "  return %5\n"
            "bb2 (no):\n"
            "  %6 = const.int 20  ; int\n"
            "  return %6")
        self.assertEqual(res.ints[2], -9223372036854775808)
        self.assertEqual(res.ints[4], 0)
        self.assertEqual(res.reachable, [1, 0, 1])
        self.assertEqual(res.folds, [[0, 5, 2]])
        mod2, res2 = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int -1  ; u64\n"
            "  %1 = const.int 0  ; u64\n"
            "  %2 = cmp.gt %0, %1  ; bool\n"
            "  branch %2, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %3 = const.int 10  ; int\n"
            "  return %3\n"
            "bb2 (no):\n"
            "  %4 = const.int 20  ; int\n"
            "  return %4")
        self.assertEqual(res2.ints[0], -1)
        self.assertEqual(res2.ints[2], 1)
        self.assertEqual(res2.folds, [[0, 3, 1]])

    def test_mixed_width_wrapping_and_conversion(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 127  ; i8\n"
            "  %1 = const.int 1  ; i8\n"
            "  %2 = bin.add %0, %1  ; i8\n"
            "  %3 = const.int 0  ; i8\n"
            "  %4 = cmp.lt %2, %3  ; bool\n"
            "  branch %4, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %5 = const.int 10  ; int\n"
            "  return %5\n"
            "bb2 (no):\n"
            "  %6 = const.int 20  ; int\n"
            "  return %6")
        self.assertEqual(res.ints[2], -128)
        self.assertEqual(res.ints[4], 1)
        self.assertEqual(res.folds, [[0, 5, 1]])
        mod2, res2 = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 255  ; u8\n"
            "  %1 = const.int 1  ; u8\n"
            "  %2 = bin.add %0, %1  ; u8\n"
            "  %3 = const.int 0  ; u8\n"
            "  %4 = cmp.eq %2, %3  ; bool\n"
            "  branch %4, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %5 = const.int 10  ; int\n"
            "  return %5\n"
            "bb2 (no):\n"
            "  %6 = const.int 20  ; int\n"
            "  return %6")
        self.assertEqual(res2.ints[2], 0)
        self.assertEqual(res2.folds, [[0, 5, 1]])
        mod3, res3 = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int 300  ; int\n"
            "  %1 = convert %0  ; u8\n"
            "  %2 = const.int 44  ; u8\n"
            "  %3 = cmp.eq %1, %2  ; bool\n"
            "  branch %3, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %4 = const.int 10  ; int\n"
            "  return %4\n"
            "bb2 (no):\n"
            "  %5 = const.int 20  ; int\n"
            "  return %5")
        self.assertEqual(res3.ints[1], 44)
        self.assertEqual(res3.folds, [[0, 4, 1]])
        mod4, res4 = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int -1  ; u64\n"
            "  %1 = convert %0  ; u32\n"
            "  %2 = const.int 4294967295  ; u32\n"
            "  %3 = cmp.eq %1, %2  ; bool\n"
            "  branch %3, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %4 = const.int 10  ; int\n"
            "  return %4\n"
            "bb2 (no):\n"
            "  %5 = const.int 20  ; int\n"
            "  return %5")
        self.assertEqual(res4.ints[1], 4294967295)
        self.assertEqual(res4.folds, [[0, 4, 1]])

    def test_u64_to_float_is_refused_but_signed_int_is_folded(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int -1  ; u64\n"
            "  %1 = convert %0  ; float\n"
            "  %2 = const.float 0.0  ; float\n"
            "  %3 = cmp.lt %1, %2  ; bool\n"
            "  branch %3, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %4 = const.int 10  ; int\n"
            "  return %4\n"
            "bb2 (no):\n"
            "  %5 = const.int 20  ; int\n"
            "  return %5")
        self.assertEqual(res.kind[1], self.ir["SCCP_OVER"])
        self.assertEqual(res.kind[3], self.ir["SCCP_OVER"])
        self.assertEqual(res.reachable, [1, 1, 1])
        self.assertEqual(res.folds, [])
        self.assertEqual(self.ir["sccp_function"](mod.funcs[0]), [0, 0, 0])
        mod2, res2 = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int -1  ; int\n"
            "  %1 = convert %0  ; float\n"
            "  %2 = const.float 0.0  ; float\n"
            "  %3 = cmp.lt %1, %2  ; bool\n"
            "  branch %3, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %4 = const.int 10  ; int\n"
            "  return %4\n"
            "bb2 (no):\n"
            "  %5 = const.int 20  ; int\n"
            "  return %5")
        self.assertEqual(res2.kind[1], self.ir["SCCP_FLOAT"])
        self.assertEqual(res2.floats[1], -1.0)
        self.assertEqual(res2.folds, [[0, 4, 1]])
        mod3, res3 = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.int -9223372036854775808  ; int\n"
            "  %1 = convert %0  ; float\n"
            "  %2 = const.float -9223372036854775808.0  ; float\n"
            "  %3 = cmp.eq %1, %2  ; bool\n"
            "  branch %3, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %4 = const.int 10  ; int\n"
            "  return %4\n"
            "bb2 (no):\n"
            "  %5 = const.int 20  ; int\n"
            "  return %5")
        self.assertEqual(res3.floats[1], -9223372036854775808.0)
        self.assertEqual(res3.folds, [[0, 4, 1]])

    def test_nan_and_negative_zero(self):
        mod, res = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.float nan  ; float\n"
            "  %1 = const.float nan  ; float\n"
            "  %2 = cmp.eq %0, %1  ; bool\n"
            "  branch %2, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %3 = const.int 10  ; int\n"
            "  return %3\n"
            "bb2 (no):\n"
            "  %4 = const.int 20  ; int\n"
            "  return %4")
        self.assertEqual(res.ints[2], 0)
        self.assertEqual(res.reachable, [1, 0, 1])
        self.assertEqual(res.folds, [[0, 3, 2]])
        mod2, res2 = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.float nan  ; float\n"
            "  %1 = un.not %0  ; bool\n"
            "  branch %1, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %2 = const.int 10  ; int\n"
            "  return %2\n"
            "bb2 (no):\n"
            "  %3 = const.int 20  ; int\n"
            "  return %3")
        self.assertEqual(res2.ints[1], 0)
        self.assertEqual(res2.folds, [[0, 2, 2]])
        mod3, res3 = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.float 0.0  ; float\n"
            "  %1 = un.neg %0  ; float\n"
            "  %2 = const.float 0.0  ; float\n"
            "  %3 = cmp.eq %1, %2  ; bool\n"
            "  branch %3, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %4 = const.int 10  ; int\n"
            "  return %4\n"
            "bb2 (no):\n"
            "  %5 = const.int 20  ; int\n"
            "  return %5")
        self.assertEqual(res3.kind[1], self.ir["SCCP_FLOAT"])
        self.assertEqual(self.ir["opt_float_text"](res3.floats[1]), "-0")
        self.assertEqual(res3.ints[3], 1)
        self.assertEqual(res3.folds, [[0, 4, 1]])
        mod4, res4 = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.float nan  ; float\n"
            "  %1 = convert %0  ; bool\n"
            "  branch %1, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %2 = const.int 10  ; int\n"
            "  return %2\n"
            "bb2 (no):\n"
            "  %3 = const.int 20  ; int\n"
            "  return %3")
        self.assertEqual(res4.ints[1], 1)
        self.assertEqual(res4.folds, [[0, 2, 1]])
        mod5, res5 = self.analyze(
            "bb0 (entry):\n"
            "  %0 = const.float nan  ; float\n"
            "  %1 = convert %0  ; int\n"
            "  %2 = const.int 0  ; int\n"
            "  %3 = cmp.eq %1, %2  ; bool\n"
            "  branch %3, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %4 = const.int 10  ; int\n"
            "  return %4\n"
            "bb2 (no):\n"
            "  %5 = const.int 20  ; int\n"
            "  return %5")
        self.assertEqual(res5.kind[1], self.ir["SCCP_OVER"])
        self.assertEqual(res5.folds, [])
        join = self.ir["sccp_join"]
        float_k = self.ir["SCCP_FLOAT"]
        over = self.ir["SCCP_OVER"]
        r1 = self.ir["SCCPResult"](1, 1)
        join(r1, 0, float_k, 0, float("nan"))
        join(r1, 0, float_k, 0, float("nan"))
        self.assertEqual(r1.kind[0], float_k)
        r2 = self.ir["SCCPResult"](1, 1)
        join(r2, 0, float_k, 0, 0.0)
        join(r2, 0, float_k, 0, -0.0)
        self.assertEqual(r2.kind[0], over)

    def test_module_pass_invalidates_active_analyses(self):
        mod = self.parse(
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; bool\n"
            "  branch %0, bb1, bb2\n"
            "bb1 (yes):\n"
            "  %1 = const.int 10  ; int\n"
            "  return %1\n"
            "bb2 (no):\n"
            "  %2 = const.int 20  ; int\n"
            "  return %2")
        mgr = self.ir["AnalysisManager"]()
        mod.active_analyses.append(mgr)
        fa = mgr.function(mod.funcs[0])
        fa.use_def()
        fa.flow([])
        self.assertEqual(len(mgr.functions), 1)
        stats = self.ir["opt_pass_sccp"](mod)
        self.assertEqual(stats, [1, 1, 1])
        self.assertEqual(len(mgr.functions), 0)
        self.assertEqual(len(mgr.calls), 0)
        self.assertEqual(len(mgr.references), 0)
        self.assertEqual(len(mgr.shapes), 0)
        self.assertEqual(len(mod.active_analyses), 1)
        self.assertEqual(mod.funcs[0].blocks[0].insts[1].op, "jump")
        self.ir["verify_pass_ir"](mod, "after sccp")


if __name__ == "__main__":
    unittest.main()
