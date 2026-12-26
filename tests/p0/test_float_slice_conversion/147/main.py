
xs: list[float] = [2.5, 1.5]
ys: list[object] = xs
zs: list[object] = [3.75]
ys[0:1] = zs
print(xs[0], ys[0], ys[1])
bad: list[object] = [9.5, "bad"]
try:
    ys[:] = bad
except TypeError:
    print(xs, ys)
ys[::-1] = [4, 5]
print(xs, ys)
zs[:] = xs
print(zs[0], zs[1])

# --- expect ---
# 3.75 3.75 1.5
# [3.75, 1.5] [3.75, 1.5]
# [5.0, 4.0] [5.0, 4.0]
# 5.0 4.0
