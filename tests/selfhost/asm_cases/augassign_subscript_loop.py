import sys
def main() -> int:
    acc: list[int] = [0, 0, 0]
    i: int = 0
    while i < 10:
        acc[i % 3] += i
        i += 1
    print(acc[0])
    print(acc[1])
    print(acc[2])
    return 0
sys.exit(main())
