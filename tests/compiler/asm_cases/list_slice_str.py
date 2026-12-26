# list[str] slice (heap-element container slice)
import sys

def main() -> int:
    xs: list[str] = ["a", "b", "c", "d"]
    ys: list[str] = xs[0:2]
    zs: list[str] = xs[2:]
    print(len(ys))
    print(ys[0])
    print(ys[1])
    print(zs[0])
    return 0

sys.exit(main())