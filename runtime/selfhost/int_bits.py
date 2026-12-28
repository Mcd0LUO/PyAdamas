# Leaf kernels: no imports, heap values, initialization, or runtime calls.
def rt_bit_length(value: int) -> int:
    if value == -9223372036854775807 - 1:
        return 64
    x = -value if value < 0 else value
    n = 0
    while x != 0:
        n += 1
        x >>= 1
    return n


def rt_bit_count(value: int) -> int:
    if value == -9223372036854775807 - 1:
        return 1
    x = -value if value < 0 else value
    n = 0
    while x != 0:
        n += 1
        x &= x - 1
    return n


def rt_abs(value: int) -> int:
    return -value if value < 0 else value


def rt_pow(base: int, exp: int) -> int:
    if exp < 0:
        return 0
    result = 1
    while exp != 0:
        if exp & 1:
            result *= base
        base *= base
        exp >>= 1
    return result


# Nonpositive operands can represent the magnitude of INT64_MIN exactly.
def rt_gcd(a: int, b: int) -> int:
    x = -a if a > 0 else a
    y = -b if b > 0 else b
    while y != 0:
        r = x % y
        x = y
        y = r
    return -x


def rt_lcm(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    # Keep the kernel independent of other exports. Divide before multiplying.
    left = -a if a > 0 else a
    right = -b if b > 0 else b
    x = left
    y = right
    while y != 0:
        r = x % y
        x = y
        y = r
    if x == -1:
        return left * right
    return (left // x) * (-right)
