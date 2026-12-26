def change(xs: list[object]) -> None:
    xs.append(3.0)
    xs[0] = 2.5
a: list[int] = [1]
callbacks = [change]
callbacks[0](a)
print(a)
