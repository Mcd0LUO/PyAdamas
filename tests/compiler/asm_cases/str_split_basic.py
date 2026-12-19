def main() -> int:
    s: str = "a,b,c"
    parts: list[str] = s.split(",")
    print(len(parts))
    for p in parts:
        print(p)
    words: list[str] = "  a b  c ".split()
    print(len(words))
    for w in words:
        print(w)
    empty: list[str] = "".split(",")
    print(len(empty))
    one: list[str] = s.split(",", 1)
    print(len(one))
    print(one[0], one[1])
    wsmax: list[str] = s.split(None, 1)
    print(len(wsmax))
    return 0

main()
