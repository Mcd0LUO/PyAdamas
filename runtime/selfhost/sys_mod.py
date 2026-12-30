# Self-hosted print, panic, and sys module (Phase 5 Wave 2).
#
# Replaces bootstrap/runtime_selfhost_sys_finish.c.
# .bss state:
#   sys_argv_list (8B, exported global, ptr alias pa_sh_sys_argv_list_ptr)
#   pa_sh_sys_state (40B, ptr alias pa_sh_sys_state_ptr):
#     +0: sys_argc (i64)
#     +8: sys_argv_raw (ptr)
#     +16: sys_argv_pending (i64)
#     +24: sys_argv_root_registered (i64)
#     +32: pa_recursion_limit (i64, initialized lazily to 1000 when 0)
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _wr8(addr: int, v: int) -> None:
    p: ptr[u8] = addr
    p[0] = v


def _argv_build() -> None:
    st: int = rt.pa_sh_sys_state_ptr
    slot: int = rt.pa_sh_sys_argv_list_ptr
    _wr64(st + 16, 0)
    if _rd64(slot) != 0:
        return
    if _rd64(st + 24) == 0:
        roots: int = rt.malloc(8)
        _wr64(roots, slot)
        rt.pa_gc_add_roots(roots, 1)
        rt.free(roots)
        _wr64(st + 24, 1)
    argc = _rd64(st + 0)
    argv = _rd64(st + 8)
    out: int = rt.pa_list_new(argc if argc > 0 else 0, 1)
    _wr64(slot, out)
    i = 0
    while i < argc:
        s = _rd64(argv + i * 8)
        if s != 0:
            sobj: int = rt.str_new_bytes(s, rt.strlen(s))
        else:
            sobj = rt.str_new_c("", 0)
        rt.pa_list_append(out, sobj, 2)
        i += 1


def pa_sys_argv_shutdown() -> None:
    st: int = rt.pa_sh_sys_state_ptr
    slot: int = rt.pa_sh_sys_argv_list_ptr
    _wr64(st + 16, 0)
    p = _rd64(slot)
    if p == 0:
        return
    _wr64(slot, 0)
    rc_p: ptr[i32] = p - 32 + 16
    rc_v: int = rc_p[0]
    if (rc_v & 0xFFFFFFFF) != 0x80000000:
        rt.pa_rc_dec(p)


def pa_sys_set_args(argc: int, argv: int) -> None:
    st: int = rt.pa_sh_sys_state_ptr
    _wr64(st + 0, argc)
    _wr64(st + 8, argv)
    _wr64(st + 16, 1)


def pa_sys_argv() -> int:
    st: int = rt.pa_sh_sys_state_ptr
    slot: int = rt.pa_sh_sys_argv_list_ptr
    if _rd64(st + 16) != 0:
        _argv_build()
    if _rd64(slot) == 0:
        l: int = rt.pa_list_new(0, 1)
        _wr64(slot, l)
    return _rd64(slot)


def pa_sys_executable() -> int:
    l = pa_sys_argv()
    if _rd64(l + 0) == 0:
        return rt.str_new_c("", 0)
    return _rd64(_rd64(l + 16))


def pa_sys_exit(code: int) -> None:
    rt.exit(code)


def pa_sys_exit_str(msg: int) -> None:
    se: int = rt.stderr
    if msg != 0 and _rd64(msg + 8) > 0:
        rt.fwrite(_rd64(msg + 24), 1, _rd64(msg + 8), se)
    rt.fputc(10, se)
    rt.fflush(se)
    rt.exit(1)


def pa_sys_float_info_f(which: int) -> float:
    if which == 0:
        return 2.220446049250313e-16  # DBL_EPSILON (0x1p-52)
    if which == 1:
        return 1.7976931348623157e+308  # DBL_MAX
    return 2.2250738585072014e-308  # DBL_MIN


def pa_sys_float_info_i(which: int) -> int:
    if which == 0:
        return 15     # DBL_DIG
    if which == 1:
        return 53     # DBL_MANT_DIG
    if which == 2:
        return 1024   # DBL_MAX_EXP
    if which == 3:
        return 308    # DBL_MAX_10_EXP
    if which == 4:
        return -1021  # DBL_MIN_EXP
    if which == 5:
        return -307   # DBL_MIN_10_EXP
    if which == 6:
        return 2      # FLT_RADIX
    return 1          # FLT_ROUNDS


def pa_sys_flag_field(which: int) -> int:
    return 0


def pa_sys_getrecursionlimit() -> int:
    st: int = rt.pa_sh_sys_state_ptr
    lim = _rd64(st + 32)
    if lim == 0:
        lim = 1000
        _wr64(st + 32, lim)
    return lim


def pa_sys_setrecursionlimit(n: int) -> int:
    if n < 1:
        rt.panic_c("recursion limit must be >= 1")
    st: int = rt.pa_sh_sys_state_ptr
    old = pa_sys_getrecursionlimit()
    _wr64(st + 32, n)
    return old


def pa_print_i64(v: int) -> None:
    if rt.pa_nanbox_int_tag != 0 and v < 0:
        tag = (v >> 48) & 0xFFFF
        if tag == 0xFFF9:
            v = (v << 16) >> 16
    buf: int = rt.malloc(24)
    n: int = rt.pa_i64_to_buf(buf, v)
    rt.fwrite(buf, 1, n, rt.stdout)
    rt.free(buf)


def pa_print_u64(v: int) -> None:
    buf: int = rt.malloc(24)
    n: int = rt.pa_u64_to_buf(buf, v)
    rt.fwrite(buf, 1, n, rt.stdout)
    rt.free(buf)


def pa_print_f64(v: float) -> None:
    buf: int = rt.malloc(64)
    rt.format_double(buf, 64, v)
    rt.fputs(buf, rt.stdout)
    rt.free(buf)


def pa_print_bool(v: int) -> None:
    if v != 0:
        rt.fputs_cstr("True", rt.stdout)
    else:
        rt.fputs_cstr("False", rt.stdout)


def pa_print_str(s: int) -> None:
    rt.fwrite(_rd64(s + 24), 1, _rd64(s + 8), rt.stdout)


def pa_print_bytes(s: int) -> None:
    so: int = rt.stdout
    d = _rd64(s + 24)
    n = _rd64(s + 8)
    has_s = 0
    has_d = 0
    i = 0
    while i < n:
        c = _rd8(d + i)
        if c == 39:
            has_s = 1
        elif c == 34:
            has_d = 1
        i += 1
    quote = 34 if (has_s != 0 and has_d == 0) else 39
    rt.fputc(98, so)
    rt.fputc(quote, so)
    hbuf: int = rt.malloc(8)
    i = 0
    while i < n:
        c = _rd8(d + i)
        if c == quote:
            rt.fputc(92, so)
            rt.fputc(quote, so)
        elif c == 92:
            rt.fputs_cstr("\\\\", so)
        elif c == 10:
            rt.fputs_cstr("\\n", so)
        elif c == 13:
            rt.fputs_cstr("\\r", so)
        elif c == 9:
            rt.fputs_cstr("\\t", so)
        elif c >= 32 and c < 127:
            rt.fputc(c, so)
        else:
            rt.snprintf_i64(hbuf, 8, "\\x%02x", c)
            rt.fwrite(hbuf, 1, 4, so)
        i += 1
    rt.free(hbuf)
    rt.fputc(quote, so)


def pa_print_none() -> None:
    rt.fputs_cstr("None", rt.stdout)


def pa_print_sep() -> None:
    rt.fputc(32, rt.stdout)


def pa_print_flush() -> None:
    rt.fflush(rt.stdout)


def pa_print_end() -> None:
    so: int = rt.stdout
    rt.fputc(10, so)
    if rt.pa_mt_concurrent_mode() != 0:
        rt.fflush(so)


def pa_panic(msg: int) -> None:
    rt.pa_raise_c_ptr("RuntimeError", _rd64(msg + 24))


def pa_panic_div0() -> None:
    rt.pa_raise_c("ZeroDivisionError", "integer division or modulo by zero")


def pa_panic_overflow() -> None:
    rt.pa_raise_c("OverflowError", "integer division result too large for int64")
