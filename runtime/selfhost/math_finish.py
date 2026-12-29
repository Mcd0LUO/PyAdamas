# Domain and result classification kernels for runtime/rt_math.c libm wrappers.
def rt_math_result_check(xbits: u64, rbits: u64) -> int:
    ex = (xbits >> 52) & 2047
    fx = xbits & 4503599627370495
    er = (rbits >> 52) & 2047
    fr = rbits & 4503599627370495
    if ex != 2047 and er == 2047 and fr == 0:
        return 1
    if not (ex == 2047 and fx != 0) and er == 2047 and fr != 0:
        return 2
    return 0


def rt_math_pow_overflow(xbits: u64, ybits: u64, rbits: u64) -> int:
    ex = (xbits >> 52) & 2047
    ey = (ybits >> 52) & 2047
    er = (rbits >> 52) & 2047
    fr = rbits & 4503599627370495
    if ex != 2047 and ey != 2047 and er == 2047 and fr == 0:
        return 1
    return 0


def rt_math_acos_domain(x: float) -> int:
    if x < -1.0 or x > 1.0:
        return 1
    return 0


def rt_math_acosh_domain(x: float) -> int:
    if x < 1.0:
        return 1
    return 0


def rt_math_atanh_domain(x: float) -> int:
    if x <= -1.0 or x >= 1.0:
        return 1
    return 0


def rt_math_log_domain(x: float) -> int:
    if x <= 0.0:
        return 1
    return 0


def rt_math_log_base_check(x: float, base: float) -> int:
    if x <= 0.0 or base <= 0.0:
        return 1
    if base == 1.0:
        return 2
    return 0


def rt_math_log1p_domain(x: float) -> int:
    if x <= -1.0:
        return 1
    return 0


def rt_math_sqrt_domain(x: float) -> int:
    if x < 0.0:
        return 1
    return 0


def rt_math_pow_zero_neg(x: float, y: float) -> int:
    if x == 0.0 and y < 0.0 and y == y and y <= 1.7976931348623157e308 and y >= -1.7976931348623157e308:
        return 1
    return 0


def rt_math_fmod_action(x: float, y: float) -> int:
    if x != x or y != y:
        return 1
    if y == 0.0:
        return 2
    if x > 1.7976931348623157e308 or x < -1.7976931348623157e308:
        return 2
    return 0


def rt_math_gamma_pole(x: float, x_floor: float) -> int:
    if x == 0.0:
        return 1
    if x < 0.0 and x == x_floor:
        return 1
    return 0
