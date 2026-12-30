# Self-hosted __del__ dispatch module (Phase 7 Wave 1).
#
# Replaces bootstrap/runtime_selfhost_del_finish.c.
# .bss globals: pa_in_user_del (8B, exported), pa_has_del_classes (8B, exported weak).
cimport rt_abi as rt


def _rd32(addr: int) -> int:
    p: ptr[i32] = addr
    v: int = p[0]
    return v


def _wr32(addr: int, v: int) -> None:
    p: ptr[i32] = addr
    p[0] = v


def pa_instance_call_del(p: int) -> None:
    if p == 0:
        return
    in_del: int = rt.pa_sh_in_user_del_ptr
    if _rd32(in_del) != 0:
        return
    fn: int = rt.pa_instance_dunder_fn(p, 3)
    if fn == 0:
        return
    _wr32(in_del, 1)
    rt.pa_call_fn1(fn, p)
    _wr32(in_del, 0)
