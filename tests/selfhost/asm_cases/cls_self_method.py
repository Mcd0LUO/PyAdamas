class A:
    x: int

    def __init__(self, v: int) -> None:
        self.x = v

    def get(self) -> int:
        return self.x

    def twice(self) -> int:
        return self.get() + self.get()

a: A = A(3)
print(a.twice())
