# Self-hosted POSIX os.path module (Phase 5 Wave 2).
#
# Replaces bootstrap/runtime_selfhost_os_path_finish.c.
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


def _rd32(addr: int) -> int:
    p: ptr[i32] = addr
    v: int = p[0]
    return v


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _wr8(addr: int, v: int) -> None:
    p: ptr[u8] = addr
    p[0] = v


def _errno() -> int:
    ep: int = rt.__errno_location()
    return _rd32(ep)


def _os_raise(op: str, err: int) -> None:
    msg: int = rt.strerror(err)
    if msg == 0:
        rt.pa_raise_c("OSError", op)
        return
    buf: int = rt.malloc(512)
    rt.snprintf_ics(buf, 512, "[Errno %d] %s: %s", err, op, msg)
    rt.pa_raise_c_ptr("OSError", buf)
    rt.free(buf)


def pa_os_path_join(parts: int) -> int:
    nparts = _rd64(parts + 0)
    pd = _rd64(parts + 16)
    total = 1
    i = 0
    while i < nparts:
        p = _rd64(pd + i * 8)
        total += _rd64(p + 8) + 1
        i += 1
    out: int = rt.malloc(total)
    if out == 0:
        rt.panic_c("out of memory")
    cur = 0
    last_slash = 0
    i = 0
    while i < nparts:
        p = _rd64(pd + i * 8)
        pn = _rd64(p + 8)
        pdata = _rd64(p + 24)
        if pn > 0 and _rd8(pdata) == 47:
            rt.memcpy(out, pdata, pn)
            cur = pn
        elif cur == 0 or last_slash != 0:
            if pn > 0:
                rt.memcpy(out + cur, pdata, pn)
                cur += pn
        else:
            _wr8(out + cur, 47)
            cur += 1
            if pn > 0:
                rt.memcpy(out + cur, pdata, pn)
                cur += pn
        last_slash = 1 if (cur > 0 and _rd8(out + cur - 1) == 47) else 0
        i += 1
    _wr8(out + cur, 0)
    res: int = rt.str_new_bytes(out, cur)
    rt.free(out)
    return res


def pa_os_path_abspath(s: int) -> int:
    sn = _rd64(s + 8)
    sd = _rd64(s + 24)
    if sn > 0 and _rd8(sd) == 47:
        return rt.pa_os_path_normpath(s)
    cwd: int = rt.malloc(4096)
    if rt.getcwd(cwd, 4096) == 0:
        err = _errno()
        rt.free(cwd)
        _os_raise("getcwd", err)
        return 0
    cl: int = rt.strlen(cwd)
    joined: int = rt.malloc(cl + 1 + sn + 1)
    if joined == 0:
        rt.free(cwd)
        rt.panic_c("out of memory")
    rt.memcpy(joined, cwd, cl)
    _wr8(joined + cl, 47)
    if sn > 0:
        rt.memcpy(joined + cl + 1, sd, sn)
    _wr8(joined + cl + 1 + sn, 0)
    rt.free(cwd)
    tmp: int = rt.str_new_bytes(joined, cl + 1 + sn)
    rt.free(joined)
    _gc_pin(tmp)
    out: int = rt.pa_os_path_normpath(tmp)
    _gc_unpin(tmp)
    rt.pa_rc_dec(tmp)
    return out


def _count_segs(d: int, n: int) -> int:
    cnt = 0
    k = 0
    while k < n:
        while k < n and _rd8(d + k) == 47:
            k += 1
        if k >= n:
            break
        cnt += 1
        while k < n and _rd8(d + k) != 47:
            k += 1
    return cnt


def _fill_segs(d: int, n: int, st_arr: int, ln_arr: int) -> None:
    cnt = 0
    k = 0
    while k < n:
        while k < n and _rd8(d + k) == 47:
            k += 1
        if k >= n:
            break
        st = k
        while k < n and _rd8(d + k) != 47:
            k += 1
        _wr64(st_arr + cnt * 8, st)
        _wr64(ln_arr + cnt * 8, k - st)
        cnt += 1


def pa_os_path_relpath(path: int, start: int) -> int:
    if path == 0 or _rd64(path + 8) == 0:
        rt.pa_raise_c("ValueError", "no path specified")
        return 0
    start_owned = 0
    if start == 0:
        start = rt.str_new_c(".", 1)
        start_owned = 1
    _gc_pin(start)
    if _rd64(path + 8) > 0 and _rd8(_rd64(path + 24)) == 47:
        pabs: int = rt.pa_os_path_normpath(path)
    else:
        pabs = pa_os_path_abspath(path)
    _gc_pin(pabs)
    if _rd64(start + 8) > 0 and _rd8(_rd64(start + 24)) == 47:
        sabs: int = rt.pa_os_path_normpath(start)
    else:
        sabs = pa_os_path_abspath(start)
    _gc_pin(sabs)
    pd = _rd64(pabs + 24)
    pn_len = _rd64(pabs + 8)
    sd = _rd64(sabs + 24)
    sn_len = _rd64(sabs + 8)
    sn = _count_segs(sd, sn_len)
    pn = _count_segs(pd, pn_len)
    sst: int = rt.malloc((sn if sn > 0 else 1) * 8)
    sln: int = rt.malloc((sn if sn > 0 else 1) * 8)
    pst: int = rt.malloc((pn if pn > 0 else 1) * 8)
    pln: int = rt.malloc((pn if pn > 0 else 1) * 8)
    _fill_segs(sd, sn_len, sst, sln)
    _fill_segs(pd, pn_len, pst, pln)
    common = 0
    while common < sn and common < pn:
        sl = _rd64(sln + common * 8)
        pl = _rd64(pln + common * 8)
        if sl != pl:
            break
        if rt.memcmp(sd + _rd64(sst + common * 8), pd + _rd64(pst + common * 8), sl) != 0:
            break
        common += 1
    need = 2
    c = common
    while c < sn:
        need += 3
        c += 1
    c = common
    while c < pn:
        need += _rd64(pln + c * 8) + 1
        c += 1
    buf: int = rt.malloc(need + 1)
    pos = 0
    c = common
    while c < sn:
        if pos > 0:
            _wr8(buf + pos, 47)
            pos += 1
        _wr8(buf + pos, 46)
        _wr8(buf + pos + 1, 46)
        pos += 2
        c += 1
    c = common
    while c < pn:
        if pos > 0:
            _wr8(buf + pos, 47)
            pos += 1
        pl = _rd64(pln + c * 8)
        rt.memcpy(buf + pos, pd + _rd64(pst + c * 8), pl)
        pos += pl
        c += 1
    if pos == 0:
        _wr8(buf, 46)
        pos = 1
    out: int = rt.str_new_bytes(buf, pos)
    rt.free(buf)
    rt.free(sst)
    rt.free(sln)
    rt.free(pst)
    rt.free(pln)
    _gc_unpin(sabs)
    _gc_unpin(pabs)
    _gc_unpin(start)
    rt.pa_rc_dec(sabs)
    rt.pa_rc_dec(pabs)
    if start_owned != 0:
        rt.pa_rc_dec(start)
    return out


def pa_os_path_expanduser(s: int) -> int:
    sn = _rd64(s + 8)
    sd = _rd64(s + 24)
    if sn == 0 or _rd8(sd) != 126:  # '~'
        return rt.str_new_bytes(sd, sn)
    if sn > 1 and _rd8(sd + 1) != 47:
        return rt.str_new_bytes(sd, sn)
    home: int = rt.getenv_cstr("HOME")
    if home == 0:
        return rt.str_new_bytes(sd, sn)
    hl: int = rt.strlen(home)
    joined: int = rt.malloc(hl + sn)
    if joined == 0:
        rt.panic_c("out of memory")
    rt.memcpy(joined, home, hl)
    if sn > 1:
        rt.memcpy(joined + hl, sd + 1, sn - 1)
    _wr8(joined + hl + sn - 1, 0)
    out: int = rt.str_new_bytes(joined, hl + sn - 1)
    rt.free(joined)
    return out


def pa_os_path_realpath(s: int) -> int:
    sd = _rd64(s + 24)
    r: int = rt.realpath(sd, 0)
    if r == 0:
        return rt.str_new_bytes(sd, _rd64(s + 8))
    out: int = rt.str_new_bytes(r, rt.strlen(r))
    rt.free(r)
    return out
