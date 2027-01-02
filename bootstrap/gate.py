"""Run native verification lanes on one frozen candidate; never promote a subset verdict."""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import platform
import re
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


# Compiler-relevant inputs: uncommitted changes here make a report non-release evidence.
SNAPSHOT_PATHS = (
    "src", "runtime", "stdlib",
    "bootstrap/runtime_selfhost*.py", "bootstrap/runtime_selfhost*.c",
    "bootstrap/runtime_signatures.py", "bootstrap/seed.lock",
    "bootstrap/pa_jobs_win.c", "bootstrap/compact_rt.ld",
    "tools/selfhost_manifest.py", "tools/compiler_layout.py",
    "CMakeLists.txt",
)
# Acceptance/release tiers that require a clean tree and a fresh build snapshot.
STRICT_SNAPSHOT_MODES = ("merge", "full", "fixedpoint", "win64")


def _tool_version(names):
    for name in names:
        try:
            done = subprocess.run([name, "--version"], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        lines = (done.stdout or done.stderr).splitlines()
        if lines:
            return lines[0].strip()
    return "unavailable"


def _git_output(*cmd):
    try:
        done = subprocess.run(["git", *cmd], cwd=ROOT, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def git_snapshot():
    head = _git_output("rev-parse", "HEAD")
    status = _git_output("status", "--porcelain", "--untracked-files=normal", "--", *SNAPSHOT_PATHS)
    dirty = None if status is None else [line[3:].strip() for line in status.splitlines() if line.strip()]
    return {"git_head": head.strip() if head else None, "dirty_paths": dirty}


def seed_pins():
    """(commit, digest, kind) pairs pinned by bootstrap/seed.lock; one per target."""
    pin = build.seed_info()
    pairs = []
    if pin.get("seed_sha256"):
        pairs.append((pin.get("seed_commit"), pin["seed_sha256"], "sysv"))
    if pin.get("win64_seed_sha256"):
        pairs.append((pin.get("win64_seed_commit", pin.get("seed_commit")), pin["win64_seed_sha256"], "win64"))
    return pairs


def shards_sha256():
    import selfhost_manifest
    return selfhost_manifest.shard_digest()


def snapshot_clean(fingerprint):
    return fingerprint.get("git_dirty") is False and fingerprint.get("git_head") is not None


def snapshot_fingerprint(args, directory):
    """Bind a report to commit, seed pin, source shards and toolchain.

    Raises ValueError when build.json cannot be tied to the current shards and
    bootstrap/seed.lock, or when a strict tier runs on a dirty tree without
    --allow-dirty. Non-strict tiers record the facts and only warn.
    """
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime())
    build_json = directory / "bootstrap/build.json"
    try:
        record = json.loads(build_json.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"missing or invalid build manifest: {build_json}") from exc
    pins = seed_pins()
    if not pins:
        raise ValueError("bootstrap/seed.lock pins no seed digest")
    rec_commit, rec_sha = record.get("seed_commit"), record.get("seed_sha256")
    match = next(((c, s, k) for c, s, k in pins if c == rec_commit and s == rec_sha), None)
    pin_commit, pin_sha, pin_kind = match or pins[0]
    current_shards = shards_sha256()
    git = git_snapshot()
    dirty = git["dirty_paths"]
    fingerprint = {
        "started_at": started,
        "git_head": git["git_head"],
        "git_dirty": None if dirty is None else bool(dirty),
        "dirty_paths": None if dirty is None else dirty[:20],
        "dirty_count": None if dirty is None else len(dirty),
        "seed_lock": "bootstrap/seed.lock",
        "seed_pin": pin_kind if match else None,
        "seed_commit": pin_commit,
        "seed_sha256": pin_sha,
        "build_seed_commit": record.get("seed_commit"),
        "build_seed_sha256": record.get("seed_sha256"),
        "shards_sha256": current_shards,
        "build_shards_sha256": record.get("shards_sha256"),
        "source_sha256": record.get("source_sha256"),
        "build_binary_sha256": record.get("binary_sha256"),
        "build_rt_sha256": record.get("rt_sha256"),
        "toolchain": {
            "cc": _tool_version(("cc", "gcc", "clang")),
            "ld": _tool_version(("ld",)),
            "cmake": _tool_version(("cmake",)),
            "python": platform.python_version(),
            "host": platform.platform(),
        },
        "dirty_override": False,
        "clean": False,
    }
    problems = []
    if match is None:
        expected = ", ".join(f"{k}={s[:12]}" for _, s, k in pins)
        problems.append(f"build.json seed_commit/seed_sha256 {str(rec_commit)[:12]}/{str(rec_sha)[:12]} "
                        f"do not match bootstrap/seed.lock ({expected})")
    if record.get("shards_sha256") != current_shards:
        state = ("missing; rebuild with the current build script"
                 if record.get("shards_sha256") is None
                 else f"{str(record.get('shards_sha256'))[:12]} != {current_shards[:12]}")
        problems.append(f"compiler shards changed since the last build (shards_sha256 {state})")
    if problems:
        raise ValueError("stale build snapshot: " + "; ".join(problems)
                         + "; rebuild the compiler (bash bootstrap/bootstrap.sh or cmake --build <build-dir>)")
    mode = getattr(args, "mode", None)
    strict = mode in STRICT_SNAPSHOT_MODES
    allow_dirty = bool(getattr(args, "allow_dirty", False))
    if strict and git["git_head"] is None:
        raise ValueError("git metadata unavailable; strict tiers require a git checkout")
    if dirty is None:
        if strict:
            raise ValueError("git status unavailable; strict tiers require a git checkout")
    elif dirty:
        if strict and not allow_dirty:
            shown = ", ".join(dirty[:5]) + (f" (+{len(dirty) - 5} more)" if len(dirty) > 5 else "")
            raise ValueError(f"dirty compiler tree on strict tier {mode}: {shown}; "
                             "commit the changes or pass --allow-dirty for a non-release report")
        if strict:
            fingerprint["dirty_override"] = True
        print(f"snapshot warning: compiler-relevant tree is dirty ({len(dirty)} paths); "
              "report is not release evidence", file=sys.stderr, flush=True)
    fingerprint["clean"] = snapshot_clean(fingerprint) and not fingerprint["dirty_override"]
    return fingerprint


def write_report(directory, filename, payload):
    """Write the stable report name atomically and keep a per-commit history copy."""
    data = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    with tempfile.NamedTemporaryFile("w", dir=directory, encoding="utf-8", delete=False) as tmp:
        tmp.write(data)
    os.replace(tmp.name, directory / filename)
    commit = (payload.get("fingerprint") or {}).get("git_head") or "nogit"
    history = directory / "history"
    try:
        history.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=history, encoding="utf-8", delete=False) as tmp:
            tmp.write(data)
        os.replace(tmp.name, history / (commit[:12] + "-" + filename))
    except OSError as exc:
        print(f"report history copy skipped: {exc}", file=sys.stderr, flush=True)
    return directory / filename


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
    min_jobs: int = 0  # Nonzero only for pools with a resizable --jobs argument.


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
    p.add_argument("--allow-dirty", action="store_true",
                   help="record a dirty compiler tree on strict tiers; such reports are marked non-release evidence")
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


def _find_git_bash():
    # System32/bash.exe is the WSL launcher, not a native POSIX shell, and
    # CreateProcess searches System32 before PATH when given bare "bash".
    candidates = [
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe",
        Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Git/bin/bash.exe",
    ]
    git = shutil.which("git")
    if git:
        git_root = Path(git).resolve().parent.parent
        candidates.append(git_root / "bin/bash.exe")
        candidates.append(git_root / "usr/bin/bash.exe")
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        cand = Path(entry) / "bash.exe"
        low = str(cand).lower()
        if "system32" not in low and "windowsapps" not in low:
            candidates.append(cand)
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return "bash"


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
    shell = _find_git_bash()
    yield Lane("layout", 1, (shell, "tests/check_size.sh"))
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
        if mode in ("merge", "full"):
            # Run the 44 isolated codegen tests in parallel; schedule ahead of compile_suite
            # so it launches alongside selfbuild/oracle on 24+ slot hosts.
            cg_jobs = max(1, min(4, n // 6))
            yield Lane("test_codegen", cg_jobs, (py, "bootstrap/test_codegen.py", compiler, "--jobs", str(cg_jobs)))
        suite_jobs = min(8, max(1, n // 2))
        suite_opts = ("--opt", "2") if mode in ("smoke", "quick") else ("--opt", "0", "--opt", "2")
        yield Lane("compile_suite", suite_jobs, (py, "tools/compile_suite.py",
                   "--compiler", str(compiler), "--runtime", str(rt),
                   "--jobs", str(suite_jobs), *suite_opts), min_jobs=(suite_jobs + 1) // 2)
        # Keep the audit models in one lane and share module imports.
        models = (
            "bootstrap.test_toolchain",
            "bootstrap.test_dev",
            "bootstrap.test_exception_edges",
            "bootstrap.test_fold_proofs",
            "bootstrap.test_tuple_pool",
            "bootstrap.test_rc_transfers",
            "bootstrap.test_go_isolation",
            "bootstrap.test_return_coverage",
            "bootstrap.test_ffi_chunks",
            "bootstrap.test_release_contract",
            "bootstrap.test_checker_proofs",
            "bootstrap.test_library_edges",
            "bootstrap.test_native_presence",
            "bootstrap.test_module_cache",
            "tools.test_compile_suite", "tools.test_win_corpus",
        )
        if mode in ("merge", "full"):
            # Place long 1-slot lanes before short ones (LPT) so freed slots from
            # layout/ctest/test_codegen start them early instead of leaving a tail
            # competing with O0/O2 after selfbuild drains pending.
            yield Lane("test_build", 1, (py, "bootstrap/test_build.py"))
            yield Lane("test_audit_models", 1, (py, "-B", "-m", "unittest", *models))
            yield Lane("semantic_diff", 1, (py, "bootstrap/semantic_diff.py", "--build-dir", directory,
                                           "--seeds", "2", "--seconds", "120"))
            yield Lane("test_bisect_passes", 1, (py, "bootstrap/test_bisect_passes.py"))
            yield Lane("test_pgo_native", 1, (py, "bootstrap/test_pgo_native.py", compiler))
            yield Lane("test_escape_native", 1, (py, "bootstrap/test_escape_native.py", compiler))
            yield Lane("test_float_window_native", 1, (py, "bootstrap/test_float_window_native.py", compiler))
            yield Lane("test_local_escape_native", 1, (py, "bootstrap/test_local_escape_native.py", compiler))
            yield Lane("test_escape", 1, (py, "bootstrap/test_escape.py"))
            yield Lane("test_train_refs", 1, (py, "tests/test_train_refs.py"))
            yield Lane("test_ra_reuse_native", 1, (py, "bootstrap/test_ra_reuse_native.py", compiler))
            yield Lane("test_gvn_fields_native", 1, (py, "bootstrap/test_gvn_fields_native.py", compiler))
            yield Lane("test_local_escape", 1, (py, "bootstrap/test_local_escape.py"))
            yield Lane("test_ra_reuse", 1, (py, "bootstrap/test_ra_reuse.py"))
            yield Lane("test_profile_short", 1, (py, "bootstrap/test_profile_short.py"))
            yield Lane("test_memoryssa", 1, (py, "bootstrap/test_memoryssa.py"))
            yield Lane("test_sccp", 1, (py, "bootstrap/test_sccp.py"))
            yield Lane("test_gvn_dse", 1, (py, "bootstrap/test_gvn_dse.py"))
            yield Lane("test_call_effects", 1, (py, "bootstrap/test_call_effects.py"))
            yield Lane("test_dse_paths", 1, (py, "bootstrap/test_dse_paths.py"))
            yield Lane("test_dse_paths_native", 1, (py, "bootstrap/test_dse_paths_native.py", compiler))
            yield Lane("test_machine_schedule", 1, (py, "bootstrap/test_machine_schedule.py"))
            yield Lane("test_machine_schedule_native", 1, (py, "bootstrap/test_machine_schedule_native.py", compiler))
            yield Lane("test_pgo", 1, (py, "bootstrap/test_pgo.py"))
            yield Lane("test_simd_loop", 1, (py, "bootstrap/test_simd_loop.py"))
            yield Lane("test_simd_loop_native", 1, (py, "bootstrap/test_simd_loop_native.py", compiler))
            yield Lane("test_lto", 1, (py, "bootstrap/test_lto.py"))
            yield Lane("test_lto_native", 1, (py, "bootstrap/test_lto_native.py", compiler))
            yield Lane("test_int_select", 1, (py, "bootstrap/test_int_select.py"))
            yield Lane("test_int_select_native", 1, (py, "bootstrap/test_int_select_native.py", compiler))
            yield Lane("test_float_window", 1, (py, "bootstrap/test_float_window.py"))
            yield Lane("test_semantic_diff", 1, (py, "bootstrap/test_semantic_diff.py"))
            yield Lane("test_resident_build", 1, (py, "tools/test_resident_build.py"))
            for test in ("tests/test_train_splice.py",
                         "bootstrap/test_arch_contracts.py",
                         "bootstrap/test_bce_safety.py", "bootstrap/test_machine_contract.py",
                         "bootstrap/test_module_init.py", "bootstrap/test_semantic_facts.py",
                         "tools/test_selfhost_standalone.py", "bootstrap/test_gate.py"):
                yield Lane(Path(test).stem, 1, (py, test))
        else:
            for test in ("tests/test_train_splice.py", "tests/test_train_refs.py", "bootstrap/test_build.py",
                         "bootstrap/test_arch_contracts.py", "bootstrap/test_bisect_passes.py",
                         "bootstrap/test_bce_safety.py", "bootstrap/test_machine_contract.py",
                         "bootstrap/test_module_init.py", "bootstrap/test_semantic_facts.py",
                         "tools/test_selfhost_standalone.py", "bootstrap/test_gate.py"):
                yield Lane(Path(test).stem, 1, (py, test))
            yield Lane("test_audit_models", 1, (py, "-B", "-m", "unittest", *models))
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
    pending = [lane for lane in lanes if lane.jobs]
    elastic = [lane for lane in lanes if not lane.jobs]
    active = {}
    with ThreadPoolExecutor(max_workers=len(lanes)) as pool:
        while pending or elastic or active:
            for task in pending.copy():
                if task.jobs <= budget:
                    budget -= task.jobs
                    active[pool.submit(invoke, task)] = task
                    pending.remove(task)
            # Resize only the last blocker. Never displace fixed work or take
            # back slots already lent to O0/O2. The pool stays this size.
            if len(pending) == 1 and 0 < pending[0].min_jobs <= budget:
                task = pending.pop()
                cmd = list(task.command)
                cmd[cmd.index("--jobs") + 1] = str(budget)
                task = replace(task, jobs=budget, command=tuple(cmd))
                active[pool.submit(invoke, task)] = task
                budget = 0
            if not pending:
                for task in elastic:
                    active[pool.submit(invoke, task)] = task
                elastic.clear()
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
        # A final wait can collect every outstanding task at once.
        if budget:
            slots.release(budget)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected_cases(task, mode):
    """Derive the required corpus list from the lane request, not its report."""
    command = [str(part) for part in task.command]
    names = []
    subset = None
    index = 0
    while index < len(command):
        item = command[index]
        if item in ("--case", "--subset"):
            if index + 1 >= len(command):
                raise ValueError(f"{item} without a value")
            value = command[index + 1]
            if item == "--case":
                if value not in names:
                    names.append(value)
            else:
                if subset is not None:
                    raise ValueError("duplicate subset selection")
                subset = value
            index += 2
            continue
        index += 1
    if names and subset is not None:
        raise ValueError("program names and subsets are mutually exclusive")
    if subset is not None and subset not in ("micro", "smoke"):
        raise ValueError("unknown subset")
    if names and mode != "case":
        raise ValueError("case selection does not match gate mode")
    if subset is not None and subset != mode:
        raise ValueError("requested subset does not match gate mode")
    if mode in ("micro", "smoke") and subset is None:
        raise ValueError("missing subset selection for gate mode")
    if mode == "case" and not names:
        raise ValueError("missing explicit programs for case mode")
    if names:
        selected = standalone.select_cases(names=names)
    elif subset is not None:
        selected = standalone.select_cases(subset=subset)
    else:
        selected = standalone.select_cases(mode in ("light", "full"))
    return [path.name for path in selected]


def check_unit_chain(report, candidate, generations):
    import parallel
    stages = report.get("stages")
    if not isinstance(stages, list) or len(stages) != generations:
        raise ValueError("wrong generation count")
    parent = candidate
    evidence = []
    for stage in stages:
        if not isinstance(stage, dict) or stage.get("parent_sha256") != parent:
            raise ValueError("broken generation chain")
        records = stage.get("units")
        if (not isinstance(records, list) or len(records) != parallel.units.UNIT_COUNT
                or any(not isinstance(r, dict) or type(r.get("unit")) is not int for r in records)):
            raise ValueError("incomplete unit set")
        hashes = [stage.get("sha256")]
        for record in records:
            hashes.extend(record.get(key) for key in ("layout", "raw_sha256", "adapted_sha256", "sha256"))
        if any(not isinstance(h, str) or not re.fullmatch("[0-9a-f]{64}", h) for h in hashes):
            raise ValueError("missing or malformed generation digest")
        parallel.validate_objects(records)
        evidence.append(hashes)
        parent = stage["sha256"]
    if generations == 3 and evidence[1] != evidence[2]:
        raise ValueError("stage2 and stage3 evidence differs")


def check_report(task, report, candidate, runtime, mode, *, expected_files=None):
    if not isinstance(report, dict):
        raise ValueError("report must be an object")
    if task.name == "selfbuild":
        check_unit_chain(report, candidate, 1)
        if (report["kind"] != "single-selfbuild" or report["stage0_sha256"] != candidate
                or report["rt_o_sha256"] != runtime or report["cache"] != {"enabled": 0, "hit": 0}
                or report["smoke_matches_cpython"] is not True
                or report["verdict"] != {"result": "selfbuilt"} or "fixedpoint" in report):
            raise ValueError("incomplete single-generation evidence")
    elif task.name in ("units", "l5"):
        if task.name == "units":
            if report.get("kind") != "partitioned-fixedpoint":
                raise ValueError("missing partitioned proof")
            check_unit_chain(report, candidate, 3)
        counts = report["equiv"]
        if not isinstance(counts, dict) or any(type(value) is not int or value < 0 for value in (
                counts["total"], counts["compared"], counts["diff"], counts["skip"], counts.get("rejected", 0))):
            raise ValueError("invalid fixed-point comparison counts")
        if (report["stage0_sha256"] != candidate or report["rt_o_sha256"] != runtime or
                report["verdict"]["result"] != "verified" or report["fixedpoint"]["p1_p2_equal"] is not True
                or report["fixedpoint"]["binaries_equal"] is not True or report["standalone"]["verified"] != 1
                or counts["diff"] or counts["skip"]
                or counts["compared"] + counts.get("rejected", 0) != counts["total"]
                or counts["total"] < (48 if mode == "full" else 16)):
            raise ValueError("incomplete fixed-point evidence")
        from verify_units import examples
        rows = report["tables"]["equiv"]
        expected = [p.stem for p in examples(mode == "full")]
        required = {p.stem for p in examples(False)}
        if ([r["name"] for r in rows] != expected or len(rows) != counts["total"]
                or sum(r["result"] == "equal" for r in rows) != counts["compared"]
                or any(r["result"] != "equal" and (r["name"] in required or
                       r["result"] != "verified_rejection") for r in rows)):
            raise ValueError("incomplete program or rejection comparison")
        if task.name == "units":
            if counts.get("asm_diff", 0) != 0:
                raise ValueError("inconsistent partitioned assembly comparison")
            for row in rows:
                if row["result"] == "equal":
                    if any(row.get(k) is not True for k in ("asm_equal", "out_equal", "rc_equal")):
                        raise ValueError("missing partitioned program comparison")
                elif not isinstance(row.get("detail"), str) or "pa_compiler: unsupported:" not in row["detail"]:
                    raise ValueError("missing verified rejection evidence")
        if (task.name == "units" or mode == "full" or os.getenv("CHECKALL_FIXEDPOINT_FRESH") == "1") and (
                report["cache"]["enabled"] != 0 or report["cache"]["hit"] != 0):
            raise ValueError("cold proof used a cache")
    else:
        failures = report.get("failures")
        if (report.get("seed_sha256") != candidate or report.get("rt_sha256") != runtime
                or type(failures) is not int or failures != 0):
            raise ValueError("inconsistent candidate or failed cases")
        expected_opt = int(task.name[1])
        report_opt = report.get("opt")
        if type(report_opt) is not int or report_opt != expected_opt:
            raise ValueError("wrong optimization level")
        if "--linker" in task.command and report.get("linker") != "lld":
            raise ValueError("missing LLD selection in corpus report")
        cases = report.get("cases")
        if not isinstance(cases, list):
            raise ValueError("corpus report cases must be a list")
        names = []
        for row in cases:
            if not isinstance(row, dict):
                raise ValueError("corpus report row must be an object")
            name = row.get("file")
            if not isinstance(name, str):
                raise ValueError("corpus report row is missing a file name")
            names.append(name)
        if len(set(names)) != len(names):
            raise ValueError("duplicate corpus case")
        if expected_files is None:
            expected_files = expected_cases(task, mode)
        if not names or names != expected_files:
            raise ValueError("incomplete corpus")
        for row in cases:
            name = row["file"]
            row_opt = row.get("opt")
            if type(row_opt) is not int or row_opt != expected_opt:
                raise ValueError(f"wrong optimization level for {name}")
            lanes = ["native", "standalone"]
            if expected_opt == 2 and name == "loop_jump_threading.py":
                lanes.append("pipe")
            for lane in lanes:
                channel = row.get(lane)
                if not isinstance(channel, dict):
                    raise ValueError(f"missing {lane} result for {name}")
                if (channel.get("state") != "ok" or type(channel.get("rc")) is not int
                        or channel.get("rc") != 0):
                    raise ValueError(f"failed case {name} ({lane})")
        if "--resident" in task.command:
            resident = report.get("resident")
            if not isinstance(resident, dict):
                raise ValueError("missing resident compiler evidence")
            by_bundle = {}
            standalone_plain = 0
            for row in cases:
                if "bundle" in row:
                    by_bundle.setdefault(row["bundle"], []).append(row)
                elif not row.get("flags"):
                    standalone_plain += 1
            bundled_plain = sum(1 for members in by_bundle.values()
                                if not any(r.get("flags") for r in members))
            wanted = 2 * (bundled_plain + standalone_plain)
            got = resident.get("requests", 0)
            starts = resident.get("starts", 0)
            fallbacks = resident.get("fallbacks", 0)
            if (any(type(n) is not int or n < 0 for n in (got, starts, fallbacks))
                    or (wanted and not starts) or got < wanted or (not fallbacks and got != wanted)):
                raise ValueError("missing or inconsistent resident compiler evidence")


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
    fingerprint = snapshot_fingerprint(args, directory)
    env = dict(os.environ, PYADAMAS_NO_FALLBACK="1", PYTHONUNBUFFERED="1")
    for key in ("PYADAMAS_SELFHOST_BIN", "PYADAMAS_STAGE0_BIN", "PYADAMAS_FORCE_STAGE0"):
        env.pop(key, None)
    timings = dict(mode=args.mode, jobs=args.jobs, binary_sha256=candidate, rt_sha256=runtime, lanes={},
                   fingerprint=fingerprint, snapshot_clean=fingerprint["clean"])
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
    # Freeze both expectations before any worker can observe a changing corpus.
    expected = {lane.name: expected_cases(lane, args.mode) for lane in lanes if not lane.jobs}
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
                    check_report(task, json.loads(path.read_bytes()), candidate, runtime, args.mode,
                                 expected_files=expected.get(task.name))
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
    report_path = write_report(directory, name, timings)
    print(f"Native gate: {timings['seconds']:.2f}s; failed={failed}; {report_path}")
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
        bm = json.loads(build_manifest.read_text(encoding="utf-8"))
        want = bm["binary_sha256"]
        if want != candidate:
            raise ValueError("compiler hash does not match build manifest")
        want_rt = bm.get("rt_sha256")
        if want_rt and want_rt != runtime:
            raise ValueError("runtime archive hash does not match build manifest")
    fingerprint = snapshot_fingerprint(args, directory)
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
        fingerprint=fingerprint, snapshot_clean=fingerprint["clean"],
        fixedpoint_passed=bool(fp_evidence and fp_evidence.get("passed")) and rows.get("fixedpoint", {}).get("rc") == 0,
        not_equivalent_to_linux_merge=[
            "oracle（Linux SysV .s 种子对照与 --mode=native）",
            "Linux ELF selfbuild/l5/units 固定点链（本档以 Win64 原生三代固定点替代）",
            "SysV 后端标签/寄存器分配专属单测与 POSIX-only/外部库语料（语料 skipped 项见 win-corpus-*.json）",
        ],
    )
    report_path = write_report(directory, "gate-win64.json", timings)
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
