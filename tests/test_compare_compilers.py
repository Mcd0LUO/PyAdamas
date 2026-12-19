#!/usr/bin/env python3
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import compare_compilers as bench


class CompilerBench(unittest.TestCase):
    def test_rotates_and_excludes_warmup(self):
        order = []

        def fake(binary, opt, case, dest, env):
            order.append((binary, opt))
            return {"ns": 1, "rss_kib": 2, "sha256": case + str(opt)}

        with patch.object(bench, "compile_one", fake):
            rows = bench.measure({"a": "A", "b": "B"}, ["case"], 4, None)
        self.assertEqual(len(order), 20)
        self.assertEqual(len(rows), 16)
        self.assertEqual({r["round"] for r in rows}, set(range(4)))
        for opt in [0, 2]:
            first = [r["binary"] for r in rows if r["opt"] == opt][::2]
            self.assertEqual(first.count("a"), 2)

    def test_assembly_mismatch_aborts(self):
        with patch.object(bench, "compile_one", side_effect=[{"sha256": "a"}, {"sha256": "b"}]):
            with self.assertRaisesRegex(ValueError, "assembly differs"):
                bench.measure({"a": "A", "b": "B"}, ["case"], 1, None)

    def test_time_sums_but_memory_takes_max(self):
        rows = [{"binary": label, "opt": opt, "round": 0,
                 "cases": {"x": {"ns": n * 1000000, "rss_kib": 90},
                           "y": {"ns": n * 2000000, "rss_kib": n * 100}}}
                for opt in (0, 2) for label, n in (("first", 2), ("last", 1))]
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            bench.summarize(rows, ["first", "last"])
        self.assertIn("O2 last: 3.00 (-50.00%) ms, 100.00 (-50.00%) KiB", output.getvalue())

    def test_cli_stages_equal_paths_without_overwriting_outputs(self):
        def inspect_paths(binaries, cases, rounds, dest):
            first, second = binaries.values()
            self.assertEqual(first.parent, second.parent)
            self.assertEqual(len(first.name), len(second.name))
            self.assertNotEqual(first, second)
            self.assertEqual(first.read_bytes(), b"old")
            self.assertEqual(second.read_bytes(), b"new")
            self.assertFalse(first.is_symlink())
            return []

        with tempfile.TemporaryDirectory() as tmp:
            a, b, report = [Path(tmp) / f for f in ("a", "long-name", "report.json")]
            a.write_bytes(b"old")
            b.write_bytes(b"new")
            args = ["compare", "--cpu", "0", "--json", str(report), f"a={a}", f"b={b}"]
            with patch.object(sys, "argv", args), patch.object(os, "sched_setaffinity", create=True), \
                    patch.object(bench, "measure", inspect_paths), patch.object(bench, "summarize"):
                bench.main()
                saved = report.read_bytes()
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    bench.main()
                self.assertEqual(report.read_bytes(), saved)

    @unittest.skipUnless(sys.platform == "linux", "Linux wait4")
    def test_failed_compiler_cannot_reuse_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "program.s"
            dest.write_text("old")
            with self.assertRaises(RuntimeError):
                bench.compile_one("/bin/false", 0, "case", dest, os.environ)
            self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
