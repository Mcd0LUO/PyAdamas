class Pair:
    s: str
    xs: list[int]

    def __init__(self, s: str, xs: list[int]) -> None:
        self.s = s
        self.xs = xs

    def first(self) -> int:
        return self.xs[0]

p: Pair = Pair("k", [7, 8])
print(p.s, p.first(), len(p.xs))
