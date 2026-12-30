# Non-leaf self-hosted repr/str_any module replacing:
#   bootstrap/runtime_selfhost_str_repr_finish.c
cimport rt_abi as rt


def _nanbox_is_ptr(v: int) -> int:
    if rt.pa_nanbox_on == 0 and rt.pa_nanbox_int_tag == 0:
        return 0
    vu: u64 = v
    return 1 if ((vu >> 48) & 65535) == 65528 else 0


def _nanbox_untag_int(v: int) -> int:
    vu: u64 = v
    u: u64 = vu & 281474976710655
    if (u & 140737488355328) != 0:
        u = u | 0xffff000000000000
    return u


def _unknown_is_heap(v: int) -> int:
    if rt.pa_any_stats_on != 0:
        rt.pa_stat_unknown_is_heap = rt.pa_stat_unknown_is_heap + 1
    if _nanbox_is_ptr(v) != 0:
        return 1
    if rt.pa_nanbox_int_tag != 0 and v < 0:
        return 0
    vu: u64 = v
    if v == 0 or vu < 65536:
        return 0
    if rt.rc_index_off == 0:
        return rt.rc_index_has(v - 32)
    return rt.pa_unknown_is_heap_slow(v)


def _i64_bits_to_f64(b: int) -> float:
    p: ptr[int] = rt.malloc(8)
    p[0] = b
    fp: ptr[float] = p
    v: float = fp[0]
    rt.free(p)
    return v


# Growable C byte buffer header (24 bytes): {ptr p; int n; int cap}.
def _buf_new() -> ptr[int]:
    b: ptr[int] = rt.calloc(3, 8)
    if b == 0:
        rt.panic_c("out of memory")
    return b


def _buf_put(b: ptr[int], src: ptr, n: int) -> None:
    cur_n = b[1]
    cap = b[2]
    p: ptr[u8] = b[0]
    if cur_n + n + 1 > cap:
        ncap = cap if cap > 0 else 64
        while cur_n + n + 1 > ncap:
            ncap *= 2
        q: ptr[u8] = rt.realloc(p, ncap)
        if q == 0:
            rt.panic_c("out of memory")
        p = q
        b[0] = q
        b[2] = ncap
    if n > 0:
        paddr: int = p
        rt.memcpy(paddr + cur_n, src, n)
    cur_n += n
    p[cur_n] = 0
    b[1] = cur_n


def _buf_put_cstr(b: ptr[int], s: str) -> None:
    # Copy NUL-terminated string literal via str_new_c-free helper? Pass via rt.strlen_c?
    # Use a tiny direct byte helper by passing via rt.snprintf.
    tmp: ptr[u8] = rt.malloc(64)
    rt.snprintf_cstr(tmp, 64, "%s", s)
    n = rt.strlen(tmp)
    _buf_put(b, tmp, n)
    rt.free(tmp)


def _buf_finish(b: ptr[int]) -> ptr[PaStr]:
    p: ptr[u8] = b[0]
    n = b[1]
    s: ptr[PaStr] = 0
    if p != 0:
        s = rt.str_new(p, n)
    else:
        s = rt.str_new_c("", 0)
    if p != 0:
        rt.free(p)
    rt.free(b)
    return s


def _buf_put_str_dec(b: ptr[int], s: ptr[PaStr]) -> None:
    _buf_put(b, s.data, s.len)
    rt.pa_rc_dec(s)


def _buf_put_f64(b: ptr[int], d: float) -> None:
    tmp: ptr[u8] = rt.malloc(64)
    rt.format_double(tmp, 64, d)
    _buf_put(b, tmp, rt.strlen(tmp))
    rt.free(tmp)


def _dict_into(b: ptr[int], d: ptr[PaDict]) -> None:
    _buf_put_cstr(b, "{")
    i = 0
    while i < d.len:
        if i != 0:
            _buf_put_cstr(b, ", ")
        _any_into(b, rt.pa_dict_key_at(d, i))
        _buf_put_cstr(b, ": ")
        _any_into(b, rt.pa_dict_val_at(d, i))
        i += 1
    _buf_put_cstr(b, "}")


def _any_into(b: ptr[int], v: int) -> None:
    if rt.pa_nanbox_on != 0:
        vu: u64 = v
        t = (vu >> 48) & 65535
        if t == 65529:
            _buf_put_str_dec(b, rt.pa_str_from_i64(_nanbox_untag_int(v)))
            return
        if t == 65528:
            v = vu & 281474976710655
        elif t == 65530:
            pl = vu & 281474976710655
            s: ptr[PaStr] = 0
            if pl == 0:
                s = rt.pa_str_from_none()
            else:
                s = rt.pa_str_from_bool(1 if pl == 2 else 0)
            _buf_put_str_dec(b, s)
            return
    if _unknown_is_heap(v) == 0:
        _buf_put_str_dec(b, rt.pa_str_from_i64(v))
        return
    hdr: ptr[PaRcHeader] = v - 32
    kind: int = hdr.kind
    if kind == 0:
        _buf_put_str_dec(b, rt.pa_repr_str(v))
        return
    if kind == 9:
        _buf_put_str_dec(b, rt.pa_big_str(v))
        return
    if kind == 1:
        l: ptr[PaList] = v
        _buf_put_cstr(b, "[")
        if l.elem_kind == 4:
            df: ptr[float] = l.data
            i = 0
            while i < l.len:
                if i != 0:
                    _buf_put_cstr(b, ", ")
                _buf_put_f64(b, df[i])
                i += 1
        else:
            di: ptr[int] = l.data
            i = 0
            while i < l.len:
                if i != 0:
                    _buf_put_cstr(b, ", ")
                _any_into(b, di[i])
                i += 1
        _buf_put_cstr(b, "]")
        return
    if kind == 4:
        _dict_into(b, v)
        return
    if kind == 8:
        fp: ptr[float] = v
        _buf_put_f64(b, fp[0])
        return
    if kind == 10:
        _buf_put_cstr(b, "None")
        return
    if kind == 11:
        bp: ptr[int] = v
        _buf_put_cstr(b, "True" if bp[0] != 0 else "False")
        return
    if kind == 40:
        ip: ptr[int] = v
        _buf_put_str_dec(b, rt.pa_str_from_i64(ip[0]))
        return
    if kind == 5:
        s2 = rt.pa_instance_str(v, 1)
        if s2 == 0:
            s2 = rt.pa_instance_default_str(v)
        _buf_put_str_dec(b, s2)
        return
    if rt.pa_is_class_obj(v) != 0:
        _buf_put_str_dec(b, rt.pa_class_repr(v))
        return
    if rt.pa_lang_gaps_rt != 0 and kind == 23:
        # PyAdamasExcValue: {magic@0, type@8, message@16, args@24}
        ev: ptr[int] = v
        if ev[0] == 0x4558435600000001:
            tp: ptr[u8] = ev[1]
            _buf_put(b, tp, rt.strlen(tp))
            _buf_put_cstr(b, "(")
            args: ptr[PaList] = ev[3]
            n = 0
            ad2: ptr[int] = 0
            if args != 0:
                n = args.len
                ad2 = args.data
            if n == 1:
                a0: ptr[PaStr] = ad2[0]
                if a0 != 0 and a0.len == 0:
                    n = 0
            i = 0
            while i < n:
                if i != 0:
                    _buf_put_cstr(b, ", ")
                _buf_put_str_dec(b, rt.pa_repr_str(ad2[i]))
                i += 1
            _buf_put_cstr(b, ")")
            return
    _buf_put_str_dec(b, rt.pa_str_from_i64(v))


def pa_repr_any(v: int) -> ptr[PaStr]:
    b = _buf_new()
    _buf_put_cstr(b, "")
    _any_into(b, v)
    return _buf_finish(b)


def pa_repr_set(s: ptr) -> ptr[PaStr]:
    b = _buf_new()
    d: ptr[PaDict] = s
    if d == 0 or d.len == 0:
        _buf_put_cstr(b, "set()")
    else:
        _buf_put_cstr(b, "{")
        i = 0
        while i < d.len:
            if i != 0:
                _buf_put_cstr(b, ", ")
            _any_into(b, rt.pa_dict_key_at(d, i))
            i += 1
        _buf_put_cstr(b, "}")
    return _buf_finish(b)


def _tuple_into(b: ptr[int], t: ptr[PaList]) -> None:
    _buf_put_cstr(b, "(")
    td: ptr[int] = t.data
    i = 0
    while i < t.len:
        if i != 0:
            _buf_put_cstr(b, ", ")
        _any_into(b, td[i])
        i += 1
    if t.len == 1:
        _buf_put_cstr(b, ",")
    _buf_put_cstr(b, ")")


def pa_repr_any_t(v: int, tag: int) -> ptr[PaStr]:
    if rt.pa_nanbox_int_tag != 0:
        vu: u64 = v
        if ((vu >> 48) & 65535) == 65529:
            v = _nanbox_untag_int(v)
    b = _buf_new()
    _buf_put_cstr(b, "")
    if tag == 6:
        _buf_put_cstr(b, "None")
    elif tag == 7:
        _buf_put_cstr(b, "True" if v != 0 else "False")
    elif tag == 1:
        _buf_put_str_dec(b, rt.pa_str_from_i64(v))
    elif tag == 2:
        _buf_put_f64(b, _i64_bits_to_f64(v))
    elif tag == 3:
        fp: ptr[float] = v
        _buf_put_f64(b, fp[0])
    elif tag == 4:
        _buf_put_str_dec(b, rt.pa_repr_str(v))
    elif tag == 10:
        _buf_put_str_dec(b, rt.pa_repr_bytes(v))
    elif tag == 8:
        _tuple_into(b, v)
    elif tag == 9:
        _buf_put_str_dec(b, pa_repr_set(v))
    elif tag == 11:
        _buf_put_str_dec(b, rt.pa_class_repr(v))
    else:
        _any_into(b, v)
    return _buf_finish(b)


def pa_print_any_repr_t(v: int, tag: int) -> None:
    s = pa_repr_any_t(v, tag)
    rt.pa_print_str(s)
    rt.pa_rc_dec(s)


def pa_repr_dict_any(d: ptr[PaDict]) -> ptr[PaStr]:
    b = _buf_new()
    _buf_put_cstr(b, "")
    _dict_into(b, d)
    return _buf_finish(b)


def pa_repr_tuple(t: ptr[PaList], kind: int) -> ptr[PaStr]:
    b = _buf_new()
    _buf_put_cstr(b, "(")
    td: ptr[int] = t.data
    i = 0
    while i < t.len:
        if i != 0:
            _buf_put_cstr(b, ", ")
        v = td[i]
        s: ptr[PaStr] = 0
        if kind == 1:
            s = rt.pa_str_from_f64(_i64_bits_to_f64(v))
        elif kind == 2:
            s = rt.pa_repr_str(v)
        elif kind == 3:
            s = rt.pa_str_from_bool(v)
        elif kind == 4:
            s = rt.pa_str_from_none()
        else:
            s = rt.pa_str_from_i64(v)
        _buf_put_str_dec(b, s)
        i += 1
    if t.len == 1:
        _buf_put_cstr(b, ",")
    _buf_put_cstr(b, ")")
    return _buf_finish(b)


def pa_str_any(v: int) -> ptr[PaStr]:
    if rt.pa_nanbox_on != 0:
        vu: u64 = v
        t = (vu >> 48) & 65535
        if t == 65529:
            return rt.pa_str_from_i64(_nanbox_untag_int(v))
        if t == 65528:
            v = vu & 281474976710655
        elif t == 65530:
            pl = vu & 281474976710655
            if pl == 0:
                return rt.pa_str_from_none()
            return rt.pa_str_from_bool(1 if pl == 2 else 0)
    if rt.pa_any_is_none(v) != 0:
        return rt.pa_str_from_none()
    if v > 4096:
        h: ptr[PaRcHeader] = v - 32
        if _unknown_is_heap(v) != 0 and h.kind == 9:
            return rt.pa_big_str(v)
        if rt.rc_index_has(h) != 0:
            k: int = h.kind
            if k == 0:
                rt.pa_rc_inc(v)
                sp: ptr[PaStr] = v
                return sp
            if k == 10:
                return rt.pa_str_from_none()
            if k == 11:
                bp: ptr[int] = v
                return rt.pa_str_from_bool(1 if bp[0] != 0 else 0)
            if k == 16:
                return rt.pa_path_str(v)
            if k == 8:
                fp: ptr[float] = v
                return rt.pa_str_from_f64(fp[0])
            if k == 40:
                ip: ptr[int] = v
                return rt.pa_str_from_i64(ip[0])
            if k == 1 or k == 4:
                return pa_repr_any(v)
            if rt.pa_is_class_obj(v) != 0:
                return rt.pa_class_repr(v)
        if rt.pa_lang_gaps_rt != 0 and _unknown_is_heap(v) != 0:
            h2: ptr[PaRcHeader] = v - 32
            if h2.kind == 23:
                ev: ptr[int] = v
                if ev[0] == 0x4558435600000001:
                    return rt.pa_exc_value_str(v)
    return rt.pa_str_from_i64(v)
