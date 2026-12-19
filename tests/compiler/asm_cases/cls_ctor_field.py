class A:
    x: int

    def __init__(self, v: int) -> None:
        self.x = v

    def get(self) -> int:
        return self.x

a: A = A(42)
print(a.get())
