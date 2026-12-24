"""Targeted escape/object-elimination regressions on real IR."""
from pathlib import Path
import os
import sys
import tempfile
import unittest


class EscapeTests(unittest.TestCase):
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

    def run_opt(self, text, name="escape", class_tys=None):
        mod = self.parse(text)
        if class_tys is not None:
            mod.class_field_tys = class_tys
        self.ir["verify_pass_ir"](mod, "before " + name)
        ret = self.ir["opt_run_module"](mod, name, False, False)
        self.ir["verify_pass_ir"](mod, "after " + name)
        return mod, ret

    def list_projection_ir(self):
        return (
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = call.rt pa_rc_mark()  ; int\n"
            "  %1 = call.rt pa_rc_mark()  ; int\n"
            "  %2 = load.slot s0  ; int\n"
            "  %3 = load.slot s0  ; int\n"
            "  %4 = const.int 1  ; int\n"
            "  %5 = bin.add %3, %4  ; int\n"
            "  %6 = load.slot s0  ; int\n"
            "  %7 = const.int 2  ; int\n"
            "  %8 = bin.add %6, %7  ; int\n"
            "  %9 = list.new{%2, %5, %8}  ; list[int]\n"
            "  _ = call.rt pa_rc_temp(%9)\n"
            "  %10 = const.int 1  ; int\n"
            "  %11 = index.get %9[%10]  ; int\n"
            "  _ = call.rt pa_rc_cleanup(%0)\n"
            "  return %11\n"
            "}\n")

    def point_ir(self):
        return (
            "class c0 Point (2 fields, vtable: f1)\n"
            "\n"
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = call.rt pa_rc_mark()  ; int\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = const.int 1  ; int\n"
            "  %3 = bin.add %1, %2  ; int\n"
            "  %4 = obj.new c0  ; Point\n"
            "  _ = call.rt pa_rc_temp(%4)\n"
            "  field.set %4+8 = %1\n"
            "  field.set %4+16 = %3\n"
            "  %5 = const.none  ; None\n"
            "  %6 = field.get %4+8  ; int\n"
            "  _ = call.rt pa_rc_temp_take(%4)\n"
            "  _ = call.rt pa_rc_dec(%4)\n"
            "  _ = call.rt pa_rc_cleanup(%0)\n"
            "  return %6\n"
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

    def test_eliminates_direct_temporary_object_and_preserves_args(self):
        mod, ret = self.run_opt(self.point_ir(), class_tys=[["int", "int"]])
        self.assertFalse(ret)
        self.assertEqual(mod.stats.escape, [0, 0, 1])
        self.assertEqual(mod.stats.escape_objects, 1)
        insts = mod.funcs[0].blocks[0].insts
        self.assertFalse(any(i.op == "obj.new" for i in insts))
        self.assertFalse(any(i.op == "field.set" for i in insts))
        self.assertFalse(any(i.op == "field.get" for i in insts))
        self.assertFalse(any(i.op == "call.rt" and i.operands.symbol == "pa_rc_temp" for i in insts))
        self.assertFalse(any(i.op == "call.rt" and i.operands.symbol == "pa_rc_temp_take" for i in insts))
        self.assertFalse(any(i.op == "call.rt" and i.operands.symbol == "pa_rc_dec" for i in insts))
        self.assertTrue(any(i.op == "bin.add" for i in insts))
        moves = [i for i in insts if i.op == "mov"]
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0].uses, [1])
        self.assertIn("opt=escape lists=0 tuples=0 changed_funcs=1 objects=1",
                      self.ir["opt_report"]("escape", mod.stats))

    def test_object_requires_metadata_and_strict_rc_order(self):
        mod, _ = self.run_opt(self.point_ir())
        self.assertEqual(mod.stats.escape_objects, 0)
        self.assertTrue(any(i.op == "obj.new" for i in mod.funcs[0].blocks[0].insts))
        variants = [
            ("missing-temp", self.point_ir().replace("  _ = call.rt pa_rc_temp(%4)\n", "")),
            ("missing-take", self.point_ir().replace("  _ = call.rt pa_rc_temp_take(%4)\n", "")),
            ("missing-dec", self.point_ir().replace("  _ = call.rt pa_rc_dec(%4)\n", "")),
            ("take-before-get", self.point_ir().replace(
                "  %6 = field.get %4+8  ; int\n  _ = call.rt pa_rc_temp_take(%4)\n",
                "  _ = call.rt pa_rc_temp_take(%4)\n  %6 = field.get %4+8  ; int\n")),
            ("cleanup-between", self.point_ir().replace(
                "  _ = call.rt pa_rc_temp(%4)\n",
                "  _ = call.rt pa_rc_temp(%4)\n  _ = call.rt pa_rc_cleanup(%0)\n")),
            ("extra-inc", self.point_ir().replace(
                "  _ = call.rt pa_rc_temp(%4)\n",
                "  _ = call.rt pa_rc_temp(%4)\n  _ = call.rt pa_rc_inc(%4)\n")),
            ("missing-field-set", self.point_ir().replace("  field.set %4+16 = %3\n", "")),
            ("field-type-mismatch", self.point_ir().replace(
                "  %6 = field.get %4+8  ; int\n",
                "  %6 = field.get %4+8  ; bool\n")),
        ]
        for name, text in variants:
            with self.subTest(variant=name):
                mod2, _ = self.run_opt(text, class_tys=[["int", "int"]])
                self.assertEqual(mod2.stats.escape_objects, 0)
                self.assertTrue(any(i.op == "obj.new" for i in mod2.funcs[0].blocks[0].insts))

    def test_object_rejects_guarded_observer_flags(self):
        for field in ("rw_slot", "guarded_index"):
            with self.subTest(field=field):
                mod = self.parse(self.point_ir())
                mod.class_field_tys = [["int", "int"]]
                observer = [i for i in mod.funcs[0].blocks[0].insts if i.op == "field.get"][0]
                if field == "rw_slot":
                    observer.rw_slot = 0
                else:
                    observer.guarded_index = 1
                self.ir["opt_pass_escape"](mod)
                self.assertEqual(mod.stats.escape_objects, 0)
                self.assertTrue(any(i.op == "obj.new" for i in mod.funcs[0].blocks[0].insts))

    def test_object_cache_invalidation_and_three_value_return(self):
        mod = self.parse(self.point_ir())
        mod.class_field_tys = [["int", "int"]]
        mgr = self.ir["AnalysisManager"]()
        mod.active_analyses.append(mgr)
        mgr.ownership(mod, 0)
        fa = mgr.function(mod.funcs[0])
        fa.use_def()
        fa.slots()
        fa.flow([])
        self.assertEqual(len(mgr.references), len(mod.funcs))
        ret = self.ir["opt_pass_escape"](mod)
        self.assertEqual(ret, [0, 0, 1])
        self.assertEqual(mod.stats.escape_objects, 1)
        self.assertEqual(len(mgr.references), 0)
        self.assertEqual(len(fa.definitions), 0)
        self.assertEqual(len(fa.flows), 1)
        self.assertEqual(len(mod.active_analyses), 1)

    def test_real_lower_reference_chain_eliminates_objects(self):
        tools = str(Path(__file__).resolve().parents[1] / "tools")
        sys.path.insert(0, tools)
        try:
            import pc_irfast_check
            ns = pc_irfast_check.load_ns()
        finally:
            sys.path.pop(0)
        source = (
            "class Point:\n"
            "    def __init__(self, x: int, y: int) -> None:\n"
            "        self.x = x\n"
            "        self.y = y\n\n"
            "def hot(x: int) -> int:\n"
            "    return Point(x, x + 1).x\n\n"
            "print(hot(3))\n")
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "escape_object.py"
            path.write_text(source)
            mod = ns["parse_source"](source)
            ns["desugar_module"](mod, 0)
            options = ns["LowerOptions"]()
            options.win64 = False
            options.level = 0
            prepared = ns["lower_prepare_module"](mod, str(path), 0, [],
                                                    ns["ModuleIdentity"](""), options,
                                                    ns["EmissionPolicy"](False))
            state = (*prepared, mod.kids)
            ns["lower_finish_module"](*state)
            ir = ns["irf_opt_input"](state[0])
            ns["ir_apply_opt_meta"](ir, state[0].facts, state[0].str_bytes)
            self.assertEqual(ir.class_field_tys, [["int", "int"]])
            ns["opt_run_chain"](ir, "fold,inline")
            before = ns["ir_emit_text"](ir)
            self.assertIn("obj.new", before)
            ns["opt_run_chain"](ir, "escape")
            self.assertGreaterEqual(ir.stats.escape_objects, 2)
            after = ns["ir_emit_text"](ir)
            self.assertLess(after.count("obj.new"), before.count("obj.new"))

    def test_real_lower_rejects_risky_class_proofs(self):
        tools = str(Path(__file__).resolve().parents[1] / "tools")
        sys.path.insert(0, tools)
        try:
            import pc_irfast_check
            ns = pc_irfast_check.load_ns()
        finally:
            sys.path.pop(0)
        tail = (
            "\ndef hot(x: int) -> int:\n"
            "    return Point(x, x + 1).x\n"
            "print(hot(3))\n")
        sources = {
            "method": "class Point:\n    def __init__(self, x: int, y: int) -> None:\n        self.x = x\n        self.y = y\n    def get(self) -> int:\n        return self.x\n" + tail,
            "inherit": "class Base:\n    def __init__(self, x: int) -> None:\n        self.x = x\nclass Point(Base):\n    def __init__(self, x: int, y: int) -> None:\n        self.x = x\n        self.y = y\n" + tail,
            "int_base": "class Point(int):\n    def __init__(self, x: int, y: int) -> None:\n        self.x = x\n        self.y = y\n" + tail,
            "str_base": "class Point(str):\n    def __init__(self, x: int, y: int) -> None:\n        self.x = x\n        self.y = y\n" + tail,
            "exc_base": "class Point(Exception):\n    def __init__(self, x: int, y: int) -> None:\n        self.x = x\n        self.y = y\n" + tail,
            "keyword": "class Point(metaclass=type):\n    def __init__(self, x: int, y: int) -> None:\n        self.x = x\n        self.y = y\n" + tail,
            "decorator": "def deco(c):\n    return c\n@deco\nclass Point:\n    def __init__(self, x: int, y: int) -> None:\n        self.x = x\n        self.y = y\n" + tail,
            "dataclass": "from dataclasses import dataclass\n@dataclass\nclass Point:\n    x: int\n    y: int\n" + tail,
            "side_effect": "class Point:\n    def __init__(self, x: int, y: int) -> None:\n        print(\"init\")\n        self.x = x\n        self.y = y\n" + tail,
            # heap_field 测的是带字符串堆字段的类不被逃逸消除；原 tail 标了 -> int 却返回
            # 字符串 self.x（依赖旧的静默 str->int 直通），这里给该用例自洽的 -> str 返回签名。
            "heap_field": "class Point:\n    def __init__(self, x: int, y: int) -> None:\n        self.x = \"a\"\n        self.y = y\n" + (
                "\ndef hot(x: int) -> str:\n    return Point(x, x + 1).x\nprint(hot(3))\n"),
            "destructor": "class Point:\n    def __init__(self, x: int, y: int) -> None:\n        self.x = x\n        self.y = y\n    def __del__(self) -> None:\n        pass\n" + tail,
            "dynamic": "class Point:\n    def __init__(self, x: int, y: int) -> None:\n        self.x = x\n        self.y = y\n    def __getattr__(self, name: str) -> int:\n        return 0\n" + tail,
        }
        for name, source in sources.items():
            with self.subTest(class_case=name):
                with tempfile.TemporaryDirectory() as td:
                    path = Path(td) / (name + ".py")
                    path.write_text(source)
                    mod = ns["parse_source"](source)
                    ns["desugar_module"](mod, 0)
                    options = ns["LowerOptions"]()
                    options.win64 = False
                    options.level = 0
                    prepared = ns["lower_prepare_module"](mod, str(path), 0, [],
                                                            ns["ModuleIdentity"](""), options,
                                                            ns["EmissionPolicy"](False))
                    state = (*prepared, mod.kids)
                    ns["lower_finish_module"](*state)
                    ir = ns["irf_opt_input"](state[0])
                    ns["ir_apply_opt_meta"](ir, state[0].facts, state[0].str_bytes)
                    ns["opt_run_chain"](ir, "fold,inline")
                    before = ns["ir_emit_text"](ir)
                    ns["opt_run_chain"](ir, "escape")
                    after = ns["ir_emit_text"](ir)
                    self.assertEqual(ir.stats.escape_objects, 0)
                    self.assertEqual(after.count("obj.new"), before.count("obj.new"))

    def test_eliminates_direct_list_projection_and_preserves_eval(self):
        mod, _ = self.run_opt(self.list_projection_ir())
        self.assertEqual(mod.stats.escape, [1, 0, 1])
        insts = mod.funcs[0].blocks[0].insts
        self.assertFalse(any(i.op == "list.new" for i in insts))
        self.assertFalse(any(i.op == "call.rt" and i.operands.symbol == "pa_rc_temp" for i in insts))
        moves = [i for i in insts if i.op == "mov"]
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0].uses, [5])
        self.assertEqual(sum(1 for i in insts if i.op == "bin.add"), 2)
        self.assertEqual(sum(1 for i in insts if i.op == "call.rt" and i.operands.symbol == "pa_rc_mark"), 2)
        self.assertEqual(sum(1 for i in insts if i.op == "call.rt" and i.operands.symbol == "pa_rc_cleanup"), 1)

    def test_eliminates_len_of_temporary_list(self):
        text = (
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = call.rt pa_rc_mark()  ; int\n"
            "  %1 = call.rt pa_rc_mark()  ; int\n"
            "  %2 = load.slot s0  ; int\n"
            "  %3 = load.slot s0  ; int\n"
            "  %4 = const.int 1  ; int\n"
            "  %5 = bin.add %3, %4  ; int\n"
            "  %6 = list.new{%2, %5}  ; list[int]\n"
            "  _ = call.rt pa_rc_temp(%6)\n"
            "  %7 = len %6  ; int\n"
            "  _ = call.rt pa_rc_cleanup(%0)\n"
            "  return %7\n"
            "}\n")
        mod, _ = self.run_opt(text)
        self.assertEqual(mod.stats.escape, [1, 0, 1])
        insts = mod.funcs[0].blocks[0].insts
        self.assertFalse(any(i.op == "list.new" for i in insts))
        consts = [i for i in insts if i.op == "const.int" and i.operands.immediate == "2"]
        self.assertEqual(len(consts), 1)
        self.assertEqual(len(consts[0].uses), 0)

    def test_eliminates_mixed_bool_int_tuple_projection(self):
        text = (
            "func f0 sample(s0:bool, s1:int) -> int {\n"
            "  slots: s0=bool s1=int\n"
            "bb0 (entry):\n"
            "  %0 = call.rt pa_rc_mark()  ; int\n"
            "  %1 = call.rt pa_rc_mark()  ; int\n"
            "  %2 = load.slot s0  ; bool\n"
            "  %3 = load.slot s1  ; int\n"
            "  %4 = const.int 1  ; int\n"
            "  %5 = bin.add %3, %4  ; int\n"
            "  %6 = tuple.new{%2, %5}  ; tuple[bool, int]\n"
            "  _ = call.rt pa_rc_temp(%6)\n"
            "  %7 = const.int 1  ; int\n"
            "  %8 = index.get.unchecked %6[%7]  ; int\n"
            "  _ = call.rt pa_rc_cleanup(%0)\n"
            "  return %8\n"
            "}\n")
        mod, _ = self.run_opt(text)
        self.assertEqual(mod.stats.escape, [0, 1, 1])
        insts = mod.funcs[0].blocks[0].insts
        self.assertFalse(any(i.op == "tuple.new" for i in insts))
        moves = [i for i in insts if i.op == "mov"]
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0].uses, [5])
        self.assertEqual(moves[0].typ, "int")
        bool_tuple = (
            "func f0 sample(s0:int) -> bool {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = call.rt pa_rc_mark()  ; int\n"
            "  %1 = const.int 1  ; bool\n"
            "  %2 = load.slot s0  ; int\n"
            "  %3 = tuple.new{%1, %2}  ; tuple[bool, int]\n"
            "  _ = call.rt pa_rc_temp(%3)\n"
            "  %4 = const.int 0  ; int\n"
            "  %5 = index.get.unchecked %3[%4]  ; bool\n"
            "  _ = call.rt pa_rc_cleanup(%0)\n"
            "  return %5\n"
            "}\n")
        mod2, _ = self.run_opt(bool_tuple)
        self.assertEqual(mod2.stats.escape, [0, 1, 1])
        moves2 = [i for i in mod2.funcs[0].blocks[0].insts if i.op == "mov"]
        self.assertEqual(len(moves2), 1)
        self.assertEqual(moves2[0].uses, [1])
        self.assertEqual(moves2[0].typ, "bool")

    def test_eliminates_multiple_observers_of_one_temporary(self):
        text = (
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = call.rt pa_rc_mark()  ; int\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = load.slot s0  ; int\n"
            "  %3 = list.new{%1, %2}  ; list[int]\n"
            "  _ = call.rt pa_rc_temp(%3)\n"
            "  %4 = const.int 0  ; int\n"
            "  %5 = index.get %3[%4]  ; int\n"
            "  %6 = len %3  ; int\n"
            "  %7 = const.int 1  ; int\n"
            "  %8 = index.get %3[%7]  ; int\n"
            "  %9 = bin.add %5, %6  ; int\n"
            "  %10 = bin.add %9, %8  ; int\n"
            "  _ = call.rt pa_rc_cleanup(%0)\n"
            "  return %10\n"
            "}\n")
        mod, _ = self.run_opt(text)
        self.assertEqual(mod.stats.escape, [1, 0, 1])
        insts = mod.funcs[0].blocks[0].insts
        self.assertFalse(any(i.op == "list.new" for i in insts))
        self.assertEqual(sum(1 for i in insts if i.op == "mov"), 2)
        self.assertEqual(sum(1 for i in insts if i.op == "const.int" and i.operands.immediate == "2"), 1)

    def test_rejects_escape_mutation_capture_identity_and_extra_rc(self):
        base = (
            "func f0 sample(s0:int, s1:int) -> int {\n"
            "  slots: s0=int s1=int s2=list[int]\n"
            "bb0 (entry):\n"
            "  %0 = call.rt pa_rc_mark()  ; int\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = load.slot s1  ; int\n"
            "  %3 = list.new{%1, %2}  ; list[int]\n"
            "  _ = call.rt pa_rc_temp(%3)\n"
            "  %4 = const.int 0  ; int\n"
            "  %5 = index.get %3[%4]  ; int\n"
            "  EXTRA\n"
            "  _ = call.rt pa_rc_cleanup(%0)\n"
            "  return %5\n"
            "}\n")
        extras = (
            "store.slot s2, %3",
            "%6 = mov %3  ; list[int]",
            "%6 = cmp.eq %3, %3  ; bool",
            "index.set %3[%4] = %1",
            "_ = call.rt pa_list_copy(%3)",
            "_ = call.rt pa_rc_temp_take(%3)",
            "_ = call.rt pa_rc_inc(%3)",
            "_ = call.rt pa_rc_dec(%3)",
            "_ = call.rt pa_rc_temp_unknown(%3)")
        for extra in extras:
            with self.subTest(extra=extra):
                mod, _ = self.run_opt(base.replace("EXTRA", extra))
                self.assertEqual(mod.stats.escape, [0, 0, 0])
                self.assertTrue(any(i.op == "list.new" for i in mod.funcs[0].blocks[0].insts))

    def test_rejects_negative_dynamic_and_out_of_range_indices(self):
        base = (
            "func f0 sample(s0:int, s1:int) -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = load.slot s1  ; int\n"
            "  %2 = list.new{%0, %1}  ; list[int]\n"
            "  _ = call.rt pa_rc_temp(%2)\n"
            "  INDEX\n"
            "  %4 = index.get %2[%3]  ; int\n"
            "  return %4\n"
            "}\n")
        for index in ("%3 = const.int -1  ; int", "%3 = const.int 2  ; int",
                      "%3 = load.slot s1  ; int"):
            with self.subTest(index=index):
                mod, _ = self.run_opt(base.replace("INDEX", index))
                self.assertEqual(mod.stats.escape, [0, 0, 0])
                self.assertTrue(any(i.op == "list.new" for i in mod.funcs[0].blocks[0].insts))

    def test_rejects_eh_multi_def_observable_and_slot_alias(self):
        eh = (
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  eh.begin\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = list.new{%0, %0}  ; list[int]\n"
            "  _ = call.rt pa_rc_temp(%1)\n"
            "  %2 = const.int 0  ; int\n"
            "  %3 = index.get %1[%2]  ; int\n"
            "  eh.end\n"
            "  return %3\n"
            "bb1 (land):\n"
            "  eh.landing.pad\n"
            "  %4 = const.int 0  ; int\n"
            "  return %4\n"
            "}\n")
        mod, _ = self.run_opt(eh)
        self.assertEqual(mod.stats.escape, [0, 0, 0])
        self.assertTrue(any(i.op == "list.new" for i in mod.funcs[0].blocks[0].insts))
        multi = (
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = list.new{%0, %0}  ; list[int]\n"
            "  _ = call.rt pa_rc_temp(%1)\n"
            "  %2 = const.int 0  ; int\n"
            "  %3 = index.get %1[%2]  ; int\n"
            "  %4 = const.int 7  ; int\n"
            "  %4 = const.int 8  ; int\n"
            "  return %3\n"
            "}\n")
        mod2, _ = self.run_opt(multi)
        self.assertEqual(mod2.stats.escape, [0, 0, 0])
        self.assertTrue(any(i.op == "list.new" for i in mod2.funcs[0].blocks[0].insts))
        mod3 = self.parse(self.list_projection_ir())
        mod3.observable_frames = 1
        self.assertEqual(self.ir["opt_pass_escape"](mod3), [0, 0, 0])
        self.assertTrue(any(i.op == "list.new" for i in mod3.funcs[0].blocks[0].insts))
        slot = (
            "func f0 sample() -> int {\n"
            "  slots: s0=list[int]\n"
            "bb0 (entry):\n"
            "  %0 = const.int 10  ; int\n"
            "  %1 = const.int 20  ; int\n"
            "  %2 = list.new{%0, %1}  ; list[int]\n"
            "  _ = call.rt pa_rc_temp(%2)\n"
            "  _ = call.rt pa_rc_temp_take(%2)\n"
            "  store.slot s0, %2\n"
            "  %3 = const.int 1  ; int\n"
            "  %4 = load.slot s0  ; list[int]\n"
            "  %5 = index.get %4[%3]  ; int\n"
            "  return %5\n"
            "}\n")
        mod4, _ = self.run_opt(slot)
        self.assertEqual(mod4.stats.escape, [0, 0, 0])
        self.assertTrue(any(i.op == "list.new" for i in mod4.funcs[0].blocks[0].insts))
        gen = (
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = list.new{%0, %0}  ; list[int]\n"
            "  _ = call.rt pa_rc_temp(%1)\n"
            "  %2 = const.int 0  ; int\n"
            "  %3 = index.get %1[%2]  ; int\n"
            "  %4 = gen.new g0\n"
            "  gen.yield %0, state=0\n"
            "  return %3\n"
            "}\n")
        mod5 = self.parse(gen)
        self.assertEqual(self.ir["opt_pass_escape"](mod5), [0, 0, 0])
        self.assertTrue(any(i.op == "list.new" for i in mod5.funcs[0].blocks[0].insts))

    def test_rejects_missing_rc_temp_and_guarded_observers(self):
        missing = (
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = list.new{%0, %0}  ; list[int]\n"
            "  %2 = const.int 0  ; int\n"
            "  %3 = index.get %1[%2]  ; int\n"
            "  return %3\n"
            "}\n")
        mod, _ = self.run_opt(missing)
        self.assertEqual(mod.stats.escape, [0, 0, 0])
        self.assertTrue(any(i.op == "list.new" for i in mod.funcs[0].blocks[0].insts))
        for field in ("rw_slot", "guarded_index"):
            with self.subTest(field=field):
                mod2 = self.parse(self.list_projection_ir())
                observer = mod2.funcs[0].blocks[0].insts[-3]
                self.assertEqual(observer.op, "index.get")
                if field == "rw_slot":
                    observer.rw_slot = 0
                else:
                    observer.guarded_index = 1
                self.assertEqual(self.ir["opt_pass_escape"](mod2), [0, 0, 0])
                self.assertTrue(any(i.op == "list.new" for i in mod2.funcs[0].blocks[0].insts))

    def test_preserves_element_call_evaluation(self):
        text = (
            "func f0 sample(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  %1 = call.rt pa_abs_i64(%0)  ; int\n"
            "  %2 = const.int 1  ; int\n"
            "  %3 = bin.add %0, %2  ; int\n"
            "  %4 = list.new{%1, %3}  ; list[int]\n"
            "  _ = call.rt pa_rc_temp(%4)\n"
            "  %5 = const.int 1  ; int\n"
            "  %6 = index.get %4[%5]  ; int\n"
            "  return %6\n"
            "}\n")
        mod, _ = self.run_opt(text)
        self.assertEqual(mod.stats.escape, [1, 0, 1])
        insts = mod.funcs[0].blocks[0].insts
        self.assertFalse(any(i.op == "list.new" for i in insts))
        self.assertTrue(any(i.op == "call.rt" and i.operands.symbol == "pa_abs_i64" for i in insts))
        moves = [i for i in insts if i.op == "mov"]
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0].uses, [3])

    def test_escape_registration_report_and_cache_invalidation(self):
        ir = self.ir
        self.assertTrue(ir["ir_pass_registered"]("escape"))
        self.assertNotIn("escape", ir["IR_PASS_ORDER"])
        self.assertNotIn("escape", ir["opt_pipe_plan"](False))
        self.assertTrue(ir["pass_preserves_cfg"]("escape"))
        mod, ret = self.run_opt(self.list_projection_ir(), "escape")
        self.assertFalse(ret)
        self.assertIn("opt=escape lists=1 tuples=0 changed_funcs=1", ir["opt_report"]("escape", mod.stats))
        mod2, ret2 = self.run_opt(self.list_projection_ir(), "sccp,gvn,dse,escape")
        self.assertTrue(ret2)
        report = ir["opt_report"]("sccp,gvn,dse,escape", mod2.stats)
        self.assertIn("opt=chain sccp,gvn,dse,escape", report)
        lines = report.splitlines()
        self.assertEqual(lines[1].startswith("opt=sccp "), True)
        self.assertEqual(lines[2].startswith("opt=gvn "), True)
        self.assertEqual(lines[3].startswith("opt=dse "), True)
        self.assertEqual(lines[4], "opt=escape lists=1 tuples=0 changed_funcs=1")
        opt = ir["OptOptions"]()
        self.assertTrue(ir["opt_cli_parse"]("--opt=escape", opt))
        self.assertEqual(opt.passes, "escape")
        mod3 = self.parse(self.list_projection_ir())
        mgr = ir["AnalysisManager"]()
        mod3.active_analyses.append(mgr)
        mgr.ownership(mod3, 0)
        fa = mgr.function(mod3.funcs[0])
        fa.use_def()
        fa.slots()
        fa.flow([])
        self.assertEqual(len(mgr.references), 1)
        self.assertEqual(len(fa.definitions), 1)
        ir["opt_pass_escape"](mod3)
        self.assertEqual(len(mgr.references), 0)
        self.assertEqual(len(mgr.calls), 0)
        self.assertEqual(len(mgr.shapes), 0)
        self.assertEqual(len(fa.definitions), 0)
        self.assertEqual(len(fa.memory), 0)
        self.assertEqual(len(fa.flows), 1)
        self.assertEqual(len(mod3.active_analyses), 1)

    def test_real_lower_reference_chain_eliminates_allocations(self):
        tools = str(Path(__file__).resolve().parents[1] / "tools")
        sys.path.insert(0, tools)
        try:
            import pc_irfast_check
            ns = pc_irfast_check.load_ns()
        finally:
            sys.path.pop(0)
        source = (
            "def f(x: int) -> int:\n"
            "    return [x, x + 1, x + 2][1]\n\n"
            "def g(x: int) -> int:\n"
            "    return len([x, x + 1])\n\n"
            "def h(flag: bool, x: int) -> int:\n"
            "    return (flag, x + 1)[1]\n")
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "escape_sample.py"
            path.write_text(source)
            mod = ns["parse_source"](source)
            ns["desugar_module"](mod, 0)
            options = ns["LowerOptions"]()
            options.win64 = False
            options.level = 0
            prepared = ns["lower_prepare_module"](mod, str(path), 0, [],
                                                    ns["ModuleIdentity"](""), options,
                                                    ns["EmissionPolicy"](False))
            state = (*prepared, mod.kids)
            ns["lower_finish_module"](*state)
            ir = ns["irf_opt_input"](state[0])
            ns["ir_apply_opt_meta"](ir, state[0].facts, state[0].str_bytes)
            before = ns["ir_emit_text"](ir)
            self.assertIn("list.new", before)
            self.assertIn("tuple.new", before)
            ns["opt_run_module"](ir, "sccp,gvn,dse,escape,scalar_ssa", False, False)
            self.assertGreaterEqual(ir.stats.escape[0], 2)
            self.assertGreaterEqual(ir.stats.escape[1], 1)
            after = ns["ir_emit_text"](ir)
            self.assertNotIn("list.new", after)
            self.assertNotIn("tuple.new", after)

    def test_o3_plan_cli_aliases_report_and_pass_limit(self):
        ir = self.ir
        old = os.environ.pop("PYADAMAS_SCALAR_SSA", None)
        try:
            plan2 = ir["opt_pipe_plan"](False)
            plan3 = ir["opt_pipeline_plan"]("pipe3", False)
            self.assertEqual(len(plan2), 32)
            self.assertEqual(len(plan3), 33)
            self.assertNotIn("escape", plan2)
            self.assertEqual(plan3[-1], "scalar_ssa")
            idx = plan2.index("inline")
            self.assertEqual(plan3, plan2[:idx + 1] + ["escape"] + plan2[idx + 1:])
            for excluded in ("sccp", "gvn", "dse"):
                self.assertNotIn(excluded, plan3)
            self.assertEqual(ir["opt_pipeline_plan"]("pipe", False), plan2)
            with self.assertRaises(ValueError):
                ir["opt_pipeline_plan"]("bogus", False)
        finally:
            if old is not None:
                os.environ["PYADAMAS_SCALAR_SSA"] = old

        opt = ir["OptOptions"]()
        self.assertTrue(ir["opt_cli_parse"]("--opt-level=3", opt))
        self.assertEqual((opt.level, opt.opt2, opt.passes), ("3", 1, "pipe3"))
        alias = ir["OptOptions"]()
        self.assertTrue(ir["opt_cli_parse"]("--opt=pipe3", alias))
        self.assertEqual((alias.level, alias.opt2, alias.passes), ("3", 1, "pipe3"))
        legacy = ir["OptOptions"]()
        self.assertTrue(ir["opt_cli_parse"]("--opt=pipe", legacy))
        self.assertEqual((legacy.level, legacy.opt2, legacy.passes), ("2", 0, "pipe"))
        lower = ir["OptOptions"]()
        self.assertTrue(ir["opt_cli_parse"]("--opt-level=3", lower))
        self.assertTrue(ir["opt_cli_parse"]("--lower-opt=2", lower))
        self.assertEqual((lower.level, lower.opt2, lower.passes), ("2", 1, "pipe3"))
        lower_only = ir["OptOptions"]()
        self.assertTrue(ir["opt_cli_parse"]("--lower-opt=3", lower_only))
        self.assertEqual((lower_only.level, lower_only.opt2, lower_only.passes), ("3", 0, ""))

        stats = ir["OptStats"]()
        stats.passes_run = 33
        stats.changed_functions = 7
        stats.escape = [1, 2, 3]
        stats.escape_objects = 2
        stats.scalar = [4, 5, 6, 1]
        report = ir["opt_report"]("pipe3", stats)
        lines = report.splitlines()
        self.assertEqual(lines[0], "opt=pipe3 passes=33 changed_funcs=7")
        self.assertIn("opt=escape lists=1 tuples=2 changed_funcs=3 objects=2", lines)
        self.assertIn("opt=scalar_ssa promoted=4 phis=5 splits=6 changed_funcs=1", lines)

        mod = self.parse(self.point_ir())
        mod.pass_limit = 34
        with self.assertRaises(ValueError):
            ir["opt_run_module"](mod, "pipe3", False, False)
        limited = self.parse(self.point_ir())
        limited.pass_limit = 1
        ir["opt_run_module"](limited, "pipe3", False, True)
        self.assertEqual(limited.stats.passes_run, 1)
        self.assertEqual(limited.stats.passes_skipped, 32)
        self.assertIn("opt=pipe3 passes=1 changed_funcs=", ir["opt_report"]("pipe3", limited.stats))

    def test_pipe3_full_pipeline_runs_escape_and_reports(self):
        tools = str(Path(__file__).resolve().parents[1] / "tools")
        sys.path.insert(0, tools)
        try:
            import pc_irfast_check
            ns = pc_irfast_check.load_ns()
        finally:
            sys.path.pop(0)
        source = (
            "class Point:\n"
            "    def __init__(self, x: int, y: int) -> None:\n"
            "        self.x = x\n"
            "        self.y = y\n\n"
            "def hot(x: int) -> int:\n"
            "    return Point(x, x + 1).x\n\n"
            "print(hot(3))\n")
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "o3_sample.py"
            path.write_text(source)
            mod = ns["parse_source"](source)
            ns["desugar_module"](mod, 0)
            options = ns["LowerOptions"]()
            options.win64 = False
            options.level = 0
            prepared = ns["lower_prepare_module"](mod, str(path), 0, [],
                                                    ns["ModuleIdentity"](""), options,
                                                    ns["EmissionPolicy"](False))
            state = (*prepared, mod.kids)
            ns["lower_finish_module"](*state)
            ir = ns["irf_opt_input"](state[0])
            ns["ir_apply_opt_meta"](ir, state[0].facts, state[0].str_bytes)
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
            report = ns["opt_report"]("pipe3", ir.stats)
            lines = report.splitlines()
            self.assertTrue(lines[0].startswith("opt=pipe3 passes=33 changed_funcs="))
            self.assertTrue(any(line.startswith("opt=escape ") and "objects=" in line
                                for line in lines))
            if ir.stats.scalar[3] > 0:
                self.assertTrue(any(line.startswith("opt=scalar_ssa ") for line in lines))


if __name__ == "__main__":
    unittest.main()
