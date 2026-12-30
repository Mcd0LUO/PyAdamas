# Self-hosted async fd wait/poll module (Phase 6 Wave 1).
#
# Replaces bootstrap/runtime_selfhost_fd_finish.c.
# Linux x86_64 struct pollfd (8B): fd@0(i32), events@4(i16), revents@6(i16).
# POLLIN=1, POLLOUT=4, POLLERR=8, POLLNVAL=32.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _wr32(addr: int, v: int) -> None:
    p: ptr[i32] = addr
    p[0] = v


def _rd16(addr: int) -> int:
    p: ptr[i16] = addr
    v: int = p[0]
    return v


def _wr16(addr: int, v: int) -> None:
    p: ptr[i16] = addr
    p[0] = v


def pa_asyncio_wait_fd(fd: int, write: int) -> int:
    rt.loop_ensure()
    w: int = rt.await_new(6)
    _wr64(w + 152, fd)
    _wr64(w + 160, write)
    if fd < 0 or fd > 2147483647:
        _wr64(w + 16, 1)
        _wr64(w + 48, rt.exc_new("OSError", "invalid fd"))
    return w


def poll_fds(timeout_ms: int) -> int:
    lf: int = rt.loop_fds
    if lf == 0 or _rd64(lf + 0) == 0:
        return 0
    n = _rd64(lf + 0)
    pfds: int = rt.malloc(n * 8)
    mp: int = rt.malloc(n * 8)
    if pfds == 0 or mp == 0:
        rt.panic_c("out of memory")
    ld = _rd64(lf + 16)
    i = 0
    while i < n:
        w = _rd64(ld + i * 8)
        _wr32(pfds + i * 8 + 0, _rd64(w + 152))
        _wr16(pfds + i * 8 + 4, 4 if _rd64(w + 160) != 0 else 1)
        _wr16(pfds + i * 8 + 6, 0)
        _wr64(mp + i * 8, w)
        i += 1
    rc: int = rt.poll(pfds, n, timeout_ms)
    fired = 0
    if rc > 0:
        i = 0
        while i < n:
            rev = _rd16(pfds + i * 8 + 6)
            if rev == 0:
                i += 1
                continue
            target = _rd64(mp + i * 8)
            owned = 0
            j = 0
            while j < _rd64(lf + 0):
                if _rd64(_rd64(lf + 16) + j * 8) == target:
                    owned = rt.list_take_at(lf, j)
                    break
                j += 1
            if owned == 0:
                i += 1
                continue
            _wr64(owned + 16, 1)
            e = 0
            if (rev & 40) != 0:  # POLLERR | POLLNVAL
                e = rt.exc_new("OSError", "fd poll error")
            a = _rd64(owned + 56)
            _wr64(owned + 56, 0)
            if a != 0:
                rt.deliver_owned(a, owned, 0, e, 1)
            else:
                _wr64(owned + 32, 0)
                _wr64(owned + 48, e)
            rt.pa_rc_dec(owned)
            fired += 1
            i += 1
    rt.free(pfds)
    rt.free(mp)
    return fired
