"""Fast invariants for the optional short-program profiler; no self-build."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import profile_short as profile


CANON = "read lex parse desugar check imports interfaces infer lower opt ir_output backend_prep emit asm_output dependencies".split()
TAIL = "driver assemble dependencies link driver exit".split()


def stream(events):
    return b"note\n" + b"".join(f"@pa-phase {name} {n}\n".encode() for n, name in enumerate(events, 1))


class ProfileTests(unittest.TestCase):
    def test_nested_pass_accounting(self):
        trace = (b"@pa-phase opt 1\n@pa-pass 0 2 fold 9 2 3 24 18\n"
                 b"@pa-pass 1 2 fold 7 1 0 18 18\n@pa-phase ir_output 22\n")
        records = profile.pass_records(trace * 2, {"opt": 42})
        totals = profile.aggregate_passes([dict(passes=records)])["fold"]
        self.assertEqual(totals, dict(calls=4, ns=32, scans_ns=6, changed_funcs=6,
                                      unchanged_calls=2, inst_delta=-12))
        self.assertEqual(profile.pass_records(b"", {}), [])
        for bad in (trace, trace.replace(b"1 2 fold", b"0 2 fold"),
                    trace.replace(b"1 2 fold", b"1 3 fold"), b""):
            with self.assertRaises(ValueError):
                profile.pass_records(bad, {"opt": 18 if bad == trace else 50})

    def test_cold_module_and_reuse(self):
        for cache in ("hit", "miss"):
            extra = [] if cache == "hit" else CANON + ["assemble", "dependencies"]
            events = ["driver"] + CANON + [cache] + extra + TAIL
            times, counts = profile.split_build(stream(events), 0, 99, 2)
            self.assertEqual(sum(times.values()), 99)
            self.assertEqual(counts[cache], 1)
            self.assertEqual(times["link"], 1)
            self.assertEqual(counts["assemble"], 1 + int(cache == "miss"))
            self.assertEqual(times["emit"], counts["assemble"])
            self.assertNotIn(cache, times)

    def test_nested_interfaces_stay_in_scanner(self):
        events = ["driver"] + [e for e in CANON if e != "opt"] + TAIL
        events.insert(events.index("infer"), "parse")
        times, counts = profile.split_build(stream(events), 0, 99, 0)
        self.assertNotIn("opt", times)
        self.assertEqual(counts["parse"], 1)
        self.assertEqual(times["interfaces"], 2)
        self.assertEqual(sum(times.values()), 99)

    def test_incomplete_or_impossible_trace_rejected(self):
        events = ["driver"] + CANON + TAIL
        for wrong in ([], events[1:], events[:-1], events + ["exit"],
                      [x for x in events if x not in ("lower", "infer")],
                      ["driver", "miss"] + events[1:], ["bad"] + events):
            with self.subTest(events=wrong), self.assertRaises(ValueError):
                profile.split_build(stream(wrong), 0, 99, 2)
        with self.assertRaises(ValueError):
            profile.split_build(stream(events), 0, 1, 2)
        with self.assertRaises(ValueError):
            profile.split_build(stream(events), 0, 99, 0)

    def test_entry_is_separate_and_checked(self):
        marker = b"@pa-entry 10 20 42\n"
        times, output = profile.split_program(b"abc" + marker + b"stdout\n", 2, 47)
        self.assertEqual(output, b"abcstdout\n")
        self.assertEqual(times, dict(launch=8, runtime_init=10, user=22, exit_wait=5))
        for bad in (b"", marker*2, b"@pa-entry 10 20 18\n"):
            with self.assertRaises(ValueError):
                profile.split_program(bad, 0, 99)

    def test_compile_budget_and_trace_integrity(self):
        import compare_compile as compare
        rows = {key: {"median_us": values} for key, values in
                [("help", [100, 100]), ("O0/a", [20, 30]), ("O0/b", [80, 74]), ("O2/a", [100, 110])]}
        result = compare.summarize(rows, 5)
        self.assertFalse(result["O0"]["regression"])
        self.assertTrue(result["O2"]["regression"])
        self.assertFalse(compare.summarize(rows, None)["O2"]["regression"])
        with patch.object(compare, "sample", side_effect=[(1, "a", {})] * 8 + [(1, "b", {})]):
            with self.assertRaisesRegex(ValueError, "trace changed assembly"):
                compare.measure(["base", "new"], ["asm"], None, 3, True)

    def test_missing_anchors(self):
        with self.assertRaisesRegex(ValueError, "profile anchor"):
            profile.instrument([])

    def test_no_result_on_build_or_execution_failure(self):
        with patch.object(profile.suite.matrix, "run_cmd", return_value=(2, b"", "rejected", 4, False)):
            with self.assertRaisesRegex(RuntimeError, "rc=2"):
                profile.compile_one("pa", SimpleNamespace(name="case"), None, 2, None, {})
        with patch.object(profile.suite.matrix, "run_prog", return_value=(0,b"wrong", "", 4, False, False)):
            with self.assertRaisesRegex(ValueError, "wrong"):
                profile.run_checked(profile.ROOT/"prog", profile.ROOT/"case.py", b"right", {})

    def test_wall_accounting(self):
        row = dict(cache="fresh", build_ns=7, baseline_ns=5, run_ns=1000, phases_ns={"link":7})
        group = profile.summarize([row])["fresh"]
        self.assertEqual(group["share_pct"]["link"], 100)
        self.assertEqual(group["paired_total_delta_pct"], 40)
        with self.assertRaisesRegex(ValueError, "not conserved"):
            profile.summarize([dict(row,build_ns=8)])


if __name__ == "__main__":
    unittest.main()
