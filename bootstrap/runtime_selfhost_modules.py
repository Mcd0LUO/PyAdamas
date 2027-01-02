"""Non-leaf self-hosted runtime module compiler (Phase 0+).

Compiles PyAdamas runtime modules that use `cimport rt_abi`, internal helper
calls, immortal string literals, and optional private `.bss` globals straight
into relocatable ELF objects linked into `rt.o`, with no C bridge files.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SELFHOST_DIR = ROOT / "runtime" / "selfhost"

# Every non-leaf self-hosted module and the exact global symbols it exports.
RUNTIME_MODULES = (
    {
        "source": SELFHOST_DIR / "hash_mod.py",
        "exports": ("pa_hash_value",),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "math_mod.py",
        "exports": (
            "pa_math_isclose", "pa_math_factorial", "pa_math_isqrt",
            "pa_math_sin", "pa_math_cos", "pa_math_tan",
            "pa_math_log", "pa_math_log_explicit", "pa_math_log_base", "pa_math_log_OLD",
            "pa_math_log2", "pa_math_log10", "pa_math_exp", "pa_math_pow",
            "pa_math_float_pow", "pa_math_fmod", "pa_math_atan2", "pa_math_hypot",
            "pa_math_acos", "pa_math_asin", "pa_math_atan", "pa_math_acosh",
            "pa_math_asinh", "pa_math_atanh", "pa_math_cbrt", "pa_math_cosh",
            "pa_math_sinh", "pa_math_tanh", "pa_math_exp2", "pa_math_expm1",
            "pa_math_log1p", "pa_math_erf", "pa_math_erfc", "pa_math_gamma",
            "pa_math_lgamma", "pa_math_sqrt",
            "pa_math_floor_div", "pa_math_float_mod", "pa_math_fabs",
            "pa_float_is_integer", "pa_math_copysign", "pa_math_ulp",
            "pa_math_fsum", "pa_math_comb", "pa_math_perm", "pa_math_prod",
            "pa_math_sumprod", "pa_math_dist", "pa_bytes_at", "pa_int_from_f64_check",
            "pa_int_as_integer_ratio", "pa_float_as_integer_ratio",
            "pa_math_floor", "pa_math_ceil", "pa_math_trunc", "pa_math_nextafter",
            "pa_math_remainder", "pa_math_ldexp", "pa_math_fma",
            "pa_math_frexp", "pa_math_modf",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "complex_mod.py",
        "exports": (
            "pa_complex_new", "pa_complex_real", "pa_complex_imag",
            "pa_complex_abs", "pa_complex_str",
            "pa_complex_add", "pa_complex_sub", "pa_complex_mul",
            "pa_complex_div", "pa_complex_neg", "pa_complex_conj",
            "pa_complex_eq", "pa_complex_truth",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "buffer_mod.py",
        "exports": (
            "buffer_destroy",
            "pa_buffer_new", "pa_buffer_release_data", "pa_buffer_data",
            "pa_buffer_len", "pa_buffer_elem_kind",
            "pa_buffer_get_i64", "pa_buffer_set_i64",
            "pa_buffer_get_f64", "pa_buffer_set_f64",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "sha256_mod.py",
        "exports": ("pa_sha256_digest", "pa_sha256_hex"),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "functools_mod.py",
        "exports": ("pa_functools_reduce", "pa_functools_reduce_f"),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "bigint_mod.py",
        "exports": (
            "pa_big_cmp", "pa_big_add", "pa_big_sub", "pa_big_mul",
            "pa_big_neg", "pa_big_abs",
            "pa_big_from_i64", "pa_big_from_u64", "pa_big_to_i64",
            "pa_big_cmp_i64", "pa_big_eq", "pa_big_truth", "pa_big_from_f64",
            "pa_big_not", "pa_big_pow", "pa_big_pow_mod", "pa_big_round",
            "pa_big_floordiv", "pa_big_mod",
            "pa_big_and", "pa_big_or", "pa_big_xor",
            "pa_big_lshift", "pa_big_rshift",
            "pa_big_str", "pa_big_to_base",
            "pa_big_to_f64", "pa_big_exact_f64", "pa_big_cmp_f64",
            "pa_big_truediv", "pa_big_from_str", "pa_big_from_cstr",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "random_mod.py",
        "exports": (
            "pa_random_new_i64", "pa_random_new_auto",
            "pa_random_seed_i64", "pa_random_seed_auto",
            "pa_random_new", "pa_random_seed", "pa_random_next",
            "pa_random_randint", "pa_random_choice", "pa_random_uniform",
            "pa_random_shuffle",
            "pa_random_gseed_i64", "pa_random_gseed_auto", "pa_random_gseed",
            "pa_random_gnext", "pa_random_grandint", "pa_random_gchoice",
            "pa_random_guniform", "pa_random_gshuffle",
            "pa_random_randrange", "pa_random_randbytes", "pa_random_getrandbits",
            "pa_random_gnormalvariate", "pa_random_ggammavariate",
            "pa_random_gbetavariate", "pa_random_glognormvariate",
            "pa_random_gparetovariate", "pa_random_gweibullvariate",
            "pa_random_gauss", "pa_random_expovariate", "pa_random_triangular",
            "pa_random_sample", "pa_random_choices",
        ),
        "bss_globals": (("pa_sh_rng_ptr", 8), ("pa_sh_rng_ready", 8)),
    },
    # ── Phase 3 (str/bytes/codec/fmt) ────────────────────────────────────────
    {
        "source": SELFHOST_DIR / "str_util_mod.py",
        "exports": (
            "pa_repr_bytes",
            "pa_str_encode", "pa_codec_arg_str",
            "pa_find_bytes", "pa_str_partition", "pa_zip_star_strict",
            "pa_str_from_bool", "pa_str_from_none", "pa_float_hex", "pa_round_f64",
        ),
        "bss_globals": (),
    },
    # ── Phase 4 (containers) ─────────────────────────────────────────────────
    {
        "source": SELFHOST_DIR / "deque_mod.py",
        "exports": (
            "dq_destroy",
            "pa_deque_new", "pa_deque_from_list", "pa_deque_append",
            "pa_deque_appendleft", "pa_deque_extend", "pa_deque_extendleft",
            "pa_deque_pop", "pa_deque_popleft", "pa_deque_len",
            "pa_deque_maxlen", "pa_deque_get", "pa_deque_set",
            "pa_deque_clear", "pa_deque_rotate", "pa_deque_reverse",
            "pa_deque_insert", "pa_deque_remove", "pa_deque_count",
            "pa_deque_index", "pa_deque_to_list", "pa_deque_copy",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "itertools_mod.py",
        "exports": (
            "pa_itertools_product", "pa_itertools_permutations",
            "pa_itertools_combinations", "pa_itertools_combinations_wr",
            "pa_itertools_accumulate",
            "pa_iter_chain_from_iterable", "pa_itertools_chain",
            "pa_itertools_repeat", "pa_itertools_zip_longest",
            "pa_itertools_zip_longest_fill",
            "pa_collections_counter", "pa_collections_most_common",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "range_sb_mod.py",
        "exports": (
            "pa_slice_bound_opt", "pa_str_contains",
            "pa_range_len", "pa_range_first", "pa_range_step", "pa_range_stop",
            "pa_range_get", "pa_range_eq", "pa_range_min_i64", "pa_range_max_i64",
            "pa_range_to_list", "pa_bytes_to_list", "pa_bytes_from_list",
            "pa_bytes_zeros",
            "pa_sb_append", "pa_sb_finish", "pa_sb_append2", "pa_sb_finish2",
            "pa_list_contains_str",
        ),
        "bss_globals": (),
    },
    # ── Phase 3/4 Wave 2 ─────────────────────────────────────────────────────
    {
        "source": SELFHOST_DIR / "str_repr_mod.py",
        "exports": (
            "pa_repr_any", "pa_repr_set", "pa_repr_any_t",
            "pa_print_any_repr_t", "pa_repr_dict_any", "pa_repr_tuple",
            "pa_str_any",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "set_zip_mod.py",
        "exports": (
            "pa_set_convert_keys", "pa_set_check_keys",
            "pa_set_intersect_update", "pa_set_difference_update",
            "pa_set_symdiff_update", "pa_set_union", "pa_set_intersection",
            "pa_set_difference", "pa_set_symdiff",
            "pa_any_as_list", "pa_zip_star", "pa_enumerate_list_start",
            "pa_enumerate_list", "pa_zipn_list", "pa_zip2_list",
            "pa_zipn_list_strict", "pa_zip2_list_strict",
            "pa_rt_mm_selftest", "pa_rt_selftest",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "list_core_mod.py",
        "exports": (
            "pa_dyn_list_arg_check", "pa_list_prep", "pa_list_store_kind",
            "pa_list_fill", "list_copy_range_slow", "pa_list_slice_reuse_do",
            "pa_list_get", "pa_tuple_dynamic_get", "pa_list_set",
            "pa_list_set_len",
        ),
        "bss_globals": (),
    },
    # ── Phase 2 (JSON & regex match/escape) ──────────────────────────────────
    {
        "source": SELFHOST_DIR / "json_mod.py",
        "exports": (
            "pa_json_dumps", "pa_json_dump",
            "pa_json_dumps_any", "pa_json_dumps_any_flags", "pa_json_dump_any",
            "pa_json_loads", "pa_json_parse", "pa_json_load",
            "pa_json_op",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "re_match_mod.py",
        "exports": (
            "pa_re_escape", "pa_re_group", "pa_re_group_str",
            "pa_re_groups", "pa_re_groupdict",
            "pa_re_lastindex", "pa_re_lastgroup",
            "pa_re_start", "pa_re_end", "pa_re_span",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "re_mod.py",
        "exports": (
            "regex_dtor", "match_dtor",
            "pa_re_purge", "pa_re_compile",
            "pa_re_pattern_groups", "pa_re_pattern_flags", "pa_re_pattern_str",
            "pa_re_search_str", "pa_re_search",
            "pa_re_finditer", "pa_re_finditer_str",
            "pa_re_findall_str", "pa_re_findall_groups_str", "pa_re_findall",
            "pa_re_expand",
            "pa_re_sub_str", "pa_re_sub", "pa_re_subn_str", "pa_re_subn",
            "pa_re_sub_fn",
            "pa_re_split_str", "pa_re_split",
        ),
        "bss_globals": (
            ("pa_sh_re_cache", 64),
            ("pa_sh_re_cache_stamp", 8),
            ("pa_sh_re_cache_mutex", 40),
        ),
        "ptr_aliases": (
            ("pa_sh_re_cache_ptr", "pa_sh_re_cache"),
            ("pa_sh_re_cache_mutex_ptr", "pa_sh_re_cache_mutex"),
        ),
    },
    # ── Phase 3 (codecs & numconv) & Phase 4 (list_text) ─────────────────────
    {
        "source": SELFHOST_DIR / "str_codec_mod.py",
        "exports": ("pa_bytes_decode_ex", "pa_bytes_decode", "pa_str_encode_ex"),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "list_text_mod.py",
        "exports": (
            "pa_strvec_set", "pa_strvec_append", "pa_strvec_get",
            "pa_strvec_snapshot", "pa_strvec_push_span",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "str_numconv_mod.py",
        "exports": (
            "pa_i64_to_buf", "pa_u64_to_buf",
            "pa_str_from_i64", "pa_str_from_u64", "pa_str_concat_i64", "pa_i64_concat_str",
            "pa_int_to_base", "pa_uint_to_base", "pa_round_i64",
            "pa_float_fromhex", "format_double", "pa_str_from_f64",
            "pa_str_to_i64", "pa_str_to_f64",
        ),
        "bss_globals": (),
    },
    # ── Phase 4 (Timsort & min/max by keys) ──────────────────────────────────
    {
        "source": SELFHOST_DIR / "sort_mod.py",
        "exports": (
            "list_sort_slow", "pa_sorted_list",
            "pa_list_sort_by_inplace", "pa_list_sorted_by",
            "pa_minmax_by_keys",
        ),
        "bss_globals": (),
    },
    # ── Phase 3 (formatting, repr, %-format, truthiness) ─────────────────────
    {
        "source": SELFHOST_DIR / "fmt_mod.py",
        "exports": (
            "pa_repr_str", "pa_fmt_i64", "pa_fmt_u64", "pa_fmt_bool",
            "pa_big_fmt", "pa_fmt_f64", "pa_fmt_str", "pa_fmt_complex",
            "pa_percent_format", "pa_truth_unknown", "pa_print_any_repr",
        ),
        "bss_globals": (),
    },
    # ── Phase 3 (bytes, base64, repeat, hex, int/bytes) ──────────────────────
    {
        "source": SELFHOST_DIR / "bytes_mod.py",
        "exports": (
            "pa_bytes_concat", "pa_bytes_slice", "pa_bytes_hex",
            "pa_bytes_fromhex", "pa_int_from_bytes", "pa_int_from_bytes_signed", "pa_int_to_bytes",
            "pa_str_repeat", "pa_bytes_repeat", "pa_b64encode", "pa_b64decode",
            "pa_bytes_method",
        ),
        "bss_globals": (),
    },
    # ── Phase 3 (string core, methods, UTF-8, strvec split) ──────────────────
    {
        "source": SELFHOST_DIR / "str_methods_mod.py",
        "exports": (
            "pa_len_bytes", "pa_chr", "pa_sys_intern",
            "pa_text_shutdown", "pa_text_release", "pa_text_reserve",
            "pa_str_eq", "pa_str_cmp", "pa_ord", "pa_str_concat",
            "pa_str_slice", "pa_str_capwords", "pa_str_char_at",
            "pa_str_char_at_cursor", "pa_strvec_split", "pa_strvec_split_read",
            "pa_str_method", "str_cp_to_byte", "str_cp_encode",
        ),
        "bss_globals": (
            ("pa_sh_spare_text", 8),
            ("pa_sh_spare_text_mutex", 40),
        ),
        "ptr_aliases": (
            ("pa_sh_spare_text_mutex_ptr", "pa_sh_spare_text_mutex"),
        ),
    },
    # ── Phase 4 (dict & set core/fast-paths) ─────────────────────────────────
    {
        "source": SELFHOST_DIR / "dict_mod.py",
        "exports": (
            "mix64", "dict_hash_value", "dict_key_eq",
            "dict_destroy", "dict_gc_release", "own_to_list_kind", "dict_take",
            "chain_dict_eq", "chain_set_eq",
            "pa_hash_f64",
            "pa_dict_mark_flags", "pa_dict_reserve", "pa_dict_new", "dict_set_slow",
            "pa_dict_set_default_factory", "dict_try_get_slow", "pa_dict_get",
            "pa_dict_contains", "pa_dict_get_or", "pa_dict_get_opt",
            "pa_dict_get_scalar",
            "pa_dict_contains_numeric", "pa_dict_get_numeric",
            "pa_dict_get_opt_numeric", "pa_dict_get_or_numeric",
            "pa_dict_get_scalar_numeric",
            "pa_dict_get_str", "pa_dict_contains_str", "pa_dict_try_get_str",
            "pa_dict_get_or_str", "pa_dict_get_opt_str",
            "pa_dict_set_str", "pa_dict_bump_str", "pa_dict_bump_bytes_range",
            "pa_strmap_set", "pa_strmap_bump", "pa_strmap_get",
            "pa_strmap_get_or", "pa_strmap_contains",
            "pa_dict_key_at", "pa_dict_val_at",
            "pa_dict_keys", "pa_dict_values", "pa_dict_items",
            "pa_dict_eq", "pa_set_eq", "pa_set_cmp",
            "pa_dict_update", "pa_dict_update_f64", "pa_dict_update_i2f",
            "pa_dict_update_none", "pa_dict_update_bool",
            "pa_dict_copy", "pa_dict_from_pairs", "pa_set_from_list",
            "pa_dict_pop_dynamic", "pa_dict_pop", "pa_dict_popitem",
            "pa_dict_pop_last", "pa_dict_remove", "pa_dict_version",
            "pa_dict_clear", "dict_bump_slow",
        ),
        "bss_globals": (),
    },
    # ── Phase 4 (slice/range objects, list compare/repeat/slice) ─────────────
    {
        "source": SELFHOST_DIR / "slice_mod.py",
        "exports": (
            "pa_is_slice", "pa_slice_new", "pa_slice_field",
            "slice_bounds", "slice_total",
            "pa_range_new", "pa_range_contains", "pa_range_sum_i64",
            "pa_range_any", "pa_range_all", "pa_range_repr",
            "unknown_kind_value_eq", "list_value_eq", "chain_elem_eq",
            "chain_list_eq", "pa_list_eq",
            "pa_list_contains_i64", "pa_list_contains_f64", "pa_list_contains",
            "pa_list_index", "pa_list_count",
            "pa_list_repeat", "pa_list_slice",
            "pa_list_slice_assign", "pa_list_slice_del",
            "pa_str_to_list", "pa_str_wrap_list",
        ),
        "bss_globals": (
            ("pa_sh_slice_marker", 8),
        ),
        "ptr_aliases": (
            ("pa_sh_slice_marker_ptr", "pa_sh_slice_marker"),
        ),
    },
    # ── Phase 4 (list allocation, lifecycle, mutation, self_suffix) ──────────
    {
        "source": SELFHOST_DIR / "list_mod.py",
        "exports": (
            "pa_list_buf_pool_shutdown", "pa_list_drop_bits",
            "list_buf_grow", "list_destroy_slow", "list_gc_release",
            "list_new_slow", "pa_list_new_filled", "pa_tuple_new_filled",
            "pa_list_append", "pa_list_self_suffix", "pa_list_extend",
            "pa_list_inplace_repeat", "pa_list_copy", "pa_list_reversed",
            "pa_list_insert", "pa_list_del_index",
            "pa_heapq_push", "pa_heapq_pop",
            "pa_heapq_push_max", "pa_heapq_pop_max",
            "pa_heapq_heapify", "pa_heapq_heapify_max",
            "pa_heapq_pushpop", "pa_heapq_replace",
            "pa_heapq_pushpop_max", "pa_heapq_replace_max",
            "pa_bisect_left", "pa_bisect_right",
        ),
        "bss_globals": (),
    },
    # ── Phase 5 (datetime, timedelta, time, pure path/os.path) ──────────────
    {
        "source": SELFHOST_DIR / "datetime_mod.py",
        "exports": (
            "dt_destroy", "td_destroy",
            "pa_datetime_now", "pa_date_new", "pa_datetime_new",
            "pa_datetime_new_fields", "pa_datetime_field", "pa_datetime_cmp",
            "pa_datetime_diff", "pa_datetime_add_delta", "pa_datetime_replace",
            "pa_timedelta_new", "pa_timedelta_cmp", "pa_timedelta_add",
            "pa_timedelta_sub", "pa_timedelta_mul", "pa_timedelta_neg",
            "pa_timedelta_total_seconds",
            "pa_datetime_isoformat", "pa_datetime_str", "pa_datetime_strftime",
            "pa_timedelta_field", "pa_timedelta_floordiv_int",
            "pa_timedelta_truediv_int", "pa_timedelta_floordiv_td",
            "pa_timedelta_truediv_td", "pa_timedelta_str",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "time_mod.py",
        "exports": (
            "pa_time_time", "pa_time_time_ns", "pa_time_monotonic_ns",
            "pa_time_perf_counter_ns", "pa_time_process_time",
            "pa_time_monotonic", "pa_time_perf_counter", "pa_time_sleep",
            "pa_time_localtime_now", "pa_time_gmtime_now",
            "pa_time_localtime_at", "pa_time_gmtime_at",
            "pa_time_localtime", "pa_time_gmtime",
            "pa_time_strptime", "pa_time_strftime", "pa_time_mktime",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "path_pure_mod.py",
        "exports": (
            "pa_os_path_isabs", "pa_os_path_basename", "pa_os_path_dirname",
            "pa_os_path_split", "pa_os_path_splitext", "pa_os_path_normpath",
            "pa_os_path_commonprefix",
            "pa_path_name", "pa_path_suffix", "pa_path_stem",
            "pa_path_new", "pa_path_str", "pa_any_path_str",
            "pa_path_join", "pa_path_with_suffix", "pa_path_with_name",
            "pa_path_parts", "pa_path_parent", "pa_path_parents",
            "pa_path_cmp", "pa_path_is_absolute", "pa_path_relative_to",
        ),
        "bss_globals": (),
    },
    # ── Phase 5 Wave 2 (os_system, os_path, os, sys, file, path) ────────────
    {
        "source": SELFHOST_DIR / "os_system_mod.py",
        "exports": (
            "pa_os_cpu_count", "pa_os_environ", "pa_os_environ_get_req",
            "pa_os_environ_pop", "pa_os_environ_set", "pa_os_environ_unset",
            "pa_os_environ_update_dict", "pa_os_getenv", "pa_os_geteuid",
            "pa_os_getpid", "pa_os_getppid", "pa_os_getuid",
            "pa_os_strerror", "pa_os_system", "pa_os_umask",
            "pa_os_uname", "pa_os_uname_field", "pa_os_urandom",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "os_path_mod.py",
        "exports": (
            "pa_os_path_join", "pa_os_path_abspath", "pa_os_path_relpath",
            "pa_os_path_expanduser", "pa_os_path_realpath",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "os_mod.py",
        "exports": (
            "pa_os_access", "pa_os_chdir", "pa_os_chmod", "pa_os_close",
            "pa_os_disk_usage", "pa_os_dup", "pa_os_fdopen", "pa_os_getcwd",
            "pa_os_listdir", "pa_os_lseek", "pa_os_lstat", "pa_os_makedirs",
            "pa_os_mkdir", "pa_os_open", "pa_os_path_exists",
            "pa_os_path_getmtime", "pa_os_path_getsize", "pa_os_path_isdir",
            "pa_os_path_isfile", "pa_os_path_islink", "pa_os_path_samefile",
            "pa_os_read", "pa_os_remove", "pa_os_rename", "pa_os_rmdir",
            "pa_os_stat", "pa_os_walk", "pa_os_write",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "sys_mod.py",
        "exports": (
            "pa_panic", "pa_panic_div0", "pa_panic_overflow",
            "pa_print_bool", "pa_print_bytes", "pa_print_end",
            "pa_print_f64", "pa_print_flush", "pa_print_i64",
            "pa_print_none", "pa_print_sep", "pa_print_str", "pa_print_u64",
            "pa_sys_argv", "pa_sys_argv_shutdown", "pa_sys_executable",
            "pa_sys_exit", "pa_sys_exit_str", "pa_sys_flag_field",
            "pa_sys_float_info_f", "pa_sys_float_info_i",
            "pa_sys_getrecursionlimit", "pa_sys_set_args",
            "pa_sys_setrecursionlimit",
        ),
        "bss_globals": (
            ("sys_argv_list", 8),
            ("pa_sh_sys_state", 40),
        ),
        "exported_bss": ("sys_argv_list",),
        "ptr_aliases": (
            ("pa_sh_sys_argv_list_ptr", "sys_argv_list"),
            ("pa_sh_sys_state_ptr", "pa_sh_sys_state"),
        ),
    },
    {
        "source": SELFHOST_DIR / "file_mod.py",
        "exports": (
            "file_destroy",
            "pa_file_close", "pa_file_closed", "pa_file_config",
            "pa_file_encoding", "pa_file_errors", "pa_file_fileno",
            "pa_file_flush", "pa_file_isatty", "pa_file_mode",
            "pa_file_name", "pa_file_open", "pa_file_read",
            "pa_file_readable", "pa_file_readline", "pa_file_readlines",
            "pa_file_seek", "pa_file_seekable", "pa_file_tell",
            "pa_file_truncate", "pa_file_writable", "pa_file_write",
            "pa_file_writelines", "pa_input", "pa_is_file", "pa_sys_stream",
        ),
        "bss_globals": (
            ("pa_sh_sys_streams", 24),
        ),
        "ptr_aliases": (
            ("pa_sh_sys_streams_ptr", "pa_sh_sys_streams"),
        ),
    },
    {
        "source": SELFHOST_DIR / "path_mod.py",
        "exports": (
            "path_destroy",
            "pa_path_exists", "pa_path_is_file", "pa_path_is_dir",
            "pa_path_read_text", "pa_path_write_text", "pa_path_read_bytes",
            "pa_path_write_bytes", "pa_path_resolve", "pa_path_absolute",
            "pa_path_touch", "pa_path_iterdir", "pa_path_glob",
            "pa_path_rglob", "pa_path_mkdir",
        ),
        "bss_globals": (),
    },
    # ── Phase 6 Wave 1 (async await/gather, timer/timeout, fd poll) ──────────
    {
        "source": SELFHOST_DIR / "async_await_mod.py",
        "exports": (
            "pa_asyncio_gather", "frame_is_coro", "frame_is_agen",
            "is_await_obj", "await_destroy", "await_gc_release",
            "free_attached_exception", "await_new", "finish_gather",
            "gather_child_fail", "start_gather",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "async_timer_mod.py",
        "exports": (
            "now_ms", "timeout_destroy", "fire_due_timers",
            "earliest_deadline", "pa_timeout_new", "pa_timeout_enter",
            "pa_timeout_exit", "pa_timeout_expired",
            "pa_asyncio_wait_for", "pa_asyncio_sleep",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "fd_mod.py",
        "exports": (
            "pa_asyncio_wait_fd", "poll_fds",
        ),
        "bss_globals": (),
    },
    # ── Phase 7 Wave 1 (del, closure, nanbox, template/interp) ───────────────
    {
        "source": SELFHOST_DIR / "del_mod.py",
        "exports": ("pa_instance_call_del",),
        "bss_globals": (
            ("pa_in_user_del", 4),
            ("pa_has_del_classes", 8),
        ),
        "exported_bss": ("pa_in_user_del", "pa_has_del_classes"),
        "weak_bss": ("pa_has_del_classes",),
        "ptr_aliases": (
            ("pa_sh_in_user_del_ptr", "pa_in_user_del"),
        ),
    },
    {
        "source": SELFHOST_DIR / "closure_mod.py",
        "exports": ("closure_destroy", "closure_gc_release", "pa_closure_new"),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "any_nanbox_mod.py",
        "exports": (
            "pa_nanbox_encode_none", "pa_nanbox_encode_bool",
            "pa_nanbox_int_lenient", "pa_nanbox_untag_value",
            "pa_nanbox_tagged_ptr", "pa_nanbox_untag_ptr_raw",
            "pa_any_encode_heap",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "templ_mod.py",
        "exports": (
            "template_destroy", "interp_destroy",
            "pa_template_new", "pa_interp_new", "pa_template_strings",
            "pa_template_interps", "pa_template_values", "pa_interp_value",
            "pa_interp_expr", "pa_interp_conv", "pa_interp_fmt",
            "pa_template_repr",
        ),
        "bss_globals": (),
    },
    # ── Phase 7 Wave 2 (class_container, core_print, class) ──────────────────
    {
        "source": SELFHOST_DIR / "class_container_mod.py",
        "exports": (
            "pa_any_iter_list", "pa_any_index", "pa_any_len",
            "pa_any_contains", "pa_any_setindex", "pa_any_delindex",
            "pa_any_iter_list_t", "pa_any_dict_items",
        ),
        "bss_globals": (),
    },
    {
        "source": SELFHOST_DIR / "core_print_mod.py",
        "exports": (
            "pa_print_cpy_value", "pa_print_lock", "pa_print_unlock",
            "pa_print_any",
        ),
        "bss_globals": (
            ("pa_sh_print_lock", 48),
        ),
        "ptr_aliases": (
            ("pa_sh_print_lock_ptr", "pa_sh_print_lock"),
        ),
    },
    {
        "source": SELFHOST_DIR / "class_mod.py",
        "exports": (
            "class_destroy", "class_gc_release",
            "pa_obj_new", "pa_obj_new_leaf", "pa_struct_new", "pa_struct_copy",
            "pa_isinstance", "pa_instance_dunder_fn", "pa_instance_str",
            "pa_instance_truth", "pa_obj_class_id", "pa_is_instance_of",
            "pa_class_new", "pa_class_cid", "pa_class_ctor",
            "pa_class_eq_any",
            "pa_class_method", "pa_class_register_name",
            "pa_class_names_shutdown", "pilot_class_name_by_cid",
            "pa_is_str", "pa_isinstance_class", "pa_is_exc",
            "pa_is_seq", "pa_is_dict", "pa_str_eq_unknown",
            "pa_complex_eq_unknown", "pa_attr_has", "pa_attr_get",
            "pa_attr_dict_view", "pa_attr_set", "pa_is_complex",
        ),
        "bss_globals": (
            ("pa_sh_cid_names", 16),
        ),
        "ptr_aliases": (
            ("pa_sh_cid_names_ptr", "pa_sh_cid_names"),
        ),
    },
    # ── Phase 7 Wave 3 (class metadata, super lookup) ────────────────────────
    {
        "source": SELFHOST_DIR / "class_dyn_mod.py",
        "exports": (
            "pa_class_name", "pa_class_name_any", "pa_class_repr",
            "pa_instance_type_name", "pa_instance_default_str",
            "pa_is_named_class", "pa_super_lookup",
        ),
        "bss_globals": (),
    },
    # ── Phase 7 Wave 3 (language gaps, registries, file-like dispatch) ───────
    {
        "source": SELFHOST_DIR / "lang_finish_mod.py",
        "exports": (
            "pa_lang_gaps_enable",
            "pa_exc_class_obj", "pa_is_class_obj", "pa_exc_class_is_a",
            "pa_exc_subclass", "pa_exc_class_value_new",
            "pa_exc_class_value_new_args",
            "pa_method_register", "pa_method_call0",
            "pa_fileinst_read", "pa_fileinst_readline", "pa_fileinst_readlines",
            "pa_fileinst_write", "pa_fileinst_writelines", "pa_fileinst_seek",
            "pa_fileinst_tell", "pa_fileinst_truncate", "pa_fileinst_close",
            "pa_fileinst_flush", "pa_fileinst_closed", "pa_fileinst_fileno",
            "pa_fileinst_isatty", "pa_fileinst_readable", "pa_fileinst_writable",
            "pa_fileinst_seekable", "pa_fileinst_name", "pa_fileinst_mode",
            "pa_fileinst_encoding", "pa_fileinst_errors",
        ),
        "bss_globals": (
            ("pa_lang_gaps_rt", 4),
            ("pa_sh_exc_class_regs", 8),
            ("pa_sh_method_regs", 8),
        ),
        "exported_bss": ("pa_lang_gaps_rt",),
        "ptr_aliases": (
            ("pa_sh_lang_gaps_rt_ptr", "pa_lang_gaps_rt"),
            ("pa_sh_exc_class_regs_ptr", "pa_sh_exc_class_regs"),
            ("pa_sh_method_regs_ptr", "pa_sh_method_regs"),
        ),
    },
    # ── Phase 7 Wave 3 (dynamic annotation guards) ───────────────────────────
    {
        "source": SELFHOST_DIR / "class_guard_nested_mod.py",
        "exports": ("pa_dyn_check", "pa_dyn_check_dict", "pa_dyn_check_nested"),
        "bss_globals": (),
    },
    # ── Phase 7 Wave 4 (dynamic numeric comparison, arithmetic, boxing) ──────
    {
        "source": SELFHOST_DIR / "any_num_cmp_mod.py",
        "exports": (
            "pa_dyn_unbox_f64", "pa_any_box_int",
            "pa_any_int_box_value", "pa_any_intlike_box_value",
            "pa_any_is_str", "pa_any_encode_int", "pa_any_encode_f64",
            "pa_any_kind_probe", "pa_any_is_float", "pa_any_is_float_t",
            "pa_nanbox_print_prep",
            "pa_any_to_f64", "pa_any_to_f64_t",
            "pa_any_to_i64", "pa_any_to_i64_t",
            "pa_any_index_i64", "pa_any_to_big",
            "pa_num_cmp_i64_f64", "pa_num_cmp_words", "pa_num_probe_key",
            "pa_any_arith", "pa_any_neg", "pa_any_cmp",
            "pa_any_cmp_t",
            "pa_any_big_binary", "pa_any_invert",
            "pa_any_arith_t_v", "pa_any_neg_t_v",
            "pa_any_big_binary_t_v", "pa_any_invert_t_v",
        ),
        "bss_globals": (),
    },
)

MODULE_ALLOWED_IMPORTS = {
    "_GLOBAL_OFFSET_TABLE_",
    "pa_stack_floor", "pa_recursion_guard", "pa_frame_top", "pa_host_is_windows",
    "pa_host_stat_buf", "pa_host_dict_buf", "pa_host_urandom", "pa_snprintf_f64", "pa_snprintf_if", "pa_snprintf_pif",
    "pa_os_path_abspath", "pa_os_path_basename", "pa_os_path_dirname", "pa_os_path_join",
    "pa_raise", "pa_raise_c", "pa_raise_own", "panic_c", "pa_panic_div0", "pa_panic_overflow",
    "pa_int_from_f64_check",
    "rc_alloc", "pa_rc_inc", "pa_rc_dec", "pa_rc_inc_slow", "pa_rc_dec_slow",
    "pa_rc_inc_unknown", "pa_rc_dec_unknown", "pa_rc_temp", "pa_rc_temp_take",
    "pa_rc_mark", "pa_rc_cleanup",
    "pa_gc_phase_fast", "pa_gc_write_barrier",
    "pa_dyn_from_optional", "pa_dyn_to_optional", "pa_dyn_ret_f64", "pa_any_to_f64", "pa_any_arith",
    "str_alloc_raw", "str_seal", "str_seal_n", "str_new", "str_new_bytes", "str_new_ascii",
    "pa_char_str", "pa_char_tab", "pa_str_eq", "pa_str_cmp", "pa_str_char_at",
    "pa_str_true", "pa_str_false", "pa_str_none",
    "pa_file_write", "pa_file_read",
    "pa_any_is_str", "pa_any_is_none", "pa_any_type", "pa_any_to_i64",
    "pa_any_from_f64", "pa_any_as_list", "pa_zipn_list",
    "pa_nanbox_on", "pa_nanbox_int_tag", "pa_any_stats_on",
    "pa_stat_unknown_is_heap", "rc_index_off", "rc_index_has",
    "pa_stat_any_to_f64", "pa_stat_any_heap_legacy", "pa_stat_any_small_int",
    "pa_stat_any_raw_word", "pa_stat_any_raw_double_like", "pa_stat_any_tagged",
    "pa_nanbox_check_on", "gc_sweeping",
    "pa_unknown_is_heap_slow", "pa_gc_incr_mark_fast",
    "format_double", "pa_tuple_new_filled",
    "pa_list_new", "pa_list_append", "pa_list_copy", "pa_list_drop_bits", "pa_list_sort",
    "pa_list_extend", "list_buf_grow", "list_value_eq",
    "pa_dict_new", "pa_dict_reserve", "pa_dict_get_or", "pa_dict_try_get", "pa_dict_set", "pa_dict_bump", "pa_dict_key_at", "pa_dict_val_at",
    "pa_any_int_box_value", "pa_any_intlike_box_value", "pa_big_truth", "pa_big_cmp",
    "pa_num_cmp_words", "pa_path_cmp", "pa_instance_dunder_fn", "list_destroy",
    "pa_dict_keys", "pa_dict_contains", "pa_dict_remove", "pa_dict_clear",
    "pa_dict_copy", "pa_dict_update", "pa_dynamic_scalar", "pa_dyn_bool",
    "pa_dyn_none", "pa_str_to_list", "pa_rc_track", "pa_list_set",
    "pa_list_get", "pa_list_store_kind", "pa_list_prep",
    "pa_minmax_by_keys", "pa_any_index",
    "pa_str_from_i64", "pa_str_from_u64", "pa_str_from_f64", "pa_str_from_bool", "pa_str_from_none",
    "pa_str_join_fast",
    "pa_str_encode", "pa_cp_str", "pa_small_int_str", "str_cp_at", "str_cp_to_byte", "str_count_cp",
    "pa_text_reserve", "pa_text_release", "pa_strvec_enabled", "pa_str_int_cache_limit",
    "pa_big_abs", "pa_big_to_base", "pa_complex_str", "pa_repr_any", "pa_str_any",
    "pa_big_from_i64", "pa_big_from_u64", "pa_big_from_f64", "pa_big_to_i64",
    "pa_big_to_f64", "pa_big_cmp_i64", "pa_big_cmp_f64",
    "pa_big_add", "pa_big_sub", "pa_big_mul", "pa_big_floordiv", "pa_big_mod",
    "pa_big_truediv", "pa_big_neg", "pa_big_not",
    "pa_big_and", "pa_big_or", "pa_big_xor", "pa_big_pow",
    "pa_big_lshift", "pa_big_rshift",
    "pa_str_repeat", "pa_str_concat", "pa_pow_i64",
    "pa_math_floor_div", "pa_math_float_mod",
    "pa_dyn_call_float", "unknown_kind_value_eq",
    "pa_instance_truth", "pa_nanbox_print_prep", "pa_print_any", "pa_print_cpy_value", "pa_print_i64",
    "pa_repr_str", "pa_repr_bytes", "pa_big_str",
    "pa_instance_str", "pa_instance_default_str", "pa_is_class_obj",
    "pa_class_repr", "pa_path_str", "pa_exc_value_str", "pa_print_str",
    "pa_lang_gaps_rt", "pa_rc_stats_on_fast", "pa_rc_atomic_enabled",
    "dict_hash_value",
    "pa_call1", "pa_call_fn1", "pa_call_fn2", "pa_call_fn3", "pa_call2", "pa_call2_f",
    "pa_class_new", "pa_class_eq_any", "pa_is_str", "pa_is_file", "pa_exc_value_new", "pa_exc_value_new_args",
    "pa_isinstance", "pa_is_instance_of",
    "pa_str_suffix_view", "pa_str_slab_index", "str_prev_cp",
    "pa_sb_finish", "pa_sb_finish2", "pa_bytes_decode", "pa_list_reverse",
    "pa_strvec_push_span", "pa_dict_get",
    "pa_env_str_fused", "pa_text_span_on", "pa_region_on", "pa_rt_join_flat",
    "pa_probe_reuse_on", "pa_rt_list_grow32", "pa_rt_list_grow64",
    "pa_alloc_fast", "pa_rc_slow_mode",
    "pa_gc_mark_active", "pa_gc_defer_free", "pa_gc_unref_child",
    "pa_gc_add_roots", "pa_i64_to_buf", "pa_u64_to_buf", "pa_mt_concurrent_mode",
    "pa_fileinst_read", "pa_fileinst_readline", "pa_fileinst_readlines",
    "pa_fileinst_write", "pa_fileinst_writelines", "pa_fileinst_seek",
    "pa_fileinst_tell", "pa_fileinst_truncate", "pa_fileinst_close",
    "pa_fileinst_flush", "pa_fileinst_closed", "pa_fileinst_fileno",
    "pa_fileinst_isatty", "pa_fileinst_readable", "pa_fileinst_writable",
    "pa_fileinst_seekable", "pa_fileinst_name", "pa_fileinst_mode",
    "pa_fileinst_encoding", "pa_fileinst_errors", "str_seq_len",
    "pa_str_from_cstr", "dt_destroy", "td_destroy", "path_destroy",
    "pa_file_open", "pa_file_config", "pa_file_close", "pa_path_new",
    "pa_handler_push", "pa_handler_leave", "_setjmp", "pa_exc_reraise",
    "pa_os_path_normpath", "pa_list_del_index",
    "pa_cpu_avx2", "pa_cpu_avx512",
    "exc_new", "exc_free", "pa_trace_free", "loop_ensure", "pending_take",
    "deliver_owned", "ready_push", "start_awaitable", "list_take_at",
    "cancel_suspended", "cancel_chain", "await_new", "frame_is_coro",
    "is_await_obj", "pa_asyncio_create_task", "poll",
    "loop_pending", "loop_timers", "loop_fds", "loop_active_coro",
    "pa_nanbox_imm",
    "pa_list_contains", "pa_print_f64",
    "pa_dict_get_numeric", "pa_dict_contains_str", "pa_dict_contains_numeric",
    "pa_dict_items", "pa_range_len", "pa_range_contains", "pa_str_contains",
    "pa_builtin_iter_list", "pa_dyn_call_getitem", "pa_dyn_lookup",
    "pa_is_named_class", "pa_exc_is_registered", "exc_is_a", "pa_complex_eq",
    "pilot_class_name_by_cid",
    "pthread_mutexattr_init", "pthread_mutexattr_settype",
    "pthread_mutexattr_destroy", "pthread_mutex_init",
    "pa_ptag_in", "pa_ptag_len",
    "pa_num_probe_key", "pa_big_exact_f64", "pa_num_cmp_i64_f64",
    "chain_elem_eq", "chain_dict_eq", "chain_set_eq",
    "rc_alloc_leaf", "rc_alloc_ex", "rc_alloc_untracked", "rc_alloc_untracked_ex",
    "pa_list_inline8_alloc_fast",
    "pa_rc_dec_heap_batch", "pa_rc_dec_heap_batch_ranges", "pa_rc_dec_heap_slice_fast",
    "pa_list_set_len", "pa_list_slice_assign",
    "memmove",
    "malloc", "calloc", "realloc", "free", "memcpy", "memcmp", "memset", "memchr", "memmem",
    "strlen", "strncmp", "strtod", "nearbyint", "snprintf",
    "clock_gettime", "nanosleep", "time", "localtime_r", "gmtime_r",
    "strptime", "strftime", "mktime", "__errno_location",
    "getpid", "getuid", "geteuid", "getppid", "umask", "sysconf",
    "open", "read", "write", "close", "lseek", "dup",
    "strerror", "uname", "system", "getenv", "setenv", "unsetenv",
    "strchr", "strcmp", "getcwd", "realpath",
    "mkdir", "rmdir", "unlink", "rename", "access", "chdir", "chmod",
    "stat", "lstat", "fstat", "statvfs", "opendir", "readdir", "closedir",
    "fwrite", "fread", "fputc", "fputs", "fgetc", "fflush",
    "fopen", "fdopen", "fclose", "fseek", "ftell", "fseeko", "ftello",
    "ftruncate", "fileno", "isatty", "setvbuf", "exit",
    "iconv_open", "iconv", "iconv_close",
    "stdin", "stdout", "stderr", "environ",
    "pthread_mutex_lock", "pthread_mutex_unlock",
    "sin", "cos", "tan", "log", "log2", "log10", "exp", "exp2", "expm1",
    "log1p", "pow", "fmod", "atan2", "hypot", "acos", "asin", "atan",
    "acosh", "asinh", "atanh", "cbrt", "cosh", "sinh", "tanh",
    "erf", "erfc", "tgamma", "lgamma", "sqrt", "floor", "ceil", "trunc",
    "fabs", "copysign", "nextafter", "remainder", "ldexp", "frexp", "fma", "modf",
}

FORBIDDEN_REFS = (
    "pyadamas$_1_1entry",
    "__pa_main",
    ".Lstrtab",
    ".Ldbgtab",
    ".Lclos",
    ".Lshim",
)

# COFF undefined symbols the shared modules may import on Win64.
WIN64_MODULE_IMPORTS = {"_tls_index", "__chkstk", "pa_win_setjmp"}

ALL_MODULE_EXPORTS = tuple(sym for mod in RUNTIME_MODULES for sym in mod["exports"])


def _select_module_func(defined_rows, name):
    pattern = re.compile(rf"pyadamas_fn_[0-9]+{re.escape(name)}_[0-9]+")
    matches = [row[0] for row in defined_rows if pattern.fullmatch(row[0]) and row[1] in ("t", "T")]
    if len(matches) != 1:
        raise ValueError(f"expected one compiled function for {name}: {matches}")
    return matches[0]


def module_assembly(text, bss_globals=(), ptr_aliases=()):
    """Strip program entrypoint, module globals, closures, shims, and debug tables.

    Preserves immortal `.Lstr*` literal pools, `.rodata` scan masks, all
    user/helper functions (except `pyadamas_fn_0__pa_main`), and emits any
    declared private `.bss` globals (and optional `.data` pointer aliases)
    local to this module object.
    """
    lines = text.splitlines()
    out = []

    # 1. Preserve immortal string literals before `.Lstrtab:`.
    i = 0
    while i < len(lines):
        if lines[i].strip() == ".Lstrtab:":
            # Drop the section header immediately preceding `.Lstrtab:`.
            while out and out[-1].strip() in ('.section .data.rel.ro,"aw",@progbits', ".align 8"):
                out.pop()
            break
        out.append(lines[i])
        i += 1
    else:
        raise ValueError("missing .Lstrtab boundary in module assembly")

    # 2. Emit private `.bss` globals if requested by the module.
    if bss_globals:
        out.append("\t.bss")
        out.append("\t.align 8")
        for gname, gsize in bss_globals:
            out.append(f"\t.type {gname}, @object")
            out.append(f"\t.size {gname}, {gsize}")
            out.append(f"{gname}:")
            out.append(f"\t.zero {gsize}")
    if ptr_aliases:
        out.append("\t.data")
        out.append("\t.align 8")
        for aname, target in ptr_aliases:
            out.append(f"{aname}:")
            out.append(f"\t.quad {target}")

    # 3. Extract `.text` section starting at `.text` up to `.Lshim0:` (or `.Ldbgtab:`).
    text_start = None
    for j in range(i, len(lines)):
        if lines[j].strip() == ".text":
            text_start = j
            break
    if text_start is None:
        raise ValueError("missing .text section in module assembly")

    text_end = len(lines)
    for j in range(text_start + 1, len(lines)):
        s = lines[j].strip()
        if s == ".Lshim0:" or s == ".Ldbgtab:" or (s.startswith(".globl ") and s == ".globl main"):
            while j > text_start and lines[j - 1].strip() in ('.section .data.rel.ro,"aw",@progbits', ".align 8"):
                j -= 1
            text_end = j
            break

    # Skip `pyadamas_fn_0__pa_main` while keeping all other functions and scan masks.
    out.append("\t.text")
    skip_entry = False
    last_snprintf_sig = None
    k = text_start + 1
    while k < text_end:
        line = lines[k]
        s = line.strip()
        if s == ".Lf0:":
            skip_entry = True
            k += 1
            continue
        if skip_entry:
            if s.startswith(".size pyadamas_fn_0__pa_main,"):
                skip_entry = False
            k += 1
            continue
        # Strip debug line-table labels (`.Ldbg*`) that are unused without `.Ldbgtab`.
        if s.startswith(".loc ") or (s.startswith(".Ldbg") and s.endswith(":")):
            k += 1
            continue
        m_sn = re.search(r"call\.extern ([a-zA-Z0-9_]+)_snprintf\(", s)
        if m_sn:
            last_snprintf_sig = m_sn.group(1)
        if s == "call snprintf":
            # SysV varargs ABI requires %al >= count of XMM float args (and <= 8).
            # Typed `@extern("snprintf")` aliases do not emit `movl $N, %eax`.
            prev = out[-1].strip() if out else ""
            if not (prev.startswith("movl $") and prev.endswith(", %eax")):
                if last_snprintf_sig is None:
                    raise ValueError(f"missing signature comment before call snprintf at line {k + 1}")
                n_xmm = last_snprintf_sig[1:].count("f")
                out.append(f"\tmovl ${n_xmm}, %eax")
            last_snprintf_sig = None
        out.append(line)
        k += 1

    out.append('\t.section .note.GNU-stack,"",@progbits')
    out.append("")
    asm = "\n".join(out)
    for line in out:
        if line.lstrip().startswith("#"):
            continue
        for bad in FORBIDDEN_REFS:
            if bad in line:
                raise ValueError(f"stripped reference {bad!r} remains in module assembly: {line}")
    return asm


def module_assembly_win64(text, bss_globals=(), ptr_aliases=()):
    """COFF/Win64 variant of module_assembly: strip entrypoint, globals, shims
    and debug tables; keep `.rdata` literal pools and functions (except the
    entry), and emit declared private `.bss` globals / `.data` pointer aliases.

    COFF differences: literal pool is `.section .rdata,"dr"`, functions are
    delimited by `.seh_proc`/`.seh_endproc` (no `.type`/`.size`), and there is
    no `.note.GNU-stack` section.
    """
    lines = text.splitlines()
    out = []

    # 1. Preserve immortal string literals before `.Lstrtab:`.
    i = 0
    while i < len(lines):
        if lines[i].strip() == ".Lstrtab:":
            while out and out[-1].strip() in ('.section .rdata,"dr"', ".align 8"):
                out.pop()
            break
        out.append(lines[i])
        i += 1
    else:
        raise ValueError("missing .Lstrtab boundary in module assembly")

    # 2. Emit private `.bss` globals if requested by the module.
    if bss_globals:
        out.append("\t.bss")
        out.append("\t.align 8")
        for gname, gsize in bss_globals:
            out.append(f"{gname}:")
            out.append(f"\t.zero {gsize}")
    if ptr_aliases:
        out.append("\t.data")
        out.append("\t.align 8")
        for aname, target in ptr_aliases:
            out.append(f"{aname}:")
            out.append(f"\t.quad {target}")

    # 3. Extract `.text` from `.text` up to `.Lshim0:` (or `.Ldbgtab:`/main).
    text_start = None
    for j in range(i, len(lines)):
        if lines[j].strip() == ".text":
            text_start = j
            break
    if text_start is None:
        raise ValueError("missing .text section in module assembly")

    text_end = len(lines)
    for j in range(text_start + 1, len(lines)):
        s = lines[j].strip()
        if s == ".Lshim0:" or s == ".Ldbgtab:" or (s.startswith(".globl ") and s == ".globl main"):
            while j > text_start and lines[j - 1].strip() in ('.section .rdata,"dr"', ".align 8"):
                j -= 1
            text_end = j
            break

    # Skip the entry function (`.Lf0:` through its `.seh_endproc`).
    out.append("\t.text")
    skip_entry = False
    k = text_start + 1
    while k < text_end:
        line = lines[k]
        s = line.strip()
        if s == ".Lf0:":
            skip_entry = True
            k += 1
            continue
        if skip_entry:
            if s == ".seh_endproc":
                skip_entry = False
            k += 1
            continue
        if s.startswith(".loc ") or (s.startswith(".Ldbg") and s.endswith(":")):
            k += 1
            continue
        out.append(line)
        k += 1

    out.append("")
    asm = "\n".join(out)
    for line in out:
        if line.lstrip().startswith("#"):
            continue
        for bad in FORBIDDEN_REFS:
            if bad in line:
                raise ValueError(f"stripped reference {bad!r} remains in module assembly: {line}")
    return asm


def _select_module_func_from_asm(asm_text, name):
    pattern = re.compile(rf"^(pyadamas_fn_[0-9]+{re.escape(name)}_[0-9]+):$", re.MULTILINE)
    matches = sorted(set(pattern.findall(asm_text)))
    if len(matches) != 1:
        raise ValueError(f"expected one compiled function for {name}: {matches}")
    return matches[0]


def _sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json_atomic(path, payload):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as tmp:
        json.dump(payload, tmp, sort_keys=True)
        tmp.write("\n")
        tmp_path = Path(tmp.name)
    os.replace(tmp_path, path)


def _shared_module_key_prefix(compiler, run_fn, win64, tool_fn=None):
    resolve = tool_fn or (lambda n: n)
    h = hashlib.sha256()
    h.update(b"rt-mod-cache-v1\0")
    h.update(f"win64={int(win64)}\0os={os.name}\0".encode())
    h.update(_sha256_file(Path(__file__)).encode())
    h.update(_sha256_file(Path(compiler)).encode())
    for cpya in sorted(SELFHOST_DIR.glob("*.cpya")):
        h.update(cpya.name.encode())
        h.update(b"\0")
        h.update(_sha256_file(cpya).encode())
    try:
        cc_ver = run_fn(resolve("cc"), "--version")
        h.update(cc_ver.splitlines()[0].encode("utf-8", errors="replace"))
    except (OSError, subprocess.SubprocessError, IndexError):
        pass
    return h.hexdigest()


def _module_cache_key(prefix, spec):
    meta = {
        "source": spec["source"].name,
        "source_sha256": _sha256_file(spec["source"]),
        "exports": list(spec["exports"]),
        "bss_globals": [list(item) for item in spec.get("bss_globals", ())],
        "ptr_aliases": [list(item) for item in spec.get("ptr_aliases", ())],
        "exported_bss": list(spec.get("exported_bss", ())),
        "weak_bss": list(spec.get("weak_bss", ())),
    }
    raw = prefix.encode() + b"\0" + json.dumps(meta, sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()


def _mod_jobs():
    raw = os.environ.get("PYADAMAS_RT_JOBS", "").strip()
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return max(1, min(8, os.cpu_count() or 1))


def compile_module(work, spec, run_fn, symbols_fn, win64=False, cache_prefix=None, tool_fn=None):
    resolve = tool_fn or (lambda n: n)
    source = spec["source"]
    exports = spec["exports"]
    bss_globals = spec.get("bss_globals", ())
    raw_asm = work / (source.stem + ".raw.s")
    mod_obj = work / (source.stem + ".mod.o")
    mod_meta = work / (source.stem + ".mod.json")

    key = _module_cache_key(cache_prefix, spec) if cache_prefix else None
    if key and mod_obj.is_file() and mod_meta.is_file():
        try:
            rec = json.loads(mod_meta.read_text(encoding="utf-8"))
            if rec.get("key") == key and rec.get("sha256") == _sha256_file(mod_obj):
                return mod_obj, True
        except (OSError, ValueError, TypeError):
            pass

    asm_cmd = [spec["_compiler"], "asm", "-O2"]
    if win64:
        asm_cmd.append("--target=win64")
    asm_cmd += [source.relative_to(ROOT), "-o", raw_asm]
    run_fn(*asm_cmd)
    raw_text = raw_asm.read_text(encoding="utf-8")
    rename_map = {name: _select_module_func_from_asm(raw_text, name) for name in exports}

    build_asm = module_assembly_win64 if win64 else module_assembly
    asm_text = build_asm(
        raw_text,
        bss_globals=bss_globals,
        ptr_aliases=spec.get("ptr_aliases", ()),
    )
    staged_obj = work / (source.stem + ".mod.o.tmp")
    run_fn(resolve("cc"), "-c", "-x", "assembler", "-", "-o", staged_obj, data=asm_text)

    objcopy_args = []
    for public, mangled in rename_map.items():
        # Wrap sys_mod.py's pa_sys_set_args and os_system_mod.py's pa_os_environ
        # on Win64 so posix_compat.c can feed UTF-8 GetCommandLineW() arguments
        # and sync UTF-8 environ lazily on first os.environ access.
        target = public
        if win64 and public == "pa_sys_set_args":
            target = "pa_sys_set_args_raw"
        elif win64 and public == "pa_os_environ":
            target = "pa_os_environ_raw"
        objcopy_args.extend(["--redefine-sym", f"{mangled}={target}", "--globalize-symbol", target])
    for pub_bss in spec.get("exported_bss", ()):
        objcopy_args.extend(["--globalize-symbol", pub_bss])
    # On Win64 COFF, codegen never emits a strong pa_has_del_classes override
    # (it sets the flag at runtime init), and rust-lld rejects weak-only BSS refs.
    if not win64:
        for weak_bss in spec.get("weak_bss", ()):
            objcopy_args.extend(["--weaken-symbol", weak_bss])
    else:
        # Pair path_mod's 1-arg _setjmp(h) with pa_win_setjmp/pa_win_longjmp;
        # MinGW CRT _setjmp takes 2 arguments and uses an incompatible _JUMP_BUFFER.
        pre_undef = {row[0] for row in symbols_fn(staged_obj, "-u")}
        if "_setjmp" in pre_undef:
            objcopy_args.extend(["--redefine-sym", "_setjmp=pa_win_setjmp"])
    if objcopy_args:
        run_fn(resolve("objcopy"), *objcopy_args, staged_obj)

    allowed = MODULE_ALLOWED_IMPORTS | WIN64_MODULE_IMPORTS if win64 else MODULE_ALLOWED_IMPORTS
    undef = {row[0] for row in symbols_fn(staged_obj, "-u")}
    extra = sorted(undef - allowed)
    if extra:
        staged_obj.unlink(missing_ok=True)
        raise ValueError(f"unexpected imports in {source.name}: {extra}")
    os.replace(staged_obj, mod_obj)
    if key:
        _write_json_atomic(mod_meta, {"key": key, "sha256": _sha256_file(mod_obj)})
    return mod_obj, False


def build_modules(work, compiler, run_fn, symbols_fn, win64=False, tool_fn=None):
    t0 = time.monotonic()
    prefix = _shared_module_key_prefix(compiler, run_fn, win64, tool_fn=tool_fn)
    specs = [{**spec, "_compiler": compiler} for spec in RUNTIME_MODULES]
    jobs = min(_mod_jobs(), max(1, len(specs)))
    if jobs <= 1:
        results = [compile_module(work, spec, run_fn, symbols_fn, win64=win64, cache_prefix=prefix, tool_fn=tool_fn)
                   for spec in specs]
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = [pool.submit(compile_module, work, spec, run_fn, symbols_fn, win64, prefix, tool_fn)
                       for spec in specs]
            results = [fut.result() for fut in futures]
    hits = sum(1 for _, hit in results if hit)
    elapsed = time.monotonic() - t0
    print(f"runtime modules: {hits}/{len(results)} cached, {len(results) - hits} built in {elapsed:.2f}s (jobs={jobs})",
          flush=True)
    return [obj for obj, _ in results]
