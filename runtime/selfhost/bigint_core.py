# Pure leaf limb arithmetic kernels matching runtime/rt_big.c (base 2^32 limbs).
# z denotes read-only ptr[u32]; x denotes read-write ptr[u32].
def rt_mag_cmp(a: ptr[u32], na: int, b: ptr[u32], nb: int) -> int:
    if na != nb:
        return -1 if na < nb else 1
    i = na - 1
    while i >= 0:
        va: u32 = a[i]
        vb: u32 = b[i]
        if va != vb:
            return -1 if va < vb else 1
        i -= 1
    return 0


# out[0..na) = a + b (requires na >= nb). Returns carry (0 or 1).
def rt_mag_add(out: ptr[u32], a: ptr[u32], na: int, b: ptr[u32], nb: int) -> int:
    carry: u64 = 0
    i = 0
    while i < nb:
        va: u64 = a[i]
        vb: u64 = b[i]
        s: u64 = va + vb + carry
        out[i] = s & 4294967295
        carry = (s >> 32) & 4294967295
        i += 1
    while i < na and carry != 0:
        va: u64 = a[i]
        s: u64 = va + carry
        out[i] = s & 4294967295
        carry = (s >> 32) & 4294967295
        i += 1
    while i < na:
        out[i] = a[i]
        i += 1
    return carry


# out[0..na) = a - b (requires a >= b and na >= nb). Returns na.
def rt_mag_sub(out: ptr[u32], a: ptr[u32], na: int, b: ptr[u32], nb: int) -> int:
    borrow = 0
    i = 0
    while i < nb:
        va: int = a[i]
        vb: int = b[i]
        t = va - vb - borrow
        out[i] = t & 4294967295
        borrow = 1 if t < 0 else 0
        i += 1
    while i < na:
        va: int = a[i]
        t = va - borrow
        out[i] = t & 4294967295
        borrow = 1 if t < 0 else 0
        i += 1
    return na


# Schoolbook multiplication into zero-initialized out[0..na + nb).
def rt_mag_mul(out: ptr[u32], a: ptr[u32], na: int, b: ptr[u32], nb: int) -> int:
    i = 0
    while i < na:
        ai: u64 = a[i]
        if ai != 0:
            carry: u64 = 0
            j = 0
            while j < nb:
                cur_o: u64 = out[i + j]
                bj: u64 = b[j]
                cur: u64 = cur_o + ai * bj + carry
                out[i + j] = cur & 4294967295
                carry = (cur >> 32) & 4294967295
                j += 1
            out[i + nb] = carry & 4294967295
        i += 1
    return na + nb


def rt_big_strip(d: ptr[u32], n: int) -> int:
    k = n
    while k > 0 and d[k - 1] == 0:
        k -= 1
    return k
