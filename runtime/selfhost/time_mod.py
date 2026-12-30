# Self-hosted POSIX time module (Phase 5 Wave 1).
#
# Replaces bootstrap/runtime_selfhost_time_finish.c.
# Linux x86_64 struct timespec (16B): tv_sec@0, tv_nsec@8.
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


def _clock_f64(clk: int) -> float:
    ts: int = rt.malloc(16)
    rt.clock_gettime(clk, ts)
    sec: float = _rd64(ts)
    nsec: float = _rd64(ts + 8)
    rt.free(ts)
    return sec + nsec / 1000000000.0


def _clock_ns(clk: int) -> int:
    ts: int = rt.malloc(16)
    rt.clock_gettime(clk, ts)
    ns = _rd64(ts) * 1000000000 + _rd64(ts + 8)
    rt.free(ts)
    return ns


def _civil_days(y: int, m: int, d: int) -> int:
    yy = y - (1 if m <= 2 else 0)
    era = (yy if yy >= 0 else yy - 399) // 400
    yoe = yy - era * 400
    mo = m + (-3 if m > 2 else 9)
    doy = (153 * mo + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _month_days(y: int, m: int) -> int:
    if m == 2:
        if y % 400 == 0:
            return 29
        if y % 100 == 0:
            return 28
        if y % 4 == 0:
            return 29
        return 28
    if m == 4 or m == 6 or m == 9 or m == 11:
        return 30
    return 31


def _tm_to_tuple(t: int) -> int:
    l: int = rt.pa_list_new(9, 0)
    rt.pa_list_append(l, _rd32(t + 20) + 1900, 0)
    rt.pa_list_append(l, _rd32(t + 16) + 1, 0)
    rt.pa_list_append(l, _rd32(t + 12), 0)
    rt.pa_list_append(l, _rd32(t + 8), 0)
    rt.pa_list_append(l, _rd32(t + 4), 0)
    rt.pa_list_append(l, _rd32(t + 0), 0)
    rt.pa_list_append(l, (_rd32(t + 24) + 6) % 7, 0)
    rt.pa_list_append(l, _rd32(t + 28) + 1, 0)
    rt.pa_list_append(l, _rd32(t + 32), 0)
    return l


def _tuple_to_tm(l: int, t: int) -> None:
    rt.memset(t, 0, 56)
    vals: int = rt.malloc(72)
    _wr64(vals + 0, 1970)
    _wr64(vals + 8, 1)
    _wr64(vals + 16, 1)
    _wr64(vals + 24, 0)
    _wr64(vals + 32, 0)
    _wr64(vals + 40, 0)
    _wr64(vals + 48, 0)
    _wr64(vals + 56, 0)
    _wr64(vals + 64, 0)
    if l != 0:
        ln = _rd64(l + 0)
        ld = _rd64(l + 16)
        i = 0
        while i < 9 and i < ln:
            _wr64(vals + i * 8, _rd64(ld + i * 8))
            i += 1
    _wr32(t + 20, _rd64(vals + 0) - 1900)
    _wr32(t + 16, _rd64(vals + 8) - 1)
    _wr32(t + 12, _rd64(vals + 16))
    _wr32(t + 8, _rd64(vals + 24))
    _wr32(t + 4, _rd64(vals + 32))
    _wr32(t + 0, _rd64(vals + 40))
    _wr32(t + 24, (_rd64(vals + 48) + 1) % 7)
    _wr32(t + 28, _rd64(vals + 56) - 1)
    _wr32(t + 32, _rd64(vals + 64))
    rt.free(vals)


def _timestamp_seconds(secs: float) -> int:
    if secs != secs:
        rt.pa_raise_c("ValueError", "Invalid value NaN (not a number)")
    if secs < -9223372036854775808.0 or secs >= 9223372036854775808.0:
        rt.pa_raise_c("OverflowError", "timestamp out of range for platform time_t")
    f: float = rt.floor(secs)
    return int(f)


def _time_fields(tt: int, local: int) -> int:
    tp: int = rt.malloc(8)
    _wr64(tp, tt)
    tmv: int = rt.malloc(56)
    res: int = rt.localtime_r(tp, tmv) if local != 0 else rt.gmtime_r(tp, tmv)
    rt.free(tp)
    if res == 0:
        rt.free(tmv)
        rt.pa_raise_c("OSError", "timestamp out of range")
    out = _tm_to_tuple(tmv)
    rt.free(tmv)
    return out


# ── Public exports ───────────────────────────────────────────────────────────
def pa_time_time() -> float:
    return _clock_f64(0)


def pa_time_time_ns() -> int:
    return _clock_ns(0)


def pa_time_monotonic_ns() -> int:
    return _clock_ns(1)


def pa_time_perf_counter_ns() -> int:
    return _clock_ns(1)


def pa_time_process_time() -> float:
    return _clock_f64(2)


def pa_time_monotonic() -> float:
    return _clock_f64(1)


def pa_time_perf_counter() -> float:
    return _clock_f64(1)


def pa_time_sleep(seconds: float) -> None:
    if not (seconds >= 0.0):
        rt.pa_raise_c("ValueError", "sleep length must be non-negative")
    sec = int(seconds)
    sf: float = sec
    nsec = int((seconds - sf) * 1000000000.0)
    if nsec < 0:
        nsec = 0
    req: int = rt.malloc(16)
    _wr64(req, sec)
    _wr64(req + 8, nsec)
    while 1 == 1:
        rc: int = rt.nanosleep(req, req)
        if rc == 0:
            break
        ep: int = rt.__errno_location()
        if _rd32(ep) != 4:  # EINTR
            break
    rt.free(req)
    return


def pa_time_localtime_now() -> int:
    return _time_fields(rt.time(0), 1)


def pa_time_gmtime_now() -> int:
    return _time_fields(rt.time(0), 0)


def pa_time_localtime_at(secs: float) -> int:
    return _time_fields(_timestamp_seconds(secs), 1)


def pa_time_gmtime_at(secs: float) -> int:
    return _time_fields(_timestamp_seconds(secs), 0)


def pa_time_localtime(secs: float) -> int:
    if secs <= -1e299:
        return pa_time_localtime_now()
    return pa_time_localtime_at(secs)


def pa_time_gmtime(secs: float) -> int:
    if secs <= -1e299:
        return pa_time_gmtime_now()
    return pa_time_gmtime_at(secs)


def pa_time_strptime(s: int, fmt: int) -> int:
    tmv: int = rt.calloc(1, 56)
    _wr32(tmv + 32, -1)
    _wr32(tmv + 12, 1)
    sd = _rd64(s + 24)
    fd = _rd64(fmt + 24)
    rest: int = rt.strptime(sd, fd, tmv)
    buf: int = rt.malloc(512)
    if rest == 0:
        rt.snprintf_ss(buf, 512, "time data '%s' does not match format '%s'", sd, fd)
        rt.free(tmv)
        rt.pa_raise_c_ptr("ValueError", buf)
        rt.free(buf)
        return 0
    if _rd8(rest) != 0:
        rt.snprintf_s(buf, 512, "unconverted data remains: %s", rest)
        rt.free(tmv)
        rt.pa_raise_c_ptr("ValueError", buf)
        rt.free(buf)
        return 0
    year = _rd32(tmv + 20) + 1900
    mon = _rd32(tmv + 16) + 1
    mday = _rd32(tmv + 12)
    if mday == 0:
        mday = 1
    hour = _rd32(tmv + 8)
    minute = _rd32(tmv + 4)
    sec = _rd32(tmv + 0)
    if mon < 1 or mon > 12 or mday < 1 or hour < 0 or hour > 23 or minute < 0 or minute > 59 or sec < 0 or sec > 61:
        rt.snprintf_ss(buf, 512, "time data '%s' does not match format '%s'", sd, fd)
        rt.free(tmv)
        rt.pa_raise_c_ptr("ValueError", buf)
        rt.free(buf)
        return 0
    dim = _month_days(year, mon)
    if mday > dim:
        rt.snprintf_iiii(buf, 512, "day %lld must be in range 1..%lld for month %lld in year %lld",
                         mday, dim, mon, year)
        rt.free(tmv)
        rt.pa_raise_c_ptr("ValueError", buf)
        rt.free(buf)
        return 0
    rt.free(buf)
    days = _civil_days(year, mon, mday)
    _wr32(tmv + 12, mday)
    wd = (days + 4) % 7
    if wd < 0:
        wd += 7
    _wr32(tmv + 24, wd)
    _wr32(tmv + 28, days - _civil_days(year, 1, 1))
    out = _tm_to_tuple(tmv)
    rt.free(tmv)
    return out


def pa_time_strftime(fmt: int, tm: int) -> int:
    tmv: int = rt.malloc(56)
    if tm != 0:
        _tuple_to_tm(tm, tmv)
    else:
        tp: int = rt.malloc(8)
        _wr64(tp, rt.time(0))
        rt.localtime_r(tp, tmv)
        rt.free(tp)
    buf: int = rt.malloc(1024)
    n: int = rt.strftime(buf, 1024, _rd64(fmt + 24), tmv)
    out: int = rt.str_new_bytes(buf, n)
    rt.free(buf)
    rt.free(tmv)
    return out


def pa_time_mktime(tm: int) -> float:
    tmv: int = rt.malloc(56)
    _tuple_to_tm(tm, tmv)
    if tm == 0 or _rd64(tm + 0) <= 8:
        _wr32(tmv + 32, -1)
    r: int = rt.mktime(tmv)
    rt.free(tmv)
    if r == -1:
        rt.pa_raise_c("OverflowError", "mktime result out of range")
    return float(r)
