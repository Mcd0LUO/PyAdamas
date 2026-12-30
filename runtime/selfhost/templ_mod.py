# Self-hosted PEP 750 Template/Interpolation module (Phase 7 Wave 1).
#
# Replaces bootstrap/runtime_selfhost_templ_core.c.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _own_ref(v: int) -> int:
    if v != 0:
        rt.pa_rc_inc(v)
    return v


def template_destroy(p: int) -> None:
    s = _rd64(p + 0)
    if s != 0:
        rt.pa_rc_dec(s)
    ip = _rd64(p + 8)
    if ip != 0:
        rt.pa_rc_dec(ip)
    _wr64(p + 0, 0)
    _wr64(p + 8, 0)


def interp_destroy(p: int) -> None:
    e = _rd64(p + 8)
    if e != 0:
        rt.pa_rc_dec(e)
    c = _rd64(p + 16)
    if c != 0:
        rt.pa_rc_dec(c)
    f = _rd64(p + 24)
    if f != 0:
        rt.pa_rc_dec(f)
    _wr64(p + 8, 0)
    _wr64(p + 16, 0)
    _wr64(p + 24, 0)


def pa_template_new(strings: int, interps: int) -> int:
    t: int = rt.rc_alloc(16, 0, 0, 34)
    _wr64(t + 0, strings)
    _wr64(t + 8, interps)
    rt.pa_rc_inc(strings)
    rt.pa_rc_inc(interps)
    return t


def pa_interp_new(value: int, expr: int, conv: int, fmt: int) -> int:
    ip: int = rt.rc_alloc(32, 0, 0, 35)
    _wr64(ip + 0, value)
    _wr64(ip + 8, expr)
    _wr64(ip + 16, conv)
    _wr64(ip + 24, fmt)
    rt.pa_rc_inc(expr)
    rt.pa_rc_inc(conv)
    rt.pa_rc_inc(fmt)
    return ip


def pa_template_strings(t: int) -> int:
    return _own_ref(_rd64(t + 0))


def pa_template_interps(t: int) -> int:
    return _own_ref(_rd64(t + 8))


def pa_template_values(t: int) -> int:
    src = _rd64(t + 8)
    n = _rd64(src + 0) if src != 0 else 0
    out: int = rt.pa_list_new(n, 2)
    if src != 0:
        sd = _rd64(src + 16)
        k = 0
        while k < n:
            ip = _rd64(sd + k * 8)
            rt.pa_list_append(out, _rd64(ip + 0), 2)
            k += 1
    return out


def pa_interp_value(i: int) -> int:
    return _rd64(i + 0)


def pa_interp_expr(i: int) -> int:
    return _own_ref(_rd64(i + 8))


def pa_interp_conv(i: int) -> int:
    return _own_ref(_rd64(i + 16))


def pa_interp_fmt(i: int) -> int:
    return _own_ref(_rd64(i + 24))


def pa_template_repr(t: int) -> int:
    ss = _rd64(t + 0)
    ins = _rd64(t + 8)
    sn = _rd64(ss + 0) if ss != 0 else 0
    inn = _rd64(ins + 0) if ins != 0 else 0
    buf: int = rt.malloc(96)
    n: int = rt.snprintf_ii(buf, 96, "Template(strings=%lld, interpolations=%lld)", sn, inn)
    out: int = rt.str_new(buf, n)
    rt.free(buf)
    return out
