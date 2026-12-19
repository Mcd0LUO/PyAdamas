def main() -> int:
    xs: list[str] = ["alpha", "beta", "gamma"]
    x: str = xs.pop()
    y: str = xs.pop(0)
    xs.insert(0, "delta")
    print(x)
    print(y)
    print(len(xs))
    print(xs[0])
    return 0

main()
