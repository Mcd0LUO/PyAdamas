# Vectorized predicate reduction: count += (v[i] == c) / (v[i] != c)
# Covers the 4-lane integer Eq/Ne comparison sequence (SSE2 2-lane and AVX2 4-lane paths
# must match scalar semantics byte-for-byte: bool participates in integer addition, 0/1 as in C).
# Data includes negatives/large values/boundaries, mixed strides and lengths (not multiple of 4 + multiple of 4 + 1).

v: list[int] = []
n = 5003
i = 0
x = 12345
while i < n:
    x = (x * 1103515245 + 12345) % 2147483648
    v.append(x % 17 - 8)
    i = i + 1

targets = [-8, -3, 0, 1, 8, 16, -9, 7]
t = 0
while t < len(targets):
    c = targets[t]
    eq = 0
    ne = 0
    i = 0
    while i < n:
        eq = eq + (v[i] == c)
        ne = ne + (v[i] != c)
        i = i + 1
    print(c, eq, ne)
    t = t + 1

# Length exactly a multiple of 4 (no scalar remainder)
m = 4000
eq4 = 0
i = 0
while i < m:
    eq4 = eq4 + (v[i] == 0)
    i = i + 1
print('m', eq4)

# Length 1 (vector section not entered, all scalar)
z = 0
i = 0
while i < 1:
    z = z + (v[i] == -8)
    i = i + 1
print('one', z)

# --- expect ---
# -8 280 4723
# -3 307 4696
# 0 306 4697
# 1 287 4716
# 8 315 4688
# 16 0 5003
# -9 0 5003
# 7 284 4719
# m 244
# one 0
