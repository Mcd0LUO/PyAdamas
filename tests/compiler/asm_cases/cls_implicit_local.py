class Acc:
    def __init__(self) -> None:
        self.n: int = 0

    def add(self, p: int) -> None:
        q: int = p + 1
        r = q * 2
        self.n = r


a: Acc = Acc()
a.add(3)
print(a.n)
a.add(10)
print(a.n)
