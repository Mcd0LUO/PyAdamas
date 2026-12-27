# Numeric conversion positive cases (P0-C): float/int within the numeric domain, str parsing, container element promotion unaffected.
print(float(1), float(True), float('1.5'))
print(int(3.9), int('42'), int(True))
xs: list[float] = [1.5, 2.5]
print(float(xs[0]))
ys: list[int] = [1, 2]
print(float(ys[1]))
print(int(3.9) + 1)

# --- expect ---
# 1.0 1.0 1.5
# 3 42 1
# 1.5
# 2.0
# 4
