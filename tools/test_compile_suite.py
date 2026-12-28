#!/usr/bin/env python3
"""Compile suite evidence tests; no compiler or program is started."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compile_suite as cs  # noqa: E402


class CompileSuiteTests(unittest.TestCase):
    def check(self, needle="expected"):
        return cs.check_diag(Path("compiler"), Path("case.py"), needle, "check", {}, 1, Path("."))

    def test_only_source_rejection_matches(self):
        for rc, state in ((2, "ok"), (1, "wrong_rc"), (124, "wrong_rc"), (-6, "signal"),
                          (3, "wrong_rc"), (0, "accepted"), (0xC0000005, "wrong_rc")):
            with self.subTest(rc=rc), patch.object(cs, "run_cmd", return_value=(rc, "", "expected", 0.1)):
                row = self.check()
                self.assertEqual((row["state"], row["rc"]), (state, rc))
        with patch.object(cs, "run_cmd", return_value=(2, "", "other", 0.1)):
            self.assertEqual(self.check()["state"], "wrong_diagnostic")
            self.assertEqual(self.check("  ")["state"], "missing_expectation")

    def test_process_errors_are_not_rejections(self):
        timeout = subprocess.TimeoutExpired("compiler", 1, output=b"expected", stderr=b"expected")
        for exc, state in ((timeout, "timeout"), (OSError("expected"), "launch_error")):
            with self.subTest(state=state), patch.object(subprocess, "run", side_effect=exc):
                row = self.check()
                self.assertEqual(row["state"], state)
                self.assertIsNone(row["rc"])

    def test_both_unsupported_stages_must_reject(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "case.py"
            src.write_text("# unsupported: expected\n", encoding="utf-8")
            check = (2, "", "expected", 0.1)
            for rc, text, state in ((2, "expected", "ok"), (2, "other", "wrong_diagnostic"),
                                    (0, "", "accepted_build"), (-6, "expected", "signal"),
                                    (None, "expected", "timeout"), (1, "expected", "wrong_rc")):
                with self.subTest(state=state), patch.object(cs, "run_cmd", side_effect=[check, (rc, "", text, 0.2)]):
                    result = cs.run_unsupported_case(Path("compiler"), None, src, 1)
                    self.assertEqual((result["state"], result["ms"], result["rc"]), (state, 300, rc))
                    self.assertEqual([(r["stage"], r["ms"]) for r in result["stages"]],
                                     [("check", 100), ("build", 200)])
            with patch.object(cs, "run_cmd", return_value=(2, "", "other", 0.1)) as run:
                result = cs.run_unsupported_case(Path("compiler"), None, src, 1)
                self.assertEqual(result["state"], "wrong_diagnostic")
                run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
