def main() -> int:
    def half(x: float) -> float:
        return x * 0.5

    def twice(y: float) -> float:
        return y + y

    v: float = half(9.0) + twice(1.5)
    while v > 2.0:
        v = v - 1.0
    return int(v * 10.0)


print(main())