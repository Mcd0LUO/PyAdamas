# Self-hosted class metadata, super lookup, and inline cache module (Phase 7 Wave 2).
#
# Replaces bootstrap/runtime_selfhost_class_dyn.c (pure subset; slow-path
# original_pa_dyn_* fallbacks live in dyn_finish.c).
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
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


def _inst_vtable(obj: int) -> int:
    if obj == 0:
        return 0
    h = obj - 32
    if rt.rc_index_has(h) == 0:
        return 0
    if _rd8(h + 24) != 5:
        return 0
    return _rd64(obj)


def _as_class(p: int) -> int:
    if p == 0:
        return 0
    h = p - 32
    if rt.rc_index_has(h) == 0:
        return 0
    return p if _rd64(p + 0) == 0x434C415300000001 else 0


def _qualname_tail(s: int, n: int) -> int:
    i = n - 1
    while i >= 0:
        if _rd8(s + i) == 46:
            return i + 1
        i -= 1
    return 0


def pa_class_name(cls: int) -> int:
    c = _as_class(cls)
    if c == 0 or _rd64(c + 32) == 0:
        return rt.pa_str_none()
    nm = _rd64(c + 32)
    p = _rd64(nm + 24)
    n: int = rt.strlen(p)
    off = _qualname_tail(p, n)
    ln = _rd64(nm + 8) - off if off > 0 else _rd64(nm + 8)
    return rt.str_new(p + off, ln)


def pa_class_name_any(v: int) -> int:
    if v >= 65536 and _is_heap_val(v) != 0:
        return pa_class_name(v)
    return rt.pilot_class_name_by_cid(v)


def pa_class_repr(cls: int) -> int:
    c = _as_class(cls)
    if c != 0 and _rd64(c + 32) != 0:
        nm_obj = _rd64(c + 32)
        nm = _rd64(nm_obj + 24)
        n = _rd64(nm_obj + 8)
    else:
        nm = 0
        n = 1
    off = _qualname_tail(nm, n) if nm != 0 else 0
    start = nm + off if nm != 0 else 0
    if nm != 0 and off > 0:
        if rt.pa_exc_is_registered(nm) != 0 or rt.pa_exc_is_registered(start) != 0:
            start = nm
            off = 0
    n -= off
    s: int = rt.str_alloc_raw(8 + n + 2)
    d = _rd64(s + 24)
    rt.memcpy_cstr(d, "<class '", 8)
    if start != 0:
        rt.memcpy(d + 8, start, n)
    else:
        p: ptr[u8] = d + 8
        p[0] = 63
    rt.memcpy_cstr(d + 8 + n, "'>", 2)
    return rt.str_seal(s)


def pa_instance_type_name(v: int) -> int:
    if v == 0 or _is_heap_val(v) == 0:
        return 0
    vt = _inst_vtable(v)
    if vt == 0:
        return 0
    mro = _rd64(vt - 80 + 0)
    if mro == 0 or _rd64(mro + 0) < 1:
        return 0
    m = _rd64(mro + 8)
    if m == 0:
        return 0
    cn = _rd64(m + 32)
    if cn == 0:
        return 0
    n: int = rt.strlen(cn)
    off = _qualname_tail(cn, n)
    return rt.str_new(cn + off, n - off)


def pa_instance_default_str(obj: int) -> int:
    vt = _inst_vtable(obj)
    cn = _rd64(vt - 80 + 32) if vt != 0 else 0
    buf: int = rt.malloc(192)
    if cn != 0 and _rd8(cn) != 0:
        n: int = rt.strlen(cn)
        off = _qualname_tail(cn, n)
        nm = cn + off if (off > 0 and _rd8(cn + off) != 0) else cn
        wr: int = rt.snprintf_s(buf, 192, "<%s object>", nm)
    else:
        wr = rt.snprintf_cstr(buf, 192, "<%s object>", "object")
    if wr < 0:
        wr = 0
    if wr >= 192:
        wr = 191
    out: int = rt.str_new(buf, wr)
    rt.free(buf)
    return out


def pa_is_named_class(obj: int, qualname: int) -> int:
    if qualname == 0:
        return 0
    vt = _inst_vtable(obj)
    if vt == 0:
        return 0
    mro = _rd64(vt - 80 + 0)
    if mro == 0:
        return 0
    n = _rd64(mro + 0)
    qn = _rd64(qualname + 8)
    qd = _rd64(qualname + 24)
    i = 1
    while i <= n:
        m = _rd64(mro + i * 8)
        if m != 0:
            cn = _rd64(m + 32)
            if cn != 0 and rt.strlen(cn) == qn:
                if qn == 0 or rt.memcmp(cn, qd, qn) == 0:
                    return 1
        i += 1
    return 0


def pa_super_lookup(obj: int, after_qualname: int, slot: int, name: int) -> int:
    vt = _inst_vtable(obj)
    if vt == 0:
        rt.pa_raise_c("AttributeError", "'super' object has no attribute")
        return 0
    mro = _rd64(vt - 80 + 0)
    n = _rd64(mro + 0) if mro != 0 else 0
    found = 0
    i = 1
    while i <= n:
        m = _rd64(mro + i * 8)
        if m != 0:
            if found == 0:
                cn = _rd64(m + 32)
                if after_qualname != 0 and cn != 0:
                    an = _rd64(after_qualname + 8)
                    if rt.strlen(cn) == an and (an == 0 or rt.memcmp(cn, _rd64(after_qualname + 24), an) == 0):
                        found = 1
            else:
                own = _rd64(m + 24)
                if own != 0:
                    cnt = _rd64(own)
                    k = 0
                    hit = 0
                    while k < cnt:
                        if _rd64(own + 8 + k * 8) == slot:
                            hit = 1
                            break
                        k += 1
                    if hit != 0:
                        ovt = _rd64(m + 16)
                        if ovt != 0:
                            return _rd64(ovt + slot * 8)
        i += 1
    buf: int = rt.malloc(192)
    if name != 0 and _rd64(name + 8) >= 0 and _rd64(name + 8) < 150:
        rt.snprintf_s(buf, 192, "'super' object has no attribute '%s'", _rd64(name + 24))
        rt.pa_raise_c_ptr("AttributeError", buf)
    else:
        rt.pa_raise_c("AttributeError", "'super' object has no attribute")
    rt.free(buf)
    return 0
