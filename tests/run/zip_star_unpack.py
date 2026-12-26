# zip(*rows): star-unpack variadic builtin; zip returns list in PA (existing deviation).
r = zip(*[[1, 2], [3, 4]])
print(len(r))
print(r[0][0], r[0][1], r[1][0], r[1][1])
print(r)
print(zip(*[["a"], ["b"]]))
print(zip(*[]))

# --- expect ---
# 2
# 1 3 2 4
# [[1, 3], [2, 4]]
# [['a', 'b']]
# []
