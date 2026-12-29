# Pure IEEE-754 integer-ratio reduction and float->int status kernels (runtime/rt_math.c).
def rt_ratio_reduce_pow2(mag: u64, shift: int, out: ptr[int], cap: int) -> int:
    if cap < 2:
        return -1
    while shift > 0 and (mag & 1) == 0:
        mag = mag >> 1
        shift -= 1
    if shift > 62:
        return 1  # denominator overflow
    one: u64 = 1
    den: u64 = one
    if shift > 0:
        den = one << shift
    out[0] = mag
    out[1] = den
    out[2] = shift
    return 0


def rt_math_clamp_i32(i: int) -> int:
    if i > 2147483647:
        return 2147483647
    if i < -2147483648:
        return -2147483648
    return i


def rt_math_f2i_status(v: float) -> int:
    if v != v:
        return 1  # NaN -> ValueError
    if v >= 9223372036854775808.0 or v < -9223372036854775808.0:
        return 2  # infinity/range -> OverflowError
    return 0
