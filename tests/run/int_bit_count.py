# int.bit_count(): number of 1 bits in the absolute value; bit_length regression.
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
