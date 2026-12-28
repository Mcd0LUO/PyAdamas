# Pure calendar and timedelta arithmetic kernels matching runtime/rt_datetime.c.
# Borrowed word arrays hold [year, month, day, hour, minute, second, microsecond]
# for dates/datetimes and [days, seconds, microseconds] for timedeltas.
def rt_dt_validate(fields: ptr[int], n: int) -> int:
    if n < 7:
        return -1
    y = fields[0]
    mo = fields[1]
    d = fields[2]
    h = fields[3]
    mi = fields[4]
    s = fields[5]
    us = fields[6]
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


# Monday=0 .. Sunday=6 using Howard Hinnant's days-from-civil algorithm.
def rt_dt_weekday(y: int, mo: int, d: int) -> int:
    yy = y - (1 if mo <= 2 else 0)
    era = (yy if yy >= 0 else yy - 399) // 400
    yoe = yy - era * 400
    mp = mo + (-3 if mo > 2 else 9)
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    days = era * 146097 + doe - 719468
    return ((days + 3) % 7 + 7) % 7


# Lexicographical comparison for datetime (n=7) or normalized timedelta (n=3) vectors.
def rt_words_cmp(a: ptr[int], b: ptr[int], n: int) -> int:
    i = 0
    while i < n:
        va = a[i]
        vb = b[i]
        if va != vb:
            return -1 if va < vb else 1
        i += 1
    return 0


# Compute normalized timedelta [days, seconds, microseconds] for a - b.
def rt_dt_diff(a: ptr[int], b: ptr[int], out: ptr[int], capacity: int) -> int:
    if capacity < 3:
        return -1
    ya = a[0] - (1 if a[1] <= 2 else 0)
    era_a = (ya if ya >= 0 else ya - 399) // 400
    yoe_a = ya - era_a * 400
    mp_a = a[1] + (-3 if a[1] > 2 else 9)
    doy_a = (153 * mp_a + 2) // 5 + a[2] - 1
    days_a = era_a * 146097 + (yoe_a * 365 + yoe_a // 4 - yoe_a // 100 + doy_a) - 719468
    yb = b[0] - (1 if b[1] <= 2 else 0)
    era_b = (yb if yb >= 0 else yb - 399) // 400
    yoe_b = yb - era_b * 400
    mp_b = b[1] + (-3 if b[1] > 2 else 9)
    doy_b = (153 * mp_b + 2) // 5 + b[2] - 1
    days_b = era_b * 146097 + (yoe_b * 365 + yoe_b // 4 - yoe_b // 100 + doy_b) - 719468
    secs_a = a[3] * 3600 + a[4] * 60 + a[5]
    secs_b = b[3] * 3600 + b[4] * 60 + b[5]
    us = (days_a - days_b) * 86400000000 + (secs_a - secs_b) * 1000000 + (a[6] - b[6])
    d = us // 86400000000
    rem = us - d * 86400000000
    if rem < 0:
        rem += 86400000000
        d -= 1
    s = rem // 1000000
    micro = rem - s * 1000000
    out[0] = d
    out[1] = s
    out[2] = micro
    return 3


# Add or subtract a normalized timedelta from a date/datetime without 128-bit math.
# Returns 7 on success, -2 on date range overflow, -1 on short capacity.
def rt_dt_add_delta(dt: ptr[int], td: ptr[int], sub: int, is_date: int,
                    out: ptr[int], capacity: int) -> int:
    if capacity < 7:
        return -1
    yy = dt[0] - (1 if dt[1] <= 2 else 0)
    era = (yy if yy >= 0 else yy - 399) // 400
    yoe = yy - era * 400
    mp = dt[1] + (-3 if dt[1] > 2 else 9)
    doy = (153 * mp + 2) // 5 + dt[2] - 1
    days = era * 146097 + (yoe * 365 + yoe // 4 - yoe // 100 + doy) - 719468
    td_d = td[0]
    u_sum = 0
    s_sum = 0
    d_carry = 0
    if is_date == 0:
        s_carry = 0
        if sub != 0:
            u_sum = dt[6] - td[2]
        else:
            u_sum = dt[6] + td[2]
        if u_sum < 0:
            u_sum += 1000000
            s_carry = -1
        elif u_sum >= 1000000:
            u_sum -= 1000000
            s_carry = 1
        dt_s = dt[3] * 3600 + dt[4] * 60 + dt[5]
        if sub != 0:
            s_sum = dt_s - td[1] + s_carry
        else:
            s_sum = dt_s + td[1] + s_carry
        if s_sum < 0:
            s_sum += 86400
            d_carry = -1
        elif s_sum >= 86400:
            s_sum -= 86400
            d_carry = 1
    base = days + d_carry
    min_day = -719162
    max_day = 2932896
    new_days = 0
    if sub != 0:
        if td_d < base - max_day or td_d > base - min_day:
            return -2
        new_days = base - td_d
    else:
        if td_d < min_day - base or td_d > max_day - base:
            return -2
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
    out[0] = c_yy + (1 if c_mm <= 2 else 0)
    out[1] = c_mm
    out[2] = c_dd
    if is_date != 0:
        out[3] = 0
        out[4] = 0
        out[5] = 0
        out[6] = 0
    else:
        h = s_sum // 3600
        rem_s = s_sum - h * 3600
        mi = rem_s // 60
        out[3] = h
        out[4] = mi
        out[5] = rem_s - mi * 60
        out[6] = u_sum
    return 7


# Normalize (days, seconds, microseconds) to 0 <= seconds < 86400, 0 <= microseconds < 1e6.
def rt_td_normalize(days: int, seconds: int, microseconds: int,
                    out: ptr[int], capacity: int) -> int:
    if capacity < 3:
        return -1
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
    out[0] = days + day_carry
    out[1] = rem
    out[2] = micro
    return 3


# Convert normalized timedelta to seconds matching rt_datetime.c rounding.
# Caller falls back when |days| > 106751991167000 to avoid days * 86400 overflow.
def rt_td_total_seconds(days: int, seconds: int, microseconds: int) -> float:
    if days >= -104248 and days <= 104248:
        us = days * 86400000000 + seconds * 1000000 + microseconds
        return us / 1000000.0
    total_sec = days * 86400 + seconds
    if total_sec < 0 and microseconds > 0:
        return (total_sec + 1) + (microseconds - 1000000) / 1000000.0
    return total_sec + microseconds / 1000000.0
