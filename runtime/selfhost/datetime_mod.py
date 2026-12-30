# Self-hosted datetime and timedelta runtime module (Phase 5 Wave 1).
#
# Replaces:
#   bootstrap/runtime_selfhost_datetime_now_finish.c
#   bootstrap/runtime_selfhost_datetime_finish.c
#   bootstrap/runtime_selfhost_datetime.c
#
# PyAdamasDateTime (64B): magic@0, year@8, month@16, day@24, hour@32, minute@40,
#   second@48, is_date@56(i32), microsecond@60(i32).
# PyAdamasTimeDelta (32B): magic@0, days@8, seconds@16, microseconds@24.
# Linux x86_64 struct tm (56B): sec@0, min@4, hour@8, mday@12, mon@16, year@20,
#   wday@24, yday@28, isdst@32.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _rd32(addr: int) -> int:
    p: ptr[i32] = addr
    v: int = p[0]
    return v


def _wr32(addr: int, v: int) -> None:
    p: ptr[i32] = addr
    p[0] = v


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _wr8(addr: int, v: int) -> None:
    p: ptr[u8] = addr
    p[0] = v


def _days_from_civil(y: int, mo: int, d: int) -> int:
    yy = y - (1 if mo <= 2 else 0)
    era = (yy if yy >= 0 else yy - 399) // 400
    yoe = yy - era * 400
    mp = mo + (-3 if mo > 2 else 9)
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _dt_validate(y: int, mo: int, d: int, h: int, mi: int, s: int, us: int) -> int:
    if y < 1 or y > 9999:
        return 1
    if mo < 1 or mo > 12:
        return 2
    dim = 31
    if mo == 4 or mo == 6 or mo == 9 or mo == 11:
        dim = 30
    elif mo == 2:
        leap = (y % 4 == 0 and y % 100 != 0) or y % 400 == 0
        dim = 29 if leap else 28
    if d < 1 or d > dim:
        return 3
    if h < 0 or h > 23:
        return 4
    if mi < 0 or mi > 59:
        return 5
    if s < 0 or s > 59:
        return 6
    if us < 0 or us >= 1000000:
        return 7
    return 0


def _dt_make(y: int, mo: int, d: int, h: int, mi: int, s: int, us: int, is_date: int) -> int:
    err = _dt_validate(y, mo, d, h, mi, s, us)
    if err == 1:
        rt.pa_raise_c("ValueError", "year must be in 1..9999")
    elif err == 2:
        rt.pa_raise_c("ValueError", "month must be in 1..12")
    elif err == 3:
        rt.pa_raise_c("ValueError", "day is out of range for month")
    elif err == 4:
        rt.pa_raise_c("ValueError", "hour must be in 0..23")
    elif err == 5:
        rt.pa_raise_c("ValueError", "minute must be in 0..59")
    elif err == 6:
        rt.pa_raise_c("ValueError", "second must be in 0..59")
    elif err == 7:
        rt.pa_raise_c("ValueError", "microsecond must be in 0..999999")
    elif err != 0:
        rt.panic_c("invalid datetime validation code")
    dt: int = rt.rc_alloc(64, 0, 0, 14)
    _wr64(dt + 0, 0x44544D4500000001)
    _wr64(dt + 8, y)
    _wr64(dt + 16, mo)
    _wr64(dt + 24, d)
    _wr64(dt + 32, h)
    _wr64(dt + 40, mi)
    _wr64(dt + 48, s)
    _wr32(dt + 56, is_date)
    _wr32(dt + 60, us)
    return dt


def _td_make_raw(d: int, s: int, us: int) -> int:
    td: int = rt.rc_alloc(32, 0, 0, 15)
    _wr64(td + 0, 0x54444C5400000001)
    _wr64(td + 8, d)
    _wr64(td + 16, s)
    _wr64(td + 24, us)
    return td


def _td_make_norm(days: int, seconds: int, microseconds: int) -> int:
    sec_carry = microseconds // 1000000
    micro = microseconds - sec_carry * 1000000
    if micro < 0:
        micro += 1000000
        sec_carry -= 1
    sec = seconds + sec_carry
    day_carry = sec // 86400
    rem = sec - day_carry * 86400
    if rem < 0:
        rem += 86400
        day_carry -= 1
    return _td_make_raw(days + day_carry, rem, micro)


# ── Exact unsigned/signed 128-bit arithmetic for timedelta division ──────────
def _u64_lt(a: int, b: int) -> int:
    au: u64 = a
    bu: u64 = b
    return 1 if au < bu else 0


def _i128_neg(hi: int, lo: int, out: int) -> None:
    nlo = (lo ^ -1) + 1
    carry = 1 if nlo == 0 else 0
    nhi = (hi ^ -1) + carry
    _wr64(out, nhi)
    _wr64(out + 8, nlo)


def _i128_add(ahi: int, alo: int, bhi: int, blo: int, out: int) -> None:
    lo = alo + blo
    carry = _u64_lt(lo, alo)
    hi = ahi + bhi + carry
    _wr64(out, hi)
    _wr64(out + 8, lo)


def _u128_mul_u64(a: int, b: int, out: int) -> None:
    # Multiply two 64-bit unsigned ints into (hi, lo).
    au: u64 = a
    bu: u64 = b
    a0: u64 = au & 0xFFFFFFFF
    a1: u64 = au >> 32
    b0: u64 = bu & 0xFFFFFFFF
    b1: u64 = bu >> 32
    p00: u64 = a0 * b0
    p01: u64 = a0 * b1
    p10: u64 = a1 * b0
    p11: u64 = a1 * b1
    mid: u64 = (p00 >> 32) + (p01 & 0xFFFFFFFF) + (p10 & 0xFFFFFFFF)
    lo: u64 = (p00 & 0xFFFFFFFF) | ((mid & 0xFFFFFFFF) << 32)
    hi: u64 = p11 + (p01 >> 32) + (p10 >> 32) + (mid >> 32)
    _wr64(out, hi)
    _wr64(out + 8, lo)


def _i128_mul_i64(a: int, b: int, out: int) -> None:
    neg = 0
    ua = a
    ub = b
    if ua < 0:
        ua = -ua
        neg = neg ^ 1
    if ub < 0:
        ub = -ub
        neg = neg ^ 1
    _u128_mul_u64(ua, ub, out)
    if neg != 0:
        _i128_neg(_rd64(out), _rd64(out + 8), out)


def _td_total_us128(td: int, out: int) -> None:
    tmp: int = rt.malloc(32)
    _i128_mul_i64(_rd64(td + 8), 86400000000, out)
    _i128_mul_i64(_rd64(td + 16), 1000000, tmp)
    _i128_add(_rd64(out), _rd64(out + 8), _rd64(tmp), _rd64(tmp + 8), out)
    us = _rd64(td + 24)
    uhi = -1 if us < 0 else 0
    _i128_add(_rd64(out), _rd64(out + 8), uhi, us, out)
    rt.free(tmp)


def _u128_ge(ahi: int, alo: int, bhi: int, blo: int) -> int:
    ahu: u64 = ahi
    bhu: u64 = bhi
    if ahu != bhu:
        return 1 if ahu > bhu else 0
    alu: u64 = alo
    blu: u64 = blo
    return 1 if alu >= blu else 0


def _u128_sub(ahi: int, alo: int, bhi: int, blo: int, out: int) -> None:
    borrow = _u64_lt(alo, blo)
    _wr64(out + 8, alo - blo)
    _wr64(out, ahi - bhi - borrow)


def _u128_divmod(nhi: int, nlo: int, dhi: int, dlo: int, qout: int, rout: int) -> None:
    qhi = 0
    qlo = 0
    rhi = 0
    rlo = 0
    tmp: int = rt.malloc(16)
    i = 127
    while i >= 0:
        # r = (r << 1) | bit(n, i)
        if i >= 64:
            n_u: u64 = nhi
            bit: int = (n_u >> (i - 64)) & 1
        else:
            n_l: u64 = nlo
            bit = (n_l >> i) & 1
        rl_u: u64 = rlo
        rh_u: u64 = rhi
        rhi = (rh_u << 1) | (rl_u >> 63)
        rlo = (rl_u << 1) | bit
        ql_u: u64 = qlo
        qh_u: u64 = qhi
        qhi = (qh_u << 1) | (ql_u >> 63)
        qlo = ql_u << 1
        if _u128_ge(rhi, rlo, dhi, dlo) != 0:
            _u128_sub(rhi, rlo, dhi, dlo, tmp)
            rhi = _rd64(tmp)
            rlo = _rd64(tmp + 8)
            qlo = qlo | 1
        i -= 1
    rt.free(tmp)
    _wr64(qout, qhi)
    _wr64(qout + 8, qlo)
    _wr64(rout, rhi)
    _wr64(rout + 8, rlo)


def _td_from_us128(uhi: int, ulo: int) -> int:
    neg = 1 if uhi < 0 else 0
    abuf: int = rt.malloc(64)
    if neg != 0:
        _i128_neg(uhi, ulo, abuf)
        ahi = _rd64(abuf)
        alo = _rd64(abuf + 8)
    else:
        ahi = uhi
        alo = ulo
    qout = abuf + 16
    rout = abuf + 32
    _u128_divmod(ahi, alo, 0, 86400000000, qout, rout)
    d = _rd64(qout + 8)
    rem = _rd64(rout + 8)
    if neg != 0:
        d = -d
        if rem != 0:
            rem = 86400000000 - rem
            d -= 1
    rt.free(abuf)
    return _td_make_raw(d, rem // 1000000, rem % 1000000)


def _u128_to_f64(hi: int, lo: int) -> float:
    hu: u64 = hi
    lu: u64 = lo
    hf: float = hu
    lf: float = lu
    return hf * 18446744073709551616.0 + lf


def _i128_to_f64(hi: int, lo: int) -> float:
    if hi < 0:
        buf: int = rt.malloc(16)
        _i128_neg(hi, lo, buf)
        r = -_u128_to_f64(_rd64(buf), _rd64(buf + 8))
        rt.free(buf)
        return r
    return _u128_to_f64(hi, lo)


def _dt_format(dt: int, sep: int) -> int:
    buf: int = rt.malloc(64)
    n: int = rt.snprintf_iii(buf, 64, "%04d-%02d-%02d", _rd64(dt + 8), _rd64(dt + 16), _rd64(dt + 24))
    if _rd32(dt + 56) == 0:
        n += rt.snprintf_ciii(buf + n, 64 - n, "%c%02d:%02d:%02d", sep,
                              _rd64(dt + 32), _rd64(dt + 40), _rd64(dt + 48))
        us = _rd32(dt + 60)
        if us != 0:
            n += rt.snprintf_i64(buf + n, 64 - n, ".%06d", us)
    out: int = rt.str_new_bytes(buf, n)
    rt.free(buf)
    return out


# ── Public exports ───────────────────────────────────────────────────────────
def dt_destroy(p: int) -> None:
    return


def td_destroy(p: int) -> None:
    return


def pa_datetime_now(is_date: int) -> int:
    ts: int = rt.malloc(16)
    tmv: int = rt.malloc(56)
    rc: int = rt.clock_gettime(0, ts)
    if rc != 0:
        rt.free(ts)
        rt.free(tmv)
        rt.pa_raise_c("OverflowError", "current time out of range")
    tp: int = rt.localtime_r(ts, tmv)
    if tp == 0:
        rt.free(ts)
        rt.free(tmv)
        rt.pa_raise_c("OverflowError", "current time out of range")
    nsec = _rd64(ts + 8)
    us = nsec // 1000
    y = _rd32(tmv + 20) + 1900
    mo = _rd32(tmv + 16) + 1
    d = _rd32(tmv + 12)
    h = _rd32(tmv + 8)
    mi = _rd32(tmv + 4)
    s = _rd32(tmv + 0)
    rt.free(ts)
    rt.free(tmv)
    if is_date != 0:
        return _dt_make(y, mo, d, 0, 0, 0, 0, 1)
    return _dt_make(y, mo, d, h, mi, s, us, 0)


def pa_date_new(y: int, mo: int, d: int) -> int:
    return _dt_make(y, mo, d, 0, 0, 0, 0, 1)


def pa_datetime_new(y: int, mo: int, d: int, h: int, mi: int, s: int) -> int:
    return _dt_make(y, mo, d, h, mi, s, 0, 0)


def pa_datetime_new_fields(fields: int) -> int:
    if fields == 0 or _rd64(fields + 0) != 7:
        rt.panic_c("invalid datetime field vector")
    d = _rd64(fields + 16)
    return _dt_make(_rd64(d), _rd64(d + 8), _rd64(d + 16),
                    _rd64(d + 24), _rd64(d + 32), _rd64(d + 40), _rd64(d + 48), 0)


def pa_datetime_field(dt: int, idx: int) -> int:
    if idx == 0:
        return _rd64(dt + 8)
    if idx == 1:
        return _rd64(dt + 16)
    if idx == 2:
        return _rd64(dt + 24)
    if idx == 3:
        return _rd64(dt + 32)
    if idx == 4:
        return _rd64(dt + 40)
    if idx == 5:
        return _rd64(dt + 48)
    if idx == 6:
        days = _days_from_civil(_rd64(dt + 8), _rd64(dt + 16), _rd64(dt + 24))
        return ((days + 3) % 7 + 7) % 7
    if idx == 7:
        days = _days_from_civil(_rd64(dt + 8), _rd64(dt + 16), _rd64(dt + 24))
        return ((days + 3) % 7 + 7) % 7 + 1
    if idx == 8:
        if _rd32(dt + 56) != 0:
            rt.pa_raise_c("AttributeError", "date has no microsecond")
        return _rd32(dt + 60)
    return 0


def pa_datetime_cmp(a: int, b: int) -> int:
    i = 0
    while i < 6:
        va = _rd64(a + 8 + i * 8)
        vb = _rd64(b + 8 + i * 8)
        if va != vb:
            return -1 if va < vb else 1
        i += 1
    ua = _rd32(a + 60)
    ub = _rd32(b + 60)
    if ua != ub:
        return -1 if ua < ub else 1
    return 0


def pa_datetime_diff(a: int, b: int) -> int:
    days_a = _days_from_civil(_rd64(a + 8), _rd64(a + 16), _rd64(a + 24))
    days_b = _days_from_civil(_rd64(b + 8), _rd64(b + 16), _rd64(b + 24))
    secs_a = _rd64(a + 32) * 3600 + _rd64(a + 40) * 60 + _rd64(a + 48)
    secs_b = _rd64(b + 32) * 3600 + _rd64(b + 40) * 60 + _rd64(b + 48)
    us = (days_a - days_b) * 86400000000 + (secs_a - secs_b) * 1000000 + (_rd32(a + 60) - _rd32(b + 60))
    d = us // 86400000000
    rem = us - d * 86400000000
    if rem < 0:
        rem += 86400000000
        d -= 1
    s = rem // 1000000
    return _td_make_raw(d, s, rem - s * 1000000)


def pa_datetime_add_delta(dt: int, td: int, sub: int) -> int:
    days = _days_from_civil(_rd64(dt + 8), _rd64(dt + 16), _rd64(dt + 24))
    is_date = _rd32(dt + 56)
    td_d = _rd64(td + 8)
    u_sum = 0
    s_sum = 0
    d_carry = 0
    if is_date == 0:
        s_carry = 0
        if sub != 0:
            u_sum = _rd32(dt + 60) - _rd64(td + 24)
        else:
            u_sum = _rd32(dt + 60) + _rd64(td + 24)
        if u_sum < 0:
            u_sum += 1000000
            s_carry = -1
        elif u_sum >= 1000000:
            u_sum -= 1000000
            s_carry = 1
        dt_s = _rd64(dt + 32) * 3600 + _rd64(dt + 40) * 60 + _rd64(dt + 48)
        if sub != 0:
            s_sum = dt_s - _rd64(td + 16) + s_carry
        else:
            s_sum = dt_s + _rd64(td + 16) + s_carry
        if s_sum < 0:
            s_sum += 86400
            d_carry = -1
        elif s_sum >= 86400:
            s_sum -= 86400
            d_carry = 1
    base = days + d_carry
    min_day = -719162
    max_day = 2932896
    if sub != 0:
        if td_d < base - max_day or td_d > base - min_day:
            rt.pa_raise_c("OverflowError", "date value out of range")
        new_days = base - td_d
    else:
        if td_d < min_day - base or td_d > max_day - base:
            rt.pa_raise_c("OverflowError", "date value out of range")
        new_days = base + td_d
    z = new_days + 719468
    c_era = (z if z >= 0 else z - 146096) // 146097
    c_doe = z - c_era * 146097
    c_yoe = (c_doe - c_doe // 1460 + c_doe // 36524 - c_doe // 146096) // 365
    c_yy = c_yoe + c_era * 400
    c_doy = c_doe - (365 * c_yoe + c_yoe // 4 - c_yoe // 100)
    c_mp = (5 * c_doy + 2) // 153
    c_dd = c_doy - (153 * c_mp + 2) // 5 + 1
    c_mm = c_mp + (3 if c_mp < 10 else -9)
    ny = c_yy + (1 if c_mm <= 2 else 0)
    if is_date != 0:
        return _dt_make(ny, c_mm, c_dd, 0, 0, 0, 0, 1)
    h = s_sum // 3600
    rem_s = s_sum - h * 3600
    mi = rem_s // 60
    return _dt_make(ny, c_mm, c_dd, h, mi, rem_s - mi * 60, u_sum, 0)


def pa_datetime_replace(dt: int, fields: int) -> int:
    y = _rd64(dt + 8)
    mo = _rd64(dt + 16)
    d = _rd64(dt + 24)
    h = _rd64(dt + 32)
    mi = _rd64(dt + 40)
    s = _rd64(dt + 48)
    us = _rd32(dt + 60)
    is_date = _rd32(dt + 56)
    if fields != 0:
        fl = _rd64(fields + 0)
        fd = _rd64(fields + 16)
        if fl == 8:
            present = _rd64(fd + 56)
            if is_date != 0 and (present & -8) != 0:
                rt.pa_raise_c("TypeError", "date.replace() does not accept time fields")
            if (present & 1) != 0:
                y = _rd64(fd)
            if (present & 2) != 0:
                mo = _rd64(fd + 8)
            if (present & 4) != 0:
                d = _rd64(fd + 16)
            if (present & 8) != 0:
                h = _rd64(fd + 24)
            if (present & 16) != 0:
                mi = _rd64(fd + 32)
            if (present & 32) != 0:
                s = _rd64(fd + 40)
            if (present & 64) != 0:
                us = _rd64(fd + 48)
        elif fl == 6:
            if _rd64(fd) >= 0:
                y = _rd64(fd)
            if _rd64(fd + 8) >= 0:
                mo = _rd64(fd + 8)
            if _rd64(fd + 16) >= 0:
                d = _rd64(fd + 16)
            if _rd64(fd + 24) >= 0:
                h = _rd64(fd + 24)
            if _rd64(fd + 32) >= 0:
                mi = _rd64(fd + 32)
            if _rd64(fd + 40) >= 0:
                s = _rd64(fd + 40)
    return _dt_make(y, mo, d, h, mi, s, us, is_date)


def pa_timedelta_new(days: int, seconds: int, microseconds: int) -> int:
    return _td_make_norm(days, seconds, microseconds)


def pa_timedelta_cmp(a: int, b: int) -> int:
    i = 0
    while i < 3:
        va = _rd64(a + 8 + i * 8)
        vb = _rd64(b + 8 + i * 8)
        if va != vb:
            return -1 if va < vb else 1
        i += 1
    return 0


def pa_timedelta_add(a: int, b: int) -> int:
    return _td_make_norm(_rd64(a + 8) + _rd64(b + 8),
                         _rd64(a + 16) + _rd64(b + 16),
                         _rd64(a + 24) + _rd64(b + 24))


def pa_timedelta_sub(a: int, b: int) -> int:
    return _td_make_norm(_rd64(a + 8) - _rd64(b + 8),
                         _rd64(a + 16) - _rd64(b + 16),
                         _rd64(a + 24) - _rd64(b + 24))


def pa_timedelta_mul(td: int, k: int) -> int:
    return _td_make_norm(_rd64(td + 8) * k, _rd64(td + 16) * k, _rd64(td + 24) * k)


def pa_timedelta_neg(td: int) -> int:
    return _td_make_norm(-_rd64(td + 8), -_rd64(td + 16), -_rd64(td + 24))


def pa_timedelta_total_seconds(td: int) -> float:
    days = _rd64(td + 8)
    secs = _rd64(td + 16)
    us = _rd64(td + 24)
    if days >= -104248 and days <= 104248:
        total_us = days * 86400000000 + secs * 1000000 + us
        return float(total_us) / 1000000.0
    if days > 106751991167000 or days < -106751991167000:
        buf: int = rt.malloc(48)
        _td_total_us128(td, buf)
        qout = buf + 16
        rout = buf + 32
        uhi = _rd64(buf)
        ulo = _rd64(buf + 8)
        neg = 1 if uhi < 0 else 0
        if neg != 0:
            _i128_neg(uhi, ulo, buf)
            uhi = _rd64(buf)
            ulo = _rd64(buf + 8)
        _u128_divmod(uhi, ulo, 0, 1000000, qout, rout)
        sf = _u128_to_f64(_rd64(qout), _rd64(qout + 8))
        rf: float = _rd64(rout + 8)
        rt.free(buf)
        res = sf + rf / 1000000.0
        return -res if neg != 0 else res
    total_sec = days * 86400 + secs
    if total_sec < 0 and us > 0:
        return float(total_sec + 1) + float(us - 1000000) / 1000000.0
    return float(total_sec) + float(us) / 1000000.0


def pa_datetime_isoformat(dt: int) -> int:
    return _dt_format(dt, 84)  # 'T'


def pa_datetime_str(dt: int) -> int:
    return _dt_format(dt, 32)  # ' '


def pa_datetime_strftime(dt: int, fmt: int) -> int:
    src = _rd64(fmt + 24) if fmt != 0 else 0
    slen = _rd64(fmt + 8) if fmt != 0 else 0
    fcap = slen * 8 + 1
    f: int = rt.malloc(fcap)
    if f == 0:
        rt.panic_c("out of memory")
    cap = fcap - 1
    us = _rd32(dt + 60)
    fi = 0
    i = 0
    while i < slen:
        c = _rd8(src + i)
        if c != 37:
            if fi < cap:
                _wr8(f + fi, c)
            fi += 1
            i += 1
            continue
        if i + 1 < slen and _rd8(src + i + 1) == 37:
            if fi < cap:
                _wr8(f + fi, 37)
            fi += 1
            if fi < cap:
                _wr8(f + fi, 37)
            fi += 1
            i += 2
            continue
        if i + 1 < slen and _rd8(src + i + 1) == 102:
            div = 100000
            rem = us if us >= 0 else 0
            k = 0
            while k < 6:
                dig = rem // div
                rem = rem % div
                if fi < cap:
                    _wr8(f + fi, 48 + dig)
                fi += 1
                div = div // 10
                k += 1
            i += 2
            continue
        j = i + 1
        if j < slen and (_rd8(src + j) == 69 or _rd8(src + j) == 79):
            j += 1
        if j < slen and (_rd8(src + j) == 122 or _rd8(src + j) == 90):
            if fi < cap:
                _wr8(f + fi, 1)
            fi += 1
            i = j + 1
            continue
        if fi < cap:
            _wr8(f + fi, c)
        fi += 1
        i += 1
    _wr8(f + fi, 0)
    tmv: int = rt.calloc(1, 56)
    y = _rd64(dt + 8)
    mo = _rd64(dt + 16)
    d = _rd64(dt + 24)
    _wr32(tmv + 20, y - 1900)
    _wr32(tmv + 16, mo - 1)
    _wr32(tmv + 12, d)
    _wr32(tmv + 8, _rd64(dt + 32))
    _wr32(tmv + 4, _rd64(dt + 40))
    _wr32(tmv + 0, _rd64(dt + 48))
    days = _days_from_civil(y, mo, d)
    wday = (days + 4) % 7
    if wday < 0:
        wday += 7
    _wr32(tmv + 24, wday)
    _wr32(tmv + 28, days - _days_from_civil(y, 1, 1))
    _wr32(tmv + 32, 0)
    buf: int = rt.malloc(1024)
    n: int = rt.strftime(buf, 1024, f, tmv)
    rt.free(f)
    rt.free(tmv)
    cleaned: int = rt.malloc(1024)
    w = 0
    i = 0
    while i < n:
        c = _rd8(buf + i)
        if c != 1:
            if w < 1024:
                _wr8(cleaned + w, c)
            w += 1
        i += 1
    out: int = rt.str_new_bytes(cleaned, w)
    rt.free(buf)
    rt.free(cleaned)
    return out


def pa_timedelta_field(td: int, idx: int) -> int:
    if idx == 0:
        return _rd64(td + 8)
    if idx == 1:
        return _rd64(td + 16)
    if idx == 2:
        return _rd64(td + 24)
    return 0


def pa_timedelta_floordiv_int(td: int, k: int) -> int:
    if k == 0:
        rt.pa_raise_c("ZeroDivisionError", "integer division or modulo by zero")
    buf: int = rt.malloc(64)
    _td_total_us128(td, buf)
    uhi = _rd64(buf)
    ulo = _rd64(buf + 8)
    uneg = 1 if uhi < 0 else 0
    kneg = 1 if k < 0 else 0
    if uneg != 0:
        _i128_neg(uhi, ulo, buf)
        uhi = _rd64(buf)
        ulo = _rd64(buf + 8)
    uk = -k if kneg != 0 else k
    qout = buf + 16
    rout = buf + 32
    _u128_divmod(uhi, ulo, 0, uk, qout, rout)
    qhi = _rd64(qout)
    qlo = _rd64(qout + 8)
    rem_nz = 1 if (_rd64(rout) != 0 or _rd64(rout + 8) != 0) else 0
    if uneg != kneg:
        _i128_neg(qhi, qlo, qout)
        if rem_nz != 0:
            _i128_add(_rd64(qout), _rd64(qout + 8), -1, -1, qout)
    res = _td_from_us128(_rd64(qout), _rd64(qout + 8))
    rt.free(buf)
    return res


def pa_timedelta_truediv_int(td: int, k: int) -> int:
    if k == 0:
        rt.pa_raise_c("ZeroDivisionError", "division by zero")
    buf: int = rt.malloc(64)
    _td_total_us128(td, buf)
    uhi = _rd64(buf)
    ulo = _rd64(buf + 8)
    uneg = 1 if uhi < 0 else 0
    kneg = 1 if k < 0 else 0
    if uneg != 0:
        _i128_neg(uhi, ulo, buf)
        uhi = _rd64(buf)
        ulo = _rd64(buf + 8)
    uk = -k if kneg != 0 else k
    qout = buf + 16
    rout = buf + 32
    _u128_divmod(uhi, ulo, 0, uk, qout, rout)
    qhi = _rd64(qout)
    qlo = _rd64(qout + 8)
    rlo = _rd64(rout + 8)
    # Round half to even: compare 2*r with uk
    ru: u64 = rlo
    uku: u64 = uk
    r2_hi: int = ru >> 63
    r2_lo: int = ru << 1
    cmp_gt = 1 if (r2_hi != 0 or _u64_lt(uku, r2_lo) != 0) else 0
    cmp_eq = 1 if (r2_hi == 0 and r2_lo == uku) else 0
    if cmp_gt != 0 or (cmp_eq != 0 and (qlo & 1) != 0):
        _i128_add(qhi, qlo, 0, 1, qout)
        qhi = _rd64(qout)
        qlo = _rd64(qout + 8)
    if uneg != kneg:
        _i128_neg(qhi, qlo, qout)
        qhi = _rd64(qout)
        qlo = _rd64(qout + 8)
    rt.free(buf)
    return _td_from_us128(qhi, qlo)


def pa_timedelta_floordiv_td(a: int, b: int) -> int:
    buf: int = rt.malloc(80)
    _td_total_us128(b, buf + 16)
    bhi = _rd64(buf + 16)
    blo = _rd64(buf + 24)
    if bhi == 0 and blo == 0:
        rt.free(buf)
        rt.pa_raise_c("ZeroDivisionError", "integer division or modulo by zero")
    _td_total_us128(a, buf)
    ahi = _rd64(buf)
    alo = _rd64(buf + 8)
    aneg = 1 if ahi < 0 else 0
    bneg = 1 if bhi < 0 else 0
    if aneg != 0:
        _i128_neg(ahi, alo, buf)
        ahi = _rd64(buf)
        alo = _rd64(buf + 8)
    if bneg != 0:
        _i128_neg(bhi, blo, buf + 16)
        bhi = _rd64(buf + 16)
        blo = _rd64(buf + 24)
    qout = buf + 32
    rout = buf + 48
    _u128_divmod(ahi, alo, bhi, blo, qout, rout)
    qhi = _rd64(qout)
    qlo = _rd64(qout + 8)
    rem_nz = 1 if (_rd64(rout) != 0 or _rd64(rout + 8) != 0) else 0
    if aneg != bneg:
        _i128_neg(qhi, qlo, qout)
        if rem_nz != 0:
            _i128_add(_rd64(qout), _rd64(qout + 8), -1, -1, qout)
        qlo = _rd64(qout + 8)
    rt.free(buf)
    return qlo


def pa_timedelta_truediv_td(a: int, b: int) -> float:
    buf: int = rt.malloc(32)
    _td_total_us128(b, buf + 16)
    bhi = _rd64(buf + 16)
    blo = _rd64(buf + 24)
    if bhi == 0 and blo == 0:
        rt.free(buf)
        rt.pa_raise_c("ZeroDivisionError", "division by zero")
    _td_total_us128(a, buf)
    fa = _i128_to_f64(_rd64(buf), _rd64(buf + 8))
    fb = _i128_to_f64(bhi, blo)
    rt.free(buf)
    return fa / fb


def pa_timedelta_str(td: int) -> int:
    days = _rd64(td + 8)
    secs = _rd64(td + 16)
    us = _rd64(td + 24)
    h = secs // 3600
    m = (secs % 3600) // 60
    s = secs % 60
    buf: int = rt.malloc(128)
    if days != 0:
        sfx = "" if (days == 1 or days == -1) else "s"
        n: int = rt.snprintf_isiii(buf, 128, "%lld day%s, %lld:%02lld:%02lld", days, sfx, h, m, s)
    else:
        n = rt.snprintf_iii(buf, 128, "%lld:%02lld:%02lld", h, m, s)
    if us != 0 and n > 0 and n < 128:
        n += rt.snprintf_i64(buf + n, 128 - n, ".%06lld", us)
    out: int = rt.str_new_bytes(buf, n)
    rt.free(buf)
    return out
