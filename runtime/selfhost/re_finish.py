# Pure regex VM primitives for runtime/rt_re.c.
def rt_re_is_word(c: int) -> int:
    if c >= 48 and c <= 57:
        return 1
    if c >= 65 and c <= 90:
        return 1
    if c >= 97 and c <= 122:
        return 1
    if c == 95:
        return 1
    return 0


def rt_re_fold_eq(a: int, b: int) -> int:
    if a >= 65 and a <= 90:
        a += 32
    if b >= 65 and b <= 90:
        b += 32
    if a == b:
        return 1
    return 0


# UTF-8 advance width with 1-byte fallback on invalid sequences.
def rt_re_utf8_step(s: ptr[u8], pos: int, n: int) -> int:
    if pos < 0 or pos >= n:
        return 1
    b = s[pos]
    if b < 128:
        return 1
    w = 1
    if b >= 194 and b <= 223:
        w = 2
    elif b >= 224 and b <= 239:
        w = 3
    elif b >= 240 and b <= 244:
        w = 4
    else:
        return 1
    if pos + w > n:
        return 1
    i = 1
    while i < w:
        if (s[pos + i] & 192) != 128:
            return 1
        i += 1
    return w


# Character-class bitmap membership for 0..255.
def rt_re_test_bit(cls: ptr[u8], c: int) -> int:
    if c < 0 or c > 255:
        return 0
    return (cls[c >> 3] >> (c & 7)) & 1
