class Tag:
    s: str

    def __init__(self, n: int) -> None:
        self.s = f"v={n}"

    def put(self, n: int) -> None:
        self.s = f"w={n}"

    def text(self) -> str:
        return self.s

t: Tag = Tag(3)
print(t.text())
t.put(4)
print(t.text())
print(len(t.text()))
