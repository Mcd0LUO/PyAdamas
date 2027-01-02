# Non-leaf self-hosted set algebra + zip/enumerate module replacing:
#   bootstrap/runtime_selfhost_dict_set_ops.c
#   bootstrap/runtime_selfhost_list_iter_core.c
cimport rt_abi as rt


def _own_kind(k: int) -> int:
    return 0 if k == 4 else k


def _own_inc(own: int, v: int) -> None:
    if v == 0:
        return
    if own == 1:
        rt.pa_rc_inc(v)
    elif own == 2:
        rt.pa_rc_inc_unknown(v)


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


# ── Set algebra (dict_set_ops) ───────────────────────────────────────────────
def _entry_key_at(d: ptr[PaDict], idx: int) -> int:
    eaddr: int = d.entries
    ep: ptr[PaDictEntry] = eaddr + idx * 32
    return ep.key


def _entry_next_at(d: ptr[PaDict], idx: int) -> int:
    eaddr: int = d.entries
    ep: ptr[PaDictEntry] = eaddr + idx * 32
    nx: int = ep.next
    return nx


def pa_set_convert_keys(dst: ptr[PaDict], src: ptr[PaDict], flags: int) -> None:
    rt.pa_rc_inc(dst)
    rt.pa_rc_temp(dst)
    rt.pa_rc_inc(src)
    rt.pa_rc_temp(src)
    fp: ptr[float] = rt.malloc(8)
    ip: ptr[int] = fp
    i: int = src.head
    while i >= 0:
        key = _entry_key_at(src, i)
        if flags < 0:
            fp[0] = rt.pa_any_to_f64(key)
            key = ip[0]
        else:
            key = rt.pa_dynamic_scalar(key, flags)
        rt.pa_dict_set(dst, key, 0)
        i = _entry_next_at(src, i)
    rt.free(fp)
    rt.pa_rc_temp_take(src)
    rt.pa_rc_dec(src)
    rt.pa_rc_temp_take(dst)
    rt.pa_rc_dec(dst)


def pa_set_check_keys(s: ptr[PaDict], code: int) -> None:
    i: int = s.head
    while i >= 0:
        k = _entry_key_at(s, i)
        got = rt.pa_any_type(k, 0)
        if got != code:
            rt.pa_raise_c("TypeError", "set element does not match target type")
        if code == 2 and _unknown_is_heap(k) != 0:
            rt.pa_raise_c("TypeError", "set element does not match target type")
        i = _entry_next_at(s, i)


def pa_set_intersect_update(s: ptr[PaDict], t: ptr[PaDict]) -> None:
    if s == t:
        return
    ks = rt.pa_dict_keys(s)
    if ks == 0:
        return
    rt.pa_rc_inc(ks)
    rt.pa_rc_temp(ks)
    kd: ptr[int] = ks.data
    i = 0
    while i < ks.len:
        k = kd[i]
        if rt.pa_dict_contains(t, k) == 0:
            rt.pa_dict_remove(s, k, 1)
        i += 1
    rt.pa_rc_temp_take(ks)
    rt.pa_rc_dec(ks)


def pa_set_difference_update(s: ptr[PaDict], t: ptr[PaDict]) -> None:
    if s == t:
        rt.pa_dict_clear(s)
        return
    ks = rt.pa_dict_keys(s)
    if ks == 0:
        return
    rt.pa_rc_inc(ks)
    rt.pa_rc_temp(ks)
    kd: ptr[int] = ks.data
    i = 0
    while i < ks.len:
        k = kd[i]
        if rt.pa_dict_contains(t, k) != 0:
            rt.pa_dict_remove(s, k, 1)
        i += 1
    rt.pa_rc_temp_take(ks)
    rt.pa_rc_dec(ks)


def pa_set_symdiff_update(s: ptr[PaDict], t: ptr[PaDict]) -> None:
    if s == t:
        rt.pa_dict_clear(s)
        return
    ks = rt.pa_dict_keys(t)
    if ks == 0:
        return
    rt.pa_rc_inc(ks)
    rt.pa_rc_temp(ks)
    ko: int = s.key_own
    kd: ptr[int] = ks.data
    i = 0
    while i < ks.len:
        k = kd[i]
        if rt.pa_dict_contains(s, k) != 0:
            rt.pa_dict_remove(s, k, 1)
        else:
            _own_inc(ko, k)
            rt.pa_dict_set(s, k, 0)
        i += 1
    rt.pa_rc_temp_take(ks)
    rt.pa_rc_dec(ks)


def pa_set_union(a: ptr[PaDict], b: ptr[PaDict]) -> ptr[PaDict]:
    out = rt.pa_dict_copy(a)
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    rt.pa_dict_update(out, b)
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    return out


def pa_set_intersection(a: ptr[PaDict], b: ptr[PaDict]) -> ptr[PaDict]:
    # hash_slot@80, eq_slot@88 (int64_t) matching offsetof(PyAdamasDict, ...).
    hs: int = a.hash_slot
    es: int = a.eq_slot
    kk: int = a.key_kind
    ko: int = a.key_own
    out = rt.pa_dict_new(kk, ko, 0, hs, es)
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    small = a
    big = b
    if (b.len < a.len and b.key_kind == kk and b.key_own == ko and
            b.hash_slot == hs and b.eq_slot == es):
        small = b
        big = a
    sln = small.len
    if sln > 5:
        rsv = sln if sln <= 65536 else 65536
        rt.pa_dict_reserve(out, rsv)
    i = 0
    while i < sln:
        k = rt.pa_dict_key_at(small, i)
        if rt.pa_dict_contains(big, k) != 0:
            _own_inc(ko, k)
            rt.pa_dict_set(out, k, 0)
        i += 1
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    return out


def pa_set_difference(a: ptr[PaDict], b: ptr[PaDict]) -> ptr[PaDict]:
    out = rt.pa_dict_copy(a)
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    pa_set_difference_update(out, b)
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    return out


def pa_set_symdiff(a: ptr[PaDict], b: ptr[PaDict]) -> ptr[PaDict]:
    out = rt.pa_dict_copy(a)
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    pa_set_symdiff_update(out, b)
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    return out


# ── zip / enumerate / any_as_list (list_iter_core) ───────────────────────────
def _zip_pair_kind(oa: int, ob: int) -> int:
    if oa == 0 and ob == 0:
        return 0
    if oa == 1 and ob == 1:
        return 1
    return 2


def _enum_pair_kind(sk: int) -> int:
    ok = _own_kind(sk)
    return 0 if ok == 0 else 2


def pa_any_as_list(v: int) -> ptr[PaList]:
    if v == 0:
        rt.pa_raise_c("TypeError", "cannot iterate over None")
    pv = v
    if _nanbox_is_ptr(pv) != 0:
        pvu: u64 = pv
        pv = pvu & 281474976710655
    if _unknown_is_heap(pv) == 0:
        rt.pa_raise_c("TypeError", "int object is not iterable")
    hdr: ptr[PaRcHeader] = pv - 32
    k: int = hdr.kind
    if k == 1:
        return rt.pa_list_copy(pv)
    if k == 0:
        return rt.pa_str_to_list(pv)
    if k == 4:
        return rt.pa_dict_keys(pv)
    rt.pa_raise_c("TypeError", "zip(*...) argument is not a supported iterable")
    return 0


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


def pa_zip_star(rows: ptr[PaList]) -> ptr[PaList]:
    lists = rt.pa_list_new(rows.len, 1)
    rt.pa_rc_inc(lists)
    rt.pa_rc_temp(lists)
    rdata: ptr[int] = rows.data
    i = 0
    while i < rows.len:
        sub = pa_any_as_list(rdata[i])
        rt.pa_rc_inc(sub)
        si: int = sub
        rt.pa_list_append(lists, si, 1)
        rt.pa_rc_dec(sub)
        i += 1
    out = pa_zipn_list(lists)
    rt.pa_rc_temp_take(lists)
    rt.pa_rc_dec(lists)
    return out


def pa_enumerate_list_start(seq: ptr[PaList], start: int) -> ptr[PaList]:
    n = seq.len
    out = rt.pa_list_new(n, 1)
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    pk = _enum_pair_kind(seq.elem_kind)
    ok = _own_kind(seq.elem_kind)
    sd: ptr[int] = seq.data
    i = 0
    while i < n:
        ev = sd[i]
        pair = rt.pa_list_new(2, pk)
        pair.len = 2
        pd: ptr[int] = pair.data
        pd[0] = start + i
        pd[1] = ev
        _own_inc(ok, ev)
        rt.pa_rc_inc(pair)
        pi: int = pair
        rt.pa_list_append(out, pi, 1)
        i += 1
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    return out


def pa_enumerate_list(seq: ptr[PaList]) -> ptr[PaList]:
    return pa_enumerate_list_start(seq, 0)


def pa_zipn_list(rows: ptr[PaList]) -> ptr[PaList]:
    if rows == 0 or rows.len == 0:
        return rt.pa_list_new(0, 1)
    k = rows.len
    oks: ptr[int] = rt.malloc(8 * k)
    if oks == 0:
        rt.pa_raise_c("MemoryError", "zip")
    rd: ptr[int] = rows.data
    min_len = -1
    all_zero = 1
    all_one = 1
    i = 0
    while i < k:
        c: ptr[PaList] = rd[i]
        if c == 0:
            rt.free(oks)
            return rt.pa_list_new(0, 1)
        if min_len < 0 or c.len < min_len:
            min_len = c.len
        ok = _own_kind(c.elem_kind)
        oks[i] = ok
        if ok != 0:
            all_zero = 0
        if ok != 1:
            all_one = 0
        i += 1
    n = 0 if min_len < 0 else min_len
    pk = 0 if all_zero != 0 else (1 if all_one != 0 else 2)
    out = rt.pa_list_new(n, 1)
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    rt.pa_rc_inc(rows)
    rt.pa_rc_temp(rows)
    i = 0
    while i < n:
        tup = rt.pa_list_new(k, pk)
        tup.len = k
        td: ptr[int] = tup.data
        j = 0
        while j < k:
            c2: ptr[PaList] = rd[j]
            cd: ptr[int] = c2.data
            v = cd[i]
            td[j] = v
            if oks[j] == 1:
                rt.pa_rc_inc(v)
            j += 1
        rt.pa_rc_inc(tup)
        ti: int = tup
        rt.pa_list_append(out, ti, 1)
        i += 1
    rt.pa_rc_temp_take(rows)
    rt.pa_rc_dec(rows)
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    rt.free(oks)
    return out


def pa_zip2_list(a: ptr[PaList], b: ptr[PaList]) -> ptr[PaList]:
    n = a.len if a.len < b.len else b.len
    oa = _own_kind(a.elem_kind)
    ob = _own_kind(b.elem_kind)
    pk = _zip_pair_kind(oa, ob)
    out = rt.pa_list_new(n, 1)
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    ad: ptr[int] = a.data
    bd: ptr[int] = b.data
    i = 0
    while i < n:
        x = ad[i]
        y = bd[i]
        pair = rt.pa_list_new(2, pk)
        pair.len = 2
        pd: ptr[int] = pair.data
        pd[0] = x
        pd[1] = y
        if pk != 0:
            _own_inc(oa, x)
            _own_inc(ob, y)
        rt.pa_rc_inc(pair)
        pi: int = pair
        rt.pa_list_append(out, pi, 1)
        i += 1
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    return out


def pa_zipn_list_strict(rows: ptr[PaList], strict: int) -> ptr[PaList]:
    if strict != 0 and rows != 0 and rows.len >= 2:
        rd: ptr[int] = rows.data
        first: ptr[PaList] = rd[0]
        base = first.len if first != 0 else 0
        i = 1
        while i < rows.len:
            cur: ptr[PaList] = rd[i]
            nc = cur.len if cur != 0 else 0
            if nc != base:
                _zip_strict_fail(i + 1, nc, base)
            i += 1
    return pa_zipn_list(rows)


def pa_zip2_list_strict(a: ptr[PaList], b: ptr[PaList], strict: int) -> ptr[PaList]:
    if strict != 0 and a.len != b.len:
        _zip_strict_fail(2, b.len, a.len)
    return pa_zip2_list(a, b)


def pa_rt_mm_selftest() -> None:
    s1 = rt.str_new_c("bb", 2)
    s2 = rt.str_new_c("a", 1)
    seq = rt.pa_list_new(2, 1)
    rt.pa_rc_inc(seq)
    rt.pa_rc_temp(seq)
    s1i: int = s1
    s2i: int = s2
    rt.pa_list_append(seq, s1i, 1)
    rt.pa_list_append(seq, s2i, 1)
    kk = 0
    while kk <= 2:
        keys = rt.pa_list_new(2, kk)
        rt.pa_rc_inc(keys)
        rt.pa_rc_temp(keys)
        rt.pa_list_append(keys, 2, 0)
        rt.pa_list_append(keys, 1, 0)
        v = rt.pa_minmax_by_keys(seq, keys, 0, 0, 0)
        rt.pa_rc_dec_unknown(v)
        rt.pa_rc_temp_take(keys)
        rt.pa_rc_dec(keys)
        kk += 1
    rt.pa_rc_temp_take(seq)
    rt.pa_rc_dec(seq)


def pa_rt_selftest() -> None:
    pa_rt_mm_selftest()
    a = rt.pa_list_new(2, 0)
    rt.pa_rc_inc(a)
    rt.pa_rc_temp(a)
    rt.pa_list_append(a, 1, 0)
    rt.pa_list_append(a, 2, 0)
    b = rt.pa_list_new(2, 0)
    rt.pa_rc_inc(b)
    rt.pa_rc_temp(b)
    rt.pa_list_append(b, 3, 0)
    rt.pa_list_append(b, 4, 0)
    rows = rt.pa_list_new(2, 1)
    rt.pa_rc_inc(rows)
    rt.pa_rc_temp(rows)
    rt.pa_rc_inc(a)
    ai: int = a
    rt.pa_list_append(rows, ai, 1)
    rt.pa_rc_inc(b)
    bi: int = b
    rt.pa_list_append(rows, bi, 1)
    out = pa_zip_star(rows)
    oi: int = out
    row0 = rt.pa_any_index(oi, 0)
    rt.pa_any_index(row0, 0)
    rt.pa_any_index(row0, 1)
    rt.pa_rc_temp_take(rows)
    rt.pa_rc_dec(rows)
    rt.pa_rc_temp_take(b)
    rt.pa_rc_dec(b)
    rt.pa_rc_temp_take(a)
    rt.pa_rc_dec(a)

