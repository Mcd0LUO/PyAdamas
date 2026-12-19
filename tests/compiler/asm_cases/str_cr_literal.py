def main() -> int:
    s: str = "a\rb"
    print(len(s))
    print(ord(s[0]))
    print(ord(s[1]))
    print(ord(s[2]))
    t: str = "\t\r\n"
    print(len(t))
    print(ord(t[0]))
    print(ord(t[1]))
    print(ord(t[2]))
    return 0

main()
