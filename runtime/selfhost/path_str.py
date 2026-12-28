# Pure POSIX byte-scanning and normalization kernels for os.path and Path.
# Borrowed input buffers are read-only; output buffers are write-only with trailing capacity.
def rt_path_isabs(data: ptr[u8], n: int) -> int:
    if n <= 0:
        return 0
    return 1 if data[0] == 47 else 0


def rt_path_last_slash(data: ptr[u8], n: int) -> int:
    i = n - 1
    while i >= 0:
        if data[i] == 47:
            return i
        i -= 1
    return -1


# Strip trailing '/' unless the entire prefix is root slashes.
def rt_path_head_len(data: ptr[u8], end: int) -> int:
    if end <= 0:
        return 0
    n = end
    while n > 0 and data[n - 1] == 47:
        n -= 1
    return n if n > 0 else end


# Return split index for os.path.splitext; leading dots only are not extensions.
def rt_path_splitext_cut(data: ptr[u8], n: int) -> int:
    if n <= 0:
        return 0
    sep = n - 1
    while sep >= 0:
        if data[sep] == 47:
            break
        sep -= 1
    dot = -1
    i = n - 1
    while i > sep:
        if data[i] == 46:
            dot = i
            break
        i -= 1
    if dot > sep:
        k = sep + 1
        while k < dot and data[k] == 46:
            k += 1
        if k < dot:
            return dot
    return n


# Return byte length of the common prefix of a[0..an), b[0..bn), bounded by limit.
def rt_path_common_len(a: ptr[u8], an: int, b: ptr[u8], bn: int, limit: int) -> int:
    n = limit
    if an < n:
        n = an
    if bn < n:
        n = bn
    if n <= 0:
        return 0
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


# Back off n to a UTF-8 code-point leading byte without reading past size.
def rt_path_utf8_lead(data: ptr[u8], size: int, n: int) -> int:
    if n <= 0:
        return 0
    if n >= size:
        return size
    pos = n
    while pos > 0 and (data[pos] & 192) == 128:
        pos -= 1
    return pos


# Scan POSIX path components into interleaved (start, len) pairs in segs.
# segs holds 2 * slot_cap signed words. Returns component count, -1 if slot_cap
# is insufficient, or -2 on invalid arguments.
def rt_path_norm_scan(src: ptr[u8], n: int, segs: ptr[int], slot_cap: int) -> int:
    if n < 0 or slot_cap < 0:
        return -2
    initial = 0
    if n > 0 and src[0] == 47:
        initial = 2 if (n > 1 and src[1] == 47 and (n < 3 or src[2] != 47)) else 1
    i = 0
    cnt = 0
    while i < n:
        while i < n and src[i] == 47:
            i += 1
        start = i
        while i < n and src[i] != 47:
            i += 1
        length = i - start
        if length == 0 or (length == 1 and src[start] == 46):
            continue
        is_dotdot = length == 2 and src[start] == 46 and src[start + 1] == 46
        if is_dotdot:
            top_is_dotdot = False
            if cnt > 0:
                ts = segs[(cnt - 1) * 2]
                tl = segs[(cnt - 1) * 2 + 1]
                top_is_dotdot = tl == 2 and src[ts] == 46 and src[ts + 1] == 46
            if cnt > 0 and not top_is_dotdot:
                cnt -= 1
                continue
            if initial == 0 or top_is_dotdot:
                if cnt >= slot_cap:
                    return -1
                segs[cnt * 2] = start
                segs[cnt * 2 + 1] = length
                cnt += 1
            continue
        if cnt >= slot_cap:
            return -1
        segs[cnt * 2] = start
        segs[cnt * 2 + 1] = length
        cnt += 1
    return cnt


# Write a normalized POSIX path from (start, len) pairs; capacity -1 measures only.
def rt_path_norm_write(src: ptr[u8], n: int, segs: ptr[int], cnt: int,
                       out: ptr[u8], capacity: int) -> int:
    if n < 0 or cnt < 0 or capacity < -1:
        return -1
    initial = 0
    if n > 0 and src[0] == 47:
        initial = 2 if (n > 1 and src[1] == 47 and (n < 3 or src[2] != 47)) else 1
    total = initial
    k = 0
    while k < cnt:
        seg_start = segs[k * 2]
        seg_len = segs[k * 2 + 1]
        if seg_start < 0 or seg_len < 0 or seg_start > n - seg_len:
            return -1
        total += seg_len + (1 if k > 0 else 0)
        k += 1
    if total == 0:
        if capacity == -1:
            return 1
        if capacity < 1:
            return -1
        out[0] = 46
        return 1
    if capacity == -1:
        return total
    if capacity < total:
        return -1
    pos = 0
    k = 0
    while k < initial:
        out[pos] = 47
        pos += 1
        k += 1
    k = 0
    while k < cnt:
        if k > 0:
            out[pos] = 47
            pos += 1
        seg_start = segs[k * 2]
        seg_len = segs[k * 2 + 1]
        j = 0
        while j < seg_len:
            out[pos] = src[seg_start + j]
            pos += 1
            j += 1
        k += 1
    return pos


# Compute PurePosixPath (start, dot, end) for name, suffix, and stem.
# Matches rt_path.c: trailing slashes are ignored and a leading dot is not a suffix.
def rt_path_pure_cut(data: ptr[u8], n: int, out: ptr[int], capacity: int) -> int:
    if n < 0 or capacity < 3:
        return -1
    end = n
    while end > 0 and data[end - 1] == 47:
        end -= 1
    start = end
    while start > 0 and data[start - 1] != 47:
        start -= 1
    dot = end
    i = end - 1
    while i > start:
        if data[i] == 46:
            dot = i
            break
        i -= 1
    out[0] = start
    out[1] = dot
    out[2] = end
    return 3
