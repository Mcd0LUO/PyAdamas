# Pure kernels for remaining string method wrappers (runtime/rt_str_methods.c).
def rt_capwords(src: ptr[u8], n: int, out: ptr[u8], cap: int) -> int:
    if n < 0 or cap < n:
        return -1
    i = 0
    pos = 0
    first = 1
    while i < n:
        while i < n:
            c: int = src[i]
            if c != 32 and not (c >= 9 and c <= 13):
                break
            i += 1
        if i >= n:
            break
        if first == 0:
            out[pos] = 32
            pos += 1
        first = 0
        lead = 1
        while i < n:
            c2: int = src[i]
            if c2 == 32 or (c2 >= 9 and c2 <= 13):
                break
            i += 1
            if lead != 0:
                if c2 >= 97 and c2 <= 122:
                    c2 -= 32
                lead = 0
            else:
                if c2 >= 65 and c2 <= 90:
                    c2 += 32
            out[pos] = c2
            pos += 1
    return pos


# Decode one UTF-8 sequence at a known byte offset; writes [width].
def rt_cp_decode(src: ptr[u8], n: int, off: int, out: ptr[int], cap: int) -> int:
    if n < 0 or off < 0 or cap < 1:
        return -1
    if off >= n:
        out[0] = 1
        return 0
    b: int = src[off]
    w: int = 1
    if b >= 128:
        if (b & 224) == 192:
            w = 2
        elif (b & 240) == 224:
            w = 3
        elif (b & 248) == 240:
            w = 4
    remain = n - off
    if w > remain:
        if remain > 0:
            w = remain
        else:
            w = 1
    cp: int = b
    if w == 2:
        cp = ((b & 31) << 6) | (src[off + 1] & 63)
    elif w == 3:
        cp = ((b & 15) << 12) | ((src[off + 1] & 63) << 6) | (src[off + 2] & 63)
    elif w == 4:
        cp = ((b & 7) << 18) | ((src[off + 1] & 63) << 12) | ((src[off + 2] & 63) << 6) | (src[off + 3] & 63)
    out[0] = w
    return cp
