"""Unit checks for isolation and strict classification in the R75 guard."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import selfhost_standalone as gate


class IndependentTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=gate.ROOT / "tools")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_history_is_advisory_and_order_only(self):
        import json
        a, b = self.root/"a.py", self.root/"b.py"
        a.write_text("# large source")
        b.write_text("#")
        history = self.root/"prior.json"
        cases = [a, b]
        rows = [dict(file=a.name, seconds=1), dict(file=b.name, seconds=4)]
        doc = dict(failures=0, opt=2, cases=rows)
        self.assertEqual(gate.schedule_cases(cases, 2, history, 1), (cases, "source"))
        history.write_text(json.dumps(doc))
        self.assertEqual(gate.schedule_cases(cases, 2, history, 1), ([b, a], "history-head"))
        self.assertEqual(gate.schedule_cases(cases, 0, history, 1), (cases, "source"))
        for invalid in ("{", json.dumps(dict(doc, failures=1)), json.dumps(dict(doc, cases=rows[:1])),
                        json.dumps(dict(doc, cases=rows + rows)),
                        json.dumps(dict(doc, cases=[rows[0], dict(rows[1], seconds="nan")]))):
            history.write_text(invalid)
            self.assertEqual(gate.schedule_cases(cases, 2, history, 1), ([a, b], "source"))

    def test_execution_guard_locks_only_while_running(self):
        import fcntl
        for name in ("276_urllib_basic.py", "180_codepoint_perf.py", "530_os_pysig.py"):
            src = self.root / name
            src.touch()
            previous = os.sched_getaffinity(0)
            with src.open("rb") as other:
                with self.assertRaisesRegex(RuntimeError, "interrupted"):
                    with gate.execution_guard(src, min(previous)):
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        if name.startswith("180"):
                            self.assertEqual(os.sched_getaffinity(0), {min(previous)})
                        raise RuntimeError("interrupted")
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(os.sched_getaffinity(0), previous)

    def test_environment_cannot_discover_repository_stage0(self):
        poison = {"PYADAMAS_STAGE0_BIN": "/bin/true", "PYADAMAS_FORCE_STAGE0": "1",
                  "GIT_DIR": str(gate.ROOT / ".git"), "CANON_IR_TEXT": "1"}
        driver = self.root / "reject"
        driver.write_text("#!/bin/sh\necho isolated-driver >&2\nexit 37\n")
        driver.chmod(0o700)
        with patch.dict(os.environ, poison):
            env = gate.install(self.root, driver, Path("/bin/false"))
        self.assertFalse(set(poison).intersection(env))
        self.assertEqual(env["PYADAMAS_NO_FALLBACK"], "1")
        self.assertFalse((self.root / "bin/pyadamas-stage0").exists())
        rc, _, err, _, timeout = gate.matrix.run_cmd(
            [self.root / "bin/pyadamas", "--version"], 5, self.root, env)
        self.assertFalse(timeout)
        self.assertEqual(rc, 37)
        self.assertEqual(err.strip(), "isolated-driver")

    def test_fixed_output_preserves_interleaved_diagnostics(self):
        prog = self.root / "mixed"
        prog.write_text("#!/bin/sh\necho one\necho two >&2\necho three\n")
        prog.chmod(0o700)
        rc, out, err, _, truncated, timed = gate.matrix.run_prog(
            str(prog), str(self.root), os.environ.copy(), 5, merge_stderr=True)
        self.assertEqual((rc, out, err, truncated, timed),
                         (0, b"one\ntwo\nthree\n", "", False, False))

    def test_checked_in_oracle_and_per_case_flags(self):
        def execute(lane, src, opt, pkg, temp, env, stage0=None, *, golden=False, timing_cpu=None):
            self.assertTrue(golden)
            self.assertIn(lane, ("standalone", "native"))
            self.assertIsNone(stage0)
            self.assertEqual(env["PYADAMAS_TYPE_TAGS"], "1")
            return "ok", 0, b"not the expected output"
        with patch.object(gate, "run_lane", side_effect=execute) as m:
            row = gate.check_case(gate.CORPUS / "331_type_tags_rc.py", 2, self.root, {}, None)
        self.assertEqual(m.call_count, 2)
        for lane in ("native", "standalone"):
            self.assertEqual(row[lane]["state"], "mismatch")

    def test_program_wait_exit_timeout_and_fallback(self):
        binary = self.root / "fixture"
        binary.write_text("#!/bin/sh\nexit 7\n")
        binary.chmod(0o755)
        def run(timeout):
            return gate.matrix.run_prog(str(binary), str(self.root), dict(os.environ), timeout)
        self.assertEqual(run(5)[0], 7)
        with patch.object(os, "pidfd_open", create=True, side_effect=OSError):
            self.assertEqual(run(5)[0], 7)
        binary.write_text("#!/bin/sh\nexec python3 -c 'import signal;signal.pause()'\n")
        rc, _, _, _, _, timed = run(0.2)
        self.assertEqual((rc, timed), (124, True))

    def test_compiler_rejection_is_distinct_from_build_failures(self):
        for lane in ("native", "standalone"):
            for rc, err, expected in ((2, "unsupported", "reject"),
                                      (3, "module rejected", "module_reject"),
                                      (1, "assembler failed", "asm"),
                                      (1, "link failed", "link"),
                                      (1, "unknown", "compiler_error"),
                                      (2, "uncaught IndexError", "compiler_error")):
                with self.subTest(lane=lane, err=err), tempfile.TemporaryDirectory() as td, patch.object(
                        gate.matrix, "run_cmd", return_value=(rc, b"", err, 1, False)) as cmd:
                    state, _, _ = gate.run_lane(lane, gate.DISPATCH, 2, self.root, Path(td), {})
                    self.assertEqual(state, expected)
                    self.assertEqual(cmd.call_args.args[0][1:3], ["build", "-O2"])

    def test_nested_crash_is_not_an_unsupported_feature(self):
        for rc, expected in [(1, "reject"), (139, "compiler_error")]:
            err = f"自举编译器拒绝/不支持 rc={rc}（error）"
            with tempfile.TemporaryDirectory() as td, patch.object(
                    gate.matrix, "run_cmd", return_value=(2, b"", err, 1, False)):
                state, _, _ = gate.run_lane("standalone", gate.QUEENS, 2, self.root, Path(td), {})
                self.assertEqual(state, expected)

    def test_fingerprint_changes_on_guard_input_change(self):
        other = self.root / "wrapper"
        other.write_bytes(b"one")
        with patch.object(gate, "WRAPPER", other):
            before = gate.fingerprint()
            other.write_bytes(b"two")
            self.assertNotEqual(before, gate.fingerprint())

    def test_foreign_binding_inputs_invalidate_fixedpoint(self):
        files = set(gate.guard_inputs())
        for name in ("stdlib/_shutilc.cpya", "stdlib/gzip_glue.c", "stdlib/zlib.cpya",
                     "stdlib/cblas.cpya", "tests/run/cblas.cpya"):
            self.assertIn(gate.ROOT / name, files)
        for case in gate.EXTRA:
            self.assertIn(case, files)
            if case != gate.QUEENS:  # The benchmark has a built-in oracle.
                self.assertTrue(gate.matrix.expected_stdout(str(case)))

    def test_oracles_are_not_empty(self):
        self.assertEqual(len(set(gate.REQUIRED)), len(gate.REQUIRED))
        for name in gate.REQUIRED:
            self.assertTrue(gate.matrix.expected_stdout(str(gate.CORPUS / name)), name)


if __name__ == "__main__":
    unittest.main()
