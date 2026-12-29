# Pure bytes repr quoting and escaping leaf kernels (runtime/rt_str_repr.c).
def rt_bytes_repr_quote(src: ptr[u8], n: int) -> int:
    has_single = 0
    has_double = 0
    i = 0
    while i < n:
        c: int = src[i]
        if c == 39:
            has_single = 1
        elif c == 34:
            has_double = 1
        i += 1
    if has_single and not has_double:
        return 34
    return 39


# Returns total output length; writes into out only when cap >= total.
def rt_bytes_repr_write(src: ptr[u8], n: int, quote: int, out: ptr[u8], cap: int) -> int:
    write = 1
    if cap <= 0:
        write = 0
    pos = 0
    if write and pos < cap:
        out[pos] = 98  # 'b'
    pos += 1
    if write and pos < cap:
        out[pos] = quote
    pos += 1
    i = 0
    while i < n:
        c: int = src[i]
        if c == 92 or c == quote or c == 9 or c == 10 or c == 13:
            if write and pos + 1 < cap:
                out[pos] = 92
                if c == 92:
                    out[pos + 1] = 92
                elif c == quote:
                    out[pos + 1] = quote
                elif c == 9:
                    out[pos + 1] = 116  # 't'
                elif c == 10:
                    out[pos + 1] = 110  # 'n'
                else:
                    out[pos + 1] = 114  # 'r'
            pos += 2
        elif c >= 32 and c < 127:
            if write and pos < cap:
                out[pos] = c
            pos += 1
        else:
            if write and pos + 3 < cap:
                out[pos] = 92
                out[pos + 1] = 120  # 'x'
                hi = (c >> 4) & 15
                lo = c & 15
                if hi < 10:
                    out[pos + 2] = 48 + hi
                else:
                    out[pos + 2] = 87 + hi
                if lo < 10:
                    out[pos + 3] = 48 + lo
                else:
                    out[pos + 3] = 87 + lo
            pos += 4
        i += 1
    if write and pos < cap:
        out[pos] = quote
    pos += 1
    return pos
