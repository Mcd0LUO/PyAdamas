# Buffer arguments: contiguous data of list/bytes goes straight to C.
cimport clib

# Output parameters: modf writes the integer part into list[float] data.
buf: list[float] = [0.0]
frac = clib.modf(3.75, buf)
print(frac)
print(buf[0])

# list[int] slots are 8 bytes; time writes back as time_t*.
stamp: list[int] = [0]
now = clib.time_at(stamp)
print(stamp[0] > 0)
print(stamp[0] == now)

# Untyped ptr accepts both list[float] and bytes.
a: list[float] = [1.5, 2.5]
b: list[float] = [1.5, 2.5]
print(clib.memcmp(a, b, 16) == 0)
print(clib.memcmp(b"abc", b"abd", 3) != 0)

# --- expect ---
# 0.75
# 3.0
# True
# True
# True
# True
