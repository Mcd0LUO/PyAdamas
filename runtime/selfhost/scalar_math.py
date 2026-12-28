# IEEE binary64: use the same rounded 180/pi and pi/180 factors as the C ABI.
def rt_degrees(x: float) -> float:
    return x * 57.29577951308232


def rt_radians(x: float) -> float:
    return x * 0.017453292519943295


def rt_isnan(x: float) -> int:
    return 1 if x != x else 0


def rt_isinf(x: float) -> int:
    return 1 if x > 1.7976931348623157e308 or x < -1.7976931348623157e308 else 0


def rt_isfinite(x: float) -> int:
    return 1 if x <= 1.7976931348623157e308 and x >= -1.7976931348623157e308 else 0


# The C boundary rejects negative arguments before entering either kernel.
def rt_factorial(n: int) -> int:
    # 66! and all later factorials are multiples of 2**64.
    if n >= 66:
        return 0
    product = 1
    i = 2
    while i <= n:
        product *= i
        i += 1
    return product


def rt_isqrt(n: int) -> int:
    # Consume one base-four digit per step, without floating-point rounding.
    bit = 1 << 62
    root = 0
    while bit > n:
        bit >>= 2
    while bit != 0:
        if n >= root + bit:
            n -= root + bit
            root = (root >> 1) + bit
        else:
            root >>= 1
        bit >>= 2
    return root
