# Fixed-width integer output/formatting and unknown-boundary checks
#
# Covers:
#   * u64 decimal output (print/str/repr/f-string/format/%%d/hex/bin/oct)
#     -- values >= 2^63 must be unsigned, never negative;
#   * fixed-width -> float conversion (u64 >= 2^63 uses the unsigned conversion path);
#   * fixed-width crossing the unknown boundary **erases width and promotes to i64** (design section 6.5 conservative v1):
#     object/Any params receiving u64 interpret it as i64 bit pattern (u64 max becomes -1),
#     and must cast explicitly on the way back; this is not a bug but the fixed v1 boundary.

f: u64 = cast_u64(-1)
print(f)
print(str(f))
print(repr(f))
print(f"{f}")
print(format(f, "d"))
print("%d" % f)
print(hex(f))
print(bin(cast_u8(200)))
print(oct(cast_u16(65535)))
print(f / 2)
print(f / cast_u64(2))
print(float(f))
print(cast_i8(3) + 0.5)
print(cast_u32(4294967295) * 1.0)


def ident(x: object) -> object:
    return x


print(ident(cast_i8(-5)) == -5)
print(ident(cast_u8(200)) == 200)
print(ident(cast_u64(-1)) == -1)
print(ident(cast_u32(-1)) == 4294967295)


def shrink(x: object) -> u64:
    return cast_u64(x)


print(shrink(cast_u64(-2)))


def take(x: u64) -> bool:
    return x > cast_u64(1)


print(take(cast_u64(-1)))
print(f"{cast_u16(65535):>8}")
print(f"{cast_i8(-5):+d}")
print("%05.1f" % cast_i32(7))
# --- expect ---
# 18446744073709551615
# 18446744073709551615
# 18446744073709551615
# 18446744073709551615
# 18446744073709551615
# 18446744073709551615
# 0xffffffffffffffff
# 0b11001000
# 0o177777
# 9.223372036854776e+18
# 9.223372036854776e+18
# 1.8446744073709552e+19
# 3.5
# 4294967295.0
# True
# True
# True
# True
# 18446744073709551614
# True
#    65535
# -5
# 007.0
