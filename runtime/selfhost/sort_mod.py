# Self-hosted adaptive stable Timsort and min/max(key=...) (Phase 4).
# Replaces bootstrap/runtime_selfhost_sort_scalar.c and
# bootstrap/runtime_selfhost_sort_finish.c (zero C bridge).
cimport rt_abi as rt


# ── Low-level raw word helpers (avoids pa_dyn_from_optional on nullable ptrs) ──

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


def _u64_lt(a: int, b: int) -> int:
    sign = -9223372036854775807 - 1
    if (a ^ sign) < (b ^ sign):
        return 1
    return 0


def _nb_is_ptr(v: int) -> int:
    if rt.pa_nanbox_on == 0 and rt.pa_nanbox_int_tag == 0:
        return 0
    tag = (v >> 48) & 65535
    if tag == 65528:
        return 1
    return 0


def _nb_untag_ptr(v: int) -> int:
    return v & 281474976710655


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


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


# ── Context layout (ctx: ptr[int], 9 words) ──────────────────────────────────
# [0] mode:
#     0 = i64, 1 = f64, 2 = str, 3 = uk_num, 4 = desc, 5 = u64,
#     10 = flat tuple, 11 = DSU keys, 12 = permutation indices
# [1] desc_addr (for mode 4) or plan_addr (for mode 10, 11)
# [2] keys_addr (for mode 11, 12)
# [3] scratch_addr (optional pre-allocated merge workspace)
# [4] kind (for mode 12)
# [5] family (for mode 12: 1=NUM, 2=STR, 4=OTHER, 8=PATH)
# [6] reverse (for mode 12)
# [7] ftmp_addr (16-byte scratch buffer for float bitcasts & box out)
# [8] desc_cursor_addr (8-byte cursor word for recursive descriptor compare)

# SortFlatPlan layout (16 bytes): [0..7]=ops[8], [8]=n(i64), [16]=all_word(i64) -> 24 bytes


def _f64_cmp_bits(ftmp: int, a: int, b: int) -> int:
    _wr64(ftmp, a)
    _wr64(ftmp + 8, b)
    fp: ptr[float] = ftmp
    x = fp[0]
    y = fp[1]
    if x > y:
        return 1
    if x < y:
        return -1
    return 0


def _word_cmp(a: int, b: int) -> int:
    if a > b:
        return 1
    if a < b:
        return -1
    return 0


def _scalar_cmp(ftmp: int, op: int, a: int, b: int) -> int:
    if op == 117:
        if _u64_lt(b, a) != 0:
            return 1
        if _u64_lt(a, b) != 0:
            return -1
        return 0
    if op == 102:
        return _f64_cmp_bits(ftmp, a, b)
    if op == 115:
        r = rt.pa_str_cmp(a, b)
        if r < 0:
            return -1
        if r > 0:
            return 1
        return 0
    if op == 98:
        r = rt.pa_big_cmp(a, b)
        if r < 0:
            return -1
        if r > 0:
            return 1
        return 0
    return _word_cmp(a, b)


def _desc_skip(cur_p: ptr[int]) -> None:
    p = cur_p[0]
    c = _rd8(p)
    cur_p[0] = p + 1
    if c == 108:
        _desc_skip(cur_p)
    elif c == 116:
        n = _rd8(p + 1)
        cur_p[0] = p + 2
        i = 0
        while i < n:
            _desc_skip(cur_p)
            i += 1


def _desc_cmp(ftmp: int, a: int, b: int, cur_p: ptr[int], depth: int) -> int:
    p = cur_p[0]
    c = _rd8(p)
    cur_p[0] = p + 1
    if c == 117 or c == 102 or c == 115 or c == 98:
        return _scalar_cmp(ftmp, c, a, b)
    if c != 108 and c != 116:
        return _word_cmp(a, b)
    n = -1
    child = cur_p[0]
    if c == 116:
        n = _rd8(child)
        cur_p[0] = child + 1
    else:
        _desc_skip(cur_p)
    if depth >= 32 or a == 0 or b == 0:
        if c == 116:
            i = 0
            while i < n:
                _desc_skip(cur_p)
                i += 1
        return _word_cmp(a, b)
    la = _rd64(a)
    lb = _rd64(b)
    m = la if la < lb else lb
    if a == b:
        if c == 116:
            i = 0
            while i < n:
                _desc_skip(cur_p)
                i += 1
        return 0
    da: ptr[int] = _rd64(a + 16)
    db: ptr[int] = _rd64(b + 16)
    if c == 116:
        k = m if m < n else n
        i = 0
        while i < k:
            r = _desc_cmp(ftmp, da[i], db[i], cur_p, depth + 1)
            if r != 0:
                return r
            i += 1
        i = k
        while i < n:
            _desc_skip(cur_p)
            i += 1
        i = n
        while i < m:
            r = _word_cmp(da[i], db[i])
            if r != 0:
                return r
            i += 1
    else:
        sub_p: ptr[int] = rt.malloc(8)
        i = 0
        while i < m:
            sub_p[0] = child
            r = _desc_cmp(ftmp, da[i], db[i], sub_p, depth + 1)
            if r != 0:
                rt.free(sub_p)
                return r
            i += 1
        rt.free(sub_p)
    return _word_cmp(la, lb)


def _flat_plan_build(d_addr: int, dlen: int, plan_addr: int) -> int:
    if d_addr == 0 or dlen < 2 or _rd8(d_addr) != 116:
        return 0
    n = _rd8(d_addr + 1)
    if n < 1 or n > 8:
        return 0
    q = d_addr + 2
    end = d_addr + dlen
    all_word = 1
    ops: ptr[u8] = plan_addr
    i = 0
    while i < n:
        if q >= end:
            return 0
        c = _rd8(q)
        if c == 108 or c == 116:
            return 0
        ops[i] = c
        if c != 105 and c != 120:
            all_word = 0
        q += 1
        i += 1
    if q != end:
        return 0
    _wr64(plan_addr + 8, n)
    _wr64(plan_addr + 16, all_word)
    return 1


def _flat_cmp(ftmp: int, plan_addr: int, a: int, b: int) -> int:
    if a == b:
        return 0
    if a == 0 or b == 0:
        return _word_cmp(a, b)
    la = _rd64(a)
    lb = _rd64(b)
    m = la if la < lb else lb
    n = _rd64(plan_addr + 8)
    k = m if m < n else n
    da: ptr[int] = _rd64(a + 16)
    db: ptr[int] = _rd64(b + 16)
    if _rd64(plan_addr + 16) != 0:
        i = 0
        while i < m:
            x = da[i]
            y = db[i]
            if x != y:
                return 1 if x > y else -1
            i += 1
    else:
        ops: ptr[u8] = plan_addr
        i = 0
        while i < k:
            op: int = ops[i]
            r = _scalar_cmp(ftmp, op, da[i], db[i])
            if r != 0:
                return r
            i += 1
        i = k
        while i < m:
            r = _word_cmp(da[i], db[i])
            if r != 0:
                return r
            i += 1
    return _word_cmp(la, lb)


def _key_lt(ctx: ptr[int], ia: int, ib: int) -> int:
    plan_addr = ctx[1]
    arity = _rd64(plan_addr + 8)
    all_word = _rd64(plan_addr + 16)
    keys_base = ctx[2]
    a: ptr[int] = keys_base + ia * arity * 8
    b: ptr[int] = keys_base + ib * arity * 8
    if all_word != 0:
        j = 0
        while j < arity:
            x = a[j]
            y = b[j]
            if x != y:
                return 1 if x < y else 0
            j += 1
    else:
        ftmp = ctx[7]
        ops: ptr[u8] = plan_addr
        j = 0
        while j < arity:
            op: int = ops[j]
            r = _scalar_cmp(ftmp, op, a[j], b[j])
            if r != 0:
                return 1 if r < 0 else 0
            j += 1
    return 1 if ia < ib else 0


def _index_lt(ctx: ptr[int], ia: int, ib: int) -> int:
    keys: ptr[int] = ctx[2]
    rev = ctx[6]
    a = keys[ib] if rev != 0 else keys[ia]
    b = keys[ia] if rev != 0 else keys[ib]
    kind = ctx[4]
    if kind == 4 and ctx[1] != 0:
        cur_p: ptr[int] = ctx[8]
        cur_p[0] = ctx[1]
        return 1 if _desc_cmp(ctx[7], a, b, cur_p, 0) < 0 else 0
    fam = ctx[5]
    if kind == 2 or fam == 2:
        return 1 if rt.pa_str_cmp(a, b) < 0 else 0
    if kind == 1:
        return 1 if _f64_cmp_bits(ctx[7], a, b) < 0 else 0
    if kind == 5:
        return _u64_lt(a, b)
    if fam == 1:
        return 1 if rt.pa_num_cmp_words(a, 3, b, 3) == -1 else 0
    if fam == 8:
        return 1 if rt.pa_path_cmp(a, b) < 0 else 0
    if fam == 4:
        fn = rt.pa_instance_dunder_fn(a, 1)
        fn_a: int = fn
        if fn_a == 0:
            rt.pa_raise_c("TypeError", "sort key has no __lt__")
        return 1 if rt.pa_call_fn2(fn_a, a, b) != 0 else 0
    return 1 if a < b else 0


def _less(ctx: ptr[int], a: int, b: int) -> int:
    mode = ctx[0]
    if mode == 0:
        return 1 if a < b else 0
    if mode == 5:
        return _u64_lt(a, b)
    if mode == 1:
        return 1 if _f64_cmp_bits(ctx[7], a, b) < 0 else 0
    if mode == 2:
        return 1 if rt.pa_str_cmp(a, b) < 0 else 0
    if mode == 3:
        return 1 if rt.pa_num_cmp_words(a, 3, b, 3) == -1 else 0
    if mode == 4:
        cur_p: ptr[int] = ctx[8]
        cur_p[0] = ctx[1]
        return 1 if _desc_cmp(ctx[7], a, b, cur_p, 0) < 0 else 0
    if mode == 10:
        return 1 if _flat_cmp(ctx[7], ctx[1], a, b) < 0 else 0
    if mode == 11:
        return _key_lt(ctx, a, b)
    return _index_lt(ctx, a, b)


# ── Parameterized stable adaptive Timsort ────────────────────────────────────

def _bin_ins(ctx: ptr[int], a: ptr[int], lo: int, hi: int) -> None:
    i = lo + 1
    while i < hi:
        v = a[i]
        if _less(ctx, v, a[i - 1]) == 0:
            i += 1
            continue
        left = lo
        right = i
        while left < right:
            m = left + (right - left) // 2
            if _less(ctx, v, a[m]) != 0:
                right = m
            else:
                left = m + 1
        j = i
        while j > left:
            a[j] = a[j - 1]
            j -= 1
        a[left] = v
        i += 1


def _count_run(ctx: ptr[int], a: ptr[int], n: int, lo: int) -> int:
    if lo + 1 >= n:
        return 1
    hi = lo + 1
    if _less(ctx, a[hi], a[lo]) != 0:
        while hi + 1 < n and _less(ctx, a[hi + 1], a[hi]) != 0:
            hi += 1
        i = lo
        j = hi
        while i < j:
            t = a[i]
            a[i] = a[j]
            a[j] = t
            i += 1
            j -= 1
        return hi - lo + 1
    while hi + 1 < n and _less(ctx, a[hi + 1], a[hi]) == 0:
        hi += 1
    return hi - lo + 1


def _merge(ctx: ptr[int], a: ptr[int], lo: int, mid: int, hi: int, tmp: ptr[int]) -> None:
    n1 = mid - lo
    n2 = hi - mid
    a_base: int = a
    t_base: int = tmp
    if n1 <= n2:
        rt.memcpy(t_base, a_base + lo * 8, n1 * 8)
        i = 0
        j = mid
        k = lo
        while i < n1 and j < hi:
            if _less(ctx, a[j], tmp[i]) != 0:
                a[k] = a[j]
                j += 1
            else:
                a[k] = tmp[i]
                i += 1
            k += 1
        while i < n1:
            a[k] = tmp[i]
            i += 1
            k += 1
    else:
        rt.memcpy(t_base, a_base + mid * 8, n2 * 8)
        i = mid - 1
        j = n2 - 1
        k = hi - 1
        while i >= lo and j >= 0:
            if _less(ctx, tmp[j], a[i]) != 0:
                a[k] = a[i]
                i -= 1
            else:
                a[k] = tmp[j]
                j -= 1
            k -= 1
        while j >= 0:
            a[k] = tmp[j]
            j -= 1
            k -= 1


def _merge_at(ctx: ptr[int], a: ptr[int], st_base: ptr[int], st_len: ptr[int],
              sp: int, i: int, tmp: ptr[int]) -> int:
    lo = st_base[i - 1]
    mid = st_base[i]
    hi = mid + st_len[i]
    _merge(ctx, a, lo, mid, hi, tmp)
    st_len[i - 1] = hi - lo
    j = i
    while j < sp - 1:
        st_base[j] = st_base[j + 1]
        st_len[j] = st_len[j + 1]
        j += 1
    return sp - 1


def _minrun(n: int) -> int:
    r = 0
    while n >= 64:
        r = r | (n & 1)
        n = n >> 1
    return n + r


def _timsort(ctx: ptr[int], a: ptr[int], n: int) -> None:
    if n < 2:
        return
    if n < 64:
        _count_run(ctx, a, n, 0)
        _bin_ins(ctx, a, 0, n)
        return
    mr = _minrun(n)
    ws_addr = 0
    tmp_addr = ctx[3]
    if tmp_addr == 0:
        ws_addr = rt.calloc(48, 1)
        rt.list_buf_grow(ws_addr, n // 2 + 1)
        tmp_addr = _rd64(ws_addr + 16)
    tmp: ptr[int] = tmp_addr
    st_base: ptr[int] = rt.malloc(128 * 8)
    st_len: ptr[int] = rt.malloc(128 * 8)
    sp = 0
    lo = 0
    while lo < n:
        r = _count_run(ctx, a, n, lo)
        if r < mr:
            hi = lo + mr
            if hi > n:
                hi = n
            _bin_ins(ctx, a, lo, hi)
            r = hi - lo
        st_base[sp] = lo
        st_len[sp] = r
        sp += 1
        while True:
            if sp >= 3 and st_len[sp - 3] <= st_len[sp - 2] + st_len[sp - 1]:
                idx = (sp - 1) if st_len[sp - 3] < st_len[sp - 1] else (sp - 2)
                sp = _merge_at(ctx, a, st_base, st_len, sp, idx, tmp)
            elif sp >= 2 and st_len[sp - 2] <= st_len[sp - 1]:
                sp = _merge_at(ctx, a, st_base, st_len, sp, sp - 1, tmp)
            else:
                break
        lo += r
    while sp > 1:
        sp = _merge_at(ctx, a, st_base, st_len, sp, sp - 1, tmp)
    rt.free(st_base)
    rt.free(st_len)
    if ws_addr != 0:
        rt.list_destroy(ws_addr)
        rt.free(ws_addr)


# ── Flat DSU sort for scalar tuple records ───────────────────────────────────

def _sort_dense_records(keys: ptr[int], arity: int, n: int,
                        idx: ptr[int], ends: ptr[int]) -> int:
    lo = keys[0]
    hi = keys[0]
    i = 1
    while i < n:
        x = keys[i * arity]
        if x < lo:
            lo = x
        if x > hi:
            hi = x
        i += 1
    span = hi - lo
    if span == 0 or _u64_lt(span, n * 4) == 0:
        return 0
    shift = 0 if _u64_lt(span, n) != 0 else (1 if _u64_lt(span, n * 2) != 0 else 2)
    # Logical right shift on span
    if shift == 0:
        buckets = span + 1
    else:
        u = (span >> 1) & 9223372036854775807
        if shift == 2:
            u = u >> 1
        buckets = u + 1
    ends_a: int = ends
    rt.memset(ends_a, 0, buckets * 8)
    i = 0
    while i < n:
        diff = keys[i * arity] - lo
        if shift == 0:
            bkt = diff
        else:
            u = (diff >> 1) & 9223372036854775807
            if shift == 2:
                u = u >> 1
            bkt = u
        c = ends[bkt] + 1
        ends[bkt] = c
        if c > 16:
            return 0
        i += 1
    pos = 0
    k = 0
    while k < buckets:
        cnt = ends[k]
        ends[k] = pos
        pos += cnt
        k += 1
    i = 0
    while i < n:
        diff = keys[i * arity] - lo
        if shift == 0:
            bkt = diff
        else:
            u = (diff >> 1) & 9223372036854775807
            if shift == 2:
                u = u >> 1
            bkt = u
        p = ends[bkt]
        idx[p] = i
        ends[bkt] = p + 1
        i += 1
    start = 0
    k = 0
    while k < buckets:
        end_k = ends[k]
        i = start + 1
        while i < end_k:
            cur = idx[i]
            j = i
            ab: int = keys
            a_p: ptr[int] = ab + cur * arity * 8
            while j > start:
                b_p: ptr[int] = ab + idx[j - 1] * arity * 8
                col = 0
                while col < arity and a_p[col] == b_p[col]:
                    col += 1
                if col == arity or a_p[col] > b_p[col]:
                    break
                idx[j] = idx[j - 1]
                j -= 1
            idx[j] = cur
            i += 1
        start = end_k
        k += 1
    return 1


def _sort_flat_keys_try(l_addr: int, plan_addr: int) -> int:
    n = _rd64(l_addr)
    arity = _rd64(plan_addr + 8)
    if n < 64:
        return 0
    ops: ptr[u8] = plan_addr
    j = 0
    while j < arity:
        c: int = ops[j]
        if c != 105 and c != 120 and c != 117 and c != 102:
            return 0
        j += 1
    # SORT_KEYS_MAX_WORDS = 8388608
    if n > (8388608 // (3 * arity)):
        return 0
    ldata: ptr[int] = _rd64(l_addr + 16)
    i = 0
    while i < n:
        v = ldata[i]
        if v == 0 or _rd64(v) != arity:
            return 0
        i += 1
    key_words = n * arity
    buf_a: int = rt.malloc((2 * n + key_words) * 8)
    if buf_a == 0:
        return 0
    idx: ptr[int] = buf_a
    keys_a = buf_a + n * 8
    keys: ptr[int] = keys_a
    tmp_a = keys_a + key_words * 8
    tmp: ptr[int] = tmp_a
    i = 0
    while i < n:
        src: ptr[int] = _rd64(ldata[i] + 16)
        dst: ptr[int] = keys_a + i * arity * 8
        j = 0
        while j < arity:
            dst[j] = src[j]
            j += 1
        idx[i] = i
        i += 1
    dense_ok = 0
    if _rd64(plan_addr + 16) != 0:
        dense_ok = _sort_dense_records(keys, arity, n, idx, tmp)
    if dense_ok == 0:
        ctx: ptr[int] = rt.calloc(9, 8)
        ctx[0] = 11
        ctx[1] = plan_addr
        ctx[2] = keys_a
        ctx[3] = tmp_a
        ctx[7] = rt.malloc(16)
        ctx[8] = rt.malloc(8)
        _timsort(ctx, idx, n)
        rt.free(ctx[7])
        rt.free(ctx[8])
        rt.free(ctx)
    i = 0
    while i < n:
        tmp[i] = ldata[idx[i]]
        i += 1
    rt.memcpy(_rd64(l_addr + 16), tmp_a, n * 8)
    rt.free(buf_a)
    return 1


# ── Unknown-type family classification ───────────────────────────────────────

def _uk_sort_fam_one(v: int, zero_is_num: int, box_p: ptr[int]) -> int:
    if v == 0:
        return 1 if zero_is_num != 0 else 4
    if _unknown_is_heap(v) == 0:
        return 1
    box_p[0] = 0
    if rt.pa_any_intlike_box_value(v, box_p) != 0:
        return 1
    kind = _rd8(v - 32 + 24)
    if kind == 0:
        return 2
    if kind == 8 or kind == 9 or kind == 11:
        return 1
    if kind == 10:
        return 4
    if kind == 16:
        return 8
    return 4


def _uk_raise_mixed(f1: int, f2: int) -> None:
    msg: ptr[u8] = rt.malloc(160)
    if f1 == 1 and f2 == 2:
        rt.snprintf_cc(msg, 160, "'<' not supported between instances of '%s' and '%s'", "int", "str")
    elif f1 == 1:
        rt.snprintf_cc(msg, 160, "'<' not supported between instances of '%s' and '%s'", "int", "object")
    elif f1 == 2 and f2 == 1:
        rt.snprintf_cc(msg, 160, "'<' not supported between instances of '%s' and '%s'", "str", "int")
    elif f1 == 2:
        rt.snprintf_cc(msg, 160, "'<' not supported between instances of '%s' and '%s'", "str", "object")
    elif f2 == 1:
        rt.snprintf_cc(msg, 160, "'<' not supported between instances of '%s' and '%s'", "object", "int")
    elif f2 == 2:
        rt.snprintf_cc(msg, 160, "'<' not supported between instances of '%s' and '%s'", "object", "str")
    else:
        rt.snprintf_cc(msg, 160, "'<' not supported between instances of '%s' and '%s'", "object", "object")
    rt.pa_raise_c_ptr("TypeError", msg)


def _uk_sort_family(l_addr: int, zero_is_num: int) -> int:
    llen = _rd64(l_addr)
    ldata: ptr[int] = _rd64(l_addr + 16)
    box_p: ptr[int] = rt.malloc(8)
    fam = 0
    i = 0
    while i < llen:
        fam = fam | _uk_sort_fam_one(ldata[i], zero_is_num, box_p)
        i += 1
    rt.free(box_p)
    if (fam & (fam - 1)) != 0:
        f1 = 1 if (fam & 1) != 0 else (2 if (fam & 2) != 0 else 4)
        f2 = 4 if (fam & 4) != 0 else (2 if (fam & 2) != 0 else 1)
        _uk_raise_mixed(f1, f2)
    if fam == 4:
        all_inst = 1
        i = 0
        while i < llen:
            v = ldata[i]
            if v == 0 or _unknown_is_heap(v) == 0:
                all_inst = 0
                break
            if _rd8(v - 32 + 24) != 5:
                all_inst = 0
                break
            fn: int = rt.pa_instance_dunder_fn(v, 1)
            if fn == 0:
                all_inst = 0
                break
            i += 1
        if all_inst == 0:
            rt.pa_raise_c("TypeError", "'<' not supported between instances of 'object' and 'object'")
    return fam


# ── Permutation sort (handles reverse, key tables, __lt__ callbacks) ─────────

def _sort_permutation(dst_addr: int, keys_addr: int, kind: int, fam: int,
                      rev: int, desc_addr: int) -> None:
    n = _rd64(dst_addr)
    if n > (9223372036854775807 - 2097152) // 16:
        rt.panic_c("sort workspace too large")
    _gc_pin(dst_addr)
    mark = rt.pa_rc_mark()
    kobj = keys_addr
    if fam == 4:
        kobj = rt.pa_list_copy(keys_addr)
        rt.pa_rc_temp(kobj)
    work: int = rt.pa_list_new(2 * n, 0)
    rt.pa_rc_temp(work)
    idx_a = _rd64(work + 16)
    idx: ptr[int] = idx_a
    scratch_a = idx_a + n * 8
    scratch: ptr[int] = scratch_a
    i = 0
    while i < n:
        idx[i] = i
        i += 1
    ctx: ptr[int] = rt.calloc(9, 8)
    ctx[0] = 12
    ctx[1] = desc_addr
    ctx[2] = _rd64(kobj + 16)
    ctx[3] = scratch_a
    ctx[4] = kind
    ctx[5] = fam
    ctx[6] = rev
    ctx[7] = rt.malloc(16)
    ctx[8] = rt.malloc(8)
    _timsort(ctx, idx, n)
    rt.free(ctx[7])
    rt.free(ctx[8])
    rt.free(ctx)
    if _rd64(dst_addr) != n:
        rt.pa_raise_c("ValueError", "list modified during sort")
    ddata: ptr[int] = _rd64(dst_addr + 16)
    i = 0
    while i < n:
        scratch[i] = ddata[idx[i]]
        i += 1
    if _rd64(dst_addr + 24) == 2:
        rt.pa_list_drop_bits(dst_addr)
    rt.memcpy(_rd64(dst_addr + 16), scratch_a, n * 8)
    rt.pa_rc_cleanup(mark)
    _gc_unpin(dst_addr)


# ── Public exports ───────────────────────────────────────────────────────────

def pa_list_sort_by_inplace(dst_addr: int, keys_addr: int, kind: int, desc_addr: int) -> None:
    if _rd64(dst_addr) < 2:
        return
    if keys_addr == 0 or _rd64(keys_addr) != _rd64(dst_addr):
        rt.pa_raise_c("RuntimeError", "sort: key table size mismatch")
    rev = 1 if kind < 0 else 0
    eff_kind = (kind ^ (-1)) if kind < 0 else kind
    fam = 0
    if eff_kind == 3 or eff_kind == 6:
        if _rd64(keys_addr + 24) == 4:
            eff_kind = 1
        else:
            fam = _uk_sort_family(keys_addr, 1 if eff_kind == 3 else 0)
    da = 0
    if eff_kind == 4 and desc_addr != 0 and _rd64(desc_addr + 8) > 0:
        da = _rd64(desc_addr + 24)
    _sort_permutation(dst_addr, keys_addr, eff_kind, fam, rev, da)


def list_sort_slow(l_addr: int, kind: int, desc_addr: int) -> None:
    n = _rd64(l_addr)
    if n < 2:
        return
    if kind < 0:
        pa_list_sort_by_inplace(l_addr, l_addr, kind, desc_addr)
        return
    fam = 0
    if kind == 3 or kind == 6:
        if _rd64(l_addr + 24) == 4:
            kind = 1
        else:
            fam = _uk_sort_family(l_addr, 1 if kind == 3 else 0)
    if fam == 4 or fam == 8:
        _sort_permutation(l_addr, l_addr, kind, fam, 0, 0)
        return
    if _rd64(l_addr + 24) == 2:
        rt.pa_list_drop_bits(l_addr)
    ldata: ptr[int] = _rd64(l_addr + 16)
    ctx: ptr[int] = rt.calloc(9, 8)
    ctx[7] = rt.malloc(16)
    ctx[8] = rt.malloc(8)
    if kind == 2 or fam == 2:
        ctx[0] = 2
        _timsort(ctx, ldata, n)
    elif kind == 1:
        ctx[0] = 1
        _timsort(ctx, ldata, n)
    elif kind == 5:
        ctx[0] = 5
        _timsort(ctx, ldata, n)
    elif fam == 1:
        ctx[0] = 3
        _timsort(ctx, ldata, n)
    elif kind == 4 and desc_addr != 0 and _rd64(desc_addr + 8) > 0:
        da = _rd64(desc_addr + 24)
        dlen = _rd64(desc_addr + 8)
        plan_addr: int = rt.calloc(24, 1)
        if _flat_plan_build(da, dlen, plan_addr) != 0:
            if _sort_flat_keys_try(l_addr, plan_addr) == 0:
                ctx[0] = 10
                ctx[1] = plan_addr
                _timsort(ctx, ldata, n)
        else:
            ctx[0] = 4
            ctx[1] = da
            _timsort(ctx, ldata, n)
        rt.free(plan_addr)
    else:
        ctx[0] = 0
        _timsort(ctx, ldata, n)
    rt.free(ctx[7])
    rt.free(ctx[8])
    rt.free(ctx)


def pa_sorted_list(src_addr: int, kind: int, desc_addr: int) -> int:
    l: int = rt.pa_list_copy(src_addr)
    if _rd64(l) < 2:
        return l
    rt.pa_rc_temp(l)
    rt.pa_list_sort(l, kind, desc_addr)
    rt.pa_rc_temp_take(l)
    return l


def pa_list_sorted_by(src_addr: int, keys_addr: int, kind: int, desc_addr: int) -> int:
    l: int = rt.pa_list_copy(src_addr)
    if _rd64(l) < 2:
        return l
    rt.pa_rc_temp(l)
    pa_list_sort_by_inplace(l, keys_addr, kind, desc_addr)
    rt.pa_rc_temp_take(l)
    return l


def pa_minmax_by_keys(seq_addr: int, keys_addr: int, kind: int,
                      desc_addr: int, want_max: int) -> int:
    if seq_addr == 0:
        rt.pa_raise_c("TypeError", "min/max expects an iterable")
    slen = _rd64(seq_addr)
    if slen == 0:
        if want_max != 0:
            rt.pa_raise_c("ValueError", "max() arg is an empty sequence")
        else:
            rt.pa_raise_c("ValueError", "min() arg is an empty sequence")
    if keys_addr == 0 or _rd64(keys_addr) != slen:
        rt.pa_raise_c("RuntimeError", "min/max: key table size mismatch")
    if kind != 0 and kind != 1 and kind != 2:
        rt.pa_raise_c("TypeError", "min/max(key=) is not supported for this key type yet")
    kdata: ptr[int] = _rd64(keys_addr + 16)
    bi = 0
    ftmp = 0
    if kind == 1:
        ftmp = rt.malloc(16)
    i = 1
    while i < slen:
        better = 0
        if kind == 0:
            a = kdata[i]
            b = kdata[bi]
            better = 1 if (a > b if want_max != 0 else a < b) else 0
        elif kind == 1:
            c = _f64_cmp_bits(ftmp, kdata[i], kdata[bi])
            better = 1 if (c > 0 if want_max != 0 else c < 0) else 0
        else:
            pa = kdata[i]
            pb = kdata[bi]
            if _nb_is_ptr(pa) != 0:
                pa = _nb_untag_ptr(pa)
            if _nb_is_ptr(pb) != 0:
                pb = _nb_untag_ptr(pb)
            la = _rd64(pa + 8)
            lb = _rd64(pb + 8)
            n = la if la < lb else lb
            c = rt.memcmp(_rd64(pa + 24), _rd64(pb + 24), n) if n > 0 else 0
            if c == 0:
                c = -1 if la < lb else (1 if la > lb else 0)
            better = 1 if (c > 0 if want_max != 0 else c < 0) else 0
        if better != 0:
            bi = i
        i += 1
    if ftmp != 0:
        rt.free(ftmp)
    sdata: ptr[int] = _rd64(seq_addr + 16)
    v = sdata[bi]
    rt.pa_rc_inc_unknown(v)
    return v
