class Bag:
    xs: list[int]

    def __init__(self) -> None:
        self.xs = [1, 2, 3]

    def add(self, v: int) -> None:
        self.xs.append(v)

    def set(self, i: int, v: int) -> None:
        self.xs[i] = v

    def get(self, i: int) -> int:
        return self.xs[i]

    def size(self) -> int:
        return len(self.xs)

b: Bag = Bag()
b.add(4)
b.set(0, 9)
print(b.size())
print(b.get(0))
print(b.get(3))
