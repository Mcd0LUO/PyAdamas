# Pure weakref match and shared-reuse decisions for runtime/rt_core_weakref.c.
def rt_weakref_matches(target: int, payload: int, rc: int) -> int:
    if target == payload and rc > 0:
        return 1
    return 0


def rt_weakref_reuse_ok(shared: int, payload: int) -> int:
    if shared != 0 and payload != 0:
        return 1
    return 0
