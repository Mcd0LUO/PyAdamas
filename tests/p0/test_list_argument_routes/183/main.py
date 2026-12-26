def change(xs: list[object]) -> None:
    xs.append(3.0)
    xs[0] = 2.5
a: list[int] = [1]
change(xs=a)
print(a)
