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
    "nonneg_divmod_constants.py",
    "loop_mod_semantics.py",
    "nonneg_divmod_small.py",
    "float_dict_readback.py",
    "fp_spill_across_call.py",
    "library_boundary_values.py",
    "omitted_native_arguments.py",
    "float_slot_zero_entry.py",
    "loop_jump_threading.py",
    "type_tags_rc_containers.py",
    "mro_super_calls.py",
    "bytes_methods_edge.py",
    "float_methods_hex_isinteger.py",
    "inline_dict_smoke.py",
    # all of these must compile and link their modules with no seed compiler.
    "stdlib_string_ospath_mix.py",
    "stdlib_heapq_bisect_batch.py",
    "return_container_type_holes.py",
    "stdlib_struct_pack.py",
    "type_tags_pprint.py",
    "stdlib_pprint_sortdicts.py",
    "configparser_parse_edges.py",
    "string_template_substitute.py",
    "difflib_api_compare.py",
    # direct and transitive C bindings, binary pools, and file methods.
    "openblas_cblas_vectors.py",
    "stdlib_linalg_blas.py",
    "gzip_zlib_roundtrip.py",
    "gzip_file_object_io.py",
    "shutil_copy_file_ops.py",
    "shutil_tree_move.py",
    "tempfile_objects.py",
    "stdlib2_enablers_errno.py",
    "file_position_unicode.py",
    # inherited factories, archive calls, dynamic containers, JSON and traceback.
    "json_edge_semantics.py",
    "json_roundtrip_payloads.py",
    "str_leaf_gc_accounting.py",
    "dict_field_load_tag.py",
    "zipfile_basic_ops.py",
    "zipfile_error_paths.py",
    "stdlib_queue_fifo_lifo.py",
    "json_parse_stringify_dynamic.py",
    "sys_pysig_compare.py",
    "queue_api_compare.py",
    "traceback_api_compare.py",
    "any_annotation_ok.py",
    "dict_count_fuse.py",
    "json_dump_load.py",
    "json_dumps_mixed.py",
    "print_file_repr.py",
    "unknown_subscript.py",
    # go bindings, closures, suspended generators, pattern captures and operators.
    "match_pattern_basics.py",
    "stdlib_fractions_arith.py",
    "dict_scalar_destroy.py",
    "vthread_green_threads.py",
    "vthread_exit_drain.py",
    "gc_incremental_cycle_churn.py",
    "gc_incremental_vthread_suspend.py",
    "regalloc_opt_live_alias.py",
    "borrow_vthread_chan_skip.py",
    "stdlib_calendar_leap.py",
    "fixed_int_u64_literal.py",
    "fractions_big_numbers.py",
    "slice_semantics_edges.py",
    "calendar_api_compare.py",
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
    "async_with_for_protocol.py",
    "asyncgen_asend_aclose.py",
    "exception_value_propagation.py",
    "asyncgen_await_result.py",
    "generator_throw_class.py",
    "global_release_order.py",
    "rc_reentrant_global_gen.py",
    "csv_re_set_exception_fixes.py",
    "unknown_float_box_tag.py",
    "iter_mutation_guards.py",
    "generator_yield_send_close.py",
    "async_coroutine_basics.py",
    "asyncio_task_await.py",
    "future_done_callbacks.py",
    "suspend_expression_positions.py",
    "generator_except_suspend.py",
    "generator_send_typing.py",
    "nested_suspend_slots.py",
    "instance_dynamic_attrs.py",
    "shadow_tag_float_box.py",
    "generator_resume_tag.py",
    "inline_generator_frames.py",
    "borrow_generator_skip.py",
    "fixed_int_io_unknown.py",
    "big_int_dynamic_ops.py",
    "async_with_aexit_exception.py",
    "coroutine_cancel_slot_release.py",
    "async_semantics_regress.py",
    "async_cancel_semantics.py",
    "alloc_churn_objects.py",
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
    "async_comprehensions.py",
    "async_aiter_custom.py",
    "asyncgen_expression.py",
    # bound values, variadic methods, module signatures and inherited field release.
    "stdlib_logging_statistics.py",
    "tarfile_memory_archive.py",
    "tarfile_disk_ops.py",
    "tarfile_gzip_errors.py",
    "tarfile_extended_headers.py",
    "decimal_api_compare.py",
    "logging_api_compare.py",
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
    "hetero_tuple_kind_widen.py",
    "exception_dunder_values.py",
    "asyncio_future_task_runtime.py",
    "fixed_int_wrap_control.py",
    "dataclass_compile_expand.py",
    "block_annotation_scope.py",
    "class_oop_semantics.py",
    "native_os_environ_time.py",
    "native_sigs_time_e2e.py",
    "native_sigs_python_syntax.py",
    "pysig_native_class_random.py",
    "regex_comprehensive.py",
    "regex_sub_callable.py",
    "collections_counter_defaultdict.py",
    "class_body_annassign.py",
    "classmethod_cls.py",
    "devirt_vcall.py",
    "inline_list_smoke.py",
    "native_sigs_members.py",
    "os_stat_struct.py",
    "sys_float_info.py",
    "time_parse_fields.py",
    "time_struct_time.py",
    "regex_fastpath_semantics.py",
    "stdlib_abc_abstract.py",
    "function_decorators.py",
    "vect_map_reduce_convert.py",
    "fixed_int_u64_sort.py",
    "match_class_patterns.py",
    "exception_local_slot_cleanup.py",
    "comprehensions_scope_semantics.py",
    "pysig_name_merge.py",
    "pysig_ret_specialized.py",
    "untyped_param_inference.py",
    "random_distribution_extra.py",
    "generator_exception_rc.py",
    "unknown_value_rc.py",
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
    "range_lazy_object.py",
    "rc_guarded_receiver_release.py",
    "guarded_vcall_accumulate.py",
    "list_store_kind_metadata.py",
    "join_complex_numeric.py",
    "match_capture_wildcard.py",
    "complex_annotation.py",
    "big_int_builtins_containers.py",
    "container_int_big_widen.py",
    "unknown_dunder_dispatch.py",
    "bytes_literals_methods.py",
    "callable_lambda_infer.py",
    "func_type_arrow.py",
    # The self-built guard also exercises closure lifetimes and wrapper ABIs.
    "closure_binding.py",
    "closure_default_instances.py",
    "dynamic_function_defaults.py",
    "suspended_default_instances.py",
    "functools_stdlib_ext.py",
    "callback_mixed_regs.py",
    "call_default_identity.py",
    "bound_method.py",
    "match_literal_edges.py",
    # Audit regressions promoted into the core gate set.
    "big_int_const_fold_exact.py",
    "big_numeric_precision.py",
    "bytes_splitlines_boundaries.py",
    "container_eq_cycle.py",
    "container_eq_deep.py",
    "zip_strict_true.py",
    "zip_star_unpack.py",
    "enumerate_start.py",
    "float_sum_order.py",
    "str_builder_multibyte.py",
    "list_reduce_boundaries.py",
    "bytes_codec_matrix.py",
    "bytes_codec_eval_order.py",
    "star_argument_order.py",
    "call_keyword_conflicts.py",
    "call_binding_errors.py",
    "container_alias_values.py",
    "exc_binding_cleanup.py",
    "generator_frame_binding.py",
    "async_frame_binding.py",
    "builtin_name_shadowing.py",
    "class_object_value.py",
    "exception_class_value_suppress.py",
    "unary_dunder_ops.py",
    "numeric_round_extremes.py",
    "big_round_powmod.py",
    "guarded_receiver.py",
    "bound_method_values.py",
    "str_translate.py",
    "json_dumps_loads_options.py",
    "set_update_and_subset_cmp.py",
    "dynamic_container_indices.py",
    "vthread_unwind_nested.py",
    "asyncio_run_repeat.py",
    "exception_value_roundtrip.py",
    "runtime_parallel_caches.py",
    "str_rsplit.py",
    "container_numeric_precision.py",
    "datetime_microsecond_roundtrip.py",
    "datetime_pathlib_values.py",
    "pathlib_rglob.py",
    "pathlib_nonascii_text.py",
    "datetime_replace_fields.py",
    "datetime_year_bounds.py",
    "desugar_scope_nested_shadow.py",
    "dynamic_numeric_precision.py",
    "float_complex_exact_payload.py",
    "float_truth_branch.py",
    "lambda_eval_order.py",
    "match_guard_desugar.py",
    "nullable_control_flow.py",
    "nullable_scalar_storage.py",
    "numeric_lookup_precision.py",
    "posonly_kw_duplicate_name.py",
    "rc_page_hint.py",
    "regex_empty_retry.py",
    "regex_negative_counts.py",
    "regex_nested_lastgroup.py",
    "regex_reentrant_purge.py",
    "runtime_parallel_regex.py",
    "runtime_parallel_sort.py",
    "sort_merge_workspace.py",
    "sort_nested_comparator.py",
    "tuple_list_sort.py",
    "sort_path_key.py",
    "splitlines_keepends.py",
    "splitlines_long_input.py",
    "static_numeric_precision.py",
    "stdlib_splitlines.py",
    "str_const_branch_fpslot.py",
    "str_splitlines_boundaries.py",
    "try_else_assert_lazy.py",
    "walrus_genexpr_scope.py",
    "dataclass_post_init_alias.py",
    "with_custom_exit_exception.py",
    "fractions_float_big_ratio.py",
    "heapq_keyed_stability.py",
    "dict_reentrant_eq_mutation.py",
    "bool_float_arithmetic.py",
    "builtin_keyword_start.py",
    "call_varargs_tail.py",
    "copy_deepcopy_tuple_memo.py",
    "csv_extrasaction_validation.py",
    "decimal_to_integral_large.py",
    "dict_unpack_call.py",
    "fnmatch_platform_norm.py",
    "global_loop_early_return.py",
    "int64_min_literal.py",
    "pattern_findall_groups.py",
    "print_flush_truthiness.py",
    "statistics_mode_linear.py",
    "tarfile_extract_safety.py",
    "weakset_equality.py",
    "bytes_utf8_truncated_error.py",
    "dylib_load_nul_path.py",
    "random_full_range.py",
    "str_conv_underscores.py",
    "subprocess_pipe_deadlock.py",
    "method_keyword_args.py",
    "pathlib_write_text_encoding.py",
    "path_parent_relative_edges.py",
    "int_bytes_signed.py",
    "math_dist_overflow.py",
    "float_cmp_arg_reg.py",
    "subprocess_posix_closefds.py",
    "int_parse_overflow.py",
)


# Fast feedback is explicit and cannot be combined with the coverage census.
MICRO = ("nonneg_divmod_constants.py", "float_dict_readback.py", "mro_super_calls.py",
         "bytes_literals_methods.py", "callable_lambda_infer.py", "generator_throw_yield_from.py")
SMOKE = MICRO + ("loop_jump_threading.py", "type_tags_rc_containers.py", "match_capture_wildcard.py",
                 "unknown_dunder_dispatch.py", "func_type_arrow.py", "stdlib_string_ospath_mix.py",
                 "dynattr_cross_module.py", "match_literal_edges.py")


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
    if src in EXTRA or src.name == "loop_jump_threading.py":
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


def run_bundle(task, opt, package, env, ref, timing_cpu, pool=None, *, run_started=None):
    bid, members = task
    bindir = package / "bin"
    started = time.monotonic()
    base_time = started if run_started is None else run_started
    member_names = [src.name for src, _extra, _flags in members]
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
        entry_text = "".join(lines)
        main_py = bdir / "main.py"
        main_py.write_text(entry_text, encoding="utf-8")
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
                detail = err if isinstance(err, str) else err.decode(errors="replace")
                evidence = {"kind": "compile_fallback", "bundle": f"b{bid}",
                            "entry": "main.py", "entry_source": entry_text,
                            "members": member_names, "lane": lane, "rc": rc,
                            "timed": bool(timed), "error": detail[:300],
                            "at": round(time.monotonic() - base_time, 3)}
                return ("fallback", [src for src, _, _ in members], evidence)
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
                retry = check_case(src, opt, package, env, ref, timing_cpu, pool)
                retry_channels = {lane: dict(retry[lane]) for lane in
                                  ("native", "standalone", "pipe") if lane in retry}
                isolated_ok = bool(retry_channels) and all(
                    channel["state"] == "ok" and channel["rc"] == 0
                    for channel in retry_channels.values())
                evidence = {"kind": "runtime_retry", "bundle": f"b{bid}",
                            "entry": "main.py", "entry_source": entry_text,
                            "members": member_names, "case": src.name,
                            "first": {lane: dict(lane_rows[lane]) for lane in lane_rows},
                            "retry": retry_channels,
                            "classification": "isolated_pass" if isolated_ok else "reproduced_failure",
                            "at": round(time.monotonic() - base_time, 3)}
                retry["bundle"] = row["bundle"]
                retry["bundle_evidence"] = evidence
                rows[src] = retry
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
        names = {"codepoint_iter_linear.py", "urllib_request_basic.py",
                 "urllib_request_errors.py", "os_pysig_compare.py"}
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
    timed = src.name == "codepoint_iter_linear.py"
    if os.name == "nt":
        # Windows lanes are separate processes. A Python thread lock alone
        # cannot protect shared /tmp fixtures or loopback listeners.
        if src.name not in shared_resource_cases():
            yield
            return
        import msvcrt
        lock = Path(tempfile.gettempdir()) / ("pa-corpus-" + src.name + ".lock")
        with _EXEC_GUARD_LOCK, lock.open("a+b") as handle:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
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
    # The checked-in expect blocks follow the 2>&1 convention, including shutdown errors.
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
        if opt == 2 and src.name == "loop_jump_threading.py":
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
        run_started = time.monotonic()
        bundle_plan = [{"bundle": f"b{bid}", "entry": "main.py",
                        "members": [src.name for src, _, _ in members]}
                       for bid, members in bundle_tasks]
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
                                    supervisors if args.resident else None,
                                    run_started=run_started)
                if isinstance(result, tuple) and result and result[0] == "fallback":
                    return result
                return list(result.items())
            finally:
                if slots is not None:
                    slots.release()

        completed = {}
        bundle_fallbacks = 0
        bundle_events = []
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
                        if len(result) > 2 and isinstance(result[2], dict):
                            bundle_events.append(result[2])
                        for src in result[1]:
                            futures.add(pool.submit(check_single, src))
                        continue
                    for src, row in result:
                        completed[src] = row
                        evidence = row.get("bundle_evidence")
                        if isinstance(evidence, dict):
                            bundle_events.append(evidence)
                        audit(src, row)
    rows = [completed[src] for src in cases]
    bundle_events.sort(key=lambda event: (str(event.get("bundle", "")),
                                          str(event.get("case", "")),
                                          str(event.get("kind", ""))))
    bundle_retries = sum(1 for event in bundle_events if event.get("kind") == "runtime_retry")
    bundle_divergences = sum(1 for event in bundle_events
                             if event.get("classification") == "isolated_pass")
    report = dict(opt=args.opt, schedule=strategy, linker=args.linker or "default", cases=rows, failures=failures, fingerprint=fingerprint(),
                  seed_sha256=hashlib.sha256(args.seed.read_bytes()).hexdigest(),
                  rt_sha256=hashlib.sha256(args.rt_o.read_bytes()).hexdigest(),
                  bundles=len(bundle_tasks), bundle_plan=bundle_plan, bundle_events=bundle_events,
                  bundle_divergences=bundle_divergences)
    report["link_plan"] = "PYADAMAS_LINK_PLAN" in env
    if args.resident:
        total_builds = 2 * (len(bundle_tasks) + len(standalone_cases) + bundle_retries)
        report["resident"] = dict(supervisors.stats)
        report["resident"]["fallbacks"] = bundle_fallbacks + bundle_retries
        report["resident"]["compile_fallbacks"] = bundle_fallbacks
        report["resident"]["runtime_retries"] = bundle_retries
        report["resident"]["direct"] = max(0, total_builds - supervisors.stats["requests"])
    by_name = {row["file"]: row for row in rows}
    for lane in ("native", "standalone"):
        counts = Counter(row[lane]["state"] for src, row in zip(cases, rows) if src.parent == CORPUS)
        report[lane] = counts
        extra = ", ".join(f"{src.stem}={by_name[src.name][lane]['state']}" for src in EXTRA if src.name in by_name)
        print(f"{lane} -O{args.opt} tests/run={sum(counts.values())} {dict(counts)}; {extra}")
    if args.opt == 2 and "loop_jump_threading.py" in by_name:
        print("pipe loop_jump_threading=" + by_name["loop_jump_threading.py"]["pipe"]["state"])
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return int(failures > 0)


if __name__ == "__main__":
    sys.exit(main())
