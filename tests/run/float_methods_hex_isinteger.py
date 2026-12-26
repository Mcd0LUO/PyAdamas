# float/int method semantics (same family as float_hex_isinteger_tobytes;
# see historical design notes section 5).
#
# Historical shape: -O2 int.to_bytes equality folded inverted (True->False). Covers
# float.is_integer (including int receiver / non-integral), float.hex exact format and -0.0,
# int.to_bytes endianness and length. Output matches CPython 3.14 byte-for-byte.

print((2.0).is_integer(), (2.5).is_integer(), (2).is_integer())
print((2.0).hex())
print((-0.0).hex())
print((0.1).hex())
print((255).to_bytes(2, "big") == b"\x00\xff")
print((255).to_bytes(2, "little") == b"\xff\x00")
print(len((7).to_bytes(4, "big")))

# --- expect ---
# True False True
# 0x1.0000000000000p+1
# -0x0.0p+0
# 0x1.999999999999ap-4
# True
# True
# 4
