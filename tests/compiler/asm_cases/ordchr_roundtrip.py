def main() -> int:
    s: str = "Hello"
    i: int = 0
    out: str = ""
    while i < len(s):
        o: int = ord(s[i])
        out = out + chr(o)
        i += 1
    print(out)
    return 0

main()
