import sys
def main() -> int:
    al: list[int] = [1, 2]
    bl: list[int] = [3, 4]
    r: list[int] = [0, 0, 0]
    i: int = 0
    while i < 2:
        j: int = 0
        while j < 2:
            r[i + j] += al[i] * bl[j]
            j += 1
        i += 1
    print(r[0])
    print(r[1])
    print(r[2])
    return 0
sys.exit(main())
