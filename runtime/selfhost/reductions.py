# Borrowed list words and double storage; no object access or allocation.
def rt_sum_i64(data: ptr[int], n: int, start: int) -> int:
    total = start
    i = 0
    while i < n:
        total += data[i]
        i += 1
    return total


# Neumaier compensated summation matching CPython 3.12+ float sum().
def rt_sum_f64(data: ptr[float], n: int, start: float) -> float:
    f = start
    c = 0.0
    i = 0
    while i < n:
        x = data[i]
        t = f + x
        if (f if f >= 0.0 else -f) >= (x if x >= 0.0 else -x):
            c += (f - t) + x
        else:
            c += (x - t) + f
        f = t
        i += 1
    # Infinity can make the compensation NaN; do not poison the sum.
    if c != 0.0 and c <= 1.7976931348623157e308 and c >= -1.7976931348623157e308:
        return f + c
    return f


def rt_min_i64(data: ptr[int], n: int) -> int:
    if n <= 0:
        return 0
    best = data[0]
    i = 1
    while i < n:
        v = data[i]
        if v < best:
            best = v
        i += 1
    return best


def rt_max_i64(data: ptr[int], n: int) -> int:
    if n <= 0:
        return 0
    best = data[0]
    i = 1
    while i < n:
        v = data[i]
        if v > best:
            best = v
        i += 1
    return best


# Swap a borrowed list span in place; spans of zero or one word are unchanged.
def rt_reverse_inplace(data: ptr[int], n: int) -> int:
    i = 0
    j = n - 1
    while i < j:
        t = data[i]
        data[i] = data[j]
        data[j] = t
        i += 1
        j -= 1
    return n


def rt_range_sum_f64(start: int, step: int, length: int, initial: float) -> float:
    total = initial
    i = 0
    while i < length:
        total += start + i * step
        i += 1
    return total
