"""P23 conservative cross-function call summaries and crossing proof."""
from pathlib import Path
import sys
import unittest


class CallEffectsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest
            cls.ir = selfhost_manifest.load_ir_reference()
        finally:
            sys.path.pop(0)

    def parse(self, text):
        return self.ir["ir_parse_text"](text)

    def pure_pair(self):
        return self.parse(
            "func f0 add(s0:int, s1:int) -> int {\n"
            "  slots: s0=int s1=int s2=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s1  ; int\n"
            "  %2 = bin.add %0, %1  ; int\n"
            "  store.slot s2, %2\n"
            "  %3 = load.slot s2  ; int\n"
            "  return %3\n"
            "}\n"
            "func f1 caller(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = const.int 2  ; int\n"
            "  %2 = call.direct f0(%0, %1)  ; int\n"
            "  return %2\n"
            "}\n")

    def test_direct_pure_summary_cache_and_proof(self):
        ir = self.ir
        m = self.pure_pair()
        mgr = ir["AnalysisManager"]()
        own = mgr.ownership(m, 0)
        graph = mgr.direct_calls(m)
        effects = mgr.call_effects(m)
        self.assertEqual(len(effects), 2)
        e = effects[0]
        self.assertEqual(e.callee, 0)
        self.assertIs(e.func, m.funcs[0])
        self.assertEqual(e.has_handlers, 0)
        self.assertEqual((e.resolved, e.signature_ok, e.trusted, e.recursive), (1, 1, 1, 0))
        self.assertEqual(e.effects, 0)
        self.assertEqual(e.slot_reads, [0, 1, 2])
        self.assertEqual(e.slot_writes, [2])
        self.assertEqual((e.reads_slots, e.writes_slots), (1, 1))
        self.assertEqual(e.arg_reads, [0, 1])
        self.assertEqual(e.arg_writes, [])
        self.assertEqual(e.arg_captures, [])
        self.assertEqual((e.reads_global, e.writes_global, e.reads_memory, e.writes_memory), (0, 0, 0, 0))
        self.assertEqual((e.unknown, e.exception, e.allocates, e.capture, e.escape, e.dynamic), (0, 0, 0, 0, 0, 0))
        self.assertIs(mgr.call_effects(m), effects)
        self.assertIs(mgr.ownership(m, 0), own)
        self.assertIs(mgr.direct_calls(m), graph)
        self.assertEqual(len(mgr.references), 2)
        self.assertEqual(len(mgr.calls), 1)
        m.active_analyses.append(mgr)
        try:
            self.assertIs(ir["ir_call_effects"](m), effects)
        finally:
            m.active_analyses.clear()
        self.assertIsNotNone(ir["ir_call_effects"](m))
        call = m.funcs[1].blocks[0].insts[2]
        self.assertTrue(ir["ir_call_preserves_slots"](m, 1, call, effects))
        mgr.invalidate(True)
        fresh = mgr.call_effects(m)
        self.assertIsNot(fresh, effects)
        self.assertTrue(ir["ir_call_preserves_slots"](m, 1, call, fresh))

    def test_handler_priority_flag_zero_slot_type_and_deep_chain(self):
        ir = self.ir
        m = self.pure_pair()
        m.funcs[0].handler_flag = 0
        effects = ir["ir_call_effects"](m)
        self.assertEqual((effects[0].has_handlers, effects[0].trusted), (0, 1))
        self.assertTrue(ir["ir_call_preserves_slots"](m, 1, m.funcs[1].blocks[0].insts[2], effects))
        bodies = {
            "eh": "  eh.begin\n",
            "setjmp": "  %0 = const.int 0  ; int\n  _ = setjmp %0\n",
            "gen": "  %0 = const.int 0  ; int\n  %1 = gen.yield %0, state=0  ; int\n",
        }
        for name, body in bodies.items():
            with self.subTest(case=name):
                mm = self.parse(
                    "func f0 bad(s0:int) -> int {\n"
                    "  slots: s0=int\n"
                    "bb0 (entry):\n" + body +
                    "  %2 = load.slot s0  ; int\n"
                    "  return %2\n"
                    "}\n"
                    "func f1 caller(s0:int) -> int {\n"
                    "  slots: s0=int\n"
                    "bb0 (entry):\n"
                    "  %0 = load.slot s0  ; int\n"
                    "  %1 = call.direct f0(%0)  ; int\n"
                    "  return %1\n"
                    "}\n")
                mm.funcs[0].handler_flag = 0
                ee = ir["ir_call_effects"](mm)
                self.assertEqual((ee[0].has_handlers, ee[0].trusted), (1, 0))
                self.assertFalse(ir["ir_call_preserves_slots"](mm, 1, mm.funcs[1].blocks[0].insts[1], ee))
        mismatch = self.parse(
            "func f0 mismatch(s0:int) -> int {\n"
            "  slots: s0=bool\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; bool\n"
            "  return %0\n"
            "}\n")
        me = ir["ir_call_effects"](mismatch)
        self.assertEqual((me[0].signature_ok, me[0].trusted), (0, 0))
        count = 96
        parts = [
            "func f0 leaf(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  eh.begin\n"
            "  %0 = load.slot s0  ; int\n"
            "  return %0\n"
            "}\n"]
        i = 1
        while i < count:
            parts.append(
                "func f" + str(i) + " step(s0:int) -> int {\n"
                "  slots: s0=int\n"
                "bb0 (entry):\n"
                "  %0 = load.slot s0  ; int\n"
                "  %1 = call.direct f" + str(i - 1) + "(%0)  ; int\n"
                "  return %1\n"
                "}\n")
            i += 1
        chain = self.parse("".join(parts))
        chain.funcs[0].handler_flag = 0
        ce = ir["ir_call_effects"](chain)
        self.assertEqual((ce[0].has_handlers, ce[0].trusted), (1, 0))
        self.assertEqual((ce[count - 1].has_handlers, ce[count - 1].trusted), (0, 0))
        self.assertFalse(ir["ir_call_preserves_slots"](chain, count - 1,
                                                       chain.funcs[count - 1].blocks[0].insts[1], ce))

    def test_cross_module_identity_and_manager_switch(self):
        ir = self.ir
        m1 = self.pure_pair()
        m2 = self.pure_pair()
        e1 = ir["ir_call_effects"](m1)
        self.assertTrue(ir["ir_call_preserves_slots"](m1, 1, m1.funcs[1].blocks[0].insts[2], e1))
        self.assertFalse(ir["ir_call_preserves_slots"](m2, 1, m2.funcs[1].blocks[0].insts[2], e1))
        mgr = ir["AnalysisManager"]()
        a = mgr.call_effects(m1)
        b = mgr.call_effects(m2)
        self.assertIsNot(a, b)
        self.assertIs(b[0].func, m2.funcs[0])
        self.assertTrue(ir["ir_call_preserves_slots"](m2, 1, m2.funcs[1].blocks[0].insts[2], b))
        self.assertFalse(ir["ir_call_preserves_slots"](m1, 1, m1.funcs[1].blocks[0].insts[2], b))
        c = mgr.call_effects(m1)
        self.assertIsNot(c, b)
        self.assertTrue(ir["ir_call_preserves_slots"](m1, 1, m1.funcs[1].blocks[0].insts[2], c))

    def test_multilayer_and_deep_chain(self):
        ir = self.ir
        count = 256
        parts = [
            "func f0 base(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = const.int 1  ; int\n"
            "  %2 = bin.add %0, %1  ; int\n"
            "  return %2\n"
            "}\n"]
        i = 1
        while i < count:
            prev = i - 1
            parts.append(
                "func f" + str(i) + " step(s0:int) -> int {\n"
                "  slots: s0=int\n"
                "bb0 (entry):\n"
                "  %0 = load.slot s0  ; int\n"
                "  %1 = call.direct f" + str(prev) + "(%0)  ; int\n"
                "  return %1\n"
                "}\n")
            i += 1
        m = self.parse("".join(parts))
        effects = ir["ir_call_effects"](m)
        self.assertEqual(len(effects), count)
        i = 0
        while i < count:
            self.assertEqual((effects[i].callee, effects[i].trusted, effects[i].recursive), (i, 1, 0))
            self.assertEqual(effects[i].effects, 0)
            i += 1
        last = m.funcs[count - 1].blocks[0].insts[1]
        self.assertTrue(ir["ir_call_preserves_slots"](m, count - 1, last, effects))

    def test_recursion_wrong_signature_and_unknown_calls(self):
        ir = self.ir
        m = self.parse(
            "func f0 selfrec(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = call.direct f0(%0)  ; int\n"
            "  return %1\n"
            "}\n"
            "func f1 a(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = call.direct f2(%0)  ; int\n"
            "  return %1\n"
            "}\n"
            "func f2 b(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = call.direct f1(%0)  ; int\n"
            "  return %1\n"
            "}\n"
            "func f3 add(s0:int, s1:int) -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s1  ; int\n"
            "  %2 = bin.add %0, %1  ; int\n"
            "  return %2\n"
            "}\n"
            "func f4 wrongarity(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = call.direct f3(%0)  ; int\n"
            "  return %1\n"
            "}\n"
            "func f5 wrongtype(s0:int, s1:bool) -> int {\n"
            "  slots: s0=int s1=bool\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s1  ; bool\n"
            "  %2 = call.direct f3(%0, %1)  ; int\n"
            "  return %2\n"
            "}\n"
            "func f6 ext() -> int {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  %0 = call.extern ext()  ; int\n"
            "  return %0\n"
            "}\n")
        effects = ir["ir_call_effects"](m)
        self.assertEqual(effects[0].recursive, 1)
        self.assertEqual(effects[1].recursive, 1)
        self.assertEqual(effects[2].recursive, 1)
        self.assertEqual((effects[0].trusted, effects[1].trusted, effects[2].trusted), (0, 0, 0))
        self.assertEqual((effects[4].trusted, effects[4].unknown), (0, 1))
        self.assertEqual((effects[5].trusted, effects[5].unknown), (0, 1))
        self.assertEqual((effects[6].trusted, effects[6].unknown, effects[6].exception), (0, 1, 1))
        self.assertGreaterEqual(effects[6].allocates, 1)
        self.assertGreaterEqual(effects[6].capture, 1)
        self.assertGreaterEqual(effects[6].escape, 1)
        self.assertFalse(ir["ir_call_preserves_slots"](m, 0, m.funcs[0].blocks[0].insts[1], effects))
        self.assertFalse(ir["ir_call_preserves_slots"](m, 4, m.funcs[4].blocks[0].insts[1], effects))
        self.assertFalse(ir["ir_call_preserves_slots"](m, 5, m.funcs[5].blocks[0].insts[2], effects))
        self.assertFalse(ir["ir_call_preserves_slots"](m, 6, m.funcs[6].blocks[0].insts[0], effects))

    def test_argument_propagation_and_external_effects(self):
        ir = self.ir
        m = self.parse(
            "; globals: 1\n"
            "global g0 x : int\n"
            "func f0 wr(s0:list[int]) -> None {\n"
            "  slots: s0=list[int]\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; list[int]\n"
            "  %1 = mov %0  ; list[int]\n"
            "  %2 = const.int 0  ; int\n"
            "  index.set.unchecked %1[%2] = %2\n"
            "  return none\n"
            "}\n"
            "func f1 cap(s0:list[int]) -> list[int] {\n"
            "  slots: s0=list[int]\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; list[int]\n"
            "  return %0\n"
            "}\n"
            "func f2 globalread() -> int {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  %0 = load.global g0  ; int\n"
            "  return %0\n"
            "}\n"
            "func f3 globalwrite() -> None {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.global g0, %0\n"
            "  return none\n"
            "}\n"
            "func f4 unk() -> int {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  %0 = call.rt pa_undeclared()  ; int\n"
            "  return %0\n"
            "}\n"
            "func f5 addr() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = slot.addr s0  ; ptr\n"
            "  %1 = const.int 1  ; int\n"
            "  return %1\n"
            "}\n"
            "func f6 callwr(s0:list[int]) -> None {\n"
            "  slots: s0=list[int]\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; list[int]\n"
            "  _ = call.direct f0(%0)  ; None\n"
            "  return none\n"
            "}\n")
        effects = ir["ir_call_effects"](m)
        self.assertEqual(effects[0].arg_writes, [0])
        self.assertEqual(effects[0].arg_captures, [])
        self.assertEqual(effects[0].writes_memory, 1)
        self.assertEqual(effects[0].trusted, 0)
        self.assertEqual(effects[1].arg_captures, [0])
        self.assertEqual((effects[1].capture, effects[1].escape), (1, 1))
        self.assertEqual(effects[1].trusted, 0)
        self.assertEqual(effects[2].global_reads, [0])
        self.assertEqual((effects[2].reads_global, effects[2].trusted), (1, 0))
        self.assertTrue((effects[2].effects & ir["IR_EFFECT_GLOBAL_READ"]) != 0)
        self.assertEqual(effects[3].global_writes, [0])
        self.assertEqual((effects[3].writes_global, effects[3].trusted), (1, 0))
        self.assertTrue((effects[3].effects & ir["IR_EFFECT_GLOBAL_WRITE"]) != 0)
        self.assertEqual((effects[4].unknown, effects[4].exception, effects[4].allocates, effects[4].capture, effects[4].escape, effects[4].trusted), (1, 1, 1, 1, 1, 0))
        self.assertEqual((effects[5].escape, effects[5].capture, effects[5].trusted), (1, 1, 0))
        self.assertFalse(ir["ir_call_preserves_slots"](m, 6, m.funcs[6].blocks[0].insts[1], effects))
        unk = self.parse(
            "func f0 unkparam(s0:unknown) -> None {\n"
            "  slots: s0=unknown\n"
            "bb0 (entry):\n"
            "  return none\n"
            "}\n")
        ue = ir["ir_call_effects"](unk)
        self.assertEqual((ue[0].signature_ok, ue[0].trusted), (0, 0))

    def test_call_site_flags_and_dynamic_cmp(self):
        ir = self.ir
        m = self.pure_pair()
        effects = ir["ir_call_effects"](m)
        call = m.funcs[1].blocks[0].insts[2]
        self.assertTrue(ir["ir_call_preserves_slots"](m, 1, call, effects))
        call.rw_slot = 0
        self.assertFalse(ir["ir_call_preserves_slots"](m, 1, call, effects))
        call.rw_slot = -1
        call.guarded_index = 1
        self.assertFalse(ir["ir_call_preserves_slots"](m, 1, call, effects))
        call.guarded_index = 0
        self.assertTrue(ir["ir_call_preserves_slots"](m, 1, call, effects))
        marked = self.pure_pair()
        call2 = marked.funcs[1].blocks[0].insts[2]
        call2.rw_slot = 0
        marked_effects = ir["ir_call_effects"](marked)
        self.assertEqual(marked_effects[1].slot_writes, [0])
        self.assertEqual((marked_effects[1].unknown, marked_effects[1].trusted), (1, 0))
        marked2 = self.pure_pair()
        call3 = marked2.funcs[1].blocks[0].insts[2]
        call3.guarded_index = 1
        guarded_effects = ir["ir_call_effects"](marked2)
        self.assertEqual((guarded_effects[1].unknown, guarded_effects[1].dynamic, guarded_effects[1].trusted), (1, 1, 0))
        bad = self.parse(
            "; globals: 1\n"
            "global g0 s : str\n"
            "func f0 dyn(s0:int) -> bool {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.global g0  ; str\n"
            "  %1 = load.global g0  ; str\n"
            "  %2 = cmp.eq %0, %1  ; bool\n"
            "  return %2\n"
            "}\n"
            "func f1 scalar(s0:int, s1:int) -> bool {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s1  ; int\n"
            "  %2 = cmp.eq %0, %1  ; bool\n"
            "  return %2\n"
            "}\n")
        be = ir["ir_call_effects"](bad)
        self.assertEqual(be[0].signature_ok, 1)
        self.assertEqual((be[0].trusted, be[0].dynamic, be[0].unknown), (0, 1, 1))
        self.assertTrue((be[0].effects & ir["IR_EFFECT_DYNAMIC"]) != 0)
        self.assertEqual((be[1].trusted, be[1].dynamic, be[1].effects), (1, 0, 0))


if __name__ == "__main__":
    unittest.main()
