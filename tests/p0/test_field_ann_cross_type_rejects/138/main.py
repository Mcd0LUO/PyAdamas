class C:
    def __init__(self) -> None:
        self.x: int = 1
c = C()
c.x = "s"
print(c.x)
