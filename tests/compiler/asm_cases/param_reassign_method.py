# str parameter rewritten in a method (same semantics in method body)
import sys

class Box:
    tag: str

    def __init__(self) -> None:
        self.tag = "t"

    def label(self, s: str) -> str:
        s = self.tag + s
        s += "!"
        return s

def main() -> int:
    b: Box = Box()
    print(b.label("x"))
    return 0

sys.exit(main())