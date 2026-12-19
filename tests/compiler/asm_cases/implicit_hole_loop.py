class Acc:
    def __init__(self) -> None:
        self.xs = []
    def add_all(self, n: int) -> None:
        i: int = 0
        while i < n:
            self.xs.append(i)
            i += 1
    def total(self) -> int:
        t: int = 0
        for x in self.xs:
            t = t + x
        return t

a: Acc = Acc()
a.add_all(4)
print(a.total())
print(len(a.xs))
