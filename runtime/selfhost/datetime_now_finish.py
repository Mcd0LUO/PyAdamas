# Pure nanosecond-to-microsecond conversion for runtime/rt_datetime.c pa_datetime_now.
def rt_datetime_micro(nsec: int) -> int:
    return nsec // 1000
