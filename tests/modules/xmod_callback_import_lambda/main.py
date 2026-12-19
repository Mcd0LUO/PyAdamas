from lib import apply_i, map_f, Box

print(apply_i(lambda x: x * 2, 5))
print(apply_i(lambda x: x + 1, 3))

xs: list[float] = [1.0, 2.0]
map_f(lambda x: x + 0.5, xs)
print(xs[0], xs[1])

b = Box()
print(b.run(lambda x: x * 3, 4))

# --- expect ---
# 20
# 6
# 1.5 2.5
# 18
