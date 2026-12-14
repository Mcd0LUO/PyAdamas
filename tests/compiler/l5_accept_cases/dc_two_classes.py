import sys
from dataclasses import dataclass


@dataclass
class Point:
    x: int
    y: int


@dataclass
class Segment:
    a: Point
    b: Point

    def sumx(self) -> int:
        return self.a.x + self.b.x


def main() -> int:
    p: Point = Point(1, 2)
    q: Point = Point(3, 4)
    s: Segment = Segment(p, q)
    print(s.sumx())
    print(s.a.y + s.b.y)
    return 0


sys.exit(main())
