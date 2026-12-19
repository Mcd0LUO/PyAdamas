def chars_of(s: str) -> list[str]:
    return list(s)

def main() -> int:
    cs: list[str] = list('abc')
    print(len(cs))
    print(cs[0])
    print(cs[2])
    print(len(chars_of('xy')))
    return 0

main()
