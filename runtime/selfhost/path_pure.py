# Pure POSIX PurePosixPath string kernels (runtime/rt_path.c).
def rt_path_norm_posix(s: ptr[u8], n: int, out: ptr[u8], cap: int) -> int:
    if n <= 0:
        if cap > 0:
            out[0] = 46  # '.'
        return 1
    absolute = 0
    if s[0] == 47:
        absolute = 1
    i = 0
    k = 0
    any_seg = 0
    while i < n:
        while i < n and s[i] == 47:
            i += 1
        st = i
        while i < n and s[i] != 47:
            i += 1
        seg_len = i - st
        if seg_len == 0:
            continue
        if seg_len == 1 and s[st] == 46:
            continue
        if any_seg != 0 or absolute != 0:
            if k < cap:
                out[k] = 47
            k += 1
        j = 0
        while j < seg_len:
            if k < cap:
                out[k] = s[st + j]
            k += 1
            j += 1
        any_seg = 1
    if k == 0:
        if k < cap:
            if absolute != 0:
                out[k] = 47
            else:
                out[k] = 46
        k += 1
    return k


def rt_path_last_seg_posix(s: ptr[u8], n: int) -> int:
    end = n
    while end > 0 and s[end - 1] == 47:
        end -= 1
    i = end
    while i > 0 and s[i - 1] != 47:
        i -= 1
    return i


def rt_path_parent_cut_posix(s: ptr[u8], n: int) -> int:
    end = n
    while end > 0 and s[end - 1] == 47:
        end -= 1
    i = end
    while i > 0 and s[i - 1] != 47:
        i -= 1
    cut = i
    while cut > 1 and s[cut - 1] == 47:
        cut -= 1
    return cut


def rt_path_suffix_cut_posix(s: ptr[u8], n: int) -> int:
    start = n
    end = n
    while end > 0 and s[end - 1] == 47:
        end -= 1
    start = end
    while start > 0 and s[start - 1] != 47:
        start -= 1
    i = end - 1
    while i > start:
        if s[i] == 46:
            return i
        i -= 1
    return end


def rt_path_has_slash(s: ptr[u8], n: int) -> int:
    i = 0
    while i < n:
        if s[i] == 47:
            return 1
        i += 1
    return 0


def rt_path_rel_prefix_len(s: ptr[u8], n: int, base: ptr[u8], bn: int) -> int:
    while bn > 0 and base[bn - 1] == 47:
        bn -= 1
    if n < bn:
        return -1
    i = 0
    while i < bn:
        if s[i] != base[i]:
            return -1
        i += 1
    if n > bn and s[bn] != 47:
        return -1
    if bn < n:
        return bn + 1
    return n
