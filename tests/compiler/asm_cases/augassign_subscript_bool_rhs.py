import sys
def main() -> int:
    xs: list[int] = [0, 0]
    flag: bool = True
    xs[0] += flag
    print(xs[0])
    return 0
sys.exit(main())
