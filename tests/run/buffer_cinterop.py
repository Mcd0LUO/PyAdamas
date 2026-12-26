# buffer passed as a ptr[float] argument to C (memset / memcpy); buffer remains valid after the call.
cimport cbuflib as c

b = buffer(4)
b[0] = 1.5
b[1] = 2.5
print(b[0], b[1])

# memset zeroing: 4 doubles = 32 bytes
c.memset(b, 0, 32)
print(b[0], b[1], b[2])

# copy into another buffer; both remain readable
b[0] = 7.5
b[1] = 8.5
d = buffer(4)
c.memcpy(d, b, 32)
print(d[0], d[1])
print(b[0], b[1])

# --- expect ---
# 1.5 2.5
# 0.0 0.0 0.0
# 7.5 8.5
# 7.5 8.5
