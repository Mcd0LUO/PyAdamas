"""P27 local unescaped object scalar replacement regressions."""
from pathlib import Path
import os
import sys
import tempfile
import unittest


class LocalEscapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest
            cls.ir = selfhost_manifest.load_ir_reference((
                "opt_fold.py", "opt_sccp.py", "opt_gvn.py", "opt_dse.py",
                "opt_escape.py", "opt_escape_local.py", "opt_registry.py", "opt_pipe.py"))
        finally:
            sys.path.pop(0)
        cls.ir["os"] = os
        cls.ir["sys"] = sys

    def parse(self, text):
        return self.ir["ir_parse_text"](text)

    def run_escape(self, text, class_tys=None):
        m = self.parse(text)
        if class_tys is not None:
            m.class_field_tys = class_tys
        self.ir["verify_pass_ir"](m, "before escape")
        ret = self.ir["opt_pass_escape"](m)
        self.ir["verify_pass_ir"](m, "after escape")
        return m, ret

    def local_ir(self):
        return (
            "class c0 Point (2 fields, vtable: f1)\n"
            "\n"
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int s1=Point\n"
            "bb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n"
            "  _ = call.rt pa_rc_temp(%0)\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = const.int 1  ; int\n"
            "  %3 = bin.add %1, %2  ; int\n"
            "  field.set %0+8 = %1\n"
            "  field.set %0+16 = %3\n"
            "  %4 = const.none  ; None\n"
            "  _ = call.rt pa_rc_temp_take(%0)\n"
            "  %5 = load.slot s1  ; Point\n"
            "  store.slot s1, %0\n"
            "  _ = call.rt pa_rc_dec(%5)\n"
            "  %6 = load.slot s1  ; Point\n"
            "  %7 = field.get %6+8  ; int\n"
            "  %8 = load.slot s1  ; Point\n"
            "  %9 = field.get %8+16  ; int\n"
            "  %10 = bin.add %7, %9  ; int\n"
            "  %11 = load.slot s1  ; Point\n"
            "  _ = call.rt pa_rc_dec(%11)\n"
            "  %12 = const.int 0  ; int\n"
            "  store.slot s1, %12\n"
            "  return %10\n"
            "}\n"
            "\n"
            "func f1 Point___init___1(s0:Point, s1:int, s2:int) -> None {\n"
            "  slots: s0=Point s1=int s2=int\n"
            "bb0 (entry):\n"
            "  %3 = load.slot s1  ; int\n"
            "  %4 = load.slot s0  ; Point\n"
            "  field.set %4+8 = %3\n"
            "  %6 = load.slot s2  ; int\n"
            "  %7 = load.slot s0  ; Point\n"
            "  field.set %7+16 = %6\n"
            "  return none\n"
            "}\n"
            "\n"
            "func f2 sink(s0:Point) -> None {\n"
            "  slots: s0=Point\n"
            "bb0 (entry):\n"
            "  return none\n"
            "}\n")

    def branch_ir(self):
        return (
            "class c0 Point (2 fields, vtable: f1)\n"
            "\n"
            "func f0 sample(s0:int, s1:bool) -> int {\n"
            "  slots: s0=int s1=bool s2=Point\n"
            "bb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n"
            "  _ = call.rt pa_rc_temp(%0)\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = const.int 1  ; int\n"
            "  %3 = bin.add %1, %2  ; int\n"
            "  field.set %0+8 = %1\n"
            "  field.set %0+16 = %3\n"
            "  %4 = const.none  ; None\n"
            "  _ = call.rt pa_rc_temp_take(%0)\n"
            "  %5 = load.slot s2  ; Point\n"
            "  store.slot s2, %0\n"
            "  _ = call.rt pa_rc_dec(%5)\n"
            "  %6 = load.slot s1  ; bool\n"
            "  branch %6, bb2, bb1\n"
            "bb1 (if.end):\n"
            "  %10 = load.slot s2  ; Point\n"
            "  %11 = field.get %10+16  ; int\n"
            "  %12 = load.slot s2  ; Point\n"
            "  _ = call.rt pa_rc_dec(%12)\n"
            "  %13 = const.int 0  ; int\n"
            "  store.slot s2, %13\n"
            "  return %11\n"
            "bb2 (if.then):\n"
            "  %7 = load.slot s2  ; Point\n"
            "  %8 = field.get %7+8  ; int\n"
            "  %9 = load.slot s2  ; Point\n"
            "  _ = call.rt pa_rc_dec(%9)\n"
            "  %14 = const.int 0  ; int\n"
            "  store.slot s2, %14\n"
            "  return %8\n"
            "}\n"
            "\n"
            "func f1 Point___init___1(s0:Point, s1:int, s2:int) -> None {\n"
            "  slots: s0=Point s1=int s2=int\n"
            "bb0 (entry):\n"
            "  %3 = load.slot s1  ; int\n"
            "  %4 = load.slot s0  ; Point\n"
            "  field.set %4+8 = %3\n"
            "  %6 = load.slot s2  ; int\n"
            "  %7 = load.slot s0  ; Point\n"
            "  field.set %7+16 = %6\n"
            "  return none\n"
            "}\n")

    def side_setup_ir(self):
        return (
            "class c0 Point (2 fields, vtable: f1)\n"
            "\n"
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int s1=Point\n"
            "bb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n"
            "  _ = call.rt pa_rc_temp(%0)\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %13 = call.rt pa_rc_mark()  ; int\n"
            "  _ = call.rt pa_print_i64(%13)\n"
            "  _ = call.rt pa_rc_cleanup(%13)\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = const.int 1  ; int\n"
            "  %3 = bin.add %1, %2  ; int\n"
            "  field.set %0+8 = %1\n"
            "  field.set %0+16 = %3\n"
            "  %4 = const.none  ; None\n"
            "  _ = call.rt pa_rc_temp_take(%0)\n"
            "  %5 = load.slot s1  ; Point\n"
            "  store.slot s1, %0\n"
            "  _ = call.rt pa_rc_dec(%5)\n"
            "  %6 = load.slot s1  ; Point\n"
            "  %7 = field.get %6+8  ; int\n"
            "  %8 = load.slot s1  ; Point\n"
            "  %9 = field.get %8+16  ; int\n"
            "  %10 = bin.add %7, %9  ; int\n"
            "  %11 = load.slot s1  ; Point\n"
            "  _ = call.rt pa_rc_dec(%11)\n"
            "  %12 = const.int 0  ; int\n"
            "  store.slot s1, %12\n"
            "  return %10\n"
            "}\n"
            "\n"
            "func f1 Point___init___1(s0:Point, s1:int, s2:int) -> None {\n"
            "  slots: s0=Point s1=int s2=int\n"
            "bb0 (entry):\n"
            "  %3 = load.slot s1  ; int\n"
            "  %4 = load.slot s0  ; Point\n"
            "  field.set %4+8 = %3\n"
            "  %6 = load.slot s2  ; int\n"
            "  %7 = load.slot s0  ; Point\n"
            "  field.set %7+16 = %6\n"
            "  return none\n"
            "}\n")

    def test_local_object_scalar_replacement_and_report(self):
        m, ret = self.run_escape(self.local_ir(), class_tys=[["int", "int"]])
        self.assertEqual(ret, [0, 0, 1])
        self.assertEqual(m.stats.escape, [0, 0, 1])
        self.assertEqual(m.stats.escape_objects, 1)
        insts = m.funcs[0].blocks[0].insts
        self.assertFalse(any(i.op == "obj.new" for i in insts))
        self.assertFalse(any(i.op == "field.set" for i in insts))
        self.assertFalse(any(i.op == "field.get" for i in insts))
        self.assertEqual(sum(1 for i in insts if i.op == "store.slot"), 1)
        self.assertEqual(sum(1 for i in insts if i.op == "call.rt" and i.operands.symbol == "pa_rc_dec"), 1)
        self.assertEqual(sum(1 for i in insts if i.op == "mov"), 2)
        self.assertTrue(any(i.op == "bin.add" for i in insts))
        self.assertIn("opt=escape lists=0 tuples=0 changed_funcs=1 objects=1",
                      self.ir["opt_report"]("escape", m.stats))

    def test_local_object_branch_and_side_effect_setup(self):
        mb, ret = self.run_escape(self.branch_ir(), class_tys=[["int", "int"]])
        self.assertEqual(ret, [0, 0, 1])
        self.assertEqual(mb.stats.escape_objects, 1)
        self.assertFalse(any(i.op == "obj.new" for i in mb.funcs[0].blocks[0].insts))
        self.assertEqual(sum(1 for i in mb.funcs[0].blocks[0].insts if i.op == "call.rt" and i.operands.symbol == "pa_rc_dec"), 1)
        self.assertEqual(sum(1 for i in mb.funcs[0].blocks[1].insts if i.op == "store.slot"), 1)
        self.assertEqual(sum(1 for i in mb.funcs[0].blocks[2].insts if i.op == "store.slot"), 1)
        ms, ret2 = self.run_escape(self.side_setup_ir(), class_tys=[["int", "int"]])
        self.assertEqual(ret2, [0, 0, 1])
        self.assertEqual(ms.stats.escape_objects, 1)
        self.assertFalse(any(i.op == "obj.new" for i in ms.funcs[0].blocks[0].insts))
        self.assertTrue(any(i.op == "call.rt" and i.operands.symbol == "pa_rc_cleanup" for i in ms.funcs[0].blocks[1].insts))
        self.assertTrue(any(i.op == "call.rt" and i.operands.symbol == "pa_print_i64" for i in ms.funcs[0].blocks[1].insts))

    def test_local_object_cache_invalidation_and_pressure(self):
        text = self.local_ir()
        m = self.parse(text)
        m.class_field_tys = [["int", "int"]]
        mgr = self.ir["AnalysisManager"]()
        m.active_analyses.append(mgr)
        mgr.ownership(m, 0)
        fa = mgr.function(m.funcs[0])
        fa.use_def()
        fa.slots()
        fa.flow([])
        ret = self.ir["opt_pass_escape"](m)
        self.assertEqual(ret, [0, 0, 1])
        self.assertEqual(m.stats.escape_objects, 1)
        self.assertEqual(len(mgr.references), 0)
        self.assertEqual(len(fa.definitions), 0)
        self.assertEqual(len(fa.flows), 1)
        # One local object with many repeated scalar projections.
        n = 64
        lines = [
            "class c0 Point (2 fields, vtable: f1)", "",
            "func f0 sample(s0:int) -> int {",
            "  slots: s0=int s1=Point", "bb0 (entry):",
            "  %0 = obj.new c0  ; Point",
            "  _ = call.rt pa_rc_temp(%0)",
            "  %1 = load.slot s0  ; int",
            "  %2 = const.int 1  ; int",
            "  %3 = bin.add %1, %2  ; int",
            "  field.set %0+8 = %1",
            "  field.set %0+16 = %3",
            "  %4 = const.none  ; None",
            "  _ = call.rt pa_rc_temp_take(%0)",
            "  %5 = load.slot s1  ; Point",
            "  store.slot s1, %0",
            "  _ = call.rt pa_rc_dec(%5)",
            "  %6 = const.int 0  ; int",
        ]
        next_v = 7
        acc = 6
        k = 0
        while k < n:
            ld = next_v
            gt = next_v + 1
            nx = next_v + 2
            lines.append("  %" + str(ld) + " = load.slot s1  ; Point")
            lines.append("  %" + str(gt) + " = field.get %" + str(ld) + "+8  ; int")
            lines.append("  %" + str(nx) + " = bin.add %" + str(acc) + ", %" + str(gt) + "  ; int")
            acc = nx
            next_v += 3
            k += 1
        fin = next_v
        zero = next_v + 1
        lines.append("  %" + str(fin) + " = load.slot s1  ; Point")
        lines.append("  _ = call.rt pa_rc_dec(%" + str(fin) + ")")
        lines.append("  %" + str(zero) + " = const.int 0  ; int")
        lines.append("  store.slot s1, %" + str(zero))
        lines.append("  return %" + str(acc))
        lines.append("}")
        lines.append("")
        lines.append("func f1 Point___init___1(s0:Point, s1:int, s2:int) -> None {")
        lines.append("  slots: s0=Point s1=int s2=int")
        lines.append("bb0 (entry):")
        lines.append("  %3 = load.slot s1  ; int")
        lines.append("  %4 = load.slot s0  ; Point")
        lines.append("  field.set %4+8 = %3")
        lines.append("  %6 = load.slot s2  ; int")
        lines.append("  %7 = load.slot s0  ; Point")
        lines.append("  field.set %7+16 = %6")
        lines.append("  return none")
        lines.append("}")
        mp, retp = self.run_escape("\n".join(lines) + "\n", class_tys=[["int", "int"]])
        self.assertEqual(retp, [0, 0, 1])
        self.assertEqual(mp.stats.escape_objects, 1)
        self.assertFalse(any(i.op == "field.get" for i in mp.funcs[0].blocks[0].insts))

    def test_local_object_rejects_alias_reassignment_unknown_call_and_rc(self):
        base = self.local_ir()
        variants = {
            "alias": base.replace(
                "  store.slot s1, %0\n",
                "  store.slot s1, %0\n  %13 = slot.addr s1  ; ptr\n"),
            "reassign": base.replace(
                "  store.slot s1, %0\n",
                "  store.slot s1, %0\n  store.slot s1, %0\n"),
            "unknown-call": base.replace(
                "  store.slot s1, %0\n",
                "  store.slot s1, %0\n  %13 = load.slot s1  ; Point\n  _ = call.direct f2(%13)\n"),
            "extra-rc": base.replace(
                "  _ = call.rt pa_rc_temp(%0)\n",
                "  _ = call.rt pa_rc_temp(%0)\n  _ = call.rt pa_rc_inc(%0)\n"),
            "missing-take": base.replace("  _ = call.rt pa_rc_temp_take(%0)\n", ""),
            "missing-final-dec": base.replace("  _ = call.rt pa_rc_dec(%11)\n", ""),
            "missing-clear": base.replace("  store.slot s1, %12\n", ""),
            "cleanup-before-temp": base.replace(
                "  %0 = obj.new c0  ; Point\n",
                "  %13 = call.rt pa_rc_mark()  ; int\n  %0 = obj.new c0  ; Point\n").replace(
                "  _ = call.rt pa_rc_temp(%0)\n",
                "  _ = call.rt pa_rc_temp(%0)\n  _ = call.rt pa_rc_cleanup(%13)\n"),
        }
        for name, text in variants.items():
            with self.subTest(variant=name):
                m, _ = self.run_escape(text, class_tys=[["int", "int"]])
                self.assertEqual(m.stats.escape_objects, 0)
                self.assertTrue(any(i.op == "obj.new" for i in m.funcs[0].blocks[0].insts))

    def test_local_object_rejects_guards_eh_and_class_metadata(self):
        base = self.local_ir()
        for field, value in (("rw_slot", 0), ("guarded_index", 1)):
            with self.subTest(field=field):
                m = self.parse(base)
                m.class_field_tys = [["int", "int"]]
                for ins in m.funcs[0].blocks[0].insts:
                    if ins.op == "field.get":
                        setattr(ins, field, value)
                        break
                self.ir["opt_pass_escape"](m)
                self.assertEqual(m.stats.escape_objects, 0)
        eh = base.replace("  return %10\n", "  eh.begin\n  return %10\n")
        m2, _ = self.run_escape(eh, class_tys=[["int", "int"]])
        self.assertEqual(m2.stats.escape_objects, 0)
        m3, _ = self.run_escape(base, class_tys=[["int", "str"]])
        self.assertEqual(m3.stats.escape_objects, 0)
        m4, _ = self.run_escape(base)
        self.assertEqual(m4.stats.escape_objects, 0)

    def test_local_object_rejects_review_edges(self):
        base = self.local_ir()
        # rw_slot naming the object slot on an unrelated instruction.
        m = self.parse(base)
        m.class_field_tys = [["int", "int"]]
        for ins in m.funcs[0].blocks[0].insts:
            if ins.op == "const.int":
                ins.rw_slot = 1
                break
        self.ir["opt_pass_escape"](m)
        self.assertEqual(m.stats.escape_objects, 0)
        # A load whose type is not the exact slot type.
        m2 = self.parse(base)
        m2.class_field_tys = [["int", "int"]]
        for ins in m2.funcs[0].blocks[0].insts:
            if ins.op == "load.slot" and ins.operands.slot == 1:
                ins.typ = "bool"
                break
        self.ir["opt_pass_escape"](m2)
        self.assertEqual(m2.stats.escape_objects, 0)
        # A dec between a field load and its field.get.
        interval = base.replace(
            "  %6 = load.slot s1  ; Point\n  %7 = field.get %6+8  ; int\n",
            "  %6 = load.slot s1  ; Point\n  %13 = const.int 0  ; int\n"
            "  _ = call.rt pa_rc_dec(%13)\n  %7 = field.get %6+8  ; int\n")
        m3, _ = self.run_escape(interval, class_tys=[["int", "int"]])
        self.assertEqual(m3.stats.escape_objects, 0)
        # Bare clear after the object store, then a projection in a later
        # block, then the paired cleanup: the bare clear is not yet proven
        # paired and must not license replacement.
        bare = base.replace(
            "  %6 = load.slot s1  ; Point\n"
            "  %7 = field.get %6+8  ; int\n"
            "  %8 = load.slot s1  ; Point\n"
            "  %9 = field.get %8+16  ; int\n"
            "  %10 = bin.add %7, %9  ; int\n"
            "  %11 = load.slot s1  ; Point\n"
            "  _ = call.rt pa_rc_dec(%11)\n"
            "  %12 = const.int 0  ; int\n"
            "  store.slot s1, %12\n"
            "  return %10\n",
            "  %13 = const.int 0  ; int\n"
            "  store.slot s1, %13\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %6 = load.slot s1  ; Point\n"
            "  %7 = field.get %6+8  ; int\n"
            "  %8 = load.slot s1  ; Point\n"
            "  %9 = field.get %8+16  ; int\n"
            "  %10 = bin.add %7, %9  ; int\n"
            "  %11 = load.slot s1  ; Point\n"
            "  _ = call.rt pa_rc_dec(%11)\n"
            "  %12 = const.int 0  ; int\n"
            "  store.slot s1, %12\n"
            "  return %10\n")
        m4, _ = self.run_escape(bare, class_tys=[["int", "int"]])
        self.assertEqual(m4.stats.escape_objects, 0)
        # Irreducible CFG (no natural-loop header) must also be rejected.
        irr = (
            "class c0 Point (2 fields, vtable: f1)\n\n"
            "func f0 sample(s0:bool) -> int {\n"
            "  slots: s0=bool s1=Point\n"
            "bb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n"
            "  _ = call.rt pa_rc_temp(%0)\n"
            "  %1 = const.int 1  ; int\n"
            "  field.set %0+8 = %1\n"
            "  field.set %0+16 = %1\n"
            "  %2 = const.none  ; None\n"
            "  _ = call.rt pa_rc_temp_take(%0)\n"
            "  %3 = load.slot s1  ; Point\n"
            "  store.slot s1, %0\n"
            "  _ = call.rt pa_rc_dec(%3)\n"
            "  %4 = load.slot s1  ; Point\n"
            "  %5 = field.get %4+8  ; int\n"
            "  %6 = load.slot s1  ; Point\n"
            "  _ = call.rt pa_rc_dec(%6)\n"
            "  %7 = const.int 0  ; int\n"
            "  store.slot s1, %7\n"
            "  %8 = load.slot s0  ; bool\n"
            "  branch %8, bb1, bb2\n"
            "bb1 (left):\n"
            "  jump bb2\n"
            "bb2 (right):\n"
            "  branch %8, bb1, bb3\n"
            "bb3 (exit):\n"
            "  return %5\n"
            "}\n\n"
            "func f1 Point___init___1(s0:Point, s1:int, s2:int) -> None {\n"
            "  slots: s0=Point s1=int s2=int\n"
            "bb0 (entry):\n"
            "  %3 = load.slot s1  ; int\n"
            "  %4 = load.slot s0  ; Point\n"
            "  field.set %4+8 = %3\n"
            "  %6 = load.slot s2  ; int\n"
            "  %7 = load.slot s0  ; Point\n"
            "  field.set %7+16 = %6\n"
            "  return none\n"
            "}\n")
        m5, _ = self.run_escape(irr, class_tys=[["int", "int"]])
        self.assertEqual(m5.stats.escape_objects, 0)

    def lower_source(self, source, name):
        tools = str(Path(__file__).resolve().parents[1] / "tools")
        sys.path.insert(0, tools)
        try:
            import pc_irfast_check
            ns = pc_irfast_check.load_ns()
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / (name + ".py")
            path.write_text(source)
            mod = ns["parse_source"](source)
            ns["desugar_module"](mod, 0)
            options = ns["LowerOptions"]()
            options.win64 = False
            options.level = 0
            prepared = ns["lower_prepare_module"](
                mod, str(path), 0, [], ns["ModuleIdentity"](""), options,
                ns["EmissionPolicy"](False))
            state = (*prepared, mod.kids)
            ns["lower_finish_module"](*state)
            ir = ns["irf_opt_input"](state[0])
            ns["ir_apply_opt_meta"](ir, state[0].facts, state[0].str_bytes)
        return ns, ir

    def test_real_lower_local_object_positive_and_negative(self):
        base = (
            "class Point:\n"
            "    def __init__(self, x: int, y: int) -> None:\n"
            "        self.x = x\n"
            "        self.y = y\n\n")
        positives = {
            "plain": base + "def hot(x: int) -> int:\n    p: Point = Point(x, x + 1)\n    return p.x + p.y\nprint(hot(3))\n",
            "repeat": base + "def hot(x: int) -> int:\n    p: Point = Point(x, x + 1)\n    return p.x + p.x + p.y\nprint(hot(3))\n",
            "branch": base + "def hot(x: int, flag: bool) -> int:\n    p: Point = Point(x, x + 1)\n    if flag:\n        return p.x\n    return p.y\nprint(hot(3, True), hot(3, False))\n",
            "side": "def side(v: int) -> int:\n    print(\"side\", v)\n    return v\n\n" + base +
                    "def hot(x: int) -> int:\n    p: Point = Point(side(x), x + 1)\n    return p.x + p.y\nprint(hot(3))\n",
        }
        for name, source in positives.items():
            with self.subTest(case=name):
                ns, ir = self.lower_source(source, name)
                ns["opt_run_chain"](ir, "fold,inline")
                before = ns["ir_emit_text"](ir)
                ns["opt_run_chain"](ir, "escape")
                after = ns["ir_emit_text"](ir)
                self.assertGreaterEqual(ir.stats.escape_objects, 1)
                self.assertLess(after.count("obj.new"), before.count("obj.new"))
        negatives = {
            "reassign": base + "def hot(x: int) -> int:\n    p: Point = Point(x, x + 1)\n    p = Point(x + 2, x + 3)\n    return p.x + p.y\nprint(hot(3))\n",
            "alias": base + "def hot(x: int) -> int:\n    p: Point = Point(x, x + 1)\n    q: Point = p\n    return q.x\nprint(hot(3))\n",
            "loop": base + "def hot(x: int) -> int:\n    p: Point = Point(x, x + 1)\n    while x > 0:\n        x = x - 1\n    return p.x + p.y\nprint(hot(3))\n",
        }
        for name, source in negatives.items():
            with self.subTest(case=name):
                ns, ir = self.lower_source(source, name)
                ns["opt_run_chain"](ir, "fold,inline")
                before = ns["ir_emit_text"](ir)
                ns["opt_run_chain"](ir, "escape")
                after = ns["ir_emit_text"](ir)
                self.assertEqual(ir.stats.escape_objects, 0)
                self.assertEqual(after.count("obj.new"), before.count("obj.new"))

    def test_real_lower_full_o3_local_object(self):
        source = (
            "class Point:\n"
            "    def __init__(self, x: int, y: int) -> None:\n"
            "        self.x = x\n"
            "        self.y = y\n\n"
            "def hot(x: int) -> int:\n"
            "    p: Point = Point(x, x + 1)\n"
            "    return p.x + p.x + p.y\n"
            "print(hot(3))\n")
        ns, ir = self.lower_source(source, "full_o3_local")
        before = ns["ir_emit_text"](ir)
        self.assertIn("obj.new", before)
        old = os.environ.pop("PYADAMAS_SCALAR_SSA", None)
        try:
            ns["opt_run_module"](ir, "pipe3", False, True)
        finally:
            if old is not None:
                os.environ["PYADAMAS_SCALAR_SSA"] = old
        after = ns["ir_emit_text"](ir)
        self.assertEqual(ir.stats.passes_run, 33)
        self.assertGreaterEqual(ir.stats.escape_objects, 1)
        self.assertLess(after.count("obj.new"), before.count("obj.new"))
        self.assertRegex(ns["opt_report"]("pipe3", ir.stats), r"opt=escape .*objects=[1-9][0-9]*")


if __name__ == "__main__":
    unittest.main()
