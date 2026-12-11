def pick(a: str, b: str) -> str:
    return a or b

def main() -> int:
    print(pick("", "b"))
    print(pick("a", "b"))
    print(pick("", ""))
    return 0

main()
