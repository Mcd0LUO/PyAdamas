# Pure helper kernels closing runtime/rt_stdlib.c (17/17 exports).
def rt_stdlib_clamp_nonneg(n: int) -> int:
    if n < 0:
        return 0
    return n


def rt_stdlib_max_len(lens: ptr[int], n: int) -> int:
    m = 0
    i = 0
    while i < n:
        v = lens[i]
        if v > m:
            m = v
        i += 1
    return m


def rt_stdlib_take_n(m: int, n: int) -> int:
    if n >= 0 and n < m:
        return n
    return m
