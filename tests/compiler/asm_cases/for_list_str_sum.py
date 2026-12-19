def count_str(xs: list[str]) -> int:
    t: int = 0
    for x in xs:
        t += len(x)
    return t

def main() -> int:
    xs: list[str] = ["ab", "c", "def"]
    print(count_str(xs))
    return 0

main()
