# Pure MT19937 kernels matching CPython _randommodule.c and runtime/rt_random.c.
# Uses ptr[u32] (32-bit unsigned element pointer) for the 624-word state vector.
def rt_mt_seed_i64(state: ptr[u32], seed: int) -> int:
    s_u: u64 = seed
    n: u64 = (0 - s_u) if seed < 0 else s_u
    key0: u32 = 0
    key1: u32 = 0
    key_len = 1
    if n != 0:
        key0 = n & 4294967295
        hi: u64 = (n >> 32) & 4294967295
        if hi != 0:
            key1 = hi
            key_len = 2
    state[0] = 19650218
    idx = 1
    while idx < 624:
        prev: u32 = state[idx - 1]
        shifted: u32 = (prev >> 30) & 3
        mixed: u32 = 1812433253 * (prev ^ shifted) + idx
        state[idx] = mixed
        idx += 1
    i = 1
    j = 0
    k = 624
    while k > 0:
        prev: u32 = state[i - 1]
        shifted: u32 = (prev >> 30) & 3
        cur: u32 = state[i]
        kv: u32 = key0 if j == 0 else key1
        val: u32 = (cur ^ ((prev ^ shifted) * 1664525)) + kv + j
        state[i] = val
        i += 1
        j += 1
        if i >= 624:
            state[0] = state[623]
            i = 1
        if j >= key_len:
            j = 0
        k -= 1
    k = 623
    while k > 0:
        prev: u32 = state[i - 1]
        shifted: u32 = (prev >> 30) & 3
        cur: u32 = state[i]
        val: u32 = (cur ^ ((prev ^ shifted) * 1566083941)) - i
        state[i] = val
        i += 1
        if i >= 624:
            state[0] = state[623]
            i = 1
        k -= 1
    state[0] = 2147483648
    return 624


# Advance MT19937 by two words and produce a 53-bit float in [0.0, 1.0).
def rt_mt_next_double(state: ptr[u32], index: int,
                      out_index: ptr[int], capacity: int) -> float:
    if capacity < 1:
        return -1.0
    idx = index
    a: u32 = 0
    b: u32 = 0
    step = 0
    while step < 2:
        if idx >= 624:
            kk = 0
            while kk < 227:
                y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                mag: u32 = 2567483615 if (y & 1) != 0 else 0
                state[kk] = state[kk + 397] ^ ((y >> 1) & 2147483647) ^ mag
                kk += 1
            while kk < 623:
                y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                mag: u32 = 2567483615 if (y & 1) != 0 else 0
                state[kk] = state[kk - 227] ^ ((y >> 1) & 2147483647) ^ mag
                kk += 1
            y: u32 = (state[623] & 2147483648) | (state[0] & 2147483647)
            mag: u32 = 2567483615 if (y & 1) != 0 else 0
            state[623] = state[396] ^ ((y >> 1) & 2147483647) ^ mag
            idx = 0
        w: u32 = state[idx]
        idx += 1
        w = w ^ ((w >> 11) & 2097151)
        w = w ^ ((w << 7) & 2636928640)
        w = w ^ ((w << 15) & 4022730752)
        w = w ^ ((w >> 18) & 16383)
        if step == 0:
            a = (w >> 5) & 134217727
        else:
            b = (w >> 6) & 67108863
        step += 1
    out_index[0] = idx
    return (a * 67108864.0 + b) * (1.0 / 9007199254740992.0)


# Exact CPython getrandbits word consumption, returning low 64 bits.
def rt_mt_getrandbits(state: ptr[u32], index: int, bits: int,
                      out_index: ptr[int], capacity: int) -> u64:
    if capacity < 1:
        return 0
    idx = index
    if bits <= 0:
        out_index[0] = idx
        return 0
    res: u64 = 0
    left = bits
    shift = 0
    while left > 0:
        if idx >= 624:
            kk = 0
            while kk < 227:
                y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                mag: u32 = 2567483615 if (y & 1) != 0 else 0
                state[kk] = state[kk + 397] ^ ((y >> 1) & 2147483647) ^ mag
                kk += 1
            while kk < 623:
                y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                mag: u32 = 2567483615 if (y & 1) != 0 else 0
                state[kk] = state[kk - 227] ^ ((y >> 1) & 2147483647) ^ mag
                kk += 1
            y: u32 = (state[623] & 2147483648) | (state[0] & 2147483647)
            mag: u32 = 2567483615 if (y & 1) != 0 else 0
            state[623] = state[396] ^ ((y >> 1) & 2147483647) ^ mag
            idx = 0
        w: u32 = state[idx]
        idx += 1
        w = w ^ ((w >> 11) & 2097151)
        w = w ^ ((w << 7) & 2636928640)
        w = w ^ ((w << 15) & 4022730752)
        w = w ^ ((w >> 18) & 16383)
        if left < 32:
            w = (w >> (32 - left)) & 4294967295
        if shift < 64:
            wv: u64 = w
            res = res | (wv << shift)
        shift += 32
        left -= 32
    out_index[0] = idx
    return res


# CPython _randbelow rejection sampling over unsigned 64-bit upper bound n.
def rt_mt_randbelow(state: ptr[u32], index: int, n: u64,
                    out_index: ptr[int], capacity: int) -> u64:
    if capacity < 1:
        return 0
    idx = index
    if n == 0:
        out_index[0] = idx
        return 0
    k = 0
    t: u64 = n
    while t != 0:
        # Mask top bit after shift in case lowering emits arithmetic shift.
        t = (t >> 1) & 9223372036854775807
        k += 1
    while True:
        v: u64 = 0
        if k <= 32:
            if idx >= 624:
                kk = 0
                while kk < 227:
                    y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                    mag: u32 = 2567483615 if (y & 1) != 0 else 0
                    state[kk] = state[kk + 397] ^ ((y >> 1) & 2147483647) ^ mag
                    kk += 1
                while kk < 623:
                    y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                    mag: u32 = 2567483615 if (y & 1) != 0 else 0
                    state[kk] = state[kk - 227] ^ ((y >> 1) & 2147483647) ^ mag
                    kk += 1
                y: u32 = (state[623] & 2147483648) | (state[0] & 2147483647)
                mag: u32 = 2567483615 if (y & 1) != 0 else 0
                state[623] = state[396] ^ ((y >> 1) & 2147483647) ^ mag
                idx = 0
            w: u32 = state[idx]
            idx += 1
            w = w ^ ((w >> 11) & 2097151)
            w = w ^ ((w << 7) & 2636928640)
            w = w ^ ((w << 15) & 4022730752)
            w = w ^ ((w >> 18) & 16383)
            w = (w >> (32 - k)) & 4294967295
            v = w
        else:
            left = k
            shift = 0
            while left > 0:
                if idx >= 624:
                    kk = 0
                    while kk < 227:
                        y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                        mag: u32 = 2567483615 if (y & 1) != 0 else 0
                        state[kk] = state[kk + 397] ^ ((y >> 1) & 2147483647) ^ mag
                        kk += 1
                    while kk < 623:
                        y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                        mag: u32 = 2567483615 if (y & 1) != 0 else 0
                        state[kk] = state[kk - 227] ^ ((y >> 1) & 2147483647) ^ mag
                        kk += 1
                    y: u32 = (state[623] & 2147483648) | (state[0] & 2147483647)
                    mag: u32 = 2567483615 if (y & 1) != 0 else 0
                    state[623] = state[396] ^ ((y >> 1) & 2147483647) ^ mag
                    idx = 0
                w: u32 = state[idx]
                idx += 1
                w = w ^ ((w >> 11) & 2097151)
                w = w ^ ((w << 7) & 2636928640)
                w = w ^ ((w << 15) & 4022730752)
                w = w ^ ((w >> 18) & 16383)
                if left < 32:
                    w = (w >> (32 - left)) & 4294967295
                if shift < 64:
                    wv: u64 = w
                    v = v | (wv << shift)
                shift += 32
                left -= 32
        if v < n:
            out_index[0] = idx
            return v


# Fisher-Yates shuffle matching CPython Random.shuffle.
def rt_mt_shuffle(data: ptr[int], n: int, state: ptr[u32], index: int,
                  out_index: ptr[int], capacity: int) -> int:
    if capacity < 1:
        return -1
    idx = index
    i = n - 1
    while i > 0:
        bound: u64 = i + 1
        k = 0
        t: u64 = bound
        while t != 0:
            t = (t >> 1) & 9223372036854775807
            k += 1
        j = 0
        while True:
            v: u64 = 0
            if k <= 32:
                if idx >= 624:
                    kk = 0
                    while kk < 227:
                        y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                        mag: u32 = 2567483615 if (y & 1) != 0 else 0
                        state[kk] = state[kk + 397] ^ ((y >> 1) & 2147483647) ^ mag
                        kk += 1
                    while kk < 623:
                        y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                        mag: u32 = 2567483615 if (y & 1) != 0 else 0
                        state[kk] = state[kk - 227] ^ ((y >> 1) & 2147483647) ^ mag
                        kk += 1
                    y: u32 = (state[623] & 2147483648) | (state[0] & 2147483647)
                    mag: u32 = 2567483615 if (y & 1) != 0 else 0
                    state[623] = state[396] ^ ((y >> 1) & 2147483647) ^ mag
                    idx = 0
                w: u32 = state[idx]
                idx += 1
                w = w ^ ((w >> 11) & 2097151)
                w = w ^ ((w << 7) & 2636928640)
                w = w ^ ((w << 15) & 4022730752)
                w = w ^ ((w >> 18) & 16383)
                w = (w >> (32 - k)) & 4294967295
                v = w
            else:
                left = k
                shift = 0
                while left > 0:
                    if idx >= 624:
                        kk = 0
                        while kk < 227:
                            y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                            mag: u32 = 2567483615 if (y & 1) != 0 else 0
                            state[kk] = state[kk + 397] ^ ((y >> 1) & 2147483647) ^ mag
                            kk += 1
                        while kk < 623:
                            y: u32 = (state[kk] & 2147483648) | (state[kk + 1] & 2147483647)
                            mag: u32 = 2567483615 if (y & 1) != 0 else 0
                            state[kk] = state[kk - 227] ^ ((y >> 1) & 2147483647) ^ mag
                            kk += 1
                        y: u32 = (state[623] & 2147483648) | (state[0] & 2147483647)
                        mag: u32 = 2567483615 if (y & 1) != 0 else 0
                        state[623] = state[396] ^ ((y >> 1) & 2147483647) ^ mag
                        idx = 0
                    w: u32 = state[idx]
                    idx += 1
                    w = w ^ ((w >> 11) & 2097151)
                    w = w ^ ((w << 7) & 2636928640)
                    w = w ^ ((w << 15) & 4022730752)
                    w = w ^ ((w >> 18) & 16383)
                    if left < 32:
                        w = (w >> (32 - left)) & 4294967295
                    if shift < 64:
                        wv: u64 = w
                        v = v | (wv << shift)
                    shift += 32
                    left -= 32
            if v < bound:
                j = v
                break
        tmp = data[i]
        data[i] = data[j]
        data[j] = tmp
        i -= 1
    out_index[0] = idx
    return n


def rt_uniform_from(a: float, b: float, u: float) -> float:
    return a + (b - a) * u
