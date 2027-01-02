# Self-hosted dictionary and set runtime (Phase 4 Wave C).
#
# Replaces bootstrap/runtime_selfhost_dict_int.c,
# bootstrap/runtime_selfhost_dict_set_extra.c, and
# bootstrap/runtime_selfhost_dict_core.c.
cimport rt_abi as rt




# PyAdamasDict byte offsets (sizeof = 120)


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


def _rd32u(addr: int) -> int:
    return _rd32(addr) & 4294967295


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


def _list_own_kind(elem_kind: int) -> int:
    if elem_kind == 1:
        return 1
    if elem_kind == 2 or elem_kind == 3:
        return 2
    return 0


def _str_is_view(h: int) -> int:
    if (_rd8(h + 25) & 64) != 0 and _rd32u(h + 20) == 40:
        return 1
    return 0


def _text_can_take(s: int) -> int:
    if s == 0 or rt.pa_rc_atomic_enabled != 0:
        return 0
    h = s - 32
    rc = _rd32u(h + 16)
    if rc != 1:
        return 0
    if _rd8(h + 24) != 0 or _str_is_view(h) != 0:
        return 0
    slen = _rd64(s + 8)
    spub = _rd64(s)
    if slen < 0 or slen > 65535 or spub < 0 or spub > 32767:
        return 0
    return 1


def _text_word(off: int, n: int, pub: int) -> int:
    return (1 << 63) | ((pub & 32767) << 48) | ((n & 65535) << 32) | (off & 4294967295)


def _text_push(arena: int, bytes_a: int, n: int, pub: int) -> int:
    off = _rd64(arena + 8)
    _wr64(arena + 8, off + n + 1)
    _wr64(arena + 16, _rd64(arena + 16) + n + 1)
    dst = arena + 64 + off
    if n > 0:
        rt.memcpy(dst, bytes_a, n)
    p: ptr[u8] = dst + n
    p[0] = 0
    return _text_word(off, n, pub)


def _text_read_info(arena: int, word: int, out_a: int) -> None:
    if word >= 0:
        _wr64(out_a, _rd64(word + 8))
        _wr64(out_a + 8, _rd64(word + 24))
        _wr64(out_a + 16, word)
        return
    owner = _rd64(arena)
    base = _rd64(owner + 24) if owner != 0 else (arena + 64)
    _wr64(out_a, (word >> 32) & 65535)
    _wr64(out_a + 8, base + (word & 4294967295))
    _wr64(out_a + 16, 0)


# ── Hash / slot encoding ─────────────────────────────────────────────────────

def mix64(x: int) -> int:
    x = (x ^ ((x >> 30) & 0x3FFFFFFFF)) * -4658895280553007687
    x = (x ^ ((x >> 27) & 0x1FFFFFFFFF)) * -7723592293110705685
    x = x ^ ((x >> 31) & 0x1FFFFFFFF)
    return x


def _str_hash_bytes(data_a: int, n: int) -> int:
    h = 1469598103934665603
    i = 0
    while i < n:
        h = (h ^ _rd8(data_a + i)) * 1099511628211
        i += 1
    h = mix64(h)
    return h if h != 0 else 1


def _str_hash_miss(s: int) -> int:
    hv = _str_hash_bytes(_rd64(s + 24), _rd64(s + 8))
    if _rd32u(s - 32 + 16) != 2147483648:
        _wr64(s + 16, hv)
    return hv


def _dict_str_hash(s: int) -> int:
    h = _rd64(s + 16)
    if h != 0:
        return h
    return _str_hash_miss(s)


def _idx_hash_tag(h: int) -> int:
    return (h >> 56) & 255


def _idx_make(h: int, e: int) -> int:
    return (_idx_hash_tag(h) << 24) | ((e + 1) & 16777215)


def _idx_entry(slot: int) -> int:
    return (slot & 16777215) - 1


def _idx_tag_eq(slot: int, h: int) -> int:
    if ((slot >> 24) & 255) == _idx_hash_tag(h):
        return 1
    return 0


def _place_slot(d: int, h: int) -> int:
    icap = _rd32(d + 36)
    index = _rd64(d + 16)
    mask = icap - 1
    i = h & mask
    tomb = -1
    while 1 == 1:
        slot = _rd32(index + i * 4)
        if slot == 0:
            return tomb if tomb >= 0 else i
        if slot == -1 and tomb < 0:
            tomb = i
        i = (i + 1) & mask
    return 0


def _dunder_call1(obj: int, slot: int) -> int:
    vt = _rd64(obj)
    fn = _rd64(vt + slot * 8)
    if fn <= 0:
        return 0
    res: int = rt.pa_call_fn1(fn, obj)
    return res


def _dunder_call2(a: int, b: int, slot: int) -> int:
    vt = _rd64(a)
    fn = _rd64(vt + slot * 8)
    if fn <= 0:
        return 0
    res: int = rt.pa_call_fn2(fn, a, b)
    return res


def _big_fits_i64(b: int, out_a: int) -> int:
    nd = _rd64(b)
    n = -nd if nd < 0 else nd
    if n == 0:
        _wr64(out_a, 0)
        return 1
    if n > 2:
        return 0
    limbs = b + 8
    v = 0
    i = n - 1
    while i >= 0:
        v = (v << 32) | _rd32u(limbs + i * 4)
        i -= 1
    if nd < 0:
        if v < 0 and v != (-9223372036854775807 - 1):
            return 0
        _wr64(out_a, 0 - v)
        return 1
    if v < 0:
        return 0
    _wr64(out_a, v)
    return 1


def _big_hash(b: int) -> int:
    nd = _rd64(b)
    h = 1469598103934665603 ^ nd
    n = -nd if nd < 0 else nd
    limbs = b + 8
    i = 0
    while i < n:
        h = (h ^ _rd32u(limbs + i * 4)) * 1099511628211
        i += 1
    return mix64(h)


def _float_hash_bits(bits: int) -> int:
    d = _f64_from_bits(bits)
    if d == 0.0:
        return 1
    if d == d and d >= -9223372036854775808.0 and d < 9223372036854775808.0:
        iv = int(d)
        if float(iv) == d:
            h = mix64(iv)
            return h if h != 0 else 1
    h = mix64(bits)
    return h if h != 0 else 1


def _key_is_kind(v: int, want: int) -> int:
    if _is_heap_val(v) == 0:
        return 0
    if _rd8(v - 32 + 24) == want:
        return 1
    return 0


def _key_int_value(v: int, out_a: int) -> int:
    if rt.rc_index_off == 0 and rt.pa_any_intlike_box_value(v, out_a) != 0:
        return 1
    if rt.rc_index_off != 0 or _is_heap_val(v) == 0:
        _wr64(out_a, v)
        return 1
    return 0


def _instance_eq(a: int, b: int) -> int:
    fa: int = rt.pa_instance_dunder_fn(a, 0)
    if fa != 0:
        return 1 if rt.pa_call_fn2(fa, a, b) != 0 else 0
    fb: int = rt.pa_instance_dunder_fn(b, 0)
    if fb != 0:
        return 1 if rt.pa_call_fn2(fb, b, a) != 0 else 0
    return 0


def _instance_hash(v: int) -> int:
    fn: int = rt.pa_instance_dunder_fn(v, 2)
    if fn != 0:
        res: int = rt.pa_call_fn1(fn, v)
        return res
    if rt.pa_instance_dunder_fn(v, 0) != 0:
        rt.pa_raise_c("TypeError", "unhashable type: 'object'")
    return 0


def dict_hash_value(kind: int, v: int) -> int:
    if kind == 1:
        return _dict_str_hash(v)
    if kind == 2:
        return _float_hash_bits(v)
    if kind == 3 or kind == 9 or kind == -1:
        # Fast paths avoid malloc(8) for immediate ints, strings, and floats in unknown-typed dicts.
        if _is_heap_val(v) == 0:
            h = mix64(v)
            return h if h != 0 else 1
        if _key_is_kind(v, 0) != 0:
            return _dict_str_hash(v)
        if _key_is_kind(v, 8) != 0:
            return _float_hash_bits(_rd64(v))
        if kind != 9 and _key_is_kind(v, 5) != 0:
            hv = _instance_hash(v)
            return hv if hv != 0 else 1
        if rt.rc_index_off == 0 and rt.pa_any_intlike_box_value(v, 0) != 0:
            ivp: int = rt.malloc(8)
            _key_int_value(v, ivp)
            iv = _rd64(ivp)
            rt.free(ivp)
            h = mix64(iv)
            return h if h != 0 else 1
        if _key_is_kind(v, 9) != 0:
            ivp: int = rt.malloc(8)
            if _big_fits_i64(v, ivp) != 0:
                iv = _rd64(ivp)
                rt.free(ivp)
                h = mix64(iv)
                return h if h != 0 else 1
            if rt.pa_big_exact_f64(v, ivp) != 0:
                fb = _rd64(ivp)
                rt.free(ivp)
                return _float_hash_bits(fb)
            rt.free(ivp)
            h = _big_hash(v)
            return h if h != 0 else 1
        h = mix64(v)
        return h if h != 0 else 1
    if rt.rc_index_off != 0 or _is_heap_val(v) == 0 or rt.pa_any_intlike_box_value(v, 0) == 0:
        h = mix64(v)
        return h if h != 0 else 1
    ivp = rt.malloc(8)
    if _key_int_value(v, ivp) != 0:
        v = _rd64(ivp)
    rt.free(ivp)
    h = mix64(v)
    return h if h != 0 else 1


def pa_hash_f64(v: float) -> int:
    return _float_hash_bits(_bits_from_f64(v))


def dict_key_eq(kind: int, a: int, b: int) -> int:
    if kind == 1:
        return 1 if rt.pa_str_eq(a, b) != 0 else 0
    if kind == 2:
        return 1 if _f64_from_bits(a) == _f64_from_bits(b) else 0
    if a == b:
        return 1
    if kind == 0:
        buf: int = rt.malloc(16)
        ok = 0
        if _key_int_value(a, buf) != 0 and _key_int_value(b, buf + 8) != 0:
            if _rd64(buf) == _rd64(buf + 8):
                ok = 1
        rt.free(buf)
        return ok
    if kind == 3 or kind == 9:
        cmp: int = rt.pa_num_cmp_words(a, 3, b, 3)
        if cmp != -3:
            return 1 if cmp == 0 else 0
        if _key_is_kind(a, 0) != 0 and _key_is_kind(b, 0) != 0:
            return 1 if rt.pa_str_eq(a, b) != 0 else 0
        if kind == 3 and _key_is_kind(a, 5) != 0 and _key_is_kind(b, 5) != 0:
            return _instance_eq(a, b)
    return 0


def _refresh_flags(d: int) -> None:
    keep = _rd32(d + 96) & 252
    f = 0
    if _rd32(d + 64) == 1 and _rd64(d + 80) < 0 and _rd64(d + 88) < 0:
        f = 1
        if _rd32(d + 68) == 1 and _rd32(d + 72) == 0:
            f = f | 2
    _wr32(d + 96, f | keep)


def _note_heap(d: int, key: int, val: int) -> None:
    if _rd32(d + 76) != 0:
        return
    if _rd32(d + 68) == 2 and _is_heap_val(key) != 0:
        _wr32(d + 76, 1)
        return
    if _rd32(d + 72) == 2 and _is_heap_val(val) != 0:
        _wr32(d + 76, 1)


def _hash_key(d: int, key: int) -> int:
    hs = _rd64(d + 80)
    if hs >= 0:
        h = _dunder_call1(key, hs)
        return h if h != 0 else 1
    k = _rd32(d + 64)
    if k == 0:
        # In exact-RC mode (rc_index_off != 0) no boxed PaAnyInt can exist, and
        # probing arbitrary 16-byte-aligned ints via pa_unknown_is_heap_slow dereferences them.
        if rt.rc_index_off == 0 and (key < 0 or key >= 65536) and rt.pa_any_int_box_value(key, 0) != 0:
            ivp: int = rt.malloc(8)
            if rt.pa_any_int_box_value(key, ivp) != 0:
                iv = _rd64(ivp)
                rt.free(ivp)
                h = mix64(iv)
                return h if h != 0 else 1
            rt.free(ivp)
        h = mix64(key)
        return h if h != 0 else 1
    if k == 3 and key >= 0 and key < 65536 and rt.pa_any_stats_on == 0:
        h = mix64(key)
        return h if h != 0 else 1
    if k == 1:
        return _dict_str_hash(key)
    return dict_hash_value(k, key)


def _key_matches(d: int, a: int, b: int) -> int:
    es = _rd64(d + 88)
    if es >= 0:
        return 1 if _dunder_call2(a, b, es) != 0 else 0
    kk = _rd32(d + 64)
    if kk == 0 and rt.rc_index_off != 0:
        return 1 if a == b else 0
    if kk == 1 and a == b:
        return 1
    return dict_key_eq(kk, a, b)


def _probe_matches(d: int, stored: int, key: int, kind: int) -> int:
    dk = _rd32(d + 64)
    if kind == dk:
        return _key_matches(d, stored, key)
    if kind == 2 or dk == 2:
        ka = 4 if dk == 2 else dk
        kb = 4 if kind == 2 else kind
        return 1 if rt.pa_num_cmp_words(stored, ka, key, kb) == 0 else 0
    return dict_key_eq(3, stored, key)


def _lookup_kind(d: int, key: int, h: int, kind: int) -> int:
    # A custom __eq__ may resize or mutate the dict; restart on version change.
    restarts: int = 0
    while restarts < 16:
        icap = _rd32(d + 36)
        index = _rd64(d + 16)
        entries = _rd64(d + 8)
        mask = icap - 1
        ver = _rd64(d + 104)
        i = h & mask
        changed = 0
        while 1 == 1:
            slot = _rd32(index + i * 4)
            if slot == 0:
                return -1
            if slot != -1 and _idx_tag_eq(slot, h) != 0:
                e = _idx_entry(slot)
                ent = entries + e * 32
                if _rd64(ent) == h:
                    hit = _probe_matches(d, _rd64(ent + 8), key, kind)
                    if _rd64(d + 104) != ver:
                        changed = 1
                        break
                    if hit != 0:
                        return e
            i = (i + 1) & mask
        if changed == 0:
            return -1
        restarts += 1
    rt.pa_raise_c("RuntimeError", "dictionary changed during lookup")
    return -1


def _lookup(d: int, key: int, h: int) -> int:
    return _lookup_kind(d, key, h, _rd32(d + 64))


# Returns entry index >= 0 if found, or -(insert_slot + 1) < 0 if absent.
def _lookup_place(d: int, key: int, h: int) -> int:
    restarts: int = 0
    while restarts < 16:
        icap = _rd32(d + 36)
        index = _rd64(d + 16)
        entries = _rd64(d + 8)
        mask = icap - 1
        ver = _rd64(d + 104)
        i = h & mask
        tomb = -1
        changed = 0
        while 1 == 1:
            slot = _rd32(index + i * 4)
            if slot == 0:
                return -(tomb if tomb >= 0 else i) - 1
            if slot != -1 and _idx_tag_eq(slot, h) != 0:
                e = _idx_entry(slot)
                ent = entries + e * 32
                if _rd64(ent) == h:
                    hit = _key_matches(d, _rd64(ent + 8), key)
                    if _rd64(d + 104) != ver:
                        changed = 1
                        break
                    if hit != 0:
                        return e
            elif slot == -1 and tomb < 0:
                tomb = i
            i = (i + 1) & mask
        if changed == 0:
            rt.pa_raise_c("RuntimeError", "dictionary full during lookup")
            return -1
        restarts += 1
    rt.pa_raise_c("RuntimeError", "dictionary changed during lookup")
    return -1


def _strdict_probe(d: int, key: int) -> int:
    icap = _rd32(d + 36)
    if icap <= 0 or (icap & (icap - 1)) != 0:
        return -1
    h = _dict_str_hash(key)
    index = _rd64(d + 16)
    entries = _rd64(d + 8)
    klen = _rd64(key + 8)
    kdata = _rd64(key + 24)
    mask = icap - 1
    i = h & mask
    while 1 == 1:
        slot = _rd32(index + i * 4)
        if slot == 0:
            return -1
        if slot != -1 and _idx_tag_eq(slot, h) != 0:
            e = _idx_entry(slot)
            o = _rd64(entries + e * 32 + 8)
            if o == key:
                return e
            if _rd64(o + 8) == klen:
                if klen == 0 or rt.memcmp(_rd64(o + 24), kdata, klen) == 0:
                    return e
        i = (i + 1) & mask
    return -1


def _strmap_eq(d: int, idx: int, key: int, h: int, info_a: int) -> int:
    row = _rd64(d + 8) + idx * 24
    if _rd64(row) != h:
        return 0
    _text_read_info(_rd64(d + 24), _rd64(row + 8), info_a)
    s_obj = _rd64(info_a + 16)
    if s_obj == key:
        return 1
    klen = _rd64(key + 8)
    if _rd64(info_a) != klen:
        return 0
    if klen == 0:
        return 1
    return 1 if rt.memcmp(_rd64(info_a + 8), _rd64(key + 24), klen) == 0 else 0


def _strmap_probe(d: int, key: int, h: int) -> int:
    info: int = rt.malloc(24)
    prev = _rd32(d + 52)
    if prev >= 0 and _strmap_eq(d, prev, key, h, info) != 0:
        rt.free(info)
        return prev
    icap = _rd32(d + 36)
    index = _rd64(d + 16)
    mask = icap - 1
    i = h & mask
    while 1 == 1:
        slot = _rd32(index + i * 4)
        if slot == 0:
            rt.free(info)
            return -1 - i
        if _idx_tag_eq(slot, h) != 0:
            e = _idx_entry(slot)
            if e != prev and _strmap_eq(d, e, key, h, info) != 0:
                if rt.pa_probe_reuse_on != 0:
                    _wr32(d + 52, e)
                rt.free(info)
                return e
        i = (i + 1) & mask
    return -1


def _strmap_promote(d: int) -> int:
    if _rd32(d + 100) != 0:
        return 1
    if rt.pa_strvec_enabled == 0 or _rd64(d + 0) < 64:
        return 0
    nent = _rd32(d + 40)
    if nent != _rd64(d + 0) or _rd32(d + 44) != 0:
        return 0
    if _rd32(d + 64) != 1 or _rd32(d + 68) != 1 or _rd32(d + 72) != 0:
        return 0
    if _rd64(d + 112) != 0 or _rd64(d + 80) != -1 or _rd64(d + 88) != -1:
        return 0
    if rt.pa_rc_atomic_enabled != 0:
        return 0
    if (_rd8(d - 32 + 25) & 16) == 0:
        return 0
    cap = _rd32(d + 32)
    rows: int = rt.malloc(cap * 24)
    if rows == 0:
        return 0
    entries = _rd64(d + 8)
    j = 0
    while j < nent:
        ent = entries + j * 32
        row = rows + j * 24
        _wr64(row, _rd64(ent))
        _wr64(row + 8, _rd64(ent + 8))
        _wr64(row + 16, _rd64(ent + 16))
        j += 1
    rt.free(entries)
    _wr64(d + 8, rows)
    old_ord = _rd64(d + 24)
    if old_ord != 0:
        rt.free(old_ord)
    _wr64(d + 24, 0)
    _wr32(d + 100, 1)
    _wr32(d + 52, -1)
    return 1


def _strmap_expand(d: int, h: int) -> int:
    icap = _rd32(d + 36)
    nicap = icap * 2
    slots: int = rt.calloc(nicap, 4)
    if slots == 0:
        rt.panic_c("out of memory")
    rt.free(_rd64(d + 16))
    _wr64(d + 16, slots)
    _wr32(d + 36, nicap)
    rows = _rd64(d + 8)
    nent = _rd32(d + 40)
    j = 0
    while j < nent:
        rh = _rd64(rows + j * 24)
        s = _place_slot(d, rh)
        _wr32(slots + s * 4, _idx_make(rh, j))
        j += 1
    return _place_slot(d, h)


def _strmap_insert(d: int, key: int, val: int, h: int, slot: int) -> None:
    ln = _rd64(d + 0)
    icap = _rd32(d + 36)
    if (ln + 1) * 3 >= icap * 2:
        slot = _strmap_expand(d, h)
    nent = _rd32(d + 40)
    cap = _rd32(d + 32)
    if nent == cap:
        n = cap * 2
        if n > 16777215 - 1:
            rt.panic_c("dict too large")
        nxt: int = rt.realloc(_rd64(d + 8), n * 24)
        if nxt == 0:
            rt.panic_c("out of memory")
        _wr64(d + 8, nxt)
        _wr32(d + 32, n)
    word = key
    if _text_can_take(key) != 0:
        klen = _rd64(key + 8)
        a: int = rt.pa_text_reserve(_rd64(d + 24), klen + 1)
        if a != 0:
            _wr64(d + 24, a)
            word = _text_push(a, _rd64(key + 24), klen, _rd64(key))
            rt.pa_rc_dec(key)
    j = nent
    _wr32(d + 40, nent + 1)
    row = _rd64(d + 8) + j * 24
    _wr64(row, h)
    _wr64(row + 8, word)
    _wr64(row + 16, val)
    if rt.pa_probe_reuse_on != 0:
        _wr32(d + 52, j)
    _wr64(d + 0, ln + 1)
    _wr64(d + 104, _rd64(d + 104) + 1)
    _wr32(_rd64(d + 16) + slot * 4, _idx_make(h, j))


def _reindex(d: int, nicap: int) -> None:
    if nicap < 8:
        nicap = 8
    cur_icap = _rd32(d + 36)
    old_idx = _rd64(d + 16)
    if nicap != cur_icap:
        if rt.pa_gc_mark_active() != 0:
            rt.pa_gc_defer_free(old_idx)
        else:
            rt.free(old_idx)
        nidx: int = rt.calloc(nicap, 4)
        if nidx == 0:
            rt.panic_c("out of memory")
        _wr64(d + 16, nidx)
        _wr32(d + 36, nicap)
    else:
        rt.memset(old_idx, 0, cur_icap * 4)
    _wr32(d + 44, 0)
    index = _rd64(d + 16)
    entries = _rd64(d + 8)
    mask = _rd32(d + 36) - 1
    e = _rd32(d + 56)
    while e >= 0:
        ent = entries + e * 32
        h = _rd64(ent)
        s = h & mask
        while _rd32(index + s * 4) != 0:
            s = (s + 1) & mask
        _wr32(index + s * 4, _idx_make(h, e))
        e = _rd32(ent + 28)


def _reserve(d: int, n: int) -> None:
    if n <= 0:
        return
    cap = _rd32(d + 32)
    if n > cap:
        ncap = cap if cap > 0 else 8
        while ncap < n:
            ncap *= 2
        if ncap > 16777215 - 1:
            rt.panic_c("dict too large")
        ne: int = rt.realloc(_rd64(d + 8), ncap * 32)
        no: int = rt.realloc(_rd64(d + 24), ncap * 4)
        if ne == 0 or no == 0:
            rt.panic_c("out of memory")
        _wr64(d + 8, ne)
        _wr64(d + 24, no)
        _wr32(d + 32, ncap)
    need = n + n // 2 + 1
    icap = _rd32(d + 36)
    nic = icap if icap > 0 else 8
    while nic < need:
        nic *= 2
    if nic > icap:
        _reindex(d, nic)


def _erase(d: int, e: int) -> None:
    entries = _rd64(d + 8)
    ent = entries + e * 32
    prev = _rd32(ent + 24)
    nxt = _rd32(ent + 28)
    if prev >= 0:
        _wr32(entries + prev * 32 + 28, nxt)
    else:
        _wr32(d + 56, nxt)
    if nxt >= 0:
        _wr32(entries + nxt * 32 + 24, prev)
    else:
        _wr32(d + 60, prev)
    icap = _rd32(d + 36)
    index = _rd64(d + 16)
    mask = icap - 1
    s = _rd64(ent) & mask
    steps = 0
    while 1 == 1:
        sl = _rd32(index + s * 4)
        if sl != -1 and _idx_entry(sl) == e:
            break
        steps += 1
        if steps > icap:
            rt.panic_c("dict index corrupted")
        s = (s + 1) & mask
    _wr32(index + s * 4, -1)
    _wr32(d + 44, _rd32(d + 44) + 1)
    _wr64(d + 0, _rd64(d + 0) - 1)
    _wr64(d + 104, _rd64(d + 104) + 1)
    _wr32(d + 52, -1)
    _wr64(ent, 0)
    _wr64(ent + 8, _rd32(d + 48))
    _wr32(d + 48, e)


def _ensure_order(d: int) -> None:
    ln = _rd64(d + 0)
    if _rd32(d + 52) == ln:
        return
    cap = _rd32(d + 32)
    order = _rd64(d + 24)
    entries = _rd64(d + 8)
    i = 0
    e = _rd32(d + 56)
    while e >= 0:
        if i >= cap:
            rt.panic_c("dict order overflow")
        _wr32(order + i * 4, e)
        i += 1
        e = _rd32(entries + e * 32 + 28)
    if i != ln:
        rt.panic_c("dict order mismatch")
    _wr32(d + 52, ln)


def _probe_key(d: int, key_a: int) -> int:
    kk = _rd32(d + 64)
    if kk != 0 and kk != 2:
        return 1
    r: int = rt.pa_num_probe_key(_rd64(key_a), kk, key_a)
    return r


def _make_default(d: int) -> int:
    fac = _rd64(d + 112)
    if fac == 1 or fac == 2 or fac == 3:
        return 0
    if fac == 4:
        res: int = rt.str_new_c("", 0)
        return res
    if fac == 5 or fac == 8:
        res = rt.pa_list_new(0, 2)
        return res
    if fac == 6:
        return pa_dict_new(3, 2, 2, -1, -1)
    if fac == 7:
        return pa_dict_new(3, 2, 0, -1, -1)
    rt.pa_raise_c("TypeError", "defaultdict factory is not callable")
    return 0


# ── Lifecycle exports ────────────────────────────────────────────────────────

def dict_destroy(p: int) -> None:
    if _rd32(p + 100) != 0:
        rows = _rd64(p + 8)
        nent = _rd32(p + 40)
        j = 0
        while j < nent:
            k = _rd64(rows + j * 24 + 8)
            if k > 0:
                rt.pa_rc_dec(k)
            j += 1
        rt.pa_text_release(_rd64(p + 24))
        _wr64(p + 24, 0)
        _wr32(p + 100, 0)
        _wr32(p + 32, 0)
        return
    ko = _rd32(p + 68)
    vo = _rd32(p + 72)
    if ko == 0 and vo == 0:
        return
    if ko == 2 and vo == 2 and _rd32(p + 76) == 0:
        return
    entries = _rd64(p + 8)
    ln = _rd64(p + 0)
    if _rd32(p + 52) == ln:
        order = _rd64(p + 24)
        i = 0
        while i < ln:
            ent = entries + _rd32(order + i * 4) * 32
            _own_dec(ko, _rd64(ent + 8))
            _own_dec(vo, _rd64(ent + 16))
            i += 1
        return
    e = _rd32(p + 56)
    while e >= 0:
        ent = entries + e * 32
        k = _rd64(ent + 8)
        v = _rd64(ent + 16)
        nxt = _rd32(ent + 28)
        _own_dec(ko, k)
        _own_dec(vo, v)
        e = nxt


def dict_gc_release(p: int) -> None:
    ko = _rd32(p + 68)
    vo = _rd32(p + 72)
    if ko == 0 and vo == 0:
        return
    if ko == 2 and vo == 2 and _rd32(p + 76) == 0:
        return
    entries = _rd64(p + 8)
    ln = _rd64(p + 0)
    if _rd32(p + 52) == ln:
        order = _rd64(p + 24)
        i = 0
        while i < ln:
            ent = entries + _rd32(order + i * 4) * 32
            _own_gc_unref(ko, _rd64(ent + 8))
            _own_gc_unref(vo, _rd64(ent + 16))
            i += 1
        return
    e = _rd32(p + 56)
    while e >= 0:
        ent = entries + e * 32
        _own_gc_unref(ko, _rd64(ent + 8))
        _own_gc_unref(vo, _rd64(ent + 16))
        e = _rd32(ent + 28)


def own_to_list_kind(own: int) -> int:
    if own == 1:
        return 1
    if own == 0:
        return 0
    return 2


def dict_take(d: int, key: int, val_out: int) -> int:
    h = _hash_key(d, key)
    e = _lookup(d, key, h)
    if e < 0:
        return 0
    ent = _rd64(d + 8) + e * 32
    _wr64(val_out, _rd64(ent + 16))
    old_key = _rd64(ent + 8)
    _erase(d, e)
    _own_dec(_rd32(d + 68), old_key)
    return 1


# ── Public dict/set API exports ──────────────────────────────────────────────

def pa_dict_mark_flags(v: int, bits: int) -> None:
    if v == 0:
        return
    _wr32(v + 96, _rd32(v + 96) | (bits & 252))


def pa_dict_new(key_kind: int, key_own: int, val_own: int, hash_slot: int, eq_slot: int) -> int:
    if (key_kind < 0 or key_kind > 3) and key_kind != 9:
        rt.panic_c("invalid dict key kind")
    if key_own < 0 or key_own > 2 or val_own < 0 or val_own > 2:
        rt.panic_c("invalid dict ownership kind")
    d = 0
    if ((key_kind == 1 and key_own <= 1 and val_own == 0) or
            (key_kind == 0 and key_own == 0 and val_own == 0 and hash_slot < 0 and eq_slot < 0)):
        d = rt.rc_alloc_leaf(120, 0, 0, 4)
    else:
        d = rt.rc_alloc(120, 0, 0, 4)
    if _rd64(d + 8) != 0:
        _wr64(d + 0, 0)
        _wr32(d + 52, 0)
        _wr32(d + 40, 0)
        _wr32(d + 44, 0)
        _wr32(d + 48, -1)
        _wr32(d + 56, -1)
        _wr32(d + 60, -1)
        rt.memset(_rd64(d + 16), 0, _rd32(d + 36) * 4)
    else:
        _wr64(d + 0, 0)
        _wr32(d + 32, 8)
        _wr32(d + 36, 8)
        _wr32(d + 52, 0)
        _wr32(d + 40, 0)
        _wr32(d + 44, 0)
        _wr32(d + 48, -1)
        _wr32(d + 56, -1)
        _wr32(d + 60, -1)
        ent: int = rt.malloc(8 * 32)
        ord_p: int = rt.malloc(8 * 4)
        idx_p: int = rt.calloc(8, 4)
        if ent == 0 or ord_p == 0 or idx_p == 0:
            rt.panic_c("out of memory")
        _wr64(d + 8, ent)
        _wr64(d + 24, ord_p)
        _wr64(d + 16, idx_p)
    _wr32(d + 64, key_kind)
    _wr32(d + 68, key_own)
    _wr32(d + 72, val_own)
    _wr64(d + 104, 0)
    _wr64(d + 80, hash_slot)
    _wr64(d + 88, eq_slot)
    _wr64(d + 112, 0)
    _wr32(d + 100, 0)
    _wr32(d + 76, 0)
    _wr32(d + 96, 0)
    _refresh_flags(d)
    return d


def _dict_set_slow(d: int, key: int, val: int) -> None:
    kk = _rd32(d + 64)
    if rt.rc_index_off == 0 and _rd64(d + 80) < 0 and _rd64(d + 88) < 0:
        if (kk == 0 or kk == 3 or kk == 9) and rt.pa_any_int_box_value(key, 0) != 0:
            ivp: int = rt.malloc(8)
            if rt.pa_any_int_box_value(key, ivp) != 0:
                old_k = key
                key = _rd64(ivp)
                _own_dec(_rd32(d + 68), old_k)
            rt.free(ivp)
    if _rd32(d + 68) != 0 or rt.rc_index_off == 0:
        _gc_insert_barrier(key)
    if _rd32(d + 72) != 0 or rt.rc_index_off == 0:
        _gc_insert_barrier(val)
    _note_heap(d, key, val)
    h = _hash_key(d, key)
    e = _lookup_place(d, key, h)
    if e >= 0:
        ent = _rd64(d + 8) + e * 32
        old = _rd64(ent + 16)
        ko = _rd32(d + 68)
        vo = _rd32(d + 72)
        _wr64(ent + 16, val)
        _own_dec(ko, key)
        _own_dec(vo, old)
        return
    place = -e - 1
    ln = _rd64(d + 0)
    itomb = _rd32(d + 44)
    icap = _rd32(d + 36)
    if (ln + itomb + 1) * 3 >= icap * 2:
        nic = icap
        if (ln + 1) * 3 >= icap * 2:
            nic = 64 if icap * 2 < 64 else icap * 2
        elif ln * 2 >= icap:
            nic = icap * 2
        _reindex(d, nic)
        place = _place_slot(d, h)
    _wr64(d + 104, _rd64(d + 104) + 1)
    free_head = _rd32(d + 48)
    if free_head >= 0:
        idx = free_head
        _wr32(d + 48, _rd64(_rd64(d + 8) + idx * 32 + 8))
    else:
        nent = _rd32(d + 40)
        cap = _rd32(d + 32)
        if nent == cap:
            ncap = cap * 2 if cap > 0 else 8
            if ncap > 16777215 - 1:
                rt.panic_c("dict too large")
            old_e = _rd64(d + 8)
            old_o = _rd64(d + 24)
            if rt.pa_gc_mark_active() != 0:
                ne: int = rt.malloc(ncap * 32)
                no: int = rt.malloc(ncap * 4)
                if ne == 0 or no == 0:
                    rt.panic_c("out of memory")
                if cap > 0:
                    rt.memcpy(ne, old_e, cap * 32)
                    rt.memcpy(no, old_o, cap * 4)
                rt.pa_gc_defer_free(old_e)
                rt.pa_gc_defer_free(old_o)
            else:
                ne = rt.realloc(old_e, ncap * 32)
                no = rt.realloc(old_o, ncap * 4)
                if ne == 0 or no == 0:
                    rt.panic_c("out of memory")
            _wr64(d + 8, ne)
            _wr64(d + 24, no)
            _wr32(d + 32, ncap)
        idx = nent
        _wr32(d + 40, nent + 1)
    entries = _rd64(d + 8)
    ent = entries + idx * 32
    tail = _rd32(d + 60)
    _wr64(ent, h)
    _wr64(ent + 8, key)
    _wr64(ent + 16, val)
    _wr32(ent + 24, tail)
    _wr32(ent + 28, -1)
    if tail >= 0:
        _wr32(entries + tail * 32 + 28, idx)
    else:
        _wr32(d + 56, idx)
    _wr32(d + 60, idx)
    ord_len = _rd32(d + 52)
    if ord_len >= 0:
        _wr32(_rd64(d + 24) + ord_len * 4, idx)
        _wr32(d + 52, ord_len + 1)
    _wr64(d + 0, ln + 1)
    index = _rd64(d + 16)
    if _rd32(index + place * 4) == -1:
        _wr32(d + 44, _rd32(d + 44) - 1)
    _wr32(index + place * 4, _idx_make(h, idx))


def dict_set_slow(dp: ptr[PaDict], key: int, val: int) -> None:
    if (key >= 0 and key < 65536 and val >= 0 and val < 65536 and
            rt.pa_gc_incr_mark_fast == 0 and rt.pa_any_stats_on == 0 and rt.pa_nanbox_on == 0):
        kk: int = dp.key_kind
        if (kk == 0 or kk == 3) and dp.hash_slot < 0 and dp.eq_slot < 0 and dp.packed_keys == 0:
            x = (key ^ ((key >> 30) & 0x3FFFFFFFF)) * -4658895280553007687
            x = (x ^ ((x >> 27) & 0x1FFFFFFFFF)) * -7723592293110705685
            h = x ^ ((x >> 31) & 0x1FFFFFFFF)
            if h == 0:
                h = 1
            icap: int = dp.icap
            mask = icap - 1
            tag = (h >> 56) & 255
            dw: ptr[int] = dp
            ent_base: int = dw[1]
            idx_p: ptr[i32] = dw[2]
            i = h & mask
            steps = 0
            while steps < icap:
                sl: int = idx_p[i]
                if sl == 0:
                    ln: int = dp.len
                    itomb: int = dp.itomb
                    nent: int = dp.nent
                    if (dp.free_head < 0 and (ln + itomb + 1) * 3 < icap * 2 and
                            nent < dp.cap):
                        ep: ptr[PaDictEntry] = ent_base + nent * 32
                        tail: int = dp.tail
                        ep.hash = h
                        ep.key = key
                        ep.val = val
                        ep.prev = tail
                        ep.next = -1
                        if tail >= 0:
                            tp: ptr[PaDictEntry] = ent_base + tail * 32
                            tp.next = nent
                        else:
                            dp.head = nent
                        dp.tail = nent
                        ord_len: int = dp.ord_len
                        if ord_len >= 0:
                            ord_p: ptr[i32] = dw[3]
                            ord_p[ord_len] = nent
                            dp.ord_len = ord_len + 1
                        dp.nent = nent + 1
                        dp.len = ln + 1
                        dp.version = dp.version + 1
                        idx_p[i] = (tag << 24) | ((nent + 1) & 16777215)
                        return
                    break
                if sl == -1:
                    break
                if ((sl >> 24) & 255) == tag:
                    e = (sl & 16777215) - 1
                    ep2: ptr[PaDictEntry] = ent_base + e * 32
                    if ep2.hash == h:
                        if ep2.key == key:
                            vo: int = dp.val_own
                            if vo == 0 or (vo == 2 and ep2.val >= 0 and ep2.val < 65536):
                                ep2.val = val
                                return
                        break
                i = (i + 1) & mask
                steps += 1
    _dict_set_slow(dp, key, val)


def pa_dict_set_default_factory(d: int, factory: int) -> None:
    _wr64(d + 112, factory)
    if factory != 0:
        rt.pa_rc_track(d)


def dict_try_get_slow(dp: ptr[PaDict], key: int, out_a: ptr[int]) -> int:
    if key >= 0 and key < 65536 and rt.pa_any_stats_on == 0 and rt.pa_nanbox_on == 0:
        kk: int = dp.key_kind
        if (kk == 0 or kk == 3) and dp.hash_slot < 0 and dp.eq_slot < 0:
            x = (key ^ ((key >> 30) & 0x3FFFFFFFF)) * -4658895280553007687
            x = (x ^ ((x >> 27) & 0x1FFFFFFFFF)) * -7723592293110705685
            h = x ^ ((x >> 31) & 0x1FFFFFFFF)
            if h == 0:
                h = 1
            icap: int = dp.icap
            mask = icap - 1
            tag = (h >> 56) & 255
            dw: ptr[int] = dp
            ent_base: int = dw[1]
            idx_p: ptr[i32] = dw[2]
            i = h & mask
            steps = 0
            while steps < icap:
                sl: int = idx_p[i]
                if sl == 0:
                    return 0
                if sl != -1 and ((sl >> 24) & 255) == tag:
                    e = (sl & 16777215) - 1
                    ep: ptr[PaDictEntry] = ent_base + e * 32
                    if ep.hash == h:
                        if ep.key == key:
                            out_a[0] = ep.val
                            return 1
                        break
                i = (i + 1) & mask
                steps += 1
    d: int = dp
    h2 = _hash_key(d, key)
    e2 = _lookup(d, key, h2)
    if e2 < 0:
        return 0
    _wr64(out_a, _rd64(_rd64(d + 8) + e2 * 32 + 16))
    return 1


def pa_dict_get(dp: ptr[PaDict], key: int) -> int:
    if rt.pa_any_stats_on == 0 and rt.pa_nanbox_on == 0:
        kk: int = dp.key_kind
        pure_int: int = 1 if (kk == 0 and dp.key_own == 0) else 0
        if (pure_int != 0 or (key >= 0 and key < 65536 and (kk == 0 or kk == 3))) and dp.hash_slot < 0 and dp.eq_slot < 0 and dp.packed_keys == 0:
            x = (key ^ ((key >> 30) & 0x3FFFFFFFF)) * -4658895280553007687
            x = (x ^ ((x >> 27) & 0x1FFFFFFFFF)) * -7723592293110705685
            h = x ^ ((x >> 31) & 0x1FFFFFFFF)
            if h == 0:
                h = 1
            icap: int = dp.icap
            if icap > 0:
                mask = icap - 1
                tag = (h >> 56) & 255
                dw: ptr[int] = dp
                ent_base: int = dw[1]
                idx_p: ptr[i32] = dw[2]
                i = h & mask
                steps = 0
                while steps < icap:
                    sl: int = idx_p[i]
                    if sl == 0:
                        break
                    if sl != -1 and ((sl >> 24) & 255) == tag:
                        e = (sl & 16777215) - 1
                        ep: ptr[PaDictEntry] = ent_base + e * 32
                        if ep.hash == h:
                            if ep.key == key:
                                return ep.val
                            break
                    i = (i + 1) & mask
                    steps += 1
    d: int = dp
    h2 = _hash_key(d, key)
    e2 = _lookup(d, key, h2)
    if e2 < 0:
        if _rd64(d + 112) != 0:
            val = _make_default(d)
            _own_inc(_rd32(d + 68), key)
            rt.pa_dict_set(d, key, val)
            return val
        rt.pa_raise_c("KeyError", "key not found")
    return _rd64(_rd64(d + 8) + e2 * 32 + 16)


def pa_dict_contains(dp: ptr[PaDict], key: int) -> int:
    if rt.pa_any_stats_on == 0 and rt.pa_nanbox_on == 0:
        kk: int = dp.key_kind
        pure_int: int = 1 if (kk == 0 and dp.key_own == 0) else 0
        if (pure_int != 0 or (key >= 0 and key < 65536 and (kk == 0 or kk == 3))) and dp.hash_slot < 0 and dp.eq_slot < 0 and dp.packed_keys == 0:
            x = (key ^ ((key >> 30) & 0x3FFFFFFFF)) * -4658895280553007687
            x = (x ^ ((x >> 27) & 0x1FFFFFFFFF)) * -7723592293110705685
            h = x ^ ((x >> 31) & 0x1FFFFFFFF)
            if h == 0:
                h = 1
            icap: int = dp.icap
            if icap > 0:
                mask = icap - 1
                tag = (h >> 56) & 255
                dw: ptr[int] = dp
                ent_base: int = dw[1]
                idx_p: ptr[i32] = dw[2]
                i = h & mask
                steps = 0
                while steps < icap:
                    sl: int = idx_p[i]
                    if sl == 0:
                        return 0
                    if sl != -1 and ((sl >> 24) & 255) == tag:
                        e = (sl & 16777215) - 1
                        ep: ptr[PaDictEntry] = ent_base + e * 32
                        if ep.hash == h:
                            if ep.key == key:
                                return 1
                            break
                    i = (i + 1) & mask
                    steps += 1
    d: int = dp
    h2 = _hash_key(d, key)
    return 1 if _lookup(d, key, h2) >= 0 else 0


def pa_dict_get_or(dp: ptr[PaDict], key: int, default_v: int) -> int:
    if rt.pa_any_stats_on == 0 and rt.pa_nanbox_on == 0:
        kk: int = dp.key_kind
        pure_int: int = 1 if (kk == 0 and dp.key_own == 0) else 0
        if (pure_int != 0 or (key >= 0 and key < 65536 and (kk == 0 or kk == 3))) and dp.hash_slot < 0 and dp.eq_slot < 0 and dp.packed_keys == 0:
            x = (key ^ ((key >> 30) & 0x3FFFFFFFF)) * -4658895280553007687
            x = (x ^ ((x >> 27) & 0x1FFFFFFFFF)) * -7723592293110705685
            h = x ^ ((x >> 31) & 0x1FFFFFFFF)
            if h == 0:
                h = 1
            icap: int = dp.icap
            if icap > 0:
                mask = icap - 1
                tag = (h >> 56) & 255
                dw: ptr[int] = dp
                ent_base: int = dw[1]
                idx_p: ptr[i32] = dw[2]
                i = h & mask
                steps = 0
                while steps < icap:
                    sl: int = idx_p[i]
                    if sl == 0:
                        return default_v
                    if sl != -1 and ((sl >> 24) & 255) == tag:
                        e = (sl & 16777215) - 1
                        ep: ptr[PaDictEntry] = ent_base + e * 32
                        if ep.hash == h:
                            if ep.key == key:
                                return ep.val
                            break
                    i = (i + 1) & mask
                    steps += 1
    d: int = dp
    h2 = _hash_key(d, key)
    e2 = _lookup(d, key, h2)
    if e2 >= 0:
        return _rd64(_rd64(d + 8) + e2 * 32 + 16)
    return default_v


def pa_dict_get_opt(d: int, key: int) -> int:
    h = _hash_key(d, key)
    e = _lookup(d, key, h)
    if e >= 0:
        return _rd64(_rd64(d + 8) + e * 32 + 16)
    if _rd32(d + 72) == 2:
        res: int = rt.pa_dyn_none()
        return res
    return 0


def pa_dict_get_scalar(d: int, key: int, fallback: int, box: int) -> int:
    vp: int = rt.malloc(8)
    hit = rt.pa_dict_try_get(d, key, vp)
    v = _rd64(vp)
    rt.free(vp)
    if hit != 0:
        if box >= 0:
            res: int = rt.pa_dynamic_scalar(v, box)
            return res
        rt.pa_rc_inc_unknown(v)
        return v
    rt.pa_rc_inc_unknown(fallback)
    return fallback


def pa_dict_contains_numeric(d: int, key: int) -> int:
    kp: int = rt.malloc(8)
    _wr64(kp, key)
    ok = _probe_key(d, kp)
    k = _rd64(kp)
    rt.free(kp)
    if ok == 0:
        return 0
    return pa_dict_contains(d, k)


def pa_dict_get_numeric(d: int, key: int) -> int:
    kp: int = rt.malloc(8)
    _wr64(kp, key)
    ok = _probe_key(d, kp)
    k = _rd64(kp)
    rt.free(kp)
    if ok == 0:
        rt.pa_raise_c("KeyError", "key not found")
    return pa_dict_get(d, k)


def pa_dict_get_opt_numeric(d: int, key: int) -> int:
    kp: int = rt.malloc(8)
    _wr64(kp, key)
    ok = _probe_key(d, kp)
    k = _rd64(kp)
    rt.free(kp)
    if ok == 0:
        if _rd32(d + 72) == 2:
            res: int = rt.pa_dyn_none()
            return res
        return 0
    return pa_dict_get_opt(d, k)


def pa_dict_get_or_numeric(d: int, key: int, default_v: int) -> int:
    kp: int = rt.malloc(8)
    _wr64(kp, key)
    ok = _probe_key(d, kp)
    k = _rd64(kp)
    rt.free(kp)
    if ok == 0:
        return default_v
    return pa_dict_get_or(d, k, default_v)


def pa_dict_get_scalar_numeric(d: int, key: int, fallback: int, box: int) -> int:
    kp: int = rt.malloc(8)
    _wr64(kp, key)
    ok = _probe_key(d, kp)
    k = _rd64(kp)
    rt.free(kp)
    if ok != 0:
        return pa_dict_get_scalar(d, k, fallback, box)
    rt.pa_rc_inc_unknown(fallback)
    return fallback


def pa_dict_get_str(d: int, key: int) -> int:
    if (_rd32(d + 96) & 1) == 0:
        return pa_dict_get(d, key)
    e = _strdict_probe(d, key)
    if e >= 0:
        return _rd64(_rd64(d + 8) + e * 32 + 16)
    return pa_dict_get(d, key)


def pa_dict_contains_str(d: int, key: int) -> int:
    if (_rd32(d + 96) & 1) == 0:
        return pa_dict_contains(d, key)
    return 1 if _strdict_probe(d, key) >= 0 else 0


def pa_dict_try_get_str(d: int, key: int, out_a: int) -> int:
    if (_rd32(d + 96) & 1) == 0:
        return rt.pa_dict_try_get(d, key, out_a)
    e = _strdict_probe(d, key)
    if e < 0:
        return 0
    _wr64(out_a, _rd64(_rd64(d + 8) + e * 32 + 16))
    return 1


def pa_dict_get_or_str(d: int, key: int, default_v: int) -> int:
    if (_rd32(d + 96) & 1) == 0:
        return pa_dict_get_or(d, key, default_v)
    e = _strdict_probe(d, key)
    if e >= 0:
        return _rd64(_rd64(d + 8) + e * 32 + 16)
    return default_v


def pa_dict_get_opt_str(d: int, key: int) -> int:
    if (_rd32(d + 96) & 1) == 0:
        return pa_dict_get_opt(d, key)
    e = _strdict_probe(d, key)
    if e >= 0:
        return _rd64(_rd64(d + 8) + e * 32 + 16)
    return 0


def pa_dict_set_str(d: int, key: int, val: int) -> None:
    if (_rd32(d + 96) & 2) == 0 or rt.pa_gc_incr_mark_fast != 0:
        rt.pa_dict_set(d, key, val)
        return
    e = _strdict_probe(d, key)
    if e >= 0:
        _own_dec(_rd32(d + 68), key)
        _wr64(_rd64(d + 8) + e * 32 + 16, val)
        return
    rt.pa_dict_set(d, key, val)


def pa_dict_bump_str(dp: ptr[PaDict], key: int, default_v: int, delta: int) -> None:
    if (dp.flags & 2) != 0 and dp.packed_keys == 0:
        kw: ptr[int] = key
        h: int = kw[2]
        if h == 0:
            h = _str_hash_miss(key)
        icap: int = dp.icap
        if icap > 0 and (icap & (icap - 1)) == 0:
            mask = icap - 1
            tag = (h >> 56) & 255
            dw: ptr[int] = dp
            ent_base: int = dw[1]
            idx_p: ptr[i32] = dw[2]
            i = h & mask
            steps = 0
            while steps < icap:
                sl: int = idx_p[i]
                if sl == 0:
                    break
                if sl != -1 and ((sl >> 24) & 255) == tag:
                    e = (sl & 16777215) - 1
                    ep: ptr[PaDictEntry] = ent_base + e * 32
                    if ep.hash == h:
                        if ep.key == key or rt.pa_str_eq(ep.key, key) != 0:
                            ep.val = ep.val + delta
                            return
                i = (i + 1) & mask
                steps += 1
    d: int = dp
    if (_rd32(d + 96) & 2) == 0:
        rt.pa_dict_bump(d, key, default_v, delta)
        return
    e2 = _strdict_probe(d, key)
    if e2 >= 0:
        ent = _rd64(d + 8) + e2 * 32
        _wr64(ent + 16, _rd64(ent + 16) + delta)
        return
    rt.pa_dict_bump(d, key, default_v, delta)


def pa_dict_bump_bytes_range(dp: ptr[PaDict], s_addr: int, lo: int, hi: int,
                             default_v: int, delta: int) -> None:
    if s_addr == 0:
        rt.panic_c("null bytes in dict range bump")
    slen = _rd64(s_addr + 8)
    none_mark = -9223372036854775807 - 1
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
    if hi < lo:
        hi = lo
    klen = hi - lo
    kdata = _rd64(s_addr + 24) + lo
    if (dp.flags & 2) != 0 and dp.packed_keys == 0:
        icap: int = dp.icap
        if icap > 0 and (icap & (icap - 1)) == 0:
            h = _str_hash_bytes(kdata, klen)
            mask = icap - 1
            tag = (h >> 56) & 255
            dw: ptr[int] = dp
            ent_base: int = dw[1]
            idx_p: ptr[i32] = dw[2]
            i = h & mask
            steps = 0
            while steps < icap:
                sl: int = idx_p[i]
                if sl == 0:
                    break
                if sl != -1 and ((sl >> 24) & 255) == tag:
                    e = (sl & 16777215) - 1
                    ep: ptr[PaDictEntry] = ent_base + e * 32
                    if ep.hash == h:
                        ek = ep.key
                        if _rd64(ek + 8) == klen:
                            if klen == 0 or rt.memcmp(_rd64(ek + 24), kdata, klen) == 0:
                                ep.val = ep.val + delta
                                return
                i = (i + 1) & mask
                steps += 1
    tok: int = rt.str_new_bytes(kdata, klen)
    rt.pa_rc_temp(tok)
    rt.pa_dict_bump(dp, tok, default_v, delta)
    rt.pa_rc_temp_take(tok)
    rt.pa_rc_dec(tok)


def pa_strmap_set(d: int, k: int, v: int) -> None:
    if _strmap_promote(d) == 0:
        pa_dict_set_str(d, k, v)
        return
    h = _dict_str_hash(k)
    i = _strmap_probe(d, k, h)
    if i < 0:
        _strmap_insert(d, k, v, h, -1 - i)
    else:
        _wr64(_rd64(d + 8) + i * 24 + 16, v)
        rt.pa_rc_dec(k)


def pa_strmap_bump(d: int, k: int, fallback: int, delta: int) -> None:
    if _strmap_promote(d) == 0:
        pa_dict_bump_str(d, k, fallback, delta)
        return
    h = _dict_str_hash(k)
    i = _strmap_probe(d, k, h)
    if i < 0:
        rt.pa_rc_inc(k)
        _strmap_insert(d, k, fallback + delta, h, -1 - i)
    else:
        row = _rd64(d + 8) + i * 24
        _wr64(row + 16, _rd64(row + 16) + delta)


def pa_strmap_get(d: int, k: int) -> int:
    if _rd32(d + 100) == 0:
        return pa_dict_get_str(d, k)
    i = _strmap_probe(d, k, _dict_str_hash(k))
    if i < 0:
        rt.pa_raise_c("KeyError", "key not found")
    return _rd64(_rd64(d + 8) + i * 24 + 16)


def pa_strmap_get_or(d: int, k: int, fallback: int) -> int:
    if _rd32(d + 100) == 0:
        return pa_dict_get_or_str(d, k, fallback)
    i = _strmap_probe(d, k, _dict_str_hash(k))
    if i < 0:
        return fallback
    return _rd64(_rd64(d + 8) + i * 24 + 16)


def pa_strmap_contains(d: int, k: int) -> int:
    if _rd32(d + 100) == 0:
        return pa_dict_contains_str(d, k)
    return 1 if _strmap_probe(d, k, _dict_str_hash(k)) >= 0 else 0


def pa_dict_key_at(d: int, i: int) -> int:
    if i < 0 or i >= _rd64(d + 0):
        rt.panic_c("dict iteration index out of range")
    _ensure_order(d)
    e = _rd32(_rd64(d + 24) + i * 4)
    return _rd64(_rd64(d + 8) + e * 32 + 8)


def pa_dict_val_at(d: int, i: int) -> int:
    if i < 0 or i >= _rd64(d + 0):
        rt.panic_c("dict iteration index out of range")
    _ensure_order(d)
    e = _rd32(_rd64(d + 24) + i * 4)
    return _rd64(_rd64(d + 8) + e * 32 + 16)


def pa_dict_keys(d: int) -> int:
    ln = _rd64(d + 0)
    kind = own_to_list_kind(_rd32(d + 68))
    out: int = rt.pa_list_new(ln, kind)
    i = 0
    while i < ln:
        v = pa_dict_key_at(d, i)
        _own_inc(kind, v)
        rt.pa_list_append(out, v, kind)
        i += 1
    return out


def pa_dict_values(d: int) -> int:
    ln = _rd64(d + 0)
    kind = own_to_list_kind(_rd32(d + 72))
    out: int = rt.pa_list_new(ln, kind)
    i = 0
    while i < ln:
        v = pa_dict_val_at(d, i)
        _own_inc(kind, v)
        rt.pa_list_append(out, v, kind)
        i += 1
    return out


def pa_dict_items(d: int) -> int:
    ko = _rd32(d + 68)
    vo = _rd32(d + 72)
    if ko == 1 and vo == 1:
        tk = 1
    elif ko == 0 and vo == 0:
        tk = 0
    else:
        tk = 2
    out: int = rt.pa_list_new(_rd64(d + 0), 1)
    _gc_pin(out)
    entries = _rd64(d + 8)
    i = _rd32(d + 56)
    while i >= 0:
        ent = entries + i * 32
        k = _rd64(ent + 8)
        v = _rd64(ent + 16)
        tup: int = rt.pa_list_new(2, tk)
        _own_inc(ko, k)
        rt.pa_list_append(tup, k, tk)
        _own_inc(vo, v)
        rt.pa_list_append(tup, v, tk)
        rt.pa_list_append(out, tup, 1)
        i = _rd32(ent + 28)
    _gc_unpin(out)
    return out


def chain_dict_eq(a: int, b: int, chain_a: int, clen: int, level: int) -> int:
    if a == b:
        return 1
    if a == 0 or b == 0:
        return 0
    if _rd64(a + 0) != _rd64(b + 0):
        return 0
    kind = _rd8(chain_a + level) if level < clen else 120
    a_entries = _rd64(a + 8)
    b_entries = _rd64(b + 8)
    a_kk = _rd32(a + 64)
    i = _rd32(a + 56)
    while i >= 0:
        ent = a_entries + i * 32
        e = _lookup_kind(b, _rd64(ent + 8), _rd64(ent), a_kk)
        if e < 0:
            return 0
        if rt.chain_elem_eq(kind, _rd64(ent + 16), _rd64(b_entries + e * 32 + 16), chain_a, clen, level) == 0:
            return 0
        i = _rd32(ent + 28)
    return 1


def pa_dict_eq(a: int, b: int, chain_s: int) -> int:
    return chain_dict_eq(a, b, _rd64(chain_s + 24), _rd64(chain_s + 8), 0)


def chain_set_eq(a: int, b: int, chain_a: int, clen: int, level: int) -> int:
    if a == b:
        return 1
    if a == 0 or b == 0:
        return 0
    if _rd64(a + 0) != _rd64(b + 0):
        return 0
    a_entries = _rd64(a + 8)
    a_kk = _rd32(a + 64)
    i = _rd32(a + 56)
    while i >= 0:
        ent = a_entries + i * 32
        if _lookup_kind(b, _rd64(ent + 8), _rd64(ent), a_kk) < 0:
            return 0
        i = _rd32(ent + 28)
    return 1


def pa_set_eq(a: int, b: int) -> int:
    return chain_set_eq(a, b, 0, 0, 0)


def pa_set_cmp(a: int, b: int, op: int) -> int:
    strict = 1 if (op == 1 or op == 3) else 0
    want_super = 1 if (op == 2 or op == 3) else 0
    small = b if want_super != 0 else a
    big = a if want_super != 0 else b
    slen = _rd64(small + 0)
    blen = _rd64(big + 0)
    if slen > blen:
        return 0
    if strict != 0 and slen == blen:
        return 0
    if slen == 0:
        return 1
    s_entries = _rd64(small + 8)
    s_kk = _rd32(small + 64)
    i = _rd32(small + 56)
    while i >= 0:
        ent = s_entries + i * 32
        if _lookup_kind(big, _rd64(ent + 8), _rd64(ent), s_kk) < 0:
            return 0
        i = _rd32(ent + 28)
    return 1


def _dict_update_impl(dst: int, src: int, encoding: int) -> None:
    if dst == src or _rd64(src + 0) == 0:
        return
    ok = _rd32(dst + 68)
    ov = _rd32(dst + 72)
    if _rd32(src + 68) != ok:
        _wr32(dst + 68, 2)
    if _rd32(src + 72) != ov:
        _wr32(dst + 72, 2)
    nko = _rd32(dst + 68)
    nvo = _rd32(dst + 72)
    if nko != ok or nvo != ov:
        rt.pa_rc_track(dst)
        _refresh_flags(dst)
    if _rd64(dst + 0) != 0 and ((nko == 2 and ok == 1) or (nvo == 2 and ov == 1)):
        _wr32(dst + 76, 1)
    _reserve(dst, _rd64(dst + 0) + _rd64(src + 0))
    s_entries = _rd64(src + 8)
    i = _rd32(src + 56)
    while i >= 0:
        ent = s_entries + i * 32
        k = _rd64(ent + 8)
        v = _rd64(ent + 16)
        _own_inc(nko, k)
        if encoding == 2:
            v = rt.pa_dyn_bool(v)
        elif encoding == 4:
            v = rt.pa_dyn_none()
        elif encoding == 3:
            v = _bits_from_f64(float(v))
        elif encoding == 1:
            v = rt.pa_any_from_f64(_f64_from_bits(v))
        else:
            _own_inc(nvo, v)
        rt.pa_dict_set(dst, k, v)
        i = _rd32(ent + 28)


def pa_dict_update(dst: int, src: int) -> None:
    _dict_update_impl(dst, src, 0)


def pa_dict_update_f64(dst: int, src: int) -> None:
    _gc_pin(dst)
    _gc_pin(src)
    _dict_update_impl(dst, src, 1)
    _gc_unpin(src)
    _gc_unpin(dst)


def pa_dict_update_i2f(dst: int, src: int) -> None:
    _gc_pin(dst)
    _gc_pin(src)
    _dict_update_impl(dst, src, 3)
    _gc_unpin(src)
    _gc_unpin(dst)


def pa_dict_update_none(dst: int, src: int) -> None:
    _gc_pin(dst)
    _gc_pin(src)
    _dict_update_impl(dst, src, 4)
    _gc_unpin(src)
    _gc_unpin(dst)


def pa_dict_update_bool(dst: int, src: int) -> None:
    _gc_pin(dst)
    _gc_pin(src)
    _dict_update_impl(dst, src, 2)
    _gc_unpin(src)
    _gc_unpin(dst)


def pa_dict_copy(src: int) -> int:
    ko = _rd32(src + 68)
    vo = _rd32(src + 72)
    out = pa_dict_new(_rd32(src + 64), ko, vo, _rd64(src + 80), _rd64(src + 88))
    _gc_pin(out)
    _wr64(out + 112, _rd64(src + 112))
    _wr32(out + 96, _rd32(out + 96) | (_rd32(src + 96) & 252))
    _wr32(out + 76, _rd32(src + 76))
    _reserve(out, _rd64(src + 0))
    entries = _rd64(src + 8)
    i = _rd32(src + 56)
    while i >= 0:
        ent = entries + i * 32
        k = _rd64(ent + 8)
        v = _rd64(ent + 16)
        _own_inc(ko, k)
        _own_inc(vo, v)
        rt.pa_dict_set(out, k, v)
        i = _rd32(ent + 28)
    _gc_unpin(out)
    return out


def pa_dict_from_pairs(src: int, key_kind: int, key_own: int, val_own: int, hash_slot: int, eq_slot: int) -> int:
    d = pa_dict_new(key_kind, key_own, val_own, hash_slot, eq_slot)
    _gc_pin(d)
    sln = _rd64(src)
    _reserve(d, sln)
    sdata = _rd64(src + 16)
    i = 0
    while i < sln:
        pair = _rd64(sdata + i * 8)
        if pair == 0 or _rd64(pair) != 2:
            rt.pa_raise_c("ValueError", "dictionary update sequence element has wrong length")
        pd = _rd64(pair + 16)
        k = _rd64(pd)
        v = _rd64(pd + 8)
        _own_inc(key_own, k)
        _own_inc(val_own, v)
        rt.pa_dict_set(d, k, v)
        i += 1
    _gc_unpin(d)
    return d


def pa_set_from_list(src: int, key_kind: int, key_own: int, hash_slot: int, eq_slot: int) -> int:
    ek = _rd64(src + 24)
    sk = 2 if ek == 3 else _list_own_kind(ek)
    if sk > key_own:
        key_own = sk
    d = pa_dict_new(key_kind, key_own, 0, hash_slot, eq_slot)
    _gc_pin(d)
    sln = _rd64(src)
    _reserve(d, sln)
    sdata = _rd64(src + 16)
    i = 0
    while i < sln:
        k = _rd64(sdata + i * 8)
        _own_inc(key_own, k)
        rt.pa_dict_set(d, k, 0)
        i += 1
    _gc_unpin(d)
    return d


def pa_dict_pop_dynamic(d: int, key: int, fallback: int, box: int) -> int:
    vp: int = rt.malloc(8)
    hit = dict_take(d, key, vp)
    v = _rd64(vp)
    rt.free(vp)
    if hit != 0:
        if box < 0:
            return v
        res: int = rt.pa_dynamic_scalar(v, box)
        return res
    rt.pa_rc_inc_unknown(fallback)
    return fallback


def pa_dict_pop(d: int, key: int, has_default: int, default_v: int) -> int:
    dp: ptr[PaDict] = d
    if (dp != 0 and dp.key_kind == 0 and dp.key_own == 0 and dp.val_own == 0 and
            dp.hash_slot < 0 and dp.eq_slot < 0 and dp.packed_keys == 0 and
            rt.pa_any_stats_on == 0 and rt.pa_nanbox_on == 0):
        x = (key ^ ((key >> 30) & 0x3FFFFFFFF)) * -4658895280553007687
        x = (x ^ ((x >> 27) & 0x1FFFFFFFFF)) * -7723592293110705685
        h = x ^ ((x >> 31) & 0x1FFFFFFFF)
        if h == 0:
            h = 1
        icap: int = dp.icap
        if icap > 0:
            mask = icap - 1
            tag = (h >> 56) & 255
            dw: ptr[int] = dp
            ent_base: int = dw[1]
            idx_p: ptr[i32] = dw[2]
            i = h & mask
            steps = 0
            while steps < icap:
                sl: int = idx_p[i]
                if sl == 0:
                    if has_default != 0:
                        return default_v
                    rt.pa_raise_c("KeyError", "key not found")
                if sl != -1 and ((sl >> 24) & 255) == tag:
                    e = (sl & 16777215) - 1
                    ep: ptr[PaDictEntry] = ent_base + e * 32
                    if ep.hash == h and ep.key == key:
                        v_hit: int = ep.val
                        _erase(d, e)
                        return v_hit
                i = (i + 1) & mask
                steps += 1
    vp: int = rt.malloc(8)
    hit = dict_take(d, key, vp)
    v = _rd64(vp)
    rt.free(vp)
    if hit == 0:
        if has_default != 0:
            return default_v
        rt.pa_raise_c("KeyError", "key not found")
    if has_default != 0:
        _own_dec(_rd32(d + 72), default_v)
    return v


def pa_dict_popitem(d: int) -> int:
    if _rd64(d + 0) == 0:
        rt.pa_raise_c("KeyError", "popitem(): dictionary is empty")
    e = _rd32(d + 60)
    ent = _rd64(d + 8) + e * 32
    k = _rd64(ent + 8)
    v = _rd64(ent + 16)
    ko = _rd32(d + 68)
    vo = _rd32(d + 72)
    if ko == 1 and vo == 1:
        tk = 1
    elif ko == 0 and vo == 0:
        tk = 0
    else:
        tk = 2
    tup: int = rt.pa_list_new(2, tk)
    _own_inc(ko, k)
    rt.pa_list_append(tup, k, 2)
    _own_inc(vo, v)
    rt.pa_list_append(tup, v, 2)
    _own_dec(ko, k)
    _own_dec(vo, v)
    _erase(d, e)
    return tup


def pa_dict_pop_last(d: int) -> int:
    if _rd64(d + 0) == 0:
        rt.pa_raise_c("KeyError", "pop from an empty set")
    e = _rd32(d + 60)
    key = _rd64(_rd64(d + 8) + e * 32 + 8)
    _erase(d, e)
    return key


def pa_dict_remove(d: int, key: int, missing_ok: int) -> None:
    vp: int = rt.malloc(8)
    hit = dict_take(d, key, vp)
    v = _rd64(vp)
    rt.free(vp)
    if hit == 0:
        if missing_ok == 0:
            rt.pa_raise_c("KeyError", "key not found")
        return
    _own_dec(_rd32(d + 72), v)


def pa_dict_version(d: int) -> int:
    if d == 0:
        return 0
    return _rd64(d + 104)


def pa_dict_clear(d: int) -> None:
    ln = _rd64(d + 0)
    itomb = _rd32(d + 44)
    if ln == 0 and itomb == 0:
        _wr32(d + 76, 0)
        return
    ko = _rd32(d + 68)
    vo = _rd32(d + 72)
    saw = _rd32(d + 76)
    no_rc = 1 if ((ko == 0 and vo == 0) or (ko == 2 and vo == 2 and saw == 0)) else 0
    old_head = _rd32(d + 56)
    icap = _rd32(d + 36)
    index = _rd64(d + 16)
    entries = _rd64(d + 8)
    if ln * 16 <= icap and itomb == 0:
        mask = icap - 1
        order = _rd64(d + 24)
        n = 0
        e = old_head
        while e >= 0:
            ent = entries + e * 32
            s = _rd64(ent) & mask
            steps = 0
            while 1 == 1:
                sl = _rd32(index + s * 4)
                if sl != -1 and _idx_entry(sl) == e:
                    break
                steps += 1
                if steps > icap:
                    rt.panic_c("dict index corrupted")
                s = (s + 1) & mask
            _wr32(order + n * 4, s)
            n += 1
            e = _rd32(ent + 28)
        i = 0
        while i < n:
            _wr32(index + _rd32(order + i * 4) * 4, 0)
            i += 1
    else:
        rt.memset(index, 0, icap * 4)
    _wr32(d + 76, 0)
    _wr64(d + 104, _rd64(d + 104) + 1)
    _wr64(d + 0, 0)
    _wr32(d + 52, 0)
    _wr32(d + 44, 0)
    _wr32(d + 56, -1)
    _wr32(d + 60, -1)
    if no_rc != 0:
        _wr32(d + 40, 0)
        _wr32(d + 48, -1)
        return
    e = old_head
    while e >= 0:
        ent = entries + e * 32
        nxt = _rd32(ent + 28)
        _own_dec(ko, _rd64(ent + 8))
        _own_dec(vo, _rd64(ent + 16))
        _wr64(ent + 8, _rd32(d + 48))
        _wr32(d + 48, e)
        e = nxt


def _dict_bump_slow(d: int, key: int, default_v: int, delta: int) -> None:
    if (_rd32(d + 64) == 1 and _rd64(d + 80) < 0 and _rd64(d + 88) < 0 and
            _rd32(d + 100) == 0):
        e = _strdict_probe(d, key)
    else:
        h = _hash_key(d, key)
        e = _lookup(d, key, h)
    if e >= 0:
        ent = _rd64(d + 8) + e * 32
        old = _rd64(ent + 16)
        vo = _rd32(d + 72)
        if vo == 2:
            if (rt.pa_any_stats_on == 0 and rt.pa_nanbox_on == 0 and
                    old >= 0 and old < 65536 and delta >= -65535 and delta <= 65535):
                nv = old + delta
                if nv >= 0 and nv < 65536:
                    _wr64(ent + 16, nv)
                    return
            nv = rt.pa_any_arith(0, old, delta, 120, 105)
            _gc_insert_barrier(nv)
            if _rd32(d + 76) == 0 and _is_heap_val(nv) != 0:
                _wr32(d + 76, 1)
            _wr64(ent + 16, nv)
            _own_dec(vo, old)
            return
        nv = old + delta
        _wr64(ent + 16, nv)
        _own_dec(vo, old)
        return
    _own_inc(_rd32(d + 68), key)
    if (_rd32(d + 72) == 2 and
            not (default_v >= -1000000000 and default_v <= 1000000000 and
                 delta >= -1000000000 and delta <= 1000000000)):
        rt.pa_dict_set(d, key, rt.pa_any_arith(0, default_v, delta, 105, 105))
        return
    rt.pa_dict_set(d, key, default_v + delta)


def dict_bump_slow(dp: ptr[PaDict], key: int, default_v: int, delta: int) -> None:
    if (dp.key_kind == 1 and dp.hash_slot < 0 and dp.eq_slot < 0 and dp.packed_keys == 0 and
            rt.pa_any_stats_on == 0 and rt.pa_nanbox_on == 0):
        kw: ptr[int] = key
        h: int = kw[2]
        if h != 0:
            icap: int = dp.icap
            if icap > 0 and (icap & (icap - 1)) == 0:
                mask = icap - 1
                tag = (h >> 56) & 255
                dw: ptr[int] = dp
                ent_base: int = dw[1]
                idx_p: ptr[i32] = dw[2]
                i = h & mask
                steps = 0
                while steps < icap:
                    sl: int = idx_p[i]
                    if sl == 0:
                        break
                    if sl != -1 and ((sl >> 24) & 255) == tag:
                        e = (sl & 16777215) - 1
                        ep: ptr[PaDictEntry] = ent_base + e * 32
                        if ep.hash == h and ep.key == key:
                            old: int = ep.val
                            vo: int = dp.val_own
                            if vo == 0:
                                ep.val = old + delta
                                return
                            if vo == 2 and old >= 0 and old < 65536 and delta >= -65535 and delta <= 65535:
                                nv = old + delta
                                if nv >= 0 and nv < 65536:
                                    ep.val = nv
                                    return
                            break
                    i = (i + 1) & mask
                    steps += 1
    _dict_bump_slow(dp, key, default_v, delta)
