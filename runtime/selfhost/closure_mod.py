# Self-hosted closure allocation and lifecycle module (Phase 7 Wave 1).
#
# Replaces bootstrap/runtime_selfhost_closure_finish.c.
cimport rt_abi as rt


def _rd64(addr: int) -> int:
    p: ptr[int] = addr
    return p[0]


def _wr64(addr: int, v: int) -> None:
    p: ptr[int] = addr
    p[0] = v


def closure_destroy(p: int) -> None:
    n = _rd64(p + 8)
    i = 0
    while i < n:
        rt.pa_rc_dec(_rd64(p + 16 + i * 8))
        i += 1


def closure_gc_release(p: int) -> None:
    n = _rd64(p + 8)
    i = 0
    while i < n:
        rt.pa_gc_unref_child(_rd64(p + 16 + i * 8))
        i += 1


def pa_closure_new(code: int, n_caps: int) -> int:
    if n_caps < 0:
        rt.panic_c("negative closure capture count")
    sz = (2 + n_caps) * 8
    p: int = rt.rc_alloc(sz, 0, 0, 3)
    _wr64(p + 0, code)
    _wr64(p + 8, n_caps)
    return p
