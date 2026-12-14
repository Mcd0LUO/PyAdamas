def main() -> int:
    xs: list[str] = ["a"]
    s: int = 0
    for x in xs:
        s += len(x)
    print(s)
    return 0

main()
