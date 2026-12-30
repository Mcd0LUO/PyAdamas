# Non-leaf self-hosted complex module replacing:
#   bootstrap/runtime_selfhost_complex_finish.c
#   complex half of bootstrap/runtime_selfhost_buffer_complex.c
cimport rt_abi as rt

# PYADAMAS_COMPLEX_MAGIC = 0x434f4d5000000001
# PYADAMAS_RC_OBJ_COMPLEX = 22


def _isnan(x: float) -> int:
    return 1 if x != x else 0


def _signbit(x: float) -> int:
    if x < 0.0:
        return 1
    if x == 0.0:
        return 1 if (1.0 / x) < 0.0 else 0
    return 0


def pa_complex_new(re: float, im: float) -> ptr[PaComplex]:
    c: ptr[PaComplex] = rt.rc_alloc(24, 0, 0, 22)
    c.magic = 0x434f4d5000000001
    c.re = re
    c.im = im
    return c


def pa_complex_real(a: ptr[PaComplex]) -> float:
    return a.re if a != 0 else 0.0


def pa_complex_imag(a: ptr[PaComplex]) -> float:
    return a.im if a != 0 else 0.0


def pa_complex_abs(a: ptr[PaComplex]) -> float:
    return rt.hypot(a.re, a.im)


def _cf_part(buf: ptr[u8], n: int, v: float) -> None:
    if v == 0.0 and _signbit(v) != 0:
        rt.snprintf(buf, n, "-0")
        return
    iv = int(v)
    if v == float(iv) and v > -1e15 and v < 1e15:
        rt.snprintf_i64(buf, n, "%lld", iv)
    else:
        rt.format_double(buf, n, v)


def pa_complex_str(a: ptr[PaComplex]) -> ptr[PaStr]:
    re: ptr[u8] = rt.malloc(64)
    im: ptr[u8] = rt.malloc(64)
    buf: ptr[u8] = rt.malloc(160)
    _cf_part(re, 64, a.re)
    _cf_part(im, 64, a.im)
    re_zp = 1 if (a.re == 0.0 and _signbit(a.re) == 0) else 0
    im_neg = 1 if (_signbit(a.im) != 0 and _isnan(a.im) == 0) else 0
    if re_zp != 0:
        rt.snprintf_s(buf, 160, "%sj", im)
    elif im_neg != 0:
        rt.snprintf_ss(buf, 160, "(%s%sj)", re, im)
    else:
        rt.snprintf_ss(buf, 160, "(%s+%sj)", re, im)
    s = rt.str_new(buf, rt.strlen(buf))
    rt.free(re)
    rt.free(im)
    rt.free(buf)
    return s


def pa_complex_add(a: ptr[PaComplex], b: ptr[PaComplex]) -> ptr[PaComplex]:
    return pa_complex_new(a.re + b.re, a.im + b.im)


def pa_complex_sub(a: ptr[PaComplex], b: ptr[PaComplex]) -> ptr[PaComplex]:
    return pa_complex_new(a.re - b.re, a.im - b.im)


def pa_complex_mul(a: ptr[PaComplex], b: ptr[PaComplex]) -> ptr[PaComplex]:
    ar = a.re
    ai = a.im
    br = b.re
    bi = b.im
    return pa_complex_new(ar * br - ai * bi, ar * bi + ai * br)


def pa_complex_div(a: ptr[PaComplex], b: ptr[PaComplex]) -> ptr[PaComplex]:
    ar = a.re
    ai = a.im
    br = b.re
    bi = b.im
    d = br * br + bi * bi
    if d == 0.0:
        rt.pa_raise_c("ZeroDivisionError", "complex division by zero")
    return pa_complex_new((ar * br + ai * bi) / d, (ai * br - ar * bi) / d)


def pa_complex_neg(a: ptr[PaComplex]) -> ptr[PaComplex]:
    return pa_complex_new(-a.re, -a.im)


def pa_complex_conj(a: ptr[PaComplex]) -> ptr[PaComplex]:
    if a == 0:
        return pa_complex_new(0.0, 0.0)
    return pa_complex_new(a.re, -a.im)


def pa_complex_eq(a: ptr[PaComplex], b: ptr[PaComplex]) -> int:
    return 1 if (a.re == b.re and a.im == b.im) else 0


def pa_complex_truth(a: ptr[PaComplex]) -> int:
    return 1 if (a.re != 0.0 or a.im != 0.0) else 0
