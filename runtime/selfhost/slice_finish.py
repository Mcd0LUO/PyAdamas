# Pure leaf kernels closing runtime/rt_slice.c (31/31 exports).
def rt_range_calc_len(start: int, stop: int, step: int) -> int:
    if step == 0:
        return -1
    if step > 0:
        if stop > start:
            return (stop - start - 1) // step + 1
        return 0
    if stop < start:
        return (start - stop - 1) // (-step) + 1
    return 0


def rt_slice_del_hit(i: int, lo: int, hi: int, st: int) -> int:
    if st > 0:
        if i >= lo and i < hi and ((i - lo) % st) == 0:
            return 1
        return 0
    if i <= lo and i > hi and ((lo - i) % (-st)) == 0:
        return 1
    return 0


def rt_slice_del_compact_words(data: ptr[int], n: int, lo: int, hi: int, st: int) -> int:
    w = 0
    i = 0
    while i < n:
        hit = 0
        if st > 0:
            if i >= lo and i < hi and ((i - lo) % st) == 0:
                hit = 1
        else:
            if i <= lo and i > hi and ((lo - i) % (-st)) == 0:
                hit = 1
        if hit == 0:
            if w != i:
                data[w] = data[i]
            w += 1
        i += 1
    return w


def rt_slice_shift_words(data: ptr[int], src_off: int, dst_off: int, count: int) -> int:
    if count <= 0 or src_off == dst_off:
        return count
    if dst_off > src_off:
        i = count - 1
        while i >= 0:
            data[dst_off + i] = data[src_off + i]
            i -= 1
    else:
        i = 0
        while i < count:
            data[dst_off + i] = data[src_off + i]
            i += 1
    return count
