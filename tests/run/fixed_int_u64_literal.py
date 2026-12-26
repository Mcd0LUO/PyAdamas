# u64-range decimal large literals (>INT64_MAX).
# Lexed as unsigned bit patterns, consumed only in u64 contexts; default int contexts still report
# "integer literal too large for int64" (negative cases f70/f71/f72).
# Non-overflowing sections compare with CPython (from __future__ import annotations);
# wrapping sections pin pa's C-style mod 2^64 semantics (deliberately not compared with CPython).

a: u64 = 18446744073709551615
b: u64 = 9223372036854775808
c: u64 = 9223372036854775807
print(a, b, c)
print(a == 18446744073709551615, b == 9223372036854775808, a > b, b > c, a >= 18446744073709551615)
print(a != b, c < 18446744073709551615)
# Promotion: u64 large literals in binop/compare (both sides converted to U64 first)
print(a & 4294967295, b | 1, c ^ 18446744073709551615)
print(a // 3, a % 7, b // 2, b % 3)
print(a >> 1, b >> 63, c << 1)


# Function args / defaults / return values
def ident(x: u64) -> u64:
    return x


def dflt(x: u64 = 18446744073709551615) -> u64:
    return x


def kw(*, x: u64 = 18446744073709551612) -> u64:
    return x


def ret() -> u64:
    return 18446744073709551614


print(ident(18446744073709551613), dflt(), dflt(7), kw(), ret())
# Assignment / reassignment / compound assignment (in range)
d: u64 = 5
d = 18446744073709551615
print(d)
e: u64 = 18446744073709551610
e += 5
print(e)


class Reg:
    def __init__(self):
        self.mask: u64 = 18446744073709551615


r = Reg()
print(r.mask)
r.mask = 9223372036854775808
print(r.mask)
# I/O
print(f"{a}", format(a, "x"), format(b, "d"), "%d-%d" % (a, b))
print(hex(a), bin(b), oct(c))
print(str(a), repr(a))
# -- Wrap-around pins (pa's C-style mod 2^64, deliberately not compared with CPython) --
w: u64 = 18446744073709551615
w += 1
print(w)
z: u64 = 0
print(z - 1, z - 18446744073709551615)
print(a + b, a * 2, a * a)
m: u64 = 18446744073709551615
m += 18446744073709551615
print(m)
print((a + 1) // 2, (a + 1) % 2)
# Base-prefixed large literals follow the same width rules as decimal (u64_lit / big same criterion)
hx: u64 = 0xffffffffffffffff
ho: u64 = 0o1777777777777777777777
hb: u64 = 0b1111111111111111111111111111111111111111111111111111111111111111
print(hx, ho, hb)
print(hex(hx), bin(hb), oct(ho))
hq: u64 = 0x8000000000000000
hq2: u64 = 0o1000000000000000000000
print(hq >> 63, hq2 >> 62)

# --- expect ---
# 18446744073709551615 9223372036854775808 9223372036854775807
# True True True True True
# True True
# 4294967295 9223372036854775809 9223372036854775808
# 6148914691236517205 1 4611686018427387904 2
# 9223372036854775807 1 18446744073709551614
# 18446744073709551613 18446744073709551615 7 18446744073709551612 18446744073709551614
# 18446744073709551615
# 18446744073709551615
# 18446744073709551615
# 9223372036854775808
# 18446744073709551615 ffffffffffffffff 9223372036854775808 18446744073709551615-9223372036854775808
# 0xffffffffffffffff 0b1000000000000000000000000000000000000000000000000000000000000000 0o777777777777777777777
# 18446744073709551615 18446744073709551615
# 0
# 18446744073709551615 1
# 9223372036854775807 18446744073709551614 1
# 18446744073709551614
# 0 0
# 18446744073709551615 18446744073709551615 18446744073709551615
# 0xffffffffffffffff 0b1111111111111111111111111111111111111111111111111111111111111111 0o1777777777777777777777
# 1 2
