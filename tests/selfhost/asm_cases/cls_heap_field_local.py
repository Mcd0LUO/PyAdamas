class Holder:
    s: str

    def __init__(self, s: str) -> None:
        self.s = s

    def size(self) -> int:
        t: str = self.s
        return len(t)

    def copy(self) -> str:
        u: str = self.s
        return u

h: Holder = Holder("hello")
print(h.size())
print(h.copy())
print(len(h.copy()))
