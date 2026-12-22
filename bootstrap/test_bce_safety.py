"""Verified IR regressions for while-loop bounds elimination."""
from pathlib import Path
import sys
import unittest


class BoundsSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest
            cls.ir = selfhost_manifest.load_ir_reference(("opt_bce.py",))
        finally:
            sys.path.pop(0)

    def check_loop(self, safe, *, before="", loaded="", after="", side="", body="",
                   helper="", compare="%3, %2", base="%5", index="%6", otherwise="bb5"):
        text = f"""func f0 sample(s0:list[int], s1:list[int], s2:int) -> int {{
  slots: s0=list[int] s1=list[int] s2=int
bb0 (entry):
  %0 = const.int 0  ; int
  %11 = load.slot s1  ; list[int]
  {before}
  %1 = load.slot s0  ; list[int]
  {loaded}
  %2 = len %1  ; int
  {after}
  store.slot s2, %0
  branch %2, bb1, bb2
bb1 (side):
  {side}
  jump bb2
bb2 (head):
  %3 = load.slot s2  ; int
  %4 = cmp.lt {compare}  ; bool
  branch %4, bb3, {otherwise}
bb3 (body):
  {body}
  %5 = load.slot s0  ; list[int]
  %6 = load.slot s2  ; int
  %7 = index.get {base}[{index}]  ; int
  jump bb4
bb4 (latch):
  %8 = const.int 1  ; int
  %9 = bin.add %6, %8  ; int
  store.slot s2, %9
  jump bb2
bb5 (exit):
  return %3
}}
"""
        if helper:
            text += f"""func f1 wrapper(s0:list[int]) -> int {{
  slots: s0=list[int]
bb0 (entry):
  %0 = load.slot s0  ; list[int]
  %1 = const.int 0  ; int
  {helper}
  return %1
}}
"""
        mod = self.ir["ir_parse_text"](text.replace("  \n", ""))
        self.ir["verify_pass_ir"](mod, "before bce")
        stats = self.ir["opt_pass_bce"](mod)
        self.assertEqual(stats, [1, 1, 0, 1] if safe else [0, 0, 0, 0])
        self.assertEqual(mod.funcs[0].blocks[3].insts[-2].op,
                         "index.get.unchecked" if safe else "index.get")
        self.ir["verify_pass_ir"](mod, "after bce")
        self.assertEqual(self.ir["opt_pass_bce"](mod), [0, 0, 0, 0])

    def test_safe_loop(self):
        self.check_loop(True)
        self.check_loop(True, before="store.slot s0, %11", base="%1")
        self.check_loop(True, side="_ = call.direct f1(%1)", helper="%2 = len %0  ; int")

    def test_indirect_effect(self):
        for helper in ("_ = call %1()", "_ = call.rt pa_list_set_len(%0, %1)",
                       "_ = call.rt pa_rc_cleanup(%1)"):
            with self.subTest(helper=helper):
                self.check_loop(False, body="_ = call.direct f1(%1)", helper=helper)

    def test_preheader_effects(self):
        for instruction in ("store.slot s0, %11", "_ = call.rt pa_list_set_len(%1, %0)"):
            for where in ("loaded", "after", "side", "body"):
                with self.subTest(where=where, instruction=instruction):
                    self.check_loop(False, **{where: instruction})
        self.check_loop(False, side="_ = call.direct f1(%1)", helper="_ = call %1()")

    def test_unknown_runtime_summary(self):
        # The verifier may reject undeclared runtime names; the analysis
        # must still fail closed on incomplete metadata.
        mod = self.ir["ir_parse_text"](
            "func f0 unknown() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = call.rt pa_undeclared()  ; int\n  return %0\n}\n")
        graph = self.ir["ir_direct_calls"](mod)
        self.assertTrue(graph.effects[0] & self.ir["IR_EFFECT_UNKNOWN_CALL"])
        self.assertEqual(self.ir["bce_shape_inert"](mod), [0])

    def test_index_must_be_guarded_by_this_iteration(self):
        self.check_loop(True, index="%3")
        self.check_loop(False, before="%12 = load.slot s2  ; int", index="%12")
        self.check_loop(False, otherwise="bb3")

    def test_reversed_bound(self):
        self.check_loop(False, compare="%2, %3")


if __name__ == "__main__":
    unittest.main()
