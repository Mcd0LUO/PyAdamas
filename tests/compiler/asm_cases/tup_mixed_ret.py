def pair() -> tuple[str, int]:
    s: str = "ab"
    i: int = 5
    return (s, i)

def main() -> int:
    r: tuple[str, int] = pair()
    print(r[0])
    print(r[1])
    return 0

main()
