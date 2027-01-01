# Non-leaf self-hosted MT19937 random module replacing bootstrap/runtime_selfhost_random.c.
# Uses two 8-byte .bss globals emitted by compile_module() (pa_sh_rng_ptr, pa_sh_rng_ready).
cimport rt_abi as rt

# PyAdamasRandom layout: mt[624] (2496 bytes) + index: int64 (8 bytes) = 2504 bytes.
# PYADAMAS_RC_OBJ_RANDOM = 25


def _rng_state(r: int) -> ptr[u32]:
    p: ptr[u32] = r
    return p


def _rng_idx_ptr(r: int) -> ptr[int]:
    p: ptr[int] = r + 2496
    return p


def _rng_twist(state: ptr[u32]) -> None:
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


def _rng_next_u32(r: int) -> u32:
    state = _rng_state(r)
    idx_p = _rng_idx_ptr(r)
    idx = idx_p[0]
    if idx >= 624:
        _rng_twist(state)
        idx = 0
    w: u32 = state[idx]
    idx_p[0] = idx + 1
    w = w ^ ((w >> 11) & 2097151)
    w = w ^ ((w << 7) & 2636928640)
    w = w ^ ((w << 15) & 4022730752)
    w = w ^ ((w >> 18) & 16383)
    return w


def _rng_seed_i64(r: int, seed: int) -> None:
    state = _rng_state(r)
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
    idx_p: ptr[int] = _rng_idx_ptr(r)
    idx_p[0] = 624


def _rng_next_double(r: int) -> float:
    a: u32 = (_rng_next_u32(r) >> 5) & 134217727
    b: u32 = (_rng_next_u32(r) >> 6) & 67108863
    return (a * 67108864.0 + b) * (1.0 / 9007199254740992.0)


def _rng_getrandbits_u64(r: int, bits: int) -> u64:
    if bits <= 0:
        return 0
    res: u64 = 0
    left = bits
    shift = 0
    while left > 0:
        w: u32 = _rng_next_u32(r)
        if left < 32:
            w = (w >> (32 - left)) & 4294967295
        if shift < 64:
            wv: u64 = w
            res = res | (wv << shift)
        shift += 32
        left -= 32
    return res


def _rng_randbelow(r: int, n: u64) -> u64:
    if n == 0:
        return 0
    k = 0
    t: u64 = n
    while t != 0:
        t = (t >> 1) & 9223372036854775807
        k += 1
    while True:
        v: u64 = _rng_getrandbits_u64(r, k)
        if v < n:
            return v


def _rng_randbelow_full64(r: int) -> u64:
    # CPython draws getrandbits(65) and rejects values with bit 64 set.
    while True:
        w0: u32 = _rng_next_u32(r)
        w1: u32 = _rng_next_u32(r)
        top: u32 = _rng_next_u32(r) >> 31
        if top == 0:
            hi: u64 = w1
            lo: u64 = w0
            return (hi << 32) | lo


def _rng_time_seed(r: int) -> None:
    tp: ptr[PaTimespec] = rt.malloc(16)
    rt.clock_gettime(0, tp)
    sec: u64 = tp.tv_sec
    nsec: u64 = tp.tv_nsec
    rt.free(tp)
    pid: u64 = rt.getpid()
    x: u64 = nsec ^ (sec << 20) ^ (pid << 40)
    _rng_seed_i64(r, (x >> 1) & 9223372036854775807)


def _global_rng() -> int:
    g: int = rt.pa_sh_rng_ptr
    if g == 0:
        g = rt.calloc(2504, 1)
        if g == 0:
            rt.panic_c("out of memory")
        rt.pa_sh_rng_ptr = g
    if rt.pa_sh_rng_ready == 0:
        _rng_time_seed(g)
        rt.pa_sh_rng_ready = 1
    return g


def _rng_of(r: int) -> int:
    return r if r != 0 else _global_rng()


def _own_kind(k: int) -> int:
    return 0 if k == 4 else k


def _kind_heap(k: int) -> int:
    if k == 0 or k == 1 or k == 4:
        return k
    return 2


def _own_inc(own: int, v: int) -> None:
    if v == 0:
        return
    if own == 1:
        rt.pa_rc_inc(v)
    elif own == 2:
        rt.pa_rc_inc_unknown(v)


def _own_dec(own: int, v: int) -> None:
    if v == 0:
        return
    if own == 1:
        rt.pa_rc_dec(v)
    elif own == 2:
        rt.pa_rc_dec_unknown(v)


# ── Exports ──────────────────────────────────────────────────────────────────
def pa_random_new_i64(seed: int) -> int:
    r: int = rt.rc_alloc(2504, 0, 0, 25)
    _rng_seed_i64(r, seed)
    return r


def pa_random_new_auto() -> int:
    r: int = rt.rc_alloc(2504, 0, 0, 25)
    _rng_time_seed(r)
    return r


def pa_random_seed_i64(r: int, seed: int) -> None:
    _rng_seed_i64(r, seed)


def pa_random_seed_auto(r: int) -> None:
    _rng_time_seed(r)


def pa_random_new(seed: int) -> int:
    if seed == -9223372036854775807 - 1:
        return pa_random_new_auto()
    return pa_random_new_i64(seed)


def pa_random_seed(r: int, seed: int) -> None:
    if seed == -9223372036854775807 - 1:
        _rng_time_seed(r)
    else:
        _rng_seed_i64(r, seed)


def pa_random_next(r: int) -> float:
    return _rng_next_double(r)


def pa_random_randint(r: int, a: int, b: int) -> int:
    if a > b:
        rt.pa_raise_c("ValueError", "empty range for randrange()")
    au: u64 = a
    bu: u64 = b
    width: u64 = bu - au + 1
    if width == 0:
        total: u64 = au + _rng_randbelow_full64(r)
        lo: int = total & 9223372036854775807
        if (total >> 63) != 0:
            return lo + (-9223372036854775807 - 1)
        return lo
    return au + _rng_randbelow(r, width)


def pa_random_choice(r: int, seq: ptr[PaList]) -> int:
    if seq == 0 or seq.len == 0:
        rt.pa_raise_c("IndexError", "cannot choose from an empty sequence")
    idx = _rng_randbelow(r, seq.len)
    data: ptr[int] = seq.data
    return data[idx]


def pa_random_uniform(r: int, a: float, b: float) -> float:
    return a + (b - a) * _rng_next_double(r)


def pa_random_shuffle(r: int, seq: ptr[PaList]) -> None:
    if seq.elem_kind == 2:
        rt.pa_list_drop_bits(seq)
    n = seq.len
    if n <= 1:
        return
    data: ptr[int] = seq.data
    i = n - 1
    while i > 0:
        j = _rng_randbelow(r, i + 1)
        tmp = data[i]
        data[i] = data[j]
        data[j] = tmp
        i -= 1


def pa_random_gseed_i64(seed: int) -> None:
    g = _global_rng()
    _rng_seed_i64(g, seed)
    rt.pa_sh_rng_ready = 1


def pa_random_gseed_auto() -> None:
    g = _global_rng()
    _rng_time_seed(g)
    rt.pa_sh_rng_ready = 1


def pa_random_gseed(seed: int) -> None:
    if seed == -9223372036854775807 - 1:
        pa_random_gseed_auto()
    else:
        pa_random_gseed_i64(seed)


def pa_random_gnext() -> float:
    return _rng_next_double(_global_rng())


def pa_random_grandint(a: int, b: int) -> int:
    return pa_random_randint(_global_rng(), a, b)


def pa_random_gchoice(seq: ptr[PaList]) -> int:
    return pa_random_choice(_global_rng(), seq)


def pa_random_guniform(a: float, b: float) -> float:
    return pa_random_uniform(_global_rng(), a, b)


def pa_random_gshuffle(seq: ptr[PaList]) -> None:
    pa_random_shuffle(_global_rng(), seq)


def pa_random_randrange(r: int, a: int, b: int, step: int) -> int:
    g = _rng_of(r)
    if step == 0:
        rt.pa_raise_c("ValueError", "zero step for randrange()")
    au: u64 = a
    bu: u64 = b
    if step > 0:
        if b <= a:
            rt.pa_raise_c("ValueError", "empty range for randrange()")
        su: u64 = step
        width: u64 = bu - au
        n: u64 = (width - 1) // su + 1
        k: u64 = _rng_randbelow(g, n)
        return au + su * k
    if b >= a:
        rt.pa_raise_c("ValueError", "empty range for randrange()")
    # Compute |step| in u64 to avoid signed overflow when step == INT64_MIN.
    su2: u64 = 0
    su2 = su2 - step
    width2: u64 = au - bu
    n2: u64 = (width2 - 1) // su2 + 1
    k2: u64 = _rng_randbelow(g, n2)
    return au - su2 * k2


def pa_random_randbytes(n: int) -> ptr[PaStr]:
    if n < 0:
        rt.pa_raise_c("ValueError", "negative argument not allowed")
    s = rt.str_alloc_raw(n)
    p: ptr[u8] = s.data
    if n > 0:
        g = _global_rng()
        k = n * 8
        words = (k - 1) // 32 + 1
        i = 0
        while i < words:
            rv: u32 = _rng_next_u32(g)
            if i == words - 1:
                rv = (rv >> (32 * words - k)) & 4294967295
            b = 0
            while b < 4:
                idx = i * 4 + b
                if idx >= n:
                    break
                p[idx] = (rv >> (8 * b)) & 255
                b += 1
            i += 1
    return rt.str_seal_n(s, n)


def pa_random_getrandbits(r: int, k: int) -> int:
    if k < 0:
        rt.pa_raise_c("ValueError", "number of bits must be greater than zero")
    if k > 63:
        rt.pa_raise_c("ValueError", "number of bits must be at most 63")
    g = _rng_of(r)
    bits: u64 = _rng_getrandbits_u64(g, k)
    return bits & 9223372036854775807


def pa_random_gnormalvariate(mu: float, sigma: float) -> float:
    while True:
        u1 = pa_random_gnext()
        u2 = 1.0 - pa_random_gnext()
        z = 1.7155277699214135 * (u1 - 0.5) / u2
        zz = z * z / 4.0
        if zz <= -rt.log(u2):
            return mu + z * sigma


def pa_random_ggammavariate(alpha: float, beta: float) -> float:
    if alpha <= 0.0 or beta <= 0.0:
        rt.pa_raise_c("ValueError", "gammavariate: alpha and beta must be > 0.0")
    if alpha > 1.0:
        ainv = rt.sqrt(2.0 * alpha - 1.0)
        bbb = alpha - 1.3862943611198906
        ccc = alpha + ainv
        while True:
            u1 = pa_random_gnext()
            if not (u1 > 1e-7 and u1 < 0.9999999):
                continue
            u2 = 1.0 - pa_random_gnext()
            v = rt.log(u1 / (1.0 - u1)) / ainv
            x = alpha * rt.exp(v)
            z = u1 * u1 * u2
            r = bbb + ccc * v - x
            if r + 2.504077396776274 - 4.5 * z >= 0.0 or r >= rt.log(z):
                return x * beta
    elif alpha == 1.0:
        return -rt.log(1.0 - pa_random_gnext()) * beta
    else:
        while True:
            u = pa_random_gnext()
            b = (2.718281828459045 + alpha) / 2.718281828459045
            p = b * u
            x = rt.pow(p, 1.0 / alpha) if p <= 1.0 else -rt.log((b - p) / alpha)
            u1 = pa_random_gnext()
            if p > 1.0:
                if u1 <= rt.pow(x, alpha - 1.0):
                    return x * beta
            elif u1 <= rt.exp(-x):
                return x * beta


def pa_random_gbetavariate(alpha: float, beta: float) -> float:
    y = pa_random_ggammavariate(alpha, 1.0)
    if y != 0.0:
        return y / (y + pa_random_ggammavariate(beta, 1.0))
    return 0.0


def pa_random_glognormvariate(mu: float, sigma: float) -> float:
    return rt.exp(pa_random_gnormalvariate(mu, sigma))


def pa_random_gparetovariate(alpha: float) -> float:
    u = 1.0 - pa_random_gnext()
    return rt.pow(u, -1.0 / alpha)


def pa_random_gweibullvariate(alpha: float, beta: float) -> float:
    u = 1.0 - pa_random_gnext()
    return alpha * rt.pow(-rt.log(u), 1.0 / beta)


def pa_random_gauss(r: int, mu: float, sigma: float) -> float:
    g = _rng_of(r)
    u1 = _rng_next_double(g)
    u2 = _rng_next_double(g)
    if u1 < 1e-300:
        u1 = 1e-300
    z = rt.sqrt(-2.0 * rt.log(u1)) * rt.cos(6.283185307179586 * u2)
    return mu + sigma * z


def pa_random_expovariate(r: int, lambd: float) -> float:
    if lambd <= 0.0:
        rt.pa_raise_c("ValueError", "lambda must be positive")
    u = _rng_next_double(_rng_of(r))
    if u <= 0.0:
        u = 1e-300
    return -rt.log(u) / lambd


def pa_random_triangular(r: int, low: float, high: float, mode: float) -> float:
    if high < low:
        rt.pa_raise_c("ValueError", "high must be >= low")
    if mode < low or mode > high:
        rt.pa_raise_c("ValueError", "mode must be between low and high")
    u = _rng_next_double(_rng_of(r))
    c = (mode - low) / (high - low)
    if u > c:
        u = 1.0 - u
        c = 1.0 - c
        tmp = low
        low = high
        high = tmp
    return low + (high - low) * rt.sqrt(u * c)


def _sample_setsize(k: int) -> int:
    if k <= 5:
        return 21
    x = rt.log(float(k) * 3.0) / rt.log(4.0)
    c = int(rt.ceil(x))
    p = 1
    i = 0
    while i < c and p < 2305843009213693951:
        p *= 4
        i += 1
    return 21 + p


def pa_random_sample(r: int, seq: ptr[PaList], k: int) -> ptr[PaList]:
    n = seq.len if seq != 0 else 0
    if k < 0:
        rt.pa_raise_c("ValueError", "sample size must be non-negative")
    if k > n:
        rt.pa_raise_c("ValueError", "sample larger than population")
    g = _rng_of(r)
    if n > _sample_setsize(k):
        cap = 8
        while cap < k * 2:
            cap *= 2
        tab: ptr[int] = rt.malloc(8 * cap)
        if tab == 0:
            rt.panic_c("out of memory")
        i = 0
        while i < cap:
            tab[i] = -1
            i += 1
        ek = seq.elem_kind
        out = rt.pa_list_new(k, ek)
        rt.pa_rc_inc(out)
        rt.pa_rc_temp(out)
        sdata: ptr[int] = seq.data
        ok = _own_kind(ek)
        hk = _kind_heap(ek)
        i = 0
        while i < k:
            j = _rng_randbelow(g, n)
            while True:
                ju: u64 = j
                h = ((ju * 0x9e3779b97f4a7c15) >> 40) & (cap - 1)
                while tab[h] != -1 and tab[h] != j:
                    h = (h + 1) & (cap - 1)
                if tab[h] == -1:
                    tab[h] = j
                    break
                j = _rng_randbelow(g, n)
            v = sdata[j]
            _own_inc(ok, v)
            rt.pa_list_append(out, v, hk)
            i += 1
        rt.pa_rc_temp_take(out)
        rt.pa_rc_dec(out)
        rt.free(tab)
        return out
    pool = rt.pa_list_copy(seq)
    sel: ptr[int] = 0
    if k > 0:
        sel = rt.malloc(8 * k)
        if sel == 0:
            rt.panic_c("out of memory")
    pdata: ptr[int] = pool.data
    i = 0
    while i < k:
        j = _rng_randbelow(g, n - i)
        sel[i] = pdata[j]
        pdata[j] = pdata[n - i - 1]
        i += 1
    i = 0
    while i < k:
        pdata[i] = sel[i]
        i += 1
    if sel != 0:
        rt.free(sel)
    ek = pool.elem_kind
    i = k
    while i < n:
        _own_dec(ek, pdata[i])
        i += 1
    pool.len = k
    return pool


def pa_random_choices(r: int, seq: ptr[PaList], k: int) -> ptr[PaList]:
    n = seq.len if seq != 0 else 0
    if n == 0:
        rt.pa_raise_c("IndexError", "Cannot choose from an empty sequence")
    if k < 0:
        rt.pa_raise_c("ValueError", "number of choices must be non-negative")
    g = _rng_of(r)
    ek = seq.elem_kind
    out = rt.pa_list_new(k, ek)
    sdata: ptr[int] = seq.data
    ok = _own_kind(ek)
    hk = _kind_heap(ek)
    i = 0
    while i < k:
        j = int(_rng_next_double(g) * float(n))
        if j >= n:
            j = n - 1
        v = sdata[j]
        _own_inc(ok, v)
        rt.pa_list_append(out, v, hk)
        i += 1
    return out
