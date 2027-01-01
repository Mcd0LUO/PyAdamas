# Self-hosted OS system/process/environ module (Phase 5 Wave 2).
#
# Replaces bootstrap/runtime_selfhost_os_system_finish.c.
# Linux x86_64: _SC_NPROCESSORS_ONLN = 84, O_RDONLY = 0, EIO = 5.
# struct utsname (390B): sysname@0, nodename@65, release@130, version@195, machine@260.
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


def pa_os_cpu_count() -> int:
    n: int = rt.sysconf(84)
    return n if n > 0 else 1


def pa_os_getpid() -> int:
    r: int = rt.getpid()
    return r


def pa_os_getuid() -> int:
    r: int = rt.getuid()
    return r


def pa_os_geteuid() -> int:
    r: int = rt.geteuid()
    return r


def pa_os_getppid() -> int:
    r: int = rt.getppid()
    return r


def pa_os_umask(mask: int) -> int:
    r: int = rt.umask(mask)
    return r


def pa_os_urandom(n: int) -> int:
    if n < 0:
        rt.pa_raise_c("ValueError", "negative argument not allowed")
        return 0
    s: int = rt.str_alloc_raw(n)
    p = _rd64(s + 24)
    if n > 0:
        if rt.pa_host_is_windows() != 0:
            if rt.pa_host_urandom(p, n) != 0:
                rt.pa_rc_dec(s)
                _os_raise("urandom", 5)
                return 0
            return rt.str_seal_n(s, n)
        fd: int = rt.open_cstr("/dev/urandom", 0, 0)
        if fd < 0:
            _os_raise("urandom", _errno())
            rt.pa_rc_dec(s)
            return 0
        got = 0
        while got < n:
            r: int = rt.read(fd, p + got, n - got)
            if r <= 0:
                err = _errno()
                if err == 0:
                    err = 5  # EIO
                rt.close(fd)
                rt.pa_rc_dec(s)
                _os_raise("urandom", err)
                return 0
            got += r
        rt.close(fd)
    return rt.str_seal_n(s, n)


def pa_os_strerror(code: int) -> int:
    m: int = rt.strerror(code)
    if m == 0:
        return rt.str_new_c("Unknown error", 13)
    return rt.str_new_bytes(m, rt.strlen(m))


def pa_os_uname_field(which: int) -> int:
    u: int = rt.malloc(390)
    if rt.uname(u) != 0:
        err = _errno()
        rt.free(u)
        _os_raise("uname", err)
        return 0
    off = 0
    if which == 1:
        off = 65
    elif which == 2:
        off = 130
    elif which == 3:
        off = 195
    elif which != 0:
        off = 260
    s = u + off
    out: int = rt.str_new_bytes(s, rt.strlen(s))
    rt.free(u)
    return out


def pa_os_uname() -> int:
    return 0


def pa_os_system(cmd: int) -> int:
    r: int = rt.system(_rd64(cmd + 24))
    return r


def pa_os_getenv(name: int, defv: int) -> int:
    v: int = rt.getenv(_rd64(name + 24))
    if v == 0:
        if defv != 0:
            return rt.str_new_bytes(_rd64(defv + 24), _rd64(defv + 8))
        return 0
    return rt.str_new_bytes(v, rt.strlen(v))


def pa_os_environ_set(k: int, v: int) -> None:
    if k == 0 or v == 0 or _rd64(k + 8) <= 0:
        rt.pa_raise_c("ValueError", "empty environment variable name")
        return
    kd = _rd64(k + 24)
    kl = _rd64(k + 8)
    vd = _rd64(v + 24)
    vl = _rd64(v + 8)
    if rt.memchr(kd, 61, kl) != 0 or rt.strlen(kd) != kl or rt.strlen(vd) != vl:
        rt.pa_raise_c("ValueError", "illegal environment variable name or value")
        return
    if rt.setenv(kd, vd, 1) != 0:
        _os_raise("setenv", _errno())


def pa_os_environ_unset(k: int) -> None:
    if k == 0 or _rd64(k + 8) <= 0:
        rt.pa_raise_c("ValueError", "illegal environment variable name")
        return
    kd = _rd64(k + 24)
    kl = _rd64(k + 8)
    if rt.memchr(kd, 61, kl) != 0 or rt.strlen(kd) != kl:
        rt.pa_raise_c("ValueError", "illegal environment variable name")
        return
    if rt.getenv(kd) == 0:
        rt.pa_raise_c_ptr("KeyError", kd)
        return
    if rt.unsetenv(kd) != 0:
        _os_raise("unsetenv", _errno())


def pa_os_environ_get_req(k: int) -> int:
    if k == 0 or _rd64(k + 8) <= 0:
        rt.pa_raise_c("KeyError", "")
        return 0
    kd = _rd64(k + 24)
    v: int = rt.getenv(kd)
    if v == 0:
        rt.pa_raise_c_ptr("KeyError", kd)
        return 0
    return rt.str_new_bytes(v, rt.strlen(v))


def pa_os_environ_pop(k: int, has_def: int, defv: int) -> int:
    if k == 0 or _rd64(k + 8) <= 0:
        rt.pa_raise_c("KeyError", "")
        return 0
    cur = pa_os_getenv(k, 0)
    if cur == 0:
        if has_def != 0:
            return defv
        rt.pa_raise_c_ptr("KeyError", _rd64(k + 24))
        return 0
    if has_def != 0:
        rt.pa_rc_dec(defv)
    _gc_pin(cur)
    pa_os_environ_unset(k)
    _gc_unpin(cur)
    return cur


def pa_os_environ_update_dict(d: int) -> None:
    if d == 0:
        return
    n = _rd64(d + 0)
    i = 0
    while i < n:
        k: int = rt.pa_dict_key_at(d, i)
        v: int = rt.pa_dict_val_at(d, i)
        pa_os_environ_set(k, v)
        i += 1


def pa_os_environ() -> int:
    out: int = rt.pa_dict_new(1, 1, 1, -1, -1)
    _gc_pin(out)
    envp: int = rt.environ
    while envp != 0:
        entry = _rd64(envp)
        if entry == 0:
            break
        eq: int = rt.strchr(entry, 61)
        if eq != 0 and eq != entry:
            k: int = rt.str_new_bytes(entry, eq - entry)
            _gc_pin(k)
            val_p = eq + 1
            v: int = rt.str_new_bytes(val_p, rt.strlen(val_p))
            _gc_pin(v)
            rt.pa_dict_set(out, k, v)
            _gc_unpin(v)
            _gc_unpin(k)
        envp += 8
    _gc_unpin(out)
    return out
