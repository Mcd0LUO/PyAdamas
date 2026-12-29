# Pure leaf kernels for regex escaping and Match object accessors
# (runtime/rt_re.c pa_re_escape and runtime/rt_re_match.c).
def rt_re_escape(src: ptr[u8], n: int, out: ptr[u8], cap: int) -> int:
    if n < 0:
        return -1
    w = 0
    i = 0
    while i < n:
        c = src[i]
        # Matches specials = "\\^$.*+?{}[]|()-#&~ \t\n\r\v\f" (c != 0).
        esc = 0
        if (c == 92 or c == 94 or c == 36 or c == 46 or c == 42 or c == 43 or
            c == 63 or c == 123 or c == 125 or c == 91 or c == 93 or c == 124 or
            c == 40 or c == 41 or c == 45 or c == 35 or c == 38 or c == 126 or
            c == 32 or c == 9 or c == 10 or c == 13 or c == 11 or c == 12):
            esc = 1
        if esc != 0:
            if cap >= 0:
                if w + 1 >= cap:
                    return -1
                out[w] = 92
                out[w + 1] = c
            w += 2
        else:
            if cap >= 0:
                if w >= cap:
                    return -1
                out[w] = c
            w += 1
        i += 1
    return w


def rt_re_count_cp(s: ptr[u8], n: int, off: int) -> int:
    if off < 0:
        return off
    limit = off
    if limit > n:
        limit = n
    k = 0
    i = 0
    while i < limit:
        if (s[i] & 192) != 128:
            k += 1
        i += 1
    return k


def rt_re_group_bounds(caps: ptr[int], ngroups: int, idx: int,
                       out: ptr[int], cap: int) -> int:
    if cap < 2 or idx < 0 or idx > ngroups:
        return 0
    a = caps[2 * idx]
    b = caps[2 * idx + 1]
    out[0] = a
    out[1] = b
    if a < 0 or b < a:
        return 0
    return 1


def rt_re_name_eq(a: ptr[u8], an: int, b: ptr[u8], bn: int) -> int:
    if an != bn:
        return 0
    i = 0
    while i < an:
        if a[i] != b[i]:
            return 0
        i += 1
    return 1
