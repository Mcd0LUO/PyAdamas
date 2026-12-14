class Names:
    ys: list[str]

    def __init__(self, first: str) -> None:
        self.ys = [first, "b"]

    def add(self, w: str) -> None:
        self.ys.append(w)

    def set(self, i: int, w: str) -> None:
        self.ys[i] = w

    def get(self, i: int) -> str:
        return self.ys[i]

    def all(self) -> list[str]:
        return self.ys

n: Names = Names("a")
n.add("c")
n.set(1, "B")
print(n.get(0), n.get(1), n.get(2))
print(len(n.all()))
