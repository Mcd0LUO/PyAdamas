def main() -> int:
    x = 1.5
    def add(d: float) -> float:
        return x + d
    x = 2.5
    return int(add(1.0) * 4.0)
print(main())
