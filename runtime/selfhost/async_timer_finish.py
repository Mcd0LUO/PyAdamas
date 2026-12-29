# Pure timer delay and timeout state decisions for runtime/rt_async_timer.c.
def rt_timer_secs_positive(secs: float) -> int:
    if secs > 0.0:
        return 1
    return 0


def rt_timer_ms_overflow(v: float) -> int:
    if v > 9000000000000000.0:
        return 1
    return 0


def rt_timeout_enter_action(has_timer: int, has_coro: int) -> int:
    if has_timer != 0:
        return 1
    if has_coro == 0:
        return 2
    return 0
