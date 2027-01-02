# Self-hosted bytes methods, repetition, base64, hex, and int/bytes conversion.
#
# Replaces bootstrap/runtime_selfhost_stdlib_bytes.c and the bytes entry points
# of bootstrap/runtime_selfhost_text.c (except pa_list_repeat, which remains
# owned by the list cluster until Phase 4 Wave D).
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


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


def _is_space(c: int) -> int:
    if c == 32 or c == 9 or c == 10 or c == 13 or c == 11 or c == 12:
        return 1
    return 0


def _ascii_lower(c: int) -> int:
    if c >= 65 and c <= 90:
        return c + 32
    return c


def _ascii_upper(c: int) -> int:
    if c >= 97 and c <= 122:
        return c - 32
    return c


def _ascii_alpha(c: int) -> int:
    if (c >= 97 and c <= 122) or (c >= 65 and c <= 90):
        return 1
    return 0


def _output(n: int) -> int:
    s: int = rt.str_alloc_raw(n)
    rt.pa_rc_temp(s)
    return s


def _publish(s: int, count: int) -> int:
    rt.str_seal_n(s, count)
    rt.pa_rc_temp_take(s)
    return s


def _slice_bounds(length: int, start: int, stop: int, step: int, out_a: int) -> None:
    has_start = 1 if start != (-9223372036854775807 - 1) else 0
    has_stop = 1 if stop != (-9223372036854775807 - 1) else 0
    has_step = 1 if step != (-9223372036854775807 - 1) else 0
    if has_step == 0:
        step = 1
    if step == 0:
        rt.pa_raise_c("ValueError", "slice step cannot be zero")
    if step > 0:
        if has_start == 0:
            start = 0
        else:
            if start < 0:
                start += length
            if start < 0:
                start = 0
            if start > length:
                start = length
        if has_stop == 0:
            stop = length
        else:
            if stop < 0:
                stop += length
            if stop < 0:
                stop = 0
            if stop > length:
                stop = length
    else:
        if has_start == 0:
            start = length - 1
        else:
            if start < 0:
                start += length
            if start < 0:
                start = -1
            if start >= length:
                start = length - 1
        if has_stop == 0:
            stop = -1
        else:
            if stop < 0:
                stop += length
            if stop < 0:
                stop = -1
            if stop >= length:
                stop = length - 1
    _wr64(out_a, start)
    _wr64(out_a + 8, stop)
    _wr64(out_a + 16, step)


def _slice_count(lo: int, hi: int, stride: int) -> int:
    span = (hi - lo) if stride > 0 else (lo - hi)
    if span <= 0:
        return 0
    ast = stride if stride > 0 else -stride
    return 1 + (span - 1) // ast


def _repeat_copy(dst_a: int, src_a: int, length: int, n: int) -> None:
    total = length * n
    if n == 0 or length == 0:
        return
    if length == 1:
        rt.memset(dst_a, _rd8(src_a), total)
        return
    rt.memcpy(dst_a, src_a, length)
    filled = length
    while filled < total:
        chunk = filled if filled <= total - filled else total - filled
        rt.memcpy(dst_a + filled, dst_a, chunk)
        filled += chunk


def _find_bytes(hay_a: int, hlen: int, needle_a: int, nlen: int, start: int) -> int:
    if start < 0:
        start = 0
    if nlen == 0:
        if start <= hlen:
            return start
        return -1
    if start > hlen or nlen > hlen - start:
        return -1
    if nlen == 1:
        found: int = rt.memchr(hay_a + start, _rd8(needle_a), hlen - start)
        if found == 0:
            return -1
        return found - hay_a
    found = rt.memmem(hay_a + start, hlen - start, needle_a, nlen)
    if found == 0:
        return -1
    return found - hay_a


def _rfind_bytes(hay_a: int, start: int, end: int, needle_a: int, nlen: int) -> int:
    if nlen == 0:
        if end >= start:
            return end
        return -1
    i = end - nlen
    while i >= start:
        if rt.memcmp(hay_a + i, needle_a, nlen) == 0:
            return i
        i -= 1
    return -1


def _char_in_set(c: int, set_a: int) -> int:
    slen = _rd64(set_a + 8)
    sdata = _rd64(set_a + 24)
    i = 0
    while i < slen:
        if _rd8(sdata + i) == c:
            return 1
        i += 1
    return 0


def _push_bytes(out_a: int, data_a: int, n: int) -> None:
    item: int = rt.str_new_bytes(data_a, n)
    rt.pa_list_append(out_a, item, 1)


def _bm_split_space(s_a: int) -> int:
    slen = _rd64(s_a + 8)
    sdata = _rd64(s_a + 24)
    count = 0
    i = 0
    while i < slen:
        while i < slen and _is_space(_rd8(sdata + i)) != 0:
            i += 1
        if i >= slen:
            break
        count += 1
        while i < slen and _is_space(_rd8(sdata + i)) == 0:
            i += 1
    out: int = rt.pa_list_new(count, 1)
    _gc_pin(out)
    i = 0
    while i < slen:
        while i < slen and _is_space(_rd8(sdata + i)) != 0:
            i += 1
        if i >= slen:
            break
        b = i
        while i < slen and _is_space(_rd8(sdata + i)) == 0:
            i += 1
        _push_bytes(out, sdata + b, i - b)
    _gc_unpin(out)
    return out


def _bm_split(s_a: int, sep_a: int, maxsplit: int) -> int:
    seplen = _rd64(sep_a + 8)
    if seplen == 0:
        rt.pa_raise_c("ValueError", "empty separator")
    slen = _rd64(s_a + 8)
    sdata = _rd64(s_a + 24)
    sepdata = _rd64(sep_a + 24)
    out: int = rt.pa_list_new(8, 1)
    _gc_pin(out)
    i = 0
    done = 0
    while i <= slen:
        if maxsplit >= 0 and done >= maxsplit:
            break
        j = _find_bytes(sdata, slen, sepdata, seplen, i)
        if j < 0:
            break
        _push_bytes(out, sdata + i, j - i)
        i = j + seplen
        done += 1
    _push_bytes(out, sdata + i, slen - i)
    _gc_unpin(out)
    return out


def _bm_join(s_a: int, parts_a: int) -> int:
    plen = _rd64(parts_a)
    slen = _rd64(s_a + 8)
    if plen == 1 and slen == 0:
        pdata = _rd64(parts_a + 16)
        only = _rd64(pdata)
        rt.pa_rc_inc(only)
        return only
    pdata = _rd64(parts_a + 16)
    total = 0
    i = 0
    while i < plen:
        part = _rd64(pdata + i * 8)
        total += _rd64(part + 8)
        i += 1
    if plen > 1:
        total += slen * (plen - 1)
    out = _output(total)
    od = _rd64(out + 24)
    sd = _rd64(s_a + 24)
    pos = 0
    i = 0
    while i < plen:
        if i > 0 and slen > 0:
            rt.memcpy(od + pos, sd, slen)
            pos += slen
        part = _rd64(pdata + i * 8)
        pn = _rd64(part + 8)
        if pn > 0:
            rt.memcpy(od + pos, _rd64(part + 24), pn)
            pos += pn
        i += 1
    return _publish(out, pos)


def _bm_replace(s_a: int, old_a: int, new_a: int, count: int) -> int:
    slen = _rd64(s_a + 8)
    olen = _rd64(old_a + 8)
    nlen = _rd64(new_a + 8)
    sdata = _rd64(s_a + 24)
    odata = _rd64(old_a + 24)
    ndata = _rd64(new_a + 24)
    hits = 0
    if olen == 0:
        hits = slen + 1
        if count >= 0 and hits > count:
            hits = count
    elif count != 0:
        i = 0
        while i + olen <= slen:
            j = _find_bytes(sdata, slen, odata, olen, i)
            if j < 0:
                break
            hits += 1
            if count >= 0 and hits >= count:
                break
            i = j + olen
    if olen == 0:
        newlen = slen + hits * nlen
    else:
        newlen = slen + hits * (nlen - olen)
    out = _output(newlen)
    p = _rd64(out + 24)
    pos = 0
    used = 0
    if olen == 0:
        k = 0
        while k <= slen:
            if used < hits:
                if nlen > 0:
                    rt.memcpy(p + pos, ndata, nlen)
                    pos += nlen
                used += 1
            if k < slen:
                _wr8(p + pos, _rd8(sdata + k))
                pos += 1
            k += 1
    else:
        i = 0
        while i < slen:
            if used >= hits or i + olen > slen:
                rt.memcpy(p + pos, sdata + i, slen - i)
                pos += slen - i
                break
            j = _find_bytes(sdata, slen, odata, olen, i)
            if j < 0:
                rt.memcpy(p + pos, sdata + i, slen - i)
                pos += slen - i
                break
            if j > i:
                rt.memcpy(p + pos, sdata + i, j - i)
                pos += j - i
                i = j
            if nlen > 0:
                rt.memcpy(p + pos, ndata, nlen)
                pos += nlen
            i += olen
            used += 1
    return _publish(out, pos)


def _bm_splitlines(s_a: int, keepends: int) -> int:
    slen = _rd64(s_a + 8)
    sdata = _rd64(s_a + 24)
    out: int = rt.pa_list_new(4, 1)
    _gc_pin(out)
    start = 0
    while start < slen:
        end = start
        w = 0
        while end < slen:
            c = _rd8(sdata + end)
            if c == 10:
                w = 1
                break
            if c == 13:
                w = 2 if (end + 1 < slen and _rd8(sdata + end + 1) == 10) else 1
                break
            end += 1
        n = end - start + (w if keepends != 0 else 0)
        _push_bytes(out, sdata + start, n)
        start = end + w
    _gc_unpin(out)
    return out


def _bm_affix_any(s_a: int, cands_a: int, is_end: int) -> int:
    if cands_a == 0:
        return 0
    slen = _rd64(s_a + 8)
    sdata = _rd64(s_a + 24)
    clen = _rd64(cands_a)
    cdata = _rd64(cands_a + 16)
    i = 0
    while i < clen:
        aff = _rd64(cdata + i * 8)
        if aff != 0:
            alen = _rd64(aff + 8)
            if alen == 0:
                return 1
            if alen <= slen:
                at = (slen - alen) if is_end != 0 else 0
                if rt.memcmp(sdata + at, _rd64(aff + 24), alen) == 0:
                    return 1
        i += 1
    return 0


def _b64val(c: int) -> int:
    if c >= 65 and c <= 90:
        return c - 65
    if c >= 97 and c <= 122:
        return c - 97 + 26
    if c >= 48 and c <= 57:
        return c - 48 + 52
    if c == 43 or c == 45:
        return 62
    if c == 47 or c == 95:
        return 63
    return -1


def _b64ch(idx: int, urlsafe: int) -> int:
    if idx < 26:
        return 65 + idx
    if idx < 52:
        return 97 + (idx - 26)
    if idx < 62:
        return 48 + (idx - 52)
    if idx == 62:
        return 45 if urlsafe != 0 else 43
    return 95 if urlsafe != 0 else 47


def _hex_digit(c: int) -> int:
    if c >= 48 and c <= 57:
        return c - 48
    if c >= 97 and c <= 102:
        return c - 87
    if c >= 65 and c <= 70:
        return c - 55
    return -1


# ── Public exports ───────────────────────────────────────────────────────────

def pa_bytes_concat(a_addr: int, b_addr: int) -> int:
    al = _rd64(a_addr + 8)
    bl = _rd64(b_addr + 8)
    if al < 0 or bl < 0 or bl > 9223372036854775807 - al:
        rt.panic_c("string too large")
    n = al + bl
    out = _output(n)
    p = _rd64(out + 24)
    if al > 0:
        rt.memcpy(p, _rd64(a_addr + 24), al)
    if bl > 0:
        rt.memcpy(p + al, _rd64(b_addr + 24), bl)
    return _publish(out, n)


def pa_bytes_slice(s_addr: int, start: int, stop: int, step: int) -> int:
    slen = _rd64(s_addr + 8)
    none_mark = -9223372036854775807 - 1
    st = 1 if step == none_mark else step
    if st == 0:
        rt.pa_raise_c("ValueError", "slice step cannot be zero")
    lo = start
    hi = stop
    if st > 0:
        if lo == none_mark:
            lo = 0
        else:
            if lo < 0:
                lo += slen
            if lo < 0:
                lo = 0
            elif lo > slen:
                lo = slen
        if hi == none_mark:
            hi = slen
        else:
            if hi < 0:
                hi += slen
            if hi < 0:
                hi = 0
            elif hi > slen:
                hi = slen
    else:
        if lo == none_mark:
            lo = slen - 1
        else:
            if lo < 0:
                lo += slen
            if lo < 0:
                lo = -1
            elif lo >= slen:
                lo = slen - 1
        if hi == none_mark:
            hi = -1
        else:
            if hi < 0:
                hi += slen
            if hi < 0:
                hi = -1
            elif hi >= slen:
                hi = slen - 1
    count = (hi - lo) if st == 1 and hi > lo else (0 if st == 1 else _slice_count(lo, hi, st))
    if st == 1 and lo == 0 and hi == slen:
        rt.pa_rc_inc(s_addr)
        return s_addr
    if st == 1 and hi == slen:
        view: int = rt.pa_str_suffix_view(s_addr, lo, count)
        if view != 0:
            return view
    out = _output(count)
    od = _rd64(out + 24)
    sd = _rd64(s_addr + 24)
    if st == 1:
        if count > 0:
            rt.memcpy(od, sd + lo, count)
        return _publish(out, count)
    j = 0
    i = lo
    if st > 0:
        while i < hi:
            _wr8(od + j, _rd8(sd + i))
            j += 1
            i += st
    else:
        while i > hi:
            _wr8(od + j, _rd8(sd + i))
            j += 1
            i += st
    return _publish(out, count)


def pa_bytes_hex(s_addr: int) -> int:
    if s_addr == 0:
        res: int = rt.str_new_c("", 0)
        return res
    slen = _rd64(s_addr + 8)
    if slen < 0 or slen > 9223372036854775807 // 2:
        rt.panic_c("string too large")
    n = slen * 2
    out = _output(n)
    sd = _rd64(s_addr + 24)
    od = _rd64(out + 24)
    i = 0
    while i < slen:
        c = _rd8(sd + i)
        hi = (c >> 4) & 15
        lo = c & 15
        _wr8(od + i * 2, (48 + hi) if hi < 10 else (87 + hi))
        _wr8(od + i * 2 + 1, (48 + lo) if lo < 10 else (87 + lo))
        i += 1
    return _publish(out, n)


def pa_bytes_fromhex(s_addr: int) -> int:
    if s_addr == 0:
        res: int = rt.str_new_bytes_c("", 0)
        return res
    slen = _rd64(s_addr + 8)
    sd = _rd64(s_addr + 24)
    cap = slen // 2 + 1
    buf_a: int = rt.malloc(cap + 1)
    o = 0
    hi = -1
    i = 0
    while i < slen:
        c = _rd8(sd + i)
        if c == 32 or c == 9 or c == 10 or c == 13:
            i += 1
            continue
        d = _hex_digit(c)
        if d < 0:
            rt.free(buf_a)
            rt.pa_raise_c("ValueError", "non-hexadecimal number found in bytes.fromhex()")
        if hi < 0:
            hi = d
        else:
            _wr8(buf_a + o, (hi << 4) | d)
            o += 1
            hi = -1
        i += 1
    if hi >= 0:
        rt.free(buf_a)
        rt.pa_raise_c("ValueError", "non-hexadecimal number found in bytes.fromhex()")
    res = rt.str_new_bytes(buf_a, o)
    rt.free(buf_a)
    return res


def pa_int_from_bytes_signed(s_addr: int, little: int, signed: int) -> int:
    if s_addr == 0:
        return 0
    n = _rd64(s_addr + 8)
    if n <= 0:
        return 0
    sd = _rd64(s_addr + 24)
    take = n if n < 8 else 8
    u = 0
    i = 0
    while i < take:
        if little != 0:
            b = _rd8(sd + i)
        else:
            b = _rd8(sd + n - 1 - i)
        u = u | (b << (8 * i))
        i += 1
    if signed != 0 and take < 8:
        if little != 0:
            sb = _rd8(sd + n - 1)
        else:
            sb = _rd8(sd)
        if (sb & 128) != 0:
            u = u - (1 << (8 * take))
    return u


def pa_int_from_bytes(s_addr: int, little: int) -> int:
    return pa_int_from_bytes_signed(s_addr, little, 0)


def pa_int_to_bytes(v: int, n: int, little: int, signed: int) -> int:
    if n < 0:
        rt.pa_raise_c("ValueError", "length argument must be non-negative")
    if n > 4096:
        rt.pa_raise_c("OverflowError", "int.to_bytes: length too large")
    if signed == 0:
        if v < 0:
            rt.pa_raise_c("OverflowError", "can't convert negative int to unsigned")
        if n < 8 and (v >> (8 * n)) != 0:
            rt.pa_raise_c("OverflowError", "int too big to convert")
    elif n < 8:
        lim = 1 << (8 * n - 1)
        if v < -lim or v >= lim:
            rt.pa_raise_c("OverflowError", "int too big to convert")
    hi = 255 if (signed != 0 and v < 0) else 0
    out = _output(n)
    od = _rd64(out + 24)
    i = 0
    while i < n:
        pos = i if little != 0 else (n - 1 - i)
        if i < 8:
            byte = (v >> (8 * i)) & 255
        else:
            byte = hi
        _wr8(od + pos, byte)
        i += 1
    return _publish(out, n)


def pa_str_repeat(s_addr: int, n: int) -> int:
    slen = _rd64(s_addr + 8) if s_addr != 0 else 0
    spub = _rd64(s_addr) if s_addr != 0 else 0
    if n <= 0 or slen == 0:
        res: int = rt.str_new_c("", 0)
        return res
    if slen > 9223372036854775807 // n:
        rt.panic_c("string repeat: result too large")
    total = slen * n
    out = _output(total)
    _repeat_copy(_rd64(out + 24), _rd64(s_addr + 24), slen, n)
    return _publish(out, spub * n)


def pa_bytes_repeat(s_addr: int, n: int) -> int:
    slen = _rd64(s_addr + 8) if s_addr != 0 else 0
    if n <= 0 or slen == 0:
        res: int = rt.str_new_bytes_c("", 0)
        return res
    if slen > 9223372036854775807 // n:
        rt.panic_c("string repeat: result too large")
    total = slen * n
    out = _output(total)
    _repeat_copy(_rd64(out + 24), _rd64(s_addr + 24), slen, n)
    return _publish(out, total)


def pa_b64encode(data_addr: int, urlsafe: int) -> int:
    n = _rd64(data_addr + 8) if data_addr != 0 else 0
    sd = _rd64(data_addr + 24) if data_addr != 0 else 0
    rem = n % 3
    need = (n // 3) * 4 + (4 if rem != 0 else 0)
    out = _output(need)
    od = _rd64(out + 24)
    i = 0
    oi = 0
    while i + 2 < n:
        v = (_rd8(sd + i) << 16) | (_rd8(sd + i + 1) << 8) | _rd8(sd + i + 2)
        _wr8(od + oi, _b64ch((v >> 18) & 63, urlsafe))
        _wr8(od + oi + 1, _b64ch((v >> 12) & 63, urlsafe))
        _wr8(od + oi + 2, _b64ch((v >> 6) & 63, urlsafe))
        _wr8(od + oi + 3, _b64ch(v & 63, urlsafe))
        i += 3
        oi += 4
    if rem == 1:
        v = _rd8(sd + i) << 16
        _wr8(od + oi, _b64ch((v >> 18) & 63, urlsafe))
        _wr8(od + oi + 1, _b64ch((v >> 12) & 63, urlsafe))
        _wr8(od + oi + 2, 61)
        _wr8(od + oi + 3, 61)
        oi += 4
    elif rem == 2:
        v = (_rd8(sd + i) << 16) | (_rd8(sd + i + 1) << 8)
        _wr8(od + oi, _b64ch((v >> 18) & 63, urlsafe))
        _wr8(od + oi + 1, _b64ch((v >> 12) & 63, urlsafe))
        _wr8(od + oi + 2, _b64ch((v >> 6) & 63, urlsafe))
        _wr8(od + oi + 3, 61)
        oi += 4
    return _publish(out, oi)


def pa_b64decode(data_addr: int) -> int:
    n = _rd64(data_addr + 8) if data_addr != 0 else 0
    sd = _rd64(data_addr + 24) if data_addr != 0 else 0
    ndata = 0
    i = 0
    while i < n:
        c = _rd8(sd + i)
        if c != 61 and _b64val(c) >= 0:
            ndata += 1
        i += 1
    if ndata % 4 == 1:
        rt.pa_raise_c(
            "ValueError",
            "Invalid base64-encoded string: number of data characters cannot be 1 more than a multiple of 4",
        )
    exact = (ndata // 4) * 3
    r = ndata % 4
    if r == 2:
        exact += 1
    elif r == 3:
        exact += 2
    out = _output(exact)
    od = _rd64(out + 24)
    oi = 0
    acc = 0
    bits = 0
    i = 0
    while i < n:
        c = _rd8(sd + i)
        if c == 61:
            i += 1
            continue
        v = _b64val(c)
        if v < 0:
            i += 1
            continue
        acc = (acc << 6) | v
        bits += 6
        if bits >= 8:
            bits -= 8
            _wr8(od + oi, (acc >> bits) & 255)
            oi += 1
            acc = acc & ((1 << bits) - 1)
        i += 1
    return _publish(out, oi)


def pa_bytes_method(s_addr: int, op: int, a0: int, a1: int, a2: int) -> int:
    slen = _rd64(s_addr + 8)
    sdata = _rd64(s_addr + 24)
    if op == 0 or op == 1:
        out = _output(slen)
        od = _rd64(out + 24)
        i = 0
        while i < slen:
            c = _rd8(sdata + i)
            _wr8(od + i, _ascii_upper(c) if op == 0 else _ascii_lower(c))
            i += 1
        return _publish(out, slen)
    if op >= 2 and op <= 7:
        chars = a0
        left = 1 if (op == 2 or op == 3 or op == 5 or op == 6) else 0
        right = 1 if (op == 2 or op == 4 or op == 5 or op == 7) else 0
        b = 0
        e = slen
        if left != 0:
            while b < e:
                c = _rd8(sdata + b)
                hit = _char_in_set(c, chars) if chars != 0 else _is_space(c)
                if hit == 0:
                    break
                b += 1
        if right != 0:
            while e > b:
                c = _rd8(sdata + e - 1)
                hit = _char_in_set(c, chars) if chars != 0 else _is_space(c)
                if hit == 0:
                    break
                e -= 1
        if b == 0 and e == slen:
            rt.pa_rc_inc(s_addr)
            return s_addr
        res: int = rt.str_new_bytes(sdata + b, e - b)
        return res
    if op == 8:
        return _bm_split_space(s_addr)
    if op == 9:
        return _bm_split(s_addr, a0, a1)
    if op == 10:
        return _bm_join(s_addr, a0)
    if op == 11:
        return _bm_replace(s_addr, a0, a1, a2)
    if op == 12:
        sublen = _rd64(a0 + 8)
        subdata = _rd64(a0 + 24)
        start = a1
        end = a2
        if start < 0:
            start += slen
        if start < 0:
            start = 0
        if end < 0:
            end += slen
        if end > slen:
            end = slen
        if end < 0:
            end = 0
        if sublen == 0:
            return start if start <= end else -1
        return _find_bytes(sdata, end, subdata, sublen, start)
    if op == 13:
        sublen = _rd64(a0 + 8)
        subdata = _rd64(a0 + 24)
        start = a1
        end = a2
        if start < 0:
            start += slen
        if start < 0:
            start = 0
        if end < 0:
            end += slen
        if end > slen:
            end = slen
        if end < 0:
            end = 0
        return _rfind_bytes(sdata, start, end, subdata, sublen)
    if op == 14 or op == 15:
        alen = _rd64(a0 + 8)
        if alen > slen:
            return 0
        if alen == 0:
            return 1
        at = 0 if op == 14 else (slen - alen)
        return 1 if rt.memcmp(sdata + at, _rd64(a0 + 24), alen) == 0 else 0
    if op == 16:
        sublen = _rd64(a0 + 8)
        subdata = _rd64(a0 + 24)
        start = a1
        end = a2
        if start < 0:
            start += slen
        if start < 0:
            start = 0
        if end < 0:
            end += slen
        if end > slen:
            end = slen
        if end < 0:
            end = 0
        if start > end:
            return 0
        if sublen == 0:
            return end - start + 1
        if start == end:
            return 0
        cnt = 0
        i = start
        if sublen == 1:
            needle_b = _rd8(subdata)
            while i < end:
                found_p: int = rt.memchr(sdata + i, needle_b, end - i)
                if found_p == 0:
                    break
                cnt += 1
                i = (found_p - sdata) + 1
            return cnt
        while i + sublen <= end:
            j = _find_bytes(sdata, end, subdata, sublen, i)
            if j < 0:
                break
            cnt += 1
            i = j + sublen
        return cnt
    if op == 21:
        out = _output(slen)
        od = _rd64(out + 24)
        i = 0
        while i < slen:
            c = _rd8(sdata + i)
            _wr8(od + i, _ascii_upper(c) if i == 0 else _ascii_lower(c))
            i += 1
        return _publish(out, slen)
    if op == 22:
        out = _output(slen)
        od = _rd64(out + 24)
        word = 1
        i = 0
        while i < slen:
            c = _rd8(sdata + i)
            _wr8(od + i, _ascii_upper(c) if word != 0 else _ascii_lower(c))
            word = 1 if _ascii_alpha(c) == 0 else 0
            i += 1
        return _publish(out, slen)
    if op == 36:
        out = _output(slen)
        od = _rd64(out + 24)
        i = 0
        while i < slen:
            c = _rd8(sdata + i)
            if c >= 97 and c <= 122:
                c -= 32
            elif c >= 65 and c <= 90:
                c += 32
            _wr8(od + i, c)
            i += 1
        return _publish(out, slen)
    if op == 31:
        return _bm_splitlines(s_addr, 1 if a0 != 0 else 0)
    if op == 32:
        res = rt.pa_bytes_decode(s_addr)
        return res
    if op == 34:
        i = 0
        while i < slen:
            if _rd8(sdata + i) >= 128:
                return 0
            i += 1
        return 1
    if op == 35:
        sublen = _rd64(a0 + 8)
        subdata = _rd64(a0 + 24)
        start = a1
        end = a2
        if start < 0:
            start += slen
        if start < 0:
            start = 0
        if end < 0:
            end += slen
        if end > slen:
            end = slen
        if end < 0:
            end = 0
        if start <= end:
            found = _rfind_bytes(sdata, start, end, subdata, sublen)
            if found >= 0:
                return found
        rt.pa_raise_c("ValueError", "subsection not found")
    if op == 47:
        sublen = _rd64(a0 + 8)
        subdata = _rd64(a0 + 24)
        start = a1
        end = a2
        if start < 0:
            start += slen
        if start < 0:
            start = 0
        if end < 0:
            end += slen
        if end > slen:
            end = slen
        if end < 0:
            end = 0
        if start > end:
            rt.pa_raise_c("ValueError", "subsection not found")
        if sublen == 0:
            return start
        if start == end:
            rt.pa_raise_c("ValueError", "subsection not found")
        found = _find_bytes(sdata, end, subdata, sublen, start)
        if found < 0:
            rt.pa_raise_c("ValueError", "subsection not found")
        return found
    if op == 42 or op == 43:
        return _bm_affix_any(s_addr, a0, 1 if op == 43 else 0)
    rt.pa_raise_c("ValueError", "unknown bytes method")
    return 0
