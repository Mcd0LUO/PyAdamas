# Pure ring-buffer lookup/search kernels closing runtime/rt_deque.c (21/21).
def rt_dq_norm_idx(length: int, i: int) -> int:
    if i < 0:
        i += length
    if i < 0 or i >= length:
        return -1
    return i


def rt_dq_ring_slot(head: int, cap: int, i: int) -> int:
    return (head + i) & (cap - 1)


def rt_dq_count_i64(data: ptr[int], head: int, cap: int, length: int, target: int) -> int:
    mask = cap - 1
    total = 0
    i = 0
    while i < length:
        if data[(head + i) & mask] == target:
            total += 1
        i += 1
    return total


def rt_dq_index_i64(data: ptr[int], head: int, cap: int, length: int, target: int) -> int:
    mask = cap - 1
    i = 0
    while i < length:
        if data[(head + i) & mask] == target:
            return i
        i += 1
    return -1
