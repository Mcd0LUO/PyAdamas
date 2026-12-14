class A:
    x: int

    def __init__(self) -> None:
        self.x = 0

    def add3(self, a: int, b: int, c: int) -> int:
        self.x = self.x + a + b + c
        return self.x

r: A = A()
print(r.add3(1, 2, 3))
print(r.add3(10, 20, 30))
print(r.add3(1, 2, 3))
