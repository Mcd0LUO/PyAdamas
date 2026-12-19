class A:
    x: int

    def __init__(self, v: int) -> None:
        self.x = v

    def get(self) -> int:
        return self.x


class B:
    y: int

    def __init__(self, v: int) -> None:
        self.y = v

    def take(self) -> int:
        return self.y

a: A = A(1)
b: B = B(2)
print(a.get(), b.take())
