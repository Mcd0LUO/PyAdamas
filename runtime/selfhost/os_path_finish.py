# Pure POSIX path kernels for remaining os.path wrappers (runtime/rt_os_path.c).
# flags bit0: current output non-empty; bit1: ends with '/'; bit2: part is absolute.
def rt_path_join_append(part: ptr[u8], n: int, cur: int, flags: int, out: ptr[u8], cap: int) -> int:
    if n < 0 or cur < 0 or cap < 0:
        return -1
    start = cur
    if (flags & 4) != 0:
        start = 0
    elif (flags & 1) != 0 and (flags & 2) == 0:
        if start >= cap:
            return -1
        out[start] = 47
        start += 1
    if n > cap - start:
        return -1
    i = 0
    while i < n:
        out[start + i] = part[i]
        i += 1
    return start + n


# Write path relative to start from normalized absolute byte paths.
# capacity -1 measures the exact byte length without writing.
def rt_path_relpath_write(path: ptr[u8], pn: int, start: ptr[u8], sn: int,
                          out: ptr[u8], cap: int) -> int:
    if pn < 0 or sn < 0 or cap < -1:
        return -1
    pi = 0
    si = 0
    p_common = 0
    s_common = 0
    while True:
        while si < sn and start[si] == 47:
            si += 1
        while pi < pn and path[pi] == 47:
            pi += 1
        if si >= sn or pi >= pn:
            p_common = pi
            s_common = si
            break
        ss = si
        ps = pi
        while si < sn and start[si] != 47:
            si += 1
        while pi < pn and path[pi] != 47:
            pi += 1
        sl = si - ss
        pl = pi - ps
        if sl != pl:
            p_common = ps
            s_common = ss
            break
        j = 0
        same = 1
        while j < sl:
            if start[ss + j] != path[ps + j]:
                same = 0
                break
            j += 1
        if same == 0:
            p_common = ps
            s_common = ss
            break
    total = 0
    pos = s_common
    while pos < sn:
        while pos < sn and start[pos] == 47:
            pos += 1
        if pos >= sn:
            break
        if total > 0:
            total += 1
        total += 2
        while pos < sn and start[pos] != 47:
            pos += 1
    pos = p_common
    while pos < pn:
        while pos < pn and path[pos] == 47:
            pos += 1
        if pos >= pn:
            break
        if total > 0:
            total += 1
        begin = pos
        while pos < pn and path[pos] != 47:
            pos += 1
        total += pos - begin
    if total == 0:
        total = 1
    if cap == -1:
        return total
    if cap < total:
        return -1
    w = 0
    pos = s_common
    while pos < sn:
        while pos < sn and start[pos] == 47:
            pos += 1
        if pos >= sn:
            break
        if w > 0:
            out[w] = 47
            w += 1
        out[w] = 46
        w += 1
        out[w] = 46
        w += 1
        while pos < sn and start[pos] != 47:
            pos += 1
    pos = p_common
    while pos < pn:
        while pos < pn and path[pos] == 47:
            pos += 1
        if pos >= pn:
            break
        if w > 0:
            out[w] = 47
            w += 1
        while pos < pn and path[pos] != 47:
            out[w] = path[pos]
            w += 1
            pos += 1
    if w == 0:
        out[0] = 46
        w = 1
    return w


# Expand leading '~' using home; has_home 0 keeps the input unchanged.
def rt_path_expand_user(src: ptr[u8], n: int, home: ptr[u8], hn: int, has_home: int,
                        out: ptr[u8], cap: int) -> int:
    if n < 0 or hn < 0 or cap < -1:
        return -1
    expand = 0
    if n > 0 and src[0] == 126:
        i = 1
        while i < n and src[i] != 47:
            i += 1
        if i == 1 and has_home != 0:
            expand = 1
    if expand == 0:
        if cap == -1:
            return n
        if cap < n:
            return -1
        i = 0
        while i < n:
            out[i] = src[i]
            i += 1
        return n
    total = hn + (n - 1)
    if cap == -1:
        return total
    if cap < total:
        return -1
    i = 0
    while i < hn:
        out[i] = home[i]
        i += 1
    j = 1
    while j < n:
        out[i] = src[j]
        i += 1
        j += 1
    return total
