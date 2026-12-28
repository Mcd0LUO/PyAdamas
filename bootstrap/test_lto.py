import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import pc_irfast_check  # noqa: E402

MODULE_SRC = "def add(a: int, b: int) -> int:\n    return a + b\n\ndef zero() -> int:\n    return 7\n\ndef ident(a: int) -> int:\n    return a\n"
ENTRY_SRC = "from m import add, zero, ident\nprint(add(3, 4))\nprint(zero())\nprint(ident(9))\n"

MODULE_IR = """; globals: 5
global g0 add : func(int, int) -> int
global g1 zero : func() -> int
global g2 ident : func(int) -> int
global g3 __name__ : str
global g4 __file__ : str
string #0 = \"m\" (pub 1)
string #1 = \"mod.py\" (pub 6)

func f0 __pa_init() -> None {
  slots:
bb0 (entry):
  %1 = const.str #0  ; str
  _ = call.rt pa_rc_inc(%1)
  %2 = load.global g3  ; str
  store.global g3, %1
  _ = call.rt pa_rc_dec(%2)
  %3 = const.str #1  ; str
  _ = call.rt pa_rc_inc(%3)
  %4 = load.global g4  ; str
  store.global g4, %3
  _ = call.rt pa_rc_dec(%4)
  %5 = func.addr f1  ; func(int, int) -> int
  _ = call.rt pa_rc_inc(%5)
  %6 = load.global g0  ; func(int, int) -> int
  store.global g0, %5
  _ = call.rt pa_rc_dec(%6)
  %7 = func.addr f2  ; func() -> int
  _ = call.rt pa_rc_inc(%7)
  %8 = load.global g1  ; func() -> int
  store.global g1, %7
  _ = call.rt pa_rc_dec(%8)
  %9 = func.addr f3  ; func(int) -> int
  _ = call.rt pa_rc_inc(%9)
  %10 = load.global g2  ; func(int) -> int
  store.global g2, %9
  _ = call.rt pa_rc_dec(%10)
  %11 = const.none  ; None
  return %11
}

func f1 add_1(s0:int, s1:int) -> int {
  slots: s0=int s1=int
bb0 (entry):
  %2 = load.slot s0  ; int
  %3 = load.slot s1  ; int
  %4 = bin.add %2, %3  ; int
  return %4
}

func f2 zero_2() -> int {
  slots:
bb0 (entry):
  %2 = const.int 7  ; int
  return %2
}

func f3 ident_3(s0:int) -> int {
  slots: s0=int
bb0 (entry):
  %2 = load.slot s0  ; int
  return %2
}
"""

ENTRY_IR = """; globals: 8
global g0 add : func(int, int) -> int
global g1 zero : func() -> int
global g2 ident : func(int) -> int
global g3 m.add : func(int, int) -> int
global g4 m.zero : func() -> int
global g5 m.ident : func(int) -> int
global g6 __name__ : str
global g7 __file__ : str
string #0 = \"__main__\" (pub 8)
string #1 = \"entry.py\" (pub 8)

func f0 __pa_main() -> int {
  slots: s0=int s1=int s2=int
bb0 (entry):
  %1 = const.str #0  ; str
  _ = call.rt pa_rc_inc(%1)
  %2 = load.global g6  ; str
  store.global g6, %1
  _ = call.rt pa_rc_dec(%2)
  %3 = const.str #1  ; str
  _ = call.rt pa_rc_inc(%3)
  %4 = load.global g7  ; str
  store.global g7, %3
  _ = call.rt pa_rc_dec(%4)
  import.module m0
  %5 = load.global g3  ; func(int, int) -> int
  _ = call.rt pa_rc_inc(%5)
  %6 = load.global g0  ; func(int, int) -> int
  store.global g0, %5
  _ = call.rt pa_rc_dec(%6)
  %7 = load.global g4  ; func() -> int
  _ = call.rt pa_rc_inc(%7)
  %8 = load.global g1  ; func() -> int
  store.global g1, %7
  _ = call.rt pa_rc_dec(%8)
  %9 = load.global g5  ; func(int) -> int
  _ = call.rt pa_rc_inc(%9)
  %10 = load.global g2  ; func(int) -> int
  store.global g2, %9
  _ = call.rt pa_rc_dec(%10)
  %11 = load.global g0  ; func(int, int) -> int
  %12 = const.int 3  ; int
  %13 = const.int 4  ; int
  %14 = call %11(%12, %13)  ; int
  %15 = load.global g1  ; func() -> int
  %16 = call %15()  ; int
  %17 = load.global g2  ; func(int) -> int
  %18 = const.int 9  ; int
  %19 = call %17(%18)  ; int
  _ = call.rt pa_print_i64(%14)
  _ = call.rt pa_print_i64(%16)
  _ = call.rt pa_print_i64(%19)
  %20 = const.int 0  ; int
  return %20
}
"""


class LtoReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ns = pc_irfast_check.load_ns()

    def setUp(self):
        self.ns["lto_reset"]()

    def capture(self, src=MODULE_SRC, ir=MODULE_IR):
        m = self.ns["ir_parse_text"](ir)
        self.ns["lto_capture_module"]("m", src, m)
        return m

    def entry(self, src=ENTRY_SRC, ir=ENTRY_IR):
        return self.ns["ir_parse_text"](ir)

    def ops(self, m):
        return [ins.op for ins in m.funcs[0].blocks[0].insts]

    def test_capture_and_apply_const_param_bin(self):
        self.capture()
        self.assertEqual(self.ns["lto_has_records"](), 1)
        e = self.entry()
        self.assertEqual(self.ns["lto_apply_entry"](e, ENTRY_SRC), 3)
        ops = self.ops(e)
        self.assertEqual(ops.count("call"), 0)
        self.assertEqual(ops.count("import.module"), 1)
        self.assertEqual(ops.count("bin.add"), 1)
        self.assertEqual(ops.count("mov"), 1)
        self.assertEqual(ops.count("const.int"), 5)
        self.assertEqual(ops.count("call.rt"), 13)

    def test_source_and_ir_import_checks_are_independent(self):
        self.capture()
        for extra in ("import n", "if True:\n    from n import g",
                      "if True:\n    if True:\n        import n",
                      "def f():\n    import n"):
            with self.subTest(extra=extra):
                source = ENTRY_SRC + extra + "\n"
                self.ns["parse_source"](source)
                self.assertEqual(self.ns["lto_entry_source_module"](source), "")
                entry = self.entry()
                self.assertEqual(self.ns["lto_apply_entry"](entry, source), 0)
                self.assertEqual(self.ops(entry).count("call"), 3)
        self.assertEqual(self.ns["lto_entry_source_module"]("if True:\n    from m import add\n"), "")
        entry = self.entry(ir=ENTRY_IR.replace("import.module m0", "import.module m0\n  import.module m0"))
        self.assertEqual(self.ns["lto_apply_entry"](entry, ENTRY_SRC), 0)

    def test_argument_side_effect_and_import_preserved(self):
        self.capture()
        ir = ENTRY_IR.replace("  %12 = const.int 3  ; int",
                              "  %12 = call.rt pa_bump()  ; int")
        e = self.entry(ir=ir)
        self.assertEqual(self.ns["lto_apply_entry"](e, ENTRY_SRC), 3)
        ops = self.ops(e)
        self.assertEqual(ops.count("call"), 0)
        self.assertEqual(ops.count("import.module"), 1)
        self.assertEqual(ops.count("call.rt"), 14)
        ins = e.funcs[0].blocks[0].insts
        syms = [x.operands.symbol for x in ins if x.op == "call.rt"]
        self.assertIn("pa_bump", syms)

    def test_negative_entry_rebinding_extern_store_alias_two_imports(self):
        self.capture()
        # local global has a second store: add stays indirect, others optimize
        ir = ENTRY_IR.replace("  %11 = load.global g0  ; func(int, int) -> int",
                              "  store.global g0, %12\n  %11 = load.global g0  ; func(int, int) -> int")
        e = self.entry(ir=ir)
        self.assertEqual(self.ns["lto_apply_entry"](e, ENTRY_SRC), 2)
        self.assertEqual(self.ops(e).count("call"), 1)
        # extern module global store: add stays indirect
        ir = ENTRY_IR.replace("  %11 = load.global g0  ; func(int, int) -> int",
                              "  store.global g3, %12\n  %11 = load.global g0  ; func(int, int) -> int")
        e = self.entry(ir=ir)
        self.assertEqual(self.ns["lto_apply_entry"](e, ENTRY_SRC), 0)
        self.assertEqual(self.ops(e).count("call"), 3)
        # arity mismatch: add stays indirect
        ir = ENTRY_IR.replace("%14 = call %11(%12, %13)  ; int", "%14 = call %11(%12)  ; int")
        e = self.entry(ir=ir)
        self.assertEqual(self.ns["lto_apply_entry"](e, ENTRY_SRC), 2)
        self.assertEqual(self.ops(e).count("call"), 1)
        # alias import and two imports are rejected at source level
        e = self.entry()
        self.assertEqual(self.ns["lto_apply_entry"](e, "from m import add as f\nprint(f(1, 2))\n"), 0)
        e = self.entry()
        self.assertEqual(self.ns["lto_apply_entry"](e, "from m import add\nfrom m import zero\nprint(add(1, 2))\n"), 0)
        e = self.entry()
        self.assertEqual(self.ns["lto_apply_entry"](e, ENTRY_SRC.replace("print(add(3, 4))", "globals()")), 0)
        e = self.entry()
        self.assertEqual(self.ns["lto_apply_entry"](e, ENTRY_SRC.replace("print(add(3, 4))", "g = globals\nprint(add(3, 4))")), 0)

    def test_negative_eh_implicit_writeback_and_arguments(self):
        self.capture()
        ir = ENTRY_IR.replace("  import.module m0", "  eh.begin\n  import.module m0")
        e = self.entry(ir=ir)
        self.assertEqual(self.ns["lto_apply_entry"](e, ENTRY_SRC), 0)
        self.assertEqual(self.ops(e).count("call"), 3)
        ir = ENTRY_IR.replace("  %12 = const.int 3  ; int", "  %12 = const.float 3.0  ; float")
        e = self.entry(ir=ir)
        self.assertEqual(self.ns["lto_apply_entry"](e, ENTRY_SRC), 2)
        self.assertEqual(self.ops(e).count("call"), 1)

    def test_negative_non_dominating_binding(self):
        self.capture()
        ir = """; globals: 2
global g0 add : func(int, int) -> int
global g1 m.add : func(int, int) -> int

func f0 __pa_main() -> int {
  slots:
bb0 (entry):
  import.module m0
  %1 = const.int 1  ; int
  branch %1, bb1, bb2
bb1 (a):
  %2 = load.global g1  ; func(int, int) -> int
  store.global g0, %2
  jump bb3
bb2 (b):
  jump bb3
bb3 (join):
  %3 = load.global g0  ; func(int, int) -> int
  %4 = const.int 1  ; int
  %5 = const.int 2  ; int
  %6 = call %3(%4, %5)  ; int
  return %6
}
"""
        e = self.entry(ir=ir)
        self.assertEqual(self.ns["lto_apply_entry"](e, ENTRY_SRC), 0)
        call_n = 0
        for blk in e.funcs[0].blocks:
            for ins in blk.insts:
                if ins.op == "call":
                    call_n += 1
        self.assertEqual(call_n, 1)

    def test_negative_module_closed_world(self):
        self.capture(src=MODULE_SRC + "X = 1\n")
        self.assertEqual(self.ns["lto_has_records"](), 0)
        self.ns["lto_reset"]()
        ir = MODULE_IR.replace("  %4 = bin.add %2, %3  ; int",
                               "  %4 = bin.add %2, %3  ; int\n  store.global g0, %2")
        self.capture(ir=ir)
        self.assertEqual(self.ns["lto_has_records"](), 0)
        self.ns["lto_reset"]()
        ir = MODULE_IR.replace("  %4 = bin.add %2, %3  ; int",
                               "  %4 = call.rt pa_bump()  ; int")
        self.capture(ir=ir)
        self.assertEqual(self.ns["lto_has_records"](), 0)
        self.ns["lto_reset"]()
        ir = MODULE_IR.replace("  %11 = const.none  ; None",
                               "  _ = call.rt pa_print_i64(%5)\n  %11 = const.none  ; None")
        self.capture(ir=ir)
        self.assertEqual(self.ns["lto_has_records"](), 0)
        self.ns["lto_reset"]()
        self.capture(src="def add(a: int = 1, b: int = 2) -> int:\n    return a + b\n")
        self.assertEqual(self.ns["lto_has_records"](), 0)
        self.ns["lto_reset"]()
        ir = MODULE_IR.replace("  slots: s0=int s1=int", "  slots: s0=float s1=int")
        self.capture(ir=ir)
        self.assertEqual(self.ns["lto_has_records"](), 0)

    def test_module_ir_is_actual_parseable_canonical(self):
        m = self.ns["ir_parse_text"](MODULE_IR)
        e = self.ns["ir_parse_text"](ENTRY_IR)
        self.assertEqual(m.funcs[0].label, "__pa_init")
        self.assertEqual(e.funcs[0].label, "__pa_main")


if __name__ == "__main__":
    unittest.main()
