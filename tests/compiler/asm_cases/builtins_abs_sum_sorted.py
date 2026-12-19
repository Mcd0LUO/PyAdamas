print(abs(-5), abs(7))
xs: list[int] = [3, 1, 2]
print(sum(xs))
ys: list[int] = sorted(xs)
print(ys[0], ys[1], ys[2])
zs: list[int] = sorted(xs, reverse=True)
print(zs[0], zs[2])
def absv(v: int) -> int:
    return abs(v) + sum(xs)
print(absv(-9))
