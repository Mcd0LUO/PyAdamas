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

    def test_lowered_conversion_uses_fp_argument(self):
        ns = self.ns
        source = "def scale(x: float) -> float:\n    return x * 2.0\nprint(scale(2))\n"
        for target in self.targets:
            with self.subTest(target=target):
                tree = ns["parse_source"](source)
                ns["desugar_module"](tree, 0)
                options = ns["LowerOptions"]()
                options.win64 = int(target == "x86_64-win64")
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


if __name__ == "__main__":
    unittest.main()
