def show(n: int, s: str, b: bool) -> None:
    print(f"n={n}")
    print(f"s={s}")
    print(f"b={b}")
    print(f"{n}{s}{b}")
    print(f"pre {n} mid {s} post")
    print(f"plain")

show(7, "xy", True)
