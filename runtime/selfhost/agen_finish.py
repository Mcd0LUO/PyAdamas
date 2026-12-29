# Pure awaitable validation and default flag decisions for runtime/rt_agen.c.
def rt_agen_await_kind(ok: int) -> int:
    if ok == 0:
        return 0
    return 4


def rt_agen_default_flag(box: int) -> int:
    return 1 + box
