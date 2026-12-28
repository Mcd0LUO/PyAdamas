"""Independent x86 machine contract tests; no native build required."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch


class MachineContract(unittest.TestCase):
    targets = ("x86_64-sysv", "x86_64-win64")

    @classmethod
    def setUpClass(cls):
        tools = Path(__file__).resolve().parents[1] / "tools"
        with patch.object(sys, "path", [str(tools), *sys.path]):
            import pc_irfast_check
            cls.ns = pc_irfast_check.load_ns()

    def fixture(self, target, actual, formal, result="int", body=True):
        ns = self.ns
        plan = ns["OutputPlan"]()
        ns["bind_output_plan_target"](plan, target)
        parse = ns["parse_inst"]
        rows = [parse("%0 = const.int 1", "int", 0), parse("%1 = bin.add %0, %0", "int", 0),
                parse("%2 = convert %1", "float", 0), parse("%3 = bin.add %2, %2", "float", 0)]
        args = ", ".join("%3" if t == "float" else "%1" for t in actual)
        rows.extend([parse(f"%4 = call.direct f1({args})", "int", 0), parse("return %4", "", 0)])
        caller = ns["Func"](0, "caller", "int", [], [], [ns["Block"](0, "entry", rows)], plan)
        params = [ns["Param"](i, t) for i, t in enumerate(formal)]
        blocks = [ns["Block"](0, "callee", [parse("return none", "", 0)])] if body else []
        callee = ns["Func"](1, "callee", result, params, formal, blocks, plan)
        module = ns["Module"]([], [], [], [caller, callee], plan)
        ns["analyze_func"](module, caller)
        return module, caller

    def reject(self, module, caller, reason):
        state = self.ns["new_state_for_plan"](caller.nv, module.plan)
        with self.assertRaisesRegex(ValueError, reason):
            self.ns["emit_func"](state, module, caller)
        self.assertEqual(state.out, [])


    def emit_ir(self, text, target, opt2, fixed_layout=False, trace=False):
        ns = self.ns
        module = ns["irf_opt_output"](ns["ir_parse_text"](text))
        ns["bind_output_plan_target"](module.plan, target)
        module.plan.opt2 = opt2
        func = module.funcs[0]
        ns["analyze_func"](module, func)
        state = ns["new_state_for_plan"](func.nv, module.plan)
        state.trace_steps = trace
        if fixed_layout:
            def keep_ir_order(m, f):
                n = len(f.blocks)
                f.layout_next = list(range(1, n)) + [-1]
                f.layout_order = []
                f.layout_hot_body = []
                f.loop_depth = []
                f.layout_backedge = []
                f.layout_raw_lh = []
            with patch.dict(ns, {"o2_layout_plan": keep_ir_order}):
                ns["emit_func"](state, module, func)
        else:
            ns["emit_func"](state, module, func)
        return module, func, state

    def test_block_labels_checked_before_output(self):
        for target in self.targets:
            module, f = self.fixture(target, [], [])
            f.blocks[0].blk = 1
            self.reject(module, f, "non-contiguous block")

    def test_win64_index_scratch_is_not_live_storage(self):
        for target in self.targets:
            _, f = self.fixture(target, [], [])
            f.vtypes[1] = "list[int]"
            for op in ("index.get", "index.get.unchecked", "index.set.unchecked"):
                ins = f.blocks[0].insts[0]
                ins.op, ins.uses, ins.ival = op, [1, 0, 0], 1
                self.assertEqual(self.ns["m4_temp_reg_op_ok"](f, ins), int(not f.plan.abi.win64))

    def test_adjacent_int_to_float_forwarding(self):
        for target in self.targets:
            _, f = self.fixture(target, [], [])
            f.plan.opt2 = 1
            producer, consumer = f.blocks[0].insts[1:3]
            fuse = self.ns["fuse_bin_value_use"]
            self.assertTrue(fuse(f, producer, consumer))
            for field, value in (("def_count", 2), ("use_count", 2), ("cross_block", 1)):
                facts = getattr(f, field)
                saved = facts[1]
                facts[1] = value
                self.assertFalse(fuse(f, producer, consumer))
                facts[1] = saved
            f.plan.opt2 = 0
            self.assertFalse(fuse(f, producer, consumer))

    def test_index_slow_path_mask(self):
        for target in self.targets:
            _, f = self.fixture(target, [], [])
            f.fp_masks = [[1]]
            ins = f.blocks[0].insts[0]
            ins.op, ins.uses = "index.get", [1, 2]
            f.vtypes[1] = "list[int]"
            mask = self.ns["fpslot_call_mask"]
            self.assertEqual(mask(f, 0, 0), int(f.plan.abi.win64))
            f.vtypes[1] = "str"
            self.assertEqual(mask(f, 0, 0), 1)
            f.vtypes[1], f.vreg_tag = "list[int]", [0]
            self.assertEqual(mask(f, 0, 0), 1)

    def test_call_protection_and_store_proof(self):
        ns = self.ns
        for target in self.targets:
            m, f = self.fixture(target, [], [])
            st = ns["new_state_for_plan"](f.nv, m.plan)
            reg = "%xmm4" if m.plan.abi.win64 else "%xmm8"
            f.fp_slots, f.slot_reg = [0], [reg]
            f.fp_masks = [[1] * len(f.blocks[0].insts)]
            home = ns["fpslot_smem"](f, 0)
            st.fp_owner.append(f)
            st.cur_block = st.cur_pos = 0
            ns["begin_emission_step"](st, f, 0, 0, f.blocks[0].insts[0])
            ns["comment"](st, "call is not an instruction here")
            for callee in ("helper", "*(%r11)"):
                ns["emit_machine_call"](st, callee)
                self.assertEqual(st.out[-3:], [f"\tmovsd {reg}, {home}", f"\tcall {callee}",
                                               f"\tmovsd {home}, {reg}"])
            f.fp_masks[0][0] = 0
            ns["emit_machine_call"](st, "unprotected")
            self.assertEqual(len(st.out), 8)
            self.assertEqual(st.steps[0].calls, ["helper", "*(%r11)", "unprotected"])
            self.assertEqual(st.steps[0].spill_masks, [1, 1, 0])
            ns["emit2"](st, "movq", "%rax", home)
            self.assertTrue(ns["just_stored_index"](st, home))
            ns["comment"](st, "index")
            self.assertTrue(ns["just_stored_index"](st, home))
            ns["emit"](st, "\t.loc 1 2 3")
            self.assertFalse(ns["just_stored_index"](st, home))
            ns["emit"](st, "\tmovq %rax, " + home)
            self.assertFalse(ns["just_stored_index"](st, home))

    def test_fused_branch_trace_is_observational(self):
        text = """; globals: 0

func f0 probe(s0:int, s1:int) -> int {
  slots: s0=int s1=int
bb0 (entry):
  %0 = load.slot s0  ; int
  %1 = load.slot s1  ; int
  %2 = cmp.eq %0, %1  ; bool
  branch %2, bb1, bb2
bb1 (yes):
  return %0
bb2 (no):
  return %1
}
"""
        for target in self.targets:
            _, _, plain = self.emit_ir(text, target, 1, fixed_layout=True)
            _, f, st = self.emit_ir(text, target, 1, fixed_layout=True, trace=True)
            self.assertEqual(st.out, plain.out)
            self.assertFalse(plain.steps or st.in_step or st.fp_owner)
            step = next(s for s in st.steps if s.block == 0 and s.start == 2)
            self.assertEqual((step.stop, step.fallthrough), (4, 1))
            self.assertEqual(step.jumps, ["jne " + self.ns["block_label"](f.idx, 2)])
            self.assertEqual(step.line, f.blocks[0].insts[2].line)

    def test_x86_call_boundary(self):
        import ast
        root = Path(__file__).resolve().parents[1] / "src/backend"
        for path in root.glob("*.py"):
            for fn in ast.parse(path.read_text(encoding="utf-8")).body:
                if not isinstance(fn, ast.FunctionDef) or fn.name == "emit_machine_call":
                    continue
                for node in ast.walk(fn):
                    if isinstance(node, ast.Constant) and isinstance(node.value, str):
                        self.assertFalse(node.value.startswith("\tcall "), fn.name)
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                        if node.func.id == "emit1":
                            self.assertNotEqual(getattr(node.args[1], "value", None), "call", fn.name)
                    if isinstance(node, ast.Subscript):
                        self.assertNotEqual(getattr(node.value, "attr", None), "out", fn.name)

    def test_direct_signature(self):
        for target in self.targets:
            with self.subTest(target=target):
                self.reject(*self.fixture(target, ["int"], ["float"]), "argument class")
                self.reject(*self.fixture(target, ["float"], ["int"]), "argument class")
                self.reject(*self.fixture(target, ["int"], []), "arity")
                self.reject(*self.fixture(target, [], [], "float"), "result class")
                self.reject(*self.fixture(target, ["int"], ["float"], body=False), "argument class")
                self.ns["machine_verify"](*self.fixture(target, ["int"], [], body=False))
                self.ns["machine_verify"](*self.fixture(target, ["float", "int"], ["float", "bool"]))

    def runtime_fixture(self, target, symbol, arg_tys, dst_ty, ret_ty=None):
        ns = self.ns
        if ret_ty is None:
            ret_ty = dst_ty
        plan = ns["OutputPlan"]()
        ns["bind_output_plan_target"](plan, target)
        parse = ns["parse_inst"]
        rows = []
        args = []
        for i, t in enumerate(arg_tys):
            if t == "float":
                rows.append(parse("%" + str(i) + " = const.float 2.0", "float", 0))
            else:
                rows.append(parse("%" + str(i) + " = const.int 1", "int", 0))
            args.append("%" + str(i))
        n = len(arg_tys)
        rows.append(parse("%" + str(n) + " = call.rt " + symbol + "(" + ", ".join(args) + ")", dst_ty, 0))
        rows.append(parse("return %" + str(n), "", 0))
        caller = ns["Func"](0, "caller", ret_ty, [], [], [ns["Block"](0, "entry", rows)], plan)
        module = ns["Module"]([], [], [], [caller], plan)
        ns["analyze_func"](module, caller)
        return module, caller

    def test_runtime_result_class(self):
        ns = self.ns
        for target in self.targets:
            with self.subTest(target=target):
                self.reject(*self.runtime_fixture(target, "pa_math_fabs", ["float"], "int"), "result class")
                ns["machine_verify"](*self.runtime_fixture(target, "pa_math_fabs", ["float"], "float"))
                ns["machine_verify"](*self.runtime_fixture(target, "pa_dict_get", ["int", "int"], "float"))
                ns["machine_verify"](*self.runtime_fixture(target, "pa_any_arith", ["int"] * 5, "int"))
                self.reject(*self.runtime_fixture(target, "pa_any_arith", ["int"] * 5, "float"), "result class")
                ns["machine_verify"](*self.runtime_fixture(target, "pa_asyncio_run", ["int"], "unknown"))
                self.reject(*self.runtime_fixture(target, "pa_asyncio_run", ["int"], "float"), "result class")
                self.reject(*self.runtime_fixture(target, "pa_print_lock", [], "int"), "void runtime result")
        from types import SimpleNamespace
        for symbol in ("pa_dict_try_get", "pa_any_to_f64_t"):
            entry = ns["runtime_entry"](symbol)
            for dty in ("int", "float"):
                f = SimpleNamespace(vtypes=["int", dty], use_count=[0, 1])
                mi = SimpleNamespace(dst=1, symbol=symbol, typ="")
                float_ok = symbol == "pa_any_to_f64_t"
                if dty == "float" and not float_ok:
                    with self.assertRaisesRegex(ValueError, "result class"):
                        ns["machine_verify_runtime_result"](f, mi, entry)
                elif dty == "int" and float_ok:
                    with self.assertRaisesRegex(ValueError, "result class"):
                        ns["machine_verify_runtime_result"](f, mi, entry)
                else:
                    ns["machine_verify_runtime_result"](f, mi, entry)

    def test_lowered_conversion_uses_fp_argument(self):
        ns = self.ns
        source = "def scale(x: float) -> float:\n    return x * 2.0\nprint(scale(2))\n"
        for target in self.targets:
            with self.subTest(target=target):
                tree = ns["parse_source"](source)
                ns["desugar_module"](tree, 0)
                build = ns["BuildContext"](ns["OptOptions"]())
                ns["pc_bind_target"](build, target)
                options = build.lower
                with patch.dict(ns, {"read_source": lambda path: source}):
                    ir = ns["lower_result"](tree, "fixture.py", options)
                module = ns["irf_from_lower"](ir)
                ns["bind_output_plan_target"](module.plan, target)
                for func in module.funcs:
                    ns["analyze_func"](module, func)
                    ns["machine_verify"](module, func)
                rows = module.funcs[0].machine.blocks[0]
                call, = [mi for mi in rows if mi.opcode == "call.direct"]
                self.assertTrue(any(mi.opcode == "convert" and mi.dst == call.reads[0] for mi in rows))
                self.assertEqual(call.call[0].args[0].phys, "%xmm0")

    def test_stack_class_and_offsets(self):
        for target in self.targets:
            types = ["float", "int"] * 9
            self.reject(*self.fixture(target, types, types[:-1] + ["float"]), "argument class")
            module, caller = self.fixture(target, types, types)
            self.ns["machine_verify"](module, caller)
            layout = caller.machine.blocks[0][4].call[0]
            layout.args[-1].incoming_offset += 8
            self.reject(module, caller, "stack argument")
            layout.args[-1].incoming_offset -= 8
            layout.stack_area -= 8
            self.reject(module, caller, "outgoing area")

    def test_source_opcode_and_mnemonic(self):
        for target in self.targets:
            for index, field, value in [(1, "mnemonic", "subq"), (3, "mnemonic", "subsd"),
                                        (1, "opcode", "compare"), (4, "opcode", "return"),
                                        (2, "mnemonic", "movq")]:
                with self.subTest(target=target, index=index, field=field):
                    module, caller = self.fixture(target, [], [])
                    setattr(caller.machine.blocks[0][index], field, value)
                    self.reject(module, caller, "opcode or mnemonic")
            module, caller = self.fixture(target, [], [])
            caller.machine.blocks[0][4].source.func = 0
            self.reject(module, caller, "stale instruction target")

    def test_slot_alias_physical_register_clobber(self):
        ns = self.ns
        plan = ns["OutputPlan"]()
        ns["bind_output_plan_target"](plan, self.targets[0])
        parse = ns["parse_inst"]

        def state_for(slot_reg, rows):
            func = ns["Func"](0, "slot_alias", "int", [],
                              ["int", "int", "int", "int"], [], plan)
            func.slot_reg = slot_reg
            state = ns["new_state_for_plan"](1, plan)
            state.cur_insts = rows
            state.cur_pos = 0
            return func, state

        def rows_for(store_slot):
            return [parse("%0 = load.slot s0", "int", 0),
                    parse("%1 = const.int 2", "int", 0),
                    parse("store.slot s" + str(store_slot) + ", %1", "", 0),
                    parse("%2 = bin.add %0, %0", "int", 0),
                    parse("return %2", "", 0)]

        func, state = state_for(["%r13", "%r13", "", ""], rows_for(1))
        self.assertTrue(ns["slot_write_clobbers"](func, 0, 1))
        self.assertFalse(ns["slot_alias_ok"](state, func, state.cur_insts[0]))
        func, state = state_for(["%r13", "%r14", "", ""], rows_for(1))
        self.assertFalse(ns["slot_write_clobbers"](func, 0, 1))
        self.assertTrue(ns["slot_alias_ok"](state, func, state.cur_insts[0]))
        func, state = state_for(["", "", "", ""], rows_for(1))
        self.assertFalse(ns["slot_write_clobbers"](func, 0, 1))
        self.assertTrue(ns["slot_alias_ok"](state, func, state.cur_insts[0]))
        func, state = state_for(["", "", "", ""], rows_for(0))
        self.assertTrue(ns["slot_write_clobbers"](func, 0, 0))
        self.assertFalse(ns["slot_alias_ok"](state, func, state.cur_insts[0]))
        func, state = state_for(["%r13", "%r14", "", ""], rows_for(0))
        self.assertTrue(ns["slot_write_clobbers"](func, 0, 0))
        self.assertFalse(ns["slot_alias_ok"](state, func, state.cur_insts[0]))
        func, state = state_for(["%r13", "%r14", "", ""],
                                [parse("%0 = load.slot s0", "int", 0),
                                 parse("return none", "", 0)])
        self.assertFalse(ns["slot_alias_ok"](state, func, state.cur_insts[0]))


    def test_float_truth_branch_layouts(self):
        # NaN is true and +/-0.0 are false in every fallthrough layout at O0/O2.
        ns = self.ns
        layouts = {
            "true-next": (
                'func f0 probe(s0:float) -> int {\n  slots: s0=float\n'
                'bb0 (entry):\n  %0 = load.slot s0  ; float\n  branch %0, bb1, bb2\n'
                'bb1 (true):\n  %1 = const.int 7  ; int\n  jump bb3\n'
                'bb2 (false):\n  %1 = const.int 9  ; int\n  jump bb3\n'
                'bb3 (join):\n  return %1\n}\n'
            ),
            "false-next": (
                'func f0 probe(s0:float) -> int {\n  slots: s0=float\n'
                'bb0 (entry):\n  %0 = load.slot s0  ; float\n  branch %0, bb2, bb1\n'
                'bb1 (false):\n  %1 = const.int 9  ; int\n  jump bb3\n'
                'bb2 (true):\n  %1 = const.int 7  ; int\n  jump bb3\n'
                'bb3 (join):\n  return %1\n}\n'
            ),
            "neither": (
                'func f0 probe(s0:float) -> int {\n  slots: s0=float\n'
                'bb0 (entry):\n  %0 = load.slot s0  ; float\n  branch %0, bb2, bb3\n'
                'bb1 (join):\n  return %1\n'
                'bb2 (true):\n  %1 = const.int 7  ; int\n  jump bb1\n'
                'bb3 (false):\n  %1 = const.int 9  ; int\n  jump bb1\n}\n'
            ),
        }
        labels = {"true-next": (".Lf0_b1", ".Lf0_b2"),
                  "false-next": (".Lf0_b2", ".Lf0_b1"),
                  "neither": (".Lf0_b2", ".Lf0_b3")}
        for layout, body in layouts.items():
            true_lbl, false_lbl = labels[layout]
            for target in self.targets:
                for opt2 in (0, 1):
                    with self.subTest(layout=layout, target=target, opt2=opt2):
                        _, _, state = self.emit_ir("; globals: 0\n" + body, target, opt2, fixed_layout=True)
                        asm = state.out
                        idx = next(i for i, line in enumerate(asm) if "ucomisd" in line)
                        seq = [line.strip() for line in asm[idx + 1:idx + 4]]
                        if opt2 == 1 and layout == "true-next":
                            self.assertTrue(seq[0].startswith("jp .Lfptruth_"))
                            self.assertEqual(seq[1], "je " + false_lbl)
                            self.assertEqual(seq[2], seq[0].split()[1] + ":")
                        else:
                            self.assertEqual(seq[0], "jne " + true_lbl)
                            self.assertEqual(seq[1], "jp " + true_lbl)
                            if opt2 == 0 or layout == "neither":
                                self.assertEqual(seq[2], "jmp " + false_lbl)
                            else:
                                self.assertEqual(seq[2], false_lbl + ":")

    def test_multidef_constants_not_folded(self):
        # Two reaching definitions must not publish a unique int or string constant.
        ns = self.ns
        int_ir = (
            '; globals: 0\n\n'
            'func f0 probe(s0:int) -> int {\n  slots: s0=int\n'
            'bb0 (entry):\n  %0 = load.slot s0  ; int\n  branch %0, bb1, bb2\n'
            'bb1 (left):\n  %1 = const.int 13  ; int\n  jump bb3\n'
            'bb2 (right):\n  %1 = const.int 29  ; int\n  jump bb3\n'
            'bb3 (join):\n  return %1\n}\n'
        )
        str_ir = (
            '; globals: 0\n'
            'string #0 = "a" (pub 0)\n'
            'string #1 = "b" (pub 0)\n\n'
            'func f0 probe(s0:int, s1:str) -> bool {\n  slots: s0=int s1=str\n'
            'bb0 (entry):\n  %0 = load.slot s0  ; int\n  branch %0, bb1, bb2\n'
            'bb1 (left):\n  %1 = const.str #0  ; str\n  jump bb3\n'
            'bb2 (right):\n  %1 = const.str #1  ; str\n  jump bb3\n'
            'bb3 (join):\n  %2 = load.slot s1  ; str\n  %3 = cmp.eq %1, %2  ; bool\n  return %3\n}\n'
        )
        for target in self.targets:
            for opt2 in (0, 1):
                with self.subTest(kind="int", target=target, opt2=opt2):
                    _, func, state = self.emit_ir(int_ir, target, opt2)
                    _, mixed, _ = self.emit_ir(int_ir.replace("int 29", "int -29"), target, opt2)
                    self.assertEqual(mixed.nn[1], 0)
                    self.assertEqual(func.def_count[1], 2)
                    self.assertEqual(func.cdef_known[1], 0)
                    self.assertEqual(func.cdef_val[1], ns["CDEF_UNKNOWN"])
                    if opt2 == 1:
                        self.assertEqual(func.gimm_val[1], ns["BIG"])
                    asm = "\n".join(state.out)
                    self.assertIn("movq $13,", asm)
                    self.assertIn("movq $29,", asm)
                    self.assertNotIn("movq $29, %rax", asm)
                with self.subTest(kind="str", target=target, opt2=opt2):
                    _, func, state = self.emit_ir(str_ir, target, opt2)
                    self.assertEqual(func.def_count[1], 2)
                    self.assertEqual(func.cstr_len[1], -1)
                    self.assertEqual(func.cstr_txt[1], "")
                    asm = "\n".join(state.out)
                    self.assertNotIn("cmpb $97,", asm)
                    self.assertNotIn("cmpb $98,", asm)



if __name__ == "__main__":
    unittest.main()
