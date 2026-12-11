import sys
def main() -> int:
    r: list[int] = [1, 2, 3]
    r[0] += 10
    r[1] += 20
    r[2] += 30
    print(r[0])
    print(r[1])
    print(r[2])
    return 0
sys.exit(main())
