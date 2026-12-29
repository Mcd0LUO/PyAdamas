def main() -> None:
    xs: list[object] = [None, True, False, 0, 1, -42, 1000000000000, "hi"]
    for v in xs:
        print(v is None, v)
    d: dict[str, object] = {"a": 1, "b": "two", "c": None, "d": True}
    print(d["a"], d["b"], d["c"] is None, d["d"])


main()
