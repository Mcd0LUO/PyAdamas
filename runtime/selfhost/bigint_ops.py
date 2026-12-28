# Pure leaf kernels for BigInt div1, bitwise ops, shifts, bit length, and base 2/8/16 digits.
# Matches runtime/rt_big.c (base 2^32 little-endian limbs).
# z denotes read-only ptr[u32]; x denotes read-write ptr[u32].
def rt_big_bitlen(a: ptr[u32], na: int) -> int:
    if na <= 0:
        return 0
    top: u32 = a[na - 1]
    bits = (na - 1) * 32
    while top != 0:
        bits += 1
        top = (top >> 1) & 2147483647
    return bits


def rt_mag_div1(q: ptr[u32], a: ptr[u32], na: int, d: u64) -> u64:
    if d == 0 or na <= 0:
        return 0
    rem: u64 = 0
    i = na - 1
    while i >= 0:
        ai: u64 = a[i]
        cur: u64 = (rem << 32) | ai
        qv: u64 = cur // d
        rem = cur % d
        q[i] = qv & 4294967295
        i -= 1
    return rem


# Infinite two's-complement bitwise op (0=and, 1=or, 2=xor).
# sa/sb are 1 when the operand is negative, 0 otherwise.
# Returns signed normalized limb count.
def rt_mag_bitop(out: ptr[u32], a: ptr[u32], na: int, sa: int,
                 b: ptr[u32], nb: int, sb: int, op: int) -> int:
    n = na if na > nb else nb
    n = n + 1
    sr = 0
    if op == 0:
        sr = sa & sb
    elif op == 1:
        sr = sa | sb
    else:
        sr = sa ^ sb
    ca: u64 = 1
    cb: u64 = 1
    i = 0
    while i < n:
        xa: u64 = 0
        if sa != 0:
            ma: u64 = 0
            if i < na:
                ma = a[i]
            va: u64 = (ma ^ 4294967295) + ca
            ca = (va >> 32) & 4294967295
            xa = va & 4294967295
        else:
            if i < na:
                xa = a[i]
        xb: u64 = 0
        if sb != 0:
            mb: u64 = 0
            if i < nb:
                mb = b[i]
            vb: u64 = (mb ^ 4294967295) + cb
            cb = (vb >> 32) & 4294967295
            xb = vb & 4294967295
        else:
            if i < nb:
                xb = b[i]
        rv: u64 = 0
        if op == 0:
            rv = xa & xb
        elif op == 1:
            rv = xa | xb
        else:
            rv = xa ^ xb
        out[i] = rv & 4294967295
        i += 1
    if sr != 0:
        carry: u64 = 1
        i = 0
        while i < n:
            cur: u64 = out[i]
            vv: u64 = (cur ^ 4294967295) + carry
            carry = (vv >> 32) & 4294967295
            out[i] = vv & 4294967295
            i += 1
    k = n
    while k > 0 and out[k - 1] == 0:
        k -= 1
    if k == 0:
        return 0
    if sr != 0:
        return -k
    return k


# out must be zero-initialized with capacity >= na + limb_sh + 1.
# Returns normalized unsigned limb count.
def rt_mag_lshift(out: ptr[u32], a: ptr[u32], na: int, limb_sh: int, bit_sh: int) -> int:
    if na <= 0 or limb_sh < 0 or bit_sh < 0 or bit_sh >= 32:
        return 0
    carry: u64 = 0
    i = 0
    while i < na:
        ai: u64 = a[i]
        cur: u64 = (ai << bit_sh) | carry
        out[i + limb_sh] = cur & 4294967295
        if bit_sh != 0:
            carry = (cur >> 32) & 4294967295
        else:
            carry = 0
        i += 1
    if carry != 0:
        out[na + limb_sh] = carry & 4294967295
    k = na + limb_sh + 1
    while k > 0 and out[k - 1] == 0:
        k -= 1
    return k


# Shifts a right by limb_sh * 32 + bit_sh into out (capacity >= na - limb_sh).
# Returns (stripped_len << 1) | sticky.
def rt_mag_rshift(out: ptr[u32], a: ptr[u32], na: int, limb_sh: int, bit_sh: int) -> int:
    if na <= 0 or limb_sh < 0 or bit_sh < 0 or bit_sh >= 32 or limb_sh >= na:
        return 0
    n = na - limb_sh
    i = 0
    while i < n:
        lo: u64 = a[i + limb_sh]
        cur: u64 = (lo >> bit_sh) & 4294967295
        if bit_sh != 0 and i + limb_sh + 1 < na:
            hi: u64 = a[i + limb_sh + 1]
            cur = cur | (hi << (32 - bit_sh))
        out[i] = cur & 4294967295
        i += 1
    sticky = 0
    j = 0
    while j < limb_sh and sticky == 0:
        if a[j] != 0:
            sticky = 1
        j += 1
    if sticky == 0 and bit_sh != 0:
        low: u32 = a[limb_sh]
        mask: u32 = (1 << bit_sh) - 1
        if (low & mask) != 0:
            sticky = 1
    k = n
    while k > 0 and out[k - 1] == 0:
        k -= 1
    return (k << 1) | sticky


def rt_big_to_base_digits(a: ptr[u32], na: int, bits_per: int, ndig: int,
                          out: ptr[u8], cap: int) -> int:
    if ndig < 0 or cap < ndig:
        return -1
    if bits_per != 1 and bits_per != 3 and bits_per != 4:
        return -1
    mask: u64 = (1 << bits_per) - 1
    j = 0
    while j < ndig:
        bitpos = j * bits_per
        idx = bitpos >> 5
        off = bitpos & 31
        w: u64 = 0
        if idx < na:
            ai: u64 = a[idx]
            w = (ai >> off) & 4294967295
        if off != 0 and idx + 1 < na:
            hi: u64 = a[idx + 1]
            w = w | (hi << (32 - off))
        v: int = w & mask
        if v < 10:
            out[ndig - 1 - j] = v + 48
        else:
            out[ndig - 1 - j] = v + 87
        j += 1
    return ndig
