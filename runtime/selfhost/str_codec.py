# Pure leaf kernels for UTF-8, ASCII, and Latin-1 codecs (runtime/rt_str_codec.c).
def rt_codec_is_ascii(s: ptr[u8], n: int) -> int:
    i = 0
    while i < n:
        if s[i] >= 128:
            return 0
        i += 1
    return 1


# Normalize encoding name (skip '-', '_', ' '; uppercase ASCII).
# Returns 1 utf-8, 2 ascii, 3 latin-1, 0 unknown.
def rt_codec_enc_id(s: ptr[u8], n: int) -> int:
    acc: u64 = 0
    nn = 0
    i = 0
    while i < n:
        c = s[i]
        if c == 45 or c == 95 or c == 32:
            i += 1
            continue
        if nn >= 8:
            return 0
        if c >= 97 and c <= 122:
            c = c - 32
        cv: u64 = c
        acc = (acc << 8) | cv
        nn += 1
        i += 1
    if nn == 4 and acc == 0x55544638:
        return 1
    if nn == 5 and acc == 0x4153434949:
        return 2
    if nn == 7 and acc == 0x55534153434949:
        return 2
    if nn == 3 and acc == 0x363436:
        return 2
    if nn == 6 and acc == 0x4c4154494e31:
        return 3
    if nn == 2 and acc == 0x4c31:
        return 3
    if nn == 8 and acc == 0x49534f3838353931:
        return 3
    if nn == 5 and acc == 0x3838353931:
        return 3
    return 0


# Expand Latin-1 bytes to UTF-8. cap == -1 measures exact output byte length.
def rt_codec_latin1_to_utf8(s: ptr[u8], n: int, out: ptr[u8], cap: int) -> int:
    if n < 0:
        return -1
    wpos = 0
    i = 0
    while i < n:
        b0 = s[i]
        if b0 < 128:
            if cap >= 0:
                if wpos >= cap:
                    return -1
                out[wpos] = b0
            wpos += 1
        else:
            if cap >= 0:
                if wpos + 1 >= cap:
                    return -1
                out[wpos] = 192 | ((b0 >> 6) & 3)
                out[wpos + 1] = 128 | (b0 & 63)
            wpos += 2
        i += 1
    return wpos


# Decode UTF-8 (kind=1) or ASCII (kind=2) bytes.
# mode: 0 strict, 1 replace (U+FFFD), 2 ignore; returns -1 on error or short cap.
def rt_codec_decode_core(s: ptr[u8], n: int, kind: int, mode: int,
                         out: ptr[u8], cap: int) -> int:
    if n < 0 or (kind != 1 and kind != 2):
        return -1
    wpos = 0
    i = 0
    while i < n:
        b0 = s[i]
        if b0 < 128:
            if cap >= 0:
                if wpos >= cap:
                    return -1
                out[wpos] = b0
            wpos += 1
            i += 1
            continue
        if kind == 2:
            if mode == 0 or mode == 3:
                return -1
            if mode == 1:
                if cap >= 0:
                    if wpos + 2 >= cap:
                        return -1
                    out[wpos] = 239
                    out[wpos + 1] = 191
                    out[wpos + 2] = 189
                wpos += 3
            i += 1
            continue
        need = 0
        lo2 = 128
        hi2 = 191
        if b0 >= 194 and b0 <= 223:
            need = 2
        elif b0 == 224:
            need = 3
            lo2 = 160
        elif b0 >= 225 and b0 <= 236:
            need = 3
        elif b0 == 237:
            need = 3
            hi2 = 159
        elif b0 >= 238 and b0 <= 239:
            need = 3
        elif b0 == 240:
            need = 4
            lo2 = 144
        elif b0 >= 241 and b0 <= 243:
            need = 4
        elif b0 == 244:
            need = 4
            hi2 = 143
        span = 0
        if need == 0:
            span = 1
        else:
            j = 1
            while j < need:
                if i + j >= n:
                    span = j
                    break
                bj = s[i + j]
                ok = 0
                if j == 1:
                    if bj >= lo2 and bj <= hi2:
                        ok = 1
                else:
                    if bj >= 128 and bj <= 191:
                        ok = 1
                if ok == 0:
                    span = j
                    break
                j += 1
        if span == 0:
            if cap >= 0:
                if wpos + need - 1 >= cap:
                    return -1
                k = 0
                while k < need:
                    out[wpos + k] = s[i + k]
                    k += 1
            wpos += need
            i += need
            continue
        if mode == 0 or mode == 3:
            return -1
        if mode == 1:
            if cap >= 0:
                if wpos + 2 >= cap:
                    return -1
                out[wpos] = 239
                out[wpos + 1] = 191
                out[wpos + 2] = 189
            wpos += 3
        i += span
    return wpos
