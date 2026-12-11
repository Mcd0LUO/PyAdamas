def pick(a: int, b: int) -> int:
    return a or b

def main() -> int:
    print(pick(0, 7))
    print(pick(3, 7))
    x: int = 0 and 9
    print(x)
    y: int = 4 and 9
    print(y)
    return 0

main()
