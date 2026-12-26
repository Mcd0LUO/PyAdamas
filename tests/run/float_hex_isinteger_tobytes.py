# float.is_integer / float.hex / int.to_bytes: previously typecheck accepted them,
# lowering fell through to const_none() -- silently printed 0.
print((2.0).is_integer(), (2.5).is_integer(), (2).is_integer())
print((2.0).hex())
print((-0.0).hex())
print((3.5).hex())
print((0.1).hex())
print((255).to_bytes(2, "big") == b"\x00\xff")
print((255).to_bytes(2, "little") == b"\xff\x00")
print(len((7).to_bytes(4, "big")))

# --- expect ---
# True False True
# 0x1.0000000000000p+1
# -0x0.0p+0
# 0x1.c000000000000p+1
# 0x1.999999999999ap-4
# True
# True
# 4
