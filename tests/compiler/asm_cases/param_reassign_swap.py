# two str parameters assigned to each other (two slot write sequences)
import sys

def swap(a: str, b: str) -> str:
    a = b
    b = a
    return a + b

def main() -> int:
    print(swap("p", "q"))
    return 0

sys.exit(main())