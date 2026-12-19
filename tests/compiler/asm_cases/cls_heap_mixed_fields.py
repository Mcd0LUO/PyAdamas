class Mixed:
    x: int
    s: str
    xs: list[int]
    ys: list[str]

    def __init__(self, x: int, s: str) -> None:
        self.x = x
        self.s = s
        self.xs = [1]
        self.ys = [s]

    def bump(self) -> None:
        self.x = self.x + 1
        self.xs.append(self.x)

    def text(self) -> str:
        return self.s

m: Mixed = Mixed(5, "q")
m.bump()
print(m.x, m.text(), len(m.xs), len(m.ys))
