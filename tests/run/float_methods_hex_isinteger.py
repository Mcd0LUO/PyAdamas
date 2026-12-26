# float/int 方法语义（-O2 档 P0 新增：float_hex_isinteger_tobytes 同族，
# historical design notes §5）。
#
# 历史形态：pa -O2 档 int.to_bytes 判等折反（True→False）。覆盖
# float.is_integer（含 int 接收者 / 非整值）、float.hex 的精确格式与 -0.0、
# int.to_bytes 的大小端与长度。输出与 CPython 3.14 逐字节一致。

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
