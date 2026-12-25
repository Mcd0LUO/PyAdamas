class Base:
    def __init__(self, v: int) -> None:
        self.x = v
        self.rate = 1.5
        self.flag = True

    @property
    def doubled(self) -> int:
        return self.x * 2

    @doubled.setter
    def doubled(self, v: int) -> None:
        self.x = v

    @property
    def readonly(self) -> int:
        return self.x

class Child(Base):
    def __init__(self, v: int) -> None:
        Base.__init__(self, v)
        self.y = v + 1

def put(o: object, name: str, value: object) -> None:
    setattr(o, name, value)

def fetch(o: object, name: str) -> object:
    return getattr(o, name)
