class Fmt:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def twice(self, w: str) -> str:
        return w + w

    def slen(self, w: str) -> int:
        return len(w)

    def tag(self, w: str) -> str:
        return w + "#"

f: Fmt = Fmt(3)
print(f.twice("ab"))
print(f.slen("abcd"))
print(f.tag("x"))
print(f.n)
