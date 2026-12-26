class Root:
    count: int
    def __init__(self, x: int) -> None:
        self.count = x
        self.zeta = 4
        self.alpha = 2
    def total(self, offset: int = 3) -> int:
        return self.count + self.alpha + self.zeta + offset
    def factor(self) -> int:
        return 5
