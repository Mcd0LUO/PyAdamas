class Pairs:
    def __init__(self) -> None:
        self.zz = []
        self.aa = []
    def addz(self, v: int) -> None:
        self.zz.append(v)
    def adda(self, s: str) -> None:
        self.aa.append(s)
    def counts(self) -> int:
        return len(self.zz) + len(self.aa)

p: Pairs = Pairs()
p.addz(7)
p.adda('x')
print(p.counts())
print(p.aa[0])
print(p.zz[0])
