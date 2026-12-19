def pick_and(a: str, b: str) -> str:
    return a and b

def main() -> int:
    print(pick_and("a", "b"))
    print(pick_and("", "b"))
    print(pick_and("a", ""))
    r: str = "u" and "v"
    print(r)
    return 0

main()
