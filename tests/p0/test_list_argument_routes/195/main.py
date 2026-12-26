class Writer:
    def change(self, xs: list[object]) -> None:
        xs.append(3.0)
        xs[0] = 2.5
a: list[int] = [1]
Writer().change(xs=a)
print(a)
