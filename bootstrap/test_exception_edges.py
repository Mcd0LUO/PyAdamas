import sys
import unittest
from pathlib import Path


class ExceptionEdgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest
            cls.ir = selfhost_manifest.load_ir_reference()
        finally:
            sys.path.pop(0)

    def verify(self, blocks):
        lines = ["func f0 sample() -> int {", "  slots:"]
        for i, body in enumerate(blocks):
            lines.append(f"bb{i} (block{i}):")
            lines.extend("  " + op for op in body)
        mod = self.ir["ir_parse_text"]("\n".join(lines + ["}", ""]))
        self.ir["verify_stage_ir"](mod, "exception edges", True)

    def test_protected_definition(self):
        for split in (False, True):
            for early in (False, True):
                with self.subTest(split=split, early=early):
                    entry = ["%0 = const.int 1", "%2 = const.int 0"]
                    if early:
                        entry.append("%1 = const.int 7")
                    entry.append("eh.begin")
                    body = ["%3 = bin.floordiv %0, %2  ; int", "%1 = const.int 2", "eh.end"]
                    blocks = [entry, body] if split else [entry + body]
                    blocks.extend([["return %1"], ["eh.landing.pad", "return %1"]])
                    if early:
                        self.verify(blocks)
                    else:
                        with self.assertRaisesRegex(ValueError, "non-dominating definition %1"):
                            self.verify(blocks)

    def test_normal_fallthrough_sees_late_definition(self):
        self.verify([["%0 = const.int 1", "eh.begin", "%1 = const.int 2", "eh.end"],
                     ["return %1"], ["eh.landing.pad", "return %0"]])

    def test_parallel_edges_must_both_supply_definition(self):
        with self.assertRaisesRegex(ValueError, "non-dominating definition %1"):
            self.verify([["eh.begin", "%1 = const.int 2", "eh.end", "jump bb1"],
                         ["eh.landing.pad", "return %1"]])

    def test_dead_begin_does_not_make_handler_live(self):
        self.verify([["%0 = const.int 1", "return %0", "eh.begin"],
                     ["eh.landing.pad", "return %1"]])

    def test_resource_snapshot_precedes_protected_release(self):
        release = "_ = call.rt pa_handler_free(%0)"
        entry = ["%0 = call.rt pa_handler_push()", "eh.begin", release, "eh.end", "return %0"]
        self.verify([entry, ["eh.landing.pad", release, "return %0"]])
        with self.assertRaisesRegex(ValueError, "handler released twice"):
            self.verify([entry, ["eh.landing.pad", release, release, "return %0"]])

    def test_nested_regions_have_distinct_snapshots(self):
        entry = ["%0 = const.int 1", "eh.begin", "%1 = const.int 2", "eh.begin",
                 "eh.end", "eh.end", "return %1"]
        inner = ["eh.landing.pad", "return %1"]
        self.verify([entry, inner, ["eh.landing.pad", "return %0"]])
        with self.assertRaisesRegex(ValueError, "non-dominating definition %1"):
            self.verify([entry, inner, ["eh.landing.pad", "return %1"]])
