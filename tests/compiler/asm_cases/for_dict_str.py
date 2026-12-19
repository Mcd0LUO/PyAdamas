def main() -> int:
    d: dict[str, str] = {"a": "x", "b": "y"}
    out: list[str] = []
    for k in d:
        out.append(k + d[k])
    print(len(out))
    print(out[0], out[1])
    return 0

main()
