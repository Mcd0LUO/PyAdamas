class A:
    x: int

    def __init__(self, v: int) -> None:
        self.x = v

class B:
    a: A

    def __init__(self, v: int) -> None:
        self.a = A(v)

    def get(self) -> int:
        return self.a.x

b: B = B(7)
print(b.get())
