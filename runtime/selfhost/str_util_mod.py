# Non-leaf self-hosted string/bytes/codec utility module replacing:
#   bootstrap/runtime_selfhost_str_repr_bytes.c
#   bootstrap/runtime_selfhost_str_codec_finish.c
#   bootstrap/runtime_selfhost_str_list_misc.c
#   bootstrap/runtime_selfhost_str_numconv_extra.c
cimport rt_abi as rt


# ── pa_repr_bytes ────────────────────────────────────────────────────────────
def _bytes_repr_quote(src: ptr[u8], n: int) -> int:
    has_single = 0
    has_double = 0
    i = 0
    while i < n:
        c: int = src[i]
        if c == 39:
            has_single = 1
        elif c == 34:
            has_double = 1
        i += 1
    if has_single != 0 and has_double == 0:
        return 34
    return 39


def _bytes_repr_write(src: ptr[u8], n: int, quote: int, out: ptr[u8], cap: int) -> int:
    write = 1 if cap > 0 else 0
    pos = 0
    if write != 0 and pos < cap:
        out[pos] = 98
    pos += 1
    if write != 0 and pos < cap:
        out[pos] = quote
    pos += 1
    i = 0
    while i < n:
        c: int = src[i]
        if c == 92 or c == quote or c == 9 or c == 10 or c == 13:
            if write != 0 and pos + 1 < cap:
                out[pos] = 92
                if c == 92:
                    out[pos + 1] = 92
                elif c == quote:
                    out[pos + 1] = quote
                elif c == 9:
                    out[pos + 1] = 116
                elif c == 10:
                    out[pos + 1] = 110
                else:
                    out[pos + 1] = 114
            pos += 2
        elif c >= 32 and c < 127:
            if write != 0 and pos < cap:
                out[pos] = c
            pos += 1
        else:
            if write != 0 and pos + 3 < cap:
                out[pos] = 92
                out[pos + 1] = 120
                hi = (c >> 4) & 15
                lo = c & 15
                out[pos + 2] = (48 + hi) if hi < 10 else (87 + hi)
                out[pos + 3] = (48 + lo) if lo < 10 else (87 + lo)
            pos += 4
        i += 1
    if write != 0 and pos < cap:
        out[pos] = quote
    pos += 1
    return pos


def pa_repr_bytes(s_ptr: ptr) -> ptr[PaStr]:
    s: ptr[PaStr] = s_ptr
    src: ptr[u8] = s.data
    n = s.len
    q = _bytes_repr_quote(src, n)
    dummy: ptr[u8] = rt.malloc(1)
    need = _bytes_repr_write(src, n, q, dummy, 0)
    rt.free(dummy)
    out = rt.str_alloc_raw(need)
    _bytes_repr_write(src, n, q, out.data, need)
    return rt.str_seal_n(out, need)


# ── pa_str_encode / pa_codec_arg_str ─────────────────────────────────────────
def pa_str_encode(s: ptr[PaStr]) -> ptr[PaStr]:
    if s == 0:
        return rt.str_new_bytes_c("", 0)
    if s.pub == s.len:
        rt.pa_rc_inc(s)
        return s
    return rt.str_new_bytes(s.data, s.len)


def _nanbox_is_ptr(v: int) -> int:
    if rt.pa_nanbox_on == 0 and rt.pa_nanbox_int_tag == 0:
        return 0
    vu: u64 = v
    return 1 if ((vu >> 48) & 65535) == 65528 else 0


def _codec_arg_tname_id(tc: int, is_str: int, is_none: int, any_type: int) -> int:
    if is_str != 0 or tc == 1:
        return 0
    if is_none != 0 or tc == 6:
        return 1
    if tc == 7:
        return 2
    if tc == 2 or tc == 3:
        return 3
    if tc == 4 or tc == 5:
        return 4
    if tc == 8:
        return 5
    if tc == 9:
        return 6
    if tc == 10:
        return 7
    if tc == 11:
        return 8
    if tc == 12:
        return 9
    if tc == 0:
        if any_type == 1:
            return 2
        if any_type == 2:
            return 3
        if any_type == 3:
            return 4
        if any_type == 4:
            return 0
        if any_type == 5:
            return 5
        if any_type == 6:
            return 6
        if any_type == 7:
            return 7
        if any_type == 8:
            return 8
        if any_type == 9:
            return 9
    return 10


def _type_name_cstr(tid: int) -> str:
    if tid == 0:
        return "str"
    if tid == 1:
        return "None"
    if tid == 2:
        return "bool"
    if tid == 3:
        return "int"
    if tid == 4:
        return "float"
    if tid == 5:
        return "bytes"
    if tid == 6:
        return "list"
    if tid == 7:
        return "dict"
    if tid == 8:
        return "tuple"
    if tid == 9:
        return "set"
    return "object"


def pa_codec_arg_str(v: int, tc: int, which: int, fn_kind: int) -> ptr[PaStr]:
    if tc == 1:
        sp: ptr[PaStr] = v
        return sp
    is_str = 0
    if tc == 0:
        is_str = rt.pa_any_is_str(v)
        if is_str != 0:
            w = v
            if _nanbox_is_ptr(w) != 0:
                wu: u64 = w
                w = wu & 281474976710655
            sp2: ptr[PaStr] = w
            return sp2
    is_none = 0
    any_type = 0
    if tc == 0:
        is_none = 1 if (v == 0 or rt.pa_any_is_none(v) != 0) else 0
        if is_none == 0:
            any_type = rt.pa_any_type(v, 0)
    tid = _codec_arg_tname_id(tc, is_str, is_none, any_type)
    buf: ptr[u8] = rt.malloc(160)
    fname = "decode" if fn_kind == 0 else ("encode" if fn_kind == 1 else "bytes")
    aname = "encoding" if which == 0 else "errors"
    tname = _type_name_cstr(tid)
    rt.snprintf_cstr(buf, 160, "%s() argument '", fname)
    # Build message safely via snprintf
    l1 = rt.strlen(buf)
    ba: int = buf
    rt.snprintf_cc(ba + l1, 160 - l1, "%s' must be str, not %s", aname, tname)
    rt.pa_raise_c_ptr("TypeError", buf)
    return 0


# ── pa_find_bytes / pa_str_partition / pa_zip_star_strict ────────────────────
def _find_bytes_fwd(base: ptr[u8], n: int, pat: ptr[u8], m: int, start: int) -> int:
    if m <= 0:
        return start if start <= n else -1
    if start < 0:
        start = 0
    last = n - m
    if start > last:
        return -1
    first = pat[0]
    i = start
    while i <= last:
        if base[i] == first:
            j = 1
            while j < m:
                if base[i + j] != pat[j]:
                    break
                j += 1
            if j == m:
                return i
        i += 1
    return -1


def _find_bytes_rev(base: ptr[u8], n: int, pat: ptr[u8], m: int) -> int:
    if m <= 0:
        return n
    if m > n:
        return -1
    first = pat[0]
    i = n - m
    while i >= 0:
        if base[i] == first:
            j = 1
            while j < m:
                if base[i + j] != pat[j]:
                    break
                j += 1
            if j == m:
                return i
        i -= 1
    return -1


def pa_find_bytes(base: ptr[u8], n: int, pat: ptr[u8], m: int, from_idx: int) -> int:
    if m <= 0:
        return from_idx if from_idx <= n else -1
    if from_idx < 0:
        from_idx = 0
    last = n - m
    if from_idx > last:
        return -1
    if m == 1:
        baddr1: int = base
        p01: int = pat[0]
        hit1 = rt.memchr(baddr1 + from_idx, p01, n - from_idx)
        if hit1 == 0:
            return -1
        haddr1: int = hit1
        return haddr1 - baddr1
    if m >= 256 or (n - from_idx) >= 64:
        baddr: int = base
        p0: int = pat[0]
        first = rt.memchr(baddr + from_idx, p0, last - from_idx + 1)
        if first == 0:
            return -1
        faddr: int = first
        hit = rt.memmem(first, n - (faddr - baddr), pat, m)
        if hit == 0:
            return -1
        haddr: int = hit
        return haddr - baddr
    return _find_bytes_fwd(base, n, pat, m, from_idx)


def pa_str_partition(s: ptr[PaStr], sep: ptr[PaStr], from_right: int) -> ptr[PaList]:
    if sep == 0 or sep.len == 0:
        rt.pa_raise_c("ValueError", "empty separator")
    sdata: ptr[u8] = s.data
    saddr: int = sdata
    at = 0
    if from_right != 0:
        at = _find_bytes_rev(sdata, s.len, sep.data, sep.len)
    else:
        at = pa_find_bytes(sdata, s.len, sep.data, sep.len, 0)
    a: ptr[PaStr] = 0
    b: ptr[PaStr] = 0
    c: ptr[PaStr] = 0
    if at < 0:
        if from_right != 0:
            a = rt.str_new_c("", 0)
            b = rt.str_new_c("", 0)
            rt.pa_rc_inc(s)
            c = s
        else:
            rt.pa_rc_inc(s)
            a = s
            b = rt.str_new_c("", 0)
            c = rt.str_new_c("", 0)
    else:
        a = rt.str_new(sdata, at)
        rt.pa_rc_inc(sep)
        b = sep
        c = rt.str_new(saddr + at + sep.len, s.len - at - sep.len)
    ai: int = a
    bi: int = b
    ci: int = c
    out: ptr[PaList] = rt.pa_tuple_new_filled(3, 1, ai, bi, ci, 0)
    return out


def _zip_strict_fail(argi: int, ncur: int, n0: int) -> None:
    rel: ptr[u8] = rt.malloc(64)
    msg: ptr[u8] = rt.malloc(256)
    if argi == 2:
        rt.snprintf(rel, 64, "argument 1")
    else:
        rt.snprintf_i64(rel, 64, "arguments 1-%lld", argi - 1)
    word = "shorter" if ncur < n0 else "longer"
    rt.snprintf_ics(msg, 256, "zip() argument %lld is %s than %s", argi, word, rel)
    rt.free(rel)
    rt.pa_raise_c_ptr("ValueError", msg)


def pa_zip_star_strict(rows: ptr[PaList], strict: int) -> ptr[PaList]:
    lists = rt.pa_list_new(rows.len, 1)
    rt.pa_rc_inc(lists)
    rt.pa_rc_temp(lists)
    rdata: ptr[int] = rows.data
    i = 0
    while i < rows.len:
        sub = rt.pa_any_as_list(rdata[i])
        rt.pa_rc_inc(sub)
        si: int = sub
        rt.pa_list_append(lists, si, 1)
        rt.pa_rc_dec(sub)
        i += 1
    if strict != 0 and lists.len >= 2:
        k = lists.len
        ldata: ptr[int] = lists.data
        base_l: ptr[PaList] = ldata[0]
        n0 = base_l.len if base_l != 0 else 0
        bad = 0
        ncur = 0
        i = 1
        while i < k:
            cur: ptr[PaList] = ldata[i]
            clen = cur.len if cur != 0 else 0
            if clen != n0:
                bad = i + 1
                ncur = clen
                break
            i += 1
        if bad > 0:
            rt.pa_rc_temp_take(lists)
            rt.pa_rc_dec(lists)
            _zip_strict_fail(bad, ncur, n0)
            return 0
    out = rt.pa_zipn_list(lists)
    rt.pa_rc_temp_take(lists)
    rt.pa_rc_dec(lists)
    return out


# ── pa_str_from_bool / pa_str_from_none / pa_float_hex / pa_round_f64 ────────
def _signbit(x: float) -> int:
    if x < 0.0:
        return 1
    if x == 0.0:
        return 1 if (1.0 / x) < 0.0 else 0
    return 0


def _isfinite(x: float) -> int:
    return 1 if x <= 1.7976931348623157e308 and x >= -1.7976931348623157e308 else 0


def _isinf(x: float) -> int:
    return 1 if x > 1.7976931348623157e308 or x < -1.7976931348623157e308 else 0


def pa_str_from_bool(v: int) -> ptr[PaStr]:
    return rt.pa_str_true() if v != 0 else rt.pa_str_false()


def pa_str_from_none() -> ptr[PaStr]:
    return rt.pa_str_none()


def pa_float_hex(x: float) -> ptr[PaStr]:
    if x == 0.0:
        if _signbit(x) != 0:
            return rt.str_new_c("-0x0.0p+0", 9)
        return rt.str_new_c("0x0.0p+0", 8)
    buf: ptr[u8] = rt.malloc(64)
    out: ptr[u8] = rt.malloc(96)
    mant: ptr[u8] = rt.malloc(40)
    ipart: ptr[u8] = rt.malloc(40)
    pad: ptr[u8] = rt.malloc(16)
    rt.snprintf_f64(buf, 64, "%a", x)
    p = 0
    o = 0
    if buf[p] == 45:
        out[o] = 45
        o += 1
        p += 1
    mi = 0
    while buf[p] != 0 and buf[p] != 112:
        mant[mi] = buf[p]
        mi += 1
        p += 1
    mant[mi] = 0
    exp = 0
    if buf[p] == 112:
        p += 1
        eneg = 0
        if buf[p] == 43:
            p += 1
        elif buf[p] == 45:
            eneg = 1
            p += 1
        while buf[p] >= 48 and buf[p] <= 57:
            exp = exp * 10 + (buf[p] - 48)
            p += 1
        if eneg != 0:
            exp = -exp
    dot = -1
    i = 0
    while i < mi:
        if mant[i] == 46:
            dot = i
            break
        i += 1
    fn = 0
    maddr: int = mant
    frac_off = 0
    if dot >= 0:
        il = dot if dot < 39 else 39
        rt.memcpy(ipart, mant, il)
        ipart[il] = 0
        frac_off = dot + 1
        fn = mi - dot - 1
    else:
        il = mi if mi < 39 else 39
        rt.memcpy(ipart, mant, il)
        ipart[il] = 0
    # Copy frac and right-pad with '0' to 13 hex digits (matching rt_float_hex_pad).
    i = 0
    while i < fn and i < 13:
        pad[i] = mant[frac_off + i]
        i += 1
    while i < 13:
        pad[i] = 48
        i += 1
    pad[i] = 0
    oaddr: int = out
    rt.snprintf_ssi(oaddr + o, 96 - o, "%s.%sp%+d", ipart, pad, exp)
    s = rt.str_new(out, rt.strlen(out))
    rt.free(pad)
    rt.free(ipart)
    rt.free(mant)
    rt.free(out)
    rt.free(buf)
    return s


def _round_dec_write(src: ptr[u8], n: int, cut: int, frac_nz: int, out: ptr[u8], cap: int) -> int:
    # Exact match for rt_round_dec_write in runtime/selfhost/str_numconv_extra.py.
    if cut >= n + 1:
        i = 0
        while i < n and i < cap:
            out[i] = src[i + 1]
            i += 1
        return i
    i = 0
    while i < cut and i < cap:
        out[i] = src[i]
        i += 1
    digit: int = src[cut]
    bump = 0
    if digit > 53:
        bump = 1
    elif digit == 53:
        tail = frac_nz
        j = cut + 1
        while j <= n and tail == 0:
            if src[j] != 48:
                tail = 1
            j += 1
        if tail != 0 or ((src[cut - 1] - 48) & 1) != 0:
            bump = 1
    if bump != 0:
        k = cut - 1
        while k >= 0:
            if out[k] < 57:
                out[k] = out[k] + 1
                break
            out[k] = 48
            k -= 1
    pos = cut
    zeros = n + 1 - cut
    z = 0
    while z < zeros and pos < cap:
        out[pos] = 48
        pos += 1
        z += 1
    return pos


def pa_round_f64(x: float, ndigits: int) -> float:
    if _isfinite(x) == 0 or x == 0.0 or ndigits > 323:
        return x
    if ndigits < -308:
        return rt.copysign(0.0, x)
    if ndigits == 0:
        return rt.nearbyint(x)
    buf: ptr[u8] = rt.malloc(640)
    if ndigits > 0:
        rt.snprintf_if(buf, 640, "%.*f", ndigits, x)
        res = rt.strtod(buf, 0)
        rt.free(buf)
        return res
    whole_p: ptr[float] = rt.malloc(8)
    fraction = rt.modf(rt.fabs(x), whole_p)
    whole = whole_p[0]
    rt.free(whole_p)
    buf[0] = 48
    baddr: int = buf
    n = rt.snprintf_f64(baddr + 1, 639, "%.0f", whole)
    cut = n + ndigits + 1
    if cut <= 0:
        rt.free(buf)
        return rt.copysign(0.0, x)
    rounded: ptr[u8] = rt.malloc(640)
    fnz = 1 if fraction != 0.0 else 0
    rlen = _round_dec_write(buf, n, cut, fnz, rounded, 639)
    rounded[rlen] = 0
    result = rt.strtod(rounded, 0)
    rt.free(rounded)
    rt.free(buf)
    if _isinf(result) != 0:
        rt.pa_raise_c("OverflowError", "rounded value too large to represent")
    return rt.copysign(result, x)
