# R38：两个 str 形参互相赋值（两条写槽序列）
import sys

def swap(a: str, b: str) -> str:
    a = b
    b = a
    return a + b

def main() -> int:
    print(swap("p", "q"))
    return 0

sys.exit(main())