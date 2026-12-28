# Pure leaf kernels for class metadata inspection and dynamic dispatch fast paths.
# Matches rt_class.c, rt_dyn.c, and rt_class_guard.c.
def rt_qualname_tail(s: ptr[u8], n: int) -> int:
    if n <= 0:
        return 0
    start = 0
    i = 0
    while i < n:
        if s[i] == 46:
            start = i + 1
        i += 1
    return start


def rt_own_has_slot(own: ptr[int], slot: int) -> int:
    n = own[0]
    if n <= 0:
        return 0
    j = 1
    while j <= n:
        if own[j] == slot:
            return 1
        j += 1
    return 0


def rt_bytes_eq_dyn(a: ptr[u8], b: ptr[u8], n: int) -> int:
    if n < 0:
        return 0
    i = 0
    while i < n:
        if a[i] != b[i]:
            return 0
        i += 1
    return 1


def rt_dyn_cache_slot(cache: ptr[int], cid: int) -> int:
    if cid != 0 and cache[0] == cid:
        return cache[1]
    return -1


def rt_dyn_check_small_ints(words: ptr[int], n: int) -> int:
    if n < 0:
        return 0
    i = 0
    while i < n:
        w = words[i]
        if w < 0 or w >= 65536:
            return 0
        i += 1
    return 1


# Check 32-byte dict entries (4 int64 words: [hash, key, val, prev_next]).
def rt_dyn_dict_small_ints(entries: ptr[int], nent: int) -> int:
    if nent < 0:
        return 0
    i = 0
    while i < nent:
        base = i * 4
        k = entries[base + 1]
        v = entries[base + 2]
        if k < 0 or k >= 65536 or v < 0 or v >= 65536:
            return 0
        i += 1
    return 1
