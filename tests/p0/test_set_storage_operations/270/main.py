
s: set[float] = {1.5}
a: set[int] = {2, 3}
s.update(a)
print(len(s), 2.0 in s, 3.0 in s)
s |= {4}
print(4.0 in s, 4 in a)
print(len(s & a), len(a.intersection(s)), len(a | s))
s.difference_update({2})
print(len(s), 2.0 in s)
s.update([5, 6])
print(5.0 in s, 6.0 in s)
b: set[float] = {2.0, 3.0}
print(a == b, a <= b, a.issubset(b), a.isdisjoint(b))
b &= a
b ^= {2, 4}
b -= {3}
print(len(b), 4.0 in b)
bad: set[object] = {2, "bad"}
try:
    a.update(bad)
except TypeError:
    print(len(a), 2 in a, 3 in a)

# --- expect ---
# 3 True True
# True False
# 2 2 4
# 3 False
# True True
# True True True False
# 1 True
# 2 True True
