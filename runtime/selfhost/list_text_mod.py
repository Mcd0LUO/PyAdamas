# Self-hosted packed string-vector arena list operations (Phase 4).
# Replaces bootstrap/runtime_selfhost_list_text_finish.c with zero C bridge.
cimport rt_abi as rt


# PaTextArena layout (verified via offsetof):
#   owner=0, used=8, live=16, capacity=24, borrowed=32 (PaStr 32B), bytes=64
# PA_STRVEC_KIND = 5
# PaList layout: len=0, cap=8, data=16, elem_kind=24, heap_bits=32, bits_cap=40
# PaRcHeader: rc=16(u32), size=20(u32), kind=24(u8), marked=25(u8)


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _rd32u(addr: int) -> int:
    p: ptr[u32] = addr
    return p[0] & 4294967295


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _text_word(off: int, n: int, pub: int) -> int:
    sign = -9223372036854775807 - 1
    return sign | ((pub & 32767) << 48) | ((n & 65535) << 32) | (off & 4294967295)


def _text_fits(ln: int, pub: int) -> int:
    if ln >= 0 and ln <= 65535 and pub >= 0 and pub <= 32767:
        return 1
    return 0


def _text_can_take(s_addr: int) -> int:
    if s_addr == 0 or rt.pa_rc_atomic_enabled != 0:
        return 0
    hdr = s_addr - 32
    rc = _rd32u(hdr + 16)
    kind = _rd8(hdr + 24)
    marked = _rd8(hdr + 25)
    size = _rd32u(hdr + 20)
    is_view = 1 if ((marked & 64) != 0 and size == 40) else 0
    if rc == 1 and kind == 0 and is_view == 0:
        return _text_fits(_rd64(s_addr + 8), _rd64(s_addr))
    return 0


def _text_size(word: int) -> int:
    return ((word >> 32) & 65535) + 1


def _text_store(a_addr: int, off: int, bytes_addr: int, n: int, pub: int) -> int:
    if n > 0:
        rt.memcpy(a_addr + 64 + off, bytes_addr, n)
    dst: ptr[u8] = a_addr + 64 + off + n
    dst[0] = 0
    return _text_word(off, n, pub)


def _text_push(a_addr: int, bytes_addr: int, n: int, pub: int) -> int:
    off = _rd64(a_addr + 8)
    _wr64(a_addr + 8, off + n + 1)
    _wr64(a_addr + 16, _rd64(a_addr + 16) + n + 1)
    return _text_store(a_addr, off, bytes_addr, n, pub)


def _text_read(a_addr: int, word: int, scratch: int) -> int:
    if word >= 0:
        return word
    pub = (word >> 48) & 32767
    ln = (word >> 32) & 65535
    off = word & 4294967295
    owner = _rd64(a_addr)
    base = _rd64(owner + 24) if owner != 0 else (a_addr + 64)
    _wr64(scratch, pub)
    _wr64(scratch + 8, ln)
    _wr64(scratch + 16, 0)
    _wr64(scratch + 24, base + off)
    return scratch


def _gc_insert_barrier(v: int) -> None:
    if rt.pa_gc_incr_mark_fast != 0:
        rt.pa_gc_write_barrier(v)


def _strvec_space(l_addr: int, need: int) -> int:
    a = _rd64(l_addr + 32)
    llen = _rd64(l_addr)
    ek = _rd64(l_addr + 24)
    if a == 0 and (rt.pa_strvec_enabled == 0 or ek != 1 or llen < 64):
        return 0
    if a != 0 and _rd64(a + 8) + need <= _rd64(a + 24):
        return a
    b = 0
    if a != 0:
        used = _rd64(a + 8)
        live = _rd64(a + 16)
        dead = used - live
        if dead > used // 2 and dead > llen:
            b = rt.pa_text_reserve(0, live + need)
            if b == 0:
                return 0
            data: ptr[int] = _rd64(l_addr + 16)
            tmp: int = rt.malloc(32)
            j = 0
            while j < llen:
                v = data[j]
                if v < 0:
                    _text_read(a, v, tmp)
                    data[j] = _text_push(b, _rd64(tmp + 24), _rd64(tmp + 8), _rd64(tmp))
                j += 1
            rt.free(tmp)
            rt.pa_text_release(a)
        else:
            b = rt.pa_text_reserve(a, need)
            if b == 0:
                return 0
    else:
        b = rt.pa_text_reserve(0, need)
        if b == 0:
            return 0
    _wr64(l_addr + 32, b)
    _wr64(l_addr + 24, 5)
    return b


def _strvec_put(l_addr: int, i: int, s_addr: int) -> int:
    if rt.pa_strvec_enabled == 0 or _text_can_take(s_addr) == 0:
        return 0
    sln = _rd64(s_addr + 8)
    spub = _rd64(s_addr)
    sd = _rd64(s_addr + 24)
    nbytes = sln + 1
    data: ptr[int] = _rd64(l_addr + 16)
    old = data[i]
    if old < 0 and _text_size(old) == nbytes:
        data[i] = _text_store(_rd64(l_addr + 32), old & 4294967295, sd, sln, spub)
    else:
        a = _strvec_space(l_addr, nbytes)
        if a == 0:
            return 0
        data = _rd64(l_addr + 16)
        old = data[i]
        data[i] = _text_push(a, sd, sln, spub)
        if old < 0:
            _wr64(a + 16, _rd64(a + 16) - _text_size(old))
    if old >= 0:
        rt.pa_rc_dec(old)
    rt.pa_rc_dec(s_addr)
    return 1


def pa_strvec_set(l_addr: int, i: int, value: int) -> None:
    llen = _rd64(l_addr)
    if i < 0:
        i += llen
    if i < 0 or i >= llen:
        rt.pa_raise_c("IndexError", "list assignment index out of range")
    ek = _rd64(l_addr + 24)
    data: ptr[int] = _rd64(l_addr + 16)
    if ek == 1 and value != 0 and rt.pa_strvec_enabled != 0 and rt.pa_rc_atomic_enabled == 0:
        if _rd32u(value - 32 + 16) > 2:
            prev = data[i]
            _gc_insert_barrier(value)
            data[i] = value
            rt.pa_rc_dec(prev)
            return
    if ek != 5 and (ek != 1 or _rd64(l_addr + 32) != 0 or rt.pa_strvec_enabled == 0):
        rt.pa_list_set(l_addr, i, value, 1)
        return
    if _strvec_put(l_addr, i, value) != 0:
        return
    _gc_insert_barrier(value)
    old = data[i]
    data[i] = value
    if old < 0:
        a = _rd64(l_addr + 32)
        new_live = _rd64(a + 16) - _text_size(old)
        _wr64(a + 16, new_live)
        if new_live == 0:
            rt.pa_text_release(a)
            _wr64(l_addr + 32, 0)
            _wr64(l_addr + 24, 1)
    else:
        rt.pa_rc_dec(old)


def pa_strvec_append(l_addr: int, value: int, kind: int) -> None:
    ek = _rd64(l_addr + 24)
    llen = _rd64(l_addr)
    if ek != 5 and (rt.pa_strvec_enabled == 0 or ek != 1 or llen < 64 or _rd64(l_addr + 32) != 0):
        rt.pa_list_append(l_addr, value, kind)
        return
    cap = _rd64(l_addr + 8)
    if llen == cap:
        rt.list_buf_grow(l_addr, cap * 2)
    _wr64(l_addr, llen + 1)
    data: ptr[int] = _rd64(l_addr + 16)
    data[llen] = 0
    pa_strvec_set(l_addr, llen, value)


def pa_strvec_get(l_addr: int, i: int) -> int:
    llen = _rd64(l_addr)
    if i < 0:
        i += llen
    if i < 0 or i >= llen:
        rt.pa_raise_c("IndexError", "list index out of range")
    data: ptr[int] = _rd64(l_addr + 16)
    word = data[i]
    if word >= 0 or _rd64(l_addr + 24) != 5:
        return word
    a = _rd64(l_addr + 32)
    return _text_read(a, word, a + 32)


def pa_strvec_snapshot(l_addr: int, i: int) -> int:
    s = pa_strvec_get(l_addr, i)
    if _rd64(l_addr + 24) == 5:
        a = _rd64(l_addr + 32)
        if s == a + 32:
            s = rt.str_new(_rd64(s + 24), _rd64(s + 8))
            rt.pa_rc_temp(s)
    return s


def pa_strvec_push_span(l_addr: int, bytes_addr: int, n: int) -> None:
    if rt.pa_strvec_enabled != 0 and _rd64(l_addr) >= 64 and n >= 0 and n <= 65535:
        pub = rt.str_count_cp(bytes_addr, n)
        if _text_fits(n, pub) != 0:
            a = _strvec_space(l_addr, n + 1)
            if a != 0:
                llen = _rd64(l_addr)
                cap = _rd64(l_addr + 8)
                if llen == cap:
                    rt.list_buf_grow(l_addr, cap * 2)
                data: ptr[int] = _rd64(l_addr + 16)
                data[llen] = _text_push(a, bytes_addr, n, pub)
                _wr64(l_addr, llen + 1)
                return
    s: int = rt.str_new(bytes_addr, n)
    pa_strvec_append(l_addr, s, 1)
