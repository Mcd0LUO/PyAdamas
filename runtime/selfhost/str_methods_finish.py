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


# Locate codepoint idx in UTF-8 bytes using the runtime lead-byte width rules.
# Writes [byte_offset, width] and returns the decoded code point.
def rt_cp_scan(src: ptr[u8], n: int, idx: int, out: ptr[int], cap: int) -> int:
    if n < 0 or idx < 0 or cap < 2:
        return -1
    off = 0
    k = 0
    while k < idx and off < n:
        b: int = src[off]
        w: int = 1
        if b >= 128:
            if (b & 224) == 192:
                w = 2
            elif (b & 240) == 224:
                w = 3
            elif (b & 248) == 240:
                w = 4
        off += w
        k += 1
    out[0] = off
    if off >= n:
        out[1] = 1
        return 0
    b2: int = src[off]
    w2: int = 1
    if b2 >= 128:
        if (b2 & 224) == 192:
            w2 = 2
        elif (b2 & 240) == 224:
            w2 = 3
        elif (b2 & 248) == 240:
            w2 = 4
    remain = n - off
    if w2 > remain:
        if remain > 0:
            w2 = remain
        else:
            w2 = 1
    cp: int = b2
    if w2 == 2:
        cp = ((b2 & 31) << 6) | (src[off + 1] & 63)
    elif w2 == 3:
        cp = ((b2 & 15) << 12) | ((src[off + 1] & 63) << 6) | (src[off + 2] & 63)
    elif w2 == 4:
        cp = ((b2 & 7) << 18) | ((src[off + 1] & 63) << 12) | ((src[off + 2] & 63) << 6) | (src[off + 3] & 63)
    out[1] = w2
    return cp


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
