"""Gate invariants. No real corpus builds or compiler generations in these tests."""
import contextlib
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import types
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

    @staticmethod
    def unit_stage(parent, binary):
        import units
        return dict(parent_sha256=parent, sha256=binary, units=[
            dict(unit=i, layout="a" * 64, raw_sha256="b" * 64, adapted_sha256="c" * 64,
                 sha256=f"{i:064x}") for i in range(units.UNIT_COUNT)])

    def test_single_is_not_a_proof(self):
        lane = self.plan("--merge")["selfbuild"]
        stage = self.unit_stage("c", "d" * 64)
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

    def test_partitioned_fixedpoint_requires_three_complete_generations(self):
        lane = self.plan("--release")["units"]
        first, fixed = "1" * 64, "2" * 64
        stages = [self.unit_stage("c", first), self.unit_stage(first, fixed), self.unit_stage(fixed, fixed)]
        rows = [dict(name=p.stem, result="equal", asm_equal=True, out_equal=True, rc_equal=True)
                for p in proof.examples(True)]
        doc = dict(kind="partitioned-fixedpoint", stage0_sha256="c", rt_o_sha256="r", stages=stages,
                   verdict=dict(result="verified"), fixedpoint=dict(p1_p2_equal=True, binaries_equal=True),
                   standalone=dict(verified=1), cache=dict(enabled=0, hit=0), tables=dict(equiv=rows),
                   equiv=dict(total=len(rows), compared=len(rows), rejected=0, diff=0, skip=0))
        def check(**changes):
            gate.check_report(lane, {**doc, **changes}, "c", "r", "full")

        check()
        for broken in ([], stages[:1], stages[::-1], stages + stages[:1],
                       [stages[0], dict(stages[1], parent_sha256=fixed), stages[2]],
                       [*stages[:2], dict(stages[2], sha256=first)]):
            with self.assertRaises(ValueError):
                check(stages=broken)
        for stage in stages:
            records = stage["units"]
            with self.assertRaises(ValueError), patch.dict(stage, units=records[:-1]):
                check()
            for key in ("unit", "layout", "raw_sha256", "adapted_sha256", "sha256"):
                with self.assertRaises(ValueError), patch.dict(records[0], {key: None}):
                    check()
        for key in ("layout", "raw_sha256", "adapted_sha256", "sha256"):
            with self.assertRaises(ValueError), patch.dict(stages[2]["units"][0], {key: first}):
                check()
        for key in ("asm_equal", "out_equal", "rc_equal"):
            with self.assertRaises(ValueError), patch.dict(rows[0], {key: 1}):
                check()
        with self.assertRaises(ValueError):
            check(tables=dict(equiv=[dict(name=r["name"], result="equal") for r in rows]))
        required = {p.stem for p in proof.examples(False)}
        optional = next(r for r in rows if r["name"] not in required)
        with patch.dict(optional, name=optional["name"], result="verified_rejection", clear=True):
            counts = dict(doc["equiv"], compared=len(rows)-1, rejected=1)
            with self.assertRaises(ValueError):
                check(equiv=counts)
            optional["detail"] = "pa_compiler: unsupported: example"
            check(equiv=counts)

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

    def test_compile_suite_uses_only_stranded_capacity(self):
        suite = self.plan("--merge", "--jobs", "14")["compile_suite"]
        self.assertEqual((suite.min_jobs, suite.jobs), (4, 7))
        # Replay the 14-slot tail: ten slots occupied, four free, then two
        # more released. A full seven-worker pool would still be waiting.
        for free, expected in ((3, 7), (4, 4), (6, 6), (7, 7)):
            started = threading.Event()
            slots = threading.Semaphore(0)
            def invoke(task):
                if task.name == "long" and free >= 4:
                    self.assertTrue(started.wait(3))
                if task.name == "compile_suite":
                    started.set()
                    self.assertEqual(task.jobs, expected)
                    self.assertEqual(task.command[task.command.index("--jobs") + 1], str(expected))
                    self.assertEqual(task.command.count("--opt"), 2)
                if not task.jobs:
                    self.assertTrue(slots.acquire(timeout=3))
                    slots.release()
            lanes = [gate.Lane("long", 14-free, ()), suite, gate.Lane("O2", 0, ()), gate.Lane("O0", 0, ())]
            completed = list(gate.schedule(lanes, 14, invoke, slots))
            self.assertCountEqual([t.name for t, _ in completed], [t.name for t in lanes])
            self.assertTrue(all(slots.acquire(blocking=False) for _ in range(14)))
            self.assertFalse(slots.acquire(blocking=False))
            self.assertEqual(suite.jobs, 7)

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

    @staticmethod
    def corpus_row(name, opt=2):
        row = dict(file=name, opt=opt, flags=[],
                   native=dict(state="ok", rc=0, detail=""),
                   standalone=dict(state="ok", rc=0, detail=""))
        if opt == 2 and name == "loop_jump_threading.py":
            row["pipe"] = dict(state="ok", rc=0, detail="")
        return row

    def corpus_doc(self, lane, names):
        opt = int(lane.name[1])
        rows = [self.corpus_row(name, opt) for name in names]
        doc = dict(seed_sha256="c", rt_sha256="r", opt=opt, failures=0, cases=rows)
        if "--resident" in lane.command:
            wanted = 2 * len(rows)
            doc["resident"] = dict(starts=int(bool(wanted)), requests=wanted, fallbacks=0)
        return doc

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
        # Synthetic rows have no real corpus files; pin the request-derived rows.
        def check(doc):
            chosen = [Path(row["file"]) for row in doc["cases"]]
            with patch.object(gate.standalone, "select_cases", return_value=chosen):
                gate.check_report(lane, doc, "c", "r", "quick")

        check(base)
        for bad_res in (dict(starts=2, requests=3, fallbacks=0),
                        dict(starts=-1, requests=4, fallbacks=0),
                        dict(starts=2, requests=5, fallbacks="0"),
                        dict(starts=2, requests=5, fallbacks=0),
                        dict(starts=0, requests=4, fallbacks=0)):
            with self.assertRaises(ValueError):
                check({**base, "resident": bad_res})
        # Fallback bundles may legitimately emit extra resident requests.
        check({**base, "resident": dict(starts=2, requests=6, fallbacks=1)})
        # Without bundles, every unflagged case needs 2 requests.
        plain = [dict(file="c.py", opt=2, flags=[], native=ok, standalone=ok)]
        check({**base, "cases": plain, "resident": dict(starts=1, requests=2)})
        with self.assertRaises(ValueError):
            check({**base, "cases": plain, "resident": dict(starts=1, requests=1)})

    def test_corpus_reports_match_requested_cases_in_every_tier(self):
        st = gate.standalone
        tiers = (
            ("--micro", "micro", lambda: st.select_cases(subset="micro")),
            ("--smoke", "smoke", lambda: st.select_cases(subset="smoke")),
            ("--quick", "quick", lambda: st.select_cases(False)),
            ("--merge", "merge", lambda: st.select_cases(False)),
            ("--light", "light", lambda: st.select_cases(True)),
            ("--release", "full", lambda: st.select_cases(True)),
        )
        for tier, mode, select in tiers:
            with self.subTest(tier=tier):
                tasks = {t.name: t for t in gate.tasks(gate.options([tier, "--no-build"]), Path("b"))}
                names = [p.name for p in select()]
                for opt in (0, 2):
                    lane = tasks[f"O{opt}"]
                    self.assertEqual(gate.expected_cases(lane, mode), names)
                    doc = self.corpus_doc(lane, names)
                    gate.check_report(lane, doc, "c", "r", mode)

    def test_corpus_expectations_frozen_before_execution(self):
        lane = self.plan("--micro")["O2"]
        names = gate.expected_cases(lane, "micro")
        doc = self.corpus_doc(lane, names)
        with patch.object(gate.standalone, "select_cases", return_value=[]):
            gate.check_report(lane, doc, "c", "r", "micro", expected_files=names)
            doc["cases"].clear()
            with self.assertRaises(ValueError):
                gate.check_report(lane, doc, "c", "r", "micro", expected_files=names)
            with self.assertRaises(ValueError):
                gate.check_report(lane, doc, "c", "r", "micro")

    def test_corpus_report_counterexamples(self):
        for tier, mode in (("--micro", "micro"), ("--smoke", "smoke"),
                           ("--quick", "quick"), ("--merge", "merge")):
            tasks = {t.name: t for t in gate.tasks(gate.options([tier, "--no-build"]), Path("b"))}
            lane = tasks["O2"]
            names = gate.expected_cases(lane, mode)
            gate.check_report(lane, self.corpus_doc(lane, names), "c", "r", mode)

            def mutate(change):
                doc = self.corpus_doc(lane, names)
                change(doc)
                return doc

            bad = [
                ("non-object report", []),
                ("empty report", {}),
                ("empty cases", mutate(lambda d: d.__setitem__("cases", []))),
                ("missing row", mutate(lambda d: d["cases"].pop())),
                ("duplicate row", mutate(lambda d: d["cases"].__setitem__(-1, dict(d["cases"][0])))),
                ("reordered rows", mutate(lambda d: d["cases"].__setitem__(
                    slice(0, 2), [d["cases"][1], d["cases"][0]]))),
                ("wrong row opt", mutate(lambda d: d["cases"][0].__setitem__("opt", 0))),
                ("native mismatch", mutate(lambda d: d["cases"][0]["native"].__setitem__("state", "mismatch"))),
                ("native rc", mutate(lambda d: d["cases"][0]["native"].__setitem__("rc", 1))),
                ("missing standalone", mutate(lambda d: d["cases"][0].pop("standalone"))),
                ("standalone state", mutate(lambda d: d["cases"][0]["standalone"].__setitem__("state", "runtime_error"))),
                ("non-object row", mutate(lambda d: d["cases"].__setitem__(0, "scalar"))),
                ("row without file", mutate(lambda d: d["cases"][0].pop("file"))),
                ("cases not list", mutate(lambda d: d.__setitem__("cases", None))),
                ("wrong report opt", mutate(lambda d: d.__setitem__("opt", 0))),
                ("bad failures", mutate(lambda d: d.__setitem__("failures", 1))),
                ("missing hash", mutate(lambda d: d.pop("rt_sha256"))),
            ]
            for label, bad_doc in bad:
                with self.subTest(tier=tier, label=label):
                    with self.assertRaises(ValueError):
                        gate.check_report(lane, bad_doc, "c", "r", mode)
            o0 = tasks["O0"]
            o0_doc = self.corpus_doc(o0, names)
            o0_doc["cases"][0]["opt"] = False
            with self.assertRaises(ValueError):
                gate.check_report(o0, o0_doc, "c", "r", mode)

    def test_o2_pipe_channel_for_loop_jump_threading(self):
        tasks = {t.name: t for t in gate.tasks(gate.options(["--smoke", "--no-build"]), Path("b"))}
        for opt in (0, 2):
            lane = tasks[f"O{opt}"]
            names = gate.expected_cases(lane, "smoke")
            self.assertIn("loop_jump_threading.py", names)
            doc = self.corpus_doc(lane, names)
            row = next(r for r in doc["cases"] if r["file"] == "loop_jump_threading.py")
            if opt == 2:
                self.assertIn("pipe", row)
                gate.check_report(lane, doc, "c", "r", "smoke")
                missing = self.corpus_doc(lane, names)
                next(r for r in missing["cases"] if r["file"] == "loop_jump_threading.py").pop("pipe")
                with self.assertRaises(ValueError):
                    gate.check_report(lane, missing, "c", "r", "smoke")
                failed = self.corpus_doc(lane, names)
                next(r for r in failed["cases"] if r["file"] == "loop_jump_threading.py")["pipe"]["state"] = "mismatch"
                with self.assertRaises(ValueError):
                    gate.check_report(lane, failed, "c", "r", "smoke")
            else:
                self.assertNotIn("pipe", row)
                gate.check_report(lane, doc, "c", "r", "smoke")

    def test_case_report_deduplicates_in_first_occurrence_order(self):
        args = gate.options(["--case", "scalar_ops_strings.py", "--case", "opt_semantics_uninit_local.py",
                             "--case", "scalar_ops_strings.py", "--no-build"])
        self.assertEqual(args.mode, "case")
        tasks = {t.name: t for t in gate.tasks(args, Path("b"))}
        lane = tasks["O2"]
        expected = ["scalar_ops_strings.py", "opt_semantics_uninit_local.py"]
        self.assertEqual(gate.expected_cases(lane, "case"), expected)
        gate.check_report(lane, self.corpus_doc(lane, expected), "c", "r", "case")
        for bad_names in ([], ["scalar_ops_strings.py"],
                          ["opt_semantics_uninit_local.py", "scalar_ops_strings.py"],
                          ["scalar_ops_strings.py", "scalar_ops_strings.py"]):
            with self.subTest(names=bad_names):
                with self.assertRaises(ValueError):
                    gate.check_report(lane, self.corpus_doc(lane, bad_names), "c", "r", "case")

    def test_job_budget_does_not_change_mandatory_lanes(self):
        for tier in ("--merge", "--release"):
            def planned(jobs):
                return {t.name for t in gate.tasks(
                    gate.options([tier, "--no-build", "--jobs", str(jobs)]), Path("b"))}
            baseline = planned(14)
            self.assertIn("test_codegen", baseline)
            for jobs in (1, 2, 3, 4, 12, 48):
                with self.subTest(tier=tier, jobs=jobs):
                    self.assertEqual(planned(jobs), baseline)
        for jobs in (3, 4):
            names = {t.name for t in gate.tasks(
                gate.options(["--merge", "--jobs", str(jobs)]), Path("b"))}
            self.assertIn("test_codegen", names)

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

    @staticmethod
    def snapshot_args(mode, allow_dirty=False):
        return types.SimpleNamespace(mode=mode, allow_dirty=allow_dirty)

    @staticmethod
    def snapshot_record(**over):
        record = dict(seed_commit="c" * 40, seed_sha256="s" * 64, shards_sha256="h" * 64,
                      source_sha256="t" * 64, binary_sha256="b" * 64, rt_sha256="r" * 64)
        record.update(over)
        return record

    @staticmethod
    def write_build_json(directory, record):
        path = directory / "bootstrap/build.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record), encoding="utf-8")

    def test_snapshot_fingerprint_binds_and_validates(self):
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            self.write_build_json(directory, self.snapshot_record())
            clean = {"git_head": "a" * 40, "dirty_paths": []}
            dirty = {"git_head": "a" * 40, "dirty_paths": ["src/lower/expr.py"]}
            with patch.object(gate, "seed_pins", return_value=[("c" * 40, "s" * 64, "sysv"), ("c" * 40, "w" * 64, "win64")]), \
                 patch.object(gate, "shards_sha256", return_value="h" * 64), \
                 patch.object(gate, "_tool_version", return_value="tool 1.0"), \
                 patch.object(gate, "git_snapshot", return_value=clean):
                fp = gate.snapshot_fingerprint(self.snapshot_args("merge"), directory)
                self.assertTrue(fp["clean"])
                self.assertEqual(fp["git_head"], "a" * 40)
                self.assertEqual(fp["seed_pin"], "sysv")
                self.assertEqual(fp["seed_commit"], "c" * 40)
                self.assertEqual(fp["build_seed_sha256"], "s" * 64)
                self.assertEqual(fp["shards_sha256"], "h" * 64)
                self.assertEqual(fp["toolchain"]["cc"], "tool 1.0")
                # Either pinned seed is accepted regardless of the host running the gate.
                self.write_build_json(directory, self.snapshot_record(seed_sha256="w" * 64))
                other = gate.snapshot_fingerprint(self.snapshot_args("merge"), directory)
                self.assertEqual(other["seed_pin"], "win64")
                self.assertTrue(other["clean"])
                self.write_build_json(directory, self.snapshot_record())
                with patch.object(gate, "git_snapshot", return_value=dirty):
                    with self.assertRaisesRegex(ValueError, "dirty compiler tree"):
                        gate.snapshot_fingerprint(self.snapshot_args("full"), directory)
                    override = gate.snapshot_fingerprint(self.snapshot_args("merge", True), directory)
                    self.assertTrue(override["dirty_override"])
                    self.assertFalse(override["clean"])
                    warned = gate.snapshot_fingerprint(self.snapshot_args("smoke"), directory)
                    self.assertFalse(warned["clean"])
                    self.assertFalse(warned["dirty_override"])
                    self.assertTrue(warned["git_dirty"])
            for change, needle in ((dict(seed_sha256="x" * 64), "do not match bootstrap/seed.lock"),
                                   (dict(seed_commit="x" * 40), "do not match bootstrap/seed.lock"),
                                   (dict(shards_sha256="x" * 64), "shards_sha256"),
                                   (dict(shards_sha256=None), "shards_sha256 missing")):
                with self.subTest(needle=needle), \
                     patch.object(gate, "seed_pins", return_value=[("c" * 40, "s" * 64, "sysv"), ("c" * 40, "w" * 64, "win64")]), \
                     patch.object(gate, "shards_sha256", return_value="h" * 64), \
                     patch.object(gate, "_tool_version", return_value="tool 1.0"), \
                     patch.object(gate, "git_snapshot", return_value=clean):
                    self.write_build_json(directory, self.snapshot_record(**change))
                    with self.assertRaisesRegex(ValueError, "stale build snapshot") as ctx:
                        gate.snapshot_fingerprint(self.snapshot_args("merge"), directory)
                    self.assertIn(needle, str(ctx.exception))
            with self.assertRaisesRegex(ValueError, "missing or invalid build manifest"):
                gate.snapshot_fingerprint(self.snapshot_args("merge"), directory / "absent")

    def test_snapshot_requires_git_on_strict_tiers(self):
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            self.write_build_json(directory, self.snapshot_record())
            with patch.object(gate, "seed_pins", return_value=[("c" * 40, "s" * 64, "sysv"), ("c" * 40, "w" * 64, "win64")]), \
                 patch.object(gate, "shards_sha256", return_value="h" * 64), \
                 patch.object(gate, "_tool_version", return_value="tool 1.0"), \
                 patch.object(gate, "git_snapshot", return_value={"git_head": None, "dirty_paths": []}):
                for mode in ("merge", "win64", "full", "fixedpoint"):
                    with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "git metadata unavailable"):
                        gate.snapshot_fingerprint(self.snapshot_args(mode), directory)
                soft = gate.snapshot_fingerprint(self.snapshot_args("smoke"), directory)
                self.assertFalse(soft["clean"])
            with patch.object(gate, "seed_pins", return_value=[("c" * 40, "s" * 64, "sysv"), ("c" * 40, "w" * 64, "win64")]), \
                 patch.object(gate, "shards_sha256", return_value="h" * 64), \
                 patch.object(gate, "_tool_version", return_value="tool 1.0"), \
                 patch.object(gate, "git_snapshot", return_value={"git_head": "a" * 40, "dirty_paths": None}):
                with self.assertRaisesRegex(ValueError, "git status unavailable"):
                    gate.snapshot_fingerprint(self.snapshot_args("merge"), directory)

    def test_write_report_keeps_stable_name_and_history(self):
        with tempfile.TemporaryDirectory() as td:
            directory = Path(td)
            head = "0123456789abcdef" * 2 + "12345678"
            payload = {"mode": "win64", "fingerprint": {"git_head": head}}
            path = gate.write_report(directory, "gate-win64.json", payload)
            self.assertEqual(path, directory / "gate-win64.json")
            data = (directory / "gate-win64.json").read_text(encoding="utf-8")
            self.assertEqual(json.loads(data), payload)
            hist = directory / "history" / (head[:12] + "-gate-win64.json")
            self.assertEqual(hist.read_text(encoding="utf-8"), data)
            second = {"mode": "win64", "fingerprint": {}}
            gate.write_report(directory, "gate-win64.json", second)
            self.assertEqual(json.loads((directory / "gate-win64.json").read_text(encoding="utf-8")), second)
            self.assertTrue((directory / "history" / "nogit-gate-win64.json").is_file())

    def test_allow_dirty_flag_is_explicit(self):
        self.assertTrue(gate.options(["--merge", "--no-build", "--allow-dirty"]).allow_dirty)
        self.assertFalse(gate.options(["--merge", "--no-build"]).allow_dirty)
        self.assertFalse(gate.options(["--win64", "--no-build"]).allow_dirty)


if __name__ == "__main__":
    unittest.main()
