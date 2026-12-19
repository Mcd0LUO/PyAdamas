def main() -> int:
    d: dict[str, str] = {"x": "one", "y": "two"}
    d["z"] = "three"
    print(d["x"])
    print(d["z"])
    s: str = d["y"]
    print(s)
    if "y" in d:
        print(1)
    return 0

main()
