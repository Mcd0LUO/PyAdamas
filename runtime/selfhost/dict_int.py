# Pure leaf kernels for integer dict/set SplitMix64 hashing and open-addressed lookup.
# Matches mix64 and dict_lookup in runtime/rt_dict.c.
def rt_mix64(x: u64) -> u64:
    h: u64 = x ^ ((x >> 30) & 17179869183)
    h = h * 13787848793156543929
    h = h ^ ((h >> 27) & 137438953471)
    h = h * 10723151780598845931
    h = h ^ ((h >> 31) & 8589934591)
    if h == 0:
        return 1
    return h


# Probe open-addressed index table (uint32 slots) and 32-byte entries (4 words each:
# [hash, key, val, prev_next]). Returns entry index or -1 when absent.
def rt_dict_lookup_i64(index: ptr[u32], entries: ptr[int], icap: int,
                       key: int, hash_val: int) -> int:
    if icap <= 0 or (icap & (icap - 1)) != 0:
        return -1
    mask = icap - 1
    htag = (hash_val >> 56) & 255
    i = hash_val & mask
    steps = 0
    while steps < icap:
        slot: u32 = index[i]
        if slot == 0:
            return -1
        if slot != 4294967295:
            stag: int = (slot >> 24) & 255
            if stag == htag:
                e: int = (slot & 16777215) - 1
                base = e * 4
                if entries[base] == hash_val and entries[base + 1] == key:
                    return e
        i = (i + 1) & mask
        steps += 1
    return -1
