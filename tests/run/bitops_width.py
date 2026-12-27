# Integer width and bit operations (0.536): int is i64 (arithmetic right shift, wraparound); fixed-width unsigned types use logical semantics.
# Docs: docs/reference/language.md "integer width, overflow and bit operations".

b: u32 = 4294967295
b = cast_u32(b + 1)
print(b)

c: u64 = 18446744073709551615
c = cast_u64(c + 1)
print(c)

d: u32 = 2147483648
print(d >> 1)

e: i64 = -8
print(e >> 1)

print(cast_u32(-1))

MASK32: int = 0xFFFFFFFF
crc: int = -1
crc = (crc >> 1) & MASK32
print(crc)

# --- expect ---
# 0
# 0
# 1073741824
# -4
# 4294967295
# 4294967295
