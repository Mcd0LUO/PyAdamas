class Cnt:
    n: int

    def __init__(self, v: int) -> None:
        self.n = v

    def bump(self, d: int) -> int:
        self.n = self.n + d
        return self.n

g: Cnt = Cnt(5)

def drive(k: int) -> int:
    return g.bump(k) + g.bump(k)

print(drive(2))
print(g.n)
