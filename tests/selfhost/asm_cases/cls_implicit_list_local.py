class Bags:
    def __init__(self) -> None:
        self.ns: list[int] = [1, 2]

    def rebuild(self) -> None:
        nb: list[int] = []
        i: int = 0
        while i < len(self.ns):
            nb.append(self.ns[i] + 1)
            i += 1
        self.ns = nb

    def total(self) -> int:
        s: int = 0
        i: int = 0
        while i < len(self.ns):
            s += self.ns[i]
            i += 1
        return s


b: Bags = Bags()
print(b.total())
b.rebuild()
print(b.total())
