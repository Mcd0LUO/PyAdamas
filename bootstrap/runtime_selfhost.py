"""Linux x86-64 self-hosted runtime builder and differential pilot."""
import ast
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_signatures as signatures  # noqa: E402
from src.shared.runtime_abi import runtime_entry  # noqa: E402

SOURCE = ROOT / "runtime/selfhost/int_bits.py"
NATIVE = ROOT / "build/native"
COMPILER = NATIVE / "pyadamas"
REFERENCE = NATIVE / "rt_reference.o"
OUT = ROOT / "build/runtime-selfhost"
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
    "rt_factorial": "pa_math_factorial",
    "rt_isqrt": "pa_math_isqrt",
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
    "stdlib_bytes": {
        "source": SOURCE.with_name("stdlib_bytes.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_stdlib_bytes.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_stdlib_bytes.py",
        "kernels": {
            "rt_repeat_bytes": ("i", "piiwi", (("pa_str_repeat", "ppi"), ("pa_bytes_repeat", "ppi"))),
            "rt_b64encode": ("i", "piiwi", (("pa_b64encode", "ppi"),)),
            "rt_b64decode": ("i", "piwi", (("pa_b64decode", "pp"),)),
            "rt_bytes_fromhex": ("i", "piwi", (("pa_bytes_fromhex", "pp"),)),
            "rt_int_from_bytes": ("u", "pii", (("pa_int_from_bytes", "ipi"),)),
            "rt_int_to_bytes": ("i", "uiiwi", (("pa_int_to_bytes", "piii"),)),
        },
        "fallbacks": ("pa_str_repeat", "pa_bytes_repeat", "pa_b64encode", "pa_b64decode",
                      "pa_bytes_fromhex", "pa_int_from_bytes", "pa_int_to_bytes"),
        "uncataloged": {},
        "guards": {"rt_repeat_bytes": {"pa_panic_div0", "pa_panic_overflow"}},
    },
    "path_str": {
        "source": SOURCE.with_name("path_str.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_path_str.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_path_str.py",
        "kernels": {
            "rt_path_isabs": ("i", "pi", (("pa_os_path_isabs", "ip"),)),
            "rt_path_last_slash": ("i", "pi", (
                ("pa_os_path_basename", "pp"), ("pa_os_path_dirname", "pp"), ("pa_os_path_split", "pp"))),
            "rt_path_head_len": ("i", "pi", (
                ("pa_os_path_dirname", "pp"), ("pa_os_path_split", "pp"))),
            "rt_path_splitext_cut": ("i", "pi", (("pa_os_path_splitext", "pp"),)),
            "rt_path_common_len": ("i", "pipii", (("pa_os_path_commonprefix", "pp"),)),
            "rt_path_utf8_lead": ("i", "pii", (("pa_os_path_commonprefix", "pp"),)),
            "rt_path_norm_scan": ("i", "pimi", (("pa_os_path_normpath", "pp"),)),
            "rt_path_norm_write": ("i", "piqiwi", (("pa_os_path_normpath", "pp"),)),
            "rt_path_pure_cut": ("i", "pioi", (
                ("pa_path_name", "pp"), ("pa_path_suffix", "pp"), ("pa_path_stem", "pp"))),
        },
        "fallbacks": ("pa_os_path_isabs", "pa_os_path_basename", "pa_os_path_dirname",
                      "pa_os_path_split", "pa_os_path_splitext", "pa_os_path_normpath",
                      "pa_os_path_commonprefix", "pa_path_name", "pa_path_suffix", "pa_path_stem"),
        "uncataloged": {
            "pa_os_path_isabs": "ip", "pa_os_path_basename": "pp", "pa_os_path_dirname": "pp",
            "pa_os_path_split": "pp", "pa_os_path_splitext": "pp", "pa_os_path_normpath": "pp",
            "pa_os_path_commonprefix": "pp",
        },
        "guards": {},
    },
    "fmt_repr": {
        "source": SOURCE.with_name("fmt_repr.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_fmt_repr.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_fmt_repr.py",
        "kernels": {
            "rt_repr_str": ("i", "piwi", (("pa_repr_str", "pp"),)),
            "rt_fmt_parse_spec": ("i", "piioi", (
                ("pa_fmt_i64", "pip"), ("pa_fmt_u64", "pip"), ("pa_fmt_bool", "pip"))),
            "rt_fmt_uint_group": ("i", "uiiiwi", (
                ("pa_fmt_i64", "pip"), ("pa_fmt_u64", "pip"))),
            "rt_fmt_pad_write": ("i", "pipqwi", (
                ("pa_fmt_i64", "pip"), ("pa_fmt_u64", "pip"), ("pa_fmt_bool", "pip"))),
        },
        "fallbacks": ("pa_repr_str", "pa_fmt_i64", "pa_fmt_u64", "pa_fmt_bool"),
        "uncataloged": {},
        "guards": {
            "rt_fmt_uint_group": {"pa_panic_div0", "pa_panic_overflow"},
            "rt_fmt_pad_write": {"pa_panic_div0", "pa_panic_overflow"},
        },
    },
    "datetime": {
        "source": SOURCE.with_name("datetime.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_datetime.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_datetime.py",
        "kernels": {
            "rt_dt_validate": ("i", "qi", (
                ("pa_date_new", "piii"), ("pa_datetime_new", "piiiiii"),
                ("pa_datetime_new_fields", "pp"), ("pa_datetime_replace", "ppp"),
                ("pa_datetime_add_delta", "pppi"))),
            "rt_dt_weekday": ("i", "iii", (("pa_datetime_field", "ipi"),)),
            "rt_words_cmp": ("i", "qqi", (
                ("pa_datetime_cmp", "ipp"), ("pa_timedelta_cmp", "ipp"))),
            "rt_dt_diff": ("i", "qqoi", (("pa_datetime_diff", "ppp"),)),
            "rt_dt_add_delta": ("i", "qqiioi", (("pa_datetime_add_delta", "pppi"),)),
            "rt_td_normalize": ("i", "iiioi", (
                ("pa_timedelta_new", "piii"), ("pa_timedelta_add", "ppp"),
                ("pa_timedelta_sub", "ppp"), ("pa_timedelta_mul", "ppi"),
                ("pa_timedelta_neg", "pp"))),
            "rt_td_total_seconds": ("f", "iii", (("pa_timedelta_total_seconds", "fp"),)),
        },
        "fallbacks": ("pa_date_new", "pa_datetime_new", "pa_datetime_new_fields",
                      "pa_datetime_field", "pa_datetime_cmp", "pa_datetime_diff",
                      "pa_datetime_add_delta", "pa_datetime_replace", "pa_timedelta_new",
                      "pa_timedelta_cmp", "pa_timedelta_add", "pa_timedelta_sub",
                      "pa_timedelta_mul", "pa_timedelta_neg", "pa_timedelta_total_seconds"),
        "uncataloged": {},
        "guards": {"rt_dt_diff": {"pa_panic_div0", "pa_panic_overflow"}},
    },
    "random": {
        "source": SOURCE.with_name("random.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_random.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_random.py",
        "kernels": {
            "rt_mt_seed_i64": ("i", "xi", (
                ("pa_random_new_i64", "pi"), ("pa_random_new_auto", "p"),
                ("pa_random_seed_i64", "vpi"), ("pa_random_seed_auto", "vp"),
                ("pa_random_new", "pi"), ("pa_random_seed", "vpi"),
                ("pa_random_gseed_i64", "vi"), ("pa_random_gseed_auto", "v"),
                ("pa_random_gseed", "vi"))),
            "rt_mt_next_double": ("f", "xioi", (
                ("pa_random_next", "fp"), ("pa_random_uniform", "fpff"),
                ("pa_random_gnext", "f"), ("pa_random_guniform", "fff"),
                ("pa_random_gnormalvariate", "fff"), ("pa_random_ggammavariate", "fff"),
                ("pa_random_gbetavariate", "fff"), ("pa_random_glognormvariate", "fff"),
                ("pa_random_gparetovariate", "ff"), ("pa_random_gweibullvariate", "fff"),
                ("pa_random_gauss", "fpff"), ("pa_random_expovariate", "fpf"),
                ("pa_random_triangular", "fpfff"), ("pa_random_choices", "pppi"))),
            "rt_mt_getrandbits": ("u", "xiioi", (
                ("pa_random_getrandbits", "ipi"), ("pa_random_randbytes", "pi"))),
            "rt_mt_randbelow": ("u", "xiuoi", (
                ("pa_random_randint", "ipii"), ("pa_random_randrange", "ipiii"),
                ("pa_random_choice", "ipp"), ("pa_random_grandint", "iii"),
                ("pa_random_gchoice", "ip"), ("pa_random_sample", "pppi"))),
            "rt_mt_shuffle": ("i", "mixioi", (
                ("pa_random_shuffle", "vpp"), ("pa_random_gshuffle", "vp"))),
            "rt_uniform_from": ("f", "fff", (
                ("pa_random_uniform", "fpff"), ("pa_random_guniform", "fff"))),
        },
        "fallbacks": (
            "pa_random_new_i64", "pa_random_new_auto", "pa_random_seed_i64",
            "pa_random_seed_auto", "pa_random_new", "pa_random_seed",
            "pa_random_next", "pa_random_getrandbits", "pa_random_randint",
            "pa_random_randrange", "pa_random_choice", "pa_random_shuffle",
            "pa_random_uniform", "pa_random_gseed_i64", "pa_random_gseed_auto",
            "pa_random_gseed", "pa_random_gnext", "pa_random_grandint",
            "pa_random_gchoice", "pa_random_guniform", "pa_random_gshuffle",
            "pa_random_randbytes", "pa_random_gnormalvariate", "pa_random_ggammavariate",
            "pa_random_gbetavariate", "pa_random_glognormvariate", "pa_random_gparetovariate",
            "pa_random_gweibullvariate", "pa_random_gauss", "pa_random_expovariate",
            "pa_random_triangular", "pa_random_sample", "pa_random_choices",
        ),
        "uncataloged": {
            "pa_random_new_i64": "pi", "pa_random_new_auto": "p",
            "pa_random_seed_i64": "vpi", "pa_random_seed_auto": "vp",
            "pa_random_new": "pi", "pa_random_seed": "vpi",
            "pa_random_next": "fp", "pa_random_getrandbits": "ipi",
            "pa_random_randint": "ipii", "pa_random_randrange": "ipiii",
            "pa_random_choice": "ipp", "pa_random_shuffle": "vpp",
            "pa_random_uniform": "fpff", "pa_random_gseed_i64": "vi",
            "pa_random_gseed_auto": "v", "pa_random_gseed": "vi",
            "pa_random_gnext": "f", "pa_random_grandint": "iii",
            "pa_random_gchoice": "ip", "pa_random_guniform": "fff",
            "pa_random_gshuffle": "vp", "pa_random_randbytes": "pi",
            "pa_random_gnormalvariate": "fff", "pa_random_ggammavariate": "fff",
            "pa_random_gbetavariate": "fff", "pa_random_glognormvariate": "fff",
            "pa_random_gparetovariate": "ff", "pa_random_gweibullvariate": "fff",
            "pa_random_gauss": "fpff", "pa_random_expovariate": "fpf",
            "pa_random_triangular": "fpfff", "pa_random_sample": "pppi",
            "pa_random_choices": "pppi",
        },
        "guards": {
            "rt_mt_getrandbits": {"pa_panic_div0", "pa_panic_overflow"},
            "rt_mt_randbelow": {"pa_panic_div0", "pa_panic_overflow"},
            "rt_mt_shuffle": {"pa_panic_div0", "pa_panic_overflow"},
        },
    },
    "buffer_complex": {
        "source": SOURCE.with_name("buffer_complex.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_buffer_complex.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_buffer_complex.py",
        "kernels": {
            "rt_buffer_get_i64": ("i", "qi", (("pa_buffer_get_i64", "ipi"),)),
            "rt_buffer_set_i64": ("i", "mii", (("pa_buffer_set_i64", "vpii"),)),
            "rt_buffer_get_f64": ("f", "gi", (("pa_buffer_get_f64", "fpi"),)),
            "rt_buffer_set_f64": ("i", "rif", (("pa_buffer_set_f64", "vpif"),)),
            "rt_buffer_get_i32": ("i", "zi", (
                ("pa_buffer_get_i64", "ipi"), ("pa_buffer_get_f64", "fpi"))),
            "rt_buffer_get_u32": ("i", "zi", (
                ("pa_buffer_get_i64", "ipi"), ("pa_buffer_get_f64", "fpi"))),
            "rt_buffer_set_u32": ("i", "xii", (
                ("pa_buffer_set_i64", "vpii"), ("pa_buffer_set_f64", "vpif"))),
            "rt_complex_component": ("f", "iffffi", (
                ("pa_complex_add", "ppp"), ("pa_complex_sub", "ppp"),
                ("pa_complex_mul", "ppp"), ("pa_complex_div", "ppp"),
                ("pa_complex_neg", "pp"), ("pa_complex_conj", "pp"))),
            "rt_complex_eq": ("i", "ffff", (("pa_complex_eq", "ipp"),)),
            "rt_complex_truth": ("i", "ff", (("pa_complex_truth", "ip"),)),
        },
        "fallbacks": ("pa_buffer_get_i64", "pa_buffer_set_i64", "pa_buffer_get_f64",
                      "pa_buffer_set_f64", "pa_complex_add", "pa_complex_sub",
                      "pa_complex_mul", "pa_complex_div", "pa_complex_neg",
                      "pa_complex_conj", "pa_complex_eq", "pa_complex_truth"),
        "uncataloged": {},
        "guards": {},
    },
    "json_escape": {
        "source": SOURCE.with_name("json_escape.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_json_escape.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_json_escape.py",
        "kernels": {
            "rt_json_escape": ("i", "piiwi", (
                ("pa_json_dumps", "pipiip"), ("pa_json_dump", "iippii"),
                ("pa_json_dumps_any", "pii"), ("pa_json_dumps_any_flags", "piii"),
                ("pa_json_dump_any", "iipii"))),
        },
        "fallbacks": (
            "pa_json_dumps", "pa_json_dump", "pa_json_dumps_any",
            "pa_json_dumps_any_flags", "pa_json_dump_any",
        ),
        "uncataloged": {"pa_json_dumps_any": "pii"},
        "guards": {},
    },
    "math_isclose": {
        "source": SOURCE.with_name("math_isclose.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_math_isclose.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_math_isclose.py",
        "kernels": {"rt_math_isclose": ("i", "ffff", (("pa_math_isclose", "iffff"),))},
        "fallbacks": ("pa_math_isclose",),
        "uncataloged": {"pa_math_isclose": "iffff"},
        "guards": {},
    },
    "list_slice": {
        "source": SOURCE.with_name("list_slice.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_list_slice.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_list_slice.py",
        "kernels": {
            "rt_copy_words": ("i", "qioi", (("pa_list_copy", "pp"), ("pa_list_extend", "vpp"))),
            "rt_repeat_words": ("i", "qiioi", (("pa_list_repeat", "ppi"),)),
            "rt_repeat_inplace_words": ("i", "mii", (("pa_list_inplace_repeat", "vpi"),)),
            "rt_slice_bounds": ("i", "iiiioi", (("pa_list_slice", "ppiii"),)),
            "rt_slice_copy_words": ("i", "qiiioi", (("pa_list_slice", "ppiii"),)),
            "rt_shift_right_words": ("i", "mii", (("pa_list_insert", "vpiii"),)),
            "rt_shift_left_words": ("i", "mii", (("pa_list_del_index", "vpi"),)),
        },
        "fallbacks": ("pa_list_repeat", "pa_list_copy", "pa_list_slice", "pa_list_extend",
                      "pa_list_insert", "pa_list_del_index", "pa_list_inplace_repeat"),
        "uncataloged": {},
        "guards": {
            "rt_repeat_words": {"pa_panic_div0", "pa_panic_overflow"},
            "rt_slice_bounds": {"pa_panic_div0", "pa_panic_overflow"},
        },
    },
    "str_extra": {
        "source": SOURCE.with_name("str_extra.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_str_extra.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_str_extra.py",
        "kernels": {
            "rt_zfill": ("i", "piiiwi", (("pa_str_method", "ipiiii"),)),
            "rt_justify": ("i", "piipiiiwi", (("pa_str_method", "ipiiii"),)),
            "rt_affix_eq": ("i", "pipii", (("pa_str_method", "ipiiii"),)),
            "rt_expandtabs": ("i", "piiwi", (("pa_str_method", "ipiiii"),)),
            "rt_line_break": ("i", "piioi", (("pa_str_method", "ipiiii"),)),
            "rt_rfind_bytes": ("i", "pipi", (("pa_str_method", "ipiiii"),)),
            "rt_rsplit_space_step": ("i", "pioi", (("pa_str_method", "ipiiii"),)),
        },
        "fallbacks": ("pa_str_method",),
        "uncataloged": {},
        "guards": {
            "rt_justify": {"pa_panic_div0", "pa_panic_overflow"},
            "rt_expandtabs": {"pa_panic_div0", "pa_panic_overflow"},
        },
    },
    "str_parse": {
        "source": SOURCE.with_name("str_parse.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_str_parse.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_str_parse.py",
        "kernels": {
            "rt_parse_i64": ("i", "piioi", (("pa_str_to_i64", "ipi"),)),
            "rt_parse_f64_clinger": ("i", "piri", (("pa_str_to_f64", "fp"),)),
        },
        "fallbacks": ("pa_str_to_i64", "pa_str_to_f64"),
        "uncataloged": {},
        "guards": {},
    },
    "sort_scalar": {
        "source": SOURCE.with_name("sort_scalar.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_sort_scalar.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_sort_scalar.py",
        "kernels": {
            "rt_sort_i64": ("i", "mi", (("pa_list_sort", "vpip"), ("pa_list_sort_by_inplace", "vppip"))),
            "rt_sort_u64": ("i", "mi", (("pa_list_sort", "vpip"), ("pa_list_sort_by_inplace", "vppip"))),
            "rt_minmax_i64": ("i", "qii", (("pa_minmax_by_keys", "ippipi"),)),
        },
        "fallbacks": ("pa_list_sort", "pa_list_sort_by_inplace", "pa_minmax_by_keys"),
        "uncataloged": {},
        "guards": {
            "rt_sort_i64": {"pa_panic_div0", "pa_panic_overflow"},
            "rt_sort_u64": {"pa_panic_div0", "pa_panic_overflow"},
        },
    },
    "list_compare_extra": {
        "source": SOURCE.with_name("list_compare_extra.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_list_compare_extra.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_list_compare_extra.py",
        "kernels": {
            "rt_eq_words": ("i", "qqi", (("pa_list_eq", "ippp"),)),
            "rt_contains_words": ("i", "qii", (("pa_list_contains", "ipii"),)),
        },
        "fallbacks": ("pa_list_eq", "pa_list_contains"),
        "uncataloged": {},
        "guards": {},
    },
    "dict_int": {
        "source": SOURCE.with_name("dict_int.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_dict_int.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_dict_int.py",
        "kernels": {
            "rt_mix64": ("u", "u", (
                ("pa_dict_contains", "ipi"), ("pa_dict_get", "ipi"), ("pa_dict_get_or", "ipii"))),
            "rt_dict_lookup_i64": ("i", "xqiii", (
                ("pa_dict_contains", "ipi"), ("pa_dict_get", "ipi"), ("pa_dict_get_or", "ipii"))),
        },
        "fallbacks": ("pa_dict_contains", "pa_dict_get", "pa_dict_get_or"),
        "uncataloged": {},
        "guards": {},
    },
    "bigint_core": {
        "source": SOURCE.with_name("bigint_core.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_bigint_core.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_bigint_core.py",
        "kernels": {
            "rt_mag_cmp": ("i", "zizi", (("pa_big_cmp", "ipp"), ("pa_big_add", "ppp"), ("pa_big_sub", "ppp"))),
            "rt_mag_add": ("i", "xzizi", (("pa_big_add", "ppp"), ("pa_big_sub", "ppp"))),
            "rt_mag_sub": ("i", "xzizi", (("pa_big_add", "ppp"), ("pa_big_sub", "ppp"))),
            "rt_mag_mul": ("i", "xzizi", (("pa_big_mul", "ppp"),)),
            "rt_big_strip": ("i", "zi", (("pa_big_add", "ppp"), ("pa_big_sub", "ppp"), ("pa_big_mul", "ppp"))),
        },
        "fallbacks": ("pa_big_cmp", "pa_big_add", "pa_big_sub", "pa_big_mul", "pa_big_neg", "pa_big_abs"),
        "uncataloged": {},
        "guards": {},
    },
    "bigint_ops": {
        "source": SOURCE.with_name("bigint_ops.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_bigint_ops.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_bigint_ops.py",
        "kernels": {
            "rt_big_bitlen": ("i", "zi", (
                ("pa_big_lshift", "ppp"), ("pa_big_rshift", "ppp"), ("pa_big_to_base", "ppi"))),
            "rt_mag_div1": ("u", "xziu", (
                ("pa_big_floordiv", "ppp"), ("pa_big_mod", "ppp"), ("pa_big_str", "pp"))),
            "rt_mag_bitop": ("i", "xziiziii", (
                ("pa_big_and", "ppp"), ("pa_big_or", "ppp"), ("pa_big_xor", "ppp"))),
            "rt_mag_lshift": ("i", "xziii", (("pa_big_lshift", "ppp"),)),
            "rt_mag_rshift": ("i", "xziii", (("pa_big_rshift", "ppp"),)),
            "rt_big_to_base_digits": ("i", "ziiiwi", (("pa_big_to_base", "ppi"),)),
        },
        "fallbacks": (
            "pa_big_floordiv", "pa_big_mod", "pa_big_and", "pa_big_or", "pa_big_xor",
            "pa_big_lshift", "pa_big_rshift", "pa_big_str", "pa_big_to_base",
        ),
        "uncataloged": {},
        "guards": {"rt_mag_div1": {"pa_panic_div0", "pa_panic_overflow"}},
    },
    "bigint_extra": {
        "source": SOURCE.with_name("bigint_extra.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_bigint_extra.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_bigint_extra.py",
        "kernels": {
            "rt_mag_lshift_bits": ("i", "xzii", (
                ("pa_big_truediv", "fpp"), ("pa_big_cmp_f64", "ipf"))),
            "rt_mag_rshift_bits": ("i", "xzii", (("pa_big_truediv", "fpp"),)),
            "rt_mag_knuth_step": ("u", "xzii", (("pa_big_truediv", "fpp"),)),
            "rt_big_top64_sticky": ("u", "zii", (("pa_big_to_f64", "fp"),)),
            "rt_big_low_nonzero": ("i", "zii", (
                ("pa_big_exact_f64", "ipp"), ("pa_big_truediv", "fpp"))),
            "rt_big_parse_scan": ("i", "piioi", (
                ("pa_big_from_str", "ppi"), ("pa_big_from_cstr", "ppi"))),
            "rt_big_muladd1": ("i", "xiiuu", (
                ("pa_big_from_str", "ppi"), ("pa_big_from_cstr", "ppi"))),
        },
        "fallbacks": (
            "pa_big_truediv", "pa_big_to_f64", "pa_big_exact_f64",
            "pa_big_cmp_f64", "pa_big_from_str", "pa_big_from_cstr",
        ),
        "uncataloged": {
            "pa_big_exact_f64": "ipp",
            "pa_big_from_cstr": "ppi",
        },
        "guards": {"rt_mag_knuth_step": {"pa_panic_div0", "pa_panic_overflow"}},
    },
    "bigint_finish": {
        "source": SOURCE.with_name("bigint_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_bigint_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_bigint_finish.py",
        "kernels": {
            "rt_big_i64_to_limbs": ("i", "xi", (("pa_big_from_i64", "pi"),)),
            "rt_big_u64_to_limbs": ("i", "xu", (("pa_big_from_u64", "pi"),)),
            "rt_big_to_i64_wrap": ("i", "zii", (("pa_big_to_i64", "ip"),)),
            "rt_big_cmp_i64": ("i", "ziii", (("pa_big_cmp_i64", "ipi"),)),
            "rt_big_f64_shift_limbs": ("i", "xui", (("pa_big_from_f64", "pf"),)),
            "rt_big_round_bump": ("i", "uii", (("pa_big_round", "ppi"),)),
        },
        "fallbacks": (
            "pa_big_from_i64", "pa_big_from_u64", "pa_big_to_i64",
            "pa_big_cmp_i64", "pa_big_eq", "pa_big_truth",
            "pa_big_from_f64", "pa_big_not", "pa_big_pow",
            "pa_big_pow_mod", "pa_big_round",
        ),
        "uncataloged": {
            "pa_big_cmp_i64": "ipi",
            "pa_big_eq": "ipp",
        },
        "guards": {},
    },
    "slice_range": {
        "source": SOURCE.with_name("slice_range.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_slice_range.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_slice_range.py",
        "kernels": {
            "rt_range_minmax": ("i", "iiii", (
                ("pa_range_min_i64", "ip"), ("pa_range_max_i64", "ip"))),
            "rt_range_fill_words": ("i", "iiioi", (("pa_range_to_list", "pp"),)),
            "rt_bytes_unpack": ("i", "pioi", (("pa_bytes_to_list", "pp"),)),
            "rt_bytes_pack": ("i", "qiwi", (("pa_bytes_from_list", "pp"),)),
            "rt_range_eq_seq": ("i", "iiiiii", (("pa_range_eq", "ipp"),)),
            "rt_bytes_zero_fill": ("i", "wi", (("pa_bytes_zeros", "pi"),)),
        },
        "fallbacks": (
            "pa_slice_bound_opt", "pa_str_contains",
            "pa_range_len", "pa_range_first", "pa_range_step", "pa_range_stop",
            "pa_range_get", "pa_range_eq", "pa_range_min_i64", "pa_range_max_i64",
            "pa_range_to_list", "pa_bytes_to_list", "pa_bytes_from_list",
            "pa_bytes_zeros",
        ),
        "uncataloged": {
            "pa_range_min_i64": "ip",
            "pa_range_max_i64": "ip",
        },
        "guards": {},
    },
    "math_extra": {
        "source": SOURCE.with_name("math_extra.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_math_extra.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_math_extra.py",
        "kernels": {
            "rt_math_comb": ("i", "ii", (("pa_math_comb", "iii"),)),
            "rt_math_perm": ("i", "ii", (("pa_math_perm", "iii"),)),
            "rt_math_prod_i64": ("i", "qi", (("pa_math_prod", "ip"),)),
            "rt_math_sumprod_i64": ("i", "qqi", (("pa_math_sumprod", "ipp"),)),
            "rt_math_dist_sq": ("f", "ggi", (("pa_math_dist", "fpp"),)),
            "rt_math_fsum_add": ("i", "rif", (("pa_math_fsum", "fp"),)),
            "rt_math_fsum_finalize": ("f", "ri", (("pa_math_fsum", "fp"),)),
            "rt_math_floor_div_adj": ("f", "fff", (("pa_math_floor_div", "fff"),)),
            "rt_bytes_at_norm": ("i", "ii", (("pa_bytes_at", "ipi"),)),
        },
        "fallbacks": (
            "pa_math_floor_div", "pa_math_float_mod", "pa_math_fabs",
            "pa_float_is_integer", "pa_math_copysign", "pa_math_ulp",
            "pa_math_fsum", "pa_math_comb", "pa_math_perm",
            "pa_math_prod", "pa_math_sumprod", "pa_math_dist",
            "pa_bytes_at", "pa_int_from_f64_check",
        ),
        "uncataloged": {
            "pa_math_floor_div": "fff",
            "pa_math_float_mod": "fff",
            "pa_math_copysign": "fff",
            "pa_math_ulp": "ff",
            "pa_math_fsum": "fp",
            "pa_math_comb": "iii",
            "pa_math_perm": "iii",
            "pa_math_prod": "ip",
            "pa_math_sumprod": "ipp",
            "pa_math_dist": "fpp",
            "pa_int_from_f64_check": "vf",
        },
        "guards": {
            "rt_math_comb": {"pa_panic_div0", "pa_panic_overflow"},
        },
    },
    "str_repr_bytes": {
        "source": SOURCE.with_name("str_repr_bytes.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_str_repr_bytes.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_str_repr_bytes.py",
        "kernels": {
            "rt_bytes_repr_quote": ("i", "pi", (("pa_repr_bytes", "pp"),)),
            "rt_bytes_repr_write": ("i", "piiwi", (("pa_repr_bytes", "pp"),)),
        },
        "fallbacks": ("pa_repr_bytes",),
        "uncataloged": {},
        "guards": {},
    },
    "str_numconv_extra": {
        "source": SOURCE.with_name("str_numconv_extra.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_str_numconv_extra.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_str_numconv_extra.py",
        "kernels": {
            "rt_round_dec_write": ("i", "piiiwi", (("pa_round_f64", "ffi"),)),
            "rt_float_hex_pad": ("i", "piwi", (("pa_float_hex", "pf"),)),
        },
        "fallbacks": (
            "pa_str_from_bool", "pa_str_from_none",
            "pa_float_hex", "pa_round_f64",
        ),
        "uncataloged": {
            "pa_str_from_bool": "pi",
            "pa_str_from_none": "p",
        },
        "guards": {},
    },
    "deque_finish": {
        "source": SOURCE.with_name("deque_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_deque_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_deque_finish.py",
        "kernels": {
            "rt_dq_norm_idx": ("i", "ii", (
                ("pa_deque_get", "ipi"), ("pa_deque_set", "vpii"))),
            "rt_dq_ring_slot": ("i", "iii", (
                ("pa_deque_pop", "ip"), ("pa_deque_popleft", "ip"),
                ("pa_deque_get", "ipi"), ("pa_deque_set", "vpii"))),
            "rt_dq_count_i64": ("i", "qiiii", (("pa_deque_count", "ipii"),)),
            "rt_dq_index_i64": ("i", "qiiii", (("pa_deque_index", "ipii"),)),
        },
        "fallbacks": (
            "pa_deque_new", "pa_deque_from_list", "pa_deque_pop",
            "pa_deque_popleft", "pa_deque_len", "pa_deque_maxlen",
            "pa_deque_get", "pa_deque_set", "pa_deque_clear",
            "pa_deque_extend", "pa_deque_extendleft", "pa_deque_count",
            "pa_deque_index",
        ),
        "uncataloged": {
            "pa_deque_new": "pi",
            "pa_deque_from_list": "ppi",
            "pa_deque_pop": "ip",
            "pa_deque_popleft": "ip",
            "pa_deque_len": "ip",
            "pa_deque_maxlen": "ip",
            "pa_deque_get": "ipi",
            "pa_deque_set": "vpii",
            "pa_deque_clear": "vp",
            "pa_deque_extend": "vpp",
            "pa_deque_extendleft": "vpp",
            "pa_deque_count": "ipii",
            "pa_deque_index": "ipii",
        },
        "guards": {},
    },
    "slice_finish": {
        "source": SOURCE.with_name("slice_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_slice_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_slice_finish.py",
        "kernels": {
            "rt_range_calc_len": ("i", "iii", (("pa_range_new", "piii"),)),
            "rt_slice_del_hit": ("i", "iiii", (("pa_list_slice_del", "vpiii"),)),
            "rt_slice_del_compact_words": ("i", "miiii", (("pa_list_slice_del", "vpiii"),)),
            "rt_slice_shift_words": ("i", "miii", (("pa_list_slice_assign", "vpiiip"),)),
        },
        "fallbacks": (
            "pa_is_slice", "pa_slice_new", "pa_slice_field",
            "pa_list_slice_assign", "pa_list_slice_del",
            "pa_str_to_list", "pa_str_wrap_list",
            "pa_range_new", "pa_range_repr",
        ),
        "uncataloged": {
            "pa_list_slice_assign": "vpiiip",
        },
        "guards": {
            "rt_range_calc_len": {"pa_panic_div0", "pa_panic_overflow"},
            "rt_slice_del_hit": {"pa_panic_div0", "pa_panic_overflow"},
            "rt_slice_del_compact_words": {"pa_panic_div0", "pa_panic_overflow"},
        },
    },
    "str_numconv_finish": {
        "source": SOURCE.with_name("str_numconv_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_str_numconv_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_str_numconv_finish.py",
        "kernels": {
            "rt_f64_trim_ws": ("i", "pi", (("pa_float_fromhex", "fp"),)),
            "rt_f64_fmt_assemble": ("i", "piwi", (("pa_str_from_f64", "pf"),)),
        },
        "fallbacks": ("pa_float_fromhex", "pa_str_from_f64"),
        "uncataloged": {"pa_str_from_f64": "pf"},
        "guards": {
            "rt_f64_fmt_assemble": {"pa_panic_div0", "pa_panic_overflow"},
        },
    },
    "dict_set_ops": {
        "source": SOURCE.with_name("dict_set_ops.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_dict_set_ops.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_dict_set_ops.py",
        "kernels": {
            "rt_set_key_type_ok": ("i", "iii", (("pa_set_check_keys", "vpi"),)),
        },
        "fallbacks": (
            "pa_set_convert_keys", "pa_set_check_keys",
            "pa_set_intersect_update", "pa_set_difference_update",
            "pa_set_symdiff_update", "pa_set_union",
            "pa_set_intersection", "pa_set_difference", "pa_set_symdiff",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "datetime_finish": {
        "source": SOURCE.with_name("datetime_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_datetime_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_datetime_finish.py",
        "kernels": {
            "rt_dt_days_from_civil": ("i", "iii", (("pa_datetime_strftime", "ppp"),)),
            "rt_dt_strftime_scan": ("i", "piiwi", (("pa_datetime_strftime", "ppp"),)),
            "rt_dt_strip_sentinel": ("i", "piwi", (("pa_datetime_strftime", "ppp"),)),
            "rt_td_field_idx": ("i", "iiii", (("pa_timedelta_field", "ipi"),)),
        },
        "fallbacks": (
            "pa_datetime_isoformat", "pa_datetime_str", "pa_datetime_strftime",
            "pa_timedelta_field", "pa_timedelta_floordiv_int",
            "pa_timedelta_truediv_int", "pa_timedelta_floordiv_td",
            "pa_timedelta_truediv_td", "pa_timedelta_str",
        ),
        "uncataloged": {},
        "guards": {
            "rt_dt_days_from_civil": {"pa_panic_div0", "pa_panic_overflow"},
            "rt_dt_strftime_scan": {"pa_panic_div0", "pa_panic_overflow"},
        },
    },
    "stdlib_finish": {
        "source": SOURCE.with_name("stdlib_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_stdlib_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_stdlib_finish.py",
        "kernels": {
            "rt_stdlib_clamp_nonneg": ("i", "i", (("pa_itertools_repeat", "piii"),)),
            "rt_stdlib_max_len": ("i", "qi", (
                ("pa_itertools_zip_longest", "ppi"),
                ("pa_itertools_zip_longest_fill", "ppii"))),
            "rt_stdlib_take_n": ("i", "ii", (("pa_collections_most_common", "ppi"),)),
        },
        "fallbacks": (
            "pa_iter_chain_from_iterable", "pa_itertools_chain",
            "pa_itertools_repeat", "pa_itertools_zip_longest",
            "pa_itertools_zip_longest_fill", "pa_collections_counter",
            "pa_collections_most_common",
        ),
        "uncataloged": {
            "pa_itertools_repeat": "piii",
            "pa_itertools_zip_longest": "ppi",
            "pa_itertools_zip_longest_fill": "ppii",
            "pa_collections_most_common": "ppi",
        },
        "guards": {},
    },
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
    "list_iter_core": {
        "source": SOURCE.with_name("list_iter_core.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_list_iter_core.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_list_iter_core.py",
        "kernels": {
            "rt_zip_min_len": ("i", "qi", (("pa_zipn_list", "pp"),)),
            "rt_zip_pair_kind": ("i", "ii", (("pa_zip2_list", "ppp"),)),
            "rt_zip_all_kind": ("i", "qi", (("pa_zipn_list", "pp"),)),
            "rt_enum_pair_kind": ("i", "i", (("pa_enumerate_list_start", "ppi"),)),
        },
        "fallbacks": (
            "pa_any_as_list", "pa_zip_star", "pa_enumerate_list_start",
            "pa_enumerate_list", "pa_zipn_list", "pa_zip2_list",
            "pa_zipn_list_strict", "pa_zip2_list_strict",
        ),
        "uncataloged": {
            "pa_any_as_list": "pi",
        },
        "guards": {},
    },
    "list_text_sb": {
        "source": SOURCE.with_name("list_text_sb.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_list_text_sb.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_list_text_sb.py",
        "kernels": {
            "rt_sb_grow_cap": ("i", "ii", (
                ("pa_sb_append", "vppi"), ("pa_sb_append2", "vppi"))),
            "rt_sb_copy_bytes": ("i", "piiwi", (
                ("pa_sb_append", "vppi"), ("pa_sb_finish", "ip"),
                ("pa_sb_append2", "vppi"), ("pa_sb_finish2", "ip"))),
            "rt_sb_delta_pub": ("i", "ii", (("pa_sb_append2", "vppi"),)),
        },
        "fallbacks": (
            "pa_sb_append", "pa_sb_finish", "pa_sb_append2", "pa_sb_finish2",
        ),
        "uncataloged": {
            "pa_sb_append": "vppi",
            "pa_sb_finish": "ip",
            "pa_sb_append2": "vppi",
            "pa_sb_finish2": "ip",
        },
        "guards": {},
    },
    "format_extra": {
        "source": SOURCE.with_name("format_extra.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_format_extra.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_format_extra.py",
        "kernels": {
            "rt_fmt_group_float_write": ("i", "piiwi", (("pa_fmt_f64", "pfp"),)),
            "rt_fmt_big_group_write": ("i", "piiiwi", (("pa_big_fmt", "ppp"),)),
            "rt_fmt_pct_uint_write": ("i", "uiiwi", (("pa_percent_format", "ppppi"),)),
            "rt_fmt_truth_kind": ("i", "iii", (("pa_truth_unknown", "ii"),)),
        },
        "fallbacks": (
            "pa_big_fmt", "pa_fmt_f64", "pa_fmt_str", "pa_fmt_complex",
            "pa_percent_format", "pa_truth_unknown", "pa_print_any_repr",
        ),
        "uncataloged": {
            "pa_fmt_complex": "ppp",
        },
        "guards": {
            "rt_fmt_group_float_write": {"pa_panic_div0", "pa_panic_overflow"},
            "rt_fmt_big_group_write": {"pa_panic_div0", "pa_panic_overflow"},
            "rt_fmt_pct_uint_write": {"pa_panic_div0", "pa_panic_overflow"},
        },
    },
    "path_pure": {
        "source": SOURCE.with_name("path_pure.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_path_pure.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_path_pure.py",
        "kernels": {
            "rt_path_norm_posix": ("i", "piwi", (("pa_path_new", "pp"),)),
            "rt_path_last_seg_posix": ("i", "pi", (("pa_path_with_name", "ppp"),)),
            "rt_path_parent_cut_posix": ("i", "pi", (
                ("pa_path_parent", "pp"), ("pa_path_parents", "pp"))),
            "rt_path_suffix_cut_posix": ("i", "pi", (("pa_path_with_suffix", "ppp"),)),
            "rt_path_has_slash": ("i", "pi", (("pa_path_with_name", "ppp"),)),
            "rt_path_rel_prefix_len": ("i", "pipi", (("pa_path_relative_to", "ppp"),)),
        },
        "fallbacks": (
            "pa_path_new", "pa_path_str", "pa_any_path_str",
            "pa_path_join", "pa_path_with_suffix", "pa_path_with_name",
            "pa_path_parts", "pa_path_parent", "pa_path_parents",
            "pa_path_cmp", "pa_path_is_absolute", "pa_path_relative_to",
        ),
        "uncataloged": {
            "pa_any_path_str": "pi",
        },
        "guards": {},
    },
    "math_ratio": {
        "source": SOURCE.with_name("math_ratio.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_math_ratio.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_math_ratio.py",
        "kernels": {
            "rt_ratio_reduce_pow2": ("i", "uioi", (("pa_float_as_integer_ratio", "if"),)),
            "rt_math_clamp_i32": ("i", "i", (("pa_math_ldexp", "ffi"),)),
            "rt_math_f2i_status": ("i", "f", (
                ("pa_math_floor", "if"), ("pa_math_ceil", "if"),
                ("pa_math_trunc", "if"))),
        },
        "fallbacks": (
            "pa_int_as_integer_ratio", "pa_float_as_integer_ratio",
            "pa_math_floor", "pa_math_ceil", "pa_math_trunc",
            "pa_math_nextafter", "pa_math_remainder", "pa_math_ldexp",
            "pa_math_fma", "pa_math_frexp", "pa_math_modf",
        ),
        "uncataloged": {
            "pa_int_as_integer_ratio": "ii",
            "pa_float_as_integer_ratio": "if",
            "pa_math_floor": "if",
            "pa_math_ceil": "if",
            "pa_math_trunc": "if",
            "pa_math_nextafter": "fff",
            "pa_math_remainder": "fff",
            "pa_math_ldexp": "ffi",
            "pa_math_fma": "ffff",
            "pa_math_frexp": "pf",
            "pa_math_modf": "pf",
        },
        "guards": {},
    },
    "str_repr_finish": {
        "source": SOURCE.with_name("str_repr_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_str_repr_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_str_repr_finish.py",
        "kernels": {
            "rt_repr_any_kind_class": ("i", "i", (
                ("pa_repr_any", "pi"), ("pa_repr_set", "pp"),
                ("pa_repr_dict_any", "pp"))),
            "rt_repr_tuple_need_comma": ("i", "i", (
                ("pa_repr_any_t", "pii"), ("pa_repr_tuple", "ppi"))),
        },
        "fallbacks": (
            "pa_repr_any", "pa_repr_set", "pa_repr_any_t",
            "pa_print_any_repr_t", "pa_repr_dict_any",
            "pa_repr_tuple", "pa_str_any",
        ),
        "uncataloged": {
            "pa_repr_any": "pi",
            "pa_repr_set": "pp",
            "pa_repr_any_t": "pii",
            "pa_print_any_repr_t": "vii",
            "pa_repr_dict_any": "pp",
            "pa_repr_tuple": "ppi",
            "pa_str_any": "pi",
        },
        "guards": {},
    },
    "sha256": {
        "source": SOURCE.with_name("sha256.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_sha256.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_sha256.py",
        "kernels": {
            "rt_sha256_block": ("i", "xzp", (("pa_sha256_digest", "pp"),)),
            "rt_sha256_hex": ("i", "piwi", (("pa_sha256_hex", "pp"),)),
        },
        "fallbacks": ("pa_sha256_digest", "pa_sha256_hex"),
        "uncataloged": {},
        "guards": {},
    },
    "complex_finish": {
        "source": SOURCE.with_name("complex_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_complex_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_complex_finish.py",
        "kernels": {
            "rt_complex_fmt_mode": ("i", "ii", (("pa_complex_str", "pp"),)),
        },
        "fallbacks": (
            "pa_complex_new", "pa_complex_real", "pa_complex_imag",
            "pa_complex_abs", "pa_complex_str",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "buffer_finish": {
        "source": SOURCE.with_name("buffer_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_buffer_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_buffer_finish.py",
        "kernels": {
            "rt_buffer_elem_size": ("i", "i", (("pa_buffer_new", "pii"),)),
        },
        "fallbacks": (
            "pa_buffer_new", "pa_buffer_release_data", "pa_buffer_data",
            "pa_buffer_len", "pa_buffer_elem_kind",
        ),
        "uncataloged": {
            "pa_buffer_release_data": "vp",
            "pa_buffer_data": "pp",
            "pa_buffer_elem_kind": "ip",
        },
        "guards": {},
    },
    "templ_core": {
        "source": SOURCE.with_name("templ_core.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_templ_core.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_templ_core.py",
        "kernels": {
            "rt_templ_write_u64": ("i", "uwi", (("pa_template_repr", "ii"),)),
        },
        "fallbacks": (
            "pa_template_new", "pa_interp_new", "pa_template_strings",
            "pa_template_interps", "pa_template_values", "pa_interp_value",
            "pa_interp_expr", "pa_interp_conv", "pa_interp_fmt",
            "pa_template_repr",
        ),
        "uncataloged": {
            "pa_template_repr": "ii",
        },
        "guards": {
            "rt_templ_write_u64": {"pa_panic_div0", "pa_panic_overflow"},
        },
    },
    "list_compare_finish": {
        "source": SOURCE.with_name("list_compare_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_list_compare_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_list_compare_finish.py",
        "kernels": {
            "rt_list_str_ptr_hit": ("i", "qii", (("pa_list_contains_str", "ipp"),)),
        },
        "fallbacks": ("pa_list_contains_str",),
        "uncataloged": {},
        "guards": {},
    },
    "sort_finish": {
        "source": SOURCE.with_name("sort_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_sort_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_sort_finish.py",
        "kernels": {
            "rt_sort_need_work": ("i", "i", (
                ("pa_sorted_list", "ppip"), ("pa_list_sorted_by", "pppip"))),
        },
        "fallbacks": ("pa_sorted_list", "pa_list_sorted_by"),
        "uncataloged": {},
        "guards": {},
    },
    "class_guard_nested": {
        "source": SOURCE.with_name("class_guard_nested.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_class_guard_nested.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_class_guard_nested.py",
        "kernels": {
            "rt_dd_parse_all": ("i", "pim", (("pa_dyn_check_nested", "vpp"),)),
        },
        "fallbacks": ("pa_dyn_check_nested",),
        "uncataloged": {},
        "guards": {},
    },
    "any_num_cmp": {
        "source": SOURCE.with_name("any_num_cmp.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_any_num_cmp.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_any_num_cmp.py",
        "kernels": {
            "rt_num_cmp_i64_f64": ("i", "iu", (
                ("pa_num_cmp_i64_f64", "iif"), ("pa_num_cmp_words", "iiiii"),
                ("pa_num_probe_key", "iiip"))),
            "rt_any_cmp_result": ("i", "ii", (
                ("pa_any_cmp", "iiiiii"), ("pa_any_cmp_t", "iiiiii"))),
            "rt_any_word_bitop": ("i", "iii", (
                ("pa_any_big_binary", "iiiiii"), ("pa_any_big_binary_t", "diiiii"))),
            "rt_any_int_floordiv_ok": ("i", "ii", (
                ("pa_any_arith", "iiiiii"), ("pa_any_arith_t", "diiiiii"))),
            "rt_any_encode_int_word": ("u", "iii", (
                ("pa_any_encode_int", "ii"),)),
            "rt_any_nanbox_tag_class": ("i", "uii", (
                ("pa_nanbox_print_prep", "ii"), ("pa_any_is_str", "ii"),
                ("pa_any_kind_probe", "ii"), ("pa_any_to_f64", "fi"),
                ("pa_any_to_i64", "ii"), ("pa_any_index_i64", "ii"),
                ("pa_any_to_big", "pi"))),
            "rt_any_arith_use_float": ("i", "iii", (
                ("pa_any_arith", "iiiiii"), ("pa_any_arith_t", "diiiiii"))),
        },
        "fallbacks": (
            "pa_num_cmp_i64_f64", "pa_num_cmp_words", "pa_num_probe_key",
            "pa_any_arith", "pa_any_arith_t", "pa_any_neg", "pa_any_neg_t",
            "pa_any_cmp", "pa_any_cmp_t",
            "pa_any_big_binary", "pa_any_big_binary_t",
            "pa_any_invert", "pa_any_invert_t",
            "pa_any_to_f64", "pa_any_to_f64_t",
            "pa_any_to_i64", "pa_any_to_i64_t",
            "pa_any_index_i64", "pa_any_to_big",
            "pa_dyn_unbox_f64", "pa_any_box_int",
            "pa_any_int_box_value", "pa_any_intlike_box_value",
            "pa_any_is_str", "pa_any_is_float", "pa_any_is_float_t",
            "pa_any_kind_probe", "pa_any_encode_int", "pa_any_encode_f64",
            "pa_nanbox_print_prep",
        ),
        "uncataloged": {
            "pa_num_cmp_words": "iiiii",
            "pa_num_probe_key": "iiip",
            "pa_dyn_unbox_f64": "fi",
            "pa_any_box_int": "ii",
            "pa_any_int_box_value": "iip",
            "pa_any_intlike_box_value": "iip",
            "pa_any_is_str": "ii",
            "pa_any_kind_probe": "ii",
            "pa_any_encode_int": "ii",
            "pa_any_encode_f64": "if",
            "pa_nanbox_print_prep": "ii",
        },
        "guards": {},
    },
    "dict_core": {
        "source": SOURCE.with_name("dict_core.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_dict_core.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_dict_core.py",
        "kernels": {
            "rt_dict_big_fits_i64": ("i", "zioi", (("pa_dict_set", "vpii"),)),
            "rt_dict_big_hash": ("u", "zi", (("pa_dict_set", "vpii"),)),
            "rt_dict_idx_make": ("i", "ui", (("pa_dict_set", "vpii"),)),
            "rt_dict_place_slot": ("i", "ziu", (("pa_dict_set", "vpii"),)),
            "rt_dict_lookup_slot": ("i", "ziui", (
                ("pa_dict_remove", "vpii"), ("pa_dict_clear", "vp"),
                ("pa_dict_pop", "ipiii"), ("pa_dict_popitem", "pp"),
                ("pa_dict_pop_last", "ip"))),
            "rt_dict_resize_icap": ("i", "iii", (("pa_dict_set", "vpii"),)),
            "rt_dict_reserve_icap": ("i", "ii", (
                ("pa_dict_copy", "pp"), ("pa_dict_update", "vpp"),
                ("pa_dict_from_pairs", "ppiiiii"), ("pa_set_from_list", "ppiiii"))),
            "rt_dict_own_to_list_kind": ("i", "i", (
                ("pa_dict_keys", "pp"), ("pa_dict_values", "pp"))),
        },
        "fallbacks": (
            "pa_dict_mark_flags", "pa_dict_new", "pa_dict_set",
            "pa_dict_set_default_factory", "pa_dict_try_get",
            "pa_dict_get_scalar", "pa_dict_get_opt",
            "pa_dict_contains_numeric", "pa_dict_get_numeric",
            "pa_dict_get_opt_numeric", "pa_dict_get_or_numeric",
            "pa_dict_get_scalar_numeric",
            "pa_dict_keys", "pa_dict_values", "pa_dict_items", "pa_dict_eq",
            "pa_dict_update", "pa_dict_update_f64", "pa_dict_update_i2f",
            "pa_dict_update_none", "pa_dict_update_bool",
            "pa_dict_copy", "pa_dict_from_pairs", "pa_set_from_list",
            "pa_dict_pop_dynamic", "pa_dict_pop", "pa_dict_popitem",
            "pa_dict_pop_last", "pa_dict_remove", "pa_dict_version",
            "pa_dict_clear", "pa_dict_bump",
        ),
        "uncataloged": {
            "pa_dict_set_default_factory": "vpi",
        },
        "guards": {},
    },
    "list_core": {
        "source": SOURCE.with_name("list_core.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_list_core.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_list_core.py",
        "kernels": {
            "rt_list_norm_idx": ("i", "ii", (
                ("pa_list_get", "ipi"), ("pa_tuple_dynamic_get", "ipip"),
                ("pa_list_set", "vpiii"))),
            "rt_list_grow_cap": ("i", "ii", (("pa_list_copy_range", "vppiii"),)),
            "rt_list_prep_plan": ("i", "iiioi", (("pa_list_prep", "vpiii"),)),
            "rt_list_store_kind_plan": ("i", "iiiioi", (("pa_list_store_kind", "vpiii"),)),
            "rt_list_bits_set_range": ("i", "xii", (("pa_list_fill", "vpiii"),)),
            "rt_list_fill_words": ("i", "mii", (("pa_list_fill", "vpiii"),)),
            "rt_list_slice_reuse_ok": ("i", "iiiiiiiiii", (("pa_list_slice_reuse_do", "ippiii"),)),
            "rt_list_dyn_arg_ok": ("i", "ii", (("pa_dyn_list_arg_check", "vpi"),)),
        },
        "fallbacks": (
            "pa_dyn_list_arg_check", "pa_list_prep", "pa_list_store_kind",
            "pa_list_fill", "pa_list_copy_range", "pa_list_slice_reuse_do",
            "pa_list_get", "pa_tuple_dynamic_get", "pa_list_set",
            "pa_list_set_len",
        ),
        "uncataloged": {
            "pa_list_store_kind": "vpiii",
            "pa_list_slice_reuse_do": "ippiii",
        },
        "guards": {},
    },
    "str_methods_finish": {
        "source": SOURCE.with_name("str_methods_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_str_methods_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_str_methods_finish.py",
        "kernels": {
            "rt_capwords": ("i", "piwi", (("pa_str_capwords", "pp"),)),
            "rt_cp_scan": ("i", "piioi", (
                ("pa_str_char_at", "ppi"), ("pa_str_char_at_cursor", "ppip"))),
            "rt_cp_decode": ("i", "piioi", (("pa_str_char_at_cursor", "ppip"),)),
        },
        "fallbacks": (
            "pa_len_bytes", "pa_str_capwords", "pa_str_char_at",
            "pa_str_char_at_cursor", "pa_strvec_split", "pa_strvec_split_read",
        ),
        "uncataloged": {
            "pa_str_char_at": "ppi",
        },
        "guards": {},
    },
    "str_codec_finish": {
        "source": SOURCE.with_name("str_codec_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_str_codec_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_str_codec_finish.py",
        "kernels": {
            "rt_codec_arg_tname": ("i", "iiii", (("pa_codec_arg_str", "piiii"),)),
        },
        "fallbacks": ("pa_str_encode", "pa_codec_arg_str"),
        "uncataloged": {},
        "guards": {},
    },
    "os_path_finish": {
        "source": SOURCE.with_name("os_path_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_os_path_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_os_path_finish.py",
        "kernels": {
            "rt_path_join_append": ("i", "piiiwi", (
                ("pa_os_path_join", "pp"),)),
            "rt_path_relpath_write": ("i", "pipiwi", (
                ("pa_os_path_relpath", "ppp"),)),
            "rt_path_expand_user": ("i", "pipiiwi", (
                ("pa_os_path_expanduser", "pp"),)),
        },
        "fallbacks": (
            "pa_os_path_join", "pa_os_path_abspath", "pa_os_path_relpath",
            "pa_os_path_expanduser", "pa_os_path_realpath",
        ),
        "uncataloged": {
            "pa_os_path_join": "pp",
            "pa_os_path_abspath": "pp",
            "pa_os_path_relpath": "ppp",
            "pa_os_path_expanduser": "pp",
            "pa_os_path_realpath": "pp",
        },
        "guards": {},
    },
    "closure_finish": {
        "source": SOURCE.with_name("closure_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_closure_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_closure_finish.py",
        "kernels": {
            "rt_closure_size": ("i", "i", (("pa_closure_new", "pii"),)),
        },
        "fallbacks": ("pa_closure_new",),
        "uncataloged": {},
        "guards": {},
    },
    "del_finish": {
        "source": SOURCE.with_name("del_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_del_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_del_finish.py",
        "kernels": {
            "rt_del_should_call": ("i", "ii", (("pa_instance_call_del", "vp"),)),
        },
        "fallbacks": ("pa_instance_call_del",),
        "uncataloged": {
            "pa_instance_call_del": "vp",
        },
        "guards": {},
    },
    "str_core_finish": {
        "source": SOURCE.with_name("str_core_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_str_core_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_str_core_finish.py",
        "kernels": {
            "rt_chr_valid": ("i", "i", (("pa_chr", "pi"),)),
            "rt_text_park_ok": ("i", "iiii", (("pa_text_release", "vp"),)),
            "rt_text_reserve_limit": ("i", "ii", (("pa_text_reserve", "ppi"),)),
            "rt_text_grow_cap": ("i", "iii", (("pa_text_reserve", "ppi"),)),
        },
        "fallbacks": (
            "pa_chr", "pa_sys_intern", "pa_text_release",
            "pa_text_reserve", "pa_text_shutdown",
        ),
        "uncataloged": {
            "pa_sys_intern": "pp",
            "pa_text_release": "vp",
            "pa_text_reserve": "ppi",
            "pa_text_shutdown": "v",
        },
        "guards": {},
    },
    "list_text_finish": {
        "source": SOURCE.with_name("list_text_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_list_text_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_list_text_finish.py",
        "kernels": {
            "rt_strvec_should_compact": ("i", "iii", (
                ("pa_strvec_set", "vpii"), ("pa_strvec_append", "vpii"),
                ("pa_strvec_push_span", "vppi"))),
            "rt_strvec_append_fallback": ("i", "iiii", (
                ("pa_strvec_append", "vpii"),)),
            "rt_strvec_put_plan": ("i", "ii", (("pa_strvec_set", "vpii"),)),
            "rt_strvec_push_span_ok": ("i", "iii", (
                ("pa_strvec_push_span", "vppi"),)),
        },
        "fallbacks": (
            "pa_strvec_set", "pa_strvec_append", "pa_strvec_get",
            "pa_strvec_snapshot", "pa_strvec_push_span",
        ),
        "uncataloged": {
            "pa_strvec_push_span": "vppi",
        },
        "guards": {},
    },
    "time_finish": {
        "source": SOURCE.with_name("time_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_time_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_time_finish.py",
        "kernels": {
            "rt_time_ts_double": ("f", "ii", (
                ("pa_time_time", "f"), ("pa_time_process_time", "f"),
                ("pa_time_monotonic", "f"), ("pa_time_perf_counter", "f"))),
            "rt_time_ts_ns": ("i", "ii", (
                ("pa_time_time_ns", "i"), ("pa_time_monotonic_ns", "i"),
                ("pa_time_perf_counter_ns", "i"))),
            "rt_time_ts_status": ("i", "f", (
                ("pa_time_gmtime_at", "pf"), ("pa_time_localtime_at", "pf"))),
            "rt_time_sleep_ok": ("i", "f", (("pa_time_sleep", "vf"),)),
            "rt_time_civil_days": ("i", "iii", (("pa_time_gmtime_at", "pf"),)),
            "rt_time_month_days": ("i", "ii", (("pa_time_gmtime_at", "pf"),)),
            "rt_time_wday": ("i", "i", (("pa_time_gmtime_at", "pf"),)),
        },
        "fallbacks": (
            "pa_time_time", "pa_time_time_ns", "pa_time_monotonic_ns",
            "pa_time_perf_counter_ns", "pa_time_process_time", "pa_time_monotonic",
            "pa_time_perf_counter", "pa_time_sleep", "pa_time_localtime_now",
            "pa_time_gmtime_now", "pa_time_localtime_at", "pa_time_gmtime_at",
            "pa_time_localtime", "pa_time_gmtime", "pa_time_strptime",
            "pa_time_strftime", "pa_time_mktime",
        ),
        "uncataloged": {
            "pa_time_time": "f",
            "pa_time_process_time": "f",
            "pa_time_monotonic": "f",
            "pa_time_time_ns": "i",
            "pa_time_monotonic_ns": "i",
            "pa_time_perf_counter_ns": "i",
            "pa_time_gmtime_at": "pf",
            "pa_time_localtime_at": "pf",
            "pa_time_sleep": "vf",
        },
        "guards": {},
    },
    "class_container_finish": {
        "source": SOURCE.with_name("class_container_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_class_container_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_class_container_finish.py",
        "kernels": {
            "rt_any_iter_plan": ("i", "iii", (("pa_any_iter_list", "pi"),)),
            "rt_any_index_plan": ("i", "iii", (("pa_any_index", "iii"),)),
            "rt_any_len_plan": ("i", "iii", (("pa_any_len", "ii"),)),
            "rt_any_contains_plan": ("i", "iii", (("pa_any_contains", "iii"),)),
            "rt_any_setindex_plan": ("i", "iii", (("pa_any_setindex", "iiii"),)),
            "rt_any_delindex_plan": ("i", "iii", (("pa_any_delindex", "iii"),)),
            "rt_any_iter_list_t_plan": ("i", "iii", (("pa_any_iter_list_t", "pii"),)),
            "rt_any_dict_items_plan": ("i", "iiii", (("pa_any_dict_items", "pii"),)),
        },
        "fallbacks": (
            "pa_any_iter_list", "pa_any_index", "pa_any_len",
            "pa_any_contains", "pa_any_setindex", "pa_any_delindex",
            "pa_any_iter_list_t", "pa_any_dict_items",
        ),
        "uncataloged": {
            "pa_any_iter_list_t": "pii",
        },
        "guards": {},
    },
    "json_finish": {
        "source": SOURCE.with_name("json_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_json_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_json_finish.py",
        "kernels": {
            "rt_json_type_name_id": ("i", "i", (("pa_json_op", "iiiii"),)),
            "rt_json_truthy_action": ("i", "i", (("pa_json_op", "iiiii"),)),
            "rt_json_len_action": ("i", "i", (("pa_json_op", "iiiii"),)),
            "rt_json_get_action": ("i", "i", (("pa_json_op", "iiiii"),)),
            "rt_json_dict_key_ok": ("i", "ii", (("pa_json_op", "iiiii"),)),
            "rt_json_seq_key_ok": ("i", "i", (("pa_json_op", "iiiii"),)),
            "rt_json_as_int_action": ("i", "i", (("pa_json_op", "iiiii"),)),
            "rt_json_as_double_action": ("i", "i", (("pa_json_op", "iiiii"),)),
            "rt_json_miss_action": ("i", "ii", (("pa_json_op", "iiiii"),)),
        },
        "fallbacks": ("pa_json_op",),
        "uncataloged": {},
        "guards": {},
    },
    "math_finish": {
        "source": SOURCE.with_name("math_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_math_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_math_finish.py",
        "kernels": {
            "rt_math_result_check": ("i", "uu", (
                ("pa_math_sin", "ff"), ("pa_math_cos", "ff"), ("pa_math_tan", "ff"),
                ("pa_math_cosh", "ff"), ("pa_math_sinh", "ff"), ("pa_math_exp", "ff"),
                ("pa_math_exp2", "ff"), ("pa_math_expm1", "ff"), ("pa_math_pow", "fff"))),
            "rt_math_pow_overflow": ("i", "uuu", (("pa_math_float_pow", "fff"),)),
            "rt_math_acos_domain": ("i", "f", (
                ("pa_math_acos", "ff"), ("pa_math_asin", "ff"))),
            "rt_math_acosh_domain": ("i", "f", (("pa_math_acosh", "ff"),)),
            "rt_math_atanh_domain": ("i", "f", (("pa_math_atanh", "ff"),)),
            "rt_math_log_domain": ("i", "f", (
                ("pa_math_log", "ff"), ("pa_math_log2", "ff"), ("pa_math_log10", "ff"))),
            "rt_math_log_base_check": ("i", "ff", (
                ("pa_math_log_explicit", "fff"), ("pa_math_log_base", "fff"))),
            "rt_math_log1p_domain": ("i", "f", (("pa_math_log1p", "ff"),)),
            "rt_math_sqrt_domain": ("i", "f", (("pa_math_sqrt", "ff"),)),
            "rt_math_pow_zero_neg": ("i", "ff", (
                ("pa_math_pow", "fff"), ("pa_math_float_pow", "fff"))),
            "rt_math_fmod_action": ("i", "ff", (("pa_math_fmod", "fff"),)),
            "rt_math_gamma_pole": ("i", "ff", (
                ("pa_math_gamma", "ff"), ("pa_math_lgamma", "ff"))),
        },
        "fallbacks": (
            "pa_math_acos", "pa_math_acosh", "pa_math_asin", "pa_math_asinh",
            "pa_math_atan", "pa_math_atan2", "pa_math_atanh", "pa_math_cbrt",
            "pa_math_cos", "pa_math_cosh", "pa_math_erf", "pa_math_erfc",
            "pa_math_exp", "pa_math_exp2", "pa_math_expm1", "pa_math_float_pow",
            "pa_math_fmod", "pa_math_gamma", "pa_math_hypot", "pa_math_lgamma",
            "pa_math_log", "pa_math_log10", "pa_math_log1p", "pa_math_log2",
            "pa_math_log_OLD", "pa_math_log_base", "pa_math_log_explicit",
            "pa_math_pow", "pa_math_sin", "pa_math_sinh", "pa_math_sqrt",
            "pa_math_tan", "pa_math_tanh",
        ),
        "uncataloged": {
            "pa_math_acos": "ff", "pa_math_acosh": "ff", "pa_math_asin": "ff",
            "pa_math_asinh": "ff", "pa_math_atan": "ff", "pa_math_atan2": "fff",
            "pa_math_atanh": "ff", "pa_math_cbrt": "ff", "pa_math_cos": "ff",
            "pa_math_cosh": "ff", "pa_math_erf": "ff", "pa_math_erfc": "ff",
            "pa_math_exp": "ff", "pa_math_exp2": "ff", "pa_math_expm1": "ff",
            "pa_math_float_pow": "fff", "pa_math_fmod": "fff", "pa_math_gamma": "ff",
            "pa_math_hypot": "fff", "pa_math_lgamma": "ff", "pa_math_log": "ff",
            "pa_math_log10": "ff", "pa_math_log1p": "ff", "pa_math_log2": "ff",
            "pa_math_log_OLD": "ff", "pa_math_log_base": "fff",
            "pa_math_log_explicit": "fff", "pa_math_pow": "fff",
            "pa_math_sin": "ff", "pa_math_sinh": "ff", "pa_math_sqrt": "ff",
            "pa_math_tan": "ff", "pa_math_tanh": "ff",
        },
        "guards": {},
    },
    "re_finish": {
        "source": SOURCE.with_name("re_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_re_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_re_finish.py",
        "kernels": {
            "rt_re_is_word": ("i", "i", (
                ("pa_re_search", "ippi"), ("pa_re_finditer", "ipp"),
                ("pa_re_sub", "ipppi"), ("pa_re_split", "ippi"))),
            "rt_re_fold_eq": ("i", "ii", (
                ("pa_re_search_str", "ippii"), ("pa_re_findall", "ipp"),
                ("pa_re_subn", "ipppi"))),
            "rt_re_utf8_step": ("i", "pii", (
                ("pa_re_findall_str", "ippi"),
                ("pa_re_findall_groups_str", "ippi"),
                ("pa_re_finditer_str", "ippi"), ("pa_re_split_str", "ippii"))),
            "rt_re_test_bit": ("i", "pi", (
                ("pa_re_compile", "ipi"), ("pa_re_expand", "ipp"))),
        },
        "fallbacks": (
            "pa_re_compile", "pa_re_expand", "pa_re_findall",
            "pa_re_findall_groups_str", "pa_re_findall_str", "pa_re_finditer",
            "pa_re_finditer_str", "pa_re_pattern_flags", "pa_re_pattern_groups",
            "pa_re_pattern_str", "pa_re_purge", "pa_re_search",
            "pa_re_search_str", "pa_re_split", "pa_re_split_str", "pa_re_sub",
            "pa_re_sub_fn", "pa_re_sub_str", "pa_re_subn", "pa_re_subn_str",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "class_finish": {
        "source": SOURCE.with_name("class_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_class_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_class_finish.py",
        "kernels": {
            "rt_class_size_ok": ("i", "ii", (("pa_class_new", "piipp"),)),
            "rt_class_slot_valid": ("i", "i", (("pa_class_ctor", "ip"),)),
            "rt_class_dunder_slot_ok": ("i", "i", (
                ("pa_is_instance_of", "ipi"),)),
            "rt_class_name_cap_next": ("i", "ii", (("pa_class_ctor", "ip"),)),
            "rt_class_tail_off": ("i", "pi", (("pa_class_ctor", "ip"),)),
            "rt_class_attr_off_ok": ("i", "i", (
                ("pa_attr_get", "ippi"), ("pa_attr_has", "ipp"),
                ("pa_attr_set", "vppi"), ("pa_attr_dict_view", "pp"))),
            "rt_class_kind_eq": ("i", "ii", (
                ("pa_is_seq", "ip"), ("pa_is_dict", "ip"), ("pa_is_str", "ip"),
                ("pa_is_complex", "ip"), ("pa_str_eq_unknown", "ipp"),
                ("pa_complex_eq_unknown", "ipp"))),
            "rt_class_exc_len_ok": ("i", "i", (("pa_is_exc", "ipp"),)),
            "rt_class_mro_len_ok": ("i", "i", (("pa_is_exc", "ipp"),)),
            "rt_class_reg_ok": ("i", "ii", (("pa_class_ctor", "ip"),)),
        },
        "fallbacks": (
            "pa_attr_dict_view", "pa_attr_get", "pa_attr_has", "pa_attr_set",
            "pa_class_cid", "pa_class_ctor", "pa_class_method",
            "pa_class_names_shutdown", "pa_class_new", "pa_class_register_name",
            "pa_complex_eq_unknown", "pa_instance_dunder_fn", "pa_instance_str",
            "pa_instance_truth", "pa_is_complex", "pa_is_dict", "pa_is_exc",
            "pa_is_instance_of", "pa_is_seq", "pa_is_str", "pa_isinstance",
            "pa_isinstance_class", "pa_obj_class_id", "pa_obj_new",
            "pa_str_eq_unknown", "pa_struct_copy", "pa_struct_new",
        ),
        "uncataloged": {},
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
            "pa_dyn_slot_in_vtable",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "lang_finish": {
        "source": SOURCE.with_name("lang_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_lang_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_lang_finish.py",
        "kernels": {
            "rt_lang_name_fits": ("i", "ii", (
                ("pa_exc_class_obj", "pp"), ("pa_method_call0", "ipp"))),
            "rt_lang_method_slot_ok": ("i", "i", (
                ("pa_method_register", "vppi"),)),
            "rt_lang_tail_off": ("i", "pi", (("pa_exc_class_is_a", "ipp"),)),
            "rt_lang_magic_eq": ("i", "ii", (("pa_tb_frames", "pp"),)),
        },
        "fallbacks": (
            "pa_exc_class_is_a", "pa_exc_class_obj", "pa_exc_class_value_new",
            "pa_exc_class_value_new_args", "pa_exc_info", "pa_exc_subclass",
            "pa_fileinst_close", "pa_fileinst_closed", "pa_fileinst_encoding",
            "pa_fileinst_errors", "pa_fileinst_fileno", "pa_fileinst_flush",
            "pa_fileinst_isatty", "pa_fileinst_mode", "pa_fileinst_name",
            "pa_fileinst_read", "pa_fileinst_readable", "pa_fileinst_readline",
            "pa_fileinst_readlines", "pa_fileinst_seek", "pa_fileinst_seekable",
            "pa_fileinst_tell", "pa_fileinst_truncate", "pa_fileinst_writable",
            "pa_fileinst_write", "pa_fileinst_writelines", "pa_is_class_obj",
            "pa_lang_gaps_enable", "pa_method_call0", "pa_method_register",
            "pa_tb_frames",
        ),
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
        ),
        "uncataloged": {},
        "guards": {},
    },
    "core_print_finish": {
        "source": SOURCE.with_name("core_print_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_core_print_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_core_print_finish.py",
        "kernels": {
            "rt_print_heap_action": ("i", "i", (("pa_print_any", "vi"),)),
            "rt_print_cpy_is_float": ("i", "i", (("pa_print_any", "vi"),)),
            "rt_print_is_zero": ("i", "i", (("pa_print_any", "vi"),)),
            "rt_print_concurrent": ("i", "i", (
                ("pa_print_lock", "v"), ("pa_print_unlock", "v"))),
        },
        "fallbacks": (
            "pa_print_any", "pa_print_cpy_value", "pa_print_lock",
            "pa_print_unlock",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "list_finish": {
        "source": SOURCE.with_name("list_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_list_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_list_finish.py",
        "kernels": {
            "rt_list_new_plan": ("i", "iiii", (("pa_list_new", "pii"),)),
            "rt_list_filled_size_ok": ("i", "i", (("pa_list_new", "pii"),)),
            "rt_list_kind0_untracked": ("i", "i", (("pa_list_new", "pii"),)),
            "rt_list_append_grow_cap": ("i", "iii", (
                ("pa_list_append", "vpii"),)),
            "rt_list_append_kind_plan": ("i", "iiii", (
                ("pa_list_append", "vpii"),)),
            "rt_list_append_bits_action": ("i", "iiiii", (
                ("pa_list_append", "vpii"),)),
            "rt_list_append_bit_is_heap": ("i", "ii", (
                ("pa_list_append", "vpii"),)),
            "rt_list_drop_bits_plan": ("i", "i", (
                ("pa_list_append", "vpii"),)),
            "rt_list_suffix_fast_ok": ("i", "iiiiii", (
                ("pa_list_self_suffix", "ppii"),)),
            "rt_list_suffix_pool_fits": ("i", "iii", (
                ("pa_list_self_suffix", "ppii"),)),
        },
        "fallbacks": (
            "pa_list_append", "pa_list_buf_pool_shutdown", "pa_list_drop_bits",
            "pa_list_new", "pa_list_new_filled", "pa_list_self_suffix",
            "pa_tuple_new_filled",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "functools_finish": {
        "source": SOURCE.with_name("functools_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_functools_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_functools_finish.py",
        "kernels": {
            "rt_reduce_start": ("i", "ii", (
                ("pa_functools_reduce", "ippii"), ("pa_functools_reduce_f", "fppfi"))),
        },
        "fallbacks": (
            "pa_call2", "pa_call2_f", "pa_functools_reduce", "pa_functools_reduce_f",
        ),
        "uncataloged": {
            "pa_functools_reduce": "ippii", "pa_functools_reduce_f": "fppfi",
        },
        "guards": {},
    },
    "fd_finish": {
        "source": SOURCE.with_name("fd_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_fd_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_fd_finish.py",
        "kernels": {
            "rt_wait_fd_valid": ("i", "ii", (("pa_asyncio_wait_fd", "pii"),)),
        },
        "fallbacks": ("pa_asyncio_wait_fd",),
        "uncataloged": {},
        "guards": {},
    },
    "async_await_finish": {
        "source": SOURCE.with_name("async_await_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_async_await_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_async_await_finish.py",
        "kernels": {
            "rt_gather_result_kind": ("i", "i", (("pa_asyncio_gather", "ppi"),)),
        },
        "fallbacks": ("pa_asyncio_gather",),
        "uncataloged": {},
        "guards": {},
    },
    "async_timer_finish": {
        "source": SOURCE.with_name("async_timer_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_async_timer_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_async_timer_finish.py",
        "kernels": {
            "rt_timer_secs_positive": ("i", "f", (
                ("pa_asyncio_sleep", "pf"), ("pa_timeout_new", "pf"),
                ("pa_asyncio_wait_for", "ppf"))),
            "rt_timer_ms_overflow": ("i", "f", (
                ("pa_asyncio_sleep", "pf"), ("pa_timeout_new", "pf"),
                ("pa_asyncio_wait_for", "ppf"))),
            "rt_timeout_enter_action": ("i", "ii", (("pa_timeout_enter", "vp"),)),
        },
        "fallbacks": (
            "pa_asyncio_sleep", "pa_asyncio_wait_for", "pa_timeout_enter",
            "pa_timeout_exit", "pa_timeout_expired", "pa_timeout_new",
        ),
        "uncataloged": {
            "pa_timeout_enter": "vp", "pa_timeout_exit": "ip",
            "pa_timeout_expired": "ip",
        },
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
    "path_finish": {
        "source": SOURCE.with_name("path_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_path_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_path_finish.py",
        "kernels": {
            "rt_path_glob_match": ("i", "pipi", (
                ("pa_path_glob", "ppp"), ("pa_path_rglob", "ppp"))),
            "rt_path_is_dot": ("i", "pi", (("pa_path_iterdir", "pp"),)),
        },
        "fallbacks": (
            "pa_path_exists", "pa_path_is_file", "pa_path_is_dir", "pa_path_read_text",
            "pa_path_write_text", "pa_path_read_bytes", "pa_path_write_bytes",
            "pa_path_resolve", "pa_path_absolute", "pa_path_touch", "pa_path_iterdir",
            "pa_path_glob", "pa_path_rglob", "pa_path_mkdir",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "os_finish": {
        "source": SOURCE.with_name("os_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_os_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_os_finish.py",
        "kernels": {
            "rt_os_mode_is_dir": ("i", "i", (
                ("pa_os_path_isdir", "ip"), ("pa_os_walk", "pp"))),
            "rt_os_mode_is_reg": ("i", "i", (("pa_os_path_isfile", "ip"),)),
            "rt_os_mode_is_lnk": ("i", "i", (("pa_os_path_islink", "ip"),)),
        },
        "fallbacks": (
            "pa_os_access", "pa_os_chdir", "pa_os_chmod", "pa_os_close",
            "pa_os_disk_usage", "pa_os_dup", "pa_os_fdopen", "pa_os_getcwd",
            "pa_os_listdir", "pa_os_lseek", "pa_os_lstat", "pa_os_makedirs",
            "pa_os_mkdir", "pa_os_open", "pa_os_path_exists",
            "pa_os_path_getmtime", "pa_os_path_getsize", "pa_os_path_isdir",
            "pa_os_path_isfile", "pa_os_path_islink", "pa_os_path_samefile",
            "pa_os_read", "pa_os_remove", "pa_os_rename", "pa_os_rmdir",
            "pa_os_stat", "pa_os_walk", "pa_os_write",
        ),
        "uncataloged": {
            "pa_os_path_isdir": "ip", "pa_os_path_isfile": "ip",
            "pa_os_path_islink": "ip", "pa_os_walk": "pp",
        },
        "guards": {},
    },
    "os_system_finish": {
        "source": SOURCE.with_name("os_system_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_os_system_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_os_system_finish.py",
        "kernels": {
            "rt_os_urandom_ok": ("i", "i", (("pa_os_urandom", "pi"),)),
            "rt_os_cpu_clamp": ("i", "i", (("pa_os_cpu_count", "i"),)),
            "rt_os_env_name_ok": ("i", "iii", (
                ("pa_os_environ_set", "vpp"), ("pa_os_environ_unset", "vp"))),
        },
        "fallbacks": (
            "pa_os_cpu_count", "pa_os_environ", "pa_os_environ_get_req",
            "pa_os_environ_pop", "pa_os_environ_set", "pa_os_environ_unset",
            "pa_os_environ_update_dict", "pa_os_getenv", "pa_os_geteuid",
            "pa_os_getpid", "pa_os_getppid", "pa_os_getuid", "pa_os_strerror",
            "pa_os_system", "pa_os_umask", "pa_os_uname", "pa_os_uname_field",
            "pa_os_urandom",
        ),
        "uncataloged": {
            "pa_os_urandom": "pi", "pa_os_cpu_count": "i",
            "pa_os_environ_set": "vpp", "pa_os_environ_unset": "vp",
        },
        "guards": {},
    },
    "file_finish": {
        "source": SOURCE.with_name("file_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_file_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_file_finish.py",
        "kernels": {
            "rt_file_mode_parse": ("i", "pi", (("pa_file_open", "ppipiii"),)),
            "rt_file_access_flags": ("i", "ii", (("pa_file_open", "ppipiii"),)),
            "rt_file_newline_mode": ("i", "ii", (("pa_file_open", "ppipiii"),)),
            "rt_file_bytes_eq": ("i", "pipi", (("pa_file_config", "vppp"),)),
        },
        "fallbacks": (
            "pa_file_close", "pa_file_closed", "pa_file_config",
            "pa_file_encoding", "pa_file_errors", "pa_file_fileno",
            "pa_file_flush", "pa_file_isatty", "pa_file_mode", "pa_file_name",
            "pa_file_open", "pa_file_read", "pa_file_readable",
            "pa_file_readline", "pa_file_readlines", "pa_file_seek",
            "pa_file_seekable", "pa_file_tell", "pa_file_truncate",
            "pa_file_writable", "pa_file_write", "pa_file_writelines",
            "pa_input", "pa_is_file", "pa_sys_stream",
        ),
        "uncataloged": {},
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
    "sys_finish": {
        "source": SOURCE.with_name("sys_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_sys_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_sys_finish.py",
        "kernels": {
            "rt_print_bytes_quote": ("i", "ii", (("pa_print_bytes", "vp"),)),
            "rt_print_bytes_action": ("i", "ii", (("pa_print_bytes", "vp"),)),
            "rt_sys_float_info_i": ("i", "i", ()),
            "rt_sys_recursion_limit_ok": ("i", "i", ()),
        },
        "fallbacks": (
            "pa_panic", "pa_panic_div0", "pa_panic_overflow", "pa_print_bool",
            "pa_print_bytes", "pa_print_end", "pa_print_f64", "pa_print_flush",
            "pa_print_i64", "pa_print_none", "pa_print_sep", "pa_print_str",
            "pa_print_u64", "pa_sys_argv", "pa_sys_argv_shutdown",
            "pa_sys_executable", "pa_sys_exit", "pa_sys_exit_str",
            "pa_sys_flag_field", "pa_sys_float_info_f", "pa_sys_float_info_i",
            "pa_sys_getrecursionlimit", "pa_sys_set_args",
            "pa_sys_setrecursionlimit",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "datetime_now_finish": {
        "source": SOURCE.with_name("datetime_now_finish.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_datetime_now_finish.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_datetime_now_finish.py",
        "kernels": {
            "rt_datetime_micro": ("i", "i", (("pa_datetime_now", "pi"),)),
        },
        "fallbacks": ("pa_datetime_now",),
        "uncataloged": {},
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
    "deque": {
        "source": SOURCE.with_name("deque.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_deque.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_deque.py",
        "kernels": {
            "rt_dq_grow_copy": ("i", "qiiioi", (
                ("pa_deque_append", "vpi"), ("pa_deque_appendleft", "vpi"),
                ("pa_deque_to_list", "pp"), ("pa_deque_copy", "pp"))),
            "rt_dq_rotate_step": ("i", "miiii", (("pa_deque_rotate", "vpi"),)),
            "rt_dq_reverse": ("i", "miii", (("pa_deque_reverse", "vp"),)),
            "rt_dq_shift_insert": ("i", "miiiii", (("pa_deque_insert", "vpii"),)),
            "rt_dq_shift_remove": ("i", "miiii", (("pa_deque_remove", "vpii"),)),
        },
        "fallbacks": (
            "pa_deque_append", "pa_deque_appendleft", "pa_deque_rotate",
            "pa_deque_reverse", "pa_deque_insert", "pa_deque_remove",
            "pa_deque_to_list", "pa_deque_copy",
        ),
        "uncataloged": {
            "pa_deque_append": "vpi", "pa_deque_appendleft": "vpi",
            "pa_deque_rotate": "vpi", "pa_deque_reverse": "vp",
            "pa_deque_insert": "vpii", "pa_deque_remove": "vpii",
            "pa_deque_to_list": "pp", "pa_deque_copy": "pp",
        },
        "guards": {"rt_dq_rotate_step": {"pa_panic_div0", "pa_panic_overflow"}},
    },
    "str_codec": {
        "source": SOURCE.with_name("str_codec.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_str_codec.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_str_codec.py",
        "kernels": {
            "rt_codec_is_ascii": ("i", "pi", (
                ("pa_bytes_decode", "pp"), ("pa_bytes_decode_ex", "pppp"),
                ("pa_str_encode_ex", "pppp"))),
            "rt_codec_enc_id": ("i", "pi", (
                ("pa_bytes_decode_ex", "pppp"), ("pa_str_encode_ex", "pppp"))),
            "rt_codec_latin1_to_utf8": ("i", "piwi", (("pa_bytes_decode_ex", "pppp"),)),
            "rt_codec_decode_core": ("i", "piiiwi", (
                ("pa_bytes_decode", "pp"), ("pa_bytes_decode_ex", "pppp"))),
        },
        "fallbacks": ("pa_bytes_decode", "pa_bytes_decode_ex", "pa_str_encode_ex"),
        "uncataloged": {},
        "guards": {},
    },
    "json_parser": {
        "source": SOURCE.with_name("json_parser.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_json_parser.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_json_parser.py",
        "kernels": {
            "rt_jp_ws": ("i", "pii", (
                ("pa_json_loads", "ipp"), ("pa_json_parse", "ip"), ("pa_json_load", "ip"))),
            "rt_jp_num_scan": ("i", "pii", (
                ("pa_json_loads", "ipp"), ("pa_json_parse", "ip"), ("pa_json_load", "ip"))),
            "rt_jp_hex4": ("i", "pii", (
                ("pa_json_loads", "ipp"), ("pa_json_parse", "ip"), ("pa_json_load", "ip"))),
            "rt_jp_str_measure": ("i", "piioi", (
                ("pa_json_loads", "ipp"), ("pa_json_parse", "ip"), ("pa_json_load", "ip"))),
            "rt_jp_str_unescape": ("i", "piiwi", (
                ("pa_json_loads", "ipp"), ("pa_json_parse", "ip"), ("pa_json_load", "ip"))),
        },
        "fallbacks": ("pa_json_loads", "pa_json_parse", "pa_json_load"),
        "uncataloged": {},
        "guards": {},
    },
    "itertools_core": {
        "source": SOURCE.with_name("itertools_core.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_itertools_core.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_itertools_core.py",
        "kernels": {
            "rt_iter_odometer_next": ("i", "mqi", (("pa_itertools_product", "ppii"),)),
            "rt_iter_comb_next": ("i", "miii", (
                ("pa_itertools_combinations", "ppii"),
                ("pa_itertools_combinations_wr", "ppii"))),
            "rt_iter_perm_next": ("i", "mii", (("pa_itertools_permutations", "ppii"),)),
            "rt_iter_accum_i64": ("i", "qioi", (("pa_itertools_accumulate", "ppi"),)),
            "rt_iter_accum_f64": ("i", "giri", (("pa_itertools_accumulate", "ppi"),)),
        },
        "fallbacks": (
            "pa_itertools_product", "pa_itertools_permutations",
            "pa_itertools_combinations", "pa_itertools_combinations_wr",
            "pa_itertools_accumulate",
        ),
        "uncataloged": {
            "pa_itertools_product": "ppii",
            "pa_itertools_permutations": "ppii",
            "pa_itertools_combinations": "ppii",
            "pa_itertools_combinations_wr": "ppii",
            "pa_itertools_accumulate": "ppi",
        },
        "guards": {},
    },
    "re_match_escape": {
        "source": SOURCE.with_name("re_match_escape.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_re_match_escape.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_re_match_escape.py",
        "kernels": {
            "rt_re_escape": ("i", "piwi", (("pa_re_escape", "ip"),)),
            "rt_re_count_cp": ("i", "pii", (
                ("pa_re_start", "ipi"), ("pa_re_end", "ipi"), ("pa_re_span", "ipi"))),
            "rt_re_group_bounds": ("i", "qiioi", (
                ("pa_re_group", "ipi"), ("pa_re_group_str", "ipp"),
                ("pa_re_groups", "ip"), ("pa_re_groupdict", "ip"),
                ("pa_re_start", "ipi"), ("pa_re_end", "ipi"), ("pa_re_span", "ipi"))),
            "rt_re_name_eq": ("i", "pipi", (("pa_re_group_str", "ipp"),)),
        },
        "fallbacks": (
            "pa_re_escape", "pa_re_group", "pa_re_group_str", "pa_re_groups",
            "pa_re_groupdict", "pa_re_lastindex", "pa_re_lastgroup",
            "pa_re_start", "pa_re_end", "pa_re_span",
        ),
        "uncataloged": {},
        "guards": {},
    },
    "any_nanbox": {
        "source": SOURCE.with_name("any_nanbox.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_any_nanbox.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_any_nanbox.py",
        "kernels": {
            "rt_nb_encode_none": ("i", "ii", (("pa_nanbox_encode_none", "ii"),)),
            "rt_nb_encode_bool": ("i", "iii", (("pa_nanbox_encode_bool", "ii"),)),
            "rt_nb_untag_int": ("i", "u", (
                ("pa_nanbox_int_lenient", "ii"), ("pa_nanbox_untag_value", "ii"))),
            "rt_nb_tag_ptr": ("u", "u", (
                ("pa_nanbox_tagged_ptr", "ip"), ("pa_any_encode_heap", "ip"))),
            "rt_nb_untag_ptr": ("u", "u", (("pa_nanbox_untag_ptr_raw", "pi"),)),
        },
        "fallbacks": (
            "pa_nanbox_encode_none", "pa_nanbox_encode_bool", "pa_nanbox_int_lenient",
            "pa_nanbox_untag_value", "pa_nanbox_tagged_ptr", "pa_nanbox_untag_ptr_raw",
            "pa_any_encode_heap",
        ),
        "uncataloged": {
            "pa_nanbox_encode_none": "ii", "pa_nanbox_encode_bool": "ii",
            "pa_nanbox_int_lenient": "ii", "pa_nanbox_untag_value": "ii",
            "pa_nanbox_tagged_ptr": "ip", "pa_nanbox_untag_ptr_raw": "pi",
            "pa_any_encode_heap": "ip",
        },
        "guards": {},
    },
    "str_list_misc": {
        "source": SOURCE.with_name("str_list_misc.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_str_list_misc.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_str_list_misc.py",
        "kernels": {
            "rt_find_bytes_fwd": ("i", "pipii", (
                ("pa_find_bytes", "ipipii"), ("pa_str_partition", "pppi"))),
            "rt_find_bytes_rev": ("i", "pipi", (("pa_str_partition", "pppi"),)),
            "rt_zip_first_mismatch": ("i", "qi", (("pa_zip_star_strict", "ppi"),)),
        },
        "fallbacks": ("pa_find_bytes", "pa_str_partition", "pa_zip_star_strict"),
        "uncataloged": {"pa_find_bytes": "ipipii"},
        "guards": {},
    },
    "dict_set_extra": {
        "source": SOURCE.with_name("dict_set_extra.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_dict_set_extra.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_dict_set_extra.py",
        "kernels": {
            "rt_dict_probe_tag": ("i", "xiui", (
                ("pa_dict_get_str", "ipi"), ("pa_dict_contains_str", "ipi"),
                ("pa_dict_try_get_str", "ipip"), ("pa_dict_get_or_str", "ipii"),
                ("pa_dict_get_opt_str", "ipi"), ("pa_dict_set_str", "vpii"),
                ("pa_dict_bump_str", "vpiii"), ("pa_strmap_get", "ipi"),
                ("pa_strmap_get_or", "ipii"), ("pa_strmap_contains", "ipi"),
                ("pa_strmap_set", "vpii"), ("pa_strmap_bump", "vpiii"),
                ("pa_set_eq", "ipp"), ("pa_set_cmp", "ippi"))),
            "rt_dict_str_eq": ("i", "ppi", (
                ("pa_dict_get_str", "ipi"), ("pa_dict_contains_str", "ipi"),
                ("pa_dict_try_get_str", "ipip"), ("pa_dict_get_or_str", "ipii"),
                ("pa_dict_get_opt_str", "ipi"), ("pa_dict_set_str", "vpii"),
                ("pa_dict_bump_str", "vpiii"), ("pa_strmap_get", "ipi"),
                ("pa_strmap_get_or", "ipii"), ("pa_strmap_contains", "ipi"),
                ("pa_strmap_set", "vpii"), ("pa_strmap_bump", "vpiii"),
                ("pa_set_eq", "ipp"), ("pa_set_cmp", "ippi"))),
            "rt_hash_f64_core": ("i", "u", (("pa_hash_f64", "if"),)),
            "rt_dict_order_walk": ("i", "qiiixi", (
                ("pa_dict_key_at", "ipi"), ("pa_dict_val_at", "ipi"))),
        },
        "fallbacks": (
            "pa_dict_get_str", "pa_dict_contains_str", "pa_dict_try_get_str",
            "pa_dict_get_or_str", "pa_dict_get_opt_str", "pa_dict_set_str",
            "pa_dict_bump_str", "pa_strmap_get", "pa_strmap_get_or",
            "pa_strmap_contains", "pa_strmap_set", "pa_strmap_bump",
            "pa_hash_f64", "pa_dict_key_at", "pa_dict_val_at",
            "pa_set_eq", "pa_set_cmp",
        ),
        "uncataloged": {
            "pa_dict_get_str": "ipi", "pa_dict_contains_str": "ipi",
            "pa_dict_get_or_str": "ipii", "pa_dict_get_opt_str": "ipi",
            "pa_dict_set_str": "vpii", "pa_dict_bump_str": "vpiii",
            "pa_dict_val_at": "ipi",
        },
        "guards": {},
    },
    "class_dyn": {
        "source": SOURCE.with_name("class_dyn.py"),
        "bridge": ROOT / "bootstrap/runtime_selfhost_class_dyn.c",
        "oracle": ROOT / "bootstrap/runtime_selfhost_class_dyn.py",
        "kernels": {
            "rt_qualname_tail": ("i", "pi", (
                ("pa_class_name", "pp"), ("pa_class_name_any", "pi"),
                ("pa_class_repr", "pp"), ("pa_instance_type_name", "pi"),
                ("pa_instance_default_str", "pp"))),
            "rt_own_has_slot": ("i", "qi", (("pa_super_lookup", "pppip"),)),
            "rt_bytes_eq_dyn": ("i", "ppi", (
                ("pa_is_named_class", "ipp"), ("pa_super_lookup", "pppip"))),
            "rt_dyn_cache_slot": ("i", "qi", (
                ("pa_dyn_slot_cached", "ippp"), ("pa_dyn_fn_cached", "pppp"))),
            "rt_dyn_check_small_ints": ("i", "qi", (("pa_dyn_check", "vpii"),)),
            "rt_dyn_dict_small_ints": ("i", "qi", (("pa_dyn_check_dict", "vpiiii"),)),
        },
        "fallbacks": (
            "pa_class_name", "pa_class_name_any", "pa_class_repr",
            "pa_instance_type_name", "pa_instance_default_str",
            "pa_is_named_class", "pa_super_lookup",
            "pa_dyn_slot_cached", "pa_dyn_fn_cached",
            "pa_dyn_check", "pa_dyn_check_dict",
        ),
        "uncataloged": {
            "pa_class_name": "pp", "pa_instance_type_name": "pi",
            "pa_instance_default_str": "pp", "pa_super_lookup": "pppip",
            "pa_dyn_slot_cached": "ippp", "pa_dyn_fn_cached": "pppp",
        },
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
O2_ONLY_ALIASES = {"pa_list_min_i64", "pa_list_max_i64", "pa_str_concat_i64"}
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
POINTER_KERNELS = {"rt_fnv"} | {k for k, (_, _, args) in TEXT_ABI.items() if "p" in args}
POINTER_KERNELS.update(k for k, (_, _, args) in CONTAINER_ABI.items() if "q" in args or "o" in args)
POINTER_KERNELS.update(k for k, (_, _, _, args) in REDUCE_ABI.items() if any(c in args for c in "qgm"))
POINTER_KERNELS.update(k for k, (_, args, _) in FORMAT_ABI.items() if any(c in args for c in "qgmw"))
POINTER_KERNELS.update(k for k, (_, args, _) in P2_ABI.items() if any(c in args for c in "pqwsogmxrz"))
SOURCES = {SOURCE: KERNELS, MATH_SOURCE: MATH_KERNELS, HASH_SOURCE: HASH_KERNELS,
           TEXT_SOURCE: TEXT_KERNELS, CONTAINER_SOURCE: CONTAINER_KERNELS,
           REDUCE_SOURCE: REDUCE_KERNELS, FORMAT_SOURCE: FORMAT_KERNELS}
SOURCES.update(P2_SOURCES)
WRAPPED = {"rt_factorial": "pa_math_factorial", "rt_isqrt": "pa_math_isqrt", **HASH_KERNELS,
           **TEXT_KERNELS, **CONTAINER_KERNELS, **REDUCE_KERNELS, **FORMAT_KERNELS}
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
    return [line.split() for line in run("nm", "-P", *flags, path).splitlines() if line.strip()]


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


def leaf_assembly(text, symbol, name=None):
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
    if undefined - allowed:
        raise ValueError(f"unexpected leaf dependencies: {sorted(undefined - allowed)}")


def compile_leaves(work, source, kernels, exports):
    asm, obj = work / (source.stem + ".s"), work / (source.stem + ".o")
    run(COMPILER, "asm", "-O2", source.relative_to(ROOT), "-o", asm)
    run("cc", "-c", asm, "-o", obj)
    rows = symbols(obj, "--defined-only")
    text = asm.read_text()
    for name, public in kernels.items():
        if public is not None:
            one_symbol(exports, public, ("T",))
        symbol = select_function(rows, name)
        leaf = work / (name + ".o")
        run("cc", "-c", "-x", "assembler", "-", "-o", leaf, data=leaf_assembly(text, symbol, name))
        check_dependencies({row[0] for row in symbols(leaf, "-u")}, name)
        target = public
        if name in WRAPPED:
            target = "kernel_" + name
        else:
            offset = one_symbol(symbols(leaf), symbol, ("t",))
            run("objcopy", "--add-symbol", f"pilot_{name}=.text:0x{offset},local,function", leaf)
        run("objcopy", "--redefine-sym", f"{symbol}={target}", "--globalize-symbol", target, leaf)
        yield leaf


DROPPED_UNITS = (
    "core", "core_print", "core_unknown", "str_repr", "list_text", "dict_set",
    "class_container", "complex", "random", "os", "os_system", "time", "json",
    "json_parser", "json_writer", "functools", "hash", "debug", "any_types", "exc",
    "gen",
)


def runtime_parts():
    text = (ROOT / "CMakeLists.txt").read_text(encoding="utf-8")
    match = re.search(r"set\(PYADAMAS_RT_PARTS ([^)]*)\)", text)
    if not match:
        raise ValueError("missing runtime parts list")
    return match.group(1).split()


def retire_renames(defined, closed):
    return sorted(name for name in defined if name in closed)


def retired_base(work, closed_publics, bridge):
    # Retire old C public implementations: rename them to private original_*
    # fallbacks in each unit object, and drop units whose bridges own every
    # global symbol. Candidate public symbols come only from bridges and open units.
    bridge_defined = {row[0] for row in symbols(bridge, "-g", "--defined-only")
                      if len(row) >= 2 and row[1] in "TDBRVW"}
    objects = []
    renamed = set()
    for part in runtime_parts():
        obj = NATIVE / f"rt_{part}.o"
        if not obj.exists():
            raise ValueError(f"missing runtime object: {obj}")
        rows = symbols(obj, "-g", "--defined-only")
        defined = [row[0] for row in rows if len(row) >= 2 and row[1] in "TDBRVW"]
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
        run("objcopy", *args, obj, out)
        renamed.update(renames)
        objects.append(out)
    return objects, renamed


def build(work):
    exports = symbols(REFERENCE, "-g", "--defined-only")
    leaves = []
    aliases = {}
    for source, kernels in SOURCES.items():
        leaves.extend(compile_leaves(work, source, kernels, exports))
        if source is FORMAT_SOURCE or source in P2_SOURCES:
            continue
        aliases.update({public: "pilot_" + name for name, public in kernels.items() if name not in METHOD_KERNELS})
    for name, (_, _, publics) in FORMAT_ABI.items():
        for public, _ in publics:
            one_symbol(exports, public, ("T",))
            aliases[public] = "pilot_" + public
    for public in dict.fromkeys((*P2_PUBLICS, *P2_FALLBACKS)):
        one_symbol(exports, public, ("T",))
        if public not in aliases:
            aliases[public] = "pilot_" + public
    for public in dict.fromkeys(P2_TAKEOVER):
        one_symbol(exports, public, ("T", "D", "B", "R"))
        if public in aliases:
            raise ValueError(f"takeover symbol is also aliased: {public}")
    one_symbol(exports, "pa_bytes_concat", ("T",))
    aliases["pa_bytes_concat"] = "pilot_rt_bytes_concat"
    bridge = work / "bridge.o"
    adapters = []
    for source in (BRIDGE, HASH_BRIDGE, TEXT_BRIDGE, CONTAINER_BRIDGE, REDUCE_BRIDGE,
                   FORMAT_BRIDGE, *P2_BRIDGES):
        obj = work / (source.stem + ".o")
        run("cc", "-std=gnu11", "-Iruntime", "-O2", "-fno-optimize-sibling-calls",
            "-c", source, "-o", obj)
        adapters.append(obj)
    run("ld", "-r", "-o", bridge, *adapters)
    imports = {row[0] for row in symbols(bridge, "-u")}
    required = {"dict_hash_value", "slice_bounds", "str_cp_to_byte", "str_seal_n", "pa_env_str_fused", "pa_rc_inc"} | {"kernel_" + name for name in WRAPPED}
    required.update({"pa_rt_join_flat",
                     "str_new", "str_new_bytes", "pa_cpu_avx2",
                     "pa_str_int_cache_limit", "pa_nanbox_int_tag",
                     "pa_rc_atomic_enabled", "pa_rc_dec_slow", "pa_rc_inc_slow",
                     "str_seal",
                     "dt_destroy", "td_destroy", "buffer_destroy", "template_destroy", "interp_destroy",
                     "list_buf_grow", "str_cp_at",
                     "mix64", "pa_probe_reuse_on", "pa_any_stats_on",
                     "pa_nanbox_on", "pa_stat_unknown_is_heap",
                     "str_new_ascii",
                     "format_double",
                     "pa_rc_dec", "list_value_eq", "dq_destroy",
                     "pa_gc_write_barrier", "str_count_cp",
                     "pa_nanbox_imm",
                     "pa_gen_slot_release",
                     "_setjmp",
                     "path_destroy",
                     "pa_lang_gaps_rt", "pa_stat_any_to_f64", "pa_stat_any_heap_legacy",
                     "pa_stat_any_small_int", "pa_stat_any_raw_word",
                     "pa_stat_any_raw_double_like", "pa_stat_any_tagged",
                     "pa_nanbox_check_on", "unknown_kind_value_eq",
                     "dict_destroy", "dict_gc_release",
                     "dict_key_eq", "chain_dict_eq", "pa_pow_i64",
                     "pa_text_span_on", "pa_region_on",
                     "closure_destroy", "closure_gc_release", "pa_in_user_del",
                     "temp_len", "temp_stack",
                     "exit", "match_dtor",
                     "pa_gc_unref_child", "strrchr",
                     "pa_str_int_cache_limit",
                     "pa_rt_join_flat", "pa_rt_list_grow32", "pa_rt_list_grow64",
                     "pa_rt_dec_imm4", "pa_char_tab",
                     "pa_dyn_boundm_tramp", "strcmp", "vsnprintf",
                     "atexit", "pa_gc_add_roots", "pa_mt_concurrent_mode",
                     "pa_stat_any_from_f64", "pa_stat_any_from_f64_hit",
                     "pa_stat_any_from_f64_alloc", "pa_nanbox_int_tag",
                     "pa_nanbox_imm", "list_destroy", "list_gc_release",
                     "pa_rc_dec_heap_batch", "pa_rc_dec_heap_batch_ranges",
                     "pa_rc_dec_heap_slice_fast", "pa_rc_slow_mode",
                     "pthread_mutex_init", "pthread_mutex_lock",
                     "pthread_mutex_unlock", "pthread_mutexattr_destroy",
                     "pthread_mutexattr_init", "pthread_mutexattr_settype",
                     "pthread_once", "agen_drive", "await_new", "coro_step",
                     "earliest_deadline", "fire_due_timers", "frame_is_agen", "frame_is_coro", "is_await_obj",
                     "list_clear_owned", "list_take_at", "loop_active_coro", "loop_ensure",
                     "loop_fds", "loop_pending", "loop_root", "loop_root_exc",
                     "loop_root_result", "loop_root_state", "loop_running", "loop_timers",
                     "now_ms", "poll_fds", "ready_pop", "ready_push",
                     "timeout_destroy", "cancel_suspended", "coro_inject", "deliver_owned",
                     "pending_take", "start_awaitable", "wait_for_cancel",
                     "closedir", "fclose", "fopen", "fread", "fseek", "ftell", "mkdir",
                     "opendir", "readdir", "stat",
                     "access", "chdir", "chmod", "close", "dup", "environ", "geteuid",
                     "getppid", "getuid", "lseek", "lstat", "open", "read", "rename",
                     "rmdir", "setenv", "statvfs", "sysconf", "system", "umask",
                     "uname", "unlink", "unsetenv", "write", "fdopen", "fflush",
                     "fgetc", "fileno", "fseeko", "fstat", "ftello", "ftruncate",
                     "iconv", "iconv_close", "iconv_open", "isatty", "setvbuf",
                     "stdin", "str_seq_len", "_Unwind_Backtrace", "_Unwind_GetCFA",
                     "_Unwind_GetIP", "__isoc23_strtoll", "dladdr", "fputc",
                     "gc_write_barrier", "pa_diag_rc_on", "pa_rc_mode_refresh",
                     "pa_weak_hook", "printf", "putc", "strtol", "sys_argv_list",
                     "temp_cap", "_longjmp", "abort", "await_destroy",
                     "await_gc_release", "chan_destroy", "class_destroy",
                     "class_gc_release", "event_destroy",
                     "file_destroy", "gc_alloc_black", "gc_collect",
                     "gc_incr_step", "gc_mark", "gc_pend_add",
                     "getrlimit", "lock_destroy", "pa_eh_current", "pa_eh_done",
                     "pa_eh_mark_payload", "pa_eh_throw", "pa_has_del_classes",
                     "pa_vt_gc_preempt_enabled",
                     "popen_destroy", "proc_destroy", "queue_destroy", "regex_dtor",
                     "sem_destroy", "taskgroup_destroy", "tb_destroy", "vt_destroy"})
    allowed = required | {"memcpy", "memmove", "memcmp", "memset", "malloc", "calloc", "realloc", "free", "getenv",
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
                          "_GLOBAL_OFFSET_TABLE_"} | {
        "original_" + p for p in FALLBACKS}
    if required - imports or imports - allowed:
        raise ValueError(f"unexpected bridge dependencies: missing={sorted(required - imports)} "
                         f"extra={sorted(imports - allowed)}")
    base_objects, renamed = retired_base(work, set(aliases), bridge)
    orig_refs = {row[0].removeprefix("original_")
                 for row in symbols(bridge, "-u") if row[0].startswith("original_")}
    if orig_refs - renamed:
        raise ValueError(f"unresolved fallback implementations: {sorted(orig_refs - renamed)}")
    candidate = work / "rt.o"
    run("ld", "-r", "-o", candidate, *base_objects, bridge, *leaves)
    private = ["kernel_" + name for name in sorted(WRAPPED)]
    private.extend("pilot_" + name for name in sorted(WRAPPED)
                   if name not in METHOD_KERNELS and name not in FORMAT_ABI and name not in P2_ABI)
    private.append("pilot_rt_bytes_concat")
    private.append("pilot_json_escape_str")
    private.append("pilot_str_method_extra")
    private.append("pilot_big_divmod_multi")
    private.append("pilot_class_name_by_cid")
    private.extend("pilot_" + public for _, _, publics in FORMAT_ABI.values() for public, _ in publics)
    private.extend("pilot_" + public for public in dict.fromkeys((*P2_PUBLICS, *P2_FALLBACKS))
                   if aliases.get(public) == "pilot_" + public)
    private.extend("original_" + p for p in sorted(renamed))
    run("objcopy", *(f"--localize-symbol={s}" for s in private), candidate)
    if sorted(r[:2] for r in exports) != sorted(r[:2] for r in symbols(candidate, "-g", "--defined-only")):
        raise ValueError("public runtime exports changed")
    if sorted(symbols(REFERENCE, "-u")) != sorted(symbols(candidate, "-u")):
        raise ValueError("runtime imports changed")
    check_binding(candidate, aliases)
    return candidate, aliases


def check_binding(path, aliases):
    rows = symbols(path, "--defined-only")
    for public, marker in aliases.items():
        if one_symbol(rows, public, ("T",)) != one_symbol(rows, marker, ("t",)):
            raise ValueError(f"candidate not bound: {public}")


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
        for name, (_, _, publics) in FORMAT_ABI.items():
            for public, _ in publics:
                kernels.add(("kernel_" + name, public))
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
