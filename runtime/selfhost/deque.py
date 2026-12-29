# Pure ring-buffer kernels for collections.deque (runtime/rt_deque.c).
# Caller guarantees power-of-two cap > 0 and valid bounds.
def rt_dq_grow_copy(src: ptr[int], head: int, cap: int, length: int,
                    dst: ptr[int], out_cap: int) -> int:
    if length < 0 or out_cap < length or cap <= 0:
        return -1
    mask = cap - 1
    i = 0
    while i < length:
        dst[i] = src[(head + i) & mask]
        i += 1
    return length


def rt_dq_rotate_step(data: ptr[int], cap: int, head: int, length: int, n: int) -> int:
    if length < 2 or cap <= 0:
        return head
    mask = cap - 1
    r = n % length
    if r < 0:
        r += length
    if r == 0:
        return head
    if length == cap:
        return (head - r) & mask
    left = length - r
    if r <= left:
        i = 0
        while i < r:
            tail_idx = (head + length - 1) & mask
            v = data[tail_idx]
            head = (head - 1) & mask
            data[head] = v
            i += 1
    else:
        i = 0
        while i < left:
            v = data[head]
            dst_idx = (head + length) & mask
            head = (head + 1) & mask
            data[dst_idx] = v
            i += 1
    return head


def rt_dq_reverse(data: ptr[int], cap: int, head: int, length: int) -> int:
    if length < 2 or cap <= 0:
        return length
    mask = cap - 1
    i = 0
    j = length - 1
    while i < j:
        ai = (head + i) & mask
        aj = (head + j) & mask
        t = data[ai]
        data[ai] = data[aj]
        data[aj] = t
        i += 1
        j -= 1
    return length


def rt_dq_shift_insert(data: ptr[int], cap: int, head: int, length: int,
                       pos: int, val: int) -> int:
    if cap <= 0 or length < 0 or length >= cap or pos < 0 or pos > length:
        return -1
    mask = cap - 1
    j = length
    while j > pos:
        data[(head + j) & mask] = data[(head + j - 1) & mask]
        j -= 1
    data[(head + pos) & mask] = val
    return length + 1


def rt_dq_shift_remove(data: ptr[int], cap: int, head: int, length: int, pos: int) -> int:
    if cap <= 0 or length <= 0 or pos < 0 or pos >= length:
        return -1
    mask = cap - 1
    j = pos
    while j + 1 < length:
        data[(head + j) & mask] = data[(head + j + 1) & mask]
        j += 1
    return length - 1
