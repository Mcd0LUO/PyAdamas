class Pair:
    def __init__(self) -> None:
        self.b = 2
        self.a = 1

    def get(self) -> int:
        return self.a * 10 + self.b

p: Pair = Pair()
print(p.get())
