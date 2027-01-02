# Self-hosted class/instance/attribute runtime module (Phase 7 Wave 2).
#
# Replaces bootstrap/runtime_selfhost_class_finish.c.
# PyAdamasClass (40B): magic@0 (0x434c415300000001), cid@8, ctor@16, vtable@24, name@32.
# .bss state pa_sh_cid_names (16B): ptr@0, cap@8.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _rd32u(addr: int) -> int:
    p: ptr[i32] = addr
    v: int = p[0]
    return v & 0xFFFFFFFF


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _wr8(addr: int, v: int) -> None:
    p: ptr[u8] = addr
    p[0] = v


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


def _last_dot_after(s: int) -> int:
    ln: int = rt.strlen(s)
    i = ln - 1
    while i >= 0:
        if _rd8(s + i) == 46:
            return s + i + 1
        i -= 1
    return s


def _tail_off(s: int, n: int) -> int:
    i = n - 1
    while i >= 0:
        if _rd8(s + i) == 46:
            return i + 1
        i -= 1
    return 0


def _attr_slot(obj: int) -> int:
    vt = _inst_vtable(obj)
    if vt == 0:
        return 0
    off = _rd64(vt - 40)
    if off < 8:
        return 0
    return obj + off


def _attr_dict(obj: int) -> int:
    s = _attr_slot(obj)
    return _rd64(s) if s != 0 else 0


# ── Public exports ───────────────────────────────────────────────────────────
def pa_obj_new(size: int, dtor: int, release: int) -> int:
    if size < 8:
        rt.panic_c("object size too small")
    return rt.rc_alloc(size, dtor, release, 5)


def pa_obj_new_leaf(size: int) -> int:
    if size < 8:
        rt.panic_c("object size too small")
    return rt.rc_alloc_leaf(size, 0, 0, 5)


def pa_struct_new(size: int) -> int:
    if size < 1:
        rt.panic_c("struct size must be positive")
    return rt.rc_alloc(size, 0, 0, 7)


def pa_struct_copy(src: int, size: int) -> int:
    dst = pa_struct_new(size)
    rt.memcpy(dst, src, size)
    return dst


def pa_isinstance(obj: int, class_id: int) -> int:
    vt = _inst_vtable(obj)
    if vt == 0:
        return 0
    meta = vt - 80
    mro = _rd64(meta + 0)
    if mro == 0:
        return 0
    n = _rd64(mro + 0)
    i = 1
    while i <= n:
        m = _rd64(mro + i * 8)
        if m != 0 and _rd64(m + 8) == class_id:
            return 1
        i += 1
    return 0


def pa_instance_dunder_fn(obj: int, which: int) -> int:
    vt = _inst_vtable(obj)
    if vt == 0 or which < 0 or which >= 8:
        return 0
    tab = _rd64(vt - 80 + 48)
    if tab == 0:
        return 0
    slot = _rd64(tab + which * 8)
    if slot < 0:
        return 0
    return _rd64(vt + slot * 8)


def pa_instance_str(obj: int, prefer_repr: int) -> int:
    fn = pa_instance_dunder_fn(obj, 5 if prefer_repr != 0 else 4)
    if fn != 0:
        return rt.pa_call_fn1(fn, obj)
    if prefer_repr == 0:
        fn = pa_instance_dunder_fn(obj, 5)
        if fn != 0:
            return rt.pa_call_fn1(fn, obj)
    return 0


def pa_instance_truth(obj: int) -> int:
    fn: int = rt.pa_dyn_lookup_cstr(obj, "__bool__")
    if fn != 0:
        return 1 if rt.pa_call_fn1(fn, obj) != 0 else 0
    fn = rt.pa_dyn_lookup_cstr(obj, "__len__")
    if fn != 0:
        return 1 if rt.pa_call_fn1(fn, obj) > 0 else 0
    return 1


def pa_obj_class_id(obj: int) -> int:
    vt = _inst_vtable(obj)
    if vt == 0:
        return -1
    return _rd64(vt - 80 + 8)


def pa_is_instance_of(obj: int, cid: int) -> int:
    if cid == 0:
        return 0
    vt = _inst_vtable(obj)
    if vt == 0:
        return 0
    mro = _rd64(vt - 80 + 0)
    if mro == 0:
        return 0
    n = _rd64(mro + 0)
    i = 1
    while i <= n:
        m = _rd64(mro + i * 8)
        if m != 0 and _rd64(m + 56) == cid:
            return 1
        i += 1
    return 0


def class_destroy(p: int) -> None:
    nm = _rd64(p + 32)
    if nm != 0:
        rt.pa_rc_dec(nm)


def class_gc_release(p: int) -> None:
    nm = _rd64(p + 32)
    if nm != 0:
        rt.pa_gc_unref_child(nm)


def pa_class_new(cid: int, ctor: int, vtable: int, name: int) -> int:
    c: int = rt.rc_alloc(40, 0, 0, 21)
    _wr64(c + 0, 0x434C415300000001)
    _wr64(c + 8, cid)
    _wr64(c + 16, ctor)
    _wr64(c + 24, vtable)
    _wr64(c + 32, name)
    return c


def pa_class_eq_any(a: int, b: int) -> int:
    # Class objects for the same class can be materialized by different modules
    # (defining module singleton vs imported-class wrapper); compare by qualname.
    if a == b:
        return 1
    if a == 0 or b == 0:
        return 0
    if _as_class(a) == 0 or _as_class(b) == 0:
        return 0
    na = _rd64(a + 32)
    nb = _rd64(b + 32)
    if na == 0 or nb == 0:
        return 0
    return rt.pa_str_eq(na, nb)


def pa_class_cid(cls: int) -> int:
    c = _as_class(cls)
    return _rd64(c + 8) if c != 0 else -1


def pa_class_ctor(cls: int) -> int:
    c = _as_class(cls)
    return _rd64(c + 16) if c != 0 else 0


def pa_class_method(cls: int, slot: int) -> int:
    c = _as_class(cls)
    if c == 0 or slot < 0:
        return 0
    vt = _rd64(c + 24)
    if vt == 0:
        return 0
    return _rd64(vt + slot * 8)


def pa_class_register_name(cid: int, name: int) -> None:
    if cid < 0 or name == 0:
        return
    st: int = rt.pa_sh_cid_names_ptr
    arr = _rd64(st + 0)
    cap = _rd64(st + 8)
    if cid >= cap:
        ncap = cap if cap > 0 else 16
        while ncap <= cid:
            ncap *= 2
        p: int = rt.realloc(arr, ncap * 8)
        if p == 0:
            return
        arr = p
        _wr64(st + 0, arr)
        i = cap
        while i < ncap:
            _wr64(arr + i * 8, 0)
            i += 1
        _wr64(st + 8, ncap)
    if _rd64(arr + cid * 8) == 0:
        rt.pa_rc_inc(name)
        _wr64(arr + cid * 8, name)


def pa_class_names_shutdown() -> None:
    st: int = rt.pa_sh_cid_names_ptr
    arr = _rd64(st + 0)
    cap = _rd64(st + 8)
    if arr == 0:
        return
    i = 0
    while i < cap:
        nm = _rd64(arr + i * 8)
        if nm != 0:
            rt.pa_rc_dec(nm)
        i += 1
    rt.free(arr)
    _wr64(st + 0, 0)
    _wr64(st + 8, 0)


def pilot_class_name_by_cid(v: int) -> int:
    st: int = rt.pa_sh_cid_names_ptr
    arr = _rd64(st + 0)
    cap = _rd64(st + 8)
    if v < 0 or v >= cap or arr == 0:
        return rt.pa_str_none()
    nm = _rd64(arr + v * 8)
    if nm == 0:
        return rt.pa_str_none()
    d = _rd64(nm + 24)
    ln = _rd64(nm + 8)
    off = _tail_off(d, ln)
    return rt.str_new(d + off, ln - off)


def pa_is_str(obj: int) -> int:
    if obj == 0:
        return 0
    h = obj - 32
    if rt.rc_index_has(h) == 0:
        return 0
    return 1 if _rd8(h + 24) == 0 else 0


def pa_isinstance_class(obj: int, cls: int) -> int:
    c = _as_class(cls)
    if c == 0:
        if pa_is_str(cls) != 0:
            return rt.pa_is_named_class(obj, cls)
        return 0
    nm = _rd64(c + 32)
    if nm != 0:
        return rt.pa_is_named_class(obj, nm)
    cid = _rd64(c + 8)
    if cid >= 0:
        return pa_isinstance(obj, cid)
    return 0


def pa_is_exc(obj: int, typ: int) -> int:
    if obj == 0 or typ == 0:
        return 0
    h = obj - 32
    if rt.rc_index_has(h) == 0:
        return 0
    kind = _rd8(h + 24)
    if kind == 5:
        vt = _rd64(obj)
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
        base = _last_dot_after(cn)
        n = _rd64(typ + 8)
        if n < 0 or n >= 128:
            return 0
        want: int = rt.malloc(128)
        rt.memcpy(want, _rd64(typ + 24), n)
        _wr8(want + n, 0)
        reg: int = rt.pa_exc_is_registered(cn)
        res: int = rt.exc_is_a(cn if reg != 0 else base, want)
        rt.free(want)
        return 1 if res != 0 else 0
    if kind != 23 or _rd32u(h + 20) < 72:
        return 0
    if _rd64(obj + 0) != 0x4558435600000001:
        return 0
    n = _rd64(typ + 8)
    if n < 0 or n >= 128:
        return 0
    want2: int = rt.malloc(128)
    rt.memcpy(want2, _rd64(typ + 24), n)
    _wr8(want2 + n, 0)
    res2: int = rt.exc_is_a(_rd64(obj + 8), want2)
    rt.free(want2)
    return 1 if res2 != 0 else 0


def pa_is_seq(obj: int) -> int:
    if obj == 0:
        return 0
    h = obj - 32
    if rt.rc_index_has(h) == 0:
        return 0
    return 1 if _rd8(h + 24) == 1 else 0


def pa_is_dict(obj: int) -> int:
    if obj == 0:
        return 0
    h = obj - 32
    if rt.rc_index_has(h) == 0:
        return 0
    return 1 if _rd8(h + 24) == 4 else 0


def pa_str_eq_unknown(obj: int, s: int) -> int:
    if obj == 0 or s == 0:
        return 0
    h = obj - 32
    if rt.rc_index_has(h) == 0 or _rd8(h + 24) != 0:
        return 0
    return rt.pa_str_eq(obj, s)


def pa_complex_eq_unknown(obj: int, c: int) -> int:
    if obj == 0 or c == 0:
        return 0
    h = obj - 32
    if rt.rc_index_has(h) == 0 or _rd8(h + 24) != 22 or _rd32u(h + 20) < 24:
        return 0
    if _rd64(obj + 0) != 0x434F4D5000000001:
        return 0
    return rt.pa_complex_eq(obj, c)


def pa_attr_has(obj: int, name: int) -> int:
    d = _attr_dict(obj)
    if d == 0 or name == 0:
        return 0
    return rt.pa_dict_contains(d, name)


def pa_attr_get(obj: int, name: int, dflt: int) -> int:
    d = _attr_dict(obj)
    if d == 0 or name == 0:
        return dflt
    return rt.pa_dict_get_or(d, name, dflt)


def pa_attr_dict_view(obj: int) -> int:
    return _attr_dict(obj)


def pa_attr_set(obj: int, name: int, value: int) -> None:
    s = _attr_slot(obj)
    if name == 0 or s == 0:
        rt.pa_raise_c("AttributeError", "attribute assignment is not enabled for this class")
        return
    d = _rd64(s)
    if d == 0:
        rt.pa_rc_track(obj)
        d = rt.pa_dict_new(1, 1, 2, -1, -1)
        _wr64(s, d)
    rt.pa_rc_inc(name)
    rt.pa_rc_inc_unknown(value)
    rt.pa_dict_set(d, name, value)


def pa_is_complex(obj: int) -> int:
    if obj == 0:
        return 0
    h = obj - 32
    if rt.rc_index_has(h) == 0 or _rd8(h + 24) != 22 or _rd32u(h + 20) < 24:
        return 0
    return 1 if _rd64(obj + 0) == 0x434F4D5000000001 else 0
