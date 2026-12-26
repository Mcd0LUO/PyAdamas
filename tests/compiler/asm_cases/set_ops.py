# set operators/methods/in-place updates (stage0 pa_set_union etc.).
a = {1, 2, 3}
b = {3, 4}
c = a | b
d = a & b
e = a - b
f = a ^ b
g = a.union(b)
h = a.intersection(b)
i = a.difference(b)
j = a.symmetric_difference(b)
print(sorted(c), sorted(d), sorted(e), sorted(f))
print(sorted(g), sorted(h), sorted(i), sorted(j))
a.update({5})
b |= {6}
a &= {1, 3, 5}
a -= {1}
a ^= {8}
print(sorted(a), sorted(b))

# --- expect ---
# [1, 2, 3, 4] [3] [1, 2] [1, 2, 4]
# [1, 2, 3, 4] [3] [1, 2] [1, 2, 4]
# [3, 5, 8] [3, 4, 6]
