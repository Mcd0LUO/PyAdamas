class Acc:
    owner: str

    def __init__(self, start: int, who: str) -> None:
        self.owner = who
        self.total = start

    def add(self, v: int) -> None:
        self.total = self.total + v

    def name(self) -> str:
        return self.owner

    def get(self) -> int:
        return self.total

a: Acc = Acc(10, 'lily')
a.add(5)
a.add(7)
print(a.name())
print(a.get())
