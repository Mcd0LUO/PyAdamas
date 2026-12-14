class Raw:
    def __init__(self) -> None:
        self.b = 2
        self.a = 1

    def get(self) -> int:
        return self.a * 10 + self.b

def poke(o: Raw) -> None:
    o.b = 20
    o.a = 10

r: Raw = Raw()
poke(r)
print(r.get())
