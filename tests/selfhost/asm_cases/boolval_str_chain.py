def pick3(a: str, b: str, c: str) -> str:
    return a or b or c

def pick3and(a: str, b: str, c: str) -> str:
    return a and b and c

def main() -> int:
    print(pick3("", "", "c"))
    print(pick3("a", "b", "c"))
    print(pick3and("a", "b", "c"))
    print(pick3and("a", "", "c"))
    return 0

main()
