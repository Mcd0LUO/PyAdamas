def main() -> int:
    s: str = "abcdef"
    print(s[1:4])
    print(s[:2])
    print(s[3:])
    print(s[-1])
    print(s[0])
    if s[0:2] == "ab":
        print(1)
    return 0

main()
