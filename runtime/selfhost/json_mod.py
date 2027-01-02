# Self-hosted JSON writer, parser, and dynamic value ops (Phase 2).
# Replaces bootstrap/runtime_selfhost_json_escape.c,
# bootstrap/runtime_selfhost_json_parser.c, and
# bootstrap/runtime_selfhost_json_finish.c with zero C bridge.
cimport rt_abi as rt


# ── Constants matching rt_json_value.h / rt_json_codec.h ─────────────────────
# JC_NONHEAP=0, JC_NULL=1, JC_BOOL=2, JC_STR=3, JC_FLOAT=4,
# JC_LIST=5, JC_DICT=6, JC_BIG=7, JC_INTBOX=8, JC_OTHER=9
# JSON_DYN_MAX_DEPTH = 512
# J_INDENT_NONE = -9223372036854775807 - 1
# PYADAMAS_RC_HDR = 32
# PYADAMAS_RC: STR=0, LIST=1, DICT=4, CPYFLOAT=8, BIGINT=9,
#              JSONNULL=10, JSONBOOL=11, ANYINT=40


def _j_indent_none() -> int:
    return -9223372036854775807 - 1


def _nb_is_imm(v: int) -> int:
    tag = (v >> 48) & 65535
    if tag == 65530:
        return 1
    return 0


def _nb_imm_payload(v: int) -> int:
    return v & 281474976710655


def _nb_is_ptr(v: int) -> int:
    if rt.pa_nanbox_on == 0 and rt.pa_nanbox_int_tag == 0:
        return 0
    tag = (v >> 48) & 65535
    if tag == 65528:
        return 1
    return 0


def _nb_is_int(v: int) -> int:
    if rt.pa_nanbox_on == 0 and rt.pa_nanbox_int_tag == 0:
        return 0
    tag = (v >> 48) & 65535
    if tag == 65529:
        return 1
    return 0


def _nb_untag_ptr(v: int) -> int:
    return v & 281474976710655


def _nb_untag_int(v: int) -> int:
    u = v & 281474976710655
    if (u & 140737488355328) != 0:
        u = u | (-281474976710656)
    return u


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


def _json_classify(v: int) -> int:
    if _unknown_is_heap(v) == 0:
        return 0
    if _nb_is_ptr(v) != 0:
        v = _nb_untag_ptr(v)
    h: ptr[PaRcHeader] = v - 32
    kind: int = h.kind
    if kind == 10:
        return 1
    if kind == 11:
        return 2
    if kind == 0:
        return 3
    if kind == 8:
        return 4
    if kind == 1:
        return 5
    if kind == 4:
        return 6
    if kind == 9:
        return 7
    if kind == 40:
        return 8
    return 9


def _read_i64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _read_f64(addr: int) -> float:
    p: ptr[float] = addr
    return p[0]


def _i64_to_f64(bits: int) -> float:
    p: ptr[int] = rt.pa_host_dict_buf()
    p[0] = bits
    fp: ptr[float] = p
    return fp[0]


def _f64_to_i64(d: float) -> int:
    fp: ptr[float] = rt.pa_host_dict_buf()
    fp[0] = d
    ip: ptr[int] = fp
    return ip[0]


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


def _desc_len(d: ptr[u8], pos: int) -> int:
    if d[pos] != 40:
        return 1
    depth = 0
    i = pos
    while True:
        ch: int = d[i]
        if ch == 40:
            depth += 1
        elif ch == 41:
            depth -= 1
        i += 1
        if depth <= 0 or d[i] == 0:
            break
    return i - pos


def _desc_heap(d: ptr[u8], pos: int) -> int:
    ch: int = d[pos]
    if ch == 115 or ch == 116 or ch == 40:
        return 1
    return 0


def _json_check_depth(depth: int) -> None:
    if depth > 512:
        msg: ptr[u8] = rt.malloc(96)
        rt.snprintf_i64(msg, 96, "maximum nesting depth exceeded (%lld)", 512)
        rt.pa_raise_c_ptr("ValueError", msg)


# ── Pure JSON escape kernel (from runtime/selfhost/json_escape.py) ───────────

def _rt_json_escape(src: ptr[u8], n: int, ensure_ascii: int,
                    out: ptr[u8], capacity: int) -> int:
    if n < 0 or capacity < -1:
        return -1
    pos = 0
    if capacity >= 0:
        if pos >= capacity:
            return -1
        out[pos] = 34
    pos += 1
    i = 0
    while i < n:
        c: int = src[i]
        if c == 34 or c == 92:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = c
            pos += 2
            i += 1
        elif c == 10:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = 110
            pos += 2
            i += 1
        elif c == 13:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = 114
            pos += 2
            i += 1
        elif c == 9:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = 116
            pos += 2
            i += 1
        elif c == 8:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = 98
            pos += 2
            i += 1
        elif c == 12:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = 102
            pos += 2
            i += 1
        elif c < 32 or (c == 127 and ensure_ascii != 0):
            if capacity >= 0:
                if capacity - pos < 6:
                    return -1
                d2 = (c >> 4) & 15
                d3 = c & 15
                out[pos] = 92
                out[pos + 1] = 117
                out[pos + 2] = 48
                out[pos + 3] = 48
                out[pos + 4] = d2 + (48 if d2 < 10 else 87)
                out[pos + 5] = d3 + (48 if d3 < 10 else 87)
            pos += 6
            i += 1
        elif c < 128 or ensure_ascii == 0:
            if capacity >= 0:
                if pos >= capacity:
                    return -1
                out[pos] = c
            pos += 1
            i += 1
        else:
            cp = 0
            extra = 0
            if (c & 224) == 192:
                cp = c & 31
                extra = 1
            elif (c & 240) == 224:
                cp = c & 15
                extra = 2
            elif (c & 248) == 240:
                cp = c & 7
                extra = 3
            ok = extra > 0 and i + extra < n
            if ok:
                k = 1
                while k <= extra:
                    cc: int = src[i + k]
                    if (cc & 192) != 128:
                        ok = False
                        break
                    cp = (cp << 6) | (cc & 63)
                    k += 1
            if not ok:
                if capacity >= 0:
                    if capacity - pos < 6:
                        return -1
                    d2 = (c >> 4) & 15
                    d3 = c & 15
                    out[pos] = 92
                    out[pos + 1] = 117
                    out[pos + 2] = 48
                    out[pos + 3] = 48
                    out[pos + 4] = d2 + (48 if d2 < 10 else 87)
                    out[pos + 5] = d3 + (48 if d3 < 10 else 87)
                pos += 6
                i += 1
            elif cp >= 65536:
                v = cp - 65536
                hi = 55296 + (v >> 10)
                lo = 56320 + (v & 1023)
                if capacity >= 0:
                    if capacity - pos < 12:
                        return -1
                    s0 = (hi >> 12) & 15
                    s1 = (hi >> 8) & 15
                    s2 = (hi >> 4) & 15
                    s3 = hi & 15
                    out[pos] = 92
                    out[pos + 1] = 117
                    out[pos + 2] = s0 + (48 if s0 < 10 else 87)
                    out[pos + 3] = s1 + (48 if s1 < 10 else 87)
                    out[pos + 4] = s2 + (48 if s2 < 10 else 87)
                    out[pos + 5] = s3 + (48 if s3 < 10 else 87)
                    t0 = (lo >> 12) & 15
                    t1 = (lo >> 8) & 15
                    t2 = (lo >> 4) & 15
                    t3 = lo & 15
                    out[pos + 6] = 92
                    out[pos + 7] = 117
                    out[pos + 8] = t0 + (48 if t0 < 10 else 87)
                    out[pos + 9] = t1 + (48 if t1 < 10 else 87)
                    out[pos + 10] = t2 + (48 if t2 < 10 else 87)
                    out[pos + 11] = t3 + (48 if t3 < 10 else 87)
                pos += 12
                i += extra + 1
            else:
                if capacity >= 0:
                    if capacity - pos < 6:
                        return -1
                    u0 = (cp >> 12) & 15
                    u1 = (cp >> 8) & 15
                    u2 = (cp >> 4) & 15
                    u3 = cp & 15
                    out[pos] = 92
                    out[pos + 1] = 117
                    out[pos + 2] = u0 + (48 if u0 < 10 else 87)
                    out[pos + 3] = u1 + (48 if u1 < 10 else 87)
                    out[pos + 4] = u2 + (48 if u2 < 10 else 87)
                    out[pos + 5] = u3 + (48 if u3 < 10 else 87)
                pos += 6
                i += extra + 1
    if capacity >= 0:
        if pos >= capacity:
            return -1
        out[pos] = 34
    pos += 1
    return pos


# ── JWriter helpers (jw: ptr[int] of 11 words) ───────────────────────────────
# [0]=buf, [1]=len, [2]=cap, [3]=indent, [4]=sort_keys, [5]=ensure_ascii,
# [6]=allow_nan, [7]=item_sep_ptr (0 => default), [8]=item_sep_len,
# [9]=key_sep_ptr (0 => ": "), [10]=key_sep_len

def _jw_grow(jw: ptr[int], need: int) -> None:
    cap = jw[2]
    if cap == 0:
        cap = 128
    while need > cap:
        cap = cap * 2
    old_buf: ptr = jw[0]
    nb: ptr = rt.realloc(old_buf, cap)
    nb_addr: int = nb
    if nb_addr == 0:
        rt.panic_c("out of memory")
    jw[0] = nb_addr
    jw[2] = cap


def _jw_raw(jw: ptr[int], p_addr: int, n: int) -> None:
    ln = jw[1]
    if ln + n + 1 > jw[2]:
        _jw_grow(jw, ln + n + 1)
    buf_addr = jw[0]
    if n <= 8:
        dst: ptr[u8] = buf_addr + ln
        src: ptr[u8] = p_addr
        i = 0
        while i < n:
            dst[i] = src[i]
            i += 1
    else:
        rt.memcpy(buf_addr + ln, p_addr, n)
    jw[1] = ln + n


def _jw_ch(jw: ptr[int], ch: int) -> None:
    ln = jw[1]
    if ln + 2 > jw[2]:
        _jw_grow(jw, ln + 2)
    dst: ptr[u8] = jw[0] + ln
    dst[0] = ch
    jw[1] = ln + 1


def _jw_item_sep(jw: ptr[int]) -> None:
    p = jw[7]
    n = jw[8]
    if p != 0:
        _jw_raw(jw, p, n)
        return
    if n == 1:
        _jw_ch(jw, 44)
    else:
        ln = jw[1]
        if ln + 3 > jw[2]:
            _jw_grow(jw, ln + 3)
        dst: ptr[u8] = jw[0] + ln
        dst[0] = 44
        dst[1] = 32
        jw[1] = ln + 2


def _jw_key_sep(jw: ptr[int]) -> None:
    p = jw[9]
    n = jw[10]
    if p != 0:
        _jw_raw(jw, p, n)
        return
    ln = jw[1]
    if ln + 3 > jw[2]:
        _jw_grow(jw, ln + 3)
    dst: ptr[u8] = jw[0] + ln
    dst[0] = 58
    dst[1] = 32
    jw[1] = ln + 2


def _jw_lit_null(jw: ptr[int]) -> None:
    ln = jw[1]
    if ln + 5 > jw[2]:
        _jw_grow(jw, ln + 5)
    dst: ptr[u8] = jw[0] + ln
    dst[0] = 110
    dst[1] = 117
    dst[2] = 108
    dst[3] = 108
    jw[1] = ln + 4


def _jw_lit_true(jw: ptr[int]) -> None:
    ln = jw[1]
    if ln + 5 > jw[2]:
        _jw_grow(jw, ln + 5)
    dst: ptr[u8] = jw[0] + ln
    dst[0] = 116
    dst[1] = 114
    dst[2] = 117
    dst[3] = 101
    jw[1] = ln + 4


def _jw_lit_false(jw: ptr[int]) -> None:
    ln = jw[1]
    if ln + 6 > jw[2]:
        _jw_grow(jw, ln + 6)
    dst: ptr[u8] = jw[0] + ln
    dst[0] = 102
    dst[1] = 97
    dst[2] = 108
    dst[3] = 115
    dst[4] = 101
    jw[1] = ln + 5


def _jw_lit_nan(jw: ptr[int]) -> None:
    ln = jw[1]
    if ln + 4 > jw[2]:
        _jw_grow(jw, ln + 4)
    dst: ptr[u8] = jw[0] + ln
    dst[0] = 78
    dst[1] = 97
    dst[2] = 78
    jw[1] = ln + 3


def _jw_lit_inf(jw: ptr[int], neg: int) -> None:
    need = 9 if neg != 0 else 8
    ln = jw[1]
    if ln + need + 1 > jw[2]:
        _jw_grow(jw, ln + need + 1)
    dst: ptr[u8] = jw[0] + ln
    o = 0
    if neg != 0:
        dst[0] = 45
        o = 1
    dst[o] = 73
    dst[o + 1] = 110
    dst[o + 2] = 102
    dst[o + 3] = 105
    dst[o + 4] = 110
    dst[o + 5] = 105
    dst[o + 6] = 116
    dst[o + 7] = 121
    jw[1] = ln + need


def _jw_str(jw: ptr[int], s: ptr[PaStr]) -> None:
    s_addr: int = s
    src_addr = 0
    n = 0
    if s_addr != 0:
        n = s.len
        sd: int = s.data
        if sd != 0:
            src_addr = sd
    src: ptr[u8] = src_addr
    ea = jw[5]
    ln = jw[1]
    if ln + n + 3 > jw[2]:
        _jw_grow(jw, ln + n + 3)
    out_p: ptr[u8] = jw[0] + ln
    wrote = _rt_json_escape(src, n, ea, out_p, jw[2] - ln - 1)
    if wrote >= 0:
        jw[1] = ln + wrote
        return
    need = _rt_json_escape(src, n, ea, 0, -1)
    if need < 2:
        rt.panic_c("invalid json escape length")
    if ln + need + 1 > jw[2]:
        _jw_grow(jw, ln + need + 1)
    out_p = jw[0] + ln
    wrote = _rt_json_escape(src, n, ea, out_p, need)
    if wrote != need:
        rt.panic_c("invalid json escape output")
    jw[1] = ln + need


def _jw_i64(jw: ptr[int], v: int) -> None:
    ln = jw[1]
    if ln + 25 > jw[2]:
        _jw_grow(jw, ln + 25)
    dst: ptr[u8] = jw[0] + ln
    if v == -9223372036854775807 - 1:
        rt.snprintf_i64(dst, 24, "%lld", v)
        jw[1] = ln + 20
        return
    neg = 0
    u = v
    if v < 0:
        neg = 1
        u = -v
    cnt = 0
    while True:
        q = u // 10
        dst[cnt] = 48 + (u - q * 10)
        u = q
        cnt += 1
        if u == 0:
            break
    if neg != 0:
        dst[cnt] = 45
        cnt += 1
    lo = 0
    hi = cnt - 1
    while lo < hi:
        t = dst[lo]
        dst[lo] = dst[hi]
        dst[hi] = t
        lo += 1
        hi -= 1
    jw[1] = ln + cnt


def _jw_f64(jw: ptr[int], v: float) -> None:
    if v != v:
        if jw[6] == 0:
            rt.pa_raise_c("ValueError", "Out of range float values are not JSON compliant: nan")
        _jw_lit_nan(jw)
        return
    if v > 1.7976931348623157e308:
        if jw[6] == 0:
            rt.pa_raise_c("ValueError", "Out of range float values are not JSON compliant: inf")
        _jw_lit_inf(jw, 0)
        return
    if v < -1.7976931348623157e308:
        if jw[6] == 0:
            rt.pa_raise_c("ValueError", "Out of range float values are not JSON compliant: -inf")
        _jw_lit_inf(jw, 1)
        return
    ln = jw[1]
    if ln + 65 > jw[2]:
        _jw_grow(jw, ln + 65)
    dst: ptr[u8] = jw[0] + ln
    rt.format_double(dst, 64, v)
    n = rt.strlen(dst)
    jw[1] = ln + n


def _jw_nl(jw: ptr[int], depth: int) -> None:
    ind = jw[3]
    if ind == _j_indent_none():
        return
    _jw_ch(jw, 10)
    n = ind * depth if ind > 0 else 0
    if n > 0:
        ln = jw[1]
        if ln + n + 1 > jw[2]:
            _jw_grow(jw, ln + n + 1)
        rt.memset(jw[0] + ln, 32, n)
        jw[1] = ln + n


def _jw_cmp_dict_keys(m: ptr[PaDict], kk: int, ia: int, ib: int) -> int:
    if kk == 110:
        return 0
    ka = rt.pa_dict_key_at(m, ia)
    kb = rt.pa_dict_key_at(m, ib)
    if kk == 115:
        c = rt.pa_str_cmp(ka, kb)
        if c < 0:
            return -1
        if c > 0:
            return 1
        return 0
    if kk == 102:
        da = _i64_to_f64(ka)
        db = _i64_to_f64(kb)
        if da < db:
            return -1
        if da > db:
            return 1
        return 0
    if ka < kb:
        return -1
    if ka > kb:
        return 1
    return 0


def _jw_sort_order(m: ptr[PaDict], kk: int, n: int) -> ptr[int]:
    order: ptr[int] = rt.malloc(n * 8)
    tmp: ptr[int] = rt.malloc(n * 8)
    i = 0
    while i < n:
        order[i] = i
        i += 1
    # Bottom-up stable merge sort (replaces qsort + __thread globals).
    width = 1
    while width < n:
        left = 0
        while left < n:
            mid = left + width
            if mid > n:
                mid = n
            right = mid + width
            if right > n:
                right = n
            a = left
            b = mid
            k = left
            while a < mid and b < right:
                if _jw_cmp_dict_keys(m, kk, order[a], order[b]) <= 0:
                    tmp[k] = order[a]
                    a += 1
                else:
                    tmp[k] = order[b]
                    b += 1
                k += 1
            while a < mid:
                tmp[k] = order[a]
                a += 1
                k += 1
            while b < right:
                tmp[k] = order[b]
                b += 1
                k += 1
            left = right
        i = 0
        while i < n:
            order[i] = tmp[i]
            i += 1
        width = width * 2
    rt.free(tmp)
    return order


def _jw_key_scalar(jw: ptr[int], kv: int, kk: int) -> None:
    if kk == 105:
        _jw_i64(jw, kv)
        return
    if kk == 98:
        if kv != 0:
            _jw_lit_true(jw)
        else:
            _jw_lit_false(jw)
        return
    if kk == 110:
        _jw_lit_null(jw)
        return
    if kk == 102:
        _jw_f64(jw, _i64_to_f64(kv))
        return
    rt.pa_raise_c("ValueError", "json: bad type descriptor")


def _jw_any_value(jw: ptr[int], v: int, depth: int) -> None:
    if _nb_is_int(v) != 0:
        v = _nb_untag_int(v)
    elif _nb_is_imm(v) != 0:
        p = _nb_imm_payload(v)
        if p == 0:
            _jw_lit_null(jw)
            return
        if p == 2:
            _jw_lit_true(jw)
        else:
            _jw_lit_false(jw)
        return
    _json_check_depth(depth)
    jc = _json_classify(v)
    if jc == 0:
        _jw_i64(jw, v)
        return
    if jc == 1:
        _jw_lit_null(jw)
        return
    if jc == 2:
        if _read_i64(v) != 0:
            _jw_lit_true(jw)
        else:
            _jw_lit_false(jw)
        return
    if jc == 3:
        _jw_str(jw, v)
        return
    if jc == 4:
        _jw_f64(jw, _read_f64(v))
        return
    if jc == 7:
        t: ptr[PaStr] = rt.pa_big_str(v)
        td: int = t.data
        _jw_raw(jw, td, t.len)
        rt.pa_rc_dec(t)
        return
    if jc == 8:
        _jw_i64(jw, _read_i64(v))
        return
    if jc == 5:
        l: ptr[PaList] = v
        _jw_ch(jw, 91)
        llen = l.len
        ld: ptr[int] = l.data
        lk = l.elem_kind
        i = 0
        while i < llen:
            if i != 0:
                _jw_item_sep(jw)
            _jw_nl(jw, depth + 1)
            if lk == 4:
                # list[float] stores raw IEEE-754 bit patterns, not tagged words.
                _jw_f64(jw, _i64_to_f64(ld[i]))
            else:
                _jw_any_value(jw, ld[i], depth + 1)
            i += 1
        if llen != 0:
            _jw_nl(jw, depth)
        _jw_ch(jw, 93)
        return
    if jc == 6:
        m: ptr[PaDict] = v
        _jw_ch(jw, 123)
        mlen: int = m.len
        mk: int = m.key_kind
        # Shape flags live at offset 96 (DICT_F_VALFLOAT=32, DICT_F_VALBOOL=64).
        df: int = _read_i64(v + 96)
        i = 0
        while i < mlen:
            if i != 0:
                _jw_item_sep(jw)
            _jw_nl(jw, depth + 1)
            kv = rt.pa_dict_key_at(m, i)
            if mk == 1 or (mk == 3 and _unknown_is_heap(kv) != 0 and _json_classify(kv) == 3):
                _jw_str(jw, kv)
            elif mk == 2:
                _jw_ch(jw, 34)
                _jw_f64(jw, _i64_to_f64(kv))
                _jw_ch(jw, 34)
            else:
                ik_p: ptr[int] = rt.pa_host_stat_buf(1)
                ik_p[0] = 0
                has_box = rt.pa_any_int_box_value(kv, ik_p)
                ik = ik_p[0]
                if has_box != 0:
                    kv = ik
                _jw_ch(jw, 34)
                _jw_i64(jw, kv)
                _jw_ch(jw, 34)
            _jw_key_sep(jw)
            vv: int = rt.pa_dict_val_at(m, i)
            if (df & 32) != 0:
                # dict[*, float] stores raw IEEE-754 bit patterns as values.
                _jw_f64(jw, _i64_to_f64(vv))
            elif (df & 64) != 0:
                if vv != 0:
                    _jw_lit_true(jw)
                else:
                    _jw_lit_false(jw)
            else:
                _jw_any_value(jw, vv, depth + 1)
            i += 1
        if mlen != 0:
            _jw_nl(jw, depth)
        _jw_ch(jw, 125)
        return
    rt.pa_raise_c("TypeError", "json.stringify: object is not JSON serializable")


def _jw_value(jw: ptr[int], v: int, d: ptr[u8], pos: int, n: int, depth: int) -> None:
    t: int = d[pos]
    if t == 117:
        _jw_any_value(jw, v, depth)
        return
    if t == 40:
        k: int = d[pos + 1]
        if k == 108:
            l: ptr[PaList] = v
            llen = l.len
            ld: ptr[int] = l.data
            _jw_ch(jw, 91)
            i = 0
            while i < llen:
                if i != 0:
                    _jw_item_sep(jw)
                _jw_nl(jw, depth + 1)
                _jw_value(jw, ld[i], d, pos + 2, n - 3, depth + 1)
                i += 1
            if llen != 0:
                _jw_nl(jw, depth)
            _jw_ch(jw, 93)
            return
        if k == 100:
            m: ptr[PaDict] = v
            kk: int = d[pos + 2]
            mlen: int = m.len
            order_addr = 0
            if jw[4] != 0 and mlen > 1:
                op: ptr[int] = _jw_sort_order(m, kk, mlen)
                order_addr = op
            order: ptr[int] = order_addr
            _jw_ch(jw, 123)
            i = 0
            while i < mlen:
                e = order[i] if order_addr != 0 else i
                if i != 0:
                    _jw_item_sep(jw)
                _jw_nl(jw, depth + 1)
                kv = rt.pa_dict_key_at(m, e)
                if kk == 115:
                    _jw_str(jw, kv)
                else:
                    _jw_ch(jw, 34)
                    _jw_key_scalar(jw, kv, kk)
                    _jw_ch(jw, 34)
                _jw_key_sep(jw)
                _jw_value(jw, rt.pa_dict_val_at(m, e), d, pos + 3, n - 4, depth + 1)
                i += 1
            if mlen != 0:
                _jw_nl(jw, depth)
            _jw_ch(jw, 125)
            if order_addr != 0:
                rt.free(order)
            return
        if k == 116:
            l: ptr[PaList] = v
            ld: ptr[int] = l.data
            cpos = 2
            idx = 0
            _jw_ch(jw, 91)
            while cpos + 1 < n:
                cl = _desc_len(d, pos + cpos)
                if idx != 0:
                    _jw_item_sep(jw)
                _jw_nl(jw, depth + 1)
                _jw_value(jw, ld[idx], d, pos + cpos, cl, depth + 1)
                cpos += cl
                idx += 1
            if idx != 0:
                _jw_nl(jw, depth)
            _jw_ch(jw, 93)
            return
        rt.pa_raise_c("ValueError", "json: bad type descriptor")
        return
    if t == 105:
        _jw_i64(jw, v)
        return
    if t == 98:
        if v != 0:
            _jw_lit_true(jw)
        else:
            _jw_lit_false(jw)
        return
    if t == 102:
        _jw_f64(jw, _i64_to_f64(v))
        return
    if t == 115:
        _jw_str(jw, v)
        return
    if t == 110:
        _jw_lit_null(jw)
        return
    rt.pa_raise_c("ValueError", "json: bad type descriptor")


def _jw_raise_nan(dv: float) -> None:
    msg: ptr[u8] = rt.malloc(96)
    if dv != dv:
        rt.snprintf_cstr(msg, 96, "Out of range float values are not JSON compliant: %s", "nan")
    elif dv > 0.0:
        rt.snprintf_cstr(msg, 96, "Out of range float values are not JSON compliant: %s", "inf")
    else:
        rt.snprintf_cstr(msg, 96, "Out of range float values are not JSON compliant: %s", "-inf")
    rt.pa_raise_c_ptr("ValueError", msg)


def _jw_check_nan(v: int, d: ptr[u8], pos: int, n: int) -> None:
    t: int = d[pos]
    if t == 40:
        k: int = d[pos + 1]
        if k == 108:
            l: ptr[PaList] = v
            ld: ptr[int] = l.data
            llen = l.len
            i = 0
            while i < llen:
                _jw_check_nan(ld[i], d, pos + 2, n - 3)
                i += 1
            return
        if k == 100:
            m: ptr[PaDict] = v
            kk: int = d[pos + 2]
            mlen: int = m.len
            i = 0
            while i < mlen:
                if kk == 102:
                    dv = _i64_to_f64(rt.pa_dict_key_at(m, i))
                    if dv != dv or dv > 1.7976931348623157e308 or dv < -1.7976931348623157e308:
                        _jw_raise_nan(dv)
                _jw_check_nan(rt.pa_dict_val_at(m, i), d, pos + 3, n - 4)
                i += 1
            return
        if k == 116:
            l: ptr[PaList] = v
            ld: ptr[int] = l.data
            cpos = 2
            idx = 0
            while cpos + 1 < n:
                cl = _desc_len(d, pos + cpos)
                _jw_check_nan(ld[idx], d, pos + cpos, cl)
                cpos += cl
                idx += 1
            return
        return
    if t == 102:
        dv = _i64_to_f64(v)
        if dv != dv or dv > 1.7976931348623157e308 or dv < -1.7976931348623157e308:
            _jw_raise_nan(dv)


def pa_json_dumps(v: int, desc: ptr[PaStr], indent: int,
                  flags: int, seps: ptr[PaList]) -> int:
    dd: ptr[u8] = desc.data
    dn = desc.len
    if (flags & 4) == 0:
        _jw_check_nan(v, dd, 0, dn)
    jw: ptr[int] = rt.calloc(11, 8)
    jw[3] = indent
    jw[4] = 1 if (flags & 1) != 0 else 0
    jw[5] = 1 if (flags & 2) != 0 else 0
    jw[6] = 1 if (flags & 4) != 0 else 0
    seps_addr: int = seps
    if seps_addr != 0:
        slen = seps.len
        if slen < 2:
            msg: ptr[u8] = rt.malloc(96)
            rt.snprintf_i64(msg, 96, "not enough values to unpack (expected 2, got %lld)", slen)
            rt.pa_raise_c_ptr("ValueError", msg)
        if slen > 2:
            msg: ptr[u8] = rt.malloc(96)
            rt.snprintf_i64(msg, 96, "too many values to unpack (expected 2, got %lld)", slen)
            rt.pa_raise_c_ptr("ValueError", msg)
        sdata: ptr[int] = seps.data
        it: ptr[PaStr] = sdata[0]
        ks: ptr[PaStr] = sdata[1]
        itd: int = it.data
        ksd: int = ks.data
        jw[7] = itd
        jw[8] = it.len
        jw[9] = ksd
        jw[10] = ks.len
    else:
        jw[7] = 0
        jw[8] = 2 if indent == _j_indent_none() else 1
        jw[9] = 0
        jw[10] = 2
    if indent != _j_indent_none() and indent > 65536:
        rt.pa_raise_c("ValueError", "json: indent too large")
    _jw_value(jw, v, dd, 0, dn, 0)
    buf_addr = jw[0]
    blen = jw[1]
    ea = jw[5]
    out: int = 0
    if ea != 0 and seps_addr == 0:
        if buf_addr != 0:
            out = rt.str_new_ascii(buf_addr, blen)
        else:
            out = rt.str_new_ascii_c("", blen)
    else:
        if buf_addr != 0:
            out = rt.str_new(buf_addr, blen)
        else:
            out = rt.str_new_c("", blen)
    if buf_addr != 0:
        rt.free(buf_addr)
    rt.free(jw)
    return out


def pa_json_dump(value: int, desc: ptr[PaStr], f: ptr, indent: int, flags: int) -> int:
    s: int = pa_json_dumps(value, desc, indent, flags, 0)
    rt.pa_file_write(f, s)
    rt.pa_rc_dec(s)
    return 0


def _json_dumps_any_impl(v: int, indent: int, flags: int) -> int:
    if indent != _j_indent_none() and indent > 65536:
        rt.pa_raise_c("ValueError", "json: indent too large")
    jw: ptr[int] = rt.calloc(11, 8)
    jw[3] = indent
    jw[5] = 1 if (flags & 2) != 0 else 0
    jw[6] = 1
    jw[7] = 0
    jw[8] = 2 if indent == _j_indent_none() else 1
    jw[9] = 0
    jw[10] = 2
    _jw_any_value(jw, v, 0)
    buf_addr = jw[0]
    blen = jw[1]
    ea = jw[5]
    out: int = 0
    if ea != 0:
        if buf_addr != 0:
            out = rt.str_new_ascii(buf_addr, blen)
        else:
            out = rt.str_new_ascii_c("", blen)
    else:
        if buf_addr != 0:
            out = rt.str_new(buf_addr, blen)
        else:
            out = rt.str_new_c("", blen)
    if buf_addr != 0:
        rt.free(buf_addr)
    rt.free(jw)
    return out


def pa_json_dumps_any(v: int, indent: int) -> int:
    return _json_dumps_any_impl(v, indent, 0)


def pa_json_dumps_any_flags(v: int, indent: int, flags: int) -> int:
    return _json_dumps_any_impl(v, indent, flags)


def pa_json_dump_any(v: int, f: ptr, indent: int, flags: int) -> int:
    s: int = _json_dumps_any_impl(v, indent, flags)
    n = rt.pa_file_write(f, s)
    rt.pa_rc_dec(s)
    return n


# ── Pure JSON parser kernels (from runtime/selfhost/json_parser.py) ──────────

def _rt_jp_ws(s: ptr[u8], n: int, pos: int) -> int:
    while pos < n:
        c: int = s[pos]
        if c == 32 or c == 9 or c == 10 or c == 13:
            pos += 1
        else:
            break
    return pos


def _rt_jp_num_scan(s: ptr[u8], n: int, pos: int) -> int:
    p = pos
    isfloat = 0
    if p < n and s[p] == 45:
        p += 1
    if p >= n:
        return 0
    c: int = s[p]
    if c == 48:
        p += 1
    elif c >= 49 and c <= 57:
        while p < n and s[p] >= 48 and s[p] <= 57:
            p += 1
    else:
        return 0
    if p + 1 < n and s[p] == 46 and s[p + 1] >= 48 and s[p + 1] <= 57:
        isfloat = 1
        p += 2
        while p < n and s[p] >= 48 and s[p] <= 57:
            p += 1
    if p < n and (s[p] == 101 or s[p] == 69):
        q = p + 1
        if q < n and (s[q] == 43 or s[q] == 45):
            q += 1
        if q < n and s[q] >= 48 and s[q] <= 57:
            isfloat = 1
            p = q + 1
            while p < n and s[p] >= 48 and s[p] <= 57:
                p += 1
    return ((p - pos) << 1) | isfloat


def _rt_jp_hex4(s: ptr[u8], n: int, pos: int) -> int:
    if pos < 0 or pos + 4 > n:
        return -1
    cp = 0
    i = 0
    while i < 4:
        h: int = s[pos + i]
        d = -1
        if h >= 48 and h <= 57:
            d = h - 48
        elif h >= 97 and h <= 102:
            d = h - 87
        elif h >= 65 and h <= 70:
            d = h - 55
        if d < 0:
            return -1
        cp = (cp << 4) | d
        i += 1
    return cp


def _rt_jp_str_measure(s: ptr[u8], n: int, pos: int, out: ptr[int]) -> int:
    if pos < 0 or pos >= n or s[pos] != 34:
        return 0
    q = pos + 1
    has_esc = 0
    has_high = 0
    dlen = 0
    while q < n:
        c: int = s[q]
        if c == 34:
            out[0] = q
            out[1] = dlen
            out[2] = has_esc | has_high
            return 1
        if c < 32:
            return 0
        if c == 92:
            has_esc = 1
            if q + 1 >= n:
                return 0
            e: int = s[q + 1]
            if e == 117:
                if q + 6 > n:
                    return 0
                cp = 0
                i = 0
                while i < 4:
                    h: int = s[q + 2 + i]
                    d = -1
                    if h >= 48 and h <= 57:
                        d = h - 48
                    elif h >= 97 and h <= 102:
                        d = h - 87
                    elif h >= 65 and h <= 70:
                        d = h - 55
                    if d < 0:
                        return 0
                    cp = (cp << 4) | d
                    i += 1
                q += 6
                if cp >= 55296 and cp <= 56319:
                    if q + 6 > n or s[q] != 92 or s[q + 1] != 117:
                        return 0
                    lo = 0
                    i = 0
                    while i < 4:
                        h: int = s[q + 2 + i]
                        d = -1
                        if h >= 48 and h <= 57:
                            d = h - 48
                        elif h >= 97 and h <= 102:
                            d = h - 87
                        elif h >= 65 and h <= 70:
                            d = h - 55
                        if d < 0:
                            return 0
                        lo = (lo << 4) | d
                        i += 1
                    if lo < 56320 or lo > 57343:
                        return 0
                    q += 6
                    dlen += 4
                elif cp >= 56320 and cp <= 57343:
                    return 0
                elif cp < 128:
                    dlen += 1
                elif cp < 2048:
                    dlen += 2
                else:
                    dlen += 3
            elif (e == 34 or e == 92 or e == 47 or e == 98 or
                  e == 102 or e == 110 or e == 114 or e == 116):
                q += 2
                dlen += 1
            else:
                return 0
            continue
        if c >= 128:
            has_high = 2
        dlen += 1
        q += 1
    return 0


def _rt_jp_str_unescape(s: ptr[u8], start: int, end: int, out: ptr[u8], cap: int) -> int:
    if start < 0 or end < start or cap < 0:
        return -1
    r = start
    w = 0
    while r < end:
        c: int = s[r]
        if c != 92:
            if w >= cap:
                return -1
            out[w] = c
            w += 1
            r += 1
            continue
        e: int = s[r + 1]
        r += 2
        if e == 34 or e == 92 or e == 47:
            if w >= cap:
                return -1
            out[w] = e
            w += 1
        elif e == 98:
            if w >= cap:
                return -1
            out[w] = 8
            w += 1
        elif e == 102:
            if w >= cap:
                return -1
            out[w] = 12
            w += 1
        elif e == 110:
            if w >= cap:
                return -1
            out[w] = 10
            w += 1
        elif e == 114:
            if w >= cap:
                return -1
            out[w] = 13
            w += 1
        elif e == 116:
            if w >= cap:
                return -1
            out[w] = 9
            w += 1
        else:
            cp = 0
            i = 0
            while i < 4:
                h: int = s[r + i]
                d = 0
                if h >= 48 and h <= 57:
                    d = h - 48
                elif h >= 97 and h <= 102:
                    d = h - 87
                else:
                    d = h - 55
                cp = (cp << 4) | d
                i += 1
            r += 4
            if cp >= 55296 and cp <= 56319:
                lo = 0
                i = 0
                while i < 4:
                    h: int = s[r + 2 + i]
                    d = 0
                    if h >= 48 and h <= 57:
                        d = h - 48
                    elif h >= 97 and h <= 102:
                        d = h - 87
                    else:
                        d = h - 55
                    lo = (lo << 4) | d
                    i += 1
                r += 6
                cp = 65536 + ((cp - 55296) << 10) + (lo - 56320)
            if cp < 128:
                if w >= cap:
                    return -1
                out[w] = cp & 127
                w += 1
            elif cp < 2048:
                if w + 1 >= cap:
                    return -1
                out[w] = 192 | ((cp >> 6) & 31)
                out[w + 1] = 128 | (cp & 63)
                w += 2
            elif cp < 65536:
                if w + 2 >= cap:
                    return -1
                out[w] = 224 | ((cp >> 12) & 15)
                out[w + 1] = 128 | ((cp >> 6) & 63)
                out[w + 2] = 128 | (cp & 63)
                w += 3
            else:
                if w + 3 >= cap:
                    return -1
                out[w] = 240 | ((cp >> 18) & 7)
                out[w + 1] = 128 | ((cp >> 12) & 63)
                out[w + 2] = 128 | ((cp >> 6) & 63)
                out[w + 3] = 128 | (cp & 63)
                w += 4
    return w


# ── JSON parser (jp: ptr[int] of 3 words: [0]=data_addr, [1]=pos, [2]=len) ───

def _jp_fail_at(jp: ptr[int], pos: int, what: str) -> None:
    s: ptr[u8] = jp[0]
    line = 1
    lastnl = -1
    q = 0
    while q < pos:
        if s[q] == 10:
            line += 1
            lastnl = q
        q += 1
    col = pos - lastnl
    msg: ptr[u8] = rt.malloc(320)
    rt.snprintf_sii(msg, 320, "%s: line %d column %lld (char %lld)", what, line, col, pos)
    rt.pa_raise_c_ptr("ValueError", msg)


def _jp_fail_type(jp: ptr[int], what: str) -> None:
    msg: ptr[u8] = rt.malloc(256)
    rt.snprintf_si(msg, 256, "json: %s at offset %lld", what, jp[1])
    rt.pa_raise_c_ptr("ValueError", msg)


def _jp_other_value_start(c: int) -> int:
    if c == 34 or (c >= 48 and c <= 57) or c == 45 or c == 91 or c == 123 or c == 110:
        return 1
    return 0


def _jp_nonnum_value_start(jp: ptr[int]) -> int:
    pos = jp[1]
    end = jp[2]
    if pos >= end:
        return 0
    s: ptr[u8] = jp[0]
    c: int = s[pos]
    if c == 110:
        if end - pos >= 4 and rt.strncmp(jp[0] + pos, "null", 4) == 0:
            return 1
        return 0
    if c == 34 or (c >= 48 and c <= 57) or c == 91 or c == 123:
        return 1
    return 0


def _jp_ws(jp: ptr[int]) -> None:
    s: ptr[u8] = jp[0]
    jp[1] = _rt_jp_ws(s, jp[2], jp[1])


def _jp_open(jp: ptr[int], ch: int, typed_what: str) -> None:
    _jp_ws(jp)
    pos = jp[1]
    end = jp[2]
    s: ptr[u8] = jp[0]
    if pos < end and s[pos] == ch:
        jp[1] = pos + 1
        return
    if pos < end and _jp_other_value_start(s[pos]) != 0:
        _jp_fail_type(jp, typed_what)
        return
    _jp_fail_at(jp, pos, "Expecting value")


def _jp_string_fail(jp: ptr[int], strstart: int) -> None:
    s: ptr[u8] = jp[0]
    total = jp[2]
    q = jp[1]
    while q < total:
        c: int = s[q]
        if c == 34:
            break
        if c < 32:
            _jp_fail_at(jp, q, "Invalid control character at")
        if c == 92:
            jp[1] = q
            if q + 1 >= total:
                _jp_fail_at(jp, strstart, "Unterminated string starting at")
            e: int = s[q + 1]
            if e == 117:
                upos = q + 1
                cp = _rt_jp_hex4(s, total, q + 2)
                if cp < 0:
                    _jp_fail_at(jp, upos, "Invalid \\uXXXX escape")
                q += 6
                if cp >= 55296 and cp <= 56319:
                    if total - q >= 6 and s[q] == 92 and s[q + 1] == 117:
                        lpos = q + 1
                        lo = _rt_jp_hex4(s, total, q + 2)
                        if lo < 0:
                            _jp_fail_at(jp, lpos, "Invalid \\uXXXX escape")
                        if lo < 56320 or lo > 57343:
                            _jp_fail_type(jp, "invalid surrogate pair")
                        q += 6
                    else:
                        _jp_fail_type(jp, "unpaired surrogate")
                elif cp >= 56320 and cp <= 57343:
                    _jp_fail_type(jp, "unpaired surrogate")
            elif (e == 34 or e == 92 or e == 47 or e == 98 or
                  e == 102 or e == 110 or e == 114 or e == 116):
                q += 2
            else:
                _jp_fail_at(jp, q, "Invalid \\escape")
            continue
        q += 1
    _jp_fail_at(jp, strstart, "Unterminated string starting at")


def _jp_string(jp: ptr[int], key_ctx: int) -> int:
    _jp_ws(jp)
    s: ptr[u8] = jp[0]
    total = jp[2]
    pos = jp[1]
    strstart = pos
    if pos >= total or s[pos] != 34:
        if key_ctx != 0:
            _jp_fail_at(jp, pos, "Expecting property name enclosed in double quotes")
        if pos < total and _jp_other_value_start(s[pos]) != 0:
            _jp_fail_type(jp, "expected string")
        _jp_fail_at(jp, pos, "Expecting value")
    info: ptr[int] = rt.pa_host_dict_buf()
    ok = _rt_jp_str_measure(s, total, pos, info)
    if ok == 0:
        jp[1] = pos + 1
        _jp_string_fail(jp, strstart)
    close_pos = info[0]
    dlen = info[1]
    flags = info[2]
    body_start = pos + 1
    jp[1] = close_pos + 1
    if (flags & 1) == 0:
        if (flags & 2) != 0:
            res: int = rt.str_new(jp[0] + body_start, dlen)
            return res
        res_a: int = rt.str_new_ascii(jp[0] + body_start, dlen)
        return res_a
    alloc_n = dlen if dlen > 0 else 1
    heap_buf = 0
    buf: ptr[u8] = rt.pa_host_stat_buf(0)
    if alloc_n > 256:
        buf = rt.malloc(alloc_n)
        heap_buf = 1
    wrote = _rt_jp_str_unescape(s, body_start, close_pos, buf, dlen)
    if wrote != dlen:
        if heap_buf != 0:
            rt.free(buf)
        rt.panic_c("invalid json unescape output")
    out: int = rt.str_new(buf, wrote)
    if heap_buf != 0:
        rt.free(buf)
    return out


def _jp_parse_i64(jp: ptr[int], start: int, n: int) -> int:
    s: ptr[u8] = jp[0]
    neg = 1 if s[start] == 45 else 0
    off = neg
    digits = n - neg
    if digits > 19:
        _jp_fail_type(jp, "integer out of int64 range")
    u = 0
    i = off
    while i < n:
        dig: int = s[start + i] - 48
        if digits == 19 and i == n - 1:
            if u > 922337203685477580:
                _jp_fail_type(jp, "integer out of int64 range")
            if u == 922337203685477580:
                if neg != 0:
                    if dig > 8:
                        _jp_fail_type(jp, "integer out of int64 range")
                    jp[1] = start + n
                    if dig == 8:
                        return -9223372036854775807 - 1
                    return -(u * 10 + dig)
                if dig > 7:
                    _jp_fail_type(jp, "integer out of int64 range")
        u = u * 10 + dig
        i += 1
    jp[1] = start + n
    if neg != 0:
        return -u
    return u


def _jp_int(jp: ptr[int]) -> int:
    _jp_ws(jp)
    s: ptr[u8] = jp[0]
    start = jp[1]
    res = _rt_jp_num_scan(s, jp[2], start)
    isfloat = res & 1
    n = res >> 1
    if n == 0:
        if _jp_nonnum_value_start(jp) != 0:
            _jp_fail_type(jp, "expected integer")
        _jp_fail_at(jp, start, "Expecting value")
    if isfloat != 0:
        _jp_fail_type(jp, "expected integer")
    return _jp_parse_i64(jp, start, n)


def _jp_float(jp: ptr[int]) -> float:
    _jp_ws(jp)
    pos = jp[1]
    end = jp[2]
    if end - pos >= 3 and rt.strncmp(jp[0] + pos, "NaN", 3) == 0:
        jp[1] = pos + 3
        return 0.0 / 0.0
    if end - pos >= 8 and rt.strncmp(jp[0] + pos, "Infinity", 8) == 0:
        jp[1] = pos + 8
        return 1.0 / 0.0
    if end - pos >= 9 and rt.strncmp(jp[0] + pos, "-Infinity", 9) == 0:
        jp[1] = pos + 9
        return -1.0 / 0.0
    s: ptr[u8] = jp[0]
    res = _rt_jp_num_scan(s, end, pos)
    n = res >> 1
    if n == 0:
        if _jp_nonnum_value_start(jp) != 0:
            _jp_fail_type(jp, "expected float")
        _jp_fail_at(jp, pos, "Expecting value")
    heap_tok = 0
    tok: ptr[u8] = rt.pa_host_stat_buf(0)
    if n + 1 > 256:
        tok = rt.malloc(n + 1)
        heap_tok = 1
    rt.memcpy(tok, jp[0] + pos, n)
    tok[n] = 0
    v = rt.strtod(tok, 0)
    if heap_tok != 0:
        rt.free(tok)
    jp[1] = pos + n
    return v


def _jp_bool(jp: ptr[int]) -> int:
    _jp_ws(jp)
    pos = jp[1]
    end = jp[2]
    s: ptr[u8] = jp[0]
    if end - pos >= 4 and rt.strncmp(jp[0] + pos, "true", 4) == 0:
        jp[1] = pos + 4
        return 1
    if end - pos >= 5 and rt.strncmp(jp[0] + pos, "false", 5) == 0:
        jp[1] = pos + 5
        return 0
    if pos < end and _jp_other_value_start(s[pos]) != 0:
        _jp_fail_type(jp, "expected bool")
    _jp_fail_at(jp, pos, "Expecting value")
    return 0


def _jp_value(jp: ptr[int], d: ptr[u8], pos: int, n: int) -> int:
    _jp_ws(jp)
    t: int = d[pos]
    s: ptr[u8] = jp[0]
    end = jp[2]
    if t == 40:
        k: int = d[pos + 1]
        if k == 108:
            cpos = pos + 2
            cn = n - 3
            c0: int = d[cpos]
            kind = 1 if _desc_heap(d, cpos) != 0 else (4 if c0 == 102 else 0)
            out: ptr[PaList] = rt.pa_list_new(0, kind)
            out_a: int = out
            rt.pa_rc_temp(out_a)
            _gc_pin(out_a)
            _jp_open(jp, 91, "expected list")
            _jp_ws(jp)
            if jp[1] < end and s[jp[1]] == 93:
                jp[1] = jp[1] + 1
                _gc_unpin(out_a)
                rt.pa_rc_temp_take(out_a)
                return out_a
            while True:
                v = _jp_value(jp, d, cpos, cn)
                rt.pa_list_append(out, v, kind)
                _jp_ws(jp)
                if jp[1] < end and s[jp[1]] == 44:
                    comma = jp[1]
                    jp[1] = comma + 1
                    _jp_ws(jp)
                    if jp[1] < end and s[jp[1]] == 93:
                        _jp_fail_at(jp, comma, "Illegal trailing comma before end of array")
                    continue
                break
            if jp[1] >= end or s[jp[1]] != 93:
                _jp_fail_at(jp, jp[1], "Expecting ',' delimiter")
            jp[1] = jp[1] + 1
            _gc_unpin(out_a)
            rt.pa_rc_temp_take(out_a)
            return out_a
        if k == 100:
            if d[pos + 2] != 115:
                rt.pa_raise_c("ValueError", "json: bad type descriptor")
            cpos = pos + 3
            cn = n - 4
            vown = _desc_heap(d, cpos)
            out_d: ptr[PaDict] = rt.pa_dict_new(1, 1, vown, -1, -1)
            out_da: int = out_d
            rt.pa_rc_temp(out_da)
            _gc_pin(out_da)
            _jp_open(jp, 123, "expected dict")
            _jp_ws(jp)
            if jp[1] < end and s[jp[1]] == 125:
                jp[1] = jp[1] + 1
                _gc_unpin(out_da)
                rt.pa_rc_temp_take(out_da)
                return out_da
            while True:
                key = _jp_string(jp, 1)
                _gc_pin(key)
                _jp_ws(jp)
                if jp[1] >= end or s[jp[1]] != 58:
                    _jp_fail_at(jp, jp[1], "Expecting ':' delimiter")
                jp[1] = jp[1] + 1
                v = _jp_value(jp, d, cpos, cn)
                rt.pa_dict_set(out_d, key, v)
                _gc_unpin(key)
                _jp_ws(jp)
                if jp[1] < end and s[jp[1]] == 44:
                    comma = jp[1]
                    jp[1] = comma + 1
                    _jp_ws(jp)
                    if jp[1] < end and s[jp[1]] == 125:
                        _jp_fail_at(jp, comma, "Illegal trailing comma before end of object")
                    continue
                break
            if jp[1] >= end or s[jp[1]] != 125:
                _jp_fail_at(jp, jp[1], "Expecting ',' delimiter")
            jp[1] = jp[1] + 1
            _gc_unpin(out_da)
            rt.pa_rc_temp_take(out_da)
            return out_da
        if k == 116:
            dpos = 2
            count = 0
            any_heap = 0
            all_heap = 1
            while dpos + 1 < n:
                cl = _desc_len(d, pos + dpos)
                count += 1
                if _desc_heap(d, pos + dpos) != 0:
                    any_heap = 1
                else:
                    all_heap = 0
                dpos += cl
            kind = 1 if all_heap != 0 else (2 if any_heap != 0 else 0)
            out_t: ptr[PaList] = rt.pa_list_new(count, kind)
            out_ta: int = out_t
            rt.pa_rc_temp(out_ta)
            _gc_pin(out_ta)
            _jp_open(jp, 91, "expected tuple")
            dpos = 2
            idx = 0
            _jp_ws(jp)
            if jp[1] < end and s[jp[1]] == 93:
                if count != 0:
                    _jp_fail_type(jp, "tuple length mismatch")
                jp[1] = jp[1] + 1
                _gc_unpin(out_ta)
                rt.pa_rc_temp_take(out_ta)
                return out_ta
            while True:
                if idx >= count:
                    _jp_fail_type(jp, "tuple length mismatch")
                cl = _desc_len(d, pos + dpos)
                v = _jp_value(jp, d, pos + dpos, cl)
                rt.pa_list_append(out_t, v, kind)
                dpos += cl
                idx += 1
                _jp_ws(jp)
                if jp[1] < end and s[jp[1]] == 44:
                    comma = jp[1]
                    jp[1] = comma + 1
                    _jp_ws(jp)
                    if jp[1] < end and s[jp[1]] == 93:
                        _jp_fail_at(jp, comma, "Illegal trailing comma before end of array")
                    continue
                break
            if jp[1] >= end or s[jp[1]] != 93:
                _jp_fail_at(jp, jp[1], "Expecting ',' delimiter")
            jp[1] = jp[1] + 1
            if idx != count:
                _jp_fail_type(jp, "tuple length mismatch")
            _gc_unpin(out_ta)
            rt.pa_rc_temp_take(out_ta)
            return out_ta
        rt.pa_raise_c("ValueError", "json: bad type descriptor")
        return 0
    if t == 115:
        return _jp_string(jp, 0)
    if t == 105:
        return _jp_int(jp)
    if t == 102:
        return _f64_to_i64(_jp_float(jp))
    if t == 98:
        return _jp_bool(jp)
    if t == 110:
        _jp_ws(jp)
        cur = jp[1]
        if end - cur >= 4 and rt.strncmp(jp[0] + cur, "null", 4) == 0:
            jp[1] = cur + 4
            return 0
        if cur < end and _jp_other_value_start(s[cur]) != 0:
            _jp_fail_type(jp, "expected null")
        _jp_fail_at(jp, cur, "Expecting value")
        return 0
    rt.pa_raise_c("ValueError", "json: bad type descriptor")
    return 0


def pa_json_loads(text: ptr[PaStr], desc: ptr[PaStr]) -> int:
    jp: ptr[int] = rt.malloc(24)
    td: int = text.data
    jp[0] = td
    jp[1] = 0
    jp[2] = text.len
    dd: ptr[u8] = desc.data
    v = _jp_value(jp, dd, 0, desc.len)
    _jp_ws(jp)
    if jp[1] != jp[2]:
        _jp_fail_at(jp, jp[1], "Extra data")
    rt.free(jp)
    return v


def _jp_dyn_object(jp: ptr[int], depth: int) -> int:
    out: ptr[PaDict] = rt.pa_dict_new(1, 1, 2, -1, -1)
    out_a: int = out
    rt.pa_rc_temp(out_a)
    _gc_pin(out_a)
    s: ptr[u8] = jp[0]
    end = jp[2]
    _jp_open(jp, 123, "expected dict")
    _jp_ws(jp)
    if jp[1] < end and s[jp[1]] == 125:
        jp[1] = jp[1] + 1
        _gc_unpin(out_a)
        rt.pa_rc_temp_take(out_a)
        return out_a
    while True:
        key = _jp_string(jp, 1)
        _gc_pin(key)
        rt.pa_rc_temp(key)
        _jp_ws(jp)
        if jp[1] >= end or s[jp[1]] != 58:
            _jp_fail_at(jp, jp[1], "Expecting ':' delimiter")
        jp[1] = jp[1] + 1
        v = _jp_dyn_value(jp, depth + 1)
        rt.pa_dict_set(out, key, v)
        rt.pa_rc_temp_take(key)
        _gc_unpin(key)
        _jp_ws(jp)
        if jp[1] < end and s[jp[1]] == 44:
            comma = jp[1]
            jp[1] = comma + 1
            _jp_ws(jp)
            if jp[1] < end and s[jp[1]] == 125:
                _jp_fail_at(jp, comma, "Illegal trailing comma before end of object")
            continue
        break
    if jp[1] >= end or s[jp[1]] != 125:
        _jp_fail_at(jp, jp[1], "Expecting ',' delimiter")
    jp[1] = jp[1] + 1
    _gc_unpin(out_a)
    rt.pa_rc_temp_take(out_a)
    return out_a


def _jp_dyn_array(jp: ptr[int], depth: int) -> int:
    out: ptr[PaList] = rt.pa_list_new(0, 2)
    out_a: int = out
    rt.pa_rc_temp(out_a)
    _gc_pin(out_a)
    s: ptr[u8] = jp[0]
    end = jp[2]
    _jp_open(jp, 91, "expected list")
    _jp_ws(jp)
    if jp[1] < end and s[jp[1]] == 93:
        jp[1] = jp[1] + 1
        _gc_unpin(out_a)
        rt.pa_rc_temp_take(out_a)
        return out_a
    while True:
        v = _jp_dyn_value(jp, depth + 1)
        rt.pa_list_append(out, v, 2)
        _jp_ws(jp)
        if jp[1] < end and s[jp[1]] == 44:
            comma = jp[1]
            jp[1] = comma + 1
            _jp_ws(jp)
            if jp[1] < end and s[jp[1]] == 93:
                _jp_fail_at(jp, comma, "Illegal trailing comma before end of array")
            continue
        break
    if jp[1] >= end or s[jp[1]] != 93:
        _jp_fail_at(jp, jp[1], "Expecting ',' delimiter")
    jp[1] = jp[1] + 1
    _gc_unpin(out_a)
    rt.pa_rc_temp_take(out_a)
    return out_a


def _jp_dyn_number(jp: ptr[int]) -> int:
    s: ptr[u8] = jp[0]
    start = jp[1]
    res = _rt_jp_num_scan(s, jp[2], start)
    isfloat = res & 1
    n = res >> 1
    if n == 0:
        _jp_fail_at(jp, start, "Expecting value")
    if isfloat == 0:
        return _jp_parse_i64(jp, start, n)
    heap_tok = 0
    tok: ptr[u8] = rt.pa_host_stat_buf(0)
    if n + 1 > 256:
        tok = rt.malloc(n + 1)
        heap_tok = 1
    rt.memcpy(tok, jp[0] + start, n)
    tok[n] = 0
    d = rt.strtod(tok, 0)
    if heap_tok != 0:
        rt.free(tok)
    jp[1] = start + n
    return rt.pa_any_from_f64(d)


def _jp_dyn_literal(jp: ptr[int]) -> int:
    pos = jp[1]
    end = jp[2]
    if end - pos >= 4 and rt.strncmp(jp[0] + pos, "true", 4) == 0:
        jp[1] = pos + 4
        return rt.pa_dyn_bool(1)
    if end - pos >= 5 and rt.strncmp(jp[0] + pos, "false", 5) == 0:
        jp[1] = pos + 5
        return rt.pa_dyn_bool(0)
    if end - pos >= 4 and rt.strncmp(jp[0] + pos, "null", 4) == 0:
        jp[1] = pos + 4
        return rt.pa_dyn_none()
    _jp_fail_at(jp, pos, "Expecting value")
    return 0


def _jp_dyn_value(jp: ptr[int], depth: int) -> int:
    _json_check_depth(depth)
    _jp_ws(jp)
    pos = jp[1]
    end = jp[2]
    if pos >= end:
        _jp_fail_at(jp, pos, "Expecting value")
    s: ptr[u8] = jp[0]
    c: int = s[pos]
    if c == 123:
        return _jp_dyn_object(jp, depth)
    if c == 91:
        return _jp_dyn_array(jp, depth)
    if c == 34:
        return _jp_string(jp, 0)
    if c == 116 or c == 102 or c == 110:
        return _jp_dyn_literal(jp)
    if c == 78 or c == 73 or (c == 45 and end - pos >= 9 and rt.strncmp(jp[0] + pos, "-Infinity", 9) == 0):
        return rt.pa_any_from_f64(_jp_float(jp))
    if c == 45 or (c >= 48 and c <= 57):
        return _jp_dyn_number(jp)
    _jp_fail_at(jp, pos, "Expecting value")
    return 0


def pa_json_parse(text: ptr[PaStr]) -> int:
    jp: ptr[int] = rt.malloc(24)
    td: int = text.data
    jp[0] = td
    jp[1] = 0
    jp[2] = text.len
    v = _jp_dyn_value(jp, 0)
    _jp_ws(jp)
    if jp[1] != jp[2]:
        _jp_fail_at(jp, jp[1], "Extra data")
    rt.free(jp)
    return v


def pa_json_load(f: ptr) -> int:
    text: ptr[PaStr] = rt.pa_file_read(f, -1)
    v = pa_json_parse(text)
    rt.pa_rc_dec(text)
    return v


# ── Dynamic JSON helper dispatch (from runtime_selfhost_json_finish.c) ───────

def _json_type_error(fname: str, what: str) -> None:
    msg: ptr[u8] = rt.malloc(160)
    rt.snprintf_cc(msg, 160, "json.%s(): %s", fname, what)
    rt.pa_raise_c_ptr("TypeError", msg)


def _json_get_value(v: int, key: int, found: ptr[int], has_def: int) -> int:
    sb1: int = rt.pa_host_stat_buf(1)
    kb_p: ptr[int] = sb1
    kb_p[0] = 0
    has_box = rt.pa_any_int_box_value(key, kb_p)
    kbox = kb_p[0]
    if has_box != 0:
        key = kbox
    jc = _json_classify(v)
    if jc == 6:
        d: ptr[PaDict] = v
        kh: int = d.key_kind
        kjc = _json_classify(key)
        if kh == 1:
            if kjc != 3:
                if has_def != 0:
                    found[0] = 0
                    return 0
                _json_type_error("get", "object keys are strings")
        elif kh == 0 or kh == 2:
            if kjc != 0:
                if has_def != 0:
                    found[0] = 0
                    return 0
                _json_type_error("get", "object keys are ints")
        out_p: ptr[int] = sb1 + 8
        out_p[0] = 0
        hit = rt.pa_dict_try_get(d, key, out_p)
        out_v = out_p[0]
        if hit != 0:
            found[0] = 1
            rt.pa_rc_inc_unknown(out_v)
            return out_v
        found[0] = 0
        return 0
    if jc == 5:
        if _json_classify(key) != 0:
            if has_def != 0:
                found[0] = 0
                return 0
            _json_type_error("get", "array index must be an int")
        l: ptr[PaList] = v
        i = key
        if i < 0:
            i = i + l.len
        if i < 0 or i >= l.len:
            found[0] = 0
            return 0
        found[0] = 1
        out_v = rt.pa_list_get(l, i)
        rt.pa_rc_inc_unknown(out_v)
        return out_v
    if jc == 3:
        if _json_classify(key) != 0:
            if has_def != 0:
                found[0] = 0
                return 0
            _json_type_error("get", "string index must be an int")
        s: ptr[PaStr] = v
        if key < -s.pub or key >= s.pub:
            found[0] = 0
            return 0
        found[0] = 1
        ch_s: int = rt.pa_str_char_at(s, key)
        return ch_s
    if has_def != 0:
        found[0] = 0
        return 0
    _json_type_error("get", "value is not an object or array")
    return 0


def _json_get_op(v: int, key: int, has_def: int, def_v: int, fname_kind: int) -> int:
    sb1: int = rt.pa_host_stat_buf(1)
    found: ptr[int] = sb1 + 16
    found[0] = 0
    r = _json_get_value(v, key, found, has_def)
    hit = found[0]
    if hit != 0:
        return r
    if has_def != 0:
        rt.pa_rc_inc_unknown(def_v)
        return def_v
    if fname_kind == 1:
        return 0
    jc = _json_classify(v)
    if jc == 5:
        rt.pa_raise_c("IndexError", "json.get(): array index out of range")
    elif jc == 6:
        rt.pa_raise_c("KeyError", "json.get(): key not found")
    else:
        _json_type_error("get", "value is not an object or array")
    return 0


def _json_as_int(v: int) -> int:
    jc = _json_classify(v)
    if jc == 0:
        return v
    if jc == 8:
        return _read_i64(v)
    if jc == 2:
        return _read_i64(v)
    _json_type_error("as_int", "value is not an int")
    return 0


def _json_as_double(v: int) -> float:
    jc = _json_classify(v)
    if jc == 0:
        return float(v)
    if jc == 8:
        return float(_read_i64(v))
    if jc == 2:
        return float(_read_i64(v))
    if jc == 4:
        return _read_f64(v)
    _json_type_error("as_float", "value is not a number")
    return 0.0


def _json_truthy(v: int) -> int:
    jc = _json_classify(v)
    if jc == 0:
        return 1 if v != 0 else 0
    if jc == 1:
        return 0
    if jc == 2:
        return 1 if _read_i64(v) != 0 else 0
    if jc == 3:
        s: ptr[PaStr] = v
        return 1 if s.len != 0 else 0
    if jc == 5:
        l: ptr[PaList] = v
        return 1 if l.len != 0 else 0
    if jc == 6:
        d: ptr[PaDict] = v
        return 1 if d.len != 0 else 0
    if jc == 4:
        return 1 if _read_f64(v) != 0.0 else 0
    if jc == 7:
        return rt.pa_big_truth(v)
    if jc == 8:
        return 1 if _read_i64(v) != 0 else 0
    return 1


def _json_type_name(v: int) -> int:
    jc = _json_classify(v)
    if jc == 0 or jc == 7 or jc == 8:
        res: int = rt.str_new_ascii_c("int", 3)
        return res
    if jc == 1:
        res: int = rt.str_new_ascii_c("null", 4)
        return res
    if jc == 2:
        res: int = rt.str_new_ascii_c("bool", 4)
        return res
    if jc == 3:
        res: int = rt.str_new_ascii_c("str", 3)
        return res
    if jc == 4:
        res: int = rt.str_new_ascii_c("float", 5)
        return res
    if jc == 5:
        res: int = rt.str_new_ascii_c("list", 4)
        return res
    if jc == 6:
        res: int = rt.str_new_ascii_c("dict", 4)
        return res
    res_u: int = rt.str_new_ascii_c("unknown", 7)
    return res_u


def _json_len_op(v: int) -> int:
    jc = _json_classify(v)
    if jc == 3:
        s: ptr[PaStr] = v
        return s.pub
    if jc == 5:
        l: ptr[PaList] = v
        return l.len
    if jc == 6:
        d: ptr[PaDict] = v
        return d.len
    if jc == 7 or jc == 8:
        return 1
    _json_type_error("len", "value has no len()")
    return 0


def pa_json_op(op: int, a: int, b: int, c: int) -> int:
    if op == 1:
        return _json_get_op(a, b, 0, 0, 0)
    if op == 2:
        return _json_get_op(a, b, 1, c, 0)
    if op == 3:
        return _json_get_op(a, b, 0, 0, 1)
    if op == 4:
        return _json_len_op(a)
    if op == 5:
        if _json_classify(a) != 6:
            _json_type_error("keys", "value is not an object")
        res_k: int = rt.pa_dict_keys(a)
        return res_k
    if op == 6:
        return _json_type_name(a)
    if op == 7:
        return 1 if _json_classify(a) == 1 else 0
    if op == 8:
        if _json_classify(a) != 3:
            _json_type_error("as_str", "value is not a string")
        rt.pa_rc_inc(a)
        return a
    if op == 9:
        return _json_as_int(a)
    if op == 10:
        return _f64_to_i64(_json_as_double(a))
    if op == 11:
        return _json_truthy(a)
    if op == 12:
        return rt.pa_dyn_none()
    if op == 13:
        return rt.pa_dyn_bool(1 if a != 0 else 0)
    if op == 14:
        if _json_classify(a) != 6:
            _json_type_error("as_dict", "value is not an object")
        rt.pa_rc_inc(a)
        return a
    if op == 15:
        if _json_classify(a) != 5:
            _json_type_error("as_list", "value is not an array")
        rt.pa_rc_inc(a)
        return a
    if op == 16:
        if b == 0:
            _json_type_error("path", "path must be a list of str")
        keys: ptr[PaList] = b
        kdata: ptr[int] = keys.data
        klen = keys.len
        cur = a
        owned = 0
        sb1: int = rt.pa_host_stat_buf(1)
        found: ptr[int] = sb1 + 16
        i = 0
        while i < klen:
            key = kdata[i]
            if _json_classify(key) != 3:
                _json_type_error("path", "path must be a list of str")
            found[0] = 0
            nxt = _json_get_value(cur, key, found, 0)
            if found[0] == 0:
                if owned != 0:
                    rt.pa_rc_dec_unknown(cur)
                rt.pa_raise_c("KeyError", "json.path(): key not found")
            if owned != 0:
                rt.pa_rc_dec_unknown(cur)
            cur = nxt
            owned = 1
            i += 1
        if owned == 0:
            rt.pa_rc_inc_unknown(cur)
        return cur
    rt.pa_raise_c("ValueError", "json: bad helper opcode")
    return 0
