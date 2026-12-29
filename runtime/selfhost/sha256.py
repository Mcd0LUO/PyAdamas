# Pure SHA-256 compression block and lowercase hex writer (runtime/rt_hash.c).
# hw[0..8) holds hash state h; hw[8..72) serves as message schedule scratch w.
# k[0..64) holds read-only SHA-256 round constants; block[0..64) holds one block.
def rt_sha256_block(hw: ptr[u32], k: ptr[u32], block: ptr[u8]) -> int:
    mask: u64 = 4294967295
    i = 0
    while i < 16:
        b0: u64 = block[i * 4]
        b1: u64 = block[i * 4 + 1]
        b2: u64 = block[i * 4 + 2]
        b3: u64 = block[i * 4 + 3]
        hw[8 + i] = ((b0 << 24) | (b1 << 16) | (b2 << 8) | b3) & mask
        i += 1
    while i < 64:
        x: u64 = hw[8 + i - 15]
        y: u64 = hw[8 + i - 2]
        xr7: u64 = ((x >> 7) | (x << 25)) & mask
        xr18: u64 = ((x >> 18) | (x << 14)) & mask
        s0: u64 = (xr7 ^ xr18 ^ (x >> 3)) & mask
        yr17: u64 = ((y >> 17) | (y << 15)) & mask
        yr19: u64 = ((y >> 19) | (y << 13)) & mask
        s1: u64 = (yr17 ^ yr19 ^ (y >> 10)) & mask
        w16: u64 = hw[8 + i - 16]
        w7: u64 = hw[8 + i - 7]
        hw[8 + i] = (w16 + s0 + w7 + s1) & mask
        i += 1
    a: u64 = hw[0]
    b: u64 = hw[1]
    c: u64 = hw[2]
    d: u64 = hw[3]
    e: u64 = hw[4]
    f: u64 = hw[5]
    g: u64 = hw[6]
    hh: u64 = hw[7]
    i = 0
    while i < 64:
        er6: u64 = ((e >> 6) | (e << 26)) & mask
        er11: u64 = ((e >> 11) | (e << 21)) & mask
        er25: u64 = ((e >> 25) | (e << 7)) & mask
        s1b: u64 = (er6 ^ er11 ^ er25) & mask
        ne: u64 = (e ^ mask) & mask
        ch: u64 = ((e & f) ^ (ne & g)) & mask
        ki: u64 = k[i]
        wi: u64 = hw[8 + i]
        t1: u64 = (hh + s1b + ch + ki + wi) & mask
        ar2: u64 = ((a >> 2) | (a << 30)) & mask
        ar13: u64 = ((a >> 13) | (a << 19)) & mask
        ar22: u64 = ((a >> 22) | (a << 10)) & mask
        s0b: u64 = (ar2 ^ ar13 ^ ar22) & mask
        maj: u64 = ((a & b) ^ (a & c) ^ (b & c)) & mask
        t2: u64 = (s0b + maj) & mask
        hh = g
        g = f
        f = e
        e = (d + t1) & mask
        d = c
        c = b
        b = a
        a = (t1 + t2) & mask
        i += 1
    h0: u64 = hw[0]
    h1: u64 = hw[1]
    h2: u64 = hw[2]
    h3: u64 = hw[3]
    h4: u64 = hw[4]
    h5: u64 = hw[5]
    h6: u64 = hw[6]
    h7: u64 = hw[7]
    hw[0] = (h0 + a) & mask
    hw[1] = (h1 + b) & mask
    hw[2] = (h2 + c) & mask
    hw[3] = (h3 + d) & mask
    hw[4] = (h4 + e) & mask
    hw[5] = (h5 + f) & mask
    hw[6] = (h6 + g) & mask
    hw[7] = (h7 + hh) & mask
    return 0


def rt_sha256_hex(dig: ptr[u8], n: int, out: ptr[u8], cap: int) -> int:
    i = 0
    while i < n:
        v: int = dig[i]
        hi = (v >> 4) & 15
        lo = v & 15
        hc = 48 + hi
        if hi >= 10:
            hc = 87 + hi
        lc = 48 + lo
        if lo >= 10:
            lc = 87 + lo
        if i * 2 < cap:
            out[i * 2] = hc
        if i * 2 + 1 < cap:
            out[i * 2 + 1] = lc
        i += 1
    return n * 2
