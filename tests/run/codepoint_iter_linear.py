# Performance acceptance: len must be O(1) and sequential iteration linear (no O(n^2))
import time

# 1) len is independent of string length: mixing short and long strings in one loop should take time independent of length
small = "x" * 8
big = "x" * 100000
cjk = "中" * 50000

t0 = time.perf_counter()
acc = 0
for i in range(200000):
    acc += len(small) + len(big) + len(cjk)
t1 = time.perf_counter()
len_ms = (t1 - t0) * 1000.0
print("len_total", acc)
print("len_o1", len_ms < 5000.0)

# 2) Repeated len on the same object: constant time each time (read offset 0)
t0 = time.perf_counter()
v = 0
for i in range(500000):
    v += len(cjk)
t1 = time.perf_counter()
print("len_repeat", v)
print("len_repeat_ok", (t1 - t0) < 5.0)

# 3) Sequential iteration linear: 2N/N time ratio close to 2 (< 2.6 counts as linear)
def iter_ms(s):
    t0 = time.perf_counter()
    c = 0
    for ch in s:
        c += 1
    t1 = time.perf_counter()
    return (t1 - t0) * 1000.0, c

n1 = 30000
n2 = 60000
s1 = "中文abc" * n1
s2 = "中文abc" * n2
m1, c1 = iter_ms(s1)
m2, c2 = iter_ms(s2)
print("iter_counts", c1, c2)
print("iter_linear", c2 == c1 * 2)
# Slope rule: 2N takes no more than 2.6x N (naive O(n^2) would be ~4x)
print("iter_slope_ok", m2 < m1 * 2.6 + 5.0)

# 4) Generators / enumerate / comprehensions are likewise linear
def gen(s):
    for ch in s:
        yield ch

def gen_ms(s):
    t0 = time.perf_counter()
    c = 0
    for ch in gen(s):
        c += 1
    t1 = time.perf_counter()
    return (t1 - t0) * 1000.0, c

g1, gc1 = gen_ms(s1)
g2, gc2 = gen_ms(s2)
print("gen_counts", gc1, gc2)
print("gen_slope_ok", g2 < g1 * 2.6 + 5.0)

# 5) Slicing does not degrade quadratically (whole-string slice should share the original, O(1))
t0 = time.perf_counter()
for i in range(20000):
    t = s1[:]
t1 = time.perf_counter()
print("slice_full_ok", (t1 - t0) < 5.0)

# --- expect ---
# len_total 30001600000
# len_o1 True
# len_repeat 25000000000
# len_repeat_ok True
# iter_counts 150000 300000
# iter_linear True
# iter_slope_ok True
# gen_counts 150000 300000
# gen_slope_ok True
# slice_full_ok True
