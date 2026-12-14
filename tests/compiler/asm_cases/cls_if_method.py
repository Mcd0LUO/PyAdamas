class Acc:
    total: int

    def __init__(self) -> None:
        self.total = 0

    def add_upto(self, n: int) -> int:
        i: int = 1
        while i <= n:
            if i % 2 == 0:
                self.total = self.total + i
            i = i + 1
        return self.total

a: Acc = Acc()
print(a.add_upto(10))
print(a.add_upto(4))
