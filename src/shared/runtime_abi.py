# Logical call.rt -> native ABI. Signature starts with the C result class:
# v void, i integer word, p pointer, f double, d two-word dynamic value.
# Per-input effects: r read, w read/write, c read/capture, t transfer,
# ? unknown. An omitted effect string is conservative, never pure.
class RuntimeEntry:
    def __init__(self, name: str, signature: str, inputs: str, result: str,
                 allocates: bool, control: str, protocol: str) -> None:
        self.name: str = name
        self.signature: str = signature
        self.inputs: str = inputs
        self.result: str = result
        self.allocates: bool = allocates
        self.may_raise: bool = control == "throw" or control == "stop"
        self.noreturn: bool = control == "stop" or control == "exit"
        self.protocol: str = protocol
        self.arity: int = len(signature) - 1
        if protocol == "writeback":
            # The final C argument is the address of an implicit output slot.
            self.arity -= 1

    def effect(self, index: int) -> str:
        if index < 0 or index >= len(self.inputs):
            return "?"
        return self.inputs[index]


def generic_entry(name: str, signature: str) -> RuntimeEntry:
    # A declared C prototype alone implies no ownership or purity guarantees.
    result: str = "void" if signature[0] == "v" else "unknown"
    return RuntimeEntry(name, signature, "", result, True, "throw", "")


# Plain generic calls share immutable descriptors by physical signature.
# Each row is SIGNATURE followed by one or more symbols. Symbol identity
# belongs to the index key, never to the shared descriptor.
RT_PROTOTYPES: list[str] = [
    "f pa_time_perf_counter",
    "fi pa_any_to_f64 pa_dyn_to_optional_f64",
    "fp pa_big_to_f64 pa_chan_recv_f pa_complex_abs pa_complex_imag pa_complex_real pa_float_fromhex "
    "pa_str_to_f64 pa_timedelta_total_seconds",
    "fpf pa_list_sum_f64 pa_range_sum_f64",
    "fpi pa_buffer_get_f64",
    "fpp pa_big_truediv pa_timedelta_truediv_td",
    "i pa_dyn_none",
    "ii pa_abs_i64 pa_any_index_i64 pa_any_is_float pa_any_is_none pa_any_len pa_any_to_i64 pa_dylib_close "
    "pa_dyn_bool pa_dyn_to_optional pa_dyn_to_optional_str pa_exc_explicit_cause pa_int_as_integer_ratio "
    "pa_int_bit_count "
    "pa_int_bit_length pa_interp_conv pa_interp_expr pa_interp_fmt pa_interp_value pa_template_interps "
    "pa_template_strings pa_template_values pa_truth_unknown pa_weakref_count pa_weakref_get pa_slice_bound_opt",
    "iii pa_any_contains pa_any_delindex pa_any_index pa_dyn_is_bool pa_dyn_box_optional pa_dyn_to_optional_scalar "
    "pa_hash_value pa_round_i64 "
    "pa_template_new pa_weakref_new",
    "iiii pa_any_setindex",
    "piiii pa_codec_arg_str pa_int_to_bytes",
    "iiiii pa_dyn_optional_container_guard pa_interp_new",
    "iiiiii pa_any_cmp",
    "iipii pa_json_dump_any",
    "iippii pa_dyn_resolve_site pa_json_dump",
    "ip pa_asyncio_task_cancel pa_asyncio_task_cancelled pa_asyncio_task_done pa_asyncio_task_result "
    "pa_big_to_i64 pa_big_truth pa_buffer_len pa_chan_recv pa_class_ctor pa_complex_truth pa_dict_version "
    "pa_dylib_load pa_event_is_set pa_exc_matches pa_exc_value_suppressed pa_file_closed pa_file_fileno "
    "pa_file_isatty pa_file_readable pa_file_seekable pa_file_tell pa_file_writable pa_future_cancel "
    "pa_future_cancelled pa_future_done pa_future_result pa_gen_close_value pa_gen_next pa_heapq_pop pa_heapq_pop_max pa_is_complex "
    "pa_is_dict pa_is_seq pa_is_slice pa_is_str pa_json_load pa_json_parse pa_list_max_i64 pa_list_min_i64 "
    "pa_lock_locked pa_obj_class_id pa_ord pa_path_exists pa_path_is_absolute pa_path_is_dir pa_path_is_file "
    "pa_path_touch pa_queue_empty pa_queue_full pa_queue_get_nowait pa_queue_qsize pa_range_all pa_range_any "
    "pa_range_first pa_range_len pa_range_step pa_range_stop pa_re_escape pa_re_groupdict pa_re_groups "
    "pa_re_lastgroup pa_re_lastindex pa_re_pattern_flags pa_re_pattern_groups pa_re_pattern_str "
    "pa_sem_locked",
    "ipf pa_list_contains_f64",
    "ipi pa_buffer_get_i64 pa_bytes_at pa_datetime_field pa_dict_contains pa_dict_contains_numeric pa_file_truncate pa_heapq_pushpop pa_heapq_pushpop_max pa_heapq_replace pa_heapq_replace_max pa_int_from_bytes "
    "pa_slice_field "
    "pa_is_instance_of pa_list_contains_i64 pa_list_sum_i64 pa_range_contains pa_range_get pa_range_sum_i64 "
    "pa_re_compile pa_re_end pa_re_group pa_re_span pa_re_start pa_str_to_i64 pa_strmap_contains "
    "pa_strmap_get pa_timedelta_field",
    "ipii pa_file_seek pa_gen_send pa_int_from_bytes_signed pa_list_contains pa_list_count pa_strmap_get_or",
    "ipiii pa_bisect_left pa_bisect_right pa_dict_get_scalar pa_dict_get_scalar_numeric pa_dict_pop_dynamic pa_next_default pa_path_mkdir",
    "ipiiii pa_bytes_method pa_list_index pa_str_method pa_strvec_split pa_strvec_split_read",
    "ipip pa_gen_send_opt pa_gen_throw_opt pa_tuple_dynamic_get",
    "ipipi pa_re_sub_fn",
    "ipp pa_attr_has pa_big_cmp pa_class_eq_any pa_complex_eq pa_complex_eq_unknown pa_datetime_cmp pa_dyn_get_attr "
    "pa_dyn_get_attr_need pa_dyn_has_attr pa_exc_class_is_a pa_exc_enter pa_exc_subclass pa_file_write "
    "pa_gen_next_opt pa_gen_throw pa_is_exc pa_is_named_class pa_list_contains_str pa_method_call0 "
    "pa_path_cmp pa_path_write_bytes pa_range_eq pa_re_expand pa_re_findall pa_re_finditer "
    "pa_re_group_str pa_set_eq pa_str_contains pa_str_eq_unknown pa_timedelta_cmp pa_timedelta_floordiv_td",
    "ippi pa_attr_get pa_dyn_attr_get pa_dyn_get_attr_or "
    "pa_re_findall_groups_str pa_re_findall_str pa_re_finditer_str pa_re_search pa_re_split pa_set_cmp",
    "ippii pa_re_search_str pa_re_split_str",
    "ippiipp pa_dyn_call_kw",
    "ippipi pa_minmax_by_keys",
    "ippp pa_dict_eq pa_list_eq",
    "ipppp pa_path_write_text",
    "ipppi pa_re_sub pa_re_subn",
    "ipppii pa_re_sub_str",
    "p pa_asyncio_future_new pa_event_new pa_exc_accept pa_exc_accept_instance pa_exc_accept_value "
    "pa_exc_info pa_exc_message pa_exc_take_value pa_exc_type_name pa_lock_new pa_sys_argv pa_taskgroup_new",
    "pff pa_complex_new",
    "pi pa_any_iter_list pa_any_path_str pa_any_to_big pa_any_type_name pa_big_from_i64 pa_big_from_u64 pa_bytes_zeros pa_chr "
    "pa_class_name_any pa_datetime_now pa_repr_any pa_sem_new pa_str_any pa_str_from_i64 pa_sys_stream "
    "pa_vt_spawn",
    "pii pa_any_dict_items pa_asyncio_wait_fd pa_buffer_new pa_chan_new pa_closure_new pa_int_to_base "
    "pa_uint_to_base",
    "piii pa_date_new pa_json_dumps_any_flags pa_range_new pa_slice_new pa_timedelta_new",
    "piiiii pa_dict_new",
    "piiiiii pa_datetime_new",
    "piipp pa_class_new",
    "pip pa_fmt_bool pa_fmt_i64 pa_fmt_u64 pa_i64_concat_str",
    "pipiip pa_json_dumps",
    "pp pa_asyncgen_aclose pa_asyncgen_anext pa_asyncio_task_exception pa_attr_dict_view pa_b64decode "
    "pa_big_abs pa_big_neg pa_big_not pa_big_str pa_bytes_decode pa_bytes_from_list pa_bytes_fromhex "
    "pa_bytes_hex pa_bytes_to_list pa_class_repr pa_complex_conj pa_complex_neg pa_complex_str "
    "pa_datetime_new_fields pa_datetime_isoformat pa_datetime_str pa_dict_copy pa_dict_items pa_dict_keys pa_dict_popitem "
    "pa_dict_values pa_enumerate_list pa_event_wait pa_exc_class_obj pa_exc_value_args pa_exc_value_cause "
    "pa_input "
    "pa_exc_value_context pa_exc_value_str pa_exc_value_type_name pa_file_encoding pa_file_errors "
    "pa_file_mode pa_file_name pa_future_exception pa_iter_chain_from_iterable pa_list_copy pa_list_reversed "
    "pa_lock_acquire pa_path_absolute pa_path_iterdir pa_path_name pa_path_new pa_path_parent pa_path_parents pa_path_parts "
    "pa_path_read_bytes pa_path_resolve pa_path_stem pa_path_str pa_path_suffix pa_queue_get pa_queue_join "
    "pa_range_repr pa_range_to_list pa_repr_bytes pa_repr_dict_any pa_repr_set pa_repr_str pa_sem_acquire "
    "pa_sha256_digest pa_sha256_hex pa_str_capwords pa_str_encode pa_str_to_list pa_str_wrap_list "
    "pa_tb_frames pa_timedelta_neg pa_timedelta_str pa_zip_star pa_zipn_list",
    "ppi pa_asyncgen_asend pa_asyncio_create_task pa_asyncio_gather pa_b64encode pa_big_from_str "
    "pa_big_round pa_big_to_base pa_bytes_repeat pa_enumerate_list_start pa_file_read pa_file_readline "
    "pa_file_readlines pa_list_repeat pa_queue_put pa_repr_tuple pa_str_concat_i64 pa_str_repeat "
    "pa_strvec_get pa_strvec_snapshot pa_timedelta_floordiv_int pa_timedelta_mul pa_timedelta_truediv_int "
    "pa_zip_star_strict pa_zipn_list_strict",
    "ppii pa_asyncgen_anext_default pa_builtin_iter pa_list_self_suffix",
    "ppiii pa_bytes_slice pa_list_slice pa_str_slice",
    "ppiiii pa_set_from_list",
    "ppiiiii pa_dict_from_pairs",
    "ppip pa_os_environ_pop pa_sorted_list pa_str_char_at_cursor",
    "ppipiii pa_file_open",
    "ppp pa_asyncgen_athrow pa_big_add pa_big_and pa_big_floordiv pa_big_fmt pa_big_lshift pa_big_mod "
    "pa_big_mul pa_big_or pa_big_pow pa_big_rshift pa_big_sub pa_big_xor pa_bytes_concat pa_complex_add "
    "pa_complex_div pa_complex_mul pa_complex_sub pa_datetime_diff pa_datetime_replace pa_datetime_strftime "
    "pa_exc_class_value_new pa_exc_class_value_new_args pa_exc_value_new pa_exc_value_new_args pa_fmt_str "
    "pa_path_glob pa_path_join pa_path_relative_to pa_path_rglob pa_path_with_name pa_path_with_suffix "
    "pa_set_difference pa_set_intersection pa_set_symdiff pa_set_union pa_timedelta_add pa_timedelta_sub "
    "pa_zip2_list",
    "pppi pa_datetime_add_delta pa_str_partition pa_zip2_list_strict",
    "pppip pa_list_sorted_by",
    "pppp pa_big_pow_mod pa_path_read_text pa_bytes_decode_ex pa_str_encode_ex",
    "ppppi pa_percent_format",
    "v pa_eh_leave pa_exc_clear pa_exc_done pa_lang_gaps_enable pa_re_purge",
    "vi pa_check_seq_send pa_print_u64 pa_vt_join pa_vt_sleep",
    "vp pa_dict_clear pa_event_set pa_file_close pa_file_flush pa_gen_close pa_handler_rearm "
    "pa_handler_suspend pa_heapq_heapify pa_heapq_heapify_max pa_list_reverse pa_lock_release pa_os_environ_update_dict pa_os_remove "
    "pa_os_rmdir pa_queue_task_done pa_sem_release",
    "vpf pa_chan_send_f",
    "vpi pa_dict_mark_flags pa_dict_reserve pa_chan_send pa_future_add_callback pa_future_set_result pa_heapq_push pa_heapq_push_max pa_list_del_index pa_list_inplace_repeat "
    "pa_list_set_len pa_queue_put_nowait pa_set_check_keys pa_dyn_list_arg_check",
    "vpif pa_buffer_set_f64",
    "vpii pa_buffer_set_i64 pa_dict_remove pa_dict_set pa_dyn_check pa_strmap_set",
    "vpiii pa_dict_bump pa_list_fill pa_list_insert pa_list_prep pa_list_set pa_list_slice_del "
    "pa_strmap_bump",
    "vpiiii pa_dyn_check_dict",
    "vpiiip pa_list_slice_assign",
    "vpip pa_list_sort",
    "vpp pa_dict_update pa_dict_update_bool pa_dict_update_f64 pa_dict_update_i2f pa_dict_update_none "
    "pa_dyn_check_nested "
    "pa_exc_register pa_file_writelines "
    "pa_future_set_exception pa_future_set_exception_value pa_list_extend pa_set_difference_update "
    "pa_set_intersect_update pa_set_symdiff_update pa_str_iadd_slot",
    "vppi pa_attr_set pa_dyn_set_attr pa_exc_leave pa_method_register pa_set_convert_keys",
    "vppiii pa_list_copy_range",
    "vppiiii pa_dict_bump_bytes_range",
    "vppip pa_list_sort_by_inplace",
    "vppp pa_file_config",
]

# Symbols with explicit effects or protocols must not share a plain descriptor.
RT_GENERIC: list[RuntimeEntry] = [
    RuntimeEntry("pa_any_arith", "iiiiii", "", "unknown", True, "throw", "tagged"),
    RuntimeEntry("pa_asyncio_run", "ip", "", "unknown", True, "throw", "unboxed_word"),
    RuntimeEntry("pa_dict_get", "ipi", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_dict_get_opt", "ipi", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_dict_get_or", "ipii", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_dict_get_numeric", "ipi", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_dict_get_opt_numeric", "ipi", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_dict_get_or_numeric", "ipii", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_dict_key_at", "ipi", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_dict_pop", "ipiii", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_dict_pop_last", "ip", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_dyn_attr_get_f", "ippi", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_dyn_from_optional", "ii", "", "unknown", True, "throw", "tagged"),
    RuntimeEntry("pa_eh_raise", "vpp", "", "void", True, "stop", ""),
    RuntimeEntry("pa_eh_raise_value_from", "vpp", "", "void", True, "stop", ""),
    RuntimeEntry("pa_eh_reraise", "v", "", "void", True, "stop", ""),
    RuntimeEntry("pa_eh_rethrow", "v", "", "void", True, "stop", ""),
    RuntimeEntry("pa_exc_reraise", "v", "", "void", True, "stop", ""),
    RuntimeEntry("pa_exc_reraise_value_if", "vp", "", "void", True, "throw", ""),
    RuntimeEntry("pa_handler_discard", "vp", "t", "void", True, "normal", "release"),
    RuntimeEntry("pa_handler_free", "vp", "t", "void", True, "normal", "release"),
    RuntimeEntry("pa_handler_leave", "vp", "t", "void", True, "normal", "release"),
    RuntimeEntry("pa_handler_push", "p", "", "unknown", True, "normal", "handler"),
    RuntimeEntry("pa_json_loads", "ipp", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_json_op", "iiiii", "", "unknown", True, "throw", "raw"),
    RuntimeEntry("pa_len_bytes", "ip", "r", "scalar", False, "normal", ""),
    RuntimeEntry("pa_list_append", "vpii", "wcr", "void", True, "throw", ""),
    RuntimeEntry("pa_list_new", "pii", "rr", "fresh", True, "throw", ""),
    RuntimeEntry("pa_queue_new", "pii", "rr", "fresh", True, "throw", ""),
    RuntimeEntry("pa_raise", "vpp", "", "void", True, "stop", ""),
    RuntimeEntry("pa_raise_args", "vpp", "", "void", True, "stop", "cleanup_tail"),
    RuntimeEntry("pa_raise_instance", "vpp", "", "void", True, "stop", ""),
    RuntimeEntry("pa_raise_own", "vpp", "tt", "void", True, "stop", ""),
    RuntimeEntry("pa_raise_value_from", "vpp", "", "void", True, "stop", ""),
    RuntimeEntry("pa_rc_dec_unknown", "vi", "t", "void", True, "throw", "dec"),
    RuntimeEntry("pa_rc_inc_unknown", "ii", "r", "unknown", False, "normal", "retain"),
    RuntimeEntry("pa_rc_temp_unknown", "vi", "r", "void", True, "throw", "temp"),
    RuntimeEntry("pa_re_subn_str", "ipppii", "", "unknown", True, "throw", ""),
    RuntimeEntry("pa_reraise", "v", "", "void", True, "stop", ""),
    RuntimeEntry("pa_str_concat", "ppp", "rr", "unknown", True, "throw", ""),
    RuntimeEntry("pa_strvec_append", "vpii", "wcr", "void", True, "throw", ""),
    RuntimeEntry("pa_strvec_set", "vpii", "wrc", "void", True, "throw", ""),
    RuntimeEntry("pa_sys_exit", "vi", "r", "void", True, "exit", "cleanup_tail"),
    RuntimeEntry("pa_sys_exit_str", "vp", "r", "void", True, "exit", "cleanup_tail"),
]

# A tagged pair is a separate C function, not the signature of the IR call.
RT_SPECIAL: list[RuntimeEntry] = [
    RuntimeEntry("pa_print_lock", "v", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_sep", "v", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_end", "v", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_flush", "v", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_unlock", "v", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_i64", "vi", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_f64", "vf", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_str", "vp", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_bool", "vi", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_bytes", "vp", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_none", "v", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_any", "vi", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_print_any_repr", "vi", "", "void", True, "throw", "print"),
    RuntimeEntry("pa_any_from_f64", "if", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_fmt_f64", "pfp", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_sys_float_info_f", "fi", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_math_fabs", "ff", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_math_sqrt", "ff", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_float_is_integer", "if", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_float_hex", "pf", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_float_as_integer_ratio", "if", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_hash_f64", "if", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_round_f64", "ffi", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_big_from_f64", "pf", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_big_cmp_f64", "ipf", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_num_cmp_i64_f64", "iif", "rr", "scalar", False, "normal", "fp"),
    RuntimeEntry("pa_asyncio_sleep", "pf", "", "unknown", True, "throw", "fp"),
    RuntimeEntry("pa_any_cmp_t", "iiiiii", "", "unknown", True, "throw", "native"),
    RuntimeEntry("pa_any_to_i64_t", "iii", "", "unknown", True, "throw", "native"),
    RuntimeEntry("pa_any_is_float_t", "iii", "", "unknown", True, "throw", "native"),
    RuntimeEntry("pa_any_to_f64_t", "fii", "", "unknown", True, "throw", "native"),
    RuntimeEntry("pa_rc_mark", "i", "", "scalar", False, "normal", "mark"),
    RuntimeEntry("pa_rc_cleanup", "vi", "r", "void", True, "normal", "cleanup"),
    RuntimeEntry("pa_rc_inc", "vp", "r", "void", False, "normal", "retain"),
    RuntimeEntry("pa_rc_dec", "vp", "t", "void", True, "throw", "dec"),
    RuntimeEntry("pa_rc_dec_exit", "vp", "t", "void", True, "throw", "dec"),
    RuntimeEntry("pa_rc_temp", "vp", "r", "void", True, "throw", "temp"),
    RuntimeEntry("pa_rc_temp_take", "vp", "t", "void", False, "throw", "take"),
    RuntimeEntry("pa_raise_value", "vp", "", "void", True, "stop", ""),
    RuntimeEntry("pa_list_get", "ipi", "rr", "borrow", True, "throw", ""),
    RuntimeEntry("pa_dict_try_get", "ipip", "", "scalar", True, "throw", "writeback"),
    RuntimeEntry("pa_dict_try_get_str", "ipip", "", "scalar", True, "throw", "writeback"),
    RuntimeEntry("pa_any_big_binary", "iiiiii", "", "unknown", True, "throw", "tagged"),
    RuntimeEntry("pa_any_neg", "iii", "", "unknown", True, "throw", "tagged"),
    RuntimeEntry("pa_any_invert", "iii", "", "unknown", True, "throw", "tagged"),
    RuntimeEntry("pa_any_arith_t", "diiiiii", "", "unknown", True, "throw", "native"),
    RuntimeEntry("pa_any_big_binary_t", "diiiii", "", "unknown", True, "throw", "native"),
    RuntimeEntry("pa_any_neg_t", "diii", "", "unknown", True, "throw", "native"),
    RuntimeEntry("pa_any_invert_t", "dii", "", "unknown", True, "throw", "native"),
    RuntimeEntry("pa_dyn_from_optional_t", "dii", "", "unknown", True, "throw", "native"),
    RuntimeEntry("pa_timeout_new", "pf", "", "unknown", True, "throw", ""),
    RuntimeEntry("pa_asyncio_wait_for", "ppf", "", "unknown", True, "throw", ""),
    RuntimeEntry("pa_buffer_get_f64_h", "fpiii", "", "scalar", True, "throw", "bufh"),
    RuntimeEntry("pa_buffer_set_f64_h", "vpifii", "", "void", True, "throw", "bufh"),
    RuntimeEntry("pa_buffer_get_i64_h", "ipiii", "", "scalar", True, "throw", "bufh"),
    RuntimeEntry("pa_buffer_set_i64_h", "vpiiii", "", "void", True, "throw", "bufh"),
    RuntimeEntry("pa_buffer_get_f64_u", "fpiii", "", "scalar", True, "throw", "bufu"),
    RuntimeEntry("pa_buffer_set_f64_u", "vpifii", "", "void", True, "throw", "bufu"),
    RuntimeEntry("pa_buffer_get_i64_u", "ipiii", "", "scalar", True, "throw", "bufu"),
    RuntimeEntry("pa_buffer_set_i64_u", "vpiiii", "", "void", True, "throw", "bufu"),
    RuntimeEntry("pa_bytes_at_h", "ipiii", "", "scalar", True, "throw", "bufh"),
]


class RuntimeCatalog:
    def __init__(self, prototypes: list[str], generic: list[RuntimeEntry], special: list[RuntimeEntry]) -> None:
        self.index: dict[str, RuntimeEntry] = {}
        self.generic: dict[str, int] = {}
        self.stops: list[str] = []
        self.unknown: RuntimeEntry = RuntimeEntry("", "", "", "unknown", True, "throw", "")
        for row in prototypes:
            parts: list[str] = row.split(" ")
            if len(parts) < 2 or not parts[0]:
                raise ValueError("invalid runtime prototype: " + row)
            shared: RuntimeEntry = generic_entry("", parts[0])
            for symbol in parts[1:]:
                self.register(symbol, shared)
                self.generic[symbol] = 1
        for entry in generic:
            self.register(entry.name, entry)
            self.generic[entry.name] = 1
        for entry in special:
            self.register(entry.name, entry)

    def register(self, symbol: str, entry: RuntimeEntry) -> None:
        if not symbol or not entry.signature or (entry.inputs and len(entry.inputs) != entry.arity):
            raise ValueError("invalid runtime contract: " + symbol)
        if symbol in self.index:
            raise ValueError("duplicate runtime symbol: " + symbol)
        self.index[symbol] = entry
        if entry.noreturn:
            self.stops.append(symbol)


RUNTIME_ABI: RuntimeCatalog = RuntimeCatalog(RT_PROTOTYPES, RT_GENERIC, RT_SPECIAL)


def runtime_entry(name: str) -> RuntimeEntry:
    return RUNTIME_ABI.index.get(name, RUNTIME_ABI.unknown)


def runtime_check_call(name: str, count: int) -> None:
    entry: RuntimeEntry = runtime_entry(name)
    if entry.protocol == "native":
        raise ValueError("runtime ABI: physical symbol in logical call: " + name)
    if entry.arity >= 0 and entry.arity != count:
        raise ValueError("runtime ABI: " + name + " expected " + str(entry.arity) + " arguments, got " + str(count))
