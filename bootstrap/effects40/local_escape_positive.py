class Point:
    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y


def hot(x: int) -> int:
    p: Point = Point(x, x + 1)
    return p.x + p.x + p.y


print(hot(3))
