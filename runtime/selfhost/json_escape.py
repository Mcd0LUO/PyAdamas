# Pure byte kernel matching jb_str in runtime/rt_json_writer.c.
# Emits a quoted JSON string; capacity -1 measures exact byte length without writing.
# Invalid or truncated UTF-8 bytes under ensure_ascii=1 fall back to \u00xx.
def rt_json_escape(src: ptr[u8], n: int, ensure_ascii: int,
                   out: ptr[u8], capacity: int) -> int:
    if n < 0 or capacity < -1:
        return -1
    pos = 0
    if capacity >= 0:
        if pos >= capacity:
            return -1
        out[pos] = 34
    pos += 1
    i = 0
    while i < n:
        c: int = src[i]
        if c == 34 or c == 92:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = c
            pos += 2
            i += 1
        elif c == 10:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = 110
            pos += 2
            i += 1
        elif c == 13:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = 114
            pos += 2
            i += 1
        elif c == 9:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = 116
            pos += 2
            i += 1
        elif c == 8:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = 98
            pos += 2
            i += 1
        elif c == 12:
            if capacity >= 0:
                if capacity - pos < 2:
                    return -1
                out[pos] = 92
                out[pos + 1] = 102
            pos += 2
            i += 1
        elif c < 32 or (c == 127 and ensure_ascii != 0):
            if capacity >= 0:
                if capacity - pos < 6:
                    return -1
                d2 = (c >> 4) & 15
                d3 = c & 15
                out[pos] = 92
                out[pos + 1] = 117
                out[pos + 2] = 48
                out[pos + 3] = 48
                out[pos + 4] = d2 + (48 if d2 < 10 else 87)
                out[pos + 5] = d3 + (48 if d3 < 10 else 87)
            pos += 6
            i += 1
        elif c < 128 or ensure_ascii == 0:
            if capacity >= 0:
                if pos >= capacity:
                    return -1
                out[pos] = c
            pos += 1
            i += 1
        else:
            cp = 0
            extra = 0
            if (c & 224) == 192:
                cp = c & 31
                extra = 1
            elif (c & 240) == 224:
                cp = c & 15
                extra = 2
            elif (c & 248) == 240:
                cp = c & 7
                extra = 3
            ok = extra > 0 and i + extra < n
            if ok:
                k = 1
                while k <= extra:
                    cc: int = src[i + k]
                    if (cc & 192) != 128:
                        ok = False
                        break
                    cp = (cp << 6) | (cc & 63)
                    k += 1
            if not ok:
                if capacity >= 0:
                    if capacity - pos < 6:
                        return -1
                    d2 = (c >> 4) & 15
                    d3 = c & 15
                    out[pos] = 92
                    out[pos + 1] = 117
                    out[pos + 2] = 48
                    out[pos + 3] = 48
                    out[pos + 4] = d2 + (48 if d2 < 10 else 87)
                    out[pos + 5] = d3 + (48 if d3 < 10 else 87)
                pos += 6
                i += 1
            elif cp >= 65536:
                v = cp - 65536
                hi = 55296 + (v >> 10)
                lo = 56320 + (v & 1023)
                if capacity >= 0:
                    if capacity - pos < 12:
                        return -1
                    s0 = (hi >> 12) & 15
                    s1 = (hi >> 8) & 15
                    s2 = (hi >> 4) & 15
                    s3 = hi & 15
                    out[pos] = 92
                    out[pos + 1] = 117
                    out[pos + 2] = s0 + (48 if s0 < 10 else 87)
                    out[pos + 3] = s1 + (48 if s1 < 10 else 87)
                    out[pos + 4] = s2 + (48 if s2 < 10 else 87)
                    out[pos + 5] = s3 + (48 if s3 < 10 else 87)
                    t0 = (lo >> 12) & 15
                    t1 = (lo >> 8) & 15
                    t2 = (lo >> 4) & 15
                    t3 = lo & 15
                    out[pos + 6] = 92
                    out[pos + 7] = 117
                    out[pos + 8] = t0 + (48 if t0 < 10 else 87)
                    out[pos + 9] = t1 + (48 if t1 < 10 else 87)
                    out[pos + 10] = t2 + (48 if t2 < 10 else 87)
                    out[pos + 11] = t3 + (48 if t3 < 10 else 87)
                pos += 12
                i += extra + 1
            else:
                if capacity >= 0:
                    if capacity - pos < 6:
                        return -1
                    u0 = (cp >> 12) & 15
                    u1 = (cp >> 8) & 15
                    u2 = (cp >> 4) & 15
                    u3 = cp & 15
                    out[pos] = 92
                    out[pos + 1] = 117
                    out[pos + 2] = u0 + (48 if u0 < 10 else 87)
                    out[pos + 3] = u1 + (48 if u1 < 10 else 87)
                    out[pos + 4] = u2 + (48 if u2 < 10 else 87)
                    out[pos + 5] = u3 + (48 if u3 < 10 else 87)
                pos += 6
                i += extra + 1
    if capacity >= 0:
        if pos >= capacity:
            return -1
        out[pos] = 34
    pos += 1
    return pos
