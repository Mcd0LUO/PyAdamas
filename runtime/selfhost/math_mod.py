# Non-leaf self-hosted math module replacing:
#   bootstrap/runtime_selfhost_math_isclose.c
#   bootstrap/runtime_selfhost_math.c
#   bootstrap/runtime_selfhost_math_finish.c
#   bootstrap/runtime_selfhost_math_extra.c
#   bootstrap/runtime_selfhost_math_ratio.c
cimport rt_abi as rt


def _isnan(x: float) -> int:
    return 1 if x != x else 0


def _isinf(x: float) -> int:
    return 1 if x > 1.7976931348623157e308 or x < -1.7976931348623157e308 else 0


def _isfinite(x: float) -> int:
    return 1 if x <= 1.7976931348623157e308 and x >= -1.7976931348623157e308 else 0


def _signbit(x: float) -> int:
    if x < 0.0:
        return 1
    if x == 0.0:
        return 1 if (1.0 / x) < 0.0 else 0
    return 0


def _nan() -> float:
    z = 0.0
    return z / z


def _inf() -> float:
    return 1.7976931348623157e308 * 2.0


def _checked(x: float, result: float) -> float:
    if _isfinite(x) != 0 and _isinf(result) != 0:
        rt.pa_raise_c("OverflowError", "math range error")
    if _isnan(x) == 0 and _isnan(result) != 0:
        rt.pa_raise_c("ValueError", "math domain error")
    return result


def _f2i(v: float) -> int:
    if _isnan(v) != 0:
        rt.pa_raise_c("ValueError", "cannot convert float NaN to integer")
    if _isinf(v) != 0:
        rt.pa_raise_c("OverflowError", "cannot convert float infinity to integer")
    return int(v)


def _clamp_i32(i: int) -> int:
    if i > 2147483647:
        return 2147483647
    if i < -2147483648:
        return -2147483648
    return i


def _f64_to_i64_bits(v: float) -> int:
    p: ptr[float] = rt.malloc(8)
    p[0] = v
    ip: ptr[int] = p
    b: int = ip[0]
    rt.free(p)
    return b


def _i64_bits_to_f64(b: int) -> float:
    p: ptr[int] = rt.malloc(8)
    p[0] = b
    fp: ptr[float] = p
    v: float = fp[0]
    rt.free(p)
    return v


def _push_f64(l: ptr[PaList], v: float) -> None:
    bits = _f64_to_i64_bits(v)
    rt.pa_list_append(l, bits, 0)


# ── math.isclose / factorial / isqrt ─────────────────────────────────────────
def pa_math_isclose(a: float, b: float, rel_tol: float, abs_tol: float) -> int:
    if rel_tol < 0.0 or abs_tol < 0.0:
        rt.pa_raise_c("ValueError", "tolerances must be non-negative")
    if a == b:
        return 1
    inf = _inf()
    if a == inf or a == -inf or b == inf or b == -inf:
        return 0
    diff = a - b
    if diff < 0.0:
        diff = -diff
    aa = a if a >= 0.0 else -a
    ab = b if b >= 0.0 else -b
    mag = aa if aa >= ab else ab
    rel = rel_tol * mag
    tol = rel if rel > abs_tol else abs_tol
    return 1 if diff <= tol else 0


def pa_math_factorial(n: int) -> int:
    if n < 0:
        rt.pa_raise_c("ValueError", "factorial() not defined for negative values")
    if n > 20:
        rt.pa_raise_c("OverflowError", "factorial() result out of int64 range")
    product = 1
    i = 2
    while i <= n:
        product *= i
        i += 1
    return product


def pa_math_isqrt(n: int) -> int:
    if n < 0:
        rt.pa_raise_c("ValueError", "isqrt() argument must be nonnegative")
    bit = 1 << 62
    root = 0
    while bit > n:
        bit >>= 2
    while bit != 0:
        if n >= root + bit:
            n -= root + bit
            root = (root >> 1) + bit
        else:
            root >>= 1
        bit >>= 2
    return root


# ── libm wrappers (math_finish) ──────────────────────────────────────────────
def pa_math_sin(x: float) -> float:
    return _checked(x, rt.sin(x))


def pa_math_cos(x: float) -> float:
    return _checked(x, rt.cos(x))


def pa_math_tan(x: float) -> float:
    return _checked(x, rt.tan(x))


def pa_math_log(x: float) -> float:
    if x <= 0.0:
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.log(x)


def pa_math_log_explicit(x: float, base: float) -> float:
    if x <= 0.0 or base <= 0.0:
        rt.pa_raise_c("ValueError", "math domain error")
    if base == 1.0:
        rt.pa_raise_c("ZeroDivisionError", "float division by zero")
    return rt.log(x) / rt.log(base)


def pa_math_log_base(x: float, base: float) -> float:
    if base == 0.0:
        return pa_math_log(x)
    return pa_math_log_explicit(x, base)


def pa_math_log_OLD(x: float) -> float:
    return pa_math_log(x)


def pa_math_log2(x: float) -> float:
    if x <= 0.0:
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.log2(x)


def pa_math_log10(x: float) -> float:
    if x <= 0.0:
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.log10(x)


def pa_math_exp(x: float) -> float:
    return _checked(x, rt.exp(x))


def pa_math_pow(x: float, y: float) -> float:
    if _isnan(x) != 0 or _isnan(y) != 0:
        return rt.pow(x, y)
    if x == 0.0 and y < 0.0 and _isfinite(y) != 0:
        rt.pa_raise_c("ValueError", "math domain error")
    result = rt.pow(x, y)
    if _isfinite(y) == 0:
        return result
    return _checked(x, result)


def pa_math_float_pow(x: float, y: float) -> float:
    if x == 0.0 and y < 0.0 and _isfinite(y) != 0:
        rt.pa_raise_c("ZeroDivisionError", "0.0 cannot be raised to a negative power")
    result = rt.pow(x, y)
    if _isfinite(x) != 0 and _isfinite(y) != 0 and _isinf(result) != 0:
        rt.pa_raise_c("OverflowError", "numerical result out of range")
    return result


def pa_math_fmod(x: float, y: float) -> float:
    if _isnan(x) != 0 or _isnan(y) != 0:
        return _nan()
    if y == 0.0 or _isinf(x) != 0:
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.fmod(x, y)


def pa_math_atan2(y: float, x: float) -> float:
    return rt.atan2(y, x)


def pa_math_hypot(x: float, y: float) -> float:
    return rt.hypot(x, y)


def pa_math_acos(x: float) -> float:
    if x < -1.0 or x > 1.0:
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.acos(x)


def pa_math_asin(x: float) -> float:
    if x < -1.0 or x > 1.0:
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.asin(x)


def pa_math_atan(x: float) -> float:
    return rt.atan(x)


def pa_math_acosh(x: float) -> float:
    if x < 1.0:
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.acosh(x)


def pa_math_asinh(x: float) -> float:
    return rt.asinh(x)


def pa_math_atanh(x: float) -> float:
    if x <= -1.0 or x >= 1.0:
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.atanh(x)


def pa_math_cbrt(x: float) -> float:
    return rt.cbrt(x)


def pa_math_cosh(x: float) -> float:
    return _checked(x, rt.cosh(x))


def pa_math_sinh(x: float) -> float:
    return _checked(x, rt.sinh(x))


def pa_math_tanh(x: float) -> float:
    return rt.tanh(x)


def pa_math_exp2(x: float) -> float:
    return _checked(x, rt.exp2(x))


def pa_math_expm1(x: float) -> float:
    return _checked(x, rt.expm1(x))


def pa_math_log1p(x: float) -> float:
    if x <= -1.0:
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.log1p(x)


def pa_math_erf(x: float) -> float:
    return rt.erf(x)


def pa_math_erfc(x: float) -> float:
    return rt.erfc(x)


def pa_math_gamma(x: float) -> float:
    if x == 0.0 or (x < 0.0 and x == rt.floor(x)):
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.tgamma(x)


def pa_math_lgamma(x: float) -> float:
    if x == 0.0 or (x < 0.0 and x == rt.floor(x)):
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.lgamma(x)


def pa_math_sqrt(x: float) -> float:
    if x < 0.0:
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.sqrt(x)


# ── Extended math helpers (math_extra) ───────────────────────────────────────
def pa_math_floor_div(x: float, y: float) -> float:
    if y == 0.0:
        rt.pa_raise_c("ZeroDivisionError", "float floor division by zero")
    rem = rt.fmod(x, y)
    q = (x - rem) / y
    if rem != 0.0 and ((rem < 0.0) != (y < 0.0)):
        q = q - 1.0
    if q == 0.0:
        return rt.copysign(0.0, x / y)
    integral = rt.floor(q)
    return integral + 1.0 if q - integral > 0.5 else integral


def pa_math_float_mod(x: float, y: float) -> float:
    if y == 0.0:
        rt.pa_raise_c("ZeroDivisionError", "float modulo")
    rem = rt.fmod(x, y)
    if rem == 0.0:
        return rt.copysign(0.0, y)
    return rem + y if (rem < 0.0) != (y < 0.0) else rem


def pa_math_fabs(x: float) -> float:
    return rt.fabs(x)


def pa_float_is_integer(x: float) -> int:
    return 1 if (_isfinite(x) != 0 and x == rt.trunc(x)) else 0


def pa_math_copysign(x: float, y: float) -> float:
    return rt.copysign(x, y)


def pa_math_ulp(x: float) -> float:
    if _isnan(x) != 0:
        return x
    if _isinf(x) != 0:
        return rt.fabs(x)
    if x == 0.0:
        return rt.nextafter(0.0, 1.0)
    mag = rt.fabs(x)
    up = rt.nextafter(mag, _inf())
    if _isinf(up) != 0:
        return mag - rt.nextafter(mag, 0.0)
    return up - mag


def _fsum_add(partials: ptr[float], m: int, x: float) -> int:
    i = 0
    j = 0
    while j < m:
        y = partials[j]
        if rt.fabs(x) < rt.fabs(y):
            tmp = x
            x = y
            y = tmp
        hi = x + y
        if _isinf(hi) != 0:
            return -1
        lo = y - (hi - x)
        if lo != 0.0:
            partials[i] = lo
            i += 1
        x = hi
        j += 1
    if x != 0.0:
        partials[i] = x
        i += 1
    return i


def _fsum_finalize(partials: ptr[float], m: int) -> float:
    n = m
    hi = 0.0
    if n > 0:
        n -= 1
        hi = partials[n]
        while n > 0:
            n -= 1
            x = hi
            y = partials[n]
            hi = x + y
            lo = y - (hi - x)
            if lo != 0.0:
                if n > 0:
                    prev = partials[n - 1]
                    if (lo < 0.0 and prev < 0.0) or (lo > 0.0 and prev > 0.0):
                        y2 = lo * 2.0
                        x2 = hi + y2
                        yr = x2 - hi
                        if y2 == yr:
                            hi = x2
                break
    return hi


def pa_math_fsum(l: ptr[PaList]) -> float:
    if l == 0 or l.len == 0:
        return 0.0
    n = l.len
    p: ptr[float] = rt.malloc(8 * n)
    if p == 0:
        rt.panic_c("out of memory")
    m = 0
    special = 0.0
    infinities = 0
    data: ptr[float] = l.data
    k = 0
    while k < n:
        x = data[k]
        if _isfinite(x) == 0:
            if _isinf(x) != 0:
                infinities |= 1 if _signbit(x) != 0 else 2
            special += x
            m = 0
            k += 1
            continue
        next_m = _fsum_add(p, m, x)
        if next_m < 0:
            rt.free(p)
            rt.pa_raise_c("OverflowError", "intermediate overflow in fsum")
        m = next_m
        k += 1
    if _isfinite(special) == 0:
        rt.free(p)
        if infinities == 3:
            rt.pa_raise_c("ValueError", "-inf + inf in fsum")
        return special
    hi = _fsum_finalize(p, m)
    rt.free(p)
    return hi


def _gcd_u(a: int, b: int) -> int:
    while b != 0:
        r = a % b
        a = b
        b = r
    return a


def pa_math_comb(n: int, k: int) -> int:
    if n < 0 or k < 0:
        rt.pa_raise_c("ValueError", "comb() arguments must be nonnegative")
    if k > n:
        return 0
    if k > n - k:
        k = n - k
    max_i64 = 9223372036854775807
    r = 1
    i = 1
    while i <= k:
        num = n - k + i
        den = i
        g = _gcd_u(num, den)
        num = num // g
        den = den // g
        g2 = _gcd_u(r, den)
        r = r // g2
        den = den // g2
        if num != 0 and r > max_i64 // num:
            rt.pa_raise_c("OverflowError", "comb() result out of int64 range")
        r = r * num
        i += 1
    return r


def pa_math_perm(n: int, k: int) -> int:
    if n < 0 or k < 0:
        rt.pa_raise_c("ValueError", "perm() arguments must be nonnegative")
    if k > n:
        return 0
    max_i64 = 9223372036854775807
    r = 1
    i = 0
    while i < k:
        factor = n - i
        if factor == 0:
            return 0
        if r > max_i64 // factor:
            rt.pa_raise_c("OverflowError", "perm() result out of int64 range")
        r = r * factor
        i += 1
    return r


def pa_math_prod(l: ptr[PaList]) -> int:
    if l == 0:
        return 1
    data: ptr[int] = l.data
    n = l.len
    max_i64 = 9223372036854775807
    min_i64 = -9223372036854775807 - 1
    neg = 0
    at_min = 0
    r = 1
    i = 0
    while i < n:
        v = data[i]
        if v == 0:
            return 0
        if v == 1:
            i += 1
            continue
        if v == -1:
            neg = 1 - neg
            i += 1
            continue
        mag = 0
        if v == min_i64:
            # INT64_MIN only fits if multiplied by +/-1 (all remaining non-1 values overflow or zero out).
            if r != 1 or at_min != 0:
                j = i + 1
                while j < n:
                    if data[j] == 0:
                        return 0
                    j += 1
                rt.pa_raise_c("OverflowError", "prod() result out of int64 range")
            at_min = 1
            neg = 1 - neg
            i += 1
            continue
        if v < 0:
            neg = 1 - neg
            mag = -v
        else:
            mag = v
        if at_min != 0 or r > max_i64 // mag:
            j = i + 1
            while j < n:
                if data[j] == 0:
                    return 0
                j += 1
            rt.pa_raise_c("OverflowError", "prod() result out of int64 range")
        r = r * mag
        i += 1
    if at_min != 0:
        if neg != 0:
            return min_i64
        rt.pa_raise_c("OverflowError", "prod() result out of int64 range")
    return -r if neg != 0 else r


def pa_math_sumprod(a: ptr[PaList], b: ptr[PaList]) -> int:
    if a == 0 or b == 0:
        return 0
    if a.len != b.len:
        rt.pa_raise_c("ValueError", "sumprod() inputs must have the same length")
    da: ptr[int] = a.data
    db: ptr[int] = b.data
    n = a.len
    r = 0
    i = 0
    while i < n:
        r = r + da[i] * db[i]
        i += 1
    return r


def pa_math_dist(a: ptr[PaList], b: ptr[PaList]) -> float:
    if a == 0 or b == 0:
        return 0.0
    if a.len != b.len:
        rt.pa_raise_c("ValueError", "dist() requires two points of the same dimension")
    da: ptr[float] = a.data
    db: ptr[float] = b.data
    n = a.len
    scale = 0.0
    ssq = 0.0
    i = 0
    while i < n:
        d = da[i] - db[i]
        ad = rt.fabs(d)
        if ad != 0.0:
            if scale < ad:
                r = scale / ad
                ssq = ssq * r * r + 1.0
                scale = ad
            else:
                r2 = ad / scale
                ssq = ssq + r2 * r2
        i += 1
    if scale == 0.0:
        return 0.0
    return scale * rt.sqrt(ssq)


def pa_bytes_at(s: ptr[PaStr], i: int) -> int:
    if s == 0:
        return 0
    n = s.len
    idx = i + n if i < 0 else i
    if idx < 0 or idx >= n:
        rt.pa_raise_c("IndexError", "bytes index out of range")
    data: ptr[u8] = s.data
    return data[idx]


def pa_int_from_f64_check(v: float) -> None:
    if _isnan(v) != 0:
        rt.pa_raise_c("ValueError", "cannot convert float NaN to integer")
    if _isinf(v) != 0:
        rt.pa_raise_c("OverflowError", "cannot convert float infinity to integer")
    rt.pa_raise_c("OverflowError", "integer conversion overflow: value out of int64 range")


# ── Ratio / rounding / decomposition (math_ratio) ────────────────────────────
def pa_int_as_integer_ratio(v: int) -> ptr:
    return rt.pa_tuple_new_filled(2, 0, v, 1, 0, 0)


def pa_float_as_integer_ratio(x: float) -> ptr:
    if _isinf(x) != 0:
        rt.pa_raise_c("OverflowError", "cannot convert Infinity to integer ratio")
    if _isnan(x) != 0:
        rt.pa_raise_c("ValueError", "cannot convert NaN to integer ratio")
    if x == 0.0:
        return rt.pa_tuple_new_filled(2, 0, 0, 1, 0, 0)
    ep: ptr[i32] = rt.malloc(4)
    mantissa = rt.frexp(rt.fabs(x), ep)
    exponent: int = ep[0]
    rt.free(ep)
    mag: int = int(rt.ldexp(mantissa, 53))
    shift: int = 53 - exponent
    while shift > 0 and (mag & 1) == 0:
        mag = (mag >> 1) & 0x7fffffffffffffff
        shift -= 1
    if shift > 62:
        rt.pa_raise_c("OverflowError", "as_integer_ratio: denominator out of range")
    den: int = 1 << shift if shift > 0 else 1
    if shift < 0:
        lsh = -shift
        limit: u64 = 9223372036854775807
        if x < 0.0:
            limit = limit + 1
        umag: u64 = mag
        if lsh >= 64 or umag > (limit >> lsh):
            rt.pa_raise_c("OverflowError", "as_integer_ratio: numerator out of range")
        mag = mag << lsh
    num: int = -mag if x < 0.0 else mag
    return rt.pa_tuple_new_filled(2, 0, num, den, 0, 0)


def pa_math_floor(x: float) -> int:
    return _f2i(rt.floor(x))


def pa_math_ceil(x: float) -> int:
    return _f2i(rt.ceil(x))


def pa_math_trunc(x: float) -> int:
    return _f2i(rt.trunc(x))


def pa_math_nextafter(x: float, y: float) -> float:
    return rt.nextafter(x, y)


def pa_math_remainder(x: float, y: float) -> float:
    if _isnan(x) != 0 or _isnan(y) != 0:
        return _nan()
    if y == 0.0 or _isinf(x) != 0:
        rt.pa_raise_c("ValueError", "math domain error")
    return rt.remainder(x, y)


def pa_math_ldexp(x: float, i: int) -> float:
    return _checked(x, rt.ldexp(x, _clamp_i32(i)))


def pa_math_fma(x: float, y: float, z: float) -> float:
    return rt.fma(x, y, z)


def pa_math_frexp(x: float) -> ptr[PaList]:
    ep: ptr[i32] = rt.malloc(4)
    m = rt.frexp(x, ep)
    e: int = ep[0]
    rt.free(ep)
    l = rt.pa_list_new(2, 0)
    _push_f64(l, m)
    rt.pa_list_append(l, e, 0)
    return l


def pa_math_modf(x: float) -> ptr[PaList]:
    ip: ptr[float] = rt.malloc(8)
    fp = rt.modf(x, ip)
    ipart = ip[0]
    rt.free(ip)
    l = rt.pa_list_new(2, 0)
    _push_f64(l, fp)
    _push_f64(l, ipart)
    return l
