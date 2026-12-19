def name(i: int) -> str:
    if i == 0:
        return "zero"
    return "x"

def main() -> int:
    xs: list[str] = ["a", "b"]
    for s in xs:
        print(name(len(s)))
    return 0

main()
