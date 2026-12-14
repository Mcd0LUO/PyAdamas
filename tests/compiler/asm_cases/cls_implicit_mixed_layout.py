class Mix:
    def __init__(self) -> None:
        self.z = 3
        self.m = 2
        self.a = 1

    def get(self) -> int:
        return self.a * 100 + self.m * 10 + self.z

def poke(o: Mix) -> None:
    o.z = 30

x: Mix = Mix()
poke(x)
print(x.get())
