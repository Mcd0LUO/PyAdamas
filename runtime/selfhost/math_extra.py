# Pure leaf kernels for runtime/rt_math.c (Shewchuk fsum, combinatorics,
# scalar reductions, distance, float floor-div adjustment, bytes index norm).
def rt_math_comb(n: int, k: int) -> int:
    if k < 0 or k > n:
        return 0
    if k > n - k:
        k = n - k
    r = 1
    i = 1
    while i <= k:
        r = (r * (n - k + i)) // i
        i += 1
    return r


def rt_math_perm(n: int, k: int) -> int:
    if k > n:
        return 0
    r = 1
    i = 0
    while i < k:
        r = r * (n - i)
        i += 1
    return r


def rt_math_prod_i64(data: ptr[int], n: int) -> int:
    r = 1
    i = 0
    while i < n:
        r = r * data[i]
        i += 1
    return r


def rt_math_sumprod_i64(a: ptr[int], b: ptr[int], n: int) -> int:
    r = 0
    i = 0
    while i < n:
        r = r + a[i] * b[i]
        i += 1
    return r


def rt_math_dist_sq(a: ptr[float], b: ptr[float], n: int) -> float:
    total = 0.0
    i = 0
    while i < n:
        d = a[i] - b[i]
        total = total + d * d
        i += 1
    return total


# Shewchuk grow-expansion step; returns -1 on intermediate overflow to +/-inf.
def rt_math_fsum_add(partials: ptr[float], m: int, x: float) -> int:
    i = 0
    j = 0
    while j < m:
        y = partials[j]
        ax = x
        if ax < 0.0:
            ax = -ax
        ay = y
        if ay < 0.0:
            ay = -ay
        if ax < ay:
            t = x
            x = y
            y = t
        hi = x + y
        if hi - hi != 0.0:
            return -1
        lo = y - (hi - x)
        if lo != 0.0:
            partials[i] = lo
            i += 1
        x = hi
        j += 1
    partials[i] = x
    return i + 1


# Shewchuk exact half-to-even collapse of non-overlapping partials[0..m).
def rt_math_fsum_finalize(partials: ptr[float], m: int) -> float:
    if m <= 0:
        return 0.0
    m -= 1
    hi = partials[m]
    lo = 0.0
    while m > 0:
        x = hi
        m -= 1
        y = partials[m]
        hi = x + y
        lo = y - (hi - x)
        if lo != 0.0:
            break
    if m > 0:
        prev = partials[m - 1]
        if (lo < 0.0 and prev < 0.0) or (lo > 0.0 and prev > 0.0):
            y2 = lo * 2.0
            x2 = hi + y2
            if y2 == x2 - hi:
                hi = x2
    return hi


def rt_math_floor_div_adj(x: float, y: float, rem: float) -> float:
    q = (x - rem) / y
    if rem != 0.0 and ((rem < 0.0) != (y < 0.0)):
        q = q - 1.0
    return q


def rt_bytes_at_norm(n: int, i: int) -> int:
    if i < 0:
        i += n
    if i < 0 or i >= n:
        return -1
    return i
