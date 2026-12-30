# Non-leaf self-hosted SHA-256 module replacing bootstrap/runtime_selfhost_sha256.c.
cimport rt_abi as rt


def _sha256_init_k(k: ptr[u32]) -> None:
    k[0] = 0x428a2f98
    k[1] = 0x71374491
    k[2] = 0xb5c0fbcf
    k[3] = 0xe9b5dba5
    k[4] = 0x3956c25b
    k[5] = 0x59f111f1
    k[6] = 0x923f82a4
    k[7] = 0xab1c5ed5
    k[8] = 0xd807aa98
    k[9] = 0x12835b01
    k[10] = 0x243185be
    k[11] = 0x550c7dc3
    k[12] = 0x72be5d74
    k[13] = 0x80deb1fe
    k[14] = 0x9bdc06a7
    k[15] = 0xc19bf174
    k[16] = 0xe49b69c1
    k[17] = 0xefbe4786
    k[18] = 0x0fc19dc6
    k[19] = 0x240ca1cc
    k[20] = 0x2de92c6f
    k[21] = 0x4a7484aa
    k[22] = 0x5cb0a9dc
    k[23] = 0x76f988da
    k[24] = 0x983e5152
    k[25] = 0xa831c66d
    k[26] = 0xb00327c8
    k[27] = 0xbf597fc7
    k[28] = 0xc6e00bf3
    k[29] = 0xd5a79147
    k[30] = 0x06ca6351
    k[31] = 0x14292967
    k[32] = 0x27b70a85
    k[33] = 0x2e1b2138
    k[34] = 0x4d2c6dfc
    k[35] = 0x53380d13
    k[36] = 0x650a7354
    k[37] = 0x766a0abb
    k[38] = 0x81c2c92e
    k[39] = 0x92722c85
    k[40] = 0xa2bfe8a1
    k[41] = 0xa81a664b
    k[42] = 0xc24b8b70
    k[43] = 0xc76c51a3
    k[44] = 0xd192e819
    k[45] = 0xd6990624
    k[46] = 0xf40e3585
    k[47] = 0x106aa070
    k[48] = 0x19a4c116
    k[49] = 0x1e376c08
    k[50] = 0x2748774c
    k[51] = 0x34b0bcb5
    k[52] = 0x391c0cb3
    k[53] = 0x4ed8aa4a
    k[54] = 0x5b9cca4f
    k[55] = 0x682e6ff3
    k[56] = 0x748f82ee
    k[57] = 0x78a5636f
    k[58] = 0x84c87814
    k[59] = 0x8cc70208
    k[60] = 0x90befffa
    k[61] = 0xa4506ceb
    k[62] = 0xbef9a3f7
    k[63] = 0xc67178f2


def _sha256_block(hw: ptr[u32], k: ptr[u32], block: ptr[u8]) -> None:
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


def _sha256_hex(dig: ptr[u8], n: int, out: ptr[u8], cap: int) -> None:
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


def pa_sha256_digest(data: ptr[PaStr]) -> ptr[PaStr]:
    hw: ptr[u32] = rt.malloc(72 * 4)
    k: ptr[u32] = rt.malloc(64 * 4)
    tail: ptr[u8] = rt.malloc(128)
    _sha256_init_k(k)
    hw[0] = 0x6a09e667
    hw[1] = 0xbb67ae85
    hw[2] = 0x3c6ef372
    hw[3] = 0xa54ff53a
    hw[4] = 0x510e527f
    hw[5] = 0x9b05688c
    hw[6] = 0x1f83d9ab
    hw[7] = 0x5be0cd19
    p: ptr[u8] = 0
    n = 0
    if data != 0 and data.data != 0:
        p = data.data
        n = data.len
    p_addr: int = p
    t_addr: int = tail
    total_bits: u64 = n * 8
    off = 0
    while n - off >= 64:
        _sha256_block(hw, k, p_addr + off)
        off += 64
    rem = n - off
    if rem > 0:
        rt.memcpy(tail, p_addr + off, rem)
    tail[rem] = 0x80
    pad = 64 if rem + 1 + 8 <= 64 else 128
    rt.memset(t_addr + rem + 1, 0, pad - rem - 1)
    i = 0
    while i < 8:
        tail[pad - 1 - i] = (total_bits >> (8 * i)) & 255
        i += 1
    _sha256_block(hw, k, tail)
    if pad == 128:
        _sha256_block(hw, k, t_addr + 64)
    out = rt.str_alloc_raw(32)
    d: ptr[u8] = out.data
    i = 0
    while i < 8:
        w: u64 = hw[i]
        d[i * 4] = (w >> 24) & 255
        d[i * 4 + 1] = (w >> 16) & 255
        d[i * 4 + 2] = (w >> 8) & 255
        d[i * 4 + 3] = w & 255
        i += 1
    rt.free(tail)
    rt.free(k)
    rt.free(hw)
    return rt.str_seal_n(out, 32)


def pa_sha256_hex(data: ptr[PaStr]) -> ptr[PaStr]:
    dig = pa_sha256_digest(data)
    rt.pa_rc_inc(dig)
    rt.pa_rc_temp(dig)
    out = rt.str_alloc_raw(64)
    _sha256_hex(dig.data, 32, out.data, 64)
    rt.str_seal_n(out, 64)
    rt.pa_rc_temp_take(dig)
    rt.pa_rc_dec(dig)
    return out
