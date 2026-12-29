# Pure suffix-view size decision for runtime/rt_core.c.
def rt_core_suffix_fits(alloc_size: int, hdr: int, slen: int, n: int) -> int:
    if alloc_size - hdr > 2 * n:
        return 0
    if slen > 2 * n:
        return 0
    return 1
