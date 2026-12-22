class Point:
    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y


def hot(x: int) -> int:
    p: Point = Point(x, x + 1)
    p = Point(x + 2, x + 3)
    return p.x + p.y


print(hot(3))
