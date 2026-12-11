import sys
from dataclasses import dataclass


@dataclass
class Bag:
    xs: list[int]


def main() -> int:
    b: Bag = Bag([1, 2, 3])
    b.xs.append(4)
    s: int = 0
    i: int = 0
    while i < len(b.xs):
        s += b.xs[i]
        i += 1
    print(s)
    return 0


sys.exit(main())
