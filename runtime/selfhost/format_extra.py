# Pure formatting/grouping/truthiness leaf kernels closing runtime/rt_format.c (11/11).
def rt_fmt_group_float_write(src: ptr[u8], n: int, sep: int, out: ptr[u8], cap: int) -> int:
    end = n
    i = 0
    while i < n:
        c: int = src[i]
        if c == 101 or c == 69:  # 'e' or 'E'
            end = i
            break
        i += 1
    if end == 0:
        return -1
    c0: int = src[0]
    if c0 < 48 or c0 > 57:
        return -1
    dot = end
    i = 0
    while i < end:
        if src[i] == 46:  # '.'
            dot = i
            break
        i += 1
    if dot <= 3:
        return -1
    j = 0
    i = 0
    while i < dot:
        if i > 0 and ((dot - i) % 3) == 0:
            if j < cap:
                out[j] = sep
            j += 1
        if j < cap:
            out[j] = src[i]
        j += 1
        i += 1
    i = dot
    while i < n:
        if j < cap:
            out[j] = src[i]
        j += 1
        i += 1
    return j


def rt_fmt_big_group_write(src: ptr[u8], n: int, sep: int, gsz: int, out: ptr[u8], cap: int) -> int:
    j = 0
    i = 0
    while i < n:
        left = n - i
        if j < cap:
            out[j] = src[i]
        j += 1
        if left > 1 and gsz > 0 and ((left - 1) % gsz) == 0:
            if j < cap:
                out[j] = sep
            j += 1
        i += 1
    return j


def rt_fmt_pct_uint_write(v: u64, base: int, upper: int, out: ptr[u8], cap: int) -> int:
    if base < 2 or base > 16:
        return 0
    ub: u64 = base
    n = 0
    if v == 0:
        if cap > 0:
            out[0] = 48
        return 1
    t: u64 = v
    while t > 0:
        t = t // ub
        n += 1
    pos = n - 1
    t = v
    while t > 0:
        d: int = t % ub
        ch = 48 + d
        if d >= 10:
            if upper:
                ch = 55 + d
            else:
                ch = 87 + d
        if pos < cap:
            out[pos] = ch
        pos -= 1
        t = t // ub
    return n


# RC kind -> truthiness: STR=0, LIST=1, DICT=4, JSONNULL=10, JSONBOOL=11, ANYINT=40.
def rt_fmt_truth_kind(kind: int, length: int, val: int) -> int:
    if kind == 0 or kind == 1 or kind == 4:
        if length > 0:
            return 1
        return 0
    if kind == 10:
        return 0
    if kind == 11 or kind == 40:
        if val != 0:
            return 1
        return 0
    return -1
