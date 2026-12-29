# Pure index-progression and prefix-sum kernels for itertools (runtime/rt_stdlib.c).
def rt_iter_odometer_next(idx: ptr[int], lens: ptr[int], n: int) -> int:
    k = n - 1
    while k >= 0:
        nv = idx[k] + 1
        if nv < lens[k]:
            idx[k] = nv
            return 1
        idx[k] = 0
        k -= 1
    return 0


def rt_iter_comb_next(idx: ptr[int], n: int, r: int, replacement: int) -> int:
    if r <= 0 or n <= 0:
        return 0
    if replacement == 0:
        i = r - 1
        while i >= 0:
            if idx[i] != i + n - r:
                break
            i -= 1
        if i < 0:
            return 0
        idx[i] = idx[i] + 1
        j = i + 1
        while j < r:
            idx[j] = idx[j - 1] + 1
            j += 1
        return 1
    i = r - 1
    while i >= 0:
        if idx[i] != n - 1:
            break
        i -= 1
    if i < 0:
        return 0
    v = idx[i] + 1
    j = i
    while j < r:
        idx[j] = v
        j += 1
    return 1


# Next lexicographic r-permutation in-place on idx[0..n) initialized to 0..n-1.
# Reverses the sorted tail idx[r..n) before applying Narayana next_permutation.
def rt_iter_perm_next(idx: ptr[int], n: int, r: int) -> int:
    if r <= 0 or n <= 0 or r > n:
        return 0
    a = r
    b = n - 1
    while a < b:
        t = idx[a]
        idx[a] = idx[b]
        idx[b] = t
        a += 1
        b -= 1
    i = n - 2
    while i >= 0:
        if idx[i] < idx[i + 1]:
            break
        i -= 1
    if i < 0:
        return 0
    j = n - 1
    while j > i:
        if idx[j] > idx[i]:
            break
        j -= 1
    t = idx[i]
    idx[i] = idx[j]
    idx[j] = t
    a = i + 1
    b = n - 1
    while a < b:
        t = idx[a]
        idx[a] = idx[b]
        idx[b] = t
        a += 1
        b -= 1
    return 1


def rt_iter_accum_i64(src: ptr[int], n: int, dst: ptr[int], cap: int) -> int:
    if n < 0 or cap < n:
        return -1
    acc = 0
    i = 0
    while i < n:
        acc += src[i]
        dst[i] = acc
        i += 1
    return n


def rt_iter_accum_f64(src: ptr[float], n: int, dst: ptr[float], cap: int) -> int:
    if n < 0 or cap < n:
        return -1
    acc = 0.0
    i = 0
    while i < n:
        acc += src[i]
        dst[i] = acc
        i += 1
    return n
