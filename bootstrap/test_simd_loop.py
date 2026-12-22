"""P30 contiguous list[int] reduction vectorization reference safety tests."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch


class SimdLoopReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = Path(__file__).resolve().parents[1] / "tools"
        with patch.object(sys, "path", [str(tools), *sys.path]):
            import pc_irfast_check
            cls.ns = pc_irfast_check.load_ns()

    def make_func(self, *, hoisted=False, xor=False, stride=1, list_ty="list[int]",
                  liveout=False, mutate=False):
        ns = self.ns
        plan = ns["OutputPlan"]()
        ns["bind_output_plan_target"](plan, "x86_64-sysv")
        plan.opt2 = 1
        plan.linear_ra = 1
        plan.slot_alias = 1
        parse = ns["parse_inst"]
        entry = [
            ("%0 = const.int 0", "int"), ("store.slot s2, %0", ""),
            ("%1 = const.int 0", "int"), ("store.slot s3, %1", ""),
            ("%2 = load.slot s1", "int"),
            ("%3 = const.int " + str(stride), "int"),
        ]
        if hoisted:
            entry.append(("%4 = load.slot s0", list_ty))
        entry.append(("jump bb1", ""))
        if hoisted:
            body = [
                ("%5 = load.slot s2", "int"),
                ("%6 = load.slot s3", "int"),
                ("%7 = index.get %4[%6]", "int"),
                ("%8 = bin." + ("xor" if xor else "add") + " %5, %7", "int"),
                ("store.slot s2, %8", ""),
                ("%9 = load.slot s3", "int"),
                ("%10 = bin.add %9, %3", "int"),
                ("store.slot s3, %10", ""),
            ]
            if mutate:
                body.append(("store.slot s0, %4", ""))
        else:
            body = [
                ("%4 = load.slot s2", "int"),
                ("%5 = load.slot s0", list_ty),
                ("%6 = load.slot s3", "int"),
                ("%7 = index.get %5[%6]", "int"),
                ("%8 = bin." + ("xor" if xor else "add") + " %4, %7", "int"),
                ("store.slot s2, %8", ""),
                ("%9 = load.slot s3", "int"),
                ("%10 = bin.add %9, %3", "int"),
                ("store.slot s3, %10", ""),
            ]
            if mutate:
                body.append(("store.slot s0, %5", ""))
        body.append(("jump bb1", ""))
        cond = [
            ("%11 = load.slot s3", "int"),
            ("%12 = cmp.lt %11, %2", "bool"),
            ("branch %12, bb2, bb3", ""),
        ]
        exit_code = [("%13 = load.slot s2", "int"),
                     ("return %7" if liveout else "return %13", "")]
        def mk(rows):
            return [parse(text, typ, 0) for text, typ in rows]
        blocks = [
            ns["Block"](0, "entry", mk(entry)),
            ns["Block"](1, "cond", mk(cond)),
            ns["Block"](2, "body", mk(body)),
            ns["Block"](3, "exit", mk(exit_code)),
        ]
        f = ns["Func"](0, "hot", "int",
                       [ns["Param"](0, list_ty), ns["Param"](1, "int")],
                       [list_ty, "int", "int", "int"], blocks, plan)
        m = ns["Module"]([], [], [], [f], plan)
        ns["analyze_func"](m, f)
        return m, f

    def emit_text(self, f, m):
        ns = self.ns
        st = ns["new_state_for_plan"](f.nv, m.plan)
        ns["emit_func"](st, m, f)
        return "\n".join(st.out)

    def label_next(self, text, prefix):
        lines = text.splitlines()
        i = 0
        while i < len(lines):
            if lines[i].strip().startswith(prefix):
                j = i + 1
                while j < len(lines) and lines[j].strip() == "":
                    j += 1
                return lines[j].strip() if j < len(lines) else ""
            i += 1
        return ""

    def test_positive_body_and_hoisted_shapes_sum_and_xor(self):
        for hoisted in (False, True):
            for xor in (False, True):
                with self.subTest(hoisted=hoisted, xor=xor):
                    m, f = self.make_func(hoisted=hoisted, xor=xor)
                    plan = self.ns["vec_g_shape"](f, f.blocks[2], 2)
                    self.assertTrue(plan)
                    text = self.emit_text(f, m)
                    self.assertIn("# VECT generic loop", text)
                    self.assertIn("pa_cpu_avx2", text)
                    self.assertIn("pa_cpu_avx512", text)
                    self.assertIn("movupd", text)
                    self.assertIn("jo .Lvecttail", text)
                    self.assertIn("jne .Lvecttail", text)
                    self.assertIn("jle .Lvecttail", text)
                    if xor:
                        self.assertIn("\tpxor ", text)
                        self.assertIn("\tvpxor ", text)
                        self.assertNotIn("\tpaddq ", text)
                        self.assertNotIn("\tvpaddq ", text)
                    else:
                        self.assertIn("\tpaddq ", text)
                        self.assertIn("\tvpaddq ", text)
                        self.assertNotIn("\tpxor ", text)

    def test_negative_shapes_stay_scalar(self):
        cases = [
            {"stride": 2},
            {"list_ty": "list[unknown]"},
            {"mutate": True},
            {"liveout": True},
            {"hoisted": True, "mutate": True},
            {"hoisted": True, "liveout": True},
        ]
        for kw in cases:
            with self.subTest(kw=kw):
                m, f = self.make_func(**kw)
                self.assertEqual(self.ns["vec_g_shape"](f, f.blocks[2], 2), [])
                text = self.emit_text(f, m)
                self.assertNotIn("# VECT", text)

    def test_scratch_home_and_non_sysv_guards(self):
        ns = self.ns
        m, f = self.make_func()
        st = ns["new_state_for_plan"](f.nv, m.plan)
        f.machine.slots[2].text = "%rax"
        self.assertFalse(ns["o2_vec_try_g"](st, m, f, f.blocks[2], 2))
        self.assertEqual(st.out, [])
        m, f = self.make_func()
        m.plan.opt2 = 0
        st = ns["new_state_for_plan"](f.nv, m.plan)
        self.assertEqual(ns["o2_vec_try"](st, m, f, f.blocks[2], 2), 0)
        m, f = self.make_func()
        ns["bind_output_plan_target"](m.plan, "x86_64-win64")
        st = ns["new_state_for_plan"](f.nv, m.plan)
        self.assertEqual(ns["o2_vec_try"](st, m, f, f.blocks[2], 2), 0)
        m, f = self.make_func()
        f.fp_reserved = 1
        st = ns["new_state_for_plan"](f.nv, m.plan)
        self.assertFalse(ns["o2_vec_try_g"](st, m, f, f.blocks[2], 2))
        m, f = self.make_func()
        f.pin_entry[0] = "%rdi"
        st = ns["new_state_for_plan"](f.nv, m.plan)
        self.assertFalse(ns["o2_vec_try_g"](st, m, f, f.blocks[2], 2))
        m, f = self.make_func()
        m.plan.linear_ra = 0
        st = ns["new_state_for_plan"](f.nv, m.plan)
        self.assertFalse(ns["o2_vec_try_g"](st, m, f, f.blocks[2], 2))
        m, f = self.make_func()
        f.o2_vreg_reg = ["%rdx"] * f.nv
        st = ns["new_state_for_plan"](f.nv, m.plan)
        self.assertFalse(ns["o2_vec_try_g"](st, m, f, f.blocks[2], 2))
        m, f = self.make_func()
        m.plan.target = "aarch64-linux"
        st = ns["new_state_for_plan"](f.nv, m.plan)
        self.assertFalse(ns["o2_vec_try_g"](st, m, f, f.blocks[2], 2))

    def test_body_load_uses_slot_home_not_unexecuted_vreg(self):
        ns = self.ns
        m, f = self.make_func(hoisted=False)
        plan = ns["vec_g_shape"](f, f.blocks[2], 2)
        self.assertTrue(plan)
        list_vreg = plan[6]
        slot_home = ns["slot_mop"](f, 0)
        f.machine.vregs[list_vreg].text = "%r15"
        self.assertNotEqual(slot_home, "%r15")
        st = ns["new_state_for_plan"](f.nv, m.plan)
        self.assertTrue(ns["o2_vec_try_g"](st, m, f, f.blocks[2], 2))
        text = "\n".join(st.out)
        self.assertIn("movq " + slot_home + ", %rdx", text)
        self.assertNotIn("movq %r15, %rdx", text)

    def test_hoisted_list_uses_outer_vreg_home(self):
        ns = self.ns
        m, f = self.make_func(hoisted=True)
        plan = ns["vec_g_shape"](f, f.blocks[2], 2)
        self.assertTrue(plan)
        list_vreg = plan[6]
        self.assertGreaterEqual(list_vreg, 0)
        f.machine.vregs[list_vreg].text = "%r15"
        st = ns["new_state_for_plan"](f.nv, m.plan)
        self.assertTrue(ns["o2_vec_try_g"](st, m, f, f.blocks[2], 2))
        text = "\n".join(st.out)
        self.assertIn("movq %r15, %rdx", text)

    def test_scratch_list_source_and_slot_home_rejected(self):
        ns = self.ns
        m, f = self.make_func(hoisted=True)
        plan = ns["vec_g_shape"](f, f.blocks[2], 2)
        self.assertTrue(plan)
        f.machine.vregs[plan[6]].text = "%rax"
        st = ns["new_state_for_plan"](f.nv, m.plan)
        self.assertFalse(ns["o2_vec_try_g"](st, m, f, f.blocks[2], 2))
        self.assertEqual(st.out, [])
        m, f = self.make_func(hoisted=False)
        f.machine.slots[0].text = "%rdi"
        st = ns["new_state_for_plan"](f.nv, m.plan)
        self.assertFalse(ns["o2_vec_try_g"](st, m, f, f.blocks[2], 2))
        self.assertEqual(st.out, [])

    def test_overflow_and_dispatch_guards_are_emitted(self):
        m, f = self.make_func()
        text = self.emit_text(f, m)
        self.assertGreaterEqual(text.count("jo .Lvecttail"), 4)
        self.assertIn("jo .Lvectexit512", text)
        self.assertIn("jo .Lvectexit256", text)
        self.assertIn("jo .Lvectexit_", text)
        self.assertGreaterEqual(text.count("pa_cpu_avx2"), 2)
        self.assertGreaterEqual(text.count("pa_cpu_avx512"), 1)
        self.assertNotIn("vpxorq %ymm", text)
        self.assertIn("testq %r13, %r13", text)
        self.assertIn("js .Lvecttail", text)
        self.assertTrue(self.label_next(text, ".Lvectexit512_").startswith("vextracti64x4"))
        self.assertTrue(self.label_next(text, ".Lvectexit256_").startswith("vextracti128"))
        self.assertTrue(self.label_next(text, ".Lvectexit_").startswith("movhlps"))


if __name__ == "__main__":
    unittest.main()
