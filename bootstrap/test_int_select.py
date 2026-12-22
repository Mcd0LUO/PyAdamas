"""P33 integer test/jcc branch fusion and affine LEA reference regressions."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch


BRANCH_IR = '''func f0 __pa_main() -> int {
  slots: s0=int
bb0 (entry):
  %1 = const.int __D__  ; int @1
  %2 = const.int 0  ; int @1
  %3 = const.int 3  ; int @1
  %4 = const.int 1  ; int @1
  jump bb1  ; @1
bb1 (test):
  %5 = load.slot s0  ; int @1
  %6 = bin.__OP__ %5, %1  ; int @1
  %7 = cmp.__CMP__ %6, %2  ; bool @1
  branch %7, bb2, bb3  ; @1
bb2 (yes):
  %8 = load.slot s0  ; int @1
  %9 = bin.mul %3, %8  ; int @1
  %10 = bin.add %9, %4  ; int @1
  return %10  ; @1
bb3 (no):
  return %2  ; @1
}
'''

LEA_IR = '''func f0 __pa_main() -> int {
  slots: s0=int
bb0 (entry):
  %1 = const.int __COEFF__  ; int @1
  %2 = const.int __DISP__  ; int @1
  jump bb1  ; @1
bb1 (body):
  %3 = load.slot s0  ; int @1
  %4 = bin.mul %3, %1  ; int @1
  %5 = bin.__OP__ %4, %2  ; int @1
  return %5  ; @1
}
'''

MULTIUSE_IR = '''func f0 __pa_main() -> int {
  slots: s0=int
bb0 (entry):
  %1 = const.int 2  ; int @1
  %2 = const.int 0  ; int @1
  %3 = load.slot s0  ; int @1
  %4 = bin.mod %3, %1  ; int @1
  %5 = cmp.eq %4, %2  ; bool @1
  branch %5, bb1, bb2  ; @1
bb1 (yes):
  %6 = bin.add %4, %2  ; int @1
  return %6  ; @1
bb2 (no):
  %7 = bin.add %4, %1  ; int @1
  return %7  ; @1
}
'''


class IntSelectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = Path(__file__).resolve().parents[1] / "tools"
        with patch.object(sys, "path", [str(tools), *sys.path]):
            import pc_irfast_check
            cls.ns = pc_irfast_check.load_ns()

    def emit(self, ir, opt2=1, target="x86_64-sysv", linear_ra=1):
        ns = self.ns
        m = ns["irf_load_module"](ir)
        m.plan.opt2 = opt2
        m.plan.linear_ra = linear_ra
        m.plan.slot_alias = linear_ra
        m.plan.target = target
        for f in m.funcs:
            ns["analyze_func"](m, f)
        return "\n".join(ns["emit_module"](m))

    def test_mod_power_of_two_and_mask_branches_use_testq(self):
        asm = self.emit(BRANCH_IR.replace("__D__", "2").replace("__OP__", "mod").replace("__CMP__", "eq"))
        self.assertIn("testq $1,", asm)
        self.assertNotIn("andq $1,", asm)
        asm = self.emit(BRANCH_IR.replace("__D__", "7").replace("__OP__", "and").replace("__CMP__", "ne"))
        self.assertIn("testq $7,", asm)
        self.assertIn("jne", asm)

    def test_non_power_mod_and_multiple_use_do_not_fuse(self):
        asm = self.emit(BRANCH_IR.replace("__D__", "3").replace("__OP__", "mod").replace("__CMP__", "eq"))
        self.assertNotIn("testq $3,", asm)
        asm = self.emit(MULTIUSE_IR)
        self.assertNotIn("testq $1,", asm)
        self.assertIn("andq $1,", asm)

    def test_affine_mul_add_and_sub_use_lea(self):
        cases = [
            (1, 11, "add", "leaq 11(%rbx)"),
            (2, 9, "add", "leaq 9(%rbx,%rbx,1)"),
            (3, 1, "add", "leaq 1(%rbx,%rbx,2)"),
            (4, 5, "add", "leaq 5(,%rbx,4)"),
            (5, -7, "sub", "leaq -7(%rbx,%rbx,4)"),
            (8, -3, "sub", "leaq -3(,%rbx,8)"),
            (9, 0, "add", "leaq 0(%rbx,%rbx,8)"),
        ]
        for coeff, disp, op, want in cases:
            if op == "sub":
                # LEA_IR's constant is the subtrahend; emit a positive one.
                asm = self.emit(LEA_IR.replace("__COEFF__", str(coeff)).replace("__DISP__", str(-disp)).replace("__OP__", op))
            else:
                asm = self.emit(LEA_IR.replace("__COEFF__", str(coeff)).replace("__DISP__", str(disp)).replace("__OP__", op))
            self.assertIn(want, asm, (coeff, disp, op))
            self.assertNotIn("imulq", asm, (coeff, disp, op))

    def test_unsupported_coefficient_and_disp_fall_back(self):
        asm = self.emit(LEA_IR.replace("__COEFF__", "6").replace("__DISP__", "2").replace("__OP__", "add"))
        self.assertIn("imulq", asm)
        self.assertNotIn("leaq 2(%rbx", asm)
        asm = self.emit(LEA_IR.replace("__COEFF__", "3").replace("__DISP__", "3000000000").replace("__OP__", "add"))
        self.assertIn("imulq", asm)

    def test_lea_requires_registers_and_default_target(self):
        asm = self.emit(LEA_IR.replace("__COEFF__", "3").replace("__DISP__", "1").replace("__OP__", "add"), linear_ra=0)
        self.assertIn("leaq", asm)
        asm = self.emit(BRANCH_IR.replace("__D__", "2").replace("__OP__", "mod").replace("__CMP__", "eq"), target="x86_64-win64")
        self.assertNotIn("testq $1,", asm)


if __name__ == "__main__":
    unittest.main()
