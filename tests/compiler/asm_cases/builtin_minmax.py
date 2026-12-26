# min/max value forms (single iterable / multiple args / key=len).
def main() -> int:
    xs: list[int] = [5, -2, 10, 3]
    ss: list[str] = ["zz", "aa", "mmm"]
    print(min(xs), max(xs))
    print(min(ss), max(ss))
    print(min(3, 1, 2), max(3, 1, 2))
    print(min(ss, key=len), max(ss, key=len))
    print(min([7]))
    if False:
        print(max([0]))
    return 0

main()
