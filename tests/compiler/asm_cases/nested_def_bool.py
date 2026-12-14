def main() -> int:
    def positive(x: int) -> bool:
        return x > 0

    n: int = 0
    if positive(5):
        n += 1
    if not positive(-2):
        n += 10
    return n


print(main())