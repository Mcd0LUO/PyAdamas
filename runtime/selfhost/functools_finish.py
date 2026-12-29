# Pure start/error decisions for runtime/rt_functools.c reduce wrappers.
def rt_reduce_start(has_init: int, length: int) -> int:
    if length <= 0:
        if has_init != 0:
            return 0
        return -1
    if has_init != 0:
        return 0
    return 1
