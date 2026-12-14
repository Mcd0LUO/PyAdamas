class Box:
    v: big
    def __init__(self, v: big) -> None:
        self.v = v
    def get(self) -> big:
        return self.v
    def set(self, w: big) -> None:
        self.v = w

b: Box = Box(123456789012345678901234567890)
print(b.get())
b.set(5)
print(b.get())
