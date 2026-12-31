"""Regression proofs for global folding and unsigned conversion rounding."""
import io
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch


class _FakeOS:
    replace = staticmethod(lambda *args: None)

    def __getattr__(self, name):
        return getattr(os, name)


class FoldProofs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import pc_irfast_check as pc
            with patch.object(pc, "_splice_code", lambda src: compile(src, "L5_splice.py", "exec")):
                cls.ns = pc.load_ns()
        finally:
            sys.path.pop(0)

    def fold(self, body, ret="int"):
        text = f"; globals: 0\n\nfunc f0 probe(s0:int) -> {ret} {{\n  slots: s0=int\n{body}\n}}\n\n"
        mod = self.ns["ir_parse_text"](text)
        self.ns["verify_stage_ir"](mod, "before", True)
        self.ns["PassManager"](mod).run("fold")
        self.ns["verify_stage_ir"](mod, "after", True)
        return self.ns["ir_emit_text"](mod)

    def test_diamond(self):
        for other in ("const.int 29", "load.slot s0", "const.int 13", "bin.add %4, %4"):
            for reverse in (False, True):
                arms = ["const.int 13", other]
                if reverse:
                    arms.reverse()
                with self.subTest(arms=arms):
                    out = self.fold(f"""bb0 (entry):
  %0 = load.slot s0  ; int
  %4 = const.int 7  ; int
  branch %0, bb1, bb2
bb1 (left):
  %1 = {arms[0]}  ; int
  jump bb3
bb2 (right):
  %1 = {arms[1]}  ; int
  jump bb3
bb3 (join):
  %2 = const.int 1  ; int
  %3 = bin.add %1, %2  ; int
  return %3""")
                    self.assertIn("bin.add %1, %2", out)
                    for arm in arms:
                        self.assertIn("%1 = " + arm, out)
                    self.assertEqual(out.count("%1 = "), 2)

    def test_u64_rounding(self):
        for x, bits in ((2**63 + 1023, 0x43e0000000000000),
                        (2**63 + 1024, 0x43e0000000000000),
                        (9223372036854776833, 0x43e0000000000001),
                        (2**63 + 3071, 0x43e0000000000001),
                        (2**63 + 3072, 0x43e0000000000002),
                        (2**63 + 3073, 0x43e0000000000002),
                        (2**64 - 1, 0x43f0000000000000)):
            with self.subTest(x=x):
                out = self.fold(f"""bb0 (entry):
  %0 = const.int {x - 2**64}  ; u64
  %1 = convert %0  ; float
  return %1""", "float")
                self.assertIn("convert %0", out)
                self.assertIn(f"const.int {x - 2**64}", out)
                sticky = float((x >> 1) | (x & 1)) * 2
                self.assertEqual(struct.pack(">d", sticky), bits.to_bytes(8, "big"))
                self.assertEqual(sticky, float(x))

    def test_low_half_still_folds(self):
        out = self.fold("""bb0 (entry):
  %0 = const.int 42  ; u64
  %1 = convert %0  ; float
  return %1""", "float")
        self.assertIn("const.float 42", out)

    def test_literal_and_parameter_emission(self):
        class Sink(io.StringIO):
            def close(self):
                pass

        for src in ("print(float(9223372036854776833))\n",
                    "def probe(x: u64) -> float:\n    return float(x)\nprint(probe(9223372036854776833))\n"):
            for level in (0, 2, 3):
                with self.subTest(src=src, level=level):
                    ns = self.ns
                    b = ns["BuildContext"](ns["OptOptions"]())
                    b.set_level(str(level))
                    b.target, b.link_closure, b.lower.exit_elide = "x86_64-sysv", 1, True
                    b.verify_ir, b.parallel_lower, b.handoff = True, False, 1
                    b.print_opt_summary = False
                    ctx = ns["ModuleContext"](b, "")
                    out = Sink()
                    with patch.dict(ns, {"read_source": lambda path: src, "open": lambda *args: out,
                                         "os": _FakeOS(), "pc_worker_count": lambda *args: 1}):
                        self.assertEqual(ns["pc_compile_file"](ctx, "input.py", "out.s", False), 0)
                    asm = out.getvalue()
                    self.assertNotIn("0x43e0000000000000", asm)
                    self.assertIn("orq %rcx, %rax", asm)
                    self.assertIn("addsd %xmm0, %xmm0", asm)
