# list.index(x[, start[, end]]): CPython semantics, negative indices normalized by len.
xs = [1, 2, 1, 3, 1]
print(xs.index(1))
print(xs.index(1, 1))
print(xs.index(1, 2, 4))
print(xs.index(3, -2))
print(xs.index(3, -2, -1))
print(["a", "b", "a"].index("a", 1))
print([1, 2].count(1))
ys = [5, 6]
ys.remove(6)
print(ys)

# --- expect ---
# 0
# 2
# 2
# 3
# 3
# 2
# 1
# [5]
