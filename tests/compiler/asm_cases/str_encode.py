def main() -> int:
    s: str = "hi"
    b: bytes = s.encode()
    print(len(b))
    print(len(s))
    return 0

main()
