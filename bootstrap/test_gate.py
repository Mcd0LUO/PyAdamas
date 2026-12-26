"""Gate invariants. No real corpus builds or compiler generations in these tests."""
import contextlib
from io import StringIO
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import gate
import verify_units as proof


class GateTests(unittest.TestCase):
    def test_core_groups_do_not_split_siblings(self):
        lanes = [gate.Lane("l5", 3, ()), gate.Lane("units", 8, ()), gate.Lane("O2", 0, ())]
        groups = [{i, i + 16} for i in range(16)]
        allowed = set().union(*groups)
        with patch.dict(os.environ, CHECKALL_AFFINITY="1"), patch.object(
                gate.os, "sched_getaffinity", return_value=allowed), patch.object(
                gate, "core_groups", return_value=groups):
            self.assertFalse(gate.lane_masks(lanes, 4))
            masks = gate.lane_masks(lanes, 24)
            self.assertEqual(masks["units"], masks["O2"])
            self.assertEqual(masks["l5"] | masks["units"], allowed)
            self.assertFalse(masks["l5"] & masks["units"])
            for pair in groups:
                self.assertTrue(pair <= masks["l5"] or pair <= masks["units"])

    def test_no_smt_competitor_for_timing_program(self):
        groups = [{i, i+24} for i in range(16)]
        pool = set().union(*groups)
        masks = {"O0":pool, "O2":pool, "units":pool, "l5":{20,44}}
        with patch.object(gate, "core_groups", return_value=groups):
            self.assertIsNone(gate.reserve_timing_core(masks, "micro"))
            self.assertEqual(gate.reserve_timing_core(masks, "full"), 0)
            self.assertFalse(set().union(*masks.values()) & {0,24})
            self.assertEqual(masks["O2"], pool - {0,24})

    def test_module_cache_scope(self):
        st = gate.standalone
        with tempfile.TemporaryDirectory() as td, patch.object(st.matrix, "run_cmd",
                return_value=(2,b"","unsupported",0,False)) as cmd:
            pkg = Path(td)
            def cache(lane, opt, **flags):
                with tempfile.TemporaryDirectory(dir=td) as wd:
                    st.run_lane(lane, st.DISPATCH, opt, pkg, Path(wd), flags)
                return Path(cmd.call_args.args[3]["PYADAMAS_MODCACHE"])
            original = cache("native", 2)
            self.assertIn(pkg, original.parents)
            self.assertEqual(original, cache("native", 2))
            self.assertNotEqual(original, cache("standalone", 2))
            self.assertNotEqual(original, cache("native", 0))
            self.assertNotEqual(original, cache("native", 2, PYADAMAS_TYPE_TAGS="1"))

    def test_program_status_limits_and_fallback(self):
        matrix = gate.standalone.matrix
        with tempfile.TemporaryDirectory() as td:
            helper = Path(td) / "fixture"
            def run(script, seconds=3):
                helper.write_text("#!/bin/sh\n" + script + "\n")
                helper.chmod(0o700)
                return matrix.run_prog(str(helper), td, os.environ.copy(), seconds, cap_mb=1)
            for guard in (matrix.PRLIMIT, None):
                with patch.object(matrix, "PRLIMIT", guard):
                    rc, out, err, _, clipped, timed = run("echo ok; echo issue >&2; exit 7")
                    self.assertEqual((rc,out,err,clipped,timed), (7,b"ok\n","issue\n",False,False))
                    limited = run("exec head -c 1200000 /dev/zero")
                    self.assertTrue(limited[4])
                    self.assertEqual(len(limited[1]), 1024*1024)
            timeout = run("exec sleep 5", 0.05)
            self.assertEqual((timeout[0], timeout[5]), (124,True))

    def test_tiers(self):
        st = gate.standalone
        micro = set(st.select_cases(subset="micro"))
        smoke = set(st.select_cases(subset="smoke"))
        all_cases = st.select_cases(True)
        self.assertTrue(micro < smoke < set(all_cases))
        self.assertGreaterEqual(len(all_cases), 801)
        self.assertEqual(len(all_cases), len(set(all_cases)))
        with self.assertRaises(ValueError):
            st.select_cases(True, "micro")
        with self.assertRaises(ValueError):
            st.select_cases(names=["../bad.py"])
        with contextlib.redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            gate.options(["--merge", "--full", "--case", "program.py"])

    @staticmethod
    def plan(*flags):
        return {x.name:x for x in gate.tasks(gate.options(list(flags)), Path("b"))}

    def test_source_paths_resolve_in_their_own_layer(self):
        # A basename lookup used to alias files such as the two expr.py
        # fragments. Check disjoint resolution, not a list of file renames.
        from compiler_layout import source_path
        lower = Path(source_path("lower_expr.py"))
        check = Path(source_path("tc_expr.py"))
        self.assertNotEqual(lower, check)
        self.assertTrue(lower.is_file() and check.is_file())

    def test_overlapped_build_and_resident_scope(self):
        plan = self.plan("--merge", "--resident", "--jobs", "32")
        self.assertEqual(plan["remaining_targets"].jobs, 6)
        self.assertEqual({k for k,t in plan.items() if "--resident" in t.command}, {"O0", "O2"})
        lazy = self.plan("--merge", "--jobs", "32")
        self.assertEqual({k for k,t in lazy.items() if "--resident" in t.command}, {"O0", "O2"})
        fresh = self.plan("--merge", "--no-resident", "--jobs", "32")
        self.assertEqual({k for k,t in fresh.items() if "--resident" in t.command}, set())
        for flags in (["--no-build"], ["--jobs", "4"], ["--full"]):
            self.assertNotIn("remaining_targets", self.plan("--merge", *flags))
        with contextlib.redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            gate.options(["--release", "--resident"])

    def test_program_link_options_do_not_leak_to_other_lanes(self):
        for flags in (["--linker", "lld"], ["--linker", "lld", "--link-plan"]):
            plan = self.plan("--merge", *flags)
            for option in flags:
                self.assertEqual({k for k,t in plan.items() if option in t.command}, {"O0", "O2"})
        for args in (["--merge", "--link-plan"], ["--release", "--linker", "lld", "--link-plan"],
                     ["--dev", "--linker", "lld"]):
            with contextlib.redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                gate.options(args)

    def test_build_scope(self):
        for mode in ("dev", "micro", "case"):
            self.assertEqual(gate.build_targets(mode), ["compiler"])
        self.assertEqual(gate.build_targets("win64"), ["compiler", "pyadamas_rt_win64"])
        self.assertEqual(gate.build_targets("smoke"), ["native_checks"])
        for mode in ("merge", "full"):
            self.assertEqual(gate.build_targets(mode), [])

    def test_win64_native_tier_plan(self):
        plan = self.plan("--win64", "--jobs", "8")
        self.assertEqual(set(plan), {"layout", "test_win_corpus", "ctest",
                                     "win_smoke", "fixedpoint", "O0", "O2"})
        self.assertNotIn("--require-all", plan["O2"].command)
        self.assertIn("win-corpus-0.json", plan["O0"].report)
        self.assertEqual(plan["O0"].jobs, 3)  # fp=2, corpus=(8-2)//2=3
        for bad in (["--win64", "--merge"], ["--win64", "--smoke"], ["--win64", "--case", "x.py"],
                    ["--win64", "--linker", "lld"], ["--win64", "--resident"],
                    ["--win64", "--link-plan"], ["--win64", "--units"], ["--win64", "--both"]):
            with contextlib.redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                gate.options(list(bad))
        # Default build directory for --win64 is build/win when PYADAMAS_BUILD_DIR is unset.
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PYADAMAS_BUILD_DIR", None)
            args = gate.options(["--win64"])
            self.assertEqual(args.mode, "win64")

    def test_tier_boundaries(self):
        self.assertEqual(self.plan("--dev"), {})
        self.assertEqual(self.plan(), self.plan("--smoke"))
        for flags in ([], ["--micro"], ["--quick"], ["--light"]):
            self.assertFalse({"l5", "units", "selfbuild"} & self.plan(*flags).keys())
        merge = self.plan("--merge")
        for mode in ("--smoke", "--micro", "--quick", "--light"):
            self.assertNotIn("semantic_diff", self.plan(mode))
        self.assertTrue({"semantic_diff", "test_semantic_diff"} <= merge.keys())
        self.assertNotIn("--dev", merge["semantic_diff"].command)
        self.assertNotIn("--shrink", merge["semantic_diff"].command)
        self.assertTrue({"test_arch_contracts", "test_bisect_passes"} <= merge.keys())
        self.assertTrue({"test_bce_safety", "test_machine_contract", "test_module_init",
                         "test_semantic_facts"} <= merge.keys())
        self.assertFalse({"l5", "units"} & merge.keys())
        self.assertIn("--single", merge["selfbuild"].command)
        self.assertEqual(merge["selfbuild"].report, "selfbuild.json")
        self.assertEqual(self.plan("--release"), self.plan("--merge", "--full", "--both"))
        for bad in (["--dev", "--no-build"], ["--dev", "--merge"], ["--release", "--units"],
                    ["--light", "--integrated-as"], ["--release", "--smoke"]):
            with contextlib.redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                gate.options(bad)

    def test_merge_does_not_silently_override_tier(self):
        for flags in (["--merge", "--dev"], ["--merge", "--micro"],
                      ["--merge", "--smoke"], ["--merge", "--quick"],
                      ["--merge", "--light"], ["--merge", "--fixedpoint"],
                      ["--merge", "--case", "program.py"]):
            with contextlib.redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                gate.options(flags)
        self.assertEqual(self.plan("--merge", "--full"), self.plan("--release"))

    def test_no_silent_downgrade(self):
        for opt in (["--merge"], ["--merge", "--full"], ["--both", "--full"], ["--release"], ["--light"]):
            plan = self.plan(*opt)
            for key in ("O0", "O2"):
                if opt == ["--merge"]:
                    self.assertNotIn("--require-all", plan[key].command)
                else:
                    self.assertIn("--require-all", plan[key].command)
            self.assertIn("oracle", plan)
            if "--full" in opt or "--release" in opt:
                self.assertIn("--standalone", plan["l5"].command)
                self.assertIn("--no-cache", plan["l5"].command)
                self.assertIn("--full-equiv", plan["l5"].command)
                self.assertIn("--full", plan["units"].command)
                self.assertNotIn("selfbuild", plan)
        self.assertIn("--standalone", self.plan("--merge", "--integrated-as")["l5"].command)
        self.assertIn("units", self.plan("--fixedpoint", "--units"))

    def test_single_is_not_a_proof(self):
        import units
        lane = self.plan("--merge")["selfbuild"]
        stage = dict(parent_sha256="c", sha256="s", units=[dict(unit=i) for i in range(units.UNIT_COUNT)])
        doc = dict(kind="single-selfbuild", stage0_sha256="c", rt_o_sha256="r",
                   verdict={"result":"selfbuilt"}, smoke_matches_cpython=True, stages=[stage],
                   cache=dict(enabled=0,hit=0))
        gate.check_report(lane,doc,"c","r","merge")
        for change in (dict(stages=[]),dict(stages=[stage,stage]),dict(stages=[dict(stage,units=[])]),
                       dict(smoke_matches_cpython=False),dict(fixedpoint=True),dict(cache=dict(enabled=0,hit=1)),
                       dict(stages=[dict(stage,parent_sha256="x")]),dict(rt_o_sha256="x")):
            with self.assertRaises(ValueError):
                gate.check_report(lane, {**doc, **change}, "c", "r", "merge")
        with self.assertRaises(ValueError):
            gate.check_report(self.plan("--full")["units"], doc, "c", "r", "full")

    def test_merge_budget_and_hints(self):
        args = gate.options(["--merge", "--jobs", "48", "--history-dir", "prior"])
        with patch.dict(os.environ, CHECKALL_AFFINITY="1"), patch.object(
                gate.os, "sched_getaffinity", return_value=set(range(48))), patch.object(
                gate, "core_groups", return_value=[{i, i+24} for i in range(24)]):
            self.assertEqual(gate.proof_budget(args), 32)
            args.jobs = 12
            self.assertEqual(gate.proof_budget(args), 12)
        for task in gate.tasks(args, Path("b")):
            if task.name in ("O0", "O2"):
                self.assertIn(Path("prior")/f"coverage-{task.name[1]}.json", task.command)
                self.assertNotIn("--require-all", task.command)
        self.assertNotIn("--history", self.plan("--micro")["O2"].command)

    def test_dual_proof_budget(self):
        args = gate.options(["--full", "--both", "--jobs", "48"])
        with patch.dict(os.environ, CHECKALL_AFFINITY="1"), patch.object(
                gate.os, "sched_getaffinity", return_value=set(range(48))), patch.object(
                gate, "core_groups", return_value=[{i, i+24} for i in range(24)]) as topology:
            self.assertEqual(gate.proof_budget(args), 32)
            args.both = False
            self.assertEqual(gate.proof_budget(args), 48)
            args.both, args.jobs = True, 25
            self.assertEqual(gate.proof_budget(args), 25)
            topology.return_value = []
            args.jobs = 48
            self.assertEqual(gate.proof_budget(args), 48)

    def test_splice_barrier(self):
        import sys
        # Release workers on success and early failure; propagate the exit code.
        for script, code in [("import sys;sys.exit(7)", 7),
                             ("import os;os.write(int(os.environ['CHECKALL_SPLICE_FD']), b'1')", 0)]:
            with self.subTest(code=code):
                ready = threading.Event()
                self.assertEqual(gate.run_reference([sys.executable, "-c", script], {}, ready), code)
                self.assertTrue(ready.is_set())

    def test_schedule_low_capacity_and_failures(self):
        for n in (1,2,4,12,48):
            plan = list(gate.tasks(gate.options(["--jobs", str(n), "--both"]), Path("b")))
            slots = threading.Semaphore(0)
            def run(lane):
                if not lane.jobs:
                    self.assertTrue(slots.acquire(timeout=3))
                    slots.release()
                return lane.name == "l5"
            completed = list(gate.schedule(plan, n, run, slots))
            self.assertEqual(sorted(t.name for t,rc in completed), sorted(t.name for t in plan))
            self.assertEqual([t.name for t,rc in completed if rc], ["l5"])

    def test_fair_slots_round_robin(self):
        # One shared slot: rotating leadership lets both O lanes advance
        # instead of one lane immediately reacquiring every released slot.
        slots = gate.FairSlots(["O2", "O0"])
        lanes = {name: slots.lane(name) for name in ("O2", "O0")}
        counts = {"O2": 0, "O0": 0}
        lock = threading.Lock()
        barrier = threading.Barrier(3)
        def work(name):
            barrier.wait()
            for _ in range(100):
                lanes[name].acquire()
                with lock:
                    counts[name] += 1
                time.sleep(0.002)
                lanes[name].release()
        threads = [threading.Thread(target=work, args=(name,)) for name in ("O2", "O0")]
        for thread in threads:
            thread.start()
        barrier.wait()
        slots.release(1)
        for thread in threads:
            thread.join(5)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertGreaterEqual(min(counts.values()), 80)

    def test_full_stream_comparison(self):
        with tempfile.TemporaryDirectory() as td:
            a,b = Path(td)/"a",Path(td)/"b"
            data = b"equal" * 220000
            a.write_bytes(data)
            b.write_bytes(data)
            proof.require_same(a,b,"raw")
            for wrong in (b"", data[:-1], data+b"x", data[:-1]+b"x"):
                b.write_bytes(wrong)
                with self.assertRaisesRegex(ValueError,"differs at byte"):
                    proof.require_same(a,b,"raw")
            a.write_bytes(b"")
            b.write_bytes(b"")
            with self.assertRaisesRegex(ValueError,"empty"):
                proof.require_same(a,b,"raw")

    def test_untrusted_or_missing_reports(self):
        lane = gate.Lane("O2", 1, ())
        doc = dict(seed_sha256="c", rt_sha256="r", opt=2, failures=0, cases=[])
        for change in (dict(seed_sha256="x"), dict(rt_sha256="x"), dict(failures=1), dict(opt=0), {}):
            with self.assertRaises(ValueError):
                gate.check_report(lane, {**doc, **change}, "c", "r", "merge")

    def test_resident_bundle_report_validation(self):
        lane = gate.Lane("O2", 0, ("py", "tools/selfhost_standalone.py", "--resident"))
        ok = dict(state="ok", rc=0, detail="")
        cases = [
            dict(file="a.py", opt=2, flags=[], bundle="b0", native=ok, standalone=ok),
            dict(file="b.py", opt=2, flags=[], bundle="b0", native=ok, standalone=ok),
            dict(file="c.py", opt=2, flags=[], native=ok, standalone=ok),
            dict(file="d.py", opt=2, flags=["--flag"], native=ok, standalone=ok),
        ]
        base = dict(seed_sha256="c", rt_sha256="r", opt=2, failures=0, cases=cases,
                    resident=dict(starts=2, requests=4, fallbacks=0))
        # Use mode="quick" to isolate resident evidence validation from full corpus list.
        gate.check_report(lane, base, "c", "r", "quick")
        for bad_res in (dict(starts=2, requests=3, fallbacks=0),
                        dict(starts=2, requests=5, fallbacks=0),
                        dict(starts=0, requests=4, fallbacks=0)):
            with self.assertRaises(ValueError):
                gate.check_report(lane, {**base, "resident": bad_res}, "c", "r", "quick")
        # Fallback bundles may legitimately emit extra resident requests.
        gate.check_report(lane, {**base, "resident": dict(starts=2, requests=6, fallbacks=1)}, "c", "r", "quick")
        # Without bundles, every unflagged case needs 2 requests.
        plain = [dict(file="c.py", opt=2, flags=[], native=ok, standalone=ok)]
        gate.check_report(lane, {**base, "cases": plain, "resident": dict(starts=1, requests=2)}, "c", "r", "quick")
        with self.assertRaises(ValueError):
            gate.check_report(lane, {**base, "cases": plain, "resident": dict(starts=1, requests=1)}, "c", "r", "quick")

    def test_no_cache_or_missing_comparison(self):
        lane = gate.Lane("l5", 1, ())
        rows = [dict(name=p.stem, result="equal") for p in proof.examples(False)]
        doc = dict(stage0_sha256="c", rt_o_sha256="r", verdict={"result":"verified"},
                   fixedpoint=dict(p1_p2_equal=True,binaries_equal=True), standalone=dict(verified=1),
                   equiv=dict(total=16,compared=16,diff=0,skip=0),tables={"equiv":rows},
                   cache=dict(enabled=0,hit=0))
        with patch.dict(os.environ, CHECKALL_FIXEDPOINT_FRESH="1"):
            gate.check_report(lane,doc,"c","r","merge")
            for change in (dict(cache=dict(enabled=0,hit=1)), dict(tables={"equiv":rows[:-1]}),
                           dict(fixedpoint=dict(p1_p2_equal=False,binaries_equal=True))):
                with self.assertRaises(ValueError):
                    gate.check_report(lane,{**doc,**change},"c","r","merge")


if __name__ == "__main__":
    unittest.main()
