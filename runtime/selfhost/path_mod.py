# Self-hosted POSIX filesystem Path module (Phase 5 Wave 2).
#
# Replaces bootstrap/runtime_selfhost_path_finish.c.
# PyAdamasPath (16B): magic@0, path@8 (owned ptr[PyAdamasStr]).
# Linux x86_64 struct stat (144B): mode@24(u32), S_IFMT=0xf000, S_IFDIR=0x4000, S_IFREG=0x8000.
# Linux x86_64 struct dirent: d_name@19.
cimport rt_abi as rt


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


def _rd32u(addr: int) -> int:
    p: ptr[i32] = addr
    v: int = p[0]
    return v & 0xFFFFFFFF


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


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


def _path_cstr(p: int) -> int:
    s = _rd64(p + 8)
    n = _rd64(s + 8) if s != 0 else 0
    b: int = rt.malloc(n + 1)
    if b == 0:
        rt.panic_c("out of memory")
    if n > 0:
        rt.memcpy(b, _rd64(s + 24), n)
    _wr8(b + n, 0)
    return b


def _path_adopt(s: int) -> int:
    _gc_pin(s)
    p: int = rt.rc_alloc(16, 0, 0, 16)
    _wr64(p + 0, 0x5041544800000001)
    _wr64(p + 8, s)
    _gc_unpin(s)
    return p


def _path_clone(p: int) -> int:
    s = _rd64(p + 8)
    n = _rd64(s + 8) if s != 0 else 0
    cp: int = rt.str_alloc_raw(n)
    if n > 0:
        rt.memcpy(_rd64(cp + 24), _rd64(s + 24), n)
    return _path_adopt(rt.str_seal(cp))


def _wis_sep(c: int) -> int:
    return 1 if (c == 47 or c == 92) else 0


def _w_drive_len(d: int, n: int) -> int:
    if n >= 2 and _wis_sep(_rd8(d)) != 0 and _wis_sep(_rd8(d + 1)) != 0:
        j = 2
        while j < n and _wis_sep(_rd8(d + j)) == 0:
            j += 1
        if j >= n:
            return n
        k = j + 1
        while k < n and _wis_sep(_rd8(d + k)) == 0:
            k += 1
        if k >= n:
            return n
        return k
    if n >= 2 and _rd8(d + 1) == 58:
        return 2
    return 0


def _w_root_len(d: int, n: int, drv: int) -> int:
    if drv > 0:
        if drv < n and _wis_sep(_rd8(d + drv)) != 0:
            return 1
        return 0
    if n > 0 and _wis_sep(_rd8(d)) != 0:
        return 1
    return 0


def _is_dot(name: int) -> int:
    c0 = _rd8(name)
    if c0 != 46:
        return 0
    c1 = _rd8(name + 1)
    if c1 == 0:
        return 1
    if c1 == 46 and _rd8(name + 2) == 0:
        return 1
    return 0


def _join_cstr(dirp: int, name: int) -> int:
    dn: int = rt.strlen(dirp)
    nn: int = rt.strlen(name)
    sep = 0
    if dn > 0 and _wis_sep(_rd8(dirp + dn - 1)) == 0:
        sep = 1
    b: int = rt.malloc(dn + nn + sep + 1)
    if b == 0:
        rt.panic_c("out of memory")
    if dn > 0:
        rt.memcpy(b, dirp, dn)
    k = dn
    if sep != 0:
        if rt.pa_host_is_windows() != 0:
            _wr8(b + k, 92)
        else:
            _wr8(b + k, 47)
        k += 1
    if nn > 0:
        rt.memcpy(b + k, name, nn)
    _wr8(b + k + nn, 0)
    return b


def _list_push(out: int, full: int) -> None:
    n: int = rt.strlen(full)
    s: int = rt.str_alloc_raw(n)
    if n > 0:
        rt.memcpy(_rd64(s + 24), full, n)
    ss: int = rt.str_seal(s)
    po: int = rt.pa_path_new(ss)
    rt.pa_list_append(out, po, 2)


def _pat_match(p: int, pn: int, s: int, sn: int) -> int:
    pi = 0
    si = 0
    star_p = -1
    star_s = -1
    while si < sn:
        if pi < pn and (_rd8(p + pi) == 63 or _rd8(p + pi) == _rd8(s + si)):
            pi += 1
            si += 1
        elif pi < pn and _rd8(p + pi) == 42:
            star_p = pi
            star_s = si
            pi += 1
        elif star_p >= 0:
            pi = star_p + 1
            star_s += 1
            si = star_s
        else:
            return 0
    while pi < pn and _rd8(p + pi) == 42:
        pi += 1
    return 1 if pi == pn else 0


def _glob_walk(dirp: int, segs: int, nseg: int, idx: int, out: int) -> None:
    if idx >= nseg:
        _list_push(out, dirp)
        return
    sp = _rd64(segs + idx * 16)
    sn = _rd64(segs + idx * 16 + 8)
    last = 1 if idx == nseg - 1 else 0
    if sn == 2 and _rd8(sp) == 42 and _rd8(sp + 1) == 42:
        _glob_walk(dirp, segs, nseg, idx + 1, out)
        dp: int = rt.opendir(dirp)
        if dp == 0:
            return
        st: int = rt.malloc(144)
        while 1 == 1:
            e: int = rt.readdir(dp)
            if e == 0:
                break
            nm = e + 19
            if _is_dot(nm) != 0:
                continue
            sub = _join_cstr(dirp, nm)
            if rt.stat(sub, st) == 0 and (_rd32u(st + 24) & 0xF000) == 0x4000:
                _glob_walk(sub, segs, nseg, idx, out)
            rt.free(sub)
        rt.free(st)
        rt.closedir(dp)
        return
    dp = rt.opendir(dirp)
    if dp == 0:
        return
    st2: int = rt.malloc(144)
    while 1 == 1:
        e = rt.readdir(dp)
        if e == 0:
            break
        nm = e + 19
        if _is_dot(nm) != 0:
            continue
        if _pat_match(sp, sn, nm, rt.strlen(nm)) == 0:
            continue
        sub = _join_cstr(dirp, nm)
        if last != 0:
            _list_push(out, sub)
        else:
            if rt.stat(sub, st2) == 0 and (_rd32u(st2 + 24) & 0xF000) == 0x4000:
                _glob_walk(sub, segs, nseg, idx + 1, out)
        rt.free(sub)
    rt.free(st2)
    rt.closedir(dp)


# ── Public exports ───────────────────────────────────────────────────────────
def path_destroy(p: int) -> None:
    s = _rd64(p + 8)
    if s != 0:
        rt.pa_rc_dec(s)


def pa_path_exists(p: int) -> int:
    c = _path_cstr(p)
    st: int = rt.malloc(144)
    ok = 1 if rt.stat(c, st) == 0 else 0
    rt.free(st)
    rt.free(c)
    return ok


def pa_path_is_file(p: int) -> int:
    c = _path_cstr(p)
    st: int = rt.malloc(144)
    ok = 1 if (rt.stat(c, st) == 0 and (_rd32u(st + 24) & 0xF000) == 0x8000) else 0
    rt.free(st)
    rt.free(c)
    return ok


def pa_path_is_dir(p: int) -> int:
    c = _path_cstr(p)
    st: int = rt.malloc(144)
    ok = 1 if (rt.stat(c, st) == 0 and (_rd32u(st + 24) & 0xF000) == 0x4000) else 0
    rt.free(st)
    rt.free(c)
    return ok


def pa_path_read_bytes(p: int) -> int:
    c = _path_cstr(p)
    mb: int = rt.malloc(4)
    _wr8(mb, 114)
    _wr8(mb + 1, 98)
    _wr8(mb + 2, 0)
    f: int = rt.fopen(c, mb)
    rt.free(mb)
    rt.free(c)
    if f == 0:
        rt.pa_raise_c("FileNotFoundError", "No such file or directory")
        return 0
    rt.fseek(f, 0, 2)
    sz: int = rt.ftell(f)
    if sz < 0:
        sz = 0
    rt.fseek(f, 0, 0)
    out: int = rt.str_alloc_raw(sz)
    got = rt.fread(_rd64(out + 24), 1, sz, f) if sz > 0 else 0
    _wr64(out + 8, got)
    _wr64(out + 0, got)
    rt.fclose(f)
    return out


def pa_path_read_text(p: int, encoding: int, errors: int) -> int:
    c = _path_cstr(p)
    path_s: int = rt.str_new_bytes(c, rt.strlen(c))
    rt.free(c)
    _gc_pin(path_s)
    mode_s: int = rt.str_new_c("r", 1)
    _gc_pin(mode_s)
    f: int = rt.pa_file_open(path_s, -1, mode_s, -1, -1, 1)
    _gc_pin(f)
    h: int = rt.pa_handler_push()
    if rt._setjmp(h) != 0:
        rt.pa_handler_leave(h)
        rt.pa_file_close(f)
        _gc_unpin(f)
        _gc_unpin(mode_s)
        _gc_unpin(path_s)
        rt.pa_exc_reraise()
        return 0
    rt.pa_file_config(f, encoding, errors)
    out: int = rt.pa_file_read(f, -1)
    rt.pa_handler_leave(h)
    rt.pa_file_close(f)
    _gc_unpin(f)
    _gc_unpin(mode_s)
    _gc_unpin(path_s)
    rt.pa_rc_dec(path_s)
    rt.pa_rc_dec(mode_s)
    return out


def pa_path_write_text(p: int, text: int, encoding: int, errors: int) -> int:
    c = _path_cstr(p)
    path_s: int = rt.str_new_bytes(c, rt.strlen(c))
    rt.free(c)
    _gc_pin(path_s)
    mode_s: int = rt.str_new_c("w", 1)
    _gc_pin(mode_s)
    f: int = rt.pa_file_open(path_s, -1, mode_s, -1, -1, 1)
    _gc_pin(f)
    h: int = rt.pa_handler_push()
    if rt._setjmp(h) != 0:
        rt.pa_handler_leave(h)
        rt.pa_file_close(f)
        _gc_unpin(f)
        _gc_unpin(mode_s)
        _gc_unpin(path_s)
        rt.pa_exc_reraise()
        return 0
    rt.pa_file_config(f, encoding, errors)
    n: int = rt.pa_file_write(f, text)
    rt.pa_handler_leave(h)
    rt.pa_file_close(f)
    _gc_unpin(f)
    _gc_unpin(mode_s)
    _gc_unpin(path_s)
    rt.pa_rc_dec(path_s)
    rt.pa_rc_dec(mode_s)
    return n


def pa_path_write_bytes(p: int, data: int) -> int:
    c = _path_cstr(p)
    mb: int = rt.malloc(4)
    _wr8(mb, 119)
    _wr8(mb + 1, 98)
    _wr8(mb + 2, 0)
    f: int = rt.fopen(c, mb)
    rt.free(mb)
    rt.free(c)
    if f == 0:
        rt.pa_raise_c("OSError", "cannot open file for writing")
        return 0
    if data != 0 and _rd64(data + 8) > 0:
        rt.fwrite(_rd64(data + 24), 1, _rd64(data + 8), f)
    rt.fclose(f)
    return 0


def pa_path_resolve(p: int) -> int:
    c = _path_cstr(p)
    r: int = rt.realpath(c, 0)
    rt.free(c)
    if r != 0:
        s: int = rt.str_new_bytes(r, rt.strlen(r))
        rt.free(r)
        return rt.pa_path_new(s)
    return _path_clone(p)


def pa_path_absolute(p: int) -> int:
    s = _rd64(p + 8)
    if rt.pa_host_is_windows() != 0:
        a: int = rt.pa_os_path_abspath(s)
        _gc_pin(a)
        outa: int = rt.pa_path_new(a)
        _gc_unpin(a)
        rt.pa_rc_dec(a)
        return outa
    n = _rd64(s + 8) if s != 0 else 0
    sd = _rd64(s + 24) if s != 0 else 0
    if n > 0 and _rd8(sd) == 47:
        return _path_clone(p)
    cwd: int = rt.malloc(4096)
    if rt.getcwd(cwd, 4096) == 0:
        _wr8(cwd, 0)
    cl: int = rt.strlen(cwd)
    out: int = rt.str_alloc_raw(cl + 1 + n)
    od = _rd64(out + 24)
    if cl > 0:
        rt.memcpy(od, cwd, cl)
    _wr8(od + cl, 47)
    if n > 0:
        rt.memcpy(od + cl + 1, sd, n)
    rt.free(cwd)
    return _path_adopt(rt.str_seal(out))


def pa_path_touch(p: int) -> int:
    c = _path_cstr(p)
    mb: int = rt.malloc(4)
    _wr8(mb, 97)
    _wr8(mb + 1, 98)
    _wr8(mb + 2, 0)
    f: int = rt.fopen(c, mb)
    rt.free(mb)
    rt.free(c)
    if f == 0:
        rt.pa_raise_c("OSError", "cannot touch file")
        return 0
    rt.fclose(f)
    return 0


def pa_path_iterdir(p: int) -> int:
    c = _path_cstr(p)
    d: int = rt.opendir(c)
    if d == 0:
        rt.free(c)
        rt.pa_raise_c("FileNotFoundError", "No such file or directory")
        return 0
    out: int = rt.pa_list_new(0, 1)
    _gc_pin(out)
    while 1 == 1:
        e: int = rt.readdir(d)
        if e == 0:
            break
        nm = e + 19
        if _is_dot(nm) != 0:
            continue
        full = _join_cstr(c, nm)
        _list_push(out, full)
        rt.free(full)
    rt.closedir(d)
    rt.free(c)
    _gc_unpin(out)
    return out


def pa_path_glob(p: int, pattern: int) -> int:
    pd = _rd64(pattern + 24)
    pn = _rd64(pattern + 8)
    iswin = 1 if rt.pa_host_is_windows() != 0 else 0
    base: int = 0
    i = 0
    if iswin != 0:
        drv = _w_drive_len(pd, pn)
        root = _w_root_len(pd, pn, drv)
        if drv > 0 or root > 0:
            pre = drv + root
            base = rt.malloc(pre + 1)
            if base == 0:
                rt.panic_c("out of memory")
            if pre > 0:
                rt.memcpy(base, pd, pre)
            _wr8(base + pre, 0)
            i = pre
        else:
            base = _path_cstr(p)
    else:
        absolute = 1 if (pn > 0 and _rd8(pd) == 47) else 0
        if absolute != 0:
            base = rt.malloc(2)
            _wr8(base, 47)
            _wr8(base + 1, 0)
        else:
            base = _path_cstr(p)
    segs: int = rt.malloc(32 * 16)
    nseg = 0
    while i < pn:
        while i < pn and _wis_sep(_rd8(pd + i)) != 0:
            i += 1
        st = i
        while i < pn and _wis_sep(_rd8(pd + i)) == 0:
            i += 1
        if i > st:
            if nseg >= 32:
                rt.free(segs)
                rt.free(base)
                rt.pa_raise_c("ValueError", "pathlib: pattern has too many segments")
                return 0
            _wr64(segs + nseg * 16, pd + st)
            _wr64(segs + nseg * 16 + 8, i - st)
            nseg += 1
    out: int = rt.pa_list_new(0, 1)
    _gc_pin(out)
    if nseg > 0:
        _glob_walk(base, segs, nseg, 0, out)
    _gc_unpin(out)
    rt.free(segs)
    rt.free(base)
    return out


def pa_path_rglob(p: int, pattern: int) -> int:
    n = _rd64(pattern + 8) if pattern != 0 else 0
    pref: int = rt.malloc(n + 4)
    _wr8(pref, 42)
    _wr8(pref + 1, 42)
    _wr8(pref + 2, 47)
    if n > 0:
        rt.memcpy(pref + 3, _rd64(pattern + 24), n)
    _wr8(pref + 3 + n, 0)
    pre: int = rt.str_new_bytes(pref, n + 3)
    rt.free(pref)
    _gc_pin(pre)
    out = pa_path_glob(p, pre)
    _gc_unpin(pre)
    rt.pa_rc_dec(pre)
    return out


def pa_path_mkdir(p: int, mode: int, parents: int, exist_ok: int) -> int:
    c = _path_cstr(p)
    st: int = rt.malloc(144)
    existed = 1 if rt.stat(c, st) == 0 else 0
    is_dir = 1 if (existed != 0 and (_rd32u(st + 24) & 0xF000) == 0x4000) else 0
    rt.free(st)
    if existed != 0:
        rt.free(c)
        if is_dir == 0 or exist_ok == 0:
            rt.pa_raise_c("FileExistsError", "File exists")
        return 0
    if parents == 0:
        rc: int = rt.mkdir(c, mode)
        e = _errno()
        rt.free(c)
        if rc != 0:
            rt.pa_raise_c("FileNotFoundError" if e == 2 else "OSError", "cannot create directory")
        return 0
    n: int = rt.strlen(c)
    i = 1
    while i <= n:
        if i < n and _wis_sep(_rd8(c + i)) == 0:
            i += 1
            continue
        save = _rd8(c + i)
        _wr8(c + i, 0)
        if _rd8(c) != 0:
            if rt.mkdir(c, mode) != 0 and _errno() != 17:
                rt.free(c)
                rt.pa_raise_c("OSError", "cannot create directory")
                return 0
        _wr8(c + i, save)
        i += 1
    rt.free(c)
    return 0
