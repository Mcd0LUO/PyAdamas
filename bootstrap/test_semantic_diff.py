"""Regression checks for the differential harness (no native rebuild)."""
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import semantic_diff as diff


class DifferentialTests(unittest.TestCase):
    def test_seed_replay(self):
        programs = diff.CASES["programs"]
        fixed = dict(programs(0, 0))
        self.assertEqual(len(fixed), 16)
        self.assertTrue({"numeric_lookup", "numeric_reinsert", "closure_returns",
                         "iterator_defaults", "async_defaults", "cancel_chain"} <= fixed.keys())
        pair = dict(programs(3, 2))
        self.assertEqual(len(pair), len(fixed) + 8)
        for name, text in programs(4, 1):
            self.assertEqual(pair[name], text)
        for family in diff.CASES["FAMILIES"]:
            self.assertNotEqual(pair[family + "-3"], pair[family + "-4"])
        for text in pair.values():
            compile(text, "case.py", "exec")

    def test_classification(self):
        ok = (0, b"1\n", b"")
        for rc, wanted in [(None, "run_timeout"), (-11, "signal:11"), (1, "exit:1"), (0, "wrong_output")]:
            self.assertEqual(diff.classify(ok, ok, (rc, b"1", b"")), wanted)
        for rc, wanted in [(None, "compile_timeout"), (-6, "compiler_signal:6"), (2, "compile_error:2")]:
            self.assertEqual(diff.classify(ok, (rc, b"", b""), None), wanted)
        self.assertEqual(diff.classify(ok, ok, ok), "ok")

    def test_reduction_keeps_failure_witness(self):
        def signature(a, b):
            return diff.witness(("ok", "wrong_output"), {
                "python": {"stdout": a}, "O2": {"run": {"stdout": b}}})
        expected = signature("noise\n42\n", "noise\n41\n")
        self.assertEqual(expected, signature("42\n", "41\n"))
        self.assertNotEqual(expected, signature("42\n", "40\n"))
        source = "print(0)\nprint(41 + 1)\nprint(2)\n"
        def check(text):
            return expected if "41 + 1" in text else signature("42\n", "40\n")
        self.assertEqual(diff.shrink(source, expected, check, 20)[0], "print(41 + 1)\n")
        self.assertEqual(diff.shrink(source, expected, check, 1)[1], 1)

    def test_end_to_end_fault_and_replay(self):
        # Keep CPython and the reducer real. Inject a deterministic O2-only wrong value.
        execute = diff.execute
        def simulated(cmd, cwd, env, deadline, limit=15):
            if cmd[0] == sys.executable:
                return execute(cmd, cwd, env, deadline, limit)
            if "build" in cmd:
                return 0, b"", b""
            result = execute([sys.executable, "-I", cwd / "case.py"], cwd, env, deadline, limit)
            out = result[1].replace(b"42\n", b"41\n") if cmd[0].stem == "O2" else result[1]
            return result[0], out, result[2]
        source = "x = 41\nprint(0)\nprint(x + 1)\nprint(2)\n"
        args = SimpleNamespace(seed=3, seeds=1, only=None, dev=False, asan=False, shrink=24)
        with tempfile.TemporaryDirectory() as tmp, patch.object(diff, "execute", simulated), \
                patch.dict(diff.CASES, programs=lambda *_: [("fault-3", source)]):
            root = Path(tmp)
            for file in ("pyadamas", "rt.o"):
                (root / file).touch()
            report = dict(cases=[], failures=[])
            with patch.object(sys, "stderr"):
                rc = diff.run(args, root, root, report, time.monotonic() + 20)
            self.assertEqual((rc, report["failures"]), (1, ["fault-3"]))
            self.assertEqual(report["cases"][0]["signature"], ("ok", "wrong_output"))
            self.assertEqual((root / "fault-3/original.py").read_text(), source)
            self.assertEqual((root / "fault-3/reduced.py").read_text(), "x = 41\nprint(x + 1)\n")

    def test_oracle_failure_is_not_a_compiler_bug(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(diff, "execute", return_value=(1, b"", b"")) as run:
            self.assertEqual(diff.compare("bad", "unused", Path(tmp), {}, 0)[0], ("oracle_error",))
            self.assertEqual(run.call_count, 1)

    def test_sanitizer_only_instruments_native_programs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(diff, "execute", return_value=(0, b"", b"")) as run:
            for enabled in (False, True):
                run.reset_mock()
                diff.compare("pass", "compiler", Path(tmp), {}, 0, asan=enabled)
                ref, build0, run0, build2, run2 = run.call_args_list
                self.assertEqual(ref.args[2], {})
                for compile_call in (build0, build2):
                    self.assertEqual("--asan" in compile_call.args[0], enabled)
                    self.assertEqual(compile_call.args[2], {})
                for execute_call in (run0, run2):
                    env = execute_call.args[2]
                    if enabled:
                        self.assertIn("detect_leaks=1", env["ASAN_OPTIONS"])
                        self.assertEqual(env["PYADAMAS_GC_THRESHOLD_MB"], "1")
                    else:
                        self.assertEqual(env, {})

    def test_budget(self):
        with self.assertRaises(TimeoutError):
            diff.execute([], None, {}, time.monotonic() - 1)
        rc, _, _ = diff.execute([sys.executable, "-c", "while True: pass"], None, {},
                                time.monotonic() + 5, 0.1)
        self.assertIsNone(rc)


if __name__ == "__main__":
    unittest.main()
