# Self-hosted regex escape and Match object accessors (Phase 2).
# Replaces bootstrap/runtime_selfhost_re_match_escape.c with zero C bridge.
cimport rt_abi as rt


def _re_escape_kernel(src: ptr[u8], n: int, out: ptr[u8], cap: int) -> int:
    if n < 0:
        return -1
    w = 0
    i = 0
    while i < n:
        c: int = src[i]
        # Matches specials = "\\^$.*+?{}[]|()-#&~ \t\n\r\v\f" (c != 0).
        esc = 0
        if (c == 92 or c == 94 or c == 36 or c == 46 or c == 42 or c == 43 or
            c == 63 or c == 123 or c == 125 or c == 91 or c == 93 or c == 124 or
            c == 40 or c == 41 or c == 45 or c == 35 or c == 38 or c == 126 or
            c == 32 or c == 9 or c == 10 or c == 13 or c == 11 or c == 12):
            esc = 1
        if esc != 0:
            if cap >= 0:
                if w + 1 >= cap:
                    return -1
                out[w] = 92
                out[w + 1] = c
            w += 2
        else:
            if cap >= 0:
                if w >= cap:
                    return -1
                out[w] = c
            w += 1
        i += 1
    return w


def _re_count_cp(s: ptr[u8], n: int, off: int) -> int:
    if off < 0:
        return off
    limit = off
    if limit > n:
        limit = n
    k = 0
    i = 0
    while i < limit:
        if (s[i] & 192) != 128:
            k += 1
        i += 1
    return k


def _re_group_bounds(caps: ptr[int], ngroups: int, idx: int, out: ptr[int]) -> int:
    if idx < 0 or idx > ngroups:
        return 0
    a = caps[2 * idx]
    b = caps[2 * idx + 1]
    out[0] = a
    out[1] = b
    if a < 0 or b < a:
        return 0
    return 1


def _re_name_eq(a: ptr[u8], an: int, b: ptr[u8], bn: int) -> int:
    if an != bn:
        return 0
    i = 0
    while i < an:
        if a[i] != b[i]:
            return 0
        i += 1
    return 1


def _re_gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _re_gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


def _re_group_str(m: ptr[PaMatch], n: int) -> ptr[PaStr]:
    m_addr: int = m
    if m_addr == 0:
        return rt.str_new_c("", 0)
    span: ptr[int] = rt.malloc(16)
    ok = _re_group_bounds(m.caps, m.ngroups, n, span)
    a = span[0]
    b = span[1]
    rt.free(span)
    if ok == 0:
        return rt.str_new_c("", 0)
    txt: ptr[PaStr] = m.text
    d_addr: int = txt.data
    return rt.str_new(d_addr + a, b - a)


def _re_byte_to_char(text: ptr[PaStr], off: int) -> int:
    if off < 0:
        return off
    t_addr: int = text
    if t_addr == 0:
        return 0
    if text.pub == text.len:
        if off > text.len:
            return text.len
        return off
    return _re_count_cp(text.data, text.len, off)


def _re_group_start(m: ptr[PaMatch], n: int) -> int:
    m_addr: int = m
    if m_addr == 0:
        return -1
    if n < 0 or n > m.ngroups:
        return -1
    span: ptr[int] = rt.malloc(16)
    _re_group_bounds(m.caps, m.ngroups, n, span)
    a = span[0]
    rt.free(span)
    return _re_byte_to_char(m.text, a)


def _re_group_end(m: ptr[PaMatch], n: int) -> int:
    m_addr: int = m
    if m_addr == 0:
        return -1
    if n < 0 or n > m.ngroups:
        return -1
    span: ptr[int] = rt.malloc(16)
    _re_group_bounds(m.caps, m.ngroups, n, span)
    b = span[1]
    rt.free(span)
    return _re_byte_to_char(m.text, b)


def _re_lastindex_val(m: ptr[PaMatch]) -> int:
    m_addr: int = m
    if m_addr == 0:
        return -1
    caps: ptr[int] = m.caps
    return caps[2 * (m.ngroups + 1)]


def pa_re_escape(s: ptr[PaStr]) -> int:
    s_addr: int = s
    src_addr = 0
    n = 0
    if s_addr != 0:
        n = s.len
        sd: int = s.data
        if sd != 0:
            src_addr = sd
    src: ptr[u8] = src_addr
    need = _re_escape_kernel(src, n, 0, -1)
    if need < 0:
        rt.panic_c("invalid re escape length")
    out: ptr[PaStr] = rt.str_alloc_raw(need)
    out_d: ptr[u8] = out.data
    wrote = _re_escape_kernel(src, n, out_d, need)
    if wrote != need:
        rt.panic_c("invalid re escape output")
    out_d[wrote] = 0
    res: int = rt.str_seal(out)
    return res


def pa_re_group(m: ptr[PaMatch], n: int) -> int:
    res: int = _re_group_str(m, n)
    return res


def pa_re_group_str(m: ptr[PaMatch], name: ptr[PaStr]) -> int:
    m_addr: int = m
    if m_addr != 0:
        nnames: int = m.nnames
        names_base: int = m.names
        name_d: ptr[u8] = name.data
        name_n = name.len
        i = 0
        while i < nnames:
            ent: ptr[ReName] = names_base + i * 16
            en: ptr[u8] = ent.name
            kn = rt.strlen(en)
            if _re_name_eq(en, kn, name_d, name_n) != 0:
                grp: int = ent.group
                res: int = _re_group_str(m, grp)
                return res
            i += 1
    rt.pa_raise_c("IndexError", "no such group")
    empty: int = rt.str_new_c("", 0)
    return empty


def pa_re_groups(m: ptr[PaMatch]) -> int:
    out: ptr[PaList] = rt.pa_list_new(0, 1)
    out_addr: int = out
    _re_gc_pin(out_addr)
    m_addr: int = m
    if m_addr != 0:
        ng = m.ngroups
        i = 1
        while i <= ng:
            s: int = _re_group_str(m, i)
            rt.pa_list_append(out, s, 2)
            i += 1
    _re_gc_unpin(out_addr)
    return out_addr


def pa_re_groupdict(m: ptr[PaMatch]) -> int:
    d: ptr[PaDict] = rt.pa_dict_new(1, 1, 1, -1, -1)
    d_addr: int = d
    _re_gc_pin(d_addr)
    m_addr: int = m
    if m_addr != 0:
        nnames: int = m.nnames
        names_base: int = m.names
        i = 0
        while i < nnames:
            ent: ptr[ReName] = names_base + i * 16
            en: ptr[u8] = ent.name
            k: int = rt.str_new(en, rt.strlen(en))
            _re_gc_pin(k)
            grp: int = ent.group
            v: int = _re_group_str(m, grp)
            rt.pa_dict_set(d, k, v)
            _re_gc_unpin(k)
            i += 1
    _re_gc_unpin(d_addr)
    return d_addr


def pa_re_lastindex(m: ptr[PaMatch]) -> int:
    last = _re_lastindex_val(m)
    if last > 0:
        return last
    return rt.pa_dyn_none()


def pa_re_lastgroup(m: ptr[PaMatch]) -> int:
    idx = _re_lastindex_val(m)
    if idx <= 0:
        return 0
    nnames: int = m.nnames
    names_base: int = m.names
    i = 0
    while i < nnames:
        ent: ptr[ReName] = names_base + i * 16
        grp: int = ent.group
        if grp == idx:
            en: ptr[u8] = ent.name
            res: int = rt.str_new(en, rt.strlen(en))
            return res
        i += 1
    return 0


def pa_re_start(m: ptr[PaMatch], n: int) -> int:
    return _re_group_start(m, n)


def pa_re_end(m: ptr[PaMatch], n: int) -> int:
    return _re_group_end(m, n)


def pa_re_span(m: ptr[PaMatch], n: int) -> int:
    out: ptr[PaList] = rt.pa_list_new(0, 0)
    rt.pa_list_append(out, _re_group_start(m, n), 2)
    rt.pa_list_append(out, _re_group_end(m, n), 2)
    res: int = out
    return res
