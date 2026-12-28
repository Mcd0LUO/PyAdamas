# Borrowed output buffers; capacity -1 measures only and writes nothing.
def rt_u64_dec(value: u64, neg: int, out: ptr[u8], capacity: int) -> int:
    digits = 1
    x = value
    while x >= 10:
        x = x // 10
        digits += 1
    total = digits + (1 if neg != 0 else 0)
    if capacity < 0:
        return total
    if capacity < total:
        return -1
    pos = total - 1
    x = value
    while x >= 10:
        out[pos] = 48 + (x % 10)
        x = x // 10
        pos -= 1
    out[pos] = 48 + x
    if neg != 0:
        out[0] = 45
    return total


# Lowercase digits only; the C adapter writes the sign and base prefix.
def rt_u64_base(value: u64, base: int, out: ptr[u8], capacity: int) -> int:
    digits = 1
    x = value
    while x >= base:
        x = x // base
        digits += 1
    if capacity < 0:
        return digits
    if capacity < digits:
        return -1
    pos = digits - 1
    x = value
    while x >= base:
        d = x % base
        out[pos] = (48 + d) if d < 10 else (87 + d)
        x = x // base
        pos -= 1
    d = x
    out[pos] = (48 + d) if d < 10 else (87 + d)
    return digits


# Round a nonnegative magnitude to 10**digits with half-even ties.
def rt_round_mag(mag: u64, digits: int) -> u64:
    p: u64 = 1
    i = 0
    while i < digits:
        p *= 10
        i += 1
    q = mag // p
    r = mag % p
    half = p // 2
    if r > half or (r == half and (q & 1) != 0):
        q += 1
    return q * p
