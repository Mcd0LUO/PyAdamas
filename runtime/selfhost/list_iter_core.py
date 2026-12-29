# Pure sizing and element-kind kernels for runtime/rt_list_iter.c.
def rt_zip_min_len(lens: ptr[int], k: int) -> int:
    if k <= 0:
        return 0
    n = lens[0]
    i = 1
    while i < k:
        v = lens[i]
        if v < n:
            n = v
        i += 1
    if n < 0:
        return 0
    return n


def rt_zip_pair_kind(oa: int, ob: int) -> int:
    if oa == 1 and ob == 1:
        return 1
    if oa == 0 and ob == 0:
        return 0
    return 2


def rt_zip_all_kind(owns: ptr[int], k: int) -> int:
    all_heap = 1
    all_scalar = 1
    j = 0
    while j < k:
        if owns[j] == 1:
            all_scalar = 0
        else:
            all_heap = 0
        j += 1
    if all_heap:
        return 1
    if all_scalar:
        return 0
    return 2


def rt_enum_pair_kind(sk: int) -> int:
    if sk == 0 or sk == 4:
        return 0
    return 2
