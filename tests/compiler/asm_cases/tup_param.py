def first(t: tuple[int, int]) -> int:
    return t[0]

def main() -> int:
    t: tuple[int, int] = (3, 4)
    print(first(t))
    return 0

main()
