# Self-hosted list scan/compare/repeat/slice and range/slice objects (Phase 4 Wave D).
#
# Replaces bootstrap/runtime_selfhost_containers.c,
# bootstrap/runtime_selfhost_list_compare_extra.c,
# bootstrap/runtime_selfhost_list_slice.c, and
# bootstrap/runtime_selfhost_slice_finish.c.
cimport rt_abi as rt



def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _rd32(addr: int) -> int:
    p: ptr[i32] = addr
    v: int = p[0]
    return v


def _wr32(addr: int, v: int) -> None:
    p: ptr[i32] = addr
    p[0] = v


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _f64_from_bits(bits: int) -> float:
    p: ptr[float] = rt.malloc(8)
    _wr64(p, bits)
    v: float = p[0]
    rt.free(p)
    return v


def _bits_from_f64(v: float) -> int:
    p: ptr[float] = rt.malloc(8)
    p[0] = v
    b = _rd64(p)
    rt.free(p)
    return b


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


def _gc_insert_barrier(v: int) -> None:
    if rt.pa_gc_incr_mark_fast != 0 and v != 0:
        if _is_heap_val(v) != 0:
            rt.pa_gc_write_barrier(v)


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


def _untag_ptr(v: int) -> int:
    if rt.pa_nanbox_on != 0 and v < 0 and ((v >> 48) & 0xFFFF) == 0xFFF8:
        return v & 0x0000FFFFFFFFFFFF
    return v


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


# ── Slice object helpers ─────────────────────────────────────────────────────

def pa_is_slice(obj: int) -> int:
    if obj == 0:
        return 0
    h = obj - 32
    if rt.rc_index_has(h) != 0:
        if _rd8(h + 24) != 1:
            return 0
    else:
        if rt.rc_index_off == 0:
            return 0
        if obj < 65536 and obj >= 0:
            return 0
        if (h & 15) != 0:
            return 0
        if _rd8(h + 24) != 1:
            return 0
    if _rd64(obj) != 4 or _rd64(obj + 24) != 0:
        return 0
    data = _rd64(obj + 16)
    if data == 0:
        return 0
    return 1 if _rd64(data) == rt.pa_sh_slice_marker_ptr else 0


def pa_slice_new(start: int, stop: int, step: int) -> int:
    l: int = rt.pa_list_new(4, 0)
    _wr64(l, 4)
    data = _rd64(l + 16)
    _wr64(data, rt.pa_sh_slice_marker_ptr)
    _wr64(data + 8, start)
    _wr64(data + 16, stop)
    _wr64(data + 24, step)
    return l


def pa_slice_field(obj: int, idx: int) -> int:
    if pa_is_slice(obj) == 0:
        rt.pa_raise_c("TypeError", "slice expected")
    if idx < 0 or idx > 2:
        return 0
    return _rd64(_rd64(obj + 16) + (1 + idx) * 8)


def slice_bounds(length: int, start: int, stop: int, step: int,
                 out_start: int, out_stop: int, out_step: int) -> None:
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
    _wr64(out_start, start)
    _wr64(out_stop, stop)
    _wr64(out_step, step)


def _slice_norm_step(step: int) -> int:
    if step == (-9223372036854775807 - 1):
        return 1
    if step == 0:
        rt.pa_raise_c("ValueError", "slice step cannot be zero")
    return step


def _slice_norm_start(length: int, start: int, step: int) -> int:
    has_start = 1 if start != (-9223372036854775807 - 1) else 0
    if step > 0:
        if has_start == 0:
            return 0
        if start < 0:
            start += length
        if start < 0:
            return 0
        if start > length:
            return length
        return start
    if has_start == 0:
        return length - 1
    if start < 0:
        start += length
    if start < 0:
        return -1
    if start >= length:
        return length - 1
    return start


def _slice_norm_stop(length: int, stop: int, step: int) -> int:
    has_stop = 1 if stop != (-9223372036854775807 - 1) else 0
    if step > 0:
        if has_stop == 0:
            return length
        if stop < 0:
            stop += length
        if stop < 0:
            return 0
        if stop > length:
            return length
        return stop
    if has_stop == 0:
        return -1
    if stop < 0:
        stop += length
    if stop < 0:
        return -1
    if stop >= length:
        return length - 1
    return stop


def slice_total(start: int, stop: int, step: int) -> int:
    if step > 0:
        if start >= stop:
            return 0
        return (stop - start + step - 1) // step
    if start <= stop:
        return 0
    return (start - stop + (-step) - 1) // (-step)


# ── Range helpers ────────────────────────────────────────────────────────────

def pa_range_new(start: int, stop: int, step: int) -> int:
    if step == 0:
        rt.pa_raise_c("ValueError", "range() arg 3 must not be zero")
    if step > 0:
        n = ((stop - start - 1) // step + 1) if stop > start else 0
    else:
        n = ((start - stop - 1) // (-step) + 1) if stop < start else 0
    r: int = rt.rc_alloc(32, 0, 0, 6)
    _wr64(r, start)
    _wr64(r + 8, stop)
    _wr64(r + 16, step)
    _wr64(r + 24, n)
    return r


def pa_range_contains(r: int, v: int) -> int:
    ln = _rd64(r + 24)
    if ln == 0:
        return 0
    start = _rd64(r)
    stop = _rd64(r + 8)
    step = _rd64(r + 16)
    if step > 0:
        if v < start or v >= stop:
            return 0
    else:
        if v > start or v <= stop:
            return 0
    return 1 if ((v - start) % step) == 0 else 0


def pa_range_sum_i64(r: int, start_v: int) -> int:
    ln = _rd64(r + 24)
    rs = _rd64(r)
    st = _rd64(r + 16)
    s = start_v
    i = 0
    while i < ln:
        s += rs + i * st
        i += 1
    return s


def pa_range_any(r: int) -> int:
    ln = _rd64(r + 24)
    rs = _rd64(r)
    st = _rd64(r + 16)
    i = 0
    while i < ln:
        if rs + i * st != 0:
            return 1
        i += 1
    return 0


def pa_range_all(r: int) -> int:
    ln = _rd64(r + 24)
    rs = _rd64(r)
    st = _rd64(r + 16)
    i = 0
    while i < ln:
        if rs + i * st == 0:
            return 0
        i += 1
    return 1


def pa_range_repr(r: int) -> int:
    buf: int = rt.malloc(96)
    start = _rd64(r)
    stop = _rd64(r + 8)
    step = _rd64(r + 16)
    if step == 1:
        n: int = rt.snprintf_ii(buf, 96, "range(%lld, %lld)", start, stop)
    else:
        n = rt.snprintf_iii(buf, 96, "range(%lld, %lld, %lld)", start, stop, step)
    res: int = rt.str_new(buf, n)
    rt.free(buf)
    return res


# ── List scan / equality ─────────────────────────────────────────────────────

def _eq_step(ka: int, a: int, kb: int, b: int, child_a: int) -> int:
    if ka == 0 and kb == 0:
        return 1 if a == b else 0
    if ka == 4 or kb == 4 or ka == 0 or kb == 0:
        return 1 if rt.pa_num_cmp_words(a, ka, b, kb) == 0 else 0
    if a == b:
        return 1
    cmp: int = rt.pa_num_cmp_words(a, 3, b, 3)
    if cmp != -3:
        return 1 if cmp == 0 else 0
    if _is_heap_val(a) == 0 or _is_heap_val(b) == 0:
        return 0
    a = _untag_ptr(a)
    b = _untag_ptr(b)
    ka_rc = _rd8(a - 32 + 24)
    kb_rc = _rd8(b - 32 + 24)
    if ka_rc == 5 and kb_rc == 5:
        fn: int = rt.pa_instance_dunder_fn(a, 0)
        if fn != 0:
            _gc_pin(a)
            _gc_pin(b)
            ok = 1 if rt.pa_call_fn2(fn, a, b) != 0 else 0
            _gc_unpin(b)
            _gc_unpin(a)
            return ok
        return 0
    if ka_rc == 0 and kb_rc == 0:
        return 1 if rt.pa_str_eq(a, b) != 0 else 0
    if ka_rc == 1 and kb_rc == 1:
        _wr64(child_a, a)
        _wr64(child_a + 8, b)
        _wr64(child_a + 16, 0)
        return -1
    return 0


def _eq_lists(init_a: int, init_b: int) -> int:
    cap = 16
    stack: int = rt.malloc(cap * 24)
    used = 0
    child: int = rt.malloc(24)
    _wr64(child, init_a)
    _wr64(child + 8, init_b)
    _wr64(child + 16, 0)
    result = -1
    ok = 0
    while 1 == 1:
        if result < 0:
            ca = _rd64(child)
            cb = _rd64(child + 8)
            if _rd64(ca) != _rd64(cb):
                ok = 0
                break
            dup = 0
            j = 0
            while j < used:
                fr = stack + j * 24
                if _rd64(fr) == ca and _rd64(fr + 8) == cb:
                    dup = 1
                    break
                j += 1
            if dup != 0:
                ok = 0
                break
            _gc_pin(ca)
            _gc_pin(cb)
            if used == cap:
                cap *= 2
                stack = rt.realloc(stack, cap * 24)
            fr = stack + used * 24
            _wr64(fr, ca)
            _wr64(fr + 8, cb)
            _wr64(fr + 16, 0)
            used += 1
        while used > 0:
            fr = stack + (used - 1) * 24
            fa = _rd64(fr)
            fb = _rd64(fr + 8)
            if _rd64(fa) != _rd64(fb):
                ok = 0
                result = -99
                break
            if _rd64(fr + 16) < _rd64(fa):
                break
            used -= 1
            _gc_unpin(fb)
            _gc_unpin(fa)
        if result == -99:
            break
        if used == 0:
            ok = 1
            break
        fr = stack + (used - 1) * 24
        fa = _rd64(fr)
        fb = _rd64(fr + 8)
        idx = _rd64(fr + 16)
        _wr64(fr + 16, idx + 1)
        result = _eq_step(
            _rd64(fa + 24),
            _rd64(_rd64(fa + 16) + idx * 8),
            _rd64(fb + 24),
            _rd64(_rd64(fb + 16) + idx * 8),
            child,
        )
        if result == 0:
            ok = 0
            break
    while used > 0:
        used -= 1
        fr = stack + used * 24
        _gc_unpin(_rd64(fr + 8))
        _gc_unpin(_rd64(fr))
    rt.free(child)
    rt.free(stack)
    return ok


def unknown_kind_value_eq(a: int, b: int, depth: int) -> int:
    child: int = rt.malloc(24)
    res = _eq_step(3, a, 3, b, child)
    if res >= 0:
        rt.free(child)
        return res
    ca = _rd64(child)
    cb = _rd64(child + 8)
    rt.free(child)
    return _eq_lists(ca, cb)


def list_value_eq(kind: int, a: int, b: int) -> int:
    if kind == 1:
        return 1 if rt.pa_str_eq(a, b) != 0 else 0
    if kind == 4:
        return 1 if rt.pa_big_cmp(a, b) == 0 else 0
    if kind == 2:
        return 1 if _f64_from_bits(a) == _f64_from_bits(b) else 0
    if kind == 3:
        return unknown_kind_value_eq(a, b, 0)
    if kind == 5:
        return 1 if rt.pa_num_cmp_i64_f64(b, _f64_from_bits(a)) == 0 else 0
    if kind == 6:
        return 1 if rt.pa_num_cmp_i64_f64(a, _f64_from_bits(b)) == 0 else 0
    if kind == 7 or kind == 8:
        ka = 4 if kind == 7 else 0
        return 1 if rt.pa_num_cmp_words(a, ka, b, 3) == 0 else 0
    return 1 if a == b else 0


def chain_elem_eq(kind: int, x: int, y: int, chain_a: int, clen: int, level: int) -> int:
    if kind == 115:
        return 1 if rt.pa_str_eq(x, y) != 0 else 0
    if kind == 98:
        return 1 if rt.pa_big_cmp(x, y) == 0 else 0
    if kind == 102:
        return 1 if _f64_from_bits(x) == _f64_from_bits(y) else 0
    if kind == 108:
        if level + 1 >= clen:
            return 1 if x == y else 0
        return chain_list_eq(x, y, chain_a, clen, level + 1)
    if kind == 100:
        if level + 1 >= clen:
            return 1 if x == y else 0
        return rt.chain_dict_eq(x, y, chain_a, clen, level + 1)
    if kind == 116:
        if level + 1 >= clen:
            return 1 if x == y else 0
        return rt.chain_set_eq(x, y, chain_a, clen, level + 1)
    if kind == 70:
        return 1 if rt.pa_num_cmp_i64_f64(y, _f64_from_bits(x)) == 0 else 0
    if kind == 73:
        return 1 if rt.pa_num_cmp_i64_f64(x, _f64_from_bits(y)) == 0 else 0
    if kind == 120:
        return unknown_kind_value_eq(x, y, 0)
    return 1 if x == y else 0


def chain_list_eq(a: int, b: int, chain_a: int, clen: int, level: int) -> int:
    if a == b:
        return 1
    if a == 0 or b == 0:
        return 0
    n = _rd64(a)
    if n != _rd64(b):
        return 0
    kind = _rd8(chain_a + level) if level < clen else 120
    ak = _rd64(a + 24)
    bk = _rd64(b + 24)
    ad = _rd64(a + 16)
    bd = _rd64(b + 16)
    i = 0
    while i < n:
        xa = _rd64(ad + i * 8)
        yb = _rd64(bd + i * 8)
        if kind == 120 and (ak == 4 or bk == 4):
            if rt.pa_num_cmp_words(xa, ak, yb, bk) != 0:
                return 0
        elif chain_elem_eq(kind, xa, yb, chain_a, clen, level) == 0:
            return 0
        i += 1
    return 1


def pa_list_eq(a: int, b: int, chain_s: int) -> int:
    if a == b:
        return 1
    if a == 0 or b == 0:
        return 0
    n = _rd64(a)
    if n != _rd64(b):
        return 0
    clen = _rd64(chain_s + 8)
    cdata = _rd64(chain_s + 24)
    if _rd64(a + 24) == 0 and _rd64(b + 24) == 0 and clen == 1 and _rd8(cdata) == 105:
        if n == 0:
            return 1
        return 1 if rt.memcmp(_rd64(a + 16), _rd64(b + 16), n * 8) == 0 else 0
    return chain_list_eq(a, b, cdata, clen, 0)


def pa_list_contains_i64(l: int, v: int) -> int:
    n = _rd64(l)
    d = _rd64(l + 16)
    i = 0
    while i < n:
        if _rd64(d + i * 8) == v:
            return 1
        i += 1
    return 0


def pa_list_contains_f64(l: int, v: float) -> int:
    n = _rd64(l)
    d = _rd64(l + 16)
    i = 0
    while i < n:
        if _f64_from_bits(_rd64(d + i * 8)) == v:
            return 1
        i += 1
    return 0


def pa_list_contains(l: int, v: int, kind: int) -> int:
    lk = _rd64(l + 24)
    if lk == 0 and kind == 0:
        return pa_list_contains_i64(l, v)
    n = _rd64(l)
    d = _rd64(l + 16)
    i = 0
    while i < n:
        ev = _rd64(d + i * 8)
        if lk == 4 and kind == 3:
            if rt.pa_num_cmp_words(ev, 4, v, 3) == 0:
                return 1
        elif list_value_eq(kind, ev, v) != 0:
            return 1
        i += 1
    return 0


def pa_list_index(l: int, v: int, kind: int, start: int, stop: int) -> int:
    n = _rd64(l)
    b = start
    e = stop
    if b < 0:
        b += n
    if b < 0:
        b = 0
    if e < 0:
        e += n
    if e > n:
        e = n
    lk = _rd64(l + 24)
    d = _rd64(l + 16)
    i = b
    while i < e:
        ev = _rd64(d + i * 8)
        if kind == 0:
            if ev == v:
                return i
        elif lk == 4 and kind == 3:
            if rt.pa_num_cmp_words(ev, 4, v, 3) == 0:
                return i
        elif list_value_eq(kind, ev, v) != 0:
            return i
        i += 1
    rt.pa_raise_c("ValueError", "value is not in list")
    return -1


def pa_list_count(l: int, v: int, kind: int) -> int:
    n = _rd64(l)
    lk = _rd64(l + 24)
    d = _rd64(l + 16)
    total = 0
    i = 0
    while i < n:
        ev = _rd64(d + i * 8)
        if kind == 0:
            if ev == v:
                total += 1
        elif lk == 4 and kind == 3:
            if rt.pa_num_cmp_words(ev, 4, v, 3) == 0:
                total += 1
        elif list_value_eq(kind, ev, v) != 0:
            total += 1
        i += 1
    return total


# ── List repeat / slice / slice assign / slice del ───────────────────────────

def pa_list_repeat(l: int, n: int) -> int:
    ln = _rd64(l) if l != 0 else 0
    kind = _rd64(l + 24) if l != 0 else 0
    if n <= 0 or ln == 0:
        res: int = rt.pa_list_new(0, kind)
        return res
    if ln > 9223372036854775807 // n:
        rt.panic_c("list repeat: result too large")
    total = ln * n
    pre = 0 if total > 1048576 else total
    out: int = rt.pa_list_new(pre, kind)
    if (kind == 0 or kind == 4) and pre == total:
        sd = _rd64(l + 16)
        od = _rd64(out + 16)
        nb = ln * 8
        rt.memcpy(od, sd, nb)
        filled = ln
        while filled < total:
            chunk = filled if filled <= total - filled else total - filled
            rt.memcpy(od + filled * 8, od, chunk * 8)
            filled += chunk
        _wr64(out, total)
        return out
    sd = _rd64(l + 16)
    ak = 2 if kind == 3 else kind
    own = _list_own_kind(kind)
    rep = 0
    while rep < n:
        i = 0
        while i < ln:
            v = _rd64(sd + i * 8)
            _own_inc(own, v)
            rt.pa_list_append(out, v, ak)
            i += 1
        rep += 1
    return out


def pa_list_slice(src: int, start: int, stop: int, step: int) -> int:
    slen = _rd64(src)
    st = _slice_norm_step(step)
    lo = _slice_norm_start(slen, start, st)
    hi = _slice_norm_stop(slen, stop, st)
    count = slice_total(lo, hi, st)
    ek = _rd64(src + 24)
    out: int = rt.pa_list_new(count, ek)
    if count == 0:
        return out
    sd = _rd64(src + 16)
    od = _rd64(out + 16)
    if (ek == 0 or ek == 4) and st == 1:
        rt.memcpy(od, sd + lo * 8, count * 8)
        _wr64(out, count)
        return out
    if ek == 1 and st == 1:
        rt.memcpy(od, sd + lo * 8, count * 8)
        i = 0
        while i < count:
            v = _rd64(od + i * 8)
            if v != 0:
                _gc_insert_barrier(v)
                rt.pa_rc_inc(v)
            i += 1
        _wr64(out, count)
        return out
    sk = _list_kind_heap(ek)
    sow = _list_own_kind(ek)
    i = lo
    if st > 0:
        while i < hi:
            v = _rd64(sd + i * 8)
            if sow == 1 or sow == 2:
                _own_inc(sow, v)
            rt.pa_list_append(out, v, sk)
            i += st
    else:
        while i > hi:
            v = _rd64(sd + i * 8)
            if sow == 1 or sow == 2:
                _own_inc(sow, v)
            rt.pa_list_append(out, v, sk)
            i += st
    return out


def pa_list_slice_assign(dst: int, start: int, stop: int, step: int, src: int) -> None:
    dlen = _rd64(dst)
    st = _slice_norm_step(step)
    lo = _slice_norm_start(dlen, start, st)
    hi = _slice_norm_stop(dlen, stop, st)
    if st > 0 and lo > hi:
        hi = lo
    n = slice_total(lo, hi, st)
    slen = _rd64(src)
    sv = _rd64(src + 16)
    if st != 1 and slen != n:
        msg: int = rt.malloc(128)
        rt.snprintf_ii(msg, 128,
                       "attempt to assign sequence of size %lld to extended slice of size %lld",
                       slen, n)
        rt.pa_raise_c_ptr("ValueError", msg)
    dk = _rd64(dst + 24)
    sk = _rd64(src + 24)
    if slen == 0:
        sk = dk
    converted = 0
    if dk != sk and (dk == 4 or sk == 4):
        if dk != 4 and dk != 2 and dk != 3:
            rt.pa_raise_c("TypeError", "cannot store floats in this list")
        converted = rt.pa_list_new(slen, 4 if dk == 4 else 2)
        rt.pa_rc_temp(converted)
        i = 0
        while i < slen:
            val = _rd64(sv + i * 8)
            if dk == 4:
                rt.pa_list_append(converted, val, sk)
            else:
                box: int = rt.pa_any_from_f64(_f64_from_bits(val))
                rt.pa_list_append(converted, box, 2)
            i += 1
        sv = _rd64(converted + 16)
        sk = _rd64(converted + 24)
    snap = 0
    if src == dst:
        snap = rt.malloc((slen if slen > 0 else 1) * 8)
        if snap == 0:
            rt.panic_c("out of memory")
        if slen > 0:
            rt.memcpy(snap, _rd64(src + 16), slen * 8)
        sv = snap
    if sk != 3:
        if dk == 3:
            _wr64(dst + 24, sk)
        elif dk != sk:
            _wr64(dst + 24, 2)
    kind = _rd64(dst + 24)
    if kind == 2:
        rt.pa_list_drop_bits(dst)
        if dk == 0:
            rt.pa_rc_track(dst)
    own = _list_own_kind(kind)
    sown = _list_own_kind(sk)
    if sown != 0:
        i = 0
        while i < slen:
            ev = _rd64(sv + i * 8)
            _gc_insert_barrier(ev)
            _own_inc(sown, ev)
            i += 1
    if st != 1:
        dd = _rd64(dst + 16)
        i = 0
        while i < n:
            idx = lo + i * st
            old = _rd64(dd + idx * 8)
            _wr64(dd + idx * 8, _rd64(sv + i * 8))
            _own_dec(own, old)
            i += 1
    else:
        delta = slen - n
        if delta > 0:
            cap = _rd64(dst + 8)
            if dlen + delta > cap:
                ncap = cap if cap > 0 else 4
                while ncap < dlen + delta:
                    ncap *= 2
                rt.list_buf_grow(dst, ncap)
            dd = _rd64(dst + 16)
            tail_n = dlen - hi
            if tail_n > 0:
                rt.memmove(dd + (hi + delta) * 8, dd + hi * 8, tail_n * 8)
            _wr64(dst, dlen + delta)
        elif delta < 0:
            dd = _rd64(dst + 16)
            if own != 0:
                i = lo + slen
                while i < hi:
                    _own_dec(own, _rd64(dd + i * 8))
                    i += 1
            tail_n = dlen - hi
            if tail_n > 0:
                rt.memmove(dd + (lo + slen) * 8, dd + hi * 8, tail_n * 8)
            _wr64(dst, dlen + delta)
        dd = _rd64(dst + 16)
        i = 0
        while i < slen:
            old = _rd64(dd + (lo + i) * 8) if i < n else 0
            _wr64(dd + (lo + i) * 8, _rd64(sv + i * 8))
            if own != 0 and i < n:
                _own_dec(own, old)
            i += 1
    if converted != 0:
        _gc_unpin(converted)
    if snap != 0:
        rt.free(snap)


def pa_list_slice_del(dst: int, start: int, stop: int, step: int) -> None:
    dlen = _rd64(dst)
    st = _slice_norm_step(step)
    lo = _slice_norm_start(dlen, start, st)
    hi = _slice_norm_stop(dlen, stop, st)
    if (st > 0 and lo >= hi) or (st < 0 and lo <= hi):
        return
    kind = _rd64(dst + 24)
    own = _list_own_kind(kind)
    dd = _rd64(dst + 16)
    w = 0
    i = 0
    while i < dlen:
        if st > 0:
            hit = 1 if (i >= lo and i < hi and ((i - lo) % st) == 0) else 0
        else:
            hit = 1 if (i <= lo and i > hi and ((lo - i) % (-st)) == 0) else 0
        if hit != 0:
            if own != 0:
                _own_dec(own, _rd64(dd + i * 8))
            i += 1
            continue
        if w != i:
            _wr64(dd + w * 8, _rd64(dd + i * 8))
        w += 1
        i += 1
    _wr64(dst, w)
    if kind == 2:
        rt.pa_list_drop_bits(dst)


def pa_str_to_list(s: int) -> int:
    spub = _rd64(s)
    slen = _rd64(s + 8)
    sdata = _rd64(s + 24)
    out: int = rt.pa_list_new(spub, 1)
    _gc_pin(out)
    lenp: ptr[i32] = rt.malloc(4)
    off = 0
    while off < slen:
        lenp[0] = 0
        cp: int = rt.str_cp_at(s, off, lenp)
        cp = cp & 0xFFFFFFFF
        n: int = lenp[0]
        if n <= 0:
            n = 1
        if cp < 128:
            ch: int = rt.pa_char_str(cp)
        else:
            ch = rt.str_alloc_raw(n)
            rt.memcpy(_rd64(ch + 24), sdata + off, n)
            _wr64(ch, 1)
        rt.pa_list_append(out, ch, 1)
        off += n
    rt.free(lenp)
    _gc_unpin(out)
    return out


def pa_str_wrap_list(s: int) -> int:
    out: int = rt.pa_list_new(1, 1)
    rt.pa_rc_inc(s)
    rt.pa_list_append(out, s, 1)
    return out
