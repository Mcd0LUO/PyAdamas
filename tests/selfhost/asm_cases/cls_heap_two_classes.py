class A:
    a: str

    def __init__(self) -> None:
        self.a = "A"

    def get(self) -> str:
        return self.a

class B:
    b: str
    c: list[int]

    def __init__(self) -> None:
        self.b = "B"
        self.c = [1, 2]

    def get(self) -> str:
        return self.b

a: A = A()
b: B = B()
print(a.get(), b.get(), len(b.c))
