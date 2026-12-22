class Point:
    def __init__(self, x: int) -> None:
        self.x = x
        self.y = self.x + self.x


def value(x: int) -> int:
    return Point(x).y + Point(x).x


print(value(21))
