# Pure leaf kernels closing the remaining runtime/rt_big.c exports
# (from_i64, from_u64, to_i64, cmp_i64, from_f64, round tie-break).
def rt_big_i64_to_limbs(out: ptr[u32], v: int) -> int:
    if v == 0:
        return 0
    neg = 0
    mag: u64 = 0
    zero: u64 = 0
    uv: u64 = v
    if v < 0:
        neg = 1
        mag = zero - uv
    else:
        mag = uv
    out[0] = mag & 4294967295
    hi: u64 = mag >> 32
    n = 1
    if hi != 0:
        out[1] = hi & 4294967295
        n = 2
    if neg:
        return -n
    return n


def rt_big_u64_to_limbs(out: ptr[u32], mag: u64) -> int:
    if mag == 0:
        return 0
    out[0] = mag & 4294967295
    hi: u64 = mag >> 32
    if hi != 0:
        out[1] = hi & 4294967295
        return 2
    return 1


def rt_big_to_i64_wrap(a: ptr[u32], na: int, sa: int) -> int:
    if sa == 0 or na <= 0:
        return 0
    lo: u64 = a[0]
    if na > 1:
        hi: u64 = a[1]
        lo = lo | (hi << 32)
    zero: u64 = 0
    if sa < 0:
        neg: int = zero - lo
        return neg
    pos: int = lo
    return pos


def rt_big_cmp_i64(a: ptr[u32], na: int, sa: int, b: int) -> int:
    sb = 0
    if b > 0:
        sb = 1
    elif b < 0:
        sb = -1
    if sa != sb:
        if sa < sb:
            return -1
        return 1
    if sa == 0:
        return 0
    zero: u64 = 0
    ub: u64 = b
    mag: u64 = ub
    if b < 0:
        mag = zero - ub
    b0: u32 = mag & 4294967295
    b1: u32 = (mag >> 32) & 4294967295
    nb = 1
    if b1 != 0:
        nb = 2
    elif b0 == 0:
        nb = 0
    c = 0
    if na != nb:
        if na < nb:
            c = -1
        else:
            c = 1
    else:
        i = na - 1
        while i >= 0:
            ai: u32 = a[i]
            bi: u32 = b0
            if i == 1:
                bi = b1
            if ai != bi:
                if ai < bi:
                    c = -1
                else:
                    c = 1
                break
            i -= 1
    if sa < 0:
        return -c
    return c


# Writes mant << (sh % 32) at limb_sh = sh // 32 into zero-initialized out (size >= limb_sh + 3).
def rt_big_f64_shift_limbs(out: ptr[u32], mant: u64, sh: int) -> int:
    limb_sh = sh >> 5
    bit_sh = sh & 31
    if bit_sh != 0:
        lo: u64 = mant << bit_sh
        out[limb_sh] = lo & 4294967295
        out[limb_sh + 1] = (lo >> 32) & 4294967295
        out[limb_sh + 2] = (mant >> (64 - bit_sh)) & 4294967295
        n = limb_sh + 3
    else:
        out[limb_sh] = mant & 4294967295
        out[limb_sh + 1] = (mant >> 32) & 4294967295
        n = limb_sh + 2
    while n > 0 and out[n - 1] == 0:
        n -= 1
    return n


def rt_big_round_bump(q0: u64, nq: int, twice_cmp: int) -> int:
    if twice_cmp > 0:
        return 1
    if twice_cmp == 0 and nq != 0 and (q0 & 1) != 0:
        return 1
    return 0
