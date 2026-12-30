# Non-leaf self-hosted itertools + collections.Counter module replacing:
#   bootstrap/runtime_selfhost_itertools_core.c
#   bootstrap/runtime_selfhost_stdlib_finish.c
cimport rt_abi as rt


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


def _push_tuple(out: ptr[PaList], vals: ptr[int], n: int, elem_kind: int) -> None:
    tup = rt.pa_list_new(n, elem_kind)
    i = 0
    while i < n:
        _own_inc(elem_kind, vals[i])
        rt.pa_list_append(tup, vals[i], elem_kind)
        i += 1
    ti: int = tup
    rt.pa_list_append(out, ti, 1)


def _seq_at(seqs: ptr[PaList], i: int) -> ptr[PaList]:
    sd: ptr[int] = seqs.data
    s: ptr[PaList] = sd[i]
    return s


def _odometer_next(idx: ptr[int], lens: ptr[int], n: int) -> int:
    k = n - 1
    while k >= 0:
        nv = idx[k] + 1
        if nv < lens[k]:
            idx[k] = nv
            return 1
        idx[k] = 0
        k -= 1
    return 0


def _comb_next(idx: ptr[int], n: int, r: int, replacement: int) -> int:
    if r <= 0 or n <= 0:
        return 0
    if replacement == 0:
        i = r - 1
        while i >= 0:
            if idx[i] != i + n - r:
                break
            i -= 1
        if i < 0:
            return 0
        idx[i] = idx[i] + 1
        j = i + 1
        while j < r:
            idx[j] = idx[j - 1] + 1
            j += 1
        return 1
    i = r - 1
    while i >= 0:
        if idx[i] != n - 1:
            break
        i -= 1
    if i < 0:
        return 0
    v = idx[i] + 1
    j = i
    while j < r:
        idx[j] = v
        j += 1
    return 1


def _perm_next(idx: ptr[int], n: int, r: int) -> int:
    if r <= 0 or n <= 0 or r > n:
        return 0
    a = r
    b = n - 1
    while a < b:
        t = idx[a]
        idx[a] = idx[b]
        idx[b] = t
        a += 1
        b -= 1
    i = n - 2
    while i >= 0:
        if idx[i] < idx[i + 1]:
            break
        i -= 1
    if i < 0:
        return 0
    j = n - 1
    while j > i:
        if idx[j] > idx[i]:
            break
        j -= 1
    t = idx[i]
    idx[i] = idx[j]
    idx[j] = t
    a = i + 1
    b = n - 1
    while a < b:
        t = idx[a]
        idx[a] = idx[b]
        idx[b] = t
        a += 1
        b -= 1
    return 1


# ── itertools exports ────────────────────────────────────────────────────────
def pa_itertools_product(seqs: ptr[PaList], elem_kind: int, repeat: int) -> ptr[PaList]:
    orig_n = seqs.len
    if repeat < 0:
        repeat = 0
    if orig_n != 0 and repeat > 9223372036854775807 // orig_n:
        repeat = 1
    n = orig_n * repeat
    total = 1
    has_empty = 0
    i = 0
    while i < n:
        sl = _seq_at(seqs, i % orig_n).len
        if sl == 0:
            has_empty = 1
            total = 0
            break
        if total > 9223372036854775807 // sl:
            total = 0
            break
        total *= sl
        i += 1
    cap = 0 if total > 1048576 else total
    out = rt.pa_list_new(cap, 1)
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    if n == 0:
        dummy: ptr[int] = rt.calloc(1, 8)
        _push_tuple(out, dummy, 0, elem_kind)
        rt.free(dummy)
        rt.pa_rc_temp_take(out)
        rt.pa_rc_dec(out)
        return out
    if has_empty != 0:
        rt.pa_rc_temp_take(out)
        rt.pa_rc_dec(out)
        return out
    idx: ptr[int] = rt.calloc(n, 8)
    lens: ptr[int] = rt.malloc(n * 8)
    vals: ptr[int] = rt.calloc(n, 8)
    if idx == 0 or lens == 0 or vals == 0:
        rt.panic_c("out of memory")
    i = 0
    while i < n:
        lens[i] = _seq_at(seqs, i % orig_n).len
        i += 1
    while True:
        i = 0
        while i < n:
            cur_s = _seq_at(seqs, i % orig_n)
            cd: ptr[int] = cur_s.data
            vals[i] = cd[idx[i]]
            i += 1
        _push_tuple(out, vals, n, elem_kind)
        if _odometer_next(idx, lens, n) == 0:
            break
    rt.free(vals)
    rt.free(lens)
    rt.free(idx)
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    return out


def pa_itertools_permutations(pool: ptr[PaList], r: int, elem_kind: int) -> ptr[PaList]:
    n = pool.len
    if r < 0:
        r = n
    out = rt.pa_list_new(0, 1)
    if r > n:
        return out
    if r == 0:
        rt.pa_rc_inc(out)
        rt.pa_rc_temp(out)
        dummy: ptr[int] = rt.calloc(1, 8)
        _push_tuple(out, dummy, 0, elem_kind)
        rt.free(dummy)
        rt.pa_rc_temp_take(out)
        rt.pa_rc_dec(out)
        return out
    idx: ptr[int] = rt.malloc(n * 8)
    cur: ptr[int] = rt.malloc(r * 8)
    if idx == 0 or cur == 0:
        rt.panic_c("out of memory")
    i = 0
    while i < n:
        idx[i] = i
        i += 1
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    pdata: ptr[int] = pool.data
    while True:
        i = 0
        while i < r:
            cur[i] = pdata[idx[i]]
            i += 1
        _push_tuple(out, cur, r, elem_kind)
        if _perm_next(idx, n, r) == 0:
            break
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    rt.free(cur)
    rt.free(idx)
    return out


def _iter_comb(pool: ptr[PaList], r: int, elem_kind: int, replacement: int) -> ptr[PaList]:
    if r < 0:
        rt.pa_raise_c("ValueError", "r must be non-negative")
    n = pool.len
    out = rt.pa_list_new(0, 1)
    if replacement == 0 and r > n:
        return out
    if r == 0:
        rt.pa_rc_inc(out)
        rt.pa_rc_temp(out)
        dummy: ptr[int] = rt.calloc(1, 8)
        _push_tuple(out, dummy, 0, elem_kind)
        rt.free(dummy)
        rt.pa_rc_temp_take(out)
        rt.pa_rc_dec(out)
        return out
    if n == 0:
        return out
    idx: ptr[int] = rt.malloc(r * 8)
    cur: ptr[int] = rt.malloc(r * 8)
    if idx == 0 or cur == 0:
        rt.panic_c("out of memory")
    i = 0
    while i < r:
        idx[i] = 0 if replacement != 0 else i
        i += 1
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    pdata: ptr[int] = pool.data
    while True:
        i = 0
        while i < r:
            cur[i] = pdata[idx[i]]
            i += 1
        _push_tuple(out, cur, r, elem_kind)
        if _comb_next(idx, n, r, replacement) == 0:
            break
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    rt.free(cur)
    rt.free(idx)
    return out


def pa_itertools_combinations(pool: ptr[PaList], r: int, elem_kind: int) -> ptr[PaList]:
    return _iter_comb(pool, r, elem_kind, 0)


def pa_itertools_combinations_wr(pool: ptr[PaList], r: int, elem_kind: int) -> ptr[PaList]:
    return _iter_comb(pool, r, elem_kind, 1)


def pa_itertools_accumulate(xs: ptr[PaList], is_float: int) -> ptr[PaList]:
    n = xs.len
    out = rt.pa_list_new(n, 4 if is_float != 0 else xs.elem_kind)
    if is_float != 0:
        if n > 0:
            sd: ptr[float] = xs.data
            dd: ptr[float] = out.data
            facc = 0.0
            i = 0
            while i < n:
                facc += sd[i]
                dd[i] = facc
                i += 1
            out.len = n
        return out
    if n > 0 and out.elem_kind == 0:
        sdi: ptr[int] = xs.data
        ddi: ptr[int] = out.data
        acc = 0
        i = 0
        while i < n:
            acc += sdi[i]
            ddi[i] = acc
            i += 1
        out.len = n
        return out
    sdi2: ptr[int] = xs.data
    acc2 = 0
    i = 0
    while i < n:
        acc2 += sdi2[i]
        _own_inc(out.elem_kind, acc2)
        rt.pa_list_append(out, acc2, 0)
        i += 1
    return out


# ── stdlib_finish exports ────────────────────────────────────────────────────
def pa_iter_chain_from_iterable(outer: ptr[PaList]) -> ptr[PaList]:
    out = rt.pa_list_new(0, 2)
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    odata: ptr[int] = outer.data
    i = 0
    while i < outer.len:
        v = odata[i]
        if _unknown_is_heap(v) == 0:
            rt.pa_raise_c("TypeError", "itertools.chain.from_iterable() got a non-iterable element")
        hdr: ptr[PaRcHeader] = v - 32
        kind: int = hdr.kind
        if kind == 1:
            src: ptr[PaList] = v
            sd: ptr[int] = src.data
            if src.elem_kind == 4:
                sf: ptr[float] = src.data
                k = 0
                while k < src.len:
                    rt.pa_list_append(out, rt.pa_any_from_f64(sf[k]), 2)
                    k += 1
                i += 1
                continue
            k = 0
            while k < src.len:
                e = sd[k]
                if src.elem_kind == 1:
                    rt.pa_rc_inc(e)
                elif src.elem_kind == 2:
                    rt.pa_rc_inc_unknown(e)
                rt.pa_list_append(out, e, 2)
                k += 1
            i += 1
            continue
        if kind == 6:
            rg: ptr[PaRange] = v
            n = rg.len
            st = rg.start
            step = rg.step
            k = 0
            while k < n:
                rt.pa_list_append(out, st + k * step, 2)
                k += 1
            i += 1
            continue
        rt.pa_raise_c("TypeError", "itertools.chain.from_iterable() got a non-iterable element")
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    return out


def pa_itertools_chain(a: ptr[PaList], b: ptr[PaList], elem_kind: int) -> ptr[PaList]:
    out = rt.pa_list_new(a.len + b.len, elem_kind)
    rt.pa_list_extend(out, a)
    rt.pa_list_extend(out, b)
    return out


def pa_itertools_repeat(v: int, n: int, elem_kind: int) -> ptr[PaList]:
    cnt = 0 if n < 0 else n
    out = rt.pa_list_new(cnt, elem_kind)
    i = 0
    while i < cnt:
        _own_inc(elem_kind, v)
        rt.pa_list_append(out, v, elem_kind)
        i += 1
    return out


def _zip_longest_impl(seqs: ptr[PaList], elem_kind: int, fill: int) -> ptr[PaList]:
    n = seqs.len
    maxlen = 0
    i = 0
    while i < n:
        sl = _seq_at(seqs, i).len
        if sl > maxlen:
            maxlen = sl
        i += 1
    out = rt.pa_list_new(maxlen, 1)
    vals: ptr[int] = rt.malloc((n if n > 0 else 1) * 8)
    if vals == 0:
        rt.panic_c("out of memory")
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    row = 0
    while row < maxlen:
        i = 0
        while i < n:
            s = _seq_at(seqs, i)
            sd: ptr[int] = s.data
            vals[i] = sd[row] if row < s.len else fill
            i += 1
        _push_tuple(out, vals, n, elem_kind)
        row += 1
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    rt.free(vals)
    return out


def pa_itertools_zip_longest(seqs: ptr[PaList], elem_kind: int) -> ptr[PaList]:
    return _zip_longest_impl(seqs, elem_kind, 0)


def pa_itertools_zip_longest_fill(seqs: ptr[PaList], elem_kind: int, fill: int) -> ptr[PaList]:
    return _zip_longest_impl(seqs, elem_kind, fill)


def pa_collections_counter(src: ptr[PaList], key_kind: int, key_own: int) -> ptr[PaDict]:
    sk = 2 if src.elem_kind == 3 else src.elem_kind
    if sk > key_own:
        key_own = sk
    d = rt.pa_dict_new(key_kind, key_own, 0, -1, -1)
    sd: ptr[int] = src.data
    i = 0
    while i < src.len:
        k = sd[i]
        c = rt.pa_dict_get_or(d, k, 0)
        _own_inc(key_own, k)
        rt.pa_dict_set(d, k, c + 1)
        i += 1
    return d


def _pair_gt(keys_v: ptr[int], idxs: ptr[int], a: int, b: int) -> int:
    va = keys_v[a]
    vb = keys_v[b]
    if va != vb:
        return 1 if va > vb else 0
    return 1 if idxs[a] < idxs[b] else 0


def pa_collections_most_common(d: ptr[PaDict], n: int) -> ptr[PaList]:
    m = d.len
    sz = m if m > 0 else 1
    keys: ptr[int] = rt.malloc(sz * 8)
    vals: ptr[int] = rt.malloc(sz * 8)
    idxs: ptr[int] = rt.malloc(sz * 8)
    if keys == 0 or vals == 0 or idxs == 0:
        rt.panic_c("out of memory")
    i = 0
    while i < m:
        keys[i] = rt.pa_dict_key_at(d, i)
        vals[i] = rt.pa_dict_val_at(d, i)
        idxs[i] = i
        i += 1
    # Stable top-down merge sort (descending val, ascending original index).
    tk: ptr[int] = rt.malloc(sz * 8)
    tv: ptr[int] = rt.malloc(sz * 8)
    ti: ptr[int] = rt.malloc(sz * 8)
    if tk == 0 or tv == 0 or ti == 0:
        rt.panic_c("out of memory")
    width = 1
    while width < m:
        left = 0
        while left < m:
            mid = left + width
            if mid > m:
                mid = m
            right = left + width * 2
            if right > m:
                right = m
            p = left
            q = mid
            o = left
            while p < mid and q < right:
                if _pair_gt(vals, idxs, p, q) != 0:
                    tk[o] = keys[p]
                    tv[o] = vals[p]
                    ti[o] = idxs[p]
                    p += 1
                else:
                    tk[o] = keys[q]
                    tv[o] = vals[q]
                    ti[o] = idxs[q]
                    q += 1
                o += 1
            while p < mid:
                tk[o] = keys[p]
                tv[o] = vals[p]
                ti[o] = idxs[p]
                p += 1
                o += 1
            while q < right:
                tk[o] = keys[q]
                tv[o] = vals[q]
                ti[o] = idxs[q]
                q += 1
                o += 1
            left += width * 2
        c = 0
        while c < m:
            keys[c] = tk[c]
            vals[c] = tv[c]
            idxs[c] = ti[c]
            c += 1
        width *= 2
    rt.free(ti)
    rt.free(tv)
    rt.free(tk)
    take = 0 if n < 0 else (m if n > m else n)
    k_own: int = d.key_own
    v_own: int = d.val_own
    tkind = 1 if (k_own == 1 and v_own == 1) else (0 if (k_own == 0 and v_own == 0) else 2)
    out = rt.pa_list_new(take, 1)
    rt.pa_rc_inc(out)
    rt.pa_rc_temp(out)
    i = 0
    while i < take:
        tup = rt.pa_list_new(2, tkind)
        _own_inc(k_own, keys[i])
        rt.pa_list_append(tup, keys[i], tkind)
        _own_inc(v_own, vals[i])
        rt.pa_list_append(tup, vals[i], tkind)
        tup_i: int = tup
        rt.pa_list_append(out, tup_i, 1)
        i += 1
    rt.pa_rc_temp_take(out)
    rt.pa_rc_dec(out)
    rt.free(idxs)
    rt.free(vals)
    rt.free(keys)
    return out
