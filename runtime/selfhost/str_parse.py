# Pure byte kernels for int() parsing and Clinger fast-path float() parsing.
# Invalid syntax, unsupported bases, and non-Clinger floats return fallback codes
# so the C bridge preserves exact ValueError messages and strtod behavior.
def rt_parse_i64(src: ptr[u8], n: int, base: int,
                 out: ptr[int], capacity: int) -> int:
    if n < 0 or capacity < 1:
        return -1
    if base != 0 and (base < 2 or base > 36):
        return -2
    i = 0
    while i < n:
        c: int = src[i]
        if c != 32 and c != 9 and c != 10 and c != 13 and c != 11 and c != 12:
            break
        i += 1
    neg = 0
    if i < n:
        cs: int = src[i]
        if cs == 43 or cs == 45:
            neg = 1 if cs == 45 else 0
            i += 1
    b = 10 if base == 0 else base
    allow_us = 0
    if i + 1 < n and src[i] == 48:
        p1: int = src[i + 1]
        pref = 0
        if p1 == 120 or p1 == 88:
            pref = 16
        elif p1 == 111 or p1 == 79:
            pref = 8
        elif p1 == 98 or p1 == 66:
            pref = 2
        if pref != 0:
            if base != 0 and base != pref:
                return -2
            b = pref
            i += 2
            allow_us = 1
    acc: u64 = 0
    ub: u64 = b
    any_digit = 0
    prev_us = 0
    while i < n:
        c: int = src[i]
        if c == 95:
            if prev_us != 0 or (any_digit == 0 and allow_us == 0):
                break
            prev_us = 1
            i += 1
            continue
        d = -1
        if c >= 48 and c <= 57:
            d = c - 48
        elif c >= 97 and c <= 122:
            d = c - 87
        elif c >= 65 and c <= 90:
            d = c - 55
        if d < 0 or d >= b:
            break
        ud: u64 = d
        acc = acc * ub + ud
        any_digit = 1
        prev_us = 0
        allow_us = 0
        i += 1
    while i < n:
        c: int = src[i]
        if c != 32 and c != 9 and c != 10 and c != 13 and c != 11 and c != 12:
            break
        i += 1
    if any_digit == 0 or prev_us != 0 or i != n:
        return -2
    res: u64 = (0 - acc) if neg != 0 else acc
    out[0] = res
    return 1


# Clinger fast path matching f64_fast_path in runtime/rt_str_numconv.c.
# Returns 1 when parsed cleanly (digits <= 15, |exp10| <= 22), 0 to defer to strtod.
def rt_parse_f64_clinger(src: ptr[u8], n: int,
                         out_val: ptr[float], capacity: int) -> int:
    if n < 0 or capacity < 1:
        return 0
    i = 0
    while i < n:
        c: int = src[i]
        if c != 32 and c != 9 and c != 10 and c != 13 and c != 11 and c != 12:
            break
        i += 1
    neg = 0
    if i < n:
        cs: int = src[i]
        if cs == 43 or cs == 45:
            neg = 1 if cs == 45 else 0
            i += 1
    mant: u64 = 0
    digits = 0
    any_digit = 0
    exp10 = 0
    while i < n:
        c: int = src[i]
        if c < 48 or c > 57:
            break
        if mant != 0 or c != 48:
            digits += 1
            if digits > 15:
                return 0
            ud: u64 = c - 48
            mant = mant * 10 + ud
        any_digit = 1
        i += 1
    if i < n and src[i] == 46:
        i += 1
        while i < n:
            c: int = src[i]
            if c < 48 or c > 57:
                break
            if mant != 0 or c != 48:
                digits += 1
                if digits > 15:
                    return 0
                ud: u64 = c - 48
                mant = mant * 10 + ud
            any_digit = 1
            exp10 -= 1
            i += 1
    if any_digit == 0:
        return 0
    if i < n and (src[i] == 101 or src[i] == 69):
        i += 1
        eneg = 0
        if i < n:
            ce: int = src[i]
            if ce == 43 or ce == 45:
                eneg = 1 if ce == 45 else 0
                i += 1
        if i >= n or src[i] < 48 or src[i] > 57:
            return 0
        ev = 0
        while i < n:
            c: int = src[i]
            if c < 48 or c > 57:
                break
            if ev < 1000:
                ev = ev * 10 + (c - 48)
            i += 1
        exp10 += (0 - ev) if eneg != 0 else ev
    while i < n:
        c: int = src[i]
        if c != 32 and c != 9 and c != 10 and c != 13 and c != 11 and c != 12:
            break
        i += 1
    if i != n or exp10 > 22 or exp10 < -22:
        return 0
    v: float = mant
    if exp10 != 0:
        steps = exp10 if exp10 > 0 else (0 - exp10)
        p = 1.0
        k = 0
        while k < steps:
            p *= 10.0
            k += 1
        v = (v * p) if exp10 > 0 else (v / p)
    out_val[0] = (-v) if neg != 0 else v
    return 1
