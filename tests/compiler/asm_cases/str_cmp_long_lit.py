def main() -> int:
    s: str = "abcdefghij"
    if s == "abcdefghij":
        print(1)
    if s != "abcdefghik":
        print(2)
    if s < "abcdefghiz":
        print(3)
    x: bool = s == "abcdefghij"
    if x:
        print(4)
    return 0

main()
