# R38：方法里改写 str 形参（方法体同口径）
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