# Borrow exactly size bytes. Do not retain data or assume a trailing NUL.
def rt_fnv(data: ptr[u8], size: int) -> int:
    h = 1469598103934665603
    i = 0
    while i < size:
        h = (h ^ data[i]) * 1099511628211
        i += 1
    # The native mix uses logical shifts on wrapping 64-bit products.
    h = (h ^ ((h >> 30) & 17179869183)) * -4658895280553007687
    h = (h ^ ((h >> 27) & 137438953471)) * -7723592293110705685
    h ^= (h >> 31) & 8589934591
    return h if h != 0 else 1
