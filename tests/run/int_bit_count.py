# int.bit_count()（0.952）：绝对值二进制 1 的个数；bit_length 回归。
print((7).bit_count())
print((0).bit_count())
print((-5).bit_count())
print((255).bit_count())
print((1 << 40).bit_count())
print((7).bit_length())
print((-8).bit_length())

# --- expect ---
# 3
# 0
# 2
# 8
# 1
# 3
# 4
