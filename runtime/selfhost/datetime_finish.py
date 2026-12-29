# Pure calendar and strftime format-rewrite kernels closing pure runtime/rt_datetime.c (24/25).
def rt_dt_days_from_civil(y: int, m: int, d: int) -> int:
    if m <= 2:
        y -= 1
    era_y = y
    if y < 0:
        era_y = y - 399
    era = era_y // 400
    yoe = y - era * 400
    mo = m - 3
    if m <= 2:
        mo = m + 9
    doy = (153 * mo + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def rt_dt_strftime_scan(src: ptr[u8], n: int, us: int, out: ptr[u8], cap: int) -> int:
    fi = 0
    i = 0
    while i < n:
        c: int = src[i]
        if c != 37:  # '%'
            if fi < cap:
                out[fi] = c
            fi += 1
            i += 1
            continue
        if i + 1 < n and src[i + 1] == 37:
            if fi < cap:
                out[fi] = 37
            fi += 1
            if fi < cap:
                out[fi] = 37
            fi += 1
            i += 2
            continue
        if i + 1 < n and src[i + 1] == 102:  # 'f'
            div = 100000
            rem = us
            if rem < 0:
                rem = 0
            k = 0
            while k < 6:
                dig = rem // div
                rem = rem % div
                if fi < cap:
                    out[fi] = 48 + dig
                fi += 1
                div = div // 10
                k += 1
            i += 2
            continue
        j = i + 1
        if j < n and (src[j] == 69 or src[j] == 79):  # 'E' / 'O'
            j += 1
        if j < n and (src[j] == 122 or src[j] == 90):  # 'z' / 'Z'
            if fi < cap:
                out[fi] = 1
            fi += 1
            i = j + 1
            continue
        if fi < cap:
            out[fi] = c
        fi += 1
        i += 1
    return fi


def rt_dt_strip_sentinel(src: ptr[u8], n: int, out: ptr[u8], cap: int) -> int:
    w = 0
    i = 0
    while i < n:
        c: int = src[i]
        if c != 1:
            if w < cap:
                out[w] = c
            w += 1
        i += 1
    return w


def rt_td_field_idx(days: int, secs: int, us: int, idx: int) -> int:
    if idx == 0:
        return days
    if idx == 1:
        return secs
    if idx == 2:
        return us
    return 0
