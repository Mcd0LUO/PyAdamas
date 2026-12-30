# Self-hosted async sleep, wait_for, and Timeout module (Phase 6 Wave 1).
#
# Replaces bootstrap/runtime_selfhost_async_timer_finish.c.
# PyAdamasTimeout (24B): timer@0, expired@8, secs@16(f64).
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _rd_f64(addr: int) -> float:
    p: ptr[float] = addr
    return p[0]


def _wr_f64(addr: int, v: float) -> None:
    p: ptr[float] = addr
    p[0] = v


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


def _timer_ms(secs: float) -> int:
    if secs > 0.0:
        v = secs * 1000.0
        if v >= 9.0e15:
            return 9000000000000000
        return int(v + 0.5)
    return 0


def _timeout_detach(to: int) -> None:
    t = _rd64(to + 0)
    if t == 0:
        return
    _wr64(to + 0, 0)
    lt: int = rt.loop_timers
    if lt != 0:
        n = _rd64(lt + 0)
        d = _rd64(lt + 16)
        i = 0
        while i < n:
            if _rd64(d + i * 8) == t:
                rt.list_take_at(lt, i)
                rt.pa_rc_dec(t)
                break
            i += 1
    rt.pa_rc_dec(t)


def _timeout_fire(t: int) -> None:
    to = _rd64(t + 72)
    target = _rd64(t + 96)
    if to != 0:
        _wr64(to + 8, 1)
        _wr64(to + 0, 0)
    if target != 0:
        rt.cancel_suspended(target, rt.exc_new("TimeoutError", ""))
    rt.pa_rc_dec(t)
    rt.pa_rc_dec(t)


def _wait_for_timeout(w: int) -> None:
    if _rd64(w + 16) == 0 and _rd64(w + 88) == 0:
        _wr64(w + 88, 1)
        ch = _rd64(w + 184)
        if ch != 0 and _rd64(ch + 0) > 0:
            t = _rd64(_rd64(ch + 16))
            rt.pa_rc_inc(t)
            rt.cancel_chain(t)
            rt.pa_rc_dec(t)
    rt.pa_rc_dec(w)


def _fire_one_timer(w: int) -> None:
    k = _rd64(w + 8)
    if k == 8:
        _wait_for_timeout(w)
        return
    if k == 9:
        _timeout_fire(w)
        return
    _wr64(w + 16, 1)
    a = _rd64(w + 56)
    _wr64(w + 56, 0)
    if a != 0:
        rt.deliver_owned(a, w, 0, 0, 1)
    rt.pa_rc_dec(w)


def now_ms() -> int:
    ts: int = rt.malloc(16)
    rc: int = rt.clock_gettime(1, ts)
    if rc != 0:
        rt.free(ts)
        return 0
    ms = _rd64(ts) * 1000 + _rd64(ts + 8) // 1000000
    rt.free(ts)
    return ms


def timeout_destroy(p: int) -> None:
    _timeout_detach(p)


def fire_due_timers(now: int) -> int:
    lt: int = rt.loop_timers
    if lt == 0 or _rd64(lt + 0) == 0:
        return 0
    n = _rd64(lt + 0)
    d = _rd64(lt + 16)
    due = 0
    i = 0
    while i < n:
        if _rd64(_rd64(d + i * 8) + 64) <= now:
            due += 1
        i += 1
    if due == 0:
        return 0
    fired = 0
    i = 0
    while i < _rd64(lt + 0):
        w = _rd64(_rd64(lt + 16) + i * 8)
        if _rd64(w + 64) <= now:
            rt.list_take_at(lt, i)
            _fire_one_timer(w)
            fired = 1
        else:
            i += 1
    return fired


def earliest_deadline() -> int:
    lt: int = rt.loop_timers
    best = 0
    n = _rd64(lt + 0)
    d = _rd64(lt + 16)
    i = 0
    while i < n:
        dl = _rd64(_rd64(d + i * 8) + 64)
        if i == 0 or dl < best:
            best = dl
        i += 1
    return best


def pa_timeout_new(secs: float) -> int:
    rt.loop_ensure()
    to: int = rt.rc_alloc(24, 0, 0, 20)
    _wr64(to + 0, 0)
    _wr64(to + 8, 0)
    _wr_f64(to + 16, secs)
    return to


def pa_timeout_enter(tp: int) -> None:
    if tp == 0:
        rt.pa_raise_c("TypeError", "__aenter__() expects a Timeout")
        return
    if _rd64(tp + 0) != 0:
        rt.pa_raise_c("RuntimeError", "timeout is already active")
        return
    ac: int = rt.loop_active_coro
    if ac == 0:
        rt.pa_raise_c("RuntimeError", "timeout() must be used inside a coroutine")
        return
    t: int = rt.await_new(9)
    _wr64(t + 72, tp)
    _wr64(t + 96, ac)
    rt.pa_rc_inc(ac)
    _wr64(t + 64, now_ms() + _timer_ms(_rd_f64(tp + 16)))
    rt.pa_rc_inc(t)
    rt.pa_list_append(rt.loop_timers, t, 2)
    _wr64(tp + 0, t)


def pa_timeout_exit(tp: int) -> int:
    if tp == 0:
        return 0
    expired = _rd64(tp + 8)
    _timeout_detach(tp)
    return expired


def pa_timeout_expired(tp: int) -> int:
    if tp == 0:
        return 0
    return _rd64(tp + 8)


def pa_asyncio_wait_for(aw: int, secs: float) -> int:
    rt.loop_ensure()
    if rt.frame_is_coro(aw) == 0 and rt.is_await_obj(aw) == 0:
        rt.pa_raise_c("TypeError", "asyncio.wait_for() expects an awaitable")
        return 0
    w: int = rt.await_new(8)
    _gc_pin(w)
    ch: int = rt.pa_list_new(1, 1)
    _wr64(w + 184, ch)
    _wr64(w + 64, now_ms() + _timer_ms(secs))
    t: int = rt.pa_asyncio_create_task(aw, 2)
    rt.pa_list_append(ch, t, 2)
    _gc_unpin(w)
    return w


def pa_asyncio_sleep(secs: float) -> int:
    rt.loop_ensure()
    w: int = rt.await_new(1)
    _wr64(w + 64, now_ms() + _timer_ms(secs))
    return w
