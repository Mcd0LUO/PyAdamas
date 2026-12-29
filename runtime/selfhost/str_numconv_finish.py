# Pure leaf kernels closing runtime/rt_str_numconv.c (16/16 exports):
# trailing whitespace trim for float.fromhex and CPython shortest round-trip assembly.
def rt_f64_trim_ws(s: ptr[u8], n: int) -> int:
    while n > 0:
        c: int = s[n - 1]
        if c == 32 or c == 9:
            n -= 1
        else:
            break
    return n


# Converts scientific notation string (e.g. "-1.2500e+03") to CPython repr rules.
def rt_f64_fmt_assemble(sci: ptr[u8], n: int, out: ptr[u8], cap: int) -> int:
    i = 0
    neg = 0
    if i < n and sci[i] == 45:  # '-'
        neg = 1
        i += 1
    # Collect mantissa digits in out[32..64) temporarily? No, write-only out!
    # Two-pass: scan mantissa bounds and exponent directly from sci.
    dig_start = i
    dig_end = i
    nd = 0
    last_nz = -1
    while i < n and sci[i] != 101:  # 'e'
        c: int = sci[i]
        if c >= 48 and c <= 57:
            nd += 1
            if c != 48:
                last_nz = nd
            dig_end = i + 1
        i += 1
    if last_nz < 1:
        last_nz = 1
    nd = last_nz
    e10 = 0
    if i < n and sci[i] == 101:
        i += 1
        eneg = 0
        if i < n and sci[i] == 45:
            eneg = 1
            i += 1
        elif i < n and sci[i] == 43:
            i += 1
        while i < n:
            c2: int = sci[i]
            if c2 >= 48 and c2 <= 57:
                e10 = e10 * 10 + (c2 - 48)
            i += 1
        if eneg:
            e10 = -e10
    decpt = e10 + 1
    k = 0
    if neg:
        if k < cap:
            out[k] = 45
        k += 1
    if decpt <= -4 or decpt > 16:
        # Emit digits[0], optional '.' + digits[1..nd), 'e', +/-, at least 2 exponent digits.
        p = dig_start
        didx = 0
        while p < dig_end and didx < nd:
            ch: int = sci[p]
            if ch >= 48 and ch <= 57:
                if didx == 1:
                    if k < cap:
                        out[k] = 46  # '.'
                    k += 1
                if k < cap:
                    out[k] = ch
                k += 1
                didx += 1
            p += 1
        if k < cap:
            out[k] = 101  # 'e'
        k += 1
        ex = decpt - 1
        if ex < 0:
            if k < cap:
                out[k] = 45
            ex = -ex
        else:
            if k < cap:
                out[k] = 43
        k += 1
        if ex < 10:
            if k < cap:
                out[k] = 48
            k += 1
            if k < cap:
                out[k] = 48 + ex
            k += 1
        else:
            # 10..999
            if ex >= 100:
                h = ex // 100
                ex = ex % 100
                if k < cap:
                    out[k] = 48 + h
                k += 1
            t = ex // 10
            o = ex % 10
            if k < cap:
                out[k] = 48 + t
            k += 1
            if k < cap:
                out[k] = 48 + o
            k += 1
    elif decpt <= 0:
        if k < cap:
            out[k] = 48
        k += 1
        if k < cap:
            out[k] = 46
        k += 1
        z = 0
        while z < -decpt:
            if k < cap:
                out[k] = 48
            k += 1
            z += 1
        p = dig_start
        didx = 0
        while p < dig_end and didx < nd:
            ch: int = sci[p]
            if ch >= 48 and ch <= 57:
                if k < cap:
                    out[k] = ch
                k += 1
                didx += 1
            p += 1
    elif decpt >= nd:
        p = dig_start
        didx = 0
        while p < dig_end and didx < nd:
            ch: int = sci[p]
            if ch >= 48 and ch <= 57:
                if k < cap:
                    out[k] = ch
                k += 1
                didx += 1
            p += 1
        z = nd
        while z < decpt:
            if k < cap:
                out[k] = 48
            k += 1
            z += 1
        if k < cap:
            out[k] = 46
        k += 1
        if k < cap:
            out[k] = 48
        k += 1
    else:
        p = dig_start
        didx = 0
        while p < dig_end and didx < nd:
            ch: int = sci[p]
            if ch >= 48 and ch <= 57:
                if didx == decpt:
                    if k < cap:
                        out[k] = 46
                    k += 1
                if k < cap:
                    out[k] = ch
                k += 1
                didx += 1
            p += 1
    return k
