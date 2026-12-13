#!/usr/bin/env python3
"""R75: validate the actual no-stage0 distribution AND the native seed.

Default: fixed P0 set; stdout/rc must match checked-in expectations. No C++.
--all: also compare tests/run with a separate stage0 oracle. Report unsupported
cases separately; --require-all also fails on every coverage gap.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import tempfile

import selfhost_fallback_matrix as matrix

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "tools/pyadamas_selfhost.sh"
CORPUS = ROOT / "tests/run"
QUEENS = ROOT / "bench/compare/nqueens.py"
REBIND = ROOT / "tests/selfhost/standalone_cases/object_rebind.py"
DISPATCH = ROOT / "tests/selfhost/standalone_cases/module_tag_dispatch.py"
BUFFERS = ROOT / "tests/selfhost/standalone_cases/cimport_buffers.py"
FACTORY = ROOT / "tests/selfhost/standalone_cases/class_factory.py"
EXTRA = (QUEENS, REBIND, DISPATCH, BUFFERS, FACTORY)
REQUIRED = (
    "190_nonneg_divmod.py",
    "191_rem_strength.py",
    "nonneg_divmod_small.py",
    "231_float_dict.py",
    "236_fp_spill_call.py",
    "563_float_slot_zero_init.py",
    "295_intloop_thread.py",
    "331_type_tags_rc.py",
    "40_mro_super.py",
    "bytes_isascii_rindex.py",
    "bytes_methods_edge.py",
    "float_hex_isinteger_tobytes.py",
    "float_methods_hex_isinteger.py",
    "inline_dict_smoke.py",
    # R76: all of these must compile and link their modules with no stage0.
    "54_stdlib.py",
    "140_stdlib_batch.py",
    "202_return_type_holes.py",
    "324_struct.py",
    "330_type_tags_pprint.py",
    "372_pprint.py",
    "394_configparser_edges.py",
    "473_string_template_opt.py",
    "547_difflib_accept.py",
    # R77: direct and transitive C bindings, binary pools, and file methods.
    "99_cblas.py",
    "100_linalg.py",
    "255_gzip_roundtrip.py",
    "256_gzip_file.py",
    "272_shutil_copy.py",
    "273_shutil_tree.py",
    "274_tempfile.py",
    "275_enablers.py",
    "file_position_unicode.py",
    # R78: inherited factories, archive calls, dynamic containers, JSON and traceback.
    "232_json_hard.py",
    "233_json_perf.py",
    "240_str_leaf_gc.py",
    "264_p3_dict_field_tag.py",
    "270_zipfile_basic.py",
    "271_zipfile_errors.py",
    "325_queue.py",
    "517_json_dynamic.py",
    "528_sys_pysig.py",
    "550_queue_accept.py",
    "553_traceback_accept.py",
    "any_annotation_ok.py",
    "dict_count_fuse.py",
    "json_dump_load.py",
    "json_dumps_mixed.py",
    "print_file_repr.py",
    "unknown_subscript.py",
)


def guard_inputs():
    yield from (Path(__file__), Path(matrix.__file__), WRAPPER, *EXTRA)
    yield from (CORPUS / name for name in REQUIRED)
    yield from sorted(CORPUS.glob("*.cpya"))
    for pattern in ("*.py", "*.cpya", "*_glue.c"):
        yield from sorted((ROOT / "stdlib").rglob(pattern))


def fingerprint():
    """Invalidate the fixed-point verdict when a guard input changes."""
    h = hashlib.sha256()
    for f in guard_inputs():
        h.update(str(f.resolve().relative_to(ROOT)).encode() + b"\0")
        h.update(hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def install(directory, seed, runtime):
    # The driver can find a stage0 even in a detached worktree via git-common-dir.
    # Never test the repo wrapper in-place (NO_FALLBACK alone still runs stage0 asm).
    bindir = directory / "bin"
    bindir.mkdir()
    shutil.copy2(WRAPPER, bindir / "pyadamas")
    shutil.copy2(seed, bindir / "pyadamas-selfhost")
    shutil.copy2(runtime, bindir / "rt.o")
    shutil.copytree(ROOT / "stdlib", directory / "stdlib", ignore=shutil.ignore_patterns("__pycache__"))
    env = {k: v for k, v in matrix.base_env().items() if not k.startswith(("GIT_", "CANON_"))}
    env.update(GIT_CEILING_DIRECTORIES=str(directory.parent), PYADAMAS_NO_FALLBACK="1")
    if not subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=directory, env=env,
                          capture_output=True).returncode:
        raise RuntimeError("isolated package can still resolve a Git checkout")
    return env


def first_diff(expected, actual):
    a, b = expected.splitlines(keepends=True), actual.splitlines(keepends=True)
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    def line(lines):
        return repr(lines[i][:120]) if i < len(lines) else "<EOF>"
    return f"line {i+1}: expected {line(a)}, got {line(b)}"


def run_lane(lane, src, opt, package, directory, env, stage0=None):
    work = directory / lane
    work.mkdir()
    exe, asm = work / "program", work / "program.s"
    env = dict(env, TMPDIR=str(work))
    bindir = package / "bin"
    if lane == "pipe":
        seed_args = [bindir / "pyadamas-selfhost", src, asm, "--mode=canonical", "--opt=pipe"]
        commands = [("reject", seed_args), ("asm", ["as", "--64", "-o", work / "p.o", asm]),
                    ("link", ["cc", "-o", exe, work / "p.o", bindir / "rt.o", "-lm", "-lpthread", "-ldl"])]
    else:
        driver = stage0 if lane == "reference" else bindir / (
            "pyadamas-selfhost" if lane == "native" else "pyadamas")
        commands = [("reject", [driver, "build", f"-O{opt}", "-o", exe, src])]
    for phase, cmd in commands:
        rc, _, err, _, timeout = matrix.run_cmd(cmd, 120, ROOT if lane == "reference" else package, env)
        if timeout or rc < 0 or rc >= 124:
            return "compiler_error", rc, err[:300]
        if rc:
            if lane in ("standalone", "native"):
                if "拒绝/不支持 rc=" in err and not any(
                        f"拒绝/不支持 rc={n}（" in err for n in (1, 2)):
                    phase = "compiler_error"
                elif rc == 3:
                    phase = "module_reject"
                elif "assembler failed" in err:
                    phase = "asm"
                elif "link failed" in err:
                    phase = "link"
                elif rc != 2 or "uncaught " in err:
                    phase = "compiler_error"
            return phase, rc, err[:300]
    if not exe.is_file():
        return "compiler_error", 1, "missing executable"
    # The dylib tests compile tests/dylib/probe.c relative to their working directory.
    (work / "tests").symlink_to(ROOT / "tests", target_is_directory=True)
    (work / "README.md").symlink_to(ROOT / "README.md")
    rc, out, err, _, truncated, timed = matrix.run_prog(str(exe), str(work), env, 20)
    if timed or truncated or rc:
        return "runtime_error", rc, err[:300]
    return "ok", rc, out


def check_case(src, opt, package, env, stage0):
    extra, flags = matrix.case_env(str(src))
    result = {"file": src.name, "opt": opt, "flags": flags}
    mandatory = src.name in REQUIRED or src in EXTRA
    with tempfile.TemporaryDirectory(dir=package) as td:
        work = Path(td)
        if mandatory:
            want = "14200\n" if src == QUEENS else matrix.expected_stdout(str(src))
            if want is None:
                raise ValueError(f"{src}: missing expectation")
            expected = want.encode()
        else:
            state, rc, expected = run_lane("reference", src, opt, package, work,
                                            {**matrix.base_env(), **extra}, stage0)
            if state != "ok":
                result["reference"] = {"state": state, "rc": rc, "detail": expected}
                expected = None
        lanes = ["native", "standalone"]
        if opt == 2 and src.name == "295_intloop_thread.py":
            lanes.append("pipe")  # optimized IR with the default emitter
        for lane in lanes:
            state, rc, data = run_lane(lane, src, opt, package, work, {**env, **extra})
            if state == "ok":
                if expected is None:
                    state, data = "uncompared", "reference unavailable"
                elif data != expected:
                    state, data = "mismatch", first_diff(expected, data)
                else:
                    data = ""
            result[lane] = dict(state=state, rc=rc, detail=data)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=Path)
    ap.add_argument("--rt-o", type=Path)
    ap.add_argument("--stage0", type=Path, help="reference for additional cases in --all only")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--opt", type=int, choices=(0, 2), default=2)
    ap.add_argument("--all", action="store_true", help="include full tests/run coverage census")
    ap.add_argument("--require-all", action="store_true", help="fail on unsupported tests/run cases too")
    ap.add_argument("--fingerprint", action="store_true")
    args = ap.parse_args()
    if args.fingerprint:
        print(fingerprint())
        return 0
    if not args.seed or not args.rt_o or args.jobs < 1:
        ap.error("need --seed, --rt-o and positive --jobs")
    full = args.all or args.require_all
    if full and not args.stage0:
        ap.error("full coverage needs --stage0 as separate reference")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    cases = [CORPUS / name for name in REQUIRED] + list(EXTRA)
    if full:
        cases += sorted(f for f in CORPUS.glob("*.py") if f.name not in REQUIRED)
    ref = args.stage0.resolve() if full else None
    rows, failures = [], 0
    with tempfile.TemporaryDirectory(prefix="pa-independent-") as td:
        pkg = Path(td).resolve()
        env = install(pkg, args.seed, args.rt_o)
        def check(src):
            return check_case(src, args.opt, pkg, env, ref)
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            for src, row in zip(cases, pool.map(check, cases)):
                rows.append(row)
                for lane in ("standalone", "native", "pipe", "reference"):
                    if lane not in row or row[lane]["state"] == "ok":
                        continue
                    entry = row[lane]
                    if (not args.require_all and src.name not in REQUIRED and src not in EXTRA
                            and lane != "reference" and entry["state"] in ("reject", "module_reject")):
                        continue
                    failures += 1
                    print(f"FAIL {src.name} {lane} {entry['state']} rc={entry['rc']} {entry['detail']}", flush=True)
    report = dict(opt=args.opt, cases=rows, failures=failures, fingerprint=fingerprint(),
                  seed_sha256=hashlib.sha256(args.seed.read_bytes()).hexdigest(),
                  rt_sha256=hashlib.sha256(args.rt_o.read_bytes()).hexdigest())
    by_name = {row["file"]: row for row in rows}
    for lane in ("native", "standalone"):
        counts = Counter(row[lane]["state"] for src, row in zip(cases, rows) if src.parent == CORPUS)
        report[lane] = counts
        extra = ", ".join(f"{src.stem}={by_name[src.name][lane]['state']}" for src in EXTRA)
        print(f"{lane} -O{args.opt} tests/run={sum(counts.values())} {dict(counts)}; {extra}")
    if args.opt == 2:
        print("pipe 295_intloop_thread=" + by_name["295_intloop_thread.py"]["pipe"]["state"])
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return int(failures > 0)


if __name__ == "__main__":
    sys.exit(main())
