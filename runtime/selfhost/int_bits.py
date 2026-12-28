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
