# Self-hosted list allocation, lifecycle, mutation, and suffix ops (Phase 4 Wave D).
#
# Replaces bootstrap/runtime_selfhost_list_finish.c.
# Functions already ported in list_core_mod.py are intentionally omitted.
cimport rt_abi as rt


# PyAdamasList offsets


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _rd32u(addr: int) -> int:
    p: ptr[i32] = addr
    v: int = p[0]
    return v & 0xFFFFFFFF


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _wr8(addr: int, v: int) -> None:
    p: ptr[u8] = addr
    p[0] = v


def _bits_from_f64(v: float) -> int:
    p: ptr[float] = rt.malloc(8)
    p[0] = v
    b = _rd64(p)
    rt.free(p)
    return b


def _is_heap_val(v: int) -> int:
    if v >= 0 and v < 65536:
        return 0
    if rt.pa_nanbox_on != 0 and v < 0:
        tag = (v >> 48) & 0xFFFF
        if tag == 0xFFF8:
            return 1
        if rt.pa_nanbox_int_tag != 0 or tag == 0xFFF9 or tag == 0xFFFA:
            return 0
    if rt.rc_index_off == 0:
        r: int = rt.rc_index_has(v - 32)
        return 1 if r != 0 else 0
    r = rt.pa_unknown_is_heap_slow(v)
    return 1 if r != 0 else 0


def _gc_insert_barrier(v: int) -> None:
    if rt.pa_gc_incr_mark_fast != 0 and v != 0:
        if _is_heap_val(v) != 0:
            rt.pa_gc_write_barrier(v)


def _clear_itup(l: int) -> None:
    h = l - 32
    _wr8(h + 25, _rd8(h + 25) & (255 - 64))


def _list_own_kind(k: int) -> int:
    if k == 1:
        return 1
    if k == 2 or k == 3:
        return 2
    return 0


def _list_kind_heap(k: int) -> int:
    if k == 0 or k == 1 or k == 4:
        return k
    return 2


def _own_inc(own: int, v: int) -> None:
    if own == 0 or v == 0:
        return
    if own == 1:
        rt.pa_rc_inc(v)
    else:
        rt.pa_rc_inc_unknown(v)


def _own_dec(own: int, v: int) -> None:
    if own == 0 or v == 0:
        return
    if own == 1:
        rt.pa_rc_dec(v)
    else:
        rt.pa_rc_dec_unknown(v)


def _own_gc_unref(own: int, v: int) -> None:
    if own == 0 or v == 0:
        return
    if own == 1:
        rt.pa_gc_unref_child(v)
    elif _is_heap_val(v) != 0:
        rt.pa_gc_unref_child(v)


def _float_store_bits(v: int, heap: int) -> int:
    if heap == 4:
        return v
    if heap == 0:
        return _bits_from_f64(float(v))
    d: float = rt.pa_any_to_f64(v)
    return _bits_from_f64(d)


def _bits_reserve(l: int, ncap: int) -> None:
    nwords = (ncap + 63) >> 6
    owords = _rd64(l + 40)
    if nwords <= owords:
        return
    _clear_itup(l)
    nb: int = rt.calloc(nwords, 8)
    if nb == 0:
        rt.panic_c("out of memory")
    old = _rd64(l + 32)
    if old != 0:
        if owords > 0:
            rt.memcpy(nb, old, owords * 8)
        rt.free(old)
    _wr64(l + 32, nb)
    _wr64(l + 40, nwords)


def _release_range(l: int, kind: int, a: int, b: int) -> None:
    own = _list_own_kind(kind)
    if own == 0 or a >= b:
        return
    data = _rd64(l + 16)
    if own == 1:
        rt.pa_rc_dec_heap_batch(data + a * 8, b - a)
        return
    bits = _rd64(l + 32)
    i = a
    while i < b:
        ev = _rd64(data + i * 8)
        if own == 2 and bits != 0:
            w = _rd64(bits + (i >> 6) * 8)
            if ((w >> (i & 63)) & 1) != 0:
                rt.pa_rc_dec(ev)
        else:
            _own_dec(own, ev)
        i += 1


def _suffix_finish(l: int, lo: int, hi: int) -> None:
    keep = hi - lo
    if keep > 0 and lo > 0:
        d = _rd64(l + 16)
        if keep == 1:
            _wr64(d, _rd64(d + lo * 8))
        elif keep <= 4:
            k = 0
            while k < keep:
                _wr64(d + k * 8, _rd64(d + (lo + k) * 8))
                k += 1
        else:
            rt.memmove(d, d + lo * 8, keep * 8)
    _wr64(l + 0, keep)
    pa_list_drop_bits(l)


# ── Public exports ───────────────────────────────────────────────────────────

def pa_list_buf_pool_shutdown() -> None:
    return


def pa_list_drop_bits(l: int) -> None:
    bits = _rd64(l + 32)
    if bits != 0:
        rt.free(bits)
        _wr64(l + 32, 0)
        _wr64(l + 40, 0)


def list_buf_grow(l: int, ncap: int) -> int:
    data = _rd64(l + 16)
    cap = _rd64(l + 8)
    if data == 0 and cap == 0:
        g = ncap if ncap >= 4 else 4
        nd: int = rt.malloc(g * 8)
        if nd == 0:
            rt.panic_c("out of memory")
        _wr64(l + 16, nd)
        _wr64(l + 8, g)
        return nd
    _clear_itup(l)
    if ncap < cap:
        ncap = cap
    inline_p = l + 48
    if data == inline_p:
        nd = rt.malloc(ncap * 8)
        if nd == 0:
            rt.panic_c("out of memory")
        if cap > 0:
            rt.memcpy(nd, data, cap * 8)
    elif rt.pa_gc_mark_active() != 0:
        nd = rt.malloc(ncap * 8)
        if nd == 0:
            rt.panic_c("out of memory")
        if cap > 0:
            rt.memcpy(nd, data, cap * 8)
        rt.pa_gc_defer_free(data)
    else:
        nd = rt.realloc(data, ncap * 8)
        if nd == 0:
            rt.panic_c("out of memory")
    _wr64(l + 16, nd)
    _wr64(l + 8, ncap)
    return nd


def list_destroy_slow(p: int) -> None:
    ek = _rd64(p + 24)
    ln = _rd64(p + 0)
    data = _rd64(p + 16)
    inline_p = p + 48
    if ek == 5:
        a = _rd64(p + 32)
        owner = _rd64(a)
        if owner != 0:
            rt.pa_rc_dec(owner)
        else:
            i = 0
            while i < ln:
                while i < ln and _rd64(data + i * 8) <= 0:
                    i += 1
                first = i
                while i < ln and _rd64(data + i * 8) > 0:
                    i += 1
                if i > first:
                    rt.pa_rc_dec_heap_batch(data + first * 8, i - first)
        rt.pa_text_release(a)
        if data != inline_p and data != 0:
            rt.free(data)
        return
    own = 2 if ek == 3 else _list_own_kind(ek)
    if own == 1:
        if ln > 0:
            rt.pa_rc_dec_heap_batch(data, ln)
    elif own != 0:
        bits = _rd64(p + 32)
        i = 0
        while i < ln:
            ev = _rd64(data + i * 8)
            if own == 2 and bits != 0:
                if ((_rd64(bits + (i >> 6) * 8) >> (i & 63)) & 1) != 0:
                    rt.pa_rc_dec(ev)
            else:
                _own_dec(own, ev)
            i += 1
    pa_list_drop_bits(p)
    if data != inline_p and data != 0:
        rt.free(data)


def list_gc_release(p: int) -> None:
    ek = _rd64(p + 24)
    ln = _rd64(p + 0)
    data = _rd64(p + 16)
    if ek == 5:
        a = _rd64(p + 32)
        owner = _rd64(a)
        if owner != 0:
            rt.pa_gc_unref_child(owner)
            return
        i = 0
        while i < ln:
            ev = _rd64(data + i * 8)
            if ev > 0:
                rt.pa_gc_unref_child(ev)
            i += 1
        return
    own = 2 if ek == 3 else _list_own_kind(ek)
    if own == 0 or data == 0:
        return
    bits = _rd64(p + 32)
    i = 0
    while i < ln:
        ev = _rd64(data + i * 8)
        if own == 2 and bits != 0:
            if ((_rd64(bits + (i >> 6) * 8) >> (i & 63)) & 1) != 0:
                rt.pa_gc_unref_child(ev)
        else:
            _own_gc_unref(own, ev)
        i += 1


def list_new_slow(cap: int, elem_kind: int) -> int:
    if cap < 0:
        rt.panic_c("negative list capacity")
    if elem_kind < 0 or elem_kind > 4:
        rt.panic_c("invalid list element kind")
    untracked = 1 if (elem_kind == 0 or elem_kind == 4) else 0
    if untracked != 0 and cap == 0 and rt.pa_alloc_fast != 0:
        l: int = rt.pa_list_inline8_alloc_fast()
        _wr64(l + 0, 0)
        _wr64(l + 24, elem_kind)
        _wr64(l + 32, 0)
        _wr64(l + 40, 0)
        return l
    if cap >= 1 and cap <= 4:
        if untracked != 0:
            l = rt.rc_alloc_untracked_ex(48, 0, 0, 1, 32)
        else:
            l = rt.rc_alloc_ex(48, 0, 0, 1, 32)
        _wr64(l + 8, 4)
        _wr64(l + 16, l + 48)
    elif cap <= 8:
        if untracked != 0:
            l = rt.rc_alloc_untracked_ex(48, 0, 0, 1, 64)
        else:
            l = rt.rc_alloc_ex(48, 0, 0, 1, 64)
        _wr64(l + 8, 8)
        _wr64(l + 16, l + 48)
    else:
        if untracked != 0:
            l = rt.rc_alloc_untracked(48, 0, 0, 1)
        else:
            l = rt.rc_alloc(48, 0, 0, 1)
        _wr64(l + 8, 0)
        _wr64(l + 16, 0)
        list_buf_grow(l, cap)
    _wr64(l + 0, 0)
    _wr64(l + 24, elem_kind)
    _wr64(l + 32, 0)
    _wr64(l + 40, 0)
    return l


def pa_list_new_filled(n: int, elem_kind: int, a: int, b: int, c: int, d: int) -> int:
    if n < 0 or n > 4:
        rt.panic_c("bad filled list size")
    if elem_kind == 0:
        l: int = rt.rc_alloc_untracked_ex(48, 0, 0, 1, 64)
    else:
        l = rt.rc_alloc_ex(48, 0, 0, 1, 64)
    _wr64(l + 0, n)
    _wr64(l + 8, 8)
    _wr64(l + 24, elem_kind)
    _wr64(l + 32, 0)
    _wr64(l + 40, 0)
    data = l + 48
    _wr64(l + 16, data)
    _wr64(data, a)
    if n > 1:
        _wr64(data + 8, b)
    if n > 2:
        _wr64(data + 16, c)
    if n > 3:
        _wr64(data + 24, d)
    return l


def pa_tuple_new_filled(n: int, elem_kind: int, a: int, b: int, c: int, d: int) -> int:
    if n < 0 or n > 4:
        rt.panic_c("bad filled tuple size")
    if elem_kind == 0:
        l: int = rt.rc_alloc_untracked_ex(48, 0, 0, 1, 64)
    else:
        l = rt.rc_alloc_ex(48, 0, 0, 1, 64)
    _wr64(l + 0, n)
    _wr64(l + 8, 8)
    _wr64(l + 24, elem_kind)
    _wr64(l + 32, 0)
    _wr64(l + 40, 0)
    data = l + 48
    _wr64(l + 16, data)
    _wr64(data, a)
    if n > 1:
        _wr64(data + 8, b)
    if n > 2:
        _wr64(data + 16, c)
    if n > 3:
        _wr64(data + 24, d)
    if elem_kind == 0:
        h = l - 32
        _wr8(h + 25, _rd8(h + 25) | 64)
    return l


def pa_list_append(l: int, v: int, heap: int) -> None:
    if heap != 0 and heap != 4:
        _gc_insert_barrier(v)
    if _rd64(l + 24) == 4 and heap != 4:
        v = _float_store_bits(v, heap)
        heap = 4
    ln = _rd64(l + 0)
    cap = _rd64(l + 8)
    if ln == cap:
        if cap == 8 and rt.pa_rt_list_grow64 != 0:
            ncap = 64
        elif cap == 8 and rt.pa_rt_list_grow32 != 0:
            ncap = 32
        else:
            ncap = cap * 2 if cap > 0 else 4
        list_buf_grow(l, ncap)
        if _rd64(l + 32) != 0:
            _bits_reserve(l, _rd64(l + 8))
    kind = _rd64(l + 24)
    v_is_heap = _is_heap_val(v) if heap == 2 else 0
    from_float = 0
    if kind != 2 and kind != heap:
        if kind == 3:
            _wr64(l + 24, (1 if v_is_heap != 0 else 0) if heap == 2 else heap)
        else:
            if heap == 2:
                vh = 2 if kind == 4 else (1 if v_is_heap != 0 else 0)
            else:
                vh = 4 if heap == 4 else heap
            if vh != kind:
                if kind == 0 or kind == 4:
                    rt.pa_rc_track(l)
                if kind == 4:
                    from_float = 1
                _wr64(l + 24, 2)
    new_kind = _rd64(l + 24)
    if heap == 2:
        pa_list_drop_bits(l)
    elif ln == 0 and new_kind == 2:
        _bits_reserve(l, _rd64(l + 8))
    if from_float != 0 and _rd64(l + 32) == 0:
        _bits_reserve(l, _rd64(l + 8))
    bits = _rd64(l + 32)
    if bits != 0:
        waddr = bits + (ln >> 6) * 8
        m = 1 << (ln & 63)
        is_h = v_is_heap if heap == 2 else (1 if heap == 1 else 0)
        if is_h != 0:
            _wr64(waddr, _rd64(waddr) | m)
        else:
            _wr64(waddr, _rd64(waddr) & (-1 - m))
    _wr64(_rd64(l + 16) + ln * 8, v)
    _wr64(l + 0, ln + 1)


def pa_list_self_suffix(l: int, lo: int, hi: int) -> int:
    if l == 0:
        return 0
    n = _rd64(l + 0)
    ek = _rd64(l + 24)
    valid = 1 if (lo >= 0 and lo <= hi and hi <= n) else 0
    if ek == 1 and valid != 0 and rt.pa_rc_slow_mode == 0:
        d = _rd64(l + 16)
        if lo > 0:
            rt.pa_rc_dec_heap_slice_fast(d, lo)
        if hi < n:
            rt.pa_rc_dec_heap_slice_fast(d + hi * 8, n - hi)
        _suffix_finish(l, lo, hi)
        return l
    own = 2 if ek == 3 else _list_own_kind(ek)
    if valid == 0:
        _release_range(l, own, 0, n)
        _wr64(l + 0, 0)
        pa_list_drop_bits(l)
        return l
    if own == 1:
        rt.pa_rc_dec_heap_batch_ranges(_rd64(l + 16), 0, lo, hi, n)
    else:
        _release_range(l, own, 0, lo)
        _release_range(l, own, hi, n)
    _suffix_finish(l, lo, hi)
    return l


def pa_list_extend(dst: int, src: int) -> None:
    slen = _rd64(src + 0)
    dk = _rd64(dst + 24)
    sk = _rd64(src + 24)
    if slen != 0 and dk != sk and (dk == 4 or sk == 4):
        dlen = _rd64(dst + 0)
        rt.pa_list_slice_assign(dst, dlen, dlen, 1, src)
        return
    if dst != src and slen > 0 and ((dk == 0 and sk == 0) or (dk == 4 and sk == 4)):
        dlen = _rd64(dst + 0)
        cap = _rd64(dst + 8)
        if dlen + slen > cap:
            ncap = cap if cap > 0 else 4
            while ncap < dlen + slen:
                ncap *= 2
            list_buf_grow(dst, ncap)
            if _rd64(dst + 32) != 0:
                _bits_reserve(dst, _rd64(dst + 8))
        rt.memcpy(_rd64(dst + 16) + dlen * 8, _rd64(src + 16), slen * 8)
        _wr64(dst + 0, dlen + slen)
        return
    snap = 0
    sv = _rd64(src + 16)
    if dst == src:
        snap = rt.malloc((slen if slen > 0 else 1) * 8)
        if snap == 0:
            rt.panic_c("out of memory")
        if slen > 0:
            rt.memcpy(snap, sv, slen * 8)
        sv = snap
    skh = _list_kind_heap(sk)
    pk = 2 if sk == 3 else sk
    i = 0
    while i < slen:
        v = _rd64(sv + i * 8)
        rt.pa_list_prep(dst, v, pk, 0)
        pa_list_append(dst, v, skh)
        i += 1
    if snap != 0:
        rt.free(snap)


def pa_list_inplace_repeat(l: int, n: int) -> None:
    ln = _rd64(l + 0)
    if n <= 0:
        rt.pa_list_set_len(l, 0)
        return
    if ln == 0 or n == 1:
        return
    if ln > 9223372036854775807 // n:
        rt.panic_c("list repeat: result too large")
    total = ln * n
    rk = _rd64(l + 24)
    own = 2 if rk == 3 else _list_own_kind(rk)
    if total > _rd64(l + 8):
        list_buf_grow(l, total)
    data = _rd64(l + 16)
    rep = 1
    while rep < n:
        base = rep * ln
        i = 0
        while i < ln:
            v = _rd64(data + i * 8)
            _own_inc(own, v)
            _wr64(data + (base + i) * 8, v)
            i += 1
        rep += 1
    _wr64(l + 0, total)
    if rk == 2:
        pa_list_drop_bits(l)


def pa_list_copy(src: int) -> int:
    ln = _rd64(src + 0)
    ek = _rd64(src + 24)
    l = rt.pa_list_new(ln, ek)
    pa_list_extend(l, src)
    return l


def pa_list_reversed(src: int) -> int:
    n = _rd64(src + 0)
    sk = _rd64(src + 24)
    sow = _list_own_kind(sk)
    skh = _list_kind_heap(sk)
    l = rt.pa_list_new(n, sk)
    sd = _rd64(src + 16)
    i = n - 1
    while i >= 0:
        v = _rd64(sd + i * 8)
        if sow == 1 or sow == 2:
            _own_inc(sow, v)
        pa_list_append(l, v, skh)
        i -= 1
    return l


def pa_list_insert(l: int, i: int, v: int, heap: int) -> None:
    if heap != 0 and heap != 4:
        _gc_insert_barrier(v)
    if _rd64(l + 24) == 4 and heap != 4:
        v = _float_store_bits(v, heap)
        heap = 4
    ln = _rd64(l + 0)
    if i < 0:
        i += ln
    if i < 0:
        i = 0
    if i > ln:
        i = ln
    cap = _rd64(l + 8)
    if ln == cap:
        list_buf_grow(l, cap * 2 if cap > 0 else 4)
    if _rd64(l + 24) == 2:
        pa_list_drop_bits(l)
    rt.pa_list_store_kind(l, i, v, heap)
    data = _rd64(l + 16)
    if i < ln:
        rt.memmove(data + (i + 1) * 8, data + i * 8, (ln - i) * 8)
    _wr64(data + i * 8, v)
    _wr64(l + 0, ln + 1)


def pa_list_del_index(l: int, i: int) -> None:
    if l == 0:
        rt.pa_raise_c("TypeError", "del: expected a list")
    ln = _rd64(l + 0)
    if i < 0:
        i += ln
    if i < 0 or i >= ln:
        rt.pa_raise_c("IndexError", "list index out of range")
    ek = _rd64(l + 24)
    if ek == 2:
        pa_list_drop_bits(l)
    own = 2 if ek == 3 else _list_own_kind(ek)
    data = _rd64(l + 16)
    v = _rd64(data + i * 8)
    tail_n = ln - i - 1
    if tail_n > 0:
        rt.memmove(data + i * 8, data + (i + 1) * 8, tail_n * 8)
    _wr64(l + 0, ln - 1)
    _own_dec(own, v)


# ── Native list[int] binary heap leaf kernels (stdlib/heapq.py fast path) ────

def _heapq_siftup_min(data: ptr[int], n: int, pos: int) -> None:
    item = data[pos]
    child = (pos << 1) + 1
    while child < n:
        right = child + 1
        cv = data[child]
        if right < n:
            rv = data[right]
            if rv < cv:
                child = right
                cv = rv
        if cv < item:
            data[pos] = cv
            pos = child
            child = (pos << 1) + 1
        else:
            break
    data[pos] = item


def _heapq_siftup_max(data: ptr[int], n: int, pos: int) -> None:
    item = data[pos]
    child = (pos << 1) + 1
    while child < n:
        right = child + 1
        cv = data[child]
        if right < n:
            rv = data[right]
            if rv > cv:
                child = right
                cv = rv
        if cv > item:
            data[pos] = cv
            pos = child
            child = (pos << 1) + 1
        else:
            break
    data[pos] = item


def pa_heapq_push(l: int, item: int) -> None:
    if l == 0:
        return
    n = _rd64(l + 0)
    cap = _rd64(l + 8)
    if n >= cap:
        ncap = cap * 2 if cap >= 4 else 4
        list_buf_grow(l, ncap)
    else:
        _clear_itup(l)
    data: ptr[int] = _rd64(l + 16)
    _wr64(l + 0, n + 1)
    pos = n
    while pos > 0:
        parent = (pos - 1) >> 1
        pv = data[parent]
        if item < pv:
            data[pos] = pv
            pos = parent
        else:
            break
    data[pos] = item


def pa_heapq_push_max(l: int, item: int) -> None:
    if l == 0:
        return
    n = _rd64(l + 0)
    cap = _rd64(l + 8)
    if n >= cap:
        ncap = cap * 2 if cap >= 4 else 4
        list_buf_grow(l, ncap)
    else:
        _clear_itup(l)
    data: ptr[int] = _rd64(l + 16)
    _wr64(l + 0, n + 1)
    pos = n
    while pos > 0:
        parent = (pos - 1) >> 1
        pv = data[parent]
        if item > pv:
            data[pos] = pv
            pos = parent
        else:
            break
    data[pos] = item


def pa_heapq_pop(l: int) -> int:
    if l == 0:
        rt.pa_raise_c("IndexError", "index out of range")
    n = _rd64(l + 0)
    if n == 0:
        rt.pa_raise_c("IndexError", "index out of range")
    _clear_itup(l)
    data: ptr[int] = _rd64(l + 16)
    n1 = n - 1
    _wr64(l + 0, n1)
    last = data[n1]
    if n1 == 0:
        return last
    top = data[0]
    pos = 0
    child = 1
    while child < n1:
        right = child + 1
        cv = data[child]
        if right < n1:
            rv = data[right]
            if rv < cv:
                child = right
                cv = rv
        if cv < last:
            data[pos] = cv
            pos = child
            child = (pos << 1) + 1
        else:
            break
    data[pos] = last
    return top


def pa_heapq_pop_max(l: int) -> int:
    if l == 0:
        rt.pa_raise_c("IndexError", "index out of range")
    n = _rd64(l + 0)
    if n == 0:
        rt.pa_raise_c("IndexError", "index out of range")
    _clear_itup(l)
    data: ptr[int] = _rd64(l + 16)
    n1 = n - 1
    _wr64(l + 0, n1)
    last = data[n1]
    if n1 == 0:
        return last
    top = data[0]
    pos = 0
    child = 1
    while child < n1:
        right = child + 1
        cv = data[child]
        if right < n1:
            rv = data[right]
            if rv > cv:
                child = right
                cv = rv
        if cv > last:
            data[pos] = cv
            pos = child
            child = (pos << 1) + 1
        else:
            break
    data[pos] = last
    return top


def pa_heapq_heapify(l: int) -> None:
    if l == 0:
        return
    n = _rd64(l + 0)
    if n < 2:
        return
    _clear_itup(l)
    data: ptr[int] = _rd64(l + 16)
    i = (n - 2) >> 1
    while i >= 0:
        _heapq_siftup_min(data, n, i)
        i -= 1


def pa_heapq_heapify_max(l: int) -> None:
    if l == 0:
        return
    n = _rd64(l + 0)
    if n < 2:
        return
    _clear_itup(l)
    data: ptr[int] = _rd64(l + 16)
    i = (n - 2) >> 1
    while i >= 0:
        _heapq_siftup_max(data, n, i)
        i -= 1


def pa_heapq_pushpop(l: int, item: int) -> int:
    if l == 0:
        return item
    n = _rd64(l + 0)
    if n == 0:
        return item
    data: ptr[int] = _rd64(l + 16)
    top = data[0]
    if top < item:
        _clear_itup(l)
        data[0] = item
        _heapq_siftup_min(data, n, 0)
        return top
    return item


def pa_heapq_replace(l: int, item: int) -> int:
    if l == 0:
        rt.pa_raise_c("IndexError", "index out of range")
    n = _rd64(l + 0)
    if n == 0:
        rt.pa_raise_c("IndexError", "index out of range")
    _clear_itup(l)
    data: ptr[int] = _rd64(l + 16)
    top = data[0]
    data[0] = item
    _heapq_siftup_min(data, n, 0)
    return top


def pa_heapq_pushpop_max(l: int, item: int) -> int:
    if l == 0:
        return item
    n = _rd64(l + 0)
    if n == 0:
        return item
    data: ptr[int] = _rd64(l + 16)
    top = data[0]
    if top > item:
        _clear_itup(l)
        data[0] = item
        _heapq_siftup_max(data, n, 0)
        return top
    return item


def pa_heapq_replace_max(l: int, item: int) -> int:
    if l == 0:
        rt.pa_raise_c("IndexError", "index out of range")
    n = _rd64(l + 0)
    if n == 0:
        rt.pa_raise_c("IndexError", "index out of range")
    _clear_itup(l)
    data: ptr[int] = _rd64(l + 16)
    top = data[0]
    data[0] = item
    _heapq_siftup_max(data, n, 0)
    return top


# ── Native list[int] bisect leaf kernels (stdlib/bisect.py fast path) ────────

def pa_bisect_left(l: int, x: int, lo: int, hi: int) -> int:
    if lo < 0:
        rt.pa_raise_c("ValueError", "lo must be non-negative")
    n = _rd64(l + 0)
    if hi == -1:
        hi = n
    data: ptr[int] = _rd64(l + 16)
    while lo < hi:
        mid = lo + ((hi - lo) >> 1)
        if mid >= n:
            rt.pa_raise_c("IndexError", "list index out of range")
        if data[mid] < x:
            lo = mid + 1
        else:
            hi = mid
    return lo


def pa_bisect_right(l: int, x: int, lo: int, hi: int) -> int:
    if lo < 0:
        rt.pa_raise_c("ValueError", "lo must be non-negative")
    n = _rd64(l + 0)
    if hi == -1:
        hi = n
    data: ptr[int] = _rd64(l + 16)
    while lo < hi:
        mid = lo + ((hi - lo) >> 1)
        if mid >= n:
            rt.pa_raise_c("IndexError", "list index out of range")
        if x < data[mid]:
            hi = mid
        else:
            lo = mid + 1
    return lo
