class A:
    x: int

    def __init__(self, v: int) -> None:
        self.x = v


def mk(v: int) -> A:
    a: A = A(v)
    return a

z: A = mk(9)
print(z.x)
