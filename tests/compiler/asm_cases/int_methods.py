print((7).bit_count())
print((0).bit_count())
print((-5).bit_count())
print((255).bit_count())
print((1 << 40).bit_count())
print((7).bit_length())
print((-8).bit_length())
n: int = 12345
print(n.bit_count() + n.bit_length())
