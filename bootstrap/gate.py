"""Run native verification lanes on one frozen candidate; never promote a subset verdict."""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import threading
import subprocess
import sys
import tempfile
import time

import build

ROOT = build.ROOT
sys.path.insert(0, str(ROOT / "tools"))
import selfhost_standalone as standalone


def reserve_timing_core(masks, mode):
    # Merge runs the REQUIRED+EXTRA core; light/release run the complete timing corpus.
    if mode not in ("merge", "full", "light") or "O0" not in masks or "O2" not in masks:
        return None
    siblings = core_groups(masks["O0"])
    if len(siblings) < 12:
        return None
    core = siblings[0]
    for lane, cpus in masks.items():
        masks[lane] = cpus - core
    return min(core)


def reference_workers(budget):
    # Full L5 has a separate stage1 guard. Avoid multiplying this budget
    # into the production partitions or short-program lanes.
    if budget >= 32 and build.worker_limit() >= 16:
        return 6
    if budget >= 24 and build.worker_limit() >= 12:
        return 4
    return 1


def run_reference(cmd, env, ready):
    """Signal after L5 validation, not after the three full generations."""
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb", buffering=0) as notify:
        try:
            proc = subprocess.Popen(cmd, cwd=ROOT, pass_fds=(writer,),
                                    env=dict(env, CHECKALL_SPLICE_FD=str(writer)))
        finally:
            os.close(writer)
        with proc:
            # EOF on early failure also releases the other independent lanes.
            notify.read(1)
            ready.set()
            return proc.wait()


@dataclass(frozen=True)
class Lane:
    name: str
    jobs: int
    command: tuple
    report: str = ""


def options(argv):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--merge", action="store_true", help="one fresh self-build + REQUIRED+EXTRA core behavior checks; use --release for the full corpus")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--dev", dest="mode", action="store_const", const="dev", help="build the compiler only")
    for name in ("micro", "smoke", "quick", "fixedpoint"):
        group.add_argument("--" + name, dest="mode", action="store_const", const=name,
                           help="default: short behavior checks, no self-build" if name == "smoke" else None)
    group.add_argument("--full", "--release", dest="mode", action="store_const", const="full",
                       help="full corpus and both cold three-generation proofs")
    group.add_argument("--light", "--no-fixedpoint", dest="mode", action="store_const", const="light",
                       help="full behavior checks without self-building")
    group.add_argument("--case", action="append", metavar="PROGRAM.py", help="target a case in both modes")
    group.add_argument("--win64", dest="mode", action="store_const", const="win64",
                       help="native Windows acceptance: layout, CTest, smoke, Win64 O0/O2 corpus, 3-gen fixed point")
    default_jobs = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 4)
    p.add_argument("--jobs", type=int, default=int(os.getenv("BUILD_JOBS", default_jobs)))
    p.add_argument("--no-build", action="store_true")
    p.add_argument("--base", help="validate the named Git baseline; never filters the full suite")
    p.add_argument("--plan", action="store_true")
    p.add_argument("--history-dir", type=Path, help="use prior coverage times for work order (default: build directory)")
    p.add_argument("--linker", choices=["lld"], help="use ld.lld only for the two program-test lanes")
    p.add_argument("--link-plan", action="store_true", help="preflight LLD command reuse in isolated program packages")
    p.add_argument("--resident", dest="resident", action="store_true", default=None,
                   help="reuse compiler supervisors only in program-test lanes (default: on for --merge)")
    p.add_argument("--no-resident", dest="resident", action="store_false",
                   help="use fresh compiler processes in the program-test lanes")
    p.add_argument("--integrated-as", action="store_true", help="use Clang integrated assembler in L5 proof")
    proof = p.add_mutually_exclusive_group()
    proof.add_argument("--units", action="store_true", help="explicit production proof instead of whole-L5 proof")
    proof.add_argument("--both", action="store_true", help="require both independent fixed points")
    args = p.parse_args(argv)
    if args.jobs < 1:
        p.error("--jobs must be positive")
    if args.merge and (args.case or args.mode not in (None, "full")):
        p.error("--merge cannot be combined with --dev/--micro/--smoke/--quick/--light/--fixedpoint/--case; use --merge alone or --release")
    explicit_proof = args.both or args.units or args.integrated_as
    if args.case:
        args.mode = "case"
    elif args.mode is None:
        args.mode = "merge" if args.merge or explicit_proof else "smoke"
    if args.link_plan and (args.linker != "lld" or args.mode == "full"):
        p.error("--link-plan requires --linker lld outside release")
    if args.resident is None:
        args.resident = args.mode == "merge"
    if args.resident and args.mode in ("dev", "full", "fixedpoint"):
        p.error("--resident is a development/merge option; release always uses fresh drivers")
    if args.linker and args.mode in ("dev", "fixedpoint"):
        p.error("--linker requires program tests")
    if args.mode == "dev" and (args.no_build or args.merge):
        p.error("--dev only builds; do not combine with --merge or --no-build")
    if args.mode == "win64" and (args.merge or args.case or args.linker or args.link_plan
                                 or args.resident or args.both or args.units or args.integrated_as):
        p.error("--win64 is a standalone native Windows tier; do not combine with --merge/--case/link/proof switches")
    if args.mode == "full":
        if args.units:
            p.error("release requires both proofs; use --fixedpoint --units for a single chain")
        args.both = True
    if args.mode not in ("merge", "full", "fixedpoint") and (args.both or args.units or args.integrated_as):
        p.error("fixed-point options require merge, full or fixedpoint")
    if args.integrated_as and args.units:
        p.error("--integrated-as applies only to whole-L5 verification")
    if args.case:
        try:
            standalone.select_cases(names=args.case)
        except ValueError as e:
            p.error(str(e))
    return args


def win64_tasks(directory, jobs):
    py = sys.executable
    compiler = str(directory / "pyadamas.exe")
    if jobs >= 20:
        # Measured Win64 peak RSS: fixedpoint(12) ~4.4GB, win_corpus(16) ~2.8GB (<1GB/slot).
        # At 24 slots, launch fixedpoint(11)+O2(6)+O0(6)+layout(1)=24 together, then ctest(6)+win_smoke(6).
        corpus_jobs = max(1, jobs // 4)
        fp_jobs = max(1, min(12, jobs - 2 * corpus_jobs - 1))
        aux_jobs = max(1, min(8, corpus_jobs))
    elif jobs >= 12:
        # Under medium budgets, balance O0/O2 and fixedpoint to avoid leaving a long tail after short lanes finish.
        corpus_jobs = max(1, (jobs - 1) // 3)
        fp_jobs = max(1, min(6, jobs - 2 * corpus_jobs - 1))
        aux_jobs = max(1, min(4, corpus_jobs))
    else:
        fp_jobs = max(1, min(4, jobs // 4))
        corpus_jobs = max(1, (jobs - fp_jobs) // 2)
        aux_jobs = max(1, min(4, max(1, jobs // 3)))
    yield Lane("layout", 1, ("bash", "tests/check_size.sh"))
    yield Lane("test_win_corpus", 1, (py, "tools/test_win_corpus.py"))
    yield Lane("ctest", aux_jobs, ("ctest", "--test-dir", str(directory), "--no-tests=error", "--output-on-failure"))
    yield Lane("win_smoke", aux_jobs, (py, "tools/win_smoke.py", compiler, "--jobs", str(aux_jobs)))
    yield Lane("fixedpoint", fp_jobs, (py, "bootstrap/verify_win64.py", str(directory), "--jobs", str(fp_jobs)))
    yield Lane("O0", corpus_jobs, (py, "tools/win_corpus.py", "--compiler", compiler,
               "--opt", "0", "--jobs", str(corpus_jobs)), "win-corpus-0.json")
    yield Lane("O2", corpus_jobs, (py, "tools/win_corpus.py", "--compiler", compiler,
               "--opt", "2", "--jobs", str(corpus_jobs)), "win-corpus-2.json")


def tasks(args, directory):
    n = args.jobs
    mode = args.mode
    py = sys.executable
    compiler, rt = directory / "pyadamas", directory / "rt.o"
    if mode == "dev":
        return
    if mode == "win64":
        yield from win64_tasks(directory, n)
        return
    full = mode == "full"
    # Explicit proof switches retain the historical proof paths. A normal
    # merge proves the candidate can rebuild itself, not a fixed point.
    proof = full or mode == "fixedpoint" or args.both or args.units or args.integrated_as
    single = mode == "merge" and not proof
    if overlap_build(args):
        # Complete the entire default target set after native prerequisites.
        # Charge the cross-runtime sub-build to the shared budget.
        aux = min(8, max(3, n // 5))
        yield Lane("remaining_targets", aux, ("cmake", "--build", directory, "-j", "2"))
    fresh = full or os.getenv("CHECKALL_FIXEDPOINT_FRESH") == "1"
    production = proof and (args.units or args.both)
    reference = proof and not args.units
    # A stage1 guard can run concurrently with each proof. Reserve its slots.
    parallel = reference_workers(n) if reference and full else 1
    old = min(n, parallel + 2) if reference else 0
    limit = n - old if n > old else n
    workers = min(build.worker_limit(), max(1, (limit+1)//2)) if production else 0
    guards = min(8, max(1, limit//6)) if production else 0
    if production:
        workers = min(workers, max(1, limit - guards))
    if single:
        workers = min(build.worker_limit(), max(1, n // 2))
        yield Lane("selfbuild", workers, (py, "bootstrap/verify_units.py", directory,
                   "--single", "--jobs", str(workers)), "selfbuild.json")
    remaining = n - old - workers - guards
    if reference:
        flags = (["--full-equiv"] if full else []) + (["--no-cache"] if fresh else [])
        if args.integrated_as:
            flags.append("--integrated-as")
        yield Lane("l5", old, ("bash", "tools/bootstrap_fixedpoint2.sh", "--stage0", compiler,
                  "--rt-o", rt, "--fixedpoint", "--standalone", *flags), "fixedpoint.json")
    if production:
        yield Lane("units", min(n, workers+guards), (py, "bootstrap/verify_units.py", directory,
                   "--jobs", str(workers), "--guards", str(guards),
                   *(["--full"] if full else [])), "fixedpoint-units.json")
    if mode == "fixedpoint":
        return
    census = mode in ("light", "merge", "full")
    if mode not in ("micro", "case"):
        yield Lane("layout", 1, ("bash", "tests/check_size.sh"))
        if census:
            # The oracle's 568 fixtures are a long, IO-heavy fixed lane. Queue it
            # before the short unit tests so it starts with the self-build and
            # never becomes the tail that decides the run length.
            oracle = max(1, min(5, n - workers - 1))
            yield Lane("oracle", oracle, (py, "bootstrap/check_cases.py", directory, str(oracle)))
        ctest_slots = 2 if n >= 8 else 1
        yield Lane("ctest", ctest_slots, ("ctest", "--test-dir", directory,
                   "--no-tests=error", "--output-on-failure", "-j", str(ctest_slots)))
        suite_jobs = min(8, max(1, n // 2))
        suite_opts = ("--opt", "2") if mode in ("smoke", "quick") else ("--opt", "0", "--opt", "2")
        yield Lane("compile_suite", suite_jobs, (py, "tools/compile_suite.py",
                   "--compiler", str(compiler), "--runtime", str(rt),
                   "--jobs", str(suite_jobs), *suite_opts))
        if mode in ("merge", "full") and n >= 4:
            # Serial unit tests: a 4-slot claim bought no wall time.
            yield Lane("test_codegen", 1, (py, "bootstrap/test_codegen.py", compiler))
        if mode in ("merge", "full"):
            yield Lane("test_profile_short", 1, (py, "bootstrap/test_profile_short.py"))
            yield Lane("test_memoryssa", 1, (py, "bootstrap/test_memoryssa.py"))
            yield Lane("test_sccp", 1, (py, "bootstrap/test_sccp.py"))
            yield Lane("test_gvn_dse", 1, (py, "bootstrap/test_gvn_dse.py"))
            yield Lane("test_gvn_fields_native", 1, (py, "bootstrap/test_gvn_fields_native.py", compiler))
            yield Lane("test_call_effects", 1, (py, "bootstrap/test_call_effects.py"))
            yield Lane("test_dse_paths", 1, (py, "bootstrap/test_dse_paths.py"))
            yield Lane("test_dse_paths_native", 1, (py, "bootstrap/test_dse_paths_native.py", compiler))
            yield Lane("test_escape", 1, (py, "bootstrap/test_escape.py"))
            yield Lane("test_local_escape", 1, (py, "bootstrap/test_local_escape.py"))
            yield Lane("test_escape_native", 1, (py, "bootstrap/test_escape_native.py", compiler))
            yield Lane("test_local_escape_native", 1, (py, "bootstrap/test_local_escape_native.py", compiler))
            yield Lane("test_ra_reuse", 1, (py, "bootstrap/test_ra_reuse.py"))
            yield Lane("test_ra_reuse_native", 1, (py, "bootstrap/test_ra_reuse_native.py", compiler))
            yield Lane("test_machine_schedule", 1, (py, "bootstrap/test_machine_schedule.py"))
            yield Lane("test_machine_schedule_native", 1, (py, "bootstrap/test_machine_schedule_native.py", compiler))
            yield Lane("test_pgo", 1, (py, "bootstrap/test_pgo.py"))
            yield Lane("test_pgo_native", 1, (py, "bootstrap/test_pgo_native.py", compiler))
            yield Lane("test_simd_loop", 1, (py, "bootstrap/test_simd_loop.py"))
            yield Lane("test_simd_loop_native", 1, (py, "bootstrap/test_simd_loop_native.py", compiler))
            yield Lane("test_lto", 1, (py, "bootstrap/test_lto.py"))
            yield Lane("test_lto_native", 1, (py, "bootstrap/test_lto_native.py", compiler))
            yield Lane("test_int_select", 1, (py, "bootstrap/test_int_select.py"))
            yield Lane("test_int_select_native", 1, (py, "bootstrap/test_int_select_native.py", compiler))
            yield Lane("test_float_window", 1, (py, "bootstrap/test_float_window.py"))
            yield Lane("test_float_window_native", 1, (py, "bootstrap/test_float_window_native.py", compiler))
            yield Lane("test_semantic_diff", 1, (py, "bootstrap/test_semantic_diff.py"))
            yield Lane("semantic_diff", 1, (py, "bootstrap/semantic_diff.py", "--build-dir", directory,
                                           "--seeds", "2", "--seconds", "120"))
            yield Lane("test_resident_build", 1, (py, "tools/test_resident_build.py"))
        for test in ("tests/test_train_splice.py", "tests/test_train_refs.py", "bootstrap/test_build.py",
                     "bootstrap/test_arch_contracts.py", "bootstrap/test_bisect_passes.py",
                     "bootstrap/test_bce_safety.py", "bootstrap/test_machine_contract.py",
                     "bootstrap/test_module_init.py", "bootstrap/test_semantic_facts.py",
                     "tools/test_selfhost_standalone.py", "bootstrap/test_gate.py"):
            yield Lane(Path(test).stem, 1, (py, test))
    # Merge keeps the full CTest/oracle/layout coverage but trims the two
    # elastic corpus lanes to the checked-in REQUIRED+EXTRA core.  Light and
    # release retain the complete timing-sensitive corpus.
    flags = ["--require-all"] if mode in ("light", "full") else []
    if mode in ("micro", "smoke"):
        flags = ["--subset", mode]
    if args.case:
        flags = [item for name in args.case for item in ("--case", name)]
    if args.link_plan:
        flags.append("--link-plan")
    if args.resident:
        flags.append("--resident")
    if args.linker:
        flags.extend(["--linker", args.linker])
    # Elastic lanes consume the free slots, including slots released by other lanes.
    for opt in (2, 0):
        prefix = "coverage" if census else mode
        hints = ["--history", (args.history_dir or directory) / f"coverage-{opt}.json"] if census else []
        yield Lane(f"O{opt}", 0, (py, "tools/selfhost_standalone.py", "--seed", compiler,
                   "--rt-o", rt, "--jobs", str(min(n, 32)), "--opt", str(opt), *flags, *hints), f"{prefix}-{opt}.json")


def schedule(lanes, budget, invoke, slots):
    pending = list(lanes)
    active = {}
    with ThreadPoolExecutor(max_workers=len(lanes)) as pool:
        while pending or active:
            for task in pending.copy():
                if task.jobs <= budget and (task.jobs or not any(x.jobs for x in pending)):
                    budget -= task.jobs
                    active[pool.submit(invoke, task)] = task
                    pending.remove(task)
            if not pending and budget:
                slots.release(budget)
                budget = 0
            if not active:
                raise ValueError("invalid job budget")
            finished, _ = wait(active, return_when=FIRST_COMPLETED)
            for f in finished:
                task = active.pop(f)
                budget += task.jobs
                yield task, f.result()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_report(task, report, candidate, runtime, mode):
    if task.name == "selfbuild":
        import units
        stages = report["stages"]
        if (report["kind"] != "single-selfbuild" or report["stage0_sha256"] != candidate
                or report["rt_o_sha256"] != runtime or report["cache"] != {"enabled": 0, "hit": 0}
                or len(stages) != 1 or stages[0]["parent_sha256"] != candidate
                or [u["unit"] for u in stages[0]["units"]] != list(range(units.UNIT_COUNT))
                or not stages[0]["sha256"] or not report["smoke_matches_cpython"]
                or report["verdict"] != {"result": "selfbuilt"} or "fixedpoint" in report):
            raise ValueError("incomplete single-generation evidence")
    elif task.name in ("units", "l5"):
        if (report["stage0_sha256"] != candidate or report["rt_o_sha256"] != runtime or
                report["verdict"]["result"] != "verified" or not report["fixedpoint"]["p1_p2_equal"]
                or not report["fixedpoint"]["binaries_equal"] or not report["standalone"]["verified"]
                or report["equiv"]["diff"] or report["equiv"]["skip"]
                or report["equiv"]["compared"] + report["equiv"].get("rejected", 0) != report["equiv"]["total"]
                or report["equiv"]["total"] < (48 if mode == "full" else 16)):
            raise ValueError("incomplete fixed-point evidence")
        from verify_units import examples
        rows = report["tables"]["equiv"]
        expected = [p.stem for p in examples(mode == "full")]
        required = {p.stem for p in examples(False)}
        if ([r["name"] for r in rows] != expected or len(rows) != report["equiv"]["total"]
                or sum(r["result"] == "equal" for r in rows) != report["equiv"]["compared"]
                or any(r["result"] != "equal" and (r["name"] in required or
                       r["result"] != "verified_rejection") for r in rows)):
            raise ValueError("incomplete program or rejection comparison")
        if (mode == "full" or os.getenv("CHECKALL_FIXEDPOINT_FRESH") == "1") and (
                report["cache"]["enabled"] or report["cache"]["hit"]):
            raise ValueError("cold proof used a cache")
    else:
        if report["seed_sha256"] != candidate or report["rt_sha256"] != runtime or report["failures"]:
            raise ValueError("inconsistent candidate or failed cases")
        if "--linker" in task.command and report.get("linker") != "lld":
            raise ValueError("missing LLD selection in corpus report")
        if "--resident" in task.command:
            resident = report["resident"]
            by_bundle = {}
            standalone_plain = 0
            for row in report["cases"]:
                if "bundle" in row:
                    by_bundle.setdefault(row["bundle"], []).append(row)
                elif not row["flags"]:
                    standalone_plain += 1
            bundled_plain = sum(1 for members in by_bundle.values() if not any(r["flags"] for r in members))
            wanted = 2 * (bundled_plain + standalone_plain)
            got = resident.get("requests", 0)
            if (wanted and not resident.get("starts")) or got < wanted or (
                    not resident.get("fallbacks") and got != wanted):
                raise ValueError("missing or inconsistent resident compiler evidence")
        if report["opt"] != int(task.name[1]):
            raise ValueError("wrong optimization level")
        if mode in ("merge", "light", "full"):
            expected = [p.name for p in standalone.select_cases(mode != "merge")]
            if [r["file"] for r in report["cases"]] != expected:
                raise ValueError("incomplete corpus")
            for row in report["cases"]:
                lanes = ["native", "standalone"]
                if report["opt"] == 2 and row["file"] == "loop_jump_threading.py":
                    lanes.append("pipe")
                if any(row[lane]["state"] != "ok" for lane in lanes):
                    raise ValueError(f"failed case {row['file']}")


def core_groups(allowed):
    """Group only CPUs in the caller's affinity. Never assume adjacent SMT IDs."""
    groups = {}
    try:
        for cpu in sorted(allowed):
            key = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list").read_text().strip()
            groups.setdefault(key, set()).add(cpu)
    except OSError:
        return []
    return list(groups.values())


def lane_masks(lanes, budget):
    # The L5 frontend and its ordered backend merge are on the critical path.
    # Reserve whole cores, but leave at least two thirds to scalable lanes.
    reserve = next((lane.jobs for lane in lanes if lane.name == "l5"), 0)
    if budget < 12 or len(lanes) < 2 or os.getenv("CHECKALL_AFFINITY") == "0":
        return {}
    allowed = os.sched_getaffinity(0)
    if not reserve:
        if not any(lane.name == "oracle" for lane in lanes):
            return {}
        return {lane.name: allowed for lane in lanes}
    groups = core_groups(allowed)
    if len(groups) < 3 * reserve:
        return {}
    dedicated = set().union(*groups[-reserve:])
    return {lane.name: dedicated if lane.name == "l5" else allowed - dedicated for lane in lanes}


def win64_memory_budget(requested):
    # Measured via Job Object (15.7GB Win11): fixedpoint(12) ~4.4GB, win_corpus(16) ~2.8GB
    # (~200-370MB/slot). Reserve 3.5GB for the OS, budget 512MB/slot, and cap at 24 to limit SMT contention.
    if os.name != "nt":
        return requested
    try:
        import ctypes

        class _MemStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        st = _MemStatus()
        st.dwLength = ctypes.sizeof(_MemStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            total_gb = st.ullTotalPhys / float(1024 ** 3)
            cap = max(4, min(24, int((total_gb - 3.5) / 0.5)))
            return min(requested, cap)
    except Exception:
        pass
    return min(requested, 16)


def proof_budget(args):
    if args.mode == "win64":
        return win64_memory_budget(args.jobs)
    # Reserve headroom for process creation and links on SMT machines. Both
    # full corpus lanes share slots, also when no dual proof is requested.
    census = args.mode in ("merge", "light")
    if not (args.both or census) or args.jobs < 24 or os.getenv("CHECKALL_AFFINITY") == "0":
        return args.jobs
    allowed = os.sched_getaffinity(0)
    cores = len(core_groups(allowed))
    if cores < 12:
        return args.jobs
    return min(args.jobs, cores + (len(allowed) - cores) // 3)


class _FairLaneSlots:
    def __init__(self, pool, lane):
        self._pool = pool
        self._lane = lane
    def acquire(self):
        self._pool.acquire(self._lane)
    def release(self):
        self._pool.release(1)


class FairSlots:
    # A plain Semaphore lets one elastic lane reacquire released slots while the
    # other lane is still waiting. Rotate admission so O0 and O2 make equal progress.
    def __init__(self, lanes):
        self._lanes = list(dict.fromkeys(lanes))
        self._waiters = {name: 0 for name in self._lanes}
        self._tokens = 0
        self._next = 0
        self._cv = threading.Condition()
    def lane(self, name):
        if name not in self._waiters:
            raise ValueError("unknown slot lane: " + str(name))
        return _FairLaneSlots(self, name)
    def release(self, count=1):
        if count <= 0:
            return
        with self._cv:
            self._tokens += count
            self._cv.notify_all()
    def acquire(self, name):
        with self._cv:
            self._waiters[name] += 1
            try:
                while True:
                    if self._tokens > 0 and self._owner() == name:
                        self._tokens -= 1
                        self._waiters[name] -= 1
                        self._next = (self._lanes.index(name) + 1) % len(self._lanes)
                        self._cv.notify_all()
                        return
                    self._cv.wait()
            except BaseException:
                self._waiters[name] -= 1
                self._cv.notify_all()
                raise
    def _owner(self):
        n = len(self._lanes)
        i = 0
        while i < n:
            name = self._lanes[(self._next + i) % n]
            if self._waiters[name] > 0:
                return name
            i += 1
        return ""


def verify(args, directory, lanes):
    start = time.monotonic()
    candidate = sha(directory / "pyadamas")
    runtime = sha(directory / "rt.o")
    if candidate != json.loads((directory / "bootstrap/build.json").read_bytes())["binary_sha256"]:
        raise ValueError("compiler hash does not match build manifest")
    env = dict(os.environ, PYADAMAS_NO_FALLBACK="1", PYTHONUNBUFFERED="1")
    for key in ("PYADAMAS_SELFHOST_BIN", "PYADAMAS_STAGE0_BIN", "PYADAMAS_FORCE_STAGE0"):
        env.pop(key, None)
    timings = dict(mode=args.mode, jobs=args.jobs, binary_sha256=candidate, rt_sha256=runtime, lanes={})
    timings["requested_jobs"] = getattr(args, "requested_jobs", args.jobs)
    timings["corpus_linker"] = args.linker or "default"
    timings["resident"] = args.resident
    timings["link_plan_requested"] = args.link_plan
    timings["planned_generations"] = {lane.name: 1 if lane.name == "selfbuild" else 3
                             for lane in lanes if lane.name in ("selfbuild", "units", "l5")}
    masks = lane_masks(lanes, args.jobs)
    timing_cpu = reserve_timing_core(masks, args.mode)
    timings["timing_cpu"] = timing_cpu
    timings["l5_cpus"] = sorted(masks.get("l5", ()))
    elastic = [lane.name for lane in lanes if lane.jobs == 0]
    slots = FairSlots(elastic) if len(elastic) > 1 else threading.Semaphore(0)
    # In large fresh dual proofs the single-process splice otherwise runs
    # against 19 compiler jobs. Only defer the memory-heavy lanes, not the
    # oracle or tool checks. All waits are included in the gate clock.
    defer = args.both and args.mode == "full" and args.jobs >= 16 and any(t.name == "l5" for t in lanes)
    ready = threading.Event()
    def invoke(task):
        if defer and task.name in ("units", "O0", "O2"):
            ready.wait()
        try:
            return pinned(task)
        finally:
            if task.name == "l5":
                ready.set()

    def pinned(task):
        if not masks:
            return run_lane(task)
        # Linux affinity applies to the calling worker thread and its children.
        previous = os.sched_getaffinity(0)
        try:
            try:
                os.sched_setaffinity(0, masks[task.name])
            except OSError:
                return run_lane(task)
            return run_lane(task)
        finally:
            if os.sched_getaffinity(0) != previous:
                os.sched_setaffinity(0, previous)

    def run_lane(task):
        t0 = time.monotonic()
        cmd = list(task.command)
        label = str(task.jobs) if task.jobs else "shared"
        print(f"+{t0-start:.2f}s start {task.name} ({label} slots)", flush=True)
        with tempfile.TemporaryDirectory(dir=directory, prefix=".gate-") as tmp:
            if task.report:
                path = Path(tmp) / task.report
                cmd.extend(["--json", path])
            if not task.jobs:
                lane_slots = slots.lane(task.name) if isinstance(slots, FairSlots) else slots
                rc = standalone.main(list(map(str, cmd[2:])), slots=lane_slots, timing_cpu=timing_cpu)
            else:
                local = env
                if task.name == "remaining_targets":
                    local = dict(env, JOBS=str(task.jobs - 1))
                if task.name == "ctest":
                    local = dict(env, PYADAMAS_TEST_JOBS=str(6 if task.jobs > 1 else 1))
                if task.name == "l5":
                    workers = max(1, task.jobs - 2)
                    local = dict(env, CHECKALL_GUARD_JOBS=str(max(1,task.jobs-workers)),
                                 CHECKALL_CODEGEN_JOBS=str(workers), CHECKALL_EQ_JOBS=str(task.jobs))
                if task.name == "l5" and defer:
                    rc = run_reference(cmd, local, ready)
                else:
                    rc = subprocess.run(cmd, env=local, cwd=ROOT).returncode
            if task.report and not rc:
                try:
                    check_report(task, json.loads(path.read_bytes()), candidate, runtime, args.mode)
                except (KeyError, TypeError, ValueError, OSError) as exc:
                    print(f"{task.name}: invalid report: {exc}", file=sys.stderr)
                    rc = 1
            if task.report:
                for report in Path(tmp).glob("*.json"):
                    name = "failed-"+report.name if rc else report.name
                    report.replace(directory / name)
        end = time.monotonic()
        return dict(rc=rc, start=t0-start, seconds=end-t0, end=end-start, jobs=task.jobs)
    rows = timings["lanes"]
    for task, row in schedule(lanes, args.jobs, invoke, slots):
        rows[task.name] = row
        status = "FAIL" if row["rc"] else "ok"
        print(f"+{row['end']:.2f}s {status} {task.name}: {row['seconds']:.2f}s", flush=True)
    failed = [k for k,v in rows.items() if v["rc"]]
    if candidate != sha(directory/"pyadamas") or runtime != sha(directory/"rt.o"):
        failed.append("candidate_changed")
    timings.update(seconds=time.monotonic()-start, failures=failed)
    if args.both:
        timings["production_done"] = max(r["end"] for name,r in rows.items() if name != "l5")
    name = "gate-" + args.mode + ".json"
    with tempfile.NamedTemporaryFile("w", dir=directory, delete=False) as tmp:
        json.dump(timings, tmp, indent=2)
        tmp.write("\n")
    os.replace(tmp.name, directory / name)
    print(f"Native gate: {timings['seconds']:.2f}s; failed={failed}; {directory / name}")
    return int(bool(failed))


def verify_win64(args, directory, lanes):
    # Native Windows gate: never writes gate-merge.json or substitutes for Linux ELF gates.
    sys.path.insert(0, str(ROOT / "tools"))
    import win_corpus
    import win_fastcc

    start = time.monotonic()
    compiler_path = directory / "pyadamas.exe"
    runtime_path = directory / "rt_win64_full.a"
    candidate = sha(compiler_path)
    runtime = sha(runtime_path)
    build_manifest = directory / "bootstrap/build.json"
    if build_manifest.is_file():
        want = json.loads(build_manifest.read_text(encoding="utf-8"))["binary_sha256"]
        if want != candidate:
            raise ValueError("compiler hash does not match build manifest")
    full_files = [p.name for p in standalone.select_cases(True)]
    fast_cc = win_fastcc.prepare_fast_cc()
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYADAMAS_NO_FALLBACK="1")
    for key in ("PYADAMAS_SELFHOST_BIN", "PYADAMAS_STAGE0_BIN", "PYADAMAS_FORCE_STAGE0"):
        env.pop(key, None)
    if fast_cc:
        env.update(win_fastcc.fastcc_env(fast_cc))

    with tempfile.TemporaryDirectory(prefix="pa-wingate-mc-", ignore_cleanup_errors=True) as mc_td:
        mc_root = Path(mc_td)

        def run_task(task):
            t0 = time.monotonic()
            cmd = list(task.command)
            local_env = dict(env)
            rel = {}
            print(f"win64 gate start {task.name} ({task.jobs} jobs)", flush=True)
            if task.name == "ctest":
                local_env["PYADAMAS_TEST_JOBS"] = str(task.jobs)
                local_env["PYADAMAS_MODCACHE"] = str(mc_root / "ctest")
            elif task.name == "win_smoke":
                if fast_cc:
                    cmd += ["--fast-cc", fast_cc]
                cmd += ["--modcache", str(mc_root / "smoke")]
            elif task.name in ("O0", "O2"):
                if fast_cc:
                    cmd += ["--fast-cc", fast_cc]
                cmd += ["--modcache", str(mc_root / f"opt{task.name[1]}")]
            if task.report:
                with tempfile.TemporaryDirectory(dir=directory, prefix=".wingate-") as tmp:
                    out = Path(tmp) / task.report
                    cmd += ["--json", str(out)]
                    rc = subprocess.run(cmd, env=local_env, cwd=ROOT).returncode
                    skipped_info = {}
                    if rc == 0:
                        try:
                            report = json.loads(out.read_text(encoding="utf-8"))
                            opt = int(task.name[1:])
                            win_corpus.verify_report(report, candidate, runtime, opt, full_files)
                            skipped_info = report.get("skipped_by_reason", {})
                        except (OSError, ValueError, KeyError, TypeError) as exc:
                            print(f"{task.name}: invalid report: {exc}", file=sys.stderr)
                            rc = 1
                    if out.is_file():
                        shutil.copy2(out, directory / task.report)
                    rel["skipped_by_reason"] = skipped_info if rc == 0 else {}
            else:
                rc = subprocess.run(cmd, env=local_env, cwd=ROOT).returncode
            end = time.monotonic()
            row = dict(rc=rc, start=t0 - start, seconds=end - t0, end=end - start, jobs=task.jobs)
            row.update(rel)
            print(f"win64 gate {('FAIL' if rc else 'ok')} {task.name}: {row['seconds']:.2f}s", flush=True)
            return task.name, row

        # Schedule all lanes under the shared slot budget so ctest/win_smoke do not oversubscribe the 15.7GB host.
        # Start the three long lanes (O2/O0/fixedpoint) plus layout first; short lanes fill slots as they free up.
        priority = {"fixedpoint": 0, "O2": 1, "O0": 2, "layout": 3,
                    "test_win_corpus": 4, "ctest": 5, "win_smoke": 6}
        pending = sorted(lanes, key=lambda t: (priority.get(t.name, 99), -t.jobs))
        budget = max(args.jobs, max((t.jobs for t in pending), default=1))
        active = {}
        rows = {}
        with ThreadPoolExecutor(max_workers=len(lanes)) as pool:
            while pending or active:
                for task in pending.copy():
                    if task.jobs <= budget:
                        budget -= task.jobs
                        active[pool.submit(run_task, task)] = task
                        pending.remove(task)
                if not active:
                    raise ValueError("invalid win64 job budget")
                finished, _ = wait(active, return_when=FIRST_COMPLETED)
                for fut in finished:
                    task = active.pop(fut)
                    budget += task.jobs
                    name, row = fut.result()
                    rows[name] = row

    fp_evidence = None
    fp_report_path = directory / "bootstrap/win64-fixedpoint.json"
    if rows.get("fixedpoint", {}).get("rc") == 0:
        try:
            fp_evidence = json.loads(fp_report_path.read_text(encoding="utf-8"))
            if (fp_evidence.get("passed") is not True
                    or fp_evidence.get("stage1") != candidate
                    or fp_evidence["stage2"]["source"] != fp_evidence["stage3"]["source"]
                    or fp_evidence["stage2"]["objects"] != fp_evidence["stage3"]["objects"]
                    or fp_evidence["stage2"]["binary"] != fp_evidence["stage3"]["binary"]):
                rows["fixedpoint"]["rc"] = 1
        except (OSError, KeyError, TypeError, ValueError) as exc:
            print(f"fixedpoint evidence invalid: {exc}", file=sys.stderr)
            rows["fixedpoint"]["rc"] = 1

    if candidate != sha(compiler_path) or runtime != sha(runtime_path):
        failed_extra = ["candidate_changed"]
    else:
        failed_extra = []
    failed = [k for k, v in sorted(rows.items()) if v["rc"]] + failed_extra
    timings = dict(
        mode="win64", target="x86_64-win64", jobs=args.jobs,
        binary_sha256=candidate, rt_sha256=runtime,
        seconds=time.monotonic() - start, lanes=rows, failures=failed,
        fixedpoint_passed=bool(fp_evidence and fp_evidence.get("passed")) and rows.get("fixedpoint", {}).get("rc") == 0,
        not_equivalent_to_linux_merge=[
            "oracle（Linux SysV .s 种子对照与 --mode=native）",
            "Linux ELF selfbuild/l5/units 固定点链（本档以 Win64 原生三代固定点替代）",
            "SysV 后端标签/寄存器分配专属单测与 POSIX-only/外部库语料（语料 skipped 项见 win-corpus-*.json）",
        ],
    )
    report_path = directory / "gate-win64.json"
    with tempfile.NamedTemporaryFile("w", dir=directory, encoding="utf-8", delete=False) as tmp:
        json.dump(timings, tmp, indent=2, ensure_ascii=False)
        tmp.write("\n")
    os.replace(tmp.name, report_path)
    print(f"Win64 gate: {timings['seconds']:.2f}s; failed={failed}; {report_path}", flush=True)
    return int(bool(failed))


def overlap_build(args):
    # Keep release ordering intact. Tiny budgets are better used serially.
    return args.mode == "merge" and not args.no_build and args.jobs >= 12


def build_targets(mode):
    if mode == "win64":
        return ["compiler", "pyadamas_rt_win64"]
    # Do not cross-compile optional Windows runtimes for local iterations.
    if mode in ("dev", "case", "micro", "fixedpoint"):
        return ["compiler"]
    if mode in ("smoke", "quick"):
        return ["native_checks"]
    return []  # Full behavior and release gates build every default target.


def main(argv):
    args = options(argv)
    default_build = "build/win" if args.mode == "win64" else "build/native"
    directory = Path(os.environ.get("PYADAMAS_BUILD_DIR", default_build)).resolve()
    if args.base:
        subprocess.run(["git", "rev-parse", "--verify", "--end-of-options", args.base+"^{commit}"],
                       check=True, stdout=subprocess.DEVNULL)
    args.requested_jobs = args.jobs
    args.jobs = proof_budget(args)
    if args.jobs != args.requested_jobs:
        print(f"Shared budget: {args.jobs} slots (requested ceiling {args.requested_jobs})", flush=True)
    lanes = list(tasks(args, directory))
    print(f"Native gate: {args.mode}; build={directory}; jobs={args.jobs}", flush=True)
    build_cmd = ["cmake", "--build", directory, "-j", str(args.jobs)]
    targets = ["native_checks"] if overlap_build(args) else build_targets(args.mode)
    if targets:
        build_cmd += ["--target", *targets]
    if args.plan:
        if not args.no_build:
            print("configure + build", ", ".join(targets) or "default targets")
        for task in lanes:
            print(task.name, task.jobs or "shared", *task.command)
        return 0
    if args.mode == "win64" and os.name != "nt":
        raise SystemExit("--win64 requires a native Windows host; on Linux use bash tools/checkall.sh")
    if not args.no_build:
        subprocess.run(["cmake", "-S", ".", "-B", directory, "-G", "Ninja",
                        "-DCMAKE_BUILD_TYPE=Release"], check=True)
        subprocess.run(build_cmd, check=True)
    if args.mode == "dev":
        return 0
    if args.mode == "win64":
        return verify_win64(args, directory, lanes)
    return verify(args, directory, lanes)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
