def main() -> int:
    d: dict[str, int] = {"a": 1, "b": 2}
    d["c"] = 3
    total: int = 0
    total += d["a"]
    total += d["b"]
    total += d["c"]
    print(total)
    if "b" in d:
        print(1)
    if "z" not in d:
        print(2)
    print(len(d))
    return 0

main()
