"""Native compile/link/run checks for opt-in temporary object elimination."""

from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"


class EscapeNativeTests(unittest.TestCase):
    def run_case(self, source, flags):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "case.py"
            out = root / "case.s"
            exe = root / "case"
            src.write_text(source)
            env = dict(os.environ)
            env["CANON_IR_TEXT"] = "1"
            expected = subprocess.check_output([sys.executable, str(src)], timeout=60)
            proc = subprocess.run(
                [str(COMPILER), str(src), str(out), "--mode=canonical", *flags],
                cwd=root, env=env, capture_output=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            ir = (root / "case.s.ir").read_text()
            subprocess.run(["cc", "-o", str(exe), str(out),
                            str(COMPILER.parent / "rt.o"), "-lm", "-ldl", "-lpthread"],
                           check=True, cwd=root)
            actual = subprocess.check_output([str(exe)], timeout=60)
            return ir, proc.stderr.decode("utf-8", "replace"), expected, actual

    def test_temporary_point_projection_native(self):
        source = (
            "class Point:\n"
            "    def __init__(self, x: int, y: int) -> None:\n"
            "        self.x = x\n"
            "        self.y = y\n\n"
            "def hot(n: int) -> int:\n"
            "    s: int = 0\n"
            "    i: int = 0\n"
            "    while i < n:\n"
            "        s = (s + Point(i, i + 1).x) % 1000003\n"
            "        i = i + 1\n"
            "    return s\n\n"
            "print(hot(1000))\n")
        base_ir, _, expected, base_out = self.run_case(
            source, ("--opt=fold,inline",))
        esc_ir, trace, _, esc_out = self.run_case(
            source, ("--opt=fold,inline,escape", "--opt-report"))
        self.assertEqual(base_out, expected)
        self.assertEqual(esc_out, expected)
        self.assertIn("obj.new", base_ir)
        self.assertLess(esc_ir.count("obj.new"), base_ir.count("obj.new"))
        self.assertRegex(trace, r"opt=escape lists=0 tuples=0 changed_funcs=[1-9][0-9]* objects=[1-9][0-9]*")

    def test_full_o2_chain_escape_after_inline_native(self):
        tools = str(ROOT / "tools")
        sys.path.insert(0, tools)
        try:
            import p22_bench
        finally:
            sys.path.pop(0)
        plan = list(p22_bench.load_pipe_plan(ROOT))
        self.assertIn("inline", plan)
        self.assertNotIn("escape", plan)
        idx = plan.index("inline")
        full_chain = ",".join(plan)
        escape_chain = ",".join(plan[:idx + 1] + ["escape"] + plan[idx + 1:])
        source = (
            "class Point:\n"
            "    def __init__(self, x: int, y: int) -> None:\n"
            "        self.x = x\n"
            "        self.y = y\n\n"
            "def hot(n: int) -> int:\n"
            "    s: int = 0\n"
            "    i: int = 0\n"
            "    while i < n:\n"
            "        s = (s + Point(i, i + 1).x) % 1000003\n"
            "        i = i + 1\n"
            "    return s\n\n"
            "print(hot(1000))\n")
        base_ir, _, expected, base_out = self.run_case(
            source, ("--opt-level=2", "--opt=" + full_chain))
        esc_ir, trace, _, esc_out = self.run_case(
            source, ("--opt-level=2", "--opt=" + escape_chain, "--opt-report"))
        self.assertEqual(base_out, expected)
        self.assertEqual(esc_out, expected)
        self.assertIn("obj.new", base_ir)
        self.assertLess(esc_ir.count("obj.new"), base_ir.count("obj.new"))
        self.assertRegex(trace, r"opt=escape lists=0 tuples=0 changed_funcs=[1-9][0-9]* objects=[1-9][0-9]*")

    def test_risky_classes_keep_native_allocations(self):
        cases = {
            "inherit": (
                "class Base:\n"
                "    def __init__(self, x: int) -> None:\n"
                "        self.x = x\n\n"
                "class Point(Base):\n"
                "    def __init__(self, x: int, y: int) -> None:\n"
                "        self.x = x\n"
                "        self.y = y\n\n"
                "def hot(n: int) -> int:\n"
                "    return Point(n, n + 1).x\n\n"
                "print(hot(7))\n"),
            "side_effect": (
                "class Point:\n"
                "    def __init__(self, x: int) -> None:\n"
                "        print(\"init\", x)\n"
                "        self.x = x\n\n"
                "def hot(n: int) -> int:\n"
                "    return Point(n).x\n\n"
                "print(hot(4))\n"),
            "keyword": (
                "class Point(metaclass=type):\n"
                "    def __init__(self, x: int) -> None:\n"
                "        self.x = x\n\n"
                "def hot(n: int) -> int:\n"
                "    return Point(n).x\n\n"
                "print(hot(5))\n"),
        }
        for name, source in cases.items():
            with self.subTest(case=name):
                base_ir, _, expected, base_out = self.run_case(
                    source, ("--opt=fold,inline",))
                esc_ir, trace, _, esc_out = self.run_case(
                    source, ("--opt=fold,inline,escape", "--opt-report"))
                self.assertEqual(base_out, expected)
                self.assertEqual(esc_out, expected)
                self.assertEqual(esc_ir.count("obj.new"), base_ir.count("obj.new"))
                self.assertIn("opt=escape lists=0 tuples=0 changed_funcs=0", trace)
                self.assertNotIn("objects=", trace)


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
