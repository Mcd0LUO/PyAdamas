# index loops: while / range(len(xs)) / element accumulation and rewrite
xs: list[int] = [1, 2, 3, 4, 5]
n: int = len(xs)
i: int = 0
s: int = 0
while i < n:
    s += xs[i]
    xs[i] = xs[i] * 2
    i += 1
print(s)
for k in range(len(xs)):
    print(xs[k])
print(xs[0] + xs[4])
xs[2] += 10
print(xs[2])
