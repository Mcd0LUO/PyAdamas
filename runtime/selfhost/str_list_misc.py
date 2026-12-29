# Pure byte-search and zip-length mismatch leaf kernels
# (runtime/rt_str.c and runtime/rt_list_iter.c).
def rt_find_bytes_fwd(base: ptr[u8], n: int, pat: ptr[u8], m: int, start: int) -> int:
    if m <= 0:
        if start <= n:
            return start
        return -1
    if start < 0:
        start = 0
    last = n - m
    if start > last:
        return -1
    first = pat[0]
    i = start
    while i <= last:
        if base[i] == first:
            j = 1
            while j < m:
                if base[i + j] != pat[j]:
                    break
                j += 1
            if j == m:
                return i
        i += 1
    return -1


def rt_find_bytes_rev(base: ptr[u8], n: int, pat: ptr[u8], m: int) -> int:
    if m <= 0:
        return n
    if m > n:
        return -1
    first = pat[0]
    i = n - m
    while i >= 0:
        if base[i] == first:
            j = 1
            while j < m:
                if base[i + j] != pat[j]:
                    break
                j += 1
            if j == m:
                return i
        i -= 1
    return -1


# Returns 1-based index of the first column whose length differs from lens[0], or 0.
def rt_zip_first_mismatch(lens: ptr[int], k: int) -> int:
    if k < 2:
        return 0
    base = lens[0]
    i = 1
    while i < k:
        if lens[i] != base:
            return i + 1
        i += 1
    return 0
