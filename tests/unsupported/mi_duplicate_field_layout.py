# unsupported: unsupported: multiple inheritance conflicting field layout: B
class A:
    x: int = 0


class B:
    y: int = 0
    x: int = 0

    def getx(self) -> int:
        return self.x


class C(A, B):
    def __init__(self) -> None:
        self.x = 1
        self.y = 2


c = C()
print(c.getx())
