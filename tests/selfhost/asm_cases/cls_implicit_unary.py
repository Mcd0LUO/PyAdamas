class Counter:
    def __init__(self) -> None:
        self.v = 0

    def reset(self) -> None:
        self.v = -1

    def twice(self) -> None:
        self.v = self.v * 2


c: Counter = Counter()
print(c.v)
c.reset()
print(c.v)
c.twice()
print(c.v)
