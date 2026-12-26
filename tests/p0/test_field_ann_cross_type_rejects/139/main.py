class C:
    x: int
    def __init__(self) -> None:
        self.x = 1
c = C()
c.x = 1.5
print(c.x)
