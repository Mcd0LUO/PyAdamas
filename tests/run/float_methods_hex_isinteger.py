# float/int method semantics: float.is_integer, float.hex exact format (including -0.0), and
# int.to_bytes endianness and length. Output matches CPython 3.14 byte-for-byte.

print((2.0).is_integer(), (2.5).is_integer(), (2).is_integer())
print((2.0).hex())
print((-0.0).hex())
print((0.1).hex())
print((3.5).hex())
print((255).to_bytes(2, "big") == b"\x00\xff")
print((255).to_bytes(2, "little") == b"\xff\x00")
print(len((7).to_bytes(4, "big")))

# --- expect ---
# True False True
# 0x1.0000000000000p+1
# -0x0.0p+0
# 0x1.999999999999ap-4
# 0x1.c000000000000p+1
# True
# True
# 4
