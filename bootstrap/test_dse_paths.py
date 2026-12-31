"""P26 cross-block conservative DSE must-overwrite proofs."""
from pathlib import Path
import os
import sys
import unittest


class DsePathsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest
            cls.ir = selfhost_manifest.load_ir_reference((
                "opt_fold.py", "opt_sccp.py", "opt_gvn.py",
                "opt_dse.py", "opt_registry.py", "opt_pipe.py"))
        finally:
            sys.path.pop(0)
        cls.ir["os"] = os
        cls.ir["sys"] = sys

    def parse(self, text):
        return self.ir["ir_parse_text"](text)

    def run_dse(self, text):
        m = self.parse(text)
        self.ir["opt_pass_dse"](m)
        return m

    def stores(self, m, fi=0, bi=0):
        return sum(1 for i in m.funcs[fi].blocks[bi].insts if i.op == "store.slot")

    def test_direct_jump_cross_block_and_rhs_retained(self):
        ir = self.ir
        text = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = bin.add %0, %0  ; int\n"
            "  store.slot s0, %1\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %2 = const.int 2  ; int\n"
            "  store.slot s0, %2\n"
            "  %3 = load.slot s0  ; int\n"
            "  return %3\n"
            "}\n")
        before = self.parse(text)
        ssa = ir["ir_memory_ssa"](before, 0)
        first = -1
        ai = 0
        while ai < len(ssa.accesses):
            if ssa.accesses[ai].inst.op == "store.slot" and ssa.accesses[ai].block == 0:
                first = ai
                break
            ai += 1
        self.assertGreaterEqual(first, 0)
        self.assertFalse(ssa.store_dead_in_block(first))
        m = self.run_dse(text)
        self.assertEqual(m.stats.dse, [1, 1])
        self.assertEqual(self.stores(m, 0, 0), 0)
        self.assertEqual(self.stores(m, 0, 1), 1)
        ops = [i.op for i in m.funcs[0].blocks[0].insts]
        self.assertIn("bin.add", ops)
        self.assertIn("jump", ops)
        self.assertEqual(m.funcs[0].blocks[1].insts[-2].op, "load.slot")
        api = self.parse(text)
        self.assertEqual(self.ir["dse_function"](api, 0), [1, 1])

    def test_branch_must_overwrite_all_successors(self):
        positive = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  %1 = const.int 0  ; bool\n"
            "  branch %1, bb1, bb2\n"
            "bb1 (left):\n"
            "  %2 = const.int 2  ; int\n"
            "  store.slot s0, %2\n"
            "  jump bb3\n"
            "bb2 (right):\n"
            "  %3 = const.int 3  ; int\n"
            "  store.slot s0, %3\n"
            "  jump bb3\n"
            "bb3 (join):\n"
            "  %4 = load.slot s0  ; int\n"
            "  return %4\n"
            "}\n")
        m = self.run_dse(positive)
        self.assertEqual(m.stats.dse, [1, 1])
        self.assertEqual(self.stores(m, 0, 0), 0)
        negative = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  %1 = const.int 0  ; bool\n"
            "  branch %1, bb1, bb2\n"
            "bb1 (left):\n"
            "  %2 = const.int 2  ; int\n"
            "  store.slot s0, %2\n"
            "  jump bb3\n"
            "bb2 (right):\n"
            "  %3 = const.int 3  ; int\n"
            "  return %3\n"
            "bb3 (join):\n"
            "  %4 = load.slot s0  ; int\n"
            "  return %4\n"
            "}\n")
        m2 = self.run_dse(negative)
        self.assertEqual(m2.stats.dse, [0, 0])
        self.assertEqual(self.stores(m2, 0, 0), 1)

    def test_loop_without_proven_overwrite_is_conservative(self):
        text = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  jump bb1\n"
            "bb1 (loop):\n"
            "  %1 = const.int 0  ; bool\n"
            "  branch %1, bb1, bb2\n"
            "bb2 (exit):\n"
            "  %2 = load.slot s0  ; int\n"
            "  return %2\n"
            "}\n")
        m = self.run_dse(text)
        self.assertEqual(m.stats.dse, [0, 0])
        self.assertEqual(self.stores(m, 0, 0), 1)

    def test_barriers_read_escape_call_exception_rw_guard_dynamic_cmp(self):
        base = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = const.int 2  ; int\n"
            "  store.slot s0, %0\n"
            "  %2 = load.slot s1  ; int\n"
            "  store.slot s0, %1\n"
            "  %3 = load.slot s0  ; int\n"
            "  return %3\n"
            "}\n")
        m = self.run_dse(base)
        self.assertEqual(m.stats.dse, [0, 0])
        self.assertEqual(self.stores(m, 0, 0), 2)
        escape = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = const.int 2  ; int\n"
            "  store.slot s0, %0\n"
            "  %2 = slot.addr s0  ; ptr\n"
            "  store.slot s0, %1\n"
            "  %3 = load.slot s0  ; int\n"
            "  return %3\n"
            "}\n")
        m2 = self.run_dse(escape)
        self.assertEqual(m2.stats.dse, [0, 0])
        self.assertEqual(self.stores(m2, 0, 0), 2)
        call = (
            "func f0 callee() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  return %0\n}\n"
            "func f1 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = const.int 2  ; int\n"
            "  store.slot s0, %0\n"
            "  %2 = call.direct f0()  ; int\n"
            "  store.slot s0, %1\n"
            "  %3 = load.slot s0  ; int\n"
            "  return %3\n"
            "}\n")
        m3 = self.run_dse(call)
        self.assertEqual(m3.stats.dse, [0, 0])
        self.assertEqual(self.stores(m3, 1, 0), 2)
        exc = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = const.int 2  ; int\n"
            "  store.slot s0, %0\n"
            "  %2 = bin.div %0, %1  ; int\n"
            "  store.slot s0, %1\n"
            "  %3 = load.slot s0  ; int\n"
            "  return %3\n"
            "}\n")
        m4 = self.run_dse(exc)
        self.assertEqual(m4.stats.dse, [0, 0])
        self.assertEqual(self.stores(m4, 0, 0), 2)
        # rw_slot and guarded_index can hide effects from MemorySSA.
        for attr, value in (("rw_slot", 0), ("guarded_index", 1)):
            with self.subTest(attr=attr):
                mm = self.parse(
                    "func f0 sample() -> int {\n"
                    "  slots: s0=int\n"
                    "bb0 (entry):\n"
                    "  %0 = const.int 1  ; int\n"
                    "  %1 = const.int 2  ; int\n"
                    "  store.slot s0, %0\n"
                    "  %2 = const.int 3  ; int\n"
                    "  store.slot s0, %1\n"
                    "  %3 = load.slot s0  ; int\n"
                    "  return %3\n"
                    "}\n")
                setattr(mm.funcs[0].blocks[0].insts[4], attr, value)
                ir = self.ir
                ir["opt_pass_dse"](mm)
                self.assertEqual(mm.stats.dse, [0, 0])
                self.assertEqual(self.stores(mm, 0, 0), 2)
        dyn = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = const.int 2  ; int\n"
            "  store.slot s0, %0\n"
            "  %2 = const.none  ; None\n"
            "  %3 = cmp.eq %2, %2  ; bool\n"
            "  store.slot s0, %1\n"
            "  %4 = load.slot s0  ; int\n"
            "  return %4\n"
            "}\n")
        m5 = self.run_dse(dyn)
        self.assertEqual(m5.stats.dse, [0, 0])
        self.assertEqual(self.stores(m5, 0, 0), 2)
        scalar_cmp = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = const.int 2  ; int\n"
            "  store.slot s0, %0\n"
            "  %2 = const.int 0  ; int\n"
            "  %3 = const.int 0  ; int\n"
            "  %4 = cmp.eq %2, %3  ; bool\n"
            "  store.slot s0, %1\n"
            "  %5 = load.slot s0  ; int\n"
            "  return %5\n"
            "}\n")
        m6 = self.run_dse(scalar_cmp)
        self.assertEqual(m6.stats.dse, [1, 1])
        self.assertEqual(self.stores(m6, 0, 0), 1)

    def test_deep_chain_and_branch_cascade(self):
        count = 96
        parts = [
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  jump bb1\n"]
        bi = 1
        while bi < count:
            parts.append(
                "bb" + str(bi) + " (b" + str(bi) + "):\n"
                "  %" + str(bi) + " = const.int " + str(bi) + "  ; int\n"
                "  store.slot s0, %" + str(bi) + "\n"
                "  jump bb" + str(bi + 1) + "\n")
            bi += 1
        parts.append(
            "bb" + str(count) + " (exit):\n"
            "  %" + str(count) + " = load.slot s0  ; int\n"
            "  return %" + str(count) + "\n"
            "}\n")
        m = self.run_dse("".join(parts))
        self.assertEqual(m.stats.dse, [count - 1, 1])
        total = 0
        bi = 0
        while bi < len(m.funcs[0].blocks):
            total += self.stores(m, 0, bi)
            bi += 1
        self.assertEqual(total, 1)
        cascade = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  jump bb1\n"
            "bb1 (mid):\n"
            "  %1 = const.int 2  ; int\n"
            "  store.slot s0, %1\n"
            "  %2 = const.int 0  ; bool\n"
            "  branch %2, bb2, bb3\n"
            "bb2 (left):\n"
            "  %3 = const.int 3  ; int\n"
            "  store.slot s0, %3\n"
            "  jump bb4\n"
            "bb3 (right):\n"
            "  %4 = load.slot s0  ; int\n"
            "  return %4\n"
            "bb4 (join):\n"
            "  %5 = load.slot s0  ; int\n"
            "  return %5\n"
            "}\n")
        m2 = self.run_dse(cascade)
        self.assertEqual(m2.stats.dse, [1, 1])
        self.assertEqual(self.stores(m2, 0, 0), 0)
        self.assertEqual(self.stores(m2, 0, 1), 1)
        self.assertEqual(self.stores(m2, 0, 2), 1)

    def test_pass_builds_call_effects_once_per_module(self):
        text = (
            "func f0 a() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  store.slot s0, %0\n"
            "  %1 = const.int 2  ; int\n  store.slot s0, %1\n"
            "  %2 = load.slot s0  ; int\n  return %2\n}\n"
            "func f1 b() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  store.slot s0, %0\n"
            "  %1 = const.int 2  ; int\n  store.slot s0, %1\n"
            "  %2 = load.slot s0  ; int\n  return %2\n}\n")
        m = self.parse(text)
        mgr = self.ir["AnalysisManager"]()
        m.active_analyses.append(mgr)
        calls = [0]
        original = mgr.call_effects

        def counted(mod):
            calls[0] += 1
            return original(mod)

        mgr.call_effects = counted
        self.ir["opt_pass_dse"](m)
        self.assertEqual(calls[0], 1)
        self.assertEqual(m.stats.dse, [2, 2])

    def test_two_slot_and_multi_slot_bitmap_order(self):
        # The later block interleaves b=1,b=2,a=3,a=4 while slot order starts
        # with a from the predecessor.  Deletion must not be driven by slot
        # group append order.
        two = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %1 = const.int 1  ; int\n"
            "  store.slot s1, %1\n"
            "  %2 = const.int 2  ; int\n"
            "  store.slot s1, %2\n"
            "  %3 = const.int 3  ; int\n"
            "  store.slot s0, %3\n"
            "  %4 = const.int 4  ; int\n"
            "  store.slot s0, %4\n"
            "  %5 = load.slot s1  ; int\n"
            "  %6 = load.slot s0  ; int\n"
            "  %7 = bin.add %5, %6  ; int\n"
            "  return %7\n"
            "}\n")
        m = self.run_dse(two)
        self.assertEqual(m.stats.dse, [2, 1])
        self.assertEqual(self.stores(m, 0, 1), 2)
        self.assertEqual(self.stores(m, 0, 0), 1)
        # Adjacent stores make the old descending-position pop delete the
        # live a=4 store after removing b=1.
        adjacent = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %1 = const.int 1  ; int\n"
            "  %2 = const.int 2  ; int\n"
            "  %3 = const.int 3  ; int\n"
            "  %4 = const.int 4  ; int\n"
            "  store.slot s1, %1\n"
            "  store.slot s1, %2\n"
            "  store.slot s0, %3\n"
            "  store.slot s0, %4\n"
            "  %5 = load.slot s1  ; int\n"
            "  %6 = load.slot s0  ; int\n"
            "  %7 = bin.add %5, %6  ; int\n"
            "  return %7\n"
            "}\n")
        ma = self.run_dse(adjacent)
        self.assertEqual(ma.stats.dse, [2, 1])
        self.assertEqual(self.stores(ma, 0, 1), 2)
        # Three slots with interleaved dead/live pairs.
        three = (
            "func f0 sample() -> int {\n"
            "  slots: s0=int s1=int s2=int\n"
            "bb0 (entry):\n"
            "  %1 = const.int 1  ; int\n"
            "  %2 = const.int 2  ; int\n"
            "  %3 = const.int 3  ; int\n"
            "  store.slot s0, %1\n"
            "  store.slot s1, %2\n"
            "  store.slot s2, %3\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %4 = load.slot s0  ; int\n"
            "  %5 = const.int 4  ; int\n"
            "  %6 = const.int 5  ; int\n"
            "  store.slot s2, %5\n"
            "  store.slot s2, %6\n"
            "  %7 = const.int 6  ; int\n"
            "  %8 = const.int 7  ; int\n"
            "  store.slot s1, %7\n"
            "  store.slot s1, %8\n"
            "  %9 = const.int 8  ; int\n"
            "  %10 = const.int 9  ; int\n"
            "  store.slot s0, %9\n"
            "  store.slot s0, %10\n"
            "  %11 = load.slot s0  ; int\n"
            "  %12 = load.slot s1  ; int\n"
            "  %13 = load.slot s2  ; int\n"
            "  %14 = bin.add %11, %12  ; int\n"
            "  %15 = bin.add %14, %13  ; int\n"
            "  return %15\n"
            "}\n")
        m3 = self.run_dse(three)
        self.assertEqual(m3.stats.dse, [3, 1])
        self.assertEqual(self.stores(m3, 0, 0), 3)
        self.assertEqual(self.stores(m3, 0, 1), 3)

    def test_observable_frames_closure_and_single_store_self_loop(self):
        text = (
            "func f0 sample() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  store.slot s0, %0\n"
            "  %1 = const.int 2  ; int\n  store.slot s0, %1\n"
            "  %2 = load.slot s0  ; int\n  return %2\n}\n")
        m = self.parse(text)
        m.observable_frames = 1
        self.ir["opt_pass_dse"](m)
        self.assertEqual(m.stats.dse, [0, 0])
        self.assertEqual(self.stores(m, 0, 0), 2)
        mc = self.parse(text)
        mc.funcs[0].closure_flag = 1
        self.ir["opt_pass_dse"](mc)
        self.assertEqual(mc.stats.dse, [0, 0])
        self.assertEqual(self.stores(mc, 0, 0), 2)
        loop = (
            "func f0 sample() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  store.slot s0, %0\n"
            "  jump bb0\n}\n")
        ml = self.run_dse(loop)
        self.assertEqual(ml.stats.dse, [0, 0])
        self.assertEqual(self.stores(ml, 0, 0), 1)


class GpromoteAliasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest
            cls.ir = selfhost_manifest.load_ir_reference((
                "ir_optmeta.py", "opt_registry.py", "opt_gpromote.py"))
        finally:
            sys.path.pop(0)

    def test_addr_taken_global_not_promoted(self):
        base = (
            "; globals: 1\n"
            "global g0 counter : int\n"
            "func f0 bump() -> int {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  jump bb1\n"
            "bb1 (while.cond):\n"
            "  %0 = load.global g0  ; int\n"
            "  %1 = const.int 2  ; int\n"
            "  %2 = cmp.lt %0, %1  ; bool\n"
            "  branch %2, bb2, bb3\n"
            "bb2 (body):\n"
            "  %3 = load.global g0  ; int\n"
            "  %4 = const.int 1  ; int\n"
            "  %5 = bin.add %3, %4  ; int\n"
            "  store.global g0, %5\n"
            "  jump bb1\n"
            "bb3 (exit):\n"
            "  %6 = load.global g0  ; int\n"
            "  return %6\n"
            "}\n")
        m = self.ir["ir_parse_text"](base)
        r = self.ir["opt_pass_gpromote"](m)
        self.assertGreater(r[0], 0)
        ma = self.ir["ir_parse_text"](base)
        addr = self.ir["IRInst"]()
        addr.op = "global.addr"
        addr.dst = 7
        addr.typ = "ptr"
        addr.args = "g0"
        addr.uses = []
        addr.operands.global_id = 0
        ma.funcs[0].blocks[0].insts.insert(0, addr)
        self.assertEqual(self.ir["gp_addr_taken_globals"](ma), [1])
        ra = self.ir["opt_pass_gpromote"](ma)
        self.assertEqual(ra[0], 0)


if __name__ == "__main__":
    unittest.main()
