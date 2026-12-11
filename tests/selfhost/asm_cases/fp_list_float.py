xs: list[float] = [1.5, 2.5, 3.0]
print(xs[0])
print(len(xs))
xs[1] = 9.25
print(xs[1])
ys: list[float] = [1.0, 2.0, 3.0]
s: float = 0.0
for v in ys:
    s = s + v
print(s)
xs.append(4.5)
print(len(xs))
print(xs[3])
