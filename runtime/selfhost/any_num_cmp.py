def rt_num_cmp_i64_f64(i: int, bits: u64) -> int:
    exp: u64 = (bits >> 52) & 2047
    frac: u64 = bits & 4503599627370495
    neg: u64 = (bits >> 63) & 1
    if exp == 2047:
        if frac != 0:
            return -2
        if neg != 0:
            return 1
        return -1
    if exp < 1023:
        if i > 0:
            return 1
        if i < 0:
            return -1
        if exp == 0 and frac == 0:
            return 0
        if neg != 0:
            return 1
        return -1
    e: u64 = exp - 1023
    if e >= 63:
        if neg == 0:
            return -1
        if e > 63 or frac != 0:
            return 1
        min_i64: int = -9223372036854775807 - 1
        if i == min_i64:
            return 0
        return 1
    sig: u64 = frac | 4503599627370496
    mag: u64 = 0
    has_frac: u64 = 0
    if e >= 52:
        mag = sig << (e - 52)
    else:
        shift: u64 = 52 - e
        mag = sig >> shift
        one: u64 = 1
        mask: u64 = (one << shift) - 1
        has_frac = sig & mask
    if neg == 0:
        whole: int = mag
        if i < whole:
            return -1
        if i > whole:
            return 1
        if has_frac != 0:
            return -1
        return 0
    whole_neg: int = 0 - mag
    if i < whole_neg:
        return -1
    if i > whole_neg:
        return 1
    if has_frac != 0:
        return 1
    return 0


def rt_any_cmp_result(op: int, c: int) -> int:
    eq: int = 0
    lt: int = 0
    gt: int = 0
    if c == 0:
        eq = 1
    elif c == -1:
        lt = 1
    elif c == 1:
        gt = 1
    if op == 0:
        return eq
    if op == 1:
        return 1 - eq
    if op == 2:
        return lt
    if op == 3:
        return lt | eq
    if op == 4:
        return gt
    if op == 5:
        return gt | eq
    return 0


def rt_any_word_bitop(op: int, a: int, b: int) -> int:
    ua: u64 = a
    ub: u64 = b
    n: u64 = ub & 63
    if op == 0:
        return a & b
    if op == 1:
        return a | b
    if op == 2:
        return a ^ b
    if op == 4:
        shl_r: u64 = ua << n
        return shl_r
    if op == 5:
        if a >= 0:
            shr_p: u64 = ua >> n
            return shr_p
        na: u64 = ~ua
        shr_n: u64 = ~(na >> n)
        return shr_n
    return 0


def rt_any_int_floordiv_ok(a: int, b: int) -> int:
    if b == 0:
        return -1
    min_i64: int = -9223372036854775807 - 1
    if a == min_i64 and b == -1:
        return -2
    return 0


def rt_any_encode_int_word(v: int, on: int, int_tag_on: int) -> u64:
    if on == 0 or int_tag_on == 0 or v == 0:
        uv: u64 = v
        return uv
    lo: int = -140737488355328
    hi: int = 140737488355328
    if v >= lo and v < hi:
        tag: u64 = 65529
        payload: u64 = v
        return (tag << 48) | (payload & 281474976710655)
    uv2: u64 = v
    return uv2


def rt_any_nanbox_tag_class(w: u64, on: int, int_tag_on: int) -> int:
    t: u64 = (w >> 48) & 65535
    if int_tag_on != 0 and t == 65529:
        return 1
    if int_tag_on != 0 and t == 65530:
        return 2
    if (on != 0 or int_tag_on != 0) and t == 65528:
        return 3
    return 0


def rt_any_arith_use_float(op: int, ka: int, kb: int) -> int:
    if op == 3 or ka == 1 or kb == 1:
        return 1
    return 0
