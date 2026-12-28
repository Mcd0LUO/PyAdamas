# Pure leaf kernels for in-place scalar int64/uint64 sorting and integer min/max.
# Shell sort with gap halving avoids allocation, recursion, and helper calls.
def rt_sort_i64(data: ptr[int], n: int) -> int:
    if n < 2:
        return n
    gap = n // 2
    while gap > 0:
        i = gap
        while i < n:
            val = data[i]
            j = i
            while j >= gap:
                prev = data[j - gap]
                if prev <= val:
                    break
                data[j] = prev
                j -= gap
            data[j] = val
            i += 1
        gap = gap // 2
    return n


# Sort raw 64-bit words by unsigned order while preserving original bit patterns.
def rt_sort_u64(data: ptr[int], n: int) -> int:
    if n < 2:
        return n
    gap = n // 2
    while gap > 0:
        i = gap
        while i < n:
            val_raw = data[i]
            val_u: u64 = val_raw
            j = i
            while j >= gap:
                prev_raw = data[j - gap]
                prev_u: u64 = prev_raw
                if prev_u <= val_u:
                    break
                data[j] = prev_raw
                j -= gap
            data[j] = val_raw
            i += 1
        gap = gap // 2
    return n


# Return index of the first minimum (want_max == 0) or maximum (want_max != 0).
def rt_minmax_i64(keys: ptr[int], n: int, want_max: int) -> int:
    if n <= 0:
        return -1
    bi = 0
    best = keys[0]
    i = 1
    while i < n:
        cur = keys[i]
        if (want_max != 0 and cur > best) or (want_max == 0 and cur < best):
            bi = i
            best = cur
        i += 1
    return bi
