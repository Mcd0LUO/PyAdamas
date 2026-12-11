def gen(p: int) -> int:
    return p + 3


class Holder:
    def __init__(self) -> None:
        self.k: int = 0

    def setk(self, p: int) -> None:
        v: int = gen(p)
        self.k = v


h: Holder = Holder()
h.setk(4)
print(h.k)
