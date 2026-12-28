# All buffers are borrowed for the call. Lengths and offsets are byte counts.
def rt_equal(a: ptr[u8], b: ptr[u8], n: int) -> int:
    i = 0
    while i < n:
        if a[i] != b[i]:
            return 0
        i += 1
    return 1


def rt_compare(a: ptr[u8], n: int, b: ptr[u8], m: int) -> int:
    i = 0
    while i < n and i < m:
        x = a[i]
        y = b[i]
        if x != y:
            return -1 if x < y else 1
        i += 1
    if n == m:
        return 0
    return -1 if n < m else 1


# The adapter bounds the needle for searches. Affixes need only one comparison.
def rt_match(a: ptr[u8], n: int, b: ptr[u8], m: int, op: int) -> int:
    last = n - m
    if op == 14 or op == 15:
        if last < 0:
            return 0
        offset = last if op == 15 else 0
        j = 0
        while j < m:
            if a[offset + j] != b[j]:
                return 0
            j += 1
        return 1
    if m == 0:
        if op == 16:
            return n + 1
        return n if op == 13 else 0
    i = 0
    result = 0 if op == 16 else -1
    while i <= last:
        k = 0
        while k < m:
            if a[i + k] != b[k]:
                break
            k += 1
        if k == m:
            if op == 12:
                return i
            if op == 16:
                result += 1
                i += m
                continue
            result = i
        i += 1
    return result


# Non-ASCII character classification is delegated to the original method.
def rt_classify(data: ptr[u8], n: int, op: int) -> int:
    if n == 0:
        return 1 if op == 34 else 0
    cased = 0
    i = 0
    while i < n:
        c = data[i]
        if c >= 128:
            return 0 if op == 34 else -1
        digit = c >= 48 and c <= 57
        upper = c >= 65 and c <= 90
        lower = c >= 97 and c <= 122
        if op == 23 and not digit:
            return 0
        if op == 24 and not (upper or lower):
            return 0
        if op == 25 and c != 32 and not (c >= 9 and c <= 13):
            return 0
        if op == 28 and not (digit or upper or lower):
            return 0
        if upper or lower:
            if (op == 26 and lower) or (op == 27 and upper):
                return 0
            cased = 1
        i += 1
    if op == 26 or op == 27:
        return cased
    return 1


# Decode a single character using the runtime lead-byte and truncation rules.
def rt_decode(data: ptr[u8], size: int) -> int:
    first = data[0]
    width = 1
    if first >= 192 and first < 224:
        width = 2
    elif first >= 224 and first < 240:
        width = 3
    elif first >= 240 and first < 248:
        width = 4
    if width > size:
        width = size
    if width <= 1:
        return first
    result = first & (127 >> width)
    i = 1
    while i < width:
        result = (result << 6) | (data[i] & 63)
        i += 1
    return result


# Return packed little-endian bytes, with width in bits 32..39.
def rt_encode(cp: int) -> int:
    if cp < 128:
        return (1 << 32) | cp
    last = 128 | (cp & 63)
    if cp < 2048:
        return (2 << 32) | 192 | (cp >> 6) | (last << 8)
    middle = 128 | ((cp >> 6) & 63)
    if cp < 65536:
        return (3 << 32) | 224 | (cp >> 12) | (middle << 8) | (last << 16)
    second = 128 | ((cp >> 12) & 63)
    lead = (240 | (cp >> 18)) & 255
    return (4 << 32) | lead | (second << 8) | (middle << 16) | (last << 24)


# Small results stay in a word; C retains allocation, sealing and ownership.
def rt_concat(a: ptr[u8], n: int, b: ptr[u8], m: int) -> int:
    packed = 0
    i = 0
    while i < n:
        byte: int = a[i]
        packed |= byte << (8 * i)
        i += 1
    j = 0
    while j < m:
        second_byte: int = b[j]
        packed |= second_byte << (8 * (n + j))
        j += 1
    return packed


def rt_slice(data: ptr[u8], start: int, step: int, count: int) -> int:
    packed = 0
    i = 0
    while i < count:
        byte: int = data[start + step * i]
        packed |= byte << (8 * i)
        i += 1
    return packed
