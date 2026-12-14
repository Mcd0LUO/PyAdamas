class Tag:
    def __init__(self) -> None:
        self.s: str = ""

    def set(self, p: str) -> None:
        t = p + "!"
        self.s = t


g: Tag = Tag()
g.set("ab")
print(g.s)
print(len(g.s))
