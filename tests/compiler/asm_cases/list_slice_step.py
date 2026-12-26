# three-arg slice (explicit step) + empty slice
import sys

def main() -> int:
    xs: list[int] = [0, 1, 2, 3, 4, 5]
    a: list[int] = xs[0:5:2]
    b: list[int] = xs[4:1]
    print(len(a))
    print(a[0])
    print(a[1])
    print(a[2])
    print(len(b))
    return 0

sys.exit(main())