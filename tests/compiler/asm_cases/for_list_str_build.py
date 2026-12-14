def join_all(xs: list[str]) -> str:
    out: str = ""
    for x in xs:
        out += x
        out += "-"
    return out

def main() -> int:
    xs: list[str] = ["a", "bb", "ccc"]
    print(join_all(xs))
    return 0

main()
