# Pure leaf kernels for remaining BigInt operations: Knuth Algorithm D
# multi-limb division helpers, float conversion bit extraction, and text
# integer parsing/accumulation. Matches runtime/rt_big.c (base 2^32 limbs).
# z denotes read-only ptr[u32]; x denotes read-write ptr[u32].
def rt_mag_lshift_bits(out: ptr[u32], a: ptr[u32], n: int, s: int) -> int:
    if n <= 0 or s < 0 or s >= 32:
        return 0
    if s == 0:
        i = 0
        while i < n:
            out[i] = a[i]
            i += 1
        return 0
    carry: u64 = 0
    i = 0
    while i < n:
        ai: u64 = a[i]
        cur: u64 = (ai << s) | carry
        out[i] = cur & 4294967295
        carry = (cur >> 32) & 4294967295
        i += 1
    return carry & 4294967295


def rt_mag_rshift_bits(out: ptr[u32], u: ptr[u32], m: int, s: int) -> int:
    if m <= 0 or s < 0 or s >= 32:
        return 0
    if s == 0:
        i = 0
        while i < m:
            out[i] = u[i]
            i += 1
        return m
    mask: u64 = (1 << s) - 1
    rs = 32 - s
    i = m - 1
    while i >= 0:
        lo: u64 = u[i]
        hi: u64 = u[i + 1]
        cur: u64 = ((lo >> s) & 4294967295) | ((hi & mask) << rs)
        out[i] = cur & 4294967295
        i -= 1
    return m


# One Knuth Algorithm D quotient-digit step using pure 64-bit arithmetic.
# Requires m >= 2, j >= 0, v[m - 1] >= 2^31, len(u) >= j + m + 1.
def rt_mag_knuth_step(u: ptr[u32], v: ptr[u32], m: int, j: int) -> u64:
    if m < 2 or j < 0:
        return 0
    vm1: u64 = v[m - 1]
    if vm1 == 0:
        return 0
    uhi: u64 = u[j + m]
    ulo: u64 = u[j + m - 1]
    num: u64 = (uhi << 32) | ulo
    qhat: u64 = num // vm1
    rhat: u64 = num % vm1
    vm2: u64 = v[m - 2]
    um2: u64 = u[j + m - 2]
    while True:
        too_big = 0
        if qhat > 4294967295:
            too_big = 1
        else:
            lhs: u64 = qhat * vm2
            rhs: u64 = (rhat << 32) | um2
            if lhs > rhs:
                too_big = 1
        if too_big == 0:
            break
        qhat -= 1
        rhat += vm1
        if rhat > 4294967295:
            break
    carry: u64 = 0
    borrow = 0
    i = 0
    while i < m:
        vi: u64 = v[i]
        p: u64 = qhat * vi + carry
        carry = (p >> 32) & 4294967295
        plo: int = p & 4294967295
        ui: int = u[j + i]
        t = ui - plo - borrow
        u[j + i] = t & 4294967295
        if t < 0:
            borrow = 1
        else:
            borrow = 0
        i += 1
    utop: int = u[j + m]
    cs: int = carry
    t = utop - cs - borrow
    u[j + m] = t & 4294967295
    if t < 0:
        qhat -= 1
        c: u64 = 0
        i = 0
        while i < m:
            ua: u64 = u[j + i]
            va: u64 = v[i]
            sm: u64 = ua + va + c
            u[j + i] = sm & 4294967295
            c = (sm >> 32) & 4294967295
            i += 1
        ut: u64 = u[j + m]
        u[j + m] = (ut + c) & 4294967295
    return qhat & 4294967295


# Extract bits [shift, shift + 64) and OR sticky bit of [0, shift) into bit 0.
def rt_big_top64_sticky(a: ptr[u32], n: int, shift: int) -> u64:
    if n <= 0:
        return 0
    if shift < 0:
        shift = 0
    limb_off = shift >> 5
    bit_off = shift & 31
    top: u64 = 0
    k = 0
    while k < 2:
        idx = limb_off + k
        part: u64 = 0
        if idx < n:
            lo: u64 = a[idx]
            part = (lo >> bit_off) & 4294967295
        if bit_off != 0 and idx + 1 < n:
            hi: u64 = a[idx + 1]
            part = part | (hi << (32 - bit_off))
        top = top | ((part & 4294967295) << (32 * k))
        k += 1
    sticky: u64 = 0
    i = 0
    while i < limb_off and i < n and sticky == 0:
        if a[i] != 0:
            sticky = 1
        i += 1
    if sticky == 0 and bit_off != 0 and limb_off < n:
        low: u32 = a[limb_off]
        mask: u32 = (1 << bit_off) - 1
        if (low & mask) != 0:
            sticky = 1
    return top | sticky


# Return 1 if any bit strictly below `drop` is nonzero, else 0.
def rt_big_low_nonzero(a: ptr[u32], n: int, drop: int) -> int:
    if n <= 0 or drop <= 0:
        return 0
    limb_off = drop >> 5
    bit_off = drop & 31
    i = 0
    while i < limb_off and i < n:
        if a[i] != 0:
            return 1
        i += 1
    if bit_off != 0 and limb_off < n:
        low: u32 = a[limb_off]
        mask: u32 = (1 << bit_off) - 1
        if (low & mask) != 0:
            return 1
    return 0


# Validate integer literal syntax and emit (start, end, sign, base) to out[0..4).
# Returns 1 when valid, 0 to fall back to C for exact ValueError messages.
def rt_big_parse_scan(s: ptr[u8], n: int, base: int, out: ptr[int], cap: int) -> int:
    if cap < 4:
        return 0
    if base != 0 and (base < 2 or base > 36):
        return 0
    start = 0
    end = n
    while start < end:
        c = s[start]
        if c == 32 or c == 9 or c == 10 or c == 13 or c == 12 or c == 11:
            start += 1
        else:
            break
    while start < end:
        c = s[end - 1]
        if c == 32 or c == 9 or c == 10 or c == 13 or c == 12 or c == 11:
            end -= 1
        else:
            break
    sign = 1
    if start < end:
        c = s[start]
        if c == 43:
            start += 1
        elif c == 45:
            sign = -1
            start += 1
    leading_zero = 0
    if base == 0 and start < end and s[start] == 48:
        leading_zero = 1
    if end - start >= 2 and s[start] == 48:
        c1 = s[start + 1]
        prefix = 0
        if c1 == 120 or c1 == 88:
            prefix = 16
        elif c1 == 111 or c1 == 79:
            prefix = 8
        elif c1 == 98 or c1 == 66:
            prefix = 2
        if prefix != 0 and (base == 0 or base == prefix):
            base = prefix
            leading_zero = 0
            start += 2
            if start < end and s[start] == 95:
                start += 1
    if base == 0:
        base = 10
    digit = 0
    p = start
    while p < end:
        ch = s[p]
        dv = -1
        if ch >= 48 and ch <= 57:
            dv = ch - 48
        elif ch >= 97 and ch <= 122:
            dv = ch - 87
        elif ch >= 65 and ch <= 90:
            dv = ch - 55
        if ch == 95 and digit != 0:
            digit = 0
        elif dv >= 0 and dv < base and (leading_zero == 0 or dv == 0):
            digit = 1
        else:
            return 0
        p += 1
    if digit == 0:
        return 0
    out[0] = start
    out[1] = end
    out[2] = sign
    out[3] = base
    return 1


# acc[0..n) = acc[0..n) * mul + add within cap; returns new limb count or -1.
def rt_big_muladd1(acc: ptr[u32], n: int, cap: int, mul: u64, add: u64) -> int:
    if n < 0 or cap < 0 or n > cap:
        return -1
    carry: u64 = add
    i = 0
    while i < n:
        ai: u64 = acc[i]
        cur: u64 = ai * mul + carry
        acc[i] = cur & 4294967295
        carry = (cur >> 32) & 4294967295
        i += 1
    while carry != 0:
        if n >= cap:
            return -1
        acc[n] = carry & 4294967295
        n += 1
        carry = (carry >> 32) & 4294967295
    return n
