"""Bounded machine scheduler dependency, barrier and gate regressions."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch


class MachineScheduleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = Path(__file__).resolve().parents[1] / "tools"
        with patch.object(sys, "path", [str(tools), *sys.path]):
            import pc_irfast_check
            cls.ns = pc_irfast_check.load_ns()

    def make_func(self, specs, target="x86_64-sysv", opt2=1, gen=0,
                  slot_ty=None, handler=0, lines=None):
        ns = self.ns
        plan = ns["OutputPlan"]()
        ns["bind_output_plan_target"](plan, target)
        plan.opt2 = opt2
        plan.linear_ra = 1
        plan.slot_alias = 1
        rows = []
        for i, (text, typ) in enumerate(specs):
            line = 0 if lines is None else lines[i]
            rows.append(ns["parse_inst"](text, typ, line))
        block = ns["Block"](0, "entry", rows)
        f = ns["Func"](0, "sched", "int", [], slot_ty or [], [block], plan)
        nv = 0
        for ins in rows:
            if ins.dst >= nv:
                nv = ins.dst + 1
            for u in ins.uses:
                if u >= nv:
                    nv = u + 1
        f.nv = nv
        f.vtypes = ["int"] * nv
        f.def_count = [0] * nv
        f.use_count = [0] * nv
        f.def_pos = [-1] * nv
        f.def_block = [-1] * nv
        for i, ins in enumerate(rows):
            if ins.dst >= 0:
                f.def_count[ins.dst] += 1
                f.def_pos[ins.dst] = i
                f.def_block[ins.dst] = 0
                f.vtypes[ins.dst] = ins.typ
            for u in ins.uses:
                f.use_count[u] += 1
        f.is_gen = gen
        f.is_gen_wrapper = 0
        ns["machine_select"](f)
        m = ns["Module"]([], [], [], [f], plan)
        if handler:
            m.handler_flags = [handler]
        return m, f

    def hot_specs(self):
        # x=7; x*3 + ((((x*5)*x*7)*x*11)*...*x*23) % 1000003
        return [
            ("%0 = const.int 7", "int"),
            ("%1 = const.int 3", "int"),
            ("%2 = bin.mul %0, %1", "int"),
            ("%3 = const.int 5", "int"),
            ("%4 = bin.mul %0, %3", "int"),
            ("%5 = const.int 7", "int"),
            ("%6 = bin.mul %0, %5", "int"),
            ("%7 = bin.mul %4, %6", "int"),
            ("%8 = const.int 11", "int"),
            ("%9 = bin.mul %0, %8", "int"),
            ("%10 = bin.mul %7, %9", "int"),
            ("%11 = const.int 13", "int"),
            ("%12 = bin.mul %0, %11", "int"),
            ("%13 = bin.mul %10, %12", "int"),
            ("%14 = const.int 17", "int"),
            ("%15 = bin.mul %0, %14", "int"),
            ("%16 = bin.mul %13, %15", "int"),
            ("%17 = const.int 19", "int"),
            ("%18 = bin.mul %0, %17", "int"),
            ("%19 = bin.mul %16, %18", "int"),
            ("%20 = const.int 23", "int"),
            ("%21 = bin.mul %0, %20", "int"),
            ("%22 = bin.mul %19, %21", "int"),
            ("%23 = bin.add %2, %22", "int"),
            ("%24 = const.int 1000003", "int"),
            ("%25 = bin.mod %23, %24", "int"),
            ("return %25", ""),
        ]

    def test_analysis_publishes_scheduled_positions(self):
        m, f = self.make_func(self.hot_specs())
        self.ns["analyze_func"](m, f)
        self.assertNotEqual(f.def_pos[2], 2)
        for i, row in enumerate(f.blocks[0].insts):
            if row.dst >= 0:
                self.assertEqual(f.def_pos[row.dst], i)
                self.assertEqual(f.def_count[row.dst], 1)
                if row.op == "const.int":
                    self.assertEqual(f.cdef_val[row.dst], row.ival)
            for v in row.uses:
                self.assertLess(f.def_pos[v], i)
                self.assertLessEqual(f.first_use[v], i)
                self.assertGreaterEqual(f.last_use[v], i)

    def test_schedules_unbalanced_pure_integer_graph(self):
        m, f = self.make_func(self.hot_specs())
        old_ops = [mi.source.op for mi in f.machine.blocks[0]]
        changed = self.ns["machine_schedule"](m, f)
        self.assertGreater(changed, 0)
        new_ops = [mi.source.op for mi in f.machine.blocks[0]]
        self.assertNotEqual(old_ops, new_ops)
        self.assertEqual(new_ops[:3], ["const.int", "const.int", "const.int"])
        rows = f.machine.blocks[0]
        srcs = f.blocks[0].insts
        self.assertEqual(len(rows), len(srcs))
        for i, mi in enumerate(rows):
            self.assertIs(mi.source, srcs[i])
        pos = {}
        for i, mi in enumerate(rows):
            if mi.dst >= 0:
                pos[mi.dst] = i
        for i, mi in enumerate(rows):
            for u in mi.reads:
                if u in pos:
                    self.assertLess(pos[u], i)

    def test_dependency_barriers_and_multidef_are_rejected(self):
        m, f = self.make_func(self.hot_specs())
        before = [mi.source.op for mi in f.machine.blocks[0]]
        f.is_gen = 1
        self.assertEqual(self.ns["machine_schedule"](m, f), 0)
        self.assertEqual([mi.source.op for mi in f.machine.blocks[0]], before)
        f.is_gen = 0
        m.handler_flags = [1]
        self.assertEqual(self.ns["machine_schedule"](m, f), 0)
        m.handler_flags = []
        m, f = self.make_func(self.hot_specs(), target="x86_64-win64")
        self.assertGreater(self.ns["machine_schedule"](m, f), 0)
        m, f = self.make_func(self.hot_specs(), opt2=0)
        self.assertEqual(self.ns["machine_schedule"](m, f), 0)
        m, f = self.make_func([("%0 = const.int 1", "int"),
                               ("%0 = const.int 2", "int"),
                               ("return %0", "")])
        before = [mi.dst for mi in f.machine.blocks[0]]
        self.assertEqual(self.ns["machine_schedule"](m, f), 0)
        self.assertEqual([mi.dst for mi in f.machine.blocks[0]], before)
        # Same-instruction read/write is a hard dependency; never reorder it.
        m, f = self.make_func([("%0 = const.int 7", "int"),
                               ("%1 = const.int 3", "int"),
                               ("%2 = bin.mul %1, %0", "int"),
                               ("%3 = bin.add %3, %2", "int"),
                               ("return %3", "")])
        before = [mi.dst for mi in f.machine.blocks[0]]
        self.assertEqual(self.ns["machine_schedule"](m, f), 0)
        self.assertEqual([mi.dst for mi in f.machine.blocks[0]], before)

    def test_eh_memory_and_slot_store_blocks_are_not_scheduled(self):
        ns = self.ns
        m, f = self.make_func([("%0 = const.int 7", "int"),
                               ("eh.begin", ""),
                               ("%1 = const.int 3", "int"),
                               ("%2 = bin.mul %0, %1", "int"),
                               ("return %2", "")])
        before = [mi.dst for mi in f.machine.blocks[0]]
        self.assertEqual(ns["machine_schedule"](m, f), 0)
        self.assertEqual([mi.dst for mi in f.machine.blocks[0]], before)
        m, f = self.make_func([("%0 = const.int 1", "int"),
                               ("store.slot s0, %0", ""),
                               ("return none", "")], slot_ty=["int"])
        self.assertFalse(ns["msched_block_ok"](f, f.machine.blocks[0]))

    def test_debug_location_boundaries_are_not_crossed(self):
        specs = self.hot_specs()
        lines = [1, 1, 1] + [2] * (len(specs) - 3)
        m, f = self.make_func(specs, lines=lines)
        before = [(mi.source.line, mi.source.origin) for mi in f.machine.blocks[0]]
        self.ns["machine_schedule"](m, f)
        after = [(mi.source.line, mi.source.origin) for mi in f.machine.blocks[0]]
        self.assertEqual(before, after)

    def test_debug_origin_boundaries_are_not_crossed(self):
        m, f = self.make_func(self.hot_specs())
        for i, ins in enumerate(f.blocks[0].insts):
            ins.origin = 0 if i < 3 else 1
        before = [(mi.source.line, mi.source.origin) for mi in f.machine.blocks[0]]
        self.ns["machine_schedule"](m, f)
        after = [(mi.source.line, mi.source.origin) for mi in f.machine.blocks[0]]
        self.assertEqual(before, after)

    def test_unknown_slot_type_is_not_a_schedulable_load(self):
        m, f = self.make_func([("%0 = load.slot s0", "int"),
                               ("%1 = const.int 3", "int"),
                               ("%2 = bin.mul %0, %1", "int"),
                               ("return %2", "")], slot_ty=["unknown"])
        self.assertFalse(self.ns["msched_node_ok"](f, f.machine.blocks[0][0]))
        self.assertFalse(self.ns["msched_block_ok"](f, f.machine.blocks[0]))

    def test_war_read_before_later_definition_is_not_moved(self):
        m, f = self.make_func([("%0 = const.int 7", "int"),
                               ("%1 = bin.add %2, %0", "int"),
                               ("%2 = const.int 3", "int"),
                               ("%3 = bin.mul %1, %2", "int"),
                               ("return %3", "")])
        self.ns["machine_schedule"](m, f)
        dsts = [mi.dst for mi in f.machine.blocks[0]]
        self.assertLess(dsts.index(1), dsts.index(2))


if __name__ == "__main__":
    unittest.main()
