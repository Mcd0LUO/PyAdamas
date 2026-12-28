# Pure word-array kernels for list copy, repeat, slice bounds/copy, and shift.
# Ownership, RC, GC barriers, and kind-2 bitmap invalidation stay in the C bridge.
def rt_copy_words(src: ptr[int], n: int, out: ptr[int], capacity: int) -> int:
    if n < 0 or capacity < n:
        return -1
    i = 0
    while i < n:
        out[i] = src[i]
        i += 1
    return n


def rt_repeat_words(src: ptr[int], length: int, count: int,
                    out: ptr[int], capacity: int) -> int:
    if length < 0 or count < 0 or capacity < 0:
        return -1
    if length == 0 or count == 0:
        return 0
    if length > capacity // count:
        return -1
    pos = 0
    rep = 0
    while rep < count:
        i = 0
        while i < length:
            out[pos] = src[i]
            pos += 1
            i += 1
        rep += 1
    return pos


# Fill data[length .. length * count) from data[0 .. length) in place.
def rt_repeat_inplace_words(data: ptr[int], length: int, count: int) -> int:
    if length <= 0 or count <= 1:
        return 0
    total = length * count
    rep = 1
    while rep < count:
        base = rep * length
        i = 0
        while i < length:
            data[base + i] = data[i]
            i += 1
        rep += 1
    return total


# Normalize slice bounds using INT64_MIN sentinel for omitted arguments.
# Writes [lo, hi, step, count]; returns -2 for step == 0, -1 for short capacity.
def rt_slice_bounds(length: int, start: int, stop: int, step: int,
                    out: ptr[int], capacity: int) -> int:
    if capacity < 4:
        return -1
    sentinel = -9223372036854775807 - 1
    has_start = start != sentinel
    has_stop = stop != sentinel
    st = 1 if step == sentinel else step
    if st == 0:
        return -2
    lo = start
    hi = stop
    if st > 0:
        if not has_start:
            lo = 0
        else:
            if lo < 0:
                lo += length
            if lo < 0:
                lo = 0
            if lo > length:
                lo = length
        if not has_stop:
            hi = length
        else:
            if hi < 0:
                hi += length
            if hi < 0:
                hi = 0
            if hi > length:
                hi = length
        count = 0 if lo >= hi else (hi - lo + st - 1) // st
    else:
        if not has_start:
            lo = length - 1
        else:
            if lo < 0:
                lo += length
            if lo < -1:
                lo = -1
            if lo >= length:
                lo = length - 1
        if not has_stop:
            hi = -1
        else:
            if hi < 0:
                hi += length
            if hi < -1:
                hi = -1
            if hi >= length:
                hi = length - 1
        neg_st = 0 - st
        count = 0 if lo <= hi else (lo - hi + neg_st - 1) // neg_st
    out[0] = lo
    out[1] = hi
    out[2] = st
    out[3] = count
    return 4


def rt_slice_copy_words(src: ptr[int], lo: int, hi: int, st: int,
                        out: ptr[int], capacity: int) -> int:
    if st == 0 or capacity < 0:
        return -1
    pos = 0
    i = lo
    if st > 0:
        while i < hi:
            if pos >= capacity:
                return -1
            out[pos] = src[i]
            pos += 1
            i += st
    else:
        while i > hi:
            if pos >= capacity:
                return -1
            out[pos] = src[i]
            pos += 1
            i += st
    return pos


# Shift data[idx .. length) right by one slot into data[idx + 1 .. length + 1).
def rt_shift_right_words(data: ptr[int], length: int, idx: int) -> int:
    if idx < 0 or idx > length:
        return -1
    pos = length
    while pos > idx:
        data[pos] = data[pos - 1]
        pos -= 1
    return length - idx


# Shift data[idx + 1 .. length) left by one slot into data[idx .. length - 1).
def rt_shift_left_words(data: ptr[int], length: int, idx: int) -> int:
    if idx < 0 or idx >= length:
        return -1
    pos = idx
    last = length - 1
    while pos < last:
        data[pos] = data[pos + 1]
        pos += 1
    return last - idx
