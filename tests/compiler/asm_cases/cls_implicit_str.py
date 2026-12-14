class Tag:
    def __init__(self) -> None:
        self.s: str = ''

    def set(self, w: str) -> None:
        self.s = w

    def text(self) -> str:
        return self.s

t: Tag = Tag()
t.set('hello')
print(t.text())
print(len(t.text()))
t.set('xy')
print(t.text())
print(len(t.text()))
