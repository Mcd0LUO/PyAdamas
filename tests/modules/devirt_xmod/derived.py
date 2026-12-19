import base


class Square(base.Shape):
    def area(self) -> int:
        return self.n * self.n
