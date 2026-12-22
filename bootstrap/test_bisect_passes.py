"""Exercise the pass bisector with a fake compiler, without a native build."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest


TOOL = Path(__file__).resolve().parents[1] / "tools" / "bisect_passes.py"
NAMES = "fold dce inline fold dce fold rc emit".split()


def fake(mode, literal):
    env = os.environ
    assert literal == "a b; $PATH *"
    assert env["PYADAMAS_NO_PROGCACHE"] == "1"
    assert "PYADAMAS_MODCACHE" not in env
    (Path(env["PYADAMAS_CACHE_DIR"]) / "used").touch(exist_ok=False)
    if mode == "timeout":
        time.sleep(15)
    if mode == "signal":
        os.kill(os.getpid(), signal.SIGTERM)
    if "PYADAMAS_PASS_LIMIT" not in env:
        assert env["PYADAMAS_PASS_TRACE"] == "1"
        print("unrelated diagnostic", file=sys.stderr)
        for i, name in enumerate(NAMES, 1):
            if mode == "truncated" and i > 1:
                break
            if mode == "missing" or (mode == "gap" and i == 3):
                continue
            print(f"pass-trace index={i} name={name} us=10", file=sys.stderr)
        if mode == "duplicate":
            print("pass-trace index=1 name=fold us=0", file=sys.stderr)
        if mode == "malformed":
            print("pass-trace index=9", file=sys.stderr)
        n = len(NAMES)
    else:
        assert "PYADAMAS_PASS_TRACE" not in env
        n = int(env["PYADAMAS_PASS_LIMIT"])
    if mode == "truncated":
        return int(n >= 2)
    failed = n == 2 if mode == "transient" else n >= int(mode)
    return 17 if failed else 0


class BisectTests(unittest.TestCase):
    def run_case(self, mode, *options, expected=0):
        env = dict(os.environ, PYADAMAS_PASS_LIMIT="77", PYADAMAS_PASS_TRACE="bad",
                   PYADAMAS_MODCACHE="invalid", PYADAMAS_CACHE_DIR="invalid")
        cmd = [sys.executable, str(TOOL), *options, "--", sys.executable, __file__,
               "--fake", mode, "a b; $PATH *"]
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
        if "--json" in options:
            self.assertEqual(result.stdout, "")
            return json.loads(Path(options[options.index("--json") + 1]).read_text(encoding="utf-8"))
        return json.loads(result.stdout)

    def test_binary_order_and_cold_probes(self):
        with tempfile.TemporaryDirectory() as folder:
            report = self.run_case("6", "--json", str(Path(folder) / "report.json"))
        self.assertEqual(report["status"], "found")
        self.assertEqual(report["first_failure"], dict(index=6, name="fold", us=10))
        self.assertEqual([p["name"] for p in report["passes"]], NAMES)
        probes = report["probes"]
        self.assertEqual([p["limit"] for p in probes], [None, 0, 4, 6, 5])
        self.assertEqual([p["returncode"] for p in probes], [17, 0, 0, 17, 0])

    def test_endpoints(self):
        for n in (1, len(NAMES)):
            self.assertEqual(self.run_case(str(n))["first_failure"]["index"], n)
        self.assertEqual(self.run_case("0", expected=1)["status"], "baseline_failed")
        self.assertEqual(self.run_case("9", expected=1)["status"], "full_passed")

    def test_transient(self):
        self.assertEqual(self.run_case("transient", expected=1)["status"], "full_passed")
        report = self.run_case("transient", "--linear")
        self.assertEqual(report["first_failure"]["index"], 2)
        self.assertEqual([p["limit"] for p in report["probes"]], [None, 0, 1, 2])

    def test_invalid_trace(self):
        for mode in ("gap", "duplicate", "missing", "malformed"):
            with self.subTest(mode=mode):
                report = self.run_case(mode, expected=2)
                self.assertIn("pass-trace", report["error"])
                self.assertIsNone(report["first_failure"])

    def test_truncated_tail_is_not_a_failure_boundary(self):
        for flags in ([], ["--linear"]):
            report = self.run_case("truncated", *flags, expected=2)
            self.assertIsNone(report["first_failure"])
            self.assertIn("incomplete pass-trace", report["error"])

    def test_timeout(self):
        report = self.run_case("timeout", "--timeout", "0.2", expected=2)
        self.assertEqual(report["probes"][0]["outcome"], "timeout")

    @unittest.skipUnless(os.name == "posix", "POSIX signal exit codes")
    def test_signal(self):
        report = self.run_case("signal", expected=2)
        self.assertEqual(report["probes"][0]["returncode"], -signal.SIGTERM)
        self.assertEqual(report["probes"][0]["outcome"], "signal")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fake"]:
        sys.exit(fake(*sys.argv[2:]))
    unittest.main()
