import sys
def main() -> int:
    xs: list[int] = [10, 20, 30]
    i: int = 0
    xs[i] += 1
    i = 1
    xs[i] -= 5
    i = 2
    xs[i] *= 2
    xs[i] //= 4
    j: int = 0
    while j < 3:
        print(xs[j])
        j += 1
    return 0
sys.exit(main())
