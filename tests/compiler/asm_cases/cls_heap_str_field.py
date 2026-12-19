class Box:
    s: str

    def __init__(self, v: str) -> None:
        self.s = v

    def set_lit(self) -> None:
        self.s = "lit"

    def set_arg(self, w: str) -> None:
        self.s = w

    def get(self) -> str:
        return self.s

b: Box = Box("hi")
print(b.get())
b.set_lit()
print(b.get())
b.set_arg("yo")
print(b.get())
print(len(b.get()))
