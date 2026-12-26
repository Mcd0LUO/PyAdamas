from layoutbase import Root
class Child(Root):
    extra: int
    def factor(self) -> int:
        return 9
    def plus(self, delta: int = 7) -> int:
        return self.extra + delta
