# Non-leaf self-hosted core list operations module replacing:
#   bootstrap/runtime_selfhost_list_core.c
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _own_kind(k: int) -> int:
    return 0 if k == 4 else k


def _own_inc(own: int, v: int) -> None:
    if v == 0:
        return
    if own == 1:
        rt.pa_rc_inc(v)
    elif own == 2:
        rt.pa_rc_inc_unknown(v)


def _own_dec(own: int, v: int) -> None:
    if v == 0:
        return
    if own == 1:
        rt.pa_rc_dec(v)
    elif own == 2:
        rt.pa_rc_dec_unknown(v)


def _nanbox_is_ptr(v: int) -> int:
    if rt.pa_nanbox_on == 0 and rt.pa_nanbox_int_tag == 0:
        return 0
    vu: u64 = v
    return 1 if ((vu >> 48) & 65535) == 65528 else 0


def _unknown_is_heap(v: int) -> int:
    if rt.pa_any_stats_on != 0:
        rt.pa_stat_unknown_is_heap = rt.pa_stat_unknown_is_heap + 1
    if _nanbox_is_ptr(v) != 0:
        return 1
    if rt.pa_nanbox_int_tag != 0 and v < 0:
        return 0
    vu: u64 = v
    if v == 0 or vu < 65536:
        return 0
    if rt.rc_index_off == 0:
        return rt.rc_index_has(v - 32)
    return rt.pa_unknown_is_heap_slow(v)


def _gc_insert_barrier(v: int) -> None:
    if rt.pa_gc_incr_mark_fast != 0:
        rt.pa_gc_write_barrier(v)


def _norm_idx(i: int, n: int) -> int:
    if i < 0:
        i = i + n
    if i < 0 or i >= n:
        return -1
    return i


def _grow_cap(cur: int, need: int) -> int:
    ncap = cur if cur > 0 else 4
    while ncap < need:
        ncap *= 2
    return ncap


def _clear_itup(l: ptr[PaList]) -> None:
    li: int = l
    hdr: ptr[PaRcHeader] = li - 32
    m: int = hdr.marked
    hdr.marked = m & 191  # ~64


def _bits_reserve(l: ptr[PaList], ncap: int) -> None:
    li: int = l
    nwords = (ncap + 63) >> 6
    owords = l.bits_cap
    if nwords <= owords:
        return
    _clear_itup(l)
    nb: ptr[u64] = rt.calloc(nwords, 8)
    if nb == 0:
        rt.panic_c("out of memory")
    old_hb = _rd64(li + 32)
    if old_hb != 0:
        rt.memcpy(nb, old_hb, owords * 8)
        rt.free(old_hb)
    l.heap_bits = nb
    l.bits_cap = nwords


def _bits_set_range(bits: ptr[u32], lo: int, hi: int) -> None:
    if lo >= hi:
        return
    i = lo
    while i < hi and (i & 31) != 0:
        widx = i >> 5
        mask: u32 = 1 << (i & 31)
        cur: u32 = bits[widx]
        bits[widx] = cur | mask
        i += 1
    while i + 32 <= hi:
        bits[i >> 5] = 4294967295
        i += 32
    while i < hi:
        widx2 = i >> 5
        mask2: u32 = 1 << (i & 31)
        cur2: u32 = bits[widx2]
        bits[widx2] = cur2 | mask2
        i += 1


def _fill_words(dst: ptr[int], n: int, v: int) -> None:
    i = 0
    while i < n:
        dst[i] = v
        i += 1


def _float_store_bits(v: int, heap: int) -> int:
    if heap == 4:
        return v
    d = float(v) if heap == 0 else rt.pa_any_to_f64(v)
    fp: ptr[float] = rt.malloc(8)
    fp[0] = d
    ip: ptr[int] = fp
    bits = ip[0]
    rt.free(fp)
    return bits


def pa_dyn_list_arg_check(l: ptr[PaList], want: int) -> None:
    v: int = l
    if want >= 16:
        if v == 0:
            return
        want -= 16
    if _unknown_is_heap(v) == 0:
        rt.pa_raise_c("TypeError", "list argument representation mismatch in dynamic call")
    hdr: ptr[PaRcHeader] = v - 32
    if hdr.kind != 1:
        rt.pa_raise_c("TypeError", "list argument representation mismatch in dynamic call")
    got = l.elem_kind
    if want == 3:
        if got == 0 or got == 4:
            rt.pa_raise_c("TypeError", "list argument representation mismatch in dynamic call")
        return
    if got != 2 and got != 3 and got != want:
        rt.pa_raise_c("TypeError", "list argument representation mismatch in dynamic call")


def pa_list_prep(l: ptr[PaList], v: int, vk: int, owned: int) -> None:
    kind = l.elem_kind
    vh = 0
    if vk == 2 and kind != 4 and kind != 2:
        vh = 1 if _unknown_is_heap(v) != 0 else 0
    if kind == 4 and vk != 4:
        if vk == 0:
            return
        if vk == 2:
            rt.pa_any_to_f64(v)
            return
        rt.pa_raise_c("TypeError", "list[float] cannot store non-float value")
        return
    nk = kind
    track = 0
    if kind == 3:
        if vk == 2:
            nk = 1 if vh != 0 else 0
        else:
            nk = vk
    elif vk == 2:
        khb = 1 if kind == 1 else 0
        if kind != 2 and (kind == 4 or khb != vh):
            if kind == 0 or kind == 4:
                track = 1
            nk = 2
    elif kind != vk:
        if kind == 0 or kind == 4:
            track = 1
        nk = 2
    if track != 0:
        rt.pa_rc_track(l)
    l.elem_kind = nk
    if owned == 0 and vk != 0 and vk != 4:
        _own_inc(nk, v)


def pa_list_store_kind(l: ptr[PaList], i: int, v: int, heap: int) -> None:
    li: int = l
    vh = (1 if _unknown_is_heap(v) != 0 else 0) if heap == 2 else (0 if heap == 4 else heap)
    k = l.elem_kind
    if k == 3:
        k = 2
    if k == 2:
        hb_addr = _rd64(li + 32)
        if hb_addr != 0:
            hb: ptr[u64] = hb_addr
            m: u64 = 1 << (i & 63)
            if vh != 0:
                hb[i >> 6] = hb[i >> 6] | m
            else:
                hb[i >> 6] = hb[i >> 6] & (m ^ 0xffffffffffffffff)
        return
    conflict = 0
    if heap == 2:
        khb = 1 if k == 1 else 0
        if k == 4 or khb != vh:
            conflict = 1
    elif k != heap:
        conflict = 1
    if conflict != 0:
        if k == 0 or k == 4:
            rt.pa_rc_track(l)
        if k == 4:
            _bits_reserve(l, l.cap)
        l.elem_kind = 2
        hb_addr2 = _rd64(li + 32)
        if hb_addr2 != 0:
            hb2: ptr[u64] = hb_addr2
            m2: u64 = 1 << (i & 63)
            if vh != 0:
                hb2[i >> 6] = hb2[i >> 6] | m2
            else:
                hb2[i >> 6] = hb2[i >> 6] & (m2 ^ 0xffffffffffffffff)


def pa_list_fill(l: ptr[PaList], v: int, n: int, heap: int) -> None:
    if l == 0 or n <= 0:
        return
    li: int = l
    kind = l.elem_kind
    if (heap == 0 or heap == 4) and (kind == heap or (kind == 3 and l.len == 0)):
        if l.len <= 9223372036854775807 - n:
            total = l.len + n
            if total > l.cap:
                rt.list_buf_grow(l, total)
            if kind == 3:
                l.elem_kind = heap
            da: int = _rd64(li + 16)
            _fill_words(da + l.len * 8, n, v)
            l.len = total
            return
    if heap == 1 and (kind == 1 or kind == 2 or (kind == 3 and l.len == 0)):
        if l.len <= 9223372036854775807 - n:
            total = l.len + n
            if total > l.cap:
                rt.list_buf_grow(l, total)
                if _rd64(li + 32) != 0:
                    _bits_reserve(l, l.cap)
            if kind == 3:
                l.elem_kind = 1
            elif kind == 2:
                if _rd64(li + 32) == 0 and l.len == 0:
                    _bits_reserve(l, l.cap)
                hb_addr = _rd64(li + 32)
                if hb_addr != 0:
                    _bits_set_range(hb_addr, l.len, total)
            _gc_insert_barrier(v)
            if v != 0:
                i = 0
                while i < n:
                    rt.pa_rc_inc(v)
                    i += 1
            da2: int = _rd64(li + 16)
            _fill_words(da2 + l.len * 8, n, v)
            l.len = total
            return
    i = 0
    while i < n:
        if heap == 1:
            rt.pa_rc_inc(v)
        rt.pa_list_append(l, v, heap)
        i += 1


def list_copy_range_slow(dst: ptr[PaList], src: ptr[PaList], lo: int, hi: int, heap: int) -> None:
    di: int = dst
    si: int = src
    if lo >= 0 and lo <= hi and hi <= src.len:
        n = hi - lo
        if n == 0:
            return
        if dst.len + n > dst.cap:
            ncap = _grow_cap(dst.cap, dst.len + n)
            rt.list_buf_grow(dst, ncap)
            if _rd64(di + 32) != 0:
                _bits_reserve(dst, dst.cap)
        kind = dst.elem_kind
        dd_a: int = _rd64(di + 16)
        sd_a: int = _rd64(si + 16)
        if (kind == 0 and heap == 0 and src.elem_kind == 0) or (kind == 4 and heap == 4 and src.elem_kind == 4):
            rt.memcpy(dd_a + dst.len * 8, sd_a + lo * 8, n * 8)
            dst.len = dst.len + n
        elif kind == 1 and heap == 1 and src.elem_kind == 1:
            dp: ptr[int] = dd_a + dst.len * 8
            rt.memcpy(dp, sd_a + lo * 8, n * 8)
            i = 0
            while i < n:
                rt.pa_rc_inc(dp[i])
                i += 1
            dst.len = dst.len + n
        else:
            sd: ptr[int] = sd_a
            i = 0
            while i < n:
                v = sd[lo + i]
                pa_list_prep(dst, v, heap, 0)
                rt.pa_list_append(dst, v, heap)
                i += 1
        return
    k = lo
    while k < hi:
        v = pa_list_get(src, k)
        pa_list_prep(dst, v, heap, 0)
        rt.pa_list_append(dst, v, heap)
        k += 1


def pa_list_slice_reuse_do(old: ptr[PaList], src: ptr[PaList], lo: int, hi: int, heap: int) -> int:
    if old == 0 or src == 0:
        return 0
    oi: int = old
    si: int = src
    hdr: ptr[PaRcHeader] = oi - 32
    rc_val: int = hdr.rc
    if old == src or rc_val != 1:
        return 0
    if old.elem_kind != 0 or _rd64(oi + 32) != 0:
        return 0
    if heap != 0 or src.elem_kind != 0:
        return 0
    if lo < 0 or lo > hi or hi > src.len:
        return 0
    n = hi - lo
    if n > old.cap:
        return 0
    if n > 0:
        sd_a: int = _rd64(si + 16)
        rt.memcpy(_rd64(oi + 16), sd_a + lo * 8, n * 8)
    old.len = n
    return oi


def pa_list_get(l: ptr[PaList], i: int) -> int:
    li: int = l
    idx = _norm_idx(i, l.len)
    if idx < 0:
        rt.pa_raise_c("IndexError", "list index out of range")
    d: ptr[int] = _rd64(li + 16)
    return d[idx]


def pa_tuple_dynamic_get(t: ptr[PaList], i: int, tags: ptr[PaStr]) -> int:
    ti: int = tags
    value = pa_list_get(t, i)
    idx = _norm_idx(i, t.len)
    if idx < 0 or idx >= tags.len:
        rt.pa_raise_c("TypeError", "tuple shape does not match descriptor")
    td: ptr[u8] = _rd64(ti + 24)
    ch: int = td[idx]
    if ch == 102:  # 'f'
        return rt.pa_dynamic_scalar(value, 1)
    if ch == 98:   # 'b'
        return rt.pa_dyn_bool(value)
    if ch == 110:  # 'n'
        return rt.pa_dyn_none()
    rt.pa_rc_inc_unknown(value)
    return value


def pa_list_set(l: ptr[PaList], i: int, v: int, heap: int) -> None:
    li: int = l
    _gc_insert_barrier(v)
    if l.elem_kind == 4 and heap != 4:
        v = _float_store_bits(v, heap)
        heap = 4
    idx = _norm_idx(i, l.len)
    if idx < 0:
        rt.pa_raise_c("IndexError", "list assignment index out of range")
    kind = 2 if l.elem_kind == 3 else _own_kind(l.elem_kind)
    d: ptr[int] = _rd64(li + 16)
    old = d[idx]
    d[idx] = v
    pa_list_store_kind(l, idx, v, heap)
    _own_dec(kind, old)


def pa_list_set_len(l: ptr[PaList], n: int) -> None:
    li: int = l
    if n < 0 or n > l.len:
        rt.panic_c("invalid list length")
    kind = 2 if l.elem_kind == 3 else _own_kind(l.elem_kind)
    drop = l.len - n
    if drop <= 0:
        return
    if kind == 0:
        l.len = n
        return
    snap: ptr[int] = rt.malloc(8 * drop)
    if snap == 0:
        rt.panic_c("out of memory")
    da: int = _rd64(li + 16)
    rt.memcpy(snap, da + n * 8, 8 * drop)
    l.len = n
    i = drop - 1
    while i >= 0:
        _own_dec(kind, snap[i])
        i -= 1
    rt.free(snap)
