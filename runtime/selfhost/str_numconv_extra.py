# Pure leaf kernels for runtime/rt_str_numconv.c decimal rounding and float.hex padding.
def rt_round_dec_write(src: ptr[u8], n: int, cut: int, frac_nz: int,
                       out: ptr[u8], cap: int) -> int:
    sticky = frac_nz
    i = cut + 1
    while i <= n:
        ch: int = src[i]
        if ch != 48:
            sticky = 1
        i += 1
    dc: int = src[cut]
    prev: int = src[cut - 1]
    up = 0
    if dc > 53:  # '5'
        up = 1
    elif dc == 53 and (sticky != 0 or (prev & 1) != 0):
        up = 1
    j = 0
    while j < n + 1 and j < cap:
        if j >= cut:
            out[j] = 48
        else:
            out[j] = src[j]
        j += 1
    k = cut - 1
    while up != 0 and k >= 0:
        d: int = src[k]
        if d == 57:  # '9'
            if k < cap:
                out[k] = 48
            up = 1
        else:
            if k < cap:
                out[k] = d + 1
            up = 0
        k -= 1
    return n + 1


def rt_float_hex_pad(frac: ptr[u8], fn: int, out: ptr[u8], cap: int) -> int:
    i = 0
    limit = 13
    if cap < limit:
        limit = cap
    while i < limit:
        if i < fn:
            out[i] = frac[i]
        else:
            out[i] = 48
        i += 1
    return limit
