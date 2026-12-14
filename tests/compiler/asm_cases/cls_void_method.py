class A:
    x: int

    def __init__(self) -> None:
        self.x = 1

    def poke(self) -> None:
        self.x = self.x + 1

a: A = A()
a.poke()
a.poke()
print(a.x)
