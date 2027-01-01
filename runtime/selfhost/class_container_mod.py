# Self-hosted dynamic container dispatch module (Phase 7 Wave 2).
#
# Replaces bootstrap/runtime_selfhost_class_container_finish.c.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _bits_from_f64(v: float) -> int:
    p: ptr[float] = rt.malloc(8)
    p[0] = v
    b = _rd64(p)
    rt.free(p)
    return b


def _f64_from_bits(b: int) -> float:
    p: ptr[int] = rt.malloc(8)
    p[0] = b
    fp: ptr[float] = p
    v: float = fp[0]
    rt.free(p)
    return v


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


def _heap_kind(v: int) -> int:
    return _rd8(v - 32 + 24)


def _is_imm(v: int) -> int:
    if v == 0:
        return 1
    if rt.pa_nanbox_on != 0 and v < 0:
        tag = (v >> 48) & 0xFFFF
        if tag == 0xFFFA:
            return 1
    return 0


def _is_none_val(v: int) -> int:
    if v == 0:
        return 1
    if rt.pa_nanbox_on != 0 and v < 0:
        vu: u64 = v
        if ((vu >> 48) & 0xFFFF) == 0xFFFA and (vu & 0xFFFFFFFFFFFF) == 0:
            return 1
    return 0


def _is_bool_val(v: int) -> int:
    if rt.pa_nanbox_on != 0 and v < 0:
        vu: u64 = v
        if ((vu >> 48) & 0xFFFF) == 0xFFFA:
            low = vu & 0xFFFFFFFFFFFF
            return 1 if (low == 1 or low == 2) else 0
    return 0


def _is_itup(v: int) -> int:
    return 1 if (_rd8(v - 32 + 25) & 64) != 0 else 0


def pa_any_iter_list(v: int) -> int:
    if _is_none_val(v) != 0:
        rt.pa_raise_c("TypeError", "'NoneType' object is not iterable")
        return 0
    if _is_bool_val(v) != 0:
        rt.pa_raise_c("TypeError", "'bool' object is not iterable")
        return 0
    if _is_heap_val(v) == 0:
        rt.pa_raise_c("TypeError", "'int' object is not iterable")
        return 0
    k = _heap_kind(v)
    if k == 1:
        rt.pa_rc_inc(v)
        return v
    if k == 0:
        return rt.pa_str_to_list(v)
    if k == 4:
        return rt.pa_dict_keys(v)
    if k == 10:
        rt.pa_raise_c("TypeError", "'NoneType' object is not iterable")
        return 0
    if k == 11:
        rt.pa_raise_c("TypeError", "'bool' object is not iterable")
        return 0
    if k == 6 or k == 13 or k == 17:
        return rt.pa_builtin_iter_list(v)
    rt.pa_raise_c("TypeError", "object is not iterable")
    return 0


def pa_any_index(v: int, i: int) -> int:
    if _is_none_val(v) != 0:
        rt.pa_raise_c("TypeError", "'NoneType' object is not subscriptable")
        return 0
    if _is_bool_val(v) != 0:
        rt.pa_raise_c("TypeError", "'bool' object is not subscriptable")
        return 0
    if _is_heap_val(v) == 0:
        rt.pa_raise_c("TypeError", "'int' object is not subscriptable")
        return 0
    k = _heap_kind(v)
    if k == 1:
        e: int = rt.pa_list_get(v, i)
        if _rd64(v + 24) == 4:
            return rt.pa_any_from_f64(_f64_from_bits(e))
        rt.pa_rc_inc_unknown(e)
        return e
    if k == 4:
        e = rt.pa_dict_get_numeric(v, i)
        rt.pa_rc_inc_unknown(e)
        return e
    if k == 0:
        return rt.pa_str_char_at(v, i)
    if k == 5:
        out_buf: ptr[int] = rt.malloc(8)
        out_buf[0] = 0
        ok: int = rt.pa_dyn_call_getitem(v, i, out_buf)
        res = out_buf[0]
        rt.free(out_buf)
        if ok != 0:
            return res
    rt.pa_raise_c("TypeError", "object is not subscriptable")
    return 0


def pa_any_len(v: int) -> int:
    if _is_none_val(v) != 0:
        rt.pa_raise_c("TypeError", "object of type 'NoneType' has no len()")
        return 0
    if _is_bool_val(v) != 0:
        rt.pa_raise_c("TypeError", "object of type 'bool' has no len()")
        return 0
    if _is_heap_val(v) == 0:
        rt.pa_raise_c("TypeError", "object of type 'int' has no len()")
        return 0
    k = _heap_kind(v)
    if k == 1 or k == 4:
        return _rd64(v + 0)
    if k == 0:
        return _rd64(v + 0)
    if k == 6:
        return rt.pa_range_len(v)
    rt.pa_raise_c("TypeError", "object has no len()")
    return 0


def pa_any_contains(hay: int, needle: int) -> int:
    if _is_none_val(hay) != 0:
        rt.pa_raise_c("TypeError", "argument of type 'NoneType' is not iterable")
        return 0
    if _is_bool_val(hay) != 0:
        rt.pa_raise_c("TypeError", "argument of type 'bool' is not iterable")
        return 0
    if _is_heap_val(hay) == 0:
        rt.pa_raise_c("TypeError", "argument of type 'int' is not iterable")
        return 0
    k = _heap_kind(hay)
    if k == 1:
        return rt.pa_list_contains(hay, needle, 3)
    if k == 4:
        kk_p: ptr[i32] = hay + 64
        if kk_p[0] == 1:
            if _is_heap_val(needle) != 0 and _heap_kind(needle) == 0:
                return rt.pa_dict_contains_str(hay, needle)
            return 0
        return rt.pa_dict_contains_numeric(hay, needle)
    if k == 0:
        if _is_heap_val(needle) == 0 or _heap_kind(needle) != 0:
            rt.pa_raise_c("TypeError", "'in <str>' requires a string as left operand")
            return 0
        return rt.pa_str_contains(hay, needle)
    if k == 6:
        if _is_heap_val(needle) != 0:
            rt.pa_raise_c("TypeError", "'in <range>' requires an integer as left operand")
            return 0
        return rt.pa_range_contains(hay, needle)
    rt.pa_raise_c("TypeError", "argument is not a container")
    return 0


def pa_any_setindex(v: int, k: int, val: int) -> int:
    if _is_none_val(v) != 0:
        rt.pa_raise_c("TypeError", "'NoneType' object does not support item assignment")
        return 0
    if _is_bool_val(v) != 0:
        rt.pa_raise_c("TypeError", "'bool' object does not support item assignment")
        return 0
    if _is_heap_val(v) == 0:
        rt.pa_raise_c("TypeError", "'int' object does not support item assignment")
        return 0
    kind = _heap_kind(v)
    if kind == 1:
        if _is_itup(v) != 0:
            rt.pa_raise_c("TypeError", "'tuple' object does not support item assignment")
            return 0
        ln = _rd64(v + 0)
        i = k + ln if k < 0 else k
        if i < 0 or i >= ln:
            rt.pa_raise_c("IndexError", "list assignment index out of range")
            return 0
        if _rd64(v + 24) == 4:
            d: float = rt.pa_any_to_f64(val)
            rt.pa_list_set(v, i, _bits_from_f64(d), 4)
            return 0
        rt.pa_list_set(v, i, val, _is_heap_val(val))
        return 0
    if kind == 4:
        kh = _is_heap_val(k)
        kk_p: ptr[i32] = v + 64
        kk: int = kk_p[0]
        if kh != 0 and kk == 0:
            out_b: int = rt.malloc(8)
            r: int = rt.pa_any_int_box_value(k, out_b)
            rt.free(out_b)
            if r != 0:
                kh = 0
        if kk == 1:
            if kh == 0 or _heap_kind(k) != 0:
                rt.pa_raise_c("TypeError", "dict keys must be str")
                return 0
        elif kk == 0 or kk == 2:
            if kh != 0:
                rt.pa_raise_c("TypeError", "dict keys have the wrong type")
                return 0
        vo_p: ptr[i32] = v + 72
        vo: int = vo_p[0]
        if vo == 0 and _is_heap_val(val) != 0:
            rt.pa_raise_c("TypeError", "dict values have the wrong type")
            return 0
        rt.pa_dict_set(v, k, val)
        return 0
    if kind == 0:
        rt.pa_raise_c("TypeError", "'str' object does not support item assignment")
        return 0
    rt.pa_raise_c("TypeError", "object does not support item assignment")
    return 0


def pa_any_delindex(v: int, k: int) -> int:
    if _is_none_val(v) != 0:
        rt.pa_raise_c("TypeError", "'NoneType' object doesn't support item deletion")
        return 0
    if _is_bool_val(v) != 0:
        rt.pa_raise_c("TypeError", "'bool' object doesn't support item deletion")
        return 0
    if _is_heap_val(v) == 0:
        rt.pa_raise_c("TypeError", "'int' object doesn't support item deletion")
        return 0
    kind = _heap_kind(v)
    if kind == 1:
        if _is_itup(v) != 0:
            rt.pa_raise_c("TypeError", "'tuple' object doesn't support item deletion")
            return 0
        ln = _rd64(v + 0)
        i = k + ln if k < 0 else k
        if i < 0 or i >= ln:
            rt.pa_raise_c("IndexError", "list assignment index out of range")
            return 0
        rt.pa_list_del_index(v, i)
        return 0
    if kind == 4:
        if rt.pa_dict_contains(v, k) == 0:
            rs: int = rt.pa_repr_any(k)
            if rs != 0:
                rt.pa_raise_c_ptr("KeyError", _rd64(rs + 24))
            else:
                rt.pa_raise_c("KeyError", "key not found")
            return 0
        rt.pa_dict_remove(v, k, 0)
        return 0
    if kind == 0:
        rt.pa_raise_c("TypeError", "'str' object doesn't support item deletion")
        return 0
    rt.pa_raise_c("TypeError", "object doesn't support item deletion")
    return 0


def pa_any_iter_list_t(v: int, tag: int) -> int:
    # Exact PA_TAG_*: UNK=0, INT=1, FRAW=2, FBOX=3, STR=4, HEAP=5, NONE=6, BOOL=7, LIST=8, DICT=9, STR2=10.
    if tag == 8:
        rt.pa_rc_inc(v)
        return v
    if tag == 9:
        return rt.pa_dict_keys(v)
    if tag == 4 or tag == 10:
        return rt.pa_str_to_list(v)
    if tag == 6:
        rt.pa_raise_c("TypeError", "'NoneType' object is not iterable")
        return 0
    if tag == 7:
        rt.pa_raise_c("TypeError", "'bool' object is not iterable")
        return 0
    if tag == 1:
        rt.pa_raise_c("TypeError", "'int' object is not iterable")
        return 0
    if tag == 2 or tag == 3:
        rt.pa_raise_c("TypeError", "'float' object is not iterable")
        return 0
    if tag == 5:
        k = _heap_kind(v)
        if k == 1:
            rt.pa_rc_inc(v)
            return v
        if k == 4:
            return rt.pa_dict_keys(v)
        if k == 0:
            return rt.pa_str_to_list(v)
        if k == 10:
            rt.pa_raise_c("TypeError", "'NoneType' object is not iterable")
            return 0
        if k == 11:
            rt.pa_raise_c("TypeError", "'bool' object is not iterable")
            return 0
        if k == 40:
            rt.pa_raise_c("TypeError", "'int' object is not iterable")
            return 0
        rt.pa_raise_c("TypeError", "object is not iterable")
        return 0
    return pa_any_iter_list(v)


def pa_any_dict_items(v: int, tag: int) -> int:
    is_h = _is_heap_val(v)
    if (tag == 5 or tag == 0) and is_h != 0 and _heap_kind(v) == 4:
        return rt.pa_dict_items(v)
    rt.pa_raise_c("TypeError", "object is not a dict")
    return 0
