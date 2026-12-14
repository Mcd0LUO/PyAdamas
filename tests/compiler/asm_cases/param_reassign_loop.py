# R38：循环内改写 str 形参（出口 release 与循环水位）
import sys

def grow(s: str) -> str:
    i: int = 0
    while i < 3:
        s = s + "x"
        i += 1
    return s

def main() -> int:
    print(grow("z"))
    return 0

sys.exit(main())