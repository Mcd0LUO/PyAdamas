"""Targeted CPython tests for tools/p22_bench.py."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import p22_bench


FAKE_COMPILER = r'''#!/usr/bin/env python3
import os, sys, time
from pathlib import Path
args = sys.argv[1:]
if args and args[0] == "--version":
    print("fake-p22-compiler 1.0")
    sys.exit(0)
if len(args) < 2:
    sys.exit(2)
src, out = args[0], args[1]
spec = "pipe"
report = False
for a in args[2:]:
    if a.startswith("--opt="):
        spec = a[6:]
    elif a == "--opt-report":
        report = True
if os.environ.get("FAKE_COMPILER_FAIL") == "1":
    print("fake compile failure", file=sys.stderr)
    sys.exit(3)
if os.environ.get("FAKE_COMPILER_SLEEP"):
    time.sleep(float(os.environ["FAKE_COMPILER_SLEEP"]))
if os.environ.get("FAKE_COMPILER_MUTATE_SELF") == "1":
    with open(__file__, "a", encoding="utf-8") as f:
        f.write("# mutated\n")
if os.environ.get("FAKE_MUTATE_PATH"):
    with open(os.environ["FAKE_MUTATE_PATH"], "ab") as f:
        f.write(b"x")
if spec == "pipe":
    kind = "base"
elif "escape" in spec:
    kind = "escape"
elif "sccp" in spec or "gvn" in spec or "dse" in spec:
    kind = "p22"
else:
    kind = "base"
Path(out).write_text("asm " + kind + "\n")
Path(out + ".ir").write_text("ir " + kind + "\n")
if report:
    lines = []
    if "," in spec:
        lines.append("opt=chain " + spec)
    if "sccp" in spec:
        lines.append("opt=sccp folded_branches=1 unreachable_blocks=1 changed_funcs=1")
    if "gvn" in spec:
        lines.append("opt=gvn reused_exprs=0 reused_loads=1 changed_funcs=1")
    if "dse" in spec:
        lines.append("opt=dse deleted_stores=1 changed_funcs=1")
    if "escape" in spec:
        lines.append("opt=escape lists=2 tuples=2 changed_funcs=1")
    for line in lines:
        print(line, file=sys.stderr)
'''

FAKE_CC = r'''#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
out = None
i = 0
while i < len(args):
    if args[i] == "-o":
        out = args[i + 1]
        i += 2
        continue
    i += 1
if out is None:
    sys.exit(2)
if os.environ.get("FAKE_CC_FAIL") == "1":
    sys.exit(3)
with open(out, "w", encoding="utf-8") as f:
    f.write("#!/bin/sh\nprintf 'ok\\n'\n")
os.chmod(out, 0o755)
'''


class P22BenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="p22-bench-test-")
        cls.tmpdir = Path(cls.tmp.name)
        cls.compiler = cls.tmpdir / "fake_compiler.py"
        cls.compiler.write_text(FAKE_COMPILER)
        cls.compiler.chmod(0o755)
        cls.cc = cls.tmpdir / "fake_cc.py"
        cls.cc.write_text(FAKE_CC)
        cls.cc.chmod(0o755)
        cls.rt = cls.tmpdir / "rt.o"
        cls.rt.write_bytes(b"fake-rt")
        cls.samples = cls.tmpdir / "samples"
        cls.samples.mkdir()
        (cls.samples / "case.py").write_text("print('ok')\n")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def env(self, **extra):
        env = dict(os.environ)
        for key in ("FAKE_COMPILER_FAIL", "FAKE_COMPILER_SLEEP", "FAKE_CC_FAIL",
                    "FAKE_COMPILER_MUTATE_SELF", "FAKE_MUTATE_PATH"):
            env.pop(key, None)
        env.update(extra)
        return env

    def run_tool(self, json_path, *flags, env=None, compiler=None):
        argv = [sys.executable, str(ROOT / "tools/p22_bench.py"),
                "--compiler", str(compiler or self.compiler), "--rt", str(self.rt),
                "--cc", str(self.cc), "--sample-dir", str(self.samples),
                "--samples", "case.py", "--json", str(json_path),
                "--no-pin", *flags]
        return subprocess.run(argv, cwd=str(ROOT), env=env or self.env(),
                              capture_output=True, text=True, timeout=60)

    def test_plan_and_chain_builder(self):
        plan = p22_bench.load_pipe_plan(ROOT)
        self.assertEqual(plan[-1], "scalar_ssa")
        self.assertIn("unroll_const_loops", plan)
        self.assertIn("vbounds", plan)
        self.assertGreaterEqual(plan.count("dict_tryget"), 2)
        chains = p22_bench.build_chains(plan)
        self.assertEqual(chains["baseline"], ",".join(plan))
        self.assertEqual(p22_bench.chain_parts(chains["baseline"]), plan)
        p22_parts = p22_bench.chain_parts(chains["p22"])
        self.assertEqual(len(p22_parts), len(plan) + 3)
        self.assertEqual(p22_parts[-4:], ["sccp", "gvn", "dse", "scalar_ssa"])
        esc_parts = p22_bench.chain_parts(chains["escape"])
        self.assertEqual(len(esc_parts), len(plan) + 4)
        self.assertEqual(esc_parts[-5:],
                         ["sccp", "gvn", "dse", "escape", "scalar_ssa"])
        self.assertEqual(esc_parts[:-5], plan[:-1])
        with self.assertRaises(p22_bench.BenchError):
            p22_bench.chain_with_extras(plan[:-1], ())
        with self.assertRaises(p22_bench.BenchError):
            p22_bench.chain_with_extras(plan, ("sccp", "fold"))
        with self.assertRaises(p22_bench.BenchError):
            p22_bench.chain_with_extras(plan, ("",))

    def test_report_parsing_and_stats(self):
        text = ("opt=chain sccp,gvn,dse\n"
                "opt=sccp folded_branches=3 unreachable_blocks=1 changed_funcs=2\n"
                "opt=gvn reused_exprs=4 reused_loads=5 changed_funcs=1\n"
                "opt=dse deleted_stores=6 changed_funcs=1\n"
                "opt=escape lists=2 tuples=3 changed_funcs=1\n")
        reports = p22_bench.parse_opt_reports(text)
        self.assertEqual(len(reports), 5)
        self.assertEqual(p22_bench.require_report(reports, "sccp")["fields"],
                         {"folded_branches": 3, "unreachable_blocks": 1, "changed_funcs": 2})
        self.assertEqual(p22_bench.require_report(reports, "escape")["fields"],
                         {"lists": 2, "tuples": 3, "changed_funcs": 1})
        self.assertEqual(p22_bench.find_chain_report(reports)["line"],
                         "opt=chain sccp,gvn,dse")
        with self.assertRaises(p22_bench.BenchError):
            p22_bench.require_report(reports, "missing")
        with self.assertRaises(p22_bench.BenchError):
            p22_bench.require_report([{"line": "opt=dse changed_funcs=1",
                                       "pass": "dse", "fields": {"changed_funcs": 1}}],
                                      "dse")
        self.assertEqual(p22_bench.summary_ms([1.0, 3.0, 2.0])["median_ms"], 2.0)
        self.assertEqual(p22_bench.ratio_median([2.0, 4.0], [1.0, 2.0]), 2.0)
        self.assertEqual(p22_bench.parse_variants("p22,baseline"),
                         ["baseline", "p22"])
        with self.assertRaises(p22_bench.BenchError):
            p22_bench.parse_variants("p22")
        with self.assertRaises(p22_bench.BenchError):
            p22_bench.parse_variants("baseline,other")

    def test_cli_success_and_report(self):
        out = self.tmpdir / "success.json"
        proc = self.run_tool(out, "--variants", "baseline,p22,escape",
                             "--rounds", "2", "--warmup", "1",
                             "--min-run-ms", "0", "--timeout", "5",
                             "--time-budget", "30")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("p22_bench: OK", proc.stdout)
        data = json.loads(out.read_text())
        self.assertEqual(data["schema"], 1)
        self.assertEqual(data["measurement"]["rounds"], 2)
        self.assertEqual(len(data["measurement"]["round_orders"]), 2)
        for order in data["measurement"]["round_orders"]:
            self.assertEqual(sorted(order), ["baseline", "escape", "p22"])
        self.assertFalse(data["measurement"]["timing_opt_report"])
        self.assertTrue(data["measurement"]["counts_collected_separately"])
        pipe = data["pipeline"]
        self.assertEqual(pipe["pipe_plan"][-1], "scalar_ssa")
        self.assertEqual(pipe["baseline_chain"], ",".join(pipe["pipe_plan"]))
        self.assertEqual(pipe["baseline_chain_length"], pipe["pipe_plan_length"])
        self.assertEqual(pipe["p22_chain_length"], pipe["pipe_plan_length"] + 3)
        self.assertEqual(pipe["escape_chain_length"], pipe["pipe_plan_length"] + 4)
        self.assertIn("sha256", data["compiler"])
        self.assertIn("sha256", data["runtime_object"])
        self.assertEqual(data["compiler"]["start_sha256"],
                         data["compiler"]["end_sha256"])
        self.assertEqual(data["runtime_object"]["start_sha256"],
                         data["runtime_object"]["end_sha256"])
        self.assertIn("cpu_model", data["platform"])
        self.assertEqual(len(data["samples"]), 1)
        sample = data["samples"][0]
        self.assertEqual(sample["name"], "case.py")
        self.assertTrue(sample["equivalence"]["pipe_vs_baseline_asm_equal"])
        self.assertTrue(sample["equivalence"]["pipe_vs_baseline_ir_equal"])
        self.assertTrue(sample["equivalence"]["pipe_output_matches_cpython"])
        counts = sample["counts"]
        for name in ("sccp", "gvn", "dse", "escape"):
            self.assertIn(name, counts["single"])
        self.assertIn("p22", counts["chain"])
        self.assertIn("escape", counts["chain"])
        self.assertIn("escape", counts["chain"]["escape"]["passes"])
        for variant in ("baseline", "p22", "escape"):
            v = sample["variants"][variant]
            self.assertEqual(v["compile_ms"]["n"], 2)
            self.assertEqual(v["run_ms"]["n"], 2)
            self.assertTrue(v["output_matches_cpython"])
            self.assertTrue(v["output_matches_baseline"])
            self.assertEqual(v["output_bytes"], 3)
            self.assertIn("asm", v["sha256"])
            self.assertIn("ir", v["sha256"])
            self.assertIn("exe_sha256", v)
            self.assertIn("asm_bytes", v["sizes"])
        self.assertIn("ratios_vs_baseline", sample["variants"]["p22"])
        self.assertIn("ratios_vs_baseline", sample["variants"]["escape"])

    def test_cli_fail_closed_timeout_and_existing_report(self):
        fail_json = self.tmpdir / "fail.json"
        proc = self.run_tool(fail_json, "--variants", "baseline", "--rounds", "1",
                             "--warmup", "0", "--min-run-ms", "0",
                             "--timeout", "5", "--time-budget", "30",
                             env=self.env(FAKE_COMPILER_FAIL="1"))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("p22_bench: error:", proc.stderr)
        self.assertFalse(fail_json.exists())
        slow_json = self.tmpdir / "slow.json"
        proc = self.run_tool(slow_json, "--variants", "baseline", "--rounds", "1",
                             "--warmup", "0", "--min-run-ms", "0",
                             "--timeout", "0.2", "--time-budget", "30",
                             env=self.env(FAKE_COMPILER_SLEEP="5"))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("timed out", proc.stderr)
        self.assertFalse(slow_json.exists())
        short_json = self.tmpdir / "short.json"
        proc = self.run_tool(short_json, "--variants", "baseline", "--rounds", "1",
                             "--warmup", "0", "--min-run-ms", "100000",
                             "--timeout", "5", "--time-budget", "30")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("too short", proc.stderr)
        self.assertFalse(short_json.exists())
        existing = self.tmpdir / "existing.json"
        existing.write_text("keep\n")
        proc = self.run_tool(existing, "--variants", "baseline", "--rounds", "1",
                             "--warmup", "0", "--min-run-ms", "0",
                             "--timeout", "5", "--time-budget", "30")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(existing.read_text(), "keep\n")

    def test_cli_fail_closed_on_compiler_or_runtime_mutation(self):
        copied = self.tmpdir / "mutating_compiler.py"
        copied.write_text(FAKE_COMPILER)
        copied.chmod(0o755)
        json1 = self.tmpdir / "mut_compiler.json"
        proc = self.run_tool(json1, "--variants", "baseline", "--rounds", "1",
                             "--warmup", "0", "--min-run-ms", "0",
                             "--timeout", "5", "--time-budget", "30",
                             env=self.env(FAKE_COMPILER_MUTATE_SELF="1"),
                             compiler=copied)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("compiler changed during measurement", proc.stderr)
        self.assertFalse(json1.exists())
        json2 = self.tmpdir / "mut_rt.json"
        original_rt = self.rt.read_bytes()
        try:
            proc = self.run_tool(json2, "--variants", "baseline", "--rounds", "1",
                                 "--warmup", "0", "--min-run-ms", "0",
                                 "--timeout", "5", "--time-budget", "30",
                                 env=self.env(FAKE_MUTATE_PATH=str(self.rt)))
        finally:
            self.rt.write_bytes(original_rt)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("runtime object changed during measurement", proc.stderr)
        self.assertFalse(json2.exists())


if __name__ == "__main__":
    unittest.main()
