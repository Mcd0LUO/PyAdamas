#!/usr/bin/env python3
"""R75: validate the actual no-stage0 distribution AND the native seed.

Default: fixed P0 set; combined output/rc must match checked-in expectations. No C++.
--all: use checked-in expectations, or an explicit external oracle for additional cases. Report unsupported
cases separately; --require-all also fails on every coverage gap.
"""
import argparse
from contextlib import contextmanager
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
import time
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading

if os.name != "nt":
    import fcntl
    import resource

import link_plan
import resident_build
import selfhost_fallback_matrix as matrix

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "tools/pyadamas_selfhost.sh"
CORPUS = ROOT / "tests/run"
QUEENS = ROOT / "bench/compare/nqueens.py"
REBIND = ROOT / "tests/compiler/standalone_cases/object_rebind.py"
DISPATCH = ROOT / "tests/compiler/standalone_cases/module_tag_dispatch.py"
BUFFERS = ROOT / "tests/compiler/standalone_cases/cimport_buffers.py"
FACTORY = ROOT / "tests/compiler/standalone_cases/class_factory.py"
THREAD = ROOT / "tests/compiler/standalone_cases/thread_capture.py"
REFLECT = ROOT / "tests/compiler/standalone_cases/field_reflection.py"
ADAPTER = ROOT / "tests/compiler/standalone_cases/dynamic_adapter.py"
ASYNC_ITERATION = ROOT / "tests/compiler/standalone_cases/async_iteration.py"
BOUND_RECEIVER = ROOT / "tests/compiler/standalone_cases/bound_receiver.py"
EXTRA = (QUEENS, REBIND, DISPATCH, BUFFERS, FACTORY, THREAD, REFLECT, ADAPTER,
         ASYNC_ITERATION, BOUND_RECEIVER)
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
    # all of these must compile and link their modules with no seed compiler.
    "54_stdlib.py",
    "140_stdlib_batch.py",
    "202_return_type_holes.py",
    "324_struct.py",
    "330_type_tags_pprint.py",
    "372_pprint.py",
    "394_configparser_edges.py",
    "473_string_template_opt.py",
    "547_difflib_accept.py",
    # direct and transitive C bindings, binary pools, and file methods.
    "99_cblas.py",
    "100_linalg.py",
    "255_gzip_roundtrip.py",
    "256_gzip_file.py",
    "272_shutil_copy.py",
    "273_shutil_tree.py",
    "274_tempfile.py",
    "275_enablers.py",
    "file_position_unicode.py",
    # inherited factories, archive calls, dynamic containers, JSON and traceback.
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
    # go bindings, closures, suspended generators, pattern captures and operators.
    "38_match.py",
    "169_stdlib_fractions.py",
    "205_dict_scalar_destroy.py",
    "220_vthread.py",
    "228_vthread_drain.py",
    "278_gc_incr_cycle_churn.py",
    "282_gc_incr_vt_suspend.py",
    "297_ra_opt.py",
    "310_borrow_vthread.py",
    "322_calendar.py",
    "365_fixed_int_u64_literal.py",
    "402_fraction_big.py",
    "493_slice_semantics.py",
    "552_calendar_accept.py",
    "desugar_scope.py",
    "fractions_unary.py",
    "go_bind_args.py",
    "match_capture.py",
    "match_star.py",
    "mn_container_workers.py",
    "mn_isolate_chan.py",
    "net_poll_stress.py",
    "vt_isolate_runtime_guard.py",
    "vect_slp_components.py",
    # suspended cleanup, tasks, dynamic lookup/dispatch, boxing and numeric edges.
    "26_async_lang.py",
    "31_asyncgen_proto.py",
    "32_exception_value.py",
    "124_asyncgen_await.py",
    "130_throw_class.py",
    "195_global_release_order.py",
    "197_rc_reentrant_forward.py",
    "245_regressions.py",
    "247_unknown_float_tag.py",
    "433_iter_mutation.py",
    "23_generator.py",
    "24_async.py",
    "25_task.py",
    "30_future_cb.py",
    "94_suspend_positions.py",
    "119_gen_except_suspend.py",
    "128_send_type.py",
    "154_nested_await.py",
    "156_dynamic_attr.py",
    "248_p3_shadow_tag.py",
    "266_p3_gen_tag.py",
    "302_inline_gen_frames.py",
    "307_borrow_gen.py",
    "334_fixed_int_io_unknown.py",
    "400_big_dynamic_ops.py",
    "435_async_with_exception.py",
    "451_coroutine_cancel_gc_release.py",
    "502_async_semantics.py",
    "503_async_cancel.py",
    "520_alloc_churn.py",
    "async_with_annotated.py",
    "dunder_arg_coerce.py",
    "dyn_float_method.py",
    "dyn_method_call.py",
    "dyn_method_any_container.py",
    "dynattr_dict_priority.py",
    "dynattr_field_types.py",
    "dynattr_getattr_builtin.py",
    "dynattr_local.py",
    "dynattr_unknown_receiver.py",
    "exc_finally_suspend.py",
    "list_float_any_boundary.py",
    "union_dyn_missing.py",
    "union_dyn_offset.py",
    # mixed comprehensions, user-defined asynchronous iterators and lazy expressions.
    "29_async_comp.py",
    "131_async_aiter.py",
    "133_asyncgen_expr.py",
    # bound values, variadic methods, module signatures and inherited field release.
    "105_stdlib_logging_stats.py",
    "361_tarfile_memory.py",
    "362_tarfile_disk.py",
    "363_tarfile_gz_errors.py",
    "364_tarfile_extheaders.py",
    "535_decimal_accept.py",
    "545_logging_accept.py",
    "class_field_annassign.py",
    "dyn_attr.py",
    "dynattr_arity.py",
    "dynattr_method_call.py",
    "dynattr_method_value.py",
    "dynattr_unknown_call.py",
    "weakref_basic.py",
    "weakref_del_unknown.py",
    "weakref_resurrection_count.py",
    "weakref_weakset.py",
    "weakref_weakvaluedict.py",
    # Bridges, classes/fields, defaults, cross-scope captures, numeric containers, local classes, regex, and callables.
    "135_hetero_tuple.py",
    "155_exc_value.py",
    "27_runtime.py",
    "332_fixed_int.py",
    "351_dataclass.py",
    "419_block_annotation_scope.py",
    "497_class_semantics.py",
    "522_native_os_time.py",
    "523_native_sigs.py",
    "524_native_sigs_pysyntax.py",
    "533_pysig_native_class.py",
    "56_re.py",
    "62_re_subfn.py",
    "83_collections.py",
    "class_body_annassign.py",
    "classmethod_cls.py",
    "devirt_vcall.py",
    "inline_list_smoke.py",
    "native_sigs_members.py",
    "os_stat_struct.py",
    "sys_float_info.py",
    "time_parse_fields.py",
    "time_struct_time.py",
    "234_re_opt.py",
    "165_stdlib_abc.py",
    "21_decorator.py",
    "344_vect.py",
    "367_fixed_int_u64_sort.py",
    "39_match_advanced.py",
    "430_exc_local_slot_cleanup.py",
    "505_comprehensions_scope.py",
    "529_pysig_merge.py",
    "532_pysig_ret_specialized.py",
    "60_param_types.py",
    "80_random_extra.py",
    "93_gen_exc_rc.py",
    "96_unknown_rc.py",
    "buffer_basic.py",
    "buffer_class_field.py",
    "complex_accessors.py",
    "dataclass_asdict.py",
    "dataclass_field_factory.py",
    "dataclass_v3_frozen_const.py",
    "func_type_field.py",
    "lambda_params.py",
    "selfhost_affix_decode_text.py",
    # Numerics, containers, callables, generator fields, and in-place shuffle.
    "74_range_object.py",
    "198_rc_guarded_receiver.py",
    "199_guarded_vcall_accumulate.py",
    "206_list_store_kind.py",
    "428_join_complex.py",
    "42_match_corners.py",
    "434_complex_annotation.py",
    "439_big_builtins.py",
    "444_container_elem_widen.py",
    "499_dunder_dispatch.py",
    "63_bytes.py",
    "callable_lambda_infer.py",
    "func_type_arrow.py",
    # The self-built guard also exercises closure lifetimes and wrapper ABIs.
    "closure_binding.py",
    "closure_default_instances.py",
    "dynamic_function_defaults.py",
    "suspended_default_instances.py",
    "175_functools_ext.py",
    "callback_mixed_regs.py",
    "call_default_identity.py",
    "bound_method.py",
    "match_literal_edges.py",
)


# Fast feedback is explicit and cannot be combined with the coverage census.
MICRO = ("190_nonneg_divmod.py", "231_float_dict.py", "40_mro_super.py",
         "63_bytes.py", "callable_lambda_infer.py", "122_gen_throw.py")
SMOKE = MICRO + ("295_intloop_thread.py", "331_type_tags_rc.py", "42_match_corners.py",
                 "499_dunder_dispatch.py", "func_type_arrow.py", "54_stdlib.py",
                 "257_dynattr_cross.py", "match_literal_edges.py")


def select_cases(full=False, subset=None, names=()):
    if sum(map(bool, (full, subset, names))) > 1:
        raise ValueError("full coverage and subsets are mutually exclusive")
    if names:
        available = {p.name: p for p in [*CORPUS.glob("*.py"), *EXTRA]}
        missing = set(names) - available.keys()
        if missing:
            raise ValueError(f"unknown test programs: {sorted(missing)}")
        return [available[name] for name in dict.fromkeys(names)]
    if subset:
        chosen = MICRO if subset == "micro" else SMOKE
        return [CORPUS / name for name in chosen] + ([] if subset == "micro" else list(EXTRA))
    cases = [CORPUS / name for name in REQUIRED] + list(EXTRA)
    if full:
        cases += sorted(f for f in CORPUS.glob("*.py") if f.name not in REQUIRED)
        if len(cases) - len(EXTRA) < 791:
            raise ValueError("incomplete tests/run corpus (requires at least 791 programs)")
    return cases


def cost(src):
    # Imports expand the compilation graph. Start these and large inputs early.
    data = src.read_bytes()
    return len(data) + 4096 * data.count(b"import ")


_BUNDLE_EXCLUDE = tuple(re.compile(p) for p in (
    r"sys\.argv", r"(?<!\.)__name__", r"__file__", r"__package__", r"__main__",
    r"\bglobals\s*\(", r"\blocals\s*\(", r"\bvars\s*\(", r"\bdir\s*\(",
    r"\btraceback\b", r"\binspect\b", r"\bpickle\b", r"sys\.modules",
    r"\bcimport\b", r"sys\.exit", r"__getframe|_current_frames",
    r"\bimportlib\b", r"\bbuiltins\b", r"__dict__", r"__class__",
))
_TOP_BYTES_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\s*:\s*[^=]+)?\s*=\s*b(['\"])(.*?)\2")
_NONASCII_BYTE_ESC = re.compile(r"\\x[89a-fA-F][0-9a-fA-F]")


def bundle_eligible(src):
    if src in EXTRA or src.name == "295_intloop_thread.py":
        return False
    try:
        text = src.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if any(rx.search(text) for rx in _BUNDLE_EXCLUDE):
        return False
    for line in text.splitlines():
        if not line or line[0].isspace():
            continue
        m = _TOP_BYTES_ASSIGN.match(line)
        if m:
            inner = m.group(3)
            if any(ord(c) >= 128 for c in inner) or _NONASCII_BYTE_ESC.search(inner):
                return False
    want = matrix.expected_stdout(str(src))
    if want is None or "__main__" in want:
        return False
    return True


def plan_bundles(cases, opt, jobs, bundle_size):
    standalone = []
    grouped = {}
    for src in cases:
        if not bundle_eligible(src):
            standalone.append(src)
            continue
        extra, flags = matrix.case_env(str(src))
        grouped.setdefault(tuple(sorted(extra.items())), []).append((src, extra, flags))
    bundles = []
    bid = 0
    for _key, items in sorted(grouped.items()):
        if len(items) < 2:
            standalone.extend(src for src, _, _ in items)
            continue
        k = max(jobs if len(items) >= jobs else 1,
                (len(items) + bundle_size - 1) // bundle_size)
        k = min(k, len(items))
        buckets = [[] for _ in range(k)]
        loads = [0] * k
        weighted = sorted(((cost(it[0]), i, it) for i, it in enumerate(items)),
                          key=lambda t: (-t[0], t[1]))
        for w, _, item in weighted:
            j = min(range(k), key=lambda t: (loads[t], t))
            buckets[j].append(item)
            loads[j] += w
        for bucket in buckets:
            if not bucket:
                continue
            bucket.sort(key=lambda it: it[0].name)
            bundles.append((bid, bucket))
            bid += 1
    return standalone, bundles


def run_bundle(task, opt, package, env, ref, timing_cpu, pool=None):
    bid, members = task
    bindir = package / "bin"
    started = time.monotonic()
    use_pool = pool is not None and not any(flags for _src, _extra, flags in members)
    with tempfile.TemporaryDirectory(prefix=f"pa-bundle-{bid}-", dir=package) as td:
        bdir = Path(td)
        lines = [
            "import os\n",
            'key = os.getenv("PA_BUNDLE_CASE", "")\n',
            'os.environ.pop("PA_BUNDLE_CASE", "")\n',
        ]
        for i, (src, _extra, _flags) in enumerate(members):
            mod = f"case_{bid}_{i}"
            shutil.copyfile(src, bdir / (mod + ".py"))
            kw = "if" if i == 0 else "elif"
            lines.append(f"{kw} key == {json.dumps(src.name)}:\n    import {mod}\n")
        main_py = bdir / "main.py"
        main_py.write_text("".join(lines), encoding="utf-8")
        lane_exes = {}
        extra0 = {"TZ": "CST-8", **members[0][1]}
        for lane in ("native", "standalone"):
            driver = bindir / ("pyadamas-selfhost" if lane == "native" else "pyadamas")
            exe = bdir / f"bundle-{lane}"
            bwork = bdir / f"build-{lane}"
            bwork.mkdir()
            build_env = {**env, **extra0, "TMPDIR": str(bwork)}
            options = sorted((k, v) for k, v in build_env.items() if k.startswith("PYADAMAS_"))
            key = hashlib.sha256(json.dumps(options).encode()).hexdigest()
            build_env["PYADAMAS_MODCACHE"] = str(package / "modules" / lane / str(opt) / key)
            timeout = max(120, 10 * len(members))
            if use_pool:
                rc, err, timed = pool.build(driver, build_env, opt, main_py, exe, timeout)
            else:
                cmd = [driver, "build", f"-O{opt}", "-o", exe, main_py]
                rc, _, err, _, timed = matrix.run_cmd(cmd, timeout, package, build_env)
            if timed or rc != 0 or not exe.is_file():
                print(f"bundle {bid} {lane} compile failed rc={rc}; fallback {len(members)} cases",
                      flush=True)
                return ("fallback", [src for src, _, _ in members])
            lane_exes[lane] = exe
        rows = {}
        for idx, (src, extra, flags) in enumerate(members):
            row = {"file": src.name, "opt": opt, "flags": flags, "bundle": f"b{bid}"}
            failed = False
            lane_rows = {}
            for lane in ("native", "standalone"):
                work = bdir / f"run-{lane}-{idx}"
                work.mkdir()
                run_env = {**env, **extra, "TZ": "CST-8", "TMPDIR": str(work),
                           "PA_BUNDLE_CASE": src.name}
                if "PYADAMAS_LINKER" in run_env:
                    run_env = dict(run_env)
                    run_env.pop("PYADAMAS_LINKER")
                    run_env.pop("PYADAMAS_LINK_PLAN", None)
                (work / "tests").symlink_to(ROOT / "tests", target_is_directory=True)
                (work / "README.md").symlink_to(ROOT / "README.md")
                with execution_guard(src, timing_cpu):
                    rrc, out, _rerr, _rms, truncated, rtimed = matrix.run_prog(
                        str(lane_exes[lane]), str(work), run_env, 20, merge_stderr=True)
                expected = (matrix.expected_stdout(str(src)) or "").encode()
                if rtimed or truncated or rrc:
                    lane_rows[lane] = {"state": "runtime_error", "rc": rrc,
                                       "detail": out.decode(errors="replace")[:300]}
                    failed = True
                elif out != expected:
                    lane_rows[lane] = {"state": "mismatch", "rc": rrc,
                                       "detail": first_diff(expected, out)}
                    failed = True
                else:
                    lane_rows[lane] = {"state": "ok", "rc": rrc, "detail": ""}
            row.update(lane_rows)
            if failed:
                rows[src] = check_case(src, opt, package, env, ref, timing_cpu, pool)
            else:
                rows[src] = row
        elapsed = time.monotonic() - started
        share = max(0.001, elapsed / max(1, len(members)))
        for row in rows.values():
            if "seconds" not in row:
                row["seconds"] = share
        return rows


def schedule_cases(cases, opt, history, jobs):
    """Prior successful timings affect order only, never membership or verdicts."""
    if history is not None and history.is_file():
        try:
            prior = json.loads(history.read_bytes())
            if prior["opt"] == opt and prior["failures"] == 0:
                rows = prior["cases"]
                weights = {r["file"]: float(r["seconds"]) for r in rows}
                if (len(rows) == len(weights) == len(cases)
                        and set(weights) == {p.name for p in cases}
                        and all(math.isfinite(v) and v > 0 for v in weights.values())):
                    # Front-load one wave only. Past timings also contain host
                    # contention; retain source cost as the robust tail order.
                    head = sorted(cases, key=lambda p: weights[p.name], reverse=True)[:jobs]
                    picked = set(head)
                    tail = sorted((p for p in cases if p not in picked), key=cost, reverse=True)
                    return head + tail, "history-head"
        except (KeyError, TypeError, ValueError, OSError, OverflowError):
            pass
    return sorted(cases, key=cost, reverse=True), "source"


def guard_inputs():
    yield Path(link_plan.__file__)
    yield Path(resident_build.__file__)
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
    # The driver can find a seed compiler even in a detached worktree via git-common-dir.
    # Test a package with no reference executable, not just a wrapper with fallback disabled.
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


def verify_opt3(package, env):
    """Confirm both installed entry points pass -O3 through as pipe3, not -O2."""
    bindir = package / "bin"
    with tempfile.TemporaryDirectory(dir=package) as td:
        work = Path(td)
        src = work / "opt3_probe.py"
        src.write_text("print(1)\n")
        for name in ("pyadamas-selfhost", "pyadamas"):
            driver = bindir / name
            exe = work / ("probe-" + name)
            rc, _, err, _, timeout = matrix.run_cmd(
                [driver, "build", "-O3", "-o", str(exe), str(src)], 120, package, env)
            if timeout or rc != 0 or not exe.is_file():
                raise RuntimeError("O3 passthrough probe failed via " + name +
                                   " rc=" + str(rc) + ": " + err[:200])
            if "opt=pipe3 passes=33 " not in err or "opt=escape " not in err:
                raise RuntimeError("O3 passthrough probe did not report pipe3/escape via " +
                                   name + ": " + err[:200])


def first_diff(expected, actual):
    a, b = expected.splitlines(keepends=True), actual.splitlines(keepends=True)
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    def line(lines):
        return repr(lines[i][:120]) if i < len(lines) else "<EOF>"
    return f"line {i+1}: expected {line(a)}, got {line(b)}"


_EXEC_GUARD_LOCK = threading.Lock()
_SHARED_RESOURCE_NAMES = None


def shared_resource_cases():
    # Cases that touch fixed /tmp names or loopback test servers must not
    # overlap the same source in the O0 and O2 lanes. Discover from source so
    # new cases inherit the guard instead of silently racing.
    global _SHARED_RESOURCE_NAMES
    if _SHARED_RESOURCE_NAMES is None:
        names = {"180_codepoint_perf.py", "276_urllib_basic.py",
                 "277_urllib_errors.py", "530_os_pysig.py"}
        for path in list(CORPUS.glob("*.py")) + list(EXTRA):
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if b"/tmp/" in data or b"127.0.0.1" in data or b"localhost" in data:
                names.add(path.name)
        _SHARED_RESOURCE_NAMES = names
    return _SHARED_RESOURCE_NAMES


@contextmanager
def execution_guard(src, timing_cpu=None):
    # Corpus programs may use fixed /tmp names or fixed ports; O0 and O2
    # lanes must never overlap two runs of the same source. Hold a per-source
    # advisory lock only for cases that actually use shared resources.
    timed = src.name == "180_codepoint_perf.py"
    if os.name == "nt":
        # Windows serializes cases that share fixed ports/dirs; timing_cpu applies only to Linux pinned runs.
        if not timed and src.name not in ("276_urllib_basic.py", "530_os_pysig.py"):
            yield
            return
        with _EXEC_GUARD_LOCK:
            yield
        return
    if src.name not in shared_resource_cases():
        yield
        return
    with src.open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # The lock is held only during program execution; compilation of the
        # same case in the two lanes may still proceed in parallel.
        if not timed or timing_cpu is None:
            yield
            return
        previous = os.sched_getaffinity(0)
        try:
            os.sched_setaffinity(0, {timing_cpu})
            yield
        finally:
            os.sched_setaffinity(0, previous)


def run_lane(lane, src, opt, package, directory, env, stage0=None, *, golden=False, timing_cpu=None, pool=None):
    work = directory / lane
    work.mkdir()
    exe, asm = work / "program", work / "program.s"
    env = dict(env, TMPDIR=str(work))
    bindir = package / "bin"
    if lane == "pipe":
        pipe_opt = "pipe3" if opt == 3 else "pipe"
        seed_args = [bindir / "pyadamas-selfhost", src, asm, "--mode=canonical",
                     "--opt=" + pipe_opt]
        commands = [("reject", seed_args), ("asm", ["as", "--64", "-o", work / "p.o", asm]),
                    ("link", ["cc", "-o", exe, work / "p.o", bindir / "rt.o", "-lm", "-lpthread", "-ldl"])]
    else:
        driver = stage0 if lane == "reference" else bindir / (
            "pyadamas-selfhost" if lane == "native" else "pyadamas")
        commands = [("reject", [driver, "build", f"-O{opt}", "-o", exe, src])]
    # Dependencies are reusable within this freshly installed package only.
    # The entry itself is built and executed for every program and both lanes.
    compiler_env = env
    if lane in ("native", "standalone"):
        options = sorted((k, v) for k, v in env.items() if k.startswith("PYADAMAS_"))
        key = hashlib.sha256(json.dumps(options).encode()).hexdigest()
        cache = package / "modules" / lane / str(opt) / key
        compiler_env = dict(env, PYADAMAS_MODCACHE=str(cache))
    for phase, cmd in commands:
        if pool is not None and lane in ("native", "standalone"):
            rc, err, timeout = pool.build(driver, compiler_env, opt, src, exe, 120)
        else:
            rc, _, err, _, timeout = matrix.run_cmd(cmd, 120, ROOT if lane == "reference" else package, compiler_env)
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
    # The checked-in expect blocks follow run_tests.sh (2>&1), including shutdown errors.
    fixed = golden or src.name in REQUIRED or src in EXTRA
    # Linker selection is a build setting, not an input to the tested program.
    if "PYADAMAS_LINKER" in env:
        env = env.copy()
        env.pop("PYADAMAS_LINKER")
        env.pop("PYADAMAS_LINK_PLAN", None)
    with execution_guard(src, timing_cpu):
        rc, out, err, _, truncated, timed = matrix.run_prog(
            str(exe), str(work), env, 20, merge_stderr=fixed)
    if timed or truncated or rc:
        return "runtime_error", rc, (out.decode(errors="replace") if fixed else err)[:300]
    return "ok", rc, out


def check_case(src, opt, package, env, stage0, timing_cpu=None, pool=None):
    extra, flags = matrix.case_env(str(src))
    # The checked-in localtime expectations use UTC+08:00. Bootstrap builds
    # export TZ=UTC for deterministic compiler output; do not let that leak
    # into the corpus. An explicit per-case environment still takes priority.
    extra = {"TZ": "CST-8", **extra}
    result = {"file": src.name, "opt": opt, "flags": flags}
    mandatory = src.name in REQUIRED or src in EXTRA or stage0 is None
    with tempfile.TemporaryDirectory(dir=package) as td:
        work = Path(td)
        if mandatory:
            want = "14200\n" if src == QUEENS else matrix.expected_stdout(str(src))
            if want is None:
                raise ValueError(f"{src}: missing expectation")
            expected = want.encode()
        else:
            state, rc, expected = run_lane("reference", src, opt, package, work,
                                            {**matrix.base_env(), **extra}, stage0, timing_cpu=timing_cpu)
            if state != "ok":
                result["reference"] = {"state": state, "rc": rc, "detail": expected}
                expected = None
        lanes = ["native", "standalone"]
        if opt == 2 and src.name == "295_intloop_thread.py":
            lanes.append("pipe")  # optimized IR with the default emitter
        for lane in lanes:
            # Flagged cases retain the exact per-case compiler environment and
            # direct startup, including threaded runtime settings.
            use = {"pool": pool} if pool is not None and not flags else {}
            state, rc, data = run_lane(lane, src, opt, package, work,
                                       {**env, **extra}, golden=mandatory, timing_cpu=timing_cpu, **use)
            if state == "ok":
                if expected is None:
                    state, data = "uncompared", "reference unavailable"
                elif data != expected:
                    state, data = "mismatch", first_diff(expected, data)
                else:
                    data = ""
            result[lane] = dict(state=state, rc=rc, detail=data)
    return result


def main(argv=None, *, slots=None, timing_cpu=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=Path)
    ap.add_argument("--rt-o", type=Path)
    ap.add_argument("--stage0", type=Path, help="reference for additional cases in --all only")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--history", type=Path, help="prior successful same-opt report for ordering only")
    ap.add_argument("--opt", type=int, choices=(0, 2, 3), default=2)
    ap.add_argument("--linker", choices=["lld"])
    ap.add_argument("--link-plan", action="store_true", help="try a preflighted isolated LLD plan")
    ap.add_argument("--resident", action="store_true", help="reuse isolated build-batch supervisors for unflagged cases")
    ap.add_argument("--all", action="store_true", help="include full tests/run coverage census")
    ap.add_argument("--require-all", action="store_true", help="fail on unsupported tests/run cases too")
    ap.add_argument("--fingerprint", action="store_true")
    ap.add_argument("--subset", choices=("micro", "smoke"))
    ap.add_argument("--case", action="append", default=[])
    ap.add_argument("--no-bundle", action="store_true",
                    help="禁用 Linux 全量语料的模块 bundle 加速层")
    ap.add_argument("--bundle-size", type=int, default=32,
                    help="每个模块 bundle 的目标用例数（默认 32）")
    args = ap.parse_args(argv)
    if args.link_plan and args.linker != "lld":
        ap.error("--link-plan requires --linker lld")
    if args.bundle_size < 2:
        ap.error("--bundle-size must be >= 2")
    if args.fingerprint:
        print(fingerprint())
        return 0
    if not args.seed or not args.rt_o or args.jobs < 1:
        ap.error("need --seed, --rt-o and positive --jobs")
    full = args.all or args.require_all
    if os.name != "nt":
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        cases = select_cases(full, args.subset, args.case)
    except ValueError as exc:
        ap.error(str(exc))
    ref = args.stage0.resolve() if full and args.stage0 else None
    failures = 0
    with tempfile.TemporaryDirectory(prefix="pa-independent-") as td:
        pkg = Path(td).resolve()
        env = install(pkg, args.seed, args.rt_o)
        if args.linker:
            if not shutil.which("ld.lld", path=env.get("PATH")):
                ap.error("--linker lld requires ld.lld in PATH")
            env["PYADAMAS_LINKER"] = args.linker
        if args.link_plan:
            plan = link_plan.prepare(pkg, env)
            if plan is not None:
                env["PYADAMAS_LINK_PLAN"] = str(plan)
        if args.opt == 3:
            verify_opt3(pkg, env)
        order, strategy = schedule_cases(cases, args.opt, args.history, args.jobs)
        use_bundle = (os.name != "nt" and not args.no_bundle
                      and args.stage0 is None and len(cases) >= 2)
        standalone_cases = cases
        bundle_tasks = []
        if use_bundle:
            standalone_cases, bundle_tasks = plan_bundles(cases, args.opt, args.jobs, args.bundle_size)
            standalone_set = set(standalone_cases)
            order = [src for src in order if src in standalone_set]
            bundle_tasks.sort(key=lambda task: -sum(cost(src) for src, _, _ in task[1]))
        queue = deque(order)
        print(f"O{args.opt} schedule={strategy} cases={len(cases)}"
              + (f" bundles={len(bundle_tasks)} standalone={len(standalone_cases)}" if use_bundle else ""),
              flush=True)

        def audit(src, row):
            nonlocal failures
            for lane in ("standalone", "native", "pipe", "reference"):
                if lane not in row or row[lane]["state"] == "ok":
                    continue
                entry = row[lane]
                if (args.all and not args.require_all and src.name not in REQUIRED and src not in EXTRA
                        and lane != "reference" and entry["state"] in ("reject", "module_reject")):
                    continue
                failures += 1
                print(f"FAIL {src.name} {lane} {entry['state']} rc={entry['rc']} {entry['detail']}", flush=True)

        def check_single(explicit=None):
            if slots is not None:
                slots.acquire()
            try:
                # Claim only after admission. A blocked thread must not reserve
                # the longest job while a rotating subset runs shorter cases.
                src = explicit if explicit is not None else queue.popleft()
                started = time.monotonic()
                row = check_case(src, args.opt, pkg, env, ref, timing_cpu,
                                 supervisors if args.resident else None)
                row["seconds"] = time.monotonic() - started
                return [(src, row)]
            finally:
                if slots is not None:
                    slots.release()

        def check_bundle(task):
            if slots is not None:
                slots.acquire()
            try:
                result = run_bundle(task, args.opt, pkg, env, ref, timing_cpu,
                                    supervisors if args.resident else None)
                if isinstance(result, tuple) and result and result[0] == "fallback":
                    return result
                return list(result.items())
            finally:
                if slots is not None:
                    slots.release()

        completed = {}
        bundle_fallbacks = 0
        with resident_build.Supervisors(pkg) as supervisors, ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {pool.submit(check_bundle, task) for task in bundle_tasks}
            for _ in standalone_cases:
                futures.add(pool.submit(check_single))
            while futures:
                done_set, futures = wait(futures, return_when=FIRST_COMPLETED)
                for future in done_set:
                    result = future.result()
                    if isinstance(result, tuple) and result and result[0] == "fallback":
                        bundle_fallbacks += 1
                        for src in result[1]:
                            futures.add(pool.submit(check_single, src))
                        continue
                    for src, row in result:
                        completed[src] = row
                        audit(src, row)
    rows = [completed[src] for src in cases]
    report = dict(opt=args.opt, schedule=strategy, linker=args.linker or "default", cases=rows, failures=failures, fingerprint=fingerprint(),
                  seed_sha256=hashlib.sha256(args.seed.read_bytes()).hexdigest(),
                  rt_sha256=hashlib.sha256(args.rt_o.read_bytes()).hexdigest(),
                  bundles=len(bundle_tasks))
    report["link_plan"] = "PYADAMAS_LINK_PLAN" in env
    if args.resident:
        total_builds = 2 * (len(bundle_tasks) + len(standalone_cases))
        report["resident"] = dict(supervisors.stats)
        report["resident"]["fallbacks"] = bundle_fallbacks
        report["resident"]["direct"] = max(0, total_builds - supervisors.stats["requests"])
    by_name = {row["file"]: row for row in rows}
    for lane in ("native", "standalone"):
        counts = Counter(row[lane]["state"] for src, row in zip(cases, rows) if src.parent == CORPUS)
        report[lane] = counts
        extra = ", ".join(f"{src.stem}={by_name[src.name][lane]['state']}" for src in EXTRA if src.name in by_name)
        print(f"{lane} -O{args.opt} tests/run={sum(counts.values())} {dict(counts)}; {extra}")
    if args.opt == 2 and "295_intloop_thread.py" in by_name:
        print("pipe 295_intloop_thread=" + by_name["295_intloop_thread.py"]["pipe"]["state"])
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return int(failures > 0)


if __name__ == "__main__":
    sys.exit(main())
