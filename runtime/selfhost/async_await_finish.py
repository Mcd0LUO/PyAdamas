# Pure gather result ownership normalization for runtime/rt_async_await.c.
def rt_gather_result_kind(result_kind: int) -> int:
    if result_kind == 4:
        return 0
    if result_kind < 0 or result_kind > 2:
        return 2
    return result_kind
