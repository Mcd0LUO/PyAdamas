# Pure byte kernels for string repr escaping, format spec parsing,
# grouped unsigned integer formatting, and padded output writing.
# Capacity -1 measures output length without writing.
def rt_repr_str(src: ptr[u8], n: int, out: ptr[u8], capacity: int) -> int:
    if n < 0 or capacity < -1:
        return -1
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
    quote = 34 if (has_single != 0 and has_double == 0) else 39
    j = 0
    if capacity >= 0:
        if j >= capacity:
            return -1
        out[j] = quote
    j += 1
    i = 0
    while i < n:
        c: int = src[i]
        if c == 92 or c == quote:
            if capacity >= 0:
                if capacity - j < 2:
                    return -1
                out[j] = 92
                out[j + 1] = c
            j += 2
        elif c == 10:
            if capacity >= 0:
                if capacity - j < 2:
                    return -1
                out[j] = 92
                out[j + 1] = 110
            j += 2
        elif c == 9:
            if capacity >= 0:
                if capacity - j < 2:
                    return -1
                out[j] = 92
                out[j + 1] = 116
            j += 2
        elif c == 13:
            if capacity >= 0:
                if capacity - j < 2:
                    return -1
                out[j] = 92
                out[j + 1] = 114
            j += 2
        elif c < 32 or c == 127 or (c == 194 and i + 1 < n and src[i + 1] >= 128 and src[i + 1] <= 159):
            code = c
            if c == 194:
                i += 1
                code = src[i]
            if capacity >= 0:
                if capacity - j < 4:
                    return -1
                hi = code >> 4
                lo = code & 15
                out[j] = 92
                out[j + 1] = 120
                out[j + 2] = hi + (48 if hi < 10 else 87)
                out[j + 3] = lo + (48 if lo < 10 else 87)
            j += 4
        elif c == 226 and i + 2 < n and src[i + 1] == 128 and (src[i + 2] == 168 or src[i + 2] == 169):
            last = 56 if src[i + 2] == 168 else 57
            if capacity >= 0:
                if capacity - j < 6:
                    return -1
                out[j] = 92
                out[j + 1] = 117
                out[j + 2] = 50
                out[j + 3] = 48
                out[j + 4] = 50
                out[j + 5] = last
            j += 6
            i += 2
        else:
            if capacity >= 0:
                if j >= capacity:
                    return -1
                out[j] = c
            j += 1
        i += 1
    if capacity >= 0:
        if j >= capacity:
            return -1
        out[j] = quote
    j += 1
    return j


# Parse a Python format specifier into 9 output words:
# [fill_len (0 => use fill_ascii), fill_ascii, align, sign, alternate, width,
#  grouping, prec, type]. Returns 0 on success, -2 on invalid spec, -3 on
# width/precision overflow, -1 on bad arguments.
def rt_fmt_parse_spec(spec: ptr[u8], n: int, is_str: int,
                      fields: ptr[int], capacity: int) -> int:
    if n < 0 or capacity < 9:
        return -1
    fill_len = 0
    fill_ascii = 32
    align = 60 if is_str != 0 else 62
    sign = 0
    alternate = 0
    width = 0
    grouping = 0
    prec = -1
    ftype = 0
    i = 0
    explicit_align = 0
    cp_len = 0
    if i < n:
        lead: int = spec[0]
        if lead < 128:
            cp_len = 1
        elif (lead & 224) == 192:
            cp_len = 2
        elif (lead & 240) == 224:
            cp_len = 3
        elif (lead & 248) == 240:
            cp_len = 4
        else:
            cp_len = 1
        if cp_len > n:
            cp_len = n
    if cp_len > 0 and i + cp_len < n:
        next_c: int = spec[i + cp_len]
        if next_c == 60 or next_c == 62 or next_c == 94 or next_c == 61:
            fill_len = cp_len
            align = next_c
            explicit_align = 1
            i += cp_len + 1
    if explicit_align == 0 and i < n:
        c0: int = spec[i]
        if c0 == 60 or c0 == 62 or c0 == 94 or c0 == 61:
            align = c0
            explicit_align = 1
            i += 1
    if i < n:
        cs: int = spec[i]
        if cs == 43 or cs == 45 or cs == 32:
            sign = cs
            i += 1
    if i < n and spec[i] == 35:
        alternate = 1
        i += 1
    if i < n and spec[i] == 48:
        fill_len = 0
        fill_ascii = 48
        if explicit_align == 0:
            align = 61
        i += 1
    while i < n and spec[i] >= 48 and spec[i] <= 57:
        if width > 214748363:
            return -3
        width = width * 10 + (spec[i] - 48)
        i += 1
    if i < n and (spec[i] == 44 or spec[i] == 95):
        grouping = spec[i]
        i += 1
    if i < n and spec[i] == 46:
        i += 1
        prec = 0
        while i < n and spec[i] >= 48 and spec[i] <= 57:
            if prec > 214748363:
                return -3
            prec = prec * 10 + (spec[i] - 48)
            i += 1
    if i < n:
        ftype = spec[i]
        i += 1
    if i != n:
        return -2
    fields[0] = fill_len
    fields[1] = fill_ascii
    fields[2] = align
    fields[3] = sign
    fields[4] = alternate
    fields[5] = width
    fields[6] = grouping
    fields[7] = prec
    fields[8] = ftype
    return 0


# Format an unsigned 64-bit integer in base 2/8/10/16 with optional grouping.
def rt_fmt_uint_group(value: u64, base: int, upper: int, group_char: int,
                      out: ptr[u8], capacity: int) -> int:
    if capacity < -1:
        return -1
    if base != 2 and base != 8 and base != 10 and base != 16:
        return -1
    ub: u64 = 10
    gsize = 3
    if base == 2:
        ub = 2
        gsize = 4
    elif base == 8:
        ub = 8
        gsize = 4
    elif base == 16:
        ub = 16
        gsize = 4
    digits = 1
    x: u64 = value
    while x >= ub:
        x = x // ub
        digits += 1
    seps = ((digits - 1) // gsize) if group_char != 0 else 0
    total = digits + seps
    if capacity == -1:
        return total
    if capacity < total:
        return -1
    pos = total - 1
    grp = 0
    x = value
    while pos >= 0:
        d: int = x % ub
        x = x // ub
        if d < 10:
            out[pos] = 48 + d
        else:
            out[pos] = (55 + d) if upper != 0 else (87 + d)
        pos -= 1
        grp += 1
        if group_char != 0 and pos >= 0 and grp == gsize:
            out[pos] = group_char
            pos -= 1
            grp = 0
    return total


# Pad and assemble [sign][prefix][body] according to meta:
# [sign_byte, prefix_kind (0 none, 1 0b, 2 0o, 3 0x, 4 0X),
#  fill_len (1..4), align, width, body_units].
def rt_fmt_pad_write(body: ptr[u8], body_bytes: int, fill: ptr[u8], meta: ptr[int],
                     out: ptr[u8], capacity: int) -> int:
    if body_bytes < 0 or capacity < -1:
        return -1
    sign_byte = meta[0]
    prefix_kind = meta[1]
    fill_len = meta[2]
    align = meta[3]
    width = meta[4]
    body_units = meta[5]
    if fill_len < 1 or fill_len > 4 or body_units < 0:
        return -1
    sl = 1 if sign_byte != 0 else 0
    pl = 2 if (prefix_kind >= 1 and prefix_kind <= 4) else 0
    total_units = sl + pl + body_units
    pad = (width - total_units) if width > total_units else 0
    base_bytes = sl + pl + body_bytes
    max_int = 9223372036854775807
    if pad > 0 and pad > (max_int - base_bytes) // fill_len:
        return -1
    total_bytes = base_bytes + pad * fill_len
    if capacity == -1:
        return total_bytes
    if capacity < total_bytes:
        return -1
    left_pad = 0
    eq_pad = 0
    right_pad = 0
    if align == 62:
        left_pad = pad
    elif align == 94:
        left_pad = pad // 2
        right_pad = pad - left_pad
    elif align == 61:
        eq_pad = pad
    else:
        right_pad = pad
    pos = 0
    k = 0
    while k < left_pad:
        j = 0
        while j < fill_len:
            out[pos] = fill[j]
            pos += 1
            j += 1
        k += 1
    if sl != 0:
        out[pos] = sign_byte
        pos += 1
    if pl != 0:
        out[pos] = 48
        if prefix_kind == 1:
            out[pos + 1] = 98
        elif prefix_kind == 2:
            out[pos + 1] = 111
        elif prefix_kind == 3:
            out[pos + 1] = 120
        else:
            out[pos + 1] = 88
        pos += 2
    k = 0
    while k < eq_pad:
        j = 0
        while j < fill_len:
            out[pos] = fill[j]
            pos += 1
            j += 1
        k += 1
    j = 0
    while j < body_bytes:
        out[pos] = body[j]
        pos += 1
        j += 1
    k = 0
    while k < right_pad:
        j = 0
        while j < fill_len:
            out[pos] = fill[j]
            pos += 1
            j += 1
        k += 1
    return pos
