class A:
    x: int

    def __init__(self, v: int) -> None:
        self.x = v

    def clone(self) -> A:
        return A(self.x)

a: A = A(1)
b: A = a.clone()
print(b.x)
