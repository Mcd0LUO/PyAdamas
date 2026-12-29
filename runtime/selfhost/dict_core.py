def rt_dict_big_fits_i64(limbs: ptr[u32], nd: int, out: ptr[int], cap: int) -> int:
    if cap < 1:
        return 0
    n: int = nd
    neg: int = 0
    if nd < 0:
        n = 0 - nd
        neg = 1
    if n == 0:
        out[0] = 0
        return 1
    if n > 2:
        return 0
    v: u64 = 0
    i: int = n - 1
    while i >= 0:
        lo: u64 = limbs[i]
        v = (v << 32) | (lo & 4294967295)
        i -= 1
    if neg != 0:
        lim_neg: u64 = 9223372036854775808
        if v > lim_neg:
            return 0
        out[0] = 0 - v
        return 1
    lim_pos: u64 = 9223372036854775807
    if v > lim_pos:
        return 0
    out[0] = v
    return 1


def rt_dict_big_hash(limbs: ptr[u32], nd: int) -> u64:
    und: u64 = nd
    h: u64 = 1469598103934665603 ^ und
    n: int = nd
    if nd < 0:
        n = 0 - nd
    i: int = 0
    while i < n:
        w: u64 = limbs[i]
        h = (h ^ (w & 4294967295)) * 1099511628211
        i += 1
    h = h ^ ((h >> 30) & 17179869183)
    h = h * 13787848793156543929
    h = h ^ ((h >> 27) & 137438953471)
    h = h * 10723151780598845931
    h = h ^ ((h >> 31) & 8589934591)
    return h


def rt_dict_idx_make(hash_val: u64, e: int) -> int:
    tag: u64 = (hash_val >> 56) & 255
    ent: u64 = (e + 1) & 16777215
    return (tag << 24) | ent


def rt_dict_place_slot(index: ptr[u32], icap: int, hash_val: u64) -> int:
    if icap <= 0 or (icap & (icap - 1)) != 0:
        return -1
    mask: int = icap - 1
    i: int = hash_val & mask
    tomb: int = -1
    steps: int = 0
    while steps < icap:
        slot: u32 = index[i]
        if slot == 0:
            if tomb >= 0:
                return tomb
            return i
        if slot == 4294967295 and tomb < 0:
            tomb = i
        i = (i + 1) & mask
        steps += 1
    return -1


def rt_dict_lookup_slot(index: ptr[u32], icap: int, hash_val: u64, target_e: int) -> int:
    if icap <= 0 or (icap & (icap - 1)) != 0:
        return -1
    mask: int = icap - 1
    i: int = hash_val & mask
    steps: int = 0
    while steps < icap:
        slot: u32 = index[i]
        if slot != 4294967295:
            e: int = (slot & 16777215) - 1
            if e == target_e:
                return i
        i = (i + 1) & mask
        steps += 1
    return -1


def rt_dict_resize_icap(length: int, itomb: int, icap: int) -> int:
    if (length + itomb + 1) * 3 >= icap * 2:
        nic: int = icap
        if (length + 1) * 3 >= icap * 2:
            nic = icap * 2
            if nic < 64:
                nic = 64
        elif length * 2 >= icap:
            nic = icap * 2
        return nic
    return 0


def rt_dict_reserve_icap(n: int, icap: int) -> int:
    if n <= 0:
        return 0
    need: int = n + (n >> 1) + 1
    nic: int = icap
    if nic <= 0:
        nic = 8
    while nic < need:
        nic = nic * 2
    if nic > icap:
        return nic
    return 0


def rt_dict_own_to_list_kind(own: int) -> int:
    if own == 1:
        return 1
    if own == 0:
        return 0
    return 2
