def side(x: int) -> int:
    print(x)
    return x


class Point:
    def __init__(self, x: int) -> None:
        self.x = x

    def calc(self, x: int) -> int:
        return self.x + side(x) + self.x


def value(x: int) -> int:
    return Point(x).calc(x)


print(value(21))
