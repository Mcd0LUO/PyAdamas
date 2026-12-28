"""Transfer protocol checks on model IR; never execute malformed programs."""
from pathlib import Path
import sys
import unittest


NEW = "%1 = list.new{}  ; list[int]"
LIST = "%1 = call.rt pa_list_new(%0, %0)  ; list[int]"
QUEUE = "%1 = call.rt pa_queue_new(%0, %0)"
DEC = "_ = call.rt pa_rc_dec(%1)"
INC = "_ = call.rt pa_rc_inc(%1)"
TAKE = "_ = call.rt pa_rc_temp_take(%1)"
TEMP = "_ = call.rt pa_rc_temp(%1)"
RET = "return %0"


class TransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest
            cls.ir = selfhost_manifest.load_ir_reference()
        finally:
            sys.path.pop(0)

    def check(self, *blocks, handler=0):
        rows = ["func f0 probe() -> int {", "  slots:"]
        for n, block in enumerate(blocks):
            rows.append(f"bb{n} (test):")
            if not n:
                rows.append("  %0 = const.int 0")
            rows.extend("  " + inst for inst in block)
        module = self.ir["ir_parse_text"]("\n".join(rows + ["}", ""]))
        f = module.funcs[0]
        f.handler_flag = handler
        self.ir["verify_stage_ir"](module, "probe", True)
        outgoing = self.ir["verify_definitions"](f, "probe")
        edges = [[edge.target for edge in row] for row in outgoing]
        return self.ir["ir_verify_reference_transfers"](f, edges, "probe")

    def test_source_and_handler_parity(self):
        for new in (NEW, LIST, QUEUE):
            for flag in (0, 1):
                for transfer, name in ((DEC, "dec"), (TAKE, "temp_take")):
                    with self.subTest(new=new, flag=flag, name=name):
                        with self.assertRaisesRegex(ValueError, "double pa_rc_" + name):
                            self.check([new, transfer, transfer, RET], handler=flag)
                        valid = [INC, DEC, DEC] if transfer == DEC else [TAKE, TEMP, TAKE]
                        r = self.check([new, *valid, RET], handler=flag)
                        self.assertEqual((r.roots, r.checked, r.transfers), (1, 3, 3))
                        self.assertEqual(r.status, "partial" if flag else "full")
                        self.assertEqual((r.covered_returns, r.normal_exits), (1 - flag, 1))

    def test_eh_segments_and_exits(self):
        for new in (NEW, LIST):
            with self.assertRaisesRegex(ValueError, "double pa_rc_dec"):
                self.check(["eh.begin", "jump bb1"], ["eh.end", RET],
                           ["eh.landing.pad", new, DEC, DEC, RET])
            r = self.check([new, DEC, "eh.begin", "jump bb1"], ["eh.end", DEC, RET],
                           ["eh.landing.pad", "_ = call.rt pa_eh_rethrow()"])
            self.assertEqual((r.status, r.checked, r.transfers), ("partial", 1, 2))
            self.assertIn("exception handling", r.reasons)
            self.assertEqual((r.normal_exits, r.exceptional_exits, r.covered_returns), (1, 1, 0))

    def test_suspension_and_cleanup_barriers(self):
        r = self.check([LIST, DEC, "gen.yield %0"])
        self.assertEqual((r.status, r.suspensions, r.normal_exits), ("partial", 1, 0))
        for barrier in ("setjmp", "_ = call.rt pa_rc_cleanup(%0)",
                        "_ = call.rt pa_rc_inc_unknown(%1)", "%2 = list.new{%1}"):
            with self.subTest(barrier=barrier):
                r = self.check([LIST, DEC, barrier, DEC, RET])
                self.assertEqual((r.status, r.checked), ("partial", 1))

    def test_alias_must_agree_on_both_paths(self):
        for alternate in ("%1", "%0"):
            blocks = ([LIST, "branch %0, bb1, bb2"], ["%2 = mov %1", "jump bb3"],
                      ["%2 = mov " + alternate, "jump bb3"], [DEC, DEC, RET])
            if alternate == "%1":
                with self.assertRaisesRegex(ValueError, "double pa_rc_dec"):
                    self.check(*blocks)
            else:
                self.assertEqual(self.check(*blocks).status, "skipped")

    def test_disagreeing_counts_are_not_full_coverage(self):
        r = self.check([LIST, "branch %0, bb1, bb2"], [INC, "jump bb3"],
                       ["jump bb3"], [RET])
        self.assertEqual((r.status, r.checked, r.covered_returns), ("partial", 1, 0))
        self.assertIn("inconsistent join", r.reasons)

    def test_cyclic_and_unreachable_allocations(self):
        for new in (NEW, LIST):
            r = self.check(["jump bb1"], [new, DEC, DEC, "branch %0, bb1, bb2"],
                           [RET], [new, DEC, DEC, RET])
            self.assertEqual((r.status, r.roots, r.cyclic_roots), ("skipped", 0, 1))
            self.assertIn("cyclic allocation", r.reasons)
            self.assertEqual((r.transfers, r.normal_exits), (2, 1))
