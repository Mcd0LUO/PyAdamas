class Lazy:
    def setup(self) -> None:
        self.v = 7

    def get(self) -> int:
        return self.v

l: Lazy = Lazy()
l.setup()
print(l.get())
