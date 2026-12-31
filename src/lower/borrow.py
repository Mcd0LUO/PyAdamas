# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Read-only borrow: caller-owned list/tuple params stay alive for the call.
# When the root slot is unmodified and elements neither mutate nor escape, elide
# element retains, old-value loads/releases, and exit releases (keep zero stores).
# Skip when safety cannot be proven (external writes, suspends, eh, unclassified rt).

# Runtime calls below do not invalidate borrowed refs (sync ops are lock/flush only).
BORROW_PURE_RT: list[str] = [
    "pa_list_new", "pa_list_get", "pa_list_contains", "pa_list_eq", "pa_list_index", "pa_list_count", "pa_list_sum_i64", "pa_list_sum_f64",
    "pa_list_min_i64", "pa_list_max_i64", "pa_list_slice", "pa_list_copy", "pa_list_reversed", "pa_sorted_list", "pa_list_sorted_by", "pa_list_repeat",
    "pa_str_concat", "pa_str_char_at", "pa_str_char_at_cursor", "pa_str_slice", "pa_len_bytes", "pa_str_to_i64", "pa_str_to_f64", "pa_str_from_i64",
    "pa_str_from_f64", "pa_str_from_bool", "pa_str_from_none", "pa_str_repeat", "pa_str_encode", "pa_str_to_list", "pa_str_capwords", "pa_str_wrap_list",
    "pa_bytes_at", "pa_bytes_slice", "pa_bytes_concat", "pa_bytes_repeat", "pa_bytes_decode", "pa_bytes_to_list", "pa_bytes_from_list", "pa_bytes_zeros",
    "pa_ord", "pa_chr", "pa_int_to_base", "pa_int_bit_length", "pa_abs_i64", "pa_round_f64", "pa_round_i64", "pa_print_i64",
    "pa_print_u64", "pa_print_f64", "pa_print_bool", "pa_print_str", "pa_print_bytes", "pa_print_none", "pa_print_sep", "pa_print_end",
    "pa_panic", "pa_panic_div0", "pa_panic_overflow", "pa_rc_inc", "pa_rc_dec", "pa_rc_dec_exit", "pa_rc_inc_unknown", "pa_rc_dec_unknown",
    "pa_gc_write_barrier", "pa_rc_temp", "pa_rc_temp_unknown", "pa_rc_temp_take", "pa_rc_mark", "pa_rc_cleanup", "pa_rc_shutdown", "pa_gc_shutdown",
    "pa_closure_new", "pa_dict_new", "pa_dict_set", "pa_dict_get", "pa_dict_get_or", "pa_dict_get_opt", "pa_dict_contains", "pa_dict_key_at",
    "pa_dict_version", "pa_dict_keys", "pa_dict_values", "pa_dict_items", "pa_dict_eq", "pa_dict_copy", "pa_dict_from_pairs", "pa_dict_pop",
    "pa_dict_popitem", "pa_dict_pop_last", "pa_dict_remove", "pa_dict_clear", "pa_dict_update", "pa_dict_update_f64", "pa_dict_update_bool",
    "pa_dict_update_i2f", "pa_dict_update_none", "pa_set_eq", "pa_set_from_list", "pa_set_union",
    "pa_set_intersection", "pa_set_difference", "pa_set_symdiff", "pa_set_intersect_update", "pa_set_difference_update", "pa_set_symdiff_update", "pa_isinstance", "pa_isinstance_class",
    "pa_is_named_class", "pa_is_exc", "pa_is_seq", "pa_is_dict", "pa_is_slice", "pa_slice_new", "pa_slice_field", "pa_slice_bound_opt", "pa_any_type_name", "pa_is_str", "pa_is_complex", "pa_obj_class_id", "pa_class_name",
    "pa_class_repr", "pa_class_new", "pa_class_eq_any", "pa_class_ctor", "pa_class_method", "pa_super_lookup", "pa_attr_get", "pa_attr_has", "pa_attr_dict_view",
    "pa_template_new", "pa_interp_new", "pa_template_interps", "pa_template_strings",
    "pa_template_values", "pa_interp_value", "pa_interp_expr", "pa_interp_conv", "pa_interp_fmt",
    "pa_attr_set", "pa_dyn_has_attr", "pa_complex_new", "pa_complex_add", "pa_complex_sub", "pa_complex_mul", "pa_complex_div", "pa_complex_neg",
    "pa_complex_abs", "pa_complex_str", "pa_complex_eq", "pa_complex_truth", "pa_fmt_i64", "pa_fmt_bool", "pa_fmt_f64", "pa_fmt_str",
    "pa_fmt_complex", "pa_repr_str", "pa_math_sqrt", "pa_math_floor", "pa_math_ceil", "pa_math_fabs", "pa_math_sin", "pa_math_cos",
    "pa_math_tan", "pa_math_log_base", "pa_math_log2", "pa_math_log10", "pa_math_exp", "pa_math_pow", "pa_math_fmod", "pa_math_atan2",
    "pa_math_hypot", "pa_math_degrees", "pa_math_radians", "pa_math_trunc", "pa_math_copysign", "pa_math_isnan", "pa_math_isinf", "pa_math_isfinite",
    "pa_math_factorial", "pa_math_gcd", "pa_math_lcm", "pa_math_fsum", "pa_hash_f64", "pa_math_acos", "pa_math_asin", "pa_math_atan",
    "pa_math_acosh", "pa_math_asinh", "pa_math_atanh", "pa_math_cbrt", "pa_math_cosh", "pa_math_sinh", "pa_math_tanh", "pa_math_exp2",
    "pa_math_expm1", "pa_math_log1p", "pa_math_erf", "pa_math_erfc", "pa_math_gamma", "pa_math_lgamma", "pa_math_ulp", "pa_math_nextafter",
    "pa_math_remainder", "pa_math_ldexp", "pa_math_fma", "pa_math_isclose", "pa_math_frexp", "pa_math_modf", "pa_math_isqrt", "pa_math_comb",
    "pa_math_perm", "pa_math_prod", "pa_math_sumprod", "pa_math_dist", "pa_sys_argv", "pa_sys_exit", "pa_sys_stream", "pa_sys_executable",
    "pa_lang_gaps_enable", "pa_exc_info", "pa_tb_frames", "pa_repr_set", "pa_repr_bytes", "pa_handler_push", "pa_handler_leave", "pa_handler_discard",
    "pa_exc_matches", "pa_exc_accept", "pa_exc_accept_value", "pa_exc_accept_instance", "pa_exc_done", "pa_exc_enter", "pa_exc_leave", "pa_exc_clear",
    "pa_exc_reraise", "pa_exc_take_value", "pa_exc_reraise_value_if", "pa_exc_type_name", "pa_exc_value_type_name", "pa_exc_message", "pa_exc_value_args", "pa_exc_value_str",
    "pa_exc_value_context", "pa_exc_value_suppressed", "pa_exc_explicit_cause",
    "pa_exc_value_cause", "pa_exc_value_new", "pa_exc_value_new_args", "pa_exc_register", "pa_raise_instance", "pa_raise", "pa_raise_own", "pa_raise_args",
    "pa_raise_value", "pa_raise_value_from", "pa_reraise", "pa_eh_raise", "pa_eh_raise_value_from", "pa_eh_reraise", "pa_eh_rethrow", "pa_eh_land",
    "pa_eh_enter", "pa_eh_leave", "pa_range_new", "pa_range_len", "pa_range_first", "pa_range_step", "pa_range_stop", "pa_range_get",
    "pa_range_contains", "pa_range_eq", "pa_range_sum_i64", "pa_range_sum_f64", "pa_range_min_i64", "pa_range_max_i64", "pa_range_any", "pa_range_all",
    "pa_range_to_list", "pa_range_repr", "pa_enumerate_list", "pa_zip2_list", "pa_itertools_chain", "pa_itertools_repeat", "pa_itertools_product", "pa_itertools_permutations",
    "pa_itertools_combinations", "pa_itertools_combinations_wr", "pa_itertools_zip_longest", "pa_itertools_accumulate", "pa_collections_counter", "pa_collections_most_common", "pa_json_loads", "pa_sha256_digest",
    "pa_sha256_hex", "pa_b64encode", "pa_b64decode", "pa_file_open", "pa_file_config", "pa_file_encoding", "pa_file_errors", "pa_file_read",
    "pa_file_readline", "pa_file_readlines", "pa_file_write", "pa_file_writelines", "pa_file_seek", "pa_file_tell", "pa_file_truncate", "pa_file_fileno",
    "pa_file_isatty", "pa_file_readable", "pa_file_writable", "pa_file_seekable", "pa_file_closed", "pa_file_name", "pa_file_mode", "pa_file_close",
    "pa_file_flush", "pa_input", "pa_random_new", "pa_random_seed", "pa_random_next", "pa_random_randint", "pa_random_choice", "pa_random_uniform",
    "pa_random_gseed", "pa_random_gnext", "pa_random_grandint", "pa_random_gchoice", "pa_random_guniform", "pa_random_randrange", "pa_random_getrandbits", "pa_random_gauss",
    "pa_random_expovariate", "pa_random_triangular", "pa_random_sample", "pa_random_choices", "pa_os_mkdir", "pa_os_rmdir", "pa_os_remove", "pa_os_rename",
    "pa_os_getcwd", "pa_os_cpu_count", "pa_os_path_join", "pa_os_path_exists", "pa_os_path_isdir", "pa_os_path_isfile", "pa_os_getpid", "pa_os_chdir",
    "pa_os_chmod", "pa_os_access", "pa_os_makedirs", "pa_os_path_realpath", "pa_os_path_getsize", "pa_os_path_getmtime", "pa_os_path_split", "pa_os_path_samefile",
    "pa_os_close", "pa_os_path_islink", "pa_os_listdir", "pa_os_getenv", "pa_os_path_basename", "pa_os_path_dirname", "pa_os_path_splitext", "pa_os_path_normpath",
    "pa_os_path_abspath", "pa_os_path_expanduser", "pa_subprocess_run", "pa_subprocess_returncode", "pa_subprocess_stdout", "pa_subprocess_stderr", "pa_popen_new", "pa_popen_pid",
    "pa_popen_returncode", "pa_popen_stdout", "pa_popen_stderr", "pa_popen_stdin", "pa_popen_wait", "pa_popen_kill", "pa_popen_terminate", "pa_popen_send_signal",
    "pa_popen_communicate", "pa_time_time", "pa_time_monotonic", "pa_time_perf_counter", "pa_time_sleep", "pa_re_compile", "pa_re_search_str", "pa_re_search",
    "pa_re_findall_str", "pa_re_findall_groups_str", "pa_re_findall", "pa_re_sub_str", "pa_re_sub", "pa_re_split_str", "pa_re_split", "pa_re_escape",
    "pa_re_pattern_groups", "pa_re_pattern_flags", "pa_re_pattern_str", "pa_re_finditer", "pa_re_finditer_str", "pa_re_expand", "pa_re_group", "pa_re_group_str",
    "pa_re_groups", "pa_re_groupdict", "pa_re_lastindex", "pa_re_lastgroup", "pa_re_start", "pa_re_end", "pa_re_span", "pa_date_new",
    "pa_datetime_new", "pa_datetime_new_fields", "pa_datetime_now", "pa_datetime_field", "pa_datetime_isoformat", "pa_datetime_strftime", "pa_timedelta_new", "pa_timedelta_field", "pa_timedelta_total_seconds",
    "pa_timedelta_cmp", "pa_timedelta_add", "pa_timedelta_sub", "pa_timedelta_mul", "pa_timedelta_neg", "pa_timedelta_floordiv_int", "pa_timedelta_truediv_int", "pa_timedelta_floordiv_td",
    "pa_timedelta_truediv_td", "pa_timedelta_str", "pa_datetime_replace", "pa_datetime_add_delta", "pa_datetime_diff", "pa_datetime_cmp", "pa_path_new", "pa_path_str", "pa_path_cmp",
    "pa_path_join", "pa_path_name", "pa_path_stem", "pa_path_suffix", "pa_path_parent", "pa_path_exists", "pa_path_is_file", "pa_path_is_dir",
    "pa_path_read_text", "pa_path_write_text", "pa_path_iterdir", "pa_path_glob", "pa_path_mkdir", "pa_path_with_suffix", "pa_path_parts", "pa_path_read_bytes",
    "pa_path_write_bytes", "pa_path_is_absolute", "pa_path_relative_to", "pa_path_resolve", "pa_path_absolute", "pa_path_touch", "pa_deque_new", "pa_deque_from_list",
    "pa_deque_to_list", "pa_deque_len", "pa_deque_maxlen", "pa_deque_get", "pa_deque_count", "pa_deque_index", "pa_deque_copy", "pa_deque_append",
    "pa_deque_appendleft", "pa_deque_pop", "pa_deque_popleft", "pa_deque_set", "pa_deque_rotate", "pa_deque_clear", "pa_deque_extend", "pa_deque_extendleft",
    "pa_deque_remove", "pa_deque_insert", "pa_deque_reverse", "pa_vt_shutdown", "pa_print_lock", "pa_print_unlock", "pa_print_flush",
];


def borrow_rt_ok(name: str) -> bool:
    i: int = 0
    while i < len(BORROW_PURE_RT):
        if BORROW_PURE_RT[i] == name:
            return True
        i += 1
    return False


def borrow_operands(r: Rec) -> list[int]:
    rec_sync(r)
    return r.uses


def rec_slot(r: Rec) -> int:
    rec_sync(r)
    return r.operands.slot


def rec_value(r: Rec) -> int:
    rec_sync(r)
    return r.uses[0] if r.uses else -1


def borrow_rt_name(r: Rec) -> str:
    rec_sync(r)
    return r.operands.symbol


def borrow_const_int(r: Rec) -> int:
    rec_sync(r)
    return int(r.operands.immediate)


def borrow_is_container_ty(t: str) -> bool:
    # Dicts and sets cannot be borrow roots.
    if t in ("list", "tuple"):
        return True
    if len(t) > 6 and t[len(t) - 1] == "]" and (t.startswith("list[") or t.startswith("tuple[")):
        return True
    return False


def borrow_ty_has_token(t: str, name: str) -> bool:
    # True if identifier name appears as a standalone token in t.
    n: int = len(name)
    if n == 0:
        return False
    i: int = 0
    while i + n <= len(t):
        if t[i:i + n] == name:
            b_ok: bool = False
            if i == 0:
                b_ok = True
            else:
                c: str = t[i - 1]
                if not ((c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or
                        (c >= "0" and c <= "9") or c == "_"):
                    b_ok = True
            a_ok: bool = False
            j: int = i + n
            if j == len(t):
                a_ok = True
            else:
                c2: str = t[j]
                if not ((c2 >= "a" and c2 <= "z") or (c2 >= "A" and c2 <= "Z") or
                        (c2 >= "0" and c2 <= "9") or c2 == "_"):
                    a_ok = True
            if b_ok and a_ok:
                return True
        i += 1
    return False


def borrow_contains_class(scope_ctx: PyImportContext, t: str) -> bool:
    # Treat user classes conservatively for destructor and conversion side effects.
    if t == "":
        return False
    if cls_find(scope_ctx, t) >= 0:
        return True
    i: int = 0
    while i < len(scope_ctx.registry.names):
        if borrow_ty_has_token(t, scope_ctx.registry.names[i]):
            return True
        i += 1
    return False


def borrow_zero_list(n: int) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < n:
        out.append(0)
        i += 1
    return out


def borrow_minus_list(n: int) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < n:
        out.append(-1)
        i += 1
    return out


def borrow_bb_targets(r: Rec) -> list[int]:
    if r.op not in ("jump", "branch"):
        return []
    rec_sync(r)
    if r.op == "branch":
        return [r.operands.target, r.operands.target2]
    return [r.operands.target]

class BorrowPass:
    # Explicit class-body field annotations are required because helper-call initializers
    # are not handled by implicit field inference.
    imports_ctx: PyImportContext
    f: IrFn
    ns: int
    nv: int
    def_blk: list[int]
    def_pos: list[int]
    multidef: list[int]
    nuses: list[int]
    use_b: list[list[int]]
    use_p: list[list[int]]
    param_slot: list[int]
    addr_taken: list[int]
    reach: list[int]
    has_hard_bad: int
    has_user_call: int
    class_values: int
    edits: list[int]

    def __init__(self, imports_ctx: PyImportContext, f: IrFn) -> None:
        self.imports_ctx = imports_ctx
        self.f = f
        self.ns = len(f.slot_ty)
        self.nv = 0
        self.def_blk = []
        self.def_pos = []
        self.multidef = []
        self.nuses = []
        self.use_b = []
        self.use_p = []
        self.param_slot = []
        self.addr_taken = []
        self.reach = []
        self.has_hard_bad = 0
        self.has_user_call = 0
        self.class_values = 0
        self.edits = []

    def inst(self, b: int, i: int) -> Rec:
        return self.f.blocks[b].insts[i]

    def build_reach(self) -> None:
        # Mark blocks reachable from entry and exception handlers.
        nb: int = len(self.f.blocks)
        self.reach = borrow_zero_list(nb)
        if nb == 0:
            return
        self.reach[0] = 1
        work: list[int] = [0]
        bi: int = 0
        while bi < nb:
            ins: list[Rec] = self.f.blocks[bi].insts
            j: int = 0
            while j < len(ins):
                if ins[j].op == "eh.landing.pad" or ins[j].op == "eh.end":
                    if self.reach[bi] == 0:
                        self.reach[bi] = 1
                        work.append(bi)
                    break
                j += 1
            bi += 1
        while len(work) > 0:
            b: int = work[len(work) - 1]
            work.pop()
            ins = self.f.blocks[b].insts
            j = 0
            while j < len(ins):
                tg: list[int] = borrow_bb_targets(ins[j])
                q: int = 0
                while q < len(tg):
                    t: int = tg[q]
                    if t >= 0 and t < nb and self.reach[t] == 0:
                        self.reach[t] = 1
                        work.append(t)
                    q += 1
                j += 1
        return

    def reachable(self, b: int) -> int:
        if b < 0 or b >= len(self.reach):
            return 0
        return self.reach[b]

    def build(self) -> None:
        f: IrFn = self.f
        ns: int = self.ns
        self.build_reach()
        # Include both definitions and reads, even when a value has no users.
        maxv: int = f.nv
        bi: int = 0
        while bi < len(f.blocks):
            ins: list[Rec] = f.blocks[bi].insts
            j: int = 0
            while j < len(ins):
                if ins[j].dst >= maxv:
                    maxv = ins[j].dst + 1
                vs: list[int] = borrow_operands(ins[j])
                k: int = 0
                while k < len(vs):
                    if vs[k] + 1 > maxv:
                        maxv = vs[k] + 1
                    k += 1
                j += 1
            bi += 1
        nv: int = maxv
        self.nv = nv
        self.def_blk = borrow_minus_list(nv)
        self.def_pos = borrow_minus_list(nv)
        self.multidef = borrow_zero_list(nv)
        self.nuses = borrow_zero_list(nv)
        self.use_b = []
        self.use_p = []
        v: int = 0
        while v < nv:
            self.use_b.append([])
            self.use_p.append([])
            v += 1
        self.param_slot = borrow_zero_list(ns)
        p: int = 0
        while p < len(f.params):
            s: int = f.params[p]
            if s >= 0 and s < ns:
                self.param_slot[s] = 1
            p += 1
        self.addr_taken = borrow_zero_list(ns)
        bi = 0
        while bi < len(f.blocks):
            ins = f.blocks[bi].insts
            j = 0
            while j < len(ins):
                r: Rec = ins[j]
                if r.dst >= 0 and r.dst < nv:
                    if self.def_blk[r.dst] >= 0:
                        self.multidef[r.dst] = 1
                    self.def_blk[r.dst] = bi
                    self.def_pos[r.dst] = j
                vs = borrow_operands(r)
                k: int = 0
                while k < len(vs):
                    u: int = vs[k]
                    if u >= 0 and u < nv:
                        self.nuses[u] += 1
                        self.use_b[u].append(bi)
                        self.use_p[u].append(j)
                    k += 1
                op: str = r.op
                if op == "slot.addr":
                    s2: int = rec_slot(r)
                    if s2 >= 0 and s2 < ns:
                        self.addr_taken[s2] = 1
                elif op == "global.addr":
                    # Address-taken globals may be mutated externally.
                    self.has_hard_bad = 1
                elif op == "call.direct" or op == "vcall" or op == "call" or op == "import.module":
                    self.has_user_call = 1
                elif op == "call.rt":
                    if not borrow_rt_ok(borrow_rt_name(r)):
                        self.has_hard_bad = 1
                elif op == "index.set" or op == "index.set.unchecked" or op == "field.set":
                    # Skip function when receiver/container root aliasing is unproven.
                    self.has_hard_bad = 1
                elif op[0:4] == "gen.":
                    self.has_hard_bad = 1
                elif (op == "call.extern" or op == "load.extern" or op == "store.extern" or
                      op == "ptr.load" or op == "ptr.store"):
                    self.has_hard_bad = 1
                j += 1
            bi += 1
        # Check slots, params, returns, and vregs for class values (uncontrolled __del__/__str__).
        self.class_values = 0
        i2: int = 0
        while i2 < ns:
            if borrow_contains_class(self.imports_ctx, f.slot_ty[i2]):
                self.class_values = 1
            i2 += 1
        i2 = 0
        while i2 < len(f.vtypes):
            if borrow_contains_class(self.imports_ctx, f.vtypes[i2]):
                self.class_values = 1
            i2 += 1
        i2 = 0
        while i2 < len(f.param_ty):
            if borrow_contains_class(self.imports_ctx, f.param_ty[i2]):
                self.class_values = 1
            i2 += 1
        if borrow_contains_class(self.imports_ctx, f.ret):
            self.class_values = 1
        return

    def trace(self, v0: int) -> list[int]:
        # Trace single-def mov chain; give up on multiple defs or excessive depth.
        v: int = v0
        depth: int = 0
        while v >= 0 and depth < 32:
            if v >= self.nv:
                return [0, -1, -1]
            if self.multidef[v] == 1:
                return [0, -1, -1]
            b: int = self.def_blk[v]
            if b < 0:
                return [0, -1, -1]
            pos: int = self.def_pos[v]
            r: Rec = self.inst(b, pos)
            if r.op != "mov":
                return [1, b, pos]
            ops: list[int] = borrow_operands(r)
            if len(ops) < 1:
                return [0, -1, -1]
            v = ops[0]
            depth += 1
        return [0, -1, -1]

    def trace_zero(self, v: int) -> int:
        tr: list[int] = self.trace(v)
        if tr[0] == 0:
            return 0
        r: Rec = self.inst(tr[1], tr[2])
        if r.op != "const.int":
            return 0
        if borrow_const_int(r) == 0:
            return 1
        return 0

    def is_exit_zero_store(self, bi: int, i: int, s: int) -> int:
        # Exit release pattern: [load.slot s; rc_dec(loadres); (const 0)*; store.slot s, 0].
        ins: list[Rec] = self.f.blocks[bi].insts
        if i < 0 or i >= len(ins):
            return 0
        st: Rec = ins[i]
        if st.op != "store.slot" or rec_slot(st) != s:
            return 0
        if self.trace_zero(rec_value(st)) == 0:
            return 0
        j: int = i
        while j > 0 and ins[j - 1].op == "const.int" and borrow_const_int(ins[j - 1]) == 0:
            j -= 1
        if j < 2:
            return 0
        ld: Rec = ins[j - 2]
        dc: Rec = ins[j - 1]
        if ld.op != "load.slot" or rec_slot(ld) != s or ld.dst < 0:
            return 0
        if dc.op != "call.rt" or borrow_rt_name(dc) != "pa_rc_dec":
            return 0
        da: list[int] = borrow_operands(dc)
        if len(da) != 1 or da[0] != ld.dst:
            return 0
        return 1

    def is_exit_load(self, bi: int, i: int, s: int) -> int:
        ins: list[Rec] = self.f.blocks[bi].insts
        if i < 0 or i + 1 >= len(ins):
            return 0
        r: Rec = ins[i]
        if r.op != "load.slot" or rec_slot(r) != s or r.dst < 0:
            return 0
        dc: Rec = ins[i + 1]
        if dc.op != "call.rt" or borrow_rt_name(dc) != "pa_rc_dec":
            return 0
        da: list[int] = borrow_operands(dc)
        if len(da) != 1 or da[0] != r.dst:
            return 0
        j: int = i + 2
        while j < len(ins) and ins[j].op == "const.int" and borrow_const_int(ins[j]) == 0:
            j += 1
        if j >= len(ins):
            return 0
        st: Rec = ins[j]
        if st.op != "store.slot" or rec_slot(st) != s:
            return 0
        if self.trace_zero(rec_value(st)) == 0:
            return 0
        return 1

    def param_has_real_store(self, p: int) -> int:
        # Real write: any store.slot p other than exit zeroing (includes del/overwrite).
        bi: int = 0
        while bi < len(self.f.blocks):
            if self.reachable(bi) == 0:
                bi += 1
                continue
            ins: list[Rec] = self.f.blocks[bi].insts
            i: int = 0
            while i < len(ins):
                r: Rec = ins[i]
                if r.op == "store.slot" and rec_slot(r) == p:
                    if self.is_exit_zero_store(bi, i, p) == 0:
                        return 1
                i += 1
            bi += 1
        return 0

    def validate_param_root(self, p: int, s: int) -> int:
        # Only accept borrow roots originating from parameters.
        if p == s:
            return 0
        if p < 0 or p >= self.ns:
            return 0
        if self.addr_taken[p] == 1:
            return 0
        if not borrow_is_container_ty(self.f.slot_ty[p]):
            return 0
        if self.param_slot[p] == 0:
            return 0
        if self.param_has_real_store(p) == 1:
            return 0
        return 1

    def use_ok(self, r: Rec, x: int, s: int) -> int:
        # User calls and dynamic dispatch may let borrowed values escape.
        op: str = r.op
        ops: list[int] = borrow_operands(r)
        if (op == "bin.add" or op == "bin.sub" or op == "bin.mul" or op == "bin.div" or
                op == "bin.floordiv" or op == "bin.mod" or op == "bin.pow" or
                op == "bin.and" or op == "bin.or" or op == "bin.xor" or
                op == "bin.shl" or op == "bin.shr" or
                op == "un.neg" or op == "un.pos" or op == "un.bitnot" or op == "un.not" or
                op == "cmp.lt" or op == "cmp.le" or op == "cmp.gt" or op == "cmp.ge" or
                op == "cmp.eq" or op == "cmp.ne" or op == "convert" or op == "len"):
            return 1
        if op == "index.get" or op == "index.get.unchecked":
            if len(ops) > 0 and ops[0] == x:
                return 1
            return 0
        if op == "field.get" or op == "branch" or op == "return":
            if len(ops) > 0 and ops[0] == x:
                return 1
            return 0
        if op == "store.slot":
            if rec_slot(r) != s and rec_value(r) == x:
                return 1
            return 0
        if op == "store.global":
            if rec_value(r) == x:
                return 1
            return 0
        if op == "index.set" or op == "index.set.unchecked":
            if len(ops) >= 3 and ops[2] == x:
                return 1
            return 0
        if op == "field.set":
            if len(ops) >= 2 and ops[1] == x:
                return 1
            return 0
        if op == "list.new" or op == "tuple.new":
            return 1
        if op == "call.rt":
            nm: str = borrow_rt_name(r)
            if (nm == "pa_rc_dec" or nm == "pa_rc_dec_exit" or nm == "pa_rc_dec_unknown" or
                    nm == "pa_rc_temp_take" or nm == "pa_rc_temp" or
                    nm == "pa_rc_temp_unknown" or nm == "pa_rc_cleanup"):
                return 0
            if borrow_rt_ok(nm):
                return 1
            return 0
        if op == "call" or op == "call.direct" or op == "vcall":
            return 0
        return 0

    def walk_uses(self, v0: int, s: int) -> int:
        # Follow all uses through mov chains; any unsafe use rejects the candidate.
        work: list[int] = [v0]
        seen: list[int] = borrow_zero_list(self.nv)
        while len(work) > 0:
            x: int = work[len(work) - 1]
            work.pop()
            if x < 0 or x >= self.nv:
                continue
            if seen[x] == 1:
                continue
            seen[x] = 1
            q: int = 0
            while q < len(self.use_b[x]):
                bi: int = self.use_b[x][q]
                pos: int = self.use_p[x][q]
                r: Rec = self.inst(bi, pos)
                if r.op == "mov" and r.dst >= 0:
                    work.append(r.dst)
                    q += 1
                    continue
                if self.use_ok(r, x, s) == 0:
                    return 0
                q += 1
        return 1

    def pos_in(self, pos_list: list[int], key: int) -> int:
        i: int = 0
        while i < len(pos_list):
            if pos_list[i] == key:
                return 1
            i += 1
        return 0

    def analyze(self, s: int) -> int:
        # Record deletions only after all safety checks pass.
        if s < 0 or s >= self.ns:
            return 0
        ty: str = self.f.slot_ty[s]
        if is_heap(self.imports_ctx, ty) == 0 or ty == "unknown":
            return 0
        if s < len(self.f.ownership.dynamic) and self.f.ownership.dynamic[s] == 1:
            return 0
        if self.param_slot[s] == 1 or self.addr_taken[s] == 1:
            return 0
        root_idx: int = -2
        any_store: int = 0
        store_pos: list[int] = []
        local: list[int] = []
        bi: int = 0
        while bi < len(self.f.blocks):
            if self.reachable(bi) == 0:
                bi += 1
                continue
            ins: list[Rec] = self.f.blocks[bi].insts
            i: int = 0
            while i < len(ins):
                r: Rec = ins[i]
                if r.op != "store.slot" or rec_slot(r) != s:
                    i += 1
                    continue
                if self.is_exit_zero_store(bi, i, s) == 1:
                    i += 1
                    continue
                any_store = 1
                if i < 2 or i + 1 >= len(ins):
                    return 0
                v: int = rec_value(r)
                inc: Rec = ins[i - 2]
                ld: Rec = ins[i - 1]
                dc: Rec = ins[i + 1]
                if inc.op != "call.rt" or borrow_rt_name(inc) != "pa_rc_inc":
                    return 0
                ia: list[int] = borrow_operands(inc)
                if len(ia) != 1 or ia[0] != v:
                    return 0
                if ld.op != "load.slot" or rec_slot(ld) != s or ld.dst < 0:
                    return 0
                if self.nuses[ld.dst] != 1:
                    return 0
                if dc.op != "call.rt" or borrow_rt_name(dc) != "pa_rc_dec":
                    return 0
                da: list[int] = borrow_operands(dc)
                if len(da) != 1 or da[0] != ld.dst:
                    return 0
                tr: list[int] = self.trace(v)
                if tr[0] == 0:
                    return 0
                il: Rec = self.inst(tr[1], tr[2])
                if il.op != "index.get" and il.op != "index.get.unchecked":
                    return 0
                if is_heap(self.imports_ctx, il.typ) == 0 or il.typ == "unknown":
                    return 0
                base: int = rec_value(il)
                if base < 0:
                    return 0
                bt: list[int] = self.trace(base)
                if bt[0] == 0:
                    return 0
                csrc: Rec = self.inst(bt[1], bt[2])
                if csrc.op != "load.slot":
                    return 0
                p: int = rec_slot(csrc)
                if self.validate_param_root(p, s) == 0:
                    return 0
                if root_idx == -2:
                    root_idx = p
                elif root_idx != p:
                    return 0
                store_pos.append((bi << 32) | i)
                i += 1
            bi += 1
        if any_store == 0 or root_idx < 0:
            return 0
        # Reject parameter-rooted candidates when user calls or class values appear.
        if self.has_user_call == 1:
            return 0
        if self.class_values == 1:
            return 0
        # Classify loads: store old-value (exempt), exit release (delete pair), normal read.
        bi = 0
        while bi < len(self.f.blocks):
            if self.reachable(bi) == 0:
                bi += 1
                continue
            ins = self.f.blocks[bi].insts
            i = 0
            while i < len(ins):
                r = ins[i]
                if r.op != "load.slot" or rec_slot(r) != s or r.dst < 0:
                    i += 1
                    continue
                if self.pos_in(store_pos, (bi << 32) | (i + 1)) == 1:
                    i += 1
                    continue
                if self.is_exit_load(bi, i, s) == 1:
                    if self.nuses[r.dst] != 1:
                        return 0
                    local.append((bi << 32) | i)
                    local.append((bi << 32) | (i + 1))
                    i += 1
                    continue
                if self.walk_uses(r.dst, s) == 0:
                    return 0
                i += 1
            bi += 1
        q: int = 0
        while q < len(store_pos):
            pos: int = store_pos[q]
            b: int = pos >> 32
            i2: int = pos & 4294967295
            local.append((b << 32) | (i2 - 2))
            local.append((b << 32) | (i2 - 1))
            local.append((b << 32) | (i2 + 1))
            q += 1
        # Merge candidate deletions only after the candidate succeeds.
        q = 0
        while q < len(local):
            self.edits.append(local[q])
            q += 1
        return 1

    def sort_and_apply(self) -> None:
        # Delete in reverse block/instruction order to preserve earlier indices.
        i: int = 1
        while i < len(self.edits):
            key: int = self.edits[i]
            j: int = i - 1
            while j >= 0 and self.edits[j] < key:
                self.edits[j + 1] = self.edits[j]
                j -= 1
            self.edits[j + 1] = key
            i += 1
        i = 0
        while i < len(self.edits):
            pos: int = self.edits[i]
            b: int = pos >> 32
            p: int = pos & 4294967295
            ins: list[Rec] = self.f.blocks[b].insts
            if p >= 0 and p < len(ins):
                ins.pop(p)
            i += 1
        return

    def run(self) -> None:
        # Slot candidates only.
        borrowed: list[int] = []
        s: int = 0
        while s < self.ns:
            if self.analyze(s) == 1:
                borrowed.append(s)
            s += 1
        if len(borrowed) == 0:
            return
        # Borrowed slots are skipped during frame exit release.
        s = 0
        while s < len(borrowed):
            q: int = borrowed[s]
            self.f.ownership.refine(q)
            s += 1
        self.sort_and_apply()
        return


def borrow_readonly_slots_fn(imports_ctx: PyImportContext, f: IrFn) -> None:
    # Skip generators, empty blocks, and functions with handlers.
    if f.is_coro != 0:
        return
    if len(f.blocks) == 0:
        return
    if len(f.slot_ty) == 0:
        return
    if f.has_handlers != 0:
        return
    p: BorrowPass = BorrowPass(imports_ctx, f)
    p.build()
    if p.has_hard_bad == 1:
        return
    p.run()
    return

# Record early-return sites for later exit-release fixup; ctor wrappers defer
# their pending sites to the following function body.


def owned_snapshot(f: IrFn) -> str:
    snap: str = ""
    i: int = 0
    while i < len(f.ownership.acquired):
        if f.ownership.acquired[i] == 1:
            snap += "1"
        else:
            snap += "0"
        i += 1
    return snap


def record_early_site(m: IrMod, f: IrFn) -> None:
    if f.is_coro != 0:
        return
    m.releases.blocks.append(f.cur)
    m.releases.functions.append(f.idx)
    m.releases.owned.append(owned_snapshot(f))


def leak_early_site(m: IrMod, f: IrFn) -> None:
    # Defer synthetic ctor return sites to the next compiled function.
    if f.is_coro != 0:
        return
    m.releases.pending_blocks.append(f.cur)
    m.releases.pending_owned.append(owned_snapshot(f))


def consume_leaks(m: IrMod, f: IrFn) -> None:
    # Adopt pending ctor return sites at the start of the next function body.
    i: int = 0
    while i < len(m.releases.pending_blocks):
        m.releases.blocks.append(m.releases.pending_blocks[i])
        m.releases.functions.append(f.idx)
        m.releases.owned.append(m.releases.pending_owned[i])
        i += 1
    m.releases.pending_blocks.clear()
    m.releases.pending_owned.clear()


def fixup_early_releases(m: IrMod) -> None:
    fixup_early_range(m, 0)

def fixup_early_range(m: IrMod, start: int) -> None:
    i: int = start
    while i < len(m.releases.blocks):
        fi: int = m.releases.functions[i]
        b: int = m.releases.blocks[i]
        snap: str = m.releases.owned[i]
        i += 1
        if fi < 0 or fi >= len(m.funcs):
            continue
        f: IrFn = m.funcs[fi]
        if b < 0 or b >= len(f.blocks):
            continue
        insts: list[Rec] = f.blocks[b].insts
        if len(insts) == 0 or insts[len(insts) - 1].op != "return":
            continue
        line: int = insts[len(insts) - 1].line
        extra: list[Rec] = []
        s: int = 0
        while s < len(f.slot_ty):
            skip: bool = False
            if ty_union_domain(f.slot_ty[s]) == 0:
                skip = True
            if s >= len(f.ownership.acquired) or f.ownership.acquired[s] != 1:
                skip = True
            if s < len(snap) and snap[s] == "1":
                skip = True
            if s in f.ownership.borrowed:
                skip = True
            if not skip:
                v: int = fn_alloc(f)
                f.vtypes[v] = f.slot_ty[s]
                ld: Rec = rec_storage("load.slot", s, -1)
                ld.dst = v
                rec_seal(ld)
                ld.typ = f.slot_ty[s]
                ld.line = line
                extra.append(ld)
                dc: Rec = rec_call("call.rt", "pa_rc_dec_unknown", [v])
                dc.dash = 1
                rec_seal(dc)
                dc.line = line
                extra.append(dc)
            s += 1
        if extra:
            ret: Rec = insts.pop()
            j: int = 0
            while j < len(extra):
                insts.append(extra[j])
                j += 1
            insts.append(ret)
    while len(m.releases.blocks) > start:
        m.releases.blocks.pop()
    while len(m.releases.functions) > start:
        m.releases.functions.pop()
    while len(m.releases.owned) > start:
        m.releases.owned.pop()
