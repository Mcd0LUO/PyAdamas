class Cat:
    s: str
    n: int

    def __init__(self) -> None:
        self.s = ""
        self.n = 0

    def add(self, w: str) -> None:
        self.s = self.s + w
        self.n = self.n + 1

    def text(self) -> str:
        return self.s

c: Cat = Cat()
c.add("ab")
c.add("c")
print(c.text())
print(c.n)
print(len(c.text()))
