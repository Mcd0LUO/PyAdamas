# Lifecycle regression for inline small list buffer (header + buffer merged allocation).
#
# For lists with capacity <= 8 elements, the data buffer is inline at the tail of the same
# malloc block as "RC header + PyAdamasList" (list_inline_pool). Pins all paths touching the buffer pointer:
#
#   1. append / insert / slice assignment growth past inline capacity (8): inline buffer is an in-block
#      pointer, cannot realloc, must switch to malloc + memcpy (list_buf_grow);
#   2. On destroy inline buffer returns to pool with the header block, external buffer returns to buffer pool as before -- under heavy
#      create/destroy pool reuse must not read stale pointers (differential tests only compare output, here heap
#      elements deliberately survive across reuse);
#   3. GC sweep (gc_free_body) directly frees the inline list header block, must not free the in-block
#      data pointer separately -- self-referential list + allocation pressure forces the sweep path;
#   4. Heap elements (str / list) and mixed kinds use retain/release and bitmap as usual;
#   5. Fixed-size tuple fast path (pa_list_new_filled / pa_tuple_new_filled) also uses
#      merged allocation, kind 0 untracked variant must also be covered.

# -- 1. int list: grow from empty past 8 / 16 / 32 --
a = []
i = 0
while i < 40:
    a.append(i * i)
    i += 1
print(len(a), a[0], a[7], a[8], a[15], a[16], a[39])
s = 0
for v in a:
    s += v
print(s)

# -- 2. str list (heap elements): growth + high-frequency create/destroy reuse --
def build(n: int) -> list:
    out = []
    k = 0
    while k < n:
        out.append("s" + str(k))
        k += 1
    return out

big = build(20)
print(len(big), big[0], big[8], big[19])
t = 0
j = 0
while j < 3000:
    tmp = build(12)          # crosses inline boundary each time then destroys
    t += len(tmp[11])
    j += 1
print(t)

# -- 3. insert growth (starting from inline capacity) --
ins = []
k = 0
while k < 12:
    ins.insert(0, k)
    k += 1
print(ins)

# -- 4. slice assignment growth --
sa = [1, 2, 3]
sa[1:2] = [9, 9, 9, 9, 9, 9, 9, 9, 9, 9]
print(len(sa), sa[0], sa[1], sa[10], sa[11])
sb = ["a", "b"]
sb[1:1] = ["x", "y", "z", "w", "v", "u", "t", "s"]
print(len(sb), sb[0], sb[9])

# -- 5. Mixed kinds + nested lists --
mix = []
mix.append(1)
mix.append("a" + "b")
print(mix[0], mix[1])
nest: list[list[int]] = []
i = 0
while i < 6:
    pair = [i, i + 1]
    nest.append(pair)
    i += 1
print(nest[0], nest[5], len(nest))

# -- 6. Tuple fast path: kind 0 (untracked) / kind 1 / mixed --
t0 = (1, 2)
t1 = ("a" + "b", "c" + "d")
t2 = (1, "x", 2, "y")
print(t0, t1, t2)
tt = ((1, 2), (3, 4))
print(tt[0], tt[1])

# -- 7. Large list (>8) uses external buffer from the start --
lit = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
print(len(lit), lit[8], lit[11])

# -- 8. Small list copy / slice / extend / del / reverse / sort --
c = [3, 1, 2]
d = c.copy()
d.append(4)
print(c, d)
e = c[:]
del e[0]
e.reverse()
print(e)
f = []
f.extend(c)
f.extend([7, 8, 9, 10, 11, 12])
print(len(f), f[0], f[8])
g = [5, 3, 9, 1]
g.sort()
print(g, sorted([5, 3, 9, 1], reverse=True))

# -- 9. List self-cycle + GC churn (inline path of gc_free_body) --
keep = ["live", "alive"]
i = 0
while i < 20000:
    cyc = []
    cyc.append(cyc)          # self-cycle: RC cannot free, relies on GC sweep
    cyc.append("pad" + str(i))
    i += 1
print(keep[0], keep[1], i)

# -- 10. High-frequency create/destroy of small heap-element lists (pool reuse correctness) --
acc = 0
i = 0
while i < 5000:
    xs = ["k" + str(i % 97)]
    ys = [xs, xs]
    acc += len(ys[0][0])
    i += 1
print(acc)
# --- expect ---
# 40 0 49 64 225 256 1521
# 20540
# 20 s0 s8 s19
# 9000
# [11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0]
# 12 1 9 9 3
# 10 a b
# 1 ab
# [0, 1] [5, 6] 6
# (1, 2) ('ab', 'cd') (1, 'x', 2, 'y')
# (1, 2) (3, 4)
# 12 8 11
# [3, 1, 2] [3, 1, 2, 4]
# [2, 1]
# 9 3 12
# [1, 3, 5, 9] [9, 5, 3, 1]
# live alive 20000
# 14480
