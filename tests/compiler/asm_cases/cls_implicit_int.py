class Counter:
    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> None:
        self.n = self.n + 1

    def get(self) -> int:
        return self.n

c: Counter = Counter()
c.bump()
c.bump()
c.bump()
print(c.get())
