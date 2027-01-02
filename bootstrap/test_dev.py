"""Model-only developer focus tests. Never build or invoke Gate."""
import contextlib
import io
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dev
import impact


class FocusTests(unittest.TestCase):
    def setUp(self):
        self.output = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.output))
        self.enterContext(contextlib.chdir(ROOT))

    def test_changed_first_and_stable_family_order(self):
        paths = ["runtime/selfhost/sort_mod.py", "src/lower/call_bind.py", "./tests/run/call_binding_errors.py",
                 "tests/run/call_binding_errors.py"]
        expected = ["call_binding_errors", "star_argument_order", "call_keyword_conflicts",
                    "sort_nested_comparator", "sort_path_key", "sort_merge_workspace"]
        with patch.object(subprocess, "run") as run:
            run.return_value.returncode = 7
            self.assertEqual(dev.focus(paths), 7)
            run.assert_called_once_with(["bash", "tools/checkall.sh",
                                         *(v for n in expected for v in ("--case", n + ".py"))])
            self.assertEqual(dev.select_cases(paths[::-1]), [f"tests/run/{n}.py" for n in expected])

    def test_storage_and_abi(self):
        self.assertEqual(dev.affected(["runtime/selfhost/list_compare_finish.py", "runtime/rt_gc.c",
                                       "src/backend/machine_abi.py"]), 0)
        text = self.output.getvalue()
        for word in ("container_numeric_precision.py", "rc_ownership_transfer.py",
                     "test_machine_abi_argument_banks", "runtime: ASan", "gate: --merge"):
            self.assertIn(word, text)
        self.assertNotIn("uncovered:", text)

    def test_abi_model_failure_stops_before_gate(self):
        with patch.object(subprocess, "run") as run:
            run.return_value.returncode = 1
            self.assertEqual(dev.focus(["src/backend/machine_abi.py"]), 1)
            run.assert_called_once_with([sys.executable, "-B", "bootstrap/test_build.py",
                                         "ReentrantLowerTests.test_machine_abi_argument_banks"])

    def test_empty_and_unmapped(self):
        with patch.object(subprocess, "run") as run:
            self.assertEqual(dev.focus([]), 2)
            run.assert_not_called()
            run.return_value.returncode = 0
            self.assertEqual(dev.focus(["src/shared/layout.py", "tools/unknown"]), 0)
            run.assert_called_once_with(["bash", "tools/checkall.sh", "--smoke"])
        self.assertIn("uncovered:", self.output.getvalue())

    def test_deleted_case_plus_valid_case_shares_one_batch(self):
        real_run = subprocess.run
        batches = []

        def intercept(args, **kwargs):
            if args[0] == "bash":
                batches.append(args)
                return subprocess.CompletedProcess(args, 0)
            self.assertEqual(args[:3], [sys.executable, "-B", "-c"])
            return real_run(args, **kwargs)

        with patch.object(subprocess, "run", side_effect=intercept):
            self.assertEqual(dev.focus(["tests/run/deleted_witness.py", "tests/run/star_argument_order.py"]), 0)
        self.assertEqual(len(batches), 1)
        names = batches[0][3::2]
        self.assertEqual(names[0], "star_argument_order.py")
        self.assertIn("nonneg_divmod_constants.py", names)
        self.assertNotIn("deleted_witness.py", names)
        self.assertEqual(len(set(names)), len(names))

    def test_automatic_signals_and_git_paths(self):
        def ok(text):
            return subprocess.CompletedProcess([], 0, text, "")

        with patch.object(subprocess, "run", side_effect=[ok("src/lower/call_bind.py\0"),
                    ok("tests/run/scalar_ops_strings.py\0"), ok("caller sort_helper src/lower/call_bind.py\n")]) as run:
            self.assertEqual(dev.main(["dev", "affected"]), 0)
            self.assertIn("--signals", run.call_args.args[0])
        text = self.output.getvalue()
        self.assertIn("sort_path_key.py", text)
        self.assertLess(text.index("scalar_ops_strings.py"), text.index("star_argument_order.py"))

    def test_diff_symbols_and_direct_not_transitive_callers(self):
        diff = "@@ -4 +4 @@ def helper(x):\n+    return x\n"
        self.assertEqual(impact.changed_symbols(diff + "@@ -3 +3 @@ void *rt_sort(int x)\n+def new():"),
                         ["helper", "rt_sort", "new"])
        with patch.object(impact, "sources", return_value=["sample.py"]), \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, diff)), \
                patch("builtins.open", return_value=io.StringIO(
                    "def helper(x):\n    pass\ndef direct():\n    helper(1)\ndef outer():\n    direct()\n")):
            self.assertEqual(impact.signals(["src/sample.py"]), 0)
        self.assertEqual(self.output.getvalue().splitlines(), ["symbol helper", "caller direct sample.py"])


if __name__ == "__main__":
    unittest.main()
