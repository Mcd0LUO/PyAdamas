#!/usr/bin/env python3
"""Unit tests for win_corpus skip classification and report verification.

Pure logic only; no compiler is launched. Covers skip reasons and opt-ins (openblas,
curl, symlink privilege), header tag parsing, verify_report accepting valid reports and
rejecting tampered ones (undeclared skip reason, count mismatch, compiler hash drift),
and win_fastcc common libs plus fastcc_env mapping.
"""
from pathlib import Path
import sys
import unittest

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import win_corpus as wc  # noqa: E402
import win_fastcc  # noqa: E402


class WinCorpusPolicyTests(unittest.TestCase):
    def test_skip_reasons_and_opt_ins(self):
        self.assertEqual(wc.skip_reason(["posix-only"], True), "posix-only")
        self.assertEqual(wc.skip_reason(["requires-openblas"], True), "requires-openblas")
        self.assertEqual(wc.skip_reason(["requires-openblas"], True, with_openblas=True), "")
        self.assertEqual(wc.skip_reason(["requires-curl"], True), "requires-curl")
        self.assertEqual(wc.skip_reason(["requires-curl"], True, with_curl=True), "")
        self.assertEqual(wc.skip_reason(["requires-symlink"], False), "symlink-privilege")
        self.assertEqual(wc.skip_reason(["requires-symlink"], True), "")
        self.assertEqual(wc.skip_reason(["type-tags", "lang-gaps"], False), "")

    def test_tags_of_reads_head_comments(self):
        self.assertEqual(wc.tags_of(wc.ROOT / "tests/run/exception_class_value_suppress.py"), ["lang-gaps"])

    def sample_report(self):
        return {
            "host": "windows", "target": "x86_64-win64", "opt": 2,
            "compiler_sha256": "c" * 64, "runtime_sha256": "r" * 64,
            "selected": 3, "runnable": 2, "skipped_by_reason": {"posix-only": 1},
            "totals": {"ok": 2, "skipped": 1},
            "cases": [
                {"file": "a.py", "state": "ok", "opt": 2, "rc": 0},
                {"file": "b.py", "state": "ok", "opt": 2, "rc": 0},
                {"file": "c.py", "state": "skipped", "opt": 2,
                 "reason": "posix-only", "tags": ["posix-only"]},
            ],
        }

    def test_verify_report_accepts_valid(self):
        wc.verify_report(self.sample_report(), "c" * 64, "r" * 64, 2, ["c.py", "b.py", "a.py"])

    def test_rejects_invalid_rows_even_with_green_totals(self):
        for index, key, value in (
            (0, "state", "failed"), (0, "state", None), (0, "opt", 0), (0, "opt", 2.0),
            (0, "rc", None), (0, "rc", False), (0, "rc", 1), (0, "reason", "posix-only"),
            (1, "file", "a.py"), (2, "opt", 0), (2, "rc", 0), (2, "tags", []),
            (2, "reason", None), (2, "reason", []),
        ):
            report = self.sample_report()
            row = report["cases"][index]
            if value is None:
                del row[key]
            else:
                row[key] = value
            with self.subTest(row=row), self.assertRaises(ValueError):
                wc.verify_report(report, "c" * 64, "r" * 64, 2)

    def test_recounts_rows_and_skip_reasons(self):
        for field, value in (("runnable", 3), ("totals", {"ok": 1, "skipped": 2}),
                             ("totals", {"ok": 2, "skipped": True}),
                             ("skipped_by_reason", {"requires-curl": 1})):
            report = self.sample_report()
            report[field] = value
            with self.subTest(report=report), self.assertRaises(ValueError):
                wc.verify_report(report, "c" * 64, "r" * 64, 2)

    def test_verify_report_rejects_tampering(self):
        bad_cases = []
        r = self.sample_report()
        r["cases"][1]["state"] = "mismatch"
        r["totals"] = {"ok": 1, "mismatch": 1, "skipped": 1}
        bad_cases.append(r)

        r = self.sample_report()
        r["cases"][2]["reason"] = "mismatch_hidden"
        bad_cases.append(r)

        r = self.sample_report()
        r["compiler_sha256"] = "0" * 64
        bad_cases.append(r)

        r = self.sample_report()
        r["cases"] = r["cases"][:2]
        bad_cases.append(r)

        r = self.sample_report()
        r["selected"] = 2
        bad_cases.append(r)

        for bad in bad_cases:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    wc.verify_report(bad, "c" * 64, "r" * 64, 2, ["a.py", "b.py", "c.py"])

    def test_win_fastcc_includes_zlib_and_env_helper(self):
        self.assertIn("z", win_fastcc._COMMON_WIN_LIBS)
        self.assertEqual(win_fastcc.fastcc_env(None), {})
        self.assertEqual(
            win_fastcc.fastcc_env("C:/tmp/fastcc.exe"),
            {"PYADAMAS_WIN64_AS": "as", "PYADAMAS_CC": "C:/tmp/fastcc.exe"},
        )


if __name__ == "__main__":
    unittest.main()
