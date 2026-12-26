"""CFG-liveness saved-register reuse safety and invalidation regressions."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch


class RaReuseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = Path(__file__).resolve().parents[1] / "tools"
        with patch.object(sys, "path", [str(tools), *sys.path]):
            import pc_irfast_check
            cls.ns = pc_irfast_check.load_ns()

    def make_func(self, nblocks, nv, block_len=10, target="x86_64-sysv"):
        ns = self.ns
        plan = ns["OutputPlan"]()
        ns["bind_output_plan_target"](plan, target)
        plan.opt2 = 1
        plan.linear_ra = 1
        plan.slot_alias = 1
        blocks = [ns["Block"](b, "b" + str(b), [None] * block_len)
                  for b in range(nblocks)]
        f = ns["Func"](0, "ra", "int", [], [], blocks, plan)
        words = (nv + 31) >> 5
        f.nv = nv
        f.vtypes = ["int"] * nv
        f.def_count = [1] * nv
        f.def_pos = [0] * nv
        f.def_block = [0] * nv
        f.live_lo = [0] * nv
        f.live_hi = [nblocks * block_len - 1] * nv
        f.live_in_bits = [[0] * words for _ in range(nblocks)]
        f.live_out_bits = [[0] * words for _ in range(nblocks)]
        f.o2_vreg_reg = [""] * nv
        f.is_gen_wrapper = 0
        return f

    def live(self, f, block, v):
        f.live_in_bits[block][v >> 5] |= 1 << (v & 31)
        f.live_out_bits[block][v >> 5] |= 1 << (v & 31)

    def test_cfg_disjoint_blocks_share_and_overlap_is_rejected(self):
        f = self.make_func(3, 3)
        # A lives in block 0, B only in block 1, C also in block 0.
        f.def_block = [0, 1, 0]
        f.def_pos = [0, 10, 5]
        self.live(f, 0, 0)
        self.live(f, 1, 1)
        self.live(f, 0, 2)
        # Deliberately overlap the old linear envelopes: the CFG proof must be
        # what permits B, while the same-block C must remain rejected.
        f.live_lo = [0, 0, 0]
        f.live_hi = [29, 29, 29]
        f.o2_vreg_reg[0] = "%rbx"
        self.ns["ra_reuse_saved"](f, [0, 1, 2], 0, 1)
        self.assertEqual(f.o2_vreg_reg, ["%rbx", "%rbx", ""])
        self.assertEqual(f.live_in_bits, [])
        self.assertEqual(f.live_out_bits, [])

    def test_reverse_layout_def_block_is_explicitly_included(self):
        f = self.make_func(2, 2)
        # A occupies block 1. B's def is in block 1 at position 15, while its
        # old live envelope is only [0, 5] in block 0. Ignoring def_pos would
        # wrongly let B share A's register.
        f.def_block = [1, 1]
        f.def_pos = [10, 15]
        f.live_lo = [10, 0]
        f.live_hi = [19, 5]
        self.live(f, 1, 0)
        self.live(f, 0, 1)
        mask = self.ns["ra_saved_blocks"](f, 1, f.live_in_bits, f.live_out_bits)
        lin = self.ns["ra_saved_linear"](f, 1)
        self.assertTrue((mask[0] & (1 << 1)) != 0)
        self.assertTrue(lin[0] <= 15 <= lin[1])
        f.o2_vreg_reg[0] = "%rbx"
        self.ns["ra_reuse_saved"](f, [0, 1], 0, 1)
        self.assertEqual(f.o2_vreg_reg, ["%rbx", ""])

    def test_same_block_nonoverlapping_envelope_still_reuses(self):
        f = self.make_func(1, 3, block_len=20)
        f.def_block = [0, 0, 0]
        f.def_pos = [0, 10, 3]
        f.live_lo = [0, 10, 3]
        f.live_hi = [5, 15, 8]
        self.live(f, 0, 0)
        self.live(f, 0, 1)
        self.live(f, 0, 2)
        f.o2_vreg_reg[0] = "%rbx"
        self.ns["ra_reuse_saved"](f, [0, 1, 2], 0, 1)
        self.assertEqual(f.o2_vreg_reg, ["%rbx", "%rbx", ""])

    def test_def_before_first_use_in_gap_conflicts(self):
        f = self.make_func(2, 2)
        # A is live in block 0. B's definition is also in block 0 (position 5),
        # but its first live/use block is block 1; the definition block must
        # still make it conflict with A.
        f.def_block = [0, 0]
        f.def_pos = [0, 5]
        f.live_lo = [0, 10]
        f.live_hi = [9, 15]
        self.live(f, 0, 0)
        self.live(f, 1, 1)
        f.o2_vreg_reg[0] = "%rbx"
        self.ns["ra_reuse_saved"](f, [0, 1], 0, 1)
        self.assertEqual(f.o2_vreg_reg, ["%rbx", ""])

    def test_unconverged_or_missing_analysis_does_not_allocate(self):
        for attr, value in (("live_lo", []), ("live_hi", []), ("live_in_bits", []),
                            ("live_out_bits", []), ("live_in_bits", [[], []])):
            f = self.make_func(2, 2)
            f.def_block = [0, 1]
            f.def_pos = [0, 10]
            self.live(f, 0, 0)
            self.live(f, 1, 1)
            f.live_lo = [0, 0]
            f.live_hi = [19, 19]
            f.o2_vreg_reg[0] = "%rbx"
            setattr(f, attr, value)
            self.ns["ra_reuse_saved"](f, [0, 1], 0, 1)
            self.assertEqual(f.o2_vreg_reg, ["%rbx", ""])

    def test_win64_cfg_share_and_guards(self):
        f = self.make_func(2, 2, target="x86_64-win64")
        f.def_block = [0, 1]
        f.def_pos = [0, 10]
        self.live(f, 0, 0)
        self.live(f, 1, 1)
        # Both Win64 and SysV use CFG block-interval allocation: non-overlapping blocks can reuse slots.
        f.live_lo = [0, 0]
        f.live_hi = [19, 19]
        f.o2_vreg_reg[0] = "%rbx"
        self.ns["ra_reuse_saved"](f, [0, 1], 0, 1)
        self.assertEqual(f.o2_vreg_reg, ["%rbx", "%rbx"])
        f = self.make_func(2, 2, target="x86_64-win64")
        f.def_block = [0, 1]
        f.def_pos = [0, 10]
        f.live_lo = [0, 0]
        f.live_hi = [19, 19]
        self.live(f, 0, 0)
        self.live(f, 1, 1)
        f.o2_vreg_reg[0] = "%rbx"
        f.plan.linear_ra = 0
        self.ns["ra_reuse_saved"](f, [0, 1], 0, 1)
        self.assertEqual(f.o2_vreg_reg, ["%rbx", ""])
        f.plan.linear_ra = 1
        f.is_gen_wrapper = 1
        self.ns["ra_reuse_saved"](f, [0, 1], 0, 1)
        self.assertEqual(f.o2_vreg_reg, ["%rbx", ""])
        f.is_gen_wrapper = 0
        f.def_count[1] = 2
        self.ns["ra_reuse_saved"](f, [0, 1], 0, 1)
        self.assertEqual(f.o2_vreg_reg, ["%rbx", ""])

    def test_many_cfg_spans_stress(self):
        nblocks = 120
        nv = 80
        f = self.make_func(nblocks, nv, block_len=4)
        for v in range(nv):
            b = v % nblocks
            f.def_block[v] = b
            f.def_pos[v] = b * 4
            self.live(f, b, v)
        f.live_lo = [0] * nv
        f.live_hi = [nblocks * 4 - 1] * nv
        f.o2_vreg_reg[0] = "%rbx"
        self.ns["ra_reuse_saved"](f, list(range(nv)), 0, 1)
        self.assertEqual(f.o2_vreg_reg[0], "%rbx")
        # Different blocks may share; every assigned candidate must have a
        # unique (block) footprint that was not already occupied.
        seen = {}
        for v in range(nv):
            r = f.o2_vreg_reg[v]
            if r == "":
                continue
            b = v % nblocks
            self.assertNotIn((r, b), seen)
            seen[(r, b)] = v


if __name__ == "__main__":
    unittest.main()
