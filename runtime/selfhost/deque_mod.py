# Non-leaf self-hosted collections.deque module replacing:
#   bootstrap/runtime_selfhost_deque.c
#   bootstrap/runtime_selfhost_deque_finish.c
cimport rt_abi as rt

# PYADAMAS_DQ_MAGIC = 0x4451455500000001
# PYADAMAS_DQ_UNLIMITED = INT64_MIN (-9223372036854775808)
# PYADAMAS_RC_OBJ_DEQUE = 17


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


def _gc_insert_barrier(v: int) -> None:
    if rt.pa_gc_incr_mark_fast != 0:
        rt.pa_gc_write_barrier(v)


def dq_destroy(p: ptr) -> None:
    d: ptr[PaDeque] = p
    data: ptr[int] = d.data
    if d.elem_kind != 0 and data != 0:
        mask = d.cap - 1
        i = 0
        while i < d.len:
            _own_dec(d.elem_kind, data[(d.head + i) & mask])
            i += 1
    rt.free(data)


def _dq_grow_copy(src: ptr[int], head: int, cap: int, length: int, dst: ptr[int]) -> None:
    mask = cap - 1
    i = 0
    while i < length:
        dst[i] = src[(head + i) & mask]
        i += 1


def _dq_grow(d: ptr[PaDeque]) -> None:
    ncap = d.cap * 2
    nd: ptr[int] = rt.malloc(8 * ncap)
    if nd == 0:
        rt.panic_c("out of memory")
    _dq_grow_copy(d.data, d.head, d.cap, d.len, nd)
    rt.free(d.data)
    d.data = nd
    d.cap = ncap
    d.head = 0


def pa_deque_new(maxlen: int) -> ptr[PaDeque]:
    unlim = -9223372036854775807 - 1
    if maxlen != unlim and maxlen < 0:
        rt.pa_raise_c("ValueError", "maxlen must be non-negative")
    d: ptr[PaDeque] = rt.rc_alloc(56, 0, 0, 17)
    d.magic = 0x4451455500000001
    d.cap = 8
    data: ptr[int] = rt.malloc(8 * 8)
    if data == 0:
        rt.panic_c("out of memory")
    d.data = data
    d.head = 0
    d.len = 0
    d.elem_kind = 0
    d.maxlen = -1 if maxlen == unlim else maxlen
    return d


def pa_deque_append(d: ptr[PaDeque], v: int) -> None:
    if d.maxlen == 0:
        _own_dec(d.elem_kind, v)
        return
    _gc_insert_barrier(v)
    if d.maxlen > 0 and d.len == d.maxlen:
        data: ptr[int] = d.data
        mask = d.cap - 1
        old = data[d.head & mask]
        d.head = (d.head + 1) & mask
        d.len = d.len - 1
        _own_dec(d.elem_kind, old)
    if d.len == d.cap:
        _dq_grow(d)
    data2: ptr[int] = d.data
    data2[(d.head + d.len) & (d.cap - 1)] = v
    d.len = d.len + 1


def pa_deque_appendleft(d: ptr[PaDeque], v: int) -> None:
    if d.maxlen == 0:
        _own_dec(d.elem_kind, v)
        return
    _gc_insert_barrier(v)
    if d.maxlen > 0 and d.len == d.maxlen:
        data: ptr[int] = d.data
        mask = d.cap - 1
        old = data[(d.head + d.len - 1) & mask]
        d.len = d.len - 1
        _own_dec(d.elem_kind, old)
    if d.len == d.cap:
        _dq_grow(d)
    mask2 = d.cap - 1
    d.head = (d.head - 1) & mask2
    data2: ptr[int] = d.data
    data2[d.head] = v
    d.len = d.len + 1


def pa_deque_extend(d: ptr[PaDeque], items: ptr[PaList]) -> None:
    if items == 0 or d.maxlen == 0:
        return
    ik = _own_kind(items.elem_kind)
    if ik > d.elem_kind:
        d.elem_kind = ik
    idata: ptr[int] = items.data
    i = 0
    while i < items.len:
        v = idata[i]
        _own_inc(ik, v)
        pa_deque_append(d, v)
        i += 1


def pa_deque_extendleft(d: ptr[PaDeque], items: ptr[PaList]) -> None:
    if items == 0 or d.maxlen == 0:
        return
    ik = _own_kind(items.elem_kind)
    if ik > d.elem_kind:
        d.elem_kind = ik
    idata: ptr[int] = items.data
    i = 0
    while i < items.len:
        v = idata[i]
        _own_inc(ik, v)
        pa_deque_appendleft(d, v)
        i += 1


def pa_deque_from_list(items: ptr[PaList], maxlen: int) -> ptr[PaDeque]:
    if items != 0 and items.elem_kind == 4:
        rt.pa_raise_c("TypeError", "collections.deque() does not support float elements yet")
    d = pa_deque_new(maxlen)
    if items != 0:
        d.elem_kind = _own_kind(items.elem_kind)
    pa_deque_extend(d, items)
    return d


def pa_deque_pop(d: ptr[PaDeque]) -> int:
    if d.len == 0:
        rt.pa_raise_c("IndexError", "pop from an empty deque")
    data: ptr[int] = d.data
    slot = (d.head + d.len - 1) & (d.cap - 1)
    v = data[slot]
    d.len = d.len - 1
    return v


def pa_deque_popleft(d: ptr[PaDeque]) -> int:
    if d.len == 0:
        rt.pa_raise_c("IndexError", "pop from an empty deque")
    data: ptr[int] = d.data
    mask = d.cap - 1
    v = data[d.head & mask]
    d.head = (d.head + 1) & mask
    d.len = d.len - 1
    return v


def pa_deque_len(d: ptr[PaDeque]) -> int:
    return d.len


def pa_deque_maxlen(d: ptr[PaDeque]) -> int:
    return -1 if d.maxlen < 0 else d.maxlen


def pa_deque_get(d: ptr[PaDeque], i: int) -> int:
    idx = i + d.len if i < 0 else i
    if idx < 0 or idx >= d.len:
        rt.pa_raise_c("IndexError", "deque index out of range")
    data: ptr[int] = d.data
    return data[(d.head + idx) & (d.cap - 1)]


def pa_deque_set(d: ptr[PaDeque], i: int, v: int) -> None:
    idx = i + d.len if i < 0 else i
    if idx < 0 or idx >= d.len:
        rt.pa_raise_c("IndexError", "deque assignment index out of range")
    data: ptr[int] = d.data
    slot = (d.head + idx) & (d.cap - 1)
    old = data[slot]
    data[slot] = v
    _own_dec(d.elem_kind, old)


def pa_deque_clear(d: ptr[PaDeque]) -> None:
    if d.elem_kind != 0:
        data: ptr[int] = d.data
        mask = d.cap - 1
        i = 0
        while i < d.len:
            _own_dec(d.elem_kind, data[(d.head + i) & mask])
            i += 1
    d.head = 0
    d.len = 0


def pa_deque_rotate(d: ptr[PaDeque], n: int) -> None:
    length = d.len
    if length < 2:
        return
    mask = d.cap - 1
    r = n % length
    if r < 0:
        r += length
    if r == 0:
        return
    if length == d.cap:
        d.head = (d.head - r) & mask
        return
    data: ptr[int] = d.data
    head = d.head
    left = length - r
    if r <= left:
        i = 0
        while i < r:
            v = data[(head + length - 1) & mask]
            head = (head - 1) & mask
            data[head] = v
            i += 1
    else:
        i = 0
        while i < left:
            v = data[head]
            dst_idx = (head + length) & mask
            head = (head + 1) & mask
            data[dst_idx] = v
            i += 1
    d.head = head


def pa_deque_reverse(d: ptr[PaDeque]) -> None:
    if d.len < 2:
        return
    data: ptr[int] = d.data
    mask = d.cap - 1
    i = 0
    j = d.len - 1
    while i < j:
        ai = (d.head + i) & mask
        aj = (d.head + j) & mask
        t = data[ai]
        data[ai] = data[aj]
        data[aj] = t
        i += 1
        j -= 1


def pa_deque_insert(d: ptr[PaDeque], i: int, v: int) -> None:
    if d.maxlen >= 0 and d.len == d.maxlen:
        rt.pa_raise_c("IndexError", "deque already at its maximum size")
    pos = i + d.len if i < 0 else i
    if pos < 0:
        pos = 0
    if pos > d.len:
        pos = d.len
    if d.len == d.cap:
        _dq_grow(d)
    data: ptr[int] = d.data
    mask = d.cap - 1
    j = d.len
    while j > pos:
        data[(d.head + j) & mask] = data[(d.head + j - 1) & mask]
        j -= 1
    data[(d.head + pos) & mask] = v
    d.len = d.len + 1


def pa_deque_remove(d: ptr[PaDeque], v: int, kind: int) -> None:
    data: ptr[int] = d.data
    mask = d.cap - 1
    i = 0
    while i < d.len:
        cur = data[(d.head + i) & mask]
        if rt.list_value_eq(kind, cur, v) != 0:
            j = i
            while j + 1 < d.len:
                data[(d.head + j) & mask] = data[(d.head + j + 1) & mask]
                j += 1
            d.len = d.len - 1
            _own_dec(d.elem_kind, cur)
            return
        i += 1
    rt.pa_raise_c("ValueError", "deque.remove(x): x not in deque")


def pa_deque_count(d: ptr[PaDeque], v: int, kind: int) -> int:
    data: ptr[int] = d.data
    mask = d.cap - 1
    n = 0
    i = 0
    while i < d.len:
        cur = data[(d.head + i) & mask]
        if kind == 0:
            if cur == v:
                n += 1
        elif rt.list_value_eq(kind, cur, v) != 0:
            n += 1
        i += 1
    return n


def pa_deque_index(d: ptr[PaDeque], v: int, kind: int) -> int:
    data: ptr[int] = d.data
    mask = d.cap - 1
    i = 0
    while i < d.len:
        cur = data[(d.head + i) & mask]
        if kind == 0:
            if cur == v:
                return i
        elif rt.list_value_eq(kind, cur, v) != 0:
            return i
        i += 1
    rt.pa_raise_c("ValueError", "value is not in deque")
    return -1


def pa_deque_to_list(d: ptr[PaDeque]) -> ptr[PaList]:
    out = rt.pa_list_new(d.len, d.elem_kind)
    if d.len > 0:
        tmp: ptr[int] = rt.malloc(8 * d.len)
        if tmp == 0:
            rt.panic_c("out of memory")
        _dq_grow_copy(d.data, d.head, d.cap, d.len, tmp)
        i = 0
        while i < d.len:
            _own_inc(d.elem_kind, tmp[i])
            rt.pa_list_append(out, tmp[i], 2)
            i += 1
        rt.free(tmp)
    return out


def pa_deque_copy(d: ptr[PaDeque]) -> ptr[PaDeque]:
    unlim = -9223372036854775807 - 1
    out = pa_deque_new(unlim if d.maxlen < 0 else d.maxlen)
    out.elem_kind = d.elem_kind
    if d.len > 0:
        tmp: ptr[int] = rt.malloc(8 * d.len)
        if tmp == 0:
            rt.panic_c("out of memory")
        _dq_grow_copy(d.data, d.head, d.cap, d.len, tmp)
        i = 0
        while i < d.len:
            _own_inc(d.elem_kind, tmp[i])
            pa_deque_append(out, tmp[i])
            i += 1
        rt.free(tmp)
    return out
