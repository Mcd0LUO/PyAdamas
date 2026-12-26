# fixed-width integer division by positive power of 2.
# Values in fixed-width slots are always non-negative (u64 is unsigned domain) -> // and % each become
# one shrq / andq; previously used idivq/divq, a dozen instructions plus a real division.
# Values fit the width, results byte-identical with CPython.

a: u8 = 200
b: u8 = 7
print(a // 2, a % 2, a // 8, a % 8, a // b, a % b)

c: i16 = 12345
print(c // 2, c % 2, c // 4, c % 4, c // 1024, c % 1024)
d: i16 = -12345
print(d // 2, d % 2, d // 4, d % 4)

e: u32 = 4000000000
print(e // 2, e % 2, e // 65536, e % 65536)

f: u64 = 18446744073709551615
print(f // 2, f % 2, f // 16, f % 16)

g: i64 = -9223372036854775807
print(g // 2, g % 2, g // 256, g % 256)
# --- expect ---
# 100 0 25 0 28 4
# 6172 1 3086 1 12 57
# -6173 1 -3087 3
# 2000000000 0 61035 10240
# 9223372036854775807 1 1152921504606846975 15
# -4611686018427387904 1 -36028797018963968 1
