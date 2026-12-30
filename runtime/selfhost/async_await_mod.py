# Self-hosted async awaitable/gather lifecycle module (Phase 6 Wave 1).
#
# Replaces bootstrap/runtime_selfhost_async_await_finish.c.
# PyAdamasAwait (200B): magic@0, kind@8, done@16, starting@24, result@32,
#   result_kind@40, exc@48, waiter@56, deadline_ms@64, remaining@72, task_coro@80,
#   cancelled@88, driver_gen@96, driver_sent@104, driver_close@112, driver_throw@120,
#   driver_await_result@128, driver_default@136, pending@144, fd@152, write@160,
#   waiters@168, results@176, children@184, callbacks@192.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def _rd32u(addr: int) -> int:
    p: ptr[i32] = addr
    v: int = p[0]
    return v & 0xFFFFFFFF


def _rd8(addr: int) -> int:
    p: ptr[u8] = addr
    v: int = p[0]
    return v


def _gc_pin(p: int) -> None:
    if p != 0:
        rt.pa_rc_inc(p)
        rt.pa_rc_temp(p)


def _gc_unpin(p: int) -> None:
    if p != 0:
        rt.pa_rc_temp_take(p)
        rt.pa_rc_dec(p)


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


def frame_is_coro(p: int) -> int:
    if p == 0:
        return 0
    h = p - 32
    if rt.rc_index_has(h) == 0:
        return 0
    if _rd8(h + 24) != 13 or _rd32u(h + 20) < 80:
        return 0
    return 1 if _rd64(p + 48) == 0x434F524F00000001 else 0


def frame_is_agen(p: int) -> int:
    if p == 0:
        return 0
    h = p - 32
    if rt.rc_index_has(h) == 0:
        return 0
    if _rd8(h + 24) != 13 or _rd32u(h + 20) < 80:
        return 0
    return 1 if _rd64(p + 48) == 0x4147454E00000001 else 0


def is_await_obj(p: int) -> int:
    if p == 0:
        return 0
    h = p - 32
    if rt.rc_index_has(h) == 0:
        return 0
    if _rd8(h + 24) != 19 or _rd32u(h + 20) < 200:
        return 0
    return 1 if _rd64(p + 0) == 0x4157414954000001 else 0


def await_destroy(p: int) -> None:
    if _rd64(p + 40) != 0:
        rt.pa_rc_dec_unknown(_rd64(p + 32))
    if _rd64(p + 48) != 0:
        rt.exc_free(_rd64(p + 48))
    if _rd64(p + 56) != 0:
        rt.pa_rc_dec(_rd64(p + 56))
    if _rd64(p + 80) != 0:
        rt.pa_rc_dec(_rd64(p + 80))
    if _rd64(p + 96) != 0:
        rt.pa_rc_dec(_rd64(p + 96))
    if _rd64(p + 104) != 0:
        rt.pa_rc_dec_unknown(_rd64(p + 104))
    if _rd64(p + 120) != 0:
        rt.exc_free(_rd64(p + 120))
    if _rd64(p + 168) != 0:
        rt.pa_rc_dec(_rd64(p + 168))
    if _rd64(p + 176) != 0:
        rt.pa_rc_dec(_rd64(p + 176))
    if _rd64(p + 184) != 0:
        rt.pa_rc_dec(_rd64(p + 184))
    if _rd64(p + 192) != 0:
        rt.pa_rc_dec(_rd64(p + 192))


def await_gc_release(p: int) -> None:
    if _rd64(p + 40) != 0 and _is_heap_val(_rd64(p + 32)) != 0:
        rt.pa_gc_unref_child(_rd64(p + 32))
    if _rd64(p + 56) != 0:
        rt.pa_gc_unref_child(_rd64(p + 56))
    if _rd64(p + 80) != 0:
        rt.pa_gc_unref_child(_rd64(p + 80))
    if _rd64(p + 96) != 0:
        rt.pa_gc_unref_child(_rd64(p + 96))
    if _rd64(p + 104) != 0 and _is_heap_val(_rd64(p + 104)) != 0:
        rt.pa_gc_unref_child(_rd64(p + 104))
    if _rd64(p + 168) != 0:
        rt.pa_gc_unref_child(_rd64(p + 168))
    if _rd64(p + 176) != 0:
        rt.pa_gc_unref_child(_rd64(p + 176))
    if _rd64(p + 184) != 0:
        rt.pa_gc_unref_child(_rd64(p + 184))
    if _rd64(p + 192) != 0:
        rt.pa_gc_unref_child(_rd64(p + 192))


def free_attached_exception(payload: int, size: int) -> None:
    if payload == 0 or size < 8:
        return
    m = _rd64(payload)
    if m == 0x4558435600000001 and size >= 72:  # PYADAMAS_EXCVAL_MAGIC
        if _rd64(payload + 8) != 0:
            rt.free(_rd64(payload + 8))
            _wr64(payload + 8, 0)
        if _rd64(payload + 16) != 0:
            rt.free(_rd64(payload + 16))
            _wr64(payload + 16, 0)
        rt.pa_trace_free(_rd64(payload + 56))
        rt.pa_trace_free(_rd64(payload + 64))
        return
    if m == 0x4157414954000001 and size >= 200:
        if _rd64(payload + 120) != 0:
            rt.exc_free(_rd64(payload + 120))
            _wr64(payload + 120, 0)
        if _rd64(payload + 48) != 0:
            rt.exc_free(_rd64(payload + 48))
            _wr64(payload + 48, 0)
        return
    if size >= 80:
        k = _rd64(payload + 48)
        if k == 0x434F524F00000001 or k == 0x4147454E00000001:
            if _rd64(payload + 64) != 0:
                rt.exc_free(_rd64(payload + 64))
                _wr64(payload + 64, 0)


def await_new(kind: int) -> int:
    w: int = rt.rc_alloc(200, 0, 0, 19)
    rt.memset(w, 0, 200)
    _wr64(w + 0, 0x4157414954000001)
    _wr64(w + 8, kind)
    _wr64(w + 40, 1)
    return w


def pa_asyncio_gather(coros: int, result_kind: int) -> int:
    rt.loop_ensure()
    w = await_new(2)
    _gc_pin(w)
    n = _rd64(coros + 0) if coros != 0 else 0
    ch: int = rt.pa_list_new(n, 1)
    _wr64(w + 184, ch)
    rk = 0 if result_kind == 4 else result_kind
    rs: int = rt.pa_list_new(n, rk)
    _wr64(w + 176, rs)
    if coros != 0:
        cd = _rd64(coros + 16)
        i = 0
        while i < n:
            v = _rd64(cd + i * 8)
            rt.pa_rc_inc(v)
            rt.pa_list_append(ch, v, 2)
            rt.pa_list_append(rs, 0, 2)
            i += 1
    _wr64(w + 72, n)
    _gc_unpin(w)
    return w


def finish_gather(g: int) -> None:
    if _rd64(g + 16) != 0:
        return
    _wr64(g + 16, 1)
    owned: int = rt.pending_take(g)
    a = _rd64(g + 56)
    _wr64(g + 56, 0)
    e = _rd64(g + 48)
    if e != 0:
        _wr64(g + 48, 0)
        if a != 0:
            rt.deliver_owned(a, g, 0, e, 1)
        else:
            rt.exc_free(e)
    else:
        r = _rd64(g + 176)
        _wr64(g + 176, 0)
        if a != 0:
            rt.deliver_owned(a, g, r, 0, 1)
        else:
            _wr64(g + 32, r)
    if owned != 0:
        rt.pa_rc_dec(owned)


def gather_child_fail(g: int, e: int) -> None:
    if _rd64(g + 48) == 0:
        _wr64(g + 48, e)
    else:
        rt.exc_free(e)
    rem = _rd64(g + 72)
    if rem > 0:
        _wr64(g + 72, rem - 1)


def start_gather(w: int, waiter: int) -> None:
    _wr64(w + 56, waiter)
    rt.pa_rc_inc(waiter)
    rt.pa_list_append(rt.loop_pending, w, 2)
    _wr64(w + 24, 1)
    ch = _rd64(w + 184)
    n = _rd64(ch + 0)
    cd = _rd64(ch + 16)
    i = 0
    while i < n:
        child = _rd64(cd + i * 8)
        if frame_is_coro(child) != 0:
            if _rd64(child + 8) != 0:
                gather_child_fail(w, rt.exc_new("RuntimeError", "coroutine was already awaited"))
            else:
                _wr64(child + 56, w)
                rt.pa_rc_inc(w)
                _wr64(child + 8, 4)
                rt.pa_rc_inc(child)
                rt.ready_push(child)
        elif is_await_obj(child) != 0:
            rt.pa_rc_inc(child)
            _gc_pin(child)
            rt.start_awaitable(child, w)
            _gc_unpin(child)
        else:
            gather_child_fail(w, rt.exc_new("TypeError", "gather() argument is not awaitable"))
        i += 1
    _wr64(w + 24, 0)
    if _rd64(w + 16) == 0 and (_rd64(w + 72) <= 0 or _rd64(w + 48) != 0):
        finish_gather(w)
