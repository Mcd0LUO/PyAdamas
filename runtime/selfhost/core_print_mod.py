# Self-hosted print value dispatch and print lock module (Phase 7 Wave 2).
#
# Replaces bootstrap/runtime_selfhost_core_print_finish.c.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _rd_f64(addr: int) -> float:
    p: ptr[float] = addr
    return p[0]


def _is_heap_val(v: int) -> int:
    if v >= 0 and v < 65536:
        return 0
    if rt.pa_nanbox_on != 0 and v < 0:
        tag = (v >> 48) & 0xFFFF
        if tag == 0xFFF8:
            return 1
        if rt.pa_nanbox_int_tag != 0 or tag == 0xFFF9 or tag == 0xFFFA:
            return 0
    if rt.rc_index_off == 0:
        r: int = rt.rc_index_has(v - 32)
        return 1 if r != 0 else 0
    r = rt.pa_unknown_is_heap_slow(v)
    return 1 if r != 0 else 0


def _ensure_lock() -> int:
    st: int = rt.pa_sh_print_lock_ptr
    if _rd64(st + 40) == 0:
        attr: int = rt.malloc(8)
        rt.pthread_mutexattr_init(attr)
        rt.pthread_mutexattr_settype(attr, 1)  # PTHREAD_MUTEX_RECURSIVE
        rt.pthread_mutex_init(st, attr)
        rt.pthread_mutexattr_destroy(attr)
        rt.free(attr)
        p: ptr[int] = st + 40
        p[0] = 1
    return st


def pa_print_cpy_value(v: int) -> None:
    k = _rd8(v - 32 + 24)
    if k == 8:  # PYADAMAS_RC_CPYFLOAT
        rt.pa_print_f64(_rd_f64(v))
        return
    s: int = rt.pa_repr_any(v)
    rt.pa_print_str(s)
    rt.pa_rc_dec(s)


def pa_print_lock() -> None:
    if rt.pa_mt_concurrent_mode() == 0:
        return
    rt.pthread_mutex_lock(_ensure_lock())


def pa_print_unlock() -> None:
    if rt.pa_mt_concurrent_mode() == 0:
        return
    rt.pthread_mutex_unlock(rt.pa_sh_print_lock_ptr)


def pa_print_any(v: int) -> None:
    if rt.pa_nanbox_on != 0:
        v = rt.pa_nanbox_print_prep(v)
        if v == 0:
            return
    if rt.pa_any_is_none(v) != 0:
        rt.fputs_cstr("None", rt.stdout)
        return
    if _is_heap_val(v) != 0:
        k = _rd8(v - 32 + 24)
        if k == 0:
            rt.pa_print_str(v)
            return
        if k == 16:
            ps: int = rt.pa_path_str(v)
            rt.pa_print_str(ps)
            rt.pa_rc_dec(ps)
            return
        if k == 9:
            s: int = rt.pa_big_str(v)
            rt.pa_print_str(s)
            rt.pa_rc_dec(s)
            return
        if k == 8 or k == 1 or k == 4:
            pa_print_cpy_value(v)
            return
        if k == 10:
            rt.fputs_cstr("None", rt.stdout)
            return
        if k == 11:
            rt.fputs_cstr("True" if _rd64(v) != 0 else "False", rt.stdout)
            return
        if k == 40:
            rt.pa_print_i64(_rd64(v))
            return
        if rt.pa_is_class_obj(v) != 0:
            cs: int = rt.pa_class_repr(v)
            rt.pa_print_str(cs)
            rt.pa_rc_dec(cs)
            return
        if rt.pa_lang_gaps_rt != 0 and k == 23 and _rd64(v) == 0x4558435600000001:
            es: int = rt.pa_exc_value_str(v)
            rt.pa_print_str(es)
            rt.pa_rc_dec(es)
            return
        if k == 5:
            is_s: int = rt.pa_instance_str(v, 0)
            if is_s == 0:
                is_s = rt.pa_instance_default_str(v)
            rt.pa_print_str(is_s)
            rt.pa_rc_dec(is_s)
            return
    rt.pa_print_i64(v)
