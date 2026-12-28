# Pure byte kernels for remaining str methods:
# zfill, ljust/rjust/center, removeprefix/removesuffix, startswith/endswith(tuple),
# expandtabs, splitlines, rsplit(sep), and rsplit(None).
# Capacity -1 measures exact output bytes without writing.
def rt_zfill(src: ptr[u8], n: int, pub: int, width: int,
             out: ptr[u8], capacity: int) -> int:
    if n < 0 or pub < 0 or capacity < -1:
        return -1
    if width <= pub:
        if capacity == -1:
            return n
        if capacity < n:
            return -1
        i = 0
        while i < n:
            out[i] = src[i]
            i += 1
        return n
    pad = width - pub
    max_int = 9223372036854775807
    if pad > max_int - n:
        return -1
    total = n + pad
    if capacity == -1:
        return total
    if capacity < total:
        return -1
    pos = 0
    start = 0
    if n > 0 and (src[0] == 43 or src[0] == 45):
        out[0] = src[0]
        pos = 1
        start = 1
    k = 0
    while k < pad:
        out[pos] = 48
        pos += 1
        k += 1
    i = start
    while i < n:
        out[pos] = src[i]
        pos += 1
        i += 1
    return pos


# op: 18 ljust, 19 rjust, 20 center (matches CPython odd-width bias).
def rt_justify(src: ptr[u8], n: int, pub: int, fill: ptr[u8], flen: int,
               op: int, width: int, out: ptr[u8], capacity: int) -> int:
    if n < 0 or pub < 0 or flen < 1 or flen > 4 or capacity < -1:
        return -1
    if width <= pub:
        if capacity == -1:
            return n
        if capacity < n:
            return -1
        i = 0
        while i < n:
            out[i] = src[i]
            i += 1
        return n
    pad = width - pub
    max_int = 9223372036854775807
    if pad > (max_int - n) // flen:
        return -1
    total = n + pad * flen
    if capacity == -1:
        return total
    if capacity < total:
        return -1
    left = 0
    if op == 19:
        left = pad
    elif op == 20:
        left = pad // 2 + (pad & width & 1)
    right = pad - left
    pos = 0
    k = 0
    while k < left:
        j = 0
        while j < flen:
            out[pos] = fill[j]
            pos += 1
            j += 1
        k += 1
    i = 0
    while i < n:
        out[pos] = src[i]
        pos += 1
        i += 1
    k = 0
    while k < right:
        j = 0
        while j < flen:
            out[pos] = fill[j]
            pos += 1
            j += 1
        k += 1
    return pos


# Compare affix bytes against prefix (suffix=0) or suffix (suffix!=0).
def rt_affix_eq(src: ptr[u8], n: int, affix: ptr[u8], m: int, suffix: int) -> int:
    if n < 0 or m < 0:
        return 0
    if m > n:
        return 0
    if m == 0:
        return 1
    base = (n - m) if suffix != 0 else 0
    i = 0
    while i < m:
        if src[base + i] != affix[i]:
            return 0
        i += 1
    return 1


# Expand ASCII tabs to column multiples matching sm_expandtabs.
# Negative tabs strips all tab bytes. Continuation bytes do not advance column.
def rt_expandtabs(src: ptr[u8], n: int, tabs: int,
                  out: ptr[u8], capacity: int) -> int:
    if n < 0 or capacity < -1:
        return -1
    tabw = tabs if tabs > 0 else 0
    pos = 0
    col = 0
    i = 0
    while i < n:
        ch: int = src[i]
        if ch == 9:
            if tabw > 0:
                step = tabw - (col % tabw)
                if capacity >= 0:
                    if step > capacity - pos:
                        return -1
                    k = 0
                    while k < step:
                        out[pos + k] = 32
                        k += 1
                pos += step
                col += step
        else:
            if capacity >= 0:
                if pos >= capacity:
                    return -1
                out[pos] = ch
            pos += 1
            if ch == 10 or ch == 13:
                col = 0
            elif (ch & 192) != 128:
                col += 1
        i += 1
    return pos


# Find the next line break starting at byte offset start.
# Writes [break_pos, next_start] (width = next_start - break_pos).
def rt_line_break(src: ptr[u8], n: int, start: int,
                  out: ptr[int], capacity: int) -> int:
    if n < 0 or start < 0 or start > n or capacity < 2:
        return -1
    end = start
    width = 0
    while end < n:
        c: int = src[end]
        if c == 10:
            width = 1
            break
        if c == 13:
            width = 2 if (end + 1 < n and src[end + 1] == 10) else 1
            break
        if c == 11 or c == 12 or (c >= 28 and c <= 30):
            width = 1
            break
        if c == 194 and end + 1 < n and src[end + 1] == 133:
            width = 2
            break
        if c == 226 and end + 2 < n and src[end + 1] == 128 and (src[end + 2] == 168 or src[end + 2] == 169):
            width = 3
            break
        end += 1
    out[0] = end
    out[1] = end + width
    return 2


# Reverse byte substring search in src[0 .. end). Returns offset or -1.
def rt_rfind_bytes(src: ptr[u8], end: int, sep: ptr[u8], m: int) -> int:
    if end < 0 or m < 0 or m > end:
        return -1
    if m == 0:
        return end
    i = end - m
    while i >= 0:
        j = 0
        while j < m and src[i + j] == sep[j]:
            j += 1
        if j == m:
            return i
        i -= 1
    return -1


# Scan backwards from end across ASCII whitespace and one non-whitespace token.
# Writes [token_start, token_end]; returns 2 if found, 0 if none remain.
def rt_rsplit_space_step(src: ptr[u8], end: int, out: ptr[int], capacity: int) -> int:
    if end < 0 or capacity < 2:
        return -1
    e = end
    while e > 0:
        c: int = src[e - 1]
        if c != 32 and c != 9 and c != 10 and c != 13 and c != 11 and c != 12:
            break
        e -= 1
    if e == 0:
        out[0] = 0
        out[1] = 0
        return 0
    a = e
    while a > 0:
        c: int = src[a - 1]
        if c == 32 or c == 9 or c == 10 or c == 13 or c == 11 or c == 12:
            break
        a -= 1
    out[0] = a
    out[1] = e
    return 2
