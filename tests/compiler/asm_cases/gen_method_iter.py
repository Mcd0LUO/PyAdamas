# method-level generator (__iter__ is resume+wrapper function slots, vtable points to wrapper)
class Box:
    def __init__(self, n: int) -> None:
        self.n: int = n

    def __iter__(self):
        for i in range(self.n):
            yield i * i

b: Box = Box(4)
for v in b:
    print(v)
