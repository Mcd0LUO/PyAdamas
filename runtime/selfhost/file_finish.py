# Pure file mode, access flag and byte-equality decisions for runtime/rt_file.c.
def rt_file_mode_parse(mode: ptr[u8], n: int) -> int:
    base: int = 0
    plus: int = 0
    binm: int = 0
    text: int = 0
    i: int = 0
    while i < n:
        c: int = mode[i]
        if c == 114 or c == 119 or c == 97 or c == 120:
            if base != 0:
                return -2
            if c == 114:
                base = 1
            elif c == 119:
                base = 2
            elif c == 97:
                base = 3
            else:
                base = 4
        elif c == 43:
            plus = 1
        elif c == 98:
            binm = 1
        elif c == 116:
            text = 1
        else:
            return -1
        i += 1
    if base == 0:
        return -3
    if binm != 0 and text != 0:
        return -4
    return base | (plus << 8) | (binm << 9)


def rt_file_access_flags(base: int, plus: int) -> int:
    readable: int = 0
    writable: int = 0
    if base == 1 or plus != 0:
        readable = 1
    if base != 1 or plus != 0:
        writable = 1
    return readable | (writable << 1)


def rt_file_newline_mode(binm: int, newline: int) -> int:
    if binm != 0:
        return 1
    if newline < 0 or newline > 4:
        return 0
    return newline


def rt_file_bytes_eq(a: ptr[u8], an: int, b: ptr[u8], bn: int) -> int:
    if an != bn:
        return 0
    i: int = 0
    while i < an:
        if a[i] != b[i]:
            return 0
        i += 1
    return 1
