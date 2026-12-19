import sys
from dataclasses import dataclass


@dataclass
class P:
    x: int
    y: str


def main() -> int:
    p: P = P(3, "ab")
    print(p.x)
    print(p.y)
    return 0


sys.exit(main())
