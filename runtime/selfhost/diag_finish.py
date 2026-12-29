# Pure allocation filter decisions for runtime/rt_diag.c.
def rt_diag_alloc_skip(size: int, min_size: int, kind: int, kind_filter: int) -> int:
    if size < min_size:
        return 1
    if kind_filter >= 0 and kind != kind_filter:
        return 1
    return 0
