def main() -> int:
    d: dict[str, int] = {}
    d["a"] = 1
    d["b"] = 2
    s: int = 0
    for k in d:
        s += d[k]
    print(s)
    return 0

main()
