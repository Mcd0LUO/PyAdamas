# list.sort(key=...) / reverse=: reuses sorted's implementation with in-place reorder.
xs = [3, 1, 2]
xs.sort(key=lambda v: -v)
print(xs)

ys = ["bbb", "a", "cc"]
ys.sort(key=len)
print(ys)

zs = [(2, "b"), (1, "a")]
zs.sort(key=lambda p: p[0], reverse=True)
print(zs)

# Old no-key path regression
ws = [3, 1, 2]
ws.sort()
print(ws)
ws.sort(reverse=True)
print(ws)

# Aliasing visible (in-place semantics)
a = [2, 1]
b = a
a.sort(key=lambda v: -v)
print(b)

# --- expect ---
# [3, 2, 1]
# ['a', 'cc', 'bbb']
# [(2, 'b'), (1, 'a')]
# [1, 2, 3]
# [3, 2, 1]
# [2, 1]
