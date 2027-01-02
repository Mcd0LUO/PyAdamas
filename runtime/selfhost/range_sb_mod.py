# Non-leaf self-hosted range / bytes-list / string-builder / str-contains module replacing:
#   bootstrap/runtime_selfhost_slice_range.c
#   bootstrap/runtime_selfhost_list_text_sb.c
#   bootstrap/runtime_selfhost_list_compare_finish.c
cimport rt_abi as rt


# ── Range, bytes conversion, and slice helpers (slice_range) ─────────────────
def pa_slice_bound_opt(v: int) -> int:
    if rt.pa_any_is_none(v) != 0:
        return -9223372036854775807 - 1
    return rt.pa_any_to_i64(v)


def _find_bytes_fwd(base: ptr[u8], n: int, pat: ptr[u8], m: int, start: int) -> int:
    if m <= 0:
        return start if start <= n else -1
    if start < 0:
        start = 0
    last = n - m
    if start > last:
        return -1
    first = pat[0]
    i = start
    while i <= last:
        if base[i] == first:
            j = 1
            while j < m:
                if base[i + j] != pat[j]:
                    break
                j += 1
            if j == m:
                return i
        i += 1
    return -1


def pa_str_contains(hay: ptr[PaStr], needle: ptr[PaStr]) -> int:
    if needle.len == 0:
        return 1
    if needle.len > hay.len:
        return 0
    if needle.len == 1:
        haddr1: int = hay.data
        np1: ptr[u8] = needle.data
        p01: int = np1[0]
        return 1 if rt.memchr(haddr1, p01, hay.len) != 0 else 0
    if needle.len >= 256 or hay.len >= 64:
        haddr: int = hay.data
        np: ptr[u8] = needle.data
        p0: int = np[0]
        first = rt.memchr(haddr, p0, hay.len - needle.len + 1)
        if first == 0:
            return 0
        faddr: int = first
        hit = rt.memmem(first, hay.len - (faddr - haddr), needle.data, needle.len)
        return 1 if hit != 0 else 0
    return 1 if _find_bytes_fwd(hay.data, hay.len, needle.data, needle.len, 0) >= 0 else 0


def pa_range_len(r: ptr[PaRange]) -> int:
    return r.len


def pa_range_first(r: ptr[PaRange]) -> int:
    return r.start


def pa_range_step(r: ptr[PaRange]) -> int:
    return r.step


def pa_range_stop(r: ptr[PaRange]) -> int:
    return r.stop


def pa_range_get(r: ptr[PaRange], i: int) -> int:
    idx = i + r.len if i < 0 else i
    if idx < 0 or idx >= r.len:
        rt.pa_raise_c("IndexError", "range object index out of range")
    return r.start + idx * r.step


def pa_range_eq(a: ptr[PaRange], b: ptr[PaRange]) -> int:
    if a == b:
        return 1
    if a.len != b.len:
        return 0
    if a.len == 0:
        return 1
    if a.start != b.start:
        return 0
    if a.len == 1:
        return 1
    return 1 if a.step == b.step else 0


def pa_range_min_i64(r: ptr[PaRange]) -> int:
    if r.len == 0:
        rt.pa_raise_c("ValueError", "min() iterable argument is empty")
    last = r.start + (r.len - 1) * r.step
    return r.start if r.step > 0 else last


def pa_range_max_i64(r: ptr[PaRange]) -> int:
    if r.len == 0:
        rt.pa_raise_c("ValueError", "max() iterable argument is empty")
    last = r.start + (r.len - 1) * r.step
    return last if r.step > 0 else r.start


def pa_range_to_list(r: ptr[PaRange]) -> ptr[PaList]:
    n = r.len
    out = rt.pa_list_new(n, 0)
    if n > 0:
        data: ptr[int] = out.data
        cur = r.start
        step = r.step
        cap = out.cap
        lim = n if n < cap else cap
        i = 0
        while i < lim:
            data[i] = cur
            cur += step
            i += 1
        out.len = lim
    return out


def pa_bytes_to_list(s: ptr[PaStr]) -> ptr[PaList]:
    n = s.len
    out = rt.pa_list_new(n, 0)
    if n > 0:
        src: ptr[u8] = s.data
        dst: ptr[int] = out.data
        lim = n if n < out.cap else out.cap
        i = 0
        while i < lim:
            dst[i] = src[i]
            i += 1
        out.len = lim
    return out


def pa_bytes_from_list(items: ptr[PaList]) -> ptr[PaStr]:
    n = items.len if items != 0 else 0
    s = rt.str_alloc_raw(n)
    if n > 0:
        src: ptr[int] = items.data
        dst: ptr[u8] = s.data
        oob = 0
        i = 0
        while i < n:
            v = src[i]
            oob = oob | v
            dst[i] = v & 255
            i += 1
        if (oob & (-256)) != 0:
            rt.pa_rc_dec(s)
            rt.pa_raise_c("ValueError", "bytes must be in range(0, 256)")
    return rt.str_seal_n(s, n)


def pa_bytes_zeros(n: int) -> ptr[PaStr]:
    if n < 0:
        rt.pa_raise_c("ValueError", "negative count")
        return 0
    if n == 0:
        return rt.str_new_bytes_c("", 0)
    s = rt.str_alloc_raw(n)
    rt.memset(s.data, 0, n)
    return rt.str_seal_n(s, n)


# ── String-builder wrappers (list_text_sb) ───────────────────────────────────
def _sb_ensure(sb: ptr[PaList], need_bytes: int) -> None:
    if need_bytes > sb.cap * 8:
        ncap = sb.cap * 2
        if ncap < 1:
            ncap = 1
        while ncap * 8 < need_bytes:
            ncap *= 2
        rt.list_buf_grow(sb, ncap)


def _sb_copy(src: ptr[u8], n: int, off: int, dst: ptr[u8], cap: int) -> int:
    if n > 0 and off < cap:
        k = n if off + n <= cap else cap - off
        if k >= 16:
            sa: int = src
            da: int = dst
            rt.memcpy(da + off, sa, k)
        else:
            i = 0
            while i < k:
                dst[off + i] = src[i]
                i += 1
    return off + n


def pa_sb_append(sb: ptr[PaList], s: ptr[PaStr], unused: int) -> None:
    need = sb.len + s.len
    _sb_ensure(sb, need)
    sb.len = _sb_copy(s.data, s.len, sb.len, sb.data, sb.cap * 8)
    sb.bits_cap = sb.bits_cap + s.pub
    si: int = s
    hdr: ptr[PaRcHeader] = si - 32
    if hdr.rc != 0x80000000:
        rt.pa_rc_dec(s)


def pa_sb_finish(sb: ptr[PaList]) -> int:
    n = sb.len
    pub = sb.bits_cap
    out = rt.str_alloc_raw(n)
    if n > 0:
        _sb_copy(sb.data, n, 0, out.data, n)
    rt.pa_rc_dec(sb)
    res: int = rt.str_seal_n(out, pub)
    return res


def pa_sb_append2(sb: ptr[PaList], s: ptr[PaStr], unused: int) -> None:
    need = sb.len + s.len
    _sb_ensure(sb, need)
    sb.len = _sb_copy(s.data, s.len, sb.len, sb.data, sb.cap * 8)
    sb.bits_cap = sb.bits_cap + (s.pub - s.len)
    si: int = s
    hdr: ptr[PaRcHeader] = si - 32
    if hdr.rc != 0x80000000:
        rt.pa_rc_dec(s)


def pa_sb_finish2(sb: ptr[PaList]) -> int:
    n = sb.len
    pub = n + sb.bits_cap
    out = rt.str_alloc_raw(n)
    if n > 0:
        _sb_copy(sb.data, n, 0, out.data, n)
    rt.pa_rc_dec(sb)
    res: int = rt.str_seal_n(out, pub)
    return res


# ── String-list membership (list_compare_finish) ─────────────────────────────
def pa_list_contains_str(l: ptr[PaList], v: ptr[PaStr]) -> int:
    data: ptr[int] = l.data
    target: int = v
    n = l.len
    i = 0
    while i < n:
        if data[i] == target:
            return 1
        i += 1
    i = 0
    while i < n:
        cur: ptr[PaStr] = data[i]
        if rt.pa_str_eq(cur, v) != 0:
            return 1
        i += 1
    return 0
