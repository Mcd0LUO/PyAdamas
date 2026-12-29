# Pure leaf kernels for runtime/rt_slice.c range/bytes/slice helpers.
def rt_range_minmax(start: int, step: int, n: int, want_max: int) -> int:
    last = start + (n - 1) * step
    if want_max:
        if step > 0:
            return last
        return start
    if step > 0:
        return start
    return last


def rt_range_fill_words(start: int, step: int, n: int, out: ptr[int], cap: int) -> int:
    if n > cap:
        n = cap
    cur = start
    i = 0
    while i < n:
        out[i] = cur
        cur += step
        i += 1
    return n


def rt_bytes_unpack(src: ptr[u8], n: int, out: ptr[int], cap: int) -> int:
    if n > cap:
        n = cap
    i = 0
    while i < n:
        v: int = src[i]
        out[i] = v
        i += 1
    return n


# Returns -1 on success, or the index of the first out-of-range byte value.
def rt_bytes_pack(src: ptr[int], n: int, out: ptr[u8], cap: int) -> int:
    if n > cap:
        n = cap
    i = 0
    while i < n:
        v = src[i]
        if v < 0 or v > 255:
            return i
        out[i] = v & 255
        i += 1
    return -1


def rt_range_eq_seq(a_start: int, a_step: int, a_len: int,
                    b_start: int, b_step: int, b_len: int) -> int:
    if a_len != b_len:
        return 0
    if a_len == 0:
        return 1
    if a_start != b_start:
        return 0
    if a_len == 1:
        return 1
    if a_step == b_step:
        return 1
    return 0


def rt_bytes_zero_fill(out: ptr[u8], cap: int) -> int:
    i = 0
    while i < cap:
        out[i] = 0
        i += 1
    return cap
