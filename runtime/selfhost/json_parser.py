# Pure byte-scanning kernels for JSON parsing (runtime/rt_json_parser.c).
def rt_jp_ws(s: ptr[u8], n: int, pos: int) -> int:
    while pos < n:
        c = s[pos]
        if c == 32 or c == 9 or c == 10 or c == 13:
            pos += 1
        else:
            break
    return pos


# Scan strict JSON number prefix; returns (token_len << 1) | isfloat, or 0.
def rt_jp_num_scan(s: ptr[u8], n: int, pos: int) -> int:
    p = pos
    isfloat = 0
    if p < n and s[p] == 45:
        p += 1
    if p >= n:
        return 0
    c = s[p]
    if c == 48:
        p += 1
    elif c >= 49 and c <= 57:
        while p < n and s[p] >= 48 and s[p] <= 57:
            p += 1
    else:
        return 0
    if p + 1 < n and s[p] == 46 and s[p + 1] >= 48 and s[p + 1] <= 57:
        isfloat = 1
        p += 2
        while p < n and s[p] >= 48 and s[p] <= 57:
            p += 1
    if p < n and (s[p] == 101 or s[p] == 69):
        q = p + 1
        if q < n and (s[q] == 43 or s[q] == 45):
            q += 1
        if q < n and s[q] >= 48 and s[q] <= 57:
            isfloat = 1
            p = q + 1
            while p < n and s[p] >= 48 and s[p] <= 57:
                p += 1
    return ((p - pos) << 1) | isfloat


def rt_jp_hex4(s: ptr[u8], n: int, pos: int) -> int:
    if pos < 0 or pos + 4 > n:
        return -1
    cp = 0
    i = 0
    while i < 4:
        h = s[pos + i]
        d = -1
        if h >= 48 and h <= 57:
            d = h - 48
        elif h >= 97 and h <= 102:
            d = h - 87
        elif h >= 65 and h <= 70:
            d = h - 55
        if d < 0:
            return -1
        cp = (cp << 4) | d
        i += 1
    return cp


# Validate and measure JSON string starting at opening '"' at pos.
# Writes (close_quote_pos, decoded_len, flags) to out[0..3).
# flags bit0 = has_esc, bit1 = has_high. Returns 1 if valid, else 0.
def rt_jp_str_measure(s: ptr[u8], n: int, pos: int, out: ptr[int], cap: int) -> int:
    if cap < 3 or pos < 0 or pos >= n or s[pos] != 34:
        return 0
    q = pos + 1
    has_esc = 0
    has_high = 0
    dlen = 0
    while q < n:
        c = s[q]
        if c == 34:
            out[0] = q
            out[1] = dlen
            out[2] = has_esc | has_high
            return 1
        if c < 32:
            return 0
        if c == 92:
            has_esc = 1
            if q + 1 >= n:
                return 0
            e = s[q + 1]
            if e == 117:
                if q + 6 > n:
                    return 0
                cp = 0
                i = 0
                while i < 4:
                    h = s[q + 2 + i]
                    d = -1
                    if h >= 48 and h <= 57:
                        d = h - 48
                    elif h >= 97 and h <= 102:
                        d = h - 87
                    elif h >= 65 and h <= 70:
                        d = h - 55
                    if d < 0:
                        return 0
                    cp = (cp << 4) | d
                    i += 1
                q += 6
                if cp >= 55296 and cp <= 56319:
                    if q + 6 > n or s[q] != 92 or s[q + 1] != 117:
                        return 0
                    lo = 0
                    i = 0
                    while i < 4:
                        h = s[q + 2 + i]
                        d = -1
                        if h >= 48 and h <= 57:
                            d = h - 48
                        elif h >= 97 and h <= 102:
                            d = h - 87
                        elif h >= 65 and h <= 70:
                            d = h - 55
                        if d < 0:
                            return 0
                        lo = (lo << 4) | d
                        i += 1
                    if lo < 56320 or lo > 57343:
                        return 0
                    q += 6
                    dlen += 4
                elif cp >= 56320 and cp <= 57343:
                    return 0
                elif cp < 128:
                    dlen += 1
                elif cp < 2048:
                    dlen += 2
                else:
                    dlen += 3
            elif (e == 34 or e == 92 or e == 47 or e == 98 or
                  e == 102 or e == 110 or e == 114 or e == 116):
                q += 2
                dlen += 1
            else:
                return 0
            continue
        if c >= 128:
            has_high = 2
        dlen += 1
        q += 1
    return 0


# Unescape validated JSON string body [start, end) into out[0..cap).
def rt_jp_str_unescape(s: ptr[u8], start: int, end: int, out: ptr[u8], cap: int) -> int:
    if start < 0 or end < start or cap < 0:
        return -1
    r = start
    w = 0
    while r < end:
        c = s[r]
        if c != 92:
            if w >= cap:
                return -1
            out[w] = c
            w += 1
            r += 1
            continue
        e = s[r + 1]
        r += 2
        if e == 34 or e == 92 or e == 47:
            if w >= cap:
                return -1
            out[w] = e
            w += 1
        elif e == 98:
            if w >= cap:
                return -1
            out[w] = 8
            w += 1
        elif e == 102:
            if w >= cap:
                return -1
            out[w] = 12
            w += 1
        elif e == 110:
            if w >= cap:
                return -1
            out[w] = 10
            w += 1
        elif e == 114:
            if w >= cap:
                return -1
            out[w] = 13
            w += 1
        elif e == 116:
            if w >= cap:
                return -1
            out[w] = 9
            w += 1
        else:
            cp = 0
            i = 0
            while i < 4:
                h = s[r + i]
                d = 0
                if h >= 48 and h <= 57:
                    d = h - 48
                elif h >= 97 and h <= 102:
                    d = h - 87
                else:
                    d = h - 55
                cp = (cp << 4) | d
                i += 1
            r += 4
            if cp >= 55296 and cp <= 56319:
                lo = 0
                i = 0
                while i < 4:
                    h = s[r + 2 + i]
                    d = 0
                    if h >= 48 and h <= 57:
                        d = h - 48
                    elif h >= 97 and h <= 102:
                        d = h - 87
                    else:
                        d = h - 55
                    lo = (lo << 4) | d
                    i += 1
                r += 6
                cp = 65536 + ((cp - 55296) << 10) + (lo - 56320)
            if cp < 128:
                if w >= cap:
                    return -1
                out[w] = cp & 127
                w += 1
            elif cp < 2048:
                if w + 1 >= cap:
                    return -1
                out[w] = 192 | ((cp >> 6) & 31)
                out[w + 1] = 128 | (cp & 63)
                w += 2
            elif cp < 65536:
                if w + 2 >= cap:
                    return -1
                out[w] = 224 | ((cp >> 12) & 15)
                out[w + 1] = 128 | ((cp >> 6) & 63)
                out[w + 2] = 128 | (cp & 63)
                w += 3
            else:
                if w + 3 >= cap:
                    return -1
                out[w] = 240 | ((cp >> 18) & 7)
                out[w + 1] = 128 | ((cp >> 12) & 63)
                out[w + 2] = 128 | ((cp >> 6) & 63)
                out[w + 3] = 128 | (cp & 63)
                w += 4
    return w
