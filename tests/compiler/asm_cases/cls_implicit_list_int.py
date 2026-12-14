class Bag:
    def __init__(self) -> None:
        self.zs = [1, 2, 3]

    def add(self, v: int) -> None:
        self.zs.append(v)

    def total(self) -> int:
        t: int = 0
        for z in self.zs:
            t = t + z
        return t

b: Bag = Bag()
b.add(4)
b.add(5)
print(b.total())
print(len(b.zs))
print(b.zs[0])
