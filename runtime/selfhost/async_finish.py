# Pure event-loop state and timeout decisions for runtime/rt_async.c.
def rt_async_loop_timeout(best: int, now: int) -> int:
    if best > now:
        return best - now
    return 0


def rt_async_run_state_ok(status: int) -> int:
    if status != 0:
        return 0
    return 1
