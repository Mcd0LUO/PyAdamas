def main() -> int:
    xs: list[str] = ["a"]
    xs.insert(0, "b")
    print(len(xs))
    return 0

main()
