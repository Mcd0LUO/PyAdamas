def get_or(d: dict[str, int], k: str) -> int:
    if k in d:
        return d[k]
    return -1

def main() -> int:
    d: dict[str, int] = {}
    d["k1"] = 10
    d["k2"] = 20
    print(get_or(d, "k1"))
    print(get_or(d, "nope"))
    return 0

main()
