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


# ── Windows (ntpath) rules ───────────────────────────────────────────────────
def _win() -> int:
    return 1 if rt.pa_host_is_windows() != 0 else 0


def _wsep(c: int) -> int:
    return 1 if (c == 47 or c == 92) else 0


def _w_lower(c: int) -> int:
    if c >= 65 and c <= 90:
        return c + 32
    return c


def _w_unc_prefix(d: int) -> int:
    if _rd8(d) != 92 or _rd8(d + 1) != 92 or _rd8(d + 2) != 63 or _rd8(d + 3) != 92:
        return 0
    if _w_lower(_rd8(d + 4)) != 117 or _w_lower(_rd8(d + 5)) != 110 or _w_lower(_rd8(d + 6)) != 99:
        return 0
    if _rd8(d + 7) != 92:
        return 0
    return 1


def _w_drive_len(d: int, n: int) -> int:
    if n >= 2 and _wsep(_rd8(d)) != 0 and _wsep(_rd8(d + 1)) != 0:
        start = 2
        if n >= 8 and _w_unc_prefix(d) != 0:
            start = 8
        j = start
        while j < n and _wsep(_rd8(d + j)) == 0:
            j += 1
        if j >= n:
            return n
        k = j + 1
        while k < n and _wsep(_rd8(d + k)) == 0:
            k += 1
        if k >= n:
            return n
        return k
    if n >= 2 and _rd8(d + 1) == 58:
        return 2
    return 0


def _w_root_len(d: int, n: int, drv: int) -> int:
    if drv > 0:
        if drv < n and _wsep(_rd8(d + drv)) != 0:
            return 1
        return 0
    if n > 0 and _wsep(_rd8(d)) != 0:
        return 1
    return 0


def _w_splitroot(d: int, n: int) -> int:
    drv = _w_drive_len(d, n)
    return (drv << 32) | _w_root_len(d, n, drv)


def _w_join(parts: int) -> int:
    nparts = _rd64(parts + 0)
    pd = _rd64(parts + 16)
    maxlen = 16
    i = 0
    while i < nparts:
        p = _rd64(pd + i * 8)
        maxlen += _rd64(p + 8) + 2
        i += 1
    dbuf: int = rt.malloc(maxlen)
    pbuf: int = rt.malloc(maxlen)
    if dbuf == 0 or pbuf == 0:
        rt.panic_c("out of memory")
    dl = 0
    rc = 0
    pl = 0
    style = 47
    i = 0
    while i < nparts:
        p = _rd64(pd + i * 8)
        pn = _rd64(p + 8)
        src = _rd64(p + 24)
        q = 0
        while q < pn:
            if _rd8(src + q) == 92:
                style = 92
                break
            q += 1
        sr = _w_splitroot(src, pn)
        drv = sr >> 32
        root = sr & 0xFFFFFFFF
        if root != 0:
            if drv > 0 or dl == 0:
                if drv > 0:
                    rt.memcpy(dbuf, src, drv)
                dl = drv
            rc = _rd8(src + drv)
            po = drv + root
            pl = pn - po
            if pl > 0:
                rt.memcpy(pbuf, src + po, pl)
            i += 1
            continue
        rel_off = drv
        if drv > 0:
            same = 0
            if dl == drv:
                if rt.memcmp(src, dbuf, drv) == 0:
                    same = 1
            if same == 0:
                eq_low = 0
                if dl == drv:
                    k = 0
                    ok = 1
                    while k < drv:
                        if _w_lower(_rd8(src + k)) != _w_lower(_rd8(dbuf + k)):
                            ok = 0
                            break
                        k += 1
                    eq_low = ok
                if eq_low == 0:
                    rt.memcpy(dbuf, src, drv)
                    dl = drv
                    rc = 0
                    pl = pn - drv
                    if pl > 0:
                        rt.memcpy(pbuf, src + drv, pl)
                    i += 1
                    continue
                rt.memcpy(dbuf, src, drv)
                dl = drv
        rl = pn - rel_off
        if pl > 0 and _wsep(_rd8(pbuf + pl - 1)) == 0:
            _wr8(pbuf + pl, style)
            pl += 1
        if rl > 0:
            rt.memcpy(pbuf + pl, src + rel_off, rl)
            pl += rl
        i += 1
    unc_gap = 0
    if pl > 0 and rc == 0 and dl > 0:
        lastc = _rd8(dbuf + dl - 1)
        if lastc != 58 and _wsep(lastc) == 0:
            unc_gap = 1
    out_len = dl + (1 if rc != 0 else 0) + unc_gap + pl
    res: int = rt.str_alloc_raw(out_len)
    out: int = _rd64(res + 24)
    k = 0
    if dl > 0:
        rt.memcpy(out, dbuf, dl)
        k = dl
    if rc != 0:
        _wr8(out + k, rc)
        k += 1
    if unc_gap != 0:
        _wr8(out + k, style)
        k += 1
    if pl > 0:
        rt.memcpy(out + k, pbuf, pl)
        k += pl
    _wr8(out + k, 0)
    _wr64(res + 8, k)
    _wr64(res + 0, k)
    rt.free(dbuf)
    rt.free(pbuf)
    return res


def _w_abspath(s: int) -> int:
    t: int = rt.pa_os_path_normpath(s)
    _gc_pin(t)
    r: int = rt.realpath(_rd64(t + 24), 0)
    if r != 0:
        out: int = rt.str_new_bytes(r, rt.strlen(r))
        rt.free(r)
        _gc_unpin(t)
        rt.pa_rc_dec(t)
        return out
    _gc_unpin(t)
    return t


def _w_count_segs(d: int, n: int, off: int) -> int:
    cnt = 0
    k = off
    while k < n:
        while k < n and _wsep(_rd8(d + k)) != 0:
            k += 1
        if k >= n:
            break
        cnt += 1
        while k < n and _wsep(_rd8(d + k)) == 0:
            k += 1
    return cnt


def _w_fill_segs(d: int, n: int, off: int, st_arr: int, ln_arr: int) -> None:
    cnt = 0
    k = off
    while k < n:
        while k < n and _wsep(_rd8(d + k)) != 0:
            k += 1
        if k >= n:
            break
        st = k
        while k < n and _wsep(_rd8(d + k)) == 0:
            k += 1
        _wr64(st_arr + cnt * 8, st)
        _wr64(ln_arr + cnt * 8, k - st)
        cnt += 1


def _w_relpath(path: int, start: int) -> int:
    if path == 0 or _rd64(path + 8) == 0:
        rt.pa_raise_c("ValueError", "no path specified")
        return 0
    # Output separator style follows the raw inputs ('/' unless they use '\\').
    osep = 47
    q0 = 0
    qn = _rd64(path + 8)
    qd = _rd64(path + 24)
    while q0 < qn and osep == 47:
        if _rd8(qd + q0) == 92:
            osep = 92
        q0 += 1
    if start != 0:
        q0 = 0
        qn = _rd64(start + 8)
        qd = _rd64(start + 24)
        while q0 < qn and osep == 47:
            if _rd8(qd + q0) == 92:
                osep = 92
            q0 += 1
    start_owned = 0
    if start == 0:
        start = rt.str_new_c(".", 1)
        start_owned = 1
    _gc_pin(start)
    pabs: int = rt.pa_os_path_abspath(path)
    _gc_pin(pabs)
    sabs: int = rt.pa_os_path_abspath(start)
    _gc_pin(sabs)
    pd = _rd64(pabs + 24)
    pnl = _rd64(pabs + 8)
    sd = _rd64(sabs + 24)
    snl = _rd64(sabs + 8)
    psr = _w_splitroot(pd, pnl)
    ssr = _w_splitroot(sd, snl)
    pdrv = psr >> 32
    sdrv = ssr >> 32
    same_drv = 1
    if pdrv != sdrv:
        same_drv = 0
    else:
        k = 0
        while k < pdrv:
            cp = _rd8(pd + k)
            cs = _rd8(sd + k)
            if _wsep(cp) != 0:
                cp = 92
            if _wsep(cs) != 0:
                cs = 92
            if _w_lower(cp) != _w_lower(cs):
                same_drv = 0
                break
            k += 1
    if same_drv == 0:
        dstr: int = rt.str_new_bytes(pd, pdrv)
        sstr: int = rt.str_new_bytes(sd, sdrv)
        p1: int = rt.str_new_c("path is on mount '", 18)
        p2: int = rt.str_new_c("', start on mount '", 21)
        _gc_pin(dstr)
        _gc_pin(sstr)
        _gc_pin(p1)
        _gc_pin(p2)
        dsl = _rd64(dstr + 8)
        ssl = _rd64(sstr + 8)
        n1 = _rd64(p1 + 8)
        n2 = _rd64(p2 + 8)
        msg: int = rt.malloc(dsl + ssl + n1 + n2 + 4)
        pos = n1
        rt.memcpy(msg, _rd64(p1 + 24), n1)
        if dsl > 0:
            rt.memcpy(msg + pos, _rd64(dstr + 24), dsl)
            pos += dsl
        rt.memcpy(msg + pos, _rd64(p2 + 24), n2)
        pos += n2
        if ssl > 0:
            rt.memcpy(msg + pos, _rd64(sstr + 24), ssl)
            pos += ssl
        _wr8(msg + pos, 39)
        pos += 1
        _wr8(msg + pos, 0)
        rt.pa_raise_c_ptr("ValueError", msg)
        rt.free(msg)
        _gc_unpin(p2)
        rt.pa_rc_dec(p2)
        _gc_unpin(p1)
        rt.pa_rc_dec(p1)
        _gc_unpin(sstr)
        rt.pa_rc_dec(sstr)
        _gc_unpin(dstr)
        rt.pa_rc_dec(dstr)
        _gc_unpin(sabs)
        rt.pa_rc_dec(sabs)
        _gc_unpin(pabs)
        rt.pa_rc_dec(pabs)
        _gc_unpin(start)
        if start_owned != 0:
            rt.pa_rc_dec(start)
        return 0

    ppre = pdrv + (psr & 0xFFFFFFFF)
    spre = sdrv + (ssr & 0xFFFFFFFF)
    sn_segs = _w_count_segs(sd, snl, spre)
    pn_segs = _w_count_segs(pd, pnl, ppre)
    sst: int = rt.malloc((sn_segs if sn_segs > 0 else 1) * 8)
    sln: int = rt.malloc((sn_segs if sn_segs > 0 else 1) * 8)
    pst: int = rt.malloc((pn_segs if pn_segs > 0 else 1) * 8)
    pln: int = rt.malloc((pn_segs if pn_segs > 0 else 1) * 8)
    _w_fill_segs(sd, snl, spre, sst, sln)
    _w_fill_segs(pd, pnl, ppre, pst, pln)
    common = 0
    while common < sn_segs and common < pn_segs:
        sl = _rd64(sln + common * 8)
        pl = _rd64(pln + common * 8)
        if sl != pl:
            break
        k = 0
        eq = 1
        while k < sl:
            if _w_lower(_rd8(sd + _rd64(sst + common * 8) + k)) != _w_lower(_rd8(pd + _rd64(pst + common * 8) + k)):
                eq = 0
                break
            k += 1
        if eq == 0:
            break
        common += 1
    need = 2
    c = common
    while c < sn_segs:
        need += 3
        c += 1
    need += pnl + 2
    buf: int = rt.malloc(need + 1)
    pos = 0
    c = common
    while c < sn_segs:
        if pos > 0:
            _wr8(buf + pos, osep)
            pos += 1
        _wr8(buf + pos, 46)
        _wr8(buf + pos + 1, 46)
        pos += 2
        c += 1
    kk = pn_segs - common
    if kk > 0:
        # Prefer the raw input path suffix so its original separator style is kept.
        rp = _rd64(path + 24)
        rpn = _rd64(path + 8)
        rsr = _w_splitroot(rp, rpn)
        roff = (rsr >> 32) + (rsr & 0xFFFFFFFF)
        rend = rpn
        while rend > roff and _wsep(_rd8(rp + rend - 1)) != 0:
            rend -= 1
        rpos = rend
        cnt2 = 0
        rstart = -1
        bad = 0
        while rpos > roff:
            st2 = rpos
            while st2 > roff and _wsep(_rd8(rp + st2 - 1)) == 0:
                st2 -= 1
            cl2 = rpos - st2
            if (cl2 == 1 and _rd8(rp + st2) == 46) or (cl2 == 2 and _rd8(rp + st2) == 46 and _rd8(rp + st2 + 1) == 46):
                bad = 1
                break
            cnt2 += 1
            if cnt2 == kk:
                rstart = st2
                break
            rpos = st2
            while rpos > roff and _wsep(_rd8(rp + rpos - 1)) != 0:
                rpos -= 1
        if bad == 0 and rstart >= 0 and cnt2 == kk:
            if pos > 0:
                _wr8(buf + pos, osep)
                pos += 1
            rt.memcpy(buf + pos, rp + rstart, rend - rstart)
            pos += rend - rstart
        else:
            c = common
            while c < pn_segs:
                if pos > 0:
                    _wr8(buf + pos, osep)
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
    rt.pa_rc_dec(sabs)
    _gc_unpin(pabs)
    rt.pa_rc_dec(pabs)
    _gc_unpin(start)
    if start_owned != 0:
        rt.pa_rc_dec(start)
    return out


def _str_eq_cstr(so: int, cp: int) -> int:
    n = _rd64(so + 8)
    if rt.strlen(cp) != n:
        return 0
    if n == 0:
        return 1
    return 1 if rt.memcmp(_rd64(so + 24), cp, n) == 0 else 0


def _w_expanduser(s: int) -> int:
    sn = _rd64(s + 8)
    sd = _rd64(s + 24)
    if sn == 0 or _rd8(sd) != 126:
        return rt.str_new_bytes(sd, sn)
    i = 1
    while i < sn and _wsep(_rd8(sd + i)) == 0:
        i += 1
    home: int = 0
    up: int = rt.getenv_cstr("USERPROFILE")
    if up != 0:
        home = rt.str_new_bytes(up, rt.strlen(up))
    else:
        hp: int = rt.getenv_cstr("HOMEPATH")
        if hp == 0:
            return rt.str_new_bytes(sd, sn)
        hd: int = rt.getenv_cstr("HOMEDRIVE")
        hl = rt.strlen(hp)
        dl2 = rt.strlen(hd) if hd != 0 else 0
        hb: int = rt.malloc(dl2 + hl + 1)
        if dl2 > 0:
            rt.memcpy(hb, hd, dl2)
        rt.memcpy(hb + dl2, hp, hl)
        _wr8(hb + dl2 + hl, 0)
        home = rt.str_new_bytes(hb, dl2 + hl)
        rt.free(hb)
    _gc_pin(home)
    if i != 1:
        un: int = rt.getenv_cstr("USERNAME")
        ok = 0
        if un != 0:
            ul = rt.strlen(un)
            if ul == i - 1 and rt.memcmp(sd + 1, un, ul) == 0:
                ok = 1
        if ok == 0:
            bn: int = rt.pa_os_path_basename(home)
            _gc_pin(bn)
            if un != 0 and _str_eq_cstr(bn, un) != 0:
                dn: int = rt.pa_os_path_dirname(home)
                _gc_pin(dn)
                tgt: int = rt.str_new_bytes(sd + 1, i - 1)
                _gc_pin(tgt)
                lst: int = rt.pa_list_new(0, 1)
                _gc_pin(lst)
                rt.pa_list_append(lst, dn, 2)
                rt.pa_list_append(lst, tgt, 2)
                nh: int = rt.pa_os_path_join(lst)
                _gc_unpin(lst)
                rt.pa_rc_dec(lst)
                _gc_unpin(tgt)
                rt.pa_rc_dec(tgt)
                _gc_unpin(dn)
                rt.pa_rc_dec(dn)
                _gc_unpin(bn)
                rt.pa_rc_dec(bn)
                _gc_unpin(home)
                rt.pa_rc_dec(home)
                home = nh
                _gc_pin(home)
            else:
                _gc_unpin(bn)
                rt.pa_rc_dec(bn)
                _gc_unpin(home)
                rt.pa_rc_dec(home)
                return rt.str_new_bytes(sd, sn)
    hl2 = _rd64(home + 8)
    hd2 = _rd64(home + 24)
    rest = sn - i
    nb: int = rt.malloc(hl2 + rest + 1)
    if hl2 > 0:
        rt.memcpy(nb, hd2, hl2)
    if rest > 0:
        rt.memcpy(nb + hl2, sd + i, rest)
    _wr8(nb + hl2 + rest, 0)
    out: int = rt.str_new_bytes(nb, hl2 + rest)
    rt.free(nb)
    _gc_unpin(home)
    rt.pa_rc_dec(home)
    return out


def pa_os_path_join(parts: int) -> int:
    if _win() != 0:
        return _w_join(parts)
    nparts = _rd64(parts + 0)
    pd = _rd64(parts + 16)
    total = 1
    i = 0
    while i < nparts:
        p = _rd64(pd + i * 8)
        total += _rd64(p + 8) + 1
        i += 1
    res: int = rt.str_alloc_raw(total)
    out: int = _rd64(res + 24)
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
    if cur * 2 < total:
        s2: int = rt.str_new_bytes(out, cur)
        rt.pa_rc_dec(res)
        return s2
    _wr8(out + cur, 0)
    _wr64(res + 8, cur)
    _wr64(res + 0, cur)
    return res


def pa_os_path_abspath(s: int) -> int:
    if _win() != 0:
        return _w_abspath(s)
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
    jlen: int = cl + 1 + sn
    tmp: int = rt.str_alloc_raw(jlen)
    joined: int = _rd64(tmp + 24)
    rt.memcpy(joined, cwd, cl)
    _wr8(joined + cl, 47)
    if sn > 0:
        rt.memcpy(joined + cl + 1, sd, sn)
    _wr8(joined + jlen, 0)
    _wr64(tmp + 8, jlen)
    _wr64(tmp + 0, jlen)
    rt.free(cwd)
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
    if _win() != 0:
        return _w_relpath(path, start)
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
    if _win() != 0:
        return _w_expanduser(s)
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
