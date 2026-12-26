def f(x: list[object]) -> None:
    x.append(3.0)
    x[0] = 2.5
a: list[int] = [1]
f(a)
print(a[0], a[1])
