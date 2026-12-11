def main() -> int:
    d: dict[str, int] = {}
    d["a"] = 1
    if "a" in d:
        print(1)
    return 0

main()
