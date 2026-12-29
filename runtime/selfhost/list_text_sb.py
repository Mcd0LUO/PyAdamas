# Pure string-builder capacity/copy/delta leaf kernels (runtime/rt_list_text.c).
def rt_sb_grow_cap(cur_cap: int, need_bytes: int) -> int:
    ncap = cur_cap * 2
    if ncap < 1:
        ncap = 1
    while ncap * 8 < need_bytes:
        ncap *= 2
    return ncap


def rt_sb_copy_bytes(src: ptr[u8], n: int, off: int, dst: ptr[u8], cap: int) -> int:
    i = 0
    while i < n and off + i < cap:
        dst[off + i] = src[i]
        i += 1
    return off + n


def rt_sb_delta_pub(pub: int, byte_len: int) -> int:
    return pub - byte_len
