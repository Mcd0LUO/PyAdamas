class A:
    x: int

    def __init__(self, v: int) -> None:
        self.x = v

    def twice(self) -> int:
        return self.get() + self.get()

    def get(self) -> int:
        return self.x

a: A = A(5)
print(a.twice())
