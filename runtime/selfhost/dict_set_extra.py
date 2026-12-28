# Pure leaf kernels for string dicts/sets, dense strmaps, float hashing, and order walks.
# Matches rt_dict_str.c, rt_dict_layout.h, and rt_dict.c.
def rt_dict_probe_tag(index: ptr[u32], icap: int, hash_val: u64, start: int) -> int:
    if icap <= 0 or (icap & (icap - 1)) != 0:
        return -1
    mask = icap - 1
    htag: u64 = (hash_val >> 56) & 255
    i = start & mask
    steps = 0
    while steps < icap:
        slot: u32 = index[i]
        if slot == 0:
            return -1
        if slot != 4294967295:
            stag: u64 = (slot >> 24) & 255
            if stag == htag:
                return i
        i = (i + 1) & mask
        steps += 1
    return -1


def rt_dict_str_eq(a: ptr[u8], b: ptr[u8], n: int) -> int:
    if n < 0:
        return 0
    i = 0
    while i < n:
        if a[i] != b[i]:
            return 0
        i += 1
    return 1


def rt_hash_f64_core(bits: u64) -> int:
    sign: u64 = (bits >> 63) & 1
    exp: int = (bits >> 52) & 2047
    frac: u64 = bits & 4503599627370495
    if exp == 0 and frac == 0:
        return 1
    x: u64 = bits
    unbiased = exp - 1023
    if unbiased >= 0 and unbiased <= 52:
        shift = 52 - unbiased
        if shift == 0 or (frac & ((1 << shift) - 1)) == 0:
            mag: u64 = (frac | 4503599627370496) >> shift
            if sign != 0:
                x = 0 - mag
            else:
                x = mag
    elif unbiased >= 53 and unbiased <= 62:
        mag: u64 = (frac | 4503599627370496) << (unbiased - 52)
        if sign != 0:
            x = 0 - mag
        else:
            x = mag
    elif unbiased == 63 and sign != 0 and frac == 0:
        x = 9223372036854775808
    h: u64 = x ^ ((x >> 30) & 17179869183)
    h = h * 13787848793156543929
    h = h ^ ((h >> 27) & 137438953471)
    h = h * 10723151780598845931
    h = h ^ ((h >> 31) & 8589934591)
    if h == 0:
        return 1
    return h


# Walk insertion-order doubly linked list in 32-byte entries ([hash, key, val, prev_next]).
# Returns filled count on success, -1 on overflow/corrupt index, -2 on length mismatch.
def rt_dict_order_walk(entries: ptr[int], head: int, length: int, cap: int,
                       out: ptr[u32], out_cap: int) -> int:
    i = 0
    e = head
    while e >= 0:
        if i >= cap or i >= out_cap or e >= cap:
            return -1
        out[i] = e & 4294967295
        i += 1
        packed = entries[e * 4 + 3]
        nxt = (packed >> 32) & 4294967295
        if nxt >= 2147483648:
            nxt -= 4294967296
        e = nxt
    if i != length:
        return -2
    return i
