# Pure byte kernels for stdlib repetition, base64, hex decoding, and int/bytes conversion.
# Borrowed input buffers are read-only; output buffers are write-only with trailing capacity.
# Capacity -1 measures output length (and validates input) without writing.
def rt_repeat_bytes(src: ptr[u8], length: int, count: int, out: ptr[u8], capacity: int) -> int:
    if length < 0 or count < 0 or capacity < -1:
        return -1
    if length == 0 or count == 0:
        return 0
    if capacity == -1:
        max_int = 9223372036854775807
        if length > max_int // count:
            return -1
        return length * count
    if length > capacity // count:
        return -1
    pos = 0
    rep = 0
    while rep < count:
        i = 0
        while i < length:
            out[pos] = src[i]
            pos += 1
            i += 1
        rep += 1
    return pos


# Standard or URL-safe base64 encoding; capacity -1 measures without writing.
def rt_b64encode(src: ptr[u8], n: int, urlsafe: int, out: ptr[u8], capacity: int) -> int:
    if n < 0 or capacity < -1:
        return -1
    # Guard (n // 3) * 4 + 4 against signed 64-bit overflow.
    if n > 6917529027641081852:
        return -1
    full = n // 3
    rem = n - full * 3
    need = full * 4 + (4 if rem != 0 else 0)
    if capacity == -1:
        return need
    if capacity < need:
        return -1
    c62 = 45 if urlsafe != 0 else 43
    c63 = 95 if urlsafe != 0 else 47
    i = 0
    oi = 0
    limit = full * 3
    while i < limit:
        b0: int = src[i]
        b1: int = src[i + 1]
        b2: int = src[i + 2]
        v = (b0 << 16) | (b1 << 8) | b2
        shift = 18
        while shift >= 0:
            s = (v >> shift) & 63
            if s < 26:
                ch = 65 + s
            elif s < 52:
                ch = 71 + s
            elif s < 62:
                ch = s - 4
            elif s == 62:
                ch = c62
            else:
                ch = c63
            out[oi] = ch
            oi += 1
            shift -= 6
        i += 3
    if rem == 1:
        b0: int = src[i]
        v = b0 << 16
        shift = 18
        while shift >= 12:
            s = (v >> shift) & 63
            if s < 26:
                ch = 65 + s
            elif s < 52:
                ch = 71 + s
            elif s < 62:
                ch = s - 4
            elif s == 62:
                ch = c62
            else:
                ch = c63
            out[oi] = ch
            oi += 1
            shift -= 6
        out[oi] = 61
        out[oi + 1] = 61
        oi += 2
    elif rem == 2:
        b0: int = src[i]
        b1: int = src[i + 1]
        v = (b0 << 16) | (b1 << 8)
        shift = 18
        while shift >= 6:
            s = (v >> shift) & 63
            if s < 26:
                ch = 65 + s
            elif s < 52:
                ch = 71 + s
            elif s < 62:
                ch = s - 4
            elif s == 62:
                ch = c62
            else:
                ch = c63
            out[oi] = ch
            oi += 1
            shift -= 6
        out[oi] = 61
        oi += 1
    return oi


# Base64 decoding matching validate=False default (skips non-alphabet bytes).
# Returns -1 for bad arguments/capacity, -2 for ndata % 4 == 1 (ValueError).
def rt_b64decode(src: ptr[u8], n: int, out: ptr[u8], capacity: int) -> int:
    if n < 0 or capacity < -1:
        return -1
    oi = 0
    acc = 0
    bits = 0
    ndata = 0
    i = 0
    while i < n:
        c: int = src[i]
        i += 1
        if c == 61:
            continue
        if c >= 65 and c <= 90:
            v = c - 65
        elif c >= 97 and c <= 122:
            v = c - 71
        elif c >= 48 and c <= 57:
            v = c + 4
        elif c == 43 or c == 45:
            v = 62
        elif c == 47 or c == 95:
            v = 63
        else:
            continue
        ndata += 1
        acc = (acc << 6) | v
        bits += 6
        if bits >= 8:
            bits -= 8
            if capacity >= 0:
                if oi >= capacity:
                    return -1
                out[oi] = (acc >> bits) & 255
            oi += 1
            acc = acc & ((1 << bits) - 1)
    if (ndata & 3) == 1:
        return -2
    return oi


# Hex decoding skipping ASCII space, tab, LF, and CR.
# Returns -1 for bad arguments/capacity, -2 for invalid hex or odd digit count.
def rt_bytes_fromhex(src: ptr[u8], n: int, out: ptr[u8], capacity: int) -> int:
    if n < 0 or capacity < -1:
        return -1
    oi = 0
    hi = -1
    i = 0
    while i < n:
        c: int = src[i]
        i += 1
        if c >= 48 and c <= 57:
            d = c - 48
        elif c >= 97 and c <= 102:
            d = c - 87
        elif c >= 65 and c <= 70:
            d = c - 55
        elif c == 32 or c == 9 or c == 10 or c == 13:
            continue
        else:
            return -2
        if hi < 0:
            hi = d
        else:
            if capacity >= 0:
                if oi >= capacity:
                    return -1
                out[oi] = (hi << 4) | d
            oi += 1
            hi = -1
    if hi >= 0:
        return -2
    return oi


# Convert up to 8 bytes to an unsigned 64-bit word (truncating beyond 8 bytes).
def rt_int_from_bytes(src: ptr[u8], n: int, little: int) -> u64:
    if n <= 0:
        return 0
    limit = 8 if n > 8 else n
    u: u64 = 0
    i = 0
    while i < limit:
        b: u64 = src[i]
        shift = (8 * i) if little != 0 else (8 * (limit - 1 - i))
        u = u | (b << shift)
        i += 1
    return u


# Write a 64-bit word to n bytes; returns -2 for negative n, -1 for short capacity.
def rt_int_to_bytes(value: u64, n: int, little: int, out: ptr[u8], capacity: int) -> int:
    if n < 0:
        return -2
    if capacity == -1:
        return n
    if capacity < -1 or capacity < n:
        return -1
    i = 0
    while i < n:
        pos = i if little != 0 else (n - 1 - i)
        if i >= 8:
            out[pos] = 0
        else:
            out[pos] = (value >> (8 * i)) & 255
        i += 1
    return n
