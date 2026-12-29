# Calendar and timespec helpers for runtime/rt_time.c.
def rt_time_ts_double(sec: int, nsec: int) -> float:
    s: float = sec
    n: float = nsec
    return s + n / 1000000000.0


def rt_time_ts_ns(sec: int, nsec: int) -> int:
    return sec * 1000000000 + nsec


# 0 valid, 1 NaN, 2 outside signed time_t range on 64-bit platforms.
def rt_time_ts_status(v: float) -> int:
    if v != v:
        return 1
    if v < -9223372036854775808.0 or v >= 9223372036854775808.0:
        return 2
    return 0


def rt_time_sleep_ok(seconds: float) -> int:
    if seconds >= 0.0:
        return 1
    return 0


# Howard Hinnant days_from_civil with floor division for any year sign.
def rt_time_civil_days(y: int, m: int, d: int) -> int:
    yy = y
    if m <= 2:
        yy -= 1
    adj = yy
    if yy < 0:
        adj = yy - 399
    neg = 0
    if adj < 0:
        neg = 1
        adj = -adj
    q = adj // 400
    r = adj % 400
    era = q
    if neg != 0:
        era = -q
        if r != 0:
            era -= 1
    yoe = yy - era * 400
    mo = m + 9
    if m > 2:
        mo = m - 3
    doy = (153 * mo + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def rt_time_month_days(y: int, m: int) -> int:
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


# CPython tm_wday (Monday=0) for days since 1970-01-01 (Thursday).
def rt_time_wday(days: int) -> int:
    r = (days + 4) % 7
    if r < 0:
        r += 7
    return r
