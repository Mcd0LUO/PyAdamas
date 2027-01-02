"""Linux x86-64 self-hosted runtime builder and differential pilot."""
import ast
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_signatures as signatures  # noqa: E402
import runtime_selfhost_modules as sh_modules  # noqa: E402
from src.shared.runtime_abi import runtime_entry  # noqa: E402

SOURCE = ROOT / "runtime/selfhost/int_bits.py"
NATIVE = ROOT / "build/native"
COMPILER = NATIVE / "pyadamas"
REFERENCE = NATIVE / "rt_reference.o"
OUT = ROOT / "build/runtime-selfhost"
TARGET = "sysv"  # "sysv" (ELF) or "win64" (COFF); set by the build entry.


def tool(name):
    # Win64 builds use the MinGW toolchain: native names on Windows hosts,
    # the x86_64-w64-mingw32- prefix when cross-building elsewhere.
    if TARGET != "win64":
        return name
    mapped = {"cc": "gcc"}.get(name, name)
    return mapped if os.name == "nt" else "x86_64-w64-mingw32-" + mapped


def asm_command(source, out):
    cmd = [COMPILER, "asm", "-O2"]
    if TARGET == "win64":
        cmd.append("--target=win64")
    cmd += [source.relative_to(ROOT), "-o", out]
    return cmd
KERNELS = {
    "rt_bit_length": "pa_int_bit_length",
    "rt_bit_count": "pa_int_bit_count",
    "rt_abs": "pa_abs_i64",
    "rt_pow": "pa_pow_i64",
    "rt_gcd": "pa_math_gcd",
    "rt_lcm": "pa_math_lcm",
}
MATH_SOURCE = SOURCE.with_name("scalar_math.py")
BRIDGE = ROOT / "bootstrap/runtime_selfhost_math.c"
MATH_KERNELS = {
    "rt_degrees": "pa_math_degrees",
    "rt_radians": "pa_math_radians",
    "rt_isnan": "pa_math_isnan",
    "rt_isinf": "pa_math_isinf",
    "rt_isfinite": "pa_math_isfinite",
}
HASH_SOURCE = SOURCE.with_name("byte_hash.py")
HASH_BRIDGE = ROOT / "bootstrap/runtime_selfhost_hash.c"
HASH_KERNELS = {"rt_fnv": "pa_hash_value"}
TEXT_SOURCE = SOURCE.with_name("text.py")
TEXT_BRIDGE = ROOT / "bootstrap/runtime_selfhost_text.c"
# Public ABI followed by the argument classes at the private kernel boundary.
TEXT_ABI = {
    "rt_equal": ("pa_str_eq", "ipp", "ppi"),
    "rt_compare": ("pa_str_cmp", "ipp", "pipi"),
    "rt_match": ("pa_bytes_method", "ipiiii", "pipii"),
    "rt_classify": ("pa_str_method", "ipiiii", "pii"),
    "rt_decode": ("pa_ord", "ip", "pi"),
    "rt_encode": ("str_cp_encode", "iip", "i"),
    # w: a single write-only byte pointer followed by its capacity.
    "rt_concat": ("pa_str_concat", "ppp", "pipiwi"),
    "rt_slice": ("pa_str_slice", "ppiii", "piiiiwi"),
    "rt_bytes_slice": ("pa_bytes_slice", "ppiii", "piiiwi"),
    "rt_hex": ("pa_bytes_hex", "pp", "piwi"),
    "rt_case": ("pa_str_method", "ipiiii", "piiwi"),
    "rt_trim": ("pa_str_method", "ipiiii", "pipii"),
    "rt_replace": ("pa_str_method", "ipiiii", "pipipiiiwi"),
    "rt_cp_index": ("pa_str_method", "ipiiii", "pii"),
    "rt_kmp": ("pa_str_method", "ipiiii", "pipiisi"),
    "rt_run_end": ("pa_str_method", "ipiiii", "piii"),
}
TEXT_KERNELS = {k: entry[0] for k, entry in TEXT_ABI.items()}
CONTAINER_SOURCE = SOURCE.with_name("containers.py")
CONTAINER_BRIDGE = ROOT / "bootstrap/runtime_selfhost_containers.c"
# Public ABI followed by argument classes at the private kernel boundary.
CONTAINER_ABI = {
    "rt_contains_i64": ("pa_list_contains_i64", "ipi", "qii"),
    "rt_contains_f64": ("pa_list_contains_f64", "ipf", "qii"),
    "rt_list_index": ("pa_list_index", "ipiiii", "qiiii"),
    "rt_list_count": ("pa_list_count", "ipii", "qii"),
    "rt_reverse_words": ("pa_list_reversed", "pp", "qioi"),
    "rt_range_contains": ("pa_range_contains", "ipi", "iiiii"),
    "rt_range_sum": ("pa_range_sum_i64", "ipi", "iiii"),
    "rt_range_any": ("pa_range_any", "ip", "iii"),
    "rt_range_all": ("pa_range_all", "ip", "iii"),
}
CONTAINER_KERNELS = {k: entry[0] for k, entry in CONTAINER_ABI.items()}
REDUCE_SOURCE = SOURCE.with_name("reductions.py")
REDUCE_BRIDGE = ROOT / "bootstrap/runtime_selfhost_reductions.c"
# Public ABI followed by the kernel result and argument classes.
REDUCE_ABI = {
    "rt_sum_i64": ("pa_list_sum_i64", "ipi", "i", "qii"),
    "rt_sum_f64": ("pa_list_sum_f64", "fpf", "f", "gif"),
    "rt_min_i64": ("pa_list_min_i64", "ip", "i", "qi"),
    "rt_max_i64": ("pa_list_max_i64", "ip", "i", "qi"),
    "rt_reverse_inplace": ("pa_list_reverse", "vp", "i", "mi"),
    "rt_range_sum_f64": ("pa_range_sum_f64", "fpf", "f", "iiif"),
}
REDUCE_KERNELS = {k: entry[0] for k, entry in REDUCE_ABI.items()}
FORMAT_SOURCE = SOURCE.with_name("formatting.py")
FORMAT_BRIDGE = ROOT / "bootstrap/runtime_selfhost_formatting.c"
# Kernel signature followed by each public ABI pair it serves.
FORMAT_ABI = {
    "rt_u64_dec": ("i", "uiwi", (
        ("pa_i64_to_buf", "ipi"),
        ("pa_u64_to_buf", "ipi"),
        ("pa_str_from_i64", "pi"),
        ("pa_str_from_u64", "pi"),
        ("pa_str_concat_i64", "ppi"),
    )),
    "rt_u64_base": ("i", "uiwi", (
        ("pa_int_to_base", "pii"),
        ("pa_uint_to_base", "pii"),
    )),
    "rt_round_mag": ("u", "ui", (
        ("pa_round_i64", "iii"),
    )),
}
FORMAT_KERNELS = {k: entry[2][0][0] for k, entry in FORMAT_ABI.items()}
# Public entries without a logical call catalog row.
FORMAT_UNCATALOGED = {"pa_i64_to_buf": "ipi", "pa_u64_to_buf": "ipi", "pa_str_from_u64": "pi"}
P2_PACKAGES = {
    "any_types": {
        "source": SOURCE.with_name("any_types.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_any_types.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_any_types.py",
        "kernels": {
            "rt_any_type_from_kind": ("i", "ii", (
                ("pa_any_type", "iii"), ("pa_any_type_is", "iiii"))),
            "rt_any_type_from_tag": ("i", "i", (("pa_any_type", "iii"),)),
            "rt_any_type_is_match": ("i", "ii", (("pa_any_type_is", "iiii"),)),
            "rt_dyn_has_ref": ("i", "ii", (
                ("pa_dyn_retain", "dd"), ("pa_dyn_release", "vp"))),
        },
        "fallbacks": (
            "pa_any_load_tag", "pa_dyn_borrow", "pa_dyn_retain", "pa_dyn_move",
            "pa_dyn_release", "pa_dyn_none", "pa_dyn_bool", "pa_dyn_is_bool",
            "pa_dyn_from_optional", "pa_dyn_from_optional_t",
            "pa_dyn_to_optional", "pa_dyn_box_optional",
            "pa_dyn_to_optional_scalar", "pa_dyn_to_optional_f64",
            "pa_dyn_optional_container_guard", "pa_dyn_to_optional_str",
            "pa_any_is_none", "pa_any_type", "pa_any_type_name",
            "pa_any_type_is",
        ),
        "uncataloged": {
            "pa_any_load_tag": "ii",
            "pa_dyn_borrow": "dii",
            "pa_dyn_retain": "dd",
            "pa_dyn_move": "dp",
            "pa_dyn_release": "vp",
            "pa_any_type": "iii",
            "pa_any_type_is": "iiii",
        },
        "takeover": ("pa_ptag_in", "pa_ptag_len"),
        "guards": {},
    },
    "core_str_finish": {
        "source": SOURCE.with_name("core_str_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_core_str_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_core_str_finish.py",
        "kernels": {
            "rt_core_str_char_index": ("i", "i", (("pa_char_str", "pi"),)),
            "rt_core_str_small_slot": ("i", "i", (
                ("pa_small_int_str", "pi"),)),
            "rt_core_str_env_match": ("i", "pii", (
                ("pa_cp_str", "pi"),)),
            "rt_core_str_astral_hash": ("i", "i", (("pa_cp_str", "pi"),)),
        },
        "fallbacks": (
            "pa_char_str", "pa_cp_str", "pa_small_int_str", "pa_static_strs_init",
            "pa_str_false", "pa_str_from_cstr", "pa_str_from_cstr_opt",
            "pa_str_none", "pa_str_true",
        ),
        "uncataloged": {
            "pa_char_str": "pi",
            "pa_cp_str": "pi",
            "pa_small_int_str": "pi",
        },
        "guards": {},
    },
    "dyn_finish": {
        "source": SOURCE.with_name("dyn_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_dyn_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_dyn_finish.py",
        "kernels": {
            "rt_dyn_method_shape_ok": ("i", "iiii", (
                ("pa_dyn_get_attr", "ipp"), ("pa_dyn_resolve_site", "iippii"))),
            "rt_dyn_field_kind": ("i", "i", (
                ("pa_dyn_attr_get", "ippi"), ("pa_dyn_attr_get_f", "ippi"))),
            "rt_dyn_field_type": ("i", "i", (("pa_dyn_get_attr", "ipp"),)),
            "rt_dyn_field_off": ("i", "i", (("pa_dyn_set_attr", "vppi"),)),
            "rt_dyn_name_ok": ("i", "i", (("pa_dyn_get_attr", "ipp"),)),
            "rt_dyn_site_ok": ("i", "ii", (
                ("pa_dyn_resolve_site", "iippii"),)),
            "rt_dyn_dunder_slot": ("i", "i", (("pa_dyn_has_attr", "ipp"),)),
        },
        "fallbacks": (
            "pa_dyn_attr_get", "pa_dyn_attr_get_f", "pa_dyn_call_float",
            "pa_dyn_call_getitem", "pa_dyn_call_kw", "pa_dyn_get_attr",
            "pa_dyn_get_attr_need", "pa_dyn_get_attr_or", "pa_dyn_has_attr",
            "pa_dyn_lookup", "pa_dyn_lookup_slot", "pa_dyn_register_arity",
            "pa_dyn_register_meta", "pa_dyn_resolve_site", "pa_dyn_set_attr",
            "pa_dyn_slot_in_vtable", "pa_dyn_slot_cached", "pa_dyn_fn_cached",
        ),
        "uncataloged": {
            "pa_dyn_slot_cached": "ippp", "pa_dyn_fn_cached": "pppp",
        },
        "guards": {},
    },
    "lang_finish": {
        "source": SOURCE.with_name("lang_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_lang_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_lang_finish.py",
        "kernels": {},
        "fallbacks": ("pa_exc_info", "pa_tb_frames"),
        "uncataloged": {},
        "guards": {},
    },
    "any_finish": {
        "source": SOURCE.with_name("any_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_any_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_any_finish.py",
        "kernels": {
            "rt_any_fcache_slot": ("i", "u", (("pa_any_from_f64", "if"),)),
            "rt_any_flag_bool": ("i", "i", (("pa_any_from_f64", "if"),)),
            "rt_any_stats_init_should": ("i", "i", (
                ("pa_any_from_f64", "if"),)),
            "rt_any_stats_dump_action": ("i", "ii", (
                ("pa_any_from_f64", "if"),)),
        },
        "fallbacks": (
            "pa_any_from_f64", "pa_any_float_cache_shutdown",
            "pa_any_stats_dump", "pa_any_stats_init",
            "pa_nanbox_set_int_tag", "pa_nanbox_set_mode",
            "pa_any_arith_t", "pa_any_neg_t",
            "pa_any_big_binary_t", "pa_any_invert_t",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "agen_finish": {
        "source": SOURCE.with_name("agen_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_agen_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_agen_finish.py",
        "kernels": {
            "rt_agen_await_kind": ("i", "i", (
                ("pa_asyncgen_anext", "pp"), ("pa_asyncgen_asend", "ppi"),
                ("pa_asyncgen_aclose", "pp"), ("pa_asyncgen_athrow", "ppp"))),
            "rt_agen_default_flag": ("i", "i", (
                ("pa_asyncgen_anext_default", "ppii"),)),
        },
        "fallbacks": (
            "pa_asyncgen_aclose", "pa_asyncgen_anext", "pa_asyncgen_anext_default",
            "pa_asyncgen_asend", "pa_asyncgen_athrow",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "async_finish": {
        "source": SOURCE.with_name("async_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_async_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_async_finish.py",
        "kernels": {
            "rt_async_loop_timeout": ("i", "ii", (("pa_asyncio_run", "ip"),)),
            "rt_async_run_state_ok": ("i", "i", (("pa_asyncio_run", "ip"),)),
        },
        "fallbacks": ("pa_asyncio_run", "pa_coro_rethrow"),
        "uncataloged": {"pa_coro_rethrow": "vp"},
        "guards": {},
    },
    "task_finish": {
        "source": SOURCE.with_name("task_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_task_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_task_finish.py",
        "kernels": {
            "rt_task_result_kind": ("i", "i", (
                ("pa_asyncio_create_task", "ppi"),)),
            "rt_task_defer_kind": ("i", "i", (
                ("pa_asyncio_task_cancel", "ip"),)),
            "rt_task_kind_matches": ("i", "iii", (
                ("pa_asyncio_task_done", "ip"), ("pa_future_done", "ip"))),
            "rt_queue_full_check": ("i", "ii", (
                ("pa_queue_put", "ppi"), ("pa_queue_full", "ip"),
                ("pa_queue_put_nowait", "vpi"))),
            "rt_queue_empty_check": ("i", "i", (("pa_queue_empty", "ip"),)),
            "rt_sem_has_permit": ("i", "i", (("pa_sem_acquire", "pp"),)),
        },
        "fallbacks": (
            "pa_asyncio_create_task", "pa_asyncio_future_new",
            "pa_asyncio_task_cancel", "pa_asyncio_task_cancelled",
            "pa_asyncio_task_done", "pa_asyncio_task_exception",
            "pa_asyncio_task_result", "pa_call1", "pa_event_is_set",
            "pa_event_new", "pa_event_set", "pa_event_wait",
            "pa_future_add_callback", "pa_future_cancel", "pa_future_cancelled",
            "pa_future_done", "pa_future_exception", "pa_future_result",
            "pa_future_set_exception", "pa_future_set_exception_value",
            "pa_future_set_result", "pa_lock_acquire", "pa_lock_locked",
            "pa_lock_new", "pa_lock_release", "pa_queue_empty", "pa_queue_full",
            "pa_queue_get", "pa_queue_get_nowait", "pa_queue_join", "pa_queue_new",
            "pa_queue_put", "pa_queue_put_nowait", "pa_queue_qsize",
            "pa_queue_task_done", "pa_sem_acquire", "pa_sem_locked", "pa_sem_new",
            "pa_sem_release", "pa_taskgroup_add", "pa_taskgroup_cancel",
            "pa_taskgroup_exit", "pa_taskgroup_new",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "gen_finish": {
        "source": SOURCE.with_name("gen_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_gen_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_gen_finish.py",
        "kernels": {
            "rt_gen_magic": ("i", "i", (("pa_gen_new", "piiii"),)),
            "rt_gen_is_await_magic": ("i", "i", (
                ("pa_gen_send_opt", "ipip"), ("pa_gen_throw", "ipp"))),
            "rt_dynamic_scalar_action": ("i", "ii", (
                ("pa_dynamic_scalar", "iii"),)),
            "rt_next_default_none": ("i", "i", (("pa_next_default", "ipiii"),)),
        },
        "fallbacks": (
            "pa_builtin_iter", "pa_builtin_iter_list", "pa_check_seq_send",
            "pa_dynamic_scalar", "pa_exc_generator_error", "pa_exc_pep479",
            "pa_gen_close", "pa_gen_close_value", "pa_gen_finalize", "pa_gen_new",
            "pa_gen_next", "pa_gen_next_opt", "pa_gen_release_indirect",
            "pa_gen_release_report", "pa_gen_release_slots", "pa_gen_send",
            "pa_gen_send_opt", "pa_gen_throw", "pa_gen_throw_opt", "pa_next_default",
        ),
        "takeover": ("gen_destroy", "gen_run"),
        "uncataloged": {"pa_gen_new": "piiii", "pa_dynamic_scalar": "iii"},
        "guards": {},
    },
    "tempstack_finish": {
        "source": SOURCE.with_name("tempstack_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_tempstack_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_tempstack_finish.py",
        "kernels": {
            "rt_temp_cleanup_action": ("i", "ii", (("pa_rc_cleanup", "vi"),)),
            "rt_temp_take_scan": ("i", "qii", (("pa_rc_temp_take", "vp"),)),
        },
        "fallbacks": (
            "pa_rc_cleanup", "pa_rc_mark", "pa_rc_shutdown", "pa_rc_temp",
            "pa_rc_temp_take", "pa_rc_temp_unknown",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "weakref_finish": {
        "source": SOURCE.with_name("weakref_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_weakref_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_weakref_finish.py",
        "kernels": {
            "rt_weakref_matches": ("i", "iii", (("pa_weakref_count", "ii"),)),
            "rt_weakref_reuse_ok": ("i", "ii", (("pa_weakref_new", "iii"),)),
        },
        "fallbacks": (
            "pa_weakref_count", "pa_weakref_dtor_forward", "pa_weakref_enable",
            "pa_weakref_get", "pa_weakref_new", "pa_weakref_selftest",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "diag_finish": {
        "source": SOURCE.with_name("diag_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_diag_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_diag_finish.py",
        "kernels": {
            "rt_diag_alloc_skip": ("i", "iiii", (("pa_diag_rc_alloc", "vpii"),)),
        },
        "fallbacks": (
            "pa_diag_check_use", "pa_diag_rc_alloc", "pa_diag_rc_free",
            "pa_diag_rc_init", "pa_diag_snapshot", "pa_diag_temp",
            "pa_exc_trace_alloc", "pa_exc_trace_free", "pa_exc_trace_move",
        ),
        "uncataloged": {"pa_diag_rc_alloc": "vpii"},
        "guards": {},
    },
    "debug_finish": {
        "source": SOURCE.with_name("debug_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_debug_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_debug_finish.py",
        "kernels": {
            "rt_trace_commit_keep_all": ("i", "iii", (("pa_trace_commit", "vp"),)),
        },
        "fallbacks": (
            "pa_debug_lookup_pc", "pa_debug_register", "pa_print_traceback",
            "pa_trace_attach", "pa_trace_capture", "pa_trace_clone",
            "pa_trace_commit", "pa_trace_free", "pa_trace_print",
        ),
        "uncataloged": {"pa_trace_commit": "vp"},
        "guards": {},
    },
    "core_unknown_finish": {
        "source": SOURCE.with_name("core_unknown_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_core_unknown_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_core_unknown_finish.py",
        "kernels": {
            "rt_unknown_probe_ok": ("i", "i", (("pa_unknown_is_heap_slow", "ii"),)),
        },
        "fallbacks": (
            "pa_rc_dec_unknown", "pa_rc_inc_unknown", "pa_register_literals",
            "pa_tuple_inline_finish", "pa_unknown_is_heap_slow",
        ),
        "uncataloged": {"pa_unknown_is_heap_slow": "ii"},
        "guards": {},
    },
    "exc_finish": {
        "source": SOURCE.with_name("exc_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_exc_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_exc_finish.py",
        "kernels": {
            "rt_exc_cstr_eq": ("i", "pp", ()),
        },
        "fallbacks": (
            "pa_eh_enter", "pa_eh_leave", "pa_exc_accept", "pa_exc_accept_instance",
            "pa_exc_accept_value", "pa_exc_chain_injected", "pa_exc_clear",
            "pa_exc_ctx_load", "pa_exc_ctx_save", "pa_exc_depth",
            "pa_exc_detach_values", "pa_exc_done", "pa_exc_enter",
            "pa_exc_explicit_cause", "pa_exc_free_save_chain", "pa_exc_from_value",
            "pa_exc_is_registered", "pa_exc_leave", "pa_exc_mark_saved",
            "pa_exc_matches", "pa_exc_message", "pa_exc_prepare_reraise",
            "pa_exc_register", "pa_exc_reraise", "pa_exc_reraise_value_if",
            "pa_exc_shutdown", "pa_exc_take_value", "pa_exc_type_name",
            "pa_exc_unwind", "pa_exc_unwind_handled", "pa_exc_value_args",
            "pa_exc_value_cause", "pa_exc_value_context", "pa_exc_value_from_exc",
            "pa_exc_value_new", "pa_exc_value_new_args", "pa_exc_value_str",
            "pa_exc_value_suppressed", "pa_exc_value_type_name", "pa_frame_unwind",
            "pa_gen_release_handlers", "pa_handler_discard",
            "pa_handler_discard_record", "pa_handler_free", "pa_handler_leave",
            "pa_handler_push", "pa_handler_rearm", "pa_handler_suspend", "pa_raise",
            "pa_raise_args", "pa_raise_c", "pa_raise_instance",
            "pa_raise_instance_prep", "pa_raise_own", "pa_raise_prep",
            "pa_raise_value", "pa_raise_value_from", "pa_raise_value_from_prep",
            "pa_recursion_guard", "pa_reraise",
        ),
        "takeover": (
            "exc_clone", "exc_free", "exc_is_a", "exc_longjmp", "exc_new",
            "exc_parent", "exc_print_uncaught", "exc_value_destroy",
            "exc_value_gc_release", "current_exc", "current_exc_inst",
            "exc_save_top", "handler_top", "pa_eh_depth", "pa_exc_node_depth",
            "pa_frame_top", "pa_gen_owner", "pa_stack_floor", "pending_exc",
            "pending_exc_args",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "core_finish": {
        "source": SOURCE.with_name("core_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_core_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_core_finish.py",
        "kernels": {
            "rt_core_suffix_fits": ("i", "iiii", (
                ("pa_str_suffix_view", "ppii"),)),
        },
        "fallbacks": (
            "pa_gc_defer_free", "pa_gc_mark_active", "pa_gc_remote_collect_active",
            "pa_heap_drain_all", "pa_heap_per_m_mode", "pa_heap_route_free",
            "pa_import_module", "pa_list_inline8_alloc_fast", "pa_mstat_dump",
            "pa_rc_dtor_indirect", "pa_rc_dtor_instance", "pa_rc_owner_m",
            "pa_rc_release_indirect", "pa_rc_release_instance", "pa_rc_track",
            "pa_str_alloc_pool_fast", "pa_str_fast_mode_init", "pa_str_iadd_slot",
            "pa_str_slab_index", "pa_str_suffix_view",
        ),
        "takeover": (
            "dict_pool", "dict_pool_count", "dict_pool_put", "float_box_pool",
            "float_box_pool_count", "float_box_pool_put", "gc_conservative",
            "gc_conservative_count", "gc_defer_flush", "gc_globals",
            "gc_globals_cap", "gc_incr_mark_on", "gc_leaf_mode", "gc_need_check",
            "gc_n_globals", "gc_off_req", "gc_phase_dec", "gc_ready",
            "gc_stack_top", "gc_strategy_name", "gc_sweeping", "gc_thread_req",
            "gc_tracked_count", "gc_untracked_leaves", "gc_untracked_seen",
            "gc_work", "gc_work_len", "g_heaps", "idx_ctx_shared",
            "inst_pool_put", "leaf_index_shutdown", "list_inline4_pool_put",
            "list_inline_pool_put", "list_pool", "list_pool_count",
            "list_pool_put", "mstat_alloc_n", "mstat_cross_n", "mstat_free_n",
            "mstat_on", "mstat_slot", "pa_alloc_fast", "pa_cur_m",
            "pa_dyn_argbox", "pa_dyn_boxret", "pa_dyn_ret_f64",
            "pa_gc_incr_mark_fast", "pa_gc_phase_fast", "pa_heap_per_m_fast",
            "pa_list_inline4_pool", "pa_list_inline4_pool_count",
            "pa_list_inline_pool", "pa_list_inline_pool_count", "panic_c",
            "pa_rc_ops", "pa_rc_stats_on_fast", "pa_str_sso_fast",
            "pa_strvec_enabled", "pa_tuple_itup_pool", "pa_tuple_itup_pool_count",
            "pending_head", "pending_lock", "pending_unlock", "rc_alloc",
            "rc_alloc_ex", "rc_alloc_leaf", "rc_alloc_untracked",
            "rc_alloc_untracked_ex", "rc_fastpath_on", "rc_index",
            "rc_index_cap", "rc_index_del", "rc_index_del_leaf", "rc_index_fill",
            "rc_index_has", "rc_index_live", "rc_index_off", "rc_index_put",
            "rc_index_put_leaf", "rc_index_readonly", "rc_index_rehash",
            "rc_index_selftest", "rc_index_slot", "rc_link", "rc_page_shutdown",
            "rc_stats_dump", "RC_TOMB", "rc_unlink", "stat_gc_freed",
            "stat_gc_live", "stat_gc_major", "stat_gc_minor", "stat_gc_runs",
            "stat_rc_cleanup", "stat_rc_dec", "stat_rc_dec_unknown",
            "stat_rc_free", "stat_rc_inc", "stat_rc_inc_unknown", "stat_rc_temp",
            "stat_take_calls", "stat_take_steps", "str_alloc_raw",
            "str_alloc_raw_cap", "str_cp_index_free", "str_pool",
            "str_pool_count", "str_pool_put", "str_return_slot",
            "str_slab_shutdown", "str_sso_budget", "str_sso_free_fast",
            "tuple_itup_pool_put", "untracked_index_del",
        ),
        "uncataloged": {"pa_str_suffix_view": "ppii"},
        "guards": {},
    },
}
P2_ABI = {}
P2_SOURCES = {}
P2_BRIDGES = []
P2_ORACLES = {}
P2_FALLBACKS = []
P2_UNCATALOGED = {}
P2_GUARDS = {}
P2_PUBLICS = []
P2_TAKEOVER = []
for _p2_name, _p2 in P2_PACKAGES.items():
    P2_SOURCES[_p2["source"]] = {}
    P2_BRIDGES.append(_p2["bridge"])
    P2_ORACLES[_p2_name] = _p2["oracle"]
    P2_FALLBACKS.extend(_p2["fallbacks"])
    P2_UNCATALOGED.update(_p2["uncataloged"])
    P2_TAKEOVER.extend(_p2.get("takeover", ()))
    for _kernel, _entry in _p2["kernels"].items():
        if _kernel in P2_ABI:
            raise ValueError(f"duplicate P2 kernel: {_kernel}")
        P2_ABI[_kernel] = _entry
        _publics = _entry[2]
        P2_SOURCES[_p2["source"]][_kernel] = _publics[0][0] if _publics else None
        P2_PUBLICS.extend(p for p, _ in _publics)
    for _kernel, _guards in _p2["guards"].items():
        P2_GUARDS.setdefault(_kernel, set()).update(_guards)
P2_PUBLIC_ALIASES = set(P2_PUBLICS) | set(P2_FALLBACKS)
# Buffer helpers are only called from C, not directly from generated functions.
PROBE_ONLY_ALIASES = {"pa_i64_to_buf", "pa_u64_to_buf"}
# Lowering emits these integer min/max calls only at O2; O2 fusion emits concat_i64.
O2_ONLY_ALIASES = {"pa_list_min_i64", "pa_list_max_i64", "pa_str_concat_i64", "pa_i64_concat_str"}
# Additional private kernels share both existing method entry points.
SHARED_METHOD_KERNELS = ("rt_case", "rt_trim", "rt_replace", "rt_kmp", "rt_run_end")
METHOD_KERNELS = (*SHARED_METHOD_KERNELS, "rt_cp_index")
FALLBACKS = tuple(dict.fromkeys((
    "pa_bytes_method", "pa_str_method", "pa_str_concat", "pa_str_slice", "pa_bytes_slice",
    "pa_list_index", "pa_list_count", "pa_list_reversed",
    "pa_list_sum_i64", "pa_list_sum_f64", "pa_list_min_i64", "pa_list_max_i64",
    "pa_list_reverse", "pa_range_sum_f64",
    "pa_str_from_i64", "pa_str_from_u64", "pa_int_to_base", "pa_uint_to_base",
    *P2_FALLBACKS)))
POINTER_KERNELS = {k for k, (_, _, args) in TEXT_ABI.items() if "p" in args}
POINTER_KERNELS.update(k for k, (_, _, args) in CONTAINER_ABI.items() if "q" in args or "o" in args)
POINTER_KERNELS.update(k for k, (_, _, _, args) in REDUCE_ABI.items() if any(c in args for c in "qgm"))
POINTER_KERNELS.update(k for k, (_, args, _) in FORMAT_ABI.items() if any(c in args for c in "qgmw"))
POINTER_KERNELS.update(k for k, (_, args, _) in P2_ABI.items() if any(c in args for c in "pqwsogmxrz"))
SOURCES = {SOURCE: KERNELS, MATH_SOURCE: MATH_KERNELS,
           REDUCE_SOURCE: REDUCE_KERNELS}
SOURCES.update(P2_SOURCES)
WRAPPED = {**REDUCE_KERNELS}
for _kernel, _entry in P2_ABI.items():
    _publics = _entry[2]
    WRAPPED[_kernel] = _publics[0][0] if _publics else "pilot_json_escape_str"
GUARD = {"pa_stack_floor", "pa_recursion_guard"}
CALL_GUARDS = {**{name: {"pa_raise"} for name in POINTER_KERNELS},
               "rt_gcd": {"pa_panic_div0"},
               "rt_lcm": {"pa_panic_div0", "pa_panic_overflow"},
               "rt_range_contains": {"pa_panic_div0"},
               "rt_u64_dec": {"pa_raise", "pa_panic_div0"},
               "rt_u64_base": {"pa_raise", "pa_panic_div0"},
               "rt_round_mag": {"pa_panic_div0"}}
for _kernel, _guards in P2_GUARDS.items():
    CALL_GUARDS.setdefault(_kernel, set()).update(_guards)


def run(*args, data=None, runtime=None, env_extra=None):
    if runtime is None:
        runtime = REFERENCE
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYADAMAS_", "BOOTSTRAP_"))}
    env.update(LC_ALL="C", PYADAMAS_RT_O=str(runtime), PYADAMAS_NO_PROGCACHE="1")
    if env_extra:
        env.update(env_extra)
    return subprocess.run(args, cwd=ROOT, env=env, text=True, input=data,
                          stdout=subprocess.PIPE, check=True, timeout=60).stdout


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_contract():
    # Native math calls are described by the lowering table, not call.rt.
    native = ast.parse((ROOT / "src/lower/native.py").read_text())
    imports = next(ast.literal_eval(n.value) for n in native.body if isinstance(n, ast.AnnAssign)
                   and isinstance(n.target, ast.Name) and n.target.id == "MOD_FUNCS")
    classes = {"int": "i", "bool": "i", "float": "f"}
    rows = {}
    for source, kernels in SOURCES.items():
        if source is FORMAT_SOURCE or source in P2_SOURCES:
            continue
        for name, public in kernels.items():
            if name in TEXT_ABI:
                sig = TEXT_ABI[name][1]
                if public not in ("pa_str_eq", "pa_str_cmp", "str_cp_encode") and runtime_entry(public).signature != sig:
                    raise ValueError(f"unexpected text ABI for {public}")
            elif name in CONTAINER_ABI:
                sig = CONTAINER_ABI[name][1]
                if runtime_entry(public).signature != sig:
                    raise ValueError(f"unexpected container ABI for {public}")
            elif name in REDUCE_ABI:
                sig = REDUCE_ABI[name][1]
                if runtime_entry(public).signature != sig:
                    raise ValueError(f"unexpected reduction ABI for {public}")
            elif public.startswith("pa_math_"):
                member = public.removeprefix("pa_math_")
                prefix = f"math|{member}|{public}|"
                matches = [row.split("|") for row in imports if row.startswith(prefix)]
                if len(matches) != 1:
                    raise ValueError(f"missing or ambiguous math ABI for {public}")
                _, _, _, params, result, _ = matches[0]
                sig = classes[result] + "".join(classes[p] for p in params.split(","))
            elif public == "pa_pow_i64":
                sig = "iii"  # Backend machine call, checked by typed C probe and callers.
            else:
                sig = runtime_entry(public).signature
            if name in METHOD_KERNELS:
                if rows.get(public) != (sig[0], sig[1:]) or (
                        name in SHARED_METHOD_KERNELS and runtime_entry("pa_bytes_method").signature != sig):
                    raise ValueError(f"incompatible shared method ABI: {name}")
                continue
            if (name not in TEXT_ABI and name not in CONTAINER_ABI and name not in REDUCE_ABI
                    and sig not in ("ii", "iii", "ff", "if")) or public in rows:
                raise ValueError(f"duplicate or unexpected ABI for {public}: {sig}")
            rows[public] = (sig[0], sig[1:])
    for name, (_, _, publics) in FORMAT_ABI.items():
        for public, sig in publics:
            expected = FORMAT_UNCATALOGED.get(public)
            if expected is None:
                expected = runtime_entry(public).signature
            if expected != sig:
                raise ValueError(f"unexpected formatting ABI for {public}")
            if public in rows:
                raise ValueError(f"duplicate formatting ABI for {public}")
            rows[public] = (sig[0], sig[1:])
    p2_seen = {}
    for name, (_, _, publics) in P2_ABI.items():
        for public, sig in publics:
            expected = P2_UNCATALOGED.get(public)
            if expected is None:
                expected = runtime_entry(public).signature
            if expected != sig:
                raise ValueError(f"unexpected P2 ABI for {public}")
            if public in p2_seen:
                if p2_seen[public] != sig:
                    raise ValueError(f"incompatible P2 ABI for {public}")
                continue
            p2_seen[public] = sig
            if public in rows:
                if rows[public] == (sig[0], sig[1:]):
                    continue
                raise ValueError(f"duplicate P2 ABI for {public}")
            rows[public] = (sig[0], sig[1:])
    if runtime_entry("pa_bytes_concat").signature != "ppp":
        raise ValueError("unexpected bytes concat ABI")
    rows["pa_bytes_concat"] = ("p", "pp")
    # The catalog checker covers pa_*; the C probe checks str_cp_encode exactly.
    signatures.check_signatures(ROOT, {k: v for k, v in rows.items() if k.startswith("pa_")})
    signatures.check_selfhost_names(ROOT)
    for source, kernels in SOURCES.items():
        check_source(source.read_text(), rows, kernels)


def check_borrowed_bytes(f, params):
    if "w" in params and (params.count("w") != 1 or not params.endswith("wi")):
        raise ValueError("expected one output pointer followed by capacity")
    if "o" in params and (params.count("o") != 1 or not params.endswith("oi")):
        raise ValueError("expected one word output pointer followed by capacity")
    if "m" in params and params.count("m") != 1:
        raise ValueError("expected one read-write word pointer")
    if "x" in params and params.count("x") != 1:
        raise ValueError("expected one read-write u32 pointer")
    if "r" in params and params.count("r") != 1:
        raise ValueError("expected one read-write float pointer")
    stores = {node.targets[0] for node in ast.walk(f)
              if isinstance(node, ast.Assign) and len(node.targets) == 1}
    if "s" in params and (f.name != "rt_kmp" or params != "pipiisi"):
        raise ValueError("unexpected mutable scratch storage")
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "pqwsogmxrz"}
    writes = 0
    word_writes = 0
    for node in ast.walk(f):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            mode = pointers.get(node.value.id)
            if mode == "w":
                if node not in stores or isinstance(node.slice, ast.Slice):
                    raise ValueError("output bytes are write-only")
                writes += 1
            elif mode == "o":
                if node not in stores or isinstance(node.slice, ast.Slice):
                    raise ValueError("output words are write-only")
                word_writes += 1
            elif mode == "s":
                if isinstance(node.slice, ast.Slice) or (node not in stores and not isinstance(node.ctx, ast.Load)):
                    raise ValueError("scratch permits only indexed word loads and stores")
            elif mode in ("m", "x", "r"):
                if isinstance(node.slice, ast.Slice) or not isinstance(node.ctx, (ast.Load, ast.Store)):
                    raise ValueError("read-write words permit only indexed loads and stores")
            elif not isinstance(node.ctx, ast.Load):
                raise ValueError("borrowed bytes are read-only")
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Name) and child.id in pointers:
                if not isinstance(node, ast.Subscript) or node.value is not child:
                    raise ValueError("borrowed pointer escaped")
    if "w" in params and not writes:
        raise ValueError("missing output store")
    if "o" in params and not word_writes:
        raise ValueError("missing output store")


def check_source(source, rows, kernels=KERNELS):
    functions = ast.parse(source).body
    if [getattr(f, "name", None) for f in functions] != list(kernels):
        raise ValueError("unexpected module definition or initialization")
    types = {"i": "int", "f": "float", "u": "u64", "p": "ptr[u8]", "w": "ptr[u8]", "s": "ptr[int]",
             "q": "ptr[int]", "o": "ptr[int]", "g": "ptr[float]", "m": "ptr[int]",
             "x": "ptr[u32]", "r": "ptr[float]", "z": "ptr[u32]"}
    for f in functions:
        if f.name in TEXT_ABI:
            result, params = "i", TEXT_ABI[f.name][2]
        elif f.name in CONTAINER_ABI:
            result, params = "i", CONTAINER_ABI[f.name][2]
        elif f.name in REDUCE_ABI:
            result, params = REDUCE_ABI[f.name][2], REDUCE_ABI[f.name][3]
        elif f.name in FORMAT_ABI:
            result, params = FORMAT_ABI[f.name][0], FORMAT_ABI[f.name][1]
        elif f.name in P2_ABI:
            result, params = P2_ABI[f.name][0], P2_ABI[f.name][1]
        else:
            result, params = rows[kernels[f.name]]
            if f.name == "rt_fnv":
                if (result, params) != ("i", "ii"):
                    raise ValueError("invalid hash dispatch ABI")
                params = "pi"  # The C adapter converts kind/value to borrowed data/size.
        if (not isinstance(f, ast.FunctionDef) or f.decorator_list or not f.returns
                or ast.unparse(f.returns) != types[result] or any(isinstance(n, ast.Call) for n in ast.walk(f))):
            raise ValueError(f"not a scalar leaf: {f.name}")
        args = f.args
        if (args.defaults or args.vararg or args.kwarg or args.kwonlyargs or args.posonlyargs
                or len(args.args) != len(params)
                or any(not a.annotation or ast.unparse(a.annotation) != types[t]
                       for a, t in zip(args.args, params))):
            raise ValueError(f"unexpected scalar arguments: {f.name}")
        if any(c in params for c in "pqwsogmxrz"):
            check_borrowed_bytes(f, params)


def symbols(path, *flags):
    # nm -P prints one `archive[member]:` header line per archive member; drop it.
    lines = [line for line in run(tool("nm"), "-P", *flags, path).splitlines() if line.strip()]
    return [line.split() for line in lines if not line.rstrip().endswith(":")]


def one_symbol(rows, name, kinds):
    matches = [row for row in rows if row[0] == name]
    if len(matches) != 1 or matches[0][1] not in kinds:
        raise ValueError(f"missing, ambiguous or invalid symbol {name}")
    return matches[0][2]


def select_function(rows, name):
    pattern = re.compile(rf"pyadamas_fn_[0-9]+{re.escape(name)}_[0-9]+")
    matches = [row[0] for row in rows if pattern.fullmatch(row[0]) and row[1] in ("t", "T")]
    if len(matches) != 1:
        raise ValueError(f"expected one compiled function for {name}: {matches}")
    return matches[0]


def pointer_metadata(text, body):
    # ptr.load emits a null guard backed by immortal strings plus a GC scan mask.
    # Retain only the local literal pool and the referenced read-only mask.
    section = '\t.section .data.rel.ro,"aw",@progbits\n'
    if not text.startswith(section) or section not in text[len(section):]:
        raise ValueError("missing pointer guard literals")
    literals = section + text[len(section):].partition(section)[0]
    if any(not re.fullmatch(r"(?:[.]Lstr[0-9]+(?:_c)?:|\t[.](?:align|quad|long|ascii|byte) .+)", line)
           for line in literals[len(section):].splitlines() if line):
        raise ValueError("unexpected pointer literal data")
    masks = re.findall(r"([.]Lscanmask[0-9]+)\(%rip\)", body)
    if len(masks) > 1:
        raise ValueError("expected at most one pointer scan mask")
    if not masks:
        return literals
    label = masks[0]
    blocks = re.findall(rf"^{re.escape(label)}:\n((?:\t[.]quad 0x[0-9a-fA-F]+\n)+)\t[.]popsection$",
                        text, re.MULTILINE)
    if len(blocks) != 1:
        raise ValueError("invalid pointer scan mask")
    return literals + f".section .rodata\n.align 8\n{label}:\n{blocks[0]}"


def pointer_metadata_win64(text, body):
    # Win64 literal pool is the first `.section .rdata,"dr"` block; pointer scan
    # masks are emitted inline as `.section .rdata,"dr"` + `.align 8` + label +
    # quads + `.text` and are re-emitted after the pool.
    section = '\t.section .rdata,"dr"\n'
    if not text.startswith(section) or section not in text[len(section):]:
        raise ValueError("missing pointer guard literals")
    literals = section + text[len(section):].partition(section)[0]
    if any(not re.fullmatch(r"(?:[.]Lstr[0-9]+(?:_c)?:|\t[.](?:align|quad|long|ascii|byte) .+)", line)
           for line in literals[len(section):].splitlines() if line):
        raise ValueError("unexpected pointer literal data")
    masks = re.findall(r"([.]Lscanmask[0-9]+)\(%rip\)", body)
    if len(masks) > 1:
        raise ValueError("expected at most one pointer scan mask")
    if not masks:
        return literals
    label = masks[0]
    blocks = re.findall(rf"^{re.escape(label)}:\n((?:\t[.]quad 0x[0-9a-fA-F]+\n)+)\t[.]text$",
                        text, re.MULTILINE)
    if len(blocks) != 1:
        raise ValueError("invalid pointer scan mask")
    return literals + f'.section .rdata,"dr"\n.align 8\n{label}:\n{blocks[0]}'


def leaf_assembly_win64(text, symbol, name=None):
    # COFF has no .type/.size pair; functions are delimited by .seh_proc /
    # .seh_endproc (emitted for every generated function).
    begin = symbol + ":\n\t.seh_proc " + symbol + "\n"
    end = "\t.seh_endproc\n"
    if text.count(begin) != 1:
        raise ValueError(f"invalid COFF boundaries: {symbol}")
    idx = text.index(begin)
    stop = text.find(end, idx + len(begin))
    if stop < 0:
        raise ValueError(f"invalid COFF body: {symbol}")
    body = text[idx:stop + len(end)]
    for call in re.findall(r"^\s*callq?\s+([^\s]+)", body, re.MULTILINE):
        if call not in ({"pa_recursion_guard"} | CALL_GUARDS.get(name, set())):
            raise ValueError(f"not a leaf: {symbol} calls {call}")
    files = [line for line in text.splitlines() if line.startswith("\t.file ")]
    data = pointer_metadata_win64(text, body) if name in POINTER_KERNELS else ""
    return "\n".join([*files, data, "\t.text", "\t.p2align 5", body, ""])


def leaf_assembly(text, symbol, name=None):
    if TARGET == "win64":
        return leaf_assembly_win64(text, symbol, name)
    # Use the ELF type and size pair, not function numbering or debug comments.
    begin = f"\t.type {symbol}, @function\n"
    end = f"\t.size {symbol}, .-{symbol}\n"
    if text.count(begin) != 1 or text.count(end) != 1:
        raise ValueError(f"invalid ELF boundaries: {symbol}")
    body, separator, _ = text.partition(begin)[2].partition(end)
    if not separator or not body.startswith(symbol + ":\n") or "\t.type " in body:
        raise ValueError(f"invalid ELF body: {symbol}")
    for call in re.findall(r"^\s*callq?\s+([^\s]+)", body, re.MULTILINE):
        if call not in ({"pa_recursion_guard"} | CALL_GUARDS.get(name, set())):
            raise ValueError(f"not a leaf: {symbol} calls {call}")
    files = [line for line in text.splitlines() if line.startswith("\t.file ")]
    data = pointer_metadata(text, body) if name in POINTER_KERNELS else ""
    return "\n".join([*files, data, ".text", ".p2align 5", begin + body + end,
                       '.section .note.GNU-stack,"",@progbits', ""])


def check_dependencies(undefined, name=None):
    allowed = GUARD | CALL_GUARDS.get(name, set())
    if name in POINTER_KERNELS:
        allowed |= {"pa_frame_top", "_GLOBAL_OFFSET_TABLE_"}
        if TARGET == "win64":
            allowed.add("_tls_index")
    if TARGET == "win64":
        allowed |= {"_tls_index", "__chkstk"}
    if undefined - allowed:
        raise ValueError(f"unexpected leaf dependencies: {sorted(undefined - allowed)}")


def compile_leaves(work, source, kernels, exports):
    asm, obj = work / (source.stem + ".s"), work / (source.stem + ".o")
    run(*asm_command(source, asm))
    run(tool("cc"), "-c", asm, "-o", obj)
    rows = symbols(obj, "--defined-only")
    text = asm.read_text()
    for name, public in kernels.items():
        if public is not None and exports is not None:
            one_symbol(exports, public, ("T",))
        symbol = select_function(rows, name)
        leaf = work / (name + ".o")
        run(tool("cc"), "-c", "-x", "assembler", "-", "-o", leaf, data=leaf_assembly(text, symbol, name))
        check_dependencies({row[0] for row in symbols(leaf, "-u")}, name)
        target = public
        if name in WRAPPED:
            target = "kernel_" + name
        else:
            offset = one_symbol(symbols(leaf), symbol, ("t",))
            run(tool("objcopy"), "--add-symbol", f"pilot_{name}=.text:0x{offset},local,function", leaf)
        run(tool("objcopy"), "--redefine-sym", f"{symbol}={target}", "--globalize-symbol", target, leaf)
        yield leaf


# The 21 formerly dropped C units were retired from runtime/ and PYADAMAS_RT_PARTS.
DROPPED_UNITS = ()


def runtime_parts():
    text = (ROOT / "CMakeLists.txt").read_text(encoding="utf-8")
    match = re.search(r"set\(PYADAMAS_RT_PARTS ([^)]*)\)", text)
    if not match:
        raise ValueError("missing runtime parts list")
    return match.group(1).split()


def retire_renames(defined, closed):
    return sorted(name for name in defined if name in closed)


def retired_base(work, closed_publics, bridges, prefix="", bridge_defined=None):
    # Retire old C public implementations: rename them to private original_*
    # fallbacks in each unit object, and drop units whose bridges own every
    # global symbol. Candidate public symbols come only from bridges and open units.
    # COFF adds linker-generated `.refptr.<sym>` import pointers and section
    # symbols (`.text`, `.pdata`, ...) to nm output; only real globals count.
    if bridge_defined is None:
        bridge_defined = set()
        for obj in bridges:
            bridge_defined.update(
                row[0] for row in symbols(obj, "-g", "--defined-only")
                if len(row) >= 2 and row[1] in "TDBRVW" and not row[0].startswith("."))
    parts = runtime_parts()
    part_paths = []
    for part in parts:
        obj = NATIVE / f"rt_{prefix}{part}.o"
        if not obj.exists():
            raise ValueError(f"missing runtime object: {obj}")
        part_paths.append(obj)
    pjobs = min(sh_modules._mod_jobs(), max(1, len(part_paths)))
    if pjobs <= 1:
        part_rows = [symbols(obj, "-g", "--defined-only") for obj in part_paths]
    else:
        with ThreadPoolExecutor(max_workers=pjobs) as pool:
            part_rows = list(pool.map(lambda p: symbols(p, "-g", "--defined-only"), part_paths))
    objects = []
    renamed = set()
    for part, obj, rows in zip(parts, part_paths, part_rows):
        defined = [row[0] for row in rows
                   if len(row) >= 2 and row[1] in "TDBRVW" and not row[0].startswith(".")]
        if part in DROPPED_UNITS:
            missing = [name for name in defined
                       if name not in closed_publics and name not in bridge_defined]
            if missing:
                raise ValueError(f"bridge does not own retired {part} symbols: {missing}")
            continue
        overlap = [name for name in defined
                   if name not in closed_publics and name in bridge_defined]
        if overlap:
            raise ValueError(f"bridge and {part} both define: {overlap}")
        renames = retire_renames(defined, closed_publics)
        if not renames:
            objects.append(obj)
            continue
        out = work / f"retired_{part}.o"
        args = []
        for name in renames:
            args.extend(["--redefine-sym", f"{name}=original_{name}"])
        run(tool("objcopy"), *args, obj, out)
        renamed.update(renames)
        objects.append(out)
    return objects, renamed


def _rt_tool_version(name):
    try:
        return run(name, "--version").splitlines()[0]
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""


def _rt_leaf_cache_prefix(exports):
    h = hashlib.sha256()
    h.update(b"rt-leaf-cache-v1\0")
    h.update(f"target={TARGET}\0os={os.name}\0ref={int(exports is not None)}\0".encode())
    h.update(sh_modules._sha256_file(Path(__file__)).encode())
    h.update(sh_modules._sha256_file(Path(COMPILER)).encode())
    h.update(_rt_tool_version(tool("cc")).encode("utf-8", errors="replace"))
    if exports is not None and REFERENCE.is_file():
        h.update(sh_modules._sha256_file(REFERENCE).encode())
    return h.hexdigest()


_WIN64_C_CACHE = None


def _win64_c_compiler():
    global _WIN64_C_CACHE
    if _WIN64_C_CACHE is not None:
        return _WIN64_C_CACHE
    cc = tool("cc")
    extra = []
    if os.name != "nt":
        probe = subprocess.run(
            [cc, "-S", "-x", "c", "-o", "-", "-"],
            input="__thread int pa_probe; int get(void) { return pa_probe; }\n",
            text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
        if "emutls" in probe.stdout:
            # Older MinGW GCC emits __emutls_v.* instead of native PE TLS symbols.
            cc = "clang"
            extra = ["--target=x86_64-w64-windows-gnu", "-fno-emulated-tls",
                     "-Wno-ignored-attributes", "-Wno-unknown-attributes"]
    _WIN64_C_CACHE = (cc, extra)
    return _WIN64_C_CACHE


def _rt_bridge_cache_prefix(asan):
    h = hashlib.sha256()
    h.update(b"rt-bridge-cache-v1\0")
    h.update(f"target={TARGET}\0os={os.name}\0asan={int(asan)}\0".encode())
    h.update(sh_modules._sha256_file(Path(__file__)).encode())
    cc_name = _win64_c_compiler()[0] if TARGET == "win64" else "cc"
    h.update(_rt_tool_version(cc_name).encode("utf-8", errors="replace"))
    for hdir in (ROOT / "runtime", ROOT / "runtime/win_shim"):
        if hdir.is_dir():
            for hdr in sorted(hdir.glob("*.h")):
                h.update(hdr.name.encode())
                h.update(b"\0")
                h.update(sh_modules._sha256_file(hdr).encode())
    return h.hexdigest()


def _build_leaf_group(work, source, kernels, exports, cache_prefix):
    leaf_paths = [work / (name + ".o") for name in kernels]
    meta_path = work / (source.stem + ".leaf.json")
    key_obj = {
        "source": source.name,
        "source_sha256": sh_modules._sha256_file(source),
        "kernels": dict(kernels),
    }
    key = hashlib.sha256(cache_prefix.encode() + b"\0" + json.dumps(key_obj, sort_keys=True).encode()).hexdigest()
    if meta_path.is_file() and all(p.is_file() for p in leaf_paths):
        try:
            rec = json.loads(meta_path.read_text(encoding="utf-8"))
            hashes = rec.get("outputs", {})
            if rec.get("key") == key and all(hashes.get(p.name) == sh_modules._sha256_file(p) for p in leaf_paths):
                return leaf_paths, True
        except (OSError, ValueError, TypeError):
            pass
    built = list(compile_leaves(work, source, kernels, exports))
    outputs = {p.name: sh_modules._sha256_file(p) for p in built}
    sh_modules._write_json_atomic(meta_path, {"key": key, "outputs": outputs})
    return built, False


def _build_bridge_one(work, source, asan, cache_prefix):
    obj = work / (source.stem + ".o")
    meta_path = work / (source.stem + ".bridge.json")
    if TARGET == "win64":
        cc, extra_flags = _win64_c_compiler()
        cflags = ["-std=gnu11", "-Iruntime", "-Iruntime/win_shim", "-O2",
                  "-fno-optimize-sibling-calls", "-mstackrealign", *extra_flags]
    else:
        cc = "cc"
        # Keep bridge imports independent of distro default -D_FORTIFY_SOURCE (e.g. Ubuntu __*_chk).
        cflags = ["-std=gnu11", "-Iruntime", "-fno-optimize-sibling-calls", "-U_FORTIFY_SOURCE", "-D_FORTIFY_SOURCE=0"]
        if asan:
            cflags.extend(["-O1", "-g", "-fsanitize=address", "-fno-omit-frame-pointer",
                           "-mstackrealign", "-Wno-clobbered"])
        else:
            cflags.append("-O2")
    # Reproducible bridges: never embed the build checkout path in objects.
    cflags.extend([f"-ffile-prefix-map={ROOT}=.", f"-fmacro-prefix-map={ROOT}=.",
                   f"-fdebug-prefix-map={ROOT}=."])
    key_obj = {
        "source": source.name,
        "source_sha256": sh_modules._sha256_file(source),
        "cflags": cflags,
    }
    key = hashlib.sha256(cache_prefix.encode() + b"\0" + json.dumps(key_obj, sort_keys=True).encode()).hexdigest()
    if meta_path.is_file() and obj.is_file():
        try:
            rec = json.loads(meta_path.read_text(encoding="utf-8"))
            if rec.get("key") == key and rec.get("sha256") == sh_modules._sha256_file(obj):
                return obj, True
        except (OSError, ValueError, TypeError):
            pass
    staged = work / (source.stem + ".o.tmp")
    run(cc, *cflags, "-c", source, "-o", staged)
    os.replace(staged, obj)
    sh_modules._write_json_atomic(meta_path, {"key": key, "sha256": sh_modules._sha256_file(obj)})
    return obj, False


def build(work, *, use_reference=True, prefix="", asan=False):
    exports = symbols(REFERENCE, "-g", "--defined-only") if use_reference else None
    t_leaves = time.monotonic()
    leaf_prefix = _rt_leaf_cache_prefix(exports)
    leaf_items = list(SOURCES.items())
    jobs = min(sh_modules._mod_jobs(), max(1, len(leaf_items)))
    if jobs <= 1:
        leaf_results = [_build_leaf_group(work, src, kernels, exports, leaf_prefix)
                        for src, kernels in leaf_items]
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futs = [pool.submit(_build_leaf_group, work, src, kernels, exports, leaf_prefix)
                    for src, kernels in leaf_items]
            leaf_results = [f.result() for f in futs]
    leaves = []
    leaf_hits = 0
    for (source, kernels), (built, hit) in zip(leaf_items, leaf_results):
        leaves.extend(built)
        if hit:
            leaf_hits += 1
    aliases = {}
    for source, kernels in leaf_items:
        if source is FORMAT_SOURCE or source in P2_SOURCES:
            continue
        aliases.update({public: "pilot_" + name for name, public in kernels.items() if name not in METHOD_KERNELS})
    print(f"runtime leaves: {leaf_hits}/{len(leaf_items)} cached, {len(leaf_items) - leaf_hits} built in {time.monotonic() - t_leaves:.2f}s (jobs={jobs})",
          flush=True)
    for public in dict.fromkeys((*P2_PUBLICS, *P2_FALLBACKS)):
        if exports is not None:
            one_symbol(exports, public, ("T",))
        if public not in aliases:
            aliases[public] = "pilot_" + public
    for public in dict.fromkeys(P2_TAKEOVER):
        if exports is not None:
            one_symbol(exports, public, ("T", "D", "B", "R"))
        if public in aliases:
            raise ValueError(f"takeover symbol is also aliased: {public}")
    bridge = work / "bridge.o"
    trampolines = (ROOT / "bootstrap/runtime_selfhost_functools_finish.c",)
    bridge_sources = (REDUCE_BRIDGE, *P2_BRIDGES, *trampolines)
    t_bridges = time.monotonic()
    bridge_prefix = _rt_bridge_cache_prefix(asan)
    bjobs = min(sh_modules._mod_jobs(), max(1, len(bridge_sources)))
    if bjobs <= 1:
        bridge_results = [_build_bridge_one(work, src, asan, bridge_prefix) for src in bridge_sources]
    else:
        with ThreadPoolExecutor(max_workers=bjobs) as pool:
            futs = [pool.submit(_build_bridge_one, work, src, asan, bridge_prefix) for src in bridge_sources]
            bridge_results = [f.result() for f in futs]
    adapters = [obj for obj, _ in bridge_results]
    bridge_hits = sum(1 for _, hit in bridge_results if hit)
    print(f"runtime bridges: {bridge_hits}/{len(bridge_sources)} cached, {len(bridge_sources) - bridge_hits} built in {time.monotonic() - t_bridges:.2f}s (jobs={bjobs})",
          flush=True)
    if TARGET == "win64":
        # GNU ld -r corrupts PE/COFF .pdata/.xdata entries across multiple inputs,
        # breaking SEH stack unwinding; keep adapter objects separate in the archive.
        bridge_objs = adapters
    else:
        run(tool("ld"), "-r", "-o", bridge, *adapters)
        bridge_objs = [bridge]
    if bjobs <= 1 or len(bridge_objs) <= 1:
        bridge_sym_rows = [symbols(obj) for obj in bridge_objs]
    else:
        with ThreadPoolExecutor(max_workers=bjobs) as pool:
            bridge_sym_rows = list(pool.map(symbols, bridge_objs))
    bridge_defined = set()
    imports = set()
    orig_refs = set()
    for rows in bridge_sym_rows:
        for row in rows:
            if len(row) < 2:
                continue
            name, kind = row[0], row[1]
            if kind == "U":
                imports.add(name)
                if name.startswith("original_"):
                    orig_refs.add(name.removeprefix("original_"))
            elif kind in "TDBRVW" and not name.startswith("."):
                bridge_defined.add(name)
    required = {"pa_rc_inc"} | {"kernel_" + name for name in WRAPPED}
    required.update({"pa_rc_atomic_enabled", "pa_rc_dec_slow", "pa_rc_inc_slow",
                     "pa_rc_dec",
                     "pa_gc_write_barrier",
                     "pa_gen_slot_release",
                     "_setjmp",
                     "exit",
                     "pa_gc_unref_child", "strrchr",
                     "strcmp", "vsnprintf",
                     "atexit", "pa_gc_add_roots", "pa_mt_concurrent_mode",
                     "pthread_mutex_lock", "pthread_mutex_unlock",
                     "_Unwind_Backtrace", "_Unwind_GetCFA",
                     "_Unwind_GetIP", "__isoc23_strtoll", "dladdr",
                     "gc_write_barrier", "pa_rc_mode_refresh",
                     "strtol",
                     "_longjmp", "abort",
                     "chan_destroy",
                     "gc_alloc_black", "gc_collect",
                     "gc_incr_step", "gc_mark", "gc_pend_add",
                     "getrlimit", "pa_eh_current", "pa_eh_done",
                     "pa_eh_mark_payload", "pa_eh_throw",
                     "pa_vt_gc_preempt_enabled",
                     "popen_destroy", "proc_destroy",
                     "vt_destroy"})
    allowed = required | {"pa_any_stats_on", "pa_nanbox_on", "pa_rc_temp", "pa_rc_temp_take",
                          "pa_list_new", "list_destroy",
                          "memcpy", "memmove", "memcmp", "memset", "malloc", "calloc", "realloc", "free", "getenv",
                          "pthread_mutex_init", "pthread_mutexattr_destroy",
                          "pthread_mutexattr_init", "pthread_mutexattr_settype", "pthread_once",
                          "poll",
                          "closedir", "fclose", "fopen", "fread", "fseek", "ftell", "mkdir",
                          "opendir", "readdir", "stat", "fflush", "fputc", "printf", "putc",
                          "access", "chdir", "chmod", "close", "dup", "environ", "geteuid",
                          "getppid", "getuid", "lseek", "lstat", "open", "read", "rename",
                          "rmdir", "setenv", "statvfs", "sysconf", "system", "umask",
                          "uname", "unlink", "unsetenv", "write", "fdopen",
                          "fgetc", "fileno", "fseeko", "fstat", "ftello", "ftruncate",
                          "iconv", "iconv_close", "iconv_open", "isatty", "setvbuf", "stdin",
                          "frexp", "ldexp", "qsort", "clock_gettime", "getpid",
                          "ceil", "cos", "exp", "log", "pow", "sqrt", "strftime",
                          "floor", "trunc", "fmod", "copysign", "nextafter", "nearbyint", "modf",
                          "fma", "remainder", "hypot",
                          "strncmp", "strtod", "memchr", "memmem", "strchr", "strpbrk",
                          "snprintf", "strlen", "fputs", "fwrite", "fprintf", "stdout", "stderr", "__stack_chk_fail",
                          "getcwd", "realpath", "strerror", "__errno_location",
                          "time", "localtime_r", "gmtime_r", "strptime", "strftime",
                          "mktime", "nanosleep",
                          "sin", "tan", "log2", "log10", "atan2", "acos", "asin", "atan",
                          "acosh", "asinh", "atanh", "cbrt", "cosh", "sinh", "tanh",
                          "exp2", "expm1", "log1p", "erf", "erfc", "tgamma", "lgamma",
                          "__divmodti4", "__floattidf",
                          "__cpu_indicator_init", "__cpu_model", "aligned_alloc", "madvise",
                          "_GLOBAL_OFFSET_TABLE_"} | set(sh_modules.ALL_MODULE_EXPORTS) | {"pa_pow_i64", "pa_has_del_classes", "pa_in_user_del", "pa_lang_gaps_rt"} | {
        "original_" + p for p in FALLBACKS}
    # The SysV import whitelist is glibc-specific; Win64 validates the whole
    # archive's import/export closure in check_win64_archive() instead.
    if TARGET != "win64":
        extra = {s for s in (imports - allowed)
                 if not (asan and (s.startswith("__asan_") or s.startswith("__sanitizer_")))}
        if required - imports or extra:
            raise ValueError(f"unexpected bridge dependencies: missing={sorted(required - imports)} "
                             f"extra={sorted(extra)}")
    base_objects, renamed = retired_base(work, set(aliases), bridge_objs, prefix=prefix,
                                         bridge_defined=bridge_defined)
    if orig_refs - renamed:
        raise ValueError(f"unresolved fallback implementations: {sorted(orig_refs - renamed)}")
    modules = sh_modules.build_modules(work, COMPILER, run, symbols, win64=(TARGET == "win64"), tool_fn=tool)
    if TARGET == "win64":
        candidate = work / "rt_win64_full.a"
        # Deterministic `ar rcsD`: fixed member order/mtime/owner; start clean so
        # stale members from an earlier build cannot linger.
        candidate.unlink(missing_ok=True)
        run(tool("ar"), "rcsD", candidate, *base_objects, *win64_extra_objects(),
            *bridge_objs, *leaves, *modules)
    else:
        candidate = work / "rt.o"
        run("ld", "-r", "-o", candidate, *base_objects, bridge, *leaves, *modules)
    private = ["kernel_" + name for name in sorted(WRAPPED)]
    private.extend("pilot_" + name for name in sorted(WRAPPED)
                   if name not in METHOD_KERNELS and name not in FORMAT_ABI and name not in P2_ABI)
    private.append("pa_call_fn1")
    private.append("pa_call_fn2")
    private.append("pa_call_fn3")
    private.append("dict_set_slow")
    private.append("dict_try_get_slow")
    private.append("dict_bump_slow")
    private.append("list_copy_range_slow")
    private.append("list_new_slow")
    private.append("list_destroy_slow")
    private.append("list_sort_slow")
    private.append("pa_str_join_fast")
    private.extend(("pa_any_arith_t_v", "pa_any_neg_t_v",
                    "pa_any_big_binary_t_v", "pa_any_invert_t_v"))
    private.append("pilot_big_divmod_multi")
    private.append("pilot_class_name_by_cid")
    private.extend("pilot_" + public for public in dict.fromkeys((*P2_PUBLICS, *P2_FALLBACKS))
                   if aliases.get(public) == "pilot_" + public)
    private.extend("original_" + p for p in sorted(renamed))
    private.extend(row[0] for obj in bridge_objs
                   for row in symbols(obj, "-g", "--defined-only")
                   if row[0].startswith("original_"))
    if TARGET != "win64":
        # The SysV build merges every member into one rt.o first, so internal
        # symbols can be localized after the merge. Archive members stay
        # separate objects, and kernel_*/original_*/pa_call_fn* are referenced
        # across members, so the Win64 archive keeps them global.
        run(tool("objcopy"), *(f"--localize-symbol={s}" for s in private), candidate)
    cand_rows = symbols(candidate)
    cand_def = [row for row in cand_rows if len(row) >= 2 and row[1] != "U"]
    if TARGET == "win64":
        check_win64_archive(candidate, rows=cand_rows)
    if exports is not None:
        if sorted(r[:2] for r in exports) != sorted(r[:2] for r in symbols(candidate, "-g", "--defined-only")):
            raise ValueError("public runtime exports changed")
        if sorted(symbols(REFERENCE, "-u")) != sorted(symbols(candidate, "-u")):
            raise ValueError("runtime imports changed")
    check_binding(candidate, aliases, rows=cand_def)
    cand_exports = {row[0]: row[1] for row in cand_def
                    if row[1] in "TDBRVW" and not row[0].startswith(".")}
    private_set = set(private)
    missing_mods = [s for s in sh_modules.ALL_MODULE_EXPORTS if s not in private_set and cand_exports.get(s) != "T"]
    if missing_mods:
        raise ValueError(f"missing selfhost module exports: {missing_mods}")
    return candidate, aliases


def check_binding(path, aliases, rows=None):
    if rows is None:
        rows = symbols(path, "--defined-only")
    # In the Win64 archive, C-bridge aliases (pilot_<kernel> via __attribute__((alias)))
    # stay global across members; SysV localizes them after the single-object merge.
    kinds = ("t", "T") if TARGET == "win64" else ("t",)
    for public, marker in aliases.items():
        if one_symbol(rows, public, ("T",)) != one_symbol(rows, marker, kinds):
            raise ValueError(f"candidate not bound: {public}")


WIN64_EXTRA_OBJECTS = ("rt_win32_init.o", "rt_win_abi.o", "win_shim.o", "posix_compat.o")


def win64_extra_objects():
    # Win64-only C units (CRT init, legacy ABI bridge, POSIX shims) live next
    # to the rt_<part>.o objects in the build directory.
    objects = []
    for name in WIN64_EXTRA_OBJECTS:
        path = NATIVE / name
        if not path.exists():
            raise ValueError(f"missing Win64 runtime object: {path}")
        objects.append(path)
    return objects


def check_win64_archive(path, rows=None):
    # Win64 contract (mirrors the SysV REFERENCE export/import check): every
    # snapshot export is defined, and every undefined symbol is either defined
    # in the archive or in the accepted external import snapshot (msvcrt/ucrt,
    # winpthreads, ws2_32/advapi32/kernel32, libgcc).
    if rows is not None:
        defined = {row[0] for row in rows if len(row) >= 2 and row[1] != "U"}
        exports = {row[0] for row in rows
                   if len(row) >= 2 and row[1] in "TDBRVW" and not row[0].startswith(".refptr.")}
        undef = {row[0] for row in rows if len(row) >= 2 and row[1] == "U"}
    else:
        defined = {row[0] for row in symbols(path, "--defined-only") if len(row) >= 2}
        exports = {row[0] for row in symbols(path, "-g", "--defined-only")
                   if len(row) >= 2 and row[1] in "TDBRVW" and not row[0].startswith(".refptr.")}
        undef = {row[0] for row in symbols(path, "-u")}
    snapshot = set((ROOT / "bootstrap/win64_rt_exports.txt").read_text(encoding="utf-8").split())
    absent = sorted(snapshot - exports)
    if absent:
        raise ValueError(f"missing Win64 runtime exports: {absent}")
    allowed = set((ROOT / "bootstrap/win64_rt_imports.txt").read_text(encoding="utf-8").split())
    unexpected = sorted(s for s in undef - defined if s not in allowed)
    if unexpected:
        raise ValueError(f"unexpected Win64 runtime imports: {unexpected}")


def test_values():
    values = {-(1 << 63), (1 << 63) - 1, 0}
    for shift in range(63):
        for delta in (-1, 0, 1):
            n = (1 << shift) + delta
            values.update((n, -n))
    rng = random.Random(0xADAA)
    values.update(rng.randrange(-(1 << 63), 1 << 63) for _ in range(1024))
    return sorted(values)


def test_pairs():
    values = test_values()
    edges = [-(1 << 63), -(1 << 63) + 1, -65536, -7, -2, -1, 0, 1, 2, 3, 63, 64, 65535, (1 << 63) - 1]
    rng = random.Random(0xC0DE)
    others = values.copy()
    rng.shuffle(others)
    return sorted(set(zip(values, others)) | {(a, b) for a in edges for b in edges})


def signed(word):
    return (word + (1 << 63)) % (1 << 64) - (1 << 63)


def expected(pairs):
    lines = []
    for a, b in pairs:
        # Match the native word contract, not Python arbitrary precision or negative powers.
        power = 0 if b < 0 else pow(a, b, 1 << 64)
        row = (a.bit_length(), a.bit_count(), abs(a), power, math.gcd(a, b), math.lcm(a, b))
        lines.append(" ".join(str(signed(n)) for n in row))
    return "\n".join(lines) + "\n"


def literal(n):
    return str(n) if n != -(1 << 63) else "-9223372036854775807 - 1"


def probe_vectors(pairs):
    # Supply binary64 words directly, including signed zeros, subnormals and NaN payloads.
    edges = [0, 1, 0x000fffffffffffff, 0x0010000000000000, 0x3ff0000000000000,
             0x7fefffffffffffff, 0x7ff0000000000000, 0x7ff8000000000001, 0x7ff0000000000001]
    words = [word | sign for word in edges for sign in (0, 1 << 63)]
    limits = list(range(68)) + [(1 << 63) - 1]
    for root in (10, 255, 65536, 3037000499):
        limits.extend([root * root + delta for delta in (-1, 0, 1)])
    rng = random.Random(0xA61)
    inputs, outputs = [], []
    for i, ((a, b), row) in enumerate(zip(pairs, expected(pairs).splitlines(), strict=True)):
        n = limits[i] if i < len(limits) else rng.getrandbits(63)
        word = words[i] if i < len(words) else rng.getrandbits(64)
        x = struct.unpack(">d", word.to_bytes(8, "big"))[0]
        inputs.append(f"{a} {b} {n} {word:016x}\n")
        fact = signed(math.factorial(n)) if n < 66 else 0
        flags = f"{int(math.isnan(x))} {int(math.isinf(x))} {int(math.isfinite(x))}"
        deg = struct.pack(">d", math.degrees(x)).hex()
        rad = struct.pack(">d", math.radians(x)).hex()
        outputs.append(f"{row} {fact} {math.isqrt(n)} {flags} {deg} {rad}\n")
    return "".join(inputs), "".join(outputs)


def verify_calls(exe, aliases, candidate, *, probe=False, opt=None):
    if candidate:
        check_binding(exe, aliases)
    elif any(row[0] in aliases.values() for row in symbols(exe)):
        raise ValueError("reference unexpectedly bound to the pilot")
    # Only count the direct consumer, never an unrelated call inside rt.o.
    code = run("objdump", "-d", exe)
    callers = {name: set() for name in aliases}
    callers["pa_chr"] = set()
    kernels = {("kernel_" + name, public) for name, public in WRAPPED.items()
               if name not in FORMAT_ABI and name not in P2_ABI} if candidate else set()
    loose_kernels = {"kernel_" + name for name in P2_ABI} if candidate else set()
    if candidate:
        kernels.add(("kernel_rt_concat", "pa_bytes_concat"))
        kernels.update(("kernel_" + name, "pa_bytes_method") for name in SHARED_METHOD_KERNELS)
        # The long search and tokenization leaves are shared via private C helpers.
        for name, helper in (("rt_kmp", "match_range"), ("rt_run_end", "split_parts")):
            for owner in ("pa_str_method", "pa_bytes_method"):
                kernels.discard(("kernel_" + name, owner))
                kernels.add((helper, owner))
            kernels.add(("kernel_" + name, helper))
        kernels.update({("join_parts", "pa_str_method"), ("join_parts", "pa_bytes_method"),
                        ("replace_long", "pa_str_method"), ("replace_long", "pa_bytes_method"),
                        ("match_range", "split_parts"), ("match_range", "replace_long"),
                        ("kernel_rt_match", "match_range"), ("kernel_rt_concat", "append_pair"),
                        ("append_pair", "join_parts"), ("append_pair", "replace_long")})
    origin = ""
    for line in code.splitlines():
        if line.endswith(">:"):
            origin = line.partition("<")[2][:-2]
        elif "call" in line:
            match = re.search(r"\bcallq?\s+[0-9a-f]+ <(\w+)>", line)
            if match and match[1] in callers:
                callers[match[1]].add(origin)
            if match:
                kernels.discard((match[1], origin))
                loose_kernels.discard(match[1])
    if kernels or loose_kernels:
        raise ValueError(f"missing calls from C boundary to kernels: {kernels or loose_kernels}")
    for public in aliases:
        if public in P2_PUBLIC_ALIASES:
            continue
        if not probe and (public in PROBE_ONLY_ALIASES or (opt == "-O0" and public in O2_ONLY_ALIASES)):
            continue
        names = callers[public]
        direct = "main" in names if probe else any(n.startswith("pyadamas_fn_") for n in names)
        if not probe and public == "str_cp_encode":
            direct = "pa_cp_str" in names and any(n.startswith("pyadamas_fn_") for n in callers["pa_chr"])
        if not direct:
            raise ValueError(f"no direct call to {public} in {exe.name}")
    return {n for n in callers["pa_pow_i64"] if n != "main"}


def string_hash(data):
    # Independent unsigned oracle for the runtime dictionary hash, not Python hash().
    mask = (1 << 64) - 1
    h = 1469598103934665603
    for byte in data:
        h = ((h ^ byte) * 1099511628211) & mask
    h = ((h ^ (h >> 30)) * 0xbf58476d1ce4e5b9) & mask
    h = ((h ^ (h >> 27)) * 0x94d049bb133111eb) & mask
    return signed(h ^ (h >> 31)) or 1


def hash_vectors():
    page = os.sysconf("SC_PAGE_SIZE")
    source = bytes((i * 197 + 13) & 255 for i in range(page))
    lengths = [*range(258), 511, 512, 513, page - 1, page]
    inputs, outputs = [], []
    for size in lengths:
        for edge in (0, 1):
            start = page - size if edge else 0
            inputs.append(f"{size} {edge}\n")
            outputs.append(f"{string_hash(source[start:start + size])}\n")
    return "".join(inputs), "".join(outputs)


def text_vectors():
    page = os.sysconf("SC_PAGE_SIZE")
    source = bytes(((i % 8) * 43) & 255 for i in range(page))
    inputs, outputs = [], []
    for n in (0, 1, 2, 3, 7, 8, 9, 15, 16, 31, 32, 33, 65, 257, page):
        for m in (0, 1, 2, 7, 8, 9, 32, 33, 256, n):
            for edge in range(4):
                a = source[page - n:] if edge & 1 else source[:n]
                b = source[page - m:] if edge & 2 else source[:m]
                for lo, hi in ((0, n), (-9, -1), (2, n + 1), (n + 1, n), (-n - 1, -n - 2)):
                    inputs.append(f"{n} {m} {edge} {lo} {hi}\n")
                    row = (a == b, (a > b) - (a < b), a.find(b, lo, hi), a.rfind(b, lo, hi),
                           a.startswith(b), a.endswith(b), a.count(b, lo, hi), a.isascii())
                    outputs.append(" ".join(str(int(v)) for v in row) + "\n")
    return "".join(inputs), "".join(outputs)


def verify_writers(work, candidate):
    # Keep private entry points out of the published symbol table.
    probe_obj = work / "writers.o"
    exe = work / "writers"
    writers = ["kernel_" + k for k, (_, _, args) in TEXT_ABI.items() if "w" in args]
    writers.extend(("kernel_rt_trim", "kernel_rt_kmp", "kernel_rt_run_end"))
    writers.extend("kernel_" + name for name in CONTAINER_ABI)
    writers.extend("kernel_" + name for name in REDUCE_ABI)
    writers.extend("kernel_" + name for name in FORMAT_ABI)
    run("objcopy", *("--globalize-symbol=" + k for k in writers), candidate, probe_obj)
    run("cc", "-std=gnu11", "bootstrap/runtime_selfhost_write_probe.c", probe_obj,
        "-lm", "-pthread", "-ldl", "-o", exe)
    return int(run(exe))


def verify(work, candidate, aliases):
    writer_cases = verify_writers(work, candidate)
    slices = ROOT / "bootstrap/runtime_selfhost_slices.py"
    slice_oracle = run(sys.executable, "-B", slices)
    if not slice_oracle:
        raise ValueError("empty slice oracle")
    replacements = ROOT / "bootstrap/runtime_selfhost_replace.py"
    replace_oracle = run(sys.executable, "-B", replacements)
    if not replace_oracle:
        raise ValueError("empty replace oracle")
    sequences = ROOT / "bootstrap/runtime_selfhost_sequences.py"
    sequence_oracle = run(sys.executable, "-B", sequences)
    if not sequence_oracle:
        raise ValueError("empty sequence oracle")
    containers = ROOT / "bootstrap/runtime_selfhost_containers.py"
    container_oracle = run(sys.executable, "-B", containers)
    if not container_oracle:
        raise ValueError("empty container oracle")
    reductions = ROOT / "bootstrap/runtime_selfhost_reductions.py"
    reduction_oracle = run(sys.executable, "-B", reductions)
    if not reduction_oracle:
        raise ValueError("empty reduction oracle")
    formatting = ROOT / "bootstrap/runtime_selfhost_formatting.py"
    formatting_oracle = run(sys.executable, "-B", formatting)
    if not formatting_oracle:
        raise ValueError("empty formatting oracle")
    package_oracles = {}
    for pkg_name, oracle_path in sorted(P2_ORACLES.items()):
        want = run(sys.executable, "-B", oracle_path)
        if not want:
            raise ValueError(f"empty {pkg_name} oracle")
        package_oracles[pkg_name] = (oracle_path, want)
    values = test_pairs()
    stdin, oracle = probe_vectors(values)
    hash_input, hash_oracle = hash_vectors()
    text_input, text_oracle = text_vectors()
    unicode_bytes = work / "unicode.bin"
    with unicode_bytes.open("wb") as stream:
        for start in range(0, 0x110000, 4096):
            stream.write("".join(chr(i) for i in range(start, start + 4096)
                                 if not 0xd800 <= i <= 0xdfff).encode("utf-8"))
    examples = [(0, 0), (-1, 63), (255, 8), (-65536, 3), (-(1 << 63), 2),
                ((1 << 63) - 1, 7), (12, -3), (-(1 << 63), -1), (36, 48)]
    caller = work / "caller.py"
    lines = (ROOT / "bootstrap/runtime_selfhost_calls.py").read_text().splitlines()
    lines += ["", "", "def show(value: int, other: int) -> None:",
             "    print(value.bit_length(), value.bit_count(), abs(value), value ** other, "
             "math.gcd(value, other), math.lcm(value, other))", "", ""]
    for a, b in examples:
        lines.append(f"show({literal(a)}, {literal(b)})")
    lines.extend(["check_hash()", "check_text()", "check_transforms()", "check_containers()",
                  "check_reductions()", "check_formatting()", "check_math()"])
    caller.write_text("\n".join(lines) + "\n")
    reference_power_calls = set()
    native_outputs = {}
    for label, runtime in (("reference", REFERENCE), ("candidate", candidate)):
        exe = work / label
        run("cc", "-std=gnu11", "-Iruntime", "bootstrap/runtime_selfhost_probe.c", runtime,
            "-lm", "-pthread", "-ldl", "-o", exe)
        internal = verify_calls(exe, aliases, runtime == candidate, probe=True)
        if runtime == REFERENCE:
            reference_power_calls = internal
        elif {n.removeprefix("pilot_") for n in internal
              if not n.startswith("original_")} != reference_power_calls:
            raise ValueError(
                f"internal C calls to pa_pow_i64 changed target: "
                f"ref={sorted(reference_power_calls)} cand={sorted(internal)}")
        if run(exe, "--hash", data=hash_input) != hash_oracle:
            raise ValueError(f"{label}: guarded byte hash mismatch")
        text_result = run(exe, "--text", unicode_bytes, data=text_input)
        if text_result != text_oracle:
            for i, (got, want) in enumerate(zip(text_result.splitlines(), text_oracle.splitlines(), strict=True)):
                if got != want:
                    raise ValueError(f"{label} text row {i}: {got!r} != {want!r}")
            raise ValueError(f"{label}: text output format mismatch")
        actual = run(exe, data=stdin, env_extra={"PYADAMAS_AVX2": "0"})
        if actual != oracle:
            for i, (got, want) in enumerate(zip(actual.splitlines(), oracle.splitlines(), strict=True)):
                if got != want:
                    raise ValueError(f"{label} ABI row {i}: {got!r} != {want!r}")
            raise ValueError(f"{label}: ABI output format mismatch")
        for opt in ("-O0", "-O2"):
            slice_exe = work / (label + opt + "-slices")
            run(COMPILER, "build", opt, "-o", slice_exe, slices, runtime=runtime)
            if run(slice_exe) != slice_oracle:
                raise ValueError(f"{label} {opt}: slice oracle mismatch")
            replace_exe = work / (label + opt + "-replace")
            run(COMPILER, "build", opt, "-o", replace_exe, replacements, runtime=runtime)
            if run(replace_exe) != replace_oracle:
                raise ValueError(f"{label} {opt}: replace/search oracle mismatch")
            seq_exe = work / (label + opt + "-sequences")
            run(COMPILER, "build", opt, "-o", seq_exe, sequences, runtime=runtime)
            if run(seq_exe) != sequence_oracle:
                raise ValueError(f"{label} {opt}: sequence oracle mismatch")
            cont_exe = work / (label + opt + "-containers")
            run(COMPILER, "build", opt, "-o", cont_exe, containers, runtime=runtime)
            if run(cont_exe) != container_oracle:
                raise ValueError(f"{label} {opt}: container oracle mismatch")
            red_exe = work / (label + opt + "-reductions")
            run(COMPILER, "build", opt, "-o", red_exe, reductions, runtime=runtime)
            for env_extra in (None, {"PYADAMAS_AVX2": "0"}):
                if run(red_exe, env_extra=env_extra) != reduction_oracle:
                    raise ValueError(f"{label} {opt}: reduction oracle mismatch")
            fmt_exe = work / (label + opt + "-formatting")
            run(COMPILER, "build", opt, "-o", fmt_exe, formatting, runtime=runtime)
            if run(fmt_exe) != formatting_oracle:
                raise ValueError(f"{label} {opt}: formatting oracle mismatch")
            for pkg_name, (oracle_path, want) in package_oracles.items():
                pkg_exe = work / f"{label}{opt}-{pkg_name}"
                run(COMPILER, "build", opt, "-o", pkg_exe, oracle_path, runtime=runtime)
                if run(pkg_exe) != want:
                    raise ValueError(f"{label} {opt}: {pkg_name} oracle mismatch")
                if runtime == candidate:
                    pkg = P2_PACKAGES[pkg_name]
                    pkg_publics = dict.fromkeys((
                        *(p for _, _, pubs in pkg["kernels"].values() for p, _ in pubs),
                        *pkg["fallbacks"],
                    ))
                    pkg_aliases = {p: aliases[p] for p in pkg_publics if p in aliases}
                    if pkg_aliases:
                        check_binding(pkg_exe, pkg_aliases)
            program = work / (label + opt)
            run(COMPILER, "build", opt, "-o", program, caller, runtime=runtime)
            verify_calls(program, aliases, runtime == candidate, opt=opt)
            output = run(program)
            if runtime == REFERENCE:
                native_outputs[opt] = output
            elif run(program, env_extra={"PYADAMAS_AVX2": "0"}) != output:
                raise ValueError(f"{label} {opt}: scalar reduction differential failed")
            if (not output.startswith(expected(examples)) or output != native_outputs[opt]
                    or output.count("factorial() not defined for negative values\n") != 2
                    or output.count("isqrt() argument must be nonnegative\n") != 2
                    or output.count("ord() expected a character, but string length differs\n") != 1
                    or not output.endswith("362880 3\n")):
                raise ValueError(f"{label} {opt}: native differential failed")
    return {"abi_inputs_per_runtime": len(values), "native_inputs_per_build": len(examples) + 12 + 24 + 11,
            "native_transform_inputs_per_build": 11,
            "guarded_writer_cases": writer_cases,
            "slice_oracle_cases_per_build": len(slice_oracle.splitlines()),
            "replace_search_cases_per_build": len(replace_oracle.splitlines()),
            "sequence_cases_per_build": len(sequence_oracle.splitlines()),
            "container_cases_per_build": len(container_oracle.splitlines()),
            "reduction_cases_per_build": len(reduction_oracle.splitlines()),
            "reduction_envs": ["default", "scalar"],
            "formatting_cases_per_build": len(formatting_oracle.splitlines()),
            "package_oracle_cases_per_build": {
                name: len(want.splitlines()) for name, (_, want) in package_oracles.items()},
            "runtime_packages": sorted(P2_PACKAGES),
            "native_text_inputs_per_build": 24,
            "guarded_hash_cases_per_runtime": hash_input.count("\n"),
            "text_cases_per_runtime": text_input.count("\n"),
            "unicode_roundtrips_per_runtime": 0x110000 - 0x800,
            "native_integer_pairs_per_build": len(examples),
            "native_math_inputs_per_build": 6, "caught_value_errors_per_build": 4,
            "internal_power_callers": sorted(reference_power_calls),
            "caller_flags": ["-O0", "-O2"], "runtimes": ["reference", "candidate"]}


def main():
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise SystemExit("runtime pilot requires Linux x86-64 ELF")
    if not REFERENCE.exists():
        raise SystemExit(
            f"reference runtime {REFERENCE} is unavailable after retiring the 21 C units; "
            "use bootstrap/runtime_selfhost_build.py to build rt.o"
        )
    OUT.mkdir(parents=True, exist_ok=True)
    report = OUT / "verified.json"
    report.unlink(missing_ok=True)
    inputs = {"compiler": COMPILER, "reference": REFERENCE, "source": SOURCE,
              "math_source": MATH_SOURCE, "exception_bridge": BRIDGE,
              "byte_source": HASH_SOURCE, "hash_bridge": HASH_BRIDGE,
              "text_source": TEXT_SOURCE, "text_bridge": TEXT_BRIDGE,
              "container_source": CONTAINER_SOURCE, "container_bridge": CONTAINER_BRIDGE,
              "reduction_source": REDUCE_SOURCE, "reduction_bridge": REDUCE_BRIDGE,
              "formatting_source": FORMAT_SOURCE, "formatting_bridge": FORMAT_BRIDGE}
    for pkg_name, pkg in P2_PACKAGES.items():
        inputs[f"{pkg_name}_source"] = pkg["source"]
        inputs[f"{pkg_name}_bridge"] = pkg["bridge"]
        inputs[f"{pkg_name}_oracle"] = pkg["oracle"]
    hashes = {name: sha(path) for name, path in inputs.items()}
    check_contract()
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        work = Path(tmp)
        candidate, aliases = build(work)
        checks = verify(work, candidate, aliases)
        if hashes != {name: sha(path) for name, path in inputs.items()}:
            raise ValueError("inputs changed during verification")
        result = {"verified": True, "target": "x86_64-sysv", "compiler": run(COMPILER, "--version").strip(),
                  "kernel_flags": ["-O2"], "symbols": aliases, "checks": checks,
                  "kernels": [name for group in SOURCES.values() for name in group],
                  "sha256": {**hashes, "candidate": sha(candidate)}}
        pending = work / report.name
        pending.write_text(json.dumps(result, indent=2) + "\n")
        candidate.replace(OUT / "rt.o")
        pending.replace(report)
    print(f"Runtime pilot verified: {checks}; {report}")


if __name__ == "__main__":
    main()
