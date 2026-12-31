# Self-hosted pure POSIX path and os.path string module (Phase 5 Wave 1).
#
# Replaces:
#   bootstrap/runtime_selfhost_path_str.c
#   bootstrap/runtime_selfhost_path_pure.c
#
# PyAdamasPath (16B): magic@0 (0x5041544800000001), path@8 (ptr[PyAdamasStr]).
cimport rt_abi as rt


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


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


def _wr8(addr: int, v: int) -> None:
    p: ptr[u8] = addr
    p[0] = v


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


def _last_slash(data: int, n: int) -> int:
    i = n - 1
    while i >= 0:
        if _rd8(data + i) == 47:
            return i
        i -= 1
    return -1


def _head_len(data: int, end: int) -> int:
    if end <= 0:
        return 0
    n = end
    while n > 0 and _rd8(data + n - 1) == 47:
        n -= 1
    return n if n > 0 else end


def _splitext_cut(data: int, n: int) -> int:
    if n <= 0:
        return 0
    sep = _last_slash(data, n)
    dot = -1
    i = n - 1
    while i > sep:
        if _rd8(data + i) == 46:
            dot = i
            break
        i -= 1
    if dot > sep:
        k = sep + 1
        while k < dot and _rd8(data + k) == 46:
            k += 1
        if k < dot:
            return dot
    return n


def _pp_adopt(s: int) -> int:
    _gc_pin(s)
    p: int = rt.rc_alloc(16, 0, 0, 16)
    _wr64(p + 0, 0x5041544800000001)
    _wr64(p + 8, s)
    _gc_unpin(s)
    return p


def _pp_norm_posix(s: int, n: int, out: int, cap: int) -> int:
    if n <= 0:
        if cap > 0:
            _wr8(out, 46)
        return 1
    absolute = 1 if _rd8(s) == 47 else 0
    i = 0
    k = 0
    any_seg = 0
    while i < n:
        while i < n and _rd8(s + i) == 47:
            i += 1
        st = i
        while i < n and _rd8(s + i) != 47:
            i += 1
        seg_len = i - st
        if seg_len == 0:
            continue
        if seg_len == 1 and _rd8(s + st) == 46:
            continue
        if any_seg != 0 or absolute != 0:
            if k < cap:
                _wr8(out + k, 47)
            k += 1
        j = 0
        while j < seg_len:
            if k < cap:
                _wr8(out + k, _rd8(s + st + j))
            k += 1
            j += 1
        any_seg = 1
    if k == 0:
        if k < cap:
            _wr8(out + k, 47 if absolute != 0 else 46)
        k += 1
    return k


def _pp_norm(s: int, n: int) -> int:
    if s == 0 or n <= 0:
        return rt.pa_str_from_cstr(".")
    cap = n + 3
    buf: int = rt.malloc(cap)
    if buf == 0:
        rt.pa_raise_c("MemoryError", "path normalization")
    k = _pp_norm_posix(s, n, buf, cap - 1)
    _wr8(buf + k, 0)
    out: int = rt.str_new_bytes(buf, k)
    rt.free(buf)
    return out


def _pp_last_seg(s: int, n: int) -> int:
    end = n
    while end > 0 and _rd8(s + end - 1) == 47:
        end -= 1
    i = end
    while i > 0 and _rd8(s + i - 1) != 47:
        i -= 1
    return i


def _pp_parent_cut(s: int, n: int) -> int:
    end = n
    while end > 0 and _rd8(s + end - 1) == 47:
        end -= 1
    i = end
    while i > 0 and _rd8(s + i - 1) != 47:
        i -= 1
    cut = i
    while cut > 1 and _rd8(s + cut - 1) == 47:
        cut -= 1
    return cut


def _pp_pure_part(p: int, which: int) -> int:
    s = _rd64(p + 8) if p != 0 else 0
    n = _rd64(s + 8) if s != 0 else 0
    if n == 0:
        return rt.str_new_c("", 0)
    d = _rd64(s + 24)
    end = n
    while end > 0 and _rd8(d + end - 1) == 47:
        end -= 1
    start = end
    while start > 0 and _rd8(d + start - 1) != 47:
        start -= 1
    dot = end
    i = end - 1
    while i > start:
        if _rd8(d + i) == 46:
            dot = i
            break
        i -= 1
    if which == 0:
        return rt.str_new_bytes(d + start, end - start)
    if which == 1:
        return rt.str_new_bytes(d + dot, end - dot)
    return rt.str_new_bytes(d + start, dot - start)


# ── os.path string exports ───────────────────────────────────────────────────
def pa_os_path_isabs(s: int) -> int:
    if s == 0 or _rd64(s + 8) <= 0:
        return 0
    return 1 if _rd8(_rd64(s + 24)) == 47 else 0


def pa_os_path_basename(s: int) -> int:
    if s == 0 or _rd64(s + 8) == 0:
        return rt.str_new_c("", 0)
    d = _rd64(s + 24)
    n = _rd64(s + 8)
    i = _last_slash(d, n)
    return rt.str_new_bytes(d + i + 1, n - i - 1)


def pa_os_path_dirname(s: int) -> int:
    if s == 0 or _rd64(s + 8) == 0:
        return rt.str_new_c("", 0)
    d = _rd64(s + 24)
    n = _rd64(s + 8)
    slash = _last_slash(d, n)
    end = _head_len(d, slash + 1)
    return rt.str_new_bytes(d, end)


def pa_os_path_split(s: int) -> int:
    d = _rd64(s + 24) if s != 0 else 0
    n = _rd64(s + 8) if s != 0 else 0
    slash = _last_slash(d, n) if n > 0 else -1
    i = slash + 1
    hlen = _head_len(d, i) if i > 0 else 0
    head: int = rt.str_new_bytes(d, hlen) if hlen > 0 else rt.str_new_c("", 0)
    _gc_pin(head)
    tail: int = rt.str_new_bytes(d + i, n - i) if n > i else rt.str_new_c("", 0)
    _gc_pin(tail)
    out: int = rt.pa_list_new(2, 1)
    _gc_pin(out)
    rt.pa_list_append(out, head, 2)
    rt.pa_list_append(out, tail, 2)
    _gc_unpin(out)
    _gc_unpin(tail)
    _gc_unpin(head)
    return out


def pa_os_path_splitext(s: int) -> int:
    d = _rd64(s + 24) if s != 0 else 0
    n = _rd64(s + 8) if s != 0 else 0
    cut = _splitext_cut(d, n) if n > 0 else 0
    out: int = rt.pa_list_new(2, 1)
    _gc_pin(out)
    root: int = rt.str_new_bytes(d, cut) if cut > 0 else rt.str_new_c("", 0)
    _gc_pin(root)
    ext: int = rt.str_new_bytes(d + cut, n - cut) if n > cut else rt.str_new_c("", 0)
    _gc_pin(ext)
    rt.pa_list_append(out, root, 2)
    rt.pa_list_append(out, ext, 2)
    _gc_unpin(ext)
    _gc_unpin(root)
    _gc_unpin(out)
    return out


def pa_os_path_normpath(s: int) -> int:
    if s == 0 or _rd64(s + 8) == 0:
        return rt.str_new_c(".", 1)
    src = _rd64(s + 24)
    n = _rd64(s + 8)
    initial = 0
    if n > 0 and _rd8(src) == 47:
        initial = 2 if (n > 1 and _rd8(src + 1) == 47 and (n < 3 or _rd8(src + 2) != 47)) else 1
    cap = 64
    segs: int = rt.malloc(cap * 16)
    if segs == 0:
        rt.panic_c("out of memory")
    cnt = 0
    i = 0
    while i < n:
        while i < n and _rd8(src + i) == 47:
            i += 1
        start = i
        while i < n and _rd8(src + i) != 47:
            i += 1
        ln = i - start
        if ln == 0 or (ln == 1 and _rd8(src + start) == 46):
            continue
        is_dd = 1 if (ln == 2 and _rd8(src + start) == 46 and _rd8(src + start + 1) == 46) else 0
        if is_dd != 0:
            top_dd = 0
            if cnt > 0:
                ts = _rd64(segs + (cnt - 1) * 16)
                tl = _rd64(segs + (cnt - 1) * 16 + 8)
                if tl == 2 and _rd8(src + ts) == 46 and _rd8(src + ts + 1) == 46:
                    top_dd = 1
            if cnt > 0 and top_dd == 0:
                cnt -= 1
                continue
            if initial == 0 or top_dd != 0:
                if cnt >= cap:
                    cap *= 2
                    segs = rt.realloc(segs, cap * 16)
                    if segs == 0:
                        rt.panic_c("out of memory")
                _wr64(segs + cnt * 16, start)
                _wr64(segs + cnt * 16 + 8, ln)
                cnt += 1
            continue
        if cnt >= cap:
            cap *= 2
            segs = rt.realloc(segs, cap * 16)
            if segs == 0:
                rt.panic_c("out of memory")
        _wr64(segs + cnt * 16, start)
        _wr64(segs + cnt * 16 + 8, ln)
        cnt += 1
    total = initial
    k = 0
    while k < cnt:
        total += _rd64(segs + k * 16 + 8) + (1 if k > 0 else 0)
        k += 1
    if total == 0:
        rt.free(segs)
        return rt.str_new_c(".", 1)
    out: int = rt.str_alloc_raw(total)
    od = _rd64(out + 24)
    pos = 0
    k = 0
    while k < initial:
        _wr8(od + pos, 47)
        pos += 1
        k += 1
    k = 0
    while k < cnt:
        if k > 0:
            _wr8(od + pos, 47)
            pos += 1
        ss = _rd64(segs + k * 16)
        sl = _rd64(segs + k * 16 + 8)
        rt.memcpy(od + pos, src + ss, sl)
        pos += sl
        k += 1
    _wr8(od + pos, 0)
    rt.free(segs)
    return rt.str_seal(out)


def pa_os_path_commonprefix(paths: int) -> int:
    if paths == 0 or _rd64(paths + 0) == 0:
        return rt.str_new_c("", 0)
    pd = _rd64(paths + 16)
    plen = _rd64(paths + 0)
    first = _rd64(pd)
    fd = _rd64(first + 24)
    fn = _rd64(first + 8)
    n = fn
    k = 1
    while k < plen and n > 0:
        s = _rd64(pd + k * 8)
        sd = _rd64(s + 24)
        sn = _rd64(s + 8)
        lim = sn if sn < n else n
        i = 0
        while i < lim and _rd8(fd + i) == _rd8(sd + i):
            i += 1
        n = i
        k += 1
    if n <= 0:
        return rt.str_new_c("", 0)
    if n >= fn:
        n = fn
    else:
        while n > 0 and (_rd8(fd + n) & 192) == 128:
            n -= 1
    return rt.str_new_bytes(fd, n)


# ── PurePosixPath exports ────────────────────────────────────────────────────
def pa_path_name(p: int) -> int:
    return _pp_pure_part(p, 0)


def pa_path_suffix(p: int) -> int:
    return _pp_pure_part(p, 1)


def pa_path_stem(p: int) -> int:
    return _pp_pure_part(p, 2)


def pa_path_new(s: int) -> int:
    _gc_pin(s)
    p: int = rt.rc_alloc(16, 0, 0, 16)
    _wr64(p + 0, 0x5041544800000001)
    if s != 0:
        ps = _pp_norm(_rd64(s + 24), _rd64(s + 8))
    else:
        ps = rt.pa_str_from_cstr(".")
    _wr64(p + 8, ps)
    _gc_unpin(s)
    return p


def pa_path_str(p: int) -> int:
    s = _rd64(p + 8)
    if s != 0:
        rt.pa_rc_inc(s)
    return s


def pa_any_path_str(v: int) -> int:
    if _is_heap_val(v) != 0:
        kind = _rd8(v - 32 + 24)
        if kind == 16:
            return pa_path_str(v)
        if kind == 0:
            rt.pa_rc_inc(v)
            return v
    rt.pa_raise_c("TypeError", "expected str or Path object")
    return 0


def pa_path_join(p: int, s: int) -> int:
    if s != 0 and _rd64(s + 8) > 0 and _rd8(_rd64(s + 24)) == 47:
        return pa_path_new(s)
    a = _rd64(p + 8)
    an = _rd64(a + 8) if a != 0 else 0
    ad = _rd64(a + 24) if a != 0 else 0
    bn = _rd64(s + 8) if s != 0 else 0
    bd = _rd64(s + 24) if s != 0 else 0
    sep = 1 if (an > 0 and bn > 0 and _rd8(ad + an - 1) != 47 and _rd8(bd) != 47) else 0
    out: int = rt.str_alloc_raw(an + bn + sep)
    od = _rd64(out + 24)
    if an > 0:
        rt.memcpy(od, ad, an)
    k = an
    if sep != 0:
        _wr8(od + k, 47)
        k += 1
    if bn > 0:
        rt.memcpy(od + k, bd, bn)
    ap = _rd64(a + 0) if a != 0 else 0
    bp = _rd64(s + 0) if s != 0 else 0
    return _pp_adopt(rt.str_seal_n(out, ap + bp + sep))


def pa_path_with_suffix(p: int, suffix: int) -> int:
    s = _rd64(p + 8)
    n = _rd64(s + 8) if s != 0 else 0
    sd = _rd64(s + 24) if s != 0 else 0
    cut = 0
    if n > 0:
        end = n
        while end > 0 and _rd8(sd + end - 1) == 47:
            end -= 1
        start = end
        while start > 0 and _rd8(sd + start - 1) != 47:
            start -= 1
        cut = end
        i = end - 1
        while i > start:
            if _rd8(sd + i) == 46:
                cut = i
                break
            i -= 1
    sn = _rd64(suffix + 8) if suffix != 0 else 0
    sfd = _rd64(suffix + 24) if suffix != 0 else 0
    out: int = rt.str_alloc_raw(cut + sn)
    od = _rd64(out + 24)
    if cut > 0:
        rt.memcpy(od, sd, cut)
    if sn > 0:
        rt.memcpy(od + cut, sfd, sn)
    return _pp_adopt(rt.str_seal(out))


def pa_path_with_name(p: int, name: int) -> int:
    s = _rd64(p + 8)
    n = _rd64(s + 8) if s != 0 else 0
    sd = _rd64(s + 24) if s != 0 else 0
    nn = _rd64(name + 8) if name != 0 else 0
    nd = _rd64(name + 24) if name != 0 else 0
    if nn == 0:
        rt.pa_raise_c("ValueError", "empty name")
    i = 0
    while i < nn:
        if _rd8(nd + i) == 47:
            rt.pa_raise_c("ValueError", "Invalid name")
        i += 1
    if n == 0:
        rt.pa_raise_c("ValueError", "empty path has no name")
    start = _pp_last_seg(sd, n)
    end = n
    while end > start and _rd8(sd + end - 1) == 47:
        end -= 1
    if end == start:
        rt.pa_raise_c("ValueError", "has an empty name")
    if end - start == 1 and _rd8(sd + start) == 46:
        rt.pa_raise_c("ValueError", "empty name")
    if end - start == 2 and _rd8(sd + start) == 46 and _rd8(sd + start + 1) == 46:
        rt.pa_raise_c("ValueError", "empty name")
    out: int = rt.str_alloc_raw(start + nn)
    od = _rd64(out + 24)
    if start > 0:
        rt.memcpy(od, sd, start)
    if nn > 0:
        rt.memcpy(od + start, nd, nn)
    return _pp_adopt(rt.str_seal(out))


def pa_path_parts(p: int) -> int:
    s = _rd64(p + 8)
    n = _rd64(s + 8) if s != 0 else 0
    sd = _rd64(s + 24) if s != 0 else 0
    out: int = rt.pa_list_new(0, 1)
    _gc_pin(out)
    i = 0
    if n > 0 and _rd8(sd) == 47:
        sl: int = rt.str_new_c("/", 1)
        rt.pa_list_append(out, sl, 2)
        i = 1
    while i < n:
        while i < n and _rd8(sd + i) == 47:
            i += 1
        start = i
        while i < n and _rd8(sd + i) != 47:
            i += 1
        ln = i - start
        if ln == 0 or (ln == 1 and _rd8(sd + start) == 46):
            continue
        seg: int = rt.str_new_bytes(sd + start, ln)
        rt.pa_list_append(out, seg, 2)
    _gc_unpin(out)
    return out


def pa_path_parent(p: int) -> int:
    s = _rd64(p + 8)
    n = _rd64(s + 8) if s != 0 else 0
    sd = _rd64(s + 24) if s != 0 else 0
    cut = _pp_parent_cut(sd, n) if n > 0 else 0
    if cut == 0:
        if n > 0 and _rd8(sd) == 47:
            return _pp_adopt(rt.str_new_c("/", 1))
        return _pp_adopt(rt.str_new_c(".", 1))
    out: int = rt.str_alloc_raw(cut)
    rt.memcpy(_rd64(out + 24), sd, cut)
    return _pp_adopt(rt.str_seal(out))


def pa_path_parents(p: int) -> int:
    out: int = rt.pa_list_new(0, 1)
    _gc_pin(out)
    s = _rd64(p + 8) if p != 0 else 0
    n = _rd64(s + 8) if s != 0 else 0
    sd = _rd64(s + 24) if s != 0 else 0
    buf: int = rt.malloc(n + 2)
    if buf == 0:
        _gc_unpin(out)
        rt.panic_c("out of memory")
    if n > 0:
        rt.memcpy(buf, sd, n)
    _wr8(buf + n, 0)
    ln = n
    if ln <= 0:
        _wr8(buf, 46)
        _wr8(buf + 1, 0)
        ln = 1
    while 1 == 1:
        if ln == 1 and (_rd8(buf) == 46 or _rd8(buf) == 47):
            break
        cut = _pp_parent_cut(buf, ln)
        if cut == ln:
            break
        if cut == 0:
            dot: int = rt.str_new_c(".", 1)
            rt.pa_list_append(out, _pp_adopt(dot), 2)
            break
        ps: int = rt.str_alloc_raw(cut)
        rt.memcpy(_rd64(ps + 24), buf, cut)
        ps_s: int = rt.str_seal(ps)
        rt.pa_list_append(out, _pp_adopt(ps_s), 2)
        _wr8(buf + cut, 0)
        ln = cut
    rt.free(buf)
    _gc_unpin(out)
    return out


def pa_path_cmp(a: int, b: int) -> int:
    x = _rd64(a + 8) if a != 0 else 0
    y = _rd64(b + 8) if b != 0 else 0
    xn_tot = _rd64(x + 8) if x != 0 else 0
    xd = _rd64(x + 24) if x != 0 else 0
    yn_tot = _rd64(y + 8) if y != 0 else 0
    yd = _rd64(y + 24) if y != 0 else 0
    xi = 0
    yi = 0
    while 1 == 1:
        hx = 0
        xs = 0
        xn = 0
        if xi < xn_tot and _rd8(xd + xi) == 47:
            hx = 1
            xs = xd + xi
            xn = 1
            xi += 1
        elif xi < xn_tot:
            hx = 1
            st = xi
            while xi < xn_tot and _rd8(xd + xi) != 47:
                xi += 1
            xs = xd + st
            xn = xi - st
        hy = 0
        ys = 0
        yn = 0
        if yi < yn_tot and _rd8(yd + yi) == 47:
            hy = 1
            ys = yd + yi
            yn = 1
            yi += 1
        elif yi < yn_tot:
            hy = 1
            st = yi
            while yi < yn_tot and _rd8(yd + yi) != 47:
                yi += 1
            ys = yd + st
            yn = yi - st
        if hx == 0 and hy == 0:
            return 0
        if hx == 0:
            return -1
        if hy == 0:
            return 1
        m = xn if xn < yn else yn
        c = 0
        if m > 0:
            cr: int = rt.memcmp(xs, ys, m)
            c = cr
        if c != 0:
            return -1 if c < 0 else 1
        if xn != yn:
            return -1 if xn < yn else 1
    return 0


def pa_path_is_absolute(p: int) -> int:
    s = _rd64(p + 8) if p != 0 else 0
    if s == 0 or _rd64(s + 8) <= 0:
        return 0
    return 1 if _rd8(_rd64(s + 24)) == 47 else 0


def pa_path_relative_to(p: int, base: int) -> int:
    s = _rd64(p + 8)
    n = _rd64(s + 8) if s != 0 else 0
    sd = _rd64(s + 24) if s != 0 else 0
    bn = _rd64(base + 8) if base != 0 else 0
    bd = _rd64(base + 24) if base != 0 else 0
    while bn > 0 and _rd8(bd + bn - 1) == 47:
        bn -= 1
    if n < bn:
        rt.pa_raise_c("ValueError", "is not in the subpath of")
    i = 0
    while i < bn:
        if _rd8(sd + i) != _rd8(bd + i):
            rt.pa_raise_c("ValueError", "is not in the subpath of")
        i += 1
    if n > bn and _rd8(sd + bn) != 47:
        rt.pa_raise_c("ValueError", "is not in the subpath of")
    off = bn + 1 if bn < n else n
    if off >= n:
        return _pp_adopt(rt.str_new_c(".", 1))
    out: int = rt.str_alloc_raw(n - off)
    rt.memcpy(_rd64(out + 24), sd + off, n - off)
    return _pp_adopt(rt.str_seal(out))
