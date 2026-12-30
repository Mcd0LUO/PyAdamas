# Self-hosted formatting, repr, %-formatting, truthiness, and container repr print.
# Replaces bootstrap/runtime_selfhost_fmt_repr.c and
# bootstrap/runtime_selfhost_format_extra.c (zero C bridge).
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _wr8(addr: int, v: int) -> None:
    p: ptr[u8] = addr
    p[0] = v


def _u64_lt(a: int, b: int) -> int:
    sign = -9223372036854775807 - 1
    if (a ^ sign) < (b ^ sign):
        return 1
    return 0


def _u64_div(u: int, d: int) -> int:
    if u >= 0:
        return u // d
    hi = (u >> 1) & 9223372036854775807
    lo = u & 1
    return (hi // d) * 2 + (((hi % d) * 2 + lo) // d)


def _u64_rem(u: int, d: int) -> int:
    if u >= 0:
        return u % d
    hi = (u >> 1) & 9223372036854775807
    lo = u & 1
    return ((hi % d) * 2 + lo) % d


def _signbit_f64(v: float) -> int:
    fp: ptr[float] = rt.malloc(8)
    fp[0] = v
    ip: ptr[int] = fp
    bits = ip[0]
    rt.free(fp)
    return 1 if bits < 0 else 0


def _i64_to_f64(bits: int) -> float:
    ip: ptr[int] = rt.malloc(8)
    ip[0] = bits
    fp: ptr[float] = ip
    d = fp[0]
    rt.free(ip)
    return d


def _nb_is_imm(v: int) -> int:
    if ((v >> 48) & 65535) == 65530:
        return 1
    return 0


def _nb_imm_payload(v: int) -> int:
    return v & 281474976710655


def _nb_is_ptr(v: int) -> int:
    if rt.pa_nanbox_on == 0 and rt.pa_nanbox_int_tag == 0:
        return 0
    if ((v >> 48) & 65535) == 65528:
        return 1
    return 0


def _nb_untag_ptr(v: int) -> int:
    return v & 281474976710655


def _unknown_is_heap(v: int) -> int:
    if rt.pa_any_stats_on != 0:
        rt.pa_stat_unknown_is_heap = rt.pa_stat_unknown_is_heap + 1
    if _nb_is_ptr(v) != 0:
        return 1
    if rt.pa_nanbox_int_tag != 0 and v < 0:
        return 0
    if v >= 0 and v < 65536:
        return 0
    h: ptr = v - 32
    if rt.rc_index_off == 0:
        return rt.rc_index_has(h)
    return rt.pa_unknown_is_heap_slow(v)


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


# ── Format spec parser & padder ──────────────────────────────────────────────
# f: ptr[int] (10 words):
#   [0]=fill_bytes(packed 4 bytes), [1]=fill_len, [2]=align, [3]=sign,
#   [4]=type, [5]=width, [6]=prec, [7]=grouping, [8]=group_char, [9]=alternate

def _is_align_ch(c: int) -> int:
    if c == 60 or c == 62 or c == 94 or c == 61:
        return 1
    return 0


def _pf_parse(spec_addr: int, f: ptr[int], is_str: int) -> None:
    f[0] = 32
    f[1] = 1
    f[2] = 60 if is_str != 0 else 62
    f[3] = 0
    f[4] = 0
    f[5] = 0
    f[6] = -1
    f[7] = 0
    f[8] = 44
    f[9] = 0
    p_addr = _rd64(spec_addr + 24) if spec_addr != 0 else 0
    n = _rd64(spec_addr + 8) if spec_addr != 0 else 0
    i = 0
    explicit_align = 0
    fill_len = 0
    if spec_addr != 0 and i < n:
        fl_p: ptr[i32] = rt.malloc(4)
        fl_p[0] = 0
        rt.str_cp_at(spec_addr, i, fl_p)
        fill_len = fl_p[0]
        rt.free(fl_p)
        if fill_len < 1 or fill_len > 4:
            fill_len = 1
    if fill_len > 0 and i + fill_len < n and _is_align_ch(_rd8(p_addr + i + fill_len)) != 0:
        packed = 0
        k = 0
        while k < fill_len:
            packed = packed | (_rd8(p_addr + i + k) << (k * 8))
            k += 1
        f[0] = packed
        f[1] = fill_len
        f[2] = _rd8(p_addr + i + fill_len)
        explicit_align = 1
        i += fill_len + 1
    elif i < n and _is_align_ch(_rd8(p_addr + i)) != 0:
        f[2] = _rd8(p_addr + i)
        explicit_align = 1
        i += 1
    if i < n:
        sc = _rd8(p_addr + i)
        if sc == 43 or sc == 45 or sc == 32:
            f[3] = sc
            i += 1
    if i < n and _rd8(p_addr + i) == 35:
        f[9] = 1
        i += 1
    if i < n and _rd8(p_addr + i) == 48:
        f[0] = 48
        f[1] = 1
        if explicit_align == 0:
            f[2] = 61
        i += 1
    w = 0
    while i < n:
        c = _rd8(p_addr + i)
        if c < 48 or c > 57:
            break
        w = w * 10 + (c - 48)
        i += 1
    f[5] = w
    if i < n:
        gc = _rd8(p_addr + i)
        if gc == 44 or gc == 95:
            f[7] = 1
            f[8] = gc
            i += 1
    if i < n and _rd8(p_addr + i) == 46:
        i += 1
        pr = 0
        while i < n:
            c = _rd8(p_addr + i)
            if c < 48 or c > 57:
                break
            pr = pr * 10 + (c - 48)
            i += 1
        f[6] = pr
    if i < n:
        f[4] = _rd8(p_addr + i)
        i += 1
    if i != n:
        rt.pa_raise_c("ValueError", "Invalid format specifier")


def _emit_fill(dst_addr: int, count: int, packed: int, flen: int) -> int:
    q = dst_addr
    i = 0
    while i < count:
        k = 0
        while k < flen:
            _wr8(q + k, (packed >> (k * 8)) & 255)
            k += 1
        q += flen
        i += 1
    return q


def _emit_prefix(dst_addr: int, pk: int) -> int:
    if pk == 0:
        return dst_addr
    _wr8(dst_addr, 48)
    if pk == 1:
        _wr8(dst_addr + 1, 98)
    elif pk == 2:
        _wr8(dst_addr + 1, 111)
    elif pk == 3:
        _wr8(dst_addr + 1, 120)
    else:
        _wr8(dst_addr + 1, 88)
    return dst_addr + 2


def _pf_pad_parts(sign_ch: int, prefix_kind: int, body_addr: int,
                  body_bytes: int, body_units: int, f: ptr[int]) -> int:
    sl = 1 if sign_ch != 0 else 0
    pl = 2 if prefix_kind != 0 else 0
    total_units = sl + pl + body_units
    flen = f[1] if f[1] > 0 else 1
    packed = f[0]
    width = f[5]
    pad = (width - total_units) if width > total_units else 0
    align = f[2]
    out_a: int = rt.malloc(sl + pl + body_bytes + pad * flen + 1)
    q = out_a
    if pad == 0 or align == 60:
        if sl != 0:
            _wr8(q, sign_ch)
            q += 1
        q = _emit_prefix(q, prefix_kind)
        if body_bytes > 0:
            rt.memcpy(q, body_addr, body_bytes)
            q += body_bytes
        q = _emit_fill(q, pad, packed, flen)
    elif align == 62:
        q = _emit_fill(q, pad, packed, flen)
        if sl != 0:
            _wr8(q, sign_ch)
            q += 1
        q = _emit_prefix(q, prefix_kind)
        if body_bytes > 0:
            rt.memcpy(q, body_addr, body_bytes)
            q += body_bytes
    elif align == 94:
        left = pad // 2
        right = pad - left
        q = _emit_fill(q, left, packed, flen)
        if sl != 0:
            _wr8(q, sign_ch)
            q += 1
        q = _emit_prefix(q, prefix_kind)
        if body_bytes > 0:
            rt.memcpy(q, body_addr, body_bytes)
            q += body_bytes
        q = _emit_fill(q, right, packed, flen)
    else:
        if sl != 0:
            _wr8(q, sign_ch)
            q += 1
        q = _emit_prefix(q, prefix_kind)
        q = _emit_fill(q, pad, packed, flen)
        if body_bytes > 0:
            rt.memcpy(q, body_addr, body_bytes)
            q += body_bytes
    _wr8(q, 0)
    res: int = rt.str_new(out_a, q - out_a)
    rt.free(out_a)
    return res


def _fmt_uint_buf(v: int, base: int, upper: int, out: ptr[u8]) -> int:
    tmp: ptr[u8] = rt.malloc(72)
    n = 0
    if v == 0:
        tmp[0] = 48
        n = 1
    else:
        u = v
        while u != 0:
            r = _u64_rem(u, base)
            u = _u64_div(u, base)
            if r < 10:
                tmp[n] = 48 + r
            else:
                tmp[n] = (55 if upper != 0 else 87) + r
            n += 1
    i = 0
    while i < n:
        out[i] = tmp[n - 1 - i]
        i += 1
    out[n] = 0
    rt.free(tmp)
    return n


def _fmt_group_write(src: ptr[u8], n: int, sep: int, gsz: int, out: ptr[u8]) -> int:
    j = 0
    i = 0
    while i < n:
        left = n - i
        out[j] = src[i]
        j += 1
        if left > 1 and gsz > 0 and ((left - 1) % gsz) == 0:
            out[j] = sep
            j += 1
        i += 1
    out[j] = 0
    return j


def _fmt_group_float(body: ptr[u8], blen: int, sep: int) -> int:
    end = blen
    i = 0
    while i < blen:
        c: int = body[i]
        if c == 101 or c == 69:
            end = i
            break
        i += 1
    if end == 0:
        return blen
    b0: int = body[0]
    if b0 < 48 or b0 > 57:
        return blen
    dot = end
    i = 0
    while i < end:
        if body[i] == 46:
            dot = i
            break
        i += 1
    if dot <= 3:
        return blen
    tmp: ptr[u8] = rt.malloc(256)
    j = 0
    i = 0
    while i < dot:
        if i > 0 and ((dot - i) % 3) == 0:
            if j + 1 >= 256:
                rt.free(tmp)
                return blen
            tmp[j] = sep
            j += 1
        if j + 1 >= 256:
            rt.free(tmp)
            return blen
        tmp[j] = body[i]
        j += 1
        i += 1
    i = dot
    while i < blen:
        if j + 1 >= 256:
            rt.free(tmp)
            return blen
        tmp[j] = body[i]
        j += 1
        i += 1
    tmp[j] = 0
    rt.memcpy(body, tmp, j + 1)
    rt.free(tmp)
    return j


def _fmt_int_mag(mag: int, sign_ch: int, f: ptr[int]) -> int:
    ftype = f[4]
    base = 10
    upper = 0
    pk = 0
    if ftype == 98:
        base = 2
    elif ftype == 111:
        base = 8
    elif ftype == 120:
        base = 16
    elif ftype == 88:
        base = 16
        upper = 1
    if f[7] != 0 and base != 10 and f[8] != 95:
        rt.pa_raise_c("ValueError", "Cannot specify ',' with 'x', 'X', 'o' or 'b'.")
    if f[9] != 0:
        if ftype == 98:
            pk = 1
        elif ftype == 111:
            pk = 2
        elif ftype == 120:
            pk = 3
        elif ftype == 88:
            pk = 4
    body: ptr[u8] = rt.malloc(160)
    blen = _fmt_uint_buf(mag, base, upper, body)
    if f[7] != 0:
        tmp: ptr[u8] = rt.malloc(160)
        gsz = 3 if base == 10 else 4
        blen = _fmt_group_write(body, blen, f[8], gsz, tmp)
        rt.memcpy(body, tmp, blen + 1)
        rt.free(tmp)
    ba: int = body
    res = _pf_pad_parts(sign_ch, pk, ba, blen, blen, f)
    rt.free(body)
    return res


def _is_plain_d(spec_addr: int) -> int:
    if spec_addr == 0:
        return 1
    n = _rd64(spec_addr + 8)
    if n == 0:
        return 1
    if n == 1 and _rd8(_rd64(spec_addr + 24)) == 100:
        return 1
    return 0


def _is_float_type(t: int) -> int:
    if t == 102 or t == 70 or t == 101 or t == 69 or t == 103 or t == 71 or t == 37:
        return 1
    return 0


def _is_int_type(t: int) -> int:
    if t == 0 or t == 100 or t == 98 or t == 111 or t == 120 or t == 88 or t == 110:
        return 1
    return 0


# ── Public exports ───────────────────────────────────────────────────────────

def pa_fmt_i64(v: int, spec_addr: int) -> int:
    if _is_plain_d(spec_addr) != 0:
        res: int = rt.pa_str_from_i64(v)
        return res
    f: ptr[int] = rt.calloc(10, 8)
    _pf_parse(spec_addr, f, 0)
    ft = f[4]
    if _is_float_type(ft) != 0:
        rt.free(f)
        return pa_fmt_f64(float(v), spec_addr)
    if _is_int_type(ft) == 0:
        rt.free(f)
        rt.pa_raise_c("ValueError", "Invalid format specifier for int")
    if f[6] >= 0:
        rt.free(f)
        rt.pa_raise_c("ValueError", "Precision not allowed in integer format specifier")
    sign_ch = 0
    mag = v
    if v < 0:
        sign_ch = 45
        mag = (-(v + 1)) + 1
    elif f[3] == 43 or f[3] == 32:
        sign_ch = f[3]
    res = _fmt_int_mag(mag, sign_ch, f)
    rt.free(f)
    return res


def pa_fmt_u64(v: int, spec_addr: int) -> int:
    if _is_plain_d(spec_addr) != 0:
        res: int = rt.pa_str_from_u64(v)
        return res
    f: ptr[int] = rt.calloc(10, 8)
    _pf_parse(spec_addr, f, 0)
    ft = f[4]
    if _is_float_type(ft) != 0:
        rt.free(f)
        dv = float(v) if v >= 0 else float((v >> 1) & 9223372036854775807) * 2.0 + float(v & 1)
        return pa_fmt_f64(dv, spec_addr)
    if _is_int_type(ft) == 0:
        rt.free(f)
        rt.pa_raise_c("ValueError", "Invalid format specifier for int")
    if f[6] >= 0:
        rt.free(f)
        rt.pa_raise_c("ValueError", "Precision not allowed in integer format specifier")
    sign_ch = f[3] if (f[3] == 43 or f[3] == 32) else 0
    res = _fmt_int_mag(v, sign_ch, f)
    rt.free(f)
    return res


def pa_fmt_bool(v: int, spec_addr: int) -> int:
    f: ptr[int] = rt.calloc(10, 8)
    _pf_parse(spec_addr, f, 0)
    ft = f[4]
    if ft != 0 and ft != 115 and _is_int_type(ft) == 0 and _is_float_type(ft) == 0:
        rt.free(f)
        rt.pa_raise_c("ValueError", "Invalid format specifier for bool")
    if ft != 0 and ft != 115:
        rt.free(f)
        return pa_fmt_i64(1 if v != 0 else 0, spec_addr)
    if f[2] == 62:
        f[2] = 60
    body: ptr[u8] = rt.malloc(8)
    blen = 4 if v != 0 else 5
    if v != 0:
        body[0] = 84
        body[1] = 114
        body[2] = 117
        body[3] = 101
    else:
        body[0] = 70
        body[1] = 97
        body[2] = 108
        body[3] = 115
        body[4] = 101
    body[blen] = 0
    ba: int = body
    res = _pf_pad_parts(0, 0, ba, blen, blen, f)
    rt.free(body)
    rt.free(f)
    return res


def pa_big_fmt(v: int, spec_addr: int) -> int:
    f: ptr[int] = rt.calloc(10, 8)
    _pf_parse(spec_addr, f, 0)
    ft = f[4]
    if _is_int_type(ft) == 0:
        rt.free(f)
        rt.pa_raise_c("ValueError", "Invalid format specifier for int")
    if f[6] >= 0:
        rt.free(f)
        rt.pa_raise_c("ValueError", "Precision not allowed in integer format specifier")
    radix = 1 if (ft == 98 or ft == 111 or ft == 120 or ft == 88) else 0
    if f[7] != 0 and (ft == 110 or (radix != 0 and f[8] == 44)):
        rt.free(f)
        rt.pa_raise_c("ValueError", "Invalid grouping for integer format specifier")
    sign_ch = 0
    nd_p: ptr[i32] = v
    nd: int = nd_p[0]
    if nd < 0:
        sign_ch = 45
    elif f[3] == 43 or f[3] == 32:
        sign_ch = f[3]
    base = 2 if ft == 98 else (8 if ft == 111 else (16 if (ft == 120 or ft == 88) else 10))
    mag = rt.pa_big_abs(v)
    _gc_pin(mag)
    ds: int = 0
    if base == 10:
        ds = rt.pa_big_str(mag)
    else:
        ds = rt.pa_big_to_base(mag, base)
    _gc_unpin(mag)
    rt.pa_rc_dec(mag)
    d = _rd64(ds + 24)
    dn = _rd64(ds + 8)
    if base != 10 and dn >= 2 and _rd8(d) == 48:
        d += 2
        dn -= 2
    body0: ptr[u8] = rt.malloc(dn + 1)
    if dn > 0:
        rt.memcpy(body0, d, dn)
    body0[dn] = 0
    rt.pa_rc_dec(ds)
    if ft == 88:
        i = 0
        while i < dn:
            c: int = body0[i]
            if c >= 97 and c <= 122:
                body0[i] = c - 32
            i += 1
    body_a: int = body0
    blen = dn
    grp_a = 0
    if f[7] != 0:
        gsz = 3 if base == 10 else 4
        grp: ptr[u8] = rt.malloc(dn + dn // gsz + 2)
        blen = _fmt_group_write(body0, dn, f[8], gsz, grp)
        grp_a = grp
        body_a = grp_a
    pk = 0
    if f[9] != 0:
        if ft == 98:
            pk = 1
        elif ft == 111:
            pk = 2
        elif ft == 120:
            pk = 3
        elif ft == 88:
            pk = 4
    res = _pf_pad_parts(sign_ch, pk, body_a, blen, blen, f)
    if grp_a != 0:
        rt.free(grp_a)
    rt.free(body0)
    rt.free(f)
    return res


def pa_fmt_f64(v: float, spec_addr: int) -> int:
    f: ptr[int] = rt.calloc(10, 8)
    _pf_parse(spec_addr, f, 0)
    ft = f[4]
    if ft != 0 and _is_float_type(ft) == 0:
        rt.free(f)
        rt.pa_raise_c("ValueError", "Invalid format specifier for float")
    sign_ch = 0
    mag = v
    if v != v:
        mag = rt.fabs(v)
        if f[3] == 43 or f[3] == 32:
            sign_ch = f[3]
    elif _signbit_f64(v) != 0:
        sign_ch = 45
        mag = -v
    elif f[3] == 43 or f[3] == 32:
        sign_ch = f[3]
    if ft == 37:
        mag = mag * 100.0
    body: ptr[u8] = rt.malloc(256)
    prec = f[6]
    iprec = 6 if prec < 0 else prec
    if ft != 0 or prec >= 0:
        cfmt: ptr[u8] = rt.malloc(16)
        k = 0
        cfmt[k] = 37
        k += 1
        if f[9] != 0:
            cfmt[k] = 35
            k += 1
        cfmt[k] = 46
        cfmt[k + 1] = 42
        k += 2
        if ft == 102 or ft == 37:
            cfmt[k] = 102
        elif ft == 70:
            cfmt[k] = 70
        elif ft != 0:
            cfmt[k] = ft
        else:
            cfmt[k] = 103
        cfmt[k + 1] = 0
        rt.snprintf_pif(body, 256, cfmt, iprec if ft != 0 else prec, mag)
        rt.free(cfmt)
    else:
        rt.format_double(body, 256, mag)
        if f[9] != 0:
            bl = rt.strlen(body)
            has_dot = 0
            e_pos = bl
            i = 0
            while i < bl:
                c: int = body[i]
                if c == 46:
                    has_dot = 1
                    break
                if (c == 101 or c == 69) and e_pos == bl:
                    e_pos = i
                i += 1
            if has_dot == 0 and bl + 1 < 256:
                i = bl
                while i >= e_pos:
                    body[i + 1] = body[i]
                    i -= 1
                body[e_pos] = 46
    blen = rt.strlen(body)
    if f[7] != 0:
        blen = _fmt_group_float(body, blen, f[8])
    if ft == 37 and blen + 2 < 256:
        body[blen] = 37
        body[blen + 1] = 0
        blen += 1
    ba: int = body
    res = _pf_pad_parts(sign_ch, 0, ba, blen, blen, f)
    rt.free(body)
    rt.free(f)
    return res


def pa_fmt_str(v_addr: int, spec_addr: int) -> int:
    f: ptr[int] = rt.calloc(10, 8)
    _pf_parse(spec_addr, f, 1)
    ft = f[4]
    if ft != 0 and ft != 115:
        rt.free(f)
        rt.pa_raise_c("ValueError", "Invalid format specifier for str")
    units = _rd64(v_addr) if v_addr != 0 else 0
    n = _rd64(v_addr + 8) if v_addr != 0 else 0
    if v_addr != 0 and units < 0:
        units = rt.str_count_cp(_rd64(v_addr + 24), n)
    prec = f[6]
    if prec >= 0 and units > prec:
        units = prec
        n = rt.str_cp_to_byte(v_addr, units)
    ba = _rd64(v_addr + 24) if v_addr != 0 else 0
    res = _pf_pad_parts(0, 0, ba, n, units, f)
    rt.free(f)
    return res


def pa_fmt_complex(v_addr: int, spec_addr: int) -> int:
    f: ptr[int] = rt.calloc(10, 8)
    _pf_parse(spec_addr, f, 1)
    cs: int = rt.pa_complex_str(v_addr)
    _gc_pin(cs)
    clen = _rd64(cs + 8)
    res = _pf_pad_parts(0, 0, _rd64(cs + 24), clen, clen, f)
    _gc_unpin(cs)
    rt.pa_rc_dec(cs)
    rt.free(f)
    return res


def pa_repr_str(v_addr: int) -> int:
    n = _rd64(v_addr + 8)
    data: ptr[u8] = _rd64(v_addr + 24)
    has_single = 0
    has_double = 0
    cap = n * 2 + 3
    i = 0
    while i < n:
        c: int = data[i]
        if c < 32 or c == 127:
            cap += 2
        if c == 39:
            has_single = 1
        elif c == 34:
            has_double = 1
        i += 1
    quote = 34 if (has_single != 0 and has_double == 0) else 39
    out: ptr[u8] = rt.malloc(cap)
    j = 0
    out[j] = quote
    j += 1
    i = 0
    while i < n:
        c = data[i]
        if c == 92 or c == quote:
            out[j] = 92
            out[j + 1] = c
            j += 2
        elif c == 10:
            out[j] = 92
            out[j + 1] = 110
            j += 2
        elif c == 9:
            out[j] = 92
            out[j + 1] = 116
            j += 2
        elif c == 13:
            out[j] = 92
            out[j + 1] = 114
            j += 2
        elif c < 32 or c == 127 or (c == 194 and i + 1 < n and data[i + 1] >= 128 and data[i + 1] <= 159):
            if c == 194:
                i += 1
                c = data[i]
            hi = (c >> 4) & 15
            lo = c & 15
            out[j] = 92
            out[j + 1] = 120
            out[j + 2] = hi + (48 if hi < 10 else 87)
            out[j + 3] = lo + (48 if lo < 10 else 87)
            j += 4
        elif c == 226 and i + 2 < n and data[i + 1] == 128 and (data[i + 2] == 168 or data[i + 2] == 169):
            out[j] = 92
            out[j + 1] = 117
            out[j + 2] = 50
            out[j + 3] = 48
            out[j + 4] = 50
            out[j + 5] = 56 if data[i + 2] == 168 else 57
            j += 6
            i += 2
        else:
            out[j] = c
            j += 1
        i += 1
    out[j] = quote
    j += 1
    res: int = rt.str_new(out, j)
    rt.free(out)
    return res


# ── %-formatting ─────────────────────────────────────────────────────────────

def _pb_append(pb: ptr[int], src_addr: int, n: int) -> None:
    if pb[1] + n + 1 > pb[2]:
        ncap = pb[2] * 2 if pb[2] != 0 else 64
        while ncap < pb[1] + n + 1:
            ncap = ncap * 2
        np: int = rt.realloc(pb[0], ncap)
        if np == 0:
            rt.panic_c("out of memory")
        pb[0] = np
        pb[2] = ncap
    if n > 0:
        rt.memcpy(pb[0] + pb[1], src_addr, n)
    ln = pb[1] + n
    pb[1] = ln
    _wr8(pb[0] + ln, 0)


def _pb_ch(pb: ptr[int], ch: int) -> None:
    if pb[1] + 2 > pb[2]:
        ncap = pb[2] * 2 if pb[2] != 0 else 64
        while ncap < pb[1] + 2:
            ncap = ncap * 2
        np: int = rt.realloc(pb[0], ncap)
        if np == 0:
            rt.panic_c("out of memory")
        pb[0] = np
        pb[2] = ncap
    ln = pb[1]
    _wr8(pb[0] + ln, ch)
    _wr8(pb[0] + ln + 1, 0)
    pb[1] = ln + 1


def _pct_fmt_int(conv: int, mag: int, sign_ch: int, left: int, zero: int,
                 width: int, prec: int) -> int:
    digits: ptr[u8] = rt.malloc(80)
    base = 16 if (conv == 120 or conv == 88) else (8 if conv == 111 else 10)
    upper = 1 if conv == 88 else 0
    dlen = _fmt_uint_buf(mag, base, upper, digits)
    ndig = prec if prec > dlen else dlen
    total = ndig + (1 if sign_ch != 0 else 0)
    pad = (width - total) if width > total else 0
    buf_a: int = rt.malloc(total + pad + 1)
    buf: ptr[u8] = buf_a
    k = 0
    if left != 0:
        if sign_ch != 0:
            buf[k] = sign_ch
            k += 1
        i = ndig - dlen
        while i > 0:
            buf[k] = 48
            k += 1
            i -= 1
        rt.memcpy(buf_a + k, digits, dlen)
        k += dlen
        i = 0
        while i < pad:
            buf[k] = 32
            k += 1
            i += 1
    elif zero != 0:
        if sign_ch != 0:
            buf[k] = sign_ch
            k += 1
        i = 0
        while i < pad + (ndig - dlen):
            buf[k] = 48
            k += 1
            i += 1
        rt.memcpy(buf_a + k, digits, dlen)
        k += dlen
    else:
        i = 0
        while i < pad:
            buf[k] = 32
            k += 1
            i += 1
        if sign_ch != 0:
            buf[k] = sign_ch
            k += 1
        i = ndig - dlen
        while i > 0:
            buf[k] = 48
            k += 1
            i -= 1
        rt.memcpy(buf_a + k, digits, dlen)
        k += dlen
    rt.free(digits)
    res: int = rt.str_new(buf, k)
    rt.free(buf)
    return res


def _pct_fmt_with(spec_addr: int, slen: int, raw: int, dv: float, s_addr: int, kind: int) -> int:
    sp: ptr[int] = rt.malloc(32)
    sp[0] = slen
    sp[1] = slen
    sp[2] = 0
    sp[3] = spec_addr
    sa: int = sp
    res = 0
    if kind == 105:
        res = pa_fmt_i64(raw, sa)
    elif kind == 117:
        res = pa_fmt_u64(raw, sa)
    elif kind == 102:
        res = pa_fmt_f64(dv, sa)
    elif kind == 115:
        res = pa_fmt_str(s_addr, sa)
    rt.free(sa)
    return res


def _pct_big_int(raw: int, spec: ptr[u8], si: int, conv: int) -> int:
    n = si if si < 76 else 76
    buf: ptr[u8] = rt.malloc(80)
    if n > 0:
        rt.memcpy(buf, spec, n)
    buf[n] = conv
    sp: int = rt.str_new(buf, n + 1)
    rt.free(buf)
    r = pa_big_fmt(raw, sp)
    rt.pa_rc_dec(sp)
    return r


def _pct_alt_join(conv: int, piece: int, width: int, zero: int, left: int) -> int:
    pd = _rd64(piece + 24)
    plen = _rd64(piece + 8)
    i = 0
    sign_ch = 0
    if i < plen:
        c0 = _rd8(pd + i)
        if c0 == 45 or c0 == 43 or c0 == 32:
            sign_ch = c0
            i += 1
    while i < plen and _rd8(pd + i) == 32:
        i += 1
    dstart = i
    while zero != 0 and dstart < plen - 1 and _rd8(pd + dstart) == 48:
        dstart += 1
    dend = plen
    while zero == 0 and dend > dstart and _rd8(pd + dend - 1) == 32:
        dend -= 1
    dlen = (dend - dstart) if dend > dstart else 0
    total = (1 if sign_ch != 0 else 0) + 2 + dlen
    pad = (width - total) if width > total else 0
    buf_a: int = rt.malloc(total + pad + 1)
    buf: ptr[u8] = buf_a
    p1 = 120 if conv == 120 else (88 if conv == 88 else 111)
    o = 0
    if zero != 0:
        if sign_ch != 0:
            buf[o] = sign_ch
            o += 1
        buf[o] = 48
        buf[o + 1] = p1
        o += 2
        k = 0
        while k < pad:
            buf[o] = 48
            o += 1
            k += 1
        if dlen > 0:
            rt.memcpy(buf_a + o, pd + dstart, dlen)
            o += dlen
    elif left != 0:
        if sign_ch != 0:
            buf[o] = sign_ch
            o += 1
        buf[o] = 48
        buf[o + 1] = p1
        o += 2
        if dlen > 0:
            rt.memcpy(buf_a + o, pd + dstart, dlen)
            o += dlen
        k = 0
        while k < pad:
            buf[o] = 32
            o += 1
            k += 1
    else:
        k = 0
        while k < pad:
            buf[o] = 32
            o += 1
            k += 1
        if sign_ch != 0:
            buf[o] = sign_ch
            o += 1
        buf[o] = 48
        buf[o + 1] = p1
        o += 2
        if dlen > 0:
            rt.memcpy(buf_a + o, pd + dstart, dlen)
            o += dlen
    res: int = rt.str_new(buf, o)
    rt.free(buf)
    return res


def pa_percent_format(pat_addr: int, args_addr: int, desc_addr: int, is_bytes: int) -> int:
    if pat_addr == 0:
        e: int = rt.str_new_c("", 0)
        return e
    if args_addr == 0:
        args_addr = rt.pa_list_new(0, 0)
    pb: ptr[int] = rt.calloc(3, 8)
    p_addr = _rd64(pat_addr + 24)
    n = _rd64(pat_addr + 8)
    alen = _rd64(args_addr)
    adata: ptr[int] = _rd64(args_addr + 16)
    dd = _rd64(desc_addr + 24) if desc_addr != 0 else 0
    dlen = _rd64(desc_addr + 8) if desc_addr != 0 else 0
    spec: ptr[u8] = rt.malloc(64)
    spec_a: int = spec
    ai = 0
    i = 0
    while i < n:
        ch = _rd8(p_addr + i)
        if ch != 37:
            _pb_ch(pb, ch)
            i += 1
            continue
        i += 1
        if i >= n:
            rt.pa_raise_c("ValueError", "incomplete format")
        if _rd8(p_addr + i) == 37:
            _pb_ch(pb, 37)
            i += 1
            continue
        left = 0
        zero = 0
        plus = 0
        space = 0
        alt = 0
        while i < n:
            c = _rd8(p_addr + i)
            if c == 45:
                left = 1
            elif c == 48:
                zero = 1
            elif c == 43:
                plus = 1
            elif c == 32:
                space = 1
            elif c == 35:
                alt = 1
            else:
                break
            i += 1
        width = 0
        while i < n:
            c = _rd8(p_addr + i)
            if c < 48 or c > 57:
                break
            width = width * 10 + (c - 48)
            i += 1
        prec = -1
        if i < n and _rd8(p_addr + i) == 46:
            i += 1
            prec = 0
            while i < n:
                c = _rd8(p_addr + i)
                if c < 48 or c > 57:
                    break
                prec = prec * 10 + (c - 48)
                i += 1
        if i >= n:
            rt.pa_raise_c("ValueError", "incomplete format")
        conv = _rd8(p_addr + i)
        if ai >= alen:
            rt.pa_raise_c("TypeError", "not enough arguments for format string")
        dt = _rd8(dd + ai) if (desc_addr != 0 and ai < dlen) else 120
        raw = adata[ai]
        ai += 1
        dv = 0.0
        if dt == 105 or dt == 98:
            dv = float(raw)
        elif dt == 102:
            dv = _i64_to_f64(raw)
        si = 0
        if left != 0:
            spec[si] = 60
            si += 1
        elif (conv == 115 or conv == 114) and width > 0:
            spec[si] = 62
            si += 1
        if plus != 0:
            spec[si] = 43
            si += 1
        elif space != 0:
            spec[si] = 32
            si += 1
        numeric = 1 if (conv != 115 and conv != 114 and conv != 99) else 0
        if zero != 0 and numeric != 0:
            spec[si] = 48
            si += 1
        if width > 0:
            si += rt.snprintf_i64(spec_a + si, 64 - si, "%lld", width)
        if prec >= 0 and (conv == 115 or conv == 114 or _is_float_type(conv) != 0):
            si += rt.snprintf_i64(spec_a + si, 64 - si, ".%lld", prec)
        piece = 0
        tmp = 0
        tmp_owned = 0
        if conv == 100 or conv == 105 or conv == 117 or conv == 110:
            if dt == 66:
                piece = _pct_big_int(raw, spec, si, 100)
            elif prec >= 0:
                mag = 0
                sign_ch = 0
                if dt == 117:
                    mag = raw
                elif dt == 105 or dt == 98 or dt == 102:
                    iv = int(dv) if dt == 102 else raw
                    if iv < 0:
                        sign_ch = 45
                        mag = 0 - iv
                    else:
                        mag = iv
                        if plus != 0:
                            sign_ch = 43
                        elif space != 0:
                            sign_ch = 32
                else:
                    rt.pa_raise_c("TypeError", "%d format: a number is required")
                piece = _pct_fmt_int(100, mag, sign_ch, left, zero, width, prec)
            else:
                spec[si] = 100
                if dt == 117:
                    piece = _pct_fmt_with(spec_a, si + 1, raw, 0.0, 0, 117)
                elif dt == 105 or dt == 98:
                    piece = _pct_fmt_with(spec_a, si + 1, raw, 0.0, 0, 105)
                elif dt == 102:
                    piece = _pct_fmt_with(spec_a, si + 1, int(dv), 0.0, 0, 105)
                else:
                    rt.pa_raise_c("TypeError", "%d format: a number is required")
        elif conv == 120 or conv == 88 or conv == 111:
            if dt == 66:
                piece = _pct_big_int(raw, spec, si, conv)
            elif dt != 105 and dt != 98 and dt != 117:
                rt.pa_raise_c("TypeError", "%x format: an integer is required")
            elif prec >= 0:
                mag = 0
                sign_ch = 0
                if dt == 117:
                    mag = raw
                elif raw < 0:
                    sign_ch = 45
                    mag = 0 - raw
                else:
                    mag = raw
                    if plus != 0:
                        sign_ch = 43
                    elif space != 0:
                        sign_ch = 32
                piece = _pct_fmt_int(conv, mag, sign_ch, left, zero, width, prec)
            else:
                spec[si] = conv
                piece = _pct_fmt_with(spec_a, si + 1, raw, 0.0, 0, 117 if dt == 117 else 105)
        elif conv == 102 or conv == 70 or conv == 101 or conv == 69 or conv == 103 or conv == 71:
            if dt != 102 and dt != 105 and dt != 98 and dt != 117:
                rt.pa_raise_c("TypeError", "%f format: a number is required")
            spec[si] = conv
            piece = _pct_fmt_with(spec_a, si + 1, 0, dv, 0, 102)
        elif conv == 99:
            spec[si] = 115
            if dt == 105 or dt == 98:
                if raw < 0 or raw > 255:
                    rt.pa_raise_c("ValueError", "%c requires a character code in range(256)")
                cb: ptr[u8] = rt.malloc(1)
                cb[0] = raw
                ts_c: int = rt.str_new(cb, 1)
                tmp = ts_c
                rt.free(cb)
                tmp_owned = 1
            elif dt == 115:
                tmp = raw
                if tmp == 0 or _rd64(tmp + 8) != 1:
                    rt.pa_raise_c("ValueError", "%c requires a single character")
            else:
                rt.pa_raise_c("TypeError", "%c requires an int or a single character")
            _gc_pin(tmp)
            piece = _pct_fmt_with(spec_a, si + 1, 0, 0.0, tmp, 115)
            _gc_unpin(tmp)
        elif conv == 115 or conv == 114:
            spec[si] = 115
            sv = 0
            if dt == 115:
                sv = raw
                if conv == 114:
                    tmp = pa_repr_str(sv)
                    sv = tmp
                    tmp_owned = 1
            elif dt == 66:
                tv: int = rt.pa_big_str(raw)
                tmp = tv
                sv = tmp
                tmp_owned = 1
            elif dt == 105:
                tv: int = rt.pa_str_from_i64(raw)
                tmp = tv
                sv = tmp
                tmp_owned = 1
            elif dt == 98:
                tv: int = rt.pa_str_from_bool(raw)
                tmp = tv
                sv = tmp
                tmp_owned = 1
            elif dt == 110:
                tv: int = rt.pa_str_from_none()
                tmp = tv
                sv = tmp
                tmp_owned = 1
            elif dt == 102:
                tv: int = rt.pa_str_from_f64(dv)
                tmp = tv
                sv = tmp
                tmp_owned = 1
            elif dt == 120 or dt == 117:
                if conv == 114:
                    tv: int = rt.pa_repr_any(raw)
                    tmp = tv
                else:
                    tv: int = rt.pa_str_any(raw)
                    tmp = tv
                sv = tmp
                tmp_owned = 1
            else:
                rt.pa_raise_c("TypeError", "unsupported format argument type")
            _gc_pin(tmp)
            piece = _pct_fmt_with(spec_a, si + 1, 0, 0.0, sv, 115)
            _gc_unpin(tmp)
        else:
            rt.pa_raise_c("ValueError", "unsupported format character")
        if piece == 0:
            rt.pa_raise_c("ValueError", "format failed")
        if alt != 0 and (conv == 120 or conv == 88 or conv == 111):
            joined = _pct_alt_join(conv, piece, width, zero, left)
            rt.pa_rc_dec(piece)
            piece = joined
        _pb_append(pb, _rd64(piece + 24), _rd64(piece + 8))
        rt.pa_rc_dec(piece)
        if tmp_owned != 0 and tmp != 0 and tmp != piece:
            rt.pa_rc_dec(tmp)
        i += 1
    rt.free(spec)
    if ai < alen:
        rt.pa_raise_c("TypeError", "not all arguments converted during string formatting")
    res = 0
    if pb[0] != 0:
        res = rt.str_new(pb[0], pb[1])
    else:
        res = rt.str_new_c("", pb[1])
    if pb[0] != 0:
        rt.free(pb[0])
    rt.free(pb)
    return res


def pa_truth_unknown(v: int) -> int:
    if v == 0 or rt.pa_any_is_none(v) != 0:
        return 0
    if _nb_is_imm(v) != 0:
        return 1 if _nb_imm_payload(v) == 2 else 0
    if _unknown_is_heap(v) == 0:
        return 1
    if _nb_is_ptr(v) != 0:
        v = _nb_untag_ptr(v)
    kind = _rd8(v - 32 + 24)
    if kind == 0:
        return 1 if _rd64(v + 8) > 0 else 0
    if kind == 1 or kind == 4:
        return 1 if _rd64(v) > 0 else 0
    if kind == 10:
        return 0
    if kind == 11 or kind == 40:
        return 1 if _rd64(v) != 0 else 0
    if kind == 9:
        return rt.pa_big_truth(v)
    if kind == 8:
        fp: ptr[float] = v
        return 1 if fp[0] != 0.0 else 0
    if kind == 5:
        return rt.pa_instance_truth(v)
    return 1


def pa_print_any_repr(v: int) -> None:
    if rt.pa_nanbox_on != 0:
        v = rt.pa_nanbox_print_prep(v)
        if v == 0:
            return
    if _unknown_is_heap(v) != 0:
        kind = _rd8(v - 32 + 24)
        if kind == 0:
            r = pa_repr_str(v)
            rt.pa_print_str(r)
            rt.pa_rc_dec(r)
            return
        if kind == 9:
            rt.pa_print_any(v)
            return
        if kind == 8 or kind == 1 or kind == 4:
            rt.pa_print_cpy_value(v)
            return
        if kind == 40:
            rt.pa_print_i64(_rd64(v))
            return
        if kind == 10:
            rt.pa_print_str(rt.pa_str_none())
            return
        if kind == 11:
            if _rd64(v) != 0:
                rt.pa_print_str(rt.pa_str_true())
            else:
                rt.pa_print_str(rt.pa_str_false())
            return
        if kind == 5:
            s: int = rt.pa_instance_str(v, 1)
            if s == 0:
                s = rt.pa_instance_default_str(v)
            rt.pa_print_str(s)
            rt.pa_rc_dec(s)
            return
    rt.pa_print_i64(v)
