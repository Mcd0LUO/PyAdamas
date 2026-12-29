def rt_list_norm_idx(i: int, n: int) -> int:
    if i < 0:
        i = i + n
    if i < 0 or i >= n:
        return -1
    return i


def rt_list_grow_cap(cur: int, need: int) -> int:
    ncap: int = cur
    if ncap <= 0:
        ncap = 4
    while ncap < need:
        ncap = ncap * 2
    return ncap


def rt_list_prep_plan(kind: int, vk: int, vh: int, out: ptr[int], cap: int) -> int:
    if cap < 3:
        return -1
    if kind == 4 and vk != 4:
        if vk == 0:
            out[0] = 4
            out[1] = 0
            out[2] = 0
            return 0
        if vk == 2:
            out[0] = 4
            out[1] = 0
            out[2] = -2
            return 0
        return -1
    nk: int = kind
    track: int = 0
    if kind == 3:
        if vk == 2:
            if vh != 0:
                nk = 1
            else:
                nk = 0
        else:
            nk = vk
    elif vk == 2:
        vhb: int = 0
        if vh != 0:
            vhb = 1
        khb: int = 0
        if kind == 1:
            khb = 1
        if kind != 2 and (kind == 4 or khb != vhb):
            if kind == 0 or kind == 4:
                track = 1
            nk = 2
    elif kind != vk:
        if kind == 0 or kind == 4:
            track = 1
        nk = 2
    out[0] = nk
    out[1] = track
    out[2] = nk
    return 0


def rt_list_store_kind_plan(kind: int, heap: int, vh: int, has_bits: int,
                            out: ptr[int], cap: int) -> int:
    if cap < 5:
        return -1
    k: int = kind
    if k == 3:
        k = 2
    if k == 2:
        out[0] = 2
        out[1] = 0
        out[2] = 0
        if has_bits != 0:
            out[3] = 1
        else:
            out[3] = 0
        if vh != 0:
            out[4] = 1
        else:
            out[4] = 0
        return 0
    conflict: int = 0
    if heap == 2:
        vhb: int = 0
        if vh != 0:
            vhb = 1
        khb: int = 0
        if k == 1:
            khb = 1
        if k == 4 or khb != vhb:
            conflict = 1
    elif k != heap:
        conflict = 1
    if conflict != 0:
        out[0] = 2
        if k == 0 or k == 4:
            out[1] = 1
        else:
            out[1] = 0
        if k == 4:
            out[2] = 1
        else:
            out[2] = 0
        if has_bits != 0 or k == 4:
            out[3] = 1
        else:
            out[3] = 0
        if vh != 0:
            out[4] = 1
        else:
            out[4] = 0
        return 1
    out[0] = k
    out[1] = 0
    out[2] = 0
    out[3] = 0
    out[4] = 0
    return 0


def rt_list_bits_set_range(bits: ptr[u32], lo: int, hi: int) -> int:
    if lo >= hi:
        return 0
    i: int = lo
    while i < hi and (i & 31) != 0:
        widx: int = i >> 5
        mask: u32 = 1 << (i & 31)
        cur: u32 = bits[widx]
        bits[widx] = cur | mask
        i = i + 1
    while i + 32 <= hi:
        bits[i >> 5] = 4294967295
        i = i + 32
    while i < hi:
        widx2: int = i >> 5
        mask2: u32 = 1 << (i & 31)
        cur2: u32 = bits[widx2]
        bits[widx2] = cur2 | mask2
        i = i + 1
    return hi - lo


def rt_list_fill_words(dst: ptr[int], n: int, v: int) -> int:
    i: int = 0
    while i < n:
        dst[i] = v
        i = i + 1
    return n


def rt_list_slice_reuse_ok(same: int, rc: int, old_kind: int, has_bits: int,
                           heap: int, src_kind: int, lo: int, hi: int,
                           src_len: int, old_cap: int) -> int:
    if same != 0 or rc != 1:
        return 0
    if old_kind != 0 or has_bits != 0:
        return 0
    if heap != 0 or src_kind != 0:
        return 0
    if lo < 0 or lo > hi or hi > src_len:
        return 0
    if hi - lo > old_cap:
        return 0
    return 1


def rt_list_dyn_arg_ok(got: int, want: int) -> int:
    if want == 3:
        if got == 0 or got == 4:
            return 0
        return 1
    if got != 2 and got != 3 and got != want:
        return 0
    return 1
