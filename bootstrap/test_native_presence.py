"""Check native presence dispatch and keyword restrictions in the compiler model."""
import ast
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


class _FakeOS:
    replace = staticmethod(lambda *args: None)

    def __getattr__(self, name):
        return getattr(os, name)


class NativePresence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import pc_irfast_check as pc
            with patch.object(pc, "_splice_code", lambda src: compile(src, "L5_splice.py", "exec")):
                cls.ns = pc.load_ns()
        finally:
            sys.path.pop(0)

    def emit(self, src, level):
        class Sink(io.StringIO):
            def close(self):
                pass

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
        return out.getvalue()

    def test_presence(self):
        case = Path(__file__).resolve().parents[1] / "tests/run/omitted_native_arguments.py"
        for level in (0, 2):
            with self.subTest(level=level):
                asm = self.emit(case.read_text(), level)
                for symbol in ("math_log", "math_log_explicit", "time_localtime_at",
                               "time_gmtime_at", "time_localtime_now", "time_gmtime_now",
                               "random_gseed_auto", "random_gseed_i64", "random_seed_auto",
                               "random_seed_i64", "random_new_auto", "random_new_i64"):
                    self.assertRegex(asm, rf"\bpa_{symbol}\b")

    def test_signatures(self):
        root = Path(__file__).resolve().parents[1] / "stdlib/sigs"

        def args(module, name):
            tree = ast.parse((root / (module + ".pysig")).read_text())
            return next(n.args for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)

        self.assertEqual([a.arg for a in args("os/path", "isdir").args], ["s"])
        self.assertEqual([a.arg for a in args("math", "isclose").kwonlyargs], ["rel_tol", "abs_tol"])
        for module, name in (("math", "log"), ("time", "gmtime"), ("time", "localtime"), ("random", "seed")):
            self.assertIs(args(module, name).defaults[-1].value, Ellipsis)

    def test_keyword_errors(self):
        for expr, reason in (("math.isclose(1., 1.1, 0.2)", "positional"),
                             ("math.isclose(1., 1.1, a=0.2)", "duplicate"),
                             ('os.path.isdir(path=".")', "unknown keyword")):
            with self.subTest(expr=expr), self.assertRaisesRegex(ValueError, reason):
                self.emit(f"import math\nimport os\nprint({expr})\n", 0)
