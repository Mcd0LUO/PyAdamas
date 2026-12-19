import sys
from dataclasses import dataclass


@dataclass
class Rect:
    w: int
    h: int

    def area(self) -> int:
        return self.w * self.h


def main() -> int:
    r: Rect = Rect(3, 4)
    print(r.area())
    r.w = 5
    print(r.area())
    return 0


sys.exit(main())
