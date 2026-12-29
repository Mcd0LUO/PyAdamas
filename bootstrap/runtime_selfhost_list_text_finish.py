def main() -> None:
    parts: list[str] = []
    i: int = 0
    while i < 100:
        parts.append("item" + str(i))
        i += 1
    print(len(parts), parts[0], parts[99])
    parts[50] = "changed"
    print(parts[50], parts[49], parts[51])
    text: str = ",".join(parts)
    print(len(text), text.startswith("item0,item1"))
    out: list[str] = text.split(",")
    print(len(out), out[0], out[50], out[99])
    big: str = "word " * 80
    toks: list[str] = big.split()
    print(len(toks), toks[0], toks[-1], len(toks[79]))
    toks[1] = "X"
    print(toks[0], toks[1], toks[2])
    print(parts[0], parts[0], parts[0])


main()
