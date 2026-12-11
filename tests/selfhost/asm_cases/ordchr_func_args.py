def to_code(c: str) -> int:
    return ord(c)

def from_code(n: int) -> str:
    return chr(n)

def main() -> int:
    print(to_code("Z"))
    print(from_code(to_code("Z") + 1))
    print(from_code(48))
    return 0

main()
