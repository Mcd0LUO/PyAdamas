import sys
def main() -> int:
    xs: list[int] = [1, 2, 3, 4]
    i: int = 0
    xs[i + 1] += xs[i]
    i += 1
    xs[i + 1] += xs[i]
    j: int = 0
    while j < 4:
        print(xs[j])
        j += 1
    return 0
sys.exit(main())
