def main() -> int:
    d: dict[str, str] = {}
    d["k"] = "v"
    d["k2"] = "w"
    print(d["k"])
    print(len(d))
    if "k" in d:
        print(1)
    return 0

main()
