class Builder:
    def __init__(self, xs: list[object]) -> None:
        xs.append(3.0)
        xs[0] = 2.5
a: list[int] = [1]
Builder(xs=a)
print(a)
