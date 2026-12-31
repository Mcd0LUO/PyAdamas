# Self-hosted UTF-8, ASCII, and Latin-1 string/bytes codecs (Phase 3).
# Replaces bootstrap/runtime_selfhost_str_codec.c with zero C bridge.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


def _codec_raise_cstr(typ: str, msg_addr: int) -> None:
    tlen = rt.strlen_cstr(typ)
    mlen = rt.strlen(msg_addr)
    ts: int = rt.str_new_c(typ, tlen)
    _gc_pin(ts)
    ms: int = rt.str_new(msg_addr, mlen)
    _gc_unpin(ts)
    rt.pa_raise_own(ts, ms)


def _codec_raise_lookup_parts(prefix: str, mid_addr: int, suffix: str) -> None:
    pl = rt.strlen_cstr(prefix)
    sl = rt.strlen_cstr(suffix)
    ml = _rd64(mid_addr + 8) if mid_addr != 0 else 0
    total = pl + sl + ml
    ts: int = rt.str_new_c("LookupError", 11)
    _gc_pin(ts)
    ms: int = rt.str_alloc_raw(total)
    pd: int = _rd64(ms + 24)
    if pl > 0:
        rt.memcpy_cstr(pd, prefix, pl)
    if ml > 0:
        rt.memcpy(pd + pl, _rd64(mid_addr + 24), ml)
    if sl > 0:
        rt.memcpy_cstr(pd + pl + ml, suffix, sl)
    dst: ptr[u8] = pd
    dst[total] = 0
    _wr64(ms + 8, total)
    _wr64(ms, rt.str_count_cp(pd, total))
    _gc_unpin(ts)
    rt.pa_raise_own(ts, ms)


def _codec_is_ascii(s: ptr[u8], n: int) -> int:
    i = 0
    while i < n:
        c: int = s[i]
        if c >= 128:
            return 0
        i += 1
    return 1


def _codec_enc_id(s_addr: int, n: int) -> int:
    s: ptr[u8] = s_addr
    acc = 0
    nn = 0
    i = 0
    while i < n:
        c: int = s[i]
        if c == 45 or c == 95 or c == 32:
            i += 1
            continue
        if nn >= 8:
            return 0
        if c >= 97 and c <= 122:
            c = c - 32
        acc = (acc << 8) | c
        nn += 1
        i += 1
    # UTF8 = 0x55544638
    if nn == 4 and acc == 0x55544638:
        return 1
    # ASCII / USASCII / 646
    if nn == 5 and acc == 0x4153434949:
        return 2
    if nn == 7 and acc == 0x55534153434949:
        return 2
    if nn == 3 and acc == 0x363436:
        return 2
    # LATIN1 / L1 / ISO88591 / 88591
    if nn == 6 and acc == 0x4c4154494e31:
        return 3
    if nn == 2 and acc == 0x4c31:
        return 3
    if nn == 8 and acc == 0x49534f3838353931:
        return 3
    if nn == 5 and acc == 0x3838353931:
        return 3
    return 0


def _codec_canon_name(kind: int) -> str:
    if kind == 2:
        return "ascii"
    if kind == 3:
        return "latin-1"
    return "utf-8"


def _codec_error_mode(err_addr: int) -> int:
    if err_addr == 0:
        return 0
    n = _rd64(err_addr + 8)
    d = _rd64(err_addr + 24)
    if n == 6 and rt.strncmp(d, "strict", 6) == 0:
        return 0
    if n == 7 and rt.strncmp(d, "replace", 7) == 0:
        return 1
    if n == 6 and rt.strncmp(d, "ignore", 6) == 0:
        return 2
    return 3


def _codec_check_lazy_errors(mode: int, err_addr: int) -> None:
    if mode == 3:
        _codec_raise_lookup_parts("unknown error handler name '", err_addr, "'")


def _codec_raise_decode_err(kind: int, reason: str, b0: int, pos: int, span: int) -> None:
    buf: ptr[u8] = rt.malloc(256)
    canon = _codec_canon_name(kind)
    if span == 1:
        rt.snprintf_ccis(buf, 256, "'%s' codec can't decode byte 0x%02x in position %lld: %s",
                         canon, b0, pos, reason)
    else:
        rt.snprintf_ciis(buf, 256, "'%s' codec can't decode bytes in position %lld-%lld: %s",
                         canon, pos, pos + span - 1, reason)
    _codec_raise_cstr("UnicodeDecodeError", buf)


def _codec_latin1_to_utf8(s: ptr[u8], n: int, out: ptr[u8], cap: int) -> int:
    if n < 0:
        return -1
    wpos = 0
    i = 0
    while i < n:
        b0: int = s[i]
        if b0 < 128:
            if cap >= 0:
                if wpos >= cap:
                    return -1
                out[wpos] = b0
            wpos += 1
        else:
            if cap >= 0:
                if wpos + 1 >= cap:
                    return -1
                out[wpos] = 192 | ((b0 >> 6) & 3)
                out[wpos + 1] = 128 | (b0 & 63)
            wpos += 2
        i += 1
    return wpos


def _bytes_decode_impl(s_addr: int, enc_addr: int, err_addr: int) -> int:
    if s_addr == 0:
        e: int = rt.str_new_c("", 0)
        return e
    n = _rd64(s_addr + 8)
    if n == 0:
        e: int = rt.str_new_c("", 0)
        return e
    kind = _codec_enc_id(_rd64(enc_addr + 24), _rd64(enc_addr + 8)) if enc_addr != 0 else 1
    if kind == 0:
        _codec_raise_lookup_parts("unknown encoding: ", enc_addr, "")
    mode = _codec_error_mode(err_addr)
    sd = _rd64(s_addr + 24)
    d: ptr[u8] = sd
    if _codec_is_ascii(d, n) != 0:
        rt.pa_rc_inc(s_addr)
        return s_addr
    if kind == 3:
        need = _codec_latin1_to_utf8(d, n, 0, -1)
        if need < 0:
            rt.panic_c("invalid latin1 decode length")
        out: int = rt.str_alloc_raw(need)
        od: ptr[u8] = _rd64(out + 24)
        wrote = _codec_latin1_to_utf8(d, n, od, need)
        if wrote != need:
            rt.panic_c("invalid latin1 decode output")
        od[wrote] = 0
        _wr64(out + 8, wrote)
        res: int = rt.str_seal_n(out, n)
        return res
    cap = n * 3
    out: int = rt.str_alloc_raw(cap)
    w: ptr[u8] = _rd64(out + 24)
    wpos = 0
    cps = 0
    i = 0
    while i < n:
        b0: int = d[i]
        if b0 < 128:
            w[wpos] = b0
            wpos += 1
            i += 1
            cps += 1
            continue
        if kind == 2:
            if mode == 0:
                _codec_raise_decode_err(kind, "ordinal not in range(128)", b0, i, 1)
            _codec_check_lazy_errors(mode, err_addr)
            if mode == 1:
                w[wpos] = 239
                w[wpos + 1] = 191
                w[wpos + 2] = 189
                wpos += 3
                cps += 1
            i += 1
            continue
        need = 0
        lo2 = 128
        hi2 = 191
        if b0 >= 194 and b0 <= 223:
            need = 2
        elif b0 == 224:
            need = 3
            lo2 = 160
        elif b0 >= 225 and b0 <= 236:
            need = 3
        elif b0 == 237:
            need = 3
            hi2 = 159
        elif b0 >= 238 and b0 <= 239:
            need = 3
        elif b0 == 240:
            need = 4
            lo2 = 144
        elif b0 >= 241 and b0 <= 243:
            need = 4
        elif b0 == 244:
            need = 4
            hi2 = 143
        span = 1 if need == 0 else 0
        reason = "invalid start byte"
        if need != 0:
            j = 1
            while j < need:
                if i + j >= n:
                    span = n - i
                    reason = "unexpected end of data"
                    break
                bj: int = d[i + j]
                ok = 0
                if j == 1:
                    if bj >= lo2 and bj <= hi2:
                        ok = 1
                else:
                    if bj >= 128 and bj <= 191:
                        ok = 1
                if ok == 0:
                    span = j
                    reason = "invalid continuation byte"
                    break
                j += 1
        if span == 0:
            rt.memcpy(_rd64(out + 24) + wpos, sd + i, need)
            wpos += need
            i += need
            cps += 1
            continue
        if mode == 0:
            _codec_raise_decode_err(kind, reason, b0, i, span)
        _codec_check_lazy_errors(mode, err_addr)
        if mode == 1:
            w[wpos] = 239
            w[wpos + 1] = 191
            w[wpos + 2] = 189
            wpos += 3
            cps += 1
        i += span
    w[wpos] = 0
    _wr64(out + 8, wpos)
    res: int = rt.str_seal_n(out, cps)
    return res


def pa_bytes_decode_ex(s: int, enc: int, err: int) -> int:
    return _bytes_decode_impl(s, enc, err)


def pa_bytes_decode(s: int) -> int:
    return _bytes_decode_impl(s, 0, 0)


def pa_str_encode_ex(s_addr: int, enc_addr: int, err_addr: int) -> int:
    kind = _codec_enc_id(_rd64(enc_addr + 24), _rd64(enc_addr + 8)) if enc_addr != 0 else 1
    if kind == 0:
        _codec_raise_lookup_parts("unknown encoding: ", enc_addr, "")
    if s_addr == 0:
        e: int = rt.str_new_bytes_c("", 0)
        return e
    if kind == 1:
        res: int = rt.pa_str_encode(s_addr)
        return res
    n = _rd64(s_addr + 8)
    sd = _rd64(s_addr + 24)
    d: ptr[u8] = sd
    if _codec_is_ascii(d, n) != 0:
        res: int = rt.str_new_bytes(sd, n)
        return res
    limit = 128 if kind == 2 else 256
    mode = _codec_error_mode(err_addr)
    out: int = rt.str_alloc_raw(n)
    p: ptr[u8] = _rd64(out + 24)
    wpos = 0
    cp_pos = 0
    off = 0
    nb_p: ptr[i32] = rt.malloc(4)
    while off < n:
        nb_p[0] = 1
        cp: int = rt.str_cp_at(s_addr, off, nb_p)
        nb: int = nb_p[0]
        if cp < limit:
            p[wpos] = cp
            wpos += 1
            off += nb
            cp_pos += 1
            continue
        if mode == 0:
            joff = off + nb
            jcp = cp_pos + 1
            while joff < n:
                nb_p[0] = 1
                cp2: int = rt.str_cp_at(s_addr, joff, nb_p)
                nb2: int = nb_p[0]
                if cp2 < limit:
                    break
                joff += nb2
                jcp += 1
            buf: ptr[u8] = rt.malloc(256)
            canon = _codec_canon_name(kind)
            if jcp - cp_pos == 1:
                cr: ptr[u8] = rt.malloc(16)
                if cp <= 255:
                    rt.snprintf_i64(cr, 16, "\\x%02x", cp)
                elif cp <= 65535:
                    rt.snprintf_i64(cr, 16, "\\u%04x", cp)
                else:
                    rt.snprintf_i64(cr, 16, "\\U%08x", cp)
                rt.snprintf_cpij(
                    buf, 256,
                    "'%s' codec can't encode character '%s' in position %lld: ordinal not in range(%lld)",
                    canon, cr, cp_pos, limit)
                rt.free(cr)
            else:
                rt.snprintf_ciij(
                    buf, 256,
                    "'%s' codec can't encode characters in position %lld-%lld: ordinal not in range(%lld)",
                    canon, cp_pos, jcp - 1, limit)
            rt.free(nb_p)
            _codec_raise_cstr("UnicodeEncodeError", buf)
        _codec_check_lazy_errors(mode, err_addr)
        if mode == 1:
            p[wpos] = 63
            wpos += 1
        off += nb
        cp_pos += 1
    rt.free(nb_p)
    p[wpos] = 0
    _wr64(out + 8, wpos)
    res: int = rt.str_seal_n(out, wpos)
    return res
