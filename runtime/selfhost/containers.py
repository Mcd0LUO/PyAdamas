# Borrowed word arrays and range fields. No object access or allocation.
def rt_contains_i64(data: ptr[int], n: int, value: int) -> int:
    i = 0
    while i < n:
        if data[i] == value:
            return 1
        i += 1
    return 0


# Compare IEEE binary64 values from raw words: NaN never matches and signed zeros are equal.
def rt_contains_f64(data: ptr[int], n: int, value: int) -> int:
    sign = 9223372036854775807
    inf = 9218868437227405312
    magnitude = value & sign
    if magnitude > inf:
        return 0
    i = 0
    if magnitude == 0:
        while i < n:
            if (data[i] & sign) == 0:
                return 1
            i += 1
        return 0
    while i < n:
        if data[i] == value:
            return 1
        i += 1
    return 0


# Follow pa_list_index normalization for int lists; a miss returns -1 for the C fallback.
def rt_list_index(data: ptr[int], n: int, value: int, start: int, stop: int) -> int:
    begin = start
    end = stop
    if begin < 0:
        begin += n
    if begin < 0:
        begin = 0
    if end < 0:
        end += n
    if end > n:
        end = n
    i = begin
    while i < end:
        if data[i] == value:
            return i
        i += 1
    return -1


def rt_list_count(data: ptr[int], n: int, value: int) -> int:
    total = 0
    i = 0
    while i < n:
        if data[i] == value:
            total += 1
        i += 1
    return total


# Fill a fresh list buffer backwards; capacity must cover every word.
def rt_reverse_words(src: ptr[int], n: int, out: ptr[int], capacity: int) -> int:
    if n < 0 or capacity < n:
        return -1
    i = 0
    while i < n:
        out[i] = src[n - 1 - i]
        i += 1
    return n


def rt_range_contains(start: int, stop: int, step: int, length: int, value: int) -> int:
    if length == 0:
        return 0
    if step > 0:
        if value < start or value >= stop:
            return 0
    else:
        if value > start or value <= stop:
            return 0
    return 1 if (value - start) % step == 0 else 0


def rt_range_sum(start: int, step: int, length: int, initial: int) -> int:
    total = initial
    i = 0
    while i < length:
        total += start + i * step
        i += 1
    return total


def rt_range_any(start: int, step: int, length: int) -> int:
    i = 0
    while i < length:
        if start + i * step != 0:
            return 1
        i += 1
    return 0


def rt_range_all(start: int, step: int, length: int) -> int:
    i = 0
    while i < length:
        if start + i * step == 0:
            return 0
        i += 1
    return 1
