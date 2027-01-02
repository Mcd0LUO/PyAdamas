import sys


def main() -> None:
    n: int = int(sys.argv[1])
    s = bytearray(n)
    i: int = 0
    while i < n:
        s[i] = (i & 255)
        i += 1
    total: int = 0
    i = 0
    while i < n:
        total += s[i]
        i += 1
    print(total)


main()
