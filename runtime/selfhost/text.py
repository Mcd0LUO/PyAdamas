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


# out is a fresh, disjoint payload. C owns the trailing NUL and publication.
def rt_concat(a: ptr[u8], n: int, b: ptr[u8], m: int, out: ptr[u8], capacity: int) -> int:
    if n < 0 or m < 0 or capacity < n or capacity - n < m:
        return -1
    i = 0
    while i < n:
        out[i] = a[i]
        i += 1
    j = 0
    while j < m:
        out[n + j] = b[j]
        j += 1
    return n + m


# start is a byte offset; step and count are in code points. A capacity of
# -1 measures without writing. Both passes walk exactly the selected range.
def rt_slice(data: ptr[u8], size: int, start: int, step: int, count: int, out: ptr[u8], capacity: int) -> int:
    if count < 0 or count > size or step == 0 or capacity < -1:
        return -1
    pos = start
    written = 0
    remaining = count
    while remaining > 0:
        if pos < 0 or pos >= size:
            return -1
        end = pos + 1
        while end < size and (data[end] & 192) == 128:
            end += 1
        width = end - pos
        if width > 4:
            return -1
        if capacity >= 0:
            if width > capacity - written:
                return -1
            i = 0
            while i < width:
                out[written + i] = data[pos + i]
                i += 1
        written += width
        remaining -= 1
        if remaining == 0:
            break
        if step > 0:
            pos = end
            skip = step - 1
            while skip > 0 and pos < size:
                pos += 1
                while pos < size and (data[pos] & 192) == 128:
                    pos += 1
                skip -= 1
        else:
            back = step
            while back < 0:
                if pos == 0:
                    return -1
                pos -= 1
                while pos > 0 and (data[pos] & 192) == 128:
                    pos -= 1
                back += 1
    return written


def rt_bytes_slice(data: ptr[u8], size: int, start: int, step: int, out: ptr[u8], count: int) -> int:
    if count < 0 or count > size or step == 0:
        return -1
    i = 0
    at = start
    while i < count:
        if at < 0 or at >= size:
            return -1
        out[i] = data[at]
        i += 1
        if i < count:
            at += step
    return count


def rt_hex(data: ptr[u8], size: int, out: ptr[u8], capacity: int) -> int:
    if size < 0 or capacity < size or capacity - size < size:
        return -1
    i = 0
    while i < size:
        byte: int = data[i]
        high = byte >> 4
        low = byte & 15
        out[i * 2] = high + (48 if high < 10 else 87)
        out[i * 2 + 1] = low + (48 if low < 10 else 87)
        i += 1
    return size * 2


# Method operation numbers follow pa_str_method. Preserve non-ASCII bytes.
def rt_case(data: ptr[u8], size: int, op: int, out: ptr[u8], capacity: int) -> int:
    if size < 0 or size > capacity:
        return -1
    i = 0
    word = True
    while i < size:
        c: int = data[i]
        lower = c >= 97 and c <= 122
        upper = c >= 65 and c <= 90
        if lower:
            if op == 0 or op == 36 or (op == 21 and i == 0) or (op == 22 and word):
                c -= 32
        elif upper:
            if op == 1 or op == 36 or (op == 21 and i != 0) or (op == 22 and not word):
                c += 32
        # As in the C title path, a UTF-8 code point clears word-start state.
        word = c < 128 and not (lower or upper)
        out[i] = c
        i += 1
    return size


# Return the number of bytes removed at one end. A negative set length
# denotes default ASCII whitespace, not an explicit empty set.
def rt_trim(data: ptr[u8], size: int, chars: ptr[u8], length: int, right: int) -> int:
    removed = 0
    while removed < size:
        pos = size - 1 - removed if right else removed
        c = data[pos]
        if length < 0:
            if c != 32 and not (c >= 9 and c <= 13):
                break
        else:
            j = 0
            while j < length:
                if c == chars[j]:
                    break
                j += 1
            if j == length:
                break
        removed += 1
    return removed


# Capacity -1 counts non-overlapping matches; the fill pass returns bytes.
def rt_replace(data: ptr[u8], size: int, old: ptr[u8], m: int, new: ptr[u8], n: int,
               limit: int, binary: int, out: ptr[u8], capacity: int) -> int:
    if size < 0 or m < 0 or n < 0 or capacity < -1:
        return -1
    pos = 0
    hits = 0
    written = 0
    while pos <= size:
        match = False
        if limit < 0 or hits < limit:
            if m == 0:
                # Bytes permit every gap. Text skips UTF-8 continuation bytes.
                match = binary != 0 or pos == size or (data[pos] & 192) != 128
            elif m <= size - pos:
                j = 0
                while j < m:
                    if data[pos + j] != old[j]:
                        break
                    j += 1
                match = j == m
        elif capacity == -1:
            break
        if match:
            hits += 1
            if capacity >= 0:
                if n > capacity - written:
                    return -1
                k = 0
                while k < n:
                    out[written + k] = new[k]
                    k += 1
                written += n
            if m != 0:
                pos += m
                continue
        if pos == size:
            break
        if capacity >= 0:
            if written >= capacity:
                return -1
            out[written] = data[pos]
            written += 1
        pos += 1
    return hits if capacity == -1 else written


# Convert a byte offset in a normalized UTF-8 search window to a character
# index. An offset on a continuation byte must not become a reported hit.
def rt_cp_index(data: ptr[u8], size: int, hit: int) -> int:
    if hit < 0 or hit > size:
        return -1
    if hit < size and (data[hit] & 192) == 128:
        return -1
    count = 0
    i = 0
    while i < hit:
        if (data[i] & 192) != 128:
            count += 1
        i += 1
    return count


# KMP. scratch belongs to this invocation and holds m signed word offsets.
def rt_kmp(data: ptr[u8], size: int, pat: ptr[u8], m: int, op: int, scratch: ptr[int], slots: int) -> int:
    if m <= 0 or slots < m or size < m:
        return 0 if op == 16 else -1
    scratch[0] = 0
    k = 0
    i = 1
    while i < m:
        while k > 0 and pat[k] != pat[i]:
            k = scratch[k - 1]
        if pat[k] == pat[i]:
            k += 1
        scratch[i] = k
        i += 1
    result = 0 if op == 16 else -1
    k = 0
    i = 0
    while i < size:
        while k > 0 and pat[k] != data[i]:
            k = scratch[k - 1]
        if pat[k] == data[i]:
            k += 1
        i += 1
        if k == m:
            if op == 12:
                return i - m
            if op == 16:
                result += 1
                k = 0
            else:
                # Reverse search must retain overlapping matches.
                result = i - m
                k = scratch[m - 1]
    return result


# Skip one run of ASCII whitespace or one token; do not retain the input.
def rt_run_end(data: ptr[u8], size: int, start: int, spaces: int) -> int:
    if start < 0 or start > size:
        return -1
    pos = start
    while pos < size:
        c = data[pos]
        white = c == 32 or (c >= 9 and c <= 13)
        if white != (spaces != 0):
            break
        pos += 1
    return pos
