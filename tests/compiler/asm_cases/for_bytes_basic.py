def main() -> int:
    c: str = "ab"
    bs: list[int] = []
    for b in c.encode():
        bs.append(b)
    print(len(bs))
    print(bs[0], bs[1])
    return 0

main()
