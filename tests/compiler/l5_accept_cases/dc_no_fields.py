import sys
from dataclasses import dataclass


@dataclass
class Empty:
    def tag(self) -> int:
        return 7


def main() -> int:
    e: Empty = Empty()
    print(e.tag())
    return 0


sys.exit(main())
