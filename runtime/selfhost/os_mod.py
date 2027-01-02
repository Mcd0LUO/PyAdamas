# Self-hosted POSIX filesystem and fd os module (Phase 5 Wave 2).
#
# Replaces bootstrap/runtime_selfhost_os_finish.c.
# Linux x86_64 struct stat (144B): dev@0, ino@8, nlink@16, mode@24(u32), uid@28(u32),
#   gid@32(u32), rdev@40, size@48, atim@72(sec,nsec), mtim@88(sec,nsec), ctim@104(sec,nsec).
# Linux x86_64 struct statvfs (112B): f_bsize@0, f_frsize@8, f_blocks@16, f_bfree@24, f_bavail@32.
# Linux x86_64 struct dirent: d_name@19.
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


def _os_raise(op: str, err: int) -> None:
    msg: int = rt.strerror(err)
    buf: int = rt.malloc(512)
    if msg != 0:
        rt.snprintf_ics(buf, 512, "[Errno %d] %s: %s", err, op, msg)
    else:
        rt.snprintf_si(buf, 512, "%s: errno %d", op, err)
    exc = "OSError"
    if err == 2:
        exc = "FileNotFoundError"
    elif err == 17:
        exc = "FileExistsError"
    elif err == 13 or err == 1:
        exc = "PermissionError"
    elif err == 20:
        exc = "NotADirectoryError"
    elif err == 21:
        exc = "IsADirectoryError"
    rt.pa_raise_c_ptr(exc, buf)
    rt.free(buf)


def _os_raise_path(path: int, err: int) -> None:
    msg: int = rt.strerror(err)
    buf: int = rt.malloc(512)
    if msg != 0:
        rt.snprintf_iss(buf, 512, "[Errno %d] %s: '%s'", err, msg, path)
    else:
        rt.snprintf_s(buf, 512, "OSError: '%s'", path)
    exc = "OSError"
    if err == 2:
        exc = "FileNotFoundError"
    elif err == 17:
        exc = "FileExistsError"
    elif err == 13 or err == 1:
        exc = "PermissionError"
    elif err == 20:
        exc = "NotADirectoryError"
    elif err == 21:
        exc = "IsADirectoryError"
    rt.pa_raise_c_ptr(exc, buf)
    rt.free(buf)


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


def pa_os_mkdir(path: int) -> None:
    if rt.mkdir(_rd64(path + 24), 0o777) != 0:
        _os_raise("mkdir", _errno())


def pa_os_rmdir(path: int) -> None:
    if rt.rmdir(_rd64(path + 24)) != 0:
        _os_raise("rmdir", _errno())


def pa_os_remove(path: int) -> None:
    if rt.unlink(_rd64(path + 24)) != 0:
        _os_raise("remove", _errno())


def pa_os_path_islink(path: int) -> int:
    st: int = rt.malloc(144)
    ok = 0
    if rt.lstat(_rd64(path + 24), st) == 0:
        ok = 1 if (_rd32u(st + 24) & 0xF000) == 0xA000 else 0
    rt.free(st)
    return ok


def pa_os_rename(src: int, dst: int) -> None:
    if rt.rename(_rd64(src + 24), _rd64(dst + 24)) != 0:
        _os_raise("rename", _errno())


def pa_os_getcwd() -> int:
    buf: int = rt.malloc(4096)
    if rt.getcwd(buf, 4096) == 0:
        err = _errno()
        rt.free(buf)
        _os_raise("getcwd", err)
        return 0
    out: int = rt.str_new_bytes(buf, rt.strlen(buf))
    rt.free(buf)
    return out


def pa_os_access(path: int, mode: int) -> int:
    r: int = rt.access(_rd64(path + 24), mode)
    return 1 if r == 0 else 0


def pa_os_path_exists(path: int) -> int:
    return pa_os_access(path, 0)


def pa_os_path_isdir(path: int) -> int:
    st: int = rt.malloc(144)
    ok = 0
    if rt.stat(_rd64(path + 24), st) == 0:
        ok = 1 if (_rd32u(st + 24) & 0xF000) == 0x4000 else 0
    rt.free(st)
    return ok


def pa_os_path_isfile(path: int) -> int:
    st: int = rt.malloc(144)
    ok = 0
    if rt.stat(_rd64(path + 24), st) == 0:
        ok = 1 if (_rd32u(st + 24) & 0xF000) == 0x8000 else 0
    rt.free(st)
    return ok


def pa_os_listdir(path: int) -> int:
    dp: int = rt.opendir(_rd64(path + 24))
    if dp == 0:
        _os_raise("listdir", _errno())
        return 0
    out: int = rt.pa_list_new(0, 1)
    _gc_pin(out)
    while 1 == 1:
        de: int = rt.readdir(dp)
        if de == 0:
            break
        nm = de + 19
        if _is_dot(nm) != 0:
            continue
        s: int = rt.str_new_bytes(nm, rt.strlen(nm))
        rt.pa_list_append(out, s, 2)
    rt.closedir(dp)
    _gc_unpin(out)
    return out


def pa_os_chdir(path: int) -> None:
    if rt.chdir(_rd64(path + 24)) != 0:
        _os_raise("chdir", _errno())


def pa_os_chmod(path: int, mode: int) -> None:
    if rt.chmod(_rd64(path + 24), mode) != 0:
        _os_raise("chmod", _errno())


def pa_os_makedirs(path: int, exist_ok: int) -> None:
    n = _rd64(path + 8)
    if n == 0:
        rt.pa_raise_c("FileNotFoundError", "No such file or directory")
        return
    buf: int = rt.malloc(n + 1)
    if buf == 0:
        rt.panic_c("out of memory")
    rt.memcpy(buf, _rd64(path + 24), n)
    _wr8(buf + n, 0)
    i = 1
    # Skip Windows drive root prefix ("C:/" or "C:\") because _wmkdir("C:")
    # returns EACCES instead of EEXIST when the drive root is not writable.
    if n >= 3 and _rd8(buf + 1) == 58 and (_rd8(buf + 2) == 47 or _rd8(buf + 2) == 92):
        i = 3
    while i <= n:
        if i < n and _rd8(buf + i) != 47 and _rd8(buf + i) != 92:
            i += 1
            continue
        save = _rd8(buf + i)
        _wr8(buf + i, 0)
        if rt.mkdir(buf, 0o777) != 0:
            e = _errno()
            if e != 17 or (i == n and exist_ok == 0):
                rt.free(buf)
                _os_raise("makedirs", e)
                return
        _wr8(buf + i, save)
        i += 1
    rt.free(buf)


def pa_os_path_getsize(s: int) -> int:
    st: int = rt.malloc(144)
    if rt.stat(_rd64(s + 24), st) != 0:
        err = _errno()
        rt.free(st)
        _os_raise("getsize", err)
        return 0
    sz = _rd64(st + 48)
    rt.free(st)
    return sz


def pa_os_path_getmtime(s: int) -> float:
    st: int = rt.malloc(144)
    if rt.stat(_rd64(s + 24), st) != 0:
        err = _errno()
        rt.free(st)
        _os_raise("getmtime", err)
        return 0.0
    mt = _rd64(st + 88)
    rt.free(st)
    return float(mt)


def pa_os_path_samefile(a: int, b: int) -> int:
    sa: int = rt.malloc(144)
    sb: int = rt.malloc(144)
    ok = 0
    if rt.stat(_rd64(a + 24), sa) == 0 and rt.stat(_rd64(b + 24), sb) == 0:
        if _rd64(sa + 0) == _rd64(sb + 0) and _rd64(sa + 8) == _rd64(sb + 8):
            ok = 1
    rt.free(sa)
    rt.free(sb)
    return ok


def pa_os_walk(top: int) -> int:
    out: int = rt.pa_list_new(0, 1)
    stack: int = rt.pa_list_new(4, 1)
    _gc_pin(out)
    _gc_pin(stack)
    top_copy: int = rt.str_new_bytes(_rd64(top + 24), _rd64(top + 8))
    rt.pa_list_append(stack, top_copy, 1)
    st_buf: int = rt.malloc(144)
    pbuf: int = rt.malloc(4096)
    while _rd64(stack + 0) > 0:
        last = _rd64(stack + 0) - 1
        dobj = _rd64(_rd64(stack + 16) + last * 8)
        rt.pa_rc_inc(dobj)
        rt.pa_list_del_index(stack, last)
        dd = _rd64(dobj + 24)
        dlen = _rd64(dobj + 8)
        dp: int = rt.opendir(dd)
        if dp == 0:
            err = _errno()
            rt.pa_rc_dec(dobj)
            rt.free(st_buf)
            rt.free(pbuf)
            _os_raise("walk", err)
            _gc_unpin(stack)
            _gc_unpin(out)
            return out
        dirs: int = rt.pa_list_new(0, 1)
        files: int = rt.pa_list_new(0, 1)
        _gc_pin(dirs)
        _gc_pin(files)
        sep = "" if (dlen > 0 and (_rd8(dd + dlen - 1) == 47 or _rd8(dd + dlen - 1) == 92)) else "/"
        while 1 == 1:
            de: int = rt.readdir(dp)
            if de == 0:
                break
            nm = de + 19
            if _is_dot(nm) != 0:
                continue
            rt.snprintf_pcp(pbuf, 4096, "%s%s%s", dd, sep, nm)
            isdir = 0
            if rt.lstat(pbuf, st_buf) == 0:
                isdir = 1 if (_rd32u(st_buf + 24) & 0xF000) == 0x4000 else 0
            nobj: int = rt.str_new_bytes(nm, rt.strlen(nm))
            if isdir != 0:
                rt.pa_list_append(dirs, nobj, 1)
            else:
                rt.pa_list_append(files, nobj, 1)
        rt.closedir(dp)
        tup: int = rt.pa_list_new(0, 1)
        _gc_pin(tup)
        dcopy: int = rt.str_new_bytes(dd, dlen)
        rt.pa_list_append(tup, dcopy, 1)
        rt.pa_list_append(tup, dirs, 1)
        rt.pa_list_append(tup, files, 1)
        rt.pa_list_append(out, tup, 1)
        _gc_unpin(tup)
        i = _rd64(dirs + 0) - 1
        while i >= 0:
            nobj = _rd64(_rd64(dirs + 16) + i * 8)
            rt.snprintf_pcp(pbuf, 4096, "%s%s%s", dd, sep, _rd64(nobj + 24))
            ps: int = rt.str_new_bytes(pbuf, rt.strlen(pbuf))
            rt.pa_list_append(stack, ps, 1)
            i -= 1
        _gc_unpin(files)
        _gc_unpin(dirs)
        rt.pa_rc_dec(dobj)
    rt.free(st_buf)
    rt.free(pbuf)
    _gc_unpin(stack)
    _gc_unpin(out)
    return out


def pa_os_close(fd: int) -> None:
    if rt.close(fd) != 0:
        _os_raise("close", _errno())


def pa_os_open(path: int, flags: int, mode: int) -> int:
    pd = _rd64(path + 24)
    fd: int = rt.open_p(pd, flags, mode)
    if fd < 0:
        _os_raise_path(pd, _errno())
        return -1
    return fd


def pa_os_read(fd: int, n: int) -> int:
    if n < 0:
        n = 0
    s: int = rt.str_alloc_raw(n)
    sp: ptr[PaStr] = s
    sd: int = sp.data
    if n == 0:
        sp.pub = 0
        return s
    got: int = rt.read(fd, sd, n)
    if got < 0:
        err = _errno()
        rt.pa_rc_dec(s)
        _os_raise("read", err)
        return 0
    if got * 2 < n:
        s2: int = rt.str_new_bytes(sd, got)
        rt.pa_rc_dec(s)
        return s2
    sp.pub = got
    sp.len = got
    p: ptr[u8] = sd + got
    p[0] = 0
    return s


def pa_os_write(fd: int, data: int) -> int:
    w: int = rt.write(fd, _rd64(data + 24), _rd64(data + 8))
    if w < 0:
        _os_raise("write", _errno())
        return -1
    return w


def pa_os_lseek(fd: int, pos: int, whence: int) -> int:
    r: int = rt.lseek(fd, pos, whence)
    if r < 0:
        _os_raise("lseek", _errno())
        return -1
    return r


def pa_os_dup(fd: int) -> int:
    nf: int = rt.dup(fd)
    if nf < 0:
        _os_raise("dup", _errno())
        return -1
    return nf


def pa_os_fdopen(fd: int, mode: int) -> int:
    empty: int = rt.str_new_c("", 0)
    return rt.pa_file_open(empty, fd, mode, -1, -1, 1)


def _stat_fill(path: int, follow: int) -> int:
    st: int = rt.malloc(144)
    rc: int = rt.stat(path, st) if follow != 0 else rt.lstat(path, st)
    if rc != 0:
        err = _errno()
        rt.free(st)
        _os_raise_path(path, err)
        return 0
    at_s = _rd64(st + 72)
    at_ns = at_s * 1000000000 + _rd64(st + 80)
    mt_s = _rd64(st + 88)
    mt_ns = mt_s * 1000000000 + _rd64(st + 96)
    ct_s = _rd64(st + 104)
    ct_ns = ct_s * 1000000000 + _rd64(st + 112)
    l: int = rt.pa_list_new(13, 0)
    rt.pa_list_append(l, _rd32u(st + 24), 0)
    rt.pa_list_append(l, _rd64(st + 8), 0)
    rt.pa_list_append(l, _rd64(st + 0), 0)
    rt.pa_list_append(l, _rd64(st + 16), 0)
    rt.pa_list_append(l, _rd32u(st + 28), 0)
    rt.pa_list_append(l, _rd32u(st + 32), 0)
    rt.pa_list_append(l, _rd64(st + 48), 0)
    rt.pa_list_append(l, at_s, 0)
    rt.pa_list_append(l, mt_s, 0)
    rt.pa_list_append(l, ct_s, 0)
    rt.pa_list_append(l, at_ns, 0)
    rt.pa_list_append(l, mt_ns, 0)
    rt.pa_list_append(l, ct_ns, 0)
    rt.free(st)
    return l


def pa_os_stat(path: int) -> int:
    return _stat_fill(_rd64(path + 24), 1)


def pa_os_lstat(path: int) -> int:
    return _stat_fill(_rd64(path + 24), 0)


def pa_os_disk_usage(path: int) -> int:
    st: int = rt.malloc(112)
    if rt.statvfs(_rd64(path + 24), st) != 0:
        err = _errno()
        rt.free(st)
        _os_raise("disk_usage", err)
        return 0
    fr = _rd64(st + 8)
    if fr == 0:
        fr = _rd64(st + 0)
    blocks = _rd64(st + 16)
    bfree = _rd64(st + 24)
    bavail = _rd64(st + 32)
    rt.free(st)
    out: int = rt.pa_list_new(3, 0)
    rt.pa_list_append(out, blocks * fr, 0)
    rt.pa_list_append(out, (blocks - bfree) * fr, 0)
    rt.pa_list_append(out, bavail * fr, 0)
    return out
