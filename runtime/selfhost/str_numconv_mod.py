# Self-hosted numeric parsing & formatting (Phase 3).
# Replaces bootstrap/runtime_selfhost_str_parse.c,
# bootstrap/runtime_selfhost_formatting.c, and
# bootstrap/runtime_selfhost_str_numconv_finish.c (zero C bridge).
# Note: pa_str_from_bool, pa_str_from_none, pa_float_hex, pa_round_f64 are
# already exported by runtime/selfhost/str_util_mod.py.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _is_space(c: int) -> int:
    if c == 32 or c == 9 or c == 10 or c == 13 or c == 11 or c == 12:
        return 1
    return 0


def _digit_val(c: int) -> int:
    if c >= 48 and c <= 57:
        return c - 48
    if c >= 97 and c <= 122:
        return c - 87
    if c >= 65 and c <= 90:
        return c - 55
    return -1


# Unsigned 64-bit divmod by small positive divisor d (handles values with bit 63 set).
def _u64_div(u: int, d: int) -> int:
    if u >= 0:
        return u // d
    # u = 2 * hi + lo where hi = (u >> 1) & 0x7fffffffffffffff, lo = u & 1
    hi = (u >> 1) & 9223372036854775807
    lo = u & 1
    q = hi // d
    r = (hi % d) * 2 + lo
    return q * 2 + (r // d)


def _u64_rem(u: int, d: int) -> int:
    if u >= 0:
        return u % d
    hi = (u >> 1) & 9223372036854775807
    lo = u & 1
    r = (hi % d) * 2 + lo
    return r % d


def _u64_lt(a: int, b: int) -> int:
    # Signed compare after flipping sign bit == unsigned compare.
    sign = -9223372036854775807 - 1
    if (a ^ sign) < (b ^ sign):
        return 1
    return 0


def _u64_ge(a: int, b: int) -> int:
    return 1 - _u64_lt(a, b)


def _u64_dec_digits(u: int) -> int:
    # Threshold ladder avoids division helpers (constant-bound compares only).
    if u < 0:
        # Signed value represents an unsigned u64 in [2^63, 2^64):
        # 10^19 wraps to -8446744073709551616 (10^19 itself has 20 digits).
        if u >= -8446744073709551616:
            return 20
        return 19
    if u < 10000:
        if u < 10:
            return 1
        if u < 100:
            return 2
        if u < 1000:
            return 3
        return 4
    if u < 100000:
        return 5
    if u < 1000000:
        return 6
    if u < 10000000:
        return 7
    if u < 100000000:
        return 8
    if u < 1000000000:
        return 9
    if u < 10000000000:
        return 10
    if u < 100000000000:
        return 11
    if u < 1000000000000:
        return 12
    if u < 10000000000000:
        return 13
    if u < 100000000000000:
        return 14
    if u < 1000000000000000:
        return 15
    if u < 10000000000000000:
        return 16
    if u < 100000000000000000:
        return 17
    if u < 1000000000000000000:
        return 18
    return 19


def _u64_write_dec(dst_addr: int, ln: int, mag: int) -> None:
    dst: ptr[u8] = dst_addr
    pos = ln
    u = mag
    if u >= 0:
        while u >= 100:
            q = u // 100
            r2 = u - q * 100
            d1 = r2 // 10
            d0 = r2 - d1 * 10
            pos -= 2
            dst[pos] = 48 + d1
            dst[pos + 1] = 48 + d0
            u = q
        if u >= 10:
            d1 = u // 10
            d0 = u - d1 * 10
            pos -= 2
            dst[pos] = 48 + d1
            dst[pos + 1] = 48 + d0
        else:
            pos -= 1
            dst[pos] = 48 + u
        return
    while True:
        r = _u64_rem(u, 10)
        u = _u64_div(u, 10)
        pos -= 1
        dst[pos] = 48 + r
        if u == 0:
            break


def pa_i64_to_buf(dst: ptr[u8], v: int) -> int:
    neg = 1 if v < 0 else 0
    mag = (-(v + 1)) + 1 if neg != 0 else v
    dlen = _u64_dec_digits(mag) + neg
    da: int = dst
    _u64_write_dec(da, dlen, mag)
    if neg != 0:
        dst[0] = 45
    return dlen


def pa_u64_to_buf(dst: ptr[u8], v: int) -> int:
    dlen = _u64_dec_digits(v)
    da: int = dst
    _u64_write_dec(da, dlen, v)
    return dlen


def _nb_is_int(v: int) -> int:
    if rt.pa_nanbox_int_tag == 0:
        return 0
    tag = (v >> 48) & 65535
    if tag == 65529:
        return 1
    return 0


def _nb_untag_int(v: int) -> int:
    u = v & 281474976710655
    if (u & 140737488355328) != 0:
        u = u | (-281474976710656)
    return u


def pa_str_from_i64(v: int) -> int:
    if _nb_is_int(v) != 0:
        v = _nb_untag_int(v)
    if v >= 0 and v < 10:
        res: int = rt.pa_char_str(48 + v)
        return res
    lim = rt.pa_str_int_cache_limit
    if lim > 0 and v > -lim and v < lim:
        res: int = rt.pa_small_int_str(v)
        return res
    neg = 1 if v < 0 else 0
    mag = (-(v + 1)) + 1 if neg != 0 else v
    ln = _u64_dec_digits(mag) + neg
    s: int = rt.str_alloc_raw(ln)
    sd = _rd64(s + 24)
    if neg == 0:
        out_b: ptr[u8] = sd
        pos = ln
        u = v
        # Fast two-digit emission to halve division iterations for multi-digit ints.
        while u >= 100:
            q = u // 100
            r2 = u - q * 100
            d1 = r2 // 10
            d0 = r2 - d1 * 10
            pos -= 2
            out_b[pos] = 48 + d1
            out_b[pos + 1] = 48 + d0
            u = q
        if u >= 10:
            d1 = u // 10
            d0 = u - d1 * 10
            pos -= 2
            out_b[pos] = 48 + d1
            out_b[pos + 1] = 48 + d0
        elif u > 0:
            pos -= 1
            out_b[pos] = 48 + u
    else:
        _u64_write_dec(sd, ln, mag)
        p: ptr[u8] = sd
        p[0] = 45
    _wr64(s, ln)
    return s


def pa_str_from_u64(v: int) -> int:
    if v >= 0 and v < 10:
        res: int = rt.pa_char_str(48 + v)
        return res
    lim = rt.pa_str_int_cache_limit
    if lim > 0 and _u64_lt(v, lim) != 0:
        res: int = rt.pa_small_int_str(v)
        return res
    ln = _u64_dec_digits(v)
    s: int = rt.str_alloc_raw(ln)
    sd = _rd64(s + 24)
    if v >= 0:
        out_b: ptr[u8] = sd
        pos = ln
        u = v
        while True:
            q = u // 10
            pos -= 1
            out_b[pos] = 48 + (u - q * 10)
            u = q
            if u == 0:
                break
    else:
        _u64_write_dec(sd, ln, v)
    _wr64(s, ln)
    return s


def pa_str_concat_i64(prefix_addr: int, v: int) -> int:
    if _nb_is_int(v) != 0:
        v = _nb_untag_int(v)
    neg = 1 if v < 0 else 0
    mag = (-(v + 1)) + 1 if neg != 0 else v
    digits = _u64_dec_digits(mag) + neg
    plen = _rd64(prefix_addr + 8)
    ppub = _rd64(prefix_addr)
    if plen > 9223372036854775807 - digits:
        rt.panic_c("string too large")
    s: int = rt.str_alloc_raw(plen + digits)
    sd = _rd64(s + 24)
    if plen == 1:
        dp: ptr[u8] = sd
        sp: ptr[u8] = _rd64(prefix_addr + 24)
        dp[0] = sp[0]
    elif plen > 0:
        rt.memcpy(sd, _rd64(prefix_addr + 24), plen)
    if neg == 0:
        out_b: ptr[u8] = sd + plen
        pos = digits
        u = v
        while u >= 100:
            q = u // 100
            r2 = u - q * 100
            d1 = r2 // 10
            d0 = r2 - d1 * 10
            pos -= 2
            out_b[pos] = 48 + d1
            out_b[pos + 1] = 48 + d0
            u = q
        if u >= 10:
            d1 = u // 10
            d0 = u - d1 * 10
            pos -= 2
            out_b[pos] = 48 + d1
            out_b[pos + 1] = 48 + d0
        else:
            pos -= 1
            out_b[pos] = 48 + u
    else:
        _u64_write_dec(sd + plen, digits, mag)
        p: ptr[u8] = sd + plen
        p[0] = 45
    _wr64(s, ppub + digits)
    return s


def pa_i64_concat_str(v: int, suffix_addr: int) -> int:
    if _nb_is_int(v) != 0:
        v = _nb_untag_int(v)
    sw: ptr[int] = suffix_addr
    spub: int = sw[0]
    slen: int = sw[1]
    if v >= 0 and v < 10 and slen == 1:
        s1: int = rt.str_alloc_raw(2)
        ow1: ptr[int] = s1
        dp1: ptr[u8] = ow1[3]
        sp1: ptr[u8] = sw[3]
        dp1[0] = 48 + v
        dp1[1] = sp1[0]
        ow1[0] = 2
        return s1
    neg = 1 if v < 0 else 0
    mag = (-(v + 1)) + 1 if neg != 0 else v
    digits = 1
    if v >= 0:
        if v >= 10000:
            # Inline threshold ladder removes division helpers for large non-negative values.
            if v < 100000:
                digits = 5
            elif v < 1000000:
                digits = 6
            elif v < 10000000:
                digits = 7
            elif v < 100000000:
                digits = 8
            elif v < 1000000000:
                digits = 9
            elif v < 10000000000:
                digits = 10
            elif v < 100000000000:
                digits = 11
            elif v < 1000000000000:
                digits = 12
            elif v < 10000000000000:
                digits = 13
            elif v < 100000000000000:
                digits = 14
            elif v < 1000000000000000:
                digits = 15
            elif v < 10000000000000000:
                digits = 16
            elif v < 100000000000000000:
                digits = 17
            elif v < 1000000000000000000:
                digits = 18
            else:
                digits = 19
        elif v >= 1000:
            digits = 4
        elif v >= 100:
            digits = 3
        elif v >= 10:
            digits = 2
    else:
        digits = _u64_dec_digits(mag) + 1
    if slen > 9223372036854775807 - digits:
        rt.panic_c("string too large")
    s: int = rt.str_alloc_raw(digits + slen)
    ow: ptr[int] = s
    sd: int = ow[3]
    if v >= 0:
        out_b: ptr[u8] = sd
        pos = digits
        u = v
        while True:
            q = u // 10
            pos -= 1
            out_b[pos] = 48 + (u - q * 10)
            u = q
            if u == 0:
                break
    else:
        _u64_write_dec(sd, digits, mag)
        p: ptr[u8] = sd
        p[0] = 45
    if slen == 1:
        dp: ptr[u8] = sd + digits
        sp: ptr[u8] = sw[3]
        dp[0] = sp[0]
    elif slen > 0:
        rt.memcpy(sd + digits, sw[3], slen)
    ow[0] = digits + spub
    return s


def _u64_base_digits(mag: int, base: int) -> int:
    n = 1
    u = mag
    while _u64_ge(u, base) != 0:
        u = _u64_div(u, base)
        n += 1
    return n


def _u64_write_base(dst_addr: int, digits: int, mag: int, base: int) -> None:
    dst: ptr[u8] = dst_addr
    pos = digits
    u = mag
    while True:
        r = _u64_rem(u, base)
        u = _u64_div(u, base)
        pos -= 1
        dst[pos] = (48 + r) if r < 10 else (87 + r)
        if u == 0:
            break


def pa_int_to_base(v: int, base: int) -> int:
    neg = 1 if v < 0 else 0
    mag = (-(v + 1)) + 1 if neg != 0 else v
    digits = _u64_base_digits(mag, base)
    k = digits + 2 + neg
    s: int = rt.str_alloc_raw(k)
    out: ptr[u8] = _rd64(s + 24)
    o = 0
    if neg != 0:
        out[o] = 45
        o += 1
    out[o] = 48
    out[o + 1] = 120 if base == 16 else (111 if base == 8 else 98)
    _u64_write_base(_rd64(s + 24) + o + 2, digits, mag, base)
    res: int = rt.str_seal_n(s, k)
    return res


def pa_uint_to_base(v: int, base: int) -> int:
    digits = _u64_base_digits(v, base)
    k = digits + 2
    s: int = rt.str_alloc_raw(k)
    out: ptr[u8] = _rd64(s + 24)
    out[0] = 48
    out[1] = 120 if base == 16 else (111 if base == 8 else 98)
    _u64_write_base(_rd64(s + 24) + 2, digits, v, base)
    res: int = rt.str_seal_n(s, k)
    return res


def pa_round_i64(v: int, ndigits: int) -> int:
    if ndigits >= 0:
        return v
    if ndigits < -19:
        return 0
    neg = 1 if v < 0 else 0
    mag = 0 - v if neg != 0 else v
    p = 1
    i = 0
    cnt = -ndigits
    while i < cnt:
        p = p * 10
        i += 1
    # Note: for ndigits == -19, p = 10^19 > 2^63 - 1 (negative in signed i64!).
    q = _u64_div(mag, p)
    r = _u64_rem(mag, p)
    half = _u64_div(p, 2)
    if _u64_lt(half, r) != 0 or (r == half and (q & 1) != 0):
        q = q + 1
    res = q * p
    if neg != 0:
        return 0 - res
    return res


def pa_float_fromhex(s_addr: int) -> float:
    if s_addr == 0:
        return 0.0
    n = _rd64(s_addr + 8)
    if n > 127:
        n = 127
    buf: ptr[u8] = rt.malloc(128)
    if n > 0:
        rt.memcpy(buf, _rd64(s_addr + 24), n)
    while n > 0:
        c: int = buf[n - 1]
        if c == 32 or c == 9:
            n -= 1
        else:
            break
    buf[n] = 0
    end_p: ptr[int] = rt.malloc(8)
    end_p[0] = 0
    v = rt.strtod(buf, end_p)
    bad = 1 if end_p[0] == 0 else 0
    if bad == 0:
        ba: int = buf
        if end_p[0] == ba:
            bad = 1
    rt.free(end_p)
    rt.free(buf)
    if bad != 0:
        rt.pa_raise_c("ValueError", "invalid hexadecimal floating-point string")
    return v


def _parse_e10(sci: ptr[u8], pos: int, ln: int) -> int:
    if pos >= ln:
        return 0
    neg = 0
    c: int = sci[pos]
    if c == 45:
        neg = 1
        pos += 1
    elif c == 43:
        pos += 1
    val = 0
    while pos < ln:
        c = sci[pos]
        if c < 48 or c > 57:
            break
        val = val * 10 + (c - 48)
        pos += 1
    if neg != 0:
        return -val
    return val


def format_double(buf: ptr[u8], n: int, v: float) -> None:
    if v != v:
        rt.snprintf_cstr(buf, n, "%s", "nan")
        return
    if v > 1.7976931348623157e308:
        rt.snprintf_cstr(buf, n, "%s", "inf")
        return
    if v < -1.7976931348623157e308:
        rt.snprintf_cstr(buf, n, "%s", "-inf")
        return
    sci: ptr[u8] = rt.malloc(64)
    prec = 1
    slen = 0
    while prec <= 17:
        slen = rt.snprintf_if(sci, 64, "%.*e", prec - 1, v)
        if rt.strtod(sci, 0) == v:
            break
        prec += 1
    si = 0
    neg = 0
    if si < slen and sci[si] == 45:
        neg = 1
        si += 1
    digits: ptr[u8] = rt.malloc(32)
    nd = 0
    while si < slen and sci[si] != 101:
        ch: int = sci[si]
        if ch >= 48 and ch <= 57:
            digits[nd] = ch
            nd += 1
        si += 1
    e10 = _parse_e10(sci, si + 1, slen) if (si < slen and sci[si] == 101) else 0
    rt.free(sci)
    while nd > 1 and digits[nd - 1] == 48:
        nd -= 1
    decpt = e10 + 1
    out: ptr[u8] = rt.malloc(64)
    k = 0
    if neg != 0:
        out[k] = 45
        k += 1
    if decpt <= -4 or decpt > 16:
        out[k] = digits[0]
        k += 1
        if nd > 1:
            out[k] = 46
            k += 1
            i = 1
            while i < nd:
                out[k] = digits[i]
                k += 1
                i += 1
        ex = (1 - decpt) if (decpt - 1 < 0) else (decpt - 1)
        out[k] = 101
        out[k + 1] = 45 if (decpt - 1 < 0) else 43
        k += 2
        if ex < 10:
            out[k] = 48
            k += 1
        oa: int = out
        wr = rt.snprintf_i64(oa + k, 64 - k, "%lld", ex)
        k += wr
    elif decpt <= 0:
        out[k] = 48
        out[k + 1] = 46
        k += 2
        z = -decpt
        i = 0
        while i < z:
            out[k] = 48
            k += 1
            i += 1
        i = 0
        while i < nd:
            out[k] = digits[i]
            k += 1
            i += 1
    elif decpt >= nd:
        i = 0
        while i < nd:
            out[k] = digits[i]
            k += 1
            i += 1
        i = nd
        while i < decpt:
            out[k] = 48
            k += 1
            i += 1
        out[k] = 46
        out[k + 1] = 48
        k += 2
    else:
        i = 0
        while i < decpt:
            out[k] = digits[i]
            k += 1
            i += 1
        out[k] = 46
        k += 1
        i = decpt
        while i < nd:
            out[k] = digits[i]
            k += 1
            i += 1
    out[k] = 0
    rt.free(digits)
    if k >= n:
        k = n - 1
    if k > 0:
        rt.memcpy(buf, out, k)
    buf[k] = 0
    rt.free(out)


def pa_str_from_f64(v: float) -> int:
    buf: ptr[u8] = rt.malloc(64)
    format_double(buf, 64, v)
    n = rt.strlen(buf)
    res: int = rt.str_new(buf, n)
    rt.free(buf)
    return res


def _raise_str_conv_err(head: str, s_addr: int) -> None:
    r: int = rt.pa_repr_str(s_addr)
    hn = rt.strlen_cstr(head)
    rlen = _rd64(r + 8)
    ts: int = rt.str_new_c("ValueError", 10)
    rt.pa_rc_inc(ts)
    rt.pa_rc_temp(ts)
    ms: int = rt.str_alloc_raw(hn + rlen)
    md = _rd64(ms + 24)
    rt.memcpy_cstr(md, head, hn)
    if rlen > 0:
        rt.memcpy(md + hn, _rd64(r + 24), rlen)
    p: ptr[u8] = md
    p[hn + rlen] = 0
    _wr64(ms + 8, hn + rlen)
    _wr64(ms, rt.str_count_cp(md, hn + rlen))
    rt.pa_rc_dec(r)
    rt.pa_rc_temp_take(ts)
    rt.pa_rc_dec(ts)
    rt.pa_raise_own(ts, ms)


def _raise_int_literal_err(s_addr: int, base: int) -> None:
    head: ptr[u8] = rt.malloc(64)
    hn = rt.snprintf_i64(head, 64, "invalid literal for int() with base %lld: ", base)
    r: int = rt.pa_repr_str(s_addr)
    rlen = _rd64(r + 8)
    ts: int = rt.str_new_c("ValueError", 10)
    rt.pa_rc_inc(ts)
    rt.pa_rc_temp(ts)
    ms: int = rt.str_alloc_raw(hn + rlen)
    md = _rd64(ms + 24)
    if hn > 0:
        rt.memcpy(md, head, hn)
    rt.free(head)
    if rlen > 0:
        rt.memcpy(md + hn, _rd64(r + 24), rlen)
    p: ptr[u8] = md
    p[hn + rlen] = 0
    _wr64(ms + 8, hn + rlen)
    _wr64(ms, rt.str_count_cp(md, hn + rlen))
    rt.pa_rc_dec(r)
    rt.pa_rc_temp_take(ts)
    rt.pa_rc_dec(ts)
    rt.pa_raise_own(ts, ms)


def pa_str_to_i64(s_addr: int, base: int) -> int:
    if base != 0 and (base < 2 or base > 36):
        rt.pa_raise_c("ValueError", "int() base must be >= 2 and <= 36")
    ln = _rd64(s_addr + 8)
    p: ptr[u8] = _rd64(s_addr + 24)
    # Fast path: pure ASCII decimal strings of 1..18 digits cannot overflow int64.
    if (base == 0 or base == 10) and ln > 0 and ln <= 18:
        fi = 0
        facc = 0
        while fi < ln:
            fc: int = p[fi]
            fd = fc - 48
            if fd < 0 or fd > 9:
                break
            facc = facc * 10 + fd
            fi += 1
        if fi == ln:
            return facc
    i = 0
    while i < ln and _is_space(p[i]) != 0:
        i += 1
    neg = 0
    if i < ln:
        c0: int = p[i]
        if c0 == 43 or c0 == 45:
            neg = 1 if c0 == 45 else 0
            i += 1
    b = 10 if base == 0 else base
    allow_us = 0
    if i + 1 < ln and p[i] == 48:
        c1: int = p[i + 1]
        pref = 0
        if c1 == 120 or c1 == 88:
            pref = 16
        elif c1 == 111 or c1 == 79:
            pref = 8
        elif c1 == 98 or c1 == 66:
            pref = 2
        if pref != 0:
            if base != 0 and base != pref:
                _raise_int_literal_err(s_addr, base)
            b = pref
            i += 2
            allow_us = 1
    acc = 0
    any_d = 0
    prev_us = 0
    lim = 9223372036854775807 if neg == 0 else (-9223372036854775807 - 1)
    qlim = _u64_div(lim, b)
    rlim = _u64_rem(lim, b)
    while i < ln:
        c: int = p[i]
        if c == 95:
            if prev_us != 0 or (any_d == 0 and allow_us == 0):
                break
            prev_us = 1
            i += 1
            continue
        d = _digit_val(c)
        if d < 0 or d >= b:
            break
        if _u64_ge(acc, qlim) != 0:
            if acc != qlim or d > rlim:
                rt.pa_raise_c("OverflowError", "int too large to convert to int64")
        acc = acc * b + d
        any_d = 1
        prev_us = 0
        allow_us = 0
        i += 1
    while i < ln and _is_space(p[i]) != 0:
        i += 1
    if any_d == 0 or prev_us != 0 or i != ln:
        _raise_int_literal_err(s_addr, base)
    if neg != 0:
        return 0 - acc
    return acc


def _sanitize_float_digits(buf: ptr[u8], ln: int) -> int:
    w = 0
    prev_digit = 0
    i = 0
    while i < ln:
        c: int = buf[i]
        if c == 95:
            if prev_digit == 0 or i + 1 >= ln:
                return -1
            nxt: int = buf[i + 1]
            if nxt < 48 or nxt > 57:
                return -1
            prev_digit = 0
            i += 1
            continue
        buf[w] = c
        w += 1
        prev_digit = 1 if (c >= 48 and c <= 57) else 0
        i += 1
    return w


def pa_str_to_f64(s_addr: int) -> float:
    ln = _rd64(s_addr + 8)
    sd = _rd64(s_addr + 24)
    buf: ptr[u8] = rt.malloc(ln + 1)
    if ln > 0:
        rt.memcpy(buf, sd, ln)
    ln2 = _sanitize_float_digits(buf, ln)
    if ln2 < 0:
        rt.free(buf)
        _raise_str_conv_err("could not convert string to float: ", s_addr)
    ln = ln2
    # Reject C11 nan(payload) forms uniformly across glibc and msvcrt (CPython rejects them).
    pi = 0
    while pi < ln:
        if buf[pi] == 40 or buf[pi] == 41:
            rt.free(buf)
            _raise_str_conv_err("could not convert string to float: ", s_addr)
        pi += 1
    buf[ln] = 0
    end_p: ptr[int] = rt.malloc(8)
    end_p[0] = 0
    v = rt.strtod(buf, end_p)
    ba: int = buf
    ep = end_p[0]
    rt.free(end_p)
    bad = 1 if (ep == 0 or ep == ba) else 0
    if bad == 0:
        cur = ep - ba
        while cur < ln:
            if _is_space(buf[cur]) == 0:
                break
            cur += 1
        if cur != ln:
            bad = 1
    rt.free(buf)
    if bad != 0:
        _raise_str_conv_err("could not convert string to float: ", s_addr)
    return v
